# Database Backup and Recovery Runbook

This runbook covers backup, pre-migration snapshots, restore verification, and rollback procedures for Operational Sense's PostgreSQL 16 (`pgvector`) database.

> **Important:** Do not treat a database as recoverable until a backup has been restored into a **separate disposable database** and checked with `verify_sprint3_domain5.sql` and `verify_us07.sql`. Note that `database/backups/` is for local artifacts only—**never commit `.dump` files or secrets to Git**.

---

## 1. Automated Cloud Backups & PITR (Staging / Production)

When hosting PostgreSQL on a managed provider (Supabase, Neon, RDS, Azure, or Railway):
- **Automated daily snapshots:** Enable encrypted daily logical/volume backups with a minimum retention matching your compliance window (suggested baseline: 7–14 days for staging, 30+ days for production).
- **WAL / Point-in-Time Recovery (PITR):** Enable continuous WAL archiving / PITR before allowing real field data (recommended minimum target: RPO <= 15 min, RTO <= 60 min; adjust with project ownership).
- **Access & isolation:** Keep admin/migrator credentials strictly in CI/secret storage. Never run `start.js` auto-migrations or `ALTER ROLE` against a hosted database (`start.js` blocks this automatically for non-local hosts).
- **Non-DB artifacts:** Back up uploaded audio/evidence object storage, source manifests (`data/manifests/`), and encrypted configuration templates alongside database backups.

---

## 2. Manual Logical Backups (`backup.sh`)

[`database/scripts/backup.sh`](../../database/scripts/backup.sh) wraps `pg_dump --format=custom --compress=6` and writes a `.sha256` sidecar checksum.

```bash
# Local Docker (opsense-db)
./database/scripts/backup.sh

# Explicit output path
./database/scripts/backup.sh ./database/backups/pre_migration.dump

# Cloud / remote database via DATABASE_URL (admin/read-capable credential)
DATABASE_URL="postgresql://<admin>:<password>@<host>:5432/<db>?sslmode=require" \
  BACKUP_PORTABLE=1 \
  ./database/scripts/backup.sh ./database/backups/staging_snapshot.dump
```

Options:
- `BACKUP_DIR` — default `./database/backups`
- `BACKUP_PORTABLE=1` — adds `--no-owner --no-acl` for cross-provider cloud restores
- `OVERWRITE=1` — allows replacing an existing dump path

---

## 3. Pre-Migration Snapshot Procedure

Before applying **any** migration on staging or production:
1. Take a fresh custom-format backup with `backup.sh`.
2. Verify the dump table of contents is readable (`pg_restore --list <file>.dump | head`).
3. Confirm no duplicate numeric prefixes exist and preview migrations (`./database/scripts/migrate.sh` enforces prefix uniqueness automatically).
4. Record the latest applied filename in `schema_migrations` before running `migrate.sh`.
5. Keep the pre-migration snapshot until post-migration verification passes.

---

## 4. Restoring From Backup (`restore.sh`)

[`database/scripts/restore.sh`](../../database/scripts/restore.sh) verifies `.sha256` (when present), refuses to run without `--confirm`, enforces exact database name confirmation (`CONFIRM_RESTORE_DB` or interactive prompt), blocks non-local hosts unless `ALLOW_REMOTE_RESTORE=1`, and runs `pg_restore --clean --if-exists --single-transaction --exit-on-error`.

```bash
# Local Docker (interactive prompt confirms target DB name)
./database/scripts/restore.sh ./database/backups/opsense_20261223T120000Z.dump --confirm

# Non-interactive restore into a disposable local DB
CONFIRM_RESTORE_DB=opsense_restore_test DB_NAME=opsense_restore_test \
  ./database/scripts/restore.sh ./database/backups/pre_migration.dump --confirm

# Remote / cloud staging restore (explicit double opt-in)
DATABASE_URL="postgresql://<admin>:<password>@<host>:5432/<db>?sslmode=require" \
  ALLOW_REMOTE_RESTORE=1 CONFIRM_RESTORE_DB=<db> RESTORE_PORTABLE=1 \
  ./database/scripts/restore.sh ./database/backups/staging_snapshot.dump --confirm
```

> **Note on append-only tables:** Migration `020_domain5_security_hardening.sql` installs `BEFORE UPDATE OR DELETE` triggers on `audit_log`, `case_decision_history`, `case_decision_evidence`, and `transcription`. Restore into a clean/empty target database whenever possible (`pg_restore --clean` drops tables and triggers before re-creating data).

---

## 5. Schema Rollback & Verification

All `.down.sql` rollback scripts live exclusively in **`database/rollback/`** (never inside `database/migrations/`):
- Available rollbacks: `009`, `010`, `011`, `015`, `016`, `017`, `018`, `019`, `020`.
- Roll back **strictly in reverse order** (e.g., `020 -> 019 -> 018 -> 017 -> 016 -> 015`), taking a `backup.sh` snapshot before running any destructive `.down.sql` (`016` and `017` drop decision history/evidence tables).
- After rolling back or restoring, remove the rolled-back entries from `schema_migrations` if you intend to re-apply them via `migrate.sh`, then re-run:

```bash
./database/scripts/migrate.sh
docker exec -i opsense-db psql -v ON_ERROR_STOP=1 -U postgres -d opsense \
  < database/scripts/verify_sprint3_domain5.sql
docker exec -i opsense-db psql -v ON_ERROR_STOP=1 -U postgres -d opsense \
  < database/scripts/verify_us07.sql
```

Both verification scripts wrap every check inside `BEGIN; ... ROLLBACK;` so they leave zero fixture rows behind.
