# Ujjwal Pandey — Sprint 3 Contribution Evidence & Integration Summary

**Contributor:** Ujjwal Pandey (Domain 3 — AI Retrieval & Speech Pipeline)  
**Target Repository:** `https://github.com/LNCT-Qubit/operational-sense`  
**Feature Branch:** `feature/ujjwal-sprint3-contributions` (branched from `main` @ `594e1ca`)

---

## 1. Scope & Ownership Boundaries

This branch integrates **only Ujjwal Pandey's verified Sprint 3 deliverables (`A2`, `A4`, `B3`, `B5`)** into the latest repository structure (where legacy `services/Group_3_AI_Retrieval/` was reorganized into `services/AI_Retrieval/`).

**Teammate Contributions Preserved Unchanged:**
- **Ashi Jain (`PR #73` — A3 Relaxed Lane & Revocation Audit):** `services/AI_Retrieval/retrieval/relaxed_lane.py`, `tests/test_relaxed_lane.py`, `documentation/relaxed-lane-rules.md`, `documentation/ai-revocation-audit.md` — untouched and re-verified passing (`15 passed`).
- **Udit Raghuwanshi (`PR #72` — B4 Extraction Metrics):** `services/backend/src/modules/extraction/` — untouched.
- **Shared Runtime / Service Config (`PR #67` & `PR #71`):** `services/ai-engine/.env.example`, `app/transcription/audio_validator.py`, `app/transcription/transcription_service.py`, `app/transcription/server.py`, and root `database/` — preserved unchanged.
- **No ownership claimed** over Domain 2 APIs (`/api/v1/retrieval/search`), Domain 3 A3 relaxed lane/revocation policy, Domain 4 lifecycle/Tier-3 enforcement, Domain 5 database/RLS, or Ashi's B3 human review sign-off.

---

## 2. Workstream Summary & Approval Status

| Stream | Contribution Summary | Integration / Approval Status |
|---|---|---|
| **A2 — Ranking Function** | Standalone `rank_eligible_candidates()` in `services/AI_Retrieval/retrieval/ranking.py` + `RankingInputError` in `retrieval/errors.py` + `tests/test_ranking.py`. Sorts pre-eligible candidates by finite `similarity` descending (`int`/`float`/`Decimal`, rejecting `str`/`bytes`/`bool`/`None`/`NaN`/`Inf`), tie-breaks deterministically by `case_reference` ascending, does not mutate inputs, filter eligibility, truncate `TOP_K`, embed, or query DB. | **Independently implemented & unit-tested (`11 passed`).** Production caller pending Domain 2 API integration (`services/backend/src/modules/search/` absent on `main`; `origin/sprint-3-backend-work` API contract is still `Draft`). |
| **A4 — Synthetic Retrieval Fixtures & Demo** | Reused existing `synthetic_cases.json` (`50` `DRAFT` cases: `EQ-PUMP: 17`, `EQ-MOTOR: 17`, `EQ-COMP: 16`, `350` troubleshooting steps, `demo_only_until_expert_review`) & `m08_eval_dataset.json` (`17` eval queries). Added strict fixtures (`a4_strict_fixtures.json`), demo queries (`a4_demo_queries.json`), runnable offline CLI demo (`tests/fixtures/a4/run_a4_demo.py`), `tests/test_a4_demo.py`, and `tests/test_a4_retrieval.py` covering cardinalities `0/1/2/3/5+`, tie-breaking, and exclusions. | **Fixtures & offline demo integrated cleanly (`test_a4_demo.py`: `3 passed`; `run_a4_demo`: `9` strict + `6` demo queries).** Preserves `2` open cross-domain defects in `test_a4_retrieval.py` (`20 passed, 2 failed`): missing `c.deleted_at IS NULL` in `PostgresRepository.search()`, and missing `organization_id` isolation in `InMemoryRepository.search()`. |
| **B3 — Noisy ASR Evaluation** | Added reproducible generator (`services/ai-engine/scripts/generate_b3_noisy_eval.py`, `SEED=20261209`), `11` B3 clean source audio files (`6.71 MiB`), `22` synthesized `medium`/`high` WAV clips (`7.74 MiB`, `33` total clips), `sample_manifest.json`, `whisper_outputs.json`, `wer_calibration_report.json`, and `ashi_b3_handoff.{csv,json}`. | **Complete generation & evaluation package.** Preserves both documented limitations: (1) `WER 0.287` applies only to `2` underlying Hinglish calibration recordings (`6` calibration clips), **not** a validated industrial benchmark; (2) **`33/33` clips remain `PENDING_ASHI_REVIEW`** and `27/33` equipment references are `PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`. |
| **B5 — Local ASR Model Extension & Benchmark** *(Optional Track B)* | Extended `services/ai-engine/app/transcription/{config.py, whisper_provider.py}`, `scripts/_common.py`, `scripts/benchmark_b3_models.py`, `tests/transcription/test_model_registry_extensions.py`, `transcription_model_comparison.{json,csv}`, and audit/review reports (`ASR_MODEL_AVAILABILITY.md`, `ASR_MODEL_VALIDATION_REPORT.md`, `ASR_MODEL_HUMAN_REVIEW.csv`, `ASR_HUMAN_REFERENCE_REVIEW_GUIDE.md`, `ASR_HUMAN_REVIEW_STATUS.md`). Preserves `fast` (`MSpider3/whisper-hindi2hinglish-swift-ct2`), `accurate` (`Hub84/faster-whisper-hinglish-prime`), stock `tiny` fallback, `.env.example` defaults, `intfloat/multilingual-e5-small` (384-d) retrieval embeddings, and API contracts. | **Separate optional Track B deliverable — NOT an approved core Sprint 3 production release without lead approval.** No model weights committed. Tested locally cached `fast`, `tiny`, `base` (prompt on/off + thread sweep `4/6/8`); preserves `DOWNLOAD_REQUIRED` for `accurate`/`base_hinglish`/`small`/`medium`/`large_v3_turbo` and `BACKEND_UNAVAILABLE` for `large_v3_turbo_hinglish` (`transformers`/`torch` not installed). |

---

## 3. Exact Files Integrated on `feature/ujjwal-sprint3-contributions`

### Added
- **A2:** `services/AI_Retrieval/retrieval/ranking.py`, `services/AI_Retrieval/tests/test_ranking.py`, `docs/sprint-3/{A2_RANKING_CONTRACT.md, A2_IMPLEMENTATION_REPORT.md, A2_DOMAIN2_INTEGRATION_CLARIFICATIONS.md, A2_DOMAIN2_INTEGRATION_REQUEST.md}`
- **A4:** `services/AI_Retrieval/tests/fixtures/{__init__.py, a4/__init__.py, a4/README.md, a4/a4_strict_fixtures.json, a4/a4_demo_queries.json, a4/run_a4_demo.py}`, `services/AI_Retrieval/tests/{test_a4_retrieval.py, test_a4_demo.py}`, `docs/sprint-3/{A4_FIXTURE_DESIGN.md, A4_TEST_EXECUTION_REPORT.md, A4_CROSS_DOMAIN_DEFECT_HANDOFF.md}`
- **B3:** `services/ai-engine/scripts/generate_b3_noisy_eval.py`, `services/ai-engine/tests/transcription/fixtures/{COMP_001.m4a, COMP_003.wav, COMP_007.wav, COMP_012.mp3, MOT_005.m4a, MOT_006.aac, MOT_017.m4a, PUMP_011.mp3, PUMP_014.mp3, Test01.wav, Test01_ref.txt, Test02.wav, Test02_ref.txt}`, `services/ai-engine/data/b3_noisy_eval/{README.md, sample_manifest.json, audio/{medium,high}/*.wav, evaluation/wer_calibration_report.json, handoff/ashi_b3_handoff.{csv,json}, predictions/whisper_outputs.json, references/*}`, `docs/sprint-3/{B3_DATASET_DESIGN.md, B3_WHISPER_EXECUTION_REPORT.md, B3_HANDOFF_TO_ASHI.md, B3_ASHI_REVIEW_REQUEST.md}`
- **B5 & Audit:** `services/ai-engine/scripts/benchmark_b3_models.py`, `services/ai-engine/data/b3_noisy_eval/evaluation/transcription_model_comparison.{json,csv}`, `services/ai-engine/tests/transcription/{__init__.py, test_model_registry_extensions.py}`, `docs/sprint-3/{ASR_MODEL_COMPARISON_AND_EXTENSION_REPORT.md, ASR_MODEL_AVAILABILITY.md, ASR_MODEL_VALIDATION_REPORT.md, ASR_MODEL_HUMAN_REVIEW.csv, ASR_HUMAN_REFERENCE_REVIEW_GUIDE.md, ASR_HUMAN_REVIEW_STATUS.md, UJJWAL_SPRINT3_CONTRIBUTION_EVIDENCE.md}`

### Modified (Additive Merges Only)
- `services/AI_Retrieval/retrieval/errors.py` — appended `RankingInputError`.
- `services/ai-engine/app/transcription/config.py` — added `ModelSpec`, `TRANSCRIPTION_MODELS`, and optional config fields while preserving `fast`, `accurate`, and `tiny`.
- `services/ai-engine/app/transcription/whisper_provider.py` — added lazy subdirectory support, cache eviction helpers, `get_model_cache_status()`, and optional `_TransformersWhisperAdapter`.
- `services/ai-engine/scripts/_common.py` — expanded `--quality` choices to `list(HINGLISH_MODELS)` and added `--cpu-threads`, `--initial-prompt`, `--hotwords`.
- `services/ai-engine/README.md` — appended Section 7 multi-model registry & benchmarking documentation.

### Reused Unchanged from `origin/main`
- `services/AI_Retrieval/synthetic_dataset/synthetic_cases.json`, `services/AI_Retrieval/retrieval/evaluation/m08_eval_dataset.json`, `services/AI_Retrieval/retrieval/{search.py, repository.py, eligibility.py, relaxed_lane.py}`, `services/ai-engine/.env.example`, `services/ai-engine/app/transcription/{audio_validator.py, transcription_service.py, server.py, evaluation.py, quality_report.py, models.py}`.

---

## 4. Verification Evidence on `feature/ujjwal-sprint3-contributions`

| Command (Working Dir) | Outcome | Details |
|---|---|---|
| `python -m pytest tests/test_ranking.py tests/test_a4_demo.py -v` (`services/AI_Retrieval`) | **14 passed** | `11` A2 ranking + `3` A4 demo tests |
| `python -m tests.fixtures.a4.run_a4_demo --json` (`services/AI_Retrieval`) | **Exit 0** | `9` strict scenarios + `6` demo queries |
| `python -m pytest tests/test_a4_retrieval.py -v` (`services/AI_Retrieval`) | **20 passed, 2 failed** | Preserved failures: `test_gap_soft_deleted_case_excluded_in_sql`, `test_gap_wrong_tenant_isolated_in_inmemory_repository` |
| `PYTHONPATH=. python -m pytest services/AI_Retrieval/tests/test_relaxed_lane.py -v` (repo root) | **15 passed** | Ashi's A3 test suite verified intact |
| `python -m pytest tests/test_ranking.py tests/test_a4_demo.py tests/test_search.py tests/test_eligibility.py tests/test_repository_sql.py tests/test_metrics.py tests/test_embedder.py tests/test_embedding_config.py tests/test_ingest.py tests/test_text_builder.py -q` (`services/AI_Retrieval`) | **96 passed** | Excludes `origin/main` SQL-fixture suites that look for removed `services/AI_Retrieval/database/` |
| `python -m pytest tests/transcription/test_model_registry_extensions.py -v` (`services/ai-engine`) | **20 passed** | Config preservation, lazy load, fail-closed errors, B3 helper & CSV empty/missing checks |
| B3 manifest + synthetic path check (`services/ai-engine`) | **Verified** | `33/33` audio paths present, `SEED=20261209`, `SYNTHETIC_CASES_PATH` resolved |

---

## 5. Pending Cross-Domain Dependencies

1. **Domain 2:** Confirm A2 integration contract & implement `/api/v1/retrieval/search` (`services/backend/src/modules/search/`).
2. **Domain 2 / 5:** Add `c.deleted_at IS NULL` in `PostgresRepository.search()`, fix tenant isolation in `InMemoryRepository.search()`, and verify live PostgreSQL + RLS + `pgvector`.
3. **Ashi Jain (Domain 3):** Listen to & sign off on the `27` unverified equipment clips in `docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv` (`0/33` Ashi-reviewed currently).
4. **Domain 6 / Lead Approval:** Approve/decline B5 optional multi-model evaluation track and pre-download uncached B5 weights (`base_hinglish`, `small`, `medium`, `large_v3_turbo`, `accurate`) outside offline environments.
