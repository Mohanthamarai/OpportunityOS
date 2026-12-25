"""Translation provenance, source-content hashing, and staleness helpers.

Hard rule: translations are display aids ONLY and must never set
``verification_status='verified'`` or ``is_published=True``.
"""

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import Opportunity, OpportunityTranslation
from opportunityos.modules.intelligence.language import normalize_bcp47_tag

_ALLOWED_TRANSLATION_SOURCES = frozenset({"official", "human", "ai_reviewed", "ai_unreviewed"})


def compute_source_content_hash(opp: Opportunity) -> str:
    """Deterministic SHA-256 hash over translatable canonical Opportunity fields."""
    payload = {
        "title": opp.title or "",
        "summary": opp.summary or "",
        "description": opp.description or "",
        "eligibility_summary": opp.eligibility_summary or "",
        "reward_summary": opp.reward_summary or "",
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


async def upsert_translation(
    session: AsyncSession,
    *,
    opportunity: Opportunity,
    target_language: str,
    title: str,
    translation_source: str,
    summary: str | None = None,
    description: str | None = None,
    eligibility_summary: str | None = None,
    reward_summary: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
) -> OpportunityTranslation:
    """Create or update a translation with full provenance & source-content hash.

    Never modifies ``opportunity.verification_status`` or ``opportunity.is_published``.
    """
    if translation_source not in _ALLOWED_TRANSLATION_SOURCES:
        raise ValueError(f"Unsupported translation_source: {translation_source!r}")
    norm_target = normalize_bcp47_tag(target_language)
    if not norm_target:
        raise ValueError("target_language is required.")

    src_hash = compute_source_content_hash(opportunity)
    src_lang = normalize_bcp47_tag(opportunity.language_code) if opportunity.language_code else None
    now = datetime.now(UTC)

    existing = await session.scalar(
        select(OpportunityTranslation).where(
            OpportunityTranslation.opportunity_id == opportunity.id,
            OpportunityTranslation.language_code == norm_target,
        )
    )
    if existing is None:
        existing = OpportunityTranslation(
            opportunity_id=opportunity.id,
            language_code=norm_target,
            source_language_tag=src_lang,
            source_content_hash=src_hash,
            title=title,
            summary=summary,
            description=description,
            eligibility_summary=eligibility_summary,
            reward_summary=reward_summary,
            translation_source=translation_source,
            is_stale=False,
            provider=provider,
            model=model,
            prompt_version=prompt_version,
            created_at=now,
            updated_at=now,
        )
        session.add(existing)
    else:
        existing.source_language_tag = src_lang
        existing.source_content_hash = src_hash
        existing.title = title
        existing.summary = summary
        existing.description = description
        existing.eligibility_summary = eligibility_summary
        existing.reward_summary = reward_summary
        existing.translation_source = translation_source
        existing.is_stale = False
        existing.provider = provider
        existing.model = model
        existing.prompt_version = prompt_version
        existing.updated_at = now

    await session.flush()
    return existing


async def mark_stale_translations(
    session: AsyncSession,
    opportunity: Opportunity,
) -> int:
    """Flag translations as stale whenever canonical Opportunity text hash drifts."""
    current_hash = compute_source_content_hash(opportunity)
    translations = (
        await session.scalars(
            select(OpportunityTranslation).where(
                OpportunityTranslation.opportunity_id == opportunity.id
            )
        )
    ).all()
    flagged = 0
    for tr in translations:
        if tr.source_content_hash != current_hash and not tr.is_stale:
            tr.is_stale = True
            flagged += 1
    if flagged:
        await session.flush()
    return flagged
