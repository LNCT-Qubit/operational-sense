# Domain 3 — Sprint 3 Test Evidence

**Branch:** `integration/ashi-zip-deliverables` (`HEAD` @ `a7b5a0f` + uncommitted integration changes)  
**Environment:** Windows, Node `v22.19.0`, Python `3.14.7` (`pytest 8.3.4`), `services/backend/node_modules` installed via `npm ci --offline` (`@google/genai 3.1.0`, `ajv 8.20.0`, `dotenv 18.0.10`, `typescript 6.0.3`). CPU-only host, no PostgreSQL/pgvector, no `GEMINI_API_KEY` / `GEMINI_MODEL`.  
**Run Date:** 2026-12-12

---

## 1. Executed Test Suites (Observed Post-Final-Edit Results)

| Area | Command (Working Dir) | Result | Counts | Dataset / Fixture |
|---|---|---|---|---|
| **Backend TypeScript Check** | `npx tsc --noEmit` (`services/backend`) | **PASS** (exit `0`) | `0` compiler errors | `services/backend/src/**/*.ts` |
| **B4 Extraction Offline Suite** | `node test-metrics.js` (`services/backend/src/modules/extraction`) | **PASS** (exit `0`) | **27/27** checks passed | `testset.sample.json` + synthetic temp JSONL |
| **Extractor & Gemini Adapter Tests** | `node test-extractor.js` (`services/backend/src/modules/extraction`) | **PASS** (exit `0`) | **11/11** checks passed | Offline stubbed `callLLM`, `llm-guard.js`, `llm.js` |
| **B4 Rescore Check** | `node evaluate.js testset.sample.json --rescore results/mock-perfect-2026-12-10T06-48-36-681Z.json` (`services/backend/src/modules/extraction`) | **PASS** (exit `0`) | `6/6` mock items | `testset.sample.json` (mock-only) |
| **B4 Live Guard Check** | `node evaluate.js testset.sample.json` (`services/backend/src/modules/extraction`) | **BLOCKED (expected)** (exit `1`) | Fails closed on missing `GEMINI_API_KEY` | `testset.sample.json` |
| **A3 Relaxed Lane Unit Tests** | `python -B -m unittest services.AI_Retrieval.tests.test_relaxed_lane -v` (repo root) | **PASS** (exit `0`) | **15 passed** | Unit tests |
| **A2 + A3 + A4 + A5 Retrieval Suite** | `python -B -m pytest -p no:cacheprovider tests/test_sprint3_retrieval_integration.py tests/test_ranking.py tests/test_a4_demo.py tests/test_a4_retrieval.py tests/test_eligibility.py tests/test_ingest.py tests/test_search.py tests/test_repository_sql.py tests/test_metrics.py tests/test_evaluation.py tests/test_embedder.py tests/test_embedding_config.py tests/test_text_builder.py -q` (`services/AI_Retrieval`) | **PASS** (exit `0`) | **137 passed** (`0` failed) | `a4_strict_fixtures.json`, `a4_demo_queries.json`, `m08_eval_dataset.json` (`test_gap_soft_deleted_case_excluded_in_sql` & `test_gap_wrong_tenant_isolated_in_inmemory_repository` pass) |
| **M08 Eval Dataset Validation** | `python -B -m retrieval.evaluate --validate-only` (`services/AI_Retrieval`) | **PASS** (exit `0`) | `17` queries validated | `m08_eval_dataset.json` + root seed SQL |
| **A4 Offline Demo CLI** | `python -B -m tests.fixtures.a4.run_a4_demo --json` (`services/AI_Retrieval`) | **PASS** (exit `0`) | `9` strict + `6` demo queries | `a4_strict_fixtures.json` + `synthetic_cases.json` |
| **B2 Dataset Validation & Tests** | `python -B scripts\validate_dataset.py`; `detect_duplicates.py`; `unittest discover -s tests -v` (`.../data/B2_Dataset_Final_v1.0`) | **PASS** (exit `0`) | `240/30/30` valid, `0` cross-split leakage, **7 passed** | `B2_Dataset_Final_v1.0` (`1.0-qa`) |
| **B7 Release Unit Tests & Compile** | `python -B -m unittest discover -s tests -v`; `compileall -q src tests` (`services/ai-engine/b7_lora_fine_tuning`) | **PASS** (exit `0`) | **12 passed**, compile OK | `B2_Dataset_Final_v1.0` (`1.0-qa`) |
| **B3 / B5 ASR Transcription Suite** | `python -B -m pytest -p no:cacheprovider tests/transcription -m "not integration" -q` (`services/ai-engine`) | **PASS** (exit `0`) | **20 passed** | `services/ai-engine/tests/transcription` |

---

## 2. Pre-Existing Broken / Unrun Suites (Disclosed Explicitly)

1. **Legacy M08/M09 SQL-Fixture Tests (`services/AI_Retrieval`):** `pytest --ignore=tests/test_relaxed_lane.py` fails collection on **5** legacy files (`test_case_schema.py`, `test_embedding_strategy.py`, `test_integration.py`, `test_security_config.py`, `test_synthetic_dataset.py`) due to `FileNotFoundError` on `services/AI_Retrieval/database/...` (relocated to root `database/` in `5ff8da9`).
2. **Root Asset Hierarchy Test (`tests/unit/test_asset_hierarchy.py`):** **5 failed** (`FileNotFoundError` looking for removed `tests/scripts/validate_package.py` / `tests/sql/...` scaffold paths).
3. **Not Run (Missing External Dependencies / Credentials):**
   - Live Gemini B4 evaluation (`GEMINI_API_KEY` & `GEMINI_MODEL` not configured; `services/backend/.env` missing).
   - Real `intfloat/multilingual-e5-small` inference (`sentence_transformers` & `torch` absent).
   - Live PostgreSQL + RLS + pgvector execution (`psycopg` & running PostgreSQL absent).
   - B7 CUDA GPU training / fine-tuned inference (`torch+cuda`, `transformers`, `peft`, `accelerate`, `bitsandbytes` absent; deferred Track B).
   - B3 `33/33` human review (`PENDING_ASHI_REVIEW`).
