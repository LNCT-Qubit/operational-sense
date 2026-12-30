# Sprint 4 — WS-08 & WS-13 AI Embedding Ingestion, Consistency & Provenance Documentation

**Owner:** Udit Raghuwanshi (Domain 3 — AI & Intelligent Retrieval)  
**Date:** 2026-12-29 (updated after `PR #98` DB re-verification & `OD-09` revision pin)  
**Branch:** `Sprint-4-Ai-Retrival`

---

## 1. Udit's Sprint 4 Task Status Summary

| Unit | Description | Status | Evidence / Deliverable |
|---|---|---|---|
| **WS-01** | Baseline reproduction & defect log | **Done** | [WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md](./WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md) |
| **8.1** | Embedding pipeline status (`--dry-run`, mock/real check, eligible count) | **Done (Live PR #98 `opsense` DB)** | Verified on PR #98 `opsense` (`21` migrations, `57 VERIFIED/eligible`, `8 SUBMITTED`, `0` mock vectors); fixed `_DryRunService.is_mock` bug in `retrieval/embed_cases.py` |
| **8.2** | Embedding model decision recorded (`ADR-AI-001` / `OD-09`) | **Done** | Approved `intfloat/multilingual-e5-small` (`384`-d, `sentence-transformers`, `query: `/`passage: `, L2-normalised, `symptom-side-v2`), pinned HF revision SHA **`614241f622f53c4eeff9890bdc4f31cfecc418b3`** |
| **8.4** | Ingest real embeddings for eligible cases | **Done (Live PR #98 `opsense` DB)** | `python -m retrieval.embed_cases --withdraw-ineligible` embedded `57/57` trusted cases offline (`HF_HUB_OFFLINE=1`, `stale_replaced: 0`, `revision=614241f622f53c4eeff9890bdc4f31cfecc418b3`), idempotent re-run verified, live search verified (`similarity=0.894`, `0.880`, `0.866`) |
| **8.5** | Missing & incompatible vector checks & tests | **Done (Offline + Live PR #98 DB)** | `tests/test_ws08_incompatible_vectors.py` + `tools/verify_ws08_live.py` (`16/16 PASS`: `NULL`, wrong model, wrong revision, wrong dimension, stale hash/version, `chk_embedding_not_mock`, `chk_embedding_has_provenance`, `vector(384)`) |
| **8.6** | Embedding provenance report | **Done (Live PR #98 `opsense` DB)** | [WS08_EMBEDDING_PROVENANCE_REPORT.md](./WS08_EMBEDDING_PROVENANCE_REPORT.md) (`status: OK`, `ready_for_trusted_search: True`, `57/57` indexed with `rev=614241f622f53c4eeff9890bdc4f31cfecc418b3`, `holds_mock_vectors: False`, `0` anomalies across all `10` checks) |
| **8.7** | Query & document consistency checks & tests | **Done (Offline + Real Model)** | `retrieval/consistency.py` + `tests/test_ws08_consistency.py` + live `intfloat/multilingual-e5-small` smoke check (`doc_norm=1.0`, `query_norm=1.0`, `dim=384`) |
| **8.8** | Retrieval eligibility & tenant isolation tests | **Done (Offline + Live DB + RLS)** | `tests/test_ws08_eligibility.py` + `tools/verify_ws08_live.py` (RLS fail-closed without `app.current_org_id`, Org B isolated `13` cases, soft-delete exclusion & vector withdrawal) |
| **WS-13** | AI section of documentation | **Updated with live evidence** *(Coordinate final D3 wrap-up with Ashi/Ujjwal on D8–D9)* | This document + `EMBEDDING_STRATEGY.md` + `embedding-strategy.md` + `UDIT_SPRINT4_WS08_STATUS_AND_REMAINING.md` |

---

## 2. Docker-Only Execution Environment (No Host AI Installs)

To avoid installing PyTorch / `sentence-transformers` into the Windows host Python environment:
- [services/AI_Retrieval/Dockerfile](../../services/AI_Retrieval/Dockerfile) builds `opsense-ai-retrieval:cpu` (`python:3.12-slim` + CPU-only PyTorch + `requirements.txt` + `pytest`).
- [services/AI_Retrieval/docker-compose.yml](../../services/AI_Retrieval/docker-compose.yml) attaches `ai-retrieval` to the existing `opsense-db` Docker network (`operational_sense_backend_database_default`) and caches HuggingFace model weights (`intfloat/multilingual-e5-small`) in Docker volume `opsense_hf_cache`.

### Quick Commands (Run Inside Docker)

```powershell
# 1. Build container image (once)
docker compose -f services/AI_Retrieval/docker-compose.yml build

# 2. Check DB connection & RLS role safety
docker compose -f services/AI_Retrieval/docker-compose.yml run --rm ai-retrieval python -m retrieval.check_connection

# 3. Task 8.1 dry-run
docker compose -f services/AI_Retrieval/docker-compose.yml run --rm ai-retrieval python -m retrieval.embed_cases --dry-run

# 4. Task 8.4 real ingestion + withdrawal
docker compose -f services/AI_Retrieval/docker-compose.yml run --rm ai-retrieval python -m retrieval.embed_cases --withdraw-ineligible

# 5. Live 8.5 / 8.7 / 8.8 DB + real-model verification (rolled back)
docker compose -f services/AI_Retrieval/docker-compose.yml run --rm ai-retrieval python -m tools.verify_ws08_live

# 6. Task 8.6 live provenance report
docker compose -f services/AI_Retrieval/docker-compose.yml run --rm ai-retrieval python -m retrieval.provenance_report --write-md /workspace/docs/sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md
```

---

## 3. Hardening & Bug Fixes Implemented

1. **Dry-run stub fix (`8.1`):** Added `is_mock = False` to `_DryRunService` in `retrieval/embed_cases.py` (live `--dry-run` previously raised `AttributeError` in `run_ingestion`).
2. **Query/Document Consistency (`8.7`):** Added `retrieval/consistency.py`; `search_similar_cases()` verifies DB column dimension (`check_dimension_matches_database`) and model dimension (`verify_model_dimension`) before searching.
3. **Retrieval Eligibility, Soft-Delete & Tenant Safety (`8.8`):** `PostgresRepository.withdraw_ineligible()` clears vectors for soft-deleted cases (`c.deleted_at IS NOT NULL OR NOT ...`) and resets `embedded_at = NULL`; `PostgresRepository.search()` selects `c.organization_id`; `run_ingestion()` and `search_similar_cases()` re-check `deleted_at`, `organization_id`, and `eligibility.evidence_level()`.
4. **Missing & Incompatible Vector Protection (`8.5`):** `PostgresRepository.search()`, `search_similar_cases()`, `server.py`, and `InMemoryRepository.search()` enforce `embedding_model` and `embedding_dimension` / `vector_dims(h.embedding)` alignment alongside `h.embedding IS NOT NULL`.

---

## 4. Remaining Dependencies Outside Udit's Direct Scope

- **Domain 5 (`WS-03`)**: `PR #98` (`2286d08` on `origin/main`) resolved `F-DB-01` (clean `001`–`021` migration chain) and `F-DB-04` (plain soft-delete now works directly on seeded `VERIFIED` rows with `030_seed_kb_v2_adapted.sql`). Re-verification against the PR #98 `opsense` DB is complete; `Sprint-4-Ai-Retrival` still awaits branch sync/merge with `main`.
- **Domain 3 Handoff (`WS-10` / `WS-11`)**: `8.4` and `8.6` are verified against PR #98 `opsense` with `embedding_model_revision` stamped on all `57` embedded rows. For `OD-09` freeze (`ws10_7_freeze`), pass `--model-revision 614241f622f53c4eeff9890bdc4f31cfecc418b3`.
- **Cross-domain faults (`WS-01`)**: See [WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md](./WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md).
