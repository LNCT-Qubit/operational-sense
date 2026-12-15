# Domain 3 — Sprint 3 Implementation Baseline

**Branch:** `integration/ashi-zip-deliverables` (branched from `main` @ `a7b5a0f`)  
**Date:** 2026-12-12  
**Scope:** Combined Domain 3 (AI & Intelligent Retrieval) state across Udit Raghuwanshi, Ujjwal Pandey, and Ashi Jain prior to Sprint 3 integration hardening.

---

## 1. Repository & Runtime Snapshot

- **Git HEAD:** `a7b5a0f` (`Merge pull request #75 from LNCT-Qubit/feature/ujjwal-sprint3-contributions`); branch `integration/ashi-zip-deliverables` carries Ashi's integrated B2 `1.0-qa` + B7 `v2.1` + Sprint 3 reference docs (`docs/sprint-3/{B1_Annotation_Guide_v0.1.pdf, Sprint_3_AI_Team_Task_Plan.pdf, B4_EVALUATION_PROCESS.md, ASHI_SPRINT3_INTEGRATION_EVIDENCE.md}`).
- **CI configuration:** [`.github/workflows/ci.yml`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/.github/workflows/ci.yml) is a workflow scaffold only (`echo "Workflow scaffold only..."`).
- **Environment constraints observed:**
  - CPU-only Windows host (no CUDA GPU).
  - `services/backend/node_modules` is **not installed** (`ajv` and `@google/genai` missing); `services/backend/.env` does not exist; `GEMINI_API_KEY` is unset (`False`).
  - Python packages absent: `sentence_transformers`, `torch`, `psycopg` (v3), `transformers`, `peft`, `accelerate`, `bitsandbytes`, `google-genai`. No live PostgreSQL/pgvector instance is running.

---

## 2. Task-by-Task Baseline Classification

| Task | Owner | Requirement Alignment | Baseline Classification | Evidence & Concrete Gaps Before Hardening |
|---|---|---|---|---|
| **A1** | Udit | `S3-01` | **PARTIALLY IMPLEMENTED** | Inherited Sprint 1 M08 embedding docs/code (`EMBEDDING_STRATEGY.md`, `embedding_config.py`, `embedder.py`, `text_builder.py` `symptom-side-v2`, `014_embedding_metadata.sql`) exist (`61d31aa`), but real `intfloat/multilingual-e5-small` inference has **never been executed** and `services/AI_Retrieval/database/` path moves (`5ff8da9`) broke `test_embedding_strategy.py` and `evaluate.py --validate-only`. |
| **A2** | Ujjwal | `S3-03`, `S3-04` | **IMPLEMENTED BUT NOT INTEGRATED** | `rank_eligible_candidates()` in `services/AI_Retrieval/retrieval/ranking.py` (`808d186`) passes `11/11` unit tests, but has **0 production callers** in `search.py` and no Domain 2 HTTP endpoint (`services/backend/src/modules/search/` absent on `main`). |
| **A3** | Ashi | `S3-05` | **IMPLEMENTED BUT NOT INTEGRATED** | `decide_relaxed_lane()` & `RelaxedLaneDecision` in `services/AI_Retrieval/retrieval/relaxed_lane.py` (`779b463`) pass `15/15` unit tests (`PYTHONPATH=.`), but have **0 callers** in `search.py`, `repository.py`, `services/backend/`, or `apps/web/`; no relaxed/context retrieval query exists. |
| **A4** | Ujjwal | `S3-15` | **IMPLEMENTED AND TESTED** | `services/AI_Retrieval/tests/fixtures/a4/*`, `test_a4_demo.py` (`3 passed`), `run_a4_demo.py`, `test_a4_retrieval.py` (`20 passed, 2 failed` documenting known `deleted_at IS NULL` & `InMemoryRepository` tenant gaps). |
| **A5** | Ashi | `S3-12` | **PARTIALLY IMPLEMENTED** | `ai-revocation-audit.md` (`779b463`) + M08 `eligibility.py` / `repository.py` exist. **Gaps:** `PostgresRepository.search()` omits `c.deleted_at IS NULL`; `InMemoryRepository.search()` ignores `organization_id` & `deleted_at`; `run_ingestion()` defaults `withdraw_ineligible=False`; no structured revocation propagation helper in `AI_Retrieval`; backend `case.repository.ts` (`Domain 2/4`) does not sync `historical_case`. |
| **B1** | Udit | `S3-02` | **PARTIALLY IMPLEMENTED** | `docs/sprint-3/B1_Annotation_Guide_v0.1.pdf` recovered from ZIP 1; however, no 10-transcript calibration outputs, 50-decision agreement score, or confirmed team sign-off exist. |
| **B2** | Ashi | `S3-02` | **IMPLEMENTED BUT NOT TESTED** *(Independent Review Pending)* | `B2_Dataset_Final_v1.0` (`1.0-qa`: `240/30/30`, `0` cross-split duplicate leakage, `validate_dataset.py` + `7/7` tests pass) recovered from ZIP 1. Independent `second_member_review` is `NOT_STARTED` and `team_decisions` (`TD-01`–`TD-04`) are `NOT_CONFIRMED_BY_TEAM`. |
| **B3** | Ujjwal | `S3-14` | **PARTIALLY IMPLEMENTED** | `services/ai-engine/data/b3_noisy_eval/` (`33` clean/medium/high clips, manifest, Whisper outputs, `wer_calibration_report.json`) complete (`162268d`), `0.287` WER covers only `2` calibration sources (`6` clips); **`33/33` clips remain `PENDING_ASHI_REVIEW`**. |
| **B4** | Udit | `S3-02` | **PARTIALLY IMPLEMENTED** | `evaluate.js`, `metrics.js`, `test-metrics.js` (`22/22` offline checks pass), `testset.sample.json` (`85d5a88`), and `B4_EVALUATION_PROCESS.md` exist. **Gaps:** `loadSet` does not load `.jsonl` (B2 format), no Markdown baseline report writer, `node_modules` (`ajv`, `@google/genai`) not installed, `GEMINI_API_KEY` absent, and **0 live Gemini runs exist**. |
| **B5** | Ujjwal | Track B | **IMPLEMENTED AND TESTED** *(Optional Track B)* | Multi-model Whisper registry & `benchmark_b3_models.py` (`6c42fb6`, `20/20` tests in `test_model_registry_extensions.py`). Preserved unchanged per scope. |
| **B6** | Udit | Track B | **DEFERRED — LOCAL LLM TRACK** | Deferred per Sprint 3 Track A priority. |
| **B7** | Ashi | Track B | **DEFERRED — LOCAL LLM TRACK** | Engineering package (`services/ai-engine/b7_lora_fine_tuning/`, `12/12` unit tests pass) integrated from ZIP 1; GPU training deferred per Track A priority and CPU-only host. |
| **B8** | Udit | Track B | **DEFERRED — LOCAL LLM TRACK** | Deferred per Sprint 3 Track A priority. |

---

## 3. Baseline Technical Defects & Duplicate / Stale Paths Identified

1. **B4 ↔ B2 Format Gap:** `services/backend/src/modules/extraction/evaluate.js` only reads JSON (`{ items }` or array) with `expected`, whereas B2 `1.0-qa` uses JSONL rows with `labels` and `category: "instruction_injection"`.
2. **Broken `services/AI_Retrieval/database/` Paths:** `5ff8da9` relocated DB scripts to root `database/`, causing `retrieval/evaluate.py --validate-only`, `test_evaluation.py`, and `test_embedding_strategy.py` to hit `FileNotFoundError`.
3. **Unwired A2 (`ranking.py`) and A3 (`relaxed_lane.py`):** Neither module is invoked by `services/AI_Retrieval/retrieval/search.py`, and no AI-owned `search_with_relaxed_lane()` orchestration exists yet.
4. **Domain 3 Revocation Gaps (`A5` / `S3-12`):**
   - `PostgresRepository.search()` and `fetch_cases_for_embedding()` lack `c.deleted_at IS NULL`.
   - `InMemoryRepository.search()` lacks `organization_id` tenant isolation and `deleted_at` filtering.
   - `run_ingestion()` defaults `withdraw_ineligible=False` and `withdraw_ineligible()` does not clear `embedded_at` or handle `c.deleted_at IS NOT NULL`.
5. **Cross-Domain Blockers (Owned Outside Domain 3):**
   - **Domain 2:** `services/backend/src/modules/search/` does not exist on `main`; `Sprint_3_API_Contract.md` is unmerged `Draft` on `origin/sprint-3-backend-work`.
   - **Domain 2 / 4:** `services/backend/src/modules/cases/case.repository.ts` (`patchCase` / `softDeleteCase`) updates `operational_case` only and does not propagate status/revocation to `historical_case`.
   - **Domain 5:** Live PostgreSQL + RLS (`007_row_level_security.sql`) + `014_embedding_metadata.sql` not verified on `main`.
