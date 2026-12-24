from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import (
    AuditLog,
    Category,
    FieldVerificationState,
    MergeHistory,
    Opportunity,
    OpportunityCandidate,
    OpportunitySource,
    OpportunityVersion,
    PublicationDecision,
    Source,
    SourceChangeEvent,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.sources.service import register_source
from opportunityos.modules.verification.change_detection import detect_opportunity_changes
from opportunityos.modules.verification.lifecycle import calculate_lifecycle_status
from opportunityos.modules.verification.trust import evaluate_source_conflict


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await seed_categories(session)
        yield session
    await engine.dispose()


def test_source_trust_conflict_policy():
    d1 = evaluate_source_conflict(
        existing_authority="official_organizer",
        incoming_authority="secondary_aggregator",
        existing_value="2027-02-01",
        incoming_value="2027-02-15",
    )
    assert d1.has_conflict is True
    assert d1.preferred_side == "official"

    d2 = evaluate_source_conflict(
        existing_authority="secondary_aggregator",
        incoming_authority="official_government",
        existing_value="2027-02-01",
        incoming_value="2027-02-15",
    )
    assert d2.has_conflict is True
    assert d2.preferred_side == "human_review"


def test_lifecycle_calculator_never_guesses_missing_deadline():
    now = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)

    # Missing deadline & no start -> MUST be `unknown`, never `open`
    assert calculate_lifecycle_status(now=now).status == "unknown"
    assert (
        calculate_lifecycle_status(now=now, deadline_at=now + timedelta(days=20)).status == "open"
    )
    assert (
        calculate_lifecycle_status(now=now, deadline_at=now + timedelta(days=3)).status
        == "closing_soon"
    )
    assert (
        calculate_lifecycle_status(now=now, deadline_at=now - timedelta(days=1)).status == "closed"
    )
    assert (
        calculate_lifecycle_status(now=now, ends_at=now - timedelta(hours=1)).status == "completed"
    )
    assert (
        calculate_lifecycle_status(
            now=now, starts_at=now + timedelta(days=10), deadline_at=now + timedelta(days=30)
        ).status
        == "upcoming"
    )
    assert calculate_lifecycle_status(now=now, is_postponed=True).status == "postponed"
    assert calculate_lifecycle_status(now=now, is_cancelled=True).status == "cancelled"
    assert calculate_lifecycle_status(now=now, is_withdrawn=True).status == "withdrawn"


async def test_change_detection_flags_verified_field_and_ignores_missing(db_session: AsyncSession):
    cat = await db_session.scalar(select(Category).where(Category.slug == "grant"))
    assert cat is not None

    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="change-detect-grant",
        title="Climate Grant",
        deadline_at=datetime(2027, 3, 1, tzinfo=UTC),
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
    )
    db_session.add(opp)
    await db_session.flush()

    fvs = FieldVerificationState(
        opportunity_id=opp.id,
        field_name="deadline_at",
        canonical_value_json='"2027-03-01T00:00:00+00:00"',
        status="verified",
        reviewer_user_id="11111111-1111-4111-8111-1111111111aa",
    )
    db_session.add(fvs)
    await db_session.commit()

    # Missing incoming deadline MUST NOT be treated as cancellation or change
    none_events = await detect_opportunity_changes(db_session, opp, {"deadline_at": None})
    assert none_events == []

    # Changed deadline + cancellation signal -> creates change events & flags verified field
    events = await detect_opportunity_changes(
        db_session,
        opp,
        {
            "deadline_at": datetime(2027, 4, 1, tzinfo=UTC),
            "source_external_status": "cancelled",
        },
        source_url="https://example.org/grant",
    )
    types = {e.change_type for e in events}
    assert "deadline_changed" in types
    assert "cancellation_signal" in types

    await db_session.refresh(fvs)
    assert fvs.status == "conflicting"  # Flagged for re-review, NOT overwritten
    await db_session.refresh(opp)
    assert opp.deadline_at is not None and opp.deadline_at.month == 3  # Original preserved
    versions = (
        await db_session.scalars(
            select(OpportunityVersion).where(OpportunityVersion.opportunity_id == opp.id)
        )
    ).all()
    assert len(versions) == 1


async def test_review_queue_rbac_field_decisions_merge_publish_and_withdraw(
    db_session: AsyncSession,
):
    cat = await db_session.scalar(select(Category).where(Category.slug == "hackathon"))
    assert cat is not None
    src = await register_source(
        db_session,
        Source(
            name="Official Hack Source",
            connector_type="api",
            connector_key="grants_gov_api",
            base_url="https://example.org/api",
            permission_status="official_api",
            access_policy_approved=True,
            source_authority_class="official_organizer",
            is_enabled=True,
        ),
    )
    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="phase4-hack",
        title="Global Hack 2027",
        official_url="https://example.org/hack",
        verification_status="pending_review",
        lifecycle_status="open",
        is_published=False,
        version=1,
    )
    db_session.add(opp)
    await db_session.flush()

    f_title = FieldVerificationState(
        opportunity_id=opp.id,
        field_name="title",
        proposed_value_json='"Global Hack 2027"',
        status="evidence_supported",  # NOT yet human-verified
    )
    f_url = FieldVerificationState(
        opportunity_id=opp.id,
        field_name="official_url",
        proposed_value_json='"https://example.org/hack"',
        status="evidence_supported",
    )
    cand = OpportunityCandidate(
        source_id=src.id,
        original_url="https://mirror.example.org/hack",
        canonical_url="https://mirror.example.org/hack",
        content_hash="b" * 64,
        title="Global Hack 2027",
        status="duplicate_suspect",
        is_published=False,
    )
    db_session.add_all([f_title, f_url, cand])
    await db_session.commit()

    app = create_app()
    current_role = {"role": "user"}

    async def override_db():
        yield db_session

    async def override_user():
        return AuthenticatedPrincipal(
            user_id="11111111-1111-4111-8111-1111111111bb",
            email="mod@example.org",
            role=current_role["role"],  # type: ignore[arg-type]
            raw_claims={},
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_settings] = lambda: Settings()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Regular user denied
        assert (await client.get("/api/v1/admin/reviews/candidates")).status_code == 403

        # Auditor is read-only
        current_role["role"] = "auditor"
        assert (await client.get("/api/v1/admin/reviews/candidates")).status_code == 200
        assert (await client.get("/api/v1/admin/reviews/audit-logs")).status_code == 200
        assert (
            await client.post(
                f"/api/v1/admin/reviews/fields/{f_title.id}/decide",
                json={"decision": "verified"},
            )
        ).status_code == 403

        # Reviewer cannot publish while fields are only `evidence_supported`
        current_role["role"] = "reviewer"
        assert (
            await client.post(
                f"/api/v1/admin/reviews/opportunities/{opp.id}/publish",
                json={"expected_version": 1},
            )
        ).status_code == 400

        # Rejecting without reason -> 400
        assert (
            await client.post(
                f"/api/v1/admin/reviews/fields/{f_title.id}/decide",
                json={"decision": "rejected"},
            )
        ).status_code == 400

        # Approve both required fields
        assert (
            await client.post(
                f"/api/v1/admin/reviews/fields/{f_title.id}/decide",
                json={"decision": "verified", "reason": "Confirmed on official page"},
            )
        ).status_code == 200
        assert (
            await client.post(
                f"/api/v1/admin/reviews/fields/{f_url.id}/decide",
                json={"decision": "verified", "reason": "Official link verified"},
            )
        ).status_code == 200

        # Stale version -> 409 Conflict
        assert (
            await client.post(
                f"/api/v1/admin/reviews/opportunities/{opp.id}/publish",
                json={"expected_version": 99},
            )
        ).status_code == 409

        # Block publish when an unresolved conflict exists
        conflict = SourceChangeEvent(
            opportunity_id=opp.id,
            field_name="deadline_at",
            change_type="deadline_changed",
            review_status="conflict",
        )
        db_session.add(conflict)
        await db_session.commit()
        assert (
            await client.post(
                f"/api/v1/admin/reviews/opportunities/{opp.id}/publish",
                json={"expected_version": 1},
            )
        ).status_code == 400
        conflict.review_status = "accepted"
        await db_session.commit()

        # Controlled publish succeeds
        pub = await client.post(
            f"/api/v1/admin/reviews/opportunities/{opp.id}/publish",
            json={"expected_version": 1, "reason": "Policy checks passed"},
        )
        assert pub.status_code == 200
        assert pub.json()["is_published"] is True
        assert pub.json()["version"] == 2

        # Approve duplicate merge preserving candidate & source
        merge_resp = await client.post(
            f"/api/v1/admin/reviews/candidates/{cand.id}/merge",
            json={"primary_opportunity_id": opp.id, "reason": "Same official event"},
        )
        assert merge_resp.status_code == 200

        # Reviewer cannot withdraw (admin-only)
        assert (
            await client.post(
                f"/api/v1/admin/reviews/opportunities/{opp.id}/withdraw",
                json={"expected_version": 2, "reason": "Organizer withdrew"},
            )
        ).status_code == 403

        # Admin withdraws preserving full history
        current_role["role"] = "admin"
        wd = await client.post(
            f"/api/v1/admin/reviews/opportunities/{opp.id}/withdraw",
            json={"expected_version": 2, "reason": "Organizer withdrew"},
        )
        assert wd.status_code == 200
        assert wd.json()["is_published"] is False
        assert wd.json()["lifecycle_status"] == "withdrawn"

    # Verify history & audit preservation
    assert len((await db_session.scalars(select(MergeHistory))).all()) == 1
    assert len((await db_session.scalars(select(OpportunitySource))).all()) == 1
    assert len((await db_session.scalars(select(PublicationDecision))).all()) == 2
    assert len((await db_session.scalars(select(AuditLog))).all()) >= 4
    await db_session.refresh(cand)
    assert cand.status == "linked_existing"  # Candidate NOT destroyed
