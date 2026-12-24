import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import Category, FieldEvidence, Opportunity, OpportunitySource
from opportunityos.db.seed_categories import CANONICAL_CATEGORIES, seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_categories(session)
        yield session

    await engine.dispose()


@pytest.fixture
async def client(db_session: AsyncSession):
    app = create_app()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def test_health_endpoint(client: AsyncClient):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_seed_creates_15_canonical_categories(client: AsyncClient):
    resp = await client.get("/api/v1/categories")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == len(CANONICAL_CATEGORIES) == 15
    slugs = {item["slug"] for item in data}
    assert {"hackathon", "scholarship", "internship", "fellowship", "volunteering"} <= slugs


async def test_unverified_cannot_be_published_db_constraint(db_session: AsyncSession):
    from sqlalchemy import select

    cat = await db_session.scalar(select(Category).where(Category.slug == "hackathon"))
    assert cat is not None

    bad_opp = Opportunity(
        category_id=cat.id,
        canonical_slug="should-fail-constraint",
        title="Unverified Published Item",
        verification_status="pending_review",
        lifecycle_status="open",
        is_published=True,
    )
    db_session.add(bad_opp)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_public_endpoints_hide_unverified_and_preserve_nulls(
    client: AsyncSession, db_session: AsyncSession
):
    from sqlalchemy import select

    cat = await db_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None

    hidden = Opportunity(
        category_id=cat.id,
        canonical_slug="pending-scholarship",
        title="Hidden Pending Scholarship",
        verification_status="pending_review",
        lifecycle_status="draft",
        is_published=False,
    )
    published = Opportunity(
        category_id=cat.id,
        canonical_slug="verified-scholarship",
        title="Verified Global Scholarship",
        summary="Test fixture opportunity for Phase 1 verification.",
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
        is_global=True,
        official_url="https://example.org/scholarship",
        # deadline_at and reward_amount intentionally omitted -> MUST remain NULL
    )
    published.sources.append(
        OpportunitySource(
            original_url="https://example.org/scholarship",
            canonical_url="https://example.org/scholarship",
            is_primary=True,
        )
    )
    published.evidences.append(
        FieldEvidence(
            field_name="title",
            extracted_value_json='"Verified Global Scholarship"',
            evidence_snippet="Verified Global Scholarship",
            extraction_method="api_map",
            verified_by_human=True,
        )
    )
    db_session.add_all([hidden, published])
    await db_session.commit()

    list_resp = await client.get("/api/v1/opportunities")
    assert list_resp.status_code == 200
    payload = list_resp.json()
    assert payload["total"] == 1
    item = payload["items"][0]
    assert item["canonical_slug"] == "verified-scholarship"
    assert item["deadline_at"] is None
    assert item["reward_amount"] is None

    hidden_resp = await client.get("/api/v1/opportunities/pending-scholarship")
    assert hidden_resp.status_code == 404

    detail_resp = await client.get("/api/v1/opportunities/verified-scholarship")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert len(detail["sources"]) == 1
    assert len(detail["evidences"]) == 1
    assert detail["evidences"][0]["evidence_snippet"] == "Verified Global Scholarship"
