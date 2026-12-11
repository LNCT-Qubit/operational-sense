# A2 — Domain 2 Integration & Contract Confirmation Request

**From:** Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval, A2 Workstream)  
**To:** Domain 2 — Backend & API (Vanshraj Singh Rathore, Vanshraj Singh Chouhan, Vishwajeet Singh)  
**CC:** Domain 3 (Udit Raghuwanshi, Ashi Jain), Domain 4, Domain 5, Domain 6  
**Date:** 2026-12-09  
**Module Scope:** `S3-03` (Retrieval Contract), `S3-04` (Strict Retrieval — Domain 3 ranking share), `S3-05` (Relaxed / Context Lane), `S3-06` (Citation / Evidence Response)  
**Status:** Requesting written confirmation; **no Domain 2 files modified**.

---

## Context (Observed Current Repository State)

- **Domain 3 standalone ranking helper is implemented and unit-tested (provisional):**
  - `services/AI_Retrieval/retrieval/ranking.py` (`rank_eligible_candidates(candidates)`) orders an already-eligible candidate sequence by `similarity` descending with deterministic `case_reference` ascending tie-breaking, preserves all original keys/metadata/exact scores, does **no** eligibility filtering, and does **no** `TOP_K` slicing (`11/11` unit tests pass in `tests/test_ranking.py`).
- **Python search & PostgreSQL repository already rank in SQL:**
  - `PostgresRepository.search()` (`services/AI_Retrieval/retrieval/repository.py:136-181`) computes `1 - (h.embedding <=> %(q)s::vector) AS similarity`, sorts via `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference LIMIT %(limit)s`, and returns `17` fixed column keys.
  - `search_similar_cases()` (`services/AI_Retrieval/retrieval/search.py:80-162`) preserves repository order, rounds `similarity` (`round(similarity, 6)`), slices `[:TOP_K]` (`TOP_K = 3`), and assigns 1-based `rank`.
- **Node.js/TypeScript backend search module does not exist yet:**
  - `services/backend/src/modules/search/` contains only `.gitkeep`, and `services/backend/src/app.ts` has no `/api/v1/search` route.
  - An existing Node-to-Python HTTP bridge pattern exists in `services/backend/src/modules/transcription/transcription.client.ts` (`fetch` JSON over HTTP with `X-Internal-Token` and timeout) targeting `services/ai-engine/app/transcription/server.py`.

Prior questions raised in `docs/sprint-3/A2_DOMAIN2_INTEGRATION_CLARIFICATIONS.md` remain unanswered. Please confirm the **8 items below** so Domain 2 ↔ Domain 3 integration can be wired cleanly without duplication.

---

## Confirmation Checklist (8 Decisions Needed from Domain 2)

### 1. Whether Domain 2 Will Call `rank_eligible_candidates()`
- Will Domain 2 invoke `retrieval.ranking.rank_eligible_candidates(candidates)` in the strict retrieval runtime path, **or** rely exclusively on PostgreSQL `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference LIMIT %(limit)s` in SQL and keep `rank_eligible_candidates()` for Python-side/in-memory/cross-lane ranking?

### 2. Exact Call Location
- If `rank_eligible_candidates()` is used in runtime retrieval, please confirm the exact call site:
  - inside `services/AI_Retrieval/retrieval/search.py` (`search_similar_cases()`),
  - inside a new Python HTTP search endpoint/service called by `services/backend`, or
  - elsewhere in Domain 2's orchestration layer.

### 3. Candidate Input Structure
- `rank_eligible_candidates(candidates)` currently accepts `Sequence[Mapping[str, Any]]` where each mapping must contain:
  - `case_id` (`uuid.UUID | str`, non-empty)
  - `case_reference` (`str`, non-empty)
  - `similarity` (finite `int | float | Decimal | numbers.Real`; rejects `None`, `bool`, `str`, `bytes`, `NaN`, `±Inf`)
- Does this match the exact row dictionary/object shape produced by Domain 2's SQL query / `PostgresRepository.search()` (`17` keys, without re-sending 384-d `embedding` vectors), or are additional required fields/types (e.g. dataclass support, `equipment_model_id` handling) expected?

### 4. Whether PostgreSQL SQL Ordering Remains Authoritative
- Confirm whether `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference` in PostgreSQL remains the authoritative production ordering (with unrounded cosine distance), and confirm how tie-breaking should handle unrounded float similarity vs `round(similarity, 6)` in `search.py:121`.

### 5. Whether Ranking Happens Before or After `TOP_K` Selection
- Confirm the execution sequence:
  - Currently `PostgresRepository.search()` applies `LIMIT %(limit)s` (`<= 3`) inside SQL, meaning Python never receives candidates beyond rank 3.
  - If Python `rank_eligible_candidates()` is expected to perform final strict ordering before Domain 2 slices `[:3]`, confirm whether SQL `LIMIT` is removed/enlarged for the eligible candidate fetch or stays `LIMIT 3` in SQL.
  - Confirm that eligibility filtering (`organization_id`, `VERIFIED`, `eligible`, non-`REVOKED`, `c.deleted_at IS NULL`, exact `equipment_class_id`, exact `subsystem_id`) always runs **before** any ranking/truncation.

### 6. Node-to-Python Runtime Integration Contract
- Confirm how `services/backend` (`Express` + `TypeScript` + `pg` with `withTenant`) will connect to `services/AI_Retrieval` at runtime:
  - **Option A1 (`/search` HTTP service in Python):** Node passes authenticated user context / validated request (`organization_id`, query, equipment filters) to a Python HTTP service (following the `X-Internal-Token` pattern in `transcription.client.ts`).
  - **Option A2 (`/embed` HTTP service in Python):** Python exposes `POST /embed` returning the 384-d L2-normalized query vector from `EmbeddingService.embed_query()`, while `services/backend` runs the SQL query directly via `withTenant` (`pg`).
  - **Option B (Subprocess):** Node invokes a Python CLI (`search_cases.py --json`) per request (note cold-start penalty for `intfloat/multilingual-e5-small`).
- Please specify expected endpoint path(s), HTTP request/response JSON schema, auth header, timeout, and error codes.

### 7. Strict and Relaxed Retrieval Response Structure
- Confirm the exact frozen response JSON contract (`S3-03` / `S3-05` / `S3-06`) returned by Domain 2's API (`services/backend/src/modules/search/`):
  - Separate arrays for `strict_results` (0–3 items, never padded) and `relaxed_results` (labelled `"Relaxed — informational context"`, triggered only when `strict_results.length < 3`, excluding strict `case_id`s)?
  - Explicit top-level status/warnings/notices (e.g., zero-strict state, missing-subsystem behavior, missing-equipment warning `"Equipment not confirmed: results may be less relevant."`, `resemblance, not diagnostic confidence` wording)?
  - Citation DTO fields required per result (`S3-06`), including propagation of `equipment_model_id` / `"Model not recorded"` / `"Different model"` (note: `retrieval/search.py` `SearchResult` currently drops `equipment_model_id` selected by `PostgresRepository.search()`).

### 8. How `similarity` and `rank` Are Returned
- Note current contract gap between modules:
  - `rank_eligible_candidates()` intentionally preserves the input `similarity` value unchanged and returns an ordered list without injecting a `rank` key.
  - `search_similar_cases()` (`retrieval/search.py:119-139`) rounds `similarity` to `6` decimals (`round(similarity, 6)`) and sets 1-based `rank = 1..N`.
- Please confirm:
  1. Should the API/service response return `rank` (`1..N` per lane), or compute it in Domain 2's DTO mapper?
  2. What precision/type should `similarity` have in JSON (`float` unrounded vs `round(..., 6)`), and does Domain 2 require any helper flag/metadata indicating similarity means resemblance rather than diagnostic confidence?

---

## Reference Documents
- `docs/sprint-3/A2_RANKING_CONTRACT.md`
- `docs/sprint-3/A2_DOMAIN2_INTEGRATION_CLARIFICATIONS.md`
- `docs/sprint-3/A2_IMPLEMENTATION_REPORT.md`
- `services/AI_Retrieval/retrieval/ranking.py`
- `services/AI_Retrieval/retrieval/search.py`
- `services/AI_Retrieval/retrieval/repository.py`
