from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import Opportunity, OpportunitySource, SourceItem
from opportunityos.modules.connectors.base import NormalizedCandidate

MatchKind = Literal[
    "exact_source_external_id",
    "exact_canonical_url",
    "exact_content_hash",
    "suspected_cross_source",
    "no_match",
]


@dataclass(frozen=True)
class DedupMatch:
    kind: MatchKind
    opportunity_id: str | None = None
    source_item_id: str | None = None
    similarity_score: Decimal = Decimal("0.000")
    reason: str = "no_match"


def compute_text_similarity(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a.strip().lower(), b.strip().lower()).ratio()


async def find_duplicate_match(
    session: AsyncSession,
    candidate: NormalizedCandidate,
    *,
    cross_source_threshold: float = 0.85,
) -> DedupMatch:
    """Deterministic dedup order: external_id -> canonical_url -> content_hash -> fuzzy suspect."""
    # 1. Exact stable source identity: (source_id, external_id)
    if candidate.external_id:
        item = await session.scalar(
            select(SourceItem).where(
                SourceItem.source_id == candidate.source_id,
                SourceItem.external_id == candidate.external_id,
            )
        )
        if item is not None:
            if item.latest_content_hash == candidate.content_hash:
                return DedupMatch(
                    kind="exact_content_hash",
                    opportunity_id=item.linked_opportunity_id,
                    source_item_id=item.id,
                    similarity_score=Decimal("1.000"),
                    reason="unchanged_content_hash",
                )
            return DedupMatch(
                kind="exact_source_external_id",
                opportunity_id=item.linked_opportunity_id,
                source_item_id=item.id,
                similarity_score=Decimal("1.000"),
                reason="source_external_id",
            )

    # 2. Exact canonical URL across existing opportunity sources
    opp_src = await session.scalar(
        select(OpportunitySource).where(OpportunitySource.canonical_url == candidate.canonical_url)
    )
    if opp_src is not None:
        return DedupMatch(
            kind="exact_canonical_url",
            opportunity_id=opp_src.opportunity_id,
            similarity_score=Decimal("1.000"),
            reason="canonical_url",
        )

    # 3. Cross-source fuzzy suspect check (title + optional deadline/country boost)
    opps = (await session.scalars(select(Opportunity))).all()
    best_opp: Opportunity | None = None
    best_score = 0.0
    for opp in opps:
        score = compute_text_similarity(candidate.title, opp.title)
        if (
            candidate.deadline_at is not None
            and opp.deadline_at is not None
            and abs((candidate.deadline_at - opp.deadline_at).total_seconds()) <= 86400
        ):
            score = min(1.0, score + 0.08)
        if (
            candidate.country_code is not None
            and opp.country_code is not None
            and candidate.country_code == opp.country_code
        ):
            score = min(1.0, score + 0.04)
        if score > best_score:
            best_score = score
            best_opp = opp

    if best_opp is not None and best_score >= cross_source_threshold:
        return DedupMatch(
            kind="suspected_cross_source",
            opportunity_id=best_opp.id,
            similarity_score=Decimal(f"{best_score:.3f}"),
            reason="title_date_location_similarity",
        )

    return DedupMatch(kind="no_match")
