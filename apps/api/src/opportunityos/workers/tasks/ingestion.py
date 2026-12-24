import asyncio
import random
from pathlib import Path

import redis.asyncio as aioredis

from opportunityos.core.config import get_settings
from opportunityos.core.rate_limit import AsyncTokenBucketLimiter, RedisTokenBucketLimiter
from opportunityos.db.session import get_session_factory
from opportunityos.modules.ingestion.runner import (
    RateLimiterProtocol,
    find_due_sources,
    run_source_ingestion,
)
from opportunityos.modules.ingestion.snapshot_store import LocalFileSnapshotStore
from opportunityos.workers.celery_app import celery_app

_DEFAULT_SNAPSHOT_DIR = Path(".data/snapshots")
_RETRYABLE_ERROR_CODES = frozenset({"rate_limit", "transient_network"})
_LOCAL_LIMITER = AsyncTokenBucketLimiter()


def build_rate_limiter() -> RateLimiterProtocol:
    """Return RedisTokenBucketLimiter (production default).

    Falls back to in-memory limiting ONLY when `allow_in_memory_rate_limiter=True`
    is explicitly configured for local development/testing. Never silently falls
    back in production/staging.
    """
    settings = get_settings()
    if settings.allow_in_memory_rate_limiter and settings.app_env in {"development", "test"}:
        return _LOCAL_LIMITER
    client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return RedisTokenBucketLimiter(client)


def compute_retry_countdown(attempt: int, retry_after_seconds: float | None = None) -> int:
    """Bounded exponential backoff with jitter, honoring Retry-After when higher."""
    base = min(600.0, float(15 * (2 ** max(0, attempt))))
    jitter = random.uniform(0.0, min(10.0, base * 0.25))
    computed = base + jitter
    if retry_after_seconds is not None and retry_after_seconds > 0:
        computed = max(computed, float(retry_after_seconds))
    return int(min(900.0, computed))


@celery_app.task(
    name="opportunityos.ingest_source",
    bind=True,
    queue="ingest",
    acks_late=True,
    soft_time_limit=120,
    time_limit=150,
    max_retries=3,
)
def ingest_source_task(self, source_id: str) -> dict:
    """Thin Celery wrapper executing one leased, rate-limited source ingestion run.

    Retries ONLY transient/rate-limit errors with bounded exponential backoff + jitter.
    Permanent errors (auth, permission, validation, malformed) are NOT retried.
    """

    async def _run() -> dict:
        factory = get_session_factory()
        store = LocalFileSnapshotStore(_DEFAULT_SNAPSHOT_DIR)
        limiter = build_rate_limiter()
        async with factory() as session:
            run = await run_source_ingestion(
                session,
                source_id,
                snapshot_store=store,
                rate_limiter=limiter,
                worker_id=f"celery-{self.request.id}",
                celery_task_id=self.request.id,
            )
            if run is None:
                return {"status": "skipped_locked_or_missing", "source_id": source_id}

            if (
                run.status == "failed"
                and run.error_code in _RETRYABLE_ERROR_CODES
                and self.request.retries < self.max_retries
            ):
                countdown = compute_retry_countdown(self.request.retries)
                raise self.retry(
                    exc=RuntimeError(f"Retryable ingestion error ({run.error_code})"),
                    countdown=countdown,
                )

            return {
                "status": run.status,
                "source_id": source_id,
                "run_id": run.id,
                "items_fetched": run.items_fetched,
                "items_new": run.items_new,
                "error_code": run.error_code,
            }

    return asyncio.run(_run())


@celery_app.task(name="opportunityos.dispatch_due_sources", queue="default")
def dispatch_due_sources_task() -> dict:
    """Celery Beat dispatcher enqueueing only approved, enabled, due sources."""

    async def _dispatch() -> dict:
        factory = get_session_factory()
        async with factory() as session:
            due = await find_due_sources(session, limit=25)
            for source in due:
                ingest_source_task.delay(source.id)
            return {"dispatched": len(due), "source_ids": [s.id for s in due]}

    return asyncio.run(_dispatch())
