import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.base import Base
from opportunityos.db.models import (
    AIExtractionRun,
    ClassificationProposal,
    ExtractionProposal,
    Opportunity,
    OpportunityCandidate,
    ProposalFieldEvidence,
    Source,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.modules.ai_gateway.adapters import MockLLMProvider, OpenAICompatibleProvider
from opportunityos.modules.ai_gateway.base import (
    AIGateway,
    AIInvalidResponseError,
    AIProviderUnavailableError,
    AITimeoutError,
    BaseLLMProvider,
    DisabledLLMProvider,
    LLMResponse,
)
from opportunityos.modules.connectors.base import NormalizedCandidate, RawFetchPayload
from opportunityos.modules.ingestion.normalize import sha256_bytes
from opportunityos.modules.ingestion.pipeline import stage_candidate
from opportunityos.modules.ingestion.snapshot_store import LocalFileSnapshotStore
from opportunityos.modules.intelligence.classifier import validate_classification
from opportunityos.modules.intelligence.language import detect_language
from opportunityos.modules.intelligence.pipeline import extract_candidate_proposal
from opportunityos.modules.intelligence.schemas import ClassificationSuggestion
from opportunityos.modules.sources.service import register_source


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


async def _stage_sample(db_session: AsyncSession, tmp_path: Path, raw_text: str):
    store = LocalFileSnapshotStore(tmp_path / "snaps")
    source = await register_source(
        db_session,
        Source(
            name="AI Pilot Source",
            connector_type="api",
            connector_key="grants_gov_api",
            base_url="https://api.example.org/grants",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
        ),
    )
    raw = raw_text.encode("utf-8")
    payload = RawFetchPayload(
        source_id=source.id,
        source_url="https://api.example.org/grants/1",
        canonical_url="https://api.example.org/grants/1",
        fetched_at=datetime.now(UTC),
        content_type="text/plain",
        raw_bytes=raw,
        content_hash=sha256_bytes(raw),
        http_status=200,
        external_id="g-1",
    )
    cand = NormalizedCandidate(
        source_id=source.id,
        external_id="g-1",
        original_url=payload.source_url,
        canonical_url=payload.canonical_url,
        content_hash=payload.content_hash,
        connector_version="1.0.0",
        parser_version="1.0.0",
        title="Sample Opportunity",
        raw_metadata={"original_classification": "federal_grant"},
    )
    res = await stage_candidate(db_session, snapshot_store=store, payload=payload, candidate=cand)
    assert res.candidate_id is not None
    return res.candidate_id, store


async def test_extraction_grounds_evidence_rejects_fabricated_and_preserves_nulls(
    db_session: AsyncSession, tmp_path: Path
):
    source_text = (
        "Global AI Research Fellowship 2027. Hosted by Open Science Lab. "
        "Applications close on 2027-01-15. Prize amount is 25000 USD."
    )
    candidate_id, store = await _stage_sample(db_session, tmp_path, source_text)

    mock_json = {
        "title": {
            "value": "Global AI Research Fellowship 2027",
            "evidence_excerpt": "Global AI Research Fellowship 2027",
            "confidence": 0.96,
        },
        "registration_deadline": {
            "value": "2027-01-15",
            "evidence_excerpt": "Applications close on 2027-01-15.",
            "confidence": 0.92,
        },
        "prize_amount": {
            "value": "25000",
            "evidence_excerpt": "Prize amount is 25000 USD.",
            "confidence": 0.90,
        },
        "prize_currency": {
            "value": "USD",
            "evidence_excerpt": "25000 USD",
            "confidence": 0.95,
        },
        # Fabricated quote NOT present in source_text -> MUST be rejected & set NULL
        "stipend_amount": {
            "value": "3000",
            "evidence_excerpt": "Monthly stipend of 3000 USD guaranteed.",
            "confidence": 0.88,
        },
        # Invalid date -> MUST be rejected
        "event_start_date": {
            "value": "maybe next autumn",
            "evidence_excerpt": "Applications close on 2027-01-15.",
            "confidence": 0.40,
        },
        # Invalid currency -> MUST be rejected
        "registration_fee": {
            "value": "-10",
            "evidence_excerpt": "Prize amount is 25000 USD.",
            "confidence": 0.50,
        },
        "classification": {
            "primary_category_slug": "fellowship",
            "category_slugs": ["research_program", "invented_fake_category"],
            "subcategory_suggestions": ["ai-research"],
            "confidence": 0.91,
            "explanation": "Fellowship focused on AI research.",
        },
    }

    provider = MockLLMProvider(response_factory=mock_json)
    gateway = AIGateway(provider, input_cost_per_1m_usd=1.0, output_cost_per_1m_usd=2.0)

    res = await extract_candidate_proposal(
        db_session, candidate_id, gateway=gateway, snapshot_store=store
    )
    assert res.outcome == "created"
    assert res.proposal_id is not None

    prop = await db_session.scalar(
        select(ExtractionProposal).where(ExtractionProposal.id == res.proposal_id)
    )
    assert prop is not None
    # Hard guarantees: NEVER verified, NEVER published
    assert prop.is_verified is False
    assert prop.is_published is False
    assert prop.extracted_fields_json["title"] == "Global AI Research Fellowship 2027"
    assert prop.extracted_fields_json["registration_deadline"] == "2027-01-15"
    assert prop.extracted_fields_json["prize_amount"] == "25000"
    assert prop.extracted_fields_json["prize_currency"] == "USD"
    # Rejected / invalid fields MUST be NULL
    assert prop.extracted_fields_json["stipend_amount"] is None
    assert prop.extracted_fields_json["event_start_date"] is None
    assert prop.extracted_fields_json["registration_fee"] is None
    assert prop.extracted_fields_json["age_restrictions"] is None

    evidences = (
        await db_session.scalars(
            select(ProposalFieldEvidence).where(ProposalFieldEvidence.proposal_id == prop.id)
        )
    ).all()
    ev_by_field = {e.field_name: e for e in evidences}
    assert ev_by_field["title"].evidence_validation_status == "matched"
    assert ev_by_field["title"].match_start_offset == 0
    assert ev_by_field["stipend_amount"].evidence_validation_status == "fabricated_rejected"
    assert ev_by_field["event_start_date"].evidence_validation_status == "invalid_value"
    assert all(e.is_verified is False for e in evidences)

    cls = await db_session.scalar(
        select(ClassificationProposal).where(ClassificationProposal.proposal_id == prop.id)
    )
    assert cls is not None
    assert cls.primary_category_slug == "fellowship"
    assert cls.suggested_category_slugs_json == ["fellowship", "research_program"]
    assert cls.rejected_invalid_slugs_json == ["invented_fake_category"]
    assert cls.original_source_classification == "federal_grant"

    # Zero opportunities created or published
    assert len((await db_session.scalars(select(Opportunity))).all()) == 0

    # Cost recorded because pricing was configured
    run = await db_session.scalar(select(AIExtractionRun).where(AIExtractionRun.id == res.run_id))
    assert run is not None and run.estimated_cost_usd == Decimal("0.000280")

    # Idempotent repeat call skips cleanly
    res2 = await extract_candidate_proposal(
        db_session, candidate_id, gateway=gateway, snapshot_store=store
    )
    assert res2.outcome == "skipped_already_processed"
    assert provider.calls == 1

    # Reprocessing with new schema_version creates a new run
    res3 = await extract_candidate_proposal(
        db_session,
        candidate_id,
        gateway=gateway,
        snapshot_store=store,
        schema_version="2.0.0",
    )
    assert res3.outcome == "created"
    assert provider.calls == 2


async def test_multilingual_detection_and_translation_separation(
    db_session: AsyncSession, tmp_path: Path
):
    assert detect_language(
        "Beca internacional para el programa con fecha límite"
    ).language_code == ("es")
    assert detect_language("छात्रवृत्ति आवेदन").language_code == "hi"
    assert detect_language("国際奨学金プログラム").language_code == "ja"
    assert detect_language("منحة دراسية").language_code == "ar"

    es_text = "Beca Internacional de Ciencia 2027 para el programa de investigación."
    candidate_id, store = await _stage_sample(db_session, tmp_path, es_text)
    cand_before = await db_session.scalar(
        select(OpportunityCandidate).where(OpportunityCandidate.id == candidate_id)
    )
    assert cand_before is not None

    mock_json = {
        "title": {
            "value": "Beca Internacional de Ciencia 2027",
            "evidence_excerpt": "Beca Internacional de Ciencia 2027",
            "confidence": 0.9,
        },
        "multilingual": {
            "detected_language": "es",
            "translated_summary_en": "International Science Scholarship 2027.",
        },
    }
    gateway = AIGateway(MockLLMProvider(response_factory=mock_json))
    res = await extract_candidate_proposal(
        db_session, candidate_id, gateway=gateway, snapshot_store=store
    )
    assert res.outcome == "created"
    prop = await db_session.scalar(
        select(ExtractionProposal).where(ExtractionProposal.id == res.proposal_id)
    )
    assert prop is not None
    assert prop.original_language == "es"
    assert prop.translated_summary_en == "International Science Scholarship 2027."
    # Original candidate record untouched
    cand_after = await db_session.scalar(
        select(OpportunityCandidate).where(OpportunityCandidate.id == candidate_id)
    )
    assert cand_after is not None and cand_after.title == cand_before.title


def test_classification_validator_handles_invalid_and_uncertain():
    invalid_only = validate_classification(
        ClassificationSuggestion(
            primary_category_slug="not_real",
            category_slugs=["also_fake"],
            confidence=0.9,
        )
    )
    assert invalid_only.status == "rejected"
    assert invalid_only.primary_category_slug is None
    assert invalid_only.rejected_invalid_slugs == ["not_real", "also_fake"]

    low_conf = validate_classification(
        ClassificationSuggestion(
            primary_category_slug="hackathon",
            category_slugs=["hackathon"],
            confidence=0.4,
        )
    )
    assert low_conf.status == "uncertain"


async def test_gateway_timeout_retry_and_openai_compatible_adapter():
    class SlowOnceProvider(BaseLLMProvider):
        provider_name = "slow"
        model_name = "slow-1"

        def __init__(self):
            self.attempts = 0

        async def extract_structured(self, *, system_prompt, untrusted_source_text, json_schema):
            self.attempts += 1
            if self.attempts == 1:
                await asyncio.sleep(0.3)
            return LLMResponse(provider="slow", model="slow-1", parsed_json={})

    slow = SlowOnceProvider()
    gw = AIGateway(slow, timeout_seconds=0.05, max_retries=1)
    resp, retries = await gw.extract(
        system_prompt="sys", untrusted_source_text="src", json_schema={}
    )
    assert retries == 1
    assert resp.provider == "slow"

    # Permanently slow provider raises AITimeoutError
    class AlwaysSlow(BaseLLMProvider):
        async def extract_structured(self, **_kwargs):
            await asyncio.sleep(0.3)

    with pytest.raises(AITimeoutError):
        await AIGateway(AlwaysSlow(), timeout_seconds=0.02, max_retries=0).extract(
            system_prompt="sys", untrusted_source_text="src", json_schema={}
        )

    # Disabled provider fails cleanly
    with pytest.raises(AIProviderUnavailableError):
        await AIGateway(DisabledLLMProvider(), max_retries=0).extract(
            system_prompt="sys", untrusted_source_text="src", json_schema={}
        )

    # OpenAICompatibleProvider parses valid response & rejects invalid JSON
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            headers={"x-request-id": "req-abc"},
            content=json.dumps(
                {
                    "choices": [{"message": {"content": '{"title":{"value":"Hi"}}'}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 20},
                }
            ).encode(),
        )
    )
    adapter = OpenAICompatibleProvider(
        base_url="https://api.example.org/v1",
        model_name="gpt-test",
        api_key="never-logged",
        transport=ok_transport,
    )
    out = await adapter.extract_structured(
        system_prompt="sys", untrusted_source_text="text", json_schema={}
    )
    assert out.parsed_json == {"title": {"value": "Hi"}}
    assert out.input_tokens == 50
    assert out.request_id == "req-abc"

    bad_adapter = OpenAICompatibleProvider(
        base_url="https://api.example.org/v1",
        model_name="gpt-test",
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200, content=b'{"choices":[{"message":{"content":"not-json"}}]}'
            )
        ),
    )
    with pytest.raises(AIInvalidResponseError):
        await bad_adapter.extract_structured(
            system_prompt="sys", untrusted_source_text="text", json_schema={}
        )


async def test_db_constraints_block_verified_or_published_ai_proposal(
    db_session: AsyncSession, tmp_path: Path
):
    candidate_id, store = await _stage_sample(db_session, tmp_path, "Test opportunity text.")
    cand = await db_session.scalar(
        select(OpportunityCandidate).where(OpportunityCandidate.id == candidate_id)
    )
    assert cand is not None and cand.raw_snapshot_id is not None

    run = AIExtractionRun(
        candidate_id=cand.id,
        raw_snapshot_id=cand.raw_snapshot_id,
        schema_version="1.0.0",
        prompt_version="1.0.0",
        provider="mock",
        model="mock-v1",
        request_id="req-1",
        status="succeeded",
    )
    db_session.add(run)
    await db_session.flush()

    bad_prop = ExtractionProposal(
        run_id=run.id,
        candidate_id=cand.id,
        raw_snapshot_id=cand.raw_snapshot_id,
        schema_version="1.0.0",
        prompt_version="1.0.0",
        is_verified=True,
        is_published=False,
    )
    db_session.add(bad_prop)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()
