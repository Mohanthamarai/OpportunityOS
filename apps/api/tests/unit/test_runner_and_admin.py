from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import IngestionError, Opportunity, Source, SourceRun
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.connectors.base import (
    BaseConnector,
    ConnectorHealth,
    NormalizedCandidate,
    ParsedRecord,
    RawFetchPayload,
    TransientNetworkError,
)
from opportunityos.modules.connectors.registry import ConnectorRegistry
from opportunityos.modules.ingestion.normalize import sha256_bytes
from opportunityos.modules.ingestion.runner import (
    MAX_CONSECUTIVE_FAILURES,
    acquire_source_lease,
    find_due_sources,
    release_source_lease,
    run_source_ingestion,
)
from opportunityos.modules.ingestion.snapshot_store import LocalFileSnapshotStore
from opportunityos.modules.sources.service import register_source


class FlakyConnector(BaseConnector):
    connector_key = "flaky"

    async def discover(self) -> list[str]:
        return [self.config.base_url]

    async def fetch(self, *, cursor=None, since=None):
        if self.config.options.get("fail"):
            raise TransientNetworkError("upstream 503")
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
                external_id="f-1",
            )
        ]

    def parse(self, payload):
        return [ParsedRecord(external_id="f-1", source_url=payload.source_url, raw_fields={})]

    def normalize(self, record, payload):
        return NormalizedCandidate(
            source_id=payload.source_id,
            external_id="f-1",
            original_url=payload.source_url,
            canonical_url=payload.canonical_url,
            content_hash=payload.content_hash,
            connector_version="1.0.0",
            parser_version="1.0.0",
            title="Staged Only Item",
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


async def test_lease_locking_prevents_overlapping_runs(db_session: AsyncSession):
    src = await register_source(
        db_session,
        Source(
            name="Leased Source",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/leased",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
        ),
    )
    assert await acquire_source_lease(db_session, src.id, "worker-a", lease_seconds=60) is True
    assert await acquire_source_lease(db_session, src.id, "worker-b", lease_seconds=60) is False
    await release_source_lease(db_session, src.id, "worker-a")
    assert await acquire_source_lease(db_session, src.id, "worker-b", lease_seconds=60) is True


async def test_dynamic_scheduling_respects_priority_disabled_backoff_and_circuit(
    db_session: AsyncSession,
):
    now = datetime.now(UTC)
    high = await register_source(
        db_session,
        Source(
            name="High Priority Due",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/high",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            priority=10,
            next_run_at=now - timedelta(minutes=5),
        ),
    )
    low = await register_source(
        db_session,
        Source(
            name="Low Priority Due",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/low",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            priority=50,
            next_run_at=now - timedelta(minutes=1),
        ),
    )
    await register_source(
        db_session,
        Source(
            name="Open Circuit",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/open",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            circuit_state="open",
        ),
    )
    await register_source(
        db_session,
        Source(
            name="Backed Off",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/backoff",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            backoff_until=now + timedelta(minutes=30),
        ),
    )
    await register_source(
        db_session,
        Source(
            name="Disabled",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/off",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=False,
        ),
    )

    due = await find_due_sources(db_session, now=now)
    assert [s.id for s in due] == [high.id, low.id]


async def test_runner_records_failures_opens_circuit_and_never_publishes(
    db_session: AsyncSession, tmp_path: Path
):
    store = LocalFileSnapshotStore(tmp_path / "snaps")
    reg = ConnectorRegistry()
    reg.register("flaky", FlakyConnector)

    src_ok = await register_source(
        db_session,
        Source(
            name="OK Source",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/ok",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
        ),
    )
    run_ok = await run_source_ingestion(db_session, src_ok.id, snapshot_store=store, registry=reg)
    assert run_ok is not None and run_ok.status == "succeeded"
    assert run_ok.items_new == 1
    assert len((await db_session.scalars(select(Opportunity))).all()) == 0

    src_bad = await register_source(
        db_session,
        Source(
            name="Bad Source",
            connector_type="api",
            connector_key="flaky",
            base_url="https://api.example.org/bad",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            config_json={"fail": True},
        ),
    )
    for _ in range(MAX_CONSECUTIVE_FAILURES):
        run_bad = await run_source_ingestion(
            db_session, src_bad.id, snapshot_store=store, registry=reg
        )
        assert run_bad is not None and run_bad.status == "failed"

    refreshed = await db_session.scalar(select(Source).where(Source.id == src_bad.id))
    assert refreshed is not None
    assert refreshed.circuit_state == "open"
    assert refreshed.health_status == "unhealthy"
    assert len((await db_session.scalars(select(IngestionError))).all()) == MAX_CONSECUTIVE_FAILURES
    assert len((await db_session.scalars(select(SourceRun))).all()) == MAX_CONSECUTIVE_FAILURES + 1


async def test_admin_sources_rbac(db_session: AsyncSession):
    app = create_app()
    current_role = {"role": "user"}

    async def override_db():
        yield db_session

    async def override_user():
        return AuthenticatedPrincipal(
            user_id="00000000-0000-0000-0000-000000000001",
            email="u@example.org",
            role=current_role["role"],  # type: ignore[arg-type]
            raw_claims={},
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_settings] = lambda: Settings()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Regular user blocked from all admin source endpoints
        assert (await client.get("/api/v1/admin/sources")).status_code == 403
        assert (await client.get("/api/v1/admin/sources/health")).status_code == 403

        # Reviewer can read health & list sources, cannot create/approve/enable
        current_role["role"] = "reviewer"
        assert (await client.get("/api/v1/admin/sources")).status_code == 200
        assert (await client.get("/api/v1/admin/sources/health")).status_code == 200
        assert (await client.get("/api/v1/admin/sources/candidates/counts")).status_code == 200
        create_body = {
            "name": "Grants.gov Pilot",
            "connector_type": "api",
            "connector_key": "grants_gov_api",
            "base_url": "https://api.grants.gov/v1/api/search2",
            "permission_status": "pending",
        }
        assert (await client.post("/api/v1/admin/sources", json=create_body)).status_code == 403

        # Admin can create, approve, enable, and disable
        current_role["role"] = "admin"
        created = await client.post("/api/v1/admin/sources", json=create_body)
        assert created.status_code == 201
        src_id = created.json()["id"]

        # Enabling before approval fails with 400
        assert (await client.post(f"/api/v1/admin/sources/{src_id}/enable")).status_code == 400

        approved = await client.post(
            f"/api/v1/admin/sources/{src_id}/approve",
            json={"permission_status": "official_api", "permission_notes": "Public API"},
        )
        assert approved.status_code == 200
        assert approved.json()["access_policy_approved"] is True

        enabled = await client.post(f"/api/v1/admin/sources/{src_id}/enable")
        assert enabled.status_code == 200
        assert enabled.json()["is_enabled"] is True

        disabled = await client.post(f"/api/v1/admin/sources/{src_id}/disable")
        assert disabled.status_code == 200
        assert disabled.json()["is_enabled"] is False
