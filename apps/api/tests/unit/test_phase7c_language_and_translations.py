"""Phase 7C.2 unit tests: BCP 47 tags, script detection, and translation provenance/staleness."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import Category, Opportunity
from opportunityos.db.seed_categories import seed_categories
from opportunityos.modules.intelligence.language import (
    detect_language,
    is_cjk_text,
    normalize_bcp47_tag,
)
from opportunityos.modules.intelligence.translations import (
    compute_source_content_hash,
    mark_stale_translations,
    upsert_translation,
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


def test_bcp47_normalization_and_validation():
    assert normalize_bcp47_tag("en") == "en"
    assert normalize_bcp47_tag("zh_hans_cn") == "zh-Hans-CN"
    assert normalize_bcp47_tag("pt-br") == "pt-BR"
    assert normalize_bcp47_tag("  ") is None
    assert normalize_bcp47_tag(None) is None
    with pytest.raises(ValueError):
        normalize_bcp47_tag("invalid_tag_1234567890")
    with pytest.raises(ValueError):
        normalize_bcp47_tag("123")


def test_expanded_script_detection_and_cjk_flag():
    assert detect_language("இளைஞர் உதவித்தொகை").language_code == "ta"
    assert detect_language("장학금 신청 마감일").language_code == "ko"
    assert detect_language("छात्रवृत्ति आवेदन").language_code == "hi"
    assert detect_language("منحة دراسية").language_code == "ar"
    assert detect_language("奨学金プログラム").language_code == "ja"
    assert detect_language("奖学金申请").language_code == "zh"
    assert detect_language("bolsa de estudos com prazo de inscrição").language_code == "pt"

    assert is_cjk_text("奨学金") is True
    assert is_cjk_text("장학금") is True
    assert is_cjk_text("奖学金") is True
    assert is_cjk_text("Global Scholarship") is False


async def test_translation_provenance_staleness_and_verification_isolation(
    db_session: AsyncSession,
):
    cat = await db_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None

    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="phase7c-bcp47-opp",
        title="Global Youth Fellowship",
        summary="Open to students.",
        language_code="en",
        verification_status="pending_review",
        is_published=False,
    )
    db_session.add(opp)
    await db_session.commit()

    original_hash = compute_source_content_hash(opp)
    tr = await upsert_translation(
        db_session,
        opportunity=opp,
        target_language="zh_hans_cn",
        title="全球青年奖学金",
        summary="面向学生开放。",
        translation_source="ai_unreviewed",
        provider="mock",
        model="mock-v1",
        prompt_version="tr-v1",
    )
    await db_session.commit()

    assert tr.language_code == "zh-Hans-CN"
    assert tr.source_language_tag == "en"
    assert tr.source_content_hash == original_hash
    assert tr.is_stale is False
    assert tr.provider == "mock"
    assert tr.model == "mock-v1"
    # Translations MUST NEVER verify or publish the parent opportunity
    assert opp.verification_status == "pending_review"
    assert opp.is_published is False

    # Changing canonical source text marks translation stale
    opp.title = "Global Youth Research Fellowship"
    flagged = await mark_stale_translations(db_session, opp)
    await db_session.commit()
    assert flagged == 1
    assert tr.is_stale is True

    # Invalid translation source rejected
    with pytest.raises(ValueError):
        await upsert_translation(
            db_session,
            opportunity=opp,
            target_language="ta",
            title="உதவித்தொகை",
            translation_source="auto_published",
        )
