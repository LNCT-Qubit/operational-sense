# Udit Raghuwanshi — Sprint 4 (WS-08 / AI Retrieval) Progress & Remaining Work

**Date:** 2026-12-22  
**Branch:** `Sprint-4-Ai-Retrival`  
**Owner:** Udit Raghuwanshi (Domain 3 — AI & Intelligent Retrieval)

---

## 1. Executive Summary

All **offline-executable** tasks for Udit's Sprint 4 scope (**WS-01**, **8.2**, **8.7**, **8.8**, **8.5**, **8.1/8.6** tooling, and **WS-13** draft) are complete and verified by unit/integration tests.

**Live database and real model inference tasks** (**8.1** live DB inspection, **8.4** real embedding ingestion, live **8.5** DB verification, live **8.6** report regeneration, and final **WS-13** update) remain **blocked on environment dependencies**:
1. No running PostgreSQL 16 + `pgvector` instance (`127.0.0.1:5432` unreachable; Docker Desktop daemon not running; `services/AI_Retrieval/.env` absent; WS-03 fresh DB pending Domain 5).
2. `sentence-transformers`, `torch`, and `pgvector` are not installed in the active Python environment (`D:\anaconda3\python.exe`).

---

## 2. Everything Completed So Far

### 2.1 Task Completion Matrix

| Task | Scope | Status | What Was Done | Key Artifacts |
|---|---|---|---|---|
| **WS-01** | Baseline reproduction & defect log | **Done** | Reproduced baseline CLI (`--dry-run`, `--validate-only`, `run_offline_pipeline`, `validate_mappings`) and full `pytest` suite; logged all observed failures and assigned responsible work sectors (AI/D3, Database/D5, Backend/D2, QA/D6). | [`docs/sprint-4/WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md`](../sprint-4/WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md) |
| **8.2** | Embedding model decision | **Done** | Recorded lead approval of `intfloat/multilingual-e5-small` (`384`-d, `sentence-transformers`, `"query: "` / `"passage: "` prefixes, L2-normalised, `symptom-side-v2`) as `ADR-AI-001`. | [`docs/08-agile-and-delivery/decision-log.md`](../08-agile-and-delivery/decision-log.md), [`docs/05-ai-and-retrieval/embedding-strategy.md`](../05-ai-and-retrieval/embedding-strategy.md), [`services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md`](../../services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md), [`services/AI_Retrieval/embedding_strategy/embedding_config.yaml`](../../services/AI_Retrieval/embedding_strategy/embedding_config.yaml), [`services/AI_Retrieval/retrieval/embedding_config.py`](../../services/AI_Retrieval/retrieval/embedding_config.py), [`services/AI_Retrieval/.env.example`](../../services/AI_Retrieval/.env.example) |
| **8.7** | Query & document consistency checks | **Done (Offline)** | Created `consistency.py` verifying model alignment, E5 asymmetric prefixes (`query: ` vs `passage: `), dimension alignment (config, YAML, `006_historical_case_vector.sql`, DB `vector(384)`, runtime output), L2 unit-norm invariant, and deterministic `text_sha256`. Added DB-column and model-dimension checks to `search_similar_cases()`. | [`services/AI_Retrieval/retrieval/consistency.py`](../../services/AI_Retrieval/retrieval/consistency.py), [`services/AI_Retrieval/retrieval/search.py`](../../services/AI_Retrieval/retrieval/search.py), [`services/AI_Retrieval/tests/test_ws08_consistency.py`](../../services/AI_Retrieval/tests/test_ws08_consistency.py) |
| **8.8** | Retrieval eligibility & tenant isolation | **Done (Offline)** | Fixed `PostgresRepository.withdraw_ineligible()` to also withdraw soft-deleted cases (`c.deleted_at IS NOT NULL OR NOT ...`) and reset `embedded_at = NULL`; added `c.organization_id` to `PostgresRepository.search()` SELECT; added defense-in-depth `deleted_at`, `organization_id`, and `eligibility.evidence_level()` checks in `run_ingestion()` and `search_similar_cases()`. | [`services/AI_Retrieval/retrieval/repository.py`](../../services/AI_Retrieval/retrieval/repository.py), [`services/AI_Retrieval/retrieval/ingest.py`](../../services/AI_Retrieval/retrieval/ingest.py), [`services/AI_Retrieval/retrieval/search.py`](../../services/AI_Retrieval/retrieval/search.py), [`services/AI_Retrieval/tests/test_ws08_eligibility.py`](../../services/AI_Retrieval/tests/test_ws08_eligibility.py) |
| **8.5** | Missing & incompatible vector handling | **Done (Offline)** | Added `embedding_dimension` + `vector_dims(h.embedding) = %(emb_dim)s` filtering in `PostgresRepository.search()`, passed from `search_similar_cases()` and `server.py`. Aligned `InMemoryRepository` in `tests/fakes.py` so missing `embedding_model`, mismatched model, mismatched dimension/vector length, and soft-deleted cases are excluded/withdrawn just like PostgreSQL. Tested `NULL`, wrong model, wrong dimension, stale `text_sha256`/`text_version`, and mock blocking. | [`services/AI_Retrieval/retrieval/repository.py`](../../services/AI_Retrieval/retrieval/repository.py), [`services/AI_Retrieval/retrieval/server.py`](../../services/AI_Retrieval/retrieval/server.py), [`services/AI_Retrieval/tests/fakes.py`](../../services/AI_Retrieval/tests/fakes.py), [`services/AI_Retrieval/tests/test_ws08_incompatible_vectors.py`](../../services/AI_Retrieval/tests/test_ws08_incompatible_vectors.py) |
| **8.1 / 8.6** | Pipeline status & provenance report tooling | **Tooling Done / Live Pending** | Added `fetch_provenance_rows()` to `PostgresRepository` and `InMemoryRepository`, built `provenance_report.py` (counts eligible/demo/deleted/revoked cases, detects mock vectors, wrong model, wrong dimension, missing provenance, stale `text_sha256`/`text_version`, and deleted/ineligible stale vectors), and generated initial `NOT_RUN` report. | [`services/AI_Retrieval/retrieval/provenance_report.py`](../../services/AI_Retrieval/retrieval/provenance_report.py), [`services/AI_Retrieval/tests/test_ws08_provenance_report.py`](../../services/AI_Retrieval/tests/test_ws08_provenance_report.py), [`docs/sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md`](../sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md) |
| **WS-13** | AI documentation (WS-08 section) | **Drafted** | Documented WS-08 status, implemented hardening, live execution runbook, and cross-domain fault links. | [`docs/sprint-4/WS13_WS08_AI_EMBEDDING_DOCUMENTATION.md`](../sprint-4/WS13_WS08_AI_EMBEDDING_DOCUMENTATION.md) |

### 2.2 Verified Test Runs (After Final Edits)

- **23 WS-08 + core `AI_Retrieval` test suites** (`test_ws08_consistency.py`, `test_ws08_eligibility.py`, `test_ws08_incompatible_vectors.py`, `test_ws08_provenance_report.py`, `test_a4_retrieval.py`, `test_a4_demo.py`, `test_case_schema.py`, `test_data_quality.py`, `test_eligibility.py`, `test_embedder.py`, `test_embedding_config.py`, `test_embedding_strategy.py`, `test_evaluation.py`, `test_group3_final_embedding_lifecycle.py`, `test_ingest.py`, `test_integration.py`, `test_metrics.py`, `test_next_check.py`, `test_ranking.py`, `test_relaxed_lane.py`, `test_repository_sql.py`, `test_search.py`, `test_text_builder.py`):
  - **Result:** `247 passed in 2.24s` (offline mock backends + in-memory / SQL recording fakes; no live DB or real model inference).
- **HTTP retrieval server suite** (`tests/test_retrieval_server.py` on loopback):
  - **Result:** `4 passed in 2.42s`.
- **Provenance report CLI** (`python -m retrieval.provenance_report --allow-pending --write-md ../../docs/sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md`):
  - **Result:** exited `0` with `status: "NOT_RUN"` (missing `.env` / DB variables).

---

## 3. Everything That Is Left

### 3.1 Udit's Remaining Tasks (Waiting on WS-03 DB & Runtime Packages)

| Task | Description | Blocker / Prerequisite | Exact Steps / Commands to Complete |
|---|---|---|---|
| **Prereq A** | Install AI/DB Python packages | Internet / pip access | `pip install -r services/AI_Retrieval/requirements.txt` (installs `sentence-transformers`, `pgvector`, `psycopg`, `python-dotenv`). |
| **Prereq B** | Configure DB & `.env` | WS-03 fresh PostgreSQL 16 + `pgvector` running (Docker or local) | Copy `services/AI_Retrieval/.env.example` to `.env`, set `POSTGRES_DB`, `DB_HOST`, `DB_PORT`, `OPSENSE_APP_USER`, `OPSENSE_APP_PASSWORD`, `OPSENSE_ORG_ID`, and verify `python -m retrieval.check_connection`. |
| **8.1** | Actual embedding pipeline status | Prereq B | Run `python -m retrieval.embed_cases --dry-run` and `python -m retrieval.provenance_report` to check mock vs real vectors and count eligible `VERIFIED` cases. Raise immediately if `trusted_eligible_cases == 0` (Sprint 4 corpus risk). |
| **8.4** | Ingest real embeddings (`384`-d `intfloat/multilingual-e5-small`) | Prereq A + B + eligible cases | Run `python -m retrieval.embed_cases --withdraw-ineligible` (and confirm whether synthetic `VERIFIED` fixtures are needed if corpus has only `DRAFT` cases). |
| **8.5 (live)** | Live DB verification of missing/incompatible vectors & constraints | Prereq A + B | Run live DB tests (`OPSENSE_LIVE_PG=1`) and confirm `chk_embedding_not_mock`, `chk_embedding_has_provenance`, `NULL`, wrong-model, wrong-dimension, and stale-hash behavior on PostgreSQL. |
| **8.6 (live)** | Final Embedding Provenance Report | 8.4 + live 8.5 | Run `python -m retrieval.provenance_report --write-md ../../docs/sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md` and confirm `ready_for_trusted_search: true` and `holds_mock_vectors: false`. |
| **WS-13 (final)** | Finalize AI documentation | 8.4 + 8.6 + WS-11 | Update [`WS13_WS08_AI_EMBEDDING_DOCUMENTATION.md`](../sprint-4/WS13_WS08_AI_EMBEDDING_DOCUMENTATION.md) with live execution results and coordinate final Domain 3 docs with Ashi/Ujjwal (D8–D9). |

### 3.2 Open Cross-Domain & Team Faults (Outside WS-08, Logged in WS-01)

These faults were observed during WS-01 reproduction and must be resolved by their owning domains (documented in [`WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md`](../sprint-4/WS01_AI_RETRIEVAL_BASELINE_AND_FAULTS.md)):

| Fault ID | Responsible Work Sector | Summary |
|---|---|---|
| **F-AI-01** | **AI / Retrieval (D3)** & **Release (D6)** | Reconcile commit `5e0763d` overwriting `1bfdede` (`search.py`, `ingest.py`, `repository.py`, `ranking.py`, `relaxed_lane.py`, `fakes.py`) so `tests/test_sprint3_retrieval_integration.py` collects and passes again. |
| **F-DB-01** | **Database (D5)** | Resolve duplicate migration sequence prefixes `015`, `016`, `017`, `018` in `database/migrations/` before WS-03 fresh DB build. |
| **F-DB-02** | **Database (D5)** & **QA (D6)** | Reconcile legacy M09 SQL/script paths referenced by 28 failing contract tests (`test_regressions.py`, `test_security_config.py`, `test_seed_sql_contract.py`, `test_sql_logic.py`, `test_synthetic_dataset.py`) and `local_pg.sh` (12 failures in `test_local_pg_failure_handling.py`). |
| **F-DB-04** | **Database (D5)** & **Backend (D2)** | Confirm and test atomic `operational_case` -> `historical_case` revocation/soft-delete sync across `case.repository.ts` and DB. |
| **F-BE-01** | **Backend / API (D2)** | Retire or consolidate duplicate backend retrieval clients (`modules/search/retrieval.client.ts` vs `modules/retrieval/retrieval.client.ts`) under `WS-04`. |
| **F-QA-01 / F-QA-02** | **QA / CI (D6)** | Replace `.github/workflows/ci.yml` scaffold with validated CI checks (`WS-02`) and address Windows `bash` test portability. |

### 3.3 Downstream Domain 3 Handoffs (Ujjwal & Ashi)

- **Udit `8.4` -> Ujjwal `10.4a` & Ashi `10.4b`:** Once real embeddings are ingested on the eligible `VERIFIED` corpus (`8.4`), Ujjwal and Ashi can perform independent labelling (`10.4a`, `10.4b`), merge labels (`10.5`), and freeze dataset/protocol/scoring (`10.7`, checkpoint G3).
- **Ujjwal `10.7` -> Ashi `11.2`–`11.6`:** Hybrid retrieval vs PostgreSQL FTS comparison and evaluation report (`WS-11`).
