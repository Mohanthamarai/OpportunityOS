from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import (
    Category,
    Notification,
    NotificationPreference,
    Opportunity,
    SavedSearch,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.platform.notifications_service import (
    dispatch_due_reminders,
    dispatch_upcoming_deadline_notifications,
    notify_opportunity_change,
    notify_saved_search_matches,
)

USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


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


async def test_saved_and_tracked_persist_after_withdraw_and_unpublish(db_session: AsyncSession):
    cat = await db_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None

    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="later-withdrawn-scholarship",
        title="Global Scholarship 2027",
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
        deadline_at=datetime.now(UTC) + timedelta(days=2),
    )
    db_session.add(opp)
    await db_session.commit()

    app = create_app()
    current_user = {"id": USER_A, "email": "a@example.org"}

    async def override_db():
        yield db_session

    async def override_user():
        return AuthenticatedPrincipal(
            user_id=current_user["id"],
            email=current_user["email"],
            role="user",
            raw_claims={},
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_settings] = lambda: Settings()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Save & add to collection while published
        s = await client.post(
            "/api/v1/me/saved",
            json={"opportunity_id": opp.id, "personal_note": "Submit transcript"},
        )
        assert s.status_code == 201
        col = await client.post("/api/v1/me/collections", json={"name": "Shortlist"})
        assert col.status_code == 201
        col_id = col.json()["id"]
        ci = await client.post(
            f"/api/v1/me/collections/{col_id}/items",
            json={"opportunity_id": opp.id},
        )
        assert ci.status_code == 201

        # Later withdrawn & unpublished
        opp.is_published = False
        opp.lifecycle_status = "withdrawn"
        await db_session.commit()

        # Public endpoint MUST hide it
        pub = await client.get("/api/v1/opportunities")
        assert pub.status_code == 200 and pub.json()["total"] == 0

        # User A's existing saved, collection, and tracked records MUST remain visible
        saved = await client.get("/api/v1/me/saved")
        assert saved.status_code == 200
        assert len(saved.json()) == 1
        assert saved.json()[0]["is_available"] is False
        assert saved.json()[0]["personal_note"] == "Submit transcript"
        assert saved.json()[0]["opportunity"]["lifecycle_status"] == "withdrawn"

        cols = await client.get("/api/v1/me/collections")
        assert cols.status_code == 200
        assert cols.json()[0]["item_count"] == 1
        assert cols.json()[0]["items"][0]["is_available"] is False

        apps = await client.get("/api/v1/me/applications")
        assert apps.status_code == 200
        assert len(apps.json()) == 1
        assert apps.json()[0]["is_available"] is False

        # User B CANNOT newly save or track the unpublished/withdrawn opportunity
        current_user["id"] = USER_B
        current_user["email"] = "b@example.org"
        assert (
            await client.post("/api/v1/me/saved", json={"opportunity_id": opp.id})
        ).status_code == 404
        assert (
            await client.post("/api/v1/me/applications", json={"opportunity_id": opp.id})
        ).status_code == 404


async def test_reminders_crud_and_notification_dispatch_flows(db_session: AsyncSession):
    cat = await db_session.scalar(select(Category).where(Category.slug == "hackathon"))
    assert cat is not None
    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="notify-hack-2027",
        title="AI Builder Hackathon",
        format="online",
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
        deadline_at=datetime.now(UTC) + timedelta(days=2),
    )
    db_session.add(opp)
    await db_session.commit()

    app = create_app()
    current_user = {"id": USER_A, "email": "a@example.org"}

    async def override_db():
        yield db_session

    async def override_user():
        return AuthenticatedPrincipal(
            user_id=current_user["id"],
            email=current_user["email"],
            role="user",
            raw_claims={},
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_settings] = lambda: Settings()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Track opp & create due reminder
        assert (
            await client.post("/api/v1/me/applications", json={"opportunity_id": opp.id})
        ).status_code == 201
        past = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        rem = await client.post(
            "/api/v1/me/reminders",
            json={
                "title": "Submit deck",
                "remind_at": past,
                "timezone_hint": "Asia/Kolkata",
                "opportunity_id": opp.id,
            },
        )
        assert rem.status_code == 201
        rem_id = rem.json()["id"]

        # Cross-user isolation on reminder
        current_user["id"] = USER_B
        current_user["email"] = "b@example.org"
        assert (
            await client.patch(f"/api/v1/me/reminders/{rem_id}", json={"title": "Hacked"})
        ).status_code == 404
        assert (await client.delete(f"/api/v1/me/reminders/{rem_id}")).status_code == 404

        # Saved search for User A
        db_session.add(
            SavedSearch(
                user_id=USER_A,
                name="Online Hacks",
                filter_query={"q": "Builder", "category": "hackathon", "format": "online"},
                notify_frequency="daily",
            )
        )
        await db_session.commit()

        # Dispatch all notification flows twice -> idempotent deduplication
        assert await dispatch_due_reminders(db_session) == 1
        assert await dispatch_due_reminders(db_session) == 0

        assert await dispatch_upcoming_deadline_notifications(db_session) == 1
        assert await dispatch_upcoming_deadline_notifications(db_session) == 0

        assert await notify_saved_search_matches(db_session, opp.id) == 1
        assert await notify_saved_search_matches(db_session, opp.id) == 0

        assert (
            await notify_opportunity_change(
                db_session,
                opportunity_id=opp.id,
                notification_type="deadline_changed",
                dedup_suffix="v2",
                title="Deadline extended",
                body="New deadline updated.",
            )
            == 1
        )
        assert (
            await notify_opportunity_change(
                db_session,
                opportunity_id=opp.id,
                notification_type="deadline_changed",
                dedup_suffix="v2",
                title="Deadline extended",
                body="New deadline updated.",
            )
            == 0
        )

        # User with in_app_enabled=False receives 0 new alerts
        db_session.add(NotificationPreference(user_id=USER_A, in_app_enabled=False))
        await db_session.commit()
        assert (
            await notify_opportunity_change(
                db_session,
                opportunity_id=opp.id,
                notification_type="postponed_or_cancelled",
                dedup_suffix="cancel-1",
                title="Cancelled",
                body="Organizer cancelled.",
            )
            == 0
        )

        notifs = (
            await db_session.scalars(select(Notification).where(Notification.user_id == USER_A))
        ).all()
        assert len(notifs) == 4
