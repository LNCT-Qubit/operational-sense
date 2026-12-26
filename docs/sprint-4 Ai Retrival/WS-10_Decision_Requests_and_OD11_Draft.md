# Sprint 4 — Open Decision Requests & `OD-11` Synthetic-Data Disclosure Draft

| Metadata Field | Value |
|---|---|
| **Document ID** | `WS-10_Decision_Requests_and_OD11_Draft` |
| **Prepared By** | Ujjwal Pandey (Evaluation Owner / Product Owner review draft) |
| **Branch / Baseline** | `Sprint-4-Ai-Retrival` (`f270b776aade845623fc8651dd85b73cad14904e` + Ujjwal Sprint 4 prep working tree) |
| **Governance Status** | **DRAFT FOR PRODUCT OWNER, EVALUATION OWNER & TEAM REVIEW — NOT APPROVED / NOT RATIFIED** |

> **Governance Rule:** Only `ADR-AI-001` (`Task 8.2`, `intfloat/multilingual-e5-small`) is currently marked Approved in [`docs/08-agile-and-delivery/decision-log.md`](../08-agile-and-delivery/decision-log.md). Nothing in this draft constitutes formal team approval until explicitly signed off by the responsible owners.

---

## 1. Authoritative Open Decision Register (`OD-05`, `OD-06`, `OD-07`, `OD-11`, `OD-16`, `OD-17`)

All open decisions below remain **`[OPEN] / NOT APPROVED`** until explicitly signed off by the listed approvers. Nothing here claims team approval.

### 1.1 `OD-11` — Practitioner Review (`E6`) & Mandatory Synthetic-Data Disclosure Draft

- **Proposed Decision Wording (Product Owner Review Draft):**
  1. Unless a qualified maintenance practitioner formally reviews and signs off on `WS-10.4a`/`WS-10.4b`/`WS-10.5` labels by `D5`, all Sprint 4 evaluation outputs MUST stay strictly at maturity `E1`/`E2` (or `E4` for technical DB execution) and display **`"team-labelled, synthetic corpus, not expert-validated (no E6 practitioner sign-off)"`**.
  2. All Demo Org `"VERIFIED"` rows are explicitly disclosed as **"verified for testing only"** — never real plant operational history (`Master Plan` §16, `p. 21`).
  3. Benchmark reports ([`render_sprint4_evaluation_report_markdown`](../../services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py)), search UI (`SYN-01`), and [`ws14_demo_queries.json`](../../services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json) MUST retain `DEMO/SYNTHETIC` and `not expert-validated` notices.
- **Technical Rationale & Supporting Evidence:** All `80` cases in [`030_seed_kb_v2_adapted.sql`](../../database/seed_data/030_seed_kb_v2_adapted.sql) have `is_synthetic = TRUE`, `source_reliability = 'D'`, and `confirmed_cause = NULL` (`005_cases.sql` `A5`); zero practitioner reviews exist (`0 / 57` at `E6`).
- **Alternatives & Trade-Offs:** Delay Sprint 4 evaluation indefinitely waiting for an external maintenance engineer vs. publish honestly as synthetic/team-labelled (`Master Plan` §16–§18.2 permits honest synthetic evaluation when disclosed).
- **Required Approvers & Ujjwal Recommendation:** Product Owner (**`Ujjwal`**) + Team Confirmation (`Deadline: D5`). **Ujjwal Recommends:** Adopt mandatory `DEMO/SYNTHETIC` disclosure immediately (`NOT YET APPROVED BY TEAM`).
- **Impact If Pending:** Reports cannot finalize governance disclosure status at `G5`.

### 1.2 Consolidated `OD-05`, `OD-06`, `OD-07`, `OD-16`, `OD-17` Decision Table

| Decision | Exact Proposed Wording & Ujjwal Recommendation | Technical Rationale & Evidence Needed for Ratification | Alternatives & Trade-Offs | Approver Role(s) | Impact If Left Pending |
|---|---|---|---|---|---|
| **`OD-05`** *(Status: **`[OPEN]`**)* | **Proposed:** Lock `OR`-combined stop-word-removed tokens + `ts_rank_cd` as primary FTS baseline in `WS-11.1`, with existing `plainto_tsquery` `AND + ts_rank` as sensitivity baseline (`CON-02`), both enforcing identical `VERIFIED + eligible + compatible-vector` parity (`§15.2`).<br>**Ujjwal Rec:** Adopt `OR + ts_rank_cd` primary + `AND` sensitivity. | `repository.py:search_keyword_fts` uses `AND plainto_tsquery` (likely 0 hits on verbose Hinglish queries, triggering `R-06` "not computable" lift) and omits compatible-vector join (`EMB-02`). Evidence needed: `WS-11.1` frozen SQL file tested on shared DB (`Dev` dry run only). | **Alt A:** Keep `AND` only (risks straw-man zero baseline). **Alt B:** Report both pre-declared (`§15.3` fallback if undecided at `G3`). | Evaluation Owner (`Ujjwal`) + `WS-11` Owner (`Ashi`) + Lead | `WS-11.1` baseline SQL cannot freeze at Gate `G3` (`ws10_7_freeze` blocker). |
| **`OD-06`** *(Status: **`[OPEN]`**)* | **Proposed:** Ratify `WS-10.1` §6.3 Domain 3 rubric `v1.0` (`RELEVANT`/`EMPTY_RELEVANT`/`UNRESOLVED` -> binary $R(q)$, partials/keyword-only excluded), seed cause proxy (`primary_suspected_cause + failure_mode_id + taxonomy_code + RESOLVED` given `confirmed_cause=NULL`), **`MRR@3` (`k = 3`) primary** (`MRR@10` supplementary only, `CON-01`), `case_reference ASC` tie-break (`CON-03`), zero-hit `"not computable"`, `10k`-seed bootstrap CI + exact sign test.<br>**Ujjwal Rec:** Approve §6.3 proxy + `MRR@3` primary now. | `57 / 57` eligible seed cases have `confirmed_cause = NULL` (`005_cases.sql` A5); AI Task Breakdown (`10.1`/`11.2`) and `metrics.py` use `k = 3`, whereas `Master Plan` §15.4 proposed `K = 10`. Evidence needed: written sign-off referencing `WS-10.1_Evaluation_Protocol.md` `v1.2.0-draft`. | **Alt A:** Strict `confirmed_cause != NULL` (`32/32 UNRESOLVED` -> halts evaluation). **Alt B:** `MRR@10` primary (`CON-01`, requires Ashi `K=10` export & conflicts with Breakdown). | Evaluation Owner (`Ujjwal`) + Team / Leads | Official `WS-10.4a` labeling & `WS-10.6` metrics remain unauthorized; `G3` blocked. |
| **`OD-07`** *(Status: **`[OPEN]`**)* | **Proposed:** Ratify sanitized `40`-query bank (`EQ-01`–`EQ-40`: `32` ranking + `8` behavior; `8` Dev / `32` Test; `7` `NULL`-subsystem slots `EQ-04,09,15,18,22,26,29`; `0` slots in `EQ-COMP :: Capacity & Pressure Controls`; `030` `EQ-36`/`EQ-40` `CASE-*` leaks fixed) and retire `17`-query `m08_eval_dataset.json`.<br>**Ujjwal Rec:** Approve `WS-10.3_v1.0.0-draft` (`57a1e74d...`). | `ws10_query_bank_audit` proves `0` leaks, `0` duplicates, `0` 6-word copies (`clean_for_od07_review=true`). Evidence needed: signed sign-off on leaving `Capacity & Pressure Controls` at `0` slots (or adding 1 query before labeling). | **Alt A:** Swap 1 `Cooling & Oil System` slot into `Capacity & Pressure Controls` before labeling. **Alt B:** Shrink via `R2` (`20` queries). | Evaluation Owner (`Ujjwal`) + Team Leads | Official labeling risks invalidation if query bank edits happen later; `G3` blocked. |
| **`OD-16`** *(Status: **`[OPEN]`**)* | **Proposed:** Fix baseline commit SHA (`722d71c` or latest agreed Day-1/G3 integration commit on `Sprint-4-Ai-Retrival`) in the Gate `G3` freeze manifest.<br>**Ujjwal Rec:** Lock current clean commit at `G3` (`ws10_7_freeze` records `git_commit_sha` + `22` migration hashes). | Resolves `DR-21` tree drift (`operational-sense_2.zip` vs repo). Evidence needed: agreed commit hash logged in `decision-log.md`. | **Alt:** Archive SHA-256 fallback if ZIP without `.git`. | Team Lead | Reproducibility baseline (`EV-05`) cannot identify canonical frozen code version. |
| **`OD-17`** *(Status: **`[OPEN]`**)* | **Proposed:** Ratify the fixed `57` `Demo Org` `VERIFIED + eligible` subset from [`030_seed_kb_v2_adapted.sql`](../../database/seed_data/030_seed_kb_v2_adapted.sql) (`20` Pump, `20` Motor, `17` Comp; excluding `8` `Demo Org` `SUBMITTED` + `15` `Plant B`) under Domain 4 `WS-06` rules, retiring `50`-case `synthetic_cases.json`.<br>**Ujjwal Rec:** Approve `ws10_4a_blind_corpus_snapshot.json` (`9eeea33a...`) once shared `WS-03`/`08` DB parity confirms it. | [`ws10_4a_blind_corpus_snapshot.json`](../../services/AI_Retrieval/retrieval/evaluation/ws10_4a_blind_corpus_snapshot.json) enforces Domain 4 `WS-06` exclusions (`REJECTED`/`REVOKED`/`SUBMITTED`/`DRAFT`). Note: Domain 4 approved `WS-06` rules only, not `OD-17` corpus sign-off. Evidence needed: `OD-17` signature + shared `WS-03`/`WS-08` `57/57` check. | **Alt:** Re-build corpus snapshot from another tenant (`Plant B` has only `13` cases, incompatible with `EQ-01`–`40`). | Evaluation Owner (`Ujjwal`) + Team Leads | Evaluation corpus $E$ remains provisional; official labeling & `G3` freeze blocked. |

---

## 2. Cross-Member Input Contracts & Handoff Checklists (Dependency Tracking Only)

> **Ownership Boundary:** Checklists below define what **Ujjwal's WS-10/WS-14 workflows require from peer owners**. Ujjwal does not execute or modify teammate-owned code (`WS-03`, `WS-08`, `WS-10.4b`, `WS-11`).

### 2.1 Domain 5 (`Vanshraj R.` / `Shivansh M.`) — `WS-03` Shared DB & Migration Parity Checklist
- [ ] Reconcile duplicate `015`–`018` migration sequence filenames (`F-DB-01`) via forward-safe cleanup verified on empty PostgreSQL 16 + `pgvector`.
- [ ] Address `F-DB-04` (`030_seed_kb_v2_adapted.sql` post-`018` leaving `approval_count = 0` on `VERIFIED` rows so lifecycle/soft-delete updates work without trigger failure).
- [ ] Confirm `opsense_app` role lacks `SUPERUSER` / `BYPASSRLS`, `FORCE ROW LEVEL SECURITY` holds on all tenant tables (`DB-02`), and `opsense` primary DB holds exact `57` `Demo Org` `VERIFIED+eligible` + `8` `SUBMITTED` + `13` `Plant B` `VERIFIED+eligible` + `2` `SUBMITTED` cases.

### 2.2 Udit Raghuwanshi (`D3`) — `WS-08` Shared-DB Verification Handoff Checklist
- [ ] Re-run `python -m retrieval.embed_cases --withdraw-ineligible` (`WS-08.4`) against the **shared `WS-03` `opsense` DB** (isolated `opsense_ws08` alone is insufficient for shared G3).
- [ ] Confirm eligible case counts (`57/57` `Demo Org` `VERIFIED+eligible` indexed, `8` `SUBMITTED` & `15` `Plant B` excluded) match [`ws10_4a_blind_corpus_snapshot.json`](../../services/AI_Retrieval/retrieval/evaluation/ws10_4a_blind_corpus_snapshot.json) (`corpus_snapshot_sha256: 9eeea33a...`).
- [ ] Regenerate [`WS08_EMBEDDING_PROVENANCE_REPORT.md`](./WS08_EMBEDDING_PROVENANCE_REPORT.md) (`WS-08.6`) from shared `opsense` showing `0` anomalies (`mock`, `wrong_model`, `wrong_dimension`, `stale_text_hash`, `ineligible_with_vector`, `deleted_with_vector`).
- [ ] Re-run `verify_ws08_live` (`WS-08.5`, `8.7`, `8.8` -> `E4`) and verify `EMB-03` cross-process parity (`services/AI_Retrieval` vs `services/ai-engine/app/retrieval_api.py` `DR-11`), pinning HF model revision for `G3` (`OD-09`).

### 2.3 Ashi Jain (`D3`) — `WS-10.4b` & `WS-11` Input Contract & Known Runner Defects
- [ ] **`WS-10.4b` Second Labels:** Populate ONE canonical [`WS-10.4b_Independent_Labels.csv`](./WS-10.4b_Independent_Labels.csv) independently of Ujjwal (`0` AI-generated or copied labels) covering all `32` ranking queries (`EQ-01`–`EQ-32`) using the approved `OD-06` rubric + `OD-17` corpus (`labeler_id = "Ashi Jain"`, non-empty `rationale` & `labeled_at_utc`, valid `RELEVANT`/`1`, `EMPTY_RELEVANT`/`0`, or `UNRESOLVED`), passing `ws10_5_adjudication merge --second-csv`. *(Resolve duplicate CSV paths in `docs/sprint-4 Ai Retrival/` vs `services/AI_Retrieval/outputs/sprint4/`.)*
- [ ] **Fix Ashi-Owned `sprint4_runner.py` Defect #1 (`Omitted (NULL)` Parser):** Load frozen `ws10_4a_query_bank.json` (or strip `"omitted"` in `read_query_bank` `L354`) so the `7` `NULL`-subsystem ranking queries (`EQ-04, 09, 15, 18, 22, 26, 29`) do not fall into `unresolved_queries`.
- [ ] **Fix Ashi-Owned `sprint4_runner.py` Defect #2 (`EV-03` Universe & Metadata):** Emit pre-ranking `eligible_candidate_ids` (same $E$ on Hybrid & FTS, enforcing `fallback_used=False`, `mode="hybrid"` on Hybrid) and `returned_rows_meta` (`case_reference`, `organization_id`, `equipment_class_id`, `case_status`, `retrieval_eligibility`) for `EQ-33`–`EQ-40`. Without these, `ws10_6_runner_adapter.adapt_ws11_runner_payload` fails closed (`ParityMismatchError`).
- [ ] **Fix Ashi-Owned `sprint4_runner.py` Defect #3 (`K=10` for `MRR@10` Supplementary):** Support `limit=10` if `MRR@10` supplementary diagnostics are included (`limit=3` supports `Hit@3`/`Recall@3`/`MRR@3` primary only).
- [ ] **`WS-11.1` FTS Baseline SQL:** Implement approved `OD-05` SQL (`OR + ts_rank_cd` + `AND` sensitivity) with identical `h.embedding IS NOT NULL + compatible model/dim` parity filter (`§15.2`, `EMB-02`) and save frozen `.sql` for Gate `G3`.
- [ ] **`WS-11.2` / `11.3` / `11.5` / `11.6` Delivery:** Execute post-`G3` Hybrid & FTS runs (plus second clean-checkout reproducibility rerun `EV-05`), supply latency (`p50`/`p95`), and complete final `EV-06` analysis & honest report (`OD-11` disclosed; align `41` vs `36` test count claim in `WS-11.6_Provisional_...`).

### 2.4 Team Leads — `WS-10.5` Third-Reviewer Nomination & Independence Checklist (`§15.6`)
- [ ] Formally nominate a named human reviewer in `decision-log.md` / meeting notes.
- [ ] Verify independence: reviewer MUST **not** be `Ujjwal Pandey`, `Ashi Jain`, or any synthetic/automated token (enforced by `ws10_5_adjudication.py`).
- [ ] Third reviewer inspects all `WS-10.5` disagreements (`adjudication_log`) and `UNRESOLVED` queries blind to retrieval scores, recording explicit `resolution_reason` & case list before `ws10_5_adjudication adjudicate`.

---

## 3. Ujjwal Execution Gate Checklists (`WS-10.5`, `WS-10.6`, `WS-10.7`, `WS-14`)

- **`WS-10.5` Execution (`Blocked on 10.4a + 10.4b + 3rd Reviewer`):** `merge --first ... --second-csv <WS-10.4b.csv> --out merged.json --decisions-template-out tmpl.json` -> 3rd reviewer completes `decisions.json` -> `adjudicate --merged merged.json --decisions decisions.json --out adj.json` -> `validate --bundle adj.json --require-complete` (`ready_for_g3_freeze: true`).
- **`WS-10.7` Gate `G3` Freeze (`Blocked on 10 Blockers`):** `check-readiness` exits `0` -> `freeze --adjudicated-labels adj.json --approve-od OD-05 --approve-od OD-06 --approve-od OD-07 --approve-od OD-17 --shared-ws03-verified --baseline-sql-locked --baseline-sql <ws11_fts.sql> --primary-mrr-k 3 --out g3_freeze_manifest.json` (`freeze_status: "G3_FROZEN"`).
- **`WS-10.6` Live Scoring (`Blocked on G3 + WS-11`):** Normalize via `adapt_ws11_runner_payload` (if runner schema) -> `python -m retrieval.ws10_6_runner_adapter score --labels adj.json --hybrid h.json --fts f.json --split Test --require-adjudicated --out eval.json --markdown-out eval.md`.
- **`WS-14` Integration Readiness (`Offline E2 Complete; Live E5 Pending WS-03..12`):** [`ws14_demo_queries.json`](../../services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json) (`DEMO-Q01`–`Q06`, `0` held-out `Test` leakage, `test_ws14_demo_queries.py` pass) ready to hand to `D6` (`Vishwajeet Singh`) for two non-author clean-checkout `DEMO-01` rehearsals.
