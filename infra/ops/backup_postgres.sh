#!/usr/bin/env bash
# OpportunityOS — PostgreSQL 16 Backup Script
# Creates a custom-format pg_dump archive, writes a SHA-256 checksum sidecar,
# and verifies the archive TOC via pg_restore --list.
#
# Usage:
#   DATABASE_URL="postgresql://..." infra/ops/backup_postgres.sh [output_dir] [--prune]
#
# Notes:
# - Never prints DATABASE_URL or credentials.
# - Accepts SQLAlchemy-style URLs (postgresql+asyncpg://...) by normalizing to libpq format.
# - Optional retention pruning (--prune) deletes backups older than BACKUP_RETENTION_DAYS (default: 14).

set -euo pipefail

OUTPUT_DIR="${1:-./.data/backups}"
PRUNE_FLAG="${2:-}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "ERROR: DATABASE_URL must be set." >&2
  exit 1
fi

# Normalize SQLAlchemy asyncpg URL prefix for libpq tools (pg_dump / pg_restore).
PG_URL="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql://}"
PG_URL="${PG_URL/postgres+asyncpg:\/\//postgresql://}"

mkdir -p "${OUTPUT_DIR}"
umask 077

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="${OUTPUT_DIR%/}/opportunityos_${TIMESTAMP}.dump"
CHECKSUM_FILE="${BACKUP_FILE}.sha256"

echo "Starting PostgreSQL backup to ${BACKUP_FILE}..."
pg_dump \
  --dbname="${PG_URL}" \
  --format=custom \
  --no-owner \
  --no-privileges \
  --file="${BACKUP_FILE}"

# Verify archive readability before claiming success.
pg_restore --list "${BACKUP_FILE}" > /dev/null

sha256sum "${BACKUP_FILE}" > "${CHECKSUM_FILE}"
echo "Backup verified and checksum written to ${CHECKSUM_FILE}."

if [[ "${PRUNE_FLAG}" == "--prune" ]]; then
  if [[ ! "${RETENTION_DAYS}" =~ ^[0-9]+$ ]]; then
    echo "ERROR: BACKUP_RETENTION_DAYS must be a non-negative integer." >&2
    exit 1
  fi
  find "${OUTPUT_DIR}" -maxdepth 1 -type f \( -name "opportunityos_*.dump" -o -name "opportunityos_*.dump.sha256" \) -mtime +"${RETENTION_DAYS}" -delete
  echo "Pruned local backups older than ${RETENTION_DAYS} days."
fi
