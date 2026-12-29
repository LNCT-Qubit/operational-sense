# WS-10 In-Domain Negative Ranking (`EMPTY_RELEVANT`) Coverage Addendum & `OD-06` / `OD-07` Sign-Off Request

**STATUS: DRAFT — TEAM DECISION REQUIRED — NOT APPROVED — NOT FROZEN**

- **Repository:** `https://github.com/LNCT-Qubit/operational-sense`
- **Branch:** `Sprint-4-Ai-Retrival`
- **Anchored Baseline Commit:** `02da22ad2aafb82728d9abb20ff2ea8457bd057b` (`feat(ws10-4a): complete first-pass human labeling EQ-01 to EQ-32`)
- **Author / Scope Owner:** Ujjwal Pandey (AI & Retrieval — `WS-10` Evaluation & Benchmarking)
- **Prerequisite Governance Items:** `OD-06` (Relevance Rubric) `[OPEN]`, `OD-07` (Query Bank Size & Scope) `[OPEN]`, `OD-05` `[OPEN]`, `OD-11` `[OPEN]`, `OD-16` `[OPEN]`, `OD-17` `[OPEN]`

> [!IMPORTANT]
> This addendum is a governance and coverage-transparency document only. It does **not** alter `EQ-01`–`EQ-40`, `ws10_4a_ujjwal_labels.json`, `WS-10.1_Evaluation_Protocol.md`, `WS-10.3_Query_Bank_Draft.md`, `WS-10.4b_Independent_Labels.csv`, `sprint4_scoring.py`, production retrieval code, or database seeds. All Sprint 4 labels remain provisional first-pass labels (`PROVISIONAL_DRAFT_NOT_FROZEN`), and Gate `G3` remains unblocked only after formal team sign-off and `WS-10.5` adjudication.

---

## 1. Purpose

1. Document an observed coverage limitation in the Sprint 4 `EQ-01`–`EQ-40` evaluation query bank: although the `WS-10.1` rubric defines `EMPTY_RELEVANT` (`|R(q)| = 0`) within the Ranking track and the `WS-10.6` runner adapter already includes no-match Ranking telemetry (`no_match_ranking_queries`), **none of the 32 Ranking queries (`EQ-01`–`EQ-32`) have `|R(q)| = 0`** after Ujjwal Pandey's blind first-pass human review.
2. Distinguish clearly between inherited Sprint 3 query-bank design, existing `WS-10.1` / `WS-10.2` protocol choices, blind human labeling outcomes, and unresolved governance items (`OD-06`, `OD-07`).
3. Present concrete, bounded decision options (`Options A–F`) so the team can formally sign off on `OD-06` and `OD-07` before `WS-10.4b`, `WS-10.5`, and Gate `G3` freeze.

---

## 2. Current Query Bank (`EQ-01`–`EQ-40`) Provenance & Structure

1. **Sprint 3 SQL Origin (`44cbd11`, 2026-12-13, Vishwajeet Singh):**
   - [`database/migrations/015_sprint3_guided_and_verification.sql`](../../database/migrations/015_sprint3_guided_and_verification.sql) (`L4–21, L120–160`) created the `sprint4_eval_query` schema (`subsystem_name TEXT NOT NULL`).
   - [`database/seed_data/030_seed_kb_v2_adapted.sql`](../../database/seed_data/030_seed_kb_v2_adapted.sql) (`L19265–19948`) seeded 40 rows (`EQ-01`–`EQ-40`), where all 32 Ranking rows (`EQ-01`–`EQ-32`) already carried seeded `VERIFIED` `CASE-*` target references and all 8 Behaviour rows (`EQ-33`–`EQ-40`) carried `NONE`.
2. **Master Plan Adoption (`Sprint 4 Master Plan v3.1`):**
   - `§5 DR-19`, `§15.5`, and `Appendix A` adopted the 40-query structure (`8 Dev / 32 Test`, `[PROP]`).
   - No statistical power derivation exists in repository documentation explaining `40` vs `20–30` (`docs/01-requirements/acceptance-criteria.md`, `AC-12`).
3. **WS-10.2 Query Set Design (`docs/sprint-4 Ai Retrival/WS-10.2_Query_Set_Plan.md`):**
   - Planned a `32 Ranking / 8 Behaviour` split and an `8 Dev / 32 Test` split (`§2`).
   - In `§3 Row 9`, `|R(q)| = 0` was explicitly mapped only to `EQ-36`–`EQ-40` (inside the non-ranking behaviour track alongside `EQ-33`–`EQ-35`), rather than reserving in-domain `EMPTY_RELEVANT` cases inside `EQ-01`–`EQ-32`.
4. **WS-10.3 De-Leaked Query Rewrites (`06acb4d`, 2026-12-23, Ujjwal Pandey):**
   - [`docs/sprint-4 Ai Retrival/WS-10.3_Query_Bank_Draft.md`](WS-10.3_Query_Bank_Draft.md) rewrote all `40/40` `query_text` strings to eliminate copied corpus wording and explicit leaks (including `EQ-36` `CASE-COMP-022` / `5.5 / 7.8 bar` and `EQ-40` `CASE-MOT-027` / `PENDING_REVIEW` references) and added `7` `NULL`-subsystem evaluation probes (`EQ-04, EQ-09, EQ-15, EQ-18, EQ-22, EQ-26, EQ-29`).
   - All 40 query IDs, equipment classes, and the `32 Ranking / 8 Behaviour` split remained intact pending formal `OD-07` sign-off.

---

## 3. `WS-10.4a` Blind Human Review Result (`02da22a`, 2026-12-26)

1. **Completed Counts (`services/AI_Retrieval/retrieval/evaluation/ws10_4a_ujjwal_labels.json`):**
   - **Ranking Queries (`EQ-01`–`EQ-32`):** `32/32` human-reviewed (`LABELED`), `0` pending, `0` `UNRESOLVED`.
   - **Relevance Breakdown Inside Ranking:** `32` `RELEVANT` (`100%`), `0` `EMPTY_RELEVANT` (`0%`).
   - **Relevant Case Links (`total_relevant_links`):** `33` links across `32` queries (including multi-label `EQ-19`: `["CASE-MOT-003", "CASE-MOT-025"]`).
   - **Behaviour Non-Ranking Queries (`EQ-33`–`EQ-40`):** `8/8` preserved untouched as `PROVISIONAL_BEHAVIOR_NON_RANKING`.
2. **Post-Lock Integrity Check (`compare-sealed-ai`):**
   - Matched `29/32` queries with the sealed AI draft prior to human resolution of `EQ-18` (`CASE-MOT-005`), `EQ-22` (`CASE-MOT-008`), and `EQ-28` (`CASE-COMP-019`).
   - All `32` judgments represent Ujjwal's independent blind first-pass human review, remain `PROVISIONAL_DRAFT_NOT_FROZEN`, and must **not** be altered retroactively to artificially create negative queries.

---

## 4. Exact Coverage Limitation (`0 / 32` In-Domain `EMPTY_RELEVANT` Ranking Queries)

- **`WS-10.1` Evaluation Protocol Support Exists:** [`WS-10.1_Evaluation_Protocol.md`](WS-10.1_Evaluation_Protocol.md) `§6.3` defines three Domain 3 outcomes for Ranking queries: `RELEVANT`, `EMPTY_RELEVANT` (`|R(q)| = 0`), and `UNRESOLVED`.
- **`WS-10.6` Scoring Telemetry Exists:** [`services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py`](../../services/AI_Retrieval/retrieval/ws10_6_runner_adapter.py) (`evaluate_behavior_traps` + `score_benchmark_runs`, `L101–415`) already tracks `no_match_ranking_queries` (`h_strict/n_nm`, `f_strict/n_nm`, `hybrid_returned_ids`, `fts_returned_ids`) whenever `R(q) = []` inside the Ranking track, while [`services/AI_Retrieval/retrieval/sprint4_scoring.py`](../../services/AI_Retrieval/retrieval/sprint4_scoring.py) (`score_arm`, `L372–385`) filters answerable queries (`|R(q)| > 0`) for macro-means (`Hit@3`, `Recall@3`, `MRR@3`).
- **Observed Gap:** Because every `EQ-01`–`EQ-32` row inherited a matched historical failure scenario from `030_seed_kb_v2_adapted.sql` and Ujjwal's blind review verified a genuine mechanism-level `RELEVANT` match for all `32`, **`n_nm = 0` across all 32 Ranking queries**.
- **Consequence:** While out-of-scope / unverified-case / abstention traps are exercised on the non-ranking behaviour track (`EQ-33`–`EQ-40`), the benchmark does **not** currently evaluate **in-domain Ranking false-positive rate**—i.e., valid in-domain equipment maintenance queries (`EQ-PUMP`, `EQ-MOT`, `EQ-COMP`) where **zero `VERIFIED` corpus cases qualify as `RELEVANT`**.

---

## 5. Product Architecture Mapping

In the runtime product architecture (`Capture -> Offline Queue -> STT + Extraction -> Equipment Context -> Technician Submit -> Supervisor Review -> Tiered Next Check -> Strict Retrieval -> Top 3 Strict Matches -> Evidence Presentation`):

- Only `VERIFIED` cases are retrievable (excluding `DRAFT`, `SUBMITTED`, `REJECTED`, and `REVOKED`).
- Strict Retrieval requires `equipment_class + subsystem` compatibility.
- When `0` strict matches qualify, the product rule is **zero guessing, zero fabricated evidence, and explicit no-evidence presentation** (relaxed matches, if any, are strictly informational and must not drive actions).
- **Benchmark Mapping Today:**
  - `EQ-01`–`EQ-32`: Tests strict recall/ranking (`Hit@3`, `Recall@3`, `MRR@3`) when `>= 1` `VERIFIED` case matches (`|R(q)| >= 1`).
  - `EQ-33`–`EQ-40`: Tests `WS-06` non-ranking behaviour controls (out-of-scope, unverified-case exclusion, abstention/refusal).
  - **Uncovered Runtime Path:** An authentic in-domain pump/motor/compressor symptom query whose failure mode or component state is absent from the `VERIFIED` 57-case corpus (`R(q) = []`, testing whether strict retrieval returns `0` matches cleanly rather than forcing a near-miss false positive).

---

## 6. Requirement, Responsibility & Governance Audit Breakdown

| Category | Verified Repository Facts |
| :--- | :--- |
| **1. Explicit Documented Requirements** | `Master Plan v3.1` (`§5 DR-19`, `§15.5`, App. A) specifies `40` queries (`8 Dev / 32 Test` `[PROP]`). `WS-10.1` (`§6.3`) defines `EMPTY_RELEVANT` as a valid Ranking outcome; `WS-10.2` (`§3 Row 9`) routed `|R(q)| = 0` solely to `EQ-36`–`EQ-40`. |
| **2. Implicit Engineering Responsibilities** | Verify retrieval abstention on realistic in-domain queries with no valid corpus match so strict-retrieval precision and false-positive risk are understood before production claims. |
| **3. Best-Practice Recommendations** | Include a small, isolated in-domain `EMPTY_RELEVANT` slice (or formally disclose its absence as a benchmark boundary) without contaminating answerable macro-MRR denominators (`sprint4_scoring.py` already excludes `|R(q)| = 0` from answerable means). |
| **4. Actual Implementation Choices** | Kept the inherited `32/8` split cleanly intact during `WS-10.3` and `WS-10.4a`; built `no_match_ranking_queries` telemetry into `ws10_6_runner_adapter.py` ready to score any `R(q) = []` ranking entries. |
| **5. Unresolved Team-Level Decisions** | [`docs/08-agile-and-delivery/decision-log.md`](../08-agile-and-delivery/decision-log.md) only records `ADR-AI-001` (`intfloat/multilingual-e5-small`) as approved. `OD-05`, `OD-06`, `OD-07`, `OD-11`, `OD-16`, and `OD-17` remain `[OPEN]`. |
| **6. Proven Omissions / Current Blockers** | `0/32` `EMPTY_RELEVANT` in `EQ-01`–`EQ-32`; `WS-10.4b_Independent_Labels.csv` is header-only (`0` data rows -> `ws10_5_adjudication check-readiness` exits `1`); `ws10_7_freeze check-readiness` exits `1` with `10` blockers including `OD-06` and `OD-07`. |

---

## 7. Proposed Team Decision Options (`Options A–F`)

- **Option A — Accept `EQ-01`–`EQ-40` As-Is with Explicit Scope Disclosure (`Lowest Schedule Risk`):**
  Approve `OD-07` for the current `32 Ranking / 8 Behaviour` (`8 Dev / 32 Test`) bank as-is, and formally document in `WS-10.1` / `WS-10.6` reports that in-domain no-match behaviour inside `EQ-01`–`EQ-32` has `n_nm = 0` (no-match testing is covered via `EQ-33`–`EQ-40` non-ranking probes only).
- **Option B — Preserve `EQ-01`–`EQ-40` Official Freeze + Add Non-Gating Auxiliary Diagnostic Slice (`Recommended Balance`):**
  Freeze `EQ-01`–`EQ-40` untouched for official Gate `G3` / Sprint 4 `AC-13` scoring, **and** approve a small **auxiliary** diagnostic slice (`4–6` synthetic in-domain no-match queries, excluded from primary `EQ-01`–`EQ-40` denominators) reported separately via `no_match_ranking_queries` during `WS-10.6`.
- **Option C — Expand Official Ranking Bank (`EQ-41+`) Before `WS-10.5` / `G3` (`Highest Rework Risk`):**
  Add `4–6` official `EMPTY_RELEVANT` rows into `sprint4_eval_query` (`SQL` seed update) + `WS-10.3` + `WS-10.4a` + `WS-10.4b` + `WS-10.5` re-labeling. Delays `WS-10.4b`, `WS-10.5`, and Gate `G3`.
- **Option D — Mutate/Reclassify Existing `EQ-01`–`EQ-32` Labels to `EMPTY_RELEVANT` (`REJECTED / Unsafe`):**
  Prohibited. Violates blind review provenance (`02da22a`), contradicts verified `RELEVANT` evidence, and invalidates human review integrity.
- **Option E — Merge `EQ-33`–`EQ-40` Into the Ranking Track (`Not Recommended`):**
  `EQ-33`–`EQ-40` were seeded (`NONE`) and authored to test `WS-06` refusal/out-of-scope/unverified-case policy rules (`§6.4`), not subtle in-domain unindexed failure modes.
- **Option F — Ujjwal Recommendation (`OD-06` & `OD-07` Sign-Off Path):**
  - Sign off **`OD-06` (`RELEVANT` mechanism-level provisional rubric)** and **`OD-07`** now so `WS-10.4b` and `WS-10.5` can proceed without delay.
  - Adopt **Option A** as the **gating Sprint 4 baseline**, and optionally authorize **Option B** (separate `4–6` auxiliary diagnostic slice evaluated post-baseline, **not** gating `G3`) if the team wants empirical in-domain false-positive telemetry in Sprint 4.

---

## 8. Proposed Auxiliary Diagnostic Slice Design Framework

**`PROPOSED — NOT APPROVED — NOT PART OF OFFICIAL BENCHMARK`**

> [!WARNING]
> Do **not** insert rows into `EQ-01`–`EQ-40`, `ws10_4a_ujjwal_labels.json`, `sprint4_eval_query`, or `WS-10.4b_Independent_Labels.csv` under this section unless the team explicitly selects **Option B** or **Option C**. No official diagnostic queries are generated here.

If the team authorizes an auxiliary `4–6` query in-domain no-match slice (`DIAG-NM-01` through `DIAG-NM-04/06`), design constraints should be:

1. **Equipment Coverage (`>= 1` per class):** Cover `EQ-PUMP`, `EQ-MOT`, and `EQ-COMP` (plus optionally `1–2` `NULL`-subsystem probes mirroring production partial-extraction conditions).
2. **Corpus Exclusion Guarantee:** Each candidate query must depict a physically plausible industrial maintenance issue for those three equipment classes whose mechanism, component, and symptom signature have **zero matching `VERIFIED` cases** across the 57-case synthetic corpus (checked blindly by two reviewers before scoring).
3. **Strict Track Separation:** Tag strictly as `benchmark_track = diagnostic_auxiliary` (never merged into official `Test` split `EQ-01`–`EQ-40` `Hit@3` / `Recall@3` / `MRR@3`).
4. **Target Telemetry:** Report only strict-abstention pass rate and near-miss false-positive return rate (`h_strict/n_nm` vs `f_strict/n_nm` and `returned_ids` from `ws10_6_runner_adapter.py`).

---

## 9. Scoring & Reporting Implications (`sprint4_scoring.py` & `ws10_6_runner_adapter.py`)

- **Official Answerable Metrics (`EQ-01`–`EQ-32`):**
  [`sprint4_scoring.py:score_arm`](../../services/AI_Retrieval/retrieval/sprint4_scoring.py) (`L372–385`) filters `is_answerable` queries (`|R(q)| > 0`) for macro-means (`Hit@3`, `Recall@3`, `MRR@3`). Adding `EMPTY_RELEVANT` queries to an evaluation bundle therefore **cannot dilute** official answerable `MRR@3` / `Hit@3` / `Recall@3` denominators.
- **No-Match Ranking Telemetry (`ws10_6_runner_adapter.py`):**
  `evaluate_behavior_traps` (`L101–180`) and `score_benchmark_runs` (`L232–415`) compute `no_match_ranking_queries` whenever any Ranking-track item has `R(q) = []`.
- **Current Official Baseline Behavior:** With `EQ-01`–`EQ-32` at `32 RELEVANT / 0 EMPTY_RELEVANT`, official `score_benchmark_runs` produces `n_nm = 0` in the Ranking track and exercises no-match checks exclusively via `EQ-33`–`EQ-40` on the Behaviour track.

---

## 10. Dependencies & Blockers Snapshot

No Sprint 4 freeze or final benchmark scoring claim can execute until upstream dependencies clear:

1. **Governance Approvals Missing (`[OPEN]`):** `OD-05`, `OD-06`, `OD-07`, `OD-11`, `OD-16`, `OD-17` (`decision-log.md` currently records only `ADR-AI-001` approved).
2. **Independent 2nd Human Review Missing (`WS-10.4b`):** [`WS-10.4b_Independent_Labels.csv`](WS-10.4b_Independent_Labels.csv) is header-only (`0` data rows); `ws10_5_adjudication check-readiness` exits `1` (`first_labeler_ready: true`, `second_labeler_ready: false`).
3. **Gate `G3` Readiness Blocked (`11` blockers):** `ws10_7_freeze check-readiness` exits `1` (`g3_ready: false`), missing `OD-05`/`OD-06`/`OD-07`/`OD-17` approvals, `OD-09` unpinned HF embedding model revision hash, `WS-10.5` adjudicated gold bundle, `WS-03` shared runtime verification, `WS-11.1` baseline SQL lock, and protocol/bank/corpus approval locks.
4. **Live Runner Output Missing (`WS-10.6`):** Blocked pending Gate `G3` freeze and `WS-11` live hybrid/FTS execution payloads.

---

## 11. Current Status Summary

| Workstream / Artifact | Current State | Label / Freeze Status |
| :--- | :--- | :--- |
| **`WS-10.3` Query Bank (`EQ-01`–`EQ-40`)** | De-leaked & `7` `NULL`-subsystem probes added (`06acb4d`) | Draft / Pending `OD-07` |
| **`WS-10.4a` 1st-Pass Review (`EQ-01`–`EQ-32`)** | `32/32` `RELEVANT`, `33` links, `0` `EMPTY_RELEVANT`, `0` pending (`02da22a`) | `PROVISIONAL_DRAFT_NOT_FROZEN` |
| **`WS-10.4a` Behaviour Probes (`EQ-33`–`EQ-40`)** | `8/8` preserved untouched | `PROVISIONAL_BEHAVIOR_NON_RANKING` |
| **`WS-10.4b` 2nd-Pass Review** | Header-only (`0` rows) in `WS-10.4b_Independent_Labels.csv` | Not Started (Blocked on Reviewer #2) |
| **`WS-10.5` Adjudication** | Readiness exits `1` (`second_labeler_ready: false`) | Blocked |
| **`WS-10.7` Gate `G3` Freeze** | Readiness exits `1` (`g3_ready: false`, `10` blockers) | Not Frozen (`[OPEN]` `OD-*`) |

---

## 12. Team Decision Request (`OD-06` & `OD-07` Sign-Off)

Team leads and reviewers (`Tech Lead`, `Domain 1/2/3 Leads`, `WS-10.4b` 2nd Reviewer, `WS-10.5` 3rd Adjudicator) are requested to record explicit sign-off on:

1. **`OD-06` (Relevance Rubric):** Approve provisional mechanism-level relevance criteria for `WS-10.4a` (`32/32` `RELEVANT`, `confirmed_cause = null`, synthetic `source_reliability = D` corpus) as the basis for `WS-10.4b` independent review and `WS-10.5` adjudication.
2. **`OD-07` (Query Bank Size, Composition & No-Match Scope):** Choose **Option A** (accept `EQ-01`–`EQ-40` as-is with explicit disclosure that `EQ-01`–`EQ-32` has `0/32` `EMPTY_RELEVANT` cases) **or Option B** (freeze `EQ-01`–`EQ-40` as-is for primary Sprint 4 metrics **plus** authorize a separate `4–6` query auxiliary in-domain no-match diagnostic slice outside official denominators).
3. **Downstream Unblock (`WS-10.4b` / `WS-10.5`):** Confirm assigned 2nd blind reviewer (`WS-10.4b`) and 3rd adjudicator (`WS-10.5`) so `WS-10.4b_Independent_Labels.csv` can be populated against the `WS-10.4a` blind sheet and `WS-10.5` can produce the adjudicated bundle for Gate `G3`.

---

## 13. Ready-to-Post Team Sign-Off Message

> **WS-10 Evaluation Governance Update — Need Team Sign-Off on `OD-06` & `OD-07` (`Sprint-4-Ai-Retrival`)**
>
> Quick status check on WS-10 so we can unblock `WS-10.4b` (2nd reviewer), `WS-10.5` (adjudication), and Gate `G3`:
>
> 1. **`WS-10.4a` Complete (`02da22a`):** All `32/32` Ranking queries (`EQ-01`–`EQ-32`) are blindly human-reviewed (`32 RELEVANT`, `33` links, `0` pending; all remain provisional, not final gold) and `8/8` Behaviour probes (`EQ-33`–`EQ-40`) are preserved.
> 2. **Why `0/32` `EMPTY_RELEVANT` Exists in `EQ-01`–`EQ-32`:** The `40`-query pool came from Sprint 3 SQL (`015` / `030`, where all `EQ-01`–`32` already had `VERIFIED` target cases and `EQ-33`–`40` were `NONE`), and `WS-10.2` mapped `|R(q)| = 0` to `EQ-36`–`EQ-40`. So `EQ-01`–`EQ-32` tests positive ranking (`Hit@3`/`Recall@3`/`MRR@3`), while `EQ-33`–`EQ-40` tests policy/refusal/OOS traps — meaning we currently have **0 in-domain Ranking no-match queries** (`no_match_ranking_queries` = `0`).
> 3. **Labels & Protocol Stay Untouched:** I have **not** changed any query text or human labels (`EQ-01`–`EQ-40` stay frozen on `02da22a`).
> 4. **Need Decision on `OD-06` & `OD-07`:**
>    - **`OD-06`:** Approve the mechanism-level provisional relevance rubric for `WS-10.4b` / `WS-10.5`.
>    - **`OD-07`:** Confirm **Option A** (accept `EQ-01`–`EQ-40` as-is with explicit disclosure of `0/32` in-domain `EMPTY_RELEVANT`) **or Option B** (keep `EQ-01`–`EQ-40` unchanged for primary `G3` scoring + authorize a small separate `4–6` query auxiliary in-domain no-match diagnostic slice).
> 5. **Next Blockers:** Once `OD-06`/`OD-07` are signed off, please confirm the **`WS-10.4b` 2nd reviewer** (to fill `WS-10.4b_Independent_Labels.csv`, currently 0 rows) and **`WS-10.5` 3rd adjudicator**. Full addendum: `docs/sprint-4 Ai Retrival/WS-10_In_Domain_No_Match_Coverage_Addendum.md`.
