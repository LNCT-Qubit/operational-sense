# Sprint 4 — WS-08 & WS-13 AI Embedding Ingestion, Consistency & Provenance Documentation

**Owner:** Udit Raghuwanshi (Domain 3 — AI & Intelligent Retrieval)  
**Date:** 2026-12-22  
**Branch:** `Sprint-4-Ai-Retrival`

---

## 1. Udit's Sprint 4 Task Status Summary

| Unit | Description | Status | Evidence / Deliverable |
|---|---|---|---|
| **WS-01** | Baseline reproduction & defect register | **Completed** | [WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md](./WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md) |
| **8.1** | Embedding pipeline status (`--dry-run`, mock/real check, eligible count) | **Blocked on WS-03 DB** *(Tooling ready)* | `--dry-run` failed at env check (code 2); `retrieval/provenance_report.py` built and tested |
| **8.2** | Embedding model decision recorded | **Completed** | Approved `intfloat/multilingual-e5-small` (384-d) recorded as `ADR-AI-001` in `docs/08-agile-and-delivery/decision-log.md`, `docs/05-ai-and-retrieval/embedding-strategy.md`, `services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md`, `embedding_config.yaml`, `retrieval/embedding_config.py`, `.env.example` |
| **8.7** | Query & document consistency checks & tests | **Completed (Offline)** | `services/AI_Retrieval/retrieval/consistency.py`, `tests/test_ws08_consistency.py`, `search_similar_cases` DB-dimension guard |
| **8.8** | Retrieval eligibility & tenant isolation tests | **Completed (Offline)** | `tests/test_ws08_eligibility.py`, `PostgresRepository.withdraw_ineligible()` soft-delete + `embedded_at` fix, Python defense-in-depth checks |
| **8.5** | Missing & incompatible vector checks & tests | **Completed (Offline)** | `tests/test_ws08_incompatible_vectors.py`, `embedding_dimension` + `vector_dims()` filtering in `PostgresRepository.search()` and `InMemoryRepository.search()` |
| **8.4** | Ingest real embeddings for eligible cases | **Pending WS-03 DB + `sentence-transformers`** | Runbook in Section 3 below |
| **8.6** | Embedding provenance report | **Tooling Complete / Live Pending 8.4** | `services/AI_Retrieval/retrieval/provenance_report.py`, `tests/test_ws08_provenance_report.py`, [WS08_EMBEDDING_PROVENANCE_REPORT.md](./WS08_EMBEDDING_PROVENANCE_REPORT.md) (`NOT_RUN`) |
| **WS-13** | AI section of documentation | **Drafted for WS-08** *(Final update after 8.4/8.6 live run)* | This document + updated `embedding-strategy.md` & `EMBEDDING_STRATEGY.md` |

---

## 2. Hardening Implemented in `services/AI_Retrieval/`

1. **Query/Document Consistency (`8.7`)**
   - `retrieval/consistency.py`: validates `EmbeddingSettings` (non-empty non-mock model, known-model dimension alignment, E5 asymmetric `"query: "` / `"passage: "` prefixes, L2 unit-norm `||v||_2 == 1.0`, cosine-vs-dot-product equivalence, and YAML/migration-006 alignment).
   - `retrieval/search.py`: `search_similar_cases()` checks `check_dimension_matches_database(repo, service)` and `service.verify_model_dimension()` before executing vector search.
2. **Retrieval Eligibility, Soft-Delete & Tenant Safety (`8.8`)**
   - `retrieval/repository.py`: `PostgresRepository.withdraw_ineligible()` now clears vectors for soft-deleted cases (`c.deleted_at IS NOT NULL OR NOT {cond}`) and resets `embedded_at = NULL`. `PostgresRepository.search()` selects `c.organization_id`.
   - `retrieval/ingest.py`: `run_ingestion()` includes defense-in-depth checks skipping soft-deleted, cross-tenant, or ineligible cases even if a repository returns them.
   - `retrieval/search.py`: `search_similar_cases()` re-checks `deleted_at`, `organization_id`, and `eligibility.evidence_level()` on returned rows.
3. **Missing & Incompatible Vector Protection (`8.5`)**
   - `retrieval/repository.py` & `retrieval/server.py` & `retrieval/search.py`: `PostgresRepository.search()` accepts `embedding_dimension` and filters `h.embedding_dimension = %(emb_dim)s AND vector_dims(h.embedding) = %(emb_dim)s` alongside `h.embedding_model = %(emb_model)s` and `h.embedding IS NOT NULL`.
   - `tests/fakes.py`: `InMemoryRepository.search()` mirrors PostgreSQL behavior by rejecting `embedding_model is None`, mismatched `embedding_model`, mismatched `embedding_dimension`, or mismatched vector lengths.

---

## 3. Runbook for Live Execution (Tasks 8.1, 8.4, Live 8.5, Live 8.6)

Once Domain 5 provides the fresh WS-03 PostgreSQL 16 + pgvector database and `sentence-transformers` is installed:

```powershell
# 1. Install runtime dependencies in services/AI_Retrieval
pip install -r services/AI_Retrieval/requirements.txt

# 2. Configure services/AI_Retrieval/.env (from .env.example) with DB credentials and OPSENSE_ORG_ID

# 3. Check DB connection & RLS role safety
cd services/AI_Retrieval
python -m retrieval.check_connection

# 4. Task 8.1: Check pipeline dry-run and current database state
python -m retrieval.embed_cases --dry-run
python -m retrieval.provenance_report

# 5. Task 8.4: Ingest real 384-d embeddings for eligible VERIFIED cases (and clear ineligible vectors)
python -m retrieval.embed_cases --withdraw-ineligible
# Note: if WS-03 DB contains only synthetic DRAFT cases for dev/eval, confirm whether synthetic VERIFIED fixtures
# are loaded first, or use --include-demo ONLY on a demo/evaluation database (never treated as TRUSTED).

# 6. Task 8.6: Generate final Embedding Provenance Report from live DB
python -m retrieval.provenance_report --write-md ../../docs/sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md
```

---

## 4. Cross-Domain Blockers Referenced

See [WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md](./WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md) for full details on:
- **Database (`D5`)**: `F-DB-01` (duplicate migration prefixes `015`–`018`), `F-DB-02` (legacy M09 SQL path drift), `F-DB-03` (local DB not running), `F-DB-04` (`operational_case` -> `historical_case` revocation sync).
- **Backend (`D2`)**: `F-BE-01` (two parallel backend retrieval clients in `modules/search/` vs `modules/retrieval/`).
- **QA / CI (`D6`)**: `F-QA-01` (CI workflow is scaffold only), `F-QA-02` (Windows bash shim portability).
