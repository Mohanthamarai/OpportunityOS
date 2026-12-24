# ADR-0001: Modular Monolith & Data Integrity Rules

- **Status:** Accepted
- **Date:** 2026-12-24

## Context
OpportunityOS must support 15 opportunity categories, worldwide multi-language expansion, strict provenance/evidence rules, and low initial operating costs.

## Decisions
1. **Modular Monolith:** Single FastAPI codebase under `apps/api/src/opportunityos/modules/` with strict router -> service -> repository boundaries. Defer microservices until measured bottlenecks appear.
2. **Database:** PostgreSQL with SQLAlchemy 2 async + Alembic migrations. Supabase used strictly for Auth (and optionally managed Postgres hosting) so the schema remains portable.
3. **Separated Statuses:** `verification_status` (`unverified`, `pending_review`, `verified`, `rejected`, `conflicting`) is orthogonal to `lifecycle_status` (`draft`, `upcoming`, `open`, `closing_soon`, `closed`, `archived`, `cancelled`).
4. **Hard Publication Gate:** Database CHECK constraint `is_published = FALSE OR verification_status = 'verified'` guarantees unverified records cannot leak through public queries.
5. **Untrusted AI Output:** LLM extraction is isolated behind `BaseLLMProvider`, validated with Pydantic, and grounded against `raw_snapshots` evidence snippets before acceptance.
6. **Low-RAM Local Dev:** Prefer Python 3.12 via `uv` + Next.js on host with managed free-tier Postgres/Redis while keeping Dockerfiles and `docker-compose.yml` ready for CI and Linux deployment.
