#!/usr/bin/env bash
# WS-14 Demo Reset Script (LOCAL-ONLY):
#   Drops and recreates the local `opsense` database, runs migrate.sh (001..021)
#   and seed.sh (010/020/030), optionally updates opsense_app password if
#   OPSENSE_APP_PASSWORD is set, and asserts exact seeded row counts.
#
# Refuses ANY non-local host (exact same host-guard pattern as restore.sh) and
# requires explicit --confirm flag.
#
# Usage:
#   ./database/scripts/reset_demo.sh --confirm
#   CONTAINER=opsense-db ./database/scripts/reset_demo.sh --confirm
#   DATABASE_URL="postgresql://postgres:...@127.0.0.1:5432/opsense" ./database/scripts/reset_demo.sh --confirm
set -euo pipefail

export LC_ALL=C

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONTAINER_ENGINE="${CONTAINER_ENGINE:-docker}"
CONTAINER="${CONTAINER:-opsense-db}"
DB_USER="${DB_USER:-postgres}"
DB_NAME="${DB_NAME:-opsense}"
CONFIRM_FLAG="${1:-}"

if [[ "$CONFIRM_FLAG" != "--confirm" ]]; then
  echo "ERROR: Refusing to reset database without explicit --confirm flag." >&2
  echo "Usage: $0 --confirm" >&2
  exit 1
fi

# Enforce strict local-only host guard (matches database/scripts/restore.sh).
TARGET_DB="$DB_NAME"
ADMIN_URL=""
if [[ -n "${DATABASE_URL:-}" ]]; then
  TARGET_HOST="$(printf '%s' "$DATABASE_URL" | sed -E 's#^[a-zA-Z0-9+]+://([^@/]+@)?(\[[^]]+\]|[^:/?]+).*#\2#' | tr '[:upper:]' '[:lower:]')"
  TARGET_DB="$(printf '%s' "$DATABASE_URL" | sed -E 's#^[a-zA-Z0-9+]+://[^/]+/([^?]+).*#\1#')"
  case "$TARGET_HOST" in
    localhost|127.0.0.1|::1|'[::1]'|opsense-db) ;;
    *)
      echo "ERROR: Refusing to reset non-local host '$TARGET_HOST'. reset_demo.sh is strictly local-only." >&2
      exit 1
      ;;
  esac
  ADMIN_URL="$(printf '%s' "$DATABASE_URL" | sed -E 's#^([a-zA-Z0-9+]+://[^/]+)/[^?]+(.*)$#\1/postgres\2#')"
fi

if [[ ! "$TARGET_DB" =~ ^[a-zA-Z0-9_]+$ ]]; then
  echo "ERROR: Unsafe database name '$TARGET_DB' (must match ^[a-zA-Z0-9_]+$)." >&2
  exit 1
fi

case "$TARGET_DB" in
  postgres|template0|template1)
    echo "ERROR: Refusing to drop protected system database '$TARGET_DB'." >&2
    exit 1
    ;;
esac

run_admin_psql() {
  if [[ -n "$ADMIN_URL" ]]; then
    psql "$ADMIN_URL" -v ON_ERROR_STOP=1 "$@"
  else
    "$CONTAINER_ENGINE" exec -i "$CONTAINER" psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d postgres "$@"
  fi
}

run_target_psql() {
  if [[ -n "${DATABASE_URL:-}" ]]; then
    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 "$@"
  else
    "$CONTAINER_ENGINE" exec -i "$CONTAINER" psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$TARGET_DB" "$@"
  fi
}

echo ">> Resetting local demo database '$TARGET_DB'..."
run_admin_psql >/dev/null <<SQL
SELECT pg_terminate_backend(pid)
  FROM pg_stat_activity
 WHERE datname = '${TARGET_DB}'
   AND pid <> pg_backend_pid();
SQL
run_admin_psql -c "DROP DATABASE IF EXISTS \"${TARGET_DB}\";" >/dev/null
run_admin_psql -c "CREATE DATABASE \"${TARGET_DB}\";" >/dev/null
echo ">> Recreated database '$TARGET_DB'."

# Apply all migrations (001..021) and all seeds (010/020/030)
bash "$SCRIPT_DIR/migrate.sh"
bash "$SCRIPT_DIR/seed.sh"

# Re-sync opsense_app password if caller supplied OPSENSE_APP_PASSWORD
if [[ -n "${OPSENSE_APP_PASSWORD:-}" ]]; then
  bash "$SCRIPT_DIR/set_app_password.sh"
fi

# Verify exact seeded row counts
COUNTS="$(run_target_psql -tAc "
SELECT (SELECT count(*) FROM operational_case) || ',' ||
       (SELECT count(*) FROM historical_case) || ',' ||
       (SELECT count(*) FROM troubleshooting_step) || ',' ||
       (SELECT count(*) FROM sprint4_eval_query);
")"
IFS=',' read -r N_CASES N_HIST N_STEPS N_EVAL <<< "$COUNTS"

echo ">> Seed verification: operational_case=${N_CASES}, historical_case=${N_HIST}, troubleshooting_step=${N_STEPS}, sprint4_eval_query=${N_EVAL}"

if [[ "$N_CASES" != "80" || "$N_HIST" != "80" || "$N_STEPS" != "560" || "$N_EVAL" != "40" ]]; then
  echo "ERROR: Unexpected demo row counts after reset (expected 80,80,560,40; got ${COUNTS})." >&2
  exit 1
fi

echo ">> Demo reset complete and verified (${TARGET_DB}: 80 cases, 40 eval queries)."
