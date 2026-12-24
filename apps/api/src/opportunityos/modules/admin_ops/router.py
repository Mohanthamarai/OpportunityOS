import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import (
    AuthenticatedPrincipal,
    require_admin,
    require_auditor,
)
from opportunityos.db.models import (
    AIExtractionRun,
    AuditLog,
    Category,
    ClassificationProposal,
    FieldVerificationState,
    Notification,
    Opportunity,
    OpportunityCandidate,
    ProposalFieldEvidence,
    Source,
    SourceCategory,
    SourceChangeEvent,
    SourceRun,
    User,
    UserTrackedOpportunity,
)
from opportunityos.db.session import get_db_session
from opportunityos.modules.admin_ops.schemas import (
    AdminAnalyticsOut,
    AdminOpportunityOut,
    AdminOverviewOut,
    AdminUserOut,
    AdminUserRoleUpdateIn,
    AIOperationsOverviewOut,
    AIRunOut,
    CategoryCoverageRowOut,
    CategoryMetricOut,
    ComponentHealthOut,
    CountryMetricOut,
    CoverageIntelligenceOut,
    SourceCoverageRowOut,
    StatusCountOut,
    SystemHealthOut,
)
from opportunityos.modules.sources.schemas import SourceRunOut

admin_ops_router = APIRouter(prefix="/admin", tags=["admin-control-center"])


def _now_utc() -> datetime:
    return datetime.now(UTC)


@admin_ops_router.get("/overview", response_model=AdminOverviewOut)
async def get_admin_overview(
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> AdminOverviewOut:
    # Opportunities (strictly separate published vs unpublished vs candidates)
    published_opps = int(
        (
            await session.scalar(
                select(func.count(Opportunity.id)).where(
                    Opportunity.is_published.is_(True),
                    Opportunity.verification_status == "verified",
                )
            )
        )
        or 0
    )
    total_opps = int((await session.scalar(select(func.count(Opportunity.id)))) or 0)
    cand_pending = int(
        (
            await session.scalar(
                select(func.count(OpportunityCandidate.id)).where(
                    OpportunityCandidate.status == "pending_review"
                )
            )
        )
        or 0
    )
    cand_dup = int(
        (
            await session.scalar(
                select(func.count(OpportunityCandidate.id)).where(
                    OpportunityCandidate.status == "duplicate_suspect"
                )
            )
        )
        or 0
    )

    # Discovery / Sources
    sources = (await session.scalars(select(Source))).all()
    runs_ok = int(
        (
            await session.scalar(
                select(func.count(SourceRun.id)).where(SourceRun.status == "succeeded")
            )
        )
        or 0
    )
    runs_fail = int(
        (await session.scalar(select(func.count(SourceRun.id)).where(SourceRun.status == "failed")))
        or 0
    )

    # Verification
    f_rows = (
        await session.execute(
            select(FieldVerificationState.status, func.count(FieldVerificationState.id)).group_by(
                FieldVerificationState.status
            )
        )
    ).all()
    f_counts = {st: int(cnt) for st, cnt in f_rows}
    unresolved_conflicts = int(
        (
            await session.scalar(
                select(func.count(SourceChangeEvent.id)).where(
                    SourceChangeEvent.review_status == "conflict"
                )
            )
        )
        or 0
    )

    # AI Operations
    ai_total = int((await session.scalar(select(func.count(AIExtractionRun.id)))) or 0)
    ai_ok = int(
        (
            await session.scalar(
                select(func.count(AIExtractionRun.id)).where(AIExtractionRun.status == "succeeded")
            )
        )
        or 0
    )
    ai_fail = int(
        (
            await session.scalar(
                select(func.count(AIExtractionRun.id)).where(AIExtractionRun.status == "failed")
            )
        )
        or 0
    )
    in_tok = await session.scalar(select(func.sum(AIExtractionRun.input_tokens)))
    out_tok = await session.scalar(select(func.sum(AIExtractionRun.output_tokens)))
    est_cost = await session.scalar(select(func.sum(AIExtractionRun.estimated_cost_usd)))

    # User Platform (aggregates only — zero PII)
    users_count = int((await session.scalar(select(func.count(User.id)))) or 0)
    active_tracked = int(
        (
            await session.scalar(
                select(func.count(UserTrackedOpportunity.id)).where(
                    UserTrackedOpportunity.is_active.is_(True)
                )
            )
        )
        or 0
    )
    notif_total = int((await session.scalar(select(func.count(Notification.id)))) or 0)
    notif_unread = int(
        (
            await session.scalar(
                select(func.count(Notification.id)).where(Notification.is_read.is_(False))
            )
        )
        or 0
    )

    return AdminOverviewOut(
        generated_at=_now_utc(),
        published_opportunities=published_opps,
        unpublished_opportunities=max(0, total_opps - published_opps),
        candidates_pending_review=cand_pending,
        candidates_duplicate_suspect=cand_dup,
        total_sources=len(sources),
        enabled_sources=sum(1 for s in sources if s.is_enabled),
        healthy_sources=sum(1 for s in sources if s.health_status == "healthy"),
        degraded_sources=sum(1 for s in sources if s.health_status == "degraded"),
        unhealthy_sources=sum(1 for s in sources if s.health_status == "unhealthy"),
        open_circuits=sum(1 for s in sources if s.circuit_state == "open"),
        recent_runs_succeeded=runs_ok,
        recent_runs_failed=runs_fail,
        fields_pending=f_counts.get("pending", 0),
        fields_evidence_supported=f_counts.get("evidence_supported", 0),
        fields_verified=f_counts.get("verified", 0),
        fields_conflicting=f_counts.get("conflicting", 0),
        unresolved_source_conflicts=unresolved_conflicts,
        ai_runs_total=ai_total,
        ai_runs_succeeded=ai_ok,
        ai_runs_failed=ai_fail,
        ai_total_input_tokens=int(in_tok) if in_tok is not None else None,
        ai_total_output_tokens=int(out_tok) if out_tok is not None else None,
        ai_estimated_cost_usd=Decimal(str(est_cost)) if est_cost is not None else None,
        registered_users=users_count,
        active_saved_or_tracked=active_tracked,
        in_app_notifications_total=notif_total,
        in_app_notifications_unread=notif_unread,
    )


@admin_ops_router.get("/runs", response_model=list[SourceRunOut])
async def list_all_ingestion_runs(
    source_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[SourceRunOut]:
    stmt = select(SourceRun)
    if source_id:
        stmt = stmt.where(SourceRun.source_id == source_id)
    if status_filter:
        stmt = stmt.where(SourceRun.status == status_filter)
    rows = (await session.scalars(stmt.order_by(SourceRun.started_at.desc()).limit(limit))).all()
    return [SourceRunOut.model_validate(r) for r in rows]


@admin_ops_router.get("/ai/overview", response_model=AIOperationsOverviewOut)
async def get_ai_operations_overview(
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> AIOperationsOverviewOut:
    runs_total = int((await session.scalar(select(func.count(AIExtractionRun.id)))) or 0)
    runs_ok = int(
        (
            await session.scalar(
                select(func.count(AIExtractionRun.id)).where(AIExtractionRun.status == "succeeded")
            )
        )
        or 0
    )
    runs_fail = int(
        (
            await session.scalar(
                select(func.count(AIExtractionRun.id)).where(AIExtractionRun.status == "failed")
            )
        )
        or 0
    )
    avg_latency = await session.scalar(select(func.avg(AIExtractionRun.latency_ms)))
    in_tok = await session.scalar(select(func.sum(AIExtractionRun.input_tokens)))
    out_tok = await session.scalar(select(func.sum(AIExtractionRun.output_tokens)))
    est_cost = await session.scalar(select(func.sum(AIExtractionRun.estimated_cost_usd)))

    ev_rows = (
        await session.execute(
            select(
                ProposalFieldEvidence.evidence_validation_status,
                func.count(ProposalFieldEvidence.id),
            ).group_by(ProposalFieldEvidence.evidence_validation_status)
        )
    ).all()
    ev_counts = {st: int(cnt) for st, cnt in ev_rows}

    cls_uncertain = int(
        (
            await session.scalar(
                select(func.count(ClassificationProposal.id)).where(
                    ClassificationProposal.status == "uncertain"
                )
            )
        )
        or 0
    )
    cls_all = (await session.scalars(select(ClassificationProposal))).all()
    cls_invalid = sum(1 for c in cls_all if c.rejected_invalid_slugs_json)

    return AIOperationsOverviewOut(
        configured_provider=settings.ai_provider,
        configured_model=settings.ai_model,
        api_key_configured=bool(settings.ai_api_key),
        pricing_configured=(
            settings.ai_input_cost_per_1m_usd is not None
            and settings.ai_output_cost_per_1m_usd is not None
        ),
        runs_total=runs_total,
        runs_succeeded=runs_ok,
        runs_failed=runs_fail,
        avg_latency_ms=round(float(avg_latency), 2) if avg_latency is not None else None,
        total_input_tokens=int(in_tok) if in_tok is not None else None,
        total_output_tokens=int(out_tok) if out_tok is not None else None,
        estimated_cost_usd=Decimal(str(est_cost)) if est_cost is not None else None,
        evidence_matched_count=ev_counts.get("matched", 0),
        evidence_fabricated_rejected_count=ev_counts.get("fabricated_rejected", 0),
        evidence_invalid_value_count=ev_counts.get("invalid_value", 0),
        classifications_uncertain_count=cls_uncertain,
        classifications_with_invalid_slugs_count=cls_invalid,
    )


@admin_ops_router.get("/ai/runs", response_model=list[AIRunOut])
async def list_ai_runs(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[AIRunOut]:
    stmt = select(AIExtractionRun)
    if status_filter:
        stmt = stmt.where(AIExtractionRun.status == status_filter)
    rows = (
        await session.scalars(stmt.order_by(AIExtractionRun.started_at.desc()).limit(limit))
    ).all()
    return [AIRunOut.model_validate(r) for r in rows]


@admin_ops_router.get("/analytics", response_model=AdminAnalyticsOut)
async def get_admin_analytics(
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> AdminAnalyticsOut:
    cat_counts_rows = (
        await session.execute(
            select(Opportunity.category_id, func.count(Opportunity.id))
            .where(
                Opportunity.is_published.is_(True),
                Opportunity.verification_status == "verified",
            )
            .group_by(Opportunity.category_id)
        )
    ).all()
    cat_map = {cid: int(cnt) for cid, cnt in cat_counts_rows}
    cats = (await session.scalars(select(Category).order_by(Category.sort_order.asc()))).all()
    by_category = [
        CategoryMetricOut(slug=c.slug, name_en=c.name_en, published_count=cat_map.get(c.id, 0))
        for c in cats
    ]

    country_rows = (
        await session.execute(
            select(Opportunity.country_code, func.count(Opportunity.id))
            .where(
                Opportunity.is_published.is_(True),
                Opportunity.verification_status == "verified",
                Opportunity.country_code.is_not(None),
            )
            .group_by(Opportunity.country_code)
            .order_by(func.count(Opportunity.id).desc())
            .limit(25)
        )
    ).all()
    by_country = [CountryMetricOut(country_code=cc, count=int(cnt)) for cc, cnt in country_rows]

    fmt_rows = (
        await session.execute(
            select(Opportunity.format, func.count(Opportunity.id))
            .where(
                Opportunity.is_published.is_(True),
                Opportunity.verification_status == "verified",
            )
            .group_by(Opportunity.format)
        )
    ).all()
    by_format = [StatusCountOut(status=f or "not_specified", count=int(cnt)) for f, cnt in fmt_rows]

    lc_rows = (
        await session.execute(
            select(Opportunity.lifecycle_status, func.count(Opportunity.id)).group_by(
                Opportunity.lifecycle_status
            )
        )
    ).all()
    by_lifecycle = [StatusCountOut(status=st, count=int(cnt)) for st, cnt in lc_rows]

    ver_rows = (
        await session.execute(
            select(Opportunity.verification_status, func.count(Opportunity.id)).group_by(
                Opportunity.verification_status
            )
        )
    ).all()
    by_verification = [StatusCountOut(status=st, count=int(cnt)) for st, cnt in ver_rows]

    ai_rows = (
        await session.execute(
            select(AIExtractionRun.status, func.count(AIExtractionRun.id)).group_by(
                AIExtractionRun.status
            )
        )
    ).all()
    ai_by_status = [StatusCountOut(status=st, count=int(cnt)) for st, cnt in ai_rows]

    return AdminAnalyticsOut(
        generated_at=_now_utc(),
        by_category=by_category,
        by_country=by_country,
        by_format=by_format,
        by_lifecycle=by_lifecycle,
        by_verification=by_verification,
        ai_by_status=ai_by_status,
        metric_notes={
            "by_category": "Counts published, verified opportunities only (excludes staged candidates).",
            "by_country": "Published verified opportunities with non-NULL ISO country_code.",
            "by_lifecycle": "All Opportunity rows grouped by lifecycle_status (independent of verification).",
        },
    )


@admin_ops_router.get("/opportunities", response_model=list[AdminOpportunityOut])
async def list_admin_opportunities(
    lifecycle_status: str | None = Query(default=None),
    verification_status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> list[AdminOpportunityOut]:
    stmt = select(Opportunity)
    if lifecycle_status:
        stmt = stmt.where(Opportunity.lifecycle_status == lifecycle_status)
    if verification_status:
        stmt = stmt.where(Opportunity.verification_status == verification_status)
    rows = (await session.scalars(stmt.order_by(Opportunity.updated_at.desc()).limit(limit))).all()
    return [AdminOpportunityOut.model_validate(r) for r in rows]


@admin_ops_router.get("/users", response_model=list[AdminUserOut])
async def list_admin_users(
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> list[AdminUserOut]:
    """Admin-only user directory (excludes private notes, bookmarks, and applications)."""
    rows = (await session.scalars(select(User).order_by(User.created_at.desc()).limit(limit))).all()
    return [AdminUserOut.model_validate(u) for u in rows]


@admin_ops_router.patch("/users/{user_id}/role", response_model=AdminUserOut)
async def update_user_role(
    user_id: str,
    payload: AdminUserRoleUpdateIn,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AdminUserOut:
    """Admin-only role assignment with self-demotion protection and audit log."""
    if user_id == principal.user_id and payload.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admins cannot demote their own active account.",
        )

    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    before = {"role": user.role}
    user.role = payload.role
    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            actor_type=principal.role,
            action="user.role_updated",
            entity_type="user",
            entity_id=user.id,
            before_state=before,
            after_state={"role": user.role, "reason": payload.reason},
        )
    )
    await session.commit()
    await session.refresh(user)
    return AdminUserOut.model_validate(user)


@admin_ops_router.get("/system-health", response_model=SystemHealthOut)
async def get_system_health(
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> SystemHealthOut:
    """Safe dependency probes with short timeouts; never exposes credentials or URLs."""
    now = _now_utc()
    components: list[ComponentHealthOut] = [
        ComponentHealthOut(
            component="api", status="healthy", detail="FastAPI responding", checked_at=now
        )
    ]

    # PostgreSQL / DB probe
    try:
        await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=2.0)
        components.append(
            ComponentHealthOut(
                component="database", status="healthy", detail="SELECT 1 succeeded", checked_at=now
            )
        )
    except Exception:
        components.append(
            ComponentHealthOut(
                component="database",
                status="unavailable",
                detail="Database probe failed or timed out",
                checked_at=now,
            )
        )

    # Redis probe (do NOT report healthy just because REDIS_URL is configured!)
    try:
        client = aioredis.from_url(
            settings.redis_url, socket_connect_timeout=1.0, socket_timeout=1.0
        )
        await asyncio.wait_for(client.ping(), timeout=1.5)
        await client.aclose()
        components.append(
            ComponentHealthOut(
                component="redis", status="healthy", detail="PING succeeded", checked_at=now
            )
        )
    except Exception:
        components.append(
            ComponentHealthOut(
                component="redis",
                status="unavailable",
                detail="Redis unreachable",
                checked_at=now,
            )
        )

    # Snapshot storage probe
    snap_dir = Path(".data/snapshots")
    if snap_dir.exists() and snap_dir.is_dir():
        components.append(
            ComponentHealthOut(
                component="snapshot_storage",
                status="healthy",
                detail="Local snapshot directory present",
                checked_at=now,
            )
        )
    else:
        components.append(
            ComponentHealthOut(
                component="snapshot_storage",
                status="unknown",
                detail="Local snapshot directory not initialized yet",
                checked_at=now,
            )
        )

    # AI provider config status (never claims live health without active probe)
    ai_status = "unknown" if settings.ai_provider != "disabled" else "degraded"
    ai_detail = (
        f"Provider '{settings.ai_provider}' configured (live probe not performed)"
        if settings.ai_provider != "disabled"
        else "AI gateway disabled (AI_PROVIDER=disabled)"
    )
    components.append(
        ComponentHealthOut(
            component="ai_gateway", status=ai_status, detail=ai_detail, checked_at=now
        )
    )

    statuses = {c.status for c in components}
    if "unavailable" in statuses:
        overall = "degraded" if components[0].status == "healthy" else "unavailable"
    elif "degraded" in statuses:
        overall = "degraded"
    else:
        overall = "healthy"

    return SystemHealthOut(overall_status=overall, components=components)


@admin_ops_router.get("/coverage", response_model=CoverageIntelligenceOut)
async def get_coverage_intelligence(
    freshness_window_hours: int = Query(default=48, ge=1, le=720),
    _principal: AuthenticatedPrincipal = Depends(require_auditor),
    session: AsyncSession = Depends(get_db_session),
) -> CoverageIntelligenceOut:
    """Compute honest multi-layer global coverage from real DB records only.

    Strictly separates configured, operational (fresh success), discovered,
    verified, published, and historical-reference (`awarded_reference`) counts.
    Disabled or unapproved sources NEVER count as active coverage.
    """
    now = _now_utc()
    cutoff = now - timedelta(hours=freshness_window_hours)

    def _is_fresh(ts: datetime | None) -> bool:
        if ts is None:
            return False
        utc_ts = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
        return utc_ts >= cutoff

    sources = (await session.scalars(select(Source).order_by(Source.name.asc()))).all()
    categories = (await session.scalars(select(Category).order_by(Category.sort_order.asc()))).all()
    src_cat_rows = (await session.scalars(select(SourceCategory))).all()
    cats_by_source: dict[str, set[str]] = {}
    for sc in src_cat_rows:
        cats_by_source.setdefault(sc.source_id, set()).add(sc.category_id)

    by_source: list[SourceCoverageRowOut] = []
    configured_count = 0
    operational_count = 0
    stale_count = 0
    operational_source_ids: set[str] = set()
    configured_source_ids: set[str] = set()

    for src in sources:
        is_approved_enabled = bool(src.is_enabled and src.access_policy_approved)
        if is_approved_enabled:
            configured_count += 1
            configured_source_ids.add(src.id)

        if not is_approved_enabled:
            freshness = "disabled_or_unapproved"
        elif src.last_success_at is None:
            freshness = "never_succeeded"
            stale_count += 1
        elif _is_fresh(src.last_success_at):
            freshness = "fresh"
            operational_count += 1
            operational_source_ids.add(src.id)
        else:
            freshness = "stale"
            stale_count += 1

        last_run = await session.scalar(
            select(SourceRun)
            .where(SourceRun.source_id == src.id)
            .order_by(SourceRun.started_at.desc())
            .limit(1)
        )
        cand_total = int(
            (
                await session.scalar(
                    select(func.count(OpportunityCandidate.id)).where(
                        OpportunityCandidate.source_id == src.id
                    )
                )
            )
            or 0
        )
        hist_cand = int(
            (
                await session.scalar(
                    select(func.count(OpportunityCandidate.id)).where(
                        OpportunityCandidate.source_id == src.id,
                        OpportunityCandidate.source_external_status == "awarded_reference",
                    )
                )
            )
            or 0
        )
        by_source.append(
            SourceCoverageRowOut(
                source_id=src.id,
                source_name=src.name,
                connector_key=src.connector_key,
                coverage_scope=src.coverage_scope,
                is_enabled=src.is_enabled,
                access_policy_approved=src.access_policy_approved,
                health_status=src.health_status,
                freshness_status=freshness,  # type: ignore[arg-type]
                last_success_at=src.last_success_at,
                last_attempted_at=src.last_attempted_at,
                last_run_status=last_run.status if last_run else None,
                last_run_items_fetched=last_run.items_fetched if last_run else None,
                candidates_discovered=cand_total,
                historical_reference_candidates=hist_cand,
            )
        )

    discovered_total = int((await session.scalar(select(func.count(OpportunityCandidate.id)))) or 0)
    verified_fields_total = int(
        (
            await session.scalar(
                select(func.count(FieldVerificationState.id)).where(
                    FieldVerificationState.status == "verified"
                )
            )
        )
        or 0
    )
    published_live = int(
        (
            await session.scalar(
                select(func.count(Opportunity.id)).where(
                    Opportunity.is_published.is_(True),
                    Opportunity.verification_status == "verified",
                    Opportunity.source_external_status.is_distinct_from("awarded_reference"),
                )
            )
        )
        or 0
    )
    historical_opps = int(
        (
            await session.scalar(
                select(func.count(Opportunity.id)).where(
                    Opportunity.source_external_status == "awarded_reference"
                )
            )
        )
        or 0
    )

    by_category: list[CategoryCoverageRowOut] = []
    for cat in categories:
        cfg_srcs = sum(
            1 for sid in configured_source_ids if cat.id in cats_by_source.get(sid, set())
        )
        op_srcs = sum(
            1 for sid in operational_source_ids if cat.id in cats_by_source.get(sid, set())
        )
        pub_cat = int(
            (
                await session.scalar(
                    select(func.count(Opportunity.id)).where(
                        Opportunity.category_id == cat.id,
                        Opportunity.is_published.is_(True),
                        Opportunity.verification_status == "verified",
                        Opportunity.source_external_status.is_distinct_from("awarded_reference"),
                    )
                )
            )
            or 0
        )
        hist_cat = int(
            (
                await session.scalar(
                    select(func.count(Opportunity.id)).where(
                        Opportunity.category_id == cat.id,
                        Opportunity.source_external_status == "awarded_reference",
                    )
                )
            )
            or 0
        )
        by_category.append(
            CategoryCoverageRowOut(
                category_slug=cat.slug,
                category_name=cat.name_en,
                configured_approved_sources=cfg_srcs,
                operational_fresh_sources=op_srcs,
                published_verified_count=pub_cat,
                historical_reference_count=hist_cat,
            )
        )

    return CoverageIntelligenceOut(
        generated_at=now,
        freshness_window_hours=freshness_window_hours,
        configured_approved_sources=configured_count,
        operational_fresh_sources=operational_count,
        stale_sources=stale_count,
        discovered_candidates_total=discovered_total,
        verified_fields_total=verified_fields_total,
        published_verified_opportunities=published_live,
        historical_reference_opportunities=historical_opps,
        by_source=by_source,
        by_category=by_category,
        metric_definitions={
            "configured": "Approved and enabled sources only (excludes disabled/unapproved).",
            "operational": "Approved enabled sources with last_success_at within freshness_window_hours.",
            "discovered": "Total OpportunityCandidate rows staged (never auto-published).",
            "verified": "Individual fields human-verified in field_verification_states.",
            "published": "Live published verified Opportunity rows excluding awarded_reference records.",
            "historical_intelligence": "Records tagged source_external_status='awarded_reference'.",
        },
    )
