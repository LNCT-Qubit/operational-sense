# A2 — Semantic Ranking Contract & Retrieval Integration Boundary

**Workstream:** Sprint 3 — Domain 3 (AI & Intelligent Retrieval) ↔ Domain 2 (Backend & API)  
**Related Modules:** S3-03 (Retrieval Contract), S3-04 (Strict Retrieval), S3-05 (Relaxed / Context Lane), S3-12 (Revocation Propagation)  
**Status:** Validation pass complete; proposed minimal contract for Domain 2 confirmation (no A2 code changes made).

---

## 1. Domain Ownership Boundary

Preserving Section 4.3 of the Sprint 3 allocation and Phase 1 architectural rules:

| Responsibility | Owner | Notes |
|---|---|---|
| Retrieval HTTP endpoints, auth, server-derived `organization_id`, request validation | **Domain 2** | `services/backend/src/modules/search/` (currently `.gitkeep`) |
| Candidate eligibility filtering (`VERIFIED`, `eligible`, non-`REVOKED`, `deleted_at IS NULL`, exact class, exact subsystem) | **Domain 2** (+ **Domain 5** RLS/indexes) | Must execute before ranking; Domain 3 also keeps `eligibility.py` defense-in-depth check |
| Strict top-3 orchestration (`limit <= 3`, never pad) & lane orchestration (strict vs relaxed) | **Domain 2** | Domain 2 invokes Domain 3 ranking only on the already-eligible candidate set |
| Semantic ranking, similarity interpretation (`resemblance, not diagnostic confidence`), tie-breaking | **Domain 3** | Reuses existing `intfloat/multilingual-e5-small` (384-d) / `1 - (h.embedding <=> q)` similarity |
| Relaxed/context-lane policy (when strict `< 3`, missing subsystem/equipment wording, weak-match wording) | **Domain 3** | Exposed through Domain 2 API; never merged into strict results |
| Revocation transition, reason, audit trail | **Domain 4** (+ **Domain 5** schema/RLS) | `VERIFIED -> REVOKED` in backend lifecycle |
| Revocation exclusion across ranking, index, cache, and stored-vector paths | **Domain 3** | Audited in Section 7 below |

**Explicit non-duplication rules:** Domain 3's ranking interface must **not** duplicate retrieval endpoints, query embedding (`EmbeddingService.embed_query`), SQL candidate retrieval, eligibility filtering, strict top-3 slicing, or existing cosine similarity calculations when scores are already provided by pgvector.

---

## 2. Actual Current Retrieval Flow (Code Trace)

1. **Entry point:** `services/AI_Retrieval/retrieval/search_cases.py:main()` -> calls `search_similar_cases()` (`retrieval/search.py:80`). (`services/backend` has no search route yet.)
2. **Query validation:** `validate_query(query, service.settings.max_query_chars)` (`retrieval/embedder.py:166`) collapses whitespace, rejects non-string/blank/`> 2000` chars.
3. **Query embedding:** `EmbeddingService.embed_query(cleaned)` (`retrieval/embedder.py:161`) prepends `"query: "` (`DEFAULT_QUERY_PREFIX`), calls `SentenceTransformerBackend.encode()` (`intfloat/multilingual-e5-small`), validates length `384`, and L2-normalizes (`l2_normalize()`).
4. **Candidate fetch + eligibility + similarity + sort + limit (currently coupled in SQL):**
   - `PostgresRepository.search()` (`retrieval/repository.py:136-181`) runs inside `tenant_connection()` (`retrieval/db.py:32`, `set_config('app.current_org_id', ..., true)`):
     - Enforces `h.embedding IS NOT NULL`, `h.status = c.case_status`, `eligibility.sql_condition("c", include_demo)`, `h.embedding_model = %(emb_model)s`, plus optional metadata filters (`equipment_class_id`, `subsystem_id`, `equipment_model_id`, `is_synthetic`, `taxonomy_code`, `failure_mode_id`).
     - Computes `1 - (h.embedding <=> %(q)s::vector) AS similarity`.
     - Sorts and limits in SQL: `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference LIMIT %(limit)s`.
   - `InMemoryRepository.search()` (`tests/fakes.py:135-167`) computes dot product `sum(a * b for a, b in zip(q, h["embedding"]))`, sorts `hits.sort(key=lambda r: (-r["similarity"], r["case_reference"]))`, and returns `hits[:limit]`.
5. **Post-fetch safety net & packaging (`retrieval/search.py:110-156`):**
   - Re-checks `eligibility.evidence_level(row.get("case_status"), row.get("retrieval_eligibility"), include_demo=include_demo)`.
   - Applies optional `min_similarity` (`None` by default).
   - Builds `SearchResult`, slices `results[:TOP_K]`, assigns `rank = 1..N`, withholds `historical_suspected_cause` / `historical_action_text` / `diagnostic_steps` unless `TRUSTED`.
   - Calls `repo.fetch_steps()` only for `TRUSTED` results if `include_steps=True`.

---

## 3. Does Existing Code Already Perform Ranking?

**Yes — partially inside the repository layer, and with no standalone Domain 3 ranking function yet.**

- `PostgresRepository.search()` (`retrieval/repository.py:171,174`) already computes cosine similarity (`1 - (h.embedding <=> %(q)s::vector)`) and sorts by similarity descending (`h.embedding <=> %(q)s::vector` ascending) with `c.case_reference` ascending as tie-break, and applies `LIMIT %(limit)s`.
- `InMemoryRepository.search()` (`tests/fakes.py:164-167`) already computes unit-vector dot-product similarity and sorts via `key=lambda r: (-r["similarity"], r["case_reference"])` before slicing `hits[:limit]`.
- `search_similar_cases()` (`retrieval/search.py:110-140`) does **not** re-sort rows; it preserves repository order, filters `min_similarity`, slices `results[:TOP_K]`, and numbers `rank = 1..N`.

**Whether a new helper is genuinely required:**
- **SQL-first retrieval (current `PostgresRepository.search()` design):** Because PostgreSQL + pgvector already calculates `1 - (h.embedding <=> %(q)s::vector) AS similarity`, sorts by `h.embedding <=> %(q)s::vector, c.case_reference`, and applies `LIMIT %(limit)s` in SQL, a separate Python sorting function over `PostgresRepository.search()`'s output is **redundant**. In that model, Domain 3's A2 deliverables are: (1) exposing the query-embedding + pgvector search path to Domain 2, (2) defining/enforcing edge-case guards (`NaN`/missing `similarity`, invalid candidate keys), and (3) delivering **S3-05** (relaxed/context lane) and **S3-12** (revocation exclusion).
- **Separated Domain 2 filter -> Domain 3 rank -> Domain 2 top-3 design:** A small, pure Python helper `rank_eligible_candidates(candidates)` adds genuine non-redundant value **only** if Domain 2 fetches an un-limited or un-sorted eligible candidate set (or merges/evaluates candidates in Python before `[:3]` truncation), and passes those candidates to Domain 3 to order deterministically without re-embedding or recomputing similarity.

**`InMemoryRepository` vs. `PostgresRepository` consistency check:**
- Ordering & tie-breaking match (`(-r["similarity"], r["case_reference"])` vs. `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference`).
- **Discrepancy 1 (`embedding_model` NULL handling):** `PostgresRepository.search()` enforces `h.embedding_model = %(emb_model)s` (excluding `NULL`), whereas `InMemoryRepository.search()` checks `h.get("embedding_model") not in (None, embedding_model)` (permitting `None`).
- **Discrepancy 2 (returned dict keys):** `PostgresRepository.search()` returns **only** the 17 explicitly selected columns, whereas `InMemoryRepository.search()` returns `dict(c, similarity=sim)` including extra keys like `organization_id`.
- **Discrepancy 3 (RLS):** `InMemoryRepository` does not enforce `organization_id` tenant isolation.

---

## 4. Candidate Structure and Observed Field Names

### 4.1 `PostgresRepository.search()` exact 17-key row dictionary (`retrieval/repository.py:167-180`)

Every key below is always present in dicts returned by `PostgresRepository.search()` (`dict(zip(names, r))`). None of `embedding`, `embedding_model`, `organization_id`, or `deleted_at` are selected in `PostgresRepository.search()`.

| Key | SQL Column / Expr (`005_cases.sql`) | Python Type | Always Present | Nullable | Producer |
|---|---|---|---|---|---|
| `case_id` | `c.case_id` (`UUID NOT NULL`) | `uuid.UUID` (psycopg) / `str` (fakes) | Yes | No | `PostgresRepository.search` / `InMemoryRepository.search` |
| `case_reference` | `c.case_reference` (`TEXT NOT NULL`) | `str` | Yes | No | `PostgresRepository.search` / `InMemoryRepository.search` |
| `case_status` | `c.case_status` (`TEXT NOT NULL`) | `str` | Yes | No | `PostgresRepository.search` / `InMemoryRepository.search` |
| `retrieval_eligibility` | `c.retrieval_eligibility` (`TEXT NOT NULL`) | `str` | Yes | No | `PostgresRepository.search` / `InMemoryRepository.search` |
| `equipment_class_id` | `c.equipment_class_id` (`TEXT NOT NULL`) | `str` | Yes | No | `PostgresRepository.search` / `InMemoryRepository.search` |
| `subsystem_id` | `c.subsystem_id` (`BIGINT`) | `int \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `subsystem_source_label` | `c.subsystem_source_label` (`TEXT`) | `str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `equipment_model_id` | `c.equipment_model_id` (`UUID`) | `uuid.UUID \| str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `component_name` | `c.component_name` (`TEXT`) | `str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `symptom_category` | `c.symptom_category` (`TEXT`) | `str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `symptom_text` | `c.symptom_text` (`TEXT NOT NULL`) | `str` | Yes | No | `PostgresRepository.search` / `InMemoryRepository.search` |
| `symptom_structured` | `c.symptom_structured` (`TEXT`) | `str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `source_reliability` | `c.source_reliability` (`TEXT`) | `str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `is_synthetic` | `c.is_synthetic` (`BOOLEAN NOT NULL`) | `bool` | Yes | No | `PostgresRepository.search` / `InMemoryRepository.search` |
| `primary_suspected_cause` | `c.primary_suspected_cause` (`TEXT`) | `str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `corrective_action_text` | `c.corrective_action_text` (`TEXT`) | `str \| None` | Yes | **Yes** | `PostgresRepository.search` / `InMemoryRepository.search` |
| `similarity` | `1 - (h.embedding <=> %(q)s::vector)` | `float` | Yes | No* | `PostgresRepository.search` (`*`guarded by `h.embedding IS NOT NULL`; could be `NaN` only if zero vector stored) / `InMemoryRepository.search` |

### 4.2 Output `SearchResult` dataclass (`retrieval/search.py:40-63`)
Fields: `rank: int`, `case_id: str`, `case_reference: str`, `similarity: float`, `evidence_level: str`, `case_status: str`, `retrieval_eligibility: str`, `equipment_class_id: Optional[str]`, `subsystem_id: Optional[int]`, `subsystem_source_label: Optional[str]`, `component_name: Optional[str]`, `symptom_category: Optional[str]`, `symptom_text: Optional[str]`, `symptom_structured: Optional[str]`, `source_reliability: Optional[str]`, `is_synthetic: Optional[bool]`, `historical_suspected_cause: Optional[str] = None`, `historical_action_text: Optional[str] = None`, `diagnostic_steps: list`, `missing_metadata: list`, `details_withheld_reason: Optional[str] = None`.

### 4.3 Query Embedding Representation
- `EmbeddingService.embed_query(cleaned)` returns `list[float]` of length `384` (configured `OPSENSE_EMBEDDING_DIM`), L2-normalized to unit length, serialized via `to_pgvector_literal()` (`"[0.1,0.2,...]"`).

---

## 5. Proposed Minimal A2 Input / Output Contract

Because `PostgresRepository.search()` already computes `similarity` in pgvector (`1 - (h.embedding <=> q)`) and does **not** select stored 384-d vectors, a `RankingContext` wrapper (`query_text`, `embedding_model`, `query_vector`, `expected_dimension`) is **unnecessary abstraction**: none of those fields are needed to order candidates that already carry `similarity` and were already filtered by `embedding_model` in SQL.

### 5.1 Proposed Minimal Python Signature (if a standalone Python ranker is used)

```python
from typing import Any, Mapping, Sequence

def rank_eligible_candidates(
    candidates: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    ...
```

### 5.2 Contract Semantics
- **Input (`candidates`):** Sequence of already-eligible candidate mappings produced by `PostgresRepository.search()` / `InMemoryRepository.search()` (or Domain 2 SQL), where each candidate **must** provide:
  - `case_id` (`uuid.UUID | str`, non-empty, non-null)
  - `case_reference` (`str`, non-empty, non-null)
  - `similarity` (`float | int`, finite—not `bool`, `None`, `NaN`, or `Inf`)
  - All other repository metadata keys (`case_status`, `retrieval_eligibility`, `equipment_class_id`, `subsystem_id`, `subsystem_source_label`, `equipment_model_id`, `component_name`, `symptom_category`, `symptom_text`, `symptom_structured`, `source_reliability`, `is_synthetic`, `primary_suspected_cause`, `corrective_action_text`) are optional to the ranker itself and preserved unchanged.
- **Output:**
  - New `list[dict[str, Any]]` containing shallow copies (or original dicts) of all input candidates, preserving every ID and metadata field, ordered deterministically by:
    1. `similarity` **descending** (`-float(candidate["similarity"])`),
    2. `case_reference` **ascending** (`candidate["case_reference"]`).
  - *(Note: If Domain 2 chooses SQL-first ranking in `PostgresRepository.search()`, this Python function is only needed for in-memory/cross-lane ranking or testing, not as an extra post-SQL pass.)*
- **What this contract does NOT do:**
  - Does **not** accept or recompute query/candidate embeddings (no `query_vector` or `RankingContext` needed).
  - Does **not** re-compute cosine similarity when `similarity` is already present.
  - Does **not** apply `TOP_K = 3` truncation (Domain 2 owns strict top-3 slicing).
  - Does **not** filter eligibility, tenant, class, subsystem, or apply an invented similarity cutoff.

---

## 6. Edge-Case Investigation

| Edge Case | Observed Current Behavior | Proposed / Unresolved Contract Behavior |
|---|---|---|
| **0 eligible candidates** (`[]`) | `search_similar_cases` returns `SearchResponse(status="NO_RESULTS", results=[], ...)` with warning | Return `[]` immediately; never error or pad. |
| **1 eligible candidate** | Returns 1 `SearchResult` (`rank=1`) | Return `[candidate]` preserving all fields. |
| **2 eligible candidates** | Returns 2 `SearchResult`s (`rank=1, 2`) | Return 2 candidates sorted; never pad. |
| **3 or more eligible candidates** | `PostgresRepository.search` limits in SQL (`LIMIT 3`); `search_similar_cases` also slices `[:TOP_K]` | `rank_eligible_candidates` returns **all** `N >= 3` candidates sorted; Domain 2 applies `[:3]` strict truncation. |
| **Equal similarity scores** | SQL `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference`; `InMemoryRepository` `(-r["similarity"], r["case_reference"])` | Deterministic tie-break by `case_reference` ascending. *(Note: `search.py:121` rounds `similarity` to 6 decimals for display; ranking must compare unrounded `float` similarity unless Domain 2 specifies rounded comparison.)* |
| **Missing `similarity` score** | `search.py:116` raises `KeyError` / `TypeError` on `float(row["similarity"])` | **Unresolved decision:** Raise explicit `RankingInputError` (fail closed) vs compute from `embedding` + `context.query_vector` if both exist vs skip invalid row. Never default missing similarity to `0.0` silently. |
| **Missing or invalid vectors** (if vector mode used) | `embedder.l2_normalize()` raises `EmbeddingUnavailableError` on all-zero or non-finite | Fail closed with explicit error if vector mode is active and vector is `None`/non-sequence/zero-norm. |
| **Incorrect vector dimensions** | `embedder._encode()` & `ingest.check_dimension_matches_database()` raise `DimensionMismatchError` | Reject with explicit dimension error (`len(vec) != context.expected_dimension`). |
| **NaN or infinite similarity/vector values** | `l2_normalize` rejects `not math.isfinite(x)`; `PostgresRepository` does not guard `NaN` in `similarity` | Reject `math.isnan(sim)` or `math.isinf(sim)` explicitly (`RankingInputError` / fail closed), because Python `sort` with `NaN` breaks total ordering silently! |
| **Invalid candidate records** (e.g. not a `Mapping`, missing `case_id` or `case_reference`) | `search.py:120` raises `KeyError` on `case_id`; `case_reference` uses `.get()` returning `None` (which breaks string sorting!) | Validate required keys (`case_id`, non-empty `str` `case_reference`) and raise explicit error rather than failing mid-sort on `None < str`. |
| **Duplicate `case_reference` values** | In PostgreSQL, `CONSTRAINT uq_case_reference UNIQUE (organization_id, case_reference)` (`005_cases.sql:85`) prevents duplicates within one tenant. `historical_case` PK is `case_id`. | Cannot occur in a single-tenant DB query, but possible in synthetic/in-memory inputs. **Unresolved decision:** Reject duplicate `(case_id)` / `(case_reference)` with error vs deterministic tertiary tie-break on `str(case_id)` ascending. |

---

## 7. Eligibility & Revocation Boundary Audit

| Exclusion Requirement | Current Owner & Mechanism | Verified Enforcement & Gaps |
|---|---|---|
| **DRAFT and SUBMITTED cases** | Domain 2/5 SQL (`eligibility.sql_condition`) + Python net (`eligibility.evidence_level`) | Enforced when `include_demo=False` (`VERIFIED` + `eligible` only). |
| **REVOKED cases** | Domain 4 transition -> Domain 5 schema (`case_status = 'REVOKED'`) -> Domain 3 `eligibility.py` & `repository.py` | **Enforced in `PostgresRepository.search`** via `c.case_status IN ('VERIFIED') AND h.status = c.case_status`. **GAP 1:** `services/backend/src/modules/cases/case.repository.ts` (`patchCase` / `softDeleteCase`) updates `operational_case` only and does **not** update `historical_case.status` or clear `historical_case.embedding`. **GAP 2:** `PostgresRepository.search` does not filter `c.deleted_at IS NULL` (column from root migration `012`). **GAP 3:** Any future cache, index, or relaxed-lane query reading `historical_case` without joining `operational_case` or running `withdraw_ineligible()` would see stale `status = 'VERIFIED'`. |
| **Wrong-tenant cases** | Domain 5 RLS (`007_row_level_security.sql`, `FORCE ROW LEVEL SECURITY`, `app.current_org_id`) + `opsense_app` `NOSUPERUSER NOBYPASSRLS` | Enforced in DB when connected as `opsense_app` via `tenant_connection()` / `withTenant()`. **Gap:** `InMemoryRepository` has no multi-tenant isolation test; `PostgresRepository` live RLS was not executed in this environment. |
| **Wrong equipment classes** | Domain 2/5 `WHERE c.equipment_class_id = %(cls)s` | Enforced when `equipment_class_id` is passed; optional in `Group_3` CLI today, **required** for Sprint 3 strict retrieval (S3-04). |
| **Wrong / NULL subsystems** | Domain 2/5 `WHERE c.subsystem_id = %(sub)s` (SQL `=` excludes `NULL`) | Enforced when `subsystem_id` is passed; optional in `Group_3` CLI today, **required** for Sprint 3 strict retrieval (S3-04). |
| **Missing embeddings** | Domain 3/5 `WHERE h.embedding IS NOT NULL` | Enforced in `PostgresRepository.search()` and `InMemoryRepository.search()`. |
| **Stale / model-mismatched records** | Domain 3 `008_embedding_metadata.sql` + `h.embedding_model = %(emb_model)s` | Enforced in `Group_3` SQL **only if** `008_embedding_metadata.sql` is applied; **GAP:** root `database/migrations/` lacks `008_embedding_metadata.sql`, so running root `migrate.sh` omits `embedding_model` and breaks `PostgresRepository.search()`! Also `search()` checks `embedding_model` match, not `embedding_text_sha256` / `embedding_text_version` staleness. |

---

## 8. Unresolved Decisions Requiring Domain 2 Confirmation

1. **Runtime integration architecture (Blocking A2 implementation):** Will Domain 2 (`services/backend` Node.js/TypeScript) invoke retrieval via:
   - *(Option A)* A Python HTTP service (e.g., adding `/embed` or `/search` endpoints to `services/ai-engine`, mirroring `POST /transcribe`), OR
   - *(Option B)* Node.js querying PostgreSQL directly via `pg` (`withTenant`) and calling Python only for query embedding (`embed_query`), OR
   - *(Option C)* A Node-to-Python subprocess bridge?
2. **Ranking execution locus (`PostgresRepository.search` vs Python `rank_eligible_candidates`):** Should `PostgresRepository.search()` keep `ORDER BY h.embedding <=> q, c.case_reference LIMIT %(limit)s` (meaning DB performs ranking + limit), OR should Domain 2 fetch all eligible rows (without `LIMIT 3` in SQL) and pass them to Domain 3's ranking helper before Domain 2 slices `[:3]`?
3. **Contract payload mode:** Confirm whether Domain 2 passes precomputed `similarity: float` (recommended, zero recomputation) or expects Domain 3 to accept vectors.
4. **Migration reconciliation (`008_embedding_metadata.sql` & `012` `deleted_at`):** Confirm with Domain 2 and Domain 5 when `008_embedding_metadata.sql` is added to root `database/migrations/` (e.g., as `014_embedding_metadata.sql`) and whether `deleted_at IS NULL` + `historical_case` revocation sync will live in backend transactions or DB triggers.
5. **Edge-case policy:** Confirm behavior for missing `similarity`, `NaN`/`Inf`, duplicate `case_reference`, and whether `SearchResponse` tie-breaks use raw float similarity or 6-decimal rounded similarity.
6. **Relaxed/context-lane (S3-05) inputs:** Confirm exact request/response DTO shape for strict (`count < 3`) triggering relaxed/context lane and `equipment_model_id` match/mismatch flags (`S3-03`, `S3-06`).
