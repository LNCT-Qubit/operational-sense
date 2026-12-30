"""Hand-calculated unit tests for Sprint 4 WS-10.6 scoring, EV-03 parity, and paired stats.

Every test uses small, deterministic, manually verified numbers (no 80-case seed DB, no
embedding model, no production retrieval calls). Inline comments explain why each expected
number is mathematically exact.
"""
from __future__ import annotations

import unittest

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
    score_mrr_at_3,
    score_mrr_at_10,
    score_mrr_at_k,
    score_query,
    score_recall_at_k,
    serialize_results_deterministic,
    verify_aggregates_independently,
)


class HandCalculatedMetricTests(unittest.TestCase):
    def test_no_relevant_case_retrieved_scores_zero(self):
        # Ranked 10 irrelevant cases while R(q) = {CASE-A, CASE-B}.
        # Intersection with top-3 is 0 -> Hit@3 = 0.0, Recall@3 = 0/2 = 0.0.
        # No relevant case in top-3 or top-10 -> MRR@3 = 0.0, MRR@10 = 0.0.
        ranked = [f"CASE-X{i:02d}" for i in range(1, 11)]
        relevant = ["CASE-A", "CASE-B"]
        self.assertEqual(score_hit_at_k(ranked, relevant, k=3), 0.0)
        self.assertEqual(score_recall_at_k(ranked, relevant, k=3), 0.0)
        self.assertEqual(score_mrr_at_3(ranked, relevant), 0.0)
        self.assertEqual(score_mrr_at_10(ranked, relevant), 0.0)

    def test_first_relevant_at_rank_1_2_and_3(self):
        # Rank 1: |top-3 & {CASE-A}| = 1 -> Hit@3=1.0, Recall@3=1/1=1.0, MRR@3=1/1=1.0, MRR@10=1/1=1.0.
        r1 = ["CASE-A", "CASE-X1", "CASE-X2"]
        self.assertEqual(score_hit_at_k(r1, ["CASE-A"]), 1.0)
        self.assertEqual(score_recall_at_k(r1, ["CASE-A"]), 1.0)
        self.assertEqual(score_mrr_at_3(r1, ["CASE-A"]), 1.0)
        self.assertEqual(score_mrr_at_10(r1, ["CASE-A"]), 1.0)

        # Rank 2: Hit@3=1.0, Recall@3=1/1=1.0, 1/rank = 1/2 = 0.5 for both MRR@3 and MRR@10.
        r2 = ["CASE-X1", "CASE-A", "CASE-X2"]
        self.assertEqual(score_hit_at_k(r2, ["CASE-A"]), 1.0)
        self.assertEqual(score_recall_at_k(r2, ["CASE-A"]), 1.0)
        self.assertAlmostEqual(score_mrr_at_3(r2, ["CASE-A"]), 0.5)
        self.assertAlmostEqual(score_mrr_at_10(r2, ["CASE-A"]), 0.5)

        # Rank 3: Hit@3=1.0, Recall@3=1/1=1.0, 1/rank = 1/3 for both MRR@3 and MRR@10.
        r3 = ["CASE-X1", "CASE-X2", "CASE-A"]
        self.assertEqual(score_hit_at_k(r3, ["CASE-A"]), 1.0)
        self.assertEqual(score_recall_at_k(r3, ["CASE-A"]), 1.0)
        self.assertAlmostEqual(score_mrr_at_3(r3, ["CASE-A"]), 1.0 / 3.0)
        self.assertAlmostEqual(score_mrr_at_10(r3, ["CASE-A"]), 1.0 / 3.0)

    def test_relevant_beyond_rank_3_but_within_rank_10(self):
        # First relevant case at rank 4: top-3 = {X1, X2, X3} contains 0 relevant cases.
        # Therefore Hit@3 = 0.0, Recall@3 = 0.0, MRR@3 = 0.0, whereas MRR@10 = 1/4 = 0.25.
        ranked_rank4 = ["X1", "X2", "X3", "CASE-REL", "X5", "X6", "X7", "X8", "X9", "X10"]
        self.assertEqual(score_hit_at_k(ranked_rank4, ["CASE-REL"]), 0.0)
        self.assertEqual(score_recall_at_k(ranked_rank4, ["CASE-REL"]), 0.0)
        self.assertEqual(score_mrr_at_3(ranked_rank4, ["CASE-REL"]), 0.0)
        self.assertAlmostEqual(score_mrr_at_10(ranked_rank4, ["CASE-REL"]), 0.25)

        # First relevant case at exact rank 10: MRR@10 = 1/10 = 0.10; at rank 11: MRR@10 = 0.0.
        ranked_rank10 = [f"X{i}" for i in range(1, 10)] + ["CASE-REL"]
        self.assertAlmostEqual(score_mrr_at_10(ranked_rank10, ["CASE-REL"]), 0.10)
        self.assertEqual(score_mrr_at_3(ranked_rank10, ["CASE-REL"]), 0.0)

        ranked_rank11 = [f"X{i}" for i in range(1, 11)] + ["CASE-REL"]
        self.assertEqual(score_mrr_at_10(ranked_rank11, ["CASE-REL"]), 0.0)

    def test_multiple_relevant_cases_and_partial_top3_recall(self):
        # Ground truth |R(q)| = 4: {R1, R2, R3, R4}.
        # Retrieved: [X1, R3, R1, X2, X3, R4] -> top-3 has {R3, R1} (2 out of 4 relevant cases).
        # Mathematical expectations:
        #   Hit@3    = 1.0 (at least one relevant item in top-3)
        #   Recall@3 = 2 / 4 = 0.50 (R4 at rank 6 is outside top-3; R2 unretrieved)
        #   MRR@3    = 1 / 2 = 0.50 (earliest relevant rank in top-3 is rank 2 = R3)
        #   MRR@10   = 1 / 2 = 0.50 (earliest relevant rank in top-10 is also rank 2 = R3)
        ranked = ["X1", "R3", "R1", "X2", "X3", "R4"]
        relevant = ["R1", "R2", "R3", "R4"]
        row = score_query("EQ-MULTI", ranked, relevant)
        self.assertEqual(row["relevant_count"], 4)
        self.assertEqual(row["hit_at_3"], 1.0)
        self.assertAlmostEqual(row["recall_at_3"], 0.5)
        self.assertAlmostEqual(row["mrr_at_3"], 0.5)
        self.assertAlmostEqual(row["mrr_at_10"], 0.5)

    def test_empty_relevance_set_excluded_from_aggregates(self):
        # Empty R(q) = [] yields None for every metric (not 0.0!) and is excluded from macro-mean.
        res = score_arm([
            {"query_id": "EQ-ANS-1", "ranked_ids": ["C1", "C2", "C3"], "relevant_ids": ["C1"]},
            {"query_id": "EQ-ANS-2", "ranked_ids": ["X1", "X2", "X3", "C4"], "relevant_ids": ["C4"]},
            {"query_id": "EQ-NOMATCH", "ranked_ids": ["X1", "X2"], "relevant_ids": []},
        ])
        # Answerable = {EQ-ANS-1, EQ-ANS-2} -> N_ans = 2 (EQ-NOMATCH excluded from denominator).
        #   Hit@3:    (1.0 + 0.0) / 2 = 0.50
        #   Recall@3: (1.0 + 0.0) / 2 = 0.50
        #   MRR@10:   (1.0 + 0.25) / 2 = 0.625
        #   MRR@3:    (1.0 + 0.0) / 2 = 0.50
        self.assertEqual(res["n_total_queries"], 3)
        self.assertEqual(res["n_answerable"], 2)
        self.assertEqual(res["n_empty_relevance"], 1)
        self.assertEqual(res["empty_relevance_query_ids"], ["EQ-NOMATCH"])
        self.assertAlmostEqual(res["aggregates"]["hit_at_3"], 0.5)
        self.assertAlmostEqual(res["aggregates"]["recall_at_3"], 0.5)
        self.assertAlmostEqual(res["aggregates"]["mrr_at_10"], 0.625)
        self.assertAlmostEqual(res["aggregates"]["mrr_at_3"], 0.5)
        no_match_row = next(r for r in res["per_query"] if r["query_id"] == "EQ-NOMATCH")
        self.assertFalse(no_match_row["is_answerable"])
        for metric_key in ("hit_at_3", "recall_at_3", "mrr_at_10", "mrr_at_3"):
            self.assertIsNone(no_match_row[metric_key])

    def test_empty_ranking_and_ranking_shorter_than_k(self):
        # Empty ranking [] with non-empty R(q) -> 0.0 across all metrics (never None or error).
        self.assertEqual(score_hit_at_k([], ["C1"]), 0.0)
        self.assertEqual(score_recall_at_k([], ["C1", "C2"]), 0.0)
        self.assertEqual(score_mrr_at_3([], ["C1"]), 0.0)
        self.assertEqual(score_mrr_at_10([], ["C1"]), 0.0)

        # Shorter ranking length 2 with |R(q)| = 2, hit at rank 2 -> Hit@3=1.0, Recall@3=1/2=0.5, MRR@10=0.5.
        short = ["X1", "C2"]
        self.assertEqual(score_hit_at_k(short, ["C1", "C2"], k=3), 1.0)
        self.assertAlmostEqual(score_recall_at_k(short, ["C1", "C2"], k=3), 0.5)
        self.assertAlmostEqual(score_mrr_at_10(short, ["C1", "C2"]), 0.5)

    def test_configurable_mrr_window_for_pending_od06(self):
        # Default primary_mrr_k MUST be 3 (MRR@3 per Sprint 4 specification; MRR@10 never replaces MRR@3).
        default_cfg = ScoringConfig()
        self.assertEqual(default_cfg.primary_mrr_k, 3)
        self.assertEqual(default_cfg.diagnostic_mrr_k, 10)

        ranked = ["X1", "X2", "X3", "C1"]
        row_default = score_query("Q1", ranked, ["C1"])
        self.assertEqual(row_default["primary_mrr_k"], 3)
        self.assertEqual(row_default["primary_mrr"], 0.0)
        self.assertEqual(row_default["mrr_at_3"], 0.0)
        self.assertAlmostEqual(row_default["mrr_at_10"], 0.25)

        cfg_k10 = ScoringConfig(primary_mrr_k=10, od06_approved=False)
        row_k10 = score_query("Q1", ranked, ["C1"], config=cfg_k10)
        self.assertEqual(row_k10["primary_mrr_k"], 10)
        self.assertAlmostEqual(row_k10["primary_mrr"], 0.25)
        self.assertEqual(row_k10["mrr_at_3"], 0.0)
        self.assertAlmostEqual(score_mrr_at_k(ranked, ["C1"], k=5), 0.25)


class InputValidationTests(unittest.TestCase):
    def test_duplicate_retrieved_id_raises(self):
        with self.assertRaises(ScoringValidationError) as ctx:
            score_hit_at_k(["C1", "C2", "C1"], ["C1"])
        self.assertIn("Duplicate retrieved case ID 'C1'", str(ctx.exception))

        # Duplicate beyond K=3 must also be caught rather than masked by slice/set().
        with self.assertRaises(ScoringValidationError):
            score_mrr_at_10(["C1", "C2", "C3", "C4", "C2"], ["C1"])

    def test_duplicate_relevant_id_raises(self):
        with self.assertRaises(ScoringValidationError):
            score_recall_at_k(["C1"], ["C1", "C1"])

    def test_invalid_containers_and_empty_or_unknown_ids_raise(self):
        for bad_ranked in (None, "CASE-1", {"CASE-1"}, {"a": 1}, [None], ["   "], [123]):
            with self.assertRaises(ScoringValidationError):
                score_hit_at_k(bad_ranked, ["CASE-1"])

        for bad_rel in (None, "CASE-1", {"a": 1}, [None], ["  "]):
            with self.assertRaises(ScoringValidationError):
                score_hit_at_k(["CASE-1"], bad_rel)

        known = frozenset({"CASE-1", "CASE-2"})
        with self.assertRaises(ScoringValidationError):
            score_hit_at_k(["CASE-UNKNOWN"], ["CASE-1"], known_case_ids=known)
        with self.assertRaises(ScoringValidationError):
            score_recall_at_k(["CASE-1"], ["CASE-NOT-IN-CORPUS"], known_case_ids=known)

    def test_scored_candidates_tie_breaking_and_invalid_scores_rejected(self):
        # Exact tie + near tie within tie_tolerance=1e-12 break by case_reference ASC.
        cands = [
            {"case_id": "uuid-2", "case_reference": "CASE-PUMP-010", "similarity": 0.85},
            {"case_id": "uuid-1", "case_reference": "CASE-PUMP-002", "similarity": 0.85 + 5e-13},
            {"case_id": "uuid-3", "case_reference": "CASE-PUMP-005", "similarity": 0.90},
        ]
        self.assertEqual(
            normalize_scored_candidates(cands, tie_break_key="case_reference"),
            ["CASE-PUMP-005", "CASE-PUMP-002", "CASE-PUMP-010"],
        )
        # Alternate OD-06 tie-breaker case_id ASC orders uuid-1 before uuid-2 even if case_reference swaps.
        cands_alt = [
            {"case_id": "0000-b", "case_reference": "CASE-PUMP-001", "similarity": 0.85},
            {"case_id": "0000-a", "case_reference": "CASE-PUMP-009", "similarity": 0.85},
        ]
        self.assertEqual(
            normalize_scored_candidates(cands_alt, tie_break_key="case_id"),
            ["CASE-PUMP-009", "CASE-PUMP-001"],
        )
        # Top-K slicing after deterministic tie-break
        self.assertEqual(normalize_scored_candidates(cands, top_k=2), ["CASE-PUMP-005", "CASE-PUMP-002"])

        # Invalid scores (NaN, inf, -inf, bool, str, None) must fail cleanly
        for bad_score in (float("nan"), float("inf"), float("-inf"), True, "0.85", None):
            with self.assertRaises(ScoringValidationError):
                normalize_scored_candidates([
                    {"case_id": "uuid-1", "case_reference": "CASE-PUMP-001", "similarity": bad_score}
                ])

        # Invalid paired metric scores (NaN, inf, bool) must raise, never turn into losses
        for bad_metric in (float("nan"), float("inf"), True):
            with self.assertRaises(ScoringValidationError):
                compare_paired_per_query(
                    [{"query_id": "Q1", "mrr_at_10": bad_metric}],
                    [{"query_id": "Q1", "mrr_at_10": 0.5}],
                    metric="mrr_at_10",
                )
            with self.assertRaises(ScoringValidationError):
                compute_relative_lift(bad_metric, 0.5)


class EV03ParityTests(unittest.TestCase):
    def test_matching_contexts_pass_ev03_parity(self):
        pool = ("CASE-1", "CASE-2", "CASE-3")
        h = ArmEvaluationContext(
            arm="hybrid",
            query_id="EQ-01",
            query_text="bearing heat noise",
            organization_id="org-demo",
            filters={"equipment_class_id": "EQ-PUMP", "subsystem_id": None},
            eligible_candidate_ids=pool,
            retrieved_ids=["CASE-2", "CASE-1"],
        )
        f = ArmEvaluationContext(
            arm="fts",
            query_id="EQ-01",
            query_text="bearing heat noise",
            organization_id="org-demo",
            filters={"equipment_class_id": "EQ-PUMP"},  # None-valued filter normalized uniformly
            eligible_candidate_ids=list(reversed(pool)),
            retrieved_ids=["CASE-3"],
        )
        out = assert_candidate_parity(h, f)
        self.assertTrue(out["parity_verified"])
        self.assertEqual(out["eligible_count"], 3)

    def test_candidate_or_context_mismatch_fails_clearly(self):
        base = dict(
            query_id="EQ-01",
            query_text="bearing heat",
            organization_id="org-demo",
            filters={"equipment_class_id": "EQ-PUMP"},
            eligible_candidate_ids=("CASE-1", "CASE-2"),
        )
        # Missing / extra candidate ID
        with self.assertRaises(ParityMismatchError) as ctx:
            assert_candidate_parity(
                {**base, "eligible_candidate_ids": ("CASE-1", "CASE-2", "CASE-3")},
                {**base, "eligible_candidate_ids": ("CASE-1", "CASE-4")},
            )
        msg = str(ctx.exception)
        self.assertIn("only_in_hybrid=['CASE-2', 'CASE-3']", msg)
        self.assertIn("only_in_fts=['CASE-4']", msg)

        # Tenant mismatch
        with self.assertRaises(ParityMismatchError):
            assert_candidate_parity(base, {**base, "organization_id": "org-other"})

        # Filter mismatch (e.g. FTS omitting subsystem_id)
        with self.assertRaises(ParityMismatchError):
            assert_candidate_parity({**base, "filters": {"equipment_class_id": "EQ-PUMP", "subsystem_id": 12}}, base)

        # Retrieved ID outside eligible candidate universe
        with self.assertRaises(ScoringValidationError):
            assert_candidate_parity({**base, "retrieved_ids": ["CASE-QUARANTINED"]}, base)

        # Batch query-set mismatch
        with self.assertRaises(ParityMismatchError):
            assert_batch_parity([base], [{**base, "query_id": "EQ-02"}])

        # EV-03 DR-05/DR-18 fallback_used=True or non-hybrid mode in hybrid arm must abort
        with self.assertRaises(ParityMismatchError):
            assert_candidate_parity({**base, "mode": "hybrid", "fallback_used": True}, base)
        with self.assertRaises(ParityMismatchError):
            assert_candidate_parity({**base, "mode": "keyword"}, base)
        with self.assertRaises(ParityMismatchError):
            assert_candidate_parity({**base, "mode": "hybrid", "fallback_used": False}, {**base, "mode": "hybrid"})
        ok = assert_candidate_parity(
            {**base, "mode": "hybrid", "fallback_used": False},
            {**base, "mode": "fts", "fallback_used": False},
        )
        self.assertTrue(ok["parity_verified"])


class PairedStatisticsAndZeroBaselineTests(unittest.TestCase):
    def test_relative_lift_and_zero_baseline(self):
        # FTS = 0.40, Hybrid = 0.60 -> delta = +0.20, lift = (0.20 / 0.40) * 100 = +50.0% (>35%).
        comp = compute_relative_lift(0.60, 0.40)
        self.assertAlmostEqual(comp["absolute_diff"], 0.20)
        self.assertAlmostEqual(comp["relative_improvement_pct"], 50.0)
        self.assertEqual(comp["status"], "computed")
        self.assertTrue(comp["meets_target"])

        # Zero baseline: must NEVER fabricate inf or +100%; report delta and not_computable_zero_baseline.
        zero_base = compute_relative_lift(0.50, 0.0)
        self.assertAlmostEqual(zero_base["absolute_diff"], 0.50)
        self.assertIsNone(zero_base["relative_improvement_pct"])
        self.assertEqual(zero_base["status"], "not_computable_zero_baseline")
        self.assertIsNone(zero_base["meets_target"])

    def test_win_loss_tie_and_exact_two_sided_sign_test(self):
        h_rows = [
            {"query_id": "Q1", "mrr_at_10": 1.0},    # win vs 0.5
            {"query_id": "Q2", "mrr_at_10": 0.5},    # tie vs 0.5
            {"query_id": "Q3", "mrr_at_10": 0.25},   # loss vs 1.0
            {"query_id": "Q4", "mrr_at_10": 0.5},    # win vs 0.0
            {"query_id": "Q5", "mrr_at_10": None},   # empty relevance skipped
        ]
        f_rows = [
            {"query_id": "Q1", "mrr_at_10": 0.5},
            {"query_id": "Q2", "mrr_at_10": 0.5},
            {"query_id": "Q3", "mrr_at_10": 1.0},
            {"query_id": "Q4", "mrr_at_10": 0.0},
            {"query_id": "Q5", "mrr_at_10": None},
        ]
        wlt = compare_paired_per_query(h_rows, f_rows, metric="mrr_at_10")
        self.assertEqual(wlt["n_pairs"], 4)
        self.assertEqual(wlt["n_skipped_empty_relevance"], 1)
        self.assertEqual((wlt["wins"], wlt["losses"], wlt["ties"], wlt["discordant"]), (2, 1, 1, 3))

        # Exact two-sided sign test hand calculations:
        # 1) wins=4, losses=0 (m=4, k=0): p = 2 * C(4,0) / 2^4 = 2 / 16 = 0.125
        s1 = exact_two_sided_sign_test(4, 0)
        self.assertAlmostEqual(s1["p_value"], 0.125)
        self.assertTrue(s1["computable"])

        # 2) wins=6, losses=0 (m=6, k=0): p = 2 * 1 / 64 = 0.03125
        self.assertAlmostEqual(exact_two_sided_sign_test(6, 0)["p_value"], 0.03125)

        # 3) wins=3, losses=1 (m=4, k=1): p = 2 * (C(4,0) + C(4,1)) / 16 = 2 * 5 / 16 = 0.625
        self.assertAlmostEqual(exact_two_sided_sign_test(3, 1)["p_value"], 0.625)

        # 4) all ties (0, 0): computable=False, p=1.0
        s0 = exact_two_sided_sign_test(0, 0)
        self.assertEqual(s0["p_value"], 1.0)
        self.assertFalse(s0["computable"])

    def test_bootstrap_determinism_and_honest_interpretation(self):
        # Straddles zero -> must report "inconclusive", never significant improvement.
        deltas_mixed = [0.5, -0.25, 0.25, 0.0]
        b1 = bootstrap_mean_diff_ci(deltas_mixed, n_resamples=10_000, seed=42)
        b2 = bootstrap_mean_diff_ci(deltas_mixed, n_resamples=10_000, seed=42)
        self.assertEqual(b1, b2)
        self.assertAlmostEqual(b1["observed_mean_diff"], 0.125)
        self.assertEqual(b1["interpretation"], "inconclusive")

        # All-tie deltas = [0, 0, 0] -> zero width interval [0.0, 0.0], strictly "inconclusive".
        b_tie = bootstrap_mean_diff_ci([0.0, 0.0, 0.0], n_resamples=10_000, seed=42)
        self.assertEqual(b_tie["ci_low"], 0.0)
        self.assertEqual(b_tie["ci_high"], 0.0)
        self.assertEqual(b_tie["interpretation"], "inconclusive")

        # Empty deltas -> insufficient_data
        b_empty = bootstrap_mean_diff_ci([])
        self.assertEqual(b_empty["interpretation"], "insufficient_data")
        self.assertIsNone(b_empty["ci_low"])

        # Strictly positive deltas -> ci_low > 0 -> "consistent_with_improvement"
        b_pos = bootstrap_mean_diff_ci([0.5, 0.5, 0.25, 0.75], n_resamples=10_000, seed=42)
        self.assertGreater(b_pos["ci_low"], 0.0)
        self.assertEqual(b_pos["interpretation"], "consistent_with_improvement")

    def test_end_to_end_pipeline_is_byte_for_byte_deterministic(self):
        pool = ("C1", "C2", "C3", "C4", "C5")
        h_rec = [
            {"query_id": "EQ-01", "ranked_ids": ["C1", "C2", "C3", "C4"], "relevant_ids": ["C1", "C4"]},
            {"query_id": "EQ-02", "ranked_ids": ["C3", "C1", "C2", "C5"], "relevant_ids": ["C5"]},
            {"query_id": "EQ-03", "ranked_ids": ["C2"], "relevant_ids": []},
        ]
        f_rec = [
            {"query_id": "EQ-01", "ranked_ids": ["C3", "C1", "C2", "C4"], "relevant_ids": ["C1", "C4"]},
            {"query_id": "EQ-02", "ranked_ids": ["C3", "C2", "C1"], "relevant_ids": ["C5"]},
            {"query_id": "EQ-03", "ranked_ids": [], "relevant_ids": []},
        ]
        h_ctx = [
            ArmEvaluationContext("hybrid", r["query_id"], f"q {r['query_id']}", "org-a", {"equipment_class_id": "EQ-PUMP"}, pool, r["ranked_ids"])
            for r in h_rec
        ]
        f_ctx = [
            ArmEvaluationContext("fts", r["query_id"], f"q {r['query_id']}", "org-a", {"equipment_class_id": "EQ-PUMP"}, pool, r["ranked_ids"])
            for r in f_rec
        ]
        res1 = evaluate_paired_comparison(h_rec, f_rec, hybrid_parity=h_ctx, fts_parity=f_ctx, known_case_ids=frozenset(pool))
        res2 = evaluate_paired_comparison(h_rec, f_rec, hybrid_parity=h_ctx, fts_parity=f_ctx, known_case_ids=frozenset(pool))
        self.assertEqual(serialize_results_deterministic(res1), serialize_results_deterministic(res2))
        self.assertTrue(res1["ev03_parity_verified"])
        self.assertEqual(res1["protocol_status"], "DRAFT_PENDING_OD06_APPROVAL")
        # Hybrid aggregates over EQ-01 and EQ-02 (EQ-03 empty relevance excluded):
        #   EQ-01: Hit@3=1.0, Recall@3=1/2=0.5, MRR@10=1.0,  MRR@3=1.0
        #   EQ-02: Hit@3=0.0, Recall@3=0/1=0.0, MRR@10=0.25, MRR@3=0.0 (C5 at rank 4)
        #   Mean:  Hit@3=0.5, Recall@3=0.25,    MRR@10=0.625, MRR@3=0.5
        self.assertAlmostEqual(res1["hybrid"]["aggregates"]["hit_at_3"], 0.5)
        self.assertAlmostEqual(res1["hybrid"]["aggregates"]["recall_at_3"], 0.25)
        self.assertAlmostEqual(res1["hybrid"]["aggregates"]["mrr_at_10"], 0.625)
        self.assertAlmostEqual(res1["hybrid"]["aggregates"]["mrr_at_3"], 0.5)
        self.assertTrue(verify_aggregates_independently(res1)["ev04_recomputation_verified"])

        tampered = {**res1, "hybrid": {**res1["hybrid"], "aggregates": {**res1["hybrid"]["aggregates"], "hit_at_3": 0.99}}}
        with self.assertRaises(ScoringValidationError):
            verify_aggregates_independently(tampered)

        tampered_boot = {
            **res1,
            "paired_statistics": {
                **res1["paired_statistics"],
                "hit_at_3": {
                    **res1["paired_statistics"]["hit_at_3"],
                    "bootstrap_ci": {
                        **res1["paired_statistics"]["hit_at_3"]["bootstrap_ci"],
                        "observed_mean_diff": 0.99,
                    },
                },
            },
        }
        with self.assertRaises(ScoringValidationError):
            verify_aggregates_independently(tampered_boot)

        tampered_hit_target = {
            **res1,
            "provisional_targets": {
                **res1["provisional_targets"],
                "hit_at_3_ge_80pct": not res1["provisional_targets"]["hit_at_3_ge_80pct"],
            },
        }
        with self.assertRaises(ScoringValidationError):
            verify_aggregates_independently(tampered_hit_target)

        tampered_lift_target = {
            **res1,
            "provisional_targets": {
                **res1["provisional_targets"],
                "relative_lift_gt_35pct": {
                    **res1["provisional_targets"]["relative_lift_gt_35pct"],
                    "hit_at_3": "BOGUS",
                },
            },
        }
        with self.assertRaises(ScoringValidationError):
            verify_aggregates_independently(tampered_lift_target)

        empty_only = evaluate_paired_comparison(
            [{"query_id": "EQ-01", "ranked_ids": ["C1"], "relevant_ids": []}],
            [{"query_id": "EQ-01", "ranked_ids": ["C1"], "relevant_ids": []}],
            known_case_ids=frozenset(["C1"]),
        )
        self.assertTrue(verify_aggregates_independently(empty_only)["ev04_recomputation_verified"])

    def test_invalid_explicit_rank_rejected_and_paired_win_loss_tie_counts_exact(self):
        for bad_rank in (0, -1, True, "1", 1.5):
            with self.assertRaises(ScoringValidationError):
                normalize_scored_candidates([
                    {"case_id": "uuid-1", "case_reference": "CASE-PUMP-001", "similarity": 0.9, "rank": bad_rank}
                ])

        # Hybrid wins EQ-01 (rank 1 vs 3), FTS wins EQ-02 (rank 1 vs 4), Tie on EQ-03 (rank 2 vs 2)
        pool = ("C1", "C2", "C3", "C4", "C5")
        h_rec = [
            {"query_id": "EQ-01", "ranked_ids": ["C1", "C2", "C3"], "relevant_ids": ["C1"]},
            {"query_id": "EQ-02", "ranked_ids": ["C2", "C3", "C4", "C1"], "relevant_ids": ["C1"]},
            {"query_id": "EQ-03", "ranked_ids": ["C2", "C1", "C3"], "relevant_ids": ["C1"]},
        ]
        f_rec = [
            {"query_id": "EQ-01", "ranked_ids": ["C2", "C3", "C1"], "relevant_ids": ["C1"]},
            {"query_id": "EQ-02", "ranked_ids": ["C1", "C2", "C3"], "relevant_ids": ["C1"]},
            {"query_id": "EQ-03", "ranked_ids": ["C3", "C1", "C2"], "relevant_ids": ["C1"]},
        ]
        res = evaluate_paired_comparison(h_rec, f_rec, known_case_ids=frozenset(pool))
        self.assertEqual(res["paired_statistics"]["mrr_at_3"]["wins"], 1)
        self.assertEqual(res["paired_statistics"]["mrr_at_3"]["losses"], 1)
        self.assertEqual(res["paired_statistics"]["mrr_at_3"]["ties"], 1)


if __name__ == "__main__":
    unittest.main()
