# Domain 3 — Sprint 3 Handover & Cross-Domain Blockers

**Branch:** `integration/ashi-zip-deliverables` (from `main` @ `a7b5a0f`)  
**Date:** 2026-12-12

---

## 1. Cross-Domain Dependency & Blocker Register

| Dependency / Blocker | Owning Domain | Current Status | Evidence Observed | Exact Blocker / Next Action |
|---|---|---|---|---|
| **Backend Search Endpoint & Lane Orchestration (`S3-03`, `S3-04`, `S3-05`, `S3-06`)** | **Domain 2** | **Pending Domain 2** | Python retrieval (`search_similar_cases`, `search_with_relaxed_lane`, `rank_eligible_candidates`, `decide_relaxed_lane`) is implemented and tested (`137 passed` + `15 passed`), but `services/backend/src/modules/search/` is absent on `main` and `Sprint_3_API_Contract.md` is unmerged `Draft`. | Domain 2 implements `POST /api/v1/retrieval/search` calling Python retrieval/embeddings and returning separated `strict_results` and `context_results`. |
| **Frontend Search & Relaxed/Warning Display** | **Domain 1** | **Pending Domain 1** | [`SearchPage.tsx`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/apps/web/src/pages/TechnicianPage/SearchPage.tsx) queries FTS `GET /api/v1/cases` and drafts only; renders no `RELAXED` / `BACKGROUND` / `model_match` / `warning_required` UI. | Domain 1 consumes Domain 2's retrieval DTO and renders informational-only / background-reading / model-mismatch / Tier-3 notices. |
| **Revocation Sync on Backend `operational_case -> historical_case` (`S3-12`)** | **Domain 2 + Domain 4 + Domain 5** | **Partially Complete** *(Backend/DB Sync Pending)* | [`case.repository.ts`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/services/backend/src/modules/cases/case.repository.ts#L257-L344) (`patchCase` & `softDeleteCase`) updates `operational_case` only; `database/migrations/` has no trigger syncing `historical_case`. | On `REVOKED` or soft-delete, Domain 2/4/5 must atomically update `historical_case.status = 'REVOKED'` / clear `embedding` (or invoke `PostgresRepository.withdraw_case()`) and record revocation `reason` in `audit_log`. |
| **Live PostgreSQL + RLS + `pgvector` Verification (`S3-01`, `S3-04`, `S3-12`, `S3-13`)** | **Domain 5** (+ Domain 3) | **Blocked (Offline Environment)** | `psycopg` and `sentence_transformers` not installed; no live PostgreSQL instance running. | Run migrations `001`–`014` as `opsense_app`, verify RLS tenant isolation (`app.current_org_id`), `c.deleted_at IS NULL`, and real `384`-d `intfloat/multilingual-e5-small` inference. |
| **Hosted Gemini B4 Locked-Test Baseline (`B4`)** | **Domain 3 (Udit) + Env/Secrets** | **Blocked (Missing Credentials)** | `services/backend/node_modules` installed (`@google/genai 3.1.0`, `ajv 8.20.0`, `dotenv 18.0.10`), `test-metrics.js` (`27/27`) & `test-extractor.js` (`11/11`) pass; `services/backend/.env` absent & `GEMINI_API_KEY` / `GEMINI_MODEL` unset. | Create `services/backend/.env` with `GEMINI_API_KEY` + `GEMINI_MODEL` and execute `evaluate.js` against `test_LOCKED.jsonl` per [`GEMINI_HOSTED_BASELINE.md`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/docs/sprint-3/GEMINI_HOSTED_BASELINE.md). |
| **B2 Independent Second-Member Review & Team Decisions (`B2` / `B1`)** | **Domain 3 (Udit / Ujjwal / Ashi) + Team Lead** | **Pending** | `review/second_member_review.csv` is `NOT_STARTED`; `review/team_decisions_register.csv` (`TD-01`–`TD-04`) is `NOT_CONFIRMED_BY_TEAM`. | Independent teammate completes `review/unique_transcript_review.csv`; Team Lead records formal sign-off on `TD-01`–`TD-04`. |
| **B3 Noisy ASR Human Reference Review (`B3`)** | **Domain 3 (Ashi)** | **Pending (`0/33`)** | [`ASR_MODEL_HUMAN_REVIEW.csv`](file:///c:/Users/ASUS/Downloads/operational-sense-updated/docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv) has `33/33` rows at `PENDING_ASHI_REVIEW`. | Ashi listens to the `9` clean equipment clips and signs off all `33` rows (`APPROVED_BY_ASHI`) before computing corpus WER. |

---

## 2. Python Integration Contract Exposed by Domain 3

- **Strict-only search:** `services.AI_Retrieval.retrieval.search.search_similar_cases(repo, service, query, ...)` -> `SearchResponse` (uses A2 `rank_eligible_candidates()` + A5 `deleted_at`/tenant/eligibility guards).
- **Strict + Relaxed/Context search (`S3-05`):** `services.AI_Retrieval.retrieval.search.search_with_relaxed_lane(repo, service, query, equipment_class_id=..., subsystem_id=..., model_designation=..., ...)` -> `RelaxedSearchResponse` (returns separate `strict_results` and `context_results`, invokes `decide_relaxed_lane()`, never counts relaxed as strict, never bypasses Tier 3).
- **AI-side vector revocation (`S3-12`):** `PostgresRepository.withdraw_case(case_id, actor=..., reason=...)` and `ingest.run_ingestion(...)` (defaults `withdraw_ineligible=True`).
