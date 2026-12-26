from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Select, and_, case, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from opportunityos.db.models import (
    Category,
    Opportunity,
    OpportunityEligibilityCountry,
    OpportunityTranslation,
    Organization,
)
from opportunityos.db.session import get_db_session
from opportunityos.modules.ingestion.standards import is_valid_country_code
from opportunityos.modules.intelligence.language import (
    expand_bcp47_fallback,
    needs_substring_search,
    normalize_bcp47_tag,
)
from opportunityos.modules.opportunities.schemas import (
    CategoryOut,
    FieldEvidenceOut,
    OpportunityDetailOut,
    OpportunitySourceOut,
    OpportunitySummaryOut,
    OrganizationSummaryOut,
    PaginatedOpportunitiesOut,
)

# Public search NEVER exposes stale or ai_unreviewed translations.
_PUBLIC_TRANSLATION_SOURCES = ("official", "human", "ai_reviewed")


def _escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters so user input is matched literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


categories_router = APIRouter(prefix="/categories", tags=["categories"])
opportunities_router = APIRouter(prefix="/opportunities", tags=["opportunities"])
search_router = APIRouter(prefix="/search", tags=["search"])

OpportunityFormatParam = Literal["online", "in_person", "hybrid"]
SortParam = Literal["relevance", "deadline", "recent"]
LifecycleStatusParam = Literal[
    "draft",
    "upcoming",
    "open",
    "closing_soon",
    "closed",
    "archived",
    "cancelled",
]
CategorySlugParam = Literal[
    "hackathon",
    "competition",
    "scholarship",
    "internship",
    "fellowship",
    "research_program",
    "grant",
    "funding",
    "startup_challenge",
    "award",
    "course",
    "developer_program",
    "conference",
    "exchange_program",
    "volunteering",
]


def _to_summary(
    opp: Opportunity,
    *,
    matched_translation: OpportunityTranslation | None = None,
) -> OpportunitySummaryOut:
    included = sorted(
        row.country_code for row in (opp.eligibility_countries or []) if row.rule_type == "included"
    )
    excluded = sorted(
        row.country_code for row in (opp.eligibility_countries or []) if row.rule_type == "excluded"
    )
    return OpportunitySummaryOut(
        id=opp.id,
        canonical_slug=opp.canonical_slug,
        title=opp.title,
        summary=opp.summary,
        category_slug=opp.category.slug,
        category_name=opp.category.name_en,
        organization_name=opp.organization.name if opp.organization else None,
        language_code=opp.language_code,
        format=opp.format,
        country_code=opp.country_code,
        is_global=opp.is_global,
        eligible_countries_included=included,
        eligible_countries_excluded=excluded,
        deadline_at=opp.deadline_at,
        original_deadline_text=opp.original_deadline_text,
        fee_amount=opp.fee_amount,
        fee_currency=opp.fee_currency,
        reward_amount=opp.reward_amount,
        reward_currency=opp.reward_currency,
        reward_summary=opp.reward_summary,
        verification_status=opp.verification_status,
        lifecycle_status=opp.lifecycle_status,
        official_url=opp.official_url,
        application_url=opp.application_url,
        last_verified_at=opp.last_verified_at,
        matched_translation_language=matched_translation.language_code
        if matched_translation
        else None,
        matched_translation_title=matched_translation.title if matched_translation else None,
        matched_translation_summary=matched_translation.summary if matched_translation else None,
        matched_translation_source=matched_translation.translation_source
        if matched_translation
        else None,
    )


def _public_verified_stmt() -> Select:
    """Hard guard: public endpoints ONLY return verified AND published records."""
    return (
        select(Opportunity)
        .join(Category, Opportunity.category_id == Category.id)
        .outerjoin(Organization, Opportunity.organization_id == Organization.id)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.organization),
            selectinload(Opportunity.eligibility_countries),
        )
        .where(
            Opportunity.is_published.is_(True),
            Opportunity.verification_status == "verified",
        )
    )


def _is_postgres(session: AsyncSession) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


@categories_router.get("", response_model=list[CategoryOut])
async def list_categories(session: AsyncSession = Depends(get_db_session)) -> list[CategoryOut]:
    counts_stmt = (
        select(Opportunity.category_id, func.count(Opportunity.id))
        .where(
            Opportunity.is_published.is_(True),
            Opportunity.verification_status == "verified",
        )
        .group_by(Opportunity.category_id)
    )
    count_rows = (await session.execute(counts_stmt)).all()
    counts_by_cat = {cat_id: count for cat_id, count in count_rows}

    categories = (
        await session.scalars(
            select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order.asc())
        )
    ).all()

    return [
        CategoryOut(
            id=cat.id,
            slug=cat.slug,
            name_en=cat.name_en,
            description_en=cat.description_en,
            labels_i18n=cat.labels_i18n,
            is_active=cat.is_active,
            sort_order=cat.sort_order,
            published_count=counts_by_cat.get(cat.id, 0),
        )
        for cat in categories
    ]


async def _query_opportunities(
    session: AsyncSession,
    *,
    q: str | None = None,
    category: CategorySlugParam | None = None,
    country: str | None = None,
    eligible_in_country: str | None = None,
    format_: OpportunityFormatParam | None = None,
    lifecycle_status: LifecycleStatusParam | None = None,
    is_global: bool | None = None,
    deadline_before: datetime | None = None,
    is_free: bool | None = None,
    has_funding: bool | None = None,
    lang: str | None = None,
    sort: SortParam = "relevance",
    limit: int = 20,
    offset: int = 0,
) -> PaginatedOpportunitiesOut:
    stmt = _public_verified_stmt()
    filters = []
    rank_expr = None

    if category:
        filters.append(Category.slug == category)
    if country:
        # Host/event location ONLY — never mixed with applicant eligibility.
        filters.append(Opportunity.country_code == country.strip().upper())
    if eligible_in_country:
        elig_cc = eligible_in_country.strip().upper()
        if not is_valid_country_code(elig_cc):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid ISO 3166-1 alpha-2 country code: {eligible_in_country!r}",
            )
        included_subq = select(OpportunityEligibilityCountry.opportunity_id).where(
            OpportunityEligibilityCountry.country_code == elig_cc,
            OpportunityEligibilityCountry.rule_type == "included",
        )
        any_included_subq = select(OpportunityEligibilityCountry.opportunity_id).where(
            OpportunityEligibilityCountry.rule_type == "included",
        )
        excluded_subq = select(OpportunityEligibilityCountry.opportunity_id).where(
            OpportunityEligibilityCountry.country_code == elig_cc,
            OpportunityEligibilityCountry.rule_type == "excluded",
        )
        # Confirmed applicant eligibility ONLY:
        # - is_global=True with no exclusion for elig_cc (and no invalid included rows), OR
        # - explicit included rule for elig_cc (and not excluded).
        # Unknown eligibility (no rules on non-global, or exclusion-only non-global) is NEVER matched.
        filters.append(
            and_(
                or_(
                    and_(
                        Opportunity.is_global.is_(True),
                        ~Opportunity.id.in_(any_included_subq),
                    ),
                    and_(
                        Opportunity.is_global.is_(False),
                        Opportunity.id.in_(included_subq),
                    ),
                ),
                ~Opportunity.id.in_(excluded_subq),
            )
        )
    if format_:
        filters.append(Opportunity.format == format_)
    if lifecycle_status:
        filters.append(Opportunity.lifecycle_status == lifecycle_status)
    if is_global is not None:
        filters.append(Opportunity.is_global.is_(is_global))
    if deadline_before is not None:
        # Exclude unknown (NULL) deadlines when filtering by an explicit upper bound.
        filters.append(Opportunity.deadline_at.is_not(None))
        filters.append(Opportunity.deadline_at <= deadline_before)
    if has_funding is True:
        filters.append(
            or_(
                Opportunity.reward_amount.is_not(None),
                Opportunity.reward_amount_min.is_not(None),
                Opportunity.reward_amount_max.is_not(None),
                Opportunity.reward_summary.is_not(None),
            )
        )
    elif has_funding is False:
        filters.append(
            and_(
                Opportunity.reward_amount.is_(None),
                Opportunity.reward_amount_min.is_(None),
                Opportunity.reward_amount_max.is_(None),
                Opportunity.reward_summary.is_(None),
            )
        )
    if is_free is True:
        # Strict: ONLY explicitly free (fee_amount = 0), NEVER NULL (unknown).
        filters.append(Opportunity.fee_amount == 0)
    elif is_free is False:
        # Strict: ONLY explicitly paid (fee_amount > 0), NEVER NULL (unknown).
        filters.append(Opportunity.fee_amount > 0)

    norm_lang: str | None = None
    locale_chain: list[str] = []
    if lang:
        try:
            norm_lang = normalize_bcp47_tag(lang)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        if norm_lang:
            locale_chain = expand_bcp47_fallback(norm_lang)

    cleaned_q = q.strip() if q else ""
    escaped_pattern = f"%{_escape_like(cleaned_q)}%" if cleaned_q else ""
    is_pg = _is_postgres(session)
    use_substring = bool(cleaned_q) and (not is_pg or needs_substring_search(cleaned_q))
    tr_match_filter_for_display = None
    tr_scores_subq = None

    if cleaned_q:
        tr_match_clauses = [
            OpportunityTranslation.is_stale.is_(False),
            OpportunityTranslation.translation_source.in_(_PUBLIC_TRANSLATION_SOURCES),
        ]
        if locale_chain:
            tr_match_clauses.append(OpportunityTranslation.language_code.in_(locale_chain))

        if not use_substring:
            ts_query = func.websearch_to_tsquery("simple", func.unaccent(cleaned_q))
            canon_match = Opportunity.search_vector.op("@@")(ts_query)
            tr_text_match = OpportunityTranslation.search_vector.op("@@")(ts_query)
            tr_match_clauses.append(tr_text_match)
            tr_match_filter_for_display = tr_text_match

            canon_score = case(
                (canon_match, func.ts_rank_cd(Opportunity.search_vector, ts_query)),
                else_=0.0,
            )
            tr_raw_score = func.ts_rank_cd(OpportunityTranslation.search_vector, ts_query)
            tr_scores_subq = (
                select(
                    OpportunityTranslation.opportunity_id.label("opp_id"),
                    func.max(tr_raw_score).label("tr_score"),
                )
                .where(*tr_match_clauses)
                .group_by(OpportunityTranslation.opportunity_id)
                .subquery("tr_scores")
            )
            # Reviewed translation matches receive meaningful weight (0.90x) so strong
            # translation title matches rank above weak canonical description matches.
            rank_expr = func.greatest(
                canon_score, func.coalesce(tr_scores_subq.c.tr_score, 0.0) * 0.90
            )
        else:
            canon_match = or_(
                Opportunity.title.ilike(escaped_pattern, escape="\\"),
                Opportunity.summary.ilike(escaped_pattern, escape="\\"),
                Opportunity.description.ilike(escaped_pattern, escape="\\"),
            )
            tr_text_match = or_(
                OpportunityTranslation.title.ilike(escaped_pattern, escape="\\"),
                OpportunityTranslation.summary.ilike(escaped_pattern, escape="\\"),
                OpportunityTranslation.description.ilike(escaped_pattern, escape="\\"),
            )
            tr_match_clauses.append(tr_text_match)
            tr_match_filter_for_display = tr_text_match

            canon_score = case(
                (Opportunity.title.ilike(escaped_pattern, escape="\\"), 100.0),
                (Opportunity.summary.ilike(escaped_pattern, escape="\\"), 60.0),
                (Opportunity.description.ilike(escaped_pattern, escape="\\"), 30.0),
                else_=0.0,
            )
            tr_raw_score = case(
                (OpportunityTranslation.title.ilike(escaped_pattern, escape="\\"), 90.0),
                (OpportunityTranslation.summary.ilike(escaped_pattern, escape="\\"), 50.0),
                (OpportunityTranslation.description.ilike(escaped_pattern, escape="\\"), 25.0),
                else_=0.0,
            )
            tr_scores_subq = (
                select(
                    OpportunityTranslation.opportunity_id.label("opp_id"),
                    func.max(tr_raw_score).label("tr_score"),
                )
                .where(*tr_match_clauses)
                .group_by(OpportunityTranslation.opportunity_id)
                .subquery("tr_scores")
            )
            tr_coalesced = func.coalesce(tr_scores_subq.c.tr_score, 0.0)
            rank_expr = case((canon_score >= tr_coalesced, canon_score), else_=tr_coalesced)

        # Phase 8.5.1: Use UNION of matching opportunity IDs instead of OR EXISTS (...)
        # so PostgreSQL can use BOTH canonical and translation GIN/trigram indexes directly,
        # while SQL UNION guarantees zero duplicate opportunities and accurate `total`.
        canon_ids_q = select(Opportunity.id.label("opp_id")).where(
            Opportunity.is_published.is_(True),
            Opportunity.verification_status == "verified",
            canon_match,
        )
        tr_ids_q = select(OpportunityTranslation.opportunity_id.label("opp_id")).where(
            *tr_match_clauses
        )
        matched_ids_subq = union(canon_ids_q, tr_ids_q).subquery("matched_ids")
        stmt = stmt.join(matched_ids_subq, matched_ids_subq.c.opp_id == Opportunity.id)

    if filters:
        stmt = stmt.where(*filters)

    # Count BEFORE joining ranking scores so COUNT(*) never computes ts_rank_cd / scores.
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await session.scalar(count_stmt)) or 0)

    if sort == "relevance" and tr_scores_subq is not None:
        stmt = stmt.outerjoin(tr_scores_subq, tr_scores_subq.c.opp_id == Opportunity.id)

    order_clauses = []
    if sort == "recent":
        order_clauses.extend(
            [
                Opportunity.published_at.desc().nulls_last(),
                Opportunity.created_at.desc(),
                Opportunity.id.asc(),
            ]
        )
    elif sort == "deadline":
        order_clauses.extend(
            [
                Opportunity.deadline_at.asc().nulls_last(),
                Opportunity.created_at.desc(),
                Opportunity.id.asc(),
            ]
        )
    else:
        if rank_expr is not None:
            order_clauses.append(rank_expr.desc())
        order_clauses.extend(
            [
                Opportunity.deadline_at.asc().nulls_last(),
                Opportunity.created_at.desc(),
                Opportunity.id.asc(),
            ]
        )

    rows = (await session.scalars(stmt.order_by(*order_clauses).limit(limit).offset(offset))).all()

    matched_by_opp: dict[str, OpportunityTranslation] = {}
    if rows and cleaned_q and tr_match_filter_for_display is not None:
        opp_ids = [r.id for r in rows]
        tr_stmt = select(OpportunityTranslation).where(
            OpportunityTranslation.opportunity_id.in_(opp_ids),
            OpportunityTranslation.is_stale.is_(False),
            OpportunityTranslation.translation_source.in_(_PUBLIC_TRANSLATION_SOURCES),
            tr_match_filter_for_display,
        )
        if locale_chain:
            tr_stmt = tr_stmt.where(OpportunityTranslation.language_code.in_(locale_chain))
        tr_candidates = (await session.scalars(tr_stmt)).all()

        def _locale_priority(tr: OpportunityTranslation) -> tuple[int, int, str]:
            # Exact requested locale (0) > base fallback (1) > other (2),
            # then official (0) > human (1) > ai_reviewed (2).
            if locale_chain:
                try:
                    loc_idx = locale_chain.index(tr.language_code)
                except ValueError:
                    loc_idx = len(locale_chain)
            else:
                loc_idx = 0
            src_order = {"official": 0, "human": 1, "ai_reviewed": 2}.get(tr.translation_source, 9)
            return (loc_idx, src_order, tr.language_code)

        for tr in sorted(tr_candidates, key=_locale_priority):
            matched_by_opp.setdefault(tr.opportunity_id, tr)

    return PaginatedOpportunitiesOut(
        items=[_to_summary(row, matched_translation=matched_by_opp.get(row.id)) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@opportunities_router.get("", response_model=PaginatedOpportunitiesOut)
async def list_opportunities(
    category: CategorySlugParam | None = Query(default=None),
    country: str | None = Query(
        default=None,
        min_length=2,
        max_length=2,
        pattern=r"^[A-Za-z]{2}$",
        description="Filter by host/event location country code (ISO 3166-1 alpha-2). Does not filter applicant eligibility.",
    ),
    eligible_in_country: str | None = Query(
        default=None,
        min_length=2,
        max_length=2,
        pattern=r"^[A-Za-z]{2}$",
        description="Filter by confirmed applicant eligibility for country code (ISO 3166-1 alpha-2). Excludes unknown eligibility.",
    ),
    format: OpportunityFormatParam | None = Query(default=None),
    lifecycle_status: LifecycleStatusParam | None = Query(default=None),
    is_global: bool | None = Query(default=None),
    deadline_before: datetime | None = Query(default=None),
    is_free: bool | None = Query(default=None),
    has_funding: bool | None = Query(default=None),
    lang: str | None = Query(
        default=None,
        min_length=2,
        max_length=35,
        description="Optional BCP 47 tag to scope translation matching (with exact -> base fallback).",
    ),
    sort: SortParam = Query(default="relevance"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedOpportunitiesOut:
    return await _query_opportunities(
        session,
        category=category,
        country=country,
        eligible_in_country=eligible_in_country,
        format_=format,
        lifecycle_status=lifecycle_status,
        is_global=is_global,
        deadline_before=deadline_before,
        is_free=is_free,
        has_funding=has_funding,
        lang=lang,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@search_router.get("", response_model=PaginatedOpportunitiesOut)
async def search_opportunities(
    q: str | None = Query(default=None, max_length=200),
    category: CategorySlugParam | None = Query(default=None),
    country: str | None = Query(
        default=None,
        min_length=2,
        max_length=2,
        pattern=r"^[A-Za-z]{2}$",
        description="Filter by host/event location country code (ISO 3166-1 alpha-2). Does not filter applicant eligibility.",
    ),
    eligible_in_country: str | None = Query(
        default=None,
        min_length=2,
        max_length=2,
        pattern=r"^[A-Za-z]{2}$",
        description="Filter by confirmed applicant eligibility for country code (ISO 3166-1 alpha-2). Excludes unknown eligibility.",
    ),
    format: OpportunityFormatParam | None = Query(default=None),
    lifecycle_status: LifecycleStatusParam | None = Query(default=None),
    is_global: bool | None = Query(default=None),
    deadline_before: datetime | None = Query(default=None),
    is_free: bool | None = Query(default=None),
    has_funding: bool | None = Query(default=None),
    lang: str | None = Query(
        default=None,
        min_length=2,
        max_length=35,
        description="Optional BCP 47 tag to scope translation matching (with exact -> base fallback).",
    ),
    sort: SortParam = Query(default="relevance"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedOpportunitiesOut:
    return await _query_opportunities(
        session,
        q=q,
        category=category,
        country=country,
        eligible_in_country=eligible_in_country,
        format_=format,
        lifecycle_status=lifecycle_status,
        is_global=is_global,
        deadline_before=deadline_before,
        is_free=is_free,
        has_funding=has_funding,
        lang=lang,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@opportunities_router.get("/{slug}", response_model=OpportunityDetailOut)
async def get_opportunity(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> OpportunityDetailOut:
    stmt = (
        select(Opportunity)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.organization),
            selectinload(Opportunity.eligibility_countries),
            selectinload(Opportunity.sources),
            selectinload(Opportunity.evidences),
        )
        .where(
            Opportunity.canonical_slug == slug,
            Opportunity.is_published.is_(True),
            Opportunity.verification_status == "verified",
        )
    )
    opp = await session.scalar(stmt)
    if opp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Published verified opportunity not found.",
        )

    summary = _to_summary(opp)
    return OpportunityDetailOut(
        **summary.model_dump(),
        description=opp.description,
        region=opp.region,
        city=opp.city,
        starts_at=opp.starts_at,
        ends_at=opp.ends_at,
        timezone_hint=opp.timezone_hint,
        eligibility_summary=opp.eligibility_summary,
        confidence_score=opp.confidence_score,
        published_at=opp.published_at,
        organization=(
            OrganizationSummaryOut.model_validate(opp.organization) if opp.organization else None
        ),
        sources=[OpportunitySourceOut.model_validate(s) for s in opp.sources],
        evidences=[FieldEvidenceOut.model_validate(e) for e in opp.evidences],
    )
