# Database & Security Layer (Domain 5 — PostgreSQL 16 + `pgvector`)

PostgreSQL 16 schema, migrations (`001`–`020`), unified rollbacks (`database/rollback/`), taxonomy/asset/KB v2.0 seeds, verification scripts, and backup/restore utilities for Operational Sense.

## Quick Start (Local Docker)

`database/docker-compose.yml` binds PostgreSQL 16 + `pgvector` strictly to loopback (`127.0.0.1:5432:5432`).

```bash
cd database
cp .env.example .env            # set local POSTGRES_USER/PASSWORD/DB
docker compose up -d
cd ..

./database/scripts/migrate.sh   # applies 001..020, checks duplicate prefixes, hides schema_migrations
./database/scripts/seed.sh      # runs database/seeds/ (010, 020) then database/seed_data/ (030)
```

## Cloud / Remote Execution

`migrate.sh`, `seed.sh`, `backup.sh`, and `restore.sh` accept `DATABASE_URL` directly via `psql`/`pg_dump`/`pg_restore`:

```bash
DATABASE_URL="postgresql://<admin>:<password>@<host>:5432/<db>?sslmode=require" \
  ./database/scripts/migrate.sh
DATABASE_URL="postgresql://<admin>:<password>@<host>:5432/<db>?sslmode=require" \
  ./database/scripts/seed.sh
```

`start.js` detects non-local `DATABASE_URL` hosts (anything other than `localhost`, `127.0.0.1`, `::1`, or `opsense-db`) and automatically **skips** Docker startup, auto-migrations, auto-seeding, and `ALTER ROLE opsense_app WITH PASSWORD`.

## Verification Scripts

Both scripts run inside `BEGIN; ... ROLLBACK;` (leave zero fixture data behind):

```bash
docker exec -i opsense-db psql -v ON_ERROR_STOP=1 -U postgres -d opsense \
  < database/scripts/verify_sprint3_domain5.sql
docker exec -i opsense-db psql -v ON_ERROR_STOP=1 -U postgres -d opsense \
  < database/scripts/verify_us07.sql
```

## Linear Migration Chain (`001`–`020`)

| Migration | Content |
|---|---|
| `001_extensions.sql` | `vector`, `pgcrypto` |
| `002_taxonomy_tables.sql` | `equipment_class`, `subsystem`, `failure_mode_vocabulary`, `failure_mode_taxonomy` |
| `003_reference_tables.sql` | `source_reference`, `safety_procedure`, `measurement_reference`, `spare_part_reference` |
| `004_hierarchy_and_assets.sql` | `class_subsystem`, `organization`, `equipment_model`, `asset_node` (+ cycle trigger), `m06_equipment_component_reference` |
| `005_cases.sql` | `operational_case`, `troubleshooting_step`, `case_failure_mapping`, `case_source`, `case_spare_part`, `case_safety_procedure`, `case_verification`, `media_evidence`, `audit_log` |
| `006_historical_case_vector.sql` | `historical_case` (`vector(384)`), `idx_case_fts` GIN |
| `007_row_level_security.sql` | `opsense_app` role (`NOSUPERUSER NOBYPASSRLS`), grants, `ENABLE + FORCE RLS` on 12 baseline tables |
| `008_extraction_drafts.sql` | `extraction_draft` + RLS |
| `009_capture_pipeline.sql` | `recording`, `transcription`, UUID `extraction_draft` links + RLS |
| `010_users.sql` | `app_user`, `signup_org_id()`, seeds `'Demo Org'` |
| `011_login_lookup.sql` | `login_org_id()` (`SECURITY DEFINER`) |
| `012_m04_erd_completion.sql` | `asset_criticality_assessment`, `criticality_factor_score`, `fmea_assessment` (stored `rpn`) + RLS |
| `013_technician_drafts_and_attachments.sql` | `technician_draft`, `draft_attachment` + RLS |
| `014_embedding_metadata.sql` | Embedding provenance columns + `chk_embedding_has_provenance`, `chk_embedding_not_mock` |
| `015_sprint3_guided_and_verification.sql` | Outcome/collision cols, `case_verification` anti-rubber-stamp checks, `guided_session_step` (col-level grants), `sprint4_eval_query`, single HNSW index `idx_hc_embedding_verified_hnsw` (`m=16, ef_construction=64`), `compute_evidence_strength()` |
| `016_case_decision_history.sql` | `UNDER_REVIEW`, lifecycle/tier/approval columns, sync trigger, append-only `case_decision_history` (with 5 anti-rubber-stamp cols) |
| `017_case_decision_evidence.sql` | `media_evidence` hardening (10 MiB, SHA-256, 27-MIME allowlist), 10 MiB CHECKs on `recording`/`draft_attachment`, `case_decision_evidence` |
| `018_hybrid_search_indexes.sql` | `ix_hc_verified_org_model_class_sub`, stored `search_tsv`, verified-only GIN indexes (preserves `idx_hc_embedding_verified_hnsw` & `idx_case_fts`) |
| `019_tier3_strict_and_resubmission.sql` | Strict `chk_operational_case_tier_approvals` (`TIER_1/2 => 1`, `TIER_3 => 2`) + `REJECTED -> DRAFT -> SUBMITTED` resubmission trigger with auto `review_cycle++` / `approval_count = 0` |
| `020_domain5_security_hardening.sql` | Strict append-only `BEFORE UPDATE OR DELETE` triggers on `audit_log`, `case_decision_history`, `case_decision_evidence`, `transcription`; guarded `REVOKE SELECT ON schema_migrations FROM opsense_app`; drops duplicate legacy indexes (`ix_hc_embedding_verified_hnsw`, `ix_guided_session_step_org_case`) |

## Rollbacks & Backups

- All `.down.sql` scripts live in **`database/rollback/`** (`009`, `010`, `011`, `015`–`020`).
- Backup & restore runbook: [`docs/09-operations/backup-and-recovery.md`](../docs/09-operations/backup-and-recovery.md) using `database/scripts/backup.sh` and `database/scripts/restore.sh`.
- **Snapshot:** `database/schema/current_schema_snapshot.sql` is generated via `pg_dump --schema-only` from a clean `001`–`020` database.
- **Note on `007_row_level_security.sql`:** Still retains local dev password `'opsense_app_dev'` for compatibility with existing local onboarding (`start.js`, `.env.example`, missing `set_app_password.sh`). Rotate password immediately in any shared/hosted environment.
