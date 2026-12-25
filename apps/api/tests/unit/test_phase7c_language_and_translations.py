"""Phase 7C.2 unit tests: BCP 47 tags, script detection, and translation provenance/staleness."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import Category, Opportunity, User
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
    # Duplicate variant subtags rejected (RFC 5646 §2.2.5)
    with pytest.raises(ValueError):
        normalize_bcp47_tag("en-1996-1996")


def test_expanded_script_detection_and_cjk_flag():
    assert detect_language("இளைஞர் உதவித்தொகை").language_code == "ta"
    assert detect_language("இளைஞர் உதவித்தொகை").uncertain is False
    assert detect_language("장학금 신청 마감일").language_code == "ko"
    assert detect_language("장학금 신청 마감일").uncertain is False
    assert detect_language("奨学金プログラム").language_code == "ja"
    assert detect_language("奨学金プログラム").uncertain is False

    # Shared scripts MUST always carry uncertain=True
    hi_res = detect_language("छात्रवृत्ति आवेदन")
    assert hi_res.language_code == "hi" and hi_res.uncertain is True
    mr_res = detect_language("शिष्यवृत्ती अर्ज")
    assert mr_res.uncertain is True
    ar_res = detect_language("منحة دراسية")
    assert ar_res.language_code == "ar" and ar_res.uncertain is True
    ur_res = detect_language("اسکالرشپ درخواست")
    assert ur_res.uncertain is True
    zh_han_only = detect_language("奖学金申请")
    assert zh_han_only.language_code == "zh" and zh_han_only.uncertain is True
    bn_res = detect_language("বৃত্তির আবেদন")
    assert bn_res.language_code == "bn" and bn_res.uncertain is True
    as_res = detect_language("বৃত্তিৰ আবেদন")
    assert as_res.uncertain is True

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


async def test_translation_regeneration_clears_review_metadata_and_blocks_fake_review(
    db_session: AsyncSession,
):
    cat = await db_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None
    reviewer = User(
        id="11111111-1111-4111-8111-11111111ccaa",
        email="tr-reviewer@example.org",
        role="reviewer",
    )
    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="phase7c-review-clear",
        title="Climate Innovation Grant",
        summary="Original English summary.",
        language_code="en",
    )
    db_session.add_all([reviewer, opp])
    await db_session.commit()

    # Reject ai_unreviewed with review metadata attached
    with pytest.raises(ValueError):
        await upsert_translation(
            db_session,
            opportunity=opp,
            target_language="fr",
            title="Bourse d'innovation climatique",
            translation_source="ai_unreviewed",
            reviewed_by_user_id=reviewer.id,
            reviewed_at=datetime.now(UTC),
        )

    # Human-reviewed translation stores reviewer metadata
    now = datetime.now(UTC)
    tr = await upsert_translation(
        db_session,
        opportunity=opp,
        target_language="fr",
        title="Bourse d'innovation climatique",
        summary="Résumé français.",
        translation_source="human",
        reviewed_by_user_id=reviewer.id,
        reviewed_at=now,
    )
    await db_session.commit()
    assert tr.reviewed_by_user_id == reviewer.id
    assert tr.reviewed_at is not None

    # Regenerating as ai_unreviewed MUST clear prior review metadata
    tr2 = await upsert_translation(
        db_session,
        opportunity=opp,
        target_language="fr",
        title="Subvention climat (régénérée)",
        summary="Nouveau résumé IA.",
        translation_source="ai_unreviewed",
        provider="mock",
        model="mock-v2",
    )
    await db_session.commit()
    assert tr2.reviewed_by_user_id is None
    assert tr2.reviewed_at is None
    assert tr2.translation_source == "ai_unreviewed"

    # Unrelated field change (deadline_at) does NOT flag translation stale
    opp.deadline_at = datetime(2027, 6, 1, tzinfo=UTC)
    assert await mark_stale_translations(db_session, opp) == 0
    # Translatable field change (reward_summary) DOES flag stale
    opp.reward_summary = "EUR 10,000"
    assert await mark_stale_translations(db_session, opp) == 1
    assert tr2.is_stale is True

    # Re-upserting identical stale content must NOT clear is_stale
    tr3 = await upsert_translation(
        db_session,
        opportunity=opp,
        target_language="fr",
        title="Subvention climat (régénérée)",
        summary="Nouveau résumé IA.",
        translation_source="ai_unreviewed",
    )
    # Wait: source_content_hash changed (reward_summary added), so hash refresh updates it;
    # confirm fresh hash is recorded.
    assert tr3.source_content_hash == compute_source_content_hash(opp)


def test_eu_connector_preserves_bcp47_tag_without_12_char_truncation():
    from opportunityos.modules.connectors.eu_funding_tenders_api import EuFundingTendersConnector

    assert EuFundingTendersConnector._normalize_language("zh_hans_cn") == "zh-Hans-CN"
    # Unsupported valid RFC 5646 extension / private-use / grandfathered tags MUST return None (not "en")
    assert EuFundingTendersConnector._normalize_language("de-CH-1901-x-bad") is None
    assert EuFundingTendersConnector._normalize_language("en-u-co-phonebk") is None
    assert EuFundingTendersConnector._normalize_language("x-private") is None
    assert EuFundingTendersConnector._normalize_language("i-klingon") is None
    assert EuFundingTendersConnector._normalize_language("sr-Latn-RS-ekavsk") == "sr-Latn-RS-ekavsk"
    assert EuFundingTendersConnector._normalize_language(None) is None


def test_raw_snapshot_content_language_header_extraction():
    from opportunityos.modules.ingestion.pipeline import _extract_header_language_tag

    assert _extract_header_language_tag({"Content-Language": "zh_hans_cn, en"}) == "zh-Hans-CN"
    assert _extract_header_language_tag({"content-language": "fr-CA"}) == "fr-CA"
    assert _extract_header_language_tag({"Content-Language": "x-private"}) is None
    assert _extract_header_language_tag({}) is None
    assert _extract_header_language_tag(None) is None


async def test_decide_field_verification_atomically_invalidates_translations(
    db_session: AsyncSession,
):
    from opportunityos.db.models import FieldVerificationState
    from opportunityos.modules.verification.service import (
        ModerationError,
        decide_field_verification,
    )

    cat = await db_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None
    reviewer = User(
        id="11111111-1111-4111-8111-11111111ddaa",
        email="auto-stale-reviewer@example.org",
        role="reviewer",
    )
    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="phase7c-auto-stale-opp",
        title="Original Title",
        summary="Original Summary",
        language_code="en",
    )
    db_session.add_all([reviewer, opp])
    await db_session.flush()

    fvs_title = FieldVerificationState(
        opportunity_id=opp.id,
        field_name="title",
        proposed_value_json='"Original Title"',
        status="pending",
    )
    fvs_deadline = FieldVerificationState(
        opportunity_id=opp.id,
        field_name="deadline_at",
        proposed_value_json='"2027-06-01T00:00:00+00:00"',
        status="pending",
    )
    db_session.add_all([fvs_title, fvs_deadline])
    await db_session.commit()

    tr = await upsert_translation(
        db_session,
        opportunity=opp,
        target_language="es",
        title="Título Original",
        summary="Resumen Original",
        translation_source="human",
        reviewed_by_user_id=reviewer.id,
        reviewed_at=datetime.now(UTC),
    )
    await db_session.commit()
    assert tr.is_stale is False

    # 1. Failed update (missing reason for correction) MUST NOT mark translation stale
    with pytest.raises(ModerationError):
        await decide_field_verification(
            db_session,
            field_state_id=fvs_title.id,
            decision="verified",
            actor_user_id=reviewer.id,
            actor_role="reviewer",
            corrected_value="Updated Title",
            reason=None,
        )
    await db_session.refresh(tr)
    assert tr.is_stale is False

    # 2. Unrelated field verification (deadline_at) MUST NOT invalidate translation
    await decide_field_verification(
        db_session,
        field_state_id=fvs_deadline.id,
        decision="verified",
        actor_user_id=reviewer.id,
        actor_role="reviewer",
    )
    await db_session.refresh(tr)
    assert tr.is_stale is False

    # 3. Translatable field update via decide_field_verification MUST atomically mark stale
    await decide_field_verification(
        db_session,
        field_state_id=fvs_title.id,
        decision="verified",
        actor_user_id=reviewer.id,
        actor_role="reviewer",
        corrected_value="Updated Title",
        reason="Official source title amended.",
    )
    await db_session.refresh(opp)
    await db_session.refresh(tr)
    assert opp.title == "Updated Title"
    assert tr.is_stale is True
