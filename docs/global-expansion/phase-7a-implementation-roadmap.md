# OpportunityOS — Phase 7A Implementation Roadmap (Phase 7B & 7C)

**Date:** 2026-12-25  
**Status:** Planning document only. Do **not** start Phase 7B or Phase 7C until explicitly approved.

---

## Phase 7B — Verified Global Connector Expansion

### Work Package 7B.1 — Multilateral & UK Connectors (Batch 1)
1. **ReliefWeb Connector (`reliefweb_api.py`):**
   - Single reusable adapter supporting `/v2/training` (`course`, `conference`, `fellowship`) and filtered `/v2/jobs` (`internship`, `volunteering`).
   - Env var: `RELIEFWEB_APPNAME` (required approved parameter).
   - Preserves `dates.registration_deadline`, `cost` (`free` vs `fee-based`), `format`, and `training_language`.
2. **UN Volunteers Connector (`unv_api.py`):**
   - Uses official `https://apidata.unv.org/` endpoint once API credentials are registered.
   - Maps to `volunteering` / `exchange_program`, preserving raw UNV assignment classifications.
3. **UKRI GtR Connector (`ukri_gtr_api.py`):**
   - Keyless `GET https://gtr.ukri.org/api/v3/awards`.
   - Explicitly flags `source_external_status="awarded_reference"` (never masquerades as an open call with an invented deadline!).

### Work Package 7B.2 — Coverage Intelligence API & UI
- Add `GET /api/v1/admin/coverage` returning real coverage computed **exclusively** from `enabled=True, access_policy_approved=True, last_success_at IS NOT NULL` sources.
- Never report unverified leads or disabled sources as active coverage.

### Work Package 7B.3 — Schema Enhancements (Additive Migration)
- Optional additive migration adding:
  - `opportunities.fee_amount`, `opportunities.fee_currency`, `opportunities.original_deadline_text`
  - `opportunity_eligible_countries` join/table (for multi-country eligibility sets like EU-27, Commonwealth, ASEAN)

---

## Phase 7C — Multilingual Platform & Search Upgrade

1. **BCP 47 Validation & Enhanced Language Detection:** Validate tags (`en`, `es`, `fr`, `de`, `pt-BR`, `hi`, `ja`, `zh-Hans`, `ar`), flag unsupported languages for review.
2. **Translated Summaries Pipeline:** Populate `opportunity_translations` separately from original-language content with `translation_source` (`official | human | ai_reviewed | ai_unreviewed`).
3. **Multilingual Frontend (`next-intl`):** Localized navigation/UI catalogs (`en` first, then `es`/`fr`/`hi`/`de`), RTL layout readiness for `ar`.
4. **Search Engine Upgrade (When Scale Warrants):** Abstract `SearchRepository` so Meilisearch or Typesense can replace PostgreSQL `'simple'` FTS for CJK/Arabic/multilingual stemming without touching API contracts.
5. **Organizer / Community Submission Portal (Tier 3 Connectors):** Solves the hackathon/scholarship gap (Devpost, MLH, DAAD, GSoC) legally via direct organizer submissions instead of prohibited scraping.
