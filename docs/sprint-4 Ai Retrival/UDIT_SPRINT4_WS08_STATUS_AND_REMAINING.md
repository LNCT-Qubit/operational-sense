# Udit Raghuwanshi — Sprint 4 (WS-08 / AI Retrieval) Progress & Remaining Work

**Date:** 2026-12-23  
**Branch:** `Sprint-4-Ai-Retrival`  
**Owner:** Udit Raghuwanshi (Domain 3 — AI & Intelligent Retrieval)

---

## 1. Executive Summary

All of Udit's Sprint 4 **WS-08** technical tasks (**WS-01**, **8.1**, **8.2**, **8.4**, **8.5**, **8.6**, **8.7**, **8.8**) are **complete and verified** both offline (`251 passed, 1 skipped` in `pytest`) and **live inside Docker** (`opsense-ai-retrieval:cpu` + `opsense-db` PostgreSQL 16 + `pgvector 0.8.7` + real `intfloat/multilingual-e5-small` model, `14/14` live checks passing, `57/57` trusted cases embedded with zero anomalies).

All heavy AI packages (`torch` CPU, `sentence-transformers`, `pgvector`) and HuggingFace weights (`intfloat/multilingual-e5-small`) run inside Docker (`opsense-ai-retrieval:cpu` + `opsense_hf_cache` volume), leaving the Windows host Python untouched.

---

## 2. Everything Completed

### 2.1 Task Completion Matrix

| Task | Scope | Status | What Was Done | Key Artifacts |
|---|---|---|---|---|
| **WS-01** | Baseline reproduction & fault register | **Done** | Reproduced baseline CLI and test suite; logged all observed failures and assigned responsible work sectors (AI/D3, Database/D5, Backend/D2, QA/D6). | [`docs/sprint-4/WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md`](../sprint-4/WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md) |
| **8.1** | Embedding pipeline status & `--dry-run` | **Done (Live Docker DB)** | Verified DB role (`opsense_app`, non-superuser/non-bypassrls), `vector(384)`, `57 VERIFIED/eligible` + `8 SUBMITTED` cases in `opsense_ws08`, `0` mock vectors. Fixed `_DryRunService.is_mock` bug caught during live `--dry-run`. | [`services/AI_Retrieval/retrieval/embed_cases.py`](../../services/AI_Retrieval/retrieval/embed_cases.py), [`services/AI_Retrieval/retrieval/check_connection.py`](../../services/AI_Retrieval/retrieval/check_connection.py) |
| **8.2** | Embedding model decision | **Done** | Recorded lead approval of `intfloat/multilingual-e5-small` (`384`-d, `sentence-transformers`, `"query: "` / `"passage: "` prefixes, L2-normalised, `symptom-side-v2`) as `ADR-AI-001`. | [`docs/08-agile-and-delivery/decision-log.md`](../08-agile-and-delivery/decision-log.md), [`docs/05-ai-and-retrieval/embedding-strategy.md`](../05-ai-and-retrieval/embedding-strategy.md), [`services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md`](../../services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md), [`services/AI_Retrieval/embedding_strategy/embedding_config.yaml`](../../services/AI_Retrieval/embedding_strategy/embedding_config.yaml) |
| **8.4** | Ingest real embeddings | **Done (Live Docker DB)** | Built CPU Docker runner (`opsense-ai-retrieval:cpu`), ingested real 384-d `intfloat/multilingual-e5-small` embeddings for `57/57` `VERIFIED` cases (`embedded: 57`, `stale_replaced: 0`), verified idempotent re-run (`0` duplicates), and verified real `search_cases` top-3 results (`similarity=0.894`, `0.880`, `0.866`). | [`services/AI_Retrieval/Dockerfile`](../../services/AI_Retrieval/Dockerfile), [`services/AI_Retrieval/docker-compose.yml`](../../services/AI_Retrieval/docker-compose.yml) |
| **8.5** | Missing & incompatible vector handling | **Done (Offline + Live DB)** | Added `embedding_dimension` + `vector_dims(h.embedding)` SQL/in-memory guards. Verified `NULL`, wrong model, wrong dimension, stale `text_sha256`/`text_version`, `MockEmbeddingError`, `chk_embedding_not_mock`, `chk_embedding_has_provenance`, and `vector(384)` constraints live on PostgreSQL (`14/14` pass). | [`services/AI_Retrieval/tests/test_ws08_incompatible_vectors.py`](../../services/AI_Retrieval/tests/test_ws08_incompatible_vectors.py), [`services/AI_Retrieval/tools/verify_ws08_live.py`](../../services/AI_Retrieval/tools/verify_ws08_live.py) |
| **8.6** | Embedding provenance report | **Done (Live Docker DB)** | Built `provenance_report.py` and generated live report from `opsense_ws08`: `status: OK`, `ready_for_trusted_search: True`, `57/57` trusted cases indexed, `holds_mock_vectors: False`, `0` anomalies. | [`services/AI_Retrieval/retrieval/provenance_report.py`](../../services/AI_Retrieval/retrieval/provenance_report.py), [`docs/sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md`](../sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md) |
| **8.7** | Query & document consistency checks | **Done (Offline + Real Model)** | Built `consistency.py` verifying model, E5 prefixes, dimensions, L2 unit norm, and cosine-vs-dot-product equivalence; passed offline tests and live `intfloat/multilingual-e5-small` + DB schema check (`doc_norm=1.0`, `query_norm=1.0`, `dim=384`). | [`services/AI_Retrieval/retrieval/consistency.py`](../../services/AI_Retrieval/retrieval/consistency.py), [`services/AI_Retrieval/tests/test_ws08_consistency.py`](../../services/AI_Retrieval/tests/test_ws08_consistency.py) |
| **8.8** | Retrieval eligibility & tenant isolation | **Done (Offline + Live DB + RLS)** | Fixed `withdraw_ineligible()` soft-delete + `embedded_at` clearing and added Python defense-in-depth checks. Verified live RLS fail-closed behavior, Org B (`13` cases) isolation, and soft-delete withdrawal on PostgreSQL. | [`services/AI_Retrieval/retrieval/repository.py`](../../services/AI_Retrieval/retrieval/repository.py), [`services/AI_Retrieval/tests/test_ws08_eligibility.py`](../../services/AI_Retrieval/tests/test_ws08_eligibility.py) |
| **WS-13** | AI documentation (WS-08 section) | **Drafted with live evidence** | Documented WS-08 architecture, Docker runbook, live results, and cross-domain faults. | [`docs/sprint-4/WS13_WS08_AI_EMBEDDING_DOCUMENTATION.md`](../sprint-4/WS13_WS08_AI_EMBEDDING_DOCUMENTATION.md) |

### 2.2 Verified Execution Results

- **Docker `AI_Retrieval` pytest suite** (24 files including `test_ws08_*`, `test_retrieval_server.py`, `test_ingest.py`, `test_a4_*`, `test_group3_final_embedding_lifecycle.py`, etc.): **`251 passed, 1 skipped, 35 subtests passed in 10.88s`**.
- **Live PostgreSQL + Real Model Verification** (`python -m tools.verify_ws08_live` inside `opsense-ai-retrieval:cpu` against `opsense_ws08`): **`14 / 14 PASS`**.
- **Live Provenance Report** (`python -m retrieval.provenance_report` against `opsense_ws08`): **`status: OK`**, **`ready_for_trusted_search: True`**, **`57 / 57` trusted cases embedded**, **`0` anomalies**.

---

## 3. What Is Left

### 3.1 Remaining Items for Udit
1. **Re-run `8.4` + `8.6` on the shared `WS-03` database (if needed after D5 cleanup):** Our live verification ran cleanly on `opsense_ws08` inside `opsense-db` (using the canonical `001`–`018` chain + `030_seed_kb_v2_adapted.sql`) because the old `opsense` database was on Sprint 1 (`001`–`007`) and `database/migrations/` still has duplicate `015`–`018` filenames (`F-DB-01`). Once Domain 5 finishes `WS-03` on the primary `opsense` database, re-run `embed_cases --withdraw-ineligible` and `provenance_report` against `opsense`.
2. **WS-13 Final Sign-off (D8–D9):** Combine WS-08 documentation with Ujjwal (`WS-10`) and Ashi (`WS-11`) evaluation sections for the final Sprint 4 handover.

### 3.2 Open Cross-Domain & Team Faults (Outside WS-08, Logged in WS-01)

| Fault ID | Responsible Work Sector | Summary |
|---|---|---|
| **F-AI-01** | **AI / Retrieval (D3)** & **Release (D6)** | Reconcile commit `5e0763d` overwriting `1bfdede` (`search.py`, `ingest.py`, `repository.py`, `ranking.py`, `relaxed_lane.py`, `fakes.py`) so `tests/test_sprint3_retrieval_integration.py` collects and passes again. |
| **F-DB-01** | **Database (D5)** | Remove/reconcile duplicate migration sequence prefixes `015`, `016`, `017`, `018` in `database/migrations/` for `WS-03`. |
| **F-DB-02** | **Database (D5)** & **QA (D6)** | Reconcile legacy M09 SQL/script paths referenced by older static/contract tests (`test_regressions.py`, `test_security_config.py`, `test_seed_sql_contract.py`, `test_sql_logic.py`, `test_synthetic_dataset.py`, `test_local_pg_failure_handling.py`). |
| **F-DB-04** | **Database (D5)** & **Backend (D2)** | Confirm and test end-to-end `operational_case` -> `historical_case` revocation/soft-delete sync across backend `case.repository.ts` and DB. Note: when `030_seed_kb_v2_adapted.sql` inserts `VERIFIED` rows after `018_tier3_strict_and_resubmission.sql`, `approval_count` defaults to `0`, which blocks updates until backfilled (`approval_count = required_approvals`). |
| **F-BE-01** | **Backend / API (D2)** | Retire or consolidate duplicate backend retrieval clients (`modules/search/retrieval.client.ts` vs `modules/retrieval/retrieval.client.ts`) under `WS-04`. |
| **F-QA-01 / F-QA-02** | **QA / CI (D6)** | Replace `.github/workflows/ci.yml` scaffold with validated CI checks (`WS-02`). |

### 3.3 Downstream Domain 3 Handoffs (Ujjwal & Ashi)
- **Udit `8.4` -> Ujjwal `10.4a` & Ashi `10.4b`:** Real 384-d `intfloat/multilingual-e5-small` vectors are now proven on the `57`-case `Demo Org` + `13`-case `Plant B` verified corpus, unblocking Ujjwal & Ashi's labelling and `WS-11` retrieval comparison once `WS-03` DB is finalized.
