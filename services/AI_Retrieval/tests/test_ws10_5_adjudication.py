"""Tests for WS-10.5 label merge, Cohen's kappa, disagreement detection, and third-reviewer guards."""
from __future__ import annotations

import copy
import csv
import json
import tempfile
import unittest
from pathlib import Path

from retrieval.ws10_4a_labeling import (
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
    build_provisional_labeling_dataset,
)
from retrieval.ws10_5_adjudication import (
    AdjudicationError,
    apply_third_reviewer_adjudications,
    check_ws10_5_readiness,
    compute_cohens_kappa,
    load_second_labeler_csv,
    main as ws10_5_cli_main,
    merge_independent_label_sets,
    render_adjudication_report_markdown,
    validate_adjudicated_bundle,
)


def _make_reviewed_set(base_labels, corpus, *, labeler: str, override_eq01=None, override_eq02_status=None):
    ds = copy.deepcopy(base_labels)
    ds["labeler_id"] = labeler
    by_cls = {}
    for c in corpus["eligible_cases"]:
        by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])

    for q in ds["queries"]:
        q["labeler_id"] = labeler
        if q["track"] == "ranking":
            q["labeling_status"] = "LABELED"
            q["human_reviewed"] = True
            q["label_source"] = f"test_human_{labeler.lower().replace(' ', '_')}"
            q["ambiguity_or_unresolved"] = False
            q["unresolved_reason"] = None
            q["partially_relevant_case_references"] = []
            q["empty_relevance_confirmed"] = False
            q["relevant_case_references"] = [by_cls[q["equipment_class_id"]][0]]
            if q["query_id"] == "EQ-01" and override_eq01 is not None:
                q["relevant_case_references"] = list(override_eq01)
                q["empty_relevance_confirmed"] = not bool(override_eq01)
            if q["query_id"] == "EQ-02" and override_eq02_status is not None:
                q["labeling_status"] = override_eq02_status
                q["relevant_case_references"] = []
                q["empty_relevance_confirmed"] = False
                q["ambiguity_or_unresolved"] = True
                q["unresolved_reason"] = "Ambiguous in test fixture."
    return ds


class WS105AdjudicationTests(unittest.TestCase):
    def setUp(self):
        self.corpus = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        self.qbank = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
        self.base_labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))
        self.unreviewed_labels = build_provisional_labeling_dataset(self.qbank, self.corpus)

    def test_cohens_kappa_exact_and_degenerate_cases(self):
        # 20 both_pos, 10 first_only, 10 second_only, 60 both_neg -> N=100
        # p_o = 80/100 = 0.80; p1=0.30, p2=0.30 -> p_e = 0.09 + 0.49 = 0.58; kappa = 0.22 / 0.42
        k = compute_cohens_kappa(20, 10, 10, 60)
        self.assertTrue(k["computable"])
        self.assertAlmostEqual(k["percent_agreement"], 0.80)
        self.assertAlmostEqual(k["kappa"], (0.80 - 0.58) / (1.0 - 0.58))

        deg = compute_cohens_kappa(0, 0, 0, 50)
        self.assertFalse(deg["computable"])
        self.assertIsNone(deg["kappa"])

    def test_incomplete_primary_labels_blocked_unless_preview(self):
        ashi = _make_reviewed_set(self.unreviewed_labels, self.corpus, labeler="Ashi Jain")
        with self.assertRaises(AdjudicationError) as ctx:
            merge_independent_label_sets(
                self.unreviewed_labels,
                ashi,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
            )
        self.assertIn("PENDING_HUMAN_REVIEW", str(ctx.exception))

    def test_disagreement_detection_requires_distinct_third_reviewer(self):
        ujjwal = _make_reviewed_set(self.base_labels, self.corpus, labeler="Ujjwal Pandey")
        ashi = _make_reviewed_set(
            self.base_labels,
            self.corpus,
            labeler="Ashi Jain",
            override_eq01=["CASE-PUMP-009"],
            override_eq02_status="UNRESOLVED_AMBIGUOUS",
        )
        merged = merge_independent_label_sets(
            ujjwal,
            ashi,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
        )
        self.assertFalse(merged["ready_for_g3_freeze"])
        self.assertEqual(merged["agreement"]["exact_set_agreements"], 30)
        self.assertEqual(merged["agreement"]["disagreements_or_unresolved"], 2)
        self.assertEqual([x["query_id"] for x in merged["adjudication_log"]], ["EQ-01", "EQ-02"])

        # Ujjwal alone (or Ashi alone) cannot act as third reviewer on disputed queries
        with self.assertRaises(AdjudicationError) as ctx_self:
            apply_third_reviewer_adjudications(
                merged,
                [
                    {
                        "query_id": "EQ-01",
                        "third_reviewer_id": "Ujjwal Pandey",
                        "resolved_relevant_case_references": ["CASE-PUMP-001"],
                        "resolution_reason": "Self-approved",
                    },
                    {
                        "query_id": "EQ-02",
                        "third_reviewer_id": "Udit Raghuwanshi",
                        "resolved_relevant_case_references": [],
                        "empty_relevance_confirmed": True,
                        "resolution_reason": "No match",
                    },
                ],
                corpus_snapshot=self.corpus,
                query_bank=self.qbank,
            )
        self.assertIn("must be distinct from primary labellers", str(ctx_self.exception))

        # Distinct third reviewer succeeds
        final = apply_third_reviewer_adjudications(
            merged,
            [
                {
                    "query_id": "EQ-01",
                    "third_reviewer_id": "Udit Raghuwanshi",
                    "resolved_relevant_case_references": ["CASE-PUMP-001"],
                    "resolution_reason": "Cause matches DE bearing wear.",
                },
                {
                    "query_id": "EQ-02",
                    "third_reviewer_id": "Udit Raghuwanshi",
                    "resolved_relevant_case_references": ["CASE-PUMP-018"],
                    "resolution_reason": "Matches post-greasing churning.",
                },
            ],
            corpus_snapshot=self.corpus,
            query_bank=self.qbank,
        )
        self.assertTrue(final["ready_for_g3_freeze"])
        md = render_adjudication_report_markdown(final)
        self.assertIn("Udit Raghuwanshi", md)
        self.assertIn("ADJUDICATED_BY_THIRD_REVIEWER", md)

    def test_seeded_change_count_snapshot_mismatch_preview_and_cli_roundtrip(self):
        ujjwal = _make_reviewed_set(self.base_labels, self.corpus, labeler="Ujjwal Pandey")
        ashi = _make_reviewed_set(
            self.base_labels,
            self.corpus,
            labeler="Ashi Jain",
            override_eq01=["CASE-PUMP-009"],
        )

        # Incomplete preview allowed cleanly, while adjudication stays blocked
        preview = merge_independent_label_sets(
            self.unreviewed_labels,
            ashi,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            allow_incomplete_preview=True,
        )
        self.assertFalse(preview["ready_for_g3_freeze"])
        self.assertEqual(preview["agreement"]["incomplete_primary_reviews"], 32)
        with self.assertRaises(AdjudicationError):
            validate_adjudicated_bundle(preview, query_bank=self.qbank, corpus_snapshot=self.corpus, require_ready_for_g3=True)

        # Snapshot hash mismatch rejected
        bad_ashi = copy.deepcopy(ashi)
        bad_ashi["corpus_snapshot_sha256"] = "0" * 64
        with self.assertRaises(Exception):
            merge_independent_label_sets(ujjwal, bad_ashi, query_bank=self.qbank, corpus_snapshot=self.corpus)

        # CLI merge + adjudicate + validate + seeded_labels_changed_count check
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            p1, p2 = td / "u.json", td / "a.json"
            merged_p, adj_p, dec_p, rep_p, tmpl_p = td / "merged.json", td / "adj.json", td / "decisions.json", td / "report.md", td / "decisions_template.json"
            p1.write_text(json.dumps(ujjwal), encoding="utf-8")
            p2.write_text(json.dumps(ashi), encoding="utf-8")
            self.assertEqual(
                ws10_5_cli_main(["merge", "--first", str(p1), "--second", str(p2), "--out", str(merged_p), "--report-out", str(rep_p), "--decisions-template-out", str(tmpl_p)]),
                0,
            )
            tmpl_data = json.loads(tmpl_p.read_text(encoding="utf-8"))
            self.assertEqual([x["query_id"] for x in tmpl_data], ["EQ-01"])
            self.assertEqual(tmpl_data[0]["third_reviewer_id"], "")
            self.assertEqual(
                ws10_5_cli_main(["validate", "--bundle", str(merged_p), "--require-complete"]),
                1,
            )

            # Synthetic/bot reviewer and extra decision must fail
            merged_data = json.loads(merged_p.read_text(encoding="utf-8"))
            with self.assertRaises(AdjudicationError):
                apply_third_reviewer_adjudications(
                    merged_data,
                    [{"query_id": "EQ-01", "third_reviewer_id": "AI reviewer", "resolved_relevant_case_references": ["CASE-PUMP-001"], "resolution_reason": "auto"}],
                    corpus_snapshot=self.corpus,
                    query_bank=self.qbank,
                )
            with self.assertRaises(AdjudicationError):
                apply_third_reviewer_adjudications(
                    merged_data,
                    [
                        {"query_id": "EQ-01", "third_reviewer_id": "Udit Raghuwanshi", "resolved_relevant_case_references": ["CASE-PUMP-001"], "resolution_reason": "valid"},
                        {"query_id": "EQ-02", "third_reviewer_id": "Udit Raghuwanshi", "resolved_relevant_case_references": ["CASE-PUMP-001"], "resolution_reason": "unexpected extra"},
                    ],
                    corpus_snapshot=self.corpus,
                    query_bank=self.qbank,
                )

            dec_p.write_text(
                json.dumps([
                    {
                        "query_id": "EQ-01",
                        "third_reviewer_id": "Udit Raghuwanshi",
                        "resolved_relevant_case_references": [],
                        "empty_relevance_confirmed": True,
                        "resolution_reason": "Confirmed empty relevance set after blind review.",
                    }
                ]),
                encoding="utf-8",
            )
            self.assertEqual(
                ws10_5_cli_main(["adjudicate", "--merged", str(merged_p), "--decisions", str(dec_p), "--out", str(adj_p), "--report-out", str(rep_p)]),
                0,
            )
            self.assertEqual(
                ws10_5_cli_main(["validate", "--bundle", str(adj_p), "--require-complete"]),
                0,
            )
            # Tampering with queries after adjudicated_bundle_sha256 is recorded must fail
            tampered_adj = json.loads(adj_p.read_text(encoding="utf-8"))
            tampered_adj["queries"][0]["resolution_reason"] = "Silently edited"
            with self.assertRaises(AdjudicationError):
                validate_adjudicated_bundle(tampered_adj, query_bank=self.qbank, corpus_snapshot=self.corpus)
            with_seed_diff = apply_third_reviewer_adjudications(
                merged_data,
                json.loads(dec_p.read_text(encoding="utf-8")),
                corpus_snapshot=self.corpus,
                query_bank=self.qbank,
                seeded_expected_by_query={"EQ-01": ["CASE-PUMP-001"]},
            )
            self.assertEqual(with_seed_diff["seeded_labels_changed_count"], 32)
            md_with_seed = render_adjudication_report_markdown(with_seed_diff)
            self.assertIn("Seeded Labels Changed Count (§15.6 / `EV-02`): `32`", md_with_seed)

    def test_load_second_labeler_csv_rejects_empty_repo_csv_and_bridges_valid_csv(self):
        repo_csv = Path(__file__).resolve().parents[3] / "docs" / "sprint-4 Ai Retrival" / "WS-10.4b_Independent_Labels.csv"
        if repo_csv.exists():
            with self.assertRaises(AdjudicationError):
                load_second_labeler_csv(repo_csv, query_bank=self.qbank, corpus_snapshot=self.corpus)

        by_cls = {}
        for c in self.corpus["eligible_cases"]:
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            p1 = td / "s1.json"
            c2 = td / "ws10_4b.csv"
            merged_p = td / "merged.json"
            base_labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))
            s1 = _make_reviewed_set(base_labels, self.corpus, labeler="Ujjwal Pandey", override_eq01=[])
            s1["queries"][0]["empty_relevance_confirmed"] = True
            p1.write_text(json.dumps(s1), encoding="utf-8")

            with c2.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["query_id", "case_id", "relevance_label", "rationale", "labeler_id", "labeled_at_utc"],
                )
                writer.writeheader()
                for q in self.qbank["queries"]:
                    if q["track"] != "ranking":
                        continue
                    qid = q["query_id"]
                    if qid == "EQ-01":
                        writer.writerow({
                            "query_id": qid,
                            "case_id": "",
                            "relevance_label": "0",
                            "rationale": "Confirmed empty relevance match",
                            "labeler_id": "Ashi Jain",
                            "labeled_at_utc": "2026-12-24T00:00:00+00:00",
                        })
                    else:
                        writer.writerow({
                            "query_id": qid,
                            "case_id": by_cls[q["equipment_class_id"]][0],
                            "relevance_label": "1",
                            "rationale": "Exact root cause + failure mode match",
                            "labeler_id": "Ashi Jain",
                            "labeled_at_utc": "2026-12-24T00:00:00+00:00",
                        })

            self.assertEqual(
                ws10_5_cli_main(["merge", "--first", str(p1), "--second-csv", str(c2), "--out", str(merged_p)]),
                0,
            )
            merged_ds = json.loads(merged_p.read_text(encoding="utf-8"))
            self.assertTrue(merged_ds["ready_for_g3_freeze"])

    def test_ws10_5_check_readiness_confirms_first_labeler_complete_and_flags_empty_second_csv(self):
        rep = check_ws10_5_readiness()
        self.assertTrue(rep["first_labeler_ready"])
        self.assertEqual(rep["first_labeler_counts"]["ranking_labeled"], 32)
        self.assertFalse(rep["second_labeler_ready"])
        self.assertFalse(rep["ws10_5_merge_ready"])
        self.assertEqual(ws10_5_cli_main(["check-readiness"]), 1)

        by_cls = {}
        for c in self.corpus["eligible_cases"]:
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])
        with tempfile.TemporaryDirectory() as tmp:
            c2 = Path(tmp) / "ws10_4b_ready.csv"
            with c2.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["query_id", "case_id", "relevance_label", "rationale", "labeler_id", "labeled_at_utc"],
                )
                writer.writeheader()
                for q in self.qbank["queries"]:
                    if q["track"] != "ranking":
                        continue
                    writer.writerow({
                        "query_id": q["query_id"],
                        "case_id": by_cls[q["equipment_class_id"]][0],
                        "relevance_label": "1",
                        "rationale": "Fixture independent match",
                        "labeler_id": "Ashi Jain",
                        "labeled_at_utc": "2026-12-26T00:00:00+00:00",
                    })
            self.assertEqual(ws10_5_cli_main(["check-readiness", "--second-csv", str(c2)]), 0)

    def test_adjudicate_cli_compare_seed_sql_computes_seeded_changes_post_lock(self):
        from retrieval.ws10_4a_labeling import DEFAULT_SEED_SQL

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            adj_p = td / "adjudicated_with_seed.json"
            rep_p = td / "adj_with_seed.md"
            dec_p = td / "decisions.json"
            merged_p = td / "merged.json"
            base_labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))
            s1 = _make_reviewed_set(base_labels, self.corpus, labeler="Ujjwal Pandey", override_eq01=[])
            s1["queries"][0]["empty_relevance_confirmed"] = True
            s2 = _make_reviewed_set(base_labels, self.corpus, labeler="Ashi Jain")
            merged = merge_independent_label_sets(s1, s2, query_bank=self.qbank, corpus_snapshot=self.corpus)
            merged_p.write_text(json.dumps(merged), encoding="utf-8")
            dec_p.write_text(
                json.dumps([
                    {
                        "query_id": "EQ-01",
                        "third_reviewer_id": "Udit Raghuwanshi",
                        "resolved_relevant_case_references": [],
                        "empty_relevance_confirmed": True,
                        "resolution_reason": "Post-lock test adjudication.",
                    }
                ]),
                encoding="utf-8",
            )
            rc = ws10_5_cli_main([
                "adjudicate",
                "--merged", str(merged_p),
                "--decisions", str(dec_p),
                "--compare-seed-sql", str(DEFAULT_SEED_SQL),
                "--out", str(adj_p),
                "--report-out", str(rep_p),
            ])
            self.assertEqual(rc, 0)
            out_data = json.loads(adj_p.read_text(encoding="utf-8"))
            self.assertIsInstance(out_data.get("seeded_labels_changed_count"), int)
            self.assertIn(
                f"Seeded Labels Changed Count (§15.6 / `EV-02`): `{out_data['seeded_labels_changed_count']}`",
                rep_p.read_text(encoding="utf-8"),
            )

    def test_validate_second_csv_cli_and_pair_not_relevant_rows_preserve_blinding(self):
        # Empty repo CSV fails cleanly with exit 1
        self.assertEqual(ws10_5_cli_main(["validate-second-csv"]), 1)

        by_cls = {}
        for c in self.corpus["eligible_cases"]:
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            c2 = td / "ws10_4b_pairs.csv"
            with c2.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["query_id", "case_id", "relevance_label", "rationale", "labeler_id", "labeled_at_utc"],
                )
                writer.writeheader()
                for q in self.qbank["queries"]:
                    if q["track"] != "ranking":
                        continue
                    qid = q["query_id"]
                    pool = by_cls[q["equipment_class_id"]]
                    if qid == "EQ-01":
                        # Pair-level RELEVANT + NOT_RELEVANT rows on the same query
                        writer.writerow({
                            "query_id": qid,
                            "case_id": pool[0],
                            "relevance_label": "RELEVANT",
                            "rationale": "Primary mechanism match",
                            "labeler_id": "Ashi Jain",
                            "labeled_at_utc": "2026-12-30T10:00:00+00:00",
                        })
                        writer.writerow({
                            "query_id": qid,
                            "case_id": pool[1],
                            "relevance_label": "NOT_RELEVANT",
                            "rationale": "Partial symptom only; different cause",
                            "labeler_id": "Ashi Jain",
                            "labeled_at_utc": "2026-12-30T10:00:00+00:00",
                        })
                    elif qid == "EQ-02":
                        # Pair-level NOT_RELEVANT only -> resolves to EMPTY_RELEVANT
                        writer.writerow({
                            "query_id": qid,
                            "case_id": pool[0],
                            "relevance_label": "NOT_RELEVANT",
                            "rationale": "Excluded after blind inspection",
                            "labeler_id": "Ashi Jain",
                            "labeled_at_utc": "2026-12-30T10:00:00+00:00",
                        })
                    else:
                        writer.writerow({
                            "query_id": qid,
                            "case_id": pool[0],
                            "relevance_label": "1",
                            "rationale": "Independent blind match",
                            "labeler_id": "Ashi Jain",
                            "labeled_at_utc": "2026-12-30T10:00:00+00:00",
                        })

            ds = load_second_labeler_csv(c2, query_bank=self.qbank, corpus_snapshot=self.corpus)
            eq01 = next(q for q in ds["queries"] if q["query_id"] == "EQ-01")
            eq02 = next(q for q in ds["queries"] if q["query_id"] == "EQ-02")
            self.assertEqual(eq01["relevant_case_references"], [by_cls["EQ-PUMP"][0]])
            self.assertEqual(eq01["partially_relevant_case_references"], [by_cls["EQ-PUMP"][1]])
            self.assertTrue(eq02["empty_relevance_confirmed"])
            self.assertEqual(ws10_5_cli_main(["validate-second-csv", "--second-csv", str(c2)]), 0)

    def test_merge_is_deterministic_and_preserves_original_first_pass_provenance(self):
        ujjwal = _make_reviewed_set(self.base_labels, self.corpus, labeler="Ujjwal Pandey")
        ashi = _make_reviewed_set(
            self.base_labels,
            self.corpus,
            labeler="Ashi Jain",
            override_eq01=["CASE-PUMP-009"],
        )
        m1 = merge_independent_label_sets(
            ujjwal,
            ashi,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            timestamp_utc="2026-12-30T10:00:00+00:00",
        )
        m2 = merge_independent_label_sets(
            ujjwal,
            ashi,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            timestamp_utc="2026-12-30T10:00:00+00:00",
        )
        self.assertEqual(json.dumps(m1, sort_keys=True), json.dumps(m2, sort_keys=True))
        self.assertEqual(m1["first_labeler"], "Ujjwal Pandey")
        self.assertEqual(m1["second_labeler"], "Ashi Jain")
        eq01_merged = next(q for q in m1["queries"] if q["query_id"] == "EQ-01")
        self.assertEqual(eq01_merged["adjudication_status"], "PENDING_THIRD_REVIEWER")
        self.assertEqual(
            eq01_merged["first_labeler_relevant"],
            next(q for q in ujjwal["queries"] if q["query_id"] == "EQ-01")["relevant_case_references"],
        )
        self.assertEqual(eq01_merged["second_labeler_relevant"], ["CASE-PUMP-009"])
        self.assertIsNone(eq01_merged["third_reviewer_id"])


if __name__ == "__main__":
    unittest.main()
