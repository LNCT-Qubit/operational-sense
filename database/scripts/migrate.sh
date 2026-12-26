#!/usr/bin/env bash
# Applies all unapplied migrations in sorted order (001..020) and tracks them in schema_migrations.
# Supports BOTH remote/cloud PostgreSQL (DATABASE_URL) and local Docker container fallback.
# Usage:
#   ./database/scripts/migrate.sh                                # local Docker (opsense-db)
#   DATABASE_URL="postgresql://..." ./database/scripts/migrate.sh # direct psql (cloud / staging)
set -euo pipefail

export LC_ALL=C

CONTAINER_ENGINE="${CONTAINER_ENGINE:-docker}"
CONTAINER="${CONTAINER:-opsense-db}"
DB_USER="${DB_USER:-postgres}"
DB_NAME="${DB_NAME:-opsense}"
DIR="$(cd "$(dirname "$0")/.." && pwd)/migrations"

run_psql() {
  if [[ -n "${DATABASE_URL:-}" ]]; then
    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 "$@"
  else
    "$CONTAINER_ENGINE" exec -i "$CONTAINER" psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME" "$@"
  fi
}

shopt -s nullglob
migration_files=("$DIR"/*.sql)
if [[ ${#migration_files[@]} -eq 0 ]]; then
  echo "No migration files found in $DIR."
  exit 0
fi

# Guard against duplicate numeric prefixes (e.g., two 015_*.sql files) before touching the database.
declare -A seen_prefixes=()
duplicate_errors=0
for f in "${migration_files[@]}"; do
  base="$(basename "$f")"
  if [[ "$base" =~ ^([0-9]+)_ ]]; then
    prefix="${BASH_REMATCH[1]}"
    if [[ -n "${seen_prefixes[$prefix]:-}" ]]; then
      echo "ERROR: Duplicate migration numeric prefix '$prefix': '${seen_prefixes[$prefix]}' and '$base'" >&2
      duplicate_errors=1
    else
      seen_prefixes["$prefix"]="$base"
    fi
  fi
done
if [[ "$duplicate_errors" -ne 0 ]]; then
  echo "Aborting migrations due to duplicate numeric prefix(es) in $DIR." >&2
  exit 1
fi

if [[ -n "${DATABASE_URL:-}" ]]; then
  echo ">> Mode: direct DATABASE_URL via psql"
else
  echo ">> Mode: ${CONTAINER_ENGINE} exec ($CONTAINER, db=$DB_NAME, user=$DB_USER)"
fi

# Ensure schema_migrations exists and stays hidden from opsense_app (even before 007/020 run).
run_psql >/dev/null <<'SQL'
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename   TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'opsense_app') THEN
        EXECUTE 'REVOKE SELECT ON TABLE public.schema_migrations FROM opsense_app';
    END IF;
END $$;
SQL

for f in "${migration_files[@]}"; do
  base="$(basename "$f")"
  escaped_base="${base//\'/\'\'}"

  already_applied="$(
    run_psql -tAc "SELECT 1 FROM schema_migrations WHERE filename = '${escaped_base}'" < /dev/null
  )"

  if [[ "$already_applied" == "1" ]]; then
    echo ">> Skipping $base (already applied)"
    continue
  fi

  echo ">> Applying $base"
  if grep -qiE '^[[:space:]]*BEGIN[[:space:]]*;' "$f" && grep -qiE '^[[:space:]]*COMMIT[[:space:]]*;' "$f"; then
    run_psql < "$f"
  else
    run_psql --single-transaction < "$f"
  fi
  run_psql -c "INSERT INTO schema_migrations (filename) VALUES ('${escaped_base}') ON CONFLICT (filename) DO NOTHING;" < /dev/null >/dev/null
  echo ">> Recorded $base in schema_migrations"
done

# Re-apply least-privilege revoke after migrations (in case 007 ran GRANT SELECT ON ALL TABLES).
run_psql >/dev/null <<'SQL'
DO $$
BEGIN
    IF to_regclass('public.schema_migrations') IS NOT NULL
       AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'opsense_app') THEN
        EXECUTE 'REVOKE SELECT ON TABLE public.schema_migrations FROM opsense_app';
    END IF;
END $$;
SQL

echo "All migrations up to date."
