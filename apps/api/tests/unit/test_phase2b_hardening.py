import json
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.rate_limit import AsyncTokenBucketLimiter, RateLimitDecision
from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import AuditLog, IngestionError, OpportunityCandidate, Source
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.connectors.base import (
    BaseConnector,
    ConnectorHealth,
    MalformedResponseError,
    NormalizedCandidate,
    ParsedRecord,
    RateLimitError,
    RawFetchPayload,
    SourceConfig,
)
from opportunityos.modules.connectors.grants_gov_api import GrantsGovConnector
from opportunityos.modules.connectors.registry import ConnectorRegistry
from opportunityos.modules.ingestion.normalize import sha256_bytes
from opportunityos.modules.ingestion.runner import run_source_ingestion
from opportunityos.modules.ingestion.snapshot_store import LocalFileSnapshotStore
from opportunityos.modules.sources.service import register_source
from opportunityos.workers.tasks.ingestion import build_rate_limiter, compute_retry_countdown


def _pub_resolver(_host: str, _port: int):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


class CountingConnector(BaseConnector):
    connector_key = "counting"
    calls = 0

    async def discover(self) -> list[str]:
        return [self.config.base_url]

    async def fetch(self, *, cursor=None, since=None):
        CountingConnector.calls += 1
        raw = b'{"ok":true}'
        return [
            RawFetchPayload(
                source_id=self.config.source_id,
                source_url=self.config.base_url,
                canonical_url=self.config.base_url,
                fetched_at=datetime.now(UTC),
                content_type="application/json",
                raw_bytes=raw,
                content_hash=sha256_bytes(raw),
                http_status=200,
                external_id="c-1",
            )
        ]

    def parse(self, payload):
        return [ParsedRecord(external_id="c-1", source_url=payload.source_url, raw_fields={})]

    def normalize(self, record, payload):
        return NormalizedCandidate(
            source_id=payload.source_id,
            external_id="c-1",
            original_url=payload.source_url,
            canonical_url=payload.canonical_url,
            content_hash=payload.content_hash,
            connector_version="1.0.0",
            parser_version="1.0.0",
            title="Counted Item",
        )

    async def health_check(self) -> ConnectorHealth:
        return ConnectorHealth(healthy=True, status_code=200, message="ok")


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


async def test_runner_enforces_rate_limiter_before_fetch(db_session: AsyncSession, tmp_path: Path):
    CountingConnector.calls = 0
    reg = ConnectorRegistry()
    reg.register("counting", CountingConnector)
    store = LocalFileSnapshotStore(tmp_path / "snaps")

    src = await register_source(
        db_session,
        Source(
            name="Rate Limited Source",
            connector_type="api",
            connector_key="counting",
            base_url="https://api.example.org/rl",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            rate_limit_per_minute=2,
        ),
    )

    class DenyLimiter:
        async def try_acquire(self, _key: str, _rpm: int) -> RateLimitDecision:
            return RateLimitDecision(allowed=False, retry_after_seconds=12.0)

    run = await run_source_ingestion(
        db_session,
        src.id,
        snapshot_store=store,
        rate_limiter=DenyLimiter(),
        registry=reg,
    )
    assert run is not None
    assert run.status == "failed"
    assert run.error_code == "rate_limit"
    # MUST NOT hit upstream connector when rate limited
    assert CountingConnector.calls == 0
    assert len((await db_session.scalars(select(OpportunityCandidate))).all()) == 0
    err = await db_session.scalar(select(IngestionError).where(IngestionError.source_id == src.id))
    assert err is not None and err.is_retryable is True


def test_production_never_uses_in_memory_rate_limiter():
    from pydantic import ValidationError

    # Phase 8.2.1: forbidden outright at Settings validation time in production/staging
    with pytest.raises(ValidationError):
        Settings(app_env="production", allow_in_memory_rate_limiter=True)

    prod_settings = Settings(app_env="production", allow_in_memory_rate_limiter=False)
    with (
        patch("opportunityos.workers.tasks.ingestion.get_settings", return_value=prod_settings),
        patch("opportunityos.workers.tasks.ingestion.aioredis.from_url") as mock_redis,
    ):
        limiter = build_rate_limiter()
        assert not isinstance(limiter, AsyncTokenBucketLimiter)
        mock_redis.assert_called_once()

    dev_settings = Settings(app_env="development", allow_in_memory_rate_limiter=True)
    with patch("opportunityos.workers.tasks.ingestion.get_settings", return_value=dev_settings):
        dev_limiter = build_rate_limiter()
        assert isinstance(dev_limiter, AsyncTokenBucketLimiter)


def test_retry_countdown_honors_retry_after_and_caps():
    c0 = compute_retry_countdown(0)
    assert 15 <= c0 <= 25
    assert compute_retry_countdown(0, retry_after_seconds=120.0) == 120
    assert compute_retry_countdown(10, retry_after_seconds=5000.0) == 900


async def test_grants_gov_fetch_detail_success_missing_and_errors():
    cfg = SourceConfig(
        source_id="src-grants",
        name="Grants.gov",
        connector_key="grants_gov_api",
        connector_type="api",
        base_url="https://api.grants.gov/v1/api/search2",
        permission_status="official_api",
        access_policy_approved=True,
    )

    detail_ok = {"data": {"id": 350001, "synopsis": {"synopsisDesc": "Full details"}}}
    conn_ok = GrantsGovConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(detail_ok).encode(),
            )
        ),
        resolver=_pub_resolver,
    )
    res = await conn_ok.fetch_detail("350001")
    assert res is not None
    assert res.external_id == "350001"
    assert "350001" in res.source_url

    # 404 -> None
    conn_404 = GrantsGovConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(404, headers={"content-type": "application/json"})
        ),
        resolver=_pub_resolver,
    )
    assert await conn_404.fetch_detail("999999") is None

    # data: null -> None
    conn_null = GrantsGovConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200, headers={"content-type": "application/json"}, content=b'{"data": null}'
            )
        ),
        resolver=_pub_resolver,
    )
    assert await conn_null.fetch_detail("350002") is None

    # 429 -> RateLimitError
    conn_429 = GrantsGovConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                429, headers={"content-type": "application/json", "Retry-After": "18"}
            )
        ),
        resolver=_pub_resolver,
    )
    with pytest.raises(RateLimitError) as exc:
        await conn_429.fetch_detail("350001")
    assert exc.value.retry_after_seconds == 18.0

    # Malformed JSON -> MalformedResponseError
    conn_bad = GrantsGovConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200, headers={"content-type": "application/json"}, content=b"{bad"
            )
        ),
        resolver=_pub_resolver,
    )
    with pytest.raises(MalformedResponseError):
        await conn_bad.fetch_detail("350001")


async def test_reset_circuit_endpoint_rbac_and_audit(db_session: AsyncSession):
    src = await register_source(
        db_session,
        Source(
            name="Tripped Source",
            connector_type="api",
            connector_key="grants_gov_api",
            base_url="https://api.grants.gov/v1/api/search2",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            circuit_state="open",
            health_status="unhealthy",
            consecutive_failures=5,
            backoff_until=datetime.now(UTC) + timedelta(hours=1),
            last_error_message="5 consecutive failures",
        ),
    )

    app = create_app()
    current_role = {"role": "reviewer"}

    async def override_db():
        yield db_session

    async def override_user():
        return AuthenticatedPrincipal(
            user_id="11111111-1111-4111-8111-1111111111aa",
            email="admin@example.org",
            role=current_role["role"],  # type: ignore[arg-type]
            raw_claims={},
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_settings] = lambda: Settings()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Reviewer cannot reset circuit breaker
        assert (await client.post(f"/api/v1/admin/sources/{src.id}/reset-circuit")).status_code == (
            403
        )

        current_role["role"] = "admin"
        resp = await client.post(f"/api/v1/admin/sources/{src.id}/reset-circuit")
        assert resp.status_code == 200
        body = resp.json()
        assert body["circuit_state"] == "closed"
        assert body["consecutive_failures"] == 0
        assert body["backoff_until"] is None
        assert body["health_status"] == "unknown"

    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == src.id,
            AuditLog.action == "source.circuit_reset",
        )
    )
    assert audit is not None
    assert audit.before_state is not None and audit.before_state["circuit_state"] == "open"
    assert audit.after_state is not None and audit.after_state["circuit_state"] == "closed"
