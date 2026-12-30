"""Tests for WS-10.6 runner adapter, split isolation, subgroup breakdowns, and behavior traps."""
from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from retrieval import sprint4_report

from retrieval.sprint4_scoring import ParityMismatchError, ScoringConfig, ScoringValidationError
from retrieval.ws10_4a_labeling import (
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
    build_provisional_labeling_dataset,
)
from retrieval.ws10_6_runner_adapter import (
    adapt_ws11_runner_payload,
    main as ws10_6_cli_main,
    render_sprint4_evaluation_report_markdown,
    score_benchmark_runs,
    serialize_adapter_report,
)


def _build_fixture_inputs(corpus, qbank, base_labels):
    labels = copy.deepcopy(base_labels)
    by_cls = {}
    for c in corpus["eligible_cases"]:
        by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])

    for q in labels["queries"]:
        if q["track"] == "ranking":
            q["labeling_status"] = "LABELED"
            q["human_reviewed"] = True
            q["label_source"] = "test_adapter_fixture"
            q["ambiguity_or_unresolved"] = False
            q["unresolved_reason"] = None
            q["partially_relevant_case_references"] = []
            q["empty_relevance_confirmed"] = False
            q["relevant_case_references"] = [by_cls[q["equipment_class_id"]][0]]

    h_runs, f_runs = [], []
    org_id = corpus["evaluation_tenant_id"]
    for q in qbank["queries"]:
        qid = q["query_id"]
        cls = q["equipment_class_id"]
        pool = by_cls[cls]
        filters = {"equipment_class_id": cls}
        if q["subsystem_name"] is not None:
            filters["subsystem_id"] = q["subsystem_name"]

        if q["track"] == "ranking":
            h_ranked = [pool[0], pool[1]]
            f_ranked = [pool[1], pool[0]]
            h_meta, f_meta = [], []
        else:
            # Default clean behavior pass: 0 strict results for cross-asset/OOD/chatter,
            # and valid Demo Org only for RLS/quarantine.
            if qid in ("EQ-36", "EQ-40"):
                h_ranked = [pool[0]]
                f_ranked = []
                h_meta = [{
                    "case_reference": pool[0],
                    "organization_id": org_id,
                    "equipment_class_id": cls,
                    "case_status": "VERIFIED",
                    "retrieval_eligibility": "eligible",
                }]
                f_meta = []
            else:
                h_ranked, f_ranked = [], []
                h_meta, f_meta = [], []

        h_runs.append({
            "query_id": qid,
            "organization_id": org_id,
            "filters": filters,
            "eligible_candidate_ids": pool,
            "ranked_ids": h_ranked,
            "returned_rows_meta": h_meta,
        })
        f_runs.append({
            "query_id": qid,
            "organization_id": org_id,
            "filters": filters,
            "eligible_candidate_ids": pool,
            "ranked_ids": f_ranked,
            "returned_rows_meta": f_meta,
        })
    return labels, h_runs, f_runs


class WS106AdapterTests(unittest.TestCase):
    def setUp(self):
        self.corpus = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        self.qbank = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
        self.base_labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))
        self.labels, self.h_runs, self.f_runs = _build_fixture_inputs(self.corpus, self.qbank, self.base_labels)

    def test_dev_and_test_splits_score_deterministically_with_subgroups_and_behavior(self):
        dev_res = score_benchmark_runs(
            self.labels,
            self.h_runs,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
        )
        self.assertEqual(dev_res["overall"]["hybrid"]["n_answerable"], 6)
        self.assertEqual(dev_res["behavior_traps"]["n_behavior_queries"], 2)
        self.assertEqual(dev_res["behavior_traps"]["hybrid_passed"], 2)

        test_res1 = score_benchmark_runs(
            self.labels,
            self.h_runs,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Test",
        )
        test_res2 = score_benchmark_runs(
            self.labels,
            self.h_runs,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Test",
        )
        self.assertEqual(serialize_adapter_report(test_res1), serialize_adapter_report(test_res2))
        self.assertEqual(test_res1["overall"]["hybrid"]["n_answerable"], 26)
        self.assertEqual(test_res1["behavior_traps"]["n_behavior_queries"], 6)
        self.assertEqual(test_res1["behavior_traps"]["hybrid_passed"], 6)
        self.assertIn("Colloquial Hinglish", test_res1["by_category"])
        self.assertIn("EQ-PUMP", test_res1["by_equipment_class"])
        # Hybrid ranked R1 at rank 1 (MRR=1.0), FTS ranked R1 at rank 2 (MRR=0.5) -> +100% lift
        self.assertAlmostEqual(test_res1["overall"]["hybrid"]["aggregates"]["mrr_at_10"], 1.0)
        self.assertAlmostEqual(test_res1["overall"]["fts"]["aggregates"]["mrr_at_10"], 0.5)
        self.assertAlmostEqual(test_res1["overall"]["relative_lift"]["mrr_at_10"]["relative_improvement_pct"], 100.0)

    def test_unreviewed_labels_and_ev03_candidate_mismatch_and_rls_leak_caught(self):
        # 1. Unreviewed provisional labels rejected
        unreviewed_labels = build_provisional_labeling_dataset(self.qbank, self.corpus)
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(
                unreviewed_labels,
                self.h_runs,
                self.f_runs,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter="Dev",
            )

        # 2. EV-03 mismatch between hybrid and fts eligible_candidate_ids rejected
        bad_f = copy.deepcopy(self.f_runs)
        bad_f[0]["eligible_candidate_ids"] = bad_f[0]["eligible_candidate_ids"][:-1]
        with self.assertRaises(ParityMismatchError):
            score_benchmark_runs(
                self.labels,
                self.h_runs,
                bad_f,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter="Test",
            )

        # 3. Behavior RLS leak detected cleanly without poisoning ranking metrics
        leaky_h = copy.deepcopy(self.h_runs)
        eq36 = next(r for r in leaky_h if r["query_id"] == "EQ-36")
        eq36["ranked_ids"] = ["CASE-COMP-022"]
        eq36["returned_rows_meta"] = [{
            "case_reference": "CASE-COMP-022",
            "organization_id": "c3b8edf8-c550-4492-cb4c-c631a3d99d3f",
            "equipment_class_id": "EQ-COMP",
            "case_status": "VERIFIED",
            "retrieval_eligibility": "eligible",
        }]
        res = score_benchmark_runs(
            self.labels,
            leaky_h,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Test",
        )
        eq36_out = next(b for b in res["behavior_traps"]["per_query"] if b["query_id"] == "EQ-36")
        self.assertFalse(eq36_out["hybrid"]["passed"])
        self.assertIn("Cross-tenant RLS leak", eq36_out["hybrid"]["reason"])

    def test_k3_vs_k10_config_respected(self):
        cfg_k3 = ScoringConfig(primary_mrr_k=3, od06_approved=False)
        res = score_benchmark_runs(
            self.labels,
            self.h_runs,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
            config=cfg_k3,
        )
        self.assertEqual(res["overall"]["hybrid"]["primary_mrr_k"], 3)

    def test_scored_results_tie_break_snapshot_hash_and_behavior_metadata_guards(self):
        # 1. Snapshot SHA-256 mismatch rejected
        bad_hash_labels = copy.deepcopy(self.labels)
        bad_hash_labels["corpus_snapshot_sha256"] = "0" * 64
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(
                bad_hash_labels,
                self.h_runs,
                self.f_runs,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter="Dev",
            )

        # 2. Missing query in labels_bundle raises ScoringValidationError (not KeyError)
        missing_q = copy.deepcopy(self.labels)
        missing_q["queries"] = [q for q in missing_q["queries"] if q["query_id"] != "EQ-02"]
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(
                missing_q,
                self.h_runs,
                self.f_runs,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter="Dev",
            )

        # 3. scored_results with equal similarity deterministically tie-breaks on case_reference ASC
        pump_pool = [c["case_reference"] for c in self.corpus["eligible_cases"] if c["equipment_class_id"] == "EQ-PUMP"]
        h_scored = copy.deepcopy(self.h_runs)
        eq02 = next(r for r in h_scored if r["query_id"] == "EQ-02")
        eq02.pop("ranked_ids")
        eq02["scored_results"] = [
            {"case_reference": pump_pool[1], "similarity": 0.88},
            {"case_reference": pump_pool[0], "similarity": 0.88},
        ]
        res_scored = score_benchmark_runs(
            self.labels,
            h_scored,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
        )
        eq02_row = next(r for r in res_scored["overall"]["hybrid"]["per_query"] if r["query_id"] == "EQ-02")
        self.assertEqual(eq02_row["ranked_top10"], [pump_pool[0], pump_pool[1]])

        # 3b. scored_results rank-4 hit must keep mrr_at_10=0.25 even when primary_mrr_k=3
        eq02["scored_results"] = [
            {"case_reference": pump_pool[i], "similarity": 0.90 - i * 0.05}
            for i in range(4, 0, -1)
        ]  # order: pool[4], pool[3], pool[2], pool[1] -> pool[0] at rank 5 if appended
        eq02["scored_results"].append({"case_reference": pump_pool[0], "similarity": 0.50})
        res_k3_rank5 = score_benchmark_runs(
            self.labels,
            h_scored,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
            config=ScoringConfig(primary_mrr_k=3, od06_approved=False),
        )
        row_k3 = next(r for r in res_k3_rank5["overall"]["hybrid"]["per_query"] if r["query_id"] == "EQ-02")
        self.assertEqual(row_k3["mrr_at_3"], 0.0)
        self.assertAlmostEqual(row_k3["mrr_at_10"], 0.20)

        # 4. NaN score in scored_results raises ScoringValidationError
        eq02["scored_results"][0]["similarity"] = float("nan")
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(
                self.labels,
                h_scored,
                self.f_runs,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter="Dev",
            )

        # 5. Behavior RLS / quarantine non-empty return with missing returned_rows_meta fails cleanly
        omitted_meta_h = copy.deepcopy(self.h_runs)
        eq40 = next(r for r in omitted_meta_h if r["query_id"] == "EQ-40")
        eq40["returned_rows_meta"] = []  # returned 1 ID but omitted meta -> cannot verify eligibility
        res_quar = score_benchmark_runs(
            self.labels,
            omitted_meta_h,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Test",
        )
        eq40_out = next(b for b in res_quar["behavior_traps"]["per_query"] if b["query_id"] == "EQ-40")
        self.assertFalse(eq40_out["hybrid"]["passed"])
        self.assertIn("Missing returned_rows_meta", eq40_out["hybrid"]["reason"])

    def test_require_adjudicated_and_no_match_reporting(self):
        # Adjudicated bundle accepted when require_adjudicated=True; empty R(q) reported separately
        adj_labels = copy.deepcopy(self.labels)
        adj_labels["queries"][0]["adjudication_status"] = "ADJUDICATED_BY_THIRD_REVIEWER"
        for q in adj_labels["queries"]:
            if q["track"] == "ranking":
                q.setdefault("adjudication_status", "AGREED")
                if q["query_id"] == "EQ-02":
                    q["relevant_case_references"] = []
        res = score_benchmark_runs(
            adj_labels,
            self.h_runs,
            self.f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
            require_adjudicated=True,
        )
        self.assertEqual(res["overall"]["hybrid"]["n_empty_relevance"], 1)
        self.assertEqual(res["no_match_ranking_queries"][0]["query_id"], "EQ-02")
        md_nm = render_sprint4_evaluation_report_markdown(res)
        self.assertIn("evaluated split `Dev` (`6` ranking queries: `5` answerable, `1` empty `R(q)`; `2` behavior queries)", md_nm)
        self.assertIn("No-Strict-Result Share (`[]` returned):", md_nm)
        self.assertIn(res["no_match_ranking_queries"][0]["hybrid_returned_ids"][0], md_nm)

    def test_cli_score_and_ev03_fallback_rejection(self):
        # Hybrid arm with fallback_used=True violates EV-03
        fb_h = copy.deepcopy(self.h_runs)
        eq02 = next(r for r in fb_h if r["query_id"] == "EQ-02")
        eq02["mode"] = "hybrid"
        eq02["fallback_used"] = True
        with self.assertRaises(ParityMismatchError):
            score_benchmark_runs(
                self.labels,
                fb_h,
                self.f_runs,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter="Dev",
            )

        # Include a 4-item ranking on EQ-02 to confirm Top-10 is preserved (not sliced to Top-3)
        pump_pool = [c["case_reference"] for c in self.corpus["eligible_cases"] if c["equipment_class_id"] == "EQ-PUMP"]
        wide_h = copy.deepcopy(self.h_runs)
        next(r for r in wide_h if r["query_id"] == "EQ-02")["ranked_ids"] = pump_pool[:4]

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            lp, hp, fp, outp, mdp = td / "labels.json", td / "h.json", td / "f.json", td / "report.json", td / "report.md"
            lp.write_text(json.dumps(self.labels), encoding="utf-8")
            hp.write_text(json.dumps(wide_h), encoding="utf-8")
            fp.write_text(json.dumps(self.f_runs), encoding="utf-8")
            rc = ws10_6_cli_main([
                "score",
                "--labels", str(lp),
                "--hybrid", str(hp),
                "--fts", str(fp),
                "--split", "Dev",
                "--out", str(outp),
                "--markdown-out", str(mdp),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(outp.is_file())
            self.assertTrue(mdp.is_file())
            md_txt = mdp.read_text(encoding="utf-8")
            self.assertIn("PROVISIONAL / NOT FROZEN", md_txt)
            self.assertIn("Primary MRR Window:** `MRR@3`", md_txt)
            self.assertIn("EV-04 Independent Recomputation Verified", md_txt)
            self.assertLess(md_txt.index("| `mrr_at_3` |"), md_txt.index("| `mrr_at_10` |"))
            self.assertEqual(json.loads(outp.read_text(encoding="utf-8"))["overall"]["hybrid"]["primary_mrr_k"], 3)
            self.assertIn("Per-Query Ranking Results", md_txt)
            self.assertIn("Hybrid Recall@3", md_txt)
            self.assertIn("Hybrid MRR@3", md_txt)
            self.assertIn("Hybrid Top-10", md_txt)
            self.assertIn("R(q) Relevant IDs", md_txt)
            self.assertIn(pump_pool[3], md_txt)
            self.assertNotIn("26 ranking queries", md_txt)
            self.assertIn("evaluated split `Dev` (`6` ranking queries: `6` answerable, `0` empty `R(q)`; `2` behavior queries)", md_txt)

            # Confirm ALL split renders individual EQ-33..EQ-40 behavior rows & dynamic sample count
            all_rep = score_benchmark_runs(
                self.labels,
                wide_h,
                self.f_runs,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter=None,
            )
            md_all = render_sprint4_evaluation_report_markdown(all_rep)
            for beh_id in ("EQ-33", "EQ-34", "EQ-35", "EQ-36", "EQ-37", "EQ-38", "EQ-39", "EQ-40"):
                self.assertIn(f"| `{beh_id}` |", md_all)
            self.assertIn("evaluated split `ALL` (`32` ranking queries:", md_all)

            # Confirm omitted metadata renders 'Unavailable' explicitly instead of guessing
            legacy_payload = json.loads(outp.read_text(encoding="utf-8"))
            legacy_payload.pop("per_query_metadata", None)
            md_legacy = render_sprint4_evaluation_report_markdown(legacy_payload)
            self.assertIn("Unavailable", md_legacy)
            self.assertIn("Subgroup Breakdowns", render_sprint4_evaluation_report_markdown(json.loads(outp.read_text(encoding="utf-8"))))

    def test_adapt_ws11_runner_payload_bridges_schema_and_fails_closed_without_ev03(self):
        org_id = self.corpus["eligible_cases"][0]["organization_id"]
        universes = {r["query_id"]: r["eligible_candidate_ids"] for r in self.h_runs}
        dev_qids = {q["query_id"] for q in self.qbank["queries"] if q["split"] == "Dev"}
        payload = {
            "organization_id": org_id,
            "ev03_parity_verified": False,
            "hybrid": [
                {
                    "query_id": r["query_id"],
                    "filters": r["filters"],
                    "mode": "hybrid",
                    "fallback_used": False,
                    "results": [
                        {
                            "case_reference": cid,
                            "case_id": cid,
                            "score": 0.9 - idx * 0.05,
                            "score_type": "vector_similarity",
                        }
                        for idx, cid in enumerate(r["ranked_ids"][:3])
                    ],
                }
                for r in self.h_runs
                if r["query_id"] in dev_qids
            ],
            "fts": [
                {
                    "query_id": r["query_id"],
                    "filters": r["filters"],
                    "mode": "fts",
                    "fallback_used": False,
                    "results": [
                        {
                            "case_reference": cid,
                            "case_id": cid,
                            "score": 12.0 - idx,
                            "score_type": "fts_rank",
                        }
                        for idx, cid in enumerate(r["ranked_ids"][:3])
                    ],
                }
                for r in self.f_runs
                if r["query_id"] in dev_qids
            ],
        }

        # Missing EV-03 eligible_candidate_ids must fail closed by default
        with self.assertRaises(ParityMismatchError):
            adapt_ws11_runner_payload(payload, corpus_snapshot=self.corpus)

        h_conv, f_conv = adapt_ws11_runner_payload(
            payload,
            corpus_snapshot=self.corpus,
            eligible_universes_by_query=universes,
        )
        self.assertEqual(h_conv[0]["scored_results"][0]["score_type"], "vector_similarity")
        self.assertEqual(f_conv[0]["scored_results"][0]["score_type"], "fts_rank")
        rep = score_benchmark_runs(
            self.labels,
            h_conv,
            f_conv,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
        )
        self.assertEqual(rep["overall"]["hybrid"]["primary_mrr_k"], 3)
        self.assertTrue(rep["ev04_recomputation_verified"])

    def test_committed_32_of_32_provisional_labels_rehearsal_latency_and_error_analysis(self):
        # Exercises real committed ws10_4a_ujjwal_labels.json (multi-label EQ-19, 32 ranking, 8 behavior)
        # paired with synthetic fixture candidate runs and optional latency_ms tracking.
        org_id = self.corpus["evaluation_tenant_id"]
        by_cls = {}
        for c in self.corpus["eligible_cases"]:
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])
        lbl_by_id = {q["query_id"]: q for q in self.base_labels["queries"]}

        h_runs, f_runs = [], []
        for idx, q in enumerate(self.qbank["queries"]):
            qid = q["query_id"]
            cls = q["equipment_class_id"]
            pool = by_cls[cls]
            filters = {"equipment_class_id": cls}
            if q["subsystem_name"] is not None:
                filters["subsystem_id"] = q["subsystem_name"]
            if q["track"] == "ranking":
                rq = list(lbl_by_id[qid]["relevant_case_references"])
                non_rel = [c for c in pool if c not in rq]
                # Make EQ-19 retrieve 1 of 2 relevant cases in top-3 (Recall@3 = 0.5) and induce an FTS miss on idx%4==0
                h_ranked = ([rq[0], non_rel[0], non_rel[1], rq[1]] if qid == "EQ-19" else (rq + non_rel)[:4])
                f_ranked = ((non_rel[:3] + rq)[:4] if idx % 4 == 0 else ([non_rel[0]] + rq)[:4])
                h_meta, f_meta = [], []
            else:
                h_ranked, f_ranked, h_meta, f_meta = [], [], [], []
            h_runs.append({
                "query_id": qid, "organization_id": org_id, "filters": filters,
                "eligible_candidate_ids": pool, "ranked_ids": h_ranked,
                "returned_rows_meta": h_meta, "mode": "hybrid", "fallback_used": False,
                "latency_ms": 20.0 + idx,
            })
            f_runs.append({
                "query_id": qid, "organization_id": org_id, "filters": filters,
                "eligible_candidate_ids": pool, "ranked_ids": f_ranked,
                "returned_rows_meta": f_meta, "mode": "fts", "fallback_used": False,
                "latency_ms": 10.0 + idx,
            })

        test_rep = score_benchmark_runs(
            self.base_labels,
            h_runs,
            f_runs,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Test",
            require_adjudicated=False,
        )
        self.assertTrue(test_rep["ev04_recomputation_verified"])
        self.assertTrue(test_rep["latency_metrics"]["available"])
        self.assertIsNotNone(test_rep["latency_metrics"]["hybrid"]["p50_ms"])
        self.assertIsNotNone(test_rep["latency_metrics"]["hybrid"]["p95_ms"])
        eq19 = next(r for r in test_rep["overall"]["hybrid"]["per_query"] if r["query_id"] == "EQ-19")
        self.assertAlmostEqual(eq19["recall_at_3"], 0.5)
        md = render_sprint4_evaluation_report_markdown(test_rep)
        self.assertIn("4b. Error Analysis", md)
        self.assertIn("p50=", md)
        self.assertIn("p95=", md)

        # Negative, non-finite, boolean, and non-numeric latency_ms must all fail closed
        for bad_val in (-1.0, float("nan"), float("inf"), float("-inf"), True, "fast"):
            bad_h = copy.deepcopy(h_runs)
            bad_h[0]["latency_ms"] = bad_val
            with self.assertRaises(ScoringValidationError):
                score_benchmark_runs(self.base_labels, bad_h, f_runs, query_bank=self.qbank, corpus_snapshot=self.corpus, split_filter="Test")

        # Missing/None latency_ms cleanly degrades latency_metrics.available=False without crashing Markdown
        no_lat_h = [{k: v for k, v in r.items() if k != "latency_ms"} for r in h_runs]
        no_lat_f = [{k: v for k, v in r.items() if k != "latency_ms"} for r in f_runs]
        no_lat_rep = score_benchmark_runs(self.base_labels, no_lat_h, no_lat_f, query_bank=self.qbank, corpus_snapshot=self.corpus, split_filter="Test")
        self.assertFalse(no_lat_rep["latency_metrics"]["available"])
        no_lat_md = render_sprint4_evaluation_report_markdown(no_lat_rep)
        self.assertIn("Pending live PostgreSQL + E5 timing from WS-11", no_lat_md)
        self.assertIn("Execution Hardware (`EV-06`):** `Not recorded`", no_lat_md)
        self.assertIn("Query Embedding Time Included (`EV-06`):** `Not recorded`", no_lat_md)

    def test_ev06_warm_cold_latency_and_hardware_metadata(self):
        wc_h = copy.deepcopy(self.h_runs)
        wc_f = copy.deepcopy(self.f_runs)
        dev_rows_h = [r for r in wc_h if r["query_id"] in {"EQ-02", "EQ-06", "EQ-13", "EQ-22", "EQ-24", "EQ-30", "EQ-34", "EQ-37"}]
        dev_rows_f = [r for r in wc_f if r["query_id"] in {"EQ-02", "EQ-06", "EQ-13", "EQ-22", "EQ-24", "EQ-30", "EQ-34", "EQ-37"}]
        for idx, (hr, fr) in enumerate(zip(dev_rows_h, dev_rows_f)):
            hr["warm_latency_ms"] = 30.0 + idx
            hr["cold_latency_ms"] = 120.0 + idx * 2
            fr["warm_latency_ms"] = 8.0 + idx
            fr["cold_latency_ms"] = 20.0 + idx

        rep = score_benchmark_runs(
            self.labels,
            wc_h,
            wc_f,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
            execution_metadata={
                "hardware_spec": "CPU x86_64 Docker 4-vCPU / 8GB RAM",
                "includes_query_embedding_time": True,
            },
        )
        self.assertEqual(rep["provenance_hashes"]["query_bank_sha256"], self.qbank["query_bank_sha256"])
        self.assertEqual(rep["provenance_hashes"]["corpus_snapshot_sha256"], self.corpus["corpus_snapshot_sha256"])
        self.assertTrue(rep["latency_metrics"]["warm_available"])
        self.assertTrue(rep["latency_metrics"]["cold_available"])
        self.assertEqual(rep["latency_metrics"]["hybrid"]["warm"]["n"], 8)
        self.assertEqual(rep["latency_metrics"]["hybrid"]["cold"]["n"], 8)
        self.assertGreater(rep["latency_metrics"]["hybrid"]["cold"]["p50_ms"], rep["latency_metrics"]["hybrid"]["warm"]["p50_ms"])
        md = render_sprint4_evaluation_report_markdown(rep, baseline_label="Sensitivity AND plainto_tsquery")
        self.assertIn("warm(p50=", md)
        self.assertIn("cold(p50=", md)
        self.assertIn("CPU x86_64 Docker 4-vCPU / 8GB RAM", md)
        self.assertIn("Query Embedding Time Included (`EV-06`):** `True`", md)
        self.assertIn("indicate direction only, not precise effect size", md)
        self.assertIn("Sensitivity AND plainto_tsquery", md)
        self.assertIn("Provenance Digests (`EV-05`)", md)

        # Bad latency_phase, bad warm_latency_ms, and non-bool includes_query_embedding_time fail closed
        bad_phase = copy.deepcopy(wc_h)
        bad_phase[1]["latency_phase"] = "lukewarm"
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(self.labels, bad_phase, wc_f, query_bank=self.qbank, corpus_snapshot=self.corpus, split_filter="Dev")

        bad_meta_h = copy.deepcopy(wc_h)
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(
                self.labels,
                bad_meta_h,
                wc_f,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                split_filter="Dev",
                execution_metadata={"includes_query_embedding_time": "yes"},
            )

    def test_pr105_uuid_runner_payload_conversion_top10_and_fail_closed_guards(self):
        org_id = self.corpus["evaluation_tenant_id"]
        by_cls = {}
        uuid_by_ref = {}
        for idx, c in enumerate(self.corpus["eligible_cases"], start=1):
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])
            uuid_by_ref[c["case_reference"]] = f"00000000-0000-4000-8000-{idx:012d}"

        dev_qs = [q for q in self.qbank["queries"] if q["split"] == "Dev"]

        def _make_arm_rows(arm_name: str):
            rows = []
            for q in dev_qs:
                qid = q["query_id"]
                cls = q["equipment_class_id"]
                pool_refs = by_cls[cls]
                pool_uuids = [uuid_by_ref[r] for r in pool_refs]
                cand_meta = [
                    {
                        "case_id": uuid_by_ref[r],
                        "case_reference": r,
                        "organization_id": org_id,
                        "case_status": "VERIFIED",
                        "retrieval_eligibility": "eligible",
                        "equipment_class_id": cls,
                    }
                    for r in pool_refs
                ]
                if q["track"] == "ranking":
                    # Put target pool_refs[0] at rank 4 (index 3) on Hybrid for EQ-02 to verify Top-10 vs Top-3 separation
                    if arm_name == "hybrid" and qid == "EQ-02":
                        ordered_refs = [pool_refs[1], pool_refs[2], pool_refs[3], pool_refs[0]] + pool_refs[4:10]
                    else:
                        ordered_refs = pool_refs[:10]
                    results = [
                        {
                            "case_id": uuid_by_ref[r],
                            "case_reference": r,
                            "score": 0.95 - r_i * 0.05,
                            "score_type": "vector_similarity" if arm_name == "hybrid" else "fts_rank",
                        }
                        for r_i, r in enumerate(ordered_refs)
                    ]
                    ret_meta = [
                        {
                            "case_id": uuid_by_ref[r],
                            "organization_id": org_id,
                            "case_status": "VERIFIED",
                            "retrieval_eligibility": "eligible",
                            "equipment_class_id": cls,
                        }
                        for r in ordered_refs
                    ]
                else:
                    results, ret_meta = [], []

                rows.append({
                    "query_id": qid,
                    "organization_id": org_id,
                    "filters": {"equipment_class_id": cls, "subsystem_name": q["subsystem_name"]},
                    "mode": arm_name,
                    "fallback_used": False,
                    "latency_phase": "warm",
                    "warm_latency_ms": 14.5 if arm_name == "hybrid" else 4.2,
                    "eligible_candidate_ids": pool_uuids,
                    "candidate_metadata": cand_meta,
                    "returned_rows_meta": ret_meta,
                    "results": results,
                })
            return rows

        payload = {
            "organization_id": org_id,
            "unresolved_queries": [],
            "execution_errors": [],
            "hybrid": _make_arm_rows("hybrid"),
            "fts": _make_arm_rows("fts"),
        }

        h_conv, f_conv = adapt_ws11_runner_payload(payload, corpus_snapshot=self.corpus)
        # UUIDs in eligible_candidate_ids and omitted case_reference in returned_rows_meta resolved via candidate_metadata
        self.assertEqual(h_conv[0]["eligible_candidate_ids"], by_cls[dev_qs[0]["equipment_class_id"]])
        self.assertEqual(h_conv[0]["returned_rows_meta"][0]["case_reference"], h_conv[0]["scored_results"][0]["case_reference"])
        self.assertEqual(h_conv[0]["mode"], "hybrid")
        self.assertFalse(h_conv[0]["fallback_used"])

        rep = score_benchmark_runs(
            self.labels,
            h_conv,
            f_conv,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
            config=ScoringConfig(primary_mrr_k=3),
        )
        self.assertTrue(rep["ev04_recomputation_verified"])
        self.assertTrue(rep["latency_metrics"]["warm_available"])
        eq02_h = next(r for r in rep["overall"]["hybrid"]["per_query"] if r["query_id"] == "EQ-02")
        self.assertEqual(eq02_h["hit_at_3"], 0.0)
        self.assertEqual(eq02_h["recall_at_3"], 0.0)
        self.assertEqual(eq02_h["mrr_at_3"], 0.0)
        self.assertAlmostEqual(eq02_h["mrr_at_10"], 0.25)

        # 1. Missing candidate_metadata with UUID pool fails closed
        no_meta = copy.deepcopy(payload)
        no_meta["hybrid"][0].pop("candidate_metadata")
        with self.assertRaises(ScoringValidationError):
            adapt_ws11_runner_payload(no_meta, corpus_snapshot=self.corpus)

        # 2. Unknown UUID in eligible_candidate_ids fails closed
        bad_uuid = copy.deepcopy(payload)
        bad_uuid["hybrid"][0]["eligible_candidate_ids"][0] = "99999999-9999-4999-8999-999999999999"
        with self.assertRaises(ScoringValidationError):
            adapt_ws11_runner_payload(bad_uuid, corpus_snapshot=self.corpus)

        # 3. Conflicting case_reference vs candidate_metadata fails closed
        conflict_ref = copy.deepcopy(payload)
        conflict_ref["hybrid"][0]["results"][0]["case_reference"] = "CASE-WRONG-999"
        with self.assertRaises(ScoringValidationError):
            adapt_ws11_runner_payload(conflict_ref, corpus_snapshot=self.corpus)

        # 4. Duplicate eligible_candidate_ids rejected downstream by parity validator
        dup_pool = copy.deepcopy(payload)
        dup_pool["hybrid"][0]["eligible_candidate_ids"].append(dup_pool["hybrid"][0]["eligible_candidate_ids"][0])
        dup_pool["fts"][0]["eligible_candidate_ids"].append(dup_pool["fts"][0]["eligible_candidate_ids"][0])
        h_dup, f_dup = adapt_ws11_runner_payload(dup_pool, corpus_snapshot=self.corpus)
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(self.labels, h_dup, f_dup, query_bank=self.qbank, corpus_snapshot=self.corpus, split_filter="Dev")

    def _make_dev_runner_payload(self, *, override_hybrid_order=None):
        org_id = self.corpus["evaluation_tenant_id"]
        by_cls = {}
        uuid_by_ref = {}
        for idx, c in enumerate(self.corpus["eligible_cases"], start=1):
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])
            uuid_by_ref[c["case_reference"]] = f"00000000-0000-4000-8000-{idx:012d}"

        dev_qs = [q for q in self.qbank["queries"] if q["split"] == "Dev"]

        def _arm_rows(arm_name: str):
            rows = []
            for q in dev_qs:
                qid = q["query_id"]
                cls = q["equipment_class_id"]
                pool_refs = by_cls[cls]
                cand_meta = [
                    {
                        "case_id": uuid_by_ref[r],
                        "case_reference": r,
                        "organization_id": org_id,
                        "case_status": "VERIFIED",
                        "retrieval_eligibility": "eligible",
                        "equipment_class_id": cls,
                    }
                    for r in pool_refs
                ]
                if q["track"] == "ranking":
                    if arm_name == "hybrid" and override_hybrid_order and qid in override_hybrid_order:
                        ordered_refs = override_hybrid_order[qid](pool_refs)
                    else:
                        ordered_refs = pool_refs[:10]
                    results = [
                        {
                            "case_id": uuid_by_ref[r],
                            "case_reference": r,
                            "score": 0.90 - idx * 0.05,
                            "score_type": "vector_similarity" if arm_name == "hybrid" else "fts_rank",
                        }
                        for idx, r in enumerate(ordered_refs)
                    ]
                    ret_meta = [
                        {
                            "case_id": uuid_by_ref[r],
                            "organization_id": org_id,
                            "case_status": "VERIFIED",
                            "retrieval_eligibility": "eligible",
                            "equipment_class_id": cls,
                        }
                        for r in ordered_refs
                    ]
                else:
                    results, ret_meta = [], []
                rows.append({
                    "query_id": qid,
                    "organization_id": org_id,
                    "filters": {"equipment_class_id": cls, "subsystem_name": q["subsystem_name"]},
                    "mode": arm_name,
                    "fallback_used": False,
                    "latency_phase": "warm",
                    "warm_latency_ms": 12.0 if arm_name == "hybrid" else 4.0,
                    "eligible_candidate_ids": [uuid_by_ref[r] for r in pool_refs],
                    "candidate_metadata": cand_meta,
                    "returned_rows_meta": ret_meta,
                    "results": results,
                })
            return rows

        return {
            "organization_id": org_id,
            "unresolved_queries": [],
            "execution_errors": [],
            "execution_metadata": {
                "hardware_spec": "SYNTHETIC_CPU_LOCAL",
                "includes_query_embedding_time": True,
            },
            "hybrid": _arm_rows("hybrid"),
            "fts": _arm_rows("fts"),
        }

    def test_cli_score_runner_json_end_to_end_determinism_and_fail_closed(self):
        payload = self._make_dev_runner_payload()
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            labels_p = td / "labels.json"
            qbank_p = td / "qbank.json"
            corpus_p = td / "corpus.json"
            runner_p = td / "sprint4_retrieval_results.json"
            out1_p = td / "scored1.json"
            out2_p = td / "scored2.json"
            md_p = td / "scored.md"

            labels_p.write_text(json.dumps(self.labels), encoding="utf-8")
            qbank_p.write_text(json.dumps(self.qbank), encoding="utf-8")
            corpus_p.write_text(json.dumps(self.corpus), encoding="utf-8")
            runner_p.write_text(json.dumps(payload), encoding="utf-8")

            # 1. Valid CLI invocation using --runner-json directly (inherits execution_metadata)
            buf1 = io.StringIO()
            with redirect_stdout(buf1):
                rc1 = ws10_6_cli_main([
                    "score",
                    "--labels", str(labels_p),
                    "--runner-json", str(runner_p),
                    "--query-bank", str(qbank_p),
                    "--corpus", str(corpus_p),
                    "--split", "Dev",
                    "--out", str(out1_p),
                    "--markdown-out", str(md_p),
                ])
            self.assertEqual(rc1, 0)
            parsed = json.loads(out1_p.read_text(encoding="utf-8"))
            self.assertTrue(parsed["ev04_recomputation_verified"])
            self.assertEqual(parsed["execution_metadata"]["hardware_spec"], "SYNTHETIC_CPU_LOCAL")
            self.assertTrue(parsed["execution_metadata"]["includes_query_embedding_time"])
            self.assertIn("SYNTHETIC_CPU_LOCAL", md_p.read_text(encoding="utf-8"))

            # 2. Deterministic identical re-run
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = ws10_6_cli_main([
                    "score",
                    "--labels", str(labels_p),
                    "--runner-json", str(runner_p),
                    "--query-bank", str(qbank_p),
                    "--corpus", str(corpus_p),
                    "--split", "Dev",
                    "--out", str(out2_p),
                ])
            self.assertEqual(rc2, 0)
            self.assertEqual(out1_p.read_text(encoding="utf-8"), out2_p.read_text(encoding="utf-8"))

            # 3. --require-adjudicated rejects un-adjudicated/provisional labels
            buf_adj = io.StringIO()
            with redirect_stdout(buf_adj):
                rc_adj = ws10_6_cli_main([
                    "score",
                    "--labels", str(labels_p),
                    "--runner-json", str(runner_p),
                    "--query-bank", str(qbank_p),
                    "--corpus", str(corpus_p),
                    "--split", "Dev",
                    "--require-adjudicated",
                ])
            self.assertEqual(rc_adj, 1)
            self.assertFalse(json.loads(buf_adj.getvalue())["scored"])

            # 4. Unresolved label status and incomplete adjudication fail closed cleanly
            unresolved_labels = copy.deepcopy(self.labels)
            for q in unresolved_labels["queries"]:
                if q["query_id"] == "EQ-02":
                    q["labeling_status"] = "UNRESOLVED"
            unres_p = td / "unres_labels.json"
            unres_p.write_text(json.dumps(unresolved_labels), encoding="utf-8")
            buf_unres = io.StringIO()
            with redirect_stdout(buf_unres):
                rc_unres = ws10_6_cli_main([
                    "score",
                    "--labels", str(unres_p),
                    "--runner-json", str(runner_p),
                    "--query-bank", str(qbank_p),
                    "--corpus", str(corpus_p),
                    "--split", "Dev",
                ])
            self.assertEqual(rc_unres, 1)
            self.assertFalse(json.loads(buf_unres.getvalue())["scored"])

            inc_adj_labels = copy.deepcopy(self.labels)
            for q in inc_adj_labels["queries"]:
                if q["query_id"] == "EQ-02":
                    q["adjudication_status"] = "PENDING_THIRD_REVIEWER"
            inc_adj_p = td / "inc_adj_labels.json"
            inc_adj_p.write_text(json.dumps(inc_adj_labels), encoding="utf-8")
            buf_inc = io.StringIO()
            with redirect_stdout(buf_inc):
                rc_inc = ws10_6_cli_main([
                    "score",
                    "--labels", str(inc_adj_p),
                    "--runner-json", str(runner_p),
                    "--query-bank", str(qbank_p),
                    "--corpus", str(corpus_p),
                    "--split", "Dev",
                ])
            self.assertEqual(rc_inc, 1)
            self.assertFalse(json.loads(buf_inc.getvalue())["scored"])

            # 5. Flag conflicts, malformed JSON, and invalid UTF-8 fail cleanly with JSON exit 1
            bad_json_p = td / "bad.json"
            bad_json_p.write_text("{not valid json", encoding="utf-8")
            bad_utf8_p = td / "bad_utf8.json"
            bad_utf8_p.write_bytes(b"\xff\xfe\x00invalid")

            for bad_args in (
                ["score", "--labels", str(labels_p), "--runner-json", str(runner_p), "--hybrid", str(runner_p)],
                ["score", "--labels", str(labels_p), "--hybrid", str(runner_p)],
                ["score", "--labels", str(labels_p), "--runner-json", str(bad_json_p), "--query-bank", str(qbank_p), "--corpus", str(corpus_p)],
                ["score", "--labels", str(labels_p), "--runner-json", str(bad_utf8_p), "--query-bank", str(qbank_p), "--corpus", str(corpus_p)],
            ):
                err_buf = io.StringIO()
                with redirect_stdout(err_buf):
                    rc_err = ws10_6_cli_main(bad_args)
                self.assertEqual(rc_err, 1)
                self.assertFalse(json.loads(err_buf.getvalue())["scored"])

    def test_adapter_and_sprint4_report_round_trip_failure_analysis_and_missing_labels(self):
        # Construct labels where EQ-02 has rank-4 relevant case (ranks 4-10),
        # EQ-06 has missed-top10 relevant case (pool[-1]), and one Dev query has empty R(q).
        labels = copy.deepcopy(self.labels)
        by_cls = {}
        for c in self.corpus["eligible_cases"]:
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])

        dev_ranking_ids = [q["query_id"] for q in self.qbank["queries"] if q["split"] == "Dev" and q["track"] == "ranking"]
        empty_qid = dev_ranking_ids[-1]
        missed_ref = by_cls["EQ-PUMP"][-1]
        for q in labels["queries"]:
            qid = q["query_id"]
            if qid == "EQ-06":
                q["relevant_case_references"] = [missed_ref]
            elif qid == empty_qid:
                q["relevant_case_references"] = []
                q["empty_relevance_confirmed"] = True

        # Put EQ-02 pool[0] at rank 4 on Hybrid and rank 1 on FTS
        payload = self._make_dev_runner_payload(
            override_hybrid_order={
                "EQ-02": lambda pool: [pool[1], pool[2], pool[3], pool[0]] + pool[4:10],
            }
        )
        h_conv, f_conv = adapt_ws11_runner_payload(payload, corpus_snapshot=self.corpus)
        report = score_benchmark_runs(
            labels,
            h_conv,
            f_conv,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            split_filter="Dev",
        )

        with tempfile.TemporaryDirectory() as tmp:
            rep_p = Path(tmp) / "scored_adapter.json"
            rep_p.write_text(serialize_adapter_report(report), encoding="utf-8")
            loaded = sprint4_report.load_results(rep_p)
            md = sprint4_report.build_scored_report(loaded)

        self.assertEqual(loaded["source_format"], "ws10_6_adapter")
        self.assertIn(f"| {empty_qid} | HYBRID | N/A | N/A | N/A | INSUFFICIENT EVIDENCE |", md)
        self.assertIn(f"| EQ-02 | HYBRID | None | {by_cls['EQ-PUMP'][0]} |", md)
        self.assertIn(f"| EQ-06 | HYBRID | {missed_ref} | None |", md)

        # Missing per_query_metadata entry must NEVER be fabricated or labeled as a retrieval miss
        stripped = copy.deepcopy(report)
        stripped["per_query_metadata"].pop("EQ-02", None)
        norm_stripped = sprint4_report.normalize_adapter_scored_data(stripped)
        eq02_norm = next(r for r in norm_stripped["per_query"] if r["query_id"] == "EQ-02")
        self.assertIsNone(eq02_norm["hybrid"]["relevant_case_ids"])
        stripped_md = "\n".join(sprint4_report.build_failure_analysis(norm_stripped["per_query"]))
        self.assertIn("| EQ-02 | HYBRID | N/A | N/A | N/A | INSUFFICIENT EVIDENCE |", stripped_md)

    def test_adapt_ws11_validates_explicit_rank_and_rejects_missing_or_duplicate_queries(self):
        base = self._make_dev_runner_payload()
        # Explicit sequential rank 1..10 passes cleanly
        seq = copy.deepcopy(base)
        for arm in ("hybrid", "fts"):
            for r_row in seq[arm]:
                for idx, item in enumerate(r_row["results"], start=1):
                    item["rank"] = idx
        h_ok, f_ok = adapt_ws11_runner_payload(seq, corpus_snapshot=self.corpus)
        self.assertEqual(len(h_ok), len(base["hybrid"]))
        self.assertEqual(len(f_ok), len(base["fts"]))

        # Out-of-order / zero / negative / boolean ranks fail closed
        for bad_rank in (0, -1, True, 2, "1"):
            bad = copy.deepcopy(seq)
            bad["hybrid"][0]["results"][0]["rank"] = bad_rank
            with self.assertRaises(ScoringValidationError):
                adapt_ws11_runner_payload(bad, corpus_snapshot=self.corpus)

        # Missing query_id from one arm fails closed during scoring
        miss = copy.deepcopy(base)
        miss["fts"] = miss["fts"][:-1]
        h_m, f_m = adapt_ws11_runner_payload(miss, corpus_snapshot=self.corpus)
        with self.assertRaises(ScoringValidationError):
            score_benchmark_runs(
                self.labels, h_m, f_m,
                query_bank=self.qbank, corpus_snapshot=self.corpus, split_filter="Dev",
            )


if __name__ == "__main__":
    unittest.main()
