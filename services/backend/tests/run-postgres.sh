#!/usr/bin/env bash
# Owns only the new container it creates. Existing databases and volumes are never targeted.
set -euo pipefail
main() {
  cd "$(dirname "$0")/.."
  repo=$(cd ../.. && pwd)
  engine=${CONTAINER_ENGINE:-docker}
  npm run build
  POSTGRES_PASSWORD=$(openssl rand -hex 24)
  export POSTGRES_PASSWORD
  app_password=$(openssl rand -hex 24)
  db_container=$("$engine" run -d --rm --tmpfs /var/lib/postgresql/data -p 127.0.0.1::5432 \
    -e POSTGRES_PASSWORD -e POSTGRES_DB=sprint3_test docker.io/pgvector/pgvector:pg16)
  trap '"$engine" stop "$db_container" >/dev/null' EXIT
  for _ in {1..60}; do
    if "$engine" exec "$db_container" pg_isready -q -h 127.0.0.1 -d sprint3_test; then break; fi
    sleep 1
  done
  env -u DATABASE_URL CONTAINER="$db_container" DB_USER=postgres DB_NAME=sprint3_test bash "$repo/database/scripts/migrate.sh"
  "$engine" exec -i -e APP_TEST_PASSWORD="$app_password" "$db_container" psql -X -v ON_ERROR_STOP=1 -U postgres -d sprint3_test <<'SQL'
\getenv app_password APP_TEST_PASSWORD
ALTER ROLE opsense_app PASSWORD :'app_password';
SQL
  port=$("$engine" port "$db_container" 5432/tcp)
  export SPRINT3_DB="postgresql://opsense_app:$app_password@$port/sprint3_test"
  export SPRINT3_FIXTURE_DB="postgresql://postgres:$POSTGRES_PASSWORD@$port/sprint3_test"
  OPSENSE_TEST_DB_URL="$SPRINT3_DB" OPSENSE_TEST_ADMIN_DB_URL="$SPRINT3_FIXTURE_DB" npm run test:lifecycle:pg
  node --import tsx --test tests/postgres.test.cjs
}

main "$@"
