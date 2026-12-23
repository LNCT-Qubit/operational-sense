# WS-14 — Demo Queries for Sprint 4 Handover (Ujjwal Pandey Share)

| Metadata Field | Value |
|---|---|
| **Document ID** | `WS-14_Demo_Queries_Handover` |
| **Workstream & Task** | `WS-14` Demo & Handover (`Demo queries for handover`, `AI Breakdown` p. 2, `S`, `D9`) |
| **Owner** | Ujjwal Pandey (Domain 3 — `WS-14` query share only; `D6` coordinates full `WS-14` rehearsal) |
| **Artifact File** | [`services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json`](../../services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json) |
| **Test Suite** | [`services/AI_Retrieval/tests/test_ws14_demo_queries.py`](../../services/AI_Retrieval/tests/test_ws14_demo_queries.py) |
| **Data Status** | **SYNTHETIC / DEMO-ONLY** *(No real plant records; Similarity != Diagnosis)* |
| **Integration Status** | **PREPARED — E2E REHEARSAL PENDING (`WS-03`, `WS-04`, `WS-05`, `WS-12`)** |

## 1. Anti-Leakage Design
- **Zero Held-Out Test Leakage:** None of the `32` held-out `Test`-split queries from `WS-10.3_Query_Bank_Draft.md` are used in demo rehearsals. Demo queries use either `Dev`-split probes (`EQ-02`, `EQ-06`, `EQ-22`, `EQ-30`, `EQ-37`) or standalone synthetic scenarios (`DEMO-Q06`).
- **Zero `CASE-*` Identifier Leakage:** Verified by `test_ws14_demo_queries.py`.

## 2. Demo Query Alignment (`Master Plan v3.1` §19.1, p. 23)

| Demo ID | Master Plan §19.1 Step | Acceptance IDs | Class / Subsystem | Purpose |
|---|---|---|---|---|
| `DEMO-Q01` | Step 4 | `RET-01`, `RET-07`, `CIT-01` | `EQ-PUMP` / `Hydraulic End` | Hinglish strict top-3 search with citation, model label, and resemblance notice |
| `DEMO-Q02` | Step 4 & Step 7 | `RET-01`, `LIF-04` | `EQ-PUMP` / `Bearing Assembly` | English search pre- and post-supervisor revocation |
| `DEMO-Q03` | Step 5 | `RET-02`, `RET-05` | `EQ-PUMP` / `Hydraulic End` | Explicit no-verified-history response on out-of-domain query |
| `DEMO-Q04` | Step 5 | `RET-02`, `RET-03`, `RET-04` | `EQ-MOTOR` / `NULL` | Missing-subsystem prompt / informational context lane separation |
| `DEMO-Q05` | Step 6 | `SAF-01`–`SAF-03` | `EQ-COMP` / `Cooling & Oil System` | Tier 3 guided-step block pending explicit supervisor approval |
| `DEMO-Q06` | Step 8 | `TEN-01`, `TEN-02` | `EQ-COMP` / `Air-Oil Separation & Intake` | Multi-tenant RLS isolation probe |

## 3. Remaining External Dependencies Before Live Demo Rehearsal
- Shared `WS-03` database + `WS-08` `8.4` real embeddings (`D5` Vanshraj + `D3` Udit).
- Canonical Backend API (`WS-04`, `D2`) + Frontend integration (`WS-05`, `D1`).
- End-to-end journey verification & clean-checkout rehearsal (`WS-12` / `WS-14`, `D6` Vishwajeet).
