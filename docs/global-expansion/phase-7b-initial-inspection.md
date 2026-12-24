# OpportunityOS — Phase 7B Initial Inspection Report

**Date:** 2026-12-25  
**Repository:** `D:\MOHAN projects\Hackathon discovery app`

## 1. Existing Reusable Components
- **Connector contract:** `BaseConnector` (`apps/api/src/opportunityos/modules/connectors/base.py`) requiring `discover()`, `fetch()`, `parse()`, `normalize()`, `validate()`, `get_next_cursor()`, and `health_check()`, with typed Pydantic models (`SourceConfig`, `RawFetchPayload`, `ParsedRecord`, `NormalizedCandidate`, `ConnectorHealth`) and retryable vs. non-retryable errors (`RateLimitError`, `TransientNetworkError`, `AuthConfigurationError`, `MalformedResponseError`).
- **Registry:** `connector_registry` (`modules/connectors/registry.py`) holding 5 existing connectors (`grants_gov_api`, `eu_funding_tenders_api`, `usajobs_api`, `rss_atom`, `json_feed`).
- **Outbound security & rate limiting:** `safe_http_fetch` with IP pinning (`core/ssrf.py`), `RedisTokenBucketLimiter` / `AsyncTokenBucketLimiter` (`core/rate_limit.py`).
- **Pipeline & runner:** `run_source_ingestion()` (`modules/ingestion/runner.py`) with DB lease locking (`locked_until`, `locked_by`), exponential backoff, circuit breaker (`MAX_CONSECUTIVE_FAILURES = 5`), `LocalFileSnapshotStore`, and `stage_candidate()` (`modules/ingestion/pipeline.py`).
- **Admin Ops & RBAC:** `admin_ops_router` (`modules/admin_ops/router.py`) enforcing `require_auditor` / `require_reviewer` / `require_admin`.

## 2. Source-Category Mapping Semantics
- `sources` links to `categories` via `source_categories` (`source_id`, `category_id`).
- All 15 canonical categories in `db/seed_categories.py` remain unchanged.

## 3. Candidate Ingestion & Provenance Flow
`Connector.fetch()` → `RawFetchPayload` → `LocalFileSnapshotStore.put_immutable()` (gzipped SHA-256 content-addressed) → `RawSnapshot` → `DeterministicDeduplicator` → `SourceItem` (`UNIQUE(source_id, external_id)`) → `OpportunityCandidate` (`is_published=FALSE` enforced by DB `CHECK`).

## 4. Migration Chain Status
- Clean linear chain: `0001_initial_schema` → `0002_fts_search_vector_trigger` → `0003_phase2a_discovery_foundation` → `0004_phase2b_leases_and_scheduling` → `0005_phase3_ai_intelligence` → `0006_phase4_verification_moderation` → `0007_phase5_user_platform`.
- **No new migration is required** for Phase 7B connectors or Coverage Intelligence. Work Package E schema additions remain in a design report pending review.

## 5. Conflicts / Gaps Noted
- **None blocking** connector or Coverage API implementation.
- **UNV (`apidata.unv.org`)** public endpoint schema requires verifying portal documentation; if unavailable without signup, connector will be scaffolded cleanly as `awaiting_credentials` rather than inventing undocumented paths.
- **UKRI GtR v3** serves **awarded** research projects — project end dates must **never** be mapped to `deadline_at`, and records must carry `source_external_status="awarded_reference"`.
