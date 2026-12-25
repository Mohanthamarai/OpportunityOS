"""Phase 7C.5 unit tests: untrusted organizer intake, identity separation, SSRF, RBAC, dedup."""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import AuditLog, OpportunityCandidate, User
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app

ORG_USER = AuthenticatedPrincipal(
    user_id="11111111-1111-4111-8111-11111111aaaa",
    email="org@example.org",
    role="user",
    raw_claims={},
    email_confirmed=True,
)
UNCONFIRMED_ORG_USER = AuthenticatedPrincipal(
    user_id="55555555-5555-4555-8555-55555555eeee",
    email="unconfirmed@example.org",
    role="user",
    raw_claims={},
    email_confirmed=False,
)
OTHER_USER = AuthenticatedPrincipal(
    user_id="22222222-2222-4222-8222-22222222bbbb",
    email="other@example.org",
    role="user",
    raw_claims={},
)
REVIEWER = AuthenticatedPrincipal(
    user_id="33333333-3333-4333-8333-33333333cccc",
    email="reviewer@example.org",
    role="reviewer",
    raw_claims={},
)
ADMIN = AuthenticatedPrincipal(
    user_id="44444444-4444-4444-8444-44444444dddd",
    email="admin@example.org",
    role="admin",
    raw_claims={},
)


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await seed_categories(session)
        session.add_all(
            [
                User(id=ORG_USER.user_id, email=ORG_USER.email, role="user"),
                User(id=OTHER_USER.user_id, email=OTHER_USER.email, role="user"),
                User(id=REVIEWER.user_id, email=REVIEWER.email, role="reviewer"),
                User(id=ADMIN.user_id, email=ADMIN.email, role="admin"),
            ]
        )
        await session.commit()
        yield session
    await engine.dispose()


def _make_app(db_session: AsyncSession, principal: AuthenticatedPrincipal):
    app = create_app()

    async def override_db():
        yield db_session

    async def override_user():
        return principal

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return app


async def test_organizer_submission_requires_confirmed_email(db_session: AsyncSession):
    app = _make_app(db_session, UNCONFIRMED_ORG_USER)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/organizer/submissions",
            json={
                "organization_name": "Unconfirmed Org",
                "title": "Blocked Hackathon 2027",
                "official_url": "https://unconfirmed.example.org/hack",
            },
        )
        assert resp.status_code == 403
        assert "confirmation" in resp.json()["detail"].lower()


async def test_organizer_submission_untrusted_intake_ssrf_rbac_and_identity_separation(
    db_session: AsyncSession,
):
    org_app = _make_app(db_session, ORG_USER)
    async with AsyncClient(transport=ASGITransport(app=org_app), base_url="http://test") as client:
        # 1. SSRF URLs rejected
        bad_url = await client.post(
            "/api/v1/organizer/submissions",
            json={
                "organization_name": "Test Org",
                "title": "Evil SSRF Hack",
                "official_url": "http://127.0.0.1:8000/secret",
            },
        )
        assert bad_url.status_code == 422

        # 2. Invalid BCP 47 tag rejected
        bad_lang = await client.post(
            "/api/v1/organizer/submissions",
            json={
                "organization_name": "Test Org",
                "title": "Bad Lang Hack",
                "official_url": "https://example.org/hack",
                "source_language_tag": "123",
            },
        )
        assert bad_lang.status_code == 422

        # 3. Valid submission enters untrusted intake (no publish!)
        created = await client.post(
            "/api/v1/organizer/submissions",
            json={
                "organization_name": "Global Innovation Lab",
                "official_domain": "innovation.example.org",
                "title": "Global AI Hackathon 2027",
                "summary": "Open international sprint.",
                "official_url": "https://innovation.example.org/hack2027?utm_source=twitter",
                "category_slugs": ["hackathon"],
                "country_code": "US",
                "original_deadline_text": "Rolling until filled",
            },
        )
        assert created.status_code == 201
        sub = created.json()
        assert sub["status"] == "submitted"
        assert sub["converted_candidate_id"] is None
        assert "utm_source" not in sub["canonical_url"]
        sub_id = sub["id"]
        acct_id = sub["organizer_account_id"]

    # 4. Cross-user isolation: OTHER_USER cannot read ORG_USER's submission
    other_app = _make_app(db_session, OTHER_USER)
    async with AsyncClient(
        transport=ASGITransport(app=other_app), base_url="http://test"
    ) as client:
        assert (await client.get(f"/api/v1/organizer/submissions/{sub_id}")).status_code == 403
        assert (await client.get("/api/v1/organizer/submissions")).json() == []
        # Non-reviewer cannot convert
        assert (
            await client.post(f"/api/v1/admin/organizers/submissions/{sub_id}/convert")
        ).status_code == 403

    # 5. Admin verifies organizer identity — STILL must NOT publish any opportunity!
    admin_app = _make_app(db_session, ADMIN)
    async with AsyncClient(
        transport=ASGITransport(app=admin_app), base_url="http://test"
    ) as client:
        verified_acct = await client.post(
            f"/api/v1/admin/organizers/{acct_id}/verify",
            json={
                "identity_status": "manually_verified",
                "verification_note": "Confirmed official domain ownership.",
            },
        )
        assert verified_acct.status_code == 200
        assert verified_acct.json()["identity_status"] == "manually_verified"

    # 6. Reviewer converts submission -> staged OpportunityCandidate ONLY (is_published=False)
    rev_app = _make_app(db_session, REVIEWER)
    async with AsyncClient(transport=ASGITransport(app=rev_app), base_url="http://test") as client:
        conv = await client.post(f"/api/v1/admin/organizers/submissions/{sub_id}/convert")
        assert conv.status_code == 200
        assert conv.json()["status"] == "converted_to_candidate"
        cand_id = conv.json()["converted_candidate_id"]
        assert cand_id is not None

        cand = await db_session.get(OpportunityCandidate, cand_id)
        assert cand is not None
        assert cand.is_published is False
        assert cand.status == "pending_review"
        assert cand.raw_metadata_json["organizer_identity_status"] == "manually_verified"
        assert cand.raw_metadata_json["language_is_compatibility_default"] is True

        # Public search MUST NOT expose the staged submission
        pub_search = await client.get("/api/v1/search", params={"q": "Global AI Hackathon 2027"})
        assert pub_search.status_code == 200
        assert pub_search.json()["total"] == 0

    # 7. Audit trail recorded for submission, identity update, and conversion
    actions = set((await db_session.scalars(select(AuditLog.action))).all())
    assert "organizer.submission_created" in actions
    assert "organizer.identity_updated" in actions
    assert "organizer.submission_converted" in actions


async def test_phase8_security_headers_and_duplicate_submission_guard(
    db_session: AsyncSession,
):
    from opportunityos.modules.organizers import router as org_router

    org_router._local_submission_limiter._state.clear()
    org_app = _make_app(db_session, ORG_USER)
    async with AsyncClient(transport=ASGITransport(app=org_app), base_url="http://test") as client:
        # Security headers present on responses
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "DENY"
        assert health.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "permissions-policy" in health.headers

        payload = {
            "organization_name": "Dup Test Org",
            "title": "Unique Hackathon 2027",
            "official_url": "https://duptest.example.org/hack",
        }
        first = await client.post("/api/v1/organizer/submissions", json=payload)
        assert first.status_code == 201

        # Exact duplicate open submission rejected with 409 Conflict
        dup = await client.post("/api/v1/organizer/submissions", json=payload)
        assert dup.status_code == 409
