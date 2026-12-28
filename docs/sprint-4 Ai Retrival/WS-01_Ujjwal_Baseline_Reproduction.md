# WS-01 — Ujjwal Pandey Baseline Reproduction Report

| Metadata Field | Value |
|---|---|
| **Document ID** | `WS-01_Ujjwal_Baseline_Reproduction` |
| **Workstream & Task** | **WS-01 — Baseline Reproduction & Defect Classification** *(Own Share — Domain 3 / Evaluation Owner)* |
| **Owner** | Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval) |
| **Priority & Gate** | Master Plan `P0` (`WS-01`) / Task Allocation `Gate G0` (`D1`) · Assigned unit: `Own share of baseline reproduction (WS-01)` (`Size S`, `D1`, Dependencies: `None`) |
| **Baseline Status** | **REPRODUCED (OFFLINE STATIC + PYTHON UNIT SUITES)** — Live DB & real-model checks **BLOCKED** by missing PostgreSQL DB, missing `.env`, and missing `psycopg`/`sentence-transformers`/`pgvector` packages |

> **Strict Scope Statement:** Only Ujjwal's `WS-01` baseline reproduction checks were executed. Zero production, retrieval, ranking, FTS, metric, scoring, query bank, label, or database seed files were modified, and zero pre-existing failures were fixed.

---

## 1. Source Authority (`[SRC]`)
- **Sprint 4: AI Team (Domain 3) Task Breakdown (`p. 2`):** Lists `"Own share of baseline reproduction (WS-01) | S | D1 |"` under Ujjwal's units with no upstream dependency.
- **Operational Sense – Sprint 4 Task Allocation (`§7 p. 11`, `§8 p. 12`):** `WS-01` (*Baseline reproduction and defect classification*, Primary `D6`, Supporting **`All`**); `D1`: *"All domains reproduce baseline issues; confirm environment, repository version and capacity -> G0 – Baseline established"*.
- **Master Implementation Plan v3.1 (`§5 pp. 4–5`, `§11 p. 11`, `§12 p. 12`):** Lane D `D1` (*"Run Python suites; record the known-failure baseline; confirm model and revision; count corpus and vectors"*), tool versions, and defect verification for `DR-15`, `DR-18`, `DR-19`, and `DR-21`.

---

## 2. Repository / Workspace Identity (`DR-21`)
- **Workspace Root:** `<workspace-root>` (pre-Sprint-4 unpacked snapshot analyzed prior to Git integration)
- **Git Metadata Present:** `False` (`Test-Path .git` = `False`; `git status` fails with `not a git repository`).
- **Pre-Sprint-4 Archive Fingerprint (`OD-16` / `DR-21` Baseline Reference):**
  - Over the `597` workspace files excluding `node_modules`, `__pycache__`, `.pytest_cache`, `docs/sprint-4/`, `sprint4_scoring.py`, and `test_sprint4_scoring.py`, deterministic sorted path+content SHA-256 = **`e7e9c8a71a161b143788e99d9a468f872eacfb5df29bca4c6e2cc3f7cf74841f`**.
- **Tree-State Observation (`DR-21` / `DR-02`):** `services/backend/src/modules/search/search.service.ts` is present, whereas `services/AI_Retrieval/retrieval/search.py` lacks `BACKGROUND_NOTICE` and `search_with_relaxed_lane` imported by `tests/test_sprint3_retrieval_integration.py`, confirming tree drift relative to Sprint 3 integration tests.

---

## 3. Environment & Tool Versions
- **Python Interpreter Used:** `3.14.7 (tags/v3.14.7:823f032, Aug 5 2026, 10:51:32) [MSC v.1944 64 bit (AMD64)]` via `<python-3.14-executable>`. *(Note: default `python.exe` on `WindowsApps` PATH failed with OS access error and could not be executed.)*
- **System Tools:** `git version 2.51.0.windows.1`, Node.js `v22.19.0`, `psql` **NOT installed / not on PATH**, `.env` / `services/AI_Retrieval/.env` **absent** (`False`).
- **Installed Relevant Python Packages (`pip show`):** `pytest 8.3.4`, `numpy 2.5.4`, `psycopg2-binary 2.9.13`, `python-dotenv 1.2.3`, `fastapi 0.141.1`, `uvicorn 0.54.0`, `pydantic 2.13.5`.
- **Confirmed Missing Python Packages (`requirements.txt` / `requirements-dev.txt`):** `psycopg` (`psycopg[binary]`), `pgvector`, `sentence-transformers`, `torch`, `transformers`, `jsonschema`.

---

## 4. Executed Commands & Test Suite Results (`DR-15`)

All checks below ran cleanly against the unmodified pre-existing codebase (`--ignore=tests/test_sprint4_scoring.py` separates pre-existing code from Sprint 4 `WS-10.6` tests):

| Target / Command | Result (Observed) | Notes & Interpretation |
|---|---|---|
| **1. Pre-existing `AI_Retrieval` full pytest** (`python -m pytest tests --ignore=tests/test_sprint4_scoring.py -q --tb=short`) | **1 collection ERROR** (`EXIT=2`) | **Aborted before running any test:** `tests/test_sprint3_retrieval_integration.py:12` raises `ImportError: cannot import name 'BACKGROUND_NOTICE' from 'retrieval.search'`. |
| **2. Pre-existing `AI_Retrieval` pytest excluding broken collection file** (`... --ignore=tests/test_sprint4_scoring.py --ignore=tests/test_sprint3_retrieval_integration.py`) | **Run 1:** `291 passed, 35 failed, 4 skipped` (`7.57s`)<br>**Run 2:** `286 passed, 40 failed, 4 skipped` (`6.04s`) | Covers `330` pre-existing tests across `28` collectable files. Uses `HashingBackend` / `InMemoryRepository` mocks; variance (`35` vs. `40`) comes strictly from Windows WSL `bash` returning `Bash/E_ACCESSDENIED` inside `test_local_pg_failure_handling.py`. |
| **3. Focused `AI_Retrieval` unit tests (`17` retrieval modules)** (`test_ranking`, `test_eligibility`, `test_embedder`, `test_embedding_config`, `test_embedding_strategy`, `test_text_builder`, `test_search`, `test_ingest`, `test_metrics`, `test_evaluation`, `test_group3_final_embedding_lifecycle`, `test_relaxed_lane`, `test_repository_sql`, `test_retrieval_server`, `test_a4_demo`, `test_a4_retrieval`, `test_integration`) | **`193 passed in 3.74s`** (`EXIT=0`) | Mocked unit/SQL-string behaviour passes offline; **does not test real embeddings or live PostgreSQL**. |
| **4. M08 dataset offline validation** (`python -m retrieval.evaluate --validate-only`) | **`EXIT=0`** (`Dataset OK: 17 queries`, `sha256 ca331cf1b855...`) | Structural check against `m08_eval_dataset.json` + `synthetic_cases.json`; not a benchmark result. |
| **5. `services/ai-engine` pytest** (`python -m pytest tests -q --tb=short`) | **`20 passed in 6.25s`** (`EXIT=0`) | Matches `DR-15` reference (`ai-engine 20 pass`). |
| **6. Live DB / Real E5 Inference (`retrieval.evaluate --compare-keyword`, `OPSENSE_LIVE_PG=1`)** | **BLOCKED / NOT EXECUTED** | No `.env`, no live PostgreSQL server/`psql`, and missing `psycopg`, `pgvector`, `sentence-transformers`. |

### Preserved Pre-Existing Failures Breakdown (`35–40` Failures + `1` Collection Error + `4` Skips)
1. **`tests/test_sprint3_retrieval_integration.py` (`1` collection error):** `ImportError` for `BACKGROUND_NOTICE` in `retrieval/search.py`.
2. **`tests/test_regressions.py` (`9` fails), `tests/test_sql_logic.py` (`6` fails), `tests/test_synthetic_dataset.py` (`4` fails), `tests/test_seed_sql_contract.py` (`3` fails):** Expect legacy monorepo `database/scripts/*` and `services/AI_Retrieval/database/sql/m09/*` files not present at those paths (`FileNotFoundError`) or monorepo schema mismatches.
3. **`tests/test_local_pg_failure_handling.py` (`7`–`12` fails, `3` live-DB skips):** Missing `database/scripts/local_pg.sh` + Windows WSL `bash` `Bash/E_ACCESSDENIED`.
4. **`tests/test_security_config.py` (`6` fails):** Asserts `127.0.0.1:` port binding in root `docker-compose.yml` (currently `"5432:5432"`) and checks `007_row_level_security.sql` password/role wording.
5. **Skips (`4`):** `1` missing optional `jsonschema` (`test_case_schema.py:149`); `3` live PG tests requiring `OPSENSE_LIVE_PG=1` (`test_local_pg_failure_handling.py`).

---

## 5. Static Corpus, Vectors & Defect Register (`DR-15`, `DR-18`, `DR-19`, `DR-21`)

### Static Evaluation Asset Counts (`DR-19`, Verified by Inspection)
- **`database/seed_data/030_seed_kb_v2_adapted.sql`:** **`80`** `operational_case` rows (`57 VERIFIED + 8 SUBMITTED` in `Demo Org`; `13 VERIFIED + 2 SUBMITTED` in `Utility Plant B`), **`40`** `sprint4_eval_query` rows (`EQ-01`–`EQ-40`), and **`0` `historical_case` / embedding rows inserted** (`0` stored vectors). *(Diagnostic step count inside `030` cannot be assumed live without DB execution.)*
- **`services/AI_Retrieval/synthetic_dataset/synthetic_cases.json`:** **`50`** `DRAFT` synthetic cases.
- **`services/AI_Retrieval/retrieval/evaluation/m08_eval_dataset.json`:** **`17`** queries (`sha256 ca331cf1b855...`).
- **`services/AI_Retrieval/tests/fixtures/a4/a4_demo_queries.json`:** **`6`** demo queries and **`6`** provisional labels.
- **Configured Model Constants (`retrieval/embedding_config.py` `L15–31`):** Provisional `intfloat/multilingual-e5-small`, `384`-d, `query: ` / `passage: ` prefixes (unverified at runtime because `sentence-transformers` is absent).

### Defect Register Status Summary
| DR ID | Baseline Finding in This Workspace | Status |
|---|---|---|
| **`DR-15`** | Pre-existing `AI_Retrieval` un-ignored `pytest` halts on `test_sprint3_retrieval_integration.py`; excluding it yields `286–291 passed, 35–40 failed, 4 skipped` (`ai-engine`: `20 passed`), explaining environment drift from Sprint 3's `287/62/3`. | **Reproduced** |
| **`DR-18`** | `030_seed_kb_v2_adapted.sql` contains **`0` vectors**. `PostgresRepository.search()` (`repository.py` `L143`) filters `h.embedding IS NOT NULL` (returning `0` rows), while Node `SearchService.executeSearch` (`services/backend/src/modules/search/search.service.ts` `L150–185`) silently falls back to `runFtsWithStage1` when retrieval errors or is absent, setting `fallback_used=true` while still reporting **`mode_used: params.mode`** (`'hybrid'`). | **Reproduced (Static)** |
| **`DR-19`** | Verified `80` DB seed cases, `40` `EQ-01`–`EQ-40` rows (`2` containing leaked `CASE-*` IDs noted in `WS-10.3`), `50` JSON cases, `17` M08 queries, and `6` A4 demo queries. | **Reproduced (Static)** |
| **`DR-21`** | `.git` absent; baseline pre-Sprint-4 tree hash recorded (`e7e9c8a71a161b143788e99d9a468f872eacfb5df29bca4c6e2cc3f7cf74841f` over `597` files); search/integration symbol drift confirmed. | **Reproduced (Static)** |

---

## 6. Reproducibility Notes & Scope Confirmation
- **Running Python Tests on This Machine:** Invoke `<python-3.14-executable>` (not the `WindowsApps` alias) from inside `services/AI_Retrieval` or `services/ai-engine`.
- **Untested / Blocked Claims:** Live PostgreSQL migrations, live pgvector storage/retrieval, real `intfloat/multilingual-e5-small` inference, and live vector row counts were **NOT** tested and are not claimed verified.
- **Files Changed:** Created **only** `docs/sprint-4/WS-01_Ujjwal_Baseline_Reproduction.md`. All retrieval, ranking, FTS, scoring, database, query-bank, and teammate files remain completely untouched.

---

## 7. Addendum — Current Repository State Re-Verification (2026-12-23, `feat/ws10-4a-labeling`)

- **Branch / HEAD:** `feat/ws10-4a-labeling` at `7f0c2101498ac78b9141ae965a528ad9f7aae025` (ahead `1` of `origin/Sprint-4-Ai-Retrival` @ `b7f6da1`), plus Ujjwal's uncommitted `WS-10`/`WS-14` preparation tooling.
- **Note on Path & Upstream Changes Since Day-1 Baseline:** Git metadata IS now initialized; Udit's `WS-08` commit `b7f6da1` added `WS-08` provenance/consistency/eligibility tests and scripts, while Ujjwal added `WS-10` and `WS-14` offline modules and tests (`test_ws10_*`, `test_ws14_demo_queries.py`). Legacy Sprint-3 integration drift (`BACKGROUND_NOTICE` missing in `retrieval/search.py`), WSL `bash` denial (`Bash/E_ACCESSDENIED`), M09 path-layout mismatches (`services/AI_Retrieval/database/...`), and absent live DB/model runtime dependencies (`psql`, `.env`, `psycopg`, `pgvector`, `sentence-transformers`) remain unchanged in this environment.
- **Re-Verified Offline Suites (E2):**
  - `services/AI_Retrieval` (`32` collectable offline modules, excluding `test_sprint3_retrieval_integration.py` + `6` legacy DB-layout/WSL-bash modules): **`319 passed, 1 skipped`** *(exact command and output logged in Ujjwal's final Phase 4 verification)*.
  - `python -m retrieval.evaluate --validate-only`: **`exit 0`** (`Dataset OK: 17 queries (sha256 ca331cf1b855...)`).
  - `services/ai-engine` (`python -m pytest tests -q`): **`20 passed`** (`exit 0` on clean `ai-engine` baseline run; note that on Python 3.14 Windows sandbox teardown one run emitted a benign post-test `ctypes`/`colorama` console-handle warning / teardown status `-1073741819` after all `20` tests passed).
- **Live Component Boundary:** Still strictly **offline (`E2`) / static (`E1`)** only; shared `WS-03` PostgreSQL parity (`E4`) and real `intfloat/multilingual-e5-small` inference (`E3`) are not claimed in this environment.

---

## 8. Addendum — Current Pre-Commit State Reconciliation (`Sprint-4-Ai-Retrival`, `02da22a` + Local Remediation)

- **Branch / HEAD:** `Sprint-4-Ai-Retrival` at `02da22ad2aafb82728d9abb20ff2ea8457bd057b` (`feat(ws10-4a): complete first-pass human labeling EQ-01 to EQ-32`), plus uncommitted post-`02da22a` Ujjwal verification, `EV-05`/`EV-06` remediation, and ledger updates.
- **Verified Sprint 4 & AI Engine Suites (`E2`):**
  - Targeted `9` Sprint 4 test files (`test_ws10_*`, `test_ws14_demo_queries.py`, `test_sprint4_*`): **`84 passed` (`EXIT 0`)**.
  - `services/ai-engine/tests`: **`20 passed` (`EXIT 0`)**.
  - Full `services/AI_Retrieval/tests` directory check still halts collection (`EXIT 2`) on the same pre-existing Sprint 3 error documented in Section 4 (`tests/test_sprint3_retrieval_integration.py:12` `ImportError: cannot import name 'BACKGROUND_NOTICE' from 'retrieval.search'`).
- **Remaining External Dependency:** Shared `WS-03` PostgreSQL 16 + `pgvector` database and live `intfloat/multilingual-e5-small` execution remain blocked on Domain 5 / Udit shared parity (`E4`).
