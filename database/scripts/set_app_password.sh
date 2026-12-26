#!/usr/bin/env bash
# Safely sets the password for PostgreSQL role `opsense_app` from OPSENSE_APP_PASSWORD.
# Never echoes the password to stdout, logs, or process argument lists.
#
# Usage:
#   OPSENSE_APP_PASSWORD="<secret>" ./database/scripts/set_app_password.sh
#   DATABASE_URL="postgresql://..." OPSENSE_APP_PASSWORD="<secret>" ./database/scripts/set_app_password.sh
set -euo pipefail

export LC_ALL=C

CONTAINER_ENGINE="${CONTAINER_ENGINE:-docker}"
CONTAINER="${CONTAINER:-opsense-db}"
DB_USER="${DB_USER:-postgres}"
DB_NAME="${DB_NAME:-opsense}"
OPSENSE_ENV_NORM="$(printf '%s' "${OPSENSE_ENV:-development}" | tr '[:upper:]' '[:lower:]')"

if [[ -z "${OPSENSE_APP_PASSWORD:-}" ]]; then
  echo "ERROR: OPSENSE_APP_PASSWORD is empty or unset." >&2
  exit 1
fi

if [[ "$OPSENSE_ENV_NORM" == "production" && "$OPSENSE_APP_PASSWORD" == "opsense_app_dev" ]]; then
  echo "ERROR: Refusing to set default dev password for opsense_app when OPSENSE_ENV=production." >&2
  exit 1
fi

SQL_CMD=$(cat <<'SQL'
\getenv app_pw OPSENSE_APP_PASSWORD
ALTER ROLE opsense_app WITH PASSWORD :'app_pw';
SQL
)

if [[ -n "${DATABASE_URL:-}" ]]; then
  echo ">> Mode: direct DATABASE_URL via psql"
  printf '%s\n' "$SQL_CMD" | psql "$DATABASE_URL" -X -v ON_ERROR_STOP=1 >/dev/null
else
  echo ">> Mode: ${CONTAINER_ENGINE} exec ($CONTAINER, db=$DB_NAME, user=$DB_USER)"
  printf '%s\n' "$SQL_CMD" | "$CONTAINER_ENGINE" exec -i -e OPSENSE_APP_PASSWORD "$CONTAINER" psql -X -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME" >/dev/null
fi

echo ">> Password updated for role opsense_app."
