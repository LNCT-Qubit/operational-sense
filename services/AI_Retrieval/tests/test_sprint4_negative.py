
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
)
from services.AI_Retrieval.retrieval.sprint4_export import (
    export_results,
)


class TestSprint4Negative(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_label_file(self):
        missing = self.base / "missing.csv"
        self.assertFalse(validate_labels(missing))

    def test_empty_label_file_rejected(self):
        path = self.base / "labels.csv"
        create_template(path)
        self.assertFalse(validate_labels(path))

    def test_missing_label_columns(self):
        path = self.base / "bad_labels.csv"
        path.write_text(
            "query_id,case_id\nEQ-01,CASE-001\n",
            encoding="utf-8",
        )
        self.assertFalse(validate_labels(path))

    def test_invalid_query_id(self):
        path = self.base / "invalid_query.csv"

        with path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "query_id",
                    "case_id",
                    "relevance_label",
                    "rationale",
                    "labeler_id",
                    "labeled_at_utc",
                ],
            )
            writer.writeheader()
            writer.writerow({
                "query_id": "EQ-99",
                "case_id": "CASE-001",
                "relevance_label": "3",
                "rationale": "Test fixture only",
                "labeler_id": "test",
                "labeled_at_utc": "2026-01-01T00:00:00Z",
            })

        self.assertFalse(validate_labels(path))

    def test_duplicate_query_case_pair(self):
        path = self.base / "duplicates.csv"

        fields = [
            "query_id",
            "case_id",
            "relevance_label",
            "rationale",
            "labeler_id",
            "labeled_at_utc",
        ]

        with path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()

            row = {
                "query_id": "EQ-01",
                "case_id": "CASE-001",
                "relevance_label": "3",
                "rationale": "Test fixture only",
                "labeler_id": "test",
                "labeled_at_utc": "2026-01-01T00:00:00Z",
            }

            writer.writerow(row)
            writer.writerow(row)

        self.assertFalse(validate_labels(path))

    def test_missing_label_value(self):
        path = self.base / "missing_value.csv"

        fields = [
            "query_id",
            "case_id",
            "relevance_label",
            "rationale",
            "labeler_id",
            "labeled_at_utc",
        ]

        with path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerow({
                "query_id": "EQ-01",
                "case_id": "CASE-001",
                "relevance_label": "",
                "rationale": "Test fixture only",
                "labeler_id": "test",
                "labeled_at_utc": "2026-01-01T00:00:00Z",
            })

        self.assertFalse(validate_labels(path))

    def test_malformed_report_json(self):
        path = self.base / "malformed.json"
        path.write_text("{invalid json", encoding="utf-8")

        with self.assertRaises(json.JSONDecodeError):
            load_results(path)

    def test_report_missing_per_query(self):
        path = self.base / "missing_per_query.json"
        path.write_text(
            json.dumps({"aggregate": {}}),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            load_results(path)

    def test_report_invalid_per_query_type(self):
        path = self.base / "invalid_per_query.json"
        path.write_text(
            json.dumps({"per_query": {}}),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            load_results(path)

    def test_report_row_missing_fields(self):
        path = self.base / "missing_fields.json"
        path.write_text(
            json.dumps({
                "per_query": [{"query_id": "EQ-01"}]
            }),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            load_results(path)

    def test_export_missing_queries(self):
        source = self.base / "missing_queries.json"
        source.write_text(
            json.dumps({"results": []}),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            export_results(source, self.base / "output")

    def test_export_invalid_queries_type(self):
        source = self.base / "invalid_queries.json"
        source.write_text(
            json.dumps({"queries": {}}),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            export_results(source, self.base / "output")

    def test_export_query_missing_id(self):
        source = self.base / "missing_id.json"
        source.write_text(
            json.dumps({"queries": [{"hybrid": [], "fts": []}]}),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            export_results(source, self.base / "output")

    def test_export_invalid_arm_type(self):
        source = self.base / "invalid_arm.json"
        source.write_text(
            json.dumps({
                "queries": [{
                    "query_id": "EQ-01",
                    "hybrid": {},
                    "fts": [],
                }]
            }),
            encoding="utf-8",
        )

        with self.assertRaises(ValueError):
            export_results(source, self.base / "output")


if __name__ == "__main__":
    unittest.main()
