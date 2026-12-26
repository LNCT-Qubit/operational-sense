#!/usr/bin/env bash
# Restores a PostgreSQL custom-format backup created by backup.sh using pg_restore.
# Enforces strict confirmation checks so a database is never overwritten accidentally.
# Usage:
#   ./database/scripts/restore.sh <backup_file.dump> --confirm
#   DATABASE_URL="postgresql://..." CONFIRM_RESTORE_DB=<db_name> ALLOW_REMOTE_RESTORE=1 \
#     ./database/scripts/restore.sh <backup_file.dump> --confirm
# Optional env vars:
#   RESTORE_PORTABLE=1         Add --no-owner --no-acl (recommended for managed cloud targets)
#   CONFIRM_RESTORE_DB=<name>  Non-interactive exact database name confirmation
#   ALLOW_REMOTE_RESTORE=1     Required when DATABASE_URL points to a non-local host
set -euo pipefail

export LC_ALL=C

CONTAINER_ENGINE="${CONTAINER_ENGINE:-docker}"
CONTAINER="${CONTAINER:-opsense-db}"
DB_USER="${DB_USER:-postgres}"
DB_NAME="${DB_NAME:-opsense}"

BACKUP_FILE="${1:-}"
CONFIRM_FLAG="${2:-}"

if [[ -z "$BACKUP_FILE" ]]; then
  echo "Usage: $0 <backup_file.dump> --confirm" >&2
  exit 1
fi

if [[ ! -f "$BACKUP_FILE" || ! -s "$BACKUP_FILE" ]]; then
  echo "ERROR: Backup file not found or empty: $BACKUP_FILE" >&2
  exit 1
fi

if [[ "$CONFIRM_FLAG" != "--confirm" ]]; then
  echo "ERROR: Refusing to restore without explicit --confirm flag." >&2
  echo "Usage: $0 <backup_file.dump> --confirm" >&2
  exit 1
fi

# Determine target host & database name safely without printing credentials.
TARGET_DB="$DB_NAME"
IS_REMOTE=0
if [[ -n "${DATABASE_URL:-}" ]]; then
  TARGET_HOST="$(printf '%s' "$DATABASE_URL" | sed -E 's#^[a-zA-Z0-9+]+://([^@/]+@)?(\[[^]]+\]|[^:/?]+).*#\2#' | tr '[:upper:]' '[:lower:]')"
  TARGET_DB="$(printf '%s' "$DATABASE_URL" | sed -E 's#^[a-zA-Z0-9+]+://[^/]+/([^?]+).*#\1#')"
  case "$TARGET_HOST" in
    localhost|127.0.0.1|::1|'[::1]'|opsense-db) IS_REMOTE=0 ;;
    *) IS_REMOTE=1 ;;
  esac
  if [[ "$IS_REMOTE" -eq 1 && "${ALLOW_REMOTE_RESTORE:-0}" != "1" ]]; then
    echo "ERROR: Refusing to restore to non-local host '$TARGET_HOST' without ALLOW_REMOTE_RESTORE=1." >&2
    exit 1
  fi
fi

# Verify checksum sidecar if present.
CHECKSUM_FILE="${BACKUP_FILE}.sha256"
if [[ -f "$CHECKSUM_FILE" ]]; then
  echo ">> Verifying checksum ($CHECKSUM_FILE)"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c "$CHECKSUM_FILE"
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 -c "$CHECKSUM_FILE"
  else
    echo "WARN: Neither sha256sum nor shasum found; skipping checksum verification." >&2
  fi
fi

# Require exact target database name match via CONFIRM_RESTORE_DB or interactive prompt.
if [[ -n "${CONFIRM_RESTORE_DB:-}" ]]; then
  if [[ "$CONFIRM_RESTORE_DB" != "$TARGET_DB" ]]; then
    echo "ERROR: CONFIRM_RESTORE_DB ('$CONFIRM_RESTORE_DB') does not match target database ('$TARGET_DB')." >&2
    exit 1
  fi
elif [[ -t 0 ]]; then
  read -r -p "DESTRUCTIVE ACTION: type target database name '$TARGET_DB' to restore: " typed
  if [[ "$typed" != "$TARGET_DB" ]]; then
    echo "Aborted: confirmation did not match '$TARGET_DB'." >&2
    exit 1
  fi
else
  echo "ERROR: Non-interactive restore requires CONFIRM_RESTORE_DB='$TARGET_DB'." >&2
  exit 1
fi

RESTORE_ARGS=(--clean --if-exists --single-transaction --exit-on-error)
if [[ "${RESTORE_PORTABLE:-0}" == "1" ]]; then
  RESTORE_ARGS+=(--no-owner --no-acl)
fi

if [[ -n "${DATABASE_URL:-}" ]]; then
  echo ">> Restoring $BACKUP_FILE into DATABASE_URL (db=$TARGET_DB) via pg_restore"
  pg_restore "${RESTORE_ARGS[@]}" --dbname="$DATABASE_URL" < "$BACKUP_FILE"
else
  echo ">> Restoring $BACKUP_FILE into ${CONTAINER_ENGINE} container '$CONTAINER' (db=$DB_NAME, user=$DB_USER)"
  "$CONTAINER_ENGINE" exec -i "$CONTAINER" pg_restore "${RESTORE_ARGS[@]}" -U "$DB_USER" -d "$DB_NAME" < "$BACKUP_FILE"
fi

echo ">> Restore completed cleanly for database '$TARGET_DB'."
echo ">> Run verify_sprint3_domain5.sql and verify_us07.sql against a staging copy to confirm integrity."
