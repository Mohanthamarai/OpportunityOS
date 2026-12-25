import base64
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import (
    clear_jwks_cache,
    decode_supabase_jwt,
    require_admin,
    require_reviewer,
)
from opportunityos.main import create_app


def _make_hs256_token(
    secret: str,
    *,
    sub: str = "user-123",
    email: str = "alice@example.org",
    role: str = "user",
    aud: str = "authenticated",
    iss: str | None = "https://proj.supabase.co/auth/v1",
    exp_delta: timedelta = timedelta(minutes=15),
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
    return jwt.encode(payload, secret, algorithm="HS256")


def test_hs256_valid_and_me_endpoint():
    secret = "super-secret-test-key-minimum-32-bytes"
    settings = Settings(
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
        supabase_url="https://proj.supabase.co",
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)

    # Missing header -> 401
    assert client.get("/api/v1/me").status_code == 401

    token = _make_hs256_token(secret, role="reviewer")
    resp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json() == {
        "user_id": "user-123",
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


def test_jwks_es256_and_rs256_and_blocks_hs256_fallback():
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
            "app_metadata": {"role": "user"},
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

        principal_ec = decode_supabase_jwt(es_token, jwks_settings)
        assert principal_ec.user_id == "ec-user"
        assert principal_ec.role == "admin"

        principal_rs = decode_supabase_jwt(rs_token, jwks_settings)
        assert principal_rs.user_id == "rs-user"
        assert principal_rs.role == "user"

        # Algorithm confusion / fallback to HS256 MUST be rejected with 401
        with pytest.raises(Exception) as exc:
            decode_supabase_jwt(hs_token, jwks_settings)
        assert exc.value.status_code == 401

        # JWKS client is cached across calls
        assert mock_client_cls.call_count == 1

    clear_jwks_cache()


def test_rbac_reviewer_and_admin_boundaries():
    secret = "super-secret-test-key-minimum-32-bytes"
    settings = Settings(
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
        supabase_url="https://proj.supabase.co",
    )

    test_app = FastAPI()
    test_app.dependency_overrides[get_settings] = lambda: settings

    @test_app.get("/reviewer-only")
    async def reviewer_only(_p=Depends(require_reviewer)):
        return {"ok": True}

    @test_app.get("/admin-only")
    async def admin_only(_p=Depends(require_admin)):
        return {"ok": True}

    client = TestClient(test_app)
    user_hdr = {"Authorization": f"Bearer {_make_hs256_token(secret, role='user')}"}
    rev_hdr = {"Authorization": f"Bearer {_make_hs256_token(secret, role='reviewer')}"}
    adm_hdr = {"Authorization": f"Bearer {_make_hs256_token(secret, role='admin')}"}

    assert client.get("/reviewer-only", headers=user_hdr).status_code == 403
    assert client.get("/reviewer-only", headers=rev_hdr).status_code == 200
    assert client.get("/reviewer-only", headers=adm_hdr).status_code == 200

    assert client.get("/admin-only", headers=user_hdr).status_code == 403
    assert client.get("/admin-only", headers=rev_hdr).status_code == 403
    assert client.get("/admin-only", headers=adm_hdr).status_code == 200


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
