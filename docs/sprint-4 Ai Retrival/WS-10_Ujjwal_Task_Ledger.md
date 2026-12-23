# Sprint 4 — Ujjwal Pandey Official Task Ledger

| Metadata Field | Value |
|---|---|
| **Document ID** | `WS-10_Ujjwal_Task_Ledger` |
| **Owner** | Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval / Evaluation Owner) |
| **Authoritative Sources** | *Sprint 4 Master Implementation Plan v3.1*, *Operational Sense – Sprint 4 Task Allocation*, *Sprint 4: AI Team (Domain 3) Task Breakdown* (`6.5` planned person-days) |
| **Branch / Merge Baseline** | `Sprint-4-Ai-Retrival` (`be48bf94bc91c7b1c67825271f6f3080dffb647b`, plus uncommitted `EV-04`/`EV-06`/`WS-10.5`/`OD-11` hardening) |
| **Allowed Ledger Statuses** | `COMPLETE` · `READY TO EXECUTE` · `WAITING FOR APPROVAL` · `WAITING FOR TEAM DEPENDENCY` · `BLOCKED` |

---

## 1. Sub-Unit Status Matrix (Official Acceptance & Governance Tracking)

| Unit | Deliverable / Sub-Scope | Official Acceptance Criteria | Status | Remaining Action / Blocker & Owner |
|---|---|---|---|---|
| **WS-01 (Offline)** | Ujjwal baseline reproduction (`E2`/`E1` static + offline suites + `030` counts) | `REG-01`, `DR-15`, `DR-18`, `DR-19`, `DR-21` | **`COMPLETE`** | [`WS-01_Ujjwal_Baseline_Reproduction.md`](./WS-01_Ujjwal_Baseline_Reproduction.md) verified (`32` offline `AI_Retrieval` modules pass; `ai-engine 20 passed`) |
| **WS-01 (Live DB)** | Live PostgreSQL + real `intfloat/multilingual-e5-small` baseline check (`E3`/`E4`) | `REG-01`, `EMB-01` | **`BLOCKED`** | No local Docker/`psql`/`.env` or `psycopg`/`pgvector`/`sentence-transformers`; shared `WS-03` DB pending (Domain 5 / Udit) |
| **WS-10.1** | Evaluation protocol document (`v1.2.0-draft`) + repo conflict audit (`CON-01`–`CON-07`) | `EV-01` | **`WAITING FOR APPROVAL`** | Draft complete; requires `D4` advice & team ratification of `OD-05`, `OD-06`, `OD-07`, `OD-17` |
| **WS-10.2** | Query set plan (`v1.0.0-draft`, `EQ-01`–`EQ-40`, `8/32` split, `7` `NULL` slots) | `EV-02` | **`WAITING FOR APPROVAL`** | Plan + audit check complete; requires `OD-07` & `OD-17` sign-off |
| **WS-10.3** | Sanitized `40`-query draft bank (`0` `CASE-*` leaks, `0` duplicates, `0` 6-word copies) | `EV-02`, `SYN-01` | **`WAITING FOR APPROVAL`** | Authored & verified cleanly; requires `OD-07` approval of `40` sanitized texts & `Capacity & Pressure Controls` decision |
| **WS-10.4a (Prep)** | Blind `57`-case corpus extractor, review workbook, review guide, import CLI, validator | `EV-02`, `SYN-01` | **`COMPLETE`** | Tooling & `19` unit/CLI tests complete ([`ws10_4a_labeling.py`](../../services/AI_Retrieval/retrieval/ws10_4a_labeling.py), [`WS-10.4a_Ujjwal_Review_Guide.md`](./WS-10.4a_Ujjwal_Review_Guide.md)) |
| **WS-10.4a (Official Human Review)** | Independent blind human relevance labeling of `EQ-01`–`EQ-32` (`human_reviewed=true`) | `EV-02`, `OD-06`, `OD-07`, `OD-17` | **`WAITING FOR APPROVAL`** | Provisional prep can start locally, but official labeling requires written `OD-06`, `OD-07`, `OD-17` & shared `WS-03`/`WS-08` corpus confirmation *(currently `0 / 32` labeled)* |
| **WS-10.5 (Prep)** | Merge pipeline, Cohen's kappa, distinct third-reviewer guard, template & `merge`/`adjudicate`/`validate` CLI | `EV-02`, §15.6 | **`COMPLETE`** | [`ws10_5_adjudication.py`](../../services/AI_Retrieval/retrieval/ws10_5_adjudication.py) + unit/CLI tests verified |
| **WS-10.5 (Execution)** | Merge `WS-10.4a` + `WS-10.4b` & third-reviewer adjudication of disagreements | `EV-02`, §15.6 | **`WAITING FOR TEAM DEPENDENCY`** | Blocked on Ujjwal (`10.4a`), **Ashi Jain (`WS-10.4b`)**, and assignment of a distinct **third reviewer** |
| **WS-10.6 (Offline Scorer, Adapter & Report)** | `Hit@3`, `Recall@3`, `MRR@10`/`@3`, tie-break, `EV-03` parity, `EV-04` recomputation, `EV-06` Markdown report & `score` CLI | `EV-03`, `EV-04`, `EV-06`, §15.4, §15.7 | **`COMPLETE`** | [`sprint4_scoring.py`](../../services/AI_Retrieval/retrieval/sprint4_scoring.py) + [`ws10_6_runner_adapter.py`](../../services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py) verified offline (`23` scoring/adapter tests: `17` scoring + `6` adapter) |
| **WS-10.6 (Live `WS-11` Integration)** | Score Ashi's live FTS vs. Hybrid `WS-11` outputs under approved `OD-06` rules | `EV-03`, `EV-06`, `EV-07` | **`WAITING FOR TEAM DEPENDENCY`** | Requires `OD-06` lock + **Ashi Jain (`WS-11`)** runner JSON outputs |
| **WS-10.7 (Freeze Tooling)** | Fail-closed G3 gate, `8`-artifact + `22`-migration manifest builder, `freeze` CLI | `EV-01`, `EV-05`, Gate `G3` | **`COMPLETE`** | [`ws10_7_freeze.py`](../../services/AI_Retrieval/retrieval/ws10_7_freeze.py) + fixture tests verified |
| **WS-10.7 (Gate G3 Execution)** | Freeze official Sprint 4 protocol, queries, adjudicated labels, baseline SQL & hashes | Gate `G3`, `EV-01`, `EV-05`, `EV-07` | **`BLOCKED`** | `10` unmet blockers (`OD-05`–`OD-17`, `WS-03`/`WS-08`, `WS-10.4a`, `WS-10.4b`, `WS-10.5`, `WS-11.1`) |
| **WS-14 (Offline Demo Queries)** | `6` synthetic demo queries (`DEMO-Q01`–`DEMO-Q06`) mapped to §19.1 Steps `4`–`8`, `0` `Test` leakage | `SYN-01`, `DEMO-01`, §19.1 | **`COMPLETE`** | [`ws14_demo_queries.json`](../../services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json) + handover doc + leakage tests verified |
| **WS-14 (Live E2E Rehearsal)** | Live clean-checkout demo rehearsal with integrated backend/frontend/DB | `DEMO-01`, `E2E-01` | **`WAITING FOR TEAM DEPENDENCY`** | Requires `WS-03` (D5), `WS-04` (D2), `WS-05` (D1), `WS-12`/`WS-14` (D6 Vishwajeet) |
| **Decision Governance (`OD-11` / Sign-Off Pack)** | Product Owner synthetic-data disclosure draft (`OD-11`) & `OD-05`..`OD-17` request | `OD-11`, `SYN-01`, §20 | **`READY TO EXECUTE`** | [`WS-10_Decision_Requests_and_OD11_Draft.md`](./WS-10_Decision_Requests_and_OD11_Draft.md) prepared for Product Owner review and team send-out |
