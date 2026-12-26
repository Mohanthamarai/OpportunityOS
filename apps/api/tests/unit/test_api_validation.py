import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import Category, Opportunity
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app


@pytest.fixture
async def seeded_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await seed_categories(session)
        hack = await session.scalar(select(Category).where(Category.slug == "hackathon"))
        grant = await session.scalar(select(Category).where(Category.slug == "grant"))
        assert hack and grant

        session.add_all(
            [
                Opportunity(
                    category_id=hack.id,
                    canonical_slug="quantum-title-match",
                    title="Quantum Computing Hackathon",
                    summary="Build software in 48 hours.",
                    description="General global student sprint.",
                    format="online",
                    verification_status="verified",
                    lifecycle_status="open",
                    is_published=True,
                ),
                Opportunity(
                    category_id=grant.id,
                    canonical_slug="climate-summary-match",
                    title="European Innovation Fund",
                    summary="Supports early-stage climate adaptation teams.",
                    description="Detailed grant guidelines focusing on renewable storage.",
                    format="hybrid",
                    verification_status="verified",
                    lifecycle_status="upcoming",
                    is_published=True,
                ),
            ]
        )
        await session.commit()
        yield session

    await engine.dispose()


@pytest.fixture
async def client(seeded_session: AsyncSession):
    app = create_app()

    async def override_db():
        yield seeded_session

    app.dependency_overrides[get_db_session] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def test_invalid_query_enums_return_422(client: AsyncClient):
    assert (await client.get("/api/v1/opportunities?category=nonexistent")).status_code == 422
    assert (await client.get("/api/v1/opportunities?format=telepathic")).status_code == 422
    assert (await client.get("/api/v1/opportunities?lifecycle_status=unknown")).status_code == 422
    assert (await client.get("/api/v1/opportunities?country=12")).status_code == 422
    assert (await client.get("/api/v1/opportunities?limit=500")).status_code == 422


async def test_search_matches_title_summary_and_description(client: AsyncClient):
    r_title = await client.get("/api/v1/search?q=Quantum")
    assert r_title.status_code == 200
    assert [i["canonical_slug"] for i in r_title.json()["items"]] == ["quantum-title-match"]

    r_summary = await client.get("/api/v1/search?q=adaptation")
    assert r_summary.status_code == 200
    assert [i["canonical_slug"] for i in r_summary.json()["items"]] == ["climate-summary-match"]

    r_desc = await client.get("/api/v1/search?q=renewable")
    assert r_desc.status_code == 200
    assert [i["canonical_slug"] for i in r_desc.json()["items"]] == ["climate-summary-match"]


async def test_pagination_limits_and_offsets(client: AsyncClient):
    r1 = await client.get("/api/v1/opportunities?limit=1&offset=0")
    r2 = await client.get("/api/v1/opportunities?limit=1&offset=1")
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["total"] == 2
    assert len(r1.json()["items"]) == 1
    assert len(r2.json()["items"]) == 1
    assert r1.json()["items"][0]["id"] != r2.json()["items"][0]["id"]

    # Out-of-range limit/offset rejected cleanly with 422 (prevents BIGINT overflow / DoS scans)
    assert (await client.get("/api/v1/opportunities?limit=0")).status_code == 422
    assert (await client.get("/api/v1/opportunities?limit=101")).status_code == 422
    assert (await client.get("/api/v1/opportunities?offset=-1")).status_code == 422
    assert (await client.get("/api/v1/opportunities?offset=100001")).status_code == 422
    assert (await client.get("/api/v1/search?q=Quantum&offset=100001")).status_code == 422

    # Offset past end returns empty page while preserving accurate total via fallback count
    past = await client.get("/api/v1/opportunities?limit=20&offset=50")
    assert past.status_code == 200
    assert past.json()["items"] == []
    assert past.json()["total"] == 2
    assert past.json()["offset"] == 50

    search_past = await client.get("/api/v1/search?q=Quantum&limit=10&offset=5")
    assert search_past.status_code == 200
    assert search_past.json()["items"] == []
    assert search_past.json()["total"] == 1
    assert search_past.json()["offset"] == 5
