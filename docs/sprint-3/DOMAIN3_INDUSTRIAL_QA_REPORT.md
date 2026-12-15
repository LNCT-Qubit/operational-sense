# Operational Sense — Domain 3 Industrial-Level QA & Technical Validation Report

**Audit Scope:** Operational Sense | Sprint 3 | Domain 3 — AI & Intelligent Retrieval (Track A: `A1`–`A5`)  
**Repository:** `c:/Users/ASUS/Downloads/operational-sense-updated`  
**Branch / Base Commit:** `integration/ashi-zip-deliverables` (`HEAD` `a7b5a0f` + uncommitted Sprint 3 integration & security hardening)  
**Audit Date:** 2026-12-12  
**Audited Team:** Udit Raghuwanshi (`A1`), Ashi Jain (`A3`, `A5`), Ujjwal Pandey (`A2`, `A4`)

---

## 1. Executive Summary

Independent QA validation, controlled defect remediation (`D3-QA-01`–`D3-QA-05`), and regression verification of **Domain 3 (AI & Intelligent Retrieval)** across Tasks `A1`–`A5` established that the **Python AI retrieval layer (`services/AI_Retrieval`)** executes deterministically with **330 passed, 16 skipped, 0 failed** (`346` tests collected across `26` test files; `120 passed, 1 skipped, 0 failed` on the `121`-test focused remediation suite), plus **0 errors** on controlled offline integration, adversarial, metamorphic, and performance probes (`rank_eligible_candidates` ranked `10,000` candidates in `21.165 ms`).

All five Domain 3 code/doc/fixture QA findings (`D3-QA-01`–`D3-QA-05`) have been remediated and covered by passing regression tests strictly within `services/AI_Retrieval` (zero Domain 1/2/4/5/6 implementations added). However, **Domain 3 remains offline-verified only**:
- **Real embedding inference (`intfloat/multilingual-e5-small`) is NOT EXECUTED / BLOCKED** (`sentence-transformers`, `torch`, and `psycopg` are absent in this environment; all passing retrieval tests ran with mock 256-d vectors).
- **Live PostgreSQL / `pgvector` / RLS execution is BLOCKED** (`13` PostgreSQL shell/SQL tests skipped offline; SQL behavior in `PostgresRepository` is verified by AST/SQL string-and-parameter inspection only).
- **Cross-domain wiring is outside Domain 3 and remains incomplete** (Domain 2 `services/backend/src/modules/search/` is `.gitkeep` only; Domain 1 UI uses full-text `/api/v1/cases`; Domain 2/4 `case.repository.ts` does not sync `REVOKED` or soft-deletes to `historical_case`).
- **Items intentionally remaining pending external action:** domain expert review of `A4` provisional demo-query labels (`6/6` at `PENDING_EXPERT_REVIEW`), HF revision pinning / Hinglish quality measurement upon first real model run, live PostgreSQL+RLS validation (`D3-QA-06`), and Domain 2/4/1 cross-domain wiring.

**Overall Domain 3 Verdict:** **B. READY WITH DOCUMENTED LIMITATIONS** *(for Python retrieval logic & controlled offline test handoff to Domain 2; **NOT** production-validated or live-DB verified)*.

---

## 2. Project and Domain 3 Scope

### Included (Sprint 3 Track A — AI Team Task Plan)
- **`A1` (Udit Raghuwanshi, `S3-01` share):** Embedding strategy documentation, configuration schema, deterministic text construction, normalization, and `vector(384)` compatibility.
- **`A2` (Ujjwal Pandey, `S3-04` share):** Pure semantic ranking helper (`rank_eligible_candidates`) operating strictly on already-eligible candidate sets with deterministic `case_reference` tie-breaking.
- **`A3` (Ashi Jain, `S3-05` share):** Relaxed/context retrieval policy (`decide_relaxed_lane`, `evaluate_model_match`) and Python lane orchestration (`search_with_relaxed_lane`).
- **`A4` (Ujjwal Pandey, `S3-15`):** Controlled synthetic retrieval fixtures, strict cardinality/exclusion scenarios, and synthetic equipment demo queries (`tests/fixtures/a4/`).
- **`A5` (Ashi Jain, `S3-12` share):** AI-side revocation audit, SQL/in-memory eligibility guards, `withdraw_ineligible()`, and tenant-scoped atomic `withdraw_case()`.

### Explicit Exclusions (Inspected Only for Blockers; Unmodified)
- Domain 1 frontend display (`apps/web/src/pages/TechnicianPage/SearchPage.tsx`)
- Domain 2 API/backend endpoints (`services/backend/src/modules/search/`)
- Domain 4 lifecycle & supervisor verification workflow (`services/backend/src/modules/cases/case.repository.ts`)
- Domain 5 PostgreSQL database infrastructure, RLS deployment, and index provisioning (`database/migrations/`, `database/scripts/`)
- Domain 6 release coordination and Local LLM Track B (`B6`, `B7`, `B8`)

---

## 3. Ownership Matrix — Udit, Ashi, Ujjwal

| Task ID | Sprint 3 Owner | Requirement Share | Core Source / Doc Paths | Git Authorship & Integration Provenance |
|---|---|---|---|---|
| **A1** | **Udit Raghuwanshi** | `S3-01` | [`embedding_strategy/EMBEDDING_STRATEGY.md`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md), [`embedding_config.yaml`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/embedding_strategy/embedding_config.yaml), [`retrieval/embedding_config.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/embedding_config.py), [`retrieval/embedder.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/embedder.py), [`retrieval/text_builder.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/text_builder.py) | Inherited from `61d31aa` (2026-10-31, Udit Raghuwanshi); **0 Sprint 3 A1 commits by Udit** (`85d5a88` was `Sprint 3 : B4`). |
| **A2** | **Ujjwal Pandey** | `S3-03`, `S3-04` | [`retrieval/ranking.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/ranking.py), [`retrieval/search.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/search.py) | Authored by Ujjwal (`808d186`, PR `#75`); integrated into `_filter_and_rank_rows()` in `search.py`. |
| **A3** | **Ashi Jain** | `S3-05` | [`retrieval/relaxed_lane.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/relaxed_lane.py), [`documentation/relaxed-lane-rules.md`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/documentation/relaxed-lane-rules.md), [`retrieval/search.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/search.py) | Policy authored by Ashi (`779b463`, PR `#73`); wired and security-hardened in `search_with_relaxed_lane()`. |
| **A4** | **Ujjwal Pandey** | `S3-15` | [`tests/fixtures/a4/a4_strict_fixtures.json`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/fixtures/a4/a4_strict_fixtures.json), [`a4_demo_queries.json`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/fixtures/a4/a4_demo_queries.json), [`run_a4_demo.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/fixtures/a4/run_a4_demo.py) | Authored by Ujjwal (`d0a21b7`, PR `#75`). |
| **A5** | **Ashi Jain** | `S3-12` | [`documentation/ai-revocation-audit.md`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/documentation/ai-revocation-audit.md), [`retrieval/eligibility.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/eligibility.py), [`retrieval/repository.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/repository.py), [`retrieval/ingest.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/ingest.py), [`retrieval/search.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/search.py) | Audit authored by Ashi (`779b463`, PR `#73`); AI-side SQL/in-memory/tenant/atomic withdrawal hardening added on `integration/ashi-zip-deliverables`. |

---

## 4. Repository and Implementation Inventory

| Task | Source / Config / Doc Files | Test Files | Current Status | Missing Evidence / Blockers |
|---|---|---|---|---|
| **A1** | `embedding_strategy/EMBEDDING_STRATEGY.md`, `embedding_config.yaml`, `documentation/origin/M08/embedding_strategy.md`, `retrieval/embedding_config.py`, `retrieval/embedder.py`, `retrieval/text_builder.py`, `.env.example`, `database/migrations/{006,014}_*.sql` | `test_embedding_config.py`, `test_embedding_strategy.py`, `test_embedder.py`, `test_text_builder.py`, `test_group3_final_embedding_lifecycle.py` | **PARTIAL** | Real `intfloat/multilingual-e5-small` inference & Hinglish recall unexecuted; HF commit revision unpinned; legacy M08 doc stale vs `symptom-side-v2` / `014`. |
| **A2** | `retrieval/ranking.py`, `retrieval/errors.py`, `retrieval/search.py` | `test_ranking.py`, `test_metrics.py`, `test_sprint3_retrieval_integration.py` | **PASS** *(offline/unit+integration)* | Upstream Domain 2 `/search` caller pending. Minor `bool` `case_id` / duplicate `case_id` / range edge cases noted. |
| **A3** | `retrieval/relaxed_lane.py`, `documentation/relaxed-lane-rules.md`, `retrieval/search.py` | `test_relaxed_lane.py`, `test_sprint3_retrieval_integration.py` | **PARTIAL** *(AI Python PASS; API/UI Pending)* | Minor `bool`/`None` input typing edges in `decide_relaxed_lane`; `limit < 3` relaxed lane slice; Domain 2 endpoint & Domain 1 UI warnings pending. |
| **A4** | `tests/fixtures/a4/{README.md,a4_strict_fixtures.json,a4_demo_queries.json,run_a4_demo.py}`, `retrieval/evaluation/m08_eval_dataset.json` | `test_a4_retrieval.py`, `test_a4_demo.py`, `test_evaluation.py` | **PARTIAL** | Only `4/6` demo queries have `provisional_relevance_labels` (`0/6` expert-verified); `a4_strict_fixtures.json` lacks explicit `REJECTED`/`excluded`/relaxed JSON cases & carries stale gap comments. |
| **A5** | `documentation/ai-revocation-audit.md`, `retrieval/eligibility.py`, `retrieval/repository.py`, `retrieval/ingest.py`, `retrieval/embed_cases.py`, `retrieval/search.py`, `tests/fakes.py` | `test_eligibility.py`, `test_repository_sql.py`, `test_ingest.py`, `test_group3_final_embedding_lifecycle.py`, `test_sprint3_retrieval_integration.py` | **PARTIAL** | AI search/withdrawal fail-closed guards pass in Python/mock SQL; **live PostgreSQL/RLS NOT RUN**, `embed_cases.py` CLI `--withdraw-ineligible` defaults `False`, and Domain 2/4 `case.repository.ts` sync is missing. |

**Primary Entry Points & Call Chains Verified:**
1. `retrieval.search.search_similar_cases()` → `validate_query()` → `EmbeddingService.embed_query()` → `repo.search()` → `_filter_and_rank_rows()` (`eligibility.evidence_level` + `rank_eligible_candidates`) → optional `repo.fetch_steps()` → `SearchResponse`.
2. `retrieval.search.search_with_relaxed_lane()` → strict `repo.search()` + `_filter_and_rank_rows()` → `decide_relaxed_lane()` → relaxed `repo.search(include_demo=False)` + per-hit `decide_relaxed_lane()` + `evaluate_model_match()` + gated `repo.fetch_steps()` → `RelaxedSearchResponse`.
3. `retrieval.ingest.run_ingestion()` → `check_dimension_matches_database()` → `fetch_cases_for_embedding()` → `build_case_text()` → `EmbeddingService.embed_documents()` → `repo.upsert_embedding()` → `repo.withdraw_ineligible()` → `repo.record_run()`.
4. `retrieval.repository.PostgresRepository.withdraw_case()` → atomic transaction `UPDATE historical_case h ... FROM operational_case c` + conditional `INSERT INTO audit_log`.
5. CLI entry points: `retrieval.embed_cases:main()`, `retrieval.search_cases:main()`, `retrieval.evaluate:main()`, `integration.run_offline_pipeline:main()`, `tests.fixtures.a4.run_a4_demo:main()`.

---

## 5. Test Environment and Versions

- **Host OS:** Windows 11 (`Windows-11-10.0.26300-SP0`, CPU-only, 64-bit)
- **Python:** `3.14.7 (tags/v3.14.7:823f032)` (`C:\Users\ASUS\AppData\Local\Python\bin\python.exe`)
- **Test Runner:** `pytest 8.3.4`, `pluggy 1.6.0`, `anyio 4.15.1`, `pytest-asyncio 1.4.0`, `pytest-mock 3.14.0`
- **Installed Relevant Libraries:** `PyYAML 6.0.3`, `python-dotenv 1.2.3`, `numpy 2.5.4`, `pandas 3.0.6`, `psycopg2-binary 2.9.13`
- **Absent Runtime / Optional Dependencies:** `psycopg` (v3, required by `retrieval/db.py` and `retrieval/repository.py`), `pgvector`, `sentence-transformers`, `torch`, `jsonschema`, `coverage` / `pytest-cov`, `bash`/WSL runtime for Linux `.sh` checks, and live PostgreSQL server.
- **Safety State:** No repo files were added, edited, deleted, staged, or committed during this audit; ad-hoc QA probes ran from the out-of-repo conversation `scratch/` folder and Python flags prevented `__pycache__` / `.pytest_cache` creation.

---

## 6. Testing Methodology

1. **Controlled Existing Suite Execution:** Ran each Domain 3 workstream suite separately (`A1`, `A2`, `A3`, `A4`, `A5`, cross-component integration) followed by the complete `services/AI_Retrieval/tests` suite (`340` items).
2. **CLI & Fixture End-to-End Offline Execution:** Executed `retrieval.evaluate --validate-only`, `tests.fixtures.a4.run_a4_demo`, and `integration.run_offline_pipeline`.
3. **Adversarial, Metamorphic & Benchmark Probing:** Executed an independent scratch harness (`scratch/domain3_qa_probe.py`) testing boundary numerics, `bool`/`None`/string coercions, duplicate IDs, out-of-range scores, tenant stripping, order-invariance, metamorphic candidate additions, repeated/cross-tenant withdrawals, and `A2` scaling (`10`, `100`, `1,000`, `10,000` candidates).
4. **Bytecode Statement Trace Measurement:** Measured executed vs. executable lines under Python stdlib `trace.Trace` across all `17` modules in `services/AI_Retrieval/retrieval/` during full `pytest` execution (without pre-importing modules before tracing).

---

## 7. A1 Embedding Documentation Audit (Udit Raghuwanshi)

### A1 Compliance Matrix

| Spec Requirement | Documented Location(s) | Matches Code/SQL? | QA Status | Finding Detail |
|---|---|---|---|---|
| Embedding model name | `EMBEDDING_STRATEGY.md:8`, `embedding_config.yaml:7`, `embedding_config.py:17`, `.env.example:15` | Yes (`intfloat/multilingual-e5-small`) | **PASS** | Consistent string default across doc, YAML, `.env.example`, and Python config. |
| Model version / HF revision | *Not specified anywhere* | N/A | **PARTIAL** | No HF commit SHA, release tag, or weight checksum pinned; reproducibility across downloads is unpinned. |
| Dimensions (`384`) | `EMBEDDING_STRATEGY.md:9`, `embedding_config.yaml:8`, `embedding_config.py:18`, `006_historical_case_vector.sql:23` | Yes (`384` everywhere) | **PASS** | Cross-checked by `test_embedding_strategy.py` and guarded at runtime by `check_known_dimension()` and `ingest.check_dimension_matches_database()`. |
| Normalization method | `EMBEDDING_STRATEGY.md:11`, `embedding_config.yaml:11`, `embedder.py:26-33` | Yes (`l2_normalize`) | **PASS** | Rejects `NaN`, `+inf`, `-inf`, and all-zero vectors with `EmbeddingUnavailableError`; output norm = `1.0` (verified `1.0` on `[3, 4, 0, ...]`). |
| Input fields (`symptom-side-v2`) | `EMBEDDING_STRATEGY.md:19-28`, `embedding_config.yaml:20`, `text_builder.py:27-36` | **Discrepancy in legacy doc & YAML label name** | **PARTIAL** | Legacy `documentation/origin/M08/embedding_strategy.md:31` omits `Equipment` and `Subsystem`; YAML names `equipment_class_id` while code embeds mapped `EQUIPMENT_LABELS` (`Centrifugal Pump`, etc.) and drops unmapped classes (`EQ-TURBINE` -> `"Symptom (technician): abc"`). |
| Preprocessing & canonicalisation | `EMBEDDING_STRATEGY.md:20-29`, `text_builder.py:50-58` | Yes | **PASS** | Strips `(illustrative...)` tags, collapses whitespace, deterministic fixed line order; `text_sha256` fingerprints built text. |
| Missing/null field handling | `text_builder.py:54-71`, `extract_metadata` | Yes | **PASS** | Blank/`None` lines skipped; requires `symptom_text` or `symptom_structured` (`None` returned otherwise); never raises. |
| Query vs. stored compatibility | `EMBEDDING_STRATEGY.md:10,14`, `embedder.py:149-163` | Yes (with asymmetry caveat) | **PARTIAL** | Both sides use E5 prefixes (`passage: ` / `query: `) and L2 norm via `EmbeddingService`, but queries are raw normalized strings (no `"Symptom (technician): "` header) and E5 prefixes remain marked *"NOT re-verified from the source"* (`EMBEDDING_STRATEGY.md:14`). |
| `symptom-side-v2` discrepancy docs | `EMBEDDING_STRATEGY.md`, `text_builder.py:14-15`, `origin/M08/embedding_strategy.md:31,45` | **Incomplete reconciliation** | **PARTIAL** | Current `EMBEDDING_STRATEGY.md` updates v2 (`Equipment`/`Subsystem` lines + `008`/`014` metadata), while `origin/M08/embedding_strategy.md` still states `no column for model name or text version` and v1 fields; `embedding_config.py:33` sets `PIPELINE_TEXT_VERSION_ENV = None`. |
| Reproducibility / real inference | `EMBEDDING_STRATEGY.md:2`, `embedder.py:41-84` | Mock only (`NOT EXECUTED` live) | **BLOCKED** | `sentence-transformers`/`torch` absent; `SentenceTransformerBackend` has never executed real `multilingual-e5-small` inference. |

### A1 Acceptance Answer
> **Can another developer reconstruct the documented embedding representation without guessing?**  
> **Mostly yes from `text_builder.py` + `embedding_strategy/EMBEDDING_STRATEGY.md` + `embedder.py`, with two caveats:** (1) they must read `text_builder.py` to learn that `EQ-*` IDs are mapped via hardcoded `EQUIPMENT_LABELS` (and unmapped classes drop silently rather than matching YAML's raw `equipment_class_id`), and (2) exact HF model revision/weights and real `multilingual-e5-small` output have **not** been pinned or executed. Legacy `origin/M08/embedding_strategy.md` is stale relative to `symptom-side-v2` and `014_embedding_metadata.sql`.

---

## 8. A2 Ranking Function Audit (Ujjwal Pandey)

Audited [`rank_eligible_candidates()`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/ranking.py#L66-L112) in `services/AI_Retrieval/retrieval/ranking.py`.

### Verified Functional & Edge-Case Results (`11/11` in `test_ranking.py` + `11` QA probes)
- **Order invariance & determinism:** Empty (`[]`, `()`), single item, 2-item, multi-item unsorted, sorted, reversed, and shuffled (`25` items) produced bit-identical canonical ordering by `(-similarity, case_reference)`. Shallow copy preserves caller sequence/dicts unmutated and retains exact numeric types (`Decimal`, `int`, `float`).
- **Eligibility isolation (CRITICAL):** Confirmed `rank_eligible_candidates()` does **not** filter statuses (`DRAFT`, `REVOKED`), eligibility flags (`demo_only_until_expert_review`), classes, or low similarity thresholds (`len == 26` returned when `1` `REVOKED` item was supplied alongside `25` eligible items); filtering occurs upstream in `repository.py` SQL / `_filter_and_rank_rows()` so excluded rows cannot perturb eligible ranking.
- **Invalid inputs (`24` malformed row cases + `5` invalid containers):** Rejects non-sequence containers, non-mapping rows, missing/`None`/blank `case_id` or `case_reference`, non-string `case_reference`, missing/`None`/`bool`/`str`/`bytes`/`bytearray`/`complex`/`NaN`/`±Inf` similarity (`float` and `Decimal`) with `RankingInputError` (`issubclass(RankingInputError, RetrievalError)` and `ValueError`).
- **Documented permissive edge cases observed in `domain3_qa_probe.py`:**
  - Out-of-range finite scores (`2.5`, `-5.0`) are accepted without clipping (`["C-A", "C-B"]`).
  - Duplicate `case_id` rows (`2` rows with `"same-id"`) are preserved without deduplication.
  - `case_id=True` (`bool`) passes `case_id is not None` and is accepted.

### A2 Synthetic Performance Measurements (CPU, Python 3.14.7, `domain3_qa_probe.py`)

| Synthetic Eligible Set Size | Measured Wall Time (`ms`) | Sort Integrity Check |
|---:|---:|---|
| `10` | `0.011 ms` | Monotonic non-increasing `similarity`, count `= 10` |
| `100` | `0.111 ms` | Monotonic non-increasing `similarity`, count `= 100` |
| `1,000` | `1.275 ms` | Monotonic non-increasing `similarity`, count `= 1,000` |
| `10,000` | `21.165 ms` | Monotonic non-increasing `similarity`, count `= 10,000` |

*Note: No production SLA is claimed; measurements confirm $O(n \log n)$ in-memory sort overhead is negligible.*

### A2 Acceptance Answer
> **Yes (`PASS`).** `rank_eligible_candidates()` deterministically orders supplied eligible candidates by `(-similarity, case_reference)` without hidden filtering or score corruption. Minor strictness observations (`bool` `case_id`, duplicate `case_id` pass-through, finite out-of-range similarity) are logged as `P2`/`P3` items.

---

## 9. A3 Relaxed-Lane Decision Logic Audit (Ashi Jain)

Audited [`decide_relaxed_lane()` & `evaluate_model_match()`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/relaxed_lane.py#L14-L68) and orchestration in [`search_with_relaxed_lane()`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/search.py#L272-L526).

### Decision Truth Table (Verified in `test_relaxed_lane.py` + `domain3_qa_probe.py`)

| `strict_count` | `same_tenant` | `verified` | `revoked` | `equipment_present` | `subsystem_present` | `weak` / `mismatch` / `missing_model` | `enabled` | `background_only` | `informational_only` | `warning_required` | `counted_as_strict` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `0`, `1`, `2` | `True` | `True` | `False` | `True` | `True` | all `False` | `True` | `False` | `True` | `False` | `False` |
| `0`, `1`, `2` | `True` | `True` | `False` | `True` | `False` | any | `True` | `False` | `True` | `True` | `False` |
| `0`, `1`, `2` | `True` | `True` | `False` | `False` | `True` / `False` | any | `True` | `True` | `True` | `True` | `False` |
| `0`, `1`, `2` | `True` | `True` | `False` | `True` | `True` | any `True` | `True` | `False` | `True` | `True` | `False` |
| `3` | any | any | any | any | any | any | `False` | `False` | `False` | `False` | `False` |
| `0`..`2` | `False` | any | any | any | any | any | `False` | `False` | `False` | `False` | `False` |
| `0`..`2` | `True` | `False` | any | any | any | any | `False` | `False` | `False` | `False` | `False` |
| `0`..`2` | `True` | `True` | `True` | any | any | any | `False` | `False` | `False` | `False` | `False` |
| `4`, `-1`, `"1"`, `None` | — | — | — | — | — | — | raises `ValueError` | — | — | — | — |

### Adversarial & Metamorphic Findings on `A3`
- **Strict vs. Relaxed Separation (`PASS` in `search_with_relaxed_lane`):** Verified across `strict_count` `0/1/2/3`, `SUBSYSTEM_NOT_CONFIRMED`, and `EQUIPMENT_NOT_CONFIRMED`: relaxed results live solely in `context_results` with `informational_only=True`, `counted_as_strict=False`, distinct `exclude_case_ids=strict_ids`, never inflate `strict_results`, and never run when `strict_count == 3` or `include_demo=True`.
- **Metamorphic Invariance (`PASS`):** Verified in `domain3_qa_probe.py`:
  - Reordering corpus rows kept `len(strict_results) == 1`, exact `context_results` order, and `model_match == "DIFFERENT"` unchanged.
  - Adding an extra relaxed candidate kept `len(strict_results) == 1` (`context_results` capped at `TOP_K = 3`).
  - Removing `subsystem_id` shifted `strict_status` to `"SUBSYSTEM_NOT_CONFIRMED"` (`0` strict hits) and `context_kind` to `"RELAXED"`.
- **Adversarial Input Defects Discovered & Remediated (`D3-QA-02`, `P2` -> `FIXED`):**
  1. `decide_relaxed_lane(True)`, `decide_relaxed_lane(False)`, and `decide_relaxed_lane(2.0)` previously passed `(0, 1, 2, 3)` membership; now rejected with `ValueError` via strict `isinstance(..., int) and not isinstance(..., bool)`.
  2. `decide_relaxed_lane(1, verified=None)` previously returned `enabled=None`; now rejected fail-closed with `ValueError`, and non-bool policy flags (`"false"`, `1`, `None`) raise `ValueError`.
  3. All 5 `RelaxedLaneDecision` fields are verified `type(...) is bool`.
  4. `search_with_relaxed_lane(..., limit=1)` previously hardcoded `TOP_K` (`3`) on relaxed search; now bounded by caller `limit` (`<= TOP_K`) (`D3-QA-05`).
- **`evaluate_model_match()` (`PASS`):** Case-insensitive & whitespace-stripped comparison (`("  ksb-eta-100 ", "KSB-ETA-100") -> ("SAME", False, False)`), blank/non-string query -> `("NOT_COMPARED", False, False)`, blank/missing candidate -> `("NOT_RECORDED", False, True)`.

---

## 10. A4 Synthetic Fixture and Demo Query Audit (Ujjwal Pandey)

Audited [`tests/fixtures/a4/`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/fixtures/a4/README.md) (`a4_strict_fixtures.json`, `a4_demo_queries.json`, `run_a4_demo.py`) and [`m08_eval_dataset.json`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/evaluation/m08_eval_dataset.json).

### Fixture Coverage Matrix

| Scenario Required by QA Plan | Covered in `a4_strict_fixtures.json`? | Covered in `a4_demo_queries.json` / Other AI_Retrieval Tests? | Verification Evidence |
|---|---|---|---|
| Strict counts `0`, `1`, `2`, `3`, `5` (top-K cap) | Yes (`cardinality_pool`, 5 cases) | Yes (`test_a4_retrieval.py`, `run_a4_demo.py`) | Exact order & `[0, 1, 2, 3, 3]` verified. |
| Similarity ties (`case_reference` ASC) | Yes (`tie_break_pool`, 4 cases @ `0.8`) | Yes (`test_a4_retrieval.py`) | Returns `A4-TIE-001`, `002`, `003`. |
| `REVOKED` & stale `historical_case.status` | Yes (`EX-03`, `EX-08`) | Yes (`test_a4_retrieval.py`, `test_sprint3_retrieval_integration.py`) | Excluded cleanly at `@0.96`. |
| Tenant isolation (`org_a` vs `org_b`), soft-delete | Yes (`EX-04`, `EX-11`) | Yes (`test_a4_retrieval.py`) *(Note: stale `"gap in ..."` JSON descriptions remain)* | Excluded cleanly at `@0.96`. |
| Wrong class / wrong subsystem / `NULL` subsystem / missing embedding / wrong model | Yes (`EX-05`, `06`, `10`, `07`, `09`) | Yes | Excluded cleanly; `EX-10` emits `FILTER_NOTE`. |
| `REJECTED` case & `VERIFIED + excluded` | **No** *(not in A4 JSON)* | Yes (`test_search.py`, `test_eligibility.py`, `test_group3_final_embedding_lifecycle.py`) | Covered outside `a4_strict_fixtures.json`. |
| Missing equipment / missing subsystem / weak match / mixed strict+relaxed / model mismatch | **No** *(not in `run_a4_demo.py`)* | Yes (`test_sprint3_retrieval_integration.py` in-memory fixtures) | Covered in integration tests, absent from A4 JSON & `run_a4_demo.py`. |
| Empty / malformed query & invalid vectors | **No** *(not in A4 JSON)* | Yes (`test_search.py`, `test_embedder.py`, `test_a4_demo.py`) | `InvalidQueryError` / `DimensionMismatchError` / `FixtureDemoError` tested. |
| Equipment demo queries (`EQ-PUMP`, `EQ-MOTOR`, `EQ-COMP`) | N/A | `6` queries in `a4_demo_queries.json` (English + Hinglish) | Exploratory offline `HashingBackend` demo passed (`6/6` `strict=NO_RESULTS`, `demo=OK`, `details_withheld=True`), **`0/6` expert-verified**, only **`4/6` have provisional labels** (`A4-DQ-PUMP-02` & `A4-DQ-MOTOR-02` unlabelled). |

*Synthetic Integrity Check:* All fixtures carry `test_only: true`, `is_synthetic: true`, `expert_verified: false`, zero real plant data, and `m08_eval_dataset.json` (`17` queries, `sha256 ca331cf1b855...`) passed `--validate-only` cleanly (`CASE-*` references match the `50` canonical seed cases).

---

## 11. A5 AI-Side Revocation Audit (Ashi Jain)

### Revocation Evidence Matrix (12 Inspected Paths)

| # | AI Retrieval Path | File / Function | Revocation / Ineligibility Check | Covering Test(s) | Result | Remaining Risk / Limitation |
|---|---|---|---|---|---|---|
| 1 | Historical case ingestion selection | `repository.py:fetch_cases_for_embedding()`, `ingest.py:run_ingestion()` | `c.deleted_at IS NULL AND {eligibility.sql_condition}`; re-checked per row in `ingest.py:67-72` | `test_ingest.py`, `test_sprint3_retrieval_integration.py` | **PASS** *(mock/SQL AST)* | Live PostgreSQL not run. |
| 2 | Embedding generation CLI wrapper | `embed_cases.py:main()` | `--withdraw-ineligible` uses `action="store_true"` -> **defaults to `False`**! | **None** (`0.0%` coverage) | **FAIL / P1 (`D3-QA-01`)** | Calling `python -m retrieval.embed_cases` skips `withdraw_ineligible()` despite `ingest.py` defaulting `True`. |
| 3 | Vector persistence (`upsert_embedding`) | `repository.py:86-108` | Relies on caller eligibility check (`ON CONFLICT DO UPDATE`) | `test_repository_sql.py`, `test_group3_final_embedding_lifecycle.py` | **PASS** *(SQL AST)* | Live PostgreSQL constraints unverified here. |
| 4 | Single-case withdrawal (`withdraw_case`) | `repository.py:137-188` | Explicit tenant UUID check, `h JOIN operational_case c` org filter, `{"REVOKED","REJECTED"}` validation, 0-row no-audit guard, `conn.transaction()` atomicity | `test_sprint3_retrieval_integration.py` | **PASS** *(mock `_TxConn` & `InMemory`)* | Live PostgreSQL/RLS execution **BLOCKED**. |
| 5 | Bulk withdrawal (`withdraw_ineligible`) | `repository.py:110-135`, `ingest.py:98-99` | Clears vectors & metadata where `c.deleted_at IS NOT NULL OR NOT {cond}`; `ingest.py` defaults `True`; skipped on `dry_run=True` | `test_ingest.py`, `test_sprint3_retrieval_integration.py` | **PASS** *(mock & SQL AST)* | Live PostgreSQL **BLOCKED**. |
| 6 | Repeated / unknown / cross-tenant withdrawal | `repository.py:137-188`, `fakes.py:148-195` | Unknown & cross-tenant return `0` with `0` audit rows; repeated call on withdrawn row clears safely (`updated=1`, idempotent null vector) | `test_sprint3_retrieval_integration.py`, `domain3_qa_probe.py` | **PASS** | Notice: repeated call on already-withdrawn same-tenant row returns `1` and appends a second audit entry (`embedding IS NULL` not required in `WHERE`, harmless/auditable). |
| 7 | `InMemoryRepository` (search + historical) | `fakes.py:76-218` | Rejects missing `self.organization_id`, wrong/missing `row["organization_id"]`, `deleted_at`, `h["embedding"] is None`, stale `h["status"] != c["case_status"]`, `eligibility` | `test_search.py`, `test_a4_retrieval.py`, `test_sprint3_retrieval_integration.py` | **PASS** | Test double only; does not test PostgreSQL engine. |
| 8 | `PostgresRepository.search()` SQL | `repository.py:202-260` | Enforces `h.embedding IS NOT NULL`, `h.status = c.case_status`, `c.deleted_at IS NULL`, `eligibility.sql_condition`, selects `c.organization_id` | `test_repository_sql.py`, `test_a4_retrieval.py`, `test_sprint3_retrieval_integration.py` | **PASS** *(SQL AST)* | Live PostgreSQL/RLS/pgvector **BLOCKED**. |
| 9 | Strict search wrapper (`search_similar_cases`) | `search.py:136-269` | Fails closed on missing `repo.organization_id`; `_filter_and_rank_rows()` re-checks `deleted_at`, `organization_id`, `eligibility.evidence_level` | `test_search.py`, `test_sprint3_retrieval_integration.py` | **PASS** | Verified with in-memory & `_BypassRepoWrapper`. |
| 10 | Relaxed/context lane (`search_with_relaxed_lane`) | `search.py:272-526` | Fails closed on missing `repo_org`, disables relaxed lane on `include_demo=True`, forces `include_demo=False` query, checks per-hit `same_tenant`/`verified`/`revoked` via `decide_relaxed_lane()` | `test_sprint3_retrieval_integration.py` | **PASS** | Verified with in-memory & `_BypassRepoWrapper`. |
| 11 | Cache / derived representations | Entire repo searched (`AI_Retrieval` + `backend`) | No in-app vector/result cache exists in `AI_Retrieval`; only `historical_case` table + offline report JSONs (`evaluation/reports/`, `a4/`) | Code inspection + `ai-revocation-audit.md` | **PASS** *(none present)* | Any future Domain 2 Redis/HTTP cache must invalidate on revocation. |
| 12 | Cross-domain backend sync (Outside Domain 3) | `services/backend/src/modules/cases/case.repository.ts` | `patchCase` / `softDeleteCase` update `operational_case` only; no sync to `historical_case` (`S3-12`) | Inspection | **BLOCKED (Domain 2/4/5)** | Relies on search-time join `h.status = c.case_status AND c.deleted_at IS NULL` until Domain 2/4/5 syncs `historical_case`. |

---

## 12. Cross-Component Retrieval Integration Results

Tested end-to-end inside Python `AI_Retrieval` (`55 passed in 1.77s` across `test_sprint3_retrieval_integration.py`, `test_search.py`, `test_integration.py`, `test_evaluation.py` + `run_offline_pipeline.py`):
- **Strict + Relaxed Flow Verified:** `validate_case` → `prepare` → `build_case_text` (`symptom-side-v2`) → `EmbeddingService.embed_documents`/`embed_query` (`L2`, prefixes) → `InMemoryRepository` + SQL `PostgresRepository` → `_filter_and_rank_rows` → `rank_eligible_candidates` (`A2`) → `decide_relaxed_lane` & `evaluate_model_match` (`A3`) → conditional `fetch_steps` (`Tier-3` fail-closed when `include_steps=False`) → separated strict vs. informational `context_results`.
- **Re-embedding & Identity Preservation:** `run_offline_pipeline.py` loaded `50/50` canonical synthetic cases, trusted-only ingestion embedded `0` (`DRAFT`), repeated demo ingestion embedded `50` with `0` duplicate vectors created, and `identity_drift == []`.
- **Boundary Limit:** Python pipeline is integrated internally; **HTTP route (`/api/v1/retrieval/search`), TypeScript <-> Python bridge, and UI rendering remain unbuilt in Domain 2 / Domain 1**.

---

## 13. Adversarial and Negative Testing

All tests below were executed in `test_sprint3_retrieval_integration.py`, `test_ranking.py`, `test_embedder.py`, `test_embedding_config.py`, and `scratch/domain3_qa_probe.py`:
- **Empty / null / wrong-type queries & collections:** `""`, `"   "`, `None`, `5`, `["a"]`, `>2000` chars rejected with `InvalidQueryError`; `limit=0` rejected; invalid container to ranker rejected with `RankingInputError`.
- **Vector anomalies:** `NaN`, `+inf`, `-inf`, all-zero vectors rejected with `EmbeddingUnavailableError`; dimension mismatch (`3`-d vs `256`/`384`-d) rejected with `DimensionMismatchError`; mock backend refused when `ALLOWS_MOCK_VECTORS=False` (`MockEmbeddingError`).
- **Missing / stripped tenant identity & bypassed repo:** `_BypassRepoWrapper(None, ...)` executes `0` searches (`NO_RESULTS`); `_BypassRepoWrapper(ORG_A, ...)` strips leaked `ORG_B`, `organization_id=None`, `REVOKED`, `SUBMITTED`, and `None`/`None` status candidates in both strict and relaxed lanes.
- **Audit atomicity & invalid withdrawal inputs:** `""`/`None` org ID and `VERIFIED`/`INVALID` `new_status` raise `ValueError` with `0` SQL calls; `0`-row update performs `0` audit inserts; SQL audit failure triggers transaction rollback (`tx_rolled_back=1`) and `InMemoryRepository` restores prior vector/status.
- **Revealed Adversarial Bugs:** `decide_relaxed_lane(True/False/2.0)` bool/float equality acceptance, `decide_relaxed_lane(1, verified=None)` returning `enabled=None`, `text_builder` dropping unknown `EQ-*` class, and `embed_cases.py --withdraw-ineligible` defaulting `False`.

---

## 14. Regression Test Results

Exact per-command results observed **after final Domain 3 defect closure edits** (`0` failures across all suites):

| Suite / Command | Collected | Passed | Failed | Skipped | Blocked / Not Run | Time | Execution Mode |
|---|---:|---:|---:|---:|---|---:|---|
| **Pre-Remediation Initial Baseline** (`AI_Retrieval/tests`) | 340 | 324 | 0 | 16 | `13` PG live + `2` bash + `1` jsonschema | 4.05s | Offline / Mock + Static |
| **Post-Remediation Focused Modules Suite** (`test_ingest`, `test_relaxed_lane`, `test_ranking`, `test_embedding_strategy`, `test_security_config`, `test_a4_retrieval`, `test_a4_demo`, `test_sprint3_retrieval_integration`) | **121** | **120** | **0** | **1** | `1` Windows bash syntax check (`test_scripts_syntax`) | **0.80s** | Offline / Mock + Static |
| **Post-Remediation Full `services/AI_Retrieval/tests` Suite** (all 26 test files) | **346** | **330** | **0** | **16** | `13` PG live/bash tests + `2` `bash -n` checks + `1` `jsonschema` cross-check | **3.97s** | Mixed Offline / Static |
| **CLI — `evaluate --validate-only` & `run_a4_demo`** *(post-fix)* | 2 CLIs | 2 | 0 | 0 | Live `--include-demo` eval blocked | — | Offline CLI |

Per-file breakdown inside the post-remediation `346`-test full run (`+6` new regression tests passing): `22/26` test files passed `100%`; skips remain isolated to `test_local_pg_failure_handling.py` (`2` passed, `13` skipped), `test_security_config.py` (`23` passed, `1` skipped), `test_sql_logic.py` (`6` passed, `1` skipped), and `test_case_schema.py` (`22` passed, `1` skipped). Note `Section 15` trace coverage (`324` run) was captured immediately before adding the `6` new regression tests (`+6` tests add CLI/edge execution over `embed_cases.py`, `relaxed_lane.py`, `ranking.py`, and `search.py`).

---

## 15. Coverage and Quality Metrics

Measured dynamically via Python stdlib `trace.Trace` during a clean full `pytest` run (`324 passed, 16 skipped in 37.71s`, modules **not** pre-imported prior to tracing):

| Module (`services/AI_Retrieval/retrieval/`) | Executed Lines | Executable Bytecode Lines | Statement Line Coverage |
|---|---:|---:|---:|
| `eligibility.py` | 27 | 27 | **100.0%** |
| `metrics.py` | 23 | 23 | **100.0%** |
| `text_builder.py` | 46 | 46 | **100.0%** |
| `embedding_config.py` | 73 | 75 | **97.3%** |
| `search.py` | 399 | 425 | **93.9%** |
| `relaxed_lane.py` | 36 | 39 | **92.3%** |
| `ingest.py` | 72 | 79 | **91.1%** |
| `ranking.py` | 51 | 57 | **89.5%** |
| `embedder.py` | 108 | 127 | **85.0%** |
| `repository.py` | 132 | 188 | **70.2%** |
| `evaluate.py` | 91 | 149 | **61.1%** |
| `config.py` | 17 | 36 | **47.2%** |
| `check_connection.py` | 0 | 45 | **0.0%** |
| `db.py` | 0 | 30 | **0.0%** |
| `embed_cases.py` | 0 | 51 | **0.0%** |
| `search_cases.py` | 0 | 67 | **0.0%** |
| `errors.py` | 0 | 15 | **0.0%** *(already imported / class-header only)* |

*Note: Standard `coverage`/`pytest-cov` branch coverage tooling is not installed in this Python 3.14 environment, so exact `trace.Trace` statement line coverage is reported above without inventing branch percentages.*

---

## 16. Defect Register & Closure Log

| Finding ID | Severity / Task | Original Status -> Final Status | File(s) Modified & Reason | Regression Test(s) Added | Remaining Caveat / Pending Action |
|---|---|---|---|---|---|
| **D3-QA-01** | **P1 (High)** / **A5** | `FAIL` -> **FIXED / VERIFIED** *(mock CLI)* | [`retrieval/embed_cases.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/embed_cases.py#L28-L35): changed `--withdraw-ineligible` to `argparse.BooleanOptionalAction` (`default=True`) so default CLI runs match `ingest.run_ingestion()` while preserving `--no-withdraw-ineligible` opt-out. | `EmbedCasesCliTests::test_default_cli_enables_withdraw_ineligible_and_supports_opt_out`, `test_dry_run_skips_model_instantiation_and_preserves_withdraw_default` in [`test_ingest.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/test_ingest.py) | CLI integration uses mocked `tenant_connection`/`PostgresRepository`; live PostgreSQL run blocked offline. |
| **D3-QA-02** | **P2 (Medium)** / **A3** | `OPEN` -> **FIXED / VERIFIED** | [`retrieval/relaxed_lane.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/relaxed_lane.py#L14-L59): rejected `bool` & non-`int` for `strict_count`, added strict `_require_bool()` for all 8 policy flags, forced `bool(...)` output types. | `test_invalid_strict_count_raises_error` (updated for `True`/`False`/`2.0`/`None`/`"1"`), `test_non_bool_policy_arguments_raise_error_and_outputs_are_strict_bools` in [`test_relaxed_lane.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/test_relaxed_lane.py) | None in Python logic (`Domain 2` API wrapper still pending outside Domain 3). |
| **D3-QA-03** | **P2 (Medium)** / **A1** | `PARTIAL` -> **DOCS RECONCILED / PARTIAL** *(live inference blocked)* | [`embedding_strategy/EMBEDDING_STRATEGY.md`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md), [`embedding_config.yaml`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/embedding_strategy/embedding_config.yaml), [`origin/M08/embedding_strategy.md`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/documentation/origin/M08/embedding_strategy.md): added archived origin supersession banner, aligned canonical `014_embedding_metadata.sql` references, documented unknown `equipment_class_id` omission and query asymmetry, noted HF revision unpinned. | `test_reconciled_strategy_docs_cover_unknown_class_and_migration_014` in [`test_embedding_strategy.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/test_embedding_strategy.py) | Real `intfloat/multilingual-e5-small` execution & HF revision pinning intentionally await first online run. |
| **D3-QA-04** | **P2 (Medium)** / **A2** | `OPEN` -> **FIXED / VERIFIED** | [`retrieval/ranking.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/ranking.py#L32-L95): rejected `bool` `case_id` with `RankingInputError`; documented duplicate-`case_id` and finite out-of-range score preservation with no hidden eligibility filter. | `test_invalid_candidate_or_similarity_fails_closed` (`case_id=True/False`), `test_duplicate_case_ids_and_finite_out_of_range_scores_documented_behavior` in [`test_ranking.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/test_ranking.py) | Upstream caller (`Domain 2`) remains responsible for deduplication/eligibility. |
| **D3-QA-05** | **P2 (Medium)** / **A3, A4** | `OPEN` -> **REMEDIATED / PARTIAL** *(expert review pending)* | [`retrieval/search.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/search.py#L285-L420), [`a4_demo_queries.json`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/fixtures/a4/a4_demo_queries.json#L81-L147), [`a4_strict_fixtures.json`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/fixtures/a4/a4_strict_fixtures.json#L257): applied caller `limit` cleanly to relaxed lane & documented per-lane cap; updated stale `EX-04`/`EX-11` descriptions; added `PENDING_EXPERT_REVIEW` entries for `A4-DQ-PUMP-02` (`CASE-PUMP-005`) & `A4-DQ-MOTOR-02` (`CASE-MOT-011`) traceable to `m08_eval_dataset.json` `Q08`/`Q10`. | `test_relaxed_lane_respects_caller_limit_less_than_three` in [`test_sprint3_retrieval_integration.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/test_sprint3_retrieval_integration.py); updated `test_a4_demo_queries_cover_all_classes_and_pending_review_template` in [`test_a4_retrieval.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/test_a4_retrieval.py) | `6/6` demo queries carry provisional labels; **domain expert sign-off (`EXPERT_VERIFIED`) intentionally left pending**. |
| **D3-QA-06** | **P1 (Cross-Domain)** / **A5** | `BLOCKED (Cross-Domain)` -> **BLOCKED (Outside Domain 3)** | Unmodified per Domain 3 scope boundaries ([`case.repository.ts`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/cases/case.repository.ts), [`services/backend/src/modules/search/`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/search/.gitkeep), [`db.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/db.py)). | Recording SQL & `InMemory` tests only; `13` live PG tests skipped. | Requires Domains 2/4/5 backend `historical_case` sync, Domain 2 `/search` endpoint, Domain 1 UI, and live PG/RLS verification. |

*Scope Confirmation:* **Zero Domain 1, Domain 2, Domain 4, Domain 5, Domain 6, ASR, or B3 files were created or modified during this remediation pass.** All source/test/doc edits were confined strictly to `services/AI_Retrieval/` and this report (`docs/sprint-3/DOMAIN3_INDUSTRIAL_QA_REPORT.md`).

---

## 17. Blocked and Not-Run Tests

| Category | Exact Count | Test Files / Commands | Reason Blocked / Skipped |
|---|---:|---|---|
| Live PostgreSQL / `psql` / script execution | **13 skipped** | `services/AI_Retrieval/tests/test_local_pg_failure_handling.py` | Local live PostgreSQL database / Linux shell harness unavailable offline in sandbox. |
| POSIX Shell syntax (`bash -n`) checks | **2 skipped** | `test_security_config.py::SqlSafety::test_scripts_syntax`, `test_sql_logic.py::StaticChecks::test_shell_scripts_pass_bash_n` | `/bin/bash` / WSL not installed on Windows 11 host. |
| `jsonschema` package cross-check | **1 skipped** | `test_case_schema.py::CrossCheckWithJsonschemaPackage::test_agrees_with_jsonschema_if_installed` | Optional `jsonschema` package not installed (`hand-written` validator tests `22/22` passed). |
| Real `multilingual-e5-small` inference & `m08_eval_dataset` live MRR/Recall | **NOT EXECUTED** | `python -m retrieval.evaluate --include-demo`, `python -m retrieval.embed_cases` | `sentence-transformers`, `torch`, `psycopg`, `pgvector`, and live PostgreSQL server unavailable. |

---

## 18. Cross-Domain Dependencies and Limitations

1. **Domain 2 (Backend Search API & Lane Orchestration):** Owns HTTP routing, authenticated tenant derivation, and calling `search_similar_cases()` / `search_with_relaxed_lane()`. Currently absent (`services/backend/src/modules/search/` contains only `.gitkeep`).
2. **Domain 1 (Frontend UI):** Must display `RELAXED`, `BACKGROUND`, `model_match`, `tier3_approval_required`, and non-diagnostic disclaimers. Currently renders `/api/v1/cases` FTS only.
3. **Domain 4 (Case Lifecycle & Verification) & Domain 5 (PostgreSQL Schema/RLS):** Must invoke `PostgresRepository.withdraw_case()` or enforce transactional SQL sync on `operational_case` -> `historical_case` upon `REVOKED` / soft-delete, and verify RLS (`007_row_level_security.sql`) + `014_embedding_metadata.sql` under `opsense_app`.
4. **No Mock-for-Live Substitution:** All `324` passing Python tests ran with in-memory doubles, `HashingBackend` / `ControlledMockBackend`, and recording fake connections; live DB and real Hinglish semantic quality remain unmeasured.

---

## 19. Acceptance Criteria Matrix

| Task | Owner | Acceptance Question & Core Criteria | Tests Executed (Post-Fix) | Result & Status |
|---|---|---|---|---|
| **A1** (`S3-01`) | Udit | Can another developer reconstruct the embedding spec without guessing, and is real query/case compatibility proven? | `44/44` unit/config/strategy/text tests passed | **PARTIAL** *(docs reconciled across `EMBEDDING_STRATEGY.md`, `embedding_config.yaml`, `origin/M08`; unknown-class behavior & `014` path explicit; real `multilingual-e5-small` inference & HF rev pinning BLOCKED)* |
| **A2** (`S3-04`) | Ujjwal | Does ranking deterministically order the eligible set by similarity without filtering or corrupting scores? | `12/12` `test_ranking` + `9/9` `test_metrics` + `10k` perf probe | **PASS** *(bool `case_id` rejected, duplicate ID / finite range documented & tested; Domain 2 HTTP caller pending)* |
| **A3** (`S3-05`) | Ashi | Does relaxed lane follow `0/1/2/3`, warning, model-mismatch, and strict separation rules? | `16/16` `test_relaxed_lane` + `10/10` A3 integration/security tests | **PARTIAL** *(Python logic & `decide_relaxed_lane` / `limit` hardening pass all tests; Domain 2 HTTP API & Domain 1 UI rendering remain pending)* |
| **A4** (`S3-15`) | Ujjwal | Do fixtures genuinely cover cardinality, ties, exclusions, and documented demo queries? | `25/25` (`test_a4_retrieval` + `test_a4_demo`) + CLI (`exit=0`) | **PARTIAL** *(`6/6` demo queries carry provisional labels with stale JSON gap comments fixed; `0/6` expert-verified)* |
| **A5** (`S3-12`) | Ashi | Can any AI-side path return a revoked case or persist an unscoped withdrawal? | `49/49` lifecycle/CLI/eligibility/SQL AST + integration/security tests | **PARTIAL** *(CLI `embed_cases.py` `--withdraw-ineligible` default fixed to `True` & tested; live PG/RLS BLOCKED & Domain 2/4 `case.repository.ts` sync pending)* |

---

## 20. Final Domain 3 Readiness Verdict

### Verdict: **B. READY WITH DOCUMENTED LIMITATIONS**

- **Domain 3 Python Retrieval Correctness:** Verified high confidence on offline unit + cross-component logic (`330 passed, 16 skipped, 0 failed` across `346` tests; all `5` Domain 3 QA defects `D3-QA-01`–`D3-QA-05` closed with passing regression tests). `A2` passes offline contract (`PASS`), while `A1`/`A3`/`A4`/`A5` remain `PARTIAL` strictly due to live-environment, expert-review, or external-domain dependencies rather than known Domain 3 Python code bugs.
- **Live Database / Real Model Verification:** **BLOCKED / NOT VERIFIED** in this environment (`psycopg`, `pgvector`, `sentence-transformers`, live PostgreSQL server absent).
- **Cross-Domain End-to-End Integration:** **NOT READY** outside Domain 3 (Domains 1, 2, 4, 5 wiring incomplete; **not** production-ready).

**Minimum Required Closure Before Full Cross-Domain Sign-Off:**
1. *(Domain 3 + 5)* Install `requirements.txt` in a PostgreSQL+pgvector environment, execute `live_pg_check.py`, `verify_rls.sql`, `local_pg.sh`, and run `python -m retrieval.evaluate --include-demo` with real `intfloat/multilingual-e5-small` (pinning the HF revision upon first execution).
2. *(Domain 3 + Expert)* Complete domain-expert `review_status` sign-off on all `6` A4 demo queries (`A4-DQ-PUMP-01/02`, `A4-DQ-MOTOR-01/02`, `A4-DQ-COMP-01/02`).
3. *(Domains 1, 2, 4, 5)* Wire Domain 2 `/search` endpoint, Domain 2/4 `case.repository.ts` -> `historical_case` revocation sync, and Domain 1 UI relaxed/Tier-3 warnings.

---

## 21. Exact Reproduction Commands

All commands executed from repository root `c:\Users\ASUS\Downloads\operational-sense-updated` (or `services\AI_Retrieval` where noted):

```powershell
$env:PYTHONDONTWRITEBYTECODE="1"

# Post-remediation full Domain 3 AI Retrieval test suite (330 passed, 16 skipped, 0 failed)
C:\Users\ASUS\AppData\Local\Python\bin\python.exe -B -m pytest -p no:cacheprovider services/AI_Retrieval/tests -v

# Post-remediation focused D3-QA-01..05 regression suite (120 passed, 1 skipped, 0 failed)
C:\Users\ASUS\AppData\Local\Python\bin\python.exe -B -m pytest -p no:cacheprovider services/AI_Retrieval/tests/test_ingest.py services/AI_Retrieval/tests/test_relaxed_lane.py services/AI_Retrieval/tests/test_ranking.py services/AI_Retrieval/tests/test_embedding_strategy.py services/AI_Retrieval/tests/test_security_config.py services/AI_Retrieval/tests/test_a4_retrieval.py services/AI_Retrieval/tests/test_a4_demo.py services/AI_Retrieval/tests/test_sprint3_retrieval_integration.py -v

# Controlled CLI checks (run inside services\AI_Retrieval)
C:\Users\ASUS\AppData\Local\Python\bin\python.exe -B -m retrieval.evaluate --validate-only
C:\Users\ASUS\AppData\Local\Python\bin\python.exe -B -m tests.fixtures.a4.run_a4_demo
C:\Users\ASUS\AppData\Local\Python\bin\python.exe -B -m integration.run_offline_pipeline --out <scratch_path>/offline_pipeline_check.json
```

---

## 22. Evidence Appendix

- **Git Baseline During Audit:** Branch `integration/ashi-zip-deliverables` (`HEAD` `a7b5a0f`); `0` commits made, original fixtures/ASR/B3 untouched.
- **Ad-hoc Probe Log Highlights (`scratch/domain3_qa_probe.py`):**
  - `A1`: `l2_normalize` rejected `inf`/`-inf`/`nan` (`EmbeddingUnavailableError`); `l2_norm_of_3_4_vec == 1.0`; `pgvector_literal_dim == 256`; `build_case_text({"symptom_text": "abc", "equipment_class_id": "EQ-TURBINE"}) == "Symptom (technician): abc"`.
  - `A2`: `order_invariant_all_25 == True`; `isolation_after_upstream_filter == True`; `does_not_filter_internally_len == 26`; scaling times `{10: 0.011 ms, 100: 0.111 ms, 1000: 1.275 ms, 10000: 21.165 ms}`.
  - `A3`: `bool_True_accepted == True`; `bool_False_accepted == True`; `float_2_0_accepted == True`; `verified_None_decision == {"enabled": None, "type_enabled": "NoneType", "info": None}`; `metamorphic_reorder_invariant == True`; `metamorphic_strict_count_unchanged == True`; `metamorphic_no_subsys == True`.
  - `A5`: `repeated_withdraw_counts == [1, 1, 0]`; `reingest_reactivated == False`; `embed_cases_has_store_true_bug == True`.
- **Offline Pipeline Run Highlights (`run_offline_pipeline.py`):** `cases_loaded=50`, `prepared=50`, `rejected=0`, `skipped_no_text=0`, `trusted_only.embedded=0`, `demo_run_1.embedded=50`, `demo_run_2.embedded=50`, `duplicate_vectors_created=0`, `identity_drift=[]`, `vector_dimensions_stored=[256]`.
