# WS-13 / WS-10 — AI & Intelligent Retrieval Evaluation Reproducibility & Handover Pack

| Field | Value |
|---|---|
| **Workstream** | Sprint 4 Domain 3 (`AI & Intelligent Retrieval`) — `WS-10` & Ujjwal `WS-13` Contribution |
| **Owner** | Ujjwal Pandey |
| **Status** | Tooling, Protocol Drafts, First-Pass Labels (`32/32` Provisional), & Offline Tests Complete; **Gate G3 Open (`g3_ready: false`)** |
| **Live DB / Live Benchmark Evidence** | **Not Yet Executed** (Pending `OD-05`, `OD-06`, `OD-07`, `OD-17`, Ashi `WS-10.4b`, `WS-10.5` 3rd-Reviewer Adjudication, `WS-03`/`WS-08` Shared DB Parity, & Gate `G3` Freeze) |

---

## 1. Evaluation Purpose and Scope

### What This Evaluation Measures
- **Head-to-head ranking quality** between **Hybrid retrieval** (dense semantic `pgvector` similarity + PostgreSQL full-text search) and the **PostgreSQL FTS baseline** on identical filtered candidate universes (`EV-03`), measured primarily with **`MRR@3`** and supporting metrics **`Hit@3`**, **`Recall@3`**, and supplementary diagnostic **`MRR@10`**.
- **Retrieval safety & constraint adherence** on separate non-ranking **behavior queries (`EQ-33`–`EQ-40`)**: cross-asset leakage prevention, row-level tenant isolation (`RLS`), withdrawn/unverified case quarantine, and non-diagnostic chatter handling.
- **Latency comparison (`EV-06`)**: separate warm and cold per-query `p50`, `p95`, and `mean` millisecond timings alongside hardware specification (`hardware_spec`) and query-embedding timing transparency (`includes_query_embedding_time`).

### What This Evaluation Does NOT Establish
- **Does not prove production clinical/maintenance accuracy:** The evaluation corpus (`57` eligible `Demo Org` cases from `030_seed_kb_v2_adapted.sql`) is a **synthetic corpus** with **team-labeled** relevance judgments (`0/57` practitioner `E6` sign-off unless `OD-11` practitioner review is completed).
- **Does not prove large-sample statistical precision:** With `32` ranking queries (`6` `Dev`, `26` `Test`), paired comparisons (`exact_two_sided_sign_test`, `10,000`-resample bootstrap CI) indicate direction only.
- **Offline dry-runs do not prove live retrieval quality:** All locally executed checks and fixture runs validate scorer arithmetic, schema contracts, fail-closed gates, and report adapters—never live PostgreSQL/`pgvector`/`e5` retrieval performance.

---

## 2. Complete WS-10 & Evaluation Artifact Inventory

| Task / Area | Artifact Path | Purpose | Current Status |
|---|---|---|---|
| `WS-10.1` Protocol | `docs/sprint-4 Ai Retrival/WS-10.1_Evaluation_Protocol.md` | Evaluation methodology `v1.2.0-draft`, §6.3 proxy rubric, §6.4 D4 `WS-06` rules, `EV-01`–`EV-07` | Draft (`OD-06` open) |
| `WS-10.2` Query Plan | `docs/sprint-4 Ai Retrival/WS-10.2_Query_Set_Plan.md` | `40`-slot matrix (`32` ranking / `8` behavior), `Dev`/`Test` split (`8`/`32`), `7` `NULL` subsystem slots | Draft (`OD-07`/`OD-17` open) |
| `WS-10.3` Query Bank | `docs/sprint-4 Ai Retrival/WS-10.3_Query_Bank_Draft.md`, `services/AI_Retrieval/retrieval/evaluation/ws10_4a_query_bank.json`, `services/AI_Retrieval/retrieval/ws10_query_bank_audit.py` | Sanitized `EQ-01`–`EQ-40` queries (`DRAFT_PENDING_OD07`) + zero-leakage/anti-copy audit CLI | Engineering complete / Draft (`OD-07` open) |
| `WS-10.4a` First-Pass Labels | `services/AI_Retrieval/retrieval/ws10_4a_labeling.py`, `services/AI_Retrieval/retrieval/evaluation/ws10_4a_blind_corpus_snapshot.json`, `services/AI_Retrieval/retrieval/evaluation/ws10_4a_ujjwal_labels.json`, `docs/sprint-4 Ai Retrival/WS-10.4a_Human_Review_Execution_Pack.md` | Blind `57`-case `Demo Org` snapshot, `32/32` human-reviewed provisional labels (`33` links; `human_reviewed=true`), strict sealed-AI isolation | First-pass complete (**Provisional — Not Gold**) |
| `WS-10.4b` Independent Labels *(Ashi)* | `docs/sprint-4 Ai Retrival/WS-10.4b_Independent_Labels.csv` | Required canonical CSV for Ashi Jain's independent blind labeling (`EQ-01`–`EQ-32`) | **Pending Ashi (`0/32` data rows; header only)** |
| `WS-10.5` Adjudication | `services/AI_Retrieval/retrieval/ws10_5_adjudication.py`, `docs/sprint-4 Ai Retrival/WS-10.5_Adjudication_Contract.md` | Label merge, Cohen's `kappa`, pair-level disagreement detection, distinct 3rd-reviewer enforcement, bundle validation | Tooling complete / Execution blocked on `WS-10.4b` + 3rd reviewer |
| `WS-10.6` Scorer & Adapter | `services/AI_Retrieval/retrieval/sprint4_scoring.py`, `services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py`, `services/AI_Retrieval/retrieval/sprint4_report.py`, `docs/sprint-4 Ai Retrival/WS-10.6_Scoring_Contract.md`, `docs/sprint-4 Ai Retrival/WS-10.6_Offline_Rehearsal_Report.md` | Pure metric engine (`Hit@3`, `Recall@3`, `MRR@3`, `MRR@10`), `EV-03` parity, `EV-04` verification, UUID-to-`case_reference` bridge, `--runner-json` CLI, `sprint4_report.py` normalization & failure analysis | Complete (Offline verified) / Live scoring pending G3 & `WS-11` |
| `WS-10.7` Gate G3 Freeze | `services/AI_Retrieval/retrieval/ws10_7_freeze.py`, `docs/sprint-4 Ai Retrival/WS-10.7_G3_Freeze_Checklist.md`, `docs/sprint-4 Ai Retrival/WS-10_G3_Closure_and_Decision_Packet.md` | Fail-closed G3 checker (rejects draft protocols, placeholder/missing `OD-09` revisions, draft `baseline_sql`, missing adjudication) & SHA-256 freeze manifest builder | Tooling complete / G3 blocked |
| `WS-14` Demo Fixture | `services/AI_Retrieval/retrieval/evaluation/ws14_demo_queries.json`, `docs/sprint-4 Ai Retrival/WS-14_Demo_Queries_Handover.md` | `DEMO-Q01`–`DEMO-Q06` (`SYNTHETIC`, `0` held-out `Test` leakage) | Fixture complete / Clean-checkout demo pending |

---

## 3. Execution Instructions

### Environment & PYTHONPATH (Windows / PowerShell)
Run commands from `services/AI_Retrieval` (or set `$env:PYTHONPATH = "services/AI_Retrieval"` from the repository root). Offline evaluation tooling uses Python standard library (`Python 3.14.7`, `pytest 8.3.4`) and requires no live database connection.

### Validation Commands (Pre-Freeze / Offline)
```powershell
$env:PYTHONPATH = "services/AI_Retrieval"

# 1. Query bank audit (anti-copy / leakage / split balance)
python -m retrieval.ws10_query_bank_audit

# 2. First-pass WS-10.4a completeness check
python -m retrieval.ws10_4a_labeling validate --require-complete

# 3. WS-10.5 merge readiness (expected EXIT 1 until Ashi populates WS-10.4b_Independent_Labels.csv)
python -m retrieval.ws10_5_adjudication check-readiness

### Clean-Checkout Reproduction & Validation Commands (Pre-Freeze / Offline)
From a fresh checkout of the branch, set `PYTHONPATH=services/AI_Retrieval` (Linux/macOS: `export PYTHONPATH=services/AI_Retrieval`; PowerShell: `$env:PYTHONPATH = "services/AI_Retrieval"`) and execute:
```powershell
$env:PYTHONPATH = "services/AI_Retrieval"

# 1. Query bank audit (anti-copy / leakage / split balance)
python -m retrieval.ws10_query_bank_audit

# 2. First-pass WS-10.4a completeness check
python -m retrieval.ws10_4a_labeling validate --require-complete

# 3. WS-10.5 merge readiness (expected EXIT 1 until Ashi populates WS-10.4b_Independent_Labels.csv)
python -m retrieval.ws10_5_adjudication check-readiness

# 4. Gate G3 readiness check (expected EXIT 1 until all G3 blockers clear)
python -m retrieval.ws10_7_freeze check-readiness

# 5. Core Sprint 4 offline unit & integration tests (incl. WS-10, WS-11 utilities, WS-14 demo anti-leakage)
python -m pytest services/AI_Retrieval/tests/test_ws10_query_bank_audit.py `
  services/AI_Retrieval/tests/test_ws10_4a_labeling.py `
  services/AI_Retrieval/tests/test_ws10_5_adjudication.py `
  services/AI_Retrieval/tests/test_sprint4_scoring.py `
  services/AI_Retrieval/tests/test_ws10_6_adapter.py `
  services/AI_Retrieval/tests/test_ws10_7_freeze.py `
  services/AI_Retrieval/tests/test_ws14_demo_queries.py `
  services/AI_Retrieval/tests/test_sprint4_negative.py `
  services/AI_Retrieval/tests/test_sprint4_utilities.py `
  services/AI_Retrieval/tests/test_ws10_advanced_qa.py `
  services/AI_Retrieval/tests/test_repository_sql.py -q
```

### Synthetic Dry-Run Verification (Observed Results on Current Branch — 20-Case Matrix)
Executed controlled fixture validation against `ws10_6_runner_adapter`, `sprint4_report`, and CLI `python -m retrieval.ws10_6_runner_adapter score --runner-json ...` (**SYNTHETIC FIXTURES — NOT LIVE RETRIEVAL EVIDENCE**):
- **Fixture A (`Dev` split, `5` answerable covering ranks `1`, `3`, `4`, `10`, complete miss, Hybrid win, FTS win, Tie + `1` empty `R(q)` exclusion `EQ-30`):** Verified hand calculations vs actual outputs to `< 1e-12`:
  - `Hybrid`: `Hit@3 = 0.4` (`2/5`), `Recall@3 = 0.4` (`2/5`), `MRR@3 = 0.4` (`(1 + 0 + 0 + 1 + 0)/5`), `MRR@10 = 0.47` (`(1 + 0.25 + 0.1 + 1 + 0)/5`), `n_answerable = 5`, `n_empty_relevance = 1`.
  - `FTS`: `Hit@3 = 0.8` (`4/5`), `Recall@3 = 0.8` (`4/5`), `MRR@3 = 0.5333333333333333` (`(1/3 + 0 + 1 + 1 + 1/3)/5`), `MRR@10 = 0.5333333333333333`.
  - Paired `MRR@3` W/L/T: `wins = 1`, `losses = 2`, `ties = 2`.
  - Missing `per_query_metadata` guard in `sprint4_report.py`: emits `INSUFFICIENT EVIDENCE` (never mislabeled as retrieval miss).
- **Fixture B (`Test` split, `26` ranking queries incl. 2-relevant `EQ-19` + zero-baseline FTS, via `--runner-json` CLI):**
  - `EQ-19` (`2` relevant cases, placed at ranks `2` and `5`): `Hit@3 = 1.0`, `Recall@3 = 0.5`, `MRR@3 = 0.5`, `MRR@10 = 0.5`.
  - `Hybrid` aggregates: `Hit@3 = 0.5` (`13/26`), `Recall@3 = 0.4807692307692308` (`12.5/26`), `MRR@3 = 0.4807692307692308` (`12.5/26`), `MRR@10 = 0.48846153846153845` (`12.7/26`).
  - `FTS` aggregates: all `0.0`; `relative_lift[*].status = "not_computable_zero_baseline"`.
- **Fail-Closed & Determinism Checks Passed (`8/8`):** deterministic byte-identical CLI reruns (`sha256: 926899fdd8ae48f759710afbeabeade352ce84daeb1a3b3061e27d643e6c9e2f`), provisional labels rejected by `--require-adjudicated`, `UNRESOLVED` adjudication rejected, malformed JSON rejected, invalid UTF-8 rejected, duplicate query rejected, missing query ID rejected, and invalid `rank` rejected.

### Post-G3 Live Benchmark Scoring Command (Run ONLY After Gate G3 Freeze + Live `WS-11` Execution)
```powershell
python -m retrieval.ws10_6_runner_adapter score `
  --labels services/AI_Retrieval/retrieval/evaluation/ws10_5_adjudicated_labels.json `
  --runner-json <path-to-live-sprint4_retrieval_results.json> `
  --split Test `
  --require-adjudicated `
  --hardware-spec "<exact CPU/RAM/Docker host spec>" `
  --query-embedding-time-included true `
  --baseline-label "<OD-05 approved baseline SQL label>" `
  --out services/AI_Retrieval/outputs/sprint4/ws11_eval_report.json `
  --markdown-out services/AI_Retrieval/outputs/sprint4/ws11_eval_report.md
```
And optionally generate the WS-11 failure-analysis report from the scored JSON:
```powershell
python -m retrieval.sprint4_report --input services/AI_Retrieval/outputs/sprint4/ws11_eval_report.json --output services/AI_Retrieval/outputs/sprint4/ws11_failure_analysis_report.md
```

---

## 4. Ground-Truth Integrity Rules

1. **First-Pass vs. Independent Labels:** `ws10_4a_ujjwal_labels.json` (`32/32` `LABELED`, `human_reviewed=true`) represents Ujjwal's independent first-pass review only. Ashi's `WS-10.4b_Independent_Labels.csv` must be completed independently and blindly without copying `WS-10.4a` or using retrieval outputs.
2. **Provisional vs. Adjudicated Gold Labels:** Official `Test`-split evaluation requires `--require-adjudicated` with `WS-10.5` adjudicated output (`adjudication_status` in `{"AGREED", "ADJUDICATED_BY_THIRD_REVIEWER"}`) containing both labelers' identities and a distinct third human reviewer (`third_reviewer_id != first_labeler_id`, `third_reviewer_id != second_labeler_id`) whenever `WS-10.4a` and `WS-10.4b` disagree.
3. **Strict Prohibition on Fabricating / Downgrading Incomplete States:**
   - Queries with `UNRESOLVED`, unreviewed, or incomplete adjudication status are rejected fail-closed (`ScoringValidationError`, CLI exit `1`)—never coerced to irrelevant (`R(q) = []`) or silently skipped.
   - In `sprint4_report.py`, missing `per_query_metadata` keeps `relevant_case_ids = None` and renders `INSUFFICIENT EVIDENCE` rather than mislabeling missing ground truth as a retrieval miss.
   - AI-assisted sealed drafts (`ws10_4a_ai_assisted_*.csv`) can never substitute for human labels (`FORBIDDEN_LABELER_TOKENS` enforced).

---

## 5. Implemented Metric Definitions (`sprint4_scoring.py`)

All definitions match `sprint4_scoring.py` and `WS-10.1_Evaluation_Protocol.md`:
- **Ranking Depth / Cutoffs:** `Hit@3`, `Recall@3`, and primary `MRR@3` evaluate `top-3` (`k = 3`); supplementary `MRR@10` evaluates `top-10` (`diagnostic_mrr_k = 10`). Ranking deduplication rejects duplicate returned IDs and unknown/ineligible IDs against `EV-03` `eligible_candidate_ids`.
- **Tie-Breaking:** `normalize_scored_candidates` sorts descending by finite score (`math.isfinite`), then ascending by `case_reference` (default `tie_break_key="case_reference"`, configurable `"case_id"`).
- **Per-Query Formulas (for answerable queries with $|R(q)| > 0$):**
  - `Hit@3`: `1.0` if `set(ranked[:3]) & R(q)` is non-empty, else `0.0`.
  - `Recall@3`: `len(set(ranked[:3]) & R(q)) / len(R(q))`.
  - `MRR@K`: `1.0 / rank` of the earliest relevant case in `ranked[:K]` (`1`-indexed), else `0.0`.
- **Empty Relevant Set (`R(q) = []` with `empty_relevance_confirmed=True`):** Tracked in `n_empty_relevance` and **excluded from the `n_answerable` mean denominator**.
- **Paired Comparison (`EV-03` + `EV-04`):** Both arms must have identical `query_id` sets, identical normalized `filters`, and identical `eligible_candidate_ids` sets. Hybrid runs with `fallback_used=True` fail closed (`ParityMismatchError`). Paired significance uses `exact_two_sided_sign_test` and `10,000`-iteration fixed-seed `bootstrap_mean_diff_ci` (`seed=42`). Zero baselines report `status = "not_computable_zero_baseline"` rather than dividing by zero.
- **Deterministic Serialization:** `serialize_results_deterministic` outputs sorted-key UTF-8 JSON with `EV-04` independent recomputation verification (`ev04_recomputation_verified=True`).

---

## 6. Reproducibility & Traceability

Every official G3 freeze manifest (`ws10_7_freeze.py`) and scored evaluation report records:
- Canonical `query_bank_sha256`, `corpus_snapshot_sha256`, `labels_sha256` / `adjudicated_labels_sha256`, protocol SHA-256, baseline SQL SHA-256 (`baseline_sql`), and ordered top-level SQL migration SHA-256 digests (all top-level `*.sql` files under `database/migrations`, recorded dynamically).
- Pinned embedding model identifier and immutable commit SHA (`OD-09`), plus `ScoringConfig` parameters (`primary_mrr_k=3`, `diagnostic_mrr_k=10`).
- **Frozen manifest immutability & verification:** `ws10_7_freeze.py freeze` refuses to overwrite an existing `G3_FROZEN` manifest file, and `python -m retrieval.ws10_7_freeze verify-manifest --manifest <g3_freeze_manifest.json>` re-verifies `freeze_bundle_sha256` and every recorded artifact SHA-256 digest on disk.
- Re-running `ws10_6_runner_adapter score --runner-json ...` on identical inputs produces byte-identical JSON (`sha256` verified in Section 3 above).

---

## 7. Evidence Boundaries & Owner-Wise Next Actions

| Evidence Category | Honest Status |
|---|---|
| Automated unit & contract tests | **Verified locally** (run post-edit test commands cleanly) |
| Controlled synthetic dry-run | **Verified locally** (hand-calculated vs actual `Hit@3`, `Recall@3`, `MRR@3`, `MRR@10`, determinism verified) |
| `WS-10.4a` first-pass human labels | **Complete (`32/32` Provisional — Not Adjudicated Gold)** |
| `OD-05`, `OD-06`, `OD-07`, `OD-09`, `OD-11`, `OD-16`, `OD-17` approvals | **Pending Team / Lead / PO Governance Sign-Off** |
| `WS-10.4b` independent blind labels | **Pending Ashi Jain (`0/32`)** |
| `WS-10.5` third-reviewer adjudication | **Pending `WS-10.4b` + Nominated Third Reviewer** |
| Gate `G3` Freeze (`WS-10.7`) | **Blocked (`g3_ready: false`)** |
| Live PostgreSQL / `pgvector` benchmark (`WS-11` + `WS-10.6` Test split) | **Pending Gate G3 Freeze & Shared DB (`WS-03`/`WS-08`)** |

### Pending External Actions Before Post-G3 Scoring
1. **Team / Leads / PO:** Formally approve `OD-05`, `OD-06`, `OD-07`, `OD-11`, `OD-17`, pin `OD-09`/`OD-16`, and nominate a distinct `WS-10.5` third reviewer.
2. **Ashi Jain (`D3`):** Complete independent blind `docs/sprint-4 Ai Retrival/WS-10.4b_Independent_Labels.csv` (`32/32`) and finalize approved `OD-05` SQL artifact (`WS-11.1`).
3. **Udit Raghuwanshi (`D3`) + Domain 5:** Confirm `57/57` `Demo Org` corpus/embedding parity and pinned model revision on the shared DB (`WS-03`/`WS-08`).
4. **Ujjwal Pandey (`WS-10.5` -> `WS-10.7` -> `WS-10.6`):** Execute `ws10_5_adjudication merge`/`adjudicate` -> `ws10_7_freeze freeze` -> `ws10_6_runner_adapter score --runner-json <live-output.json> --split Test --require-adjudicated` once prerequisites clear.
