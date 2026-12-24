# Sprint 4 — Open Decision Requests & `OD-11` Synthetic-Data Disclosure Draft

| Metadata Field | Value |
|---|---|
| **Document ID** | `WS-10_Decision_Requests_and_OD11_Draft` |
| **Prepared By** | Ujjwal Pandey (Evaluation Owner / Product Owner review draft) |
| **Branch / Baseline** | `Sprint-4-Ai-Retrival` (`f270b776aade845623fc8651dd85b73cad14904e` + Ujjwal Sprint 4 prep working tree) |
| **Governance Status** | **DRAFT FOR PRODUCT OWNER, EVALUATION OWNER & TEAM REVIEW — NOT APPROVED / NOT RATIFIED** |

> **Governance Rule:** Only `ADR-AI-001` (`Task 8.2`, `intfloat/multilingual-e5-small`) is currently marked Approved in [`docs/08-agile-and-delivery/decision-log.md`](../08-agile-and-delivery/decision-log.md). Nothing in this draft constitutes formal team approval until explicitly signed off by the responsible owners.

---

## 1. Draft `OD-11` Synthetic-Data Disclosure Decision (For Product Owner Review Only)

Per *Master Implementation Plan v3.1* §15.6 (`p. 21`), §16 (`pp. 21–22`), §20 (`OD-11`, `p. 25`, Owner Role: **Product Owner**, Deadline: `D5`), and Acceptance Criterion `SYN-01`:

### Proposed `OD-11` Text (Pending Product Owner Confirmation — Not Team-Approved)
- **Decision ID:** `OD-11` — *Availability of Maintenance Practitioner for Label Review (`E6`) and Mandatory Synthetic-Data Disclosure*
- **Observed Evidence State:**
  - All `80` database seed cases in [`030_seed_kb_v2_adapted.sql`](../../database/seed_data/030_seed_kb_v2_adapted.sql) are flagged `is_synthetic = TRUE`, `model_is_illustrative = TRUE`, `source_reliability = 'D'`, reviewed by `'synthetic-seed-v2'`, with `confirmed_cause = NULL` (`005_cases.sql` `A5`).
  - No named external maintenance practitioner review (`E6`) is present in the repository as of `2026-12-23`.
- **Proposed Determination (Subject to Product Owner & Team Confirmation):**
  1. Unless a qualified maintenance practitioner formally reviews and signs off on `WS-10.4a`/`WS-10.4b`/`WS-10.5` labels by `D5`, all Sprint 4 evaluation labels and results **MUST** be published strictly at evidence maturity `E1`/`E2` and explicitly labelled:
     **`"team-labelled, synthetic corpus, not expert-validated (no E6 practitioner sign-off)"`**.
  2. All Demo Org `"VERIFIED"` rows are explicitly disclosed as **"verified for testing only"** — never real plant operational history (`Master Plan` §16, `p. 21`).
  3. All evaluation outputs, benchmark reports ([`render_sprint4_evaluation_report_markdown`](../../services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py)), UI search cards (`SYN-01`), and Sprint 4 handover materials ([`ws14_demo_queries.json`](../../services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json)) **MUST** retain visible `DEMO/SYNTHETIC` and `not expert-validated` disclaimers without claiming real-world diagnostic efficacy.
  4. If a practitioner subsequently reviews a subset of queries/labels before `D10`, **`E6` status applies strictly to those explicitly named & reviewed records only** and must be logged separately.

---

## 2. Ujjwal-Owned & Shared Governance Decision Package (`OD-06`, `OD-07`, `OD-17`, `OD-11`, `OD-05`)

All decisions below remain **`[OPEN] / NOT APPROVED`** until explicitly signed off by the listed owners; nothing here marks any item approved without documented authorization.

| Decision | Exact Proposed Decision | Evaluation Impact If Unresolved / Changed Late | Supporting Repository Evidence | Required Team / Lead Approval |
|---|---|---|---|---|
| **`OD-06`** *(Eval Owner + Team)* | Ratify **Domain 3 rubric `v1.0`** (`RELEVANT` -> binary $R(q)$, `EMPTY_RELEVANT` -> $R(q)=\emptyset$, `UNRESOLVED` -> `WS-10.5` third-reviewer queue; partials/keyword-only excluded), seed cause proxy (`primary_suspected_cause + failure_mode_id + taxonomy_code + RESOLVED` given `confirmed_cause=NULL`), **`MRR@3` (`k = 3`) primary** (`MRR@10` supplementary only), `case_reference ASC` tie-break (`CON-03`), zero-hit `"not computable"`, and `10k`-seed bootstrap CI + exact sign test (`WS-10.1` §6.3, §10, §14). | Changing `confirmed_cause=NULL` handling, $R(q)$ rules, or cutoff after labeling starts invalidates `WS-10.4a`/`10.4b` labels and paired scoring comparisons. | [`WS-10.1_Evaluation_Protocol.md`](./WS-10.1_Evaluation_Protocol.md) §6.3 & §10 (`sha256: 01b9b4ce...` prior baseline), `005_cases.sql` A5, `sprint4_scoring.py`, `57` focused tests. | Ujjwal (`Eval Owner` rubric `v1.0` ready) + Team/Lead ratification of `OD-06` (`CON-01`–`CON-05`, seed proxy). |
| **`OD-07`** *(Eval Owner + Leads)* | Ratify sanitized `40`-query bank (`EQ-01`–`EQ-40`: `32` ranking + `8` behavior; `8` Dev / `32` Test; `7` `NULL`-subsystem probes `EQ-04, 09, 15, 18, 22, 26, 29`; `0` slots in `EQ-COMP :: Capacity & Pressure Controls`; `EQ-36`/`EQ-40` leaks fixed) and retire `17`-query `m08_eval_dataset.json`. | Adding/editing queries or adding `Capacity & Pressure Controls` queries after human review forces partial re-labeling and breaks `query_bank_sha256` (`57a1e74d...`). | [`WS-10.3_Query_Bank_Draft.md`](./WS-10.3_Query_Bank_Draft.md), [`ws10_4a_query_bank.json`](../../services/AI_Retrieval/retrieval/evaluation/ws10_4a_query_bank.json), `ws10_query_bank_audit` (`clean_for_od07_review=true`, `0` leaks). | Ujjwal proposal + Team Lead formal ratification (`OD-07`). |
| **`OD-17`** *(Eval Owner + Leads)* | Ratify the fixed `57` `Demo Org` `VERIFIED + eligible` subset from [`030_seed_kb_v2_adapted.sql`](../../database/seed_data/030_seed_kb_v2_adapted.sql) (`20` Pump, `20` Motor, `17` Comp; excluding `8` `Demo Org` `SUBMITTED` + `15` `Plant B`) under Domain 4 `WS-06` rules, retiring `50`-case `synthetic_cases.json`. | Changing corpus membership or failing shared-DB parity changes $E$ and invalidates blind human pools and `EV-03`. | [`ws10_4a_blind_corpus_snapshot.json`](../../services/AI_Retrieval/retrieval/evaluation/ws10_4a_blind_corpus_snapshot.json) (`corpus_snapshot_sha256: 9eeea33a...`), Domain 4 `WS-06` rules (`WS-10.1` §6.4), `opsense_ws08` `57/57` provenance. | Domain 4 (`WS-06` rules approved only) + Ujjwal / Team Lead `OD-17` ratification + D5/Udit shared `WS-03`/`WS-08` parity confirmation. |
| **`OD-11`** *(Product Owner)* | Confirm practitioner `E6` review status or enforce mandatory `"team-labelled, synthetic corpus, not expert-validated (no E6 practitioner sign-off)"` + `DEMO/SYNTHETIC` disclosures across reports, search UI, and WS-14 handover. | Publishing Sprint 4 results without `OD-11` risks misrepresenting synthetic seed cases as clinical/plant field validation (`SYN-01`). | Section 1 above; `030_seed_kb_v2_adapted.sql` (`is_synthetic=TRUE`, `source_reliability='D'`); [`ws14_demo_queries.json`](../../services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json). | Product Owner (`Ujjwal`) review + Team confirmation. |
| **`OD-05`** *(Eval Owner + Ashi)* | Lock **OR-combined terms + `ts_rank_cd`** as primary FTS baseline SQL in `WS-11.1`, with existing `plainto_tsquery` AND + `ts_rank` as sensitivity baseline (`CON-02`). | `WS-11.1` baseline SQL cannot freeze at `G3`; pre-registered primary vs. sensitivity arm ambiguity remains open. | `Master Plan v3.1` §15.3 (`pp. 19–20`), `WS-10.1` §4.3 & §19 `CON-02`. | Ujjwal (`Eval Owner`) + Ashi Jain (`WS-11` owner) + Lead lock in `WS-11.1`. |
| **`WS-03` / `WS-08` Parity** *(D5 + Udit)* | Confirm D5 `WS-03` shared `opsense` DB cleanup (`F-DB-01` duplicate `015`–`018`) and Udit’s live `8.4`/`8.6` `opsense` embedding parity matching `ws10_4a_blind_corpus_snapshot.json` (`57/57`). | Isolated `opsense_ws08` evidence alone does not prove shared-environment corpus parity before `G3`. | `UDIT_SPRINT4_WS08_STATUS_AND_REMAINING.md`, `WS08_EMBEDDING_PROVENANCE_REPORT.md` (`opsense_ws08` only). | Domain 5 (`Vanshraj R.` / `Shivansh M.`) + Udit Raghuwanshi (`WS-08`). |
| **`WS-10.5` 3rd Reviewer** *(Team Leads)* | Nominate distinct non-Ujjwal, non-Ashi third reviewer per *Master Plan v3.1* §15.6. | Disagreements and `UNRESOLVED` queries in `WS-10.5` remain blocked (`ready_for_g3_freeze: false`). | `WS-10.1` §15.3, `ws10_5_adjudication.py` (rejects Ujjwal/Ashi/AI tokens). | Team Leads + nominated reviewer acceptance. |
