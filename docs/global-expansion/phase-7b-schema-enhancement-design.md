# OpportunityOS — Phase 7B Work Package E: Schema Enhancement Design (Review Gate)

**Date:** 2026-12-25  
**Status:** Design proposal only. **No migration has been created yet.**

## 1. Current Fee Storage
- `opportunity_candidates` already stores nullable `fee_amount` (`NUMERIC(14,2)`) and `fee_currency` (`CHAR(3)`).
- `opportunities` currently has `reward_amount`, `reward_amount_min`, `reward_amount_max`, `reward_interval`, `reward_currency`, and `reward_summary` — **no** `fee_amount`/`fee_currency` columns yet.
- **Proposed additive columns on `opportunities`:** `fee_amount NUMERIC(14,2) NULL`, `fee_currency CHAR(3) NULL` (zero fee never used to mean unknown; unknown stays `NULL`).

## 2. Preserving Original Deadline Text
- `opportunity_candidates` already stores `original_deadline_text TEXT NULL` and `timezone_hint VARCHAR(64) NULL`.
- `opportunities` stores `timezone_hint` but not `original_deadline_text`.
- **Proposed additive column:** `opportunities.original_deadline_text TEXT NULL` copied verbatim during reviewer-approved promotion.

## 3. Multi-Country Eligibility Model
Current `opportunities.country_code CHAR(2)` + `is_global BOOLEAN` cannot represent regional or partial eligibility (e.g., EU-27, ASEAN, Commonwealth, or *"worldwide except Country X"*).
- **Proposed table `opportunity_eligibility_countries`:**
  - `id UUID PK`
  - `opportunity_id UUID FK -> opportunities.id ON DELETE CASCADE`
  - `country_code CHAR(2) NOT NULL`
  - `rule_type VARCHAR(16) NOT NULL CHECK (rule_type IN ('included', 'excluded'))`
  - `UNIQUE(opportunity_id, country_code, rule_type)`
- Semantics:
  - `is_global = TRUE` with no rows → worldwide eligibility.
  - `is_global = TRUE` with `excluded` rows → worldwide except excluded countries.
  - `is_global = FALSE` with `included` rows → restricted to listed countries.
  - `is_global = FALSE` with no rows and `country_code IS NULL` → **eligibility unknown** (never assumed global!).

## 4. Migration Safety & Compatibility
- All new columns are strictly nullable; existing records remain valid with zero backfill guesswork.
- No currency conversion performed anywhere without an explicit timestamped FX rate source.
- Public `/api/v1/opportunities` filters remain backward-compatible (`country` checks `country_code` or `included` rows; `is_free` checks `fee_amount = 0` when non-null).
