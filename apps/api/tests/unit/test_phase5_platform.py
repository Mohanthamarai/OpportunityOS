from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import (
    ApplicationStatusHistory,
    Category,
    Notification,
    Opportunity,
    ReminderSchedule,
    User,
    UserTrackedOpportunity,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.platform.router import create_notification_idempotent

USER_A = AuthenticatedPrincipal(
    user_id="11111111-1111-4111-8111-1111111111aa",
    email="alice@example.org",
    role="user",
    raw_claims={},
)
USER_B = AuthenticatedPrincipal(
    user_id="22222222-2222-4222-8222-2222222222bb",
    email="bob@example.org",
    role="user",
    raw_claims={},
)


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_categories(session)
        yield session

    await engine.dispose()


def _make_app(db_session: AsyncSession, principal: AuthenticatedPrincipal | None):
    app = create_app()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    if principal is not None:

        async def override_user():
            return principal

        app.dependency_overrides[get_current_user] = override_user

    return app


async def _get_category(db_session: AsyncSession, slug: str) -> Category:
    cat = await db_session.scalar(select(Category).where(Category.slug == slug))
    assert cat is not None
    return cat


async def _seed_opportunity(
    db_session: AsyncSession,
    *,
    category_slug: str = "hackathon",
    slug: str,
    title: str,
    summary: str | None = None,
    description: str | None = None,
    eligibility_summary: str | None = None,
    format_: str = "online",
    country_code: str | None = None,
    is_global: bool = True,
    deadline_at: datetime | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    timezone_hint: str | None = None,
    reward_amount: int | None = None,
    reward_summary: str | None = None,
    fee_amount=None,
    fee_currency: str | None = None,
    verification_status: str = "verified",
    lifecycle_status: str = "open",
    is_published: bool = True,
    published_at: datetime | None = None,
) -> Opportunity:
    cat = await _get_category(db_session, category_slug)
    opp = Opportunity(
        category_id=cat.id,
        canonical_slug=slug,
        title=title,
        summary=summary,
        description=description,
        eligibility_summary=eligibility_summary,
        format=format_,
        country_code=country_code,
        is_global=is_global,
        deadline_at=deadline_at,
        starts_at=starts_at,
        ends_at=ends_at,
        timezone_hint=timezone_hint,
        reward_amount=reward_amount,
        reward_summary=reward_summary,
        fee_amount=fee_amount,
        fee_currency=fee_currency,
        verification_status=verification_status,
        lifecycle_status=lifecycle_status,
        is_published=is_published,
        published_at=published_at,
        official_url=f"https://example.org/{slug}",
    )
    db_session.add(opp)
    await db_session.commit()
    await db_session.refresh(opp)
    return opp


# ---------------------------------------------------------------------------
# 1. Profile creation/editing, incomplete profiles allowed, auth required
# ---------------------------------------------------------------------------


async def test_profile_auth_required_and_incomplete_profile_crud(db_session: AsyncSession):
    # Unauthenticated requests must receive 401
    unauth_app = _make_app(db_session, principal=None)
    async with AsyncClient(
        transport=ASGITransport(app=unauth_app), base_url="http://test"
    ) as client:
        assert (await client.get("/api/v1/me/profile")).status_code == 401
        assert (await client.put("/api/v1/me/profile", json={})).status_code == 401

    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        # Empty profile initially
        get_empty = await client.get("/api/v1/me/profile")
        assert get_empty.status_code == 200
        assert get_empty.json()["is_complete"] is False
        assert get_empty.json()["user_id"] == USER_A.user_id

        # Incomplete profile allowed (only display_name set)
        put_partial = await client.put(
            "/api/v1/me/profile",
            json={"display_name": "Alice", "timezone": "Asia/Kolkata"},
        )
        assert put_partial.status_code == 200
        data = put_partial.json()
        assert data["display_name"] == "Alice"
        assert data["timezone"] == "Asia/Kolkata"
        assert data["persona"] is None
        assert data["is_complete"] is False

        # Updating profile with persona/country/skills marks it complete
        put_full = await client.put(
            "/api/v1/me/profile",
            json={
                "display_name": "Alice Dev",
                "persona": "student",
                "country_code": "in",
                "education_level": "undergraduate",
                "skills": ["python", "fastapi"],
                "interests": ["climate", "ai"],
                "preferred_categories": ["hackathon", "scholarship"],
                "preferred_formats": ["online"],
                "timezone": "Asia/Kolkata",
            },
        )
        assert put_full.status_code == 200
        full = put_full.json()
        assert full["country_code"] == "IN"
        assert full["is_complete"] is True
        assert full["skills"] == ["python", "fastapi"]

    # Cross-user isolation: User B does not see User A's profile
    app_b = _make_app(db_session, principal=USER_B)
    async with AsyncClient(transport=ASGITransport(app=app_b), base_url="http://test") as client:
        get_b = await client.get("/api/v1/me/profile")
        assert get_b.status_code == 200
        assert get_b.json()["user_id"] == USER_B.user_id
        assert get_b.json()["display_name"] is None
        assert get_b.json()["is_complete"] is False


# ---------------------------------------------------------------------------
# 2. Public discovery search, combined filters, sorting, pagination, hidden
# ---------------------------------------------------------------------------


async def test_public_discovery_search_filters_sorting_and_pagination(db_session: AsyncSession):
    now = datetime(2027, 1, 15, 12, 0, tzinfo=UTC)

    await _seed_opportunity(
        db_session,
        category_slug="hackathon",
        slug="alpha-free-hack",
        title="Alpha Climate Hackathon",
        summary="Free to enter online climate hackathon with cash prizes.",
        format_="online",
        country_code="US",
        is_global=True,
        deadline_at=now + timedelta(days=30),
        reward_amount=10000,
        reward_summary="$10,000 prize pool",
        fee_amount=0,
        published_at=now - timedelta(days=1),
    )
    await _seed_opportunity(
        db_session,
        category_slug="hackathon",
        slug="beta-soon-hack",
        title="Beta AI Hackathon",
        summary="Global AI sprint with no entry fee.",
        format_="online",
        country_code="IN",
        is_global=True,
        deadline_at=now + timedelta(days=5),
        reward_summary=None,
        published_at=now - timedelta(days=10),
    )
    await _seed_opportunity(
        db_session,
        category_slug="scholarship",
        slug="gamma-scholarship",
        title="Gamma Research Scholarship",
        summary="Tuition-free graduate scholarship.",
        description="Paid registration is not required; tuition-free award.",
        format_="in_person",
        country_code="DE",
        is_global=False,
        deadline_at=None,  # unknown deadline must sort last on deadline sort
        reward_amount=5000,
        published_at=now - timedelta(days=3),
    )
    await _seed_opportunity(
        db_session,
        category_slug="hackathon",
        slug="hidden-unpublished-hack",
        title="Hidden Unpublished Climate Hackathon",
        summary="Free to enter climate hackathon.",
        verification_status="pending_review",
        is_published=False,
    )

    app = _make_app(db_session, principal=None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Unpublished hidden in list & search
        all_resp = await client.get("/api/v1/opportunities")
        assert all_resp.status_code == 200
        assert all_resp.json()["total"] == 3
        slugs = {item["canonical_slug"] for item in all_resp.json()["items"]}
        assert "hidden-unpublished-hack" not in slugs

        # Keyword search + category + format + is_free + has_funding
        search_resp = await client.get(
            "/api/v1/search",
            params={
                "q": "climate",
                "category": "hackathon",
                "format": "online",
                "is_free": True,
                "has_funding": True,
            },
        )
        assert search_resp.status_code == 200
        assert search_resp.json()["total"] == 1
        assert search_resp.json()["items"][0]["canonical_slug"] == "alpha-free-hack"

        # deadline_before excludes NULL deadlines and later deadlines
        dl_resp = await client.get(
            "/api/v1/opportunities",
            params={"deadline_before": (now + timedelta(days=10)).isoformat()},
        )
        assert dl_resp.status_code == 200
        assert [i["canonical_slug"] for i in dl_resp.json()["items"]] == ["beta-soon-hack"]

        # Sort by deadline puts soonest first, NULL last
        sort_dl = await client.get("/api/v1/opportunities", params={"sort": "deadline"})
        assert sort_dl.status_code == 200
        assert [i["canonical_slug"] for i in sort_dl.json()["items"]] == [
            "beta-soon-hack",
            "alpha-free-hack",
            "gamma-scholarship",
        ]

        # Sort by recent puts newest published_at first
        sort_recent = await client.get("/api/v1/opportunities", params={"sort": "recent"})
        assert sort_recent.status_code == 200
        assert [i["canonical_slug"] for i in sort_recent.json()["items"]] == [
            "alpha-free-hack",
            "gamma-scholarship",
            "beta-soon-hack",
        ]

        # Sort by relevance works cleanly
        sort_rel = await client.get("/api/v1/search", params={"q": "sprint", "sort": "relevance"})
        assert sort_rel.status_code == 200
        assert sort_rel.json()["total"] == 1
        assert sort_rel.json()["items"][0]["canonical_slug"] == "beta-soon-hack"

        # Pagination
        page1 = await client.get(
            "/api/v1/opportunities", params={"sort": "deadline", "limit": 2, "offset": 0}
        )
        page2 = await client.get(
            "/api/v1/opportunities", params={"sort": "deadline", "limit": 2, "offset": 2}
        )
        assert page1.status_code == 200
        assert page2.status_code == 200
        assert page1.json()["total"] == 3
        assert len(page1.json()["items"]) == 2
        assert len(page2.json()["items"]) == 1
        assert page2.json()["items"][0]["canonical_slug"] == "gamma-scholarship"


# ---------------------------------------------------------------------------
# 3. Saved opportunities (idempotent, no duplicates, unpublished rejected)
# ---------------------------------------------------------------------------


async def test_saved_opportunities_idempotent_and_rejects_unpublished(db_session: AsyncSession):
    pub = await _seed_opportunity(db_session, slug="pub-saved", title="Published Opp")
    hidden = await _seed_opportunity(
        db_session,
        slug="unpub-saved",
        title="Unpublished Opp",
        verification_status="pending_review",
        is_published=False,
    )

    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        # Reject unpublished
        rej = await client.post("/api/v1/me/saved", json={"opportunity_id": hidden.id})
        assert rej.status_code == 404

        # First save
        s1 = await client.post(
            "/api/v1/me/saved", json={"opportunity_id": pub.id, "personal_note": "Check rubric"}
        )
        assert s1.status_code == 201
        id1 = s1.json()["id"]

        # Duplicate save is idempotent (same row id, no duplicate)
        s2 = await client.post("/api/v1/me/saved", json={"opportunity_id": pub.id})
        assert s2.status_code == 201
        assert s2.json()["id"] == id1

        listed = await client.get("/api/v1/me/saved")
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        assert listed.json()[0]["personal_note"] == "Check rubric"

        # Unsave then idempotent second unsave
        d1 = await client.delete(f"/api/v1/me/saved/{pub.id}")
        assert d1.status_code == 200
        assert d1.json()["removed"] is True

        d2 = await client.delete(f"/api/v1/me/saved/{pub.id}")
        assert d2.status_code == 200
        assert d2.json()["removed"] is False

        assert (await client.get("/api/v1/me/saved")).json() == []

    # Verify DB has only 1 tracked row (reactivated/soft-removed, never duplicated)
    rows = (
        await db_session.scalars(
            select(UserTrackedOpportunity).where(UserTrackedOpportunity.user_id == USER_A.user_id)
        )
    ).all()
    assert len(rows) == 1
    assert rows[0].is_active is False


# ---------------------------------------------------------------------------
# 4. Collections ownership isolation
# ---------------------------------------------------------------------------


async def test_collections_ownership_isolation(db_session: AsyncSession):
    pub = await _seed_opportunity(db_session, slug="col-pub", title="Collection Opp")
    hidden = await _seed_opportunity(
        db_session,
        slug="col-hidden",
        title="Hidden Opp",
        verification_status="pending_review",
        is_published=False,
    )

    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        c = await client.post(
            "/api/v1/me/collections",
            json={"name": "Fall 2027", "description": "Priority applications"},
        )
        assert c.status_code == 201
        col_id = c.json()["id"]

        # Duplicate collection name rejected
        dup = await client.post("/api/v1/me/collections", json={"name": "Fall 2027"})
        assert dup.status_code == 409

        # Unpublished item rejected
        bad_item = await client.post(
            f"/api/v1/me/collections/{col_id}/items", json={"opportunity_id": hidden.id}
        )
        assert bad_item.status_code == 404

        # Valid item added idempotently
        add1 = await client.post(
            f"/api/v1/me/collections/{col_id}/items", json={"opportunity_id": pub.id}
        )
        assert add1.status_code == 201
        add2 = await client.post(
            f"/api/v1/me/collections/{col_id}/items", json={"opportunity_id": pub.id}
        )
        assert add2.status_code == 201
        assert add2.json()["id"] == add1.json()["id"]

    # User B cannot see, modify, or delete User A's collection or items
    app_b = _make_app(db_session, principal=USER_B)
    async with AsyncClient(transport=ASGITransport(app=app_b), base_url="http://test") as client:
        list_b = await client.get("/api/v1/me/collections")
        assert list_b.status_code == 200
        assert list_b.json() == []

        add_b = await client.post(
            f"/api/v1/me/collections/{col_id}/items", json={"opportunity_id": pub.id}
        )
        assert add_b.status_code in {403, 404}

        rm_item_b = await client.delete(f"/api/v1/me/collections/{col_id}/items/{pub.id}")
        assert rm_item_b.status_code in {403, 404}

        del_b = await client.delete(f"/api/v1/me/collections/{col_id}")
        assert del_b.status_code in {403, 404}

    # User A can still remove item and delete collection
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        assert (
            await client.delete(f"/api/v1/me/collections/{col_id}/items/{pub.id}")
        ).status_code == 200
        assert (await client.delete(f"/api/v1/me/collections/{col_id}")).status_code == 200


# ---------------------------------------------------------------------------
# 5. Saved searches CRUD + cross-user isolation
# ---------------------------------------------------------------------------


async def test_saved_searches_crud_and_isolation(db_session: AsyncSession):
    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        created = await client.post(
            "/api/v1/me/saved-searches",
            json={
                "name": "AI Hackathons",
                "filter_query": {"category": "hackathon", "q": "ai"},
                "notify_frequency": "weekly",
            },
        )
        assert created.status_code == 201
        search_id = created.json()["id"]
        assert created.json()["notify_frequency"] == "weekly"

        patched = await client.patch(
            f"/api/v1/me/saved-searches/{search_id}",
            json={"name": "Climate & AI Hackathons", "notify_frequency": "daily"},
        )
        assert patched.status_code == 200
        assert patched.json()["name"] == "Climate & AI Hackathons"
        assert patched.json()["notify_frequency"] == "daily"

    app_b = _make_app(db_session, principal=USER_B)
    async with AsyncClient(transport=ASGITransport(app=app_b), base_url="http://test") as client:
        assert (await client.get("/api/v1/me/saved-searches")).json() == []
        assert (
            await client.patch(f"/api/v1/me/saved-searches/{search_id}", json={"name": "Hijacked"})
        ).status_code in {403, 404}
        assert (await client.delete(f"/api/v1/me/saved-searches/{search_id}")).status_code in {
            403,
            404,
        }

    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        deleted = await client.delete(f"/api/v1/me/saved-searches/{search_id}")
        assert deleted.status_code == 200
        assert deleted.json()["removed"] is True
        assert (await client.get("/api/v1/me/saved-searches")).json() == []


# ---------------------------------------------------------------------------
# 6. Deterministic recommendations
# ---------------------------------------------------------------------------


async def test_recommendations_explain_reasons_and_exclude_conflicts(db_session: AsyncSession):
    await _seed_opportunity(
        db_session,
        category_slug="hackathon",
        slug="rec-match",
        title="Global Python Climate Hackathon",
        summary="Online hackathon for undergraduate students interested in climate and python.",
        eligibility_summary="Open to undergraduate students worldwide.",
        format_="online",
        is_global=True,
        lifecycle_status="open",
    )
    await _seed_opportunity(
        db_session,
        category_slug="fellowship",
        slug="rec-unknown",
        title="Open Data Fellowship",
        summary="Remote fellowship program.",
        eligibility_summary=None,  # Unknown eligibility MUST be labeled `unknown`
        format_="online",
        is_global=False,
        lifecycle_status="open",
    )
    await _seed_opportunity(
        db_session,
        category_slug="scholarship",
        slug="rec-conflict-edu",
        title="PhD Only Quantum Scholarship",
        summary="Funding for doctoral fellows.",
        eligibility_summary="PhD students only.",
        format_="online",
        is_global=True,
        lifecycle_status="open",
    )
    from opportunityos.db.models import OpportunityEligibilityCountry

    de_grant = await _seed_opportunity(
        db_session,
        category_slug="grant",
        slug="rec-conflict-geo",
        title="DE Citizens Only Grant",
        summary="National innovation grant.",
        eligibility_summary="Only open to citizens of Germany.",
        format_="online",
        country_code="DE",
        is_global=False,
        lifecycle_status="open",
    )
    db_session.add(
        OpportunityEligibilityCountry(
            opportunity_id=de_grant.id,
            country_code="DE",
            rule_type="included",
        )
    )
    await db_session.commit()
    await _seed_opportunity(
        db_session,
        category_slug="hackathon",
        slug="rec-closed",
        title="Closed Climate Hackathon",
        summary="Past event.",
        eligibility_summary="Open to undergraduate students.",
        format_="online",
        is_global=True,
        lifecycle_status="closed",
    )

    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        await client.put(
            "/api/v1/me/profile",
            json={
                "persona": "student",
                "country_code": "IN",
                "education_level": "undergraduate",
                "skills": ["python"],
                "interests": ["climate"],
                "preferred_categories": ["hackathon"],
                "preferred_formats": ["online"],
            },
        )
        await client.post(
            "/api/v1/me/saved-searches",
            json={"name": "Climate Search", "filter_query": {"q": "climate"}},
        )

        resp = await client.get("/api/v1/me/recommendations")
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["profile_complete"] is True
        items_by_slug = {item["opportunity"]["canonical_slug"]: item for item in payload["items"]}

        # Conflicting and closed opps must NEVER be recommended
        assert "rec-conflict-edu" not in items_by_slug
        assert "rec-conflict-geo" not in items_by_slug
        assert "rec-closed" not in items_by_slug

        # Strong match ranks first with compatible status & clear reasons
        top = payload["items"][0]
        assert top["opportunity"]["canonical_slug"] == "rec-match"
        assert top["eligibility_status"] == "compatible"
        assert any("preferred category" in r.lower() for r in top["reasons"])
        assert any("climate search" in r.lower() for r in top["reasons"])

        # Missing eligibility explicitly marked `unknown`
        unknown_item = items_by_slug["rec-unknown"]
        assert unknown_item["eligibility_status"] == "unknown"
        assert len(unknown_item["reasons"]) >= 1


# ---------------------------------------------------------------------------
# 7. Application tracker CRUD, status history, soft-remove, isolation
# ---------------------------------------------------------------------------


async def test_application_tracker_history_soft_remove_and_isolation(db_session: AsyncSession):
    opp = await _seed_opportunity(db_session, slug="app-opp", title="Tracked Fellowship")

    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        created = await client.post(
            "/api/v1/me/applications",
            json={
                "opportunity_id": opp.id,
                "track_status": "interested",
                "personal_note": "Strong fit",
            },
        )
        assert created.status_code == 201
        tracked_id = created.json()["id"]
        assert created.json()["external_confirmation"] is False

        p1 = await client.patch(
            f"/api/v1/me/applications/{tracked_id}",
            json={"track_status": "preparing", "status_note": "Drafting SOP"},
        )
        assert p1.status_code == 200
        assert p1.json()["track_status"] == "preparing"

        p2 = await client.patch(
            f"/api/v1/me/applications/{tracked_id}",
            json={"track_status": "submitted", "status_note": "Submitted via portal"},
        )
        assert p2.status_code == 200
        assert p2.json()["track_status"] == "submitted"
        assert p2.json()["external_confirmation"] is False

        hist = await client.get(f"/api/v1/me/applications/{tracked_id}/history")
        assert hist.status_code == 200
        transitions = [(h["from_status"], h["to_status"]) for h in hist.json()]
        assert transitions == [
            (None, "interested"),
            ("interested", "preparing"),
            ("preparing", "submitted"),
        ]

    # User B cannot access User A's application or history
    app_b = _make_app(db_session, principal=USER_B)
    async with AsyncClient(transport=ASGITransport(app=app_b), base_url="http://test") as client:
        assert (await client.get("/api/v1/me/applications")).json() == []
        assert (
            await client.patch(
                f"/api/v1/me/applications/{tracked_id}", json={"track_status": "withdrawn"}
            )
        ).status_code in {403, 404}
        assert (await client.get(f"/api/v1/me/applications/{tracked_id}/history")).status_code in {
            403,
            404,
        }
        assert (await client.delete(f"/api/v1/me/applications/{tracked_id}")).status_code in {
            403,
            404,
        }

    # Soft-remove hides from active list while preserving ApplicationStatusHistory
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        rm = await client.delete(f"/api/v1/me/applications/{tracked_id}")
        assert rm.status_code == 200
        assert rm.json()["removed"] is True
        assert (await client.get("/api/v1/me/applications")).json() == []

    tracked_row = await db_session.get(UserTrackedOpportunity, tracked_id)
    assert tracked_row is not None
    assert tracked_row.is_active is False

    history_rows = (
        await db_session.scalars(
            select(ApplicationStatusHistory).where(
                ApplicationStatusHistory.tracked_id == tracked_id
            )
        )
    ).all()
    assert len(history_rows) == 3


# ---------------------------------------------------------------------------
# 8. Notifications creation, read toggle, deduplication, preferences CRUD
# ---------------------------------------------------------------------------


async def test_notifications_dedup_read_toggle_and_preferences(db_session: AsyncSession):
    db_session.add_all(
        [
            User(id=USER_A.user_id, email=USER_A.email or "a@example.org", role="user"),
            User(id=USER_B.user_id, email=USER_B.email or "b@example.org", role="user"),
        ]
    )
    await db_session.flush()

    n1, created1 = await create_notification_idempotent(
        db_session,
        user_id=USER_A.user_id,
        notification_type="deadline_upcoming",
        title="Deadline in 3 days",
        body="Global Hack closes soon.",
        dedup_key="deadline:opp1:3d",
    )
    n2, created2 = await create_notification_idempotent(
        db_session,
        user_id=USER_A.user_id,
        notification_type="deadline_upcoming",
        title="Deadline in 3 days (dup)",
        body="Should be deduplicated.",
        dedup_key="deadline:opp1:3d",
    )
    # Same dedup_key for a different user MUST succeed
    nb, created_b = await create_notification_idempotent(
        db_session,
        user_id=USER_B.user_id,
        notification_type="deadline_upcoming",
        title="Deadline in 3 days",
        body="User B notification.",
        dedup_key="deadline:opp1:3d",
    )
    await db_session.commit()

    assert created1 is True
    assert created2 is False
    assert n2.id == n1.id
    assert created_b is True
    assert nb.id != n1.id

    # Verify DB count
    a_rows = (
        await db_session.scalars(select(Notification).where(Notification.user_id == USER_A.user_id))
    ).all()
    assert len(a_rows) == 1

    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        listed = await client.get("/api/v1/me/notifications")
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        assert listed.json()["unread_count"] == 1
        assert listed.json()["items"][0]["is_read"] is False

        # Mark read
        read_resp = await client.post(f"/api/v1/me/notifications/{n1.id}/read")
        assert read_resp.status_code == 200
        assert read_resp.json()["is_read"] is True

        unread = await client.get("/api/v1/me/notifications", params={"unread_only": True})
        assert unread.status_code == 200
        assert unread.json()["total"] == 0
        assert unread.json()["unread_count"] == 0

        # Preferences default & update
        pref_def = await client.get("/api/v1/me/notification-preferences")
        assert pref_def.status_code == 200
        assert pref_def.json()["in_app_enabled"] is True
        assert pref_def.json()["reminder_days_before"] == 3

        pref_put = await client.put(
            "/api/v1/me/notification-preferences",
            json={
                "in_app_enabled": True,
                "saved_search_alerts": False,
                "deadline_reminders": True,
                "reminder_days_before": 7,
            },
        )
        assert pref_put.status_code == 200
        assert pref_put.json()["saved_search_alerts"] is False
        assert pref_put.json()["reminder_days_before"] == 7

    # User B cannot mark User A's notification read
    app_b = _make_app(db_session, principal=USER_B)
    async with AsyncClient(transport=ASGITransport(app=app_b), base_url="http://test") as client:
        assert (await client.post(f"/api/v1/me/notifications/{n1.id}/read")).status_code in {
            403,
            404,
        }


# ---------------------------------------------------------------------------
# 9. Calendar: organizer dates + personal reminders, NEVER fabricates NULL dates
# ---------------------------------------------------------------------------


async def test_calendar_real_dates_and_no_fabricated_nulls(db_session: AsyncSession):
    opp_dated = await _seed_opportunity(
        db_session,
        slug="cal-dated",
        title="Dated Summit",
        deadline_at=datetime(2027, 3, 10, 23, 59, tzinfo=UTC),
        starts_at=datetime(2027, 3, 20, 9, 0, tzinfo=UTC),
        ends_at=datetime(2027, 3, 22, 18, 0, tzinfo=UTC),
        timezone_hint="Europe/Berlin",
    )
    opp_null_dates = await _seed_opportunity(
        db_session,
        slug="cal-null",
        title="Undated Fellowship",
        deadline_at=None,
        starts_at=None,
        ends_at=None,
    )

    app_a = _make_app(db_session, principal=USER_A)
    async with AsyncClient(transport=ASGITransport(app=app_a), base_url="http://test") as client:
        # Track both opportunities; add personal deadline only on opp_dated
        await client.post(
            "/api/v1/me/applications",
            json={
                "opportunity_id": opp_dated.id,
                "track_status": "preparing",
                "personal_deadline_at": "2027-03-08T12:00:00Z",
            },
        )
        await client.post(
            "/api/v1/me/applications",
            json={"opportunity_id": opp_null_dates.id, "track_status": "interested"},
        )

        # Add one scheduled reminder in March and one cancelled reminder
        db_session.add_all(
            [
                ReminderSchedule(
                    user_id=USER_A.user_id,
                    opportunity_id=opp_dated.id,
                    title="Submit draft review",
                    remind_at=datetime(2027, 3, 5, 10, 0, tzinfo=UTC),
                    timezone_hint="America/New_York",
                    status="scheduled",
                ),
                ReminderSchedule(
                    user_id=USER_A.user_id,
                    opportunity_id=opp_dated.id,
                    title="Cancelled reminder",
                    remind_at=datetime(2027, 3, 6, 10, 0, tzinfo=UTC),
                    timezone_hint="UTC",
                    status="cancelled",
                ),
            ]
        )
        await db_session.commit()

        cal = await client.get("/api/v1/me/calendar", params={"month": "2027-03"})
        assert cal.status_code == 200
        events = cal.json()["items"]
        assert len(events) == 5

        by_type = {e["event_type"]: e for e in events}
        assert set(by_type.keys()) == {
            "reminder",
            "personal_deadline",
            "deadline",
            "starts_at",
            "ends_at",
        }
        assert by_type["deadline"]["event_source"] == "organizer"
        assert by_type["deadline"]["timezone_hint"] == "Europe/Berlin"
        assert by_type["personal_deadline"]["event_source"] == "personal"
        assert by_type["reminder"]["event_source"] == "personal"
        assert by_type["reminder"]["timezone_hint"] == "America/New_York"

        # Verify NO events fabricated for opp_null_dates and cancelled reminder excluded
        assert all(e["opportunity_id"] != opp_null_dates.id for e in events)
        assert all("Cancelled reminder" not in e["title"] for e in events)

        # Empty month returns 0 events
        empty_cal = await client.get("/api/v1/me/calendar", params={"month": "2027-08"})
        assert empty_cal.status_code == 200
        assert empty_cal.json()["total"] == 0
        assert empty_cal.json()["items"] == []
