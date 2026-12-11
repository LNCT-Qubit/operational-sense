# A2 — Ranking Function Implementation Report (Ujjwal Pandey)

**Date:** 2026-12-09  
**Task:** Sprint 3 — A2 Ranking Function (Domain 3 ranking share of S3-04)  
**Interface Status:** **PROVISIONAL** (unit-tested standalone helper; awaiting Domain 2 runtime integration confirmation).

---

## 1. Task Objective & Official Acceptance Criteria

> *"Given a query and a list of eligible cases, return them ordered by similarity with the similarity value. No filtering inside the function."*

Acceptance checklist:
- [x] **Implemented:** Ranking function exists (`retrieval.ranking.rank_eligible_candidates`), hardened in Day 1 to reject numeric strings (`"0.5"`), `bytes`, `bool`, `complex`, and non-finite `Decimal`/`float`.
- [x] **Unit-tested:** `11` unit tests pass in `tests/test_ranking.py` (expanded coverage for strict numeric validation).
- [x] **Unit-tested:** Orders eligible candidates by `similarity` descending with deterministic `case_reference` ascending tie-break.
- [x] **Unit-tested:** Preserves original candidate metadata and exact `similarity` values.
- [x] **Unit-tested:** Performs zero eligibility filtering inside the function; boundary test demonstrates eligibility filtering occurs before ranking.
- [ ] **Awaiting Domain 2 confirmation / Not yet integration-tested:** End-to-end Domain 2 (`services/backend`) ↔ Domain 3 invocation and live PostgreSQL/pgvector integration.

---

## 2. Existing Architecture Discovered & Boundary Check

- **Embedding & similarity config (verified):** `intfloat/multilingual-e5-small` (384-d), prefixes `"query: "` / `"passage: "`, L2-normalized vectors, cosine similarity `1 - (h.embedding <=> %(q)s::vector)`, `TOP_K = 3`, `min_similarity = None`.
- **Existing repository ranking:**
  - `PostgresRepository.search()` (`retrieval/repository.py:166-175`) computes `1 - (h.embedding <=> %(q)s::vector) AS similarity` and sorts via `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference LIMIT %(limit)s` in PostgreSQL.
  - `InMemoryRepository.search()` (`tests/fakes.py:164-167`) computes dot product and sorts via `(-r["similarity"], r["case_reference"])` before `hits[:limit]`.
  - `search_similar_cases()` (`retrieval/search.py:80-162`) calls `repo.search(..., limit=min(limit, TOP_K))`, does not re-sort, rounds `similarity` for `SearchResult`, and assigns `rank`.
- **Domain 2 status:** `services/backend/src/modules/search/` remains empty (`.gitkeep` only), and no runtime bridge or response to `docs/sprint-3/A2_DOMAIN2_INTEGRATION_CLARIFICATIONS.md` has been recorded yet.
- **Cleanest isolated A2 location:** Adding `retrieval/ranking.py` + `RankingInputError` in `retrieval/errors.py` delivers Domain 3's pure, standalone ranking helper without altering `PostgresRepository.search()`, `search_similar_cases()`, SQL queries, eligibility rules, or Domain 2 orchestration.

---

## 3. Files Inspected & Files Modified

### Inspected
- `services/AI_Retrieval/retrieval/{search.py,repository.py,eligibility.py,embedder.py,embedding_config.py,text_builder.py,errors.py,__init__.py,evaluate.py,search_cases.py}`
- `services/AI_Retrieval/tests/{fakes.py,test_search.py,test_eligibility.py,test_repository_sql.py,test_a4_retrieval.py}`
- `services/backend/src/modules/search/.gitkeep`, `docs/sprint-3/{AI_REPOSITORY_AUDIT.md,A2_RANKING_CONTRACT.md,A2_DOMAIN2_INTEGRATION_CLARIFICATIONS.md,DEVELOPMENT_SETUP.md,PHASE_1_EXECUTION_REPORT.md}`
- `.git` absence verified (`Test-Path ".git"` -> `False`); A4 and B3 files preserved untouched.

### Created / Modified
- **Modified:** `services/AI_Retrieval/retrieval/errors.py` — added `RankingInputError(RetrievalError, ValueError)`.
- **Modified:** `services/AI_Retrieval/retrieval/errors.py` — added `RankingInputError(RetrievalError, ValueError)`.
- **Modified:** `services/AI_Retrieval/retrieval/ranking.py` — `rank_eligible_candidates(candidates)` (provisional interface; Day 1 tightened `_extract_sort_key` numeric type validation).
- **Modified:** `services/AI_Retrieval/tests/test_ranking.py` — 11 unit tests (expanded Day 1 validation assertions).
- **Updated:** `docs/sprint-3/A2_IMPLEMENTATION_REPORT.md` — this report.

*(Zero production search/repository/SQL/backend/database/B3 files were modified.)*

---

## 4. Function Signature, Contract & Examples

```python
from typing import Any, Mapping, Sequence

def rank_eligible_candidates(
    candidates: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
```

- **Input:** Sequence of already-eligible candidate mappings (e.g., `PostgresRepository.search()` rows) where each record provides:
  - `case_id` (`uuid.UUID | str`, non-empty, non-null)
  - `case_reference` (`str`, non-empty, non-null)
  - `similarity` (finite `int | float | Decimal | numbers.Real`, not `bool`, `str`, `bytes`, `bytearray`, `complex`, or `None`)
- **Output:** New `list[dict[str, Any]]` of shallow-copied dicts preserving all original keys, metadata, and exact `similarity` values, ordered by:
  1. `similarity` descending (`-float(candidate["similarity"])`)
  2. `case_reference` ascending (`str` tie-break)
  3. Original input order preserved on identical `(similarity, case_reference)` via Python's stable Timsort.
- **Invalid score / malformed input handling:** Fails closed by raising `RankingInputError` (subclass of `RetrievalError` and `ValueError`) on non-sequence `candidates` (including `None`, `str`, `bytes`, single `Mapping`), non-mapping items, missing/empty `case_id` or `case_reference`, missing/`None`/`bool`/`str`/`bytes`/`bytearray`/`complex`/non-numeric `similarity`, or `NaN`/`±Inf` (including `Decimal("NaN")` / `Decimal("±Infinity")`). Rejects string coercion such as `"0.5"` and never coerces missing/invalid scores to `0.0`.

### Day 1 Regression Update (Post Numeric Validation Fix)
- `pytest tests/test_ranking.py tests/test_a4_demo.py -v` -> `14 passed in 0.23s` (`11` in `test_ranking.py` + `3` in `test_a4_demo.py`)
- 14-file core Group 3 regression (`tests/test_search.py ... tests/test_integration.py -q`) -> `151 passed in 2.20s`
- 20 clean Group 3 test files (`tests/test_search.py` ... `tests/test_synthetic_dataset.py -q`) -> `240 passed, 1 skipped in 3.67s`
- Full Group 3 `pytest -q` -> `295 passed, 10 failed, 4 skipped in 5.28s` (2 intentional A4 cross-domain gap tests + 8 pre-existing Windows/WSL `bash.exe` / path-separator failures)
- **Example:**
  ```python
  # Input (already filtered by Domain 2 / repository):
  [
      {"case_id": "u2", "case_reference": "CASE-PUMP-010", "similarity": 0.80, "case_status": "VERIFIED"},
      {"case_id": "u1", "case_reference": "CASE-COMP-005", "similarity": 0.80, "case_status": "VERIFIED"},
      {"case_id": "u3", "case_reference": "CASE-PUMP-099", "similarity": 0.95, "case_status": "VERIFIED"},
  ]
  # Output:
  [
      {"case_id": "u3", "case_reference": "CASE-PUMP-099", "similarity": 0.95, "case_status": "VERIFIED"},
      {"case_id": "u1", "case_reference": "CASE-COMP-005", "similarity": 0.80, "case_status": "VERIFIED"},
      {"case_id": "u2", "case_reference": "CASE-PUMP-010", "similarity": 0.80, "case_status": "VERIFIED"},
  ]
  ```

---

## 5. Commands Executed & Exact Test Results

### Before Edits (Baseline)
- `pytest tests/test_search.py ... tests/test_integration.py -q` (14 existing files): **`174 passed` in `3.14s`**.

### After Edits
1. **A2 unit tests:**
   ```powershell
   Push-Location services\AI_Retrieval
   python -m pytest tests/test_ranking.py -v
   ```
   **Result:** **`11 passed` in `0.12s`** (`0` failed).
2. **Existing 14-file Group 3 regression suite:**
   **Result:** **`174 passed` in `3.05s`** (`0` failed).
3. **A4 controlled fixtures suite (`tests/test_a4_retrieval.py`):**
   **Result:** **`20 passed, 2 failed` in `0.25s`** (same 2 pre-existing unfixed gap tests: `deleted_at IS NULL` missing in `repository.py` SQL and `InMemoryRepository` ignoring `organization_id`).
4. **Full Group 3 suite (`pytest -q`):**
   **Result:** **`292 passed, 10 failed, 4 skipped` in `4.96s`**.  
   *(Zero new failures introduced: 7 pre-existing WSL `bash.exe` sandbox failures, 1 Windows path-separator bug in `test_security_config.py:39`, 2 intentional A4 gap tests, and 4 skipped due to no live PostgreSQL / no `jsonschema`.)*

---

## 6. Verification Classification, Known Limitations & Remaining Decisions

| Status | Scope |
|---|---|
| **Implemented & Unit-Tested** | `rank_eligible_candidates()` in `retrieval/ranking.py`, `RankingInputError` in `retrieval/errors.py`, 11 unit tests in `tests/test_ranking.py` |
| **Regression-Verified (Offline/Mocked)** | 174 existing Group 3 tests + 20 A4 passing tests |
| **Awaiting Domain 2 Confirmation** | Runtime bridge (`services/backend` ↔ Python), SQL `LIMIT 3` vs. Python post-filter ranking locus, strict/relaxed DTOs (`S3-03`/`S3-04`/`S3-06`) |
| **Not Yet Integration / Production-Validated** | Live PostgreSQL + pgvector execution, real `intfloat/multilingual-e5-small` inference, Node.js ↔ Python `/api/v1/search` call |

**Known cross-domain defects documented (outside A2 scope, not fixed here):**
- `PostgresRepository.search()` does not filter `c.deleted_at IS NULL` (Domain 2/3/5 — root migration `012`).
- Root `database/migrations/` lacks `008_embedding_metadata.sql` (Domain 2/5).
- `services/backend/src/modules/cases/case.repository.ts` does not sync `historical_case.status` on revoke/soft-delete (Domain 2/4/5 — S3-12).
- `SearchResult` (`retrieval/search.py`) drops `equipment_model_id` (Domain 2/3 — S3-06).
