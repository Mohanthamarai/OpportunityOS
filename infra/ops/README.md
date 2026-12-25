# OpportunityOS — Backup, Restore & Operational Monitoring Runbook (Phase 8.4)

## 1. Recovery Objectives (Initial Production Targets)
- **RPO (Recovery Point Objective):** ≤ 24 hours with daily `pg_dump` (≤ 5 minutes once managed PostgreSQL PITR/WAL archiving is enabled).
- **RTO (Recovery Time Objective):** ≤ 60 minutes for full database restore + API/worker restart.
- **Snapshot Storage:** Content-addressed raw source snapshots in S3/R2 are immutable and independent of PostgreSQL dumps; enable bucket versioning and lifecycle policies separately.

## 2. Automated Backups
Run daily (via host cron, systemd timer, or managed Postgres automated backups):

```bash
DATABASE_URL="$PROD_DATABASE_URL" infra/ops/backup_postgres.sh /var/backups/opportunityos --prune
```

Guarantees:
- Custom-format compressed `pg_dump` (`--no-owner --no-privileges`).
- Verified immediately with `pg_restore --list`.
- Companion `.sha256` checksum generated with `umask 077`.
- Never logs `DATABASE_URL` or credentials.
- Upload backups off-site to an encrypted, access-restricted bucket (separate prefix/bucket from public assets and raw snapshots).

## 3. Restoration Procedure & Drills
Always verify restoration into an isolated database first — never directly over production during a drill:

```bash
DATABASE_URL="$DRILL_DATABASE_URL" \
  infra/ops/restore_postgres.sh /var/backups/opportunityos/opportunityos_<TS>.dump \
  --confirm-db opportunityos_restore_drill
```

`restore_postgres.sh` enforces:
1. Strict `sha256sum --check` before touching PostgreSQL.
2. Exact match between `SELECT current_database()` and `--confirm-db`.
3. `pg_restore --clean --if-exists --exit-on-error`.
4. Post-restore verification of `alembic_version` and core table counts (`categories`, `opportunities`, `users`, `raw_snapshots`, `organizer_submissions`).

This drill runs automatically in GitHub Actions CI (`backup-drill` job) against PostgreSQL 16 on every push to `main` and every pull request, including a negative test confirming a tampered backup is rejected.

## 4. Health & Readiness Endpoints
- `GET /health` — liveness probe (process up, returns `200`).
- `GET /ready` — readiness probe:
  - Always executes `SELECT 1` against PostgreSQL (returns `503` on failure, without leaking credentials or stack traces).
  - In `production` and `staging`, also executes Redis `PING` (returns `503` if Redis is unavailable, matching our fail-closed rate limiter policy).
  - Returns `{"status": "ready", "database": "ok", "redis": "ok" | "skipped"}`.

## 5. Minimum Production Alerting Checklist
Configure alerts in your chosen hosting/observability platform once selected:
- `/ready` non-200 for ≥ 2 consecutive minutes (API, DB, or Redis outage).
- Backup job failure or backup age > 26 hours.
- Organizer submission `503` responses (Redis limiter unavailable).
- Source circuit-breaker state `open` > 1 hour (visible in `/admin/health` & `/admin/sources`).
- Disk usage > 80% on local backup/volume mounts.
- Elevated `401`/`403` spikes on `/api/auth/*` and `/api/bff/admin/*`.
