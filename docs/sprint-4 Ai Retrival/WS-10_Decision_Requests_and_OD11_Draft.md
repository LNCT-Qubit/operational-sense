# Sprint 4 — Open Decision Requests & `OD-11` Synthetic-Data Disclosure Draft

| Metadata Field | Value |
|---|---|
| **Document ID** | `WS-10_Decision_Requests_and_OD11_Draft` |
| **Prepared By** | Ujjwal Pandey (Evaluation Owner / Product Owner review draft) |
| **Branch / Baseline** | `Sprint-4-Ai-Retrival` (`be48bf94bc91c7b1c67825271f6f3080dffb647b`) |
| **Governance Status** | **DRAFT FOR PRODUCT OWNER & TEAM REVIEW — NOT APPROVED / NOT RATIFIED** |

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

## 2. Open Evaluation & Corpus Sign-Off Requests (`OD-05`, `OD-06`, `OD-07`, `OD-17`, `WS-03`/`WS-08`)

| Decision | Exact Question Requiring Written Ratification | Current Draft Default & SHA-256 | Owners |
|---|---|---|---|
| **`OD-17`** | Confirm `57` `Demo Org` `VERIFIED + eligible` cases in `030_seed_kb_v2_adapted.sql` (`20` Pump, `20` Motor, `17` Comp; excluding `8` `SUBMITTED` + `15` Plant B) as evaluation corpus $E$, retiring `synthetic_cases.json` (`50`). | `030_seed_kb_v2_demo_org_verified_v1` (`sha256: 9eeea33a...`) — **`PROVISIONAL_PENDING_OD17_AND_SHARED_WS03_DB`** | Evaluation Owner + Team Leads |
| **`OD-07`** | Confirm sanitized `EQ-01`–`EQ-40` (`32` ranking + `8` behavior; `8` Dev / `32` Test; `7` `NULL`-subsystem probes `EQ-04, 09, 15, 18, 22, 26, 29`; `0` slots in `EQ-COMP :: Capacity & Pressure Controls`; `EQ-36`/`EQ-40` leaks fixed) and retire `m08_eval_dataset.json` (`17`). | `WS-10.3_v1.0.0-draft` (`sha256: 57a1e74d...`) — **`DRAFT_PENDING_OD07`** | Evaluation Owner + Team Leads |
| **`OD-06`** | Confirm binary $R(q)$ via `primary_suspected_cause + failure_mode_id + taxonomy_code + observed_outcome='RESOLVED'` (due to `confirmed_cause=NULL`), `K=10` (`MRR@10`) primary vs. `MRR@3` (`CON-01`), deterministic tie-break (`case_reference ASC` vs. `case_id ASC`, `CON-03`), zero-hit rule, and paired stats (`CON-05`). | `WS-10.1_Evaluation_Protocol.md` `v1.2.0-draft` (`sha256: 01b9b4ce...`) — **`DRAFT_PENDING_OD06`** | Evaluation Owner + Team |
| **`OD-05`** | Confirm primary FTS baseline (`OR` stop-word-removed + `ts_rank_cd`) vs. existing `plainto_tsquery` `AND + ts_rank` sensitivity variant (`CON-02`). | Master Plan §15.3 proposal (**OR primary + AND sensitivity**) — **`PENDING_OD05`** | Evaluation Owner + Ashi (`WS-11`) |
| **`WS-03` / `WS-08` Parity** | Confirm D5 `WS-03` shared `opsense` DB cleanup (`F-DB-01` duplicate `015`–`018`, `F-DB-04`) and confirm Udit's live `8.4`/`8.6` `embed_cases` + `provenance_report` match the exact `57` `Demo Org` cases tested in `opsense_ws08`. | Isolated `opsense_ws08` `57/57` verified; shared `opsense` **`PENDING`** | Vanshraj (D5) + Udit (`WS-08`) |
| **`WS-10.5` Reviewer** | Nominate distinct **third reviewer** (neither Ujjwal Pandey nor Ashi Jain) per *Master Plan v3.1* §15.6. | Unassigned (**`PENDING`**) | Team Leads |
