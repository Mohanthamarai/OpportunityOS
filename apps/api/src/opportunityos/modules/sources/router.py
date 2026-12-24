from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.core.security import (
    AuthenticatedPrincipal,
    require_admin,
    require_reviewer,
)
from opportunityos.db.models import (
    AuditLog,
    IngestionError,
    OpportunityCandidate,
    Source,
    SourceRun,
)
from opportunityos.db.session import get_db_session
from opportunityos.modules.sources.schemas import (
    CandidateCountsOut,
    IngestionErrorOut,
    SourceApproveIn,
    SourceCreateIn,
    SourceHealthSummaryOut,
    SourceOut,
    SourceRunOut,
    TriggerFetchOut,
)
from opportunityos.modules.sources.service import (
    SourceRegistryError,
    register_source,
    set_source_enabled,
)

admin_sources_router = APIRouter(prefix="/admin/sources", tags=["admin-sources"])


def _audit(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    action: str,
    entity_id: str,
    after_state: dict | None = None,
    before_state: dict | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=principal.user_id,
            actor_type=principal.role,
            action=action,
            entity_type="source",
            entity_id=entity_id,
            before_state=before_state,
            after_state=after_state,
        )
    )


@admin_sources_router.get("", response_model=list[SourceOut])
async def list_sources(
    _principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> list[SourceOut]:
    rows = (
        await session.scalars(select(Source).order_by(Source.priority.asc(), Source.name.asc()))
    ).all()
    return [SourceOut.model_validate(s) for s in rows]


@admin_sources_router.get("/health", response_model=SourceHealthSummaryOut)
async def get_sources_health(
    _principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> SourceHealthSummaryOut:
    sources = (await session.scalars(select(Source))).all()
    return SourceHealthSummaryOut(
        total_sources=len(sources),
        enabled_sources=sum(1 for s in sources if s.is_enabled),
        approved_sources=sum(1 for s in sources if s.access_policy_approved),
        open_circuits=sum(1 for s in sources if s.circuit_state == "open"),
        degraded_sources=sum(1 for s in sources if s.health_status == "degraded"),
        unhealthy_sources=sum(1 for s in sources if s.health_status == "unhealthy"),
    )


@admin_sources_router.get("/candidates/counts", response_model=CandidateCountsOut)
async def get_candidate_counts(
    _principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> CandidateCountsOut:
    rows = (
        await session.execute(
            select(OpportunityCandidate.status, func.count(OpportunityCandidate.id)).group_by(
                OpportunityCandidate.status
            )
        )
    ).all()
    by_status = {st: int(cnt) for st, cnt in rows}
    return CandidateCountsOut(
        total=sum(by_status.values()),
        by_status=by_status,
        published_count=0,
    )


@admin_sources_router.get("/{source_id}", response_model=SourceOut)
async def get_source_detail(
    source_id: str,
    _principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> SourceOut:
    src = await session.scalar(select(Source).where(Source.id == source_id))
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    return SourceOut.model_validate(src)


@admin_sources_router.post("", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
async def create_source(
    payload: SourceCreateIn,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> SourceOut:
    src = Source(
        name=payload.name,
        connector_type=payload.connector_type,
        connector_key=payload.connector_key,
        base_url=payload.base_url,
        permission_status=payload.permission_status,
        permission_notes=payload.permission_notes,
        access_policy_approved=payload.access_policy_approved,
        auth_method=payload.auth_method,
        auth_env_key=payload.auth_env_key,
        coverage_scope=payload.coverage_scope,
        priority=payload.priority,
        poll_interval_minutes=payload.poll_interval_minutes,
        rate_limit_per_minute=payload.rate_limit_per_minute,
        is_enabled=payload.is_enabled,
        config_json=payload.config_json,
    )
    try:
        created = await register_source(session, src, category_ids=payload.category_ids)
    except SourceRegistryError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    _audit(session, principal, "source.created", created.id, {"name": created.name})
    await session.commit()
    return SourceOut.model_validate(created)


@admin_sources_router.post("/{source_id}/approve", response_model=SourceOut)
async def approve_source_permissions(
    source_id: str,
    payload: SourceApproveIn,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> SourceOut:
    src = await session.scalar(select(Source).where(Source.id == source_id))
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    src.permission_status = payload.permission_status
    src.access_policy_approved = True
    if payload.permission_notes is not None:
        src.permission_notes = payload.permission_notes
    _audit(
        session,
        principal,
        "source.approved",
        src.id,
        {"permission_status": payload.permission_status},
    )
    await session.commit()
    await session.refresh(src)
    return SourceOut.model_validate(src)


@admin_sources_router.post("/{source_id}/enable", response_model=SourceOut)
async def enable_source(
    source_id: str,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> SourceOut:
    try:
        src = await set_source_enabled(session, source_id, True)
    except SourceRegistryError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    _audit(session, principal, "source.enabled", src.id)
    await session.commit()
    return SourceOut.model_validate(src)


@admin_sources_router.post("/{source_id}/disable", response_model=SourceOut)
async def disable_source(
    source_id: str,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> SourceOut:
    try:
        src = await set_source_enabled(session, source_id, False)
    except SourceRegistryError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    _audit(session, principal, "source.disabled", src.id)
    await session.commit()
    return SourceOut.model_validate(src)


@admin_sources_router.get("/{source_id}/runs", response_model=list[SourceRunOut])
async def list_source_runs(
    source_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    _principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> list[SourceRunOut]:
    rows = (
        await session.scalars(
            select(SourceRun)
            .where(SourceRun.source_id == source_id)
            .order_by(SourceRun.started_at.desc())
            .limit(limit)
        )
    ).all()
    return [SourceRunOut.model_validate(r) for r in rows]


@admin_sources_router.get("/{source_id}/errors", response_model=list[IngestionErrorOut])
async def list_source_errors(
    source_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    _principal: AuthenticatedPrincipal = Depends(require_reviewer),
    session: AsyncSession = Depends(get_db_session),
) -> list[IngestionErrorOut]:
    rows = (
        await session.scalars(
            select(IngestionError)
            .where(IngestionError.source_id == source_id)
            .order_by(IngestionError.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [IngestionErrorOut.model_validate(e) for e in rows]


@admin_sources_router.post("/{source_id}/reset-circuit", response_model=SourceOut)
async def reset_source_circuit(
    source_id: str,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> SourceOut:
    src = await session.scalar(select(Source).where(Source.id == source_id))
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")

    before = {
        "circuit_state": src.circuit_state,
        "health_status": src.health_status,
        "consecutive_failures": src.consecutive_failures,
        "backoff_until": src.backoff_until.isoformat() if src.backoff_until else None,
    }
    src.circuit_state = "closed"
    src.health_status = "unknown"
    src.consecutive_failures = 0
    src.backoff_until = None
    src.last_error_message = None

    after = {
        "circuit_state": src.circuit_state,
        "health_status": src.health_status,
        "consecutive_failures": src.consecutive_failures,
        "backoff_until": None,
    }
    _audit(
        session, principal, "source.circuit_reset", src.id, after_state=after, before_state=before
    )
    await session.commit()
    await session.refresh(src)
    return SourceOut.model_validate(src)


@admin_sources_router.post(
    "/{source_id}/trigger",
    response_model=TriggerFetchOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_manual_fetch(
    source_id: str,
    principal: AuthenticatedPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> TriggerFetchOut:
    src = await session.scalar(select(Source).where(Source.id == source_id))
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    if not src.access_policy_approved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot trigger fetch for a source without approved access policy.",
        )
    _audit(session, principal, "source.manual_trigger", src.id)
    await session.commit()

    from opportunityos.workers.tasks.ingestion import ingest_source_task

    try:
        async_result = ingest_source_task.delay(src.id)
        return TriggerFetchOut(
            queued=True,
            source_id=src.id,
            task_id=str(async_result.id),
            detail="Ingestion task enqueued.",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Celery broker unavailable: {exc}",
        ) from exc
