"""Phase 7B Work Package E regression tests (Migration 0008 schema enhancements)."""

from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import (
    Category,
    FieldVerificationState,
    Opportunity,
    OpportunityCandidate,
    OpportunityEligibilityCountry,
    Source,
    User,
    UserProfile,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.ingestion.normalize import (
    normalize_country_code,
    normalize_currency_code,
)
from opportunityos.modules.ingestion.standards import (
    validate_country_code,
    validate_currency_code,
)
from opportunityos.modules.platform.recommendations import evaluate_eligibility
from opportunityos.modules.verification.change_detection import detect_opportunity_changes
from opportunityos.modules.verification.service import (
    ModerationError,
    promote_candidate_to_opportunity,
    set_opportunity_eligibility_countries,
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


async def _get_cat(db_session: AsyncSession, slug: str = "scholarship") -> Category:
    cat = await db_session.scalar(select(Category).where(Category.slug == slug))
    assert cat is not None
    return cat


async def _seed_user(
    db_session: AsyncSession, user_id: str, email: str, role: str = "reviewer"
) -> User:
    user = User(id=user_id, email=email, role=role)
    db_session.add(user)
    await db_session.commit()
    return user


# ---------------------------------------------------------------------------
# 1. ISO 4217 & ISO 3166-1 alpha-2 validation
# ---------------------------------------------------------------------------


def test_iso_4217_and_3166_validation():
    assert validate_currency_code("usd") == "USD"
    assert validate_currency_code("INR") == "INR"
    assert validate_currency_code(None) is None
    with pytest.raises(ValueError):
        validate_currency_code("ZZZ")
    with pytest.raises(ValueError):
        validate_currency_code("US")

    assert validate_country_code("de") == "DE"
    assert validate_country_code("US") == "US"
    with pytest.raises(ValueError):
        validate_country_code("XX")
    with pytest.raises(ValueError):
        validate_country_code("USA")

    assert normalize_currency_code("eur") == "EUR"
    assert normalize_currency_code("ZZZ") is None
    assert normalize_country_code("in") == "IN"
    assert normalize_country_code("ZZ") is None


# ---------------------------------------------------------------------------
# 2. Fee DB CHECK constraints & strict is_free filter
# ---------------------------------------------------------------------------


async def test_fee_constraints_enforced(db_session: AsyncSession):
    cat = await _get_cat(db_session)
    cat_id = cat.id

    # Negative fee rejected
    db_session.add(
        Opportunity(
            category_id=cat_id,
            canonical_slug="fee-negative",
            title="Negative Fee",
            fee_amount=Decimal("-5.00"),
            fee_currency="USD",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Positive fee without currency rejected
    db_session.add(
        Opportunity(
            category_id=cat_id,
            canonical_slug="fee-no-currency",
            title="Paid Without Currency",
            fee_amount=Decimal("25.00"),
            fee_currency=None,
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Lowercase currency rejected
    db_session.add(
        Opportunity(
            category_id=cat_id,
            canonical_slug="fee-lower-currency",
            title="Lowercase Currency",
            fee_amount=Decimal("10.00"),
            fee_currency="usd",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Zero fee with NULL currency allowed
    free_opp = Opportunity(
        category_id=cat_id,
        canonical_slug="fee-zero-null-curr",
        title="Free Zero Fee",
        fee_amount=Decimal("0.00"),
        fee_currency=None,
        verification_status="verified",
        is_published=True,
    )
    # Unknown fee (NULL) allowed
    unknown_opp = Opportunity(
        category_id=cat_id,
        canonical_slug="fee-unknown-null",
        title="Free to enter mentioned in text only",
        summary="Free to enter hackathon",
        fee_amount=None,
        fee_currency=None,
        verification_status="verified",
        is_published=True,
    )
    paid_opp = Opportunity(
        category_id=cat_id,
        canonical_slug="fee-paid-usd",
        title="Paid Opportunity",
        fee_amount=Decimal("50.00"),
        fee_currency="USD",
        verification_status="verified",
        is_published=True,
    )
    db_session.add_all([free_opp, unknown_opp, paid_opp])
    await db_session.commit()

    app = create_app()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # is_free=true MUST match ONLY fee_amount = 0, NEVER NULL even with "free" in text
        resp_free = await client.get("/api/v1/opportunities", params={"is_free": True})
        assert resp_free.status_code == 200
        assert [i["canonical_slug"] for i in resp_free.json()["items"]] == ["fee-zero-null-curr"]

        # is_free=false MUST match ONLY fee_amount > 0, NEVER NULL
        resp_paid = await client.get("/api/v1/opportunities", params={"is_free": False})
        assert resp_paid.status_code == 200
        assert [i["canonical_slug"] for i in resp_paid.json()["items"]] == ["fee-paid-usd"]

        # Backward-compatible optional fields present in detail response
        detail = await client.get("/api/v1/opportunities/fee-paid-usd")
        assert detail.status_code == 200
        data = detail.json()
        assert data["fee_amount"] == "50.00"
        assert data["fee_currency"] == "USD"
        assert data["original_deadline_text"] is None
        assert data["eligible_countries_included"] == []
        assert data["eligible_countries_excluded"] == []


# ---------------------------------------------------------------------------
# 3. original_deadline_text promotion (rolling / non-date / missing)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slug_suffix", "orig_text", "user_hex"),
    [
        ("rolling", "Rolling admission until positions are filled", "aa"),
        ("nondate", "Applications close in early spring", "bb"),
        ("missing", None, "cc"),
    ],
)
async def test_promote_preserves_original_deadline_and_fee_zero_vs_null(
    db_session: AsyncSession,
    slug_suffix: str,
    orig_text: str | None,
    user_hex: str,
):
    reviewer = await _seed_user(
        db_session,
        user_id=f"11111111-1111-4111-8111-11111111aa{user_hex}",
        email=f"reviewer-{slug_suffix}@example.org",
    )
    source = Source(
        name=f"Source {slug_suffix}",
        connector_type="api",
        base_url="https://example.org/api",
        permission_status="official_api",
        access_policy_approved=True,
        is_enabled=False,
    )
    db_session.add(source)
    await db_session.flush()

    cand = OpportunityCandidate(
        source_id=source.id,
        external_id=f"ext-{slug_suffix}",
        original_url=f"https://example.org/opps/{slug_suffix}",
        canonical_url=f"https://example.org/opps/{slug_suffix}",
        content_hash=f"hash-{slug_suffix}",
        title=f"Candidate {slug_suffix}",
        country_code="DE",  # host country MUST NOT be auto-backfilled into eligibility
        deadline_at=None,
        original_deadline_text=orig_text,
        fee_amount=Decimal("0.00") if slug_suffix == "rolling" else None,
        fee_currency=None,
        is_published=False,
        status="pending_review",
    )
    db_session.add(cand)
    await db_session.commit()

    opp = await promote_candidate_to_opportunity(
        db_session,
        candidate_id=cand.id,
        category_slug="scholarship",
        actor_user_id=reviewer.id,
    )
    assert opp.is_published is False
    assert opp.verification_status == "pending_review"
    assert opp.deadline_at is None
    assert opp.original_deadline_text == orig_text
    if slug_suffix == "rolling":
        assert opp.fee_amount == Decimal("0.00")
    else:
        assert opp.fee_amount is None

    # No host-country backfill into applicant eligibility rows
    elig_rows = (
        await db_session.scalars(
            select(OpportunityEligibilityCountry).where(
                OpportunityEligibilityCountry.opportunity_id == opp.id
            )
        )
    ).all()
    assert elig_rows == []

    # FieldVerificationState rows created with status='pending' (never auto-verified)
    fvs_rows = (
        await db_session.scalars(
            select(FieldVerificationState).where(FieldVerificationState.opportunity_id == opp.id)
        )
    ).all()
    assert all(r.status == "pending" for r in fvs_rows)


async def test_change_detection_tracks_new_fields_without_overwriting(db_session: AsyncSession):
    cat = await _get_cat(db_session)
    opp = Opportunity(
        category_id=cat.id,
        canonical_slug="chg-detect-wp-e",
        title="Tracked Opp",
        fee_amount=Decimal("0.00"),
        original_deadline_text="March 31, 2027",
        verification_status="verified",
        is_published=True,
    )
    db_session.add(opp)
    await db_session.commit()

    events = await detect_opportunity_changes(
        db_session,
        opp,
        {"fee_amount": Decimal("15.00"), "original_deadline_text": "April 15, 2027"},
    )
    changed_fields = {e.field_name for e in events}
    assert changed_fields == {"fee_amount", "original_deadline_text"}
    # Verified values NOT overwritten silently
    assert opp.fee_amount == Decimal("0.00")
    assert opp.original_deadline_text == "March 31, 2027"


# ---------------------------------------------------------------------------
# 4. Eligibility country DB constraints & service guards
# ---------------------------------------------------------------------------


async def test_eligibility_country_constraints_and_guards(db_session: AsyncSession):
    cat = await _get_cat(db_session)
    opp_global = Opportunity(
        category_id=cat.id,
        canonical_slug="elig-global-guard",
        title="Global Opp",
        is_global=True,
    )
    opp_local = Opportunity(
        category_id=cat.id,
        canonical_slug="elig-local-guard",
        title="Local Opp",
        is_global=False,
    )
    db_session.add_all([opp_global, opp_local])
    await db_session.commit()
    opp_local_id = opp_local.id

    # Global cannot have included rules
    with pytest.raises(ModerationError):
        await set_opportunity_eligibility_countries(
            db_session, opportunity=opp_global, included=["US"]
        )

    # Same country cannot be both included and excluded
    with pytest.raises(ModerationError):
        await set_opportunity_eligibility_countries(
            db_session, opportunity=opp_local, included=["IN"], excluded=["IN"]
        )

    # DB uniqueness constraint on (opportunity_id, country_code)
    db_session.add(
        OpportunityEligibilityCountry(
            opportunity_id=opp_local_id, country_code="US", rule_type="included"
        )
    )
    await db_session.commit()
    db_session.add(
        OpportunityEligibilityCountry(
            opportunity_id=opp_local_id, country_code="US", rule_type="excluded"
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # DB CHECK on rule_type and uppercase 2-char format
    db_session.add(
        OpportunityEligibilityCountry(
            opportunity_id=opp_local_id, country_code="de", rule_type="included"
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    db_session.add(
        OpportunityEligibilityCountry(
            opportunity_id=opp_local_id, country_code="DE", rule_type="maybe"
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


# ---------------------------------------------------------------------------
# 5. Full Recommendation Eligibility Matrix
# ---------------------------------------------------------------------------


def _make_opp(
    *,
    is_global: bool = False,
    host_country: str | None = None,
    included: list[str] | None = None,
    excluded: list[str] | None = None,
    eligibility_summary: str | None = None,
) -> Opportunity:
    opp = Opportunity(
        id="11111111-1111-4111-8111-11111111bb01",
        category_id="11111111-1111-4111-8111-11111111bb02",
        canonical_slug="matrix-opp",
        title="Matrix Opportunity",
        is_global=is_global,
        country_code=host_country,
        eligibility_summary=eligibility_summary,
    )
    rules = [
        OpportunityEligibilityCountry(opportunity_id=opp.id, country_code=c, rule_type="included")
        for c in (included or [])
    ] + [
        OpportunityEligibilityCountry(opportunity_id=opp.id, country_code=c, rule_type="excluded")
        for c in (excluded or [])
    ]
    opp.eligibility_countries = rules
    return opp


def _make_profile(country_code: str | None) -> UserProfile:
    return UserProfile(user_id="11111111-1111-4111-8111-11111111cc01", country_code=country_code)


@pytest.mark.parametrize(
    ("is_global", "host_cc", "included", "excluded", "user_cc", "expected"),
    [
        # is_global=True with no exclusions
        (True, "US", [], [], "IN", "compatible"),
        (True, "US", [], [], None, "compatible"),
        # is_global=True with exclusions
        (True, "US", [], ["KP"], "IN", "compatible"),
        (True, "US", [], ["KP"], "KP", "conflict"),
        (True, "US", [], ["KP"], None, "unknown"),  # unknown country NOT compatible
        # is_global=False with inclusion list
        (False, "US", ["US", "CA"], [], "US", "compatible"),
        (False, "US", ["US", "CA"], [], "IN", "conflict"),
        (False, "US", ["US", "CA"], [], None, "unknown"),
        # is_global=False with exclusion-only MUST NOT imply compatibility for others
        (False, "DE", [], ["KP"], "KP", "conflict"),
        (False, "DE", [], ["KP"], "IN", "unknown"),
        (False, "DE", [], ["KP"], None, "unknown"),
        # Host country ONLY, no eligibility rules -> ALWAYS unknown
        (False, "IN", [], [], "IN", "unknown"),
        (False, "IN", [], [], "US", "unknown"),
        (False, "IN", [], [], None, "unknown"),
        # Invalid contradictory state (is_global=True + included) -> unknown
        (True, "US", ["US"], [], "US", "unknown"),
    ],
)
def test_recommendation_eligibility_matrix(
    is_global: bool,
    host_cc: str | None,
    included: list[str],
    excluded: list[str],
    user_cc: str | None,
    expected: str,
):
    opp = _make_opp(
        is_global=is_global,
        host_country=host_cc,
        included=included,
        excluded=excluded,
    )
    status, _reasons = evaluate_eligibility(opp, _make_profile(user_cc))
    assert status == expected


# ---------------------------------------------------------------------------
# 6. Separation of `country` (host location) vs `eligible_in_country`
# ---------------------------------------------------------------------------


async def test_country_and_eligible_in_country_filters_are_strictly_separate(
    db_session: AsyncSession,
):
    cat = await _get_cat(db_session)

    # Host DE, explicitly open only to IN applicants
    host_de_elig_in = Opportunity(
        category_id=cat.id,
        canonical_slug="host-de-elig-in",
        title="Hosted in DE, Open to IN",
        country_code="DE",
        is_global=False,
        verification_status="verified",
        is_published=True,
    )
    # Host IN, NO eligibility rules -> eligibility is UNKNOWN
    host_in_elig_unknown = Opportunity(
        category_id=cat.id,
        canonical_slug="host-in-elig-unknown",
        title="Hosted in IN, Unknown Eligibility",
        country_code="IN",
        is_global=False,
        verification_status="verified",
        is_published=True,
    )
    # Non-global exclusion-only (excludes KP) -> UNKNOWN for IN
    excl_only_non_global = Opportunity(
        category_id=cat.id,
        canonical_slug="excl-only-non-global",
        title="Exclusion Only Non-Global",
        country_code="US",
        is_global=False,
        verification_status="verified",
        is_published=True,
    )
    # Global excluding IN
    global_excl_in = Opportunity(
        category_id=cat.id,
        canonical_slug="global-excl-in",
        title="Global Excluding IN",
        country_code="US",
        is_global=True,
        verification_status="verified",
        is_published=True,
    )
    # Global open to all (including IN)
    global_open = Opportunity(
        category_id=cat.id,
        canonical_slug="global-open-all",
        title="Global Open to All",
        country_code="US",
        is_global=True,
        verification_status="verified",
        is_published=True,
    )
    # Contradictory invalid state (is_global=True with included row) -> NEVER confirmed eligible
    global_contradictory = Opportunity(
        category_id=cat.id,
        canonical_slug="global-contradictory",
        title="Global Contradictory",
        country_code="FR",
        is_global=True,
        verification_status="verified",
        is_published=True,
    )
    db_session.add_all(
        [
            host_de_elig_in,
            host_in_elig_unknown,
            excl_only_non_global,
            global_excl_in,
            global_open,
            global_contradictory,
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            OpportunityEligibilityCountry(
                opportunity_id=host_de_elig_in.id, country_code="IN", rule_type="included"
            ),
            OpportunityEligibilityCountry(
                opportunity_id=excl_only_non_global.id, country_code="KP", rule_type="excluded"
            ),
            OpportunityEligibilityCountry(
                opportunity_id=global_excl_in.id, country_code="IN", rule_type="excluded"
            ),
            OpportunityEligibilityCountry(
                opportunity_id=global_contradictory.id, country_code="IN", rule_type="included"
            ),
        ]
    )
    await db_session.commit()

    app = create_app()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # `country=IN` matches host/event location ONLY (never host_de_elig_in, never global_open)
        host_resp = await client.get("/api/v1/opportunities", params={"country": "IN"})
        assert host_resp.status_code == 200
        assert {i["canonical_slug"] for i in host_resp.json()["items"]} == {"host-in-elig-unknown"}

        # `eligible_in_country=IN` matches ONLY confirmed applicant eligibility
        # Excludes unknown (host_in_elig_unknown, excl_only_non_global), excluded (global_excl_in),
        # and contradictory (global_contradictory).
        elig_resp = await client.get("/api/v1/opportunities", params={"eligible_in_country": "IN"})
        assert elig_resp.status_code == 200
        assert {i["canonical_slug"] for i in elig_resp.json()["items"]} == {
            "host-de-elig-in",
            "global-open-all",
        }

        # Combining both filters intersects host location AND confirmed eligibility
        both_resp = await client.get(
            "/api/v1/opportunities", params={"country": "DE", "eligible_in_country": "IN"}
        )
        assert both_resp.status_code == 200
        assert [i["canonical_slug"] for i in both_resp.json()["items"]] == ["host-de-elig-in"]

        # Invalid ISO 3166-1 alpha-2 code returns 422
        bad_resp = await client.get("/api/v1/opportunities", params={"eligible_in_country": "XX"})
        assert bad_resp.status_code == 422

        # Same separation applies on /api/v1/search
        search_host = await client.get("/api/v1/search", params={"country": "IN"})
        assert search_host.status_code == 200
        assert {i["canonical_slug"] for i in search_host.json()["items"]} == {
            "host-in-elig-unknown"
        }
        search_elig = await client.get("/api/v1/search", params={"eligible_in_country": "IN"})
        assert search_elig.status_code == 200
        assert {i["canonical_slug"] for i in search_elig.json()["items"]} == {
            "host-de-elig-in",
            "global-open-all",
        }
