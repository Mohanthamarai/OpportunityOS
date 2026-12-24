import json
import socket
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import (
    Category,
    FieldVerificationState,
    Opportunity,
    OpportunityCandidate,
    Source,
    SourceCategory,
    SourceRun,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.connectors.base import (
    AuthConfigurationError,
    SourceConfig,
)
from opportunityos.modules.connectors.registry import connector_registry
from opportunityos.modules.connectors.reliefweb_api import ReliefWebConnector
from opportunityos.modules.connectors.ukri_gtr_api import UkriGtrConnector
from opportunityos.modules.connectors.unv_api import UnvAwaitingCredentialsConnector
from opportunityos.modules.sources.service import register_source


def _pub_resolver(_host: str, _port: int):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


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


def test_registry_includes_phase7b_connectors():
    keys = set(connector_registry.keys())
    assert {"reliefweb_api", "ukri_gtr_api", "unv_api"} <= keys


async def test_reliefweb_training_and_jobs_filter(monkeypatch: pytest.MonkeyPatch):
    cfg_jobs = SourceConfig(
        source_id="rw-jobs",
        name="ReliefWeb Jobs",
        connector_key="reliefweb_api",
        connector_type="api",
        base_url="https://api.reliefweb.int/v2/jobs",
        permission_status="official_api",
        access_policy_approved=True,
        auth_method="api_key_query",
        auth_env_key="RELIEFWEB_APPNAME",
        options={"resource": "jobs", "limit": 10},
    )
    monkeypatch.delenv("RELIEFWEB_APPNAME", raising=False)
    with pytest.raises(AuthConfigurationError):
        await ReliefWebConnector(cfg_jobs, resolver=_pub_resolver).fetch()

    monkeypatch.setenv("RELIEFWEB_APPNAME", "opportunityos-test")
    captured_requests: list[tuple[str, dict]] = []

    fixture = {
        "totalCount": 20,
        "data": [
            {
                "id": "101",
                "fields": {
                    "title": "AI Policy Intern",
                    "url": "https://reliefweb.int/job/101",
                    "type": [{"id": 266, "name": "Internship"}],
                    "date": {"closing": "2027-02-01T00:00:00+00:00"},
                    "source": [{"name": "UN OCHA"}],
                    "country": [{"iso3": "KEN"}],
                },
            },
            {
                "id": "102",
                "fields": {
                    "title": "Community Field Volunteer",
                    "url": "https://reliefweb.int/job/102",
                    "type": [{"id": 267, "name": "Volunteer Opportunity"}],
                    "source": [{"name": "UNV"}],
                },
            },
            {
                "id": "103",
                "fields": {
                    "title": "Senior Logistics Officer",
                    "url": "https://reliefweb.int/job/103",
                    "type": [{"id": 263, "name": "Job"}],
                },
            },
            {
                "id": "104",
                "fields": {
                    "title": "Independent Evaluation Consultant",
                    "url": "https://reliefweb.int/job/104",
                    "type": [{"id": 264, "name": "Consultancy"}],
                },
            },
            {
                "id": "105",
                "fields": {
                    "title": "Missing Type Field Posting",
                    "url": "https://reliefweb.int/job/105",
                },
            },
            {
                "id": "106",
                "fields": {
                    "title": "Unexpected Type Shape",
                    "url": "https://reliefweb.int/job/106",
                    "type": "Internship",  # malformed non-list shape MUST be excluded
                },
            },
            {
                "id": "107",
                "fields": {
                    "title": "Publish API Shape Only",
                    "url": "https://reliefweb.int/job/107",
                    "job_type": [{"name": "Internship"}],  # wrong field MUST be ignored
                },
            },
        ],
    }

    def handler(req: httpx.Request) -> httpx.Response:
        captured_requests.append((str(req.url), json.loads(req.content.decode("utf-8"))))
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=json.dumps(fixture).encode(),
        )

    conn = ReliefWebConnector(
        cfg_jobs,
        transport=httpx.MockTransport(handler),
        resolver=_pub_resolver,
    )
    payloads = await conn.fetch()
    assert len(captured_requests) == 1
    req_url, req_body = captured_requests[0]
    assert "appname=opportunityos-test" in req_url
    assert req_body["filter"] == {
        "field": "type.name",
        "value": ["Internship", "Volunteer Opportunity"],
        "operator": "OR",
    }
    assert conn.get_next_cursor() == "10"

    records = conn.parse(payloads[0])
    assert [r.external_id for r in records] == ["101", "102"]

    intern = conn.validate(conn.normalize(records[0], payloads[0]))
    assert intern.category_slugs == ["internship"]
    assert intern.organizer_name == "UN OCHA"
    assert intern.deadline_at is not None
    assert intern.raw_metadata["original_job_types"] == ["Internship"]

    vol = conn.validate(conn.normalize(records[1], payloads[0]))
    assert vol.category_slugs == ["volunteering"]
    assert vol.deadline_at is None
    assert vol.raw_metadata["original_job_types"] == ["Volunteer Opportunity"]

    # Unapproved appname (HTTP 403) surfaces AuthConfigurationError
    conn_403 = ReliefWebConnector(
        cfg_jobs,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(403, headers={"content-type": "application/json"})
        ),
        resolver=_pub_resolver,
    )
    with pytest.raises(AuthConfigurationError):
        await conn_403.fetch()


async def test_ukri_gtr_marks_awarded_reference_and_never_sets_deadline():
    fixture = {
        "nextPage": 2,
        "awards": [
            {
                "id": "UKRI-001",
                "grantReference": "EP/X12345/1",
                "title": "Quantum Algorithms Research Project",
                "abstractText": "Funded research award.",
                "startDate": "2026-01-01",
                "endDate": "2029-12-31",  # MUST NOT become application deadline!
                "fundingAmount": "750000",
                "status": "Active",
            }
        ],
    }
    cfg = SourceConfig(
        source_id="ukri-1",
        name="UKRI GtR",
        connector_key="ukri_gtr_api",
        connector_type="api",
        base_url="https://gtr.ukri.org/api/v3/awards",
        permission_status="official_api",
        access_policy_approved=True,
    )
    conn = UkriGtrConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(fixture).encode(),
            )
        ),
        resolver=_pub_resolver,
    )
    payloads = await conn.fetch()
    assert conn.get_next_cursor() == "2"
    rec = conn.parse(payloads[0])[0]
    cand = conn.validate(conn.normalize(rec, payloads[0]))
    assert cand.source_external_status == "awarded_reference"
    assert cand.deadline_at is None  # Project endDate NEVER mapped to deadline!
    assert cand.application_url is None
    assert cand.reward_amount_max == Decimal("750000")
    assert cand.reward_currency == "GBP"


async def test_unv_connector_honestly_reports_awaiting_credentials():
    cfg = SourceConfig(
        source_id="unv-1",
        name="UNV",
        connector_key="unv_api",
        connector_type="api",
        base_url="https://apidata.unv.org/",
        permission_status="official_api",
        access_policy_approved=True,
    )
    conn = UnvAwaitingCredentialsConnector(cfg)
    health = await conn.health_check()
    assert health.healthy is False
    assert "awaiting_credentials" in health.message
    with pytest.raises(AuthConfigurationError):
        await conn.fetch()


async def test_coverage_intelligence_separates_all_six_layers(db_session: AsyncSession):
    now = datetime.now(UTC)
    cat_course = await db_session.scalar(select(Category).where(Category.slug == "course"))
    cat_grant = await db_session.scalar(select(Category).where(Category.slug == "grant"))
    assert cat_course and cat_grant

    fresh_src = await register_source(
        db_session,
        Source(
            name="Fresh Source",
            connector_type="api",
            connector_key="reliefweb_api",
            base_url="https://api.reliefweb.int/v2/training",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            health_status="healthy",
            last_success_at=now - timedelta(hours=2),
        ),
    )
    stale_src = await register_source(
        db_session,
        Source(
            name="Stale Source",
            connector_type="api",
            connector_key="ukri_gtr_api",
            base_url="https://gtr.ukri.org/api/v3/awards",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            health_status="degraded",
            last_success_at=now - timedelta(days=5),
        ),
    )
    await register_source(
        db_session,
        Source(
            name="Disabled Unapproved",
            connector_type="api",
            connector_key="unv_api",
            base_url="https://apidata.unv.org/",
            permission_status="pending",
            access_policy_approved=False,
            is_enabled=False,
        ),
    )
    db_session.add_all(
        [
            SourceCategory(source_id=fresh_src.id, category_id=cat_course.id),
            SourceCategory(source_id=stale_src.id, category_id=cat_grant.id),
            SourceRun(source_id=fresh_src.id, status="succeeded", items_fetched=0),
            OpportunityCandidate(
                source_id=fresh_src.id,
                original_url="https://reliefweb.int/t/1",
                canonical_url="https://reliefweb.int/t/1",
                content_hash="1" * 64,
                title="Online Course",
                status="pending_review",
                is_published=False,
            ),
            OpportunityCandidate(
                source_id=stale_src.id,
                original_url="https://gtr.ukri.org/projects?ref=UKRI-1",
                canonical_url="https://gtr.ukri.org/projects?ref=UKRI-1",
                content_hash="2" * 64,
                title="UKRI Awarded Grant",
                source_external_status="awarded_reference",
                status="pending_review",
                is_published=False,
            ),
            Opportunity(
                category_id=cat_course.id,
                canonical_slug="live-verified-course",
                title="Verified Open Course",
                verification_status="verified",
                lifecycle_status="open",
                is_published=True,
            ),
            Opportunity(
                category_id=cat_grant.id,
                canonical_slug="hist-ukri-award",
                title="Historical UKRI Award",
                verification_status="verified",
                lifecycle_status="unknown",
                source_external_status="awarded_reference",
                is_published=True,
            ),
            FieldVerificationState(field_name="title", status="verified"),
        ]
    )
    await db_session.commit()

    app = create_app()
    role = {"role": "user"}

    async def override_db():
        yield db_session

    async def override_user():
        return AuthenticatedPrincipal(
            user_id="11111111-1111-4111-8111-1111111111aa",
            email="a@example.org",
            role=role["role"],  # type: ignore[arg-type]
            raw_claims={},
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_settings] = lambda: Settings()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/v1/admin/coverage")).status_code == 403
        role["role"] = "auditor"
        resp = await client.get("/api/v1/admin/coverage?freshness_window_hours=48")
        assert resp.status_code == 200
        d = resp.json()
        assert d["configured_approved_sources"] == 2
        assert d["operational_fresh_sources"] == 1
        assert d["stale_sources"] == 1
        assert d["discovered_candidates_total"] == 2
        assert d["verified_fields_total"] == 1
        assert d["published_verified_opportunities"] == 1
        assert d["historical_reference_opportunities"] == 1
