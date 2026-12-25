"""Phase 8.3.3.4 tests: authoritative Supabase Auth email confirmation & auditor RBAC matrix."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import verify_email_confirmed_with_supabase
from opportunityos.db.base import Base
from opportunityos.db.models import Category, Opportunity, User
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app

_SECRET = "super-secret-phase8334-key-32-bytes"
_SUPABASE_URL = "https://proj.supabase.co"


def _token(sub: str, email: str = "u@example.org", extra: dict | None = None) -> str:
    payload: dict = {
        "sub": sub,
        "email": email,
        "aud": "authenticated",
        "iss": f"{_SUPABASE_URL}/auth/v1",
        "exp": datetime.now(UTC) + timedelta(minutes=15),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, _SECRET, algorithm="HS256")


def _settings(**overrides) -> Settings:
    data = {
        "supabase_url": _SUPABASE_URL,
        "supabase_publishable_key": "sb_publishable_test_key",
        "supabase_jwt_secret": _SECRET,
        "supabase_jwt_algorithm": "HS256",
    }
    data.update(overrides)
    return Settings(**data)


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


def _mock_httpx_get(response: httpx.Response | Exception):
    mock_client = AsyncMock()
    if isinstance(response, Exception):
        mock_client.get = AsyncMock(side_effect=response)
    else:
        mock_client.get = AsyncMock(return_value=response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    return patch("opportunityos.core.security.httpx.AsyncClient", return_value=mock_client)


async def test_email_confirmation_supabase_auth_cases():
    uid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaa0001"
    tok = _token(uid)
    settings = _settings()

    # 1. Confirmed email
    with _mock_httpx_get(
        httpx.Response(
            200,
            json={
                "id": uid,
                "email": "u@example.org",
                "email_confirmed_at": "2026-12-01T10:00:00Z",
            },
        )
    ):
        assert (
            await verify_email_confirmed_with_supabase(
                access_token=tok, expected_user_id=uid, settings=settings
            )
            is True
        )

    # 2. Unconfirmed email
    with _mock_httpx_get(
        httpx.Response(200, json={"id": uid, "email": "u@example.org", "email_confirmed_at": None})
    ):
        assert (
            await verify_email_confirmed_with_supabase(
                access_token=tok, expected_user_id=uid, settings=settings
            )
            is False
        )

    # 3. Missing email even when timestamp present
    with _mock_httpx_get(
        httpx.Response(200, json={"id": uid, "email": "", "email_confirmed_at": "2026-12-01Z"})
    ):
        assert (
            await verify_email_confirmed_with_supabase(
                access_token=tok, expected_user_id=uid, settings=settings
            )
            is False
        )

    # 4. Expired/revoked token (Supabase 401)
    with _mock_httpx_get(httpx.Response(401, json={"msg": "invalid jwt"})):
        with pytest.raises(Exception) as exc:
            await verify_email_confirmed_with_supabase(
                access_token=tok, expected_user_id=uid, settings=settings
            )
        assert exc.value.status_code == 401

    # 5. Supabase unavailable -> 503 fail closed
    with _mock_httpx_get(httpx.ConnectError("unreachable")):
        with pytest.raises(Exception) as exc:
            await verify_email_confirmed_with_supabase(
                access_token=tok, expected_user_id=uid, settings=settings
            )
        assert exc.value.status_code == 503

    # 6. Mismatched returned user ID -> 401
    with _mock_httpx_get(
        httpx.Response(
            200,
            json={
                "id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbb9999",
                "email": "u@example.org",
                "email_confirmed_at": "2026-12-01T10:00:00Z",
            },
        )
    ):
        with pytest.raises(Exception) as exc:
            await verify_email_confirmed_with_supabase(
                access_token=tok, expected_user_id=uid, settings=settings
            )
        assert exc.value.status_code == 401

    # 7. Anonymous user MUST return False even if email & email_confirmed_at are populated
    with _mock_httpx_get(
        httpx.Response(
            200,
            json={
                "id": uid,
                "email": "guest@example.org",
                "email_confirmed_at": "2026-12-01T10:00:00Z",
                "is_anonymous": True,
            },
        )
    ):
        assert (
            await verify_email_confirmed_with_supabase(
                access_token=tok, expected_user_id=uid, settings=settings
            )
            is False
        )

    # 8. Non-HTTPS SUPABASE_URL rejected in production/staging
    insecure_settings = _settings(
        app_env="production",
        supabase_url="http://insecure.supabase.co",
        cors_origins=["https://opportunityos.example"],
        allow_in_memory_rate_limiter=False,
    )
    with pytest.raises(Exception) as exc:
        await verify_email_confirmed_with_supabase(
            access_token=tok, expected_user_id=uid, settings=insecure_settings
        )
    assert exc.value.status_code == 503


async def test_organizer_submission_vs_personal_save_email_policy(db_session: AsyncSession):
    uid = "cccccccc-cccc-4ccc-8ccc-cccccccc0002"
    db_session.add(User(id=uid, email="learner@example.org", role="user"))
    cat = (await db_session.execute(Category.__table__.select().limit(1))).first()
    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="phase8334-save-opp",
        title="Open Verified Fellowship",
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
    )
    db_session.add(opp)
    await db_session.commit()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _settings()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db

    # Token carries forged email_verified & user_metadata claims — must be IGNORED!
    tok = _token(
        uid,
        extra={
            "email_verified": True,
            "email_confirmed_at": "2026-12-01T00:00:00Z",
            "user_metadata": {"email_verified": True},
        },
    )
    hdr = {"Authorization": f"Bearer {tok}", "X-Email-Confirmed": "true"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Unconfirmed user CAN save a personal opportunity without calling Supabase Auth
        save_resp = await client.post(
            "/api/v1/me/saved",
            headers=hdr,
            json={"opportunity_id": opp.id},
        )
        assert save_resp.status_code in {200, 201}

        # Unconfirmed user CANNOT submit organizer opportunity (even with forged header/JWT claims)
        with _mock_httpx_get(
            httpx.Response(
                200, json={"id": uid, "email": "learner@example.org", "email_confirmed_at": None}
            )
        ):
            blocked = await client.post(
                "/api/v1/organizer/submissions",
                headers=hdr,
                json={
                    "organization_name": "Test Org",
                    "title": "Blocked Unconfirmed Hack",
                    "official_url": "https://example.org/unconfirmed-hack",
                },
            )
            assert blocked.status_code == 403

        # Confirmed user CAN submit organizer opportunity
        with _mock_httpx_get(
            httpx.Response(
                200,
                json={
                    "id": uid,
                    "email": "learner@example.org",
                    "email_confirmed_at": "2026-12-20T12:00:00Z",
                },
            )
        ):
            ok = await client.post(
                "/api/v1/organizer/submissions",
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "organization_name": "Test Org",
                    "title": "Confirmed Organizer Hack",
                    "official_url": "https://example.org/confirmed-hack",
                },
            )
            assert ok.status_code == 201


async def test_auditor_read_only_permission_matrix(db_session: AsyncSession):
    aud_id = "dddddddd-dddd-4ddd-8ddd-dddddddd0003"
    target_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeee0004"
    db_session.add_all(
        [
            User(id=aud_id, email="auditor@example.org", role="auditor"),
            User(id=target_id, email="member@example.org", role="user"),
        ]
    )
    await db_session.commit()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _settings()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db

    aud_hdr = {"Authorization": f"Bearer {_token(aud_id, 'auditor@example.org')}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Permitted read-only endpoints
        assert (await client.get("/api/v1/admin/overview", headers=aud_hdr)).status_code == 200
        assert (
            await client.get("/api/v1/admin/organizers/accounts", headers=aud_hdr)
        ).status_code == 200
        assert (
            await client.get("/api/v1/admin/organizers/submissions", headers=aud_hdr)
        ).status_code == 200
        assert (
            await client.get("/api/v1/admin/reviews/audit-logs", headers=aud_hdr)
        ).status_code == 200

        # Forbidden write/mutation endpoints
        assert (
            await client.patch(
                f"/api/v1/admin/users/{target_id}/role",
                headers=aud_hdr,
                json={"role": "admin", "reason": "Unauthorized escalation"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/admin/organizers/{target_id}/verify",
                headers=aud_hdr,
                json={"identity_status": "manually_verified", "verification_note": "Blocked"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/admin/organizers/submissions/{target_id}/convert",
                headers=aud_hdr,
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/admin/organizers/submissions/{target_id}/reject",
                headers=aud_hdr,
                json={"status": "rejected", "reason": "Auditor cannot reject"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/admin/reviews/candidates/{target_id}/publish",
                headers=aud_hdr,
            )
        ).status_code in {403, 404}


async def test_anonymous_session_never_receives_privileged_role(db_session: AsyncSession):
    anon_id = "ffffffff-ffff-4fff-8fff-ffffffff0005"
    # Even if a stale privileged DB row existed, an anonymous JWT MUST stay 'user'.
    db_session.add(User(id=anon_id, email="anon-stale@example.org", role="admin"))
    await db_session.commit()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _settings()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db

    anon_hdr = {"Authorization": f"Bearer {_token(anon_id, extra={'is_anonymous': True})}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        me = await client.get("/api/v1/me", headers=anon_hdr)
        assert me.status_code == 200
        assert me.json()["role"] == "user"
        assert (await client.get("/api/v1/admin/overview", headers=anon_hdr)).status_code == 403
