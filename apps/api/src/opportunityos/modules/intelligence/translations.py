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
    source_language_tag: str | None = None,
    summary: str | None = None,
    description: str | None = None,
    eligibility_summary: str | None = None,
    reward_summary: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
    reviewed_by_user_id: str | None = None,
    reviewed_at: datetime | None = None,
) -> OpportunityTranslation:
    """Create or update a translation with full provenance & source-content hash.

    Safeguards:
    - Never modifies ``opportunity.verification_status`` or ``opportunity.is_published``.
    - Rejects ``ai_unreviewed`` records carrying human-review metadata.
    - Clears stale ``reviewed_by_user_id`` / ``reviewed_at`` whenever translatable text
      or ``source_content_hash`` changes, or when ``translation_source`` is not
      ``human`` / ``ai_reviewed``.
    """
    if translation_source not in _ALLOWED_TRANSLATION_SOURCES:
        raise ValueError(f"Unsupported translation_source: {translation_source!r}")
    if translation_source == "ai_unreviewed" and (
        reviewed_by_user_id is not None or reviewed_at is not None
    ):
        raise ValueError("ai_unreviewed translations cannot carry human-review metadata.")
    norm_target = normalize_bcp47_tag(target_language)
    if not norm_target:
        raise ValueError("target_language is required.")

    src_hash = compute_source_content_hash(opportunity)
    # Never treat the legacy NOT NULL compatibility default ("en") on Opportunity.language_code
    # as confirmed source language. Require explicit source_language_tag for authoritative provenance.
    src_lang = normalize_bcp47_tag(source_language_tag) if source_language_tag else None
    now = datetime.now(UTC)

    existing = await session.scalar(
        select(OpportunityTranslation).where(
            OpportunityTranslation.opportunity_id == opportunity.id,
            OpportunityTranslation.language_code == norm_target,
        )
    )
    is_human_reviewed = translation_source in {"human", "ai_reviewed"}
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
            reviewed_by_user_id=reviewed_by_user_id if is_human_reviewed else None,
            reviewed_at=reviewed_at if is_human_reviewed else None,
            created_at=now,
            updated_at=now,
        )
        session.add(existing)
    else:
        content_changed = (
            existing.title != title
            or existing.summary != summary
            or existing.description != description
            or existing.eligibility_summary != eligibility_summary
            or existing.reward_summary != reward_summary
            or existing.source_content_hash != src_hash
        )
        existing.source_language_tag = src_lang
        existing.source_content_hash = src_hash
        existing.title = title
        existing.summary = summary
        existing.description = description
        existing.eligibility_summary = eligibility_summary
        existing.reward_summary = reward_summary
        existing.translation_source = translation_source
        existing.is_stale = False if content_changed else existing.is_stale
        existing.provider = provider
        existing.model = model
        existing.prompt_version = prompt_version
        if not is_human_reviewed or content_changed:
            existing.reviewed_by_user_id = reviewed_by_user_id if is_human_reviewed else None
            existing.reviewed_at = reviewed_at if is_human_reviewed else None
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
