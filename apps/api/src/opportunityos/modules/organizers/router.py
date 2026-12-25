"""Organizer submission intake and admin triage APIs (Phase 7C.5).

Trust & security guarantees:
- Organizer identity verification is strictly separate from opportunity fact verification.
- Submissions enter an untrusted intake state and NEVER publish directly.
- URLs are validated with SSRF rules (HTTP/HTTPS only, no private/loopback hosts)
  without blindly auto-fetching arbitrary user URLs during intake.
- Converting a submission creates a normal staged OpportunityCandidate
  (is_published=False) and runs deterministic duplicate detection.
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.rate_limit import AsyncTokenBucketLimiter
from opportunityos.core.security import (
    AuthenticatedPrincipal,
    get_current_user,
    require_admin,
    require_auditor,
    require_confirmed_email,
    require_reviewer,
)
from opportunityos.core.ssrf import SSRFError, is_blocked_ip, validate_url_syntax
from opportunityos.db.models import (
    AuditLog,
    OpportunityCandidate,
    OrganizerAccount,
    OrganizerSubmission,
    Source,
)
from opportunityos.db.session import get_db_session
from opportunityos.modules.connectors.base import NormalizedCandidate
from opportunityos.modules.deduplication.service import find_duplicate_match
from opportunityos.modules.ingestion.normalize import canonicalize_url
from opportunityos.modules.ingestion.standards import validate_country_code
from opportunityos.modules.intelligence.language import normalize_bcp47_tag

organizers_router = APIRouter(prefix="/organizer", tags=["organizer-submissions"])
admin_organizers_router = APIRouter(prefix="/admin/organizers", tags=["admin-organizers"])

# Local fallback limiter used ONLY in dev/test (never in production/staging).
_local_submission_limiter = AsyncTokenBucketLimiter()
_shared_redis_client = None
_OPEN_SUBMISSION_STATUSES = ("draft", "submitted", "under_review", "converted_to_candidate")


def _get_shared_redis_client(settings: Settings):
    """Lazily create a shared bounded async Redis client for this worker process."""
    global _shared_redis_client
    if _shared_redis_client is None:
        import redis.asyncio as aioredis

        pool = aioredis.ConnectionPool.from_url(
            settings.redis_url,
            max_connections=settings.redis_pool_max_connections,
            decode_responses=True,
        )
        _shared_redis_client = aioredis.Redis(connection_pool=pool)
    return _shared_redis_client


async def close_shared_redis_client() -> None:
    """Close shared Redis client and underlying pool cleanly on shutdown."""
    global _shared_redis_client
    if _shared_redis_client is not None:
        client = _shared_redis_client
        _shared_redis_client = None
        await client.aclose()


def _resolve_client_ip(request: Request, settings: Settings) -> str:
    """Resolve client IP without trusting spoofable forwarded headers.

    Uses direct peer IP by default. Honors ``X-Forwarded-For`` ONLY when the
    immediate peer IP is listed in ``settings.trusted_proxy_ips``, selecting the
    rightmost untrusted hop.
    """
    direct_peer = request.client.host if request.client else "unknown"
    trusted = set(settings.trusted_proxy_ips or [])
    if not trusted or direct_peer not in trusted:
        return direct_peer

    xff = request.headers.get("x-forwarded-for", "")
    hops = [h.strip() for h in xff.split(",") if h.strip()]
    for hop in reversed(hops):
        if hop not in trusted:
            return hop
    return direct_peer


async def _enforce_submission_rate_limit(
    *,
    user_id: str,
    client_ip: str,
) -> None:
    """Enforce per-user and per-IP token-bucket limits (burst capacity + refill rpm).

    Note: these are token-bucket limits, NOT strict fixed-window hourly quotas.
    In staging/production, Redis-backed limiting is mandatory and fails closed (HTTP 503).
    """
    settings = get_settings()
    if settings.app_env in {"production", "staging"}:
        from opportunityos.core.rate_limit import RedisTokenBucketLimiter

        try:
            client = _get_shared_redis_client(settings)
            limiter = RedisTokenBucketLimiter(client)
            user_dec = await limiter.try_acquire(
                f"org_sub:user:{user_id}",
                rate_per_minute=settings.organizer_sub_user_rpm,
                burst=settings.organizer_sub_user_burst,
            )
            if not user_dec.allowed:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Submission rate limit exceeded for account.",
                    headers={"Retry-After": str(max(1, int(user_dec.retry_after_seconds)))},
                )
            ip_dec = await limiter.try_acquire(
                f"org_sub:ip:{client_ip}",
                rate_per_minute=settings.organizer_sub_ip_rpm,
                burst=settings.organizer_sub_ip_burst,
            )
            if not ip_dec.allowed:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Submission rate limit exceeded for IP address.",
                    headers={"Retry-After": str(max(1, int(ip_dec.retry_after_seconds)))},
                )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate-limiting service unavailable; submission blocked.",
            ) from exc
        return

    user_dec = await _local_submission_limiter.try_acquire(
        f"org_sub:user:{user_id}",
        rate_per_minute=settings.organizer_sub_user_rpm,
        burst=settings.organizer_sub_user_burst,
    )
    if not user_dec.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Submission rate limit exceeded for account.",
            headers={"Retry-After": str(max(1, int(user_dec.retry_after_seconds)))},
        )
    ip_dec = await _local_submission_limiter.try_acquire(
        f"org_sub:ip:{client_ip}",
        rate_per_minute=settings.organizer_sub_ip_rpm,
        burst=settings.organizer_sub_ip_burst,
    )
    if not ip_dec.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Submission rate limit exceeded for IP address.",
            headers={"Retry-After": str(max(1, int(ip_dec.retry_after_seconds)))},
        )


class OrganizerSubmissionCreateIn(BaseModel):
    organization_name: str = Field(min_length=2, max_length=255)
    official_domain: str | None = Field(default=None, max_length=255)
    title: str = Field(min_length=3, max_length=500)
    summary: str | None = Field(default=None, max_length=2000)
    description: str | None = Field(default=None, max_length=20000)
    official_url: str = Field(min_length=8, max_length=2048)
    application_url: str | None = Field(default=None, max_length=2048)
    category_slugs: list[str] = Field(default_factory=list, max_length=5)
    source_language_tag: str | None = Field(default=None, max_length=35)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    original_deadline_text: str | None = Field(default=None, max_length=500)


class OrganizerSubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organizer_account_id: str
    title: str
    summary: str | None = None
    official_url: str
    canonical_url: str
    application_url: str | None = None
    category_slugs_json: list = Field(default_factory=list)
    source_language_tag: str | None = None
    country_code: str | None = None
    original_deadline_text: str | None = None
    payload_hash: str
    status: str
    converted_candidate_id: str | None = None
    reviewer_note: str | None = None
    created_at: datetime
    updated_at: datetime


class OrganizerAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_name: str
    official_domain: str | None = None
    identity_status: str
    verified_at: datetime | None = None
    verification_note: str | None = None


class OrganizerVerifyIn(BaseModel):
    identity_status: Literal["unverified", "domain_verified", "manually_verified", "suspended"]
    verification_note: str = Field(min_length=3, max_length=1000)


class SubmissionRejectIn(BaseModel):
    status: Literal["rejected", "spam"] = "rejected"
    reason: str = Field(min_length=3, max_length=1000)


def _compute_payload_hash(data: dict) -> str:
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_submitted_url(url: str) -> str:
    try:
        _scheme, host, _port = validate_url_syntax(url)
    except SSRFError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Rejected URL: {exc}",
        ) from exc
    try:
        blocked = is_blocked_ip(host)
    except ValueError:
        blocked = False
    if blocked:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Rejected URL: private, loopback, or link-local IP addresses are not allowed.",
        )
    canon = canonicalize_url(url)
    if not canon:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid HTTP/HTTPS URL.",
        )
    return canon


async def _ensure_organizer_source(session: AsyncSession, is_verified_org: bool) -> Source:
    name = (
        "Verified Organizer Intake"
        if is_verified_org
        else "Community Organizer Intake (Unverified)"
    )
    authority = "official_organizer" if is_verified_org else "community_submitted"
    source = await session.scalar(select(Source).where(Source.name == name))
    if source is not None:
        return source
    source = Source(
        name=name,
        connector_type="manual",
        base_url="https://opportunityos.local/organizer-intake",
        permission_status="permitted",
        access_policy_approved=True,
        auto_publish_allowed=False,
        is_enabled=False,
        source_authority_class=authority,
    )
    session.add(source)
    await session.flush()
    return source


@organizers_router.post(
    "/submissions",
    response_model=OrganizerSubmissionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_submission(
    request: Request,
    body: OrganizerSubmissionCreateIn,
    principal: AuthenticatedPrincipal = Depends(require_confirmed_email),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizerSubmissionOut:
    client_ip = _resolve_client_ip(request, get_settings())
    await _enforce_submission_rate_limit(user_id=principal.user_id, client_ip=client_ip)

    canon_official = _validate_submitted_url(body.official_url)
    canon_app = _validate_submitted_url(body.application_url) if body.application_url else None

    norm_lang: str | None = None
    if body.source_language_tag:
        try:
            norm_lang = normalize_bcp47_tag(body.source_language_tag)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

    norm_country: str | None = None
    if body.country_code:
        try:
            norm_country = validate_country_code(body.country_code)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

    account = await session.scalar(
        select(OrganizerAccount).where(OrganizerAccount.user_id == principal.user_id)
    )
    if account is None:
        account = OrganizerAccount(
            user_id=principal.user_id,
            organization_name=body.organization_name.strip(),
            official_domain=body.official_domain.strip().lower() if body.official_domain else None,
            identity_status="unverified",
        )
        session.add(account)
        await session.flush()
    elif account.identity_status == "suspended":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organizer account is suspended.",
        )

    payload_hash = _compute_payload_hash(
        {
            "title": body.title.strip(),
            "summary": body.summary,
            "description": body.description,
            "official_url": canon_official,
            "application_url": canon_app,
            "category_slugs": body.category_slugs,
            "source_language_tag": norm_lang,
            "country_code": norm_country,
            "original_deadline_text": body.original_deadline_text,
        }
    )

    existing_dup = await session.scalar(
        select(OrganizerSubmission).where(
            OrganizerSubmission.organizer_account_id == account.id,
            OrganizerSubmission.canonical_url == canon_official,
            OrganizerSubmission.payload_hash == payload_hash,
            OrganizerSubmission.status.in_(_OPEN_SUBMISSION_STATUSES),
        )
    )
    if existing_dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An identical submission is already active for this opportunity URL.",
        )

    submission = OrganizerSubmission(
        organizer_account_id=account.id,
        submitted_by_user_id=principal.user_id,
        title=body.title.strip(),
        summary=body.summary.strip() if body.summary else None,
        description=body.description.strip() if body.description else None,
        official_url=body.official_url.strip(),
        canonical_url=canon_official,
        application_url=body.application_url.strip() if body.application_url else None,
        category_slugs_json=body.category_slugs,
        source_language_tag=norm_lang,
        country_code=norm_country,
        original_deadline_text=body.original_deadline_text.strip()
        if body.original_deadline_text
        else None,
        payload_hash=payload_hash,
        status="submitted",
    )
    session.add(submission)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An identical submission is already active for this opportunity URL.",
        ) from exc

    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            actor_type=principal.role,
            action="organizer.submission_created",
            entity_type="organizer_submission",
            entity_id=submission.id,
            after_state={"canonical_url": canon_official, "payload_hash": payload_hash},
        )
    )
    await session.commit()
    await session.refresh(submission)
    return OrganizerSubmissionOut.model_validate(submission)


@organizers_router.get("/submissions", response_model=list[OrganizerSubmissionOut])
async def list_my_submissions(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[OrganizerSubmissionOut]:
    rows = (
        await session.scalars(
            select(OrganizerSubmission)
            .where(OrganizerSubmission.submitted_by_user_id == principal.user_id)
            .order_by(OrganizerSubmission.created_at.desc())
        )
    ).all()
    return [OrganizerSubmissionOut.model_validate(r) for r in rows]


@organizers_router.get("/submissions/{submission_id}", response_model=OrganizerSubmissionOut)
async def get_submission(
    submission_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizerSubmissionOut:
    sub = await session.get(OrganizerSubmission, submission_id)
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    if sub.submitted_by_user_id != principal.user_id and principal.role not in {
        "reviewer",
        "admin",
        "auditor",
    }:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized.")
    return OrganizerSubmissionOut.model_validate(sub)


@admin_organizers_router.get("/accounts", response_model=list[OrganizerAccountOut])
async def admin_list_organizer_accounts(
    identity_status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[OrganizerAccountOut]:
    stmt = select(OrganizerAccount)
    if identity_status:
        stmt = stmt.where(OrganizerAccount.identity_status == identity_status)
    rows = (
        await session.scalars(stmt.order_by(OrganizerAccount.created_at.desc()).limit(limit))
    ).all()
    return [OrganizerAccountOut.model_validate(r) for r in rows]


@admin_organizers_router.get("/submissions", response_model=list[OrganizerSubmissionOut])
async def admin_list_submissions(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[OrganizerSubmissionOut]:
    stmt = select(OrganizerSubmission)
    if status_filter:
        stmt = stmt.where(OrganizerSubmission.status == status_filter)
    rows = (
        await session.scalars(stmt.order_by(OrganizerSubmission.created_at.desc()).limit(limit))
    ).all()
    return [OrganizerSubmissionOut.model_validate(r) for r in rows]


@admin_organizers_router.post("/{account_id}/verify", response_model=OrganizerAccountOut)
async def admin_verify_organizer_account(
    account_id: str,
    body: OrganizerVerifyIn,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizerAccountOut:
    account = await session.get(OrganizerAccount, account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Organizer account not found."
        )
    before = {"identity_status": account.identity_status}
    account.identity_status = body.identity_status
    account.verification_note = body.verification_note
    if body.identity_status in {"domain_verified", "manually_verified"}:
        account.verified_by_user_id = principal.user_id
        account.verified_at = datetime.now(UTC)
    else:
        account.verified_by_user_id = None
        account.verified_at = None

    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            actor_type=principal.role,
            action="organizer.identity_updated",
            entity_type="organizer_account",
            entity_id=account.id,
            before_state=before,
            after_state={
                "identity_status": account.identity_status,
                "verification_note": body.verification_note,
            },
        )
    )
    await session.commit()
    await session.refresh(account)
    return OrganizerAccountOut.model_validate(account)


@admin_organizers_router.post(
    "/submissions/{submission_id}/convert",
    response_model=OrganizerSubmissionOut,
)
async def admin_convert_submission_to_candidate(
    submission_id: str,
    principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizerSubmissionOut:
    """Convert an organizer submission into a staged OpportunityCandidate ONLY (never publishes)."""
    sub = await session.get(OrganizerSubmission, submission_id)
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    if sub.status == "converted_to_candidate":
        return OrganizerSubmissionOut.model_validate(sub)
    if sub.status in {"rejected", "spam"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot convert submission in status {sub.status!r}.",
        )

    account = await session.get(OrganizerAccount, sub.organizer_account_id)
    is_verified_org = account is not None and account.identity_status in {
        "domain_verified",
        "manually_verified",
    }
    source = await _ensure_organizer_source(session, is_verified_org=is_verified_org)

    norm_cand = NormalizedCandidate(
        source_id=source.id,
        external_id=f"org-sub-{sub.id}",
        original_url=sub.official_url,
        canonical_url=sub.canonical_url,
        content_hash=sub.payload_hash,
        connector_version="organizer-intake-v1",
        parser_version="organizer-intake-v1",
        title=sub.title,
        summary=sub.summary,
        description=sub.description,
        organizer_name=account.organization_name if account else None,
        official_url=sub.official_url,
        application_url=sub.application_url,
        category_slugs=list(sub.category_slugs_json or []),
        language_code=sub.source_language_tag,
        country_code=sub.country_code,
        original_deadline_text=sub.original_deadline_text,
    )
    dedup = await find_duplicate_match(session, norm_cand)

    candidate = OpportunityCandidate(
        source_id=source.id,
        external_id=f"org-sub-{sub.id}",
        original_url=sub.official_url,
        canonical_url=sub.canonical_url,
        content_hash=sub.payload_hash,
        title=sub.title,
        summary=sub.summary,
        description=sub.description,
        organizer_name=account.organization_name if account else None,
        official_url=sub.official_url,
        application_url=sub.application_url,
        category_slugs_json=list(sub.category_slugs_json or []),
        language_code=sub.source_language_tag or "en",
        country_code=sub.country_code,
        original_deadline_text=sub.original_deadline_text,
        connector_version="organizer-intake-v1",
        parser_version="organizer-intake-v1",
        raw_metadata_json={
            "organizer_submission_id": sub.id,
            "organizer_identity_status": account.identity_status if account else "unverified",
            "language_provenance": "source_declared" if sub.source_language_tag else "unknown",
            "language_is_compatibility_default": sub.source_language_tag is None,
            "source_language_tag": sub.source_language_tag,
            "dedup_kind": dedup.kind,
        },
        # Hard staging boundary: NEVER published or verified automatically!
        status="duplicate_suspect"
        if dedup.kind in {"exact_canonical_url", "suspected_cross_source"}
        else "pending_review",
        is_published=False,
        duplicate_of_opportunity_id=dedup.opportunity_id,
    )
    session.add(candidate)
    await session.flush()

    now = datetime.now(UTC)
    sub.status = "converted_to_candidate"
    sub.converted_candidate_id = candidate.id
    sub.reviewed_by_user_id = principal.user_id
    sub.reviewed_at = now

    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            actor_type=principal.role,
            action="organizer.submission_converted",
            entity_type="organizer_submission",
            entity_id=sub.id,
            after_state={
                "candidate_id": candidate.id,
                "candidate_status": candidate.status,
                "is_published": False,
                "organizer_identity_status": account.identity_status if account else "unverified",
                "dedup_kind": dedup.kind,
            },
        )
    )
    await session.commit()
    await session.refresh(sub)
    return OrganizerSubmissionOut.model_validate(sub)


@admin_organizers_router.post(
    "/submissions/{submission_id}/reject",
    response_model=OrganizerSubmissionOut,
)
async def admin_reject_submission(
    submission_id: str,
    body: SubmissionRejectIn,
    principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizerSubmissionOut:
    sub = await session.get(OrganizerSubmission, submission_id)
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    sub.status = body.status
    sub.reviewer_note = body.reason
    sub.reviewed_by_user_id = principal.user_id
    sub.reviewed_at = datetime.now(UTC)
    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            actor_type=principal.role,
            action=f"organizer.submission_{body.status}",
            entity_type="organizer_submission",
            entity_id=sub.id,
            after_state={"status": body.status, "reason": body.reason},
        )
    )
    await session.commit()
    await session.refresh(sub)
    return OrganizerSubmissionOut.model_validate(sub)
