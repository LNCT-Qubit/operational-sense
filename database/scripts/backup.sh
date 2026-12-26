#!/usr/bin/env bash
# Creates a PostgreSQL custom-format backup (pg_dump --format=custom) plus SHA-256 checksum.
# Supports BOTH remote/cloud PostgreSQL (DATABASE_URL) and local Docker container fallback.
# Usage:
#   ./database/scripts/backup.sh [output_file.dump]
#   DATABASE_URL="postgresql://..." ./database/scripts/backup.sh [output_file.dump]
# Optional env vars:
#   BACKUP_DIR=./database/backups     Default output directory when output_file is omitted
#   BACKUP_PORTABLE=1                 Add --no-owner --no-acl for cross-provider cloud restores
#   OVERWRITE=1                       Allow overwriting an existing backup file
set -euo pipefail

export LC_ALL=C

CONTAINER_ENGINE="${CONTAINER_ENGINE:-docker}"
CONTAINER="${CONTAINER:-opsense-db}"
DB_USER="${DB_USER:-postgres}"
DB_NAME="${DB_NAME:-opsense}"
DB_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$DB_ROOT/backups}"

mkdir -p "$BACKUP_DIR"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${1:-$BACKUP_DIR/${DB_NAME}_${TIMESTAMP}.dump}"

if [[ -e "$OUT_FILE" && "${OVERWRITE:-0}" != "1" ]]; then
  echo "ERROR: Backup file already exists: $OUT_FILE (set OVERWRITE=1 to replace)." >&2
  exit 1
fi

DUMP_ARGS=(--format=custom --compress=6)
if [[ "${BACKUP_PORTABLE:-0}" == "1" ]]; then
  DUMP_ARGS+=(--no-owner --no-acl)
fi

if [[ -n "${DATABASE_URL:-}" ]]; then
  echo ">> Mode: direct DATABASE_URL via pg_dump"
  pg_dump "${DUMP_ARGS[@]}" --dbname="$DATABASE_URL" > "$OUT_FILE"
else
  echo ">> Mode: ${CONTAINER_ENGINE} exec ($CONTAINER, db=$DB_NAME, user=$DB_USER)"
  "$CONTAINER_ENGINE" exec -i "$CONTAINER" pg_dump "${DUMP_ARGS[@]}" -U "$DB_USER" -d "$DB_NAME" > "$OUT_FILE"
fi

if [[ ! -s "$OUT_FILE" ]]; then
  rm -f "$OUT_FILE"
  echo "ERROR: Backup file was empty and has been removed." >&2
  exit 1
fi

CHECKSUM_FILE="${OUT_FILE}.sha256"
if command -v sha256sum >/dev/null 2>&1; then
  sha256sum "$OUT_FILE" > "$CHECKSUM_FILE"
elif command -v shasum >/dev/null 2>&1; then
  shasum -a 256 "$OUT_FILE" > "$CHECKSUM_FILE"
fi

echo ">> Backup created: $OUT_FILE ($(wc -c < "$OUT_FILE" | tr -d ' ') bytes)"
if [[ -f "$CHECKSUM_FILE" ]]; then
  echo ">> Checksum written: $CHECKSUM_FILE"
fi
