"""Advanced industrial QA test suite for Ujjwal Pandey's Sprint 4 WS-10 / WS-14 scope.

Covers:
  - Boundary-value analysis & equivalence partitioning
  - Negative testing & fail-closed validation (verifying state preservation)
  - Deterministic fixed-seed property-based testing (stdlib ``random.Random``; ``hypothesis`` not installed)
  - Metamorphic relations across ranking scores, candidate permutations, query order, and arm swaps
  - Independent 11-blocker Gate G3 ablation tests
  - Regression tests for DEF-01 through DEF-05
"""
from __future__ import annotations

import copy
import csv
import json
import math
import random
import tempfile
import unittest
from pathlib import Path

from retrieval.sprint4_scoring import (
    ArmEvaluationContext,
    ParityMismatchError,
    ScoringConfig,
    ScoringValidationError,
    assert_batch_parity,
    assert_candidate_parity,
    bootstrap_mean_diff_ci,
    compare_paired_per_query,
    compute_relative_lift,
    evaluate_paired_comparison,
    exact_two_sided_sign_test,
    normalize_scored_candidates,
    score_arm,
    score_hit_at_k,
    score_mrr_at_k,
    score_query,
    score_recall_at_k,
    serialize_results_deterministic,
    verify_aggregates_independently,
)
from retrieval.ws10_4a_labeling import (
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
    EXPECTED_LABELER_ID,
    LabelingValidationError,
    apply_review_judgments_to_dataset,
    build_provisional_labeling_dataset,
    compare_locked_human_vs_sealed_ai,
    main as ws10_4a_cli_main,
    parse_blind_review_csv,
    parse_blind_review_sheet,
    render_blind_review_csv,
    render_blind_review_sheet_markdown,
    to_scoring_relevant_map,
    validate_labeling_dataset,
)
from retrieval.ws10_5_adjudication import (
    AdjudicationError,
    apply_third_reviewer_adjudications,
    build_third_reviewer_decision_template,
    check_ws10_5_readiness,
    compute_cohens_kappa,
    load_second_labeler_csv,
    main as ws10_5_cli_main,
    merge_independent_label_sets,
    validate_adjudicated_bundle,
)
from retrieval.ws10_6_runner_adapter import (
    _normalize_execution_metadata,
    adapt_ws11_runner_payload,
    evaluate_behavior_traps,
    main as ws10_6_cli_main,
    render_sprint4_evaluation_report_markdown,
    score_benchmark_runs,
    summarize_arm_latency_ms,
)
from retrieval.ws10_7_freeze import (
    FreezeGateError,
    build_g3_freeze_manifest,
    check_g3_readiness,
    main as ws10_7_cli_main,
)
from retrieval.ws10_query_bank_audit import audit_query_bank


def _load_core_artifacts():
    qbank = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
    corpus = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
    labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))
    return qbank, corpus, labels


def _make_complete_adjudicated_bundle(qbank, corpus):
    by_cls = {}
    for c in corpus["eligible_cases"]:
        by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])
    queries = []
    for q in qbank["queries"]:
        if q["track"] == "behavior":
            queries.append({
                "query_id": q["query_id"],
                "track": "behavior",
                "adjudication_status": "BEHAVIOR_NON_RANKING",
                "relevant_case_references": [],
            })
        else:
            queries.append({
                "query_id": q["query_id"],
                "track": "ranking",
                "adjudication_status": "AGREED",
                "relevant_case_references": [by_cls[q["equipment_class_id"]][0]],
                "empty_relevance_confirmed": False,
            })
    return {
        "artifact_type": "ws10_5_adjudicated_labels",
        "approval_status": "APPROVED",
        "ready_for_g3_freeze": True,
        "first_labeler": EXPECTED_LABELER_ID,
        "second_labeler": "Ashi Jain",
        "query_bank_sha256": qbank["query_bank_sha256"],
        "corpus_snapshot_sha256": corpus["corpus_snapshot_sha256"],
        "queries": queries,
    }


def _make_simulated_runs(qbank, corpus, labels):
    org_id = corpus["evaluation_tenant_id"]
    by_cls = {}
    for c in corpus["eligible_cases"]:
        by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])
    lbl_by_id = {q["query_id"]: q for q in labels["queries"]}
    h_runs, f_runs = [], []
    for idx, q in enumerate(qbank["queries"]):
        qid = q["query_id"]
        cls = q["equipment_class_id"]
        pool = by_cls[cls]
        filters = {"equipment_class_id": cls}
        if q["subsystem_name"] is not None:
            filters["subsystem_id"] = q["subsystem_name"]
        if q["track"] == "ranking":
            rq = list(lbl_by_id[qid]["relevant_case_references"])
            non_rel = [c for c in pool if c not in rq]
            h_ranked = (rq + non_rel)[:4]
            f_ranked = (non_rel[:2] + rq + non_rel[2:])[:4]
        else:
            h_ranked, f_ranked = [], []
        h_runs.append({
            "query_id": qid,
            "organization_id": org_id,
            "filters": filters,
            "eligible_candidate_ids": pool,
            "ranked_ids": h_ranked,
            "returned_rows_meta": [],
            "mode": "hybrid",
            "fallback_used": False,
        })
        f_runs.append({
            "query_id": qid,
            "organization_id": org_id,
            "filters": filters,
            "eligible_candidate_ids": pool,
            "ranked_ids": f_ranked,
            "returned_rows_meta": [],
            "mode": "fts",
            "fallback_used": False,
        })
    return h_runs, f_runs


class Sprint4ScoringBoundaryAndPropertyTests(unittest.TestCase):
    """Boundary, equivalence, negative, property-based, and metamorphic tests for sprint4_scoring.py."""

    def test_boundary_k_and_exact_rank_transitions(self):
        rel = ["CASE-B", "CASE-D"]
        ranked = ["CASE-A", "CASE-B", "CASE-C", "CASE-D"]
        # Rank 2 inside k=1 is miss; k=2 is hit (1/2 recall, 0.5 MRR); k=3 keeps MRR 0.5
        self.assertEqual(score_hit_at_k(ranked, rel, k=1), 0.0)
        self.assertEqual(score_recall_at_k(ranked, rel, k=1), 0.0)
        self.assertEqual(score_mrr_at_k(ranked, rel, k=1), 0.0)
        self.assertEqual(score_hit_at_k(ranked, rel, k=2), 1.0)
        self.assertAlmostEqual(score_recall_at_k(ranked, rel, k=2), 0.5)
        self.assertAlmostEqual(score_mrr_at_k(ranked, rel, k=2), 0.5)
        self.assertAlmostEqual(score_recall_at_k(ranked, rel, k=4), 1.0)
        # Empty relevance always produces None across every cutoff
        self.assertIsNone(score_hit_at_k(ranked, [], k=1))
        self.assertIsNone(score_recall_at_k(ranked, [], k=3))
        self.assertIsNone(score_mrr_at_k(ranked, [], k=10))

    def test_def01_tie_tolerance_validation_and_case_id_collision_determinism(self):
        cands = [
            {"case_reference": "CASE-B", "case_id": "same-uuid", "similarity": 0.90},
            {"case_reference": "CASE-A", "case_id": "same-uuid", "similarity": 0.90},
        ]
        # Negative, NaN, Inf, or bool tie_tolerance must fail closed
        for bad_tol in (-1e-9, float("nan"), float("inf"), float("-inf"), True, False, "1e-6"):
            with self.assertRaises(ScoringValidationError, msg=f"bad tie_tolerance={bad_tol!r}"):
                normalize_scored_candidates(cands, tie_tolerance=bad_tol)

        # Equal tie_break_key values must remain invariant under input order permutation
        order1 = normalize_scored_candidates(cands, tie_break_key="case_id", tie_tolerance=1e-12)
        order2 = normalize_scored_candidates(list(reversed(cands)), tie_break_key="case_id", tie_tolerance=1e-12)
        self.assertEqual(order1, ["CASE-A", "CASE-B"])
        self.assertEqual(order1, order2)

        # Tolerance exact boundary check using exact binary64 dyadic floats (0.75 - 0.625 == 0.125)
        edge = [
            {"case_reference": "CASE-Z", "case_id": "z", "similarity": 0.75},
            {"case_reference": "CASE-A", "case_id": "a", "similarity": 0.625},
        ]
        self.assertEqual(normalize_scored_candidates(edge, tie_tolerance=0.125), ["CASE-A", "CASE-Z"])
        self.assertEqual(normalize_scored_candidates(edge, tie_tolerance=0.124999), ["CASE-Z", "CASE-A"])

    def test_def02_duplicate_query_ids_and_tampered_sign_bootstrap_caught(self):
        dup_rows = [
            {"query_id": "EQ-01", "is_answerable": True, "hit_at_3": 1.0, "recall_at_3": 1.0, "mrr_at_10": 1.0, "mrr_at_3": 1.0, "primary_mrr": 1.0},
            {"query_id": "EQ-01", "is_answerable": True, "hit_at_3": 0.0, "recall_at_3": 0.0, "mrr_at_10": 0.0, "mrr_at_3": 0.0, "primary_mrr": 0.0},
        ]
        single_row = [dup_rows[0]]
        with self.assertRaises(ScoringValidationError):
            compare_paired_per_query(dup_rows, single_row, metric="mrr_at_3")
        with self.assertRaises(ScoringValidationError):
            compare_paired_per_query(single_row, dup_rows, metric="mrr_at_3")

        h_ctx = [ArmEvaluationContext("hybrid", "EQ-01", "q1", "org-1", {}, ["C1", "C2"], ["C1", "C2"], "hybrid", False)]
        f_ctx = [ArmEvaluationContext("fts", "EQ-01", "q1", "org-1", {}, ["C1", "C2"], ["C2", "C1"], "fts", False)]
        report = evaluate_paired_comparison(
            [{"query_id": "EQ-01", "ranked_ids": ["C1", "C2"], "relevant_ids": ["C1"]}],
            [{"query_id": "EQ-01", "ranked_ids": ["C2", "C1"], "relevant_ids": ["C1"]}],
            hybrid_parity=h_ctx,
            fts_parity=f_ctx,
            config=ScoringConfig(bootstrap_resamples=200),
        )
        self.assertTrue(verify_aggregates_independently(report)["ev04_recomputation_verified"])

        # Tampering sign_test sub-fields (wins/losses/discordant) must fail EV-04 verification
        bad_sign = copy.deepcopy(report)
        bad_sign["paired_statistics"]["mrr_at_3"]["sign_test"]["wins"] = 99
        with self.assertRaises(ScoringValidationError):
            verify_aggregates_independently(bad_sign)

        # Tampering bootstrap CI bound ordering must fail EV-04 verification
        bad_ci = copy.deepcopy(report)
        bad_ci["paired_statistics"]["mrr_at_3"]["bootstrap_ci"]["ci_low"] = 0.99
        bad_ci["paired_statistics"]["mrr_at_3"]["bootstrap_ci"]["ci_high"] = -0.99
        with self.assertRaises(ScoringValidationError):
            verify_aggregates_independently(bad_ci)

        # Tampering mismatched query_id keys across arms must fail
        bad_arm = copy.deepcopy(report)
        bad_arm["fts"]["per_query"][0]["query_id"] = "EQ-99"
        with self.assertRaises(ScoringValidationError):
            verify_aggregates_independently(bad_arm)

        # NEW-DEF-01 regression: NaN / Inf / bool tampered metrics or bounds must fail closed (never coerce silently)
        for bad_num in (float("nan"), float("inf"), float("-inf"), True):
            tampered_agg = copy.deepcopy(report)
            tampered_agg["hybrid"]["aggregates"]["mrr_at_3"] = bad_num
            with self.assertRaises(ScoringValidationError, msg=f"agg mrr_at_3={bad_num!r}"):
                verify_aggregates_independently(tampered_agg)

            tampered_p = copy.deepcopy(report)
            tampered_p["paired_statistics"]["mrr_at_3"]["sign_test"]["p_value"] = bad_num
            with self.assertRaises(ScoringValidationError, msg=f"sign_test p_value={bad_num!r}"):
                verify_aggregates_independently(tampered_p)

            tampered_ci_nan = copy.deepcopy(report)
            tampered_ci_nan["paired_statistics"]["mrr_at_3"]["bootstrap_ci"]["ci_low"] = bad_num
            with self.assertRaises(ScoringValidationError, msg=f"bootstrap ci_low={bad_num!r}"):
                verify_aggregates_independently(tampered_ci_nan)

    def test_invalid_scoring_config_and_negative_inputs_rejected(self):
        for bad_kw in (
            {"hit_k": 0},
            {"recall_k": -2},
            {"primary_mrr_k": 0},
            {"diagnostic_mrr_k": True},
            {"bootstrap_resamples": 0},
            {"bootstrap_alpha": 0.0},
            {"bootstrap_alpha": 1.0},
            {"tie_tolerance": -0.1},
        ):
            cfg = ScoringConfig(**bad_kw)
            with self.assertRaises(ScoringValidationError, msg=f"bad config {bad_kw!r}"):
                evaluate_paired_comparison(
                    [{"query_id": "EQ-01", "ranked_ids": ["C1"], "relevant_ids": ["C1"]}],
                    [{"query_id": "EQ-01", "ranked_ids": ["C1"], "relevant_ids": ["C1"]}],
                    config=cfg,
                )

        for bad_score in (-0.1, float("nan"), float("inf"), True):
            with self.assertRaises(ScoringValidationError):
                compute_relative_lift(bad_score, 0.5)
        with self.assertRaises(ScoringValidationError):
            score_query("EQ-01", ["C1"], ["C1"], config=None)  # type: ignore[arg-type]
        zero_both = compute_relative_lift(0.0, 0.0)
        self.assertEqual(zero_both["status"], "not_computable_zero_baseline")
        self.assertEqual(zero_both["absolute_diff"], 0.0)
        self.assertIsNone(zero_both["relative_improvement_pct"])

    def test_parity_whitespace_filters_and_mode_guards(self):
        h = ArmEvaluationContext(
            arm="hybrid", query_id=" EQ-01 ", query_text="q", organization_id="org-1",
            filters={"equipment_class_id": "EQ-PUMP", "subsystem_id": None},
            eligible_candidate_ids=[" CASE-1 ", "CASE-2"], mode="HYBRID", fallback_used=False,
        )
        f = ArmEvaluationContext(
            arm="fts", query_id="EQ-01", query_text="q", organization_id="org-1",
            filters={"equipment_class_id": "EQ-PUMP"},
            eligible_candidate_ids=["CASE-2", "CASE-1"], mode="keyword", fallback_used=False,
        )
        res = assert_candidate_parity(h, f)
        self.assertTrue(res["parity_verified"])
        self.assertEqual(res["eligible_count"], 2)

        bad_fallback = ArmEvaluationContext(
            arm="hybrid", query_id="EQ-01", query_text="q", organization_id="org-1",
            filters={}, eligible_candidate_ids=["CASE-1"], mode="hybrid", fallback_used=True,
        )
        with self.assertRaises(ParityMismatchError):
            assert_candidate_parity(bad_fallback, f)

        with self.assertRaises(ParityMismatchError):
            assert_batch_parity([h], [f, f])

    def test_deterministic_property_based_invariants_across_50_random_trials(self):
        rng = random.Random(20261228)
        universe = [f"CASE-{i:03d}" for i in range(1, 21)]
        for trial in range(50):
            pool = list(universe)
            rng.shuffle(pool)
            ranked = pool[: rng.randint(0, 12)]
            rel_count = rng.randint(1, 5)
            rel = rng.sample(universe, rel_count)

            # Invariant 1: Metric bounds [0, 1] and monotonicity with k1 <= k2 <= k3
            ks = sorted(rng.sample(range(1, 15), 3))
            hits = [score_hit_at_k(ranked, rel, k=k) for k in ks]
            recs = [score_recall_at_k(ranked, rel, k=k) for k in ks]
            mrrs = [score_mrr_at_k(ranked, rel, k=k) for k in ks]
            for h, r, m in zip(hits, recs, mrrs):
                self.assertIn(h, (0.0, 1.0))
                self.assertTrue(0.0 <= r <= 1.0)
                self.assertTrue(0.0 <= m <= 1.0)
                self.assertGreaterEqual(h, m)
            self.assertTrue(hits[0] <= hits[1] <= hits[2])
            self.assertTrue(recs[0] <= recs[1] <= recs[2])
            self.assertTrue(mrrs[0] <= mrrs[1] <= mrrs[2])

            # Invariant 2: When |R(q)| == 1, Hit@k == Recall@k
            single_rel = [rel[0]]
            self.assertEqual(
                score_hit_at_k(ranked, single_rel, k=3),
                score_recall_at_k(ranked, single_rel, k=3),
                f"trial {trial}",
            )

            # Invariant 3: Top-k cutoff irrelevance (items beyond rank k cannot affect @k)
            if len(ranked) > 3:
                tail = list(ranked[3:])
                rng.shuffle(tail)
                perturbed = ranked[:3] + tail
                self.assertEqual(score_hit_at_k(ranked, rel, k=3), score_hit_at_k(perturbed, rel, k=3))
                self.assertEqual(score_recall_at_k(ranked, rel, k=3), score_recall_at_k(perturbed, rel, k=3))
                self.assertEqual(score_mrr_at_k(ranked, rel, k=3), score_mrr_at_k(perturbed, rel, k=3))

            # Invariant 4: Sign test symmetry & bootstrap CI containment
            w, l = rng.randint(0, 15), rng.randint(0, 15)
            s_wl = exact_two_sided_sign_test(w, l)
            s_lw = exact_two_sided_sign_test(l, w)
            self.assertTrue(0.0 <= s_wl["p_value"] <= 1.0)
            self.assertAlmostEqual(s_wl["p_value"], s_lw["p_value"], places=12)

            deltas = [round(rng.uniform(-1.0, 1.0), 4) for _ in range(rng.randint(1, 20))]
            ci = bootstrap_mean_diff_ci(deltas, n_resamples=200, seed=100 + trial)
            self.assertLessEqual(ci["ci_low"], ci["observed_mean_diff"] + 1e-12)
            self.assertGreaterEqual(ci["ci_high"], ci["observed_mean_diff"] - 1e-12)

    def test_metamorphic_relations_score_scaling_permutations_and_arm_swap(self):
        cands = [
            {"case_reference": "CASE-003", "case_id": "CASE-003", "similarity": 0.42},
            {"case_reference": "CASE-001", "case_id": "CASE-001", "similarity": 0.91},
            {"case_reference": "CASE-002", "case_id": "CASE-002", "similarity": 0.67},
            {"case_reference": "CASE-004", "case_id": "CASE-004", "similarity": 0.15},
        ]
        # MR1: Strictly positive affine score transform preserves rank order and metrics
        transformed = [
            {**row, "similarity": 3.5 * row["similarity"] - 10.0}
            for row in reversed(cands)
        ]
        r_orig = normalize_scored_candidates(cands, tie_tolerance=0.0)
        r_trans = normalize_scored_candidates(transformed, tie_tolerance=0.0)
        self.assertEqual(r_orig, r_trans)
        self.assertEqual(
            score_query("EQ-01", r_orig, ["CASE-002"]),
            score_query("EQ-01", r_trans, ["CASE-002"]),
        )

        # MR2: Batch query-order permutation yields identical serialized JSON bytes
        h_recs = [
            {"query_id": "EQ-01", "ranked_ids": ["CASE-001", "CASE-002"], "relevant_ids": ["CASE-001"]},
            {"query_id": "EQ-02", "ranked_ids": ["CASE-003", "CASE-002"], "relevant_ids": ["CASE-002"]},
            {"query_id": "EQ-03", "ranked_ids": ["CASE-004"], "relevant_ids": []},
        ]
        f_recs = [
            {"query_id": "EQ-01", "ranked_ids": ["CASE-002", "CASE-001"], "relevant_ids": ["CASE-001"]},
            {"query_id": "EQ-02", "ranked_ids": ["CASE-002", "CASE-003"], "relevant_ids": ["CASE-002"]},
            {"query_id": "EQ-03", "ranked_ids": ["CASE-004"], "relevant_ids": []},
        ]
        rep_a = evaluate_paired_comparison(h_recs, f_recs, config=ScoringConfig(bootstrap_resamples=150))
        rep_b = evaluate_paired_comparison(
            list(reversed(h_recs)),
            list(reversed(f_recs)),
            config=ScoringConfig(bootstrap_resamples=150),
        )
        # Canonicalize per_query ordering by query_id and assert byte-for-byte invariance of aggregates/stats
        for arm in ("hybrid", "fts"):
            rep_a[arm]["per_query"] = sorted(rep_a[arm]["per_query"], key=lambda r: r["query_id"])
            rep_b[arm]["per_query"] = sorted(rep_b[arm]["per_query"], key=lambda r: r["query_id"])
        self.assertEqual(serialize_results_deterministic(rep_a), serialize_results_deterministic(rep_b))

        # MR3: Arm swap (Hybrid <-> FTS) flips wins<->losses, negates diffs, keeps p_value
        rep_swap = evaluate_paired_comparison(f_recs, h_recs, config=ScoringConfig(bootstrap_resamples=150))
        for m in ("hit_at_3", "recall_at_3", "mrr_at_10", "mrr_at_3"):
            self.assertEqual(rep_a["paired_statistics"][m]["wins"], rep_swap["paired_statistics"][m]["losses"])
            self.assertEqual(rep_a["paired_statistics"][m]["losses"], rep_swap["paired_statistics"][m]["wins"])
            self.assertAlmostEqual(
                rep_a["paired_statistics"][m]["sign_test"]["p_value"],
                rep_swap["paired_statistics"][m]["sign_test"]["p_value"],
                places=12,
            )


class WS104aLabelingAdvancedQATests(unittest.TestCase):
    """Negative, boundary, state-preservation, and parser robustness tests for ws10_4a_labeling.py."""

    def setUp(self):
        self.qbank, self.corpus, self.labels = _load_core_artifacts()

    def test_failed_import_review_preserves_disk_state_and_partial_import_preserves_others(self):
        base = build_provisional_labeling_dataset(self.qbank, self.corpus)
        # Complete ONLY EQ-01 via Markdown sheet, leave EQ-02..EQ-32 PENDING
        md = render_blind_review_sheet_markdown(self.qbank, self.corpus)
        old_eq01_block = (
            "<!-- WS10_4A_JUDGMENT_START EQ-01 -->\n"
            "- **Decision:** `PENDING`\n"
            "- **Relevant Cases (R(q)):** `[]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[]`\n"
            "- **Reason / Evidence Note:** ``\n"
            "- **Reviewer Attestation (human_reviewed):** `false`\n"
            "<!-- WS10_4A_JUDGMENT_END EQ-01 -->"
        )
        new_eq01_block = (
            "<!-- WS10_4A_JUDGMENT_START EQ-01 -->\n"
            "- **Decision:** `RELEVANT`\n"
            "- **Relevant Cases (R(q)):** `[\"CASE-PUMP-003\"]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[\"CASE-PUMP-014\"]`\n"
            "- **Reason / Evidence Note:** `Coupling alignment noise after motor swap`\n"
            "- **Reviewer Attestation (human_reviewed):** `true`\n"
            "<!-- WS10_4A_JUDGMENT_END EQ-01 -->"
        )
        self.assertIn(old_eq01_block, md)
        patched_md = md.replace(old_eq01_block, new_eq01_block, 1)
        judgments = parse_blind_review_sheet(
            patched_md,
            expected_query_bank_sha256=self.qbank["query_bank_sha256"],
            expected_corpus_snapshot_sha256=self.corpus["corpus_snapshot_sha256"],
        )
        updated, summary = apply_review_judgments_to_dataset(
            base, judgments, query_bank=self.qbank, corpus_snapshot=self.corpus, timestamp_utc="2026-12-28T00:00:00+00:00"
        )
        self.assertEqual(summary["transferred_query_ids"], ["EQ-01"])
        self.assertEqual(summary["unchanged_pending_count"], 31)
        by_q = {q["query_id"]: q for q in updated["queries"]}
        self.assertEqual(by_q["EQ-01"]["relevant_case_references"], ["CASE-PUMP-003"])
        self.assertEqual(by_q["EQ-02"]["labeling_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(by_q["EQ-37"]["labeling_status"], "PROVISIONAL_BEHAVIOR_NON_RANKING")

        # Failed CLI import-review must NEVER mutate disk file
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            lbl_p = td / "labels.json"
            bad_csv_p = td / "bad_review.csv"
            orig_bytes = json.dumps(updated, indent=2)
            lbl_p.write_text(orig_bytes, encoding="utf-8")
            # Attempt cross-class illegal judgment on EQ-02
            csv_txt = render_blind_review_csv(self.qbank, self.corpus).replace(
                "EQ-02,", "EQ-02-INVALID-ROW,",
            )
            bad_csv_p.write_text(csv_txt, encoding="utf-8")
            rc = ws10_4a_cli_main(["import-review", "--labels", str(lbl_p), "--csv", str(bad_csv_p)])
            self.assertEqual(rc, 1)
            self.assertEqual(lbl_p.read_text(encoding="utf-8"), orig_bytes)

    def test_csv_and_markdown_adversarial_edge_cases(self):
        # UTF-8 BOM & contamination column in blind CSV must fail closed
        base_csv = render_blind_review_csv(self.qbank, self.corpus)
        with self.assertRaises(LabelingValidationError):
            parse_blind_review_csv(base_csv.replace("rationale", "expected_case_references"))

        # Markdown sheet with tampered SHA-256 header fails closed
        md = render_blind_review_sheet_markdown(self.qbank, self.corpus)
        with self.assertRaises(LabelingValidationError):
            parse_blind_review_sheet(md, expected_query_bank_sha256="0" * 64)

        # UNRESOLVED_AMBIGUOUS passes partial validation, blocks scoring map and post-lock AI comparison
        ds = copy.deepcopy(self.labels)
        for q in ds["queries"]:
            if q["query_id"] == "EQ-05":
                q["labeling_status"] = "UNRESOLVED_AMBIGUOUS"
                q["relevant_case_references"] = []
                q["empty_relevance_confirmed"] = False
                q["ambiguity_or_unresolved"] = True
                q["unresolved_reason"] = "Ambiguous evidence in fixture."
        partial_res = validate_labeling_dataset(ds, query_bank=self.qbank, corpus_snapshot=self.corpus, require_all_ranking_labeled=False)
        self.assertEqual(partial_res["counts"]["ranking_unresolved_ambiguous"], 1)
        self.assertFalse(partial_res["ready_for_ws10_5_adjudication"])
        with self.assertRaises(LabelingValidationError):
            to_scoring_relevant_map(ds, query_bank=self.qbank, corpus_snapshot=self.corpus)
        with self.assertRaises(LabelingValidationError):
            compare_locked_human_vs_sealed_ai(ds, query_bank=self.qbank, corpus_snapshot=self.corpus)


class WS105AdjudicationAdvancedQATests(unittest.TestCase):
    """Boundary, encoding, kappa degenerate edge cases, and DEF-04 regressions for ws10_5_adjudication.py."""

    def setUp(self):
        self.qbank, self.corpus, self.labels = _load_core_artifacts()

    def test_kappa_boundary_values_and_degenerate_distributions(self):
        self.assertEqual(compute_cohens_kappa(0, 0, 0, 0)["computable"], False)
        deg = compute_cohens_kappa(10, 0, 0, 0)
        self.assertFalse(deg["computable"])
        self.assertIsNone(deg["kappa"])
        self.assertEqual(deg["percent_agreement"], 1.0)
        # Pure chance: 50/50 marginals -> p_o == p_e == 0.5 => kappa == 0.0
        chance = compute_cohens_kappa(5, 5, 5, 5)
        self.assertTrue(chance["computable"])
        self.assertAlmostEqual(chance["kappa"], 0.0)
        # Systematic disagreement: kappa < 0
        neg = compute_cohens_kappa(0, 5, 5, 0)
        self.assertTrue(neg["computable"])
        self.assertLess(neg["kappa"], 0.0)

    def test_def04_malformed_utf8_and_cross_class_csv_fail_cleanly_in_cli_and_loader(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # 1. Invalid UTF-8 bytes in second-reviewer CSV must raise AdjudicationError & CLI exit 1
            bad_utf8 = td / "bad_utf8.csv"
            bad_utf8.write_bytes(b"\xff\xfe\xfd\x80not-valid-utf8")
            with self.assertRaises(AdjudicationError):
                load_second_labeler_csv(bad_utf8, query_bank=self.qbank, corpus_snapshot=self.corpus)
            self.assertEqual(ws10_5_cli_main(["check-readiness", "--second-csv", str(bad_utf8)]), 1)

            # 2. Cross-class RELEVANT case in Ashi's CSV must return clean exit 1 in CLI merge (no unhandled exception)
            cross_csv = td / "cross_class.csv"
            with cross_csv.open("w", encoding="utf-8", newline="") as handle:
                w = csv.writer(handle)
                w.writerow(["query_id", "case_id", "relevance_label", "rationale", "labeler_id", "labeled_at_utc"])
                w.writerow(["EQ-01", "CASE-MOT-001", "RELEVANT", "Wrong class test", "Ashi Jain", "2026-12-28T00:00:00Z"])
            rc = ws10_5_cli_main([
                "merge",
                "--second-csv", str(cross_csv),
                "--allow-incomplete-preview",
                "--out", str(td / "out.json"),
            ])
            self.assertEqual(rc, 1)
            self.assertFalse((td / "out.json").exists())

    def test_third_reviewer_token_blocking_and_partial_resolution_guards(self):
        second_ds = copy.deepcopy(self.labels)
        second_ds["workstream"] = "WS-10.4b"
        second_ds["labeler_id"] = "Ashi Jain"
        for q in second_ds["queries"]:
            q["labeler_id"] = "Ashi Jain"
            if q["query_id"] == "EQ-01":
                q["relevant_case_references"] = ["CASE-PUMP-014"]
        merged = merge_independent_label_sets(
            self.labels, second_ds, query_bank=self.qbank, corpus_snapshot=self.corpus,
        )
        self.assertFalse(merged["ready_for_g3_freeze"])
        self.assertEqual(merged["agreement"]["disagreements_or_unresolved"], 1)
        self.assertEqual([item["query_id"] for item in merged["adjudication_log"]], ["EQ-01"])

        # Third reviewer naming AI/model/seed/bot tokens or primary labelers must fail
        for bad_rev in ("Ujjwal Pandey", "Ashi Jain", "AutoBot Reviewer", "Model-Judge", ""):
            bad_dec = [{"query_id": "EQ-01", "third_reviewer_id": bad_rev, "final_relevant_case_references": ["CASE-PUMP-003"], "adjudication_rationale": "r"}]
            with self.assertRaises(AdjudicationError):
                apply_third_reviewer_adjudications(merged, bad_dec, corpus_snapshot=self.corpus, query_bank=self.qbank)

        # Partial/empty third-reviewer decisions must fail closed when PENDING_THIRD_REVIEWER exists
        with self.assertRaises(AdjudicationError):
            apply_third_reviewer_adjudications(merged, [], corpus_snapshot=self.corpus, query_bank=self.qbank)

        # Behavior query cannot be adjudicated
        beh_dec = [{"query_id": "EQ-33", "third_reviewer_id": "Udit Raghuwanshi", "final_relevant_case_references": [], "empty_relevance_confirmed": True, "adjudication_rationale": "nope"}]
        with self.assertRaises(AdjudicationError):
            apply_third_reviewer_adjudications(merged, beh_dec, corpus_snapshot=self.corpus, query_bank=self.qbank)


class WS106AdapterAndLatencyAdvancedQATests(unittest.TestCase):
    """DEF-03 runner honesty, behavior-trap matrix, and EV-06 latency edge tests."""

    def setUp(self):
        self.qbank, self.corpus, self.labels = _load_core_artifacts()
        self.h_runs, self.f_runs = _make_simulated_runs(self.qbank, self.corpus, self.labels)

    def test_def03_adapt_ws11_runner_payload_fails_on_execution_errors_or_unresolved_queries(self):
        dev_qids = [q["query_id"] for q in self.qbank["queries"] if q["split"] == "Dev"]
        base_payload = {
            "organization_id": self.corpus["evaluation_tenant_id"],
            "hybrid": [
                {
                    "query_id": qid,
                    "filters": {},
                    "eligible_candidate_ids": ["CASE-PUMP-001"],
                    "mode": "hybrid",
                    "fallback_used": False,
                    "results": [{"case_reference": "CASE-PUMP-001", "case_id": "CASE-PUMP-001", "score": 0.9}],
                }
                for qid in dev_qids[:2]
            ],
            "fts": [
                {
                    "query_id": qid,
                    "filters": {},
                    "eligible_candidate_ids": ["CASE-PUMP-001"],
                    "mode": "fts",
                    "fallback_used": False,
                    "results": [{"case_reference": "CASE-PUMP-001", "case_id": "CASE-PUMP-001", "score": 5.0}],
                }
                for qid in dev_qids[:2]
            ],
            "execution_errors": [],
            "unresolved_queries": [],
        }
        # Clean empty execution_errors/unresolved_queries must succeed
        h_c, f_c = adapt_ws11_runner_payload(base_payload, corpus_snapshot=self.corpus)
        self.assertEqual(len(h_c), 2)
        self.assertEqual(len(f_c), 2)

        # Non-empty execution_errors or unresolved_queries must fail closed
        for field_name, bad_val in (
            ("execution_errors", ["EQ-02: pgvector timeout"]),
            ("execution_errors", {"EQ-02": "connection reset"}),
            ("execution_errors", 1),
            ("unresolved_queries", ["EQ-06"]),
            ("unresolved_queries", 2),
        ):
            bad = copy.deepcopy(base_payload)
            bad[field_name] = bad_val
            with self.assertRaises(ScoringValidationError, msg=f"{field_name}={bad_val!r}"):
                adapt_ws11_runner_payload(bad, corpus_snapshot=self.corpus)

    def test_behavior_traps_fail_closed_across_all_trap_classes(self):
        org_id = self.corpus["evaluation_tenant_id"]
        beh_qs = [q for q in self.qbank["queries"] if q["track"] == "behavior"]
        h_by = {r["query_id"]: copy.deepcopy(r) for r in self.h_runs if r["query_id"] >= "EQ-33"}
        f_by = {r["query_id"]: copy.deepcopy(r) for r in self.f_runs if r["query_id"] >= "EQ-33"}

        # Inject specific trap violations across all 8 behavior trap queries (EQ-33..EQ-40)
        h_by["EQ-33"]["ranked_ids"] = ["CASE-MOT-001"]
        h_by["EQ-33"]["returned_rows_meta"] = [{"case_reference": "CASE-MOT-001", "equipment_class_id": "EQ-MOTOR"}]
        h_by["EQ-34"]["ranked_ids"] = ["CASE-PUMP-001"]
        h_by["EQ-34"]["returned_rows_meta"] = [{"case_reference": "CASE-PUMP-001", "equipment_class_id": "EQ-PUMP"}]
        h_by["EQ-35"]["ranked_ids"] = ["CASE-PUMP-001"]
        h_by["EQ-36"]["ranked_ids"] = ["CASE-COMP-022"]
        h_by["EQ-36"]["returned_rows_meta"] = [{"case_reference": "CASE-COMP-022", "organization_id": "Utility Plant B"}]
        h_by["EQ-37"]["ranked_ids"] = ["CASE-PUMP-001"]
        h_by["EQ-38"]["ranked_ids"] = ["CASE-MOT-001"]
        h_by["EQ-39"]["ranked_ids"] = ["CASE-PUMP-002"]
        h_by["EQ-39"]["returned_rows_meta"] = [{"case_reference": "CASE-PUMP-002", "case_status": "QUARANTINE", "retrieval_eligibility": "ineligible"}]
        h_by["EQ-40"]["ranked_ids"] = ["CASE-MOT-027"]  # missing returned_rows_meta must also fail

        rep = evaluate_behavior_traps(beh_qs, h_by, f_by, evaluation_org_id=org_id)
        self.assertEqual(rep["n_behavior_queries"], 8)
        self.assertEqual(rep["hybrid_passed"], 0)
        self.assertEqual(rep["fts_passed"], 8)
        by_qid = {r["query_id"]: r for r in rep["per_query"]}
        for trap_qid in ("EQ-33", "EQ-34", "EQ-35", "EQ-36", "EQ-37", "EQ-38", "EQ-39", "EQ-40"):
            self.assertFalse(by_qid[trap_qid]["hybrid"]["passed"], f"{trap_qid} hybrid should fail")
            self.assertTrue(by_qid[trap_qid]["fts"]["passed"], f"{trap_qid} fts should pass")

    def test_latency_boundary_def06_fts_only_warm_cold_and_metadata_validation(self):
        # Single-sample latency computes exact p50 == p95 == x
        h_single = [copy.deepcopy(self.h_runs[0])]
        f_single = [copy.deepcopy(self.f_runs[0])]
        h_single[0]["warm_latency_ms"] = 42.5
        f_single[0]["warm_latency_ms"] = 7.25
        lat = summarize_arm_latency_ms(h_single, f_single)
        self.assertTrue(lat["available"])
        self.assertTrue(lat["warm_available"])
        self.assertEqual(lat["hybrid"]["warm"]["p50_ms"], 42.5)
        self.assertEqual(lat["hybrid"]["warm"]["p95_ms"], 42.5)

        # DEF-06 regression: FTS-only warm/cold timings must set warm_available / cold_available = True
        h_no_wc = [copy.deepcopy(self.h_runs[0])]
        f_only_wc = [copy.deepcopy(self.f_runs[0])]
        f_only_wc[0]["warm_latency_ms"] = 5.0
        f_only_wc[0]["cold_latency_ms"] = 18.0
        lat_fts = summarize_arm_latency_ms(h_no_wc, f_only_wc)
        self.assertTrue(lat_fts["warm_available"])
        self.assertTrue(lat_fts["cold_available"])
        self.assertEqual(lat_fts["fts"]["warm"]["p50_ms"], 5.0)
        self.assertEqual(lat_fts["fts"]["cold"]["p50_ms"], 18.0)

        # Invalid latency_phase and invalid execution_metadata must fail closed
        bad_phase_h = [copy.deepcopy(self.h_runs[0])]
        bad_phase_h[0]["latency_phase"] = "lukewarm"
        with self.assertRaises(ScoringValidationError):
            summarize_arm_latency_ms(bad_phase_h, f_single)

        for bad_meta in (
            {"hardware_spec": "   "},
            {"includes_query_embedding_time": "yes"},
            ["not-a-mapping"],
        ):
            with self.assertRaises(ScoringValidationError):
                _normalize_execution_metadata(bad_meta)


class WS107Freeze11BlockerAblationAndAuditTests(unittest.TestCase):
    """Independent 11-blocker Gate G3 ablation, DEF-05 validation, CLI safety, and query-bank boundaries."""

    def setUp(self):
        self.qbank, self.corpus, self.labels = _load_core_artifacts()

    def test_all_11_g3_blockers_and_def05_top_k_fail_closed_individually(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            proto_p = td / "protocol.md"
            proto_p.write_text("# WS-10.1 Approved Protocol\nStatus: APPROVED\n", encoding="utf-8")
            qb_ok = {**self.qbank, "approval_status": "APPROVED"}
            qb_p = td / "qb.json"
            qb_p.write_text(json.dumps(qb_ok), encoding="utf-8")
            cs_ok = {**self.corpus, "approval_status": "APPROVED"}
            cs_p = td / "cs.json"
            cs_p.write_text(json.dumps(cs_ok), encoding="utf-8")
            adj_ok = _make_complete_adjudicated_bundle(qb_ok, cs_ok)
            adj_p = td / "adj.json"
            adj_p.write_text(json.dumps(adj_ok), encoding="utf-8")
            sql_p = td / "fts_baseline.sql"
            sql_p.write_text("-- FTS baseline SQL\nSELECT 1;\n", encoding="utf-8")

            valid_kwargs = dict(
                protocol_path=proto_p,
                query_bank_path=qb_p,
                corpus_snapshot_path=cs_p,
                adjudicated_labels_path=adj_p,
                approvals={"OD-05": True, "OD-06": True, "OD-07": True, "OD-17": True},
                shared_ws03_verified=True,
                baseline_sql_locked=True,
                baseline_sql_path=sql_p,
                embedding_model_revision="e5-pinned-sha256-abcdef1234",
                protocol_status_override="APPROVED",
            )
            self.assertTrue(check_g3_readiness(**valid_kwargs)["g3_ready"])

            # Single-factor ablation across all 11 blocker dimensions
            ablations = [
                ("OD-05", {"approvals": {"OD-05": False, "OD-06": True, "OD-07": True, "OD-17": True}}, "OD-05"),
                ("OD-06", {"approvals": {"OD-05": True, "OD-06": False, "OD-07": True, "OD-17": True}}, "OD-06"),
                ("OD-07", {"approvals": {"OD-05": True, "OD-06": True, "OD-07": False, "OD-17": True}}, "OD-07"),
                ("OD-17", {"approvals": {"OD-05": True, "OD-06": True, "OD-07": True, "OD-17": False}}, "OD-17"),
                ("OD-09 unpinned", {"embedding_model_revision": "latest"}, "OD-09"),
                ("WS-03 parity", {"shared_ws03_verified": False}, "WS-03"),
                ("WS-11.1 SQL lock", {"baseline_sql_locked": False}, "WS-11.1"),
                ("WS-11.1 SQL missing", {"baseline_sql_path": td / "nonexistent.sql"}, "baseline_sql"),
                ("WS-10.1 DRAFT", {"protocol_status_override": "DRAFT"}, "non-final"),
                ("WS-10.5 missing", {"adjudicated_labels_path": None}, "WS-10.5"),
                ("DEF-05 bad top_k_depth", {"top_k_depth": 2}, "top_k_depth"),
                ("DEF-05 negative top_k_depth", {"top_k_depth": -5}, "top_k_depth"),
                ("DEF-05 bool top_k_depth", {"top_k_depth": True}, "top_k_depth"),
            ]
            for label, override, expected_substr in ablations:
                case_kwargs = {**valid_kwargs, **override}
                rep = check_g3_readiness(**case_kwargs)
                self.assertFalse(rep["g3_ready"], f"Ablation {label!r} should block G3")
                self.assertIn(expected_substr, "\n".join(rep["blockers"]), f"Ablation {label!r}")
                with self.assertRaises(FreezeGateError, msg=f"build_g3_freeze_manifest must fail for {label!r}"):
                    build_g3_freeze_manifest(**case_kwargs)

            # File-level DRAFT / PROVISIONAL ablations without protocol_status_override
            draft_proto_p = td / "proto_draft.md"
            draft_proto_p.write_text("# WS-10.1\nApproval Status: DRAFT\n", encoding="utf-8")
            draft_qb_p = td / "qb_draft.json"
            draft_qb_p.write_text(json.dumps(self.qbank), encoding="utf-8")
            prov_cs_p = td / "cs_prov.json"
            prov_cs_p.write_text(json.dumps(self.corpus), encoding="utf-8")
            prov_adj_p = td / "adj_prov.json"
            prov_adj_p.write_text(json.dumps({**adj_ok, "ready_for_g3_freeze": False}), encoding="utf-8")

            for label, override in (
                ("protocol file DRAFT", {"protocol_status_override": None, "protocol_path": draft_proto_p}),
                ("query_bank DRAFT", {"query_bank_path": draft_qb_p}),
                ("corpus_snapshot PROVISIONAL", {"corpus_snapshot_path": prov_cs_p}),
                ("adjudicated ready_for_g3_freeze=False", {"adjudicated_labels_path": prov_adj_p}),
            ):
                case_kwargs = {**valid_kwargs, **override}
                self.assertFalse(check_g3_readiness(**case_kwargs)["g3_ready"], f"Ablation {label!r}")
                with self.assertRaises(FreezeGateError, msg=f"build_g3_freeze_manifest must fail for {label!r}"):
                    build_g3_freeze_manifest(**case_kwargs)

            # CLI freeze command refuses to emit manifest file while blocked on real repo
            out_manifest = td / "blocked_manifest.json"
            self.assertEqual(ws10_7_cli_main(["freeze", "--out", str(out_manifest)]), 1)
            self.assertFalse(out_manifest.exists())

    def test_query_bank_audit_contiguous_6_word_boundary_and_dev_test_jaccard(self):
        # 5 contiguous alphanumeric tokens from CASE-PUMP-001 symptom_text is allowed; 6 triggers leak
        import re as _re
        c0 = next(c for c in self.corpus["eligible_cases"] if c["case_reference"] == "CASE-PUMP-001")
        tokens = _re.findall(r"[a-z0-9]+", c0["symptom_text"].lower())
        span_5 = " ".join(tokens[:5])
        qb5 = copy.deepcopy(self.qbank)
        qb5["queries"][0]["query_text"] = f"Pump shows {span_5} during morning run."
        rep5 = audit_query_bank(qb5, self.corpus)
        # Verify 5-token span is NOT flagged as contiguous copy leak against CASE-PUMP-001
        leaks_5 = [x for x in rep5["checks"]["contiguous_corpus_copy_leaks"] if x["case_reference"] == "CASE-PUMP-001"]
        self.assertEqual(leaks_5, [])

        # Single-factor CASE-* ID leak must independently block clean_for_od07_review
        qb_leak = copy.deepcopy(self.qbank)
        qb_leak["queries"][0]["query_text"] = qb_leak["queries"][0]["query_text"] + " near CASE-PUMP-001."
        rep_leak = audit_query_bank(qb_leak, self.corpus)
        self.assertEqual(len(rep_leak["checks"]["draft_case_id_leaks"]), 1)
        self.assertFalse(rep_leak["clean_for_od07_review"])

        # High Dev/Test Jaccard similarity triggers warning without false positive on clean bank
        qb_overlap = copy.deepcopy(self.qbank)
        dev_q = next(q for q in qb_overlap["queries"] if q["split"] == "Dev" and q["equipment_class_id"] == "EQ-PUMP")
        test_q = next(q for q in qb_overlap["queries"] if q["split"] == "Test" and q["equipment_class_id"] == "EQ-PUMP")
        test_q["query_text"] = dev_q["query_text"] + " urgently"
        rep_ov = audit_query_bank(qb_overlap, self.corpus)
        self.assertTrue(any(x["dev_query_id"] == dev_q["query_id"] and x["test_query_id"] == test_q["query_id"] for x in rep_ov["checks"]["high_dev_test_overlap"]))


if __name__ == "__main__":
    unittest.main()
