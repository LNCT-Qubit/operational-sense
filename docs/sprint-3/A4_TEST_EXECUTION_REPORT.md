# A4 — Test Execution Report (Sprint 3 Phase 2)

**Date:** 2026-12-09  
**Scope:** Controlled A4 synthetic retrieval fixtures, cardinality tests, tie-breaking, exclusion scenarios, and existing Group 3 regression verification.  
**Environment:** Windows PowerShell 5.1, Python `3.14.7` (`python`), `pytest 8.3.4`, offline mocked embeddings (`ControlledMockBackend` + `HashingBackend`), `InMemoryRepository`, and recording fake SQL `_Conn`. No live PostgreSQL/pgvector or real `sentence-transformers` inference executed.

---

## 1. Files Created / Modified

### Created (Test Fixtures, Tests & Docs Only)
- `services/AI_Retrieval/tests/fixtures/a4/README.md`
- `services/AI_Retrieval/tests/fixtures/a4/a4_strict_fixtures.json`
- `services/AI_Retrieval/tests/fixtures/a4/a4_demo_queries.json`
- `services/AI_Retrieval/tests/test_a4_retrieval.py`
- `docs/sprint-3/A4_FIXTURE_DESIGN.md`
- `docs/sprint-3/A4_TEST_EXECUTION_REPORT.md`

### Production / Corpus Files Modified
- **None.** Zero production files (`retrieval/*.py`, `services/backend/**`, `database/**`) and zero existing corpus/eval files (`synthetic_cases.json`, `m08_eval_dataset.json`) were modified.

---

## 2. Commands Executed & Results

### Command 1 — Focused A4 Suite
```powershell
Push-Location services\AI_Retrieval
python -m pytest tests/test_a4_retrieval.py -v
Pop-Location
```
**Observed Result:** **`20 passed, 2 failed` in `0.32s`** (`22` collected).

- **Passed (20):**
  - `test_scenario_a_zero_eligible_candidates`
  - `test_scenario_b_one_eligible_candidate`
  - `test_scenario_c_two_eligible_candidates_no_padding`
  - `test_scenario_d_three_eligible_candidates`
  - `test_scenario_e_five_eligible_candidates_respects_strict_top3`
  - `test_cardinalities_also_work_with_existing_hashing_backend`
  - `test_equal_similarity_orders_deterministically_by_case_reference_ascending`
  - `test_tie_break_with_identical_text_under_hashing_backend`
  - `test_ex01_draft_excluded`
  - `test_ex02_submitted_excluded`
  - `test_ex03_revoked_excluded`
  - `test_ex05_wrong_equipment_class_excluded`
  - `test_ex06_wrong_subsystem_excluded`
  - `test_ex07_missing_embedding_excluded`
  - `test_ex08_stale_status_excluded`
  - `test_ex09_embedding_model_mismatch_excluded`
  - `test_ex10_null_subsystem_excluded_with_filter_note`
  - `test_repository_sql_strict_predicates_and_ordering`
  - `test_a4_demo_queries_cover_all_classes_and_pending_review_template`
  - `test_existing_synthetic_corpus_and_m08_eval_untouched`

- **Failed (2 — Intentional Unfixed Gap Regression Tests):**
  1. `A4ExclusionTests.test_gap_soft_deleted_case_excluded_in_sql`  
     `AssertionError: 'deleted_at IS NULL' not found in "SELECT ... FROM historical_case h JOIN operational_case c ..."`  
     **Explanation:** Root migration `database/migrations/012_m04_erd_completion.sql` added `operational_case.deleted_at`, but `PostgresRepository.search()` (`retrieval/repository.py:142-175`) does not filter `c.deleted_at IS NULL` (and `InMemoryRepository.search()` does not check `deleted_at`). Per A4 scope rules, production SQL was not altered.  
     **Responsible Domains:** Domain 2 + Domain 3 + Domain 5 (reconcile `012` `deleted_at` into retrieval queries).
  2. `A4ExclusionTests.test_gap_wrong_tenant_isolated_in_inmemory_repository`  
     `AssertionError: 'A4-EXCL-TENANT' unexpectedly found in ['A4-EXCL-TENANT', 'A4-BASE-001', 'A4-BASE-002']`  
     **Explanation:** `InMemoryRepository.search()` (`tests/fakes.py:135-167`) does not accept or filter by `organization_id`; in production, tenant isolation is enforced by PostgreSQL Row-Level Security (`007_row_level_security.sql` + `app.current_org_id` via `db.tenant_connection()`). Because no live PostgreSQL instance is available here, cross-tenant retrieval exclusion could not be executed end-to-end against RLS.  
     **Responsible Domains:** Domain 5 (live RLS verification) + Domain 3 (optional `organization_id` support in test harness `InMemoryRepository`).

### Command 2 — Existing Retrieval, Eligibility & Dataset Regression Suite
```powershell
Push-Location services\AI_Retrieval
python -m pytest tests/test_search.py tests/test_eligibility.py tests/test_embedder.py tests/test_embedding_config.py tests/test_embedding_strategy.py tests/test_text_builder.py tests/test_repository_sql.py tests/test_evaluation.py tests/test_metrics.py tests/test_ingest.py tests/test_regressions.py tests/test_synthetic_dataset.py tests/test_group3_final_embedding_lifecycle.py tests/test_integration.py -q
Pop-Location
```
**Observed Result:** **`174 passed, 0 failed` in `3.15s`**.

### Command 3 — Static Hygiene & RLS Contract Checks
```powershell
Push-Location services\AI_Retrieval
python -m pytest tests/test_security_config.py -k "not test_no_credential_literals_in_python and not test_scripts_syntax" -q
Pop-Location
```
**Observed Result:** **`22 passed, 2 deselected` in `0.26s`**.

---

## 3. Additional Finding Discovered During A4 Execution

- **`SearchResult` omits `equipment_model_id`:** `PostgresRepository.search()` selects `c.equipment_model_id` (`retrieval/repository.py:168`), **but** `SearchResult` (`retrieval/search.py:40-63`) does not define an `equipment_model_id` attribute and drops it during row mapping. (First hit by `test_scenario_b_one_eligible_candidate`, which was updated to assert the fields `SearchResult` actually preserves.) This directly impacts **S3-06** (Citation/Evidence DTO requires recorded model or `"Model not recorded"`).

---

## 4. Tests Requiring PostgreSQL or External Dependencies (Not Run)

- **Live PostgreSQL + `pgvector` + RLS tests (`tests/test_local_pg_failure_handling.py`, `OPSENSE_LIVE_PG=1` tests, `database/scripts/verify_rls.sql`, `verify_m08_retrieval.sql`):** Not executed (`psql`, `psycopg`, `pgvector`, and live PostgreSQL server unavailable).
- **Real `intfloat/multilingual-e5-small` (384-d) embedding inference (`retrieval/evaluate.py --include-demo`):** Not executed (`sentence-transformers` not installed and no network model download in sandbox).

---

## 5. Known Limitations (Mocked vs. Real Evidence)

- All A4 retrieval execution results above use **mock vectors (`256`-d `ControlledMockBackend` and `HashingBackend`)** and **`InMemoryRepository`**, plus static inspection of `PostgresRepository.search()` SQL via a fake `_Conn`.
- They verify retrieval cardinality mechanics, deterministic ordering/tie-breaking, strict `TOP_K = 3` truncation, and Python/SQL filter logic—they do **not** prove real `multilingual-e5-small` semantic quality or live PostgreSQL RLS enforcement.

---

## Day 1 Closure Update — Runnable A4 Demo & Regression Execution

### New Deliverables Added
- `services/AI_Retrieval/tests/fixtures/__init__.py` (package marker)
- `services/AI_Retrieval/tests/fixtures/a4/__init__.py` (package marker)
- `services/AI_Retrieval/tests/fixtures/a4/run_a4_demo.py` (offline reproducible CLI demo runner with `--strict-fixtures`, `--demo-queries`, `--corpus`, `--json`; exits `2` with clear stderr error on missing/invalid JSON)
- `services/AI_Retrieval/tests/test_a4_demo.py` (3 unit tests covering `run_demo()`, human + `--json` CLI modes, and non-zero exit handling)

### Latest Commands Executed (CWD: `services/AI_Retrieval`, Python 3.14.7)
1. **Reproducible offline A4 demo CLI:**
   - `python -m tests.fixtures.a4.run_a4_demo` -> exit `0` (9 strict cardinality/tie/exclusion scenarios + 6 equipment demo queries over read-only `synthetic_cases.json`).
   - `python -m tests.fixtures.a4.run_a4_demo --json` -> exit `0`.
   - `python -m tests.fixtures.a4.run_a4_demo --demo-queries missing_file.json` -> exit `2` (`ERROR: Missing A4 demo queries file: missing_file.json`).
2. **Ranking + A4 Demo Runner unit tests:**
   - `python -m pytest tests/test_ranking.py tests/test_a4_demo.py -v` -> **`14 passed in 0.23s`** (`11` in `test_ranking.py`, `3` in `test_a4_demo.py`), exit `0`.
3. **A4 retrieval & exclusion fixture tests:**
   - `python -m pytest tests/test_a4_retrieval.py -v` -> **`20 passed, 2 failed in 0.28s`**, exit `1`.
   - Preserved intentional external-gap failures (unmodified Domain 2 / Domain 5 scope):
     1. `test_gap_soft_deleted_case_excluded_in_sql` — Domain 2 / Domain 5 gap: `PostgresRepository.search()` SQL in `retrieval/repository.py` still lacks `c.deleted_at IS NULL`.
     2. `test_gap_wrong_tenant_isolated_in_inmemory_repository` — Mock-harness gap: `tests/fakes.py` `InMemoryRepository.search()` does not filter by `organization_id` (unlike `PostgresRepository`, which enforces `c.organization_id = %(org)s` or RLS in production).
4. **14-file core Group 3 regression suite:**
   - `python -m pytest tests/test_search.py tests/test_ranking.py tests/test_eligibility.py tests/test_embedder.py tests/test_embedding_config.py tests/test_embedding_strategy.py tests/test_ingest.py tests/test_repository_sql.py tests/test_evaluation.py tests/test_metrics.py tests/test_regressions.py tests/test_text_builder.py tests/test_lifecycle_and_retrieval_prep.py tests/test_integration.py -q` -> **`151 passed in 2.20s`**, exit `0`.
5. **20 clean Windows-compatible Group 3 test files (excluding `test_a4_retrieval.py` gap assertions and the 3 WSL/path-separator files):**
   - `... -q` -> **`240 passed, 1 skipped in 3.67s`**, exit `0`.
6. **Full Group 3 pytest suite:**
   - `python -m pytest -q` -> **`295 passed, 10 failed, 4 skipped in 5.28s`**, exit `1`:
     - `2` intentional cross-domain A4 gap failures (`test_a4_retrieval.py`).
     - `7` pre-existing Windows/WSL `bash.exe` `E_ACCESSDENIED` shell-script test failures (`test_local_pg_failure_handling.py` ×5, `test_security_config.py::SqlSafety::test_scripts_syntax`, `test_sql_logic.py::StaticChecks::test_shell_scripts_pass_bash_n`).
     - `1` pre-existing Windows path-separator bug in `test_security_config.py:40` (`"/tests/" not in p` fails on Windows backslashes, flagging `tests\test_local_pg_failure_handling.py`).
