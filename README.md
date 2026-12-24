# OpportunityOS

Global opportunity intelligence platform that discovers, collects, classifies, verifies, publishes, and tracks opportunities across **15 canonical categories**:

Hackathons, competitions, scholarships, internships, fellowships, research programs, grants, funding, startup challenges, awards, courses, developer programs, conferences, exchange programs, and volunteering opportunities.

## Architecture Principles

- **Modular monolith first:** FastAPI backend (`apps/api`) with clean module boundaries + Next.js App Router frontend (`apps/web`).
- **Non-negotiable data integrity:**
  - Unknown fields remain `NULL` (never invented or filled with placeholders).
  - Original source URLs, canonical URLs, and fetch timestamps are preserved.
  - Critical extracted fields store `field_evidences` backed by immutable `raw_snapshots`.
  - `verification_status` is strictly separated from `lifecycle_status`.
  - Only `verified` AND `is_published = true` opportunities appear on public endpoints (enforced by DB CHECK constraint and repository guards).
  - AI output is treated as untrusted until validated and grounded in source evidence.
- **Permitted sources only:** Official APIs, public RSS/Atom feeds, and explicitly permitted websites (selective Playwright queue in later phase).

## Repository Layout

```text
apps/
  api/          # FastAPI modular monolith, SQLAlchemy 2, Alembic, Celery workers
  web/          # Next.js + TypeScript + Tailwind CSS
docs/           # Architecture decisions and compliance docs
infra/          # Dockerfiles and docker-compose configs
packages/
  contracts/    # Exported OpenAPI specification
```

## Quick Start (Hybrid Host Dev — Windows Low-RAM Friendly)

### 1. Backend (`apps/api`)

```powershell
cd apps/api
uv sync --python 3.12
cp ..\..\.env.example ..\..\.env   # Edit with your Postgres/Supabase URL
uv run alembic upgrade head
uv run python -m opportunityos.db.seed_categories
uv run uvicorn opportunityos.main:app --reload --port 8000
```

Run tests:

```powershell
uv run pytest
uv run ruff check src tests
```

### 2. Frontend (`apps/web`)

```powershell
cd apps/web
npm install
npm run dev
```

Visit `http://localhost:3000` (API docs at `http://localhost:8000/docs`).

## Phase Status

- [x] **Phase 0:** Environment audit & architecture plan
- [x] **Phase 1:** Foundation & vertical slice (schema, migration, API, web UI, Dockerfiles, CI)
- [ ] **Phase 2:** Source registry, connectors (API/RSS/HTML), ingestion & dedup pipeline
- [ ] **Phase 3:** AI gateway & evidence-grounded verification engine
- [ ] **Phase 4:** Admin review queue & audit log UI
- [ ] **Phase 5:** User tracking, saved searches, alerts & multilingual UI
- [ ] **Phase 6:** Selective Playwright queue & production hardening
