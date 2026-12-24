from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.ssrf import ResponseLimitError
from opportunityos.db.base import Base
from opportunityos.db.models import (
    Category,
    Opportunity,
    OpportunityCandidate,
    OpportunityCategory,
    RawSnapshot,
    Source,
    SourceItem,
    Subcategory,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.modules.connectors.base import (
    BaseConnector,
    ConnectorHealth,
    ConnectorValidationError,
    NormalizedCandidate,
    ParsedRecord,
    RawFetchPayload,
    SourceConfig,
    SourcePermissionError,
)
from opportunityos.modules.connectors.registry import ConnectorRegistry
from opportunityos.modules.ingestion.normalize import (
    canonicalize_url,
    normalize_country_code,
    normalize_currency_code,
    normalize_datetime_utc,
    sha256_bytes,
)
from opportunityos.modules.ingestion.pipeline import stage_candidate
from opportunityos.modules.ingestion.snapshot_store import LocalFileSnapshotStore
from opportunityos.modules.sources.service import SourceRegistryError, register_source


class FakeApiConnector(BaseConnector):
    connector_key = "fake_api"
    connector_version = "1.0.0"
    parser_version = "1.0.0"

    async def discover(self) -> list[str]:
        return [self.config.base_url]

    async def fetch(self, *, cursor: str | None = None, since: datetime | None = None):
        raw = b'{"id":"ext-1","title":"Global AI Hackathon"}'
        self._next_cursor = "page-2"
        return [
            RawFetchPayload(
                source_id=self.config.source_id,
                source_url=self.config.base_url,
                canonical_url=canonicalize_url(self.config.base_url) or self.config.base_url,
                fetched_at=datetime.now(UTC),
                content_type="application/json",
                raw_bytes=raw,
                content_hash=sha256_bytes(raw),
                http_status=200,
                response_headers={"authorization": "Bearer should-be-redacted"},
                external_id="ext-1",
            )
        ]

    def parse(self, payload: RawFetchPayload) -> list[ParsedRecord]:
        return [
            ParsedRecord(
                external_id=payload.external_id,
                source_url=payload.source_url,
                raw_fields={"title": "Global AI Hackathon"},
            )
        ]

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        return NormalizedCandidate(
            source_id=payload.source_id,
            external_id=record.external_id,
            original_url=payload.source_url,
            canonical_url=payload.canonical_url,
            content_hash=payload.content_hash,
            connector_version=self.connector_version,
            parser_version=self.parser_version,
            title=record.raw_fields["title"],
            category_slugs=list(self.config.default_category_slugs),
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


def test_normalization_preserves_nulls_and_strips_tracking_params():
    assert (
        canonicalize_url("https://Example.ORG/events/ai/?utm_source=x&b=2&a=1&ref=mail")
        == "https://example.org/events/ai?a=1&b=2"
    )
    assert canonicalize_url("javascript:alert(1)") is None
    assert normalize_country_code(" us ") == "US"
    assert normalize_country_code("USA") is None
    assert normalize_currency_code("usd") == "USD"
    assert normalize_currency_code("$$") is None

    dt, tz_hint = normalize_datetime_utc("2027-01-15T18:30:00+05:30")
    assert dt == datetime(2027, 1, 15, 13, 0, tzinfo=UTC)
    assert tz_hint is not None

    bad_dt, bad_tz = normalize_datetime_utc("sometime next spring")
    assert bad_dt is None
    assert bad_tz is None


async def test_connector_contract_and_permission_gate():
    registry = ConnectorRegistry()
    registry.register("fake_api", FakeApiConnector)

    unapproved_cfg = SourceConfig(
        source_id="src-1",
        name="Unapproved",
        connector_key="fake_api",
        connector_type="api",
        base_url="https://api.example.org/opps",
        permission_status="pending",
        access_policy_approved=False,
    )
    with pytest.raises(SourcePermissionError):
        registry.build(unapproved_cfg)

    approved_cfg = unapproved_cfg.model_copy(
        update={
            "permission_status": "official_api",
            "access_policy_approved": True,
            "default_category_slugs": ("hackathon",),
        }
    )
    connector = registry.build(approved_cfg)
    assert (await connector.health_check()).healthy is True
    payloads = await connector.fetch()
    parsed = connector.parse(payloads[0])
    cand = connector.validate(connector.normalize(parsed[0], payloads[0]))
    assert cand.deadline_at is None
    assert cand.reward_amount_min is None
    assert connector.get_next_cursor() == "page-2"

    with pytest.raises(ConnectorValidationError):
        connector.validate(
            cand.model_copy(
                update={
                    "reward_amount_min": Decimal("500"),
                    "reward_amount_max": Decimal("100"),
                }
            )
        )


def test_local_snapshot_store_immutable_and_size_limited(tmp_path: Path):
    store = LocalFileSnapshotStore(tmp_path / "snaps", max_bytes=1024)
    raw = b'{"hello":"world"}'
    s1 = store.put_immutable(raw, extension="json", headers={"Authorization": "Bearer secret"})
    s2 = store.put_immutable(raw, extension="json")
    assert s1.content_hash == s2.content_hash == sha256_bytes(raw)
    assert s1.already_existed is False
    assert s2.already_existed is True
    assert s1.redacted_headers["authorization"] == "[REDACTED]"
    assert store.get_bytes(s1.storage_uri) == raw

    with pytest.raises(ResponseLimitError):
        store.put_immutable(b"x" * 2048, extension="json")

    with pytest.raises(ValueError):
        store.get_bytes("file://../../etc/passwd")


async def test_source_registry_blocks_unapproved_activation(db_session: AsyncSession):
    bad = Source(
        name="Blocked Source",
        connector_type="api",
        connector_key="fake_api",
        base_url="https://example.org",
        permission_status="pending",
        access_policy_approved=False,
        is_enabled=True,
    )
    with pytest.raises(SourceRegistryError):
        await register_source(db_session, bad)

    # DB CHECK constraint also blocks bypassing service layer
    db_session.add(bad)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Auth method requiring secret env key must specify env var name
    missing_env = Source(
        name="Needs Key",
        connector_type="api",
        connector_key="fake_api",
        base_url="https://example.org",
        permission_status="official_api",
        access_policy_approved=True,
        auth_method="api_key_header",
        auth_env_key=None,
        is_enabled=False,
    )
    with pytest.raises(SourceRegistryError):
        await register_source(db_session, missing_env)


async def test_idempotent_staging_external_id_dedup_and_never_published(
    db_session: AsyncSession, tmp_path: Path
):
    store = LocalFileSnapshotStore(tmp_path / "snaps")
    source = await register_source(
        db_session,
        Source(
            name="Official Pilot",
            connector_type="api",
            connector_key="fake_api",
            base_url="https://api.example.org/events",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
        ),
    )

    raw_v1 = b'{"id":"item-42","title":"Global AI Hackathon"}'
    payload_v1 = RawFetchPayload(
        source_id=source.id,
        source_url="https://api.example.org/events/42",
        canonical_url="https://api.example.org/events/42",
        fetched_at=datetime.now(UTC),
        content_type="application/json",
        raw_bytes=raw_v1,
        content_hash=sha256_bytes(raw_v1),
        http_status=200,
        response_headers={"authorization": "Bearer secret"},
        external_id="item-42",
    )
    cand_v1 = NormalizedCandidate(
        source_id=source.id,
        external_id="item-42",
        original_url=payload_v1.source_url,
        canonical_url=payload_v1.canonical_url,
        content_hash=payload_v1.content_hash,
        connector_version="1.0.0",
        parser_version="1.0.0",
        title="Global AI Hackathon",
        category_slugs=["hackathon"],
    )

    res1 = await stage_candidate(
        db_session, snapshot_store=store, payload=payload_v1, candidate=cand_v1
    )
    assert res1.outcome == "staged_new"
    assert res1.candidate_id is not None

    # Re-ingest identical payload -> idempotent skip
    res2 = await stage_candidate(
        db_session, snapshot_store=store, payload=payload_v1, candidate=cand_v1
    )
    assert res2.outcome == "unchanged_skipped"
    assert res2.candidate_id is None
    assert len((await db_session.scalars(select(RawSnapshot))).all()) == 1
    assert len((await db_session.scalars(select(SourceItem))).all()) == 1

    # Updated content hash on same (source_id, external_id) -> staged update
    raw_v2 = b'{"id":"item-42","title":"Global AI Hackathon 2027"}'
    payload_v2 = payload_v1.model_copy(
        update={"raw_bytes": raw_v2, "content_hash": sha256_bytes(raw_v2)}
    )
    cand_v2 = cand_v1.model_copy(
        update={"content_hash": sha256_bytes(raw_v2), "title": "Global AI Hackathon 2027"}
    )
    res3 = await stage_candidate(
        db_session, snapshot_store=store, payload=payload_v2, candidate=cand_v2
    )
    assert res3.outcome == "updated_existing_source_item"

    # Hard guarantee: zero opportunities created or auto-published
    assert len((await db_session.scalars(select(Opportunity))).all()) == 0
    staged_rows = (await db_session.scalars(select(OpportunityCandidate))).all()
    assert all(row.is_published is False for row in staged_rows)
    assert all(row.deadline_at is None for row in staged_rows)

    # DB constraint prevents publishing a candidate directly
    bad_cand = OpportunityCandidate(
        source_id=source.id,
        original_url="https://example.org/x",
        canonical_url="https://example.org/x",
        content_hash="a" * 64,
        title="Illegal Published Candidate",
        is_published=True,
    )
    db_session.add(bad_cand)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_cross_source_duplicate_suspect_and_multi_category_links(
    db_session: AsyncSession, tmp_path: Path
):
    store = LocalFileSnapshotStore(tmp_path / "snaps")
    cat_hack = await db_session.scalar(select(Category).where(Category.slug == "hackathon"))
    cat_res = await db_session.scalar(select(Category).where(Category.slug == "research_program"))
    assert cat_hack and cat_res

    sub = Subcategory(category_id=cat_hack.id, slug="ai-hackathon", name_en="AI Hackathons")
    existing = Opportunity(
        category_id=cat_hack.id,
        canonical_slug="international-ai-sprint",
        title="International AI Research Hackathon",
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
        country_code="US",
    )
    db_session.add_all([sub, existing])
    await db_session.flush()
    db_session.add_all(
        [
            OpportunityCategory(
                opportunity_id=existing.id,
                category_id=cat_hack.id,
                subcategory_id=sub.id,
                is_primary=True,
            ),
            OpportunityCategory(
                opportunity_id=existing.id,
                category_id=cat_res.id,
                is_primary=False,
            ),
        ]
    )
    source2 = await register_source(
        db_session,
        Source(
            name="Second Source",
            connector_type="rss",
            connector_key="fake_api",
            base_url="https://other.example.org/feed.xml",
            permission_status="rss_public",
            access_policy_approved=True,
            is_enabled=True,
        ),
    )

    raw = b"<item><title>International AI Research Hackathon</title></item>"
    payload = RawFetchPayload(
        source_id=source2.id,
        source_url="https://other.example.org/items/99",
        canonical_url="https://other.example.org/items/99",
        fetched_at=datetime.now(UTC),
        content_type="application/rss+xml",
        raw_bytes=raw,
        content_hash=sha256_bytes(raw),
    )
    cand = NormalizedCandidate(
        source_id=source2.id,
        original_url=payload.source_url,
        canonical_url=payload.canonical_url,
        content_hash=payload.content_hash,
        connector_version="1.0.0",
        parser_version="1.0.0",
        title="International AI Research Hackathon",
        country_code="US",
    )
    res = await stage_candidate(db_session, snapshot_store=store, payload=payload, candidate=cand)
    assert res.outcome == "duplicate_suspect"
    assert res.matched_opportunity_id == existing.id

    # Many-to-many links preserved
    links = (
        await db_session.scalars(
            select(OpportunityCategory).where(OpportunityCategory.opportunity_id == existing.id)
        )
    ).all()
    assert len(links) == 2
