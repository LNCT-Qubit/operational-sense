# A4 — Controlled Synthetic Retrieval Fixture Design

**Date:** 2026-12-09  
**Workstream:** Sprint 3 — A4 (Synthetic Retrieval Fixtures & Demo Queries)  
**Status:** Test-only fixtures and unit/SQL tests implemented; live PostgreSQL/pgvector and real embedding inference not yet executed.

---

## 1. Why a Separate Fixture Set Is Required

- `services/AI_Retrieval/synthetic_dataset/synthetic_cases.json` holds **50 synthetic cases** (`EQ-PUMP`: 17, `EQ-MOTOR`: 17, `EQ-COMP`: 16; 350 steps), all locked at `case_status = "DRAFT"` and `retrieval_eligibility = "demo_only_until_expert_review"`. Existing regression test `test_shipped_dataset_has_zero_trusted_eligible_cases` (`tests/test_group3_final_embedding_lifecycle.py:168-171`) explicitly asserts that **zero** cases in `synthetic_cases.json` are `VERIFIED` + `eligible`.
- `services/AI_Retrieval/retrieval/evaluation/m08_eval_dataset.json` holds **17 queries** (`Q01`–`Q17`) bound to those 50 seed case references (`test_dataset_valid_against_canonical_cases` asserts `len == 17`).
- Modifying `synthetic_cases.json` or `m08_eval_dataset.json` to test strict retrieval (`include_demo=False`) would corrupt the operational/demo corpus, violate Sprint 3 governance rules (never mark the 50 synthetic cases `VERIFIED`), and fail existing corpus integrity tests.
- Therefore, A4 requires a **dedicated, test-only** fixture set isolated under `tests/`.

---

## 2. Existing Fixture & Test Conventions

- **Framework:** Python `unittest.TestCase` (runnable via both `unittest` and `pytest`) under `services/AI_Retrieval/tests/`.
- **Existing helpers reused (`tests/fakes.py`):**
  - `DIM = 256`
  - `small_settings(**overrides)`
  - `HashingBackend` (`is_mock = True`, 256-d CRC32 token hashing)
  - `InMemoryRepository(cases, column_dim=DIM)` (`ALLOWS_MOCK_VECTORS = True`)
  - `make_case(ref, symptom, *, cls="EQ-PUMP", status="VERIFIED", elig="eligible", subsystem_id=None, ...)`
- **Existing SQL test helper reused (`tests/test_repository_sql.py`):** Recording `_Conn` and `_Cursor` fakes to inspect `PostgresRepository.search()` SQL and bound parameters without a live database.

---

## 3. Fixture Directory Structure

Chosen location: `services/AI_Retrieval/tests/fixtures/a4/` (alongside `tests/test_a4_retrieval.py`), keeping all test-only fixtures inside `tests/` so `test_security_config.py` / `test_synthetic_dataset.py` remain cleanly isolated from `synthetic_dataset/` and `sample_cases/`.

| File | Purpose |
|---|---|
| `services/AI_Retrieval/tests/fixtures/a4/README.md` | Non-verification notice, separation rules, and mock vector explanation |
| `services/AI_Retrieval/tests/fixtures/a4/a4_strict_fixtures.json` | Controlled cardinality pool (`0, 1, 2, 3, 5`), tie-break pool (`4` tied cases), baseline eligible pair, and `11` exclusion scenarios |
| `services/AI_Retrieval/tests/fixtures/a4/a4_demo_queries.json` | `6` test-only demo queries across `EQ-PUMP`, `EQ-MOTOR`, `EQ-COMP` + provisional relevance label template (`PENDING_EXPERT_REVIEW`) |
| `services/AI_Retrieval/tests/test_a4_retrieval.py` | Unit + SQL verification tests exercising `search_similar_cases()`, `run_ingestion()`, and `PostgresRepository.search()` |

---

## 4. Cardinality Scenarios (`a4_strict_fixtures.json` -> `cardinality_pool`)

All cardinality fixtures target `organization_id = "11111111-1111-1111-1111-111111111111"`, `equipment_class_id = "EQ-PUMP"`, `subsystem_id = 101`, `case_status = "VERIFIED"`, `retrieval_eligibility = "eligible"`, `include_demo = False`.

| Scenario | Eligible Inputs | Expected Result |
|---|---|---|
| **A — Zero** | 0 eligible candidates | `status == "NO_RESULTS"`, `results == []`, no padding, no exception, zero-results warning emitted |
| **B — One** | 1 (`A4-CARD-001`, sim `0.91`) | `status == "OK"`, 1 result (`rank=1`), `case_id` and metadata preserved, no padding |
| **C — Two** | 2 (`0.91`, `0.84`) | `status == "OK"`, 2 results (`ranks=[1, 2]`), ordered descending, no artificial 3rd result |
| **D — Three** | 3 (`0.91`, `0.84`, `0.76`) | `status == "OK"`, 3 results (`ranks=[1, 2, 3]`), ordered descending |
| **E — Five (>3)** | 5 (`0.91`, `0.84`, `0.76`, `0.63`, `0.51`) | `status == "OK"`, exactly 3 results (`A4-CARD-001`, `002`, `003`), `004` & `005` excluded by strict `TOP_K = 3` |
| **Tie-Break** | 4 tied at `0.80` (`003, 001, 004, 002`) | Deterministic ascending `case_reference`: `["A4-TIE-001", "A4-TIE-002", "A4-TIE-003"]`; `004` truncated |

---

## 5. Exclusion Scenarios (`a4_strict_fixtures.json` -> `exclusion_scenarios`)

Each exclusion scenario pairs two valid lower-scoring eligible candidates (`A4-BASE-001` at `0.72`, `A4-BASE-002` at `0.58`) with one ineligible candidate scored at `0.96`. Expected strict result: `["A4-BASE-001", "A4-BASE-002"]` only.

| ID | Scenario | Expected Mechanism | Current Status |
|---|---|---|---|
| `EX-01-DRAFT` | `DRAFT` case (force-embedded) | `eligibility.sql_condition` + `evidence_level` (`include_demo=False`) | Enforced & passing |
| `EX-02-SUBMITTED` | `SUBMITTED` case (force-embedded) | `eligibility.sql_condition` + `evidence_level` (`include_demo=False`) | Enforced & passing |
| `EX-03-REVOKED` | `REVOKED` with `eligibility='eligible'` | `eligibility.sql_condition` + `evidence_level` | Enforced & passing |
| `EX-04-WRONG-TENANT` | `org_b` case (`VERIFIED` + `eligible`) | PostgreSQL RLS (`app.current_org_id`) in production | **Gap in `InMemoryRepository`** (ignores `organization_id`; requires live PG RLS) |
| `EX-05-WRONG-CLASS` | `EQ-MOTOR` vs `EQ-PUMP` filter | `c.equipment_class_id = %(cls)s` | Enforced & passing |
| `EX-06-WRONG-SUBSYSTEM` | `subsystem_id=102` vs `101` filter | `c.subsystem_id = %(sub)s` | Enforced & passing |
| `EX-07-MISSING-EMBEDDING` | No `historical_case` vector | `h.embedding IS NOT NULL` | Enforced & passing |
| `EX-08-STALE-STATUS` | `operational_case` `REVOKED`, `historical_case` `VERIFIED` | `h.status = c.case_status` + `eligibility.sql_condition("c")` | Enforced & passing |
| `EX-09-MODEL-MISMATCH` | Vector stored under `other-embedding-model-v0` | `h.embedding_model = %(emb_model)s` | Enforced & passing (requires migration `008` in live DB) |
| `EX-10-NULL-SUBSYSTEM` | `subsystem_id=None` vs `101` filter | `c.subsystem_id = %(sub)s` + `FILTER_NOTE` warning | Enforced & passing |
| `EX-11-SOFT-DELETED` | `deleted_at` non-null (`012_m04_erd_completion.sql`) | Should exclude `deleted_at IS NOT NULL` | **Gap in `PostgresRepository.search` & `InMemoryRepository`** |

---

## 6. Mock Embedding Strategy

- **Unit tests:** Zero real model downloads, zero network calls, zero randomness.
  - `ControlledMockBackend` (in `tests/test_a4_retrieval.py`, `is_mock = True`) implements `EmbeddingBackend` inside the existing `EmbeddingService`: query vectors map to $[1, 0, \dots, 0]$, document vectors map to $[s, \sqrt{1 - s^2}, 0, \dots, 0]$ in `256`-d space so cosine similarity equals `target_similarity` $s$ deterministically.
  - `HashingBackend` (from `tests/fakes.py`) is also run for cardinalities `0, 1, 2, 3, 5` and identical-text tie-breaking.
- **Integration tests (future):** Real `intfloat/multilingual-e5-small` (`384`-d) inference is reserved for a separate live integration suite once `sentence-transformers` and PostgreSQL + pgvector are available.

---

## 7. Relationship with Existing Synthetic Corpus & Evaluation Set

- `synthetic_cases.json` (50 `DRAFT` cases) and `m08_eval_dataset.json` (17 queries) are **untouched** and verified intact by `test_existing_synthetic_corpus_and_m08_eval_untouched`.
- `a4_demo_queries.json` provides 6 supplementary demo queries across `EQ-PUMP`, `EQ-MOTOR`, and `EQ-COMP` with a provisional relevance-label template (`query_id`, `case_reference`, `relevance_category`, `reviewer`, `rationale`, `review_status: "PENDING_EXPERT_REVIEW"`). No expert ground-truth labels are invented.

---

## 8. Runnable Offline Demo Command

A self-contained, offline demo runner executes the A4 strict cardinality (`0, 1, 2, 3, 5`), deterministic tie-break, exclusion spot-checks, and all 6 equipment demo queries using `InMemoryRepository` and mock vectors only.

### Prerequisites & Working Directory
- Run from `services/AI_Retrieval` using the project Python environment (`python` on Windows, or `python`).
- Requires no live PostgreSQL instance, network access, or HuggingFace model download.

### Commands
```bash
# Human-readable terminal walkthrough
python -m tests.fixtures.a4.run_a4_demo

# Structured JSON output (for CI inspection or piping)
python -m tests.fixtures.a4.run_a4_demo --json
```
Optional flags: `--strict-fixtures <path>`, `--demo-queries <path>`, `--corpus <path>`. Missing or malformed JSON inputs fail fast with exit code `2` and a clear stderr error message.

### Expected Output Snippet (abbreviated)
```text
========================================================================
OPERATIONAL SENSE — A4 SYNTHETIC RETRIEVAL DEMO (TEST-ONLY / MOCK)
SYNTHETIC / TEST-ONLY DEMO OUTPUT. Mock vectors and InMemoryRepository only; no production data or real DB used.
========================================================================

--- PART 1: CONTROLLED STRICT RETRIEVAL SCENARIOS (include_demo=False) ---

[CARD-0 (Zero eligible)]  query_id=A4-STRICT-QUERY  eligible_candidates=0  status=NO_RESULTS
  -> (0 eligible candidates; no placeholder or padded results returned)

[CARD-2 (Two eligible, no padding)]  query_id=A4-STRICT-QUERY  eligible_candidates=2  status=OK
  #1 A4-CARD-001  similarity=0.9100  [TRUSTED | SYNTHETIC=True]
  #2 A4-CARD-002  similarity=0.8400  [TRUSTED | SYNTHETIC=True]

[CARD-5 (Five eligible -> strict TOP_K=3)]  query_id=A4-STRICT-QUERY  eligible_candidates=5  status=OK
  #1 A4-CARD-001  similarity=0.9100  [TRUSTED | SYNTHETIC=True]
  #2 A4-CARD-002  similarity=0.8400  [TRUSTED | SYNTHETIC=True]
  #3 A4-CARD-003  similarity=0.7600  [TRUSTED | SYNTHETIC=True]
...
[EX-01-DRAFT (A4-EXCL-DRAFT @ 0.96 excluded)]  query_id=A4-STRICT-QUERY  eligible_candidates=2  status=OK
  #1 A4-BASE-001  similarity=0.7200  [TRUSTED | SYNTHETIC=True]
  #2 A4-BASE-002  similarity=0.5800  [TRUSTED | SYNTHETIC=True]

--- PART 2: A4 EQUIPMENT DEMO QUERIES (over synthetic_cases.json, read-only) ---

[A4-DQ-PUMP-01] class=EQ-PUMP  strict_eligible=0 (NO_RESULTS)  demo_status=OK
  query: Centrifugal pump showing high bearing temperature and loud cavitation noise during continuous operation.
  #1 ...  MOCK-sim=...  [DEMO_UNVERIFIED | SYNTHETIC=True | details_withheld=True]
```

### Interpretation & Known Limitations
- **Cardinality (`0, 1, 2, 3, 5`) & tie-break:** Confirms strict retrieval returns `NO_RESULTS` at `0`, exact unpadded results at `1`–`3`, caps at `TOP_K=3` at `5`, and orders equal similarities (`0.8000`) ascending by `case_reference`. Also verifies `retrieval.ranking.rank_eligible_candidates()` agrees with `search_similar_cases` ordering.
- **Exclusions (`EX-01-DRAFT`, `EX-03-REVOKED`, `EX-08-STALE-STATUS`):** A `0.96` ineligible candidate is excluded before ranking, leaving only the `0.72` and `0.58` eligible baseline cases.
- **Part 2 demo queries:** Because all 50 cases in `synthetic_cases.json` are `DRAFT`, `strict` mode returns `0` results (`NO_RESULTS`) while `demo` mode returns up to 3 `DEMO_UNVERIFIED` results with `details_withheld=True`.
- **Limitations:** Uses `_DeterministicAngleBackend` / `HashingBackend` and `InMemoryRepository` (cannot verify live SQL execution, `deleted_at IS NULL`, or cross-tenant isolation until Domain 2/5 fixes are applied and live PostgreSQL is available).
