#!/usr/bin/env bash
# Loads baseline taxonomy/asset seeds (database/seeds/) BEFORE KB/dataset seeds (database/seed_data/).
# Supports BOTH remote/cloud PostgreSQL (DATABASE_URL) and local Docker container fallback.
# Run AFTER ./database/scripts/migrate.sh.
# Usage:
#   ./database/scripts/seed.sh                                 # local Docker (opsense-db)
#   DATABASE_URL="postgresql://..." ./database/scripts/seed.sh # direct psql (cloud / staging)
set -euo pipefail

export LC_ALL=C

CONTAINER_ENGINE="${CONTAINER_ENGINE:-docker}"
CONTAINER="${CONTAINER:-opsense-db}"
DB_USER="${DB_USER:-postgres}"
DB_NAME="${DB_NAME:-opsense}"
DB_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

run_psql() {
  if [[ -n "${DATABASE_URL:-}" ]]; then
    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 "$@"
  else
    "$CONTAINER_ENGINE" exec -i "$CONTAINER" psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME" "$@"
  fi
}

if [[ -n "${DATABASE_URL:-}" ]]; then
  echo ">> Mode: direct DATABASE_URL via psql"
else
  echo ">> Mode: ${CONTAINER_ENGINE} exec ($CONTAINER, db=$DB_NAME, user=$DB_USER)"
fi

shopt -s nullglob
seed_dirs=("$DB_ROOT/seeds" "$DB_ROOT/seed_data")
loaded=0

for dir in "${seed_dirs[@]}"; do
  if [[ ! -d "$dir" ]]; then
    continue
  fi
  for f in "$dir"/*.sql; do
    echo ">> Seeding $(basename "$dir")/$(basename "$f")"
    run_psql < "$f"
    loaded=$((loaded + 1))
  done
done

if [[ "$loaded" -eq 0 ]]; then
  echo "No seed SQL files found in database/seeds or database/seed_data."
else
  echo "Seed data loaded ($loaded file(s))."
fi
