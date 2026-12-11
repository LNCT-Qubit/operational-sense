# A2 — Domain 2 & Cross-Domain Integration Clarifications (Sprint 3)

**From:** Domain 3 (AI & Intelligent Retrieval — A2 Workstream)  
**To:** Domain 2 (Backend & API), Domain 4 (Lifecycle & Safety), Domain 5 (Database, RBAC & Tenant Security)  
**Date:** 2026-12-09  
**Purpose:** Freeze only the technical decisions required before implementing A2 code (`S3-03`, `S3-04`, `S3-05`, `S3-12`). No application code has been changed yet.

---

## 1. Node.js/TypeScript to Python Runtime Integration (`S3-01` / `S3-03`)

- **What exists currently:**
  - `services/backend/` is Node.js + Express + TypeScript (`pg` pool via `withTenant`). `services/backend/src/modules/search/` contains only `.gitkeep`, and `services/backend/src/app.ts` has no `/api/v1/search` route.
  - `services/AI_Retrieval/retrieval/` is a standalone Python package (`EmbeddingService` using `intfloat/multilingual-e5-small` + `PostgresRepository` using `psycopg`), runnable only via CLI (`python -m retrieval.search_cases`).
  - `services/ai-engine/app/transcription/server.py` already establishes a working HTTP bridge pattern (`ThreadingHTTPServer` on `127.0.0.1:8000` with `X-Internal-Token`), called by `services/backend/src/modules/transcription/transcription.client.ts`.
- **Decision needed:** How will `services/backend` invoke Python retrieval/embedding at runtime?
  - *Option A:* Extend the Python HTTP service pattern (e.g., `/embed` endpoint returning 384-d L2-normalized query vectors to `services/backend`, or `/search` endpoint called by `services/backend`).
  - *Option B:* Spawn Python as a subprocess per request from `services/backend`.
- **Why it matters:** Loading `sentence-transformers` (`intfloat/multilingual-e5-small`) per request in a subprocess is slow; an HTTP service keeps the model cached in memory (just like `WhisperProvider` in `services/ai-engine`). Also, Domain 2 owns server-derived `organization_id` (`withTenant`) and HTTP response DTOs.
- **Recommended option:** **Option A (HTTP bridge):** Keep a single long-lived Python process serving query embeddings (`POST /embed` -> `384`-d unit vector via `EmbeddingService.embed_query`), while **Domain 2** executes the tenant-scoped SQL eligibility query via `withTenant` in `services/backend` (`pg`), OR delegates the DB retrieval query to `AI_Retrieval` only if Domain 2 prefers a `/search` endpoint.
- **Must not duplicate:** Do not create a second embedding model/pipeline in Node.js, and do not re-implement auth/JWT/tenant derivation in Python.

---

## 2. Ranking Location & SQL `LIMIT 3` (`S3-04`)

- **What exists currently:**
  - `PostgresRepository.search()` (`services/AI_Retrieval/retrieval/repository.py:171,174`) already computes `1 - (h.embedding <=> %(q)s::vector) AS similarity` and sorts + truncates in SQL:
    `ORDER BY h.embedding <=> %(q)s::vector, c.case_reference LIMIT %(limit)s` (where `search.py` caps `limit <= 3`).
  - `search_similar_cases()` (`retrieval/search.py:110-140`) performs **no** sorting—it relies on SQL ordering.
- **Decision needed:** Should ranking stay inside PostgreSQL (`ORDER BY h.embedding <=> $q, c.case_reference`), or should Domain 2 fetch all eligible rows (without SQL `LIMIT 3`) and call a Python Domain 3 ranking function before slicing `[:3]`?
- **Why it matters:** As long as `PostgresRepository.search()` keeps `ORDER BY ... LIMIT 3` in SQL, Domain 3's Python layer never sees candidates beyond rank 3, and adding a Python sort after SQL `ORDER BY` is pure duplication. Conversely, if Domain 2 passes an un-ordered eligible candidate list to Domain 3, SQL `LIMIT` must be removed/deferred until after Domain 3 ranks them.
- **Recommended option:**
  - Keep similarity calculation and `(similarity DESC, case_reference ASC)` ordering in **PostgreSQL + pgvector** for production query speed, **and** move/confirm `LIMIT 3` ownership clearly in Domain 2's strict retrieval service (or pass `limit` from Domain 2).
  - Use a small Python helper `rank_eligible_candidates(candidates)` **only** for in-memory/mock tests (`InMemoryRepository`) or any Python-side cross-lane/post-filter step where SQL did not already sort and limit.
- **Must not duplicate:** Do not compute cosine similarity or sort twice on the same query path.

---

## 3. Candidate Input / Output Contract (`S3-03` / `S3-04`)

- **What exists currently:**
  - `PostgresRepository.search()` returns a `list[dict]` with **17 exact keys**: `case_id`, `case_reference`, `case_status`, `retrieval_eligibility`, `equipment_class_id`, `subsystem_id`, `subsystem_source_label`, `equipment_model_id`, `component_name`, `symptom_category`, `symptom_text`, `symptom_structured`, `source_reliability`, `is_synthetic`, `primary_suspected_cause`, `corrective_action_text`, `similarity`. It does **not** select `embedding` vectors.
- **Decision needed:** If Domain 2 invokes a Domain 3 ranking function over eligible candidates, confirm the minimal contract:
  ```python
  def rank_eligible_candidates(candidates: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]
  ```
  requiring only `case_id`, non-empty `str` `case_reference`, and finite `float` `similarity` (no `RankingContext` wrapper, no vector re-transmission). Also confirm whether tie-breaking compares unrounded `float` similarity (current SQL behavior) or 6-decimal rounded similarity (`search.py:121` display rounding).
- **Why it matters:** Keeps the interface minimal, avoids shipping 384-float vectors across process boundaries when pgvector already computed `similarity`, and ensures deterministic edge-case behavior (`NaN`/missing `similarity` fail closed).
- **Recommended option:** Reuse precomputed `similarity` (no `RankingContext`, no vector input), compare unrounded float `similarity` descending with `case_reference` ascending, and fail closed on `None`/`NaN`/`Inf` similarity or missing `case_id`/`case_reference`.
- **Must not duplicate:** Do not re-embed queries or re-compute cosine similarity when `similarity` is already provided.

---

## 4. Eligibility & Strict Top-3 Ownership (`S3-04`)

- **What exists currently:**
  - `retrieval/eligibility.py` defines `TRUSTED = (case_status == 'VERIFIED' AND retrieval_eligibility == 'eligible')` and `DEMO_UNVERIFIED = (case_status IN ('DRAFT', 'SUBMITTED') AND retrieval_eligibility == 'demo_only_until_expert_review')`.
  - In `retrieval/search.py`, `equipment_class_id` and `subsystem_id` are optional filters (`None` allowed), and `include_demo=False` is the default.
- **Decision needed:** Confirm that Domain 2's strict retrieval endpoint (`S3-04`) will:
  1. Require confirmed `equipment_class_id` and `subsystem_id` (treating `NULL` `subsystem_id` as non-matching),
  2. Enforce `organization_id` (server-derived), `case_status = 'VERIFIED'`, `retrieval_eligibility = 'eligible'`, `deleted_at IS NULL`, and exact class + subsystem in SQL **before** ranking/top-3,
  3. Never fall back to `include_demo=True` in technician production retrieval.
- **Why it matters:** Domain 3's ranking function must not become a second eligibility gate; eligibility rules must be enforced before ranking so ineligible cases can never affect strict selection (`RET-09`).
- **Recommended option:** Domain 2 enforces all strict eligibility predicates in SQL (`WHERE`) before ranking and slices strict results to `[:3]` (never padded). Domain 3 retains `eligibility.evidence_level()` only as a read-only defense-in-depth assertion in Python if `Group_3` is called directly.
- **Must not duplicate:** Do not move eligibility filtering into the Domain 3 ranking function.

---

## 5. Database Migration Alignment (`database/` vs. `services/AI_Retrieval/database/`)

- **What exists currently:**
  - Root `database/migrations/` has `001`–`013` (`008_extraction_drafts.sql` through `013_technician_drafts_and_attachments.sql`).
  - `services/AI_Retrieval/database/migrations/008_embedding_metadata.sql` adds `embedding_model`, `embedding_dimension`, `embedding_text_sha256`, `embedding_text_version`, `embedded_at` and constraints `chk_embedding_has_provenance` / `chk_embedding_not_mock` to `historical_case`—but this migration is **not** in root `database/migrations/` (verified in `database/schema/current_schema_snapshot.sql`).
  - Meanwhile, `PostgresRepository.search()` queries `WHERE h.embedding_model = %(emb_model)s`, which **fails** against a database migrated only with root `database/scripts/migrate.sh`.
- **Decision needed (Domain 2 + Domain 5):** Confirm adding `008_embedding_metadata.sql` into the root `database/migrations/` sequence (e.g., as `014_embedding_metadata.sql`) and confirm how `historical_case` rows are populated/backfilled when a case is verified (`VERIFIED` + `eligible`).
- **Why it matters:** Without `embedding_model` provenance columns in the live schema, `PostgresRepository.search()` cannot run and mixed-model vectors cannot be prevented.
- **Recommended option:** Domain 5 promotes `008_embedding_metadata.sql` into root `database/migrations/` as an additive migration (`014_embedding_metadata.sql` with rollback note) and Domain 2/3 align on when `embed_cases` / embedding generation runs on verification.
- **Must not duplicate:** Do not maintain two diverging `migrations/` directories for the live database.

---

## 6. Revocation & Soft-Delete Propagation (`S3-12`)

- **What exists currently:**
  - `services/backend/src/modules/cases/case.repository.ts` (`patchCase` and `softDeleteCase`) updates `operational_case` only (`softDeleteCase` sets `deleted_at = NOW(), case_status = 'REVOKED'`). Neither method updates `historical_case.status` or clears `historical_case.embedding`.
  - `PostgresRepository.search()` checks `h.status = c.case_status` and `c.case_status IN ('VERIFIED')`, which blocks revoked cases **if** `operational_case` is joined—**but** `PostgresRepository.search()` does **not** filter `c.deleted_at IS NULL`.
- **Decision needed (Domain 2 + Domain 4 + Domain 5):**
  1. Should backend `patchCase` / `softDeleteCase` / Domain 4 revoke transitions update `historical_case.status = 'REVOKED'` (and/or clear `embedding = NULL`) in the same DB transaction (or via DB trigger), rather than relying solely on `withdraw_ineligible` batch runs?
  2. Confirm adding `c.deleted_at IS NULL` to every retrieval query (`strict` and `relaxed`).
- **Why it matters:** If any relaxed-lane query, index scan, or future cache reads `historical_case` without joining `operational_case`, stale `historical_case.status = 'VERIFIED'` would leak a revoked case.
- **Recommended option:** Update `historical_case.status` (or clear `embedding`) atomically in the revoke/status-change transaction (Domain 2/4/5) **and** enforce `c.case_status = 'VERIFIED' AND c.retrieval_eligibility = 'eligible' AND c.deleted_at IS NULL AND h.status = c.case_status` in all retrieval SQL queries (strict and relaxed).
- **Must not duplicate:** Do not build a separate revocation state machine inside Domain 3; Domain 4 owns the transition and audit, Domain 3 enforces exclusion across all retrieval/cache/index paths.

---

## 7. Ownership of Relaxed / Context-Lane Integration (`S3-05`)

- **What exists currently:**
  - No relaxed/context lane exists in `PostgresRepository.search()`, `search.py`, or `services/backend`. `search_similar_cases()` only supports an optional `subsystem_id` filter (`None` by default) and `include_demo=False`.
- **Decision needed (Domain 2 + Domain 3):**
  1. Confirm the exact strict vs. relaxed API response structure (`S3-03` / `S3-06`): two distinct arrays (`strict_results` up to 3, `relaxed_results` separately labelled `"Relaxed — informational context"`), triggered **only** when `len(strict_results) < 3`.
  2. Confirm the SQL query boundary: Domain 2 triggers the relaxed query when `strict_results.length < 3`, passing same `organization_id`, `VERIFIED`, `eligible`, non-`REVOKED`, `deleted_at IS NULL`, same `equipment_class_id`, and different/NULL `subsystem_id` (plus missing-equipment rules per Domain 3 policy), excluding any `case_id` already in `strict_results`.
- **Why it matters:** Keeps strict and relaxed results strictly separated, prevents relaxed hits from being padded into strict counts, and keeps lane orchestration in Domain 2 while Domain 3 owns relaxed-lane policy, wording, and ranking.
- **Recommended option:** Domain 2 orchestrates the two calls (`strict` first; `relaxed` only if `len(strict) < 3` with `case_id NOT IN strict_ids`) using the same pgvector cosine similarity + `case_reference` tie-break and Domain 3's relaxed policy/metadata flags (e.g., `model_match_status`, `"Model not recorded"`, weak-match/missing-equipment warnings).
- **Must not duplicate:** Do not merge strict and relaxed lanes into one SQL `OR` query that returns a mixed top-3 list.
