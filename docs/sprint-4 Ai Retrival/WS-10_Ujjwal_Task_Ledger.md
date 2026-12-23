# Sprint 4 — Ujjwal Pandey Official Task Ledger & Handover Status

| Metadata Field | Value |
|---|---|
| **Document ID** | `WS-10_Ujjwal_Task_Ledger` |
| **Owner** | Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval / Evaluation Owner) |
| **Authoritative Sources** | `Sprint 4 Master Implementation Plan v3.1`, `Operational Sense – Sprint 4 Task Allocation`, `Sprint 4: AI Team (Domain 3) Task Breakdown` (`6.5` planned person-days) |
| **Branch / Base HEAD** | `feat/ws10-4a-labeling` @ `7f0c2101498ac78b9141ae965a528ad9f7aae025` (uncommitted working changes preserved for review) |
| **Governance Banner** | **NO HUMAN LABELS FABRICATED · NO UNAPPROVED DECISIONS RATIFIED · GATE `G3` NOT FROZEN** |

---

## Authoritative Task-by-Task Ledger

### 1. `WS-01` — Baseline Reproduction (Ujjwal's Share)
1. **Official Requirement:** `AI Breakdown` (`p. 2`): *"Own share of baseline reproduction (WS-01)"* (`S`, `D1`, no dependency); `Task Allocation` §7–§8 (`p. 11–12`, `G0`); `Master Plan v3.1` §5 (`DR-15`, `DR-18`, `DR-19`, `DR-21`), §12 (`D1`).
2. **Existing Implementation:** [`WS-01_Ujjwal_Baseline_Reproduction.md`](./WS-01_Ujjwal_Baseline_Reproduction.md) (committed baseline report + `2026-12-23` Addendum).
3. **Verified Completed Work:** Reproduced offline `AI_Retrieval` suites (`319 passed, 1 skipped` across `32` offline modules; documented collection drift in `test_sprint3_retrieval_integration.py` and `35` pre-existing WSL-bash/M09-layout failures), `services/ai-engine` (`20 passed` with sandbox Windows `ctypes` teardown warning/exit quirk), `evaluate --validate-only` (`17` queries, `exit 0`), `030` seed counts (`80` cases, `0` vectors), and static `DR-18` fallback observation.
4. **Remaining Independently Executable Work:** None offline.
5. **External / Teammate Dependencies:** Shared PostgreSQL (`WS-03`, D5 Vanshraj), Docker / `.env`, `psycopg`/`pgvector`/`sentence-transformers` for live `E3`/`E4` baseline reproduction.
6. **Acceptance Evidence:** Command logs recorded in `WS-01_Ujjwal_Baseline_Reproduction.md` §4 & §7 + final Phase 4 verification outputs.
7. **Final Status:** **`OFFLINE_COMPLETE_E2 / LIVE_DB_BLOCKED`**

### 2. `WS-10.1` — Evaluation Protocol
1. **Official Requirement:** `AI Breakdown` (`p. 1`): *"10.1 Evaluation protocol: what counts as relevant, k = 3, metric definitions, what gets frozen"* (`M`, `D1–D2`, depends on *Advice from D4*); `Master Plan` §15, §20 (`OD-05`, `OD-06`), `EV-01`.
2. **Existing Implementation:** [`WS-10.1_Evaluation_Protocol.md`](./WS-10.1_Evaluation_Protocol.md) (`v1.2.0-draft`), [`WS-10.1_Repository_Audit.md`](./WS-10.1_Repository_Audit.md).
3. **Verified Completed Work:** Reconciled `Master Plan` §15, `Task Breakdown`, and repository reality; documented `CON-01`–`CON-07`, `GAP-01`–`GAP-02`, and `OD-05`–`OD-17`; explicitly marked `DRAFT / NOT FROZEN`.
4. **Remaining Independently Executable Work:** None (protocol draft complete pending team decisions).
5. **External / Teammate Dependencies:** Domain 4 advice (`D4`), Evaluation Owner / Team Leads approval of `OD-05`, `OD-06`, `OD-07`, `OD-17`.
6. **Acceptance Evidence:** `WS-10.1_Evaluation_Protocol.md` §1–§22 traceability table + `F-01`–`F-11` audit.
7. **Final Status:** **`DRAFT_COMPLETE_PENDING_APPROVAL`**

### 3. `WS-10.2` — Query Set Plan
1. **Official Requirement:** `AI Breakdown` (`pp. 1–2`): *"10.2 Query set plan: equipment classes, symptom types, missing-subsystem cases, number of queries"* (`S`, `D2`, depends on `10.1`); `Master Plan` §15.5, §16.
2. **Existing Implementation:** [`WS-10.2_Query_Set_Plan.md`](./WS-10.2_Query_Set_Plan.md) (`v1.0.0-draft`), [`ws10_query_bank_audit.py`](../../services/AI_Retrieval/retrieval/ws10_query_bank_audit.py), [`test_ws10_query_bank_audit.py`](../../services/AI_Retrieval/tests/test_ws10_query_bank_audit.py).
3. **Verified Completed Work:** Planned `40`-query architecture (`32` ranking + `8` behavior; `8` Dev / `32` Test; `13` Pump / `15` Motor / `12` Comp; `6`–`8` omitted-subsystem slots; anti-leakage rules) and verified balance invariants programmatically.
4. **Remaining Independently Executable Work:** None.
5. **External / Teammate Dependencies:** `OD-07` (`40` vs. `AC-12` `20–30`, retirement of `17`-query file, `R2`, `Capacity & Pressure Controls` coverage) and `OD-17`.
6. **Acceptance Evidence:** `WS-10.2_Query_Set_Plan.md` §7 checklist + `ws10_query_bank_audit` (`expected_balance_ok: true`).
7. **Final Status:** **`DRAFT_COMPLETE_PENDING_OD07_OD17`**

### 4. `WS-10.3` — Write the Queries / Sanitized Query Bank
1. **Official Requirement:** `AI Breakdown` (`p. 2`): *"10.3 Write the queries"* (`M`, `D2–D4`, depends on `10.2`); `Master Plan` §15.5, §16, `EV-02`.
2. **Existing Implementation:** [`WS-10.3_Query_Bank_Draft.md`](./WS-10.3_Query_Bank_Draft.md), [`ws10_4a_query_bank.json`](../../services/AI_Retrieval/retrieval/evaluation/ws10_4a_query_bank.json), [`ws10_query_bank_audit.py`](../../services/AI_Retrieval/retrieval/ws10_query_bank_audit.py), [`test_ws10_query_bank_audit.py`](../../services/AI_Retrieval/tests/test_ws10_query_bank_audit.py).
3. **Verified Completed Work:** Authored sanitized `EQ-01`–`EQ-40` (removing `030` seed `CASE-*` leaks in `EQ-36`/`EQ-40`, introducing `7` `NULL`-subsystem probes, preserving Dev/Test stratification); automated audit proves `0` `CASE-*` leaks, `0` duplicate texts, `0` 6-word contiguous corpus copies, `0` unknown subsystems, `0` unsupported ranking queries.
4. **Remaining Independently Executable Work:** None unless `OD-07` swaps a query into `EQ-COMP :: Capacity & Pressure Controls`.
5. **External / Teammate Dependencies:** Formal `OD-07` approval of the `40` modified strings vs `030_seed_kb_v2_adapted.sql`.
6. **Acceptance Evidence:** `python -m retrieval.ws10_query_bank_audit` (`exit 0`, `clean_for_od07_review: true`); `pytest tests/test_ws10_query_bank_audit.py` (`3 passed`).
7. **Final Status:** **`DRAFT_COMPLETE_AUDITED_PENDING_OD07`**

### 5. `WS-10.4a` — First Independent Blind Labeling
1. **Official Requirement:** `AI Breakdown` (`p. 2`): *"10.4a Labelling as the first labeller"* (`M`, `D5`, depends on `8.4` corpus); `Master Plan` §15.4, §15.6, `EV-02`.
2. **Existing Implementation:** [`ws10_4a_labeling.py`](../../services/AI_Retrieval/retrieval/ws10_4a_labeling.py), [`ws10_4a_blind_corpus_snapshot.json`](../../services/AI_Retrieval/retrieval/evaluation/ws10_4a_blind_corpus_snapshot.json), [`ws10_4a_ujjwal_labels.json`](../../services/AI_Retrieval/retrieval/evaluation/ws10_4a_ujjwal_labels.json), [`WS-10.4a_Blind_Review_Sheet.md`](./WS-10.4a_Blind_Review_Sheet.md), [`WS-10.4a_Ujjwal_Review_Guide.md`](./WS-10.4a_Ujjwal_Review_Guide.md), [`WS-10.4a_Labeling_Workflow_and_Audit.md`](./WS-10.4a_Labeling_Workflow_and_Audit.md), [`test_ws10_4a_labeling.py`](../../services/AI_Retrieval/tests/test_ws10_4a_labeling.py).
3. **Verified Completed Work:** Blind `57`-case extractor (truncates `030` before Section 5), `FORBIDDEN_CONTAMINATION_KEYS` scanner, `human_reviewed=true` + non-AI `label_source` enforcement, `32`-query blind review workbook, safe `import-review` CLI, fail-closed `validate --require-complete` gate (`19` tests passing). Zero human labels fabricated (`0 / 32` labeled).
4. **Remaining Independently Executable Work:** Tooling complete; actual manual blind review by Ujjwal Pandey awaits input approvals.
5. **External / Teammate Dependencies:** `OD-06` (`R(q)` with `confirmed_cause=NULL`), `OD-07` (`EQ-01`–`EQ-40`), `OD-17` & Udit `WS-08`/`WS-03` shared corpus confirmation (`D5` human review by Ujjwal afterward).
6. **Acceptance Evidence:** `pytest tests/test_ws10_4a_labeling.py` (`19 passed`); `ws10_4a_labeling validate` (`exit 0`); `validate --require-complete` (`exit 1` fail-closed); `import-review --dry-run` (`exit 0`, `transferred_count: 0`).
7. **Final Status:** **`TOOLING_COMPLETE / HUMAN_REVIEW_BLOCKED_ON_APPROVALS`**

### 6. `WS-10.5` — Merge Label Sets & Disagreement Resolution
1. **Official Requirement:** `AI Breakdown` (`p. 2`): *"10.5 Merge both label sets and resolve disagreements"* (`S`, `D5–D6`, depends on `10.4b` Ashi); `Master Plan` §15.6 (`p. 21`, independent **third reviewer** resolves disagreements, kappa / % agreement, changed seed count), `EV-02`.
2. **Existing Implementation:** [`ws10_5_adjudication.py`](../../services/AI_Retrieval/retrieval/ws10_5_adjudication.py), [`WS-10.5_Adjudication_Contract.md`](./WS-10.5_Adjudication_Contract.md), [`test_ws10_5_adjudication.py`](../../services/AI_Retrieval/tests/test_ws10_5_adjudication.py).
3. **Verified Completed Work:** Merge pipeline with hash parity checks, exact-set agreement + pairwise Cohen's kappa, `apply_third_reviewer_adjudications(...)` rejecting self/Ashi/AI-token reviewers, `seeded_labels_changed_count`, markdown adjudication report, `validate_adjudicated_bundle(...)`, and `merge`/`adjudicate`/`validate` CLI (`4` tests passing).
4. **Remaining Independently Executable Work:** None.
5. **External / Teammate Dependencies:** Completed `WS-10.4a` (Ujjwal), completed `WS-10.4b` (Ashi Jain), and an assigned distinct **third reviewer** (`Master Plan` §15.6).
6. **Acceptance Evidence:** `pytest tests/test_ws10_5_adjudication.py` (`4 passed`).
7. **Final Status:** **`TOOLING_COMPLETE / EXECUTION_BLOCKED_ON_10.4a_10.4b_AND_THIRD_REVIEWER`**

### 7. `WS-10.6` — Scoring Script & `WS-11` Contract
1. **Official Requirement:** `AI Breakdown` (`p. 2`): *"10.6 Scoring script: Hit@3, Recall@3, MRR, with tests on a small hand-computed example"* (`M`, `D2–D4`); `Master Plan` §15.2, §15.4, §15.7, `EV-03`, `EV-04`.
2. **Existing Implementation:** [`sprint4_scoring.py`](../../services/AI_Retrieval/retrieval/sprint4_scoring.py), [`ws10_6_runner_adapter.py`](../../services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py), [`WS-10.6_Scoring_Contract.md`](./WS-10.6_Scoring_Contract.md), [`test_sprint4_scoring.py`](../../services/AI_Retrieval/tests/test_sprint4_scoring.py), [`test_ws10_6_adapter.py`](../../services/AI_Retrieval/tests/test_ws10_6_adapter.py).
3. **Verified Completed Work:** Hand-calculated metric formulas (`Hit@3`, `Recall@3`, `MRR@10`, `MRR@3`), configurable `ScoringConfig` isolating pending `OD-06`, deterministic tie-breaking (`normalize_scored_candidates`), `NaN`/`inf`/`bool` score guards, zero-baseline handling, paired win/loss/tie + exact two-sided sign test + fixed-seed 10k bootstrap CI, `EV-03` candidate + `mode="hybrid"` + `fallback_used=False` checks, `Dev`/`Test` isolation, subgroup summaries, behavior-trap evaluation with required metadata verification, and CLI `score` runner (`17 + 6 = 23` tests passing).
4. **Remaining Independently Executable Work:** None until Ashi's `WS-11` runner outputs arrive (`evaluate.py` left untouched to preserve M08 / teammate baseline).
5. **External / Teammate Dependencies:** `OD-06` sign-off (`K=10` vs `K=3`, tie-break key `case_reference` vs `case_id`); Ashi (`WS-11`) supplying `hybrid_runs` & `fts_runs` matching [WS-10.6_Scoring_Contract.md](./WS-10.6_Scoring_Contract.md).
6. **Acceptance Evidence:** `pytest tests/test_sprint4_scoring.py tests/test_ws10_6_adapter.py` (`23 passed`).
7. **Final Status:** **`OFFLINE_COMPLETE_E2 / WS11_LIVE_INTEGRATION_PENDING`**

### 8. `WS-10.7` — Gate `G3` Freeze
1. **Official Requirement:** `AI Breakdown` (`p. 2`): *"10.7 Freeze: dataset, labels, protocol and scoring, with a file hash (checkpoint G3)"* (`S`, `D6`); `Master Plan` §13 (`G3`), `EV-01`, `EV-02`, `EV-05`.
2. **Existing Implementation:** [`ws10_7_freeze.py`](../../services/AI_Retrieval/retrieval/ws10_7_freeze.py), [`WS-10.7_G3_Freeze_Checklist.md`](./WS-10.7_G3_Freeze_Checklist.md), [`test_ws10_7_freeze.py`](../../services/AI_Retrieval/tests/test_ws10_7_freeze.py).
3. **Verified Completed Work:** Deterministic manifest builder hashing `8` core evaluation files/modules + `22` ordered SQL migrations + Git HEAD + model config; fails closed (`FreezeGateError`, `exit 1`) on open `OD-05`..`OD-17`, draft flags, query-bank audit failures, or incomplete/forged `WS-10.5` bundles; `freeze` CLI verified with temporary fixtures (`2` tests passing).
4. **Remaining Independently Executable Work:** None.
5. **External / Teammate Dependencies:** All `10` unmet blockers (`OD-05`–`OD-17`, shared `WS-03`/`WS-08`, `WS-11.1`, `WS-10.4a`/`10.4b`/`10.5`).
6. **Acceptance Evidence:** `python -m retrieval.ws10_7_freeze check-readiness` (`exit 1`, `g3_ready: false`); `pytest tests/test_ws10_7_freeze.py` (`2 passed`).
7. **Final Status:** **`TOOLING_COMPLETE / G3_FREEZE_BLOCKED`**

### 9. `WS-14` — Demo Queries for Handover (Ujjwal Share)
1. **Official Requirement:** `AI Breakdown` (`p. 2`): *"Demo queries for handover (WS-14)"* (`S`, `D9`); `Master Plan` §19.1 (`p. 23`, Steps `4`–`8`), `DEMO-01`, `SYN-01`.
2. **Existing Implementation:** [`ws14_demo_queries.json`](../../services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json), [`WS-14_Demo_Queries_Handover.md`](./WS-14_Demo_Queries_Handover.md), [`test_ws14_demo_queries.py`](../../services/AI_Retrieval/tests/test_ws14_demo_queries.py).
3. **Verified Completed Work:** `6` synthetic demo queries (`DEMO-Q01`–`DEMO-Q06`) mapped cleanly to `Master Plan` §19.1 Steps `4`–`8`; verified zero held-out `Test`-split leakage, exact `Dev`-origin fidelity, canonical subsystems, and synthetic flags (`1` test passing).
4. **Remaining Independently Executable Work:** None offline.
5. **External / Teammate Dependencies:** Shared `WS-03` DB + `WS-08` ingestion, canonical `WS-04` API, `WS-05` UI, `WS-12`/`WS-14` rehearsal (`D6` Vishwajeet).
6. **Acceptance Evidence:** `pytest tests/test_ws14_demo_queries.py` (`1 passed`).
7. **Final Status:** **`OFFLINE_COMPLETE_E2 / LIVE_E2E_REHEARSAL_BLOCKED`**
