import os

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.models import Category, Opportunity
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        os.environ.get("RUN_POSTGRES_TESTS") != "1",
        reason="Set RUN_POSTGRES_TESTS=1 with a migrated PostgreSQL DATABASE_URL to run.",
    ),
]


@pytest.fixture
async def pg_session():
    database_url = os.environ["DATABASE_URL"]
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def test_extensions_and_gin_indexes_exist(pg_session: AsyncSession):
    ext = await pg_session.scalar(
        text("SELECT extname FROM pg_extension WHERE extname = 'pg_trgm'")
    )
    assert ext == "pg_trgm"

    indexes = (
        await pg_session.scalars(
            text(
                "SELECT indexname FROM pg_indexes "
                "WHERE tablename = 'opportunities' "
                "AND indexdef ILIKE '%USING gin%'"
            )
        )
    ).all()
    assert "ix_opportunities_search_vector" in indexes
    assert "ix_opportunities_title_trgm" in indexes


async def test_fts_trigger_ranking_constraints_and_nulls(pg_session: AsyncSession):
    cat = await pg_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None
    category_id = cat.id

    # Publish constraint enforced on PostgreSQL
    bad = Opportunity(
        category_id=category_id,
        canonical_slug="pg-test-unverified-published",
        title="Illegal",
        verification_status="pending_review",
        lifecycle_status="draft",
        is_published=True,
    )
    pg_session.add(bad)
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()

    title_hit = Opportunity(
        category_id=category_id,
        canonical_slug="pg-fts-title-hit",
        title="Global Robotics Fellowship",
        summary="Open to undergraduate students.",
        description="Annual cohort.",
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
    )
    desc_hit = Opportunity(
        category_id=category_id,
        canonical_slug="pg-fts-desc-hit",
        title="International Science Program",
        summary="Cross-disciplinary initiative.",
        description="Includes optional robotics tracks and mentoring.",
        verification_status="verified",
        lifecycle_status="open",
        is_published=True,
    )
    pg_session.add_all([title_hit, desc_hit])
    await pg_session.commit()

    app = create_app()

    async def override_db():
        yield pg_session

    app.dependency_overrides[get_db_session] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/search?q=robotics")
        assert resp.status_code == 200
        items = resp.json()["items"]
        # Title match (weight A) must rank above description match (weight C)
        slugs = [i["canonical_slug"] for i in items]
        assert slugs.index("pg-fts-title-hit") < slugs.index("pg-fts-desc-hit")
        # Unknown fields remain NULL
        assert items[0]["deadline_at"] is None
        assert items[0]["reward_amount"] is None

    # Clean up test rows
    await pg_session.delete(title_hit)
    await pg_session.delete(desc_hit)
    await pg_session.commit()


async def test_phase7b_migration_0008_constraints(pg_session: AsyncSession):
    from decimal import Decimal

    from opportunityos.db.models import OpportunityEligibilityCountry

    cat = await pg_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None
    category_id = cat.id

    # Positive fee without currency rejected by PostgreSQL CHECK constraint
    bad_fee = Opportunity(
        category_id=category_id,
        canonical_slug="pg-0008-bad-fee",
        title="Bad Fee",
        fee_amount=Decimal("25.00"),
        fee_currency=None,
    )
    pg_session.add(bad_fee)
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()

    # Valid zero fee with NULL currency + original_deadline_text + eligibility row
    good = Opportunity(
        category_id=category_id,
        canonical_slug="pg-0008-good",
        title="Good 0008 Opp",
        fee_amount=Decimal("0.00"),
        fee_currency=None,
        original_deadline_text="Rolling admission",
    )
    pg_session.add(good)
    await pg_session.flush()
    good_id = good.id
    rule = OpportunityEligibilityCountry(
        opportunity_id=good_id, country_code="US", rule_type="included"
    )
    pg_session.add(rule)
    await pg_session.commit()

    # Duplicate (opportunity_id, country_code) rejected
    pg_session.add(
        OpportunityEligibilityCountry(
            opportunity_id=good_id, country_code="US", rule_type="excluded"
        )
    )
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()

    # Verify indexes from migration 0008 exist
    elig_indexes = set(
        (
            await pg_session.scalars(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE tablename = 'opportunity_eligibility_countries'"
                )
            )
        ).all()
    )
    assert "ix_opp_eligibility_country_rule_opp" in elig_indexes
    assert "ix_opportunity_eligibility_countries_opportunity_id" in elig_indexes

    stored_good = await pg_session.get(Opportunity, good_id)
    assert stored_good is not None
    await pg_session.delete(stored_good)
    await pg_session.commit()


async def test_phase7c_migration_0009_unaccent_and_trgm_indexes(pg_session: AsyncSession):
    ext = await pg_session.scalar(
        text("SELECT extname FROM pg_extension WHERE extname = 'unaccent'")
    )
    assert ext == "unaccent"

    tr_indexes = set(
        (
            await pg_session.scalars(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE tablename = 'opportunity_translations' "
                    "AND indexdef ILIKE '%USING gin%'"
                )
            )
        ).all()
    )
    assert "ix_opp_translations_title_trgm" in tr_indexes
    assert "ix_opp_translations_summary_trgm" in tr_indexes


async def test_phase7c_migration_0010_unaccent_and_multilingual_search(pg_session: AsyncSession):
    from opportunityos.db.models import OpportunityTranslation

    # Confirm new GIN indexes exist
    opp_indexes = set(
        (
            await pg_session.scalars(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE tablename = 'opportunities' AND indexdef ILIKE '%USING gin%'"
                )
            )
        ).all()
    )
    assert "ix_opportunities_summary_trgm" in opp_indexes

    tr_indexes = set(
        (
            await pg_session.scalars(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE tablename = 'opportunity_translations' AND indexdef ILIKE '%USING gin%'"
                )
            )
        ).all()
    )
    assert "ix_opp_translations_search_vector" in tr_indexes

    cat = await pg_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None

    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="pg-ml-unaccent-opp",
        title="Förderung für Innovation",
        summary="Open international award.",
        language_code="de",
        verification_status="verified",
        is_published=True,
    )
    pg_session.add(opp)
    await pg_session.flush()
    opp_id = opp.id

    tr_es = OpportunityTranslation(
        opportunity_id=opp_id,
        language_code="es",
        title="Beca de innovación energética",
        summary="Convocatoria global.",
        translation_source="human",
        is_stale=False,
    )
    tr_fr = OpportunityTranslation(
        opportunity_id=opp_id,
        language_code="fr",
        title="Bourse d'énergie renouvelable",
        translation_source="ai_reviewed",
        is_stale=False,
    )
    pg_session.add_all([tr_es, tr_fr])
    await pg_session.commit()

    app = create_app()

    async def override_db():
        yield pg_session

    app.dependency_overrides[get_db_session] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Unaccented query matches accented German title
        r_de = await client.get("/api/v1/search", params={"q": "forderung"})
        assert r_de.status_code == 200
        assert "pg-ml-unaccent-opp" in [i["canonical_slug"] for i in r_de.json()["items"]]

        # Unaccented Spanish translation query matches with zero duplicate rows
        r_es = await client.get("/api/v1/search", params={"q": "energetica", "lang": "es"})
        assert r_es.status_code == 200
        slugs = [i["canonical_slug"] for i in r_es.json()["items"]]
        assert slugs.count("pg-ml-unaccent-opp") == 1

    stored = await pg_session.get(Opportunity, opp_id)
    assert stored is not None
    await pg_session.delete(stored)
    await pg_session.commit()
