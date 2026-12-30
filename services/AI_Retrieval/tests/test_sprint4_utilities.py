import csv
import json
import tempfile
import unittest
from pathlib import Path

from services.AI_Retrieval.retrieval.sprint4_labeling import (
    create_template,
    validate_labels,
)
from services.AI_Retrieval.retrieval.sprint4_report import (
    load_results,
    build_report,
)
from services.AI_Retrieval.retrieval.sprint4_export import export_results
from services.AI_Retrieval.retrieval.sprint4_runner import (
    read_query_bank,
    returned_rows_meta,
)


class TestSprint4Utilities(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_query_bank_normalizes_omitted_subsystems(self):
        path = self.base / "query_bank.md"

        path.write_text(
            "\n".join([
                "| Query ID | Query Text | Equipment Class ID | Subsystem Name | Split |",
                "|---|---|---|---|---|",
                "| EQ-01 | Bearing noise | CLASS-01 | Omitted (NULL) | TEST |",
                "| EQ-02 | Pump vibration | CLASS-01 | Omitted | TEST |",
                "| EQ-03 | Motor noise | CLASS-01 | NULL | TEST |",
                "| EQ-04 | Seal leakage | CLASS-01 | None | TEST |",
                "| EQ-05 | Low pressure | CLASS-01 | N/A | TEST |",
                "| EQ-06 | Shaft noise | CLASS-01 | - | TEST |",
                "| EQ-07 | Bearing wear | CLASS-01 | Bearing Assembly | TEST |",
            ]),
            encoding="utf-8",
        )

        queries = read_query_bank(path)

        self.assertEqual(len(queries), 7)

        for query in queries[:6]:
            with self.subTest(query_id=query["query_id"]):
                self.assertIsNone(query["subsystem_name"])

        self.assertEqual(queries[6]["subsystem_name"], "Bearing Assembly")

    def test_query_bank_normalizes_omitted_case_and_spacing(self):
        path = self.base / "query_bank_variants.md"

        path.write_text(
            "\n".join([
                "| Query ID | Query Text | Equipment Class ID | Subsystem Name |",
                "|---|---|---|---|",
                "| EQ-01 | Test one | CLASS-01 | OMITTED (NULL) |",
                "| EQ-02 | Test two | CLASS-01 |   omitted   |",
                "| EQ-03 | Test three | CLASS-01 | Mechanical Seal |",
            ]),
            encoding="utf-8",
        )

        queries = read_query_bank(path)

        self.assertIsNone(queries[0]["subsystem_name"])
        self.assertIsNone(queries[1]["subsystem_name"])
        self.assertEqual(queries[2]["subsystem_name"], "Mechanical Seal")
    def test_label_template(self):
        path = self.base / "labels.csv"
        create_template(path)

        self.assertTrue(path.exists())

        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.reader(file))

        self.assertEqual(len(rows), 1)
        self.assertIn("query_id", rows[0])

    def test_empty_label_validation_rejected(self):
        path = self.base / "labels.csv"
        create_template(path)

        self.assertFalse(validate_labels(path))

    def test_report_loading_and_building(self):
        path = self.base / "results.json"

        path.write_text(
            json.dumps({
                "per_query": [],
                "aggregate": {},
            }),
            encoding="utf-8",
        )

        loaded = load_results(path)
        report = build_report(loaded)

        self.assertIsInstance(report, str)
        self.assertGreater(len(report), 0)

    def test_report_accepts_runner_format(self):
        sample = {
            "status": "PROVISIONAL_RETRIEVAL_EXECUTION",
            "query_count": 1,
            "hybrid_completed": 1,
            "fts_completed": 1,
            "paired_completed": 1,
            "ev03_parity_verified": False,
            "unresolved_queries": [],
            "execution_errors": [],
            "hybrid": [{
                "query_id": "EQ-01",
                "results": [{
                    "case_id": "CASE-001",
                    "score": 0.91,
                    "score_type": "vector_similarity",
                }],
            }],
            "fts": [{
                "query_id": "EQ-01",
                "results": [{
                    "case_id": "CASE-002",
                    "score": 0.75,
                    "score_type": "fts_rank",
                }],
            }],
        }

        path = self.base / "runner.json"
        path.write_text(json.dumps(sample), encoding="utf-8")

        loaded = load_results(path)
        report = build_report(loaded)

        self.assertIn("EQ-01", report)
        self.assertIn("CASE-001", report)
        self.assertIn("CASE-002", report)
        self.assertIn("Hit@3", report)
        self.assertIn("EV-03", report)

    def test_failure_analysis_identifies_missed_and_late_relevant_cases(self):
        from services.AI_Retrieval.retrieval.sprint4_report import build_failure_analysis

        rows = [{
            "query_id": "EQ-TEST",
            "hybrid": {
                "relevant_case_ids": ["C1", "C2", "C3"],
                "ranked_top10": ["X1", "X2", "X3", "C1", "X4"],
            },
            "fts": {
                "relevant_case_ids": ["C1", "C2", "C3"],
                "ranked_top10": ["X1", "X2", "X3", "X4", "X5"],
            },
        }]

        report = "\n".join(build_failure_analysis(rows))

        self.assertIn("C2, C3", report)
        self.assertIn("C1", report)
        self.assertIn("Hybrid only: C1", report)
        self.assertIn("FTS only: None", report)

    def test_failure_analysis_marks_empty_relevance_insufficient(self):
        from services.AI_Retrieval.retrieval.sprint4_report import build_failure_analysis

        rows = [{
            "query_id": "EQ-EMPTY",
            "hybrid": {
                "relevant_case_ids": [],
                "ranked_top10": ["C1", "C2"],
            },
            "fts": {
                "relevant_case_ids": [],
                "ranked_top10": ["C3", "C4"],
            },
        }]

        report = "\n".join(build_failure_analysis(rows))

        self.assertIn("INSUFFICIENT EVIDENCE", report)
        self.assertNotIn("Hit@3 | Yes", report)

    def test_scored_report_includes_failure_analysis(self):
        from services.AI_Retrieval.retrieval.sprint4_report import build_scored_report

        data = {
            "per_query": [{
                "query_id": "EQ-REPORT",
                "hybrid": {
                    "relevant_case_ids": ["C1"],
                    "ranked_top10": ["X1", "X2", "X3", "C1"],
                    "hit_at_3": 0.0,
                    "recall_at_3": 0.0,
                    "mrr_at_3": 0.0,
                },
                "fts": {
                    "relevant_case_ids": ["C1"],
                    "ranked_top10": ["C1", "X2", "X3"],
                    "hit_at_3": 1.0,
                    "recall_at_3": 1.0,
                    "mrr_at_3": 1.0,
                },
            }],
            "aggregate": {},
            "comparison": {},
        }

        report = build_scored_report(data)

        self.assertIn("Query-level Failure Analysis", report)
        self.assertIn("EQ-REPORT", report)
        self.assertIn("Relevant at ranks 4-10", report)


    def test_top_three_export(self):
        source = self.base / "results.json"
        output = self.base / "exports"

        source.write_text(
            json.dumps({
                "queries": [{
                    "query_id": "EQ-01",
                    "hybrid": [
                        {"case_id": "CASE-001", "score": 0.91}
                    ],
                    "fts": [
                        {"case_id": "CASE-002", "score": 0.82}
                    ],
                }]
            }),
            encoding="utf-8",
        )

        result = export_results(source, output)

        self.assertEqual(result, 2)
        self.assertTrue(
            (output / "WS-11.2_Hybrid_Top3.csv").exists()
        )
        self.assertTrue(
            (output / "WS-11.3_FTS_Top3.csv").exists()
        )


    def test_returned_rows_meta_uses_candidate_metadata(self):
        candidate_id = "case-001"
        candidates = [{
            "case_id": candidate_id,
            "case_reference": "CASE-001",
            "organization_id": "org-1",
            "case_status": "VERIFIED",
            "retrieval_eligibility": "eligible",
            "equipment_class_id": "class-1",
            "subsystem_id": 12,
            "equipment_model_id": "model-1",
        }]

        result = returned_rows_meta(
            [{"case_id": candidate_id, "case_reference": "UNTRUSTED-REF"}],
            candidates,
        )

        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["candidate_universe_match"])
        self.assertEqual(result[0]["case_reference"], "CASE-001")
        self.assertEqual(result[0]["organization_id"], "org-1")
        self.assertEqual(result[0]["case_status"], "VERIFIED")
        self.assertEqual(result[0]["retrieval_eligibility"], "eligible")

    def test_returned_rows_meta_fails_closed_for_unknown_id(self):
        result = returned_rows_meta(
            [{
                "case_id": "case-999",
                "case_reference": "CASE-999",
                "organization_id": "org-1",
                "case_status": "VERIFIED",
                "retrieval_eligibility": "eligible",
            }],
            [],
        )

        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]["candidate_universe_match"])
        self.assertIsNone(result[0]["organization_id"])
        self.assertIsNone(result[0]["case_status"])
        self.assertIsNone(result[0]["retrieval_eligibility"])
        self.assertIsNone(result[0]["equipment_class_id"])


if __name__ == "__main__":
    unittest.main()


class TestWS106AdapterReportIntegration(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_ws10_6_adapter_output_is_normalized_for_report(self):
        sample = {
            "overall": {
                "protocol_status": "PROVISIONAL",
                "ev03_parity_verified": True,
                "hybrid": {
                    "per_query": [{
                        "query_id": "EQ-01",
                        "hit_at_3": 0.0,
                        "recall_at_3": 0.0,
                        "mrr_at_3": 0.0,
                        "ranked_top10": ["X1", "X2", "X3", "CASE-1"],
                    }],
                    "aggregates": {"hit_at_3": 0.0, "mrr_at_3": 0.0},
                },
                "fts": {
                    "per_query": [{
                        "query_id": "EQ-01",
                        "hit_at_3": 1.0,
                        "recall_at_3": 1.0,
                        "mrr_at_3": 1.0,
                        "ranked_top10": ["CASE-1", "X2", "X3"],
                    }],
                    "aggregates": {"hit_at_3": 1.0, "mrr_at_3": 1.0},
                },
                "paired_statistics": {
                    "mrr_at_3": {
                        "wins": 0, "losses": 1, "ties": 0,
                        "sign_test": {"p_value": 1.0},
                    }
                },
                "relative_lift": {},
            },
            "per_query_metadata": {
                "EQ-01": {
                    "query_category": "bearing",
                    "equipment_class_id": "CLASS-1",
                    "relevant_ids": ["CASE-1"],
                }
            },
        }

        path = self.base / "adapter.json"
        path.write_text(json.dumps(sample), encoding="utf-8")

        loaded = load_results(path)
        report = build_report(loaded)

        self.assertEqual(loaded["per_query"][0]["hybrid"]["relevant_case_ids"], ["CASE-1"])
        self.assertEqual(loaded["comparison"]["fts_wins"], 1)
        self.assertIn("Query-level Failure Analysis", report)
        self.assertIn("CASE-1", report)
        self.assertIn("Aggregate metrics", report)

    def test_ws10_6_adapter_rejects_unpaired_query_ids(self):
        sample = {
            "overall": {
                "hybrid": {"per_query": [{"query_id": "EQ-01"}]},
                "fts": {"per_query": [{"query_id": "EQ-02"}]},
            },
            "per_query_metadata": {},
        }
        path = self.base / "unpaired.json"
        path.write_text(json.dumps(sample), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "query_id sets do not match"):
            load_results(path)

    def test_ws10_6_adapter_missing_label_metadata_is_not_invented(self):
        sample = {
            "overall": {
                "hybrid": {
                    "per_query": [{
                        "query_id": "EQ-01",
                        "ranked_top10": ["CASE-1"],
                    }],
                    "aggregates": {},
                },
                "fts": {
                    "per_query": [{
                        "query_id": "EQ-01",
                        "ranked_top10": ["CASE-2"],
                    }],
                    "aggregates": {},
                },
                "paired_statistics": {},
            },
            "per_query_metadata": {},
        }
        path = self.base / "missing_labels.json"
        path.write_text(json.dumps(sample), encoding="utf-8")

        loaded = load_results(path)
        self.assertIsNone(loaded["per_query"][0]["hybrid"]["relevant_case_ids"])
        report = build_report(loaded)
        self.assertIn("INSUFFICIENT EVIDENCE", report)

    def test_ws10_6_adapter_rejects_mismatched_and_duplicate_queries(self):
        from services.AI_Retrieval.retrieval.sprint4_report import normalize_adapter_scored_data

        bad_mismatch = {
            "overall": {
                "hybrid": {"per_query": [{"query_id": "EQ-01"}], "aggregates": {}},
                "fts": {"per_query": [{"query_id": "EQ-02"}], "aggregates": {}},
            }
        }
        with self.assertRaises(ValueError):
            normalize_adapter_scored_data(bad_mismatch)

        bad_dup = {
            "overall": {
                "hybrid": {"per_query": [{"query_id": "EQ-01"}, {"query_id": "EQ-01"}], "aggregates": {}},
                "fts": {"per_query": [{"query_id": "EQ-01"}], "aggregates": {}},
            }
        }
        with self.assertRaises(ValueError):
            normalize_adapter_scored_data(bad_dup)
