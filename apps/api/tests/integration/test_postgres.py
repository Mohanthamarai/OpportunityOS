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


async def test_phase7c33_ten_languages_and_explain_analyze(pg_session: AsyncSession):
    from opportunityos.db.models import OpportunityTranslation

    cat = await pg_session.scalar(select(Category).where(Category.slug == "scholarship"))
    assert cat is not None
    cat_id = cat.id

    samples = [
        ("pg10-en", "en", "Global Quantum Scholarship", "Open to students."),
        ("pg10-ta", "ta", "இளைஞர் உதவித்தொகை", "மாணவர்களுக்கு திறந்தது."),
        ("pg10-hi", "hi", "वैश्विक छात्रवृत्ति कार्यक्रम", "छात्रों के लिए खुला।"),
        ("pg10-es", "es", "Beca de Energía Solar", "Convocatoria global."),
        ("pg10-fr", "fr", "Bourse d'Innovation Numérique", "Résumé du programme."),
        ("pg10-ar", "ar", "منحة دراسية عالمية", "مفتوحة للطلاب."),
        ("pg10-ja", "ja", "国際 AI 奨学金プログラム", "学生向け。"),
        ("pg10-zh", "zh", "全球人工智能奖学金", "面向全球学生。"),
        ("pg10-ko", "ko", "글로벌 인공지능 장학금", "학생 대상."),
        ("pg10-th", "th", "ทุนการศึกษาด้านพลังงาน", "เปิดรับนักศึกษา"),
    ]
    created_ids: list[str] = []
    for slug, lang, title, summary in samples:
        opp = Opportunity(
            category_id=cat_id,
            canonical_slug=slug,
            title=title,
            summary=summary,
            language_code=lang,
            verification_status="verified",
            is_published=True,
        )
        pg_session.add(opp)
        await pg_session.flush()
        created_ids.append(opp.id)

    # Add synthetic bulk rows to measure EXPLAIN (ANALYZE, BUFFERS) on ~60 rows
    for i in range(50):
        opp = Opportunity(
            category_id=cat_id,
            canonical_slug=f"pg10-synth-{i}",
            title=f"Synthetic Opportunity {i} Climate Science",
            summary=f"International cohort number {i}.",
            description=f"Detailed program description for cohort {i}.",
            language_code="en",
            verification_status="verified",
            is_published=True,
        )
        pg_session.add(opp)
        await pg_session.flush()
        created_ids.append(opp.id)

    # Add reviewed French translation on the English sample for mixed-search check
    pg_session.add(
        OpportunityTranslation(
            opportunity_id=created_ids[0],
            language_code="fr",
            title="Bourse Quantique Mondiale",
            summary="Ouverte aux étudiants.",
            translation_source="human",
            is_stale=False,
        )
    )
    await pg_session.commit()

    app = create_app()

    async def override_db():
        yield pg_session

    app.dependency_overrides[get_db_session] = override_db
    queries = [
        ("en", "Quantum", "pg10-en"),
        ("ta", "உதவித்தொகை", "pg10-ta"),
        ("hi", "छात्रवृत्ति", "pg10-hi"),
        ("es", "Energia", "pg10-es"),  # unaccented match
        ("fr", "Resume", "pg10-fr"),  # unaccented match
        ("ar", "منحة", "pg10-ar"),
        ("ja", "奨学金", "pg10-ja"),
        ("zh", "奖学金", "pg10-zh"),
        ("ko", "장학금", "pg10-ko"),
        ("th", "ทุนการศึกษา", "pg10-th"),
    ]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for lang, q, expected_slug in queries:
            resp = await client.get("/api/v1/search", params={"q": q})
            assert resp.status_code == 200, f"Failed for {lang}"
            slugs = [i["canonical_slug"] for i in resp.json()["items"]]
            assert expected_slug in slugs, f"{lang} query {q!r} missed {expected_slug}: {slugs}"

        # Translated match exposes overlay while keeping canonical English title
        tr_resp = await client.get("/api/v1/search", params={"q": "Quantique", "lang": "fr"})
        assert tr_resp.status_code == 200
        hit = next(i for i in tr_resp.json()["items"] if i["canonical_slug"] == "pg10-en")
        assert hit["title"] == "Global Quantum Scholarship"
        assert hit["matched_translation_language"] == "fr"
        assert hit["matched_translation_title"] == "Bourse Quantique Mondiale"

    # EXPLAIN (ANALYZE, BUFFERS) evidence printed to CI log (non-brittle)
    fts_plan = (
        await pg_session.scalars(
            text(
                "EXPLAIN (ANALYZE, BUFFERS) SELECT id, title FROM opportunities "
                "WHERE is_published = TRUE AND verification_status = 'verified' "
                "AND search_vector @@ websearch_to_tsquery('simple', unaccent('Quantum'))"
            )
        )
    ).all()
    print("EXPLAIN_FTS_PLAN:\n" + "\n".join(fts_plan))

    cjk_plan = (
        await pg_session.scalars(
            text(
                "EXPLAIN (ANALYZE, BUFFERS) SELECT id, title FROM opportunities "
                "WHERE is_published = TRUE AND verification_status = 'verified' "
                "AND title ILIKE '%奨学金%'"
            )
        )
    ).all()
    print("EXPLAIN_CJK_PLAN:\n" + "\n".join(cjk_plan))

    # Clean up test rows
    for oid in created_ids:
        row = await pg_session.get(Opportunity, oid)
        if row is not None:
            await pg_session.delete(row)
    await pg_session.commit()


async def test_phase7c5_migration_0011_organizer_tables_and_constraints(pg_session: AsyncSession):
    from opportunityos.db.models import OrganizerAccount, OrganizerSubmission, User

    tables = set(
        (
            await pg_session.scalars(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' "
                    "AND tablename IN ('organizer_accounts', 'organizer_submissions')"
                )
            )
        ).all()
    )
    assert tables == {"organizer_accounts", "organizer_submissions"}

    uid = "55555555-5555-4555-8555-55555555eeee"
    user = User(id=uid, email="pg-org-test@example.org", role="user")
    pg_session.add(user)
    await pg_session.flush()

    acct = OrganizerAccount(
        user_id=uid,
        organization_name="PG Test Org",
        identity_status="invalid_status",
    )
    pg_session.add(acct)
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()

    # Re-create valid user & account, test valid submission, clean up
    user2 = User(id=uid, email="pg-org-test@example.org", role="user")
    pg_session.add(user2)
    await pg_session.flush()
    good_acct = OrganizerAccount(
        user_id=uid,
        organization_name="PG Test Org",
        identity_status="unverified",
    )
    pg_session.add(good_acct)
    await pg_session.flush()
    sub = OrganizerSubmission(
        organizer_account_id=good_acct.id,
        submitted_by_user_id=uid,
        title="PG Test Submission",
        official_url="https://example.org/pg-sub",
        canonical_url="https://example.org/pg-sub",
        payload_hash="a" * 64,
        status="submitted",
    )
    pg_session.add(sub)
    await pg_session.commit()

    stored_user = await pg_session.get(User, uid)
    if stored_user is not None:
        await pg_session.delete(stored_user)
    await pg_session.commit()


async def test_phase821_concurrent_duplicate_active_submission_blocked(pg_session: AsyncSession):
    import asyncio

    from opportunityos.db.models import OrganizerAccount, OrganizerSubmission, User

    # Verify partial unique index exists
    indexes = set(
        (
            await pg_session.scalars(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'organizer_submissions'")
            )
        ).all()
    )
    assert "uq_org_sub_active_dup" in indexes

    uid = "66666666-6666-4666-8666-66666666ffff"
    user = User(id=uid, email="pg-conc-org@example.org", role="user")
    pg_session.add(user)
    await pg_session.flush()
    acct = OrganizerAccount(user_id=uid, organization_name="Conc Org", identity_status="unverified")
    pg_session.add(acct)
    await pg_session.flush()
    acct_id = acct.id
    await pg_session.commit()

    engine = create_async_engine(os.environ["DATABASE_URL"])
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def insert_once(idx: int) -> str:
        async with factory() as s:
            sub = OrganizerSubmission(
                organizer_account_id=acct_id,
                submitted_by_user_id=uid,
                title="Concurrent Hack",
                official_url="https://conc.example.org/hack",
                canonical_url="https://conc.example.org/hack",
                payload_hash="b" * 64,
                status="submitted",
            )
            s.add(sub)
            try:
                await s.commit()
                return f"ok-{idx}"
            except IntegrityError:
                await s.rollback()
                return f"dup-{idx}"

    results = await asyncio.gather(insert_once(1), insert_once(2))
    assert sum(1 for r in results if r.startswith("ok-")) == 1
    assert sum(1 for r in results if r.startswith("dup-")) == 1

    # Clean up
    await engine.dispose()
    stored_user = await pg_session.get(User, uid)
    if stored_user is not None:
        await pg_session.delete(stored_user)
    await pg_session.commit()


async def test_phase8334_pg16_auditor_role_and_immediate_revocation(pg_session: AsyncSession):
    from datetime import UTC, datetime, timedelta

    import jwt

    from opportunityos.core.config import Settings, get_settings
    from opportunityos.db.models import User

    secret = "pg-test-secret-minimum-32-bytes-long"
    settings = Settings(
        supabase_url="https://proj.supabase.co",
        supabase_jwt_secret=secret,
        supabase_jwt_algorithm="HS256",
    )

    bad_uid = "a0000000-0000-4000-8000-00000000bad1"
    aud_uid = "a0000000-0000-4000-8000-00000000a0d1"
    adm_uid = "a0000000-0000-4000-8000-00000000ad01"

    # Unknown role rejected by ck_users_role
    pg_session.add(User(id=bad_uid, email="pg-bad-role@example.org", role="superadmin"))
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()

    # Migration 0013 allows 'auditor' alongside 'user', 'reviewer', 'admin'
    pg_session.add_all(
        [
            User(id=aud_uid, email="pg-auditor@example.org", role="auditor"),
            User(id=adm_uid, email="pg-admin-8334@example.org", role="admin"),
        ]
    )
    await pg_session.commit()

    def tok(sub: str) -> str:
        return jwt.encode(
            {
                "sub": sub,
                "aud": "authenticated",
                "iss": "https://proj.supabase.co/auth/v1",
                "exp": datetime.now(UTC) + timedelta(minutes=15),
                "app_metadata": {"role": "admin"},  # must be ignored!
            },
            secret,
            algorithm="HS256",
        )

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    async def override_db():
        yield pg_session

    app.dependency_overrides[get_db_session] = override_db
    aud_hdr = {"Authorization": f"Bearer {tok(aud_uid)}"}
    adm_hdr = {"Authorization": f"Bearer {tok(adm_uid)}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Auditor can read overview, cannot mutate roles
        assert (await client.get("/api/v1/admin/overview", headers=aud_hdr)).status_code == 200
        assert (
            await client.patch(
                f"/api/v1/admin/users/{aud_uid}/role",
                headers=aud_hdr,
                json={"role": "admin", "reason": "Blocked"},
            )
        ).status_code == 403

        # Admin demotes auditor -> user; SAME JWT immediately loses auditor access
        demote = await client.patch(
            f"/api/v1/admin/users/{aud_uid}/role",
            headers=adm_hdr,
            json={"role": "user", "reason": "Audit period ended"},
        )
        assert demote.status_code == 200
        assert (await client.get("/api/v1/admin/overview", headers=aud_hdr)).status_code == 403

    for uid in (aud_uid, adm_uid):
        u = await pg_session.get(User, uid)
        if u is not None:
            await pg_session.delete(u)
    await pg_session.commit()
