#!/usr/bin/env bash
# OpportunityOS — PostgreSQL 16 Restore & Verification Script
# Verifies SHA-256 integrity, enforces explicit target database confirmation,
# restores via pg_restore, and checks alembic_version + core table counts.
#
# Usage:
#   DATABASE_URL="postgresql://..." infra/ops/restore_postgres.sh <backup.dump> --confirm-db <db_name>
#
# Notes:
# - Never prints DATABASE_URL or credentials.
# - Aborts BEFORE touching the target database if the SHA-256 checksum fails.

set -euo pipefail

if [[ $# -lt 3 ]]; then
  echo "Usage: $0 <backup.dump> --confirm-db <db_name>" >&2
  exit 1
fi

BACKUP_FILE="$1"
FLAG="$2"
CONFIRM_DB="$3"

if [[ "${FLAG}" != "--confirm-db" || -z "${CONFIRM_DB}" ]]; then
  echo "ERROR: Explicit --confirm-db <db_name> is required to prevent accidental overwrites." >&2
  exit 1
fi

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "ERROR: DATABASE_URL must be set." >&2
  exit 1
fi

if [[ ! -f "${BACKUP_FILE}" ]]; then
  echo "ERROR: Backup file not found: ${BACKUP_FILE}" >&2
  exit 1
fi

CHECKSUM_FILE="${BACKUP_FILE}.sha256"
if [[ ! -f "${CHECKSUM_FILE}" ]]; then
  echo "ERROR: Missing checksum sidecar: ${CHECKSUM_FILE}" >&2
  exit 1
fi

echo "Verifying SHA-256 checksum for ${BACKUP_FILE}..."
sha256sum --check "${CHECKSUM_FILE}"

# Normalize SQLAlchemy asyncpg URL prefix for libpq tools.
PG_URL="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql://}"
PG_URL="${PG_URL/postgres+asyncpg:\/\//postgresql://}"

# Confirm actual connected database name matches --confirm-db before restoring.
ACTUAL_DB="$(psql "${PG_URL}" -t -A -c "SELECT current_database();")"
if [[ "${ACTUAL_DB}" != "${CONFIRM_DB}" ]]; then
  echo "ERROR: Connected database '${ACTUAL_DB}' does not match --confirm-db '${CONFIRM_DB}'. Aborting." >&2
  exit 1
fi

echo "Restoring ${BACKUP_FILE} into '${ACTUAL_DB}'..."
pg_restore \
  --dbname="${PG_URL}" \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  --exit-on-error \
  "${BACKUP_FILE}"

echo "Verifying post-restore schema and row counts..."
ALEMBIC_REV="$(psql "${PG_URL}" -t -A -c "SELECT version_num FROM alembic_version;")"
echo "alembic_version=${ALEMBIC_REV}"

for tbl in categories opportunities users raw_snapshots organizer_submissions; do
  COUNT="$(psql "${PG_URL}" -t -A -c "SELECT count(*) FROM ${tbl};")"
  echo "table=${tbl} rows=${COUNT}"
done

echo "Restore verification completed successfully."
