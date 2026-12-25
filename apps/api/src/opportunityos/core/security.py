from dataclasses import dataclass
from threading import Lock
from typing import Literal

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient, PyJWKClientError

from opportunityos.core.config import Settings, get_settings

UserRole = Literal["user", "auditor", "reviewer", "admin"]

_bearer_scheme = HTTPBearer(auto_error=False)
_ALLOWED_ASYMMETRIC_ALGS = frozenset({"ES256", "RS256"})

_jwks_lock = Lock()
_jwks_clients: dict[tuple[str, int], PyJWKClient] = {}


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    user_id: str
    email: str | None
    role: UserRole
    raw_claims: dict


def _get_jwks_client(jwks_url: str, lifespan_seconds: int) -> PyJWKClient:
    key = (jwks_url, lifespan_seconds)
    with _jwks_lock:
        client = _jwks_clients.get(key)
        if client is None:
            client = PyJWKClient(
                jwks_url,
                cache_keys=True,
                cache_jwk_set=True,
                lifespan=lifespan_seconds,
                timeout=10,
            )
            _jwks_clients[key] = client
        return client


def clear_jwks_cache() -> None:
    """Clear cached JWKS clients (useful in tests and key-rotation recovery)."""
    with _jwks_lock:
        _jwks_clients.clear()


def _extract_role(claims: dict) -> UserRole:
    app_metadata = claims.get("app_metadata") or {}
    role = app_metadata.get("role") or claims.get("user_role") or "user"
    if role in {"user", "auditor", "reviewer", "admin"}:
        return role
    return "user"


def _resolve_verification_mode(settings: Settings) -> tuple[Literal["jwks", "hs256"], list[str]]:
    alg = settings.supabase_jwt_algorithm

    if alg in _ALLOWED_ASYMMETRIC_ALGS:
        if not settings.supabase_jwks_url:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="JWKS URL must be configured for asymmetric JWT verification.",
            )
        return "jwks", [alg]

    if alg == "HS256":
        if not settings.supabase_jwt_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="JWT secret must be configured for HS256 verification.",
            )
        return "hs256", ["HS256"]

    # Explicit "auto" mode: prefer JWKS if configured; NEVER fall back from JWKS to HS256.
    if settings.supabase_jwks_url:
        return "jwks", sorted(_ALLOWED_ASYMMETRIC_ALGS)
    if settings.supabase_jwt_secret:
        return "hs256", ["HS256"]

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication verifier is not configured.",
    )


def _reject_unexpected_header_alg(token: str, allowed_algs: list[str]) -> str:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token header.",
        ) from exc

    token_alg = header.get("alg")
    if (
        not isinstance(token_alg, str)
        or token_alg.lower() == "none"
        or token_alg not in allowed_algs
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unsupported or disallowed token signing algorithm.",
        )
    return token_alg


def decode_supabase_jwt(token: str, settings: Settings) -> AuthenticatedPrincipal:
    mode, allowed_algs = _resolve_verification_mode(settings)
    _reject_unexpected_header_alg(token, allowed_algs)

    issuer = settings.resolved_jwt_issuer
    if settings.app_env in {"production", "staging"} and not issuer:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT issuer (SUPABASE_URL or SUPABASE_JWT_ISSUER) must be configured in production and staging.",
        )
    options = {
        "require": ["sub", "exp", "aud"] + (["iss"] if issuer else []),
        "verify_signature": True,
        "verify_exp": True,
        "verify_aud": True,
        "verify_iss": bool(issuer),
    }

    try:
        if mode == "jwks":
            assert settings.supabase_jwks_url is not None
            jwks_client = _get_jwks_client(
                settings.supabase_jwks_url,
                settings.supabase_jwks_cache_ttl_seconds,
            )
            signing_key = jwks_client.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=allowed_algs,
                audience=settings.supabase_jwt_audience,
                issuer=issuer,
                options=options,
            )
        else:
            assert settings.supabase_jwt_secret is not None
            claims = jwt.decode(
                token,
                settings.supabase_jwt_secret,
                algorithms=["HS256"],
                audience=settings.supabase_jwt_audience,
                issuer=issuer,
                options=options,
            )
    except PyJWKClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to validate token signing key.",
        ) from exc
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing valid subject claim.",
        )

    return AuthenticatedPrincipal(
        user_id=sub,
        email=claims.get("email"),
        role=_extract_role(claims),
        raw_claims=claims,
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedPrincipal:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )
    return decode_supabase_jwt(credentials.credentials, settings)


async def require_auditor(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> AuthenticatedPrincipal:
    if principal.role not in {"auditor", "reviewer", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Auditor, reviewer, or admin role required.",
        )
    return principal


async def require_reviewer(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> AuthenticatedPrincipal:
    if principal.role not in {"reviewer", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer or admin role required.",
        )
    return principal


async def require_admin(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> AuthenticatedPrincipal:
    if principal.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required.",
        )
    return principal
