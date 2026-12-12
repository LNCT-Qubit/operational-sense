# Domain 3 — Sprint 3 Integration Report

**Branch:** `integration/ashi-zip-deliverables` (based on `main` @ `a7b5a0f`)  
**Date:** 2026-12-12  
**Team:** Udit Raghuwanshi, Ujjwal Pandey, Ashi Jain

---

## 1. Layer-by-Layer Integration Classifications

- **A2 (`S3-04` Ranking) & A3 (`S3-05` Relaxed / Context Lane):**
  - **Python retrieval integration:** **Implemented and tested** (`137 passed` in `services/AI_Retrieval` + `15 passed` in `test_relaxed_lane.py`).
  - **Backend API integration:** **Pending Domain 2** (`services/backend/src/modules/search/` absent on `main`; `Sprint_3_API_Contract.md` is unmerged `Draft`).
  - **Frontend integration:** **Pending Domain 1** (`apps/web/src/pages/TechnicianPage/SearchPage.tsx` calls FTS `/api/v1/cases` only).
- **A5 (`S3-12` Revocation Propagation):** **Partially complete** — AI-side SQL/in-memory guards, `withdraw_ineligible()`, `withdraw_case()`, and regression tests are implemented and unit-tested, while Domain 2/4/5 lifecycle synchronization (`case.repository.ts` -> `historical_case`) and live PostgreSQL/RLS/pgvector verification remain pending.
- **B4 (Gemini Hosted Evaluation):** Offline harness, B2 JSONL support, Markdown/JSON reporting, `Extractor` + `llm-guard` + `llm.js` tests (`27/27` + `11/11`), and `services/backend/node_modules` (`@google/genai 3.1.0`, `ajv 8.20.0`, `dotenv 18.0.10`) are verified; live Gemini execution is **BLOCKED** pending `GEMINI_API_KEY` + `GEMINI_MODEL`.

---

## 2. Summary of Changes Implemented

### Phase 1 & Phase 2 (B4, Extractor & Gemini Adapter Hardening)
- **Modified [`services/backend/src/modules/extraction/llm.js`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/extraction/llm.js):** Loads `services/backend/.env` (and `cwd/.env`) with `{ quiet: true }` and instantiates `GoogleGenAI` lazily after validating `GEMINI_MODEL` and `GEMINI_API_KEY`/`GOOGLE_API_KEY` (`LlmConfigError`).
- **Modified [`services/backend/src/modules/extraction/evaluate.js`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/extraction/evaluate.js):** Added B2 `.jsonl` support (`labels -> expected`), read-only manifest metadata discovery, `--out` & `--report` CLI options, `buildMarkdownReport()`, and fail-closed `createLiveExtractor()` (`BLOCKED:` diagnostics without leaking secrets).
- **Modified [`services/backend/src/modules/extraction/metrics.js`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/extraction/metrics.js):** Added `injectionCases` tracking (`mustNotContain` + `category === 'instruction_injection'`) and `within1500` / `targetMs: 1500` latency breakdown.
- **Modified [`services/backend/src/modules/extraction/test-metrics.js`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/extraction/test-metrics.js):** Expanded offline suite to `27` checks.
- **Added [`services/backend/src/modules/extraction/test-extractor.js`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/extraction/test-extractor.js):** Added `11` offline tests for `Extractor`, `extraction.schema.js`, `prompt.js`, `llm-guard.js`, and `llm.js`.
- **Installed `services/backend/node_modules`** offline via `npm ci --offline` (gitignored; `package.json` & `package-lock.json` unmodified).

### A2, A3 & A5 Python Retrieval Integration
- **Modified [`services/AI_Retrieval/retrieval/ranking.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/ranking.py):** Added optional keyword-only `query_context` to `rank_eligible_candidates()`.
- **Modified [`services/AI_Retrieval/retrieval/relaxed_lane.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/relaxed_lane.py):** Preserved `decide_relaxed_lane()` (`15/15` tests) and added `evaluate_model_match()`.
- **Modified [`services/AI_Retrieval/retrieval/search.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/search.py):** Wired `rank_eligible_candidates()` and implemented `search_with_relaxed_lane()` (`S3-05` strict `0/1/2/3`, `SUBSYSTEM_NOT_CONFIRMED`, `EQUIPMENT_NOT_CONFIRMED`, model mismatch/missing, Tier-3 safety, and defense-in-depth revocation/tenant checks).
- **Modified [`services/AI_Retrieval/retrieval/repository.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/repository.py) & [`ingest.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/ingest.py) & [`tests/fakes.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/fakes.py):** Added `c.deleted_at IS NULL`, `exclude_case_ids`, `withdraw_case()`, default `withdraw_ineligible=True`, and `InMemoryRepository` tenant/soft-delete parity.
- **Modified [`services/AI_Retrieval/retrieval/evaluate.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/retrieval/evaluate.py):** Added fallback path to root `database/scripts/Operational_Sense_Step4_5_Import_Operational_Cases.sql`.
- **Added [`services/AI_Retrieval/tests/test_sprint3_retrieval_integration.py`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/AI_Retrieval/tests/test_sprint3_retrieval_integration.py):** Added `11` Sprint 3 A2/A3/A5 integration tests.
