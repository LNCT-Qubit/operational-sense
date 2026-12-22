# Sprint 4 — WS-01 Baseline Reproduction & Cross-Domain Fault Register (AI & Retrieval)

**Author:** Udit Raghuwanshi (Domain 3 — AI & Intelligent Retrieval)  
**Date:** 2026-12-22  
**Branch:** `Sprint-4-Ai-Retrival` (`5e0763d`)  
**Scope:** Baseline reproduction for `services/AI_Retrieval`, embedding pipeline (`WS-08`), and integration touchpoints with Database (`Domain 5`), Backend (`Domain 2`), and QA/CI (`Domain 6`).

---

## 1. Environment & Runtime Baseline (Observed)

| Check | Command | Observed Result | Responsible Work Sector |
|---|---|---|---|
| Python runtime | `python --version` | `Python 3.13.5` (`D:\anaconda3\python.exe`) | Environment / Local Setup |
| Installed AI/DB Python packages | `python -m pip list` | Installed: `psycopg 3.3.5`, `psycopg-binary 3.3.5`, `psycopg2-binary 2.9.13`, `pytest 8.3.4`, `python-dotenv 1.1.0`. **Missing:** `sentence-transformers`, `torch`, `pgvector`. | **AI / Retrieval (D3)** & Environment |
| PostgreSQL / Docker | `Test-NetConnection 127.0.0.1 -Port 5432`; `docker ps -a` | TCP port `5432` closed (`False`); Docker Desktop engine pipe `//./pipe/docker_engine` not running. | **Database (D5)** / Environment |
| `.env` files | `Get-ChildItem -Filter "*.env*"` | Only `.env.example` files exist; `services/AI_Retrieval/.env` is absent. | Environment / Local Setup |
| Embedding dry-run (`8.1`) | `python -m retrieval.embed_cases --dry-run` | Exited with code `2`: `ERROR: Missing environment variables: POSTGRES_DB, OPSENSE_APP_PASSWORD, OPSENSE_ORG_ID.` | **Database (D5)** / Environment (blocked until DB + `.env` configured) |
| Eval dataset validation | `python -m retrieval.evaluate --validate-only` | Exited `0`: `Dataset OK: 17 queries (sha256 ca331cf1b855...)` | **AI / Retrieval (D3)** (PASS) |
| Offline pipeline (mock) | `python -m integration.run_offline_pipeline` | Exited `0`: 50 cases prepared, 0 rejected, `trusted_only.embedded = 0`, `demo_run_1.embedded = 50` (256-d TEST-ONLY mock vectors). | **AI / Retrieval (D3)** (PASS, mock only) |
| Mapping validation | `python -m tools.validate_mappings --check` | Exited `0`: `mapping report up to date` | **AI / Retrieval (D3)** (PASS) |

---

## 2. Test Suite Baseline (`services/AI_Retrieval/tests/`)

1. **`python -m pytest -q` (full collection):**
   - **Failed to collect** because `services/AI_Retrieval/tests/test_sprint3_retrieval_integration.py` imports `BACKGROUND_NOTICE`, `RELAXED_NOTICE`, and `search_with_relaxed_lane` from `retrieval.search`, which do not exist in `services/AI_Retrieval/retrieval/search.py`.
2. **`python -m pytest -q --ignore=tests/test_sprint3_retrieval_integration.py`:**
   - **284 passed, 43 failed, 3 skipped** (the 3 skipped are `OPSENSE_LIVE_PG=1` live-PostgreSQL tests).
   - Note on `tests/test_retrieval_server.py`: Fails with `WinError 10013` when loopback sockets are blocked by a restricted sandbox, and **passes 4/4** when loopback binding is permitted.

---

## 3. Fault & Mishap Register (Categorised by Responsible Work Sector)

### 3.1 AI & Retrieval (Domain 3) + Git Integration

| ID | Fault / Mishap Observed | Evidence | Responsible Work Sector | Impact on WS-08 |
|---|---|---|---|---|
| **F-AI-01** | Commit `5e0763d` (*"Save local snapshot before syncing main (#82)"*) reverted `services/AI_Retrieval/retrieval/search.py`, `ingest.py`, `repository.py`, `ranking.py`, `relaxed_lane.py`, `embed_cases.py`, and `tests/fakes.py` back to pre-`1bfdede` state while leaving `tests/test_sprint3_retrieval_integration.py` behind. | `git diff 1bfdede 5e0763d` shows 429 lines removed from `search.py`, `withdraw_ineligible` default reverted from `True` to `False` in `ingest.py`, defense-in-depth `deleted_at`/eligibility loop checks removed in `run_ingestion()`, and `test_sprint3_retrieval_integration.py` failing collection with `ImportError: cannot import name 'BACKGROUND_NOTICE'`. | **AI / Retrieval (D3)** & **Release / PR Merge (D6)** | Reintroduced regression in `run_ingestion()` defaults/guards; breaks default `pytest` collection. |
| **F-AI-02** | `PostgresRepository.withdraw_ineligible()` uses `AND NOT {cond}`, which does **not** withdraw vectors for cases that remain `VERIFIED` + `eligible` in columns yet have `deleted_at IS NOT NULL`, and does not clear `embedded_at`. | `services/AI_Retrieval/retrieval/repository.py` lines 110–122 (`WHERE c.case_id = h.case_id AND h.embedding IS NOT NULL AND NOT {cond}`). | **AI / Retrieval (D3)** | Directly affects **WS-08 (8.5 / 8.8)**: soft-deleted verified cases would keep stale vectors in `historical_case`. |
| **F-AI-03** | `run_ingestion()` in `services/AI_Retrieval/retrieval/ingest.py` does not re-check `deleted_at` or `eligibility.evidence_level(...)` defensively before embedding if a custom/buggy repository returns an ineligible row, and defaults `withdraw_ineligible=False`. | `services/AI_Retrieval/retrieval/ingest.py` lines 50–72. | **AI / Retrieval (D3)** | Directly affects **WS-08 (8.8)**. |
| **F-AI-04** | `sentence-transformers` and `torch` are not installed yet in the local Python environment, so real `intfloat/multilingual-e5-small` inference has not been executed yet. | `python -m pip list` output; `docs/sprint-3/DOMAIN3_IMPLEMENTATION_BASELINE.md`. | **AI / Retrieval (D3)** | Blocks **8.4** real embedding ingestion until installed. |

### 3.2 Database (Domain 5)

| ID | Fault / Mishap Observed | Evidence | Responsible Work Sector | Impact on WS-08 |
|---|---|---|---|---|
| **F-DB-01** | **Duplicate migration sequence numbers (`015`–`018`)** in `database/migrations/`: two files each for `015`, `016`, `017`, and `018` (`015_case_decision_history.sql` & `015_sprint3_guided_and_verification.sql`, `016_case_decision_evidence.sql` & `016_case_decision_history.sql`, `017_case_decision_evidence.sql` & `017_hybrid_search_indexes.sql`, `018_hybrid_search_indexes.sql` & `018_tier3_strict_and_resubmission.sql`). | `database/migrations/` directory listing; `database/scripts/migrate.sh` executes files in lexical sort order. | **Database (D5)** | High risk of migration collision / duplicate DDL or partial schema state when setting up a fresh WS-03 database. |
| **F-DB-02** | **Legacy M09 SQL/script path drift**: After `database/` was moved to repo root, legacy files expected by `services/AI_Retrieval` tests (`database/scripts/local_pg.sh`, `database/scripts/load_all_m09.sh`, `database/scripts/set_app_password.sh`, `database/scripts/verify_rls.sql`, `database/scripts/verify_m08_retrieval.sql`, `database/seed_data/005_seed_demo_organization.sql`, `database/seed_data/020_seed_asset_hierarchy.sql`, `database/sql/m09/m09_010_resolve_subsystem_fk.sql`, `database/sql/m09/m09_020_retrieval_guards.sql`, `database/sql/m09/m09_040_apply_curation.sql`, `database/Operational_Sense_Step4_*.sql`) are missing from root `database/` or located under `database/scripts/` / `database/seeds/`. | 28 failures across `test_regressions.py`, `test_security_config.py`, `test_seed_sql_contract.py`, `test_sql_logic.py`, `test_synthetic_dataset.py` (`FileNotFoundError`), plus 12 failures in `test_local_pg_failure_handling.py` (missing `local_pg.sh` + Windows `bash` WSL/permission issue). | **Database (D5)** + **QA / CI (D6)** | Prevents M09/RLS static contract tests from passing until D5 confirms the canonical fresh-DB migration/seed layout (`WS-03`). |
| **F-DB-03** | **Fresh PostgreSQL + pgvector instance is not running locally**, blocking live `WS-08` task **8.1** (DB inspection) and **8.4** (real embedding ingestion). | `Test-NetConnection 127.0.0.1 -Port 5432` failed; Docker daemon not running. | **Database (D5)** / Environment | Blocks live DB checks (`8.1`, `8.4`, live `8.5`). |
| **F-DB-04** | **`operational_case` -> `historical_case` revocation sync**: Backend/DB does not yet have a confirmed DB trigger or verified live sync tested end-to-end across `case.repository.ts` and `historical_case`. | `docs/sprint-3/DOMAIN3_HANDOVER.md`; `database/migrations/` has `014_embedding_metadata.sql` (previously `008_embedding_metadata.sql`). | **Database (D5)** & **Backend (D2)** | Requires coordination for **8.8** end-to-end revocation verification. |

### 3.3 Backend & API (Domain 2)

| ID | Fault / Mishap Observed | Evidence | Responsible Work Sector | Impact on WS-08 |
|---|---|---|---|---|
| **F-BE-01** | **Two parallel retrieval client modules exist in Backend** (`services/backend/src/modules/search/retrieval.client.ts` vs `services/backend/src/modules/retrieval/retrieval.client.ts`) calling incompatible Python endpoints: `modules/search` calls `/internal/retrieval/search`, `/embed-case`, `/next-check` (which `services/AI_Retrieval/retrieval/server.py` implements), whereas `modules/retrieval/retrieval.client.ts` calls `/internal/retrieval/embed` and `/internal/retrieval/rank` (which only exist as plain Python functions in `services/ai-engine/app/retrieval_api.py`, with no HTTP server). Also `modules/retrieval/retrieval.service.ts` hardcodes `h.embedding_dimension=384` and `h.embedding_text_version=$6`. | `services/backend/src/app.ts` mounts `modules/search`; `services/backend/src/modules/retrieval/retrieval.client.ts` lines 38, 49; `services/AI_Retrieval/retrieval/server.py` lines 222–226. | **Backend / API (D2)** | Backend (`WS-04`) must confirm one canonical retrieval client/contract so `WS-08` metadata (`embedding_model`, `embedding_dimension`, `embedding_text_version`) matches cleanly. |

### 3.4 QA, Integration & Release (Domain 6)

| ID | Fault / Mishap Observed | Evidence | Responsible Work Sector | Impact on WS-08 |
|---|---|---|---|---|
| **F-QA-01** | **CI workflow is still a scaffold only**; no automated pytest/tsc/migration checks run on PRs, allowing regressions like `5e0763d` to merge undetected. | `.github/workflows/ci.yml` lines 1–10 (`Workflow scaffold only`). | **QA / CI (D6)** | Requires `WS-02` CI repair to run `WS-08` tests automatically. |
| **F-QA-02** | **Windows bash test portability**: `test_local_pg_failure_handling.py`, `test_security_config.py::test_scripts_syntax`, and `test_sql_logic.py::test_shell_scripts_pass_bash_n` invoke `bash` via `subprocess`, which on Windows resolves to the Windows/WSL `bash` shim (`WinError 1920` / missing script). | `services/AI_Retrieval/tests/test_local_pg_failure_handling.py`, `test_security_config.py`, `test_sql_logic.py`. | **QA / CI (D6)** | Local Windows test runs need `pytest` scope separation or Git Bash handling. |
