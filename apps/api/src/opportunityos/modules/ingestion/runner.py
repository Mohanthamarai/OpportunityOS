from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Protocol

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.core.rate_limit import RateLimitDecision
from opportunityos.db.models import IngestionError, Source, SourceRun
from opportunityos.modules.connectors.base import (
    ConnectorError,
    RateLimitError,
    SourceConfig,
    SourcePermissionError,
)
from opportunityos.modules.connectors.registry import ConnectorRegistry, connector_registry
from opportunityos.modules.ingestion.pipeline import stage_candidate
from opportunityos.modules.ingestion.snapshot_store import SnapshotStorage

MAX_CONSECUTIVE_FAILURES = 5
MAX_BACKOFF_MINUTES = 24 * 60


class RateLimiterProtocol(Protocol):
    async def try_acquire(
        self,
        key: str,
        rate_per_minute: int,
    ) -> RateLimitDecision: ...


async def acquire_source_lease(
    session: AsyncSession,
    source_id: str,
    worker_id: str,
    *,
    lease_seconds: int = 300,
) -> bool:
    """Atomic DB-backed lease preventing overlapping jobs for the same source."""
    now = datetime.now(UTC)
    lease_until = now + timedelta(seconds=lease_seconds)
    stmt = (
        update(Source)
        .where(
            Source.id == source_id,
            or_(Source.locked_until.is_(None), Source.locked_until < now),
        )
        .values(locked_until=lease_until, locked_by=worker_id, last_attempted_at=now)
    )
    result = await session.execute(stmt)
    await session.commit()
    return (result.rowcount or 0) == 1


async def release_source_lease(session: AsyncSession, source_id: str, worker_id: str) -> None:
    stmt = (
        update(Source)
        .where(Source.id == source_id, Source.locked_by == worker_id)
        .values(locked_until=None, locked_by=None)
    )
    await session.execute(stmt)
    await session.commit()


async def find_due_sources(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    limit: int = 20,
) -> list[Source]:
    """Return enabled, approved, non-open-circuit sources due for polling."""
    ts = now or datetime.now(UTC)
    stmt = (
        select(Source)
        .where(
            Source.is_enabled.is_(True),
            Source.access_policy_approved.is_(True),
            Source.permission_status.in_(("official_api", "rss_public", "permitted")),
            Source.circuit_state != "open",
            or_(Source.next_run_at.is_(None), Source.next_run_at <= ts),
            or_(Source.backoff_until.is_(None), Source.backoff_until <= ts),
            or_(Source.locked_until.is_(None), Source.locked_until < ts),
        )
        .order_by(Source.priority.asc(), Source.next_run_at.asc().nulls_first())
        .limit(limit)
    )
    return list((await session.scalars(stmt)).all())


def compute_backoff_minutes(consecutive_failures: int) -> int:
    return min(MAX_BACKOFF_MINUTES, int(5 * (2 ** max(0, consecutive_failures - 1))))


def _source_to_config(source: Source) -> SourceConfig:
    return SourceConfig(
        source_id=source.id,
        name=source.name,
        connector_key=source.connector_key,
        connector_version=source.connector_version,
        connector_type=source.connector_type,  # type: ignore[arg-type]
        base_url=source.base_url,
        permission_status=source.permission_status,  # type: ignore[arg-type]
        access_policy_approved=source.access_policy_approved,
        rate_limit_per_minute=source.rate_limit_per_minute,
        auth_method=source.auth_method,  # type: ignore[arg-type]
        auth_env_key=source.auth_env_key,
        options=dict(source.config_json or {}),
    )


async def run_source_ingestion(
    session: AsyncSession,
    source_id: str,
    *,
    snapshot_store: SnapshotStorage,
    rate_limiter: RateLimiterProtocol | None = None,
    worker_id: str = "worker-local",
    registry: ConnectorRegistry = connector_registry,
    celery_task_id: str | None = None,
) -> SourceRun | None:
    """Execute one full ingestion run for a source with lease, rate limit, logs, and backoff.

    All parsed records flow through `stage_candidate()` — never published directly.
    """
    acquired = await acquire_source_lease(session, source_id, worker_id)
    if not acquired:
        return None

    started = monotonic()
    now = datetime.now(UTC)
    source = await session.scalar(select(Source).where(Source.id == source_id))
    if source is None:
        await release_source_lease(session, source_id, worker_id)
        return None

    run = SourceRun(
        source_id=source.id,
        status="running",
        connector_version=source.connector_version,
        celery_task_id=celery_task_id,
        started_at=now,
    )
    session.add(run)
    await session.commit()

    try:
        config = _source_to_config(source)
        connector = registry.build(config)

        # Enforce distributed rate limit before making any outbound HTTP call
        if rate_limiter is not None:
            decision = await rate_limiter.try_acquire(source.id, source.rate_limit_per_minute)
            if not decision.allowed:
                raise RateLimitError(
                    f"Source {source.id} rate limited.",
                    retry_after_seconds=max(1.0, decision.retry_after_seconds),
                )

        cursor = (source.cursor_state or {}).get("next_cursor")
        payloads = await connector.fetch(cursor=cursor)
        run.http_requests = 1

        for payload in payloads:
            if payload.etag:
                source.last_etag = payload.etag
            if payload.last_modified:
                source.last_modified_header = payload.last_modified
            records = connector.parse(payload)
            run.items_fetched += len(records)
            for rec in records:
                candidate = connector.validate(connector.normalize(rec, payload))
                result = await stage_candidate(
                    session,
                    snapshot_store=snapshot_store,
                    payload=payload,
                    candidate=candidate,
                    source_run_id=run.id,
                )
                if result.outcome == "staged_new":
                    run.items_new += 1
                elif result.outcome == "unchanged_skipped":
                    run.items_unchanged += 1
                elif result.outcome in {"updated_existing_source_item", "linked_existing_url"}:
                    run.items_updated += 1
                elif result.outcome == "duplicate_suspect":
                    run.items_flagged += 1

        source.cursor_state = {"next_cursor": connector.get_next_cursor()}
        source.last_success_at = datetime.now(UTC)
        source.consecutive_failures = 0
        source.backoff_until = None
        source.circuit_state = "closed"
        source.health_status = "healthy"
        source.last_error_message = None
        source.next_run_at = datetime.now(UTC) + timedelta(minutes=source.poll_interval_minutes)
        run.status = "succeeded"
    except (SourcePermissionError, ConnectorError, Exception) as exc:
        err_code = getattr(exc, "error_code", type(exc).__name__)
        retryable = bool(getattr(exc, "retryable", False))
        source.consecutive_failures += 1
        source.last_error_at = datetime.now(UTC)
        source.last_error_message = str(exc)[:2000]
        backoff_mins = compute_backoff_minutes(source.consecutive_failures)
        source.backoff_until = datetime.now(UTC) + timedelta(minutes=backoff_mins)
        if source.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
            source.circuit_state = "open"
            source.health_status = "unhealthy"
        else:
            source.health_status = "degraded"
        run.status = "failed"
        run.error_code = err_code
        run.error_summary = str(exc)[:2000]
        session.add(
            IngestionError(
                source_id=source.id,
                source_run_id=run.id,
                error_code=err_code,
                stage="ingestion",
                message=str(exc)[:2000],
                target_url=source.base_url,
                is_retryable=retryable,
            )
        )
    finally:
        run.duration_ms = int((monotonic() - started) * 1000)
        run.finished_at = datetime.now(UTC)
        await session.commit()
        await release_source_lease(session, source_id, worker_id)

    await session.refresh(run)
    return run
