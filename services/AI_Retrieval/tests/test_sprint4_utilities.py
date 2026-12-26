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


class TestSprint4Utilities(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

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


if __name__ == "__main__":
    unittest.main()
