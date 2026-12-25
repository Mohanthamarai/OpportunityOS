"""Phase 7C.3.3 unit tests: relevance ranking, public trust policy, locale fallback, LIKE escaping."""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import Category, Opportunity, OpportunityTranslation
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.intelligence.language import (
    expand_bcp47_fallback,
    needs_substring_search,
)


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


def test_bcp47_fallback_and_substring_script_detection():
    assert expand_bcp47_fallback("ta-IN") == ["ta-IN", "ta"]
    assert expand_bcp47_fallback("zh-Hans-CN") == ["zh-Hans-CN", "zh-Hans", "zh"]
    assert expand_bcp47_fallback("en") == ["en"]

    assert needs_substring_search("奨学金") is True
    assert needs_substring_search("장학금") is True
    assert needs_substring_search("ทุนการศึกษา") is True  # Thai
    assert needs_substring_search("Scholarship") is False


async def test_multilingual_search_trust_policy_ranking_locale_and_escaping(
    db_session: AsyncSession,
):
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
    desc_only = Opportunity(
        category_id=cat.id,
        canonical_slug="ml-desc-only",
        title="General Science Initiative",
        summary="Broad cohort.",
        description="Includes optional 奨学金 tracks.",
        language_code="en",
        verification_status="verified",
        is_published=True,
    )
    cjk_title = Opportunity(
        category_id=cat.id,
        canonical_slug="ml-cjk-title",
        title="国際 奨学金 プログラム",
        summary="Annual cohort.",
        language_code="ja",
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
    db_session.add_all([pub, desc_only, cjk_title, hidden])
    await db_session.flush()

    db_session.add_all(
        [
            # Exact regional translation ta-IN + base ta + unrelated sibling ta-SG
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="ta-IN",
                title="இந்தியா எரிசக்தி உதவித்தொகை",
                summary="ஆராய்ச்சியாளர்களுக்கு திறந்தது.",
                translation_source="human",
                is_stale=False,
            ),
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="ta",
                title="உலகளாவிய எரிசக்தி உதவித்தொகை",
                summary="அனைவருக்கும் திறந்தது.",
                translation_source="official",
                is_stale=False,
            ),
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="ta-SG",
                title="சிங்கப்பூர் எரிசக்தி உதவித்தொகை",
                translation_source="human",
                is_stale=False,
            ),
            # Reviewed French + Spanish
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
            # Stale translation (MUST NEVER match)
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="de",
                title="Veraltetes Quantenstipendium",
                translation_source="human",
                is_stale=True,
            ),
            # ai_unreviewed translation (MUST NEVER match in public search — override removed!)
            OpportunityTranslation(
                opportunity_id=pub.id,
                language_code="ko",
                title="미검토 AI 장학금",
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
        # 1. Zero duplicates across canonical + multiple translations
        r_en = await client.get("/api/v1/search", params={"q": "Energy"})
        assert r_en.status_code == 200
        assert r_en.json()["total"] == 1
        assert r_en.json()["items"][0]["matched_translation_language"] is None

        # 2. Exact locale priority: ta-IN beats base ta, and preserves canonical title/summary
        r_ta_in = await client.get("/api/v1/search", params={"q": "உதவித்தொகை", "lang": "ta-IN"})
        assert r_ta_in.status_code == 200
        item_ta = r_ta_in.json()["items"][0]
        assert item_ta["title"] == "Global Energy Fellowship"  # canonical preserved!
        assert item_ta["matched_translation_language"] == "ta-IN"
        assert item_ta["matched_translation_title"] == "இந்தியா எரிசக்தி உதவித்தொகை"
        assert item_ta["matched_translation_source"] == "human"

        # 3. Unrelated regional variant ta-SG MUST NOT match lang=ta-IN
        r_ta_sg = await client.get("/api/v1/search", params={"q": "சிங்கப்பூர்", "lang": "ta-IN"})
        assert r_ta_sg.status_code == 200
        assert r_ta_sg.json()["total"] == 0

        # 4. CJK title match ranks above description match (NOT deadline ordering)
        r_cjk = await client.get("/api/v1/search", params={"q": "奨学金"})
        assert r_cjk.status_code == 200
        assert [i["canonical_slug"] for i in r_cjk.json()["items"]] == [
            "ml-cjk-title",
            "ml-desc-only",
        ]

        # 5. ai_unreviewed strictly excluded even if caller attempts old override param
        r_unrev = await client.get(
            "/api/v1/search",
            params={"q": "미검토", "include_unreviewed_translations": True},
        )
        assert r_unrev.status_code == 200
        assert r_unrev.json()["total"] == 0

        # 6. Stale translation and unpublished parent strictly excluded
        assert (await client.get("/api/v1/search", params={"q": "Quantenstipendium"})).json()[
            "total"
        ] == 0
        assert (await client.get("/api/v1/search", params={"q": "secrète"})).json()["total"] == 0

        # 7. LIKE wildcard characters escaped literally
        assert (await client.get("/api/v1/search", params={"q": "%"})).json()["total"] == 0
        assert (await client.get("/api/v1/search", params={"q": "____"})).json()["total"] == 0

        # 8. Invalid BCP 47 lang returns HTTP 422
        assert (
            await client.get("/api/v1/search", params={"q": "Energy", "lang": "123"})
        ).status_code == 422
