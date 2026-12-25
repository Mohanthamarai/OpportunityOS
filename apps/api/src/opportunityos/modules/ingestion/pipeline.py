import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import (
    OpportunityCandidate,
    RawSnapshot,
    SourceItem,
)
from opportunityos.modules.connectors.base import NormalizedCandidate, RawFetchPayload
from opportunityos.modules.deduplication.service import find_duplicate_match
from opportunityos.modules.ingestion.snapshot_store import SnapshotStorage
from opportunityos.modules.intelligence.language import normalize_bcp47_tag


def _extract_http_content_languages(
    headers: dict[str, str] | None,
) -> tuple[str | None, list[str]]:
    """Extract raw HTTP Content-Language header and ALL listed language tags.

    IMPORTANT: HTTP Content-Language describes the intended audience (RFC 9110 §8.5),
    NOT the authoritative language of the opportunity text. It must never be copied
    directly into ``RawSnapshot.source_language_tag`` or take only the first value.
    """
    if not headers:
        return None, []
    raw_value: str | None = None
    for k, v in headers.items():
        if k.lower() == "content-language" and v is not None:
            text = str(v).strip()
            if text:
                raw_value = text
            break
    if not raw_value:
        return None, []

    parsed_tags: list[str] = []
    for part in raw_value.split(","):
        token = part.strip()
        if not token:
            continue
        try:
            norm = normalize_bcp47_tag(token)
        except ValueError:
            norm = None
        if norm and norm not in parsed_tags:
            parsed_tags.append(norm)
    return raw_value, parsed_tags


def _normalize_source_language(tag: str | None) -> str | None:
    if not tag:
        return None
    try:
        return normalize_bcp47_tag(tag)
    except ValueError:
        return None


StageOutcome = Literal[
    "staged_new",
    "unchanged_skipped",
    "updated_existing_source_item",
    "linked_existing_url",
    "duplicate_suspect",
]


@dataclass(frozen=True)
class StagingResult:
    outcome: StageOutcome
    snapshot_id: str
    source_item_id: str | None
    candidate_id: str | None
    matched_opportunity_id: str | None


def _extension_for_content_type(content_type: str) -> str:
    ct = content_type.lower()
    if "json" in ct:
        return "json"
    if "xml" in ct or "rss" in ct or "atom" in ct:
        return "xml"
    if "html" in ct:
        return "html"
    return "bin"


async def stage_candidate(
    session: AsyncSession,
    *,
    snapshot_store: SnapshotStorage,
    payload: RawFetchPayload,
    candidate: NormalizedCandidate,
    source_run_id: str | None = None,
) -> StagingResult:
    """Persist immutable snapshot, upsert source_item, dedup, and stage candidate.

    HARD GUARANTEE: never creates or publishes an Opportunity directly.
    Every staged OpportunityCandidate starts with status='pending_review' (or
    'duplicate_suspect' / 'linked_existing') and is_published=False.
    """
    now = datetime.now(UTC)

    http_content_lang_raw, http_content_langs = _extract_http_content_languages(
        payload.response_headers
    )
    explicit_source_lang = _normalize_source_language(candidate.language_code)

    # 1. Immutable snapshot storage (deduplicated by source_id + canonical_url + content_hash)
    existing_snap = await session.scalar(
        select(RawSnapshot).where(
            RawSnapshot.source_id == payload.source_id,
            RawSnapshot.canonical_url == payload.canonical_url,
            RawSnapshot.content_hash == payload.content_hash,
        )
    )
    if existing_snap is None:
        stored = await asyncio.to_thread(
            snapshot_store.put_immutable,
            payload.raw_bytes,
            extension=_extension_for_content_type(payload.content_type),
            headers=payload.response_headers,
        )
        snapshot = RawSnapshot(
            source_id=payload.source_id,
            source_run_id=source_run_id,
            external_id=candidate.external_id,
            source_url=payload.source_url,
            canonical_url=payload.canonical_url,
            content_type=payload.content_type,
            content_hash=stored.content_hash,
            storage_uri=stored.storage_uri,
            connector_version=candidate.connector_version,
            parser_version=candidate.parser_version,
            response_headers_json=stored.redacted_headers,
            size_bytes=stored.size_bytes,
            is_compressed=stored.is_compressed,
            http_status=payload.http_status,
            etag=payload.etag,
            last_modified_header=payload.last_modified,
            # Populate ONLY from explicit opportunity/source-record language metadata,
            # NEVER from HTTP Content-Language intended-audience header.
            source_language_tag=explicit_source_lang,
            fetched_at=payload.fetched_at,
        )
        session.add(snapshot)
        await session.flush()
    else:
        snapshot = existing_snap

    # 2. Deterministic deduplication
    match = await find_duplicate_match(session, candidate)

    # 3. Maintain stable source_item identity when external_id exists
    source_item: SourceItem | None = None
    if candidate.external_id:
        source_item = await session.scalar(
            select(SourceItem).where(
                SourceItem.source_id == candidate.source_id,
                SourceItem.external_id == candidate.external_id,
            )
        )
        if source_item is not None and match.kind == "exact_content_hash":
            source_item.last_seen_at = now
            await session.commit()
            return StagingResult(
                outcome="unchanged_skipped",
                snapshot_id=snapshot.id,
                source_item_id=source_item.id,
                candidate_id=None,
                matched_opportunity_id=source_item.linked_opportunity_id,
            )
        if source_item is None:
            source_item = SourceItem(
                source_id=candidate.source_id,
                external_id=candidate.external_id,
                canonical_url=candidate.canonical_url,
                latest_content_hash=candidate.content_hash,
                latest_snapshot_id=snapshot.id,
                linked_opportunity_id=match.opportunity_id,
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(source_item)
            await session.flush()
        else:
            source_item.canonical_url = candidate.canonical_url
            source_item.latest_content_hash = candidate.content_hash
            source_item.latest_snapshot_id = snapshot.id
            source_item.last_seen_at = now

    # 4. Determine staging status (NEVER published directly!)
    if match.kind == "exact_canonical_url":
        candidate_status = "linked_existing"
        outcome: StageOutcome = "linked_existing_url"
    elif match.kind == "suspected_cross_source":
        candidate_status = "duplicate_suspect"
        outcome = "duplicate_suspect"
    elif match.kind == "exact_source_external_id":
        candidate_status = "pending_review"
        outcome = "updated_existing_source_item"
    else:
        candidate_status = "pending_review"
        outcome = "staged_new"

    staged = OpportunityCandidate(
        source_id=candidate.source_id,
        source_item_id=source_item.id if source_item else None,
        raw_snapshot_id=snapshot.id,
        external_id=candidate.external_id,
        original_url=candidate.original_url,
        canonical_url=candidate.canonical_url,
        content_hash=candidate.content_hash,
        title=candidate.title,
        summary=candidate.summary,
        description=candidate.description,
        organizer_name=candidate.organizer_name,
        official_url=candidate.official_url,
        application_url=candidate.application_url,
        category_slugs_json=candidate.category_slugs,
        # Preserve legacy NOT NULL compatibility; authoritative provenance stored in raw_metadata_json.
        language_code=explicit_source_lang or "en",
        format=candidate.format,
        country_code=candidate.country_code,
        region=candidate.region,
        city=candidate.city,
        is_global=candidate.is_global,
        starts_at=candidate.starts_at,
        ends_at=candidate.ends_at,
        deadline_at=candidate.deadline_at,
        original_deadline_text=candidate.original_deadline_text,
        timezone_hint=candidate.timezone_hint,
        reward_amount_min=candidate.reward_amount_min,
        reward_amount_max=candidate.reward_amount_max,
        reward_currency=candidate.reward_currency,
        reward_interval=candidate.reward_interval,
        reward_summary=candidate.reward_summary,
        fee_amount=candidate.fee_amount,
        fee_currency=candidate.fee_currency,
        eligibility_summary=candidate.eligibility_summary,
        source_external_status=candidate.source_external_status,
        connector_version=candidate.connector_version,
        parser_version=candidate.parser_version,
        raw_metadata_json={
            **(candidate.raw_metadata or {}),
            "language_provenance": "source_declared" if explicit_source_lang else "unknown",
            "language_is_compatibility_default": explicit_source_lang is None,
            "source_language_tag": explicit_source_lang,
            "http_content_language_raw": http_content_lang_raw,
            "http_content_languages": http_content_langs,
        },
        status=candidate_status,
        is_published=False,
        duplicate_of_opportunity_id=match.opportunity_id,
    )
    session.add(staged)
    await session.commit()
    return StagingResult(
        outcome=outcome,
        snapshot_id=snapshot.id,
        source_item_id=source_item.id if source_item else None,
        candidate_id=staged.id,
        matched_opportunity_id=match.opportunity_id,
    )
