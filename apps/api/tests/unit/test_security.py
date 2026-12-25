import base64
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import (
    clear_jwks_cache,
    decode_supabase_jwt,
    require_admin,
    require_auditor,
    require_reviewer,
    resolve_user_role,
)
from opportunityos.db.base import Base
from opportunityos.db.models import User
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app


def _make_hs256_token(
    secret: str,
    *,
    sub: str = "11111111-1111-4111-8111-111111111111",
    email: str = "alice@example.org",
    role: str = "user",
    aud: str = "authenticated",
    iss: str | None = "https://proj.supabase.co/auth/v1",
    exp_delta: timedelta = timedelta(minutes=15),
    extra_claims: dict | None = None,
) -> str:
    payload: dict = {
        "sub": sub,
        "email": email,
        "aud": aud,
        "exp": datetime.now(UTC) + exp_delta,
        "app_metadata": {"role": role},
    }
    if iss is not None:
        payload["iss"] = iss
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture
async def auth_db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def test_hs256_valid_and_me_endpoint_uses_db_role(auth_db_session: AsyncSession):
    secret = "super-secret-test-key-minimum-32-bytes"
    settings = Settings(
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
        supabase_url="https://proj.supabase.co",
    )
    user_id = "11111111-1111-4111-8111-111111111111"
    auth_db_session.add(User(id=user_id, email="alice@example.org", role="reviewer"))
    await auth_db_session.commit()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    async def override_db():
        yield auth_db_session

    app.dependency_overrides[get_db_session] = override_db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Missing header -> 401
        assert (await client.get("/api/v1/me")).status_code == 401

        # Even if JWT claims role='admin', DB role='reviewer' wins
        token = _make_hs256_token(secret, sub=user_id, role="admin")
        resp = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.json() == {
            "user_id": user_id,
            "email": "alice@example.org",
            "role": "reviewer",
        }


def test_hs256_rejects_expired_wrong_issuer_and_missing_sub():
    secret = "super-secret-test-key-minimum-32-bytes"
    settings = Settings(
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
        supabase_url="https://proj.supabase.co",
    )

    expired = _make_hs256_token(secret, exp_delta=timedelta(minutes=-5))
    with pytest.raises(Exception) as exc:
        decode_supabase_jwt(expired, settings)
    assert exc.value.status_code == 401

    wrong_iss = _make_hs256_token(secret, iss="https://evil.example/auth/v1")
    with pytest.raises(Exception) as exc:
        decode_supabase_jwt(wrong_iss, settings)
    assert exc.value.status_code == 401

    missing_sub = jwt.encode(
        {
            "aud": "authenticated",
            "iss": "https://proj.supabase.co/auth/v1",
            "exp": datetime.now(UTC) + timedelta(minutes=10),
        },
        secret,
        algorithm="HS256",
    )
    with pytest.raises(Exception) as exc:
        decode_supabase_jwt(missing_sub, settings)
    assert exc.value.status_code == 401


def test_rejects_alg_none_and_unconfigured_verifier():
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(
        b"="
    )
    body = base64.urlsafe_b64encode(
        json.dumps({"sub": "attacker", "aud": "authenticated"}).encode()
    ).rstrip(b"=")
    unsigned = f"{header.decode()}.{body.decode()}."

    hs_settings = Settings(supabase_jwt_secret="secret-key-at-least-32-bytes-long")
    with pytest.raises(Exception) as exc:
        decode_supabase_jwt(unsigned, hs_settings)
    assert exc.value.status_code == 401

    empty_settings = Settings(supabase_jwt_secret=None, supabase_jwks_url=None)
    with pytest.raises(Exception) as exc:
        decode_supabase_jwt(unsigned, empty_settings)
    assert exc.value.status_code == 503


def test_jwks_es256_and_rs256_ignore_jwt_role_and_block_hs256_fallback():
    clear_jwks_cache()
    ec_priv = ec.generate_private_key(ec.SECP256R1())
    ec_pub = ec_priv.public_key()
    rsa_priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_pub = rsa_priv.public_key()

    jwks_settings = Settings(
        supabase_jwks_url="https://proj.supabase.co/auth/v1/.well-known/jwks.json",
        supabase_jwt_secret="should-never-be-used-as-fallback-secret",
        supabase_url="https://proj.supabase.co",
        supabase_jwt_algorithm="auto",
    )

    es_token = jwt.encode(
        {
            "sub": "ec-user",
            "aud": "authenticated",
            "iss": "https://proj.supabase.co/auth/v1",
            "exp": datetime.now(UTC) + timedelta(minutes=10),
            "app_metadata": {"role": "admin"},
            "user_role": "admin",
            "user_metadata": {"role": "admin", "email_verified": True},
        },
        ec_priv,
        algorithm="ES256",
        headers={"kid": "ec-key-1"},
    )
    rs_token = jwt.encode(
        {
            "sub": "rs-user",
            "aud": "authenticated",
            "iss": "https://proj.supabase.co/auth/v1",
            "exp": datetime.now(UTC) + timedelta(minutes=10),
            "email_verified": True,
        },
        rsa_priv,
        algorithm="RS256",
        headers={"kid": "rs-key-1"},
    )
    hs_token = _make_hs256_token("should-never-be-used-as-fallback-secret")

    def fake_signing_key(token: str):
        kid = jwt.get_unverified_header(token).get("kid")
        return SimpleNamespace(key=ec_pub if kid == "ec-key-1" else rsa_pub)

    with patch("opportunityos.core.security.PyJWKClient") as mock_client_cls:
        mock_client_cls.return_value.get_signing_key_from_jwt.side_effect = fake_signing_key

        # decode_supabase_jwt establishes identity ONLY; forged/stale JWT role & user_metadata ignored
        principal_ec = decode_supabase_jwt(es_token, jwks_settings)
        assert principal_ec.user_id == "ec-user"
        assert principal_ec.role == "user"
        assert principal_ec.email_confirmed is False

        principal_rs = decode_supabase_jwt(rs_token, jwks_settings)
        assert principal_rs.user_id == "rs-user"
        assert principal_rs.role == "user"
        # Standard JWT claims never establish email confirmation on their own.
        assert principal_rs.email_confirmed is False

        # Algorithm confusion / fallback to HS256 MUST be rejected with 401
        with pytest.raises(Exception) as exc:
            decode_supabase_jwt(hs_token, jwks_settings)
        assert exc.value.status_code == 401

        assert mock_client_cls.call_count == 1

    clear_jwks_cache()


async def test_db_authoritative_rbac_demotion_missing_user_and_db_failure(
    auth_db_session: AsyncSession,
):
    secret = "super-secret-test-key-minimum-32-bytes"
    settings = Settings(
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
        supabase_url="https://proj.supabase.co",
    )

    admin_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    rev_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    missing_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    admin_user = User(id=admin_id, email="admin@example.org", role="admin")
    rev_user = User(id=rev_id, email="rev@example.org", role="reviewer")
    auth_db_session.add_all([admin_user, rev_user])
    await auth_db_session.commit()

    test_app = FastAPI()
    test_app.dependency_overrides[get_settings] = lambda: settings

    async def override_db():
        yield auth_db_session

    test_app.dependency_overrides[get_db_session] = override_db

    @test_app.get("/auditor-only")
    async def auditor_only(_p=Depends(require_auditor)):
        return {"ok": True}

    @test_app.get("/reviewer-only")
    async def reviewer_only(_p=Depends(require_reviewer)):
        return {"ok": True}

    @test_app.get("/admin-only")
    async def admin_only(_p=Depends(require_admin)):
        return {"ok": True}

    # Same JWTs throughout — even with forged/stale app_metadata.role='admin'
    admin_hdr = {"Authorization": f"Bearer {_make_hs256_token(secret, sub=admin_id, role='admin')}"}
    rev_hdr = {"Authorization": f"Bearer {_make_hs256_token(secret, sub=rev_id, role='admin')}"}
    missing_hdr = {
        "Authorization": f"Bearer {_make_hs256_token(secret, sub=missing_id, role='admin')}"
    }

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        # Missing DB user receives zero privilege even with forged admin JWT
        assert (await client.get("/auditor-only", headers=missing_hdr)).status_code == 403
        assert (await client.get("/reviewer-only", headers=missing_hdr)).status_code == 403
        assert (await client.get("/admin-only", headers=missing_hdr)).status_code == 403

        # Reviewer passes auditor/reviewer, denied admin (despite JWT role='admin')
        assert (await client.get("/auditor-only", headers=rev_hdr)).status_code == 200
        assert (await client.get("/reviewer-only", headers=rev_hdr)).status_code == 200
        assert (await client.get("/admin-only", headers=rev_hdr)).status_code == 403

        # Admin passes all
        assert (await client.get("/admin-only", headers=admin_hdr)).status_code == 200

        # Immediate admin demotion takes effect on the very next request with same JWT
        admin_user.role = "user"
        await auth_db_session.commit()
        assert (await client.get("/admin-only", headers=admin_hdr)).status_code == 403
        assert (await client.get("/reviewer-only", headers=admin_hdr)).status_code == 403

        # Immediate reviewer demotion takes effect on the very next request with same JWT
        rev_user.role = "user"
        await auth_db_session.commit()
        assert (await client.get("/reviewer-only", headers=rev_hdr)).status_code == 403
        assert (await client.get("/auditor-only", headers=rev_hdr)).status_code == 403

    # Database failure MUST fail closed with 503
    broken_session = AsyncMock(spec=AsyncSession)
    broken_session.scalar = AsyncMock(side_effect=OperationalError("stmt", {}, Exception("down")))
    with pytest.raises(Exception) as exc:
        await resolve_user_role(admin_id, broken_session)
    assert exc.value.status_code == 503


async def test_admin_role_update_endpoint_takes_immediate_effect(auth_db_session: AsyncSession):
    secret = "super-secret-test-key-minimum-32-bytes"
    settings = Settings(
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
        supabase_url="https://proj.supabase.co",
    )
    admin_id = "a1a1a1a1-a1a1-4a1a-8a1a-a1a1a1a1a1a1"
    target_id = "b2b2b2b2-b2b2-4b2b-8b2b-b2b2b2b2b2b2"
    auth_db_session.add_all(
        [
            User(id=admin_id, email="superadmin@example.org", role="admin"),
            User(id=target_id, email="member@example.org", role="user"),
        ]
    )
    await auth_db_session.commit()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    async def override_db():
        yield auth_db_session

    app.dependency_overrides[get_db_session] = override_db

    admin_hdr = {"Authorization": f"Bearer {_make_hs256_token(secret, sub=admin_id, role='user')}"}
    target_hdr = {
        "Authorization": f"Bearer {_make_hs256_token(secret, sub=target_id, role='user')}"
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/v1/admin/overview", headers=target_hdr)).status_code == 403

        # Promote target to reviewer via admin API
        promote = await client.patch(
            f"/api/v1/admin/users/{target_id}/role",
            headers=admin_hdr,
            json={"role": "reviewer", "reason": "Promote for moderation review"},
        )
        assert promote.status_code == 200
        # Same old target JWT immediately gains reviewer access
        assert (await client.get("/api/v1/admin/overview", headers=target_hdr)).status_code == 200

        # Demote target back to user via admin API
        demote = await client.patch(
            f"/api/v1/admin/users/{target_id}/role",
            headers=admin_hdr,
            json={"role": "user", "reason": "Revoke moderation role"},
        )
        assert demote.status_code == 200
        # Same old target JWT immediately loses reviewer access
        assert (await client.get("/api/v1/admin/overview", headers=target_hdr)).status_code == 403


def test_production_and_staging_require_jwt_issuer():
    secret = "super-secret-test-key-minimum-32-bytes"
    token = _make_hs256_token(secret)
    for env in ("staging", "production"):
        settings = Settings(
            app_env=env,
            supabase_jwt_secret=secret,
            supabase_jwt_algorithm="HS256",
            supabase_url=None,
            supabase_jwt_issuer=None,
            allow_in_memory_rate_limiter=False,
            cors_origins=["https://opportunityos.example"],
        )
        with pytest.raises(Exception) as exc:
            decode_supabase_jwt(token, settings)
        assert exc.value.status_code == 503


def test_auditor_role_read_only_boundary():
    secret = "super-secret-test-key-minimum-32-bytes"
    settings = Settings(
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
        supabase_url="https://proj.supabase.co",
    )

    test_app = FastAPI()
    test_app.dependency_overrides[get_settings] = lambda: settings

    from opportunityos.core.security import AuthenticatedPrincipal, get_current_user

    async def override_auditor():
        return AuthenticatedPrincipal(
            user_id="aud-1", email="aud@example.org", role="auditor", raw_claims={}
        )

    test_app.dependency_overrides[get_current_user] = override_auditor

    @test_app.get("/auditor-ok")
    async def auditor_ok(_p=Depends(require_auditor)):
        return {"ok": True}

    @test_app.get("/reviewer-denied")
    async def reviewer_denied(_p=Depends(require_reviewer)):
        return {"ok": True}

    @test_app.get("/admin-denied")
    async def admin_denied(_p=Depends(require_admin)):
        return {"ok": True}

    client = TestClient(test_app)
    assert client.get("/auditor-ok").status_code == 200
    assert client.get("/reviewer-denied").status_code == 403
    assert client.get("/admin-denied").status_code == 403
