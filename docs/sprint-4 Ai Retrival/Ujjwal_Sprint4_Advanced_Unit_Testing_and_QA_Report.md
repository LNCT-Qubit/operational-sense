# Operational Sense Sprint 4 — Ujjwal Pandey Advanced Unit Testing & Independent QA Report

| Field | Value |
|---|---|
| **Repository** | `LNCT-Qubit/operational-sense` |
| **Branch / Baseline HEAD** | `Sprint-4-Ai-Retrival` @ `34e731971561c6d4a7f91b3cb038185090318de0` (ahead 2 of `origin/Sprint-4-Ai-Retrival` `02da22ad2aafb82728d9abb20ff2ea8457bd057b`) |
| **Role & Owner Audited** | Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval: `WS-10.1`–`WS-10.7`, `WS-14` demo query fixtures) |
| **Campaign Scope** | Deep static audit, TDD defect hunting & surgical fixes (`DEF-01`–`DEF-05`), Boundary/Equivalence/Negative/Property-Based/Metamorphic/11-Blocker Ablation testing (`test_ws10_advanced_qa.py`), stdlib `trace` statement coverage, and controlled reversible mutation testing (`MUT-01`–`MUT-10`) |
| **Environment & Tooling** | Python `3.14.7`, `pytest 8.3.4`, `pytest-asyncio 1.4.0`, `pytest-mock 3.14.0`; `coverage`, `hypothesis`, `mutmut`, `mypy`, and `ruff` **not installed** (coverage measured via stdlib `trace` + `ast`; property tests use deterministic fixed-seed `random.Random`; mutations run reversibly in memory-verified `try/finally` harness) |
| **Commit / Governance Notice** | No changes staged, committed, pushed, merged, or approved. All labels remain **provisional** (`WS-10.4a` first-pass complete; `WS-10.4b`, third-reviewer adjudication, `OD-05`/`OD-06`/`OD-07`/`OD-09`/`OD-17`, shared `WS-03` DB parity, `WS-11` live retrieval runs, and Gate `G3` freeze remain **BLOCKED**) |

---

## 1. Executive Summary

An independent, enterprise-grade unit-testing and QA campaign was executed across Ujjwal Pandey's Sprint 4 codebase (`sprint4_scoring.py`, `ws10_query_bank_audit.py`, `ws10_4a_labeling.py`, `ws10_5_adjudication.py`, `ws10_6_runner_adapter.py`, `ws10_7_freeze.py`, and `ws14_demo_queries.json`).

Key verified outcomes:

- **Suite Expansion & Execution:** Added `17` advanced unit tests in [`services/AI_Retrieval/tests/test_ws10_advanced_qa.py`](../../services/AI_Retrieval/tests/test_ws10_advanced_qa.py), bringing the focused Sprint 4 suite from **`84` baseline tests** (`65` Ujjwal WS-10/WS-14 + `19` `test_sprint4_negative.py`/`test_sprint4_utilities.py`) to **`101` passing tests (`0` failed, `0` skipped)** alongside **`20` passing tests (`0` failed, `0` skipped)** in `services/ai-engine/tests`. *(Note: full unfiltered `services/AI_Retrieval/tests` directory collection still stops on the pre-existing `test_sprint3_retrieval_integration.py:12` `ImportError: cannot import name 'BACKGROUND_NOTICE' from 'retrieval.search'` unrelated to Sprint 4.)*
- **Real Code Defects Discovered & Fixed (`DEF-01`–`DEF-05`):** Five concrete fail-closed/validation defects were reproduced via failing TDD tests first and surgically resolved across `sprint4_scoring.py`, `ws10_5_adjudication.py`, `ws10_6_runner_adapter.py`, and `ws10_7_freeze.py` without changing official metric math, protected datasets, or teammate-owned code.
- **Statement Coverage (`trace`):** **`2274 / 2586` executable statements (`87.94%`)** executed across the six Ujjwal Python modules (`85.16%` to `92.90%` per module; branch coverage not measurable without `coverage.py`).
- **Mutation Testing (`MUT-01`–`MUT-10`):** `10 / 10` controlled reversible mutations across all six modules were **KILLED (`0` survived)** after `MUT-05` initially exposed a missing isolated single-factor `CASE-*` leak assertion in the query-bank audit tests and triggered immediate test hardening.
- **Governance & Data Integrity Preserved:** All `11` Gate `G3` blockers remain active (`g3_ready=false`, exit `1`); `WS-10.5` merge readiness remains blocked (`ws10_5_merge_ready=false`, exit `1` on empty `WS-10.4b_Independent_Labels.csv`); `WS-10.4a` validation passes at `32/32` labeled ranking queries (`33` relevant links), `0` pending, `0` unresolved, `8/8` behavior non-ranking, `0` import drift, and **zero protected files were altered**.

---

## 2. Scope & Ownership Boundary Verification

Ujjwal Pandey's verified Sprint 4 modules and artifacts covered in this QA campaign:

| Component | Path | Status / Role |
|---|---|---|
| Scoring Core | `services/AI_Retrieval/retrieval/sprint4_scoring.py` | Ujjwal-authored (`2a05cb3`, `f14c94e`); hardened for `DEF-01`, `DEF-02` |
| Query Bank Audit | `services/AI_Retrieval/retrieval/ws10_query_bank_audit.py` | Ujjwal-owned `WS-10.2`/`WS-10.3` audit; hardened by `MUT-05` test |
| Blind Labeling CLI & Validators | `services/AI_Retrieval/retrieval/ws10_4a_labeling.py` | Ujjwal-owned `WS-10.4a` workflow & sealed AI comparison |
| Adjudication Tooling | `services/AI_Retrieval/retrieval/ws10_5_adjudication.py` | Ujjwal-owned `WS-10.5` dual-labeler merge & CLI; hardened for `DEF-04` |
| Runner Adapter & Reporter | `services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py` | Ujjwal-owned `WS-10.6` bridge & EV-06 latency summary; hardened for `DEF-03` |
| Gate `G3` Freeze Validator | `services/AI_Retrieval/retrieval/ws10_7_freeze.py` | Ujjwal-owned `WS-10.7` readiness & manifest builder; hardened for `DEF-05` |
| Advanced QA Test Suite | `services/AI_Retrieval/tests/test_ws10_advanced_qa.py` | Newly added (`17` advanced tests) |

Protected files strictly preserved unmodified relative to `HEAD` (`34e7319`):
`ws10_4a_ujjwal_labels.json`, `ws10_4a_query_bank.json`, `WS-10.3_Query_Bank_Draft.md`, `WS-10.1_Evaluation_Protocol.md`, `WS-10.4a_Blind_Review_Sheet.md`, `WS-10.4a_Human_Review_Execution_Pack.md`, both `WS-10.4b_Independent_Labels.csv` paths, `sprint4_runner.py`, `embedding_config.py`, and `decision-log.md`.

---

## 3. Baseline vs. Post-QA Test Metrics

| Metric / Check | Pre-Campaign Baseline (`34e7319`) | Post-QA Final State | Notes |
|---|---|---|---|
| Sprint 4 Ujjwal Test Files | `7` files (`65` tests passed) | `8` files (`82` tests passed) | Added `test_ws10_advanced_qa.py` (`17` tests) |
| Combined Focused Sprint 4 Suite (`9` -> `10` files) | `84` passed (`7.20s`), `0` failed, `0` skipped | `101` passed, `0` failed, `0` skipped | Includes `19` tests in `test_sprint4_negative.py` + `test_sprint4_utilities.py` |
| AI Engine Suite (`services/ai-engine/tests`) | `20` passed (`1.38s`), `0` failed | `20` passed, `0` failed | Confirmed clean |
| Confirmed Code Defects Fixed | `0` tracked before campaign | `5` fixed (`DEF-01`–`DEF-05`) | Every fix preceded by failing TDD test |
| Mutation Score (`10` targeted mutants) | Not run (`MUT-05` would survive) | `10 / 10` killed (`0` survived) | `100%` kill rate on `10` executed mutants |

---

## 4. Defect Register (`DEF-01` through `DEF-05`)

Each defect was verified empirically against unmodified code before fixing, guarded by a dedicated failing test in `test_ws10_advanced_qa.py`, patched with minimal localized changes, and re-verified across the full suite.

| Defect ID | Module & Symbols | Root Cause / Pre-Fix Failure Mode | Remediation Applied | Regression Test |
|---|---|---|---|---|
| **`DEF-01`** | `sprint4_scoring.py`: `normalize_scored_candidates`, `ScoringConfig` consumers | 1) `tie_tolerance` was never validated (`-1e-9`, `NaN`, `inf`, `-inf`, `bool` accepted silently). 2) Tie-cluster sort omitted secondary `entry[2]` (`case_reference`) when `tie_break_key="case_id"` collided across distinct references. 3) `score_query`/`score_arm`/`evaluate_paired_comparison` never validated `ScoringConfig.diagnostic_mrr_k`, `bootstrap_resamples`, `bootstrap_alpha`, or `tie_tolerance`. | Added `_validate_tie_tolerance()` and `_validate_scoring_config()`, enforced them at entry points, and sorted tie clusters by `(entry[1], entry[2])`. | `test_def01_tie_tolerance_validation_and_case_id_collision_determinism`, `test_invalid_scoring_config_and_negative_inputs_rejected` |
| **`DEF-02`** | `sprint4_scoring.py`: `compare_paired_per_query`, `verify_aggregates_independently` | Both functions mapped per-query dicts via `{r["query_id"]: r ...}`, silently overwriting duplicate `query_id` rows instead of failing closed. `verify_aggregates_independently` also did not check cross-arm `per_query` key equality, `sign_test.wins`/`losses`/`discordant`, or `bootstrap_ci` bracketing/ordering (`ci_low <= observed_mean_diff <= ci_high`). | Added `_index_rows_unique_by_qid()`, enforced cross-arm key equality, `sign_test` sub-field consistency, and `bootstrap_ci` bound ordering/bracketing checks inside `verify_aggregates_independently()`. | `test_def02_duplicate_query_ids_and_tampered_sign_bootstrap_caught` |
| **`DEF-03`** | `ws10_6_runner_adapter.py`: `adapt_ws11_runner_payload` | Docstring promised *"checks `unresolved_queries` / `execution_errors` honesty"*, yet implementation never read either key and silently accepted partial/errored WS-11 payloads. | Added explicit fail-closed validation rejecting non-empty/truthy/positive `execution_errors` or `unresolved_queries` with `ScoringValidationError` (allowing `None`, `[]`, `{}`, `0`, `""`). | `test_def03_adapt_ws11_runner_payload_fails_on_execution_errors_or_unresolved_queries` |
| **`DEF-04`** | `ws10_5_adjudication.py`: `load_second_labeler_csv`, `main()` | Invalid UTF-8 bytes in WS-10.4b CSV triggered an unhandled `UnicodeDecodeError`, and `main()` caught `(OSError, json.JSONDecodeError, AdjudicationError)` while omitting `LabelingValidationError` and `UnicodeDecodeError`, crashing CLI `check-readiness`/`merge`/`validate` instead of returning clean exit code `1` JSON errors. | Wrapped CSV decoding to raise `AdjudicationError` on `UnicodeDecodeError` and expanded `main()` `except` handler to catch `UnicodeDecodeError` and `LabelingValidationError`. | `test_def04_malformed_utf8_and_cross_class_csv_fail_cleanly_in_cli_and_loader` |
| **`DEF-05`** | `ws10_7_freeze.py`: `check_g3_readiness` | `top_k_depth` was never validated (`top_k_depth=2 < primary_mrr_k`, `-5`, `True` were silently clamped via `max(top_k_depth, primary_mrr_k)`), permitting `G3_FROZEN` manifests with invalid cutoff arguments. | Added strict integer check blocking Gate `G3` whenever `isinstance(top_k_depth, bool)` or `not isinstance(top_k_depth, int)` or `top_k_depth < min_k_depth`. | `test_all_11_g3_blockers_and_def05_top_k_fail_closed_individually` |

*Note on checked non-defect (`summarize_arm_latency_ms`):* Line 295–296 of `ws10_6_runner_adapter.py` (`warm_available` / `cold_available`) was explicitly tested with FTS-only `warm_latency_ms` / `cold_latency_ms` inputs (`test_latency_boundary_def06_fts_only_warm_cold_and_metadata_validation`) and confirmed already correct (`True`).

---

## 5. Requirement-to-Test Traceability Matrix

| Requirement / Protocol Rule | Primary Module(s) | Automated Test Coverage | Verification Status |
|---|---|---|---|
| **WS-10.1 / OD-06** (`Hit@3`, `Recall@3`, `MRR@3` primary, `MRR@10` diagnostic, empty `R(q)` exclusion, EV-04 recomputation) | `sprint4_scoring.py` | `test_sprint4_scoring.py` (`7` hand-calc + `4` paired stats tests) + `test_ws10_advanced_qa.py` (`test_boundary_k_and_exact_rank_transitions`, `test_def02...`, property & metamorphic tests) | **PASS** (provisional `OD-06` default `K=3` preserved) |
| **EV-03** Candidate Universe & Filter Parity, no silent Hybrid fallback | `sprint4_scoring.py`, `ws10_6_runner_adapter.py` | `test_sprint4_scoring.py` (`EV03ParityTests`) + `test_ws10_6_adapter.py` + `test_parity_whitespace_filters_and_mode_guards` + `test_def03...` | **PASS** |
| **WS-10.2 / WS-10.3** Query Bank Integrity & Leakage Audit (`CASE-*`, 6-token copy, Dev/Test overlap) | `ws10_query_bank_audit.py` | `test_ws10_query_bank_audit.py` (`3` tests) + `test_query_bank_audit_contiguous_6_word_boundary_and_dev_test_jaccard` (`MUT-05` hardened) | **PASS** (`clean_for_od07_review=true`, pending `OD-07`) |
| **WS-10.4a** Blind Corpus Snapshot (`57` eligible, `15` Plant B, `8` quarantined), `32/32` Human Review, Blinding & Post-Lock Sealed AI Comparison | `ws10_4a_labeling.py` | `test_ws10_4a_labeling.py` (`24` tests) + `test_failed_import_review_preserves_disk_state_and_partial_import_preserves_others` + `test_csv_and_markdown_adversarial_edge_cases` | **PASS** (`32/32` provisional first-pass verified; zero drift) |
| **WS-10.4b / WS-10.5** Dual-Labeller Merge, Cohen's Kappa, Distinct Third Reviewer, `030` Seed Diff Count | `ws10_5_adjudication.py` | `test_ws10_5_adjudication.py` (`7` tests) + `test_kappa_boundary_values_and_degenerate_distributions` + `test_def04...` + `test_third_reviewer_token_blocking_and_partial_resolution_guards` | **PASS** (offline tooling verified; live `WS-10.4b` blocked on Ashi) |
| **WS-10.6 / EV-06 / §15.4–§15.7** Split Separation, Behavior Traps `EQ-33`–`EQ-40`, Warm/Cold Latency & Hardware Honesty | `ws10_6_runner_adapter.py` | `test_ws10_6_adapter.py` (`9` tests) + `test_behavior_traps_fail_closed_across_all_trap_classes` + `test_latency_boundary_def06...` | **PASS** |
| **WS-10.7 / EV-05 / Gate G3** Fail-Closed Freeze Preconditions, All 11 Blockers, Deterministic Bundle SHA-256 | `ws10_7_freeze.py` | `test_ws10_7_freeze.py` (`3` tests) + `test_all_11_g3_blockers_and_def05_top_k_fail_closed_individually` | **PASS** (`g3_ready=false`, 11/11 blockers verified) |
| **WS-14** Demo Query Fixtures (synthetic-flagged, zero Test-split leakage) | `ws14_demo_queries.json` | `test_ws14_demo_queries.py` (`2` tests) | **PASS** |

---

## 6. Advanced Testing Methodologies Executed (`test_ws10_advanced_qa.py`)

1. **Boundary-Value Analysis & Equivalence Partitioning:**
   - Cutoff transitions (`k=1, 2, 3, 4, 10`), exact rank boundary (`rank == k` vs `k+1`), single vs. multi-relevant fractional recall, empty `R(q)` (`None`), exact IEEE-754 dyadic `tie_tolerance` boundary (`0.75 - 0.625 == 0.125` vs `0.124999`), single-sample `p50 == p95` latency, 5-vs-6 token n-gram leakage boundary, and Cohen's kappa degenerate prevalence (`(10,0,0,0)` -> `computable=False`, `(5,5,5,5)` -> `0.0`, `(0,5,5,0)` -> `< 0.0`).
2. **Negative Testing & Disk/State Preservation:**
   - Malformed UTF-8 CSVs, cross-class CSV rows, forbidden contamination column injection, tampered SHA-256 headers, AI/model third-reviewer spoofing, unapproved `top_k_depth`, invalid `latency_phase`, mismatched `execution_metadata`, and non-empty `execution_errors`/`unresolved_queries` — explicitly asserting byte-for-byte preservation of target JSON files when CLI `import-review` or `freeze` rejects bad inputs.
3. **Deterministic Property-Based Testing (`random.Random(20261228)`, 50 Trials):**
   - Verified across 50 randomized universes/rankings that: (a) metrics stay bounded in `[0, 1]` and satisfy `Hit@k >= MRR@k`, (b) metrics are non-decreasing in cutoff `k`, (c) `|R(q)| == 1 => Hit@k == Recall@k`, (d) permutations strictly beyond rank `k=3` never change `@3` metrics, (e) two-sided sign-test `p_value` is symmetric in `(wins, losses)` and bounded in `[0, 1]`, and (f) bootstrap CIs satisfy `ci_low <= observed_mean_diff <= ci_high`. *(Stdlib PRNG used because `hypothesis` is not installed.)*
4. **Metamorphic Relations:**
   - **MR1 (Positive Affine Score Transform):** `3.5 * s - 10.0` with reversed candidate input order preserves normalized rankings and all `score_query` outputs.
   - **MR2 (Batch Query Permutation):** Reversing input query record order preserves `aggregates`, `relative_lift`, `paired_statistics`, and canonicalized JSON byte output.
   - **MR3 (Arm Swap):** Swapping Hybrid and FTS arms swaps `wins <-> losses` and preserves sign-test `p_value`.
5. **Independent 11-Blocker Gate `G3` Ablation:**
   - Starting from a passing isolated temp workspace, removed one precondition at a time across `OD-05`, `OD-06`, `OD-07`, `OD-17`, pinned `OD-09` revision, `WS-03` parity, `WS-11.1` SQL lock, `baseline_sql_path` missing file, `WS-10.1` `DRAFT` status, missing `WS-10.5` bundle, invalid `top_k_depth`, and `DRAFT` query bank — verifying `g3_ready == False`, matching blocker message text, and `FreezeGateError` on every ablation.

---

## 7. Statement Coverage Measurement (Python stdlib `trace`)

Measured after all code fixes and test additions across the 8 Ujjwal Sprint 4 / WS-14 test modules (`82` tests, `PYTEST_EXIT=0`):

| Module | Executable Statements | Executed Statements | Missed Statements | Line Coverage |
|---|---:|---:|---:|---:|
| `services/AI_Retrieval/retrieval/sprint4_scoring.py` | `463` | `417` | `46` | **`90.06%`** |
| `services/AI_Retrieval/retrieval/ws10_query_bank_audit.py` | `135` | `120` | `15` | **`88.89%`** |
| `services/AI_Retrieval/retrieval/ws10_4a_labeling.py` | `876` | `746` | `130` | **`85.16%`** |
| `services/AI_Retrieval/retrieval/ws10_5_adjudication.py` | `499` | `441` | `58` | **`88.38%`** |
| `services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py` | `458` | `406` | `52` | **`88.65%`** |
| `services/AI_Retrieval/retrieval/ws10_7_freeze.py` | `155` | `144` | `11` | **`92.90%`** |
| **Total (Ujjwal Modules)** | **`2586`** | **`2274`** | **`312`** | **`87.94%`** |

*Methodology & Limitations:* Statement lines were extracted via `ast.parse` (excluding docstrings) and traced dynamically using Python stdlib `trace.Trace(count=True)`. Unexecuted lines primarily correspond to CLI `__main__` blocks, defensive type guards on secondary error branches, and `ws10_4a_labeling.py` workspace generation helpers (`build_workspace` CLI flags). Branch coverage (`coverage.py`) is unavailable in the installed environment.

---

## 8. Controlled Reversible Mutation Testing Results (`MUT-01`–`MUT-10`)

Every mutation was applied temporarily to a single target line in memory-hashed `try/finally` isolation, tested against the owning module test suites, and immediately restored with SHA-256 verification.

| Mutant ID | File | Injected Fault | Result | Killing Test / Observation |
|---|---|---|---|---|
| `MUT-01` | `sprint4_scoring.py` | Off-by-one `top_k` slice (`[: max(0, top_k - 1)]`) | **KILLED** (`1.08s`) | `AssertionError: ['CASE-PUMP-005'] != ['CASE-PUMP-005', 'CASE-PUMP-002']` |
| `MUT-02` | `sprint4_scoring.py` | Drop `< 0.0` guard on `tie_tolerance` | **KILLED** (`1.24s`) | `AssertionError: ScoringValidationError not raised : bad tie_tolerance=-1e-09` |
| `MUT-03` | `sprint4_scoring.py` | Bypass `h.fallback_used is True` (`if False:`) | **KILLED** (`1.07s`) | `AssertionError: ParityMismatchError not raised` |
| `MUT-04` | `sprint4_scoring.py` | Bypass `fts_score == 0.0` zero-baseline guard | **KILLED** (`1.19s`) | `ZeroDivisionError: division by zero` |
| `MUT-05` | `ws10_query_bank_audit.py` | Replace `and not draft_case_leaks` with `and True` | **KILLED** (`4.10s`) *(originally SURVIVED)* | Initially survived because existing test mutated 4 fields together; hardened `test_ws10_advanced_qa.py` with isolated single-factor `CASE-*` leak check -> killed cleanly |
| `MUT-06` | `ws10_4a_labeling.py` | Bypass `human_reviewed is not True` check | **KILLED** (`1.10s`) | `AssertionError: LabelingValidationError not raised` |
| `MUT-07` | `ws10_4a_labeling.py` | Disable forbidden key contamination scan | **KILLED** (`1.16s`) | `AssertionError: LabelingValidationError not raised` |
| `MUT-08` | `ws10_5_adjudication.py` | Bypass `abs(1.0 - p_e) <= 1e-12` guard | **KILLED** (`1.31s`) | `ZeroDivisionError: division by zero` |
| `MUT-09` | `ws10_6_runner_adapter.py` | Disable `execution_errors`/`unresolved_queries` gate (`if False:`) | **KILLED** (`5.39s`) | `AssertionError: ScoringValidationError not raised` |
| `MUT-10` | `ws10_7_freeze.py` | Bypass `not approvals.get(od, False)` guard | **KILLED** (`1.62s`) | `AssertionError: 'OD-06' not found in blockers` |

**Mutation Score Summary:** `10 / 10` executed mutants **KILLED (`100.0%`)**, `0` surviving mutants.

---

## 9. Complete Per-Test Case Inventory (`test_ws10_advanced_qa.py`)

All `17` newly authored tests (complementing the `84` pre-existing focused Sprint 4 tests = `101` total):

| # | Test Class & Method | Primary Technique | Verifies |
|---:|---|---|---|
| 1 | `Sprint4ScoringBoundaryAndPropertyTests.test_boundary_k_and_exact_rank_transitions` | Boundary-Value | `Hit@k`/`Recall@k`/`MRR@k` transitions across `k=1,2,3,4,10` and `R(q)=[]` -> `None` |
| 2 | `Sprint4ScoringBoundaryAndPropertyTests.test_def01_tie_tolerance_validation_and_case_id_collision_determinism` | Regression / Boundary | `DEF-01` invalid `tie_tolerance` rejection, `case_id` collision tie determinism, exact dyadic tolerance `0.125` |
| 3 | `Sprint4ScoringBoundaryAndPropertyTests.test_def02_duplicate_query_ids_and_tampered_sign_bootstrap_caught` | Regression / Negative | `DEF-02` duplicate `query_id` rejection & EV-04 tamper detection on `sign_test` / `bootstrap_ci` / arm IDs |
| 4 | `Sprint4ScoringBoundaryAndPropertyTests.test_invalid_scoring_config_and_negative_inputs_rejected` | Equivalence / Negative | Rejection of invalid `ScoringConfig` fields and negative/non-finite/bool scores in lift calculation |
| 5 | `Sprint4ScoringBoundaryAndPropertyTests.test_parity_whitespace_filters_and_mode_guards` | Equivalence / Parity | EV-03 ID trimming, `None` filter normalization, hybrid `fallback_used=True` rejection, batch size mismatch |
| 6 | `Sprint4ScoringBoundaryAndPropertyTests.test_deterministic_property_based_invariants_across_50_random_trials` | Property-Based (Seed `20261228`) | Bounds, cutoff monotonicity, single-relevant equality, tail invariance, sign-test symmetry, bootstrap containment |
| 7 | `Sprint4ScoringBoundaryAndPropertyTests.test_metamorphic_relations_score_scaling_permutations_and_arm_swap` | Metamorphic | Affine positive score scaling invariance, query permutation canonical invariance, arm-swap W/L symmetry |
| 8 | `WS104aLabelingAdvancedQATests.test_failed_import_review_preserves_disk_state_and_partial_import_preserves_others` | Negative / State Safety | Partial `EQ-01` Markdown import preserves `31` pending + `8` behavior rows; rejected CLI import leaves file unchanged |
| 9 | `WS104aLabelingAdvancedQATests.test_csv_and_markdown_adversarial_edge_cases` | Adversarial / Boundary | Contamination CSV columns, tampered SHA-256 Markdown headers, `UNRESOLVED_AMBIGUOUS` scoring/comparison blocking |
| 10 | `WS105AdjudicationAdvancedQATests.test_kappa_boundary_values_and_degenerate_distributions` | Boundary-Value | Zero pairs, degenerate `p_e=1.0`, chance `0.0`, and negative kappa `< 0.0` |
| 11 | `WS105AdjudicationAdvancedQATests.test_def04_malformed_utf8_and_cross_class_csv_fail_cleanly_in_cli_and_loader` | Regression / CLI Negative | `DEF-04` invalid UTF-8 CSV and cross-class `RELEVANT` CSV return structured error + CLI exit `1` |
| 12 | `WS105AdjudicationAdvancedQATests.test_third_reviewer_token_blocking_and_partial_resolution_guards` | Negative / Governance | Rejects primary labelers, AI/bot/model tokens, empty strings, and behavior queries in adjudication |
| 13 | `WS106AdapterAndLatencyAdvancedQATests.test_def03_adapt_ws11_runner_payload_fails_on_execution_errors_or_unresolved_queries` | Regression / Negative | `DEF-03` rejects non-empty `execution_errors` or `unresolved_queries` while accepting empty `[]` |
| 14 | `WS106AdapterAndLatencyAdvancedQATests.test_behavior_traps_fail_closed_across_all_trap_classes` | Negative Matrix | Exercises Cross-Asset, `EQ-35` strict zero, RLS leak, OOD, and Quarantine leak trap failures |
| 15 | `WS106AdapterAndLatencyAdvancedQATests.test_latency_boundary_def06_fts_only_warm_cold_and_metadata_validation` | Boundary / Metadata | Single-sample `p50==p95`, FTS-only warm/cold flags, invalid `latency_phase`, invalid `execution_metadata` |
| 16 | `WS107Freeze11BlockerAblationAndAuditTests.test_all_11_g3_blockers_and_def05_top_k_fail_closed_individually` | Single-Factor Ablation + `DEF-05` | Individually ablates all 11 Gate `G3` blockers + invalid `top_k_depth` + verifies blocked CLI refuses write |
| 17 | `WS107Freeze11BlockerAblationAndAuditTests.test_query_bank_audit_contiguous_6_word_boundary_and_dev_test_jaccard` | Boundary / Mutation Hardening | 5-vs-6 token n-gram boundary, single-factor `CASE-*` leak (`MUT-05`), and Dev/Test Jaccard overlap detection |

---

## 10. Open External Blockers & Residual Risks

1. **Governance & Sign-Off Blockers (`OD-05`, `OD-06`, `OD-07`, `OD-09`, `OD-17`):** All 11 Gate `G3` blockers confirmed active (`ws10_7_freeze check-readiness` returns exit `1`).
2. **Independent Labeling (`WS-10.4b`) & Adjudication (`WS-10.5`):** `WS-10.4b_Independent_Labels.csv` contains headers only (`0` data rows), leaving `ws10_5_merge_ready=false` until Ashi Jain submits her independent labels and a distinct third human reviewer resolves any disagreements.
3. **Live Retrieval Execution (`WS-03`, `WS-08`, `WS-11`):** End-to-end PostgreSQL + E5 vector benchmarks remain unexecuted until shared database parity (`WS-03`), Udit's pinned HuggingFace E5 revision (`OD-09`), Ashi's FTS baseline SQL lock (`WS-11.1`), and `sprint4_runner.py` (`EV-03` `eligible_candidate_ids` + `returned_rows_meta`) are completed.
4. **QA Environment Gaps (Residual):** Branch coverage (`coverage.py`), Hypothesis shrinking, AST mutator sweeps (`mutmut`), and static type/lint gates (`mypy`, `ruff`) could not run because those packages are not installed in the offline Python environment; `test_sprint3_retrieval_integration.py` remains pre-existing broken on `BACKGROUND_NOTICE` import.
