"""Phase 7C.3.2 unit tests for multilingual search EXISTS subquery & guards."""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import Category, Opportunity, OpportunityTranslation
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app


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


async def test_multilingual_search_no_duplicates_and_trust_guards(db_session: AsyncSession):
    cat = await db_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None

    pub = Opportunity(
        category_id=cat.id,
        canonical_slug="ml-pub-opp",
        title="Global Energy Fellowship",
        summary="Open to researchers.",
        language_code="en",
        verification_status="verified",
        is_published=True,
    )
    hidden = Opportunity(
        category_id=cat.id,
        canonical_slug="ml-hidden-opp",
        title="Hidden Draft Grant",
        language_code="en",
        verification_status="pending_review",
        is_published=False,
    )
    db_session.add_all([pub, hidden])
    await db_session.flush()

    # Two reviewed translations on the same opportunity (MUST NOT duplicate rows!)
    db_session.add_all(
        [
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="fr",
                title="Bourse mondiale sur l'énergie",
                summary="Ouverte aux chercheurs.",
                translation_source="human",
                is_stale=False,
            ),
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="es",
                title="Beca global de energía",
                summary="Abierta a investigadores.",
                translation_source="ai_reviewed",
                is_stale=False,
            ),
            # Stale translation (MUST NOT match)
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="de",
                title="Veraltetes Quantenstipendium",
                translation_source="human",
                is_stale=True,
            ),
            # Unreviewed AI translation (excluded by default, included only on opt-in)
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="ja",
                title="再生可能エネルギー奨学金",
                translation_source="ai_unreviewed",
                is_stale=False,
            ),
            # Human translation on unpublished parent (MUST NEVER leak)
            OpportunityTranslation(
                opportunity_id=hidden.id,
                language_code="fr",
                title="Bourse secrète non publiée",
                translation_source="human",
                is_stale=False,
            ),
        ]
    )
    await db_session.commit()

    app = create_app()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Match canonical English + 2 reviewed translations -> total MUST be 1 (no dupes!)
        r_en = await client.get("/api/v1/search", params={"q": "Energy"})
        assert r_en.status_code == 200
        assert r_en.json()["total"] == 1
        assert [i["canonical_slug"] for i in r_en.json()["items"]] == ["ml-pub-opp"]

        # 2. Match reviewed French translation
        r_fr = await client.get("/api/v1/search", params={"q": "Bourse mondiale", "lang": "fr"})
        assert r_fr.status_code == 200
        assert r_fr.json()["total"] == 1

        # 3. Unpublished parent NEVER exposed via translation match
        r_hidden = await client.get("/api/v1/search", params={"q": "secrète"})
        assert r_hidden.status_code == 200
        assert r_hidden.json()["total"] == 0

        # 4. Stale translation NEVER matches
        r_stale = await client.get("/api/v1/search", params={"q": "Quantenstipendium"})
        assert r_stale.status_code == 200
        assert r_stale.json()["total"] == 0

        # 5. Unreviewed AI CJK translation excluded by default, returned on opt-in
        r_ja_default = await client.get("/api/v1/search", params={"q": "奨学金"})
        assert r_ja_default.status_code == 200
        assert r_ja_default.json()["total"] == 0

        r_ja_opt_in = await client.get(
            "/api/v1/search",
            params={"q": "奨学金", "include_unreviewed_translations": True},
        )
        assert r_ja_opt_in.status_code == 200
        assert r_ja_opt_in.json()["total"] == 1

        # 6. Invalid BCP 47 lang returns HTTP 422
        r_bad_lang = await client.get("/api/v1/search", params={"q": "Energy", "lang": "123"})
        assert r_bad_lang.status_code == 422
