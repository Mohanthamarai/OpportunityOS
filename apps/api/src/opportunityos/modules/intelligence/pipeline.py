import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from opportunityos.db.models import (
    AIExtractionRun,
    ClassificationProposal,
    ExtractionProposal,
    OpportunityCandidate,
    ProposalFieldEvidence,
    RawSnapshot,
)
from opportunityos.modules.ai_gateway.base import AIGateway, AIGatewayError
from opportunityos.modules.ingestion.snapshot_store import SnapshotStorage
from opportunityos.modules.intelligence.classifier import validate_classification
from opportunityos.modules.intelligence.evidence import validate_and_ground_field
from opportunityos.modules.intelligence.language import SUPPORTED_LANGUAGES, detect_language
from opportunityos.modules.intelligence.schemas import (
    EXTRACTION_FIELD_NAMES,
    EXTRACTION_PROMPT_VERSION,
    EXTRACTION_SCHEMA_VERSION,
    EXTRACTION_SYSTEM_PROMPT,
    UntrustedExtractionOutput,
)

ExtractionOutcome = Literal["created", "skipped_already_processed", "failed"]


@dataclass(frozen=True)
class ExtractionPipelineResult:
    outcome: ExtractionOutcome
    run_id: str | None
    proposal_id: str | None
    warnings_count: int = 0
    error_code: str | None = None


async def extract_candidate_proposal(
    session: AsyncSession,
    candidate_id: str,
    *,
    gateway: AIGateway,
    snapshot_store: SnapshotStorage,
    schema_version: str = EXTRACTION_SCHEMA_VERSION,
    prompt_version: str = EXTRACTION_PROMPT_VERSION,
) -> ExtractionPipelineResult:
    """Run evidence-grounded AI extraction on a staged candidate.

    HARD GUARANTEES:
      - Never modifies `raw_snapshots`, `opportunity_candidates`, or `opportunities`.
      - Never sets `is_verified=True` or `is_published=True`.
      - Discards any field whose value fails validation or whose quote is fabricated.
      - Idempotent on `(candidate_id, raw_snapshot_id, schema_version, prompt_version)`.
    """
    candidate = await session.scalar(
        select(OpportunityCandidate).where(OpportunityCandidate.id == candidate_id)
    )
    if candidate is None or candidate.raw_snapshot_id is None:
        return ExtractionPipelineResult(
            outcome="failed",
            run_id=None,
            proposal_id=None,
            error_code="candidate_or_snapshot_missing",
        )

    snapshot = await session.scalar(
        select(RawSnapshot).where(RawSnapshot.id == candidate.raw_snapshot_id)
    )
    if snapshot is None:
        return ExtractionPipelineResult(
            outcome="failed",
            run_id=None,
            proposal_id=None,
            error_code="snapshot_missing",
        )

    # Idempotency check
    existing_run = await session.scalar(
        select(AIExtractionRun).where(
            AIExtractionRun.candidate_id == candidate.id,
            AIExtractionRun.raw_snapshot_id == snapshot.id,
            AIExtractionRun.schema_version == schema_version,
            AIExtractionRun.prompt_version == prompt_version,
        )
    )
    if existing_run is not None and existing_run.status == "succeeded":
        existing_prop = await session.scalar(
            select(ExtractionProposal).where(ExtractionProposal.run_id == existing_run.id)
        )
        return ExtractionPipelineResult(
            outcome="skipped_already_processed",
            run_id=existing_run.id,
            proposal_id=existing_prop.id if existing_prop else None,
        )

    raw_bytes = snapshot_store.get_bytes(snapshot.storage_uri)
    source_text = raw_bytes.decode("utf-8", errors="replace")
    lang_info = detect_language(source_text)

    run = existing_run or AIExtractionRun(
        candidate_id=candidate.id,
        raw_snapshot_id=snapshot.id,
        schema_version=schema_version,
        prompt_version=prompt_version,
        provider="pending",
        model="pending",
        request_id=str(uuid4()),
        status="running",
        detected_language=lang_info.language_code,
        extraction_language=lang_info.language_code or "unknown",
        started_at=datetime.now(UTC),
    )
    if existing_run is None:
        session.add(run)
    else:
        run.status = "running"
        run.error_code = None
        run.error_message = None
    await session.commit()

    try:
        llm_resp, retries = await gateway.extract(
            system_prompt=EXTRACTION_SYSTEM_PROMPT,
            untrusted_source_text=source_text,
            json_schema=UntrustedExtractionOutput.model_json_schema(),
        )
        run.provider = llm_resp.provider
        run.model = llm_resp.model
        run.request_id = llm_resp.request_id or run.request_id
        run.input_tokens = llm_resp.input_tokens
        run.output_tokens = llm_resp.output_tokens
        run.latency_ms = llm_resp.latency_ms
        run.estimated_cost_usd = llm_resp.estimated_cost_usd
        run.retry_count = retries

        try:
            untrusted = UntrustedExtractionOutput.model_validate(llm_resp.parsed_json)
        except ValidationError as exc:
            run.status = "failed"
            run.error_code = "schema_validation_failed"
            run.error_message = str(exc)[:2000]
            run.finished_at = datetime.now(UTC)
            await session.commit()
            return ExtractionPipelineResult(
                outcome="failed",
                run_id=run.id,
                proposal_id=None,
                error_code="schema_validation_failed",
            )

        extracted_fields: dict = {}
        warnings: list[str] = []
        evidence_rows: list[ProposalFieldEvidence] = []

        for field_name in EXTRACTION_FIELD_NAMES:
            field_obj = getattr(untrusted, field_name)
            if field_obj.value is None:
                extracted_fields[field_name] = None
                continue

            grounded = validate_and_ground_field(
                field_name=field_name,
                raw_value=field_obj.value,
                evidence_excerpt=field_obj.evidence_excerpt,
                source_text=source_text,
            )
            extracted_fields[field_name] = grounded.accepted_value
            if grounded.warning:
                warnings.append(grounded.warning)

            evidence_rows.append(
                ProposalFieldEvidence(
                    raw_snapshot_id=snapshot.id,
                    source_url=candidate.original_url,
                    field_name=field_name,
                    extracted_value_json=json.dumps(field_obj.value, ensure_ascii=False),
                    evidence_excerpt=grounded.evidence_excerpt,
                    match_start_offset=grounded.start_offset,
                    match_end_offset=grounded.end_offset,
                    extraction_model=llm_resp.model,
                    prompt_version=prompt_version,
                    schema_version=schema_version,
                    confidence=(
                        Decimal(f"{field_obj.confidence:.3f}")
                        if field_obj.confidence is not None
                        else None
                    ),
                    evidence_validation_status=grounded.status,
                    is_verified=False,  # Hard guarantee
                )
            )

        detected_lang = untrusted.multilingual.detected_language or lang_info.language_code
        lang_uncertain = lang_info.uncertain or (
            detected_lang is not None and detected_lang not in SUPPORTED_LANGUAGES
        )
        if lang_uncertain:
            warnings.append(f"Source language uncertain or unsupported: {detected_lang!r}.")

        proposal = ExtractionProposal(
            run_id=run.id,
            candidate_id=candidate.id,
            raw_snapshot_id=snapshot.id,
            schema_version=schema_version,
            prompt_version=prompt_version,
            extracted_fields_json=extracted_fields,
            original_language=detected_lang,
            language_uncertain=lang_uncertain,
            translated_summary_en=untrusted.multilingual.translated_summary_en,
            validation_warnings_json=warnings,
            validation_status="valid_with_warnings" if warnings else "pending_review",
            is_verified=False,  # Hard guarantee
            is_published=False,  # Hard guarantee
        )
        session.add(proposal)
        await session.flush()

        for ev in evidence_rows:
            ev.proposal_id = proposal.id
            session.add(ev)

        validated_cls = validate_classification(untrusted.classification)
        orig_cls = (candidate.raw_metadata_json or {}).get("original_classification")
        session.add(
            ClassificationProposal(
                proposal_id=proposal.id,
                primary_category_slug=validated_cls.primary_category_slug,
                suggested_category_slugs_json=validated_cls.valid_category_slugs,
                rejected_invalid_slugs_json=validated_cls.rejected_invalid_slugs,
                subcategory_suggestions_json=validated_cls.subcategory_suggestions,
                original_source_classification=str(orig_cls) if orig_cls else None,
                confidence=(
                    Decimal(f"{validated_cls.confidence:.3f}")
                    if validated_cls.confidence is not None
                    else None
                ),
                explanation=validated_cls.explanation,
                status=validated_cls.status,
            )
        )

        run.detected_language = detected_lang
        run.status = "succeeded"
        run.finished_at = datetime.now(UTC)
        await session.commit()

        return ExtractionPipelineResult(
            outcome="created",
            run_id=run.id,
            proposal_id=proposal.id,
            warnings_count=len(warnings),
        )
    except AIGatewayError as exc:
        run.status = "failed"
        run.error_code = exc.error_code
        run.error_message = str(exc)[:2000]
        run.finished_at = datetime.now(UTC)
        await session.commit()
        return ExtractionPipelineResult(
            outcome="failed",
            run_id=run.id,
            proposal_id=None,
            error_code=exc.error_code,
        )
