from dataclasses import dataclass
from threading import Lock
from typing import Literal
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient, PyJWKClientError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.core.config import Settings, get_settings
from opportunityos.db.models import User
from opportunityos.db.session import get_db_session

UserRole = Literal["user", "auditor", "reviewer", "admin"]
_ALLOWED_ROLES = frozenset({"user", "auditor", "reviewer", "admin"})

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
    email_confirmed: bool = False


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


def _extract_email_confirmed(claims: dict) -> bool:
    """Read email confirmation only from top-level verified JWT claims.

    NEVER trusts client-editable ``user_metadata`` or browser-supplied flags.
    """
    if claims.get("email_verified") is True:
        return True
    confirmed_at = claims.get("email_confirmed_at")
    return isinstance(confirmed_at, str) and bool(confirmed_at.strip())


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
    """Validate JWT cryptographically to establish identity ONLY.

    Authorization roles are NOT read from JWT metadata (``app_metadata.role``,
    ``user_role``, or ``user_metadata``). Callers must resolve roles from
    PostgreSQL ``users.role`` via ``resolve_user_role()`` / ``get_current_user()``.
    """
    mode, allowed_algs = _resolve_verification_mode(settings)
    _reject_unexpected_header_alg(token, allowed_algs)

    issuer = settings.resolved_jwt_issuer
    if settings.app_env in {"production", "staging"} and not issuer:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "JWT issuer (SUPABASE_URL or SUPABASE_JWT_ISSUER) must be configured "
                "in production and staging."
            ),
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
        # Identity only: never grant privileged roles from JWT metadata.
        role="user",
        raw_claims=claims,
        email_confirmed=_extract_email_confirmed(claims),
    )


async def resolve_user_role(user_id: str, session: AsyncSession) -> UserRole:
    """Resolve the authoritative OpportunityOS role directly from PostgreSQL users.role.

    - No caching: role changes and demotions take effect immediately.
    - Missing database users or unknown role values receive ``"user"`` (no privilege).
    - Database errors fail closed with HTTP 503.
    """
    try:
        UUID(user_id)
    except ValueError:
        return "user"

    try:
        db_role = await session.scalar(select(User.role).where(User.id == user_id))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authorization service unavailable.",
        ) from exc

    if isinstance(db_role, str) and db_role in _ALLOWED_ROLES:
        return db_role  # type: ignore[return-value]
    return "user"


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> AuthenticatedPrincipal:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )
    identity = decode_supabase_jwt(credentials.credentials, settings)
    role = await resolve_user_role(identity.user_id, session)
    return AuthenticatedPrincipal(
        user_id=identity.user_id,
        email=identity.email,
        role=role,
        raw_claims=identity.raw_claims,
        email_confirmed=identity.email_confirmed,
    )


async def require_confirmed_email(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> AuthenticatedPrincipal:
    """Enforce verified email before organizer submissions (not required for personal saves)."""
    if not principal.email_confirmed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email confirmation is required before submitting opportunities.",
        )
    return principal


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
