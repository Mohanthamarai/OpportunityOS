# OpportunityOS — Phase 7A Source Prioritization & First Batch Recommendation

**Date:** 2026-12-25  
**Principle:** Integration priority is **strictly separate** from source authority and field verification. A high integration priority means a source is legally/technically clean and fills major coverage gaps—it does **not** mean its records skip human verification.

---

## Prioritization Criteria (Transparent Qualitative Rubric)

1. **Official API / Feed Availability:** Documented REST API or RSS/Atom preferred over exports or webpages.
2. **Permission & Licensing Clarity:** Explicit public API terms or Open Government Licence preferred.
3. **Category Gap Uplift:** Prioritizes categories *beyond* `grant` / `funding` (where US/EU already exist).
4. **Geographic Gap Uplift:** Prioritizes coverage across Africa, Asia, Middle East, Latin America, UK, and global/multilateral tracks.
5. **Live Open-Call Data:** Prefers sources supplying actual `registration_deadline` / open application links over historical awarded-grant ledgers.
6. **Maintenance Complexity:** Lower auth/schema drift risk scores higher.

---

## Recommended Phase 7B First Batch (4 High-Value Sources)

| Priority | Source | New Categories Unlocked | New Regions Unlocked | Auth | Why Selected |
| --- | --- | --- | --- | --- | --- |
| **1** | **ReliefWeb API v2 (`/v2/training`)** | `course`, `conference`, `fellowship` | Global (Africa, Asia, Middle East, LatAm) | Free `appname` | Official Swagger-documented API with **real `registration_deadline`, `cost` (free/fee-based), `format` (online/on-site), and `training_language`**. |
| **2** | **ReliefWeb API v2 (`/v2/jobs`, filtered to internships/volunteering)** | `internship`, `volunteering` | Global (non-US/non-EU uplift) | Free `appname` | Reuses the same ReliefWeb adapter with taxonomy filter (`job_type`), strictly excluding general jobs. |
| **3** | **UN Volunteers (UNV) Open API** | `volunteering`, `exchange_program` | Global | Free portal signup | Official dedicated UN API expanding volunteering & global mobility opportunities. |
| **4** | **UKRI Gateway to Research (GtR) API v3** | `research_program`, `grant` (UK) | United Kingdom | **None** | Keyless Open Government Licence v3 API with Swagger/OpenAPI. **Caveat:** clearly tag records as `awarded_reference` vs. live open calls until open-call feeds are paired. |

### Secondary / Research-Intelligence Batch (Phase 7B.2)
- **World Bank Projects & Operations API v2** (keyless, strong global/developing-economy uplift; filter active/pipeline projects carefully).
- **OpenAlex `/awards` + `/funders`** (global research-funder intelligence; **do not** mix historical awards into open-application feeds without explicit status labeling).

### Explicitly Deferred
- Devpost, MLH, GSoC, DAAD, Australia GrantConnect, UNESCO Careers — **no official public APIs verified**; pursue official organizer partnership/submission feeds rather than prohibited scraping.
