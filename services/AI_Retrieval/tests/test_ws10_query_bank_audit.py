"""Tests for WS-10.2 / WS-10.3 query bank audit and seed-vs-draft comparison."""
from __future__ import annotations

import copy
import json
import unittest

from retrieval.ws10_4a_labeling import DEFAULT_CORPUS_SNAPSHOT_PATH, DEFAULT_QUERY_BANK_PATH
from retrieval.ws10_query_bank_audit import (
    audit_query_bank,
    extract_seed_query_metadata_without_answers,
)


class WS10QueryBankAuditTests(unittest.TestCase):
    def setUp(self):
        self.qbank = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
        self.corpus = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))

    def test_seed_extraction_strips_expected_answers_and_detects_030_leaks(self):
        seed_rows = extract_seed_query_metadata_without_answers()
        self.assertEqual(len(seed_rows), 40)
        for row in seed_rows:
            self.assertNotIn("expected_case_references", row)
            self.assertNotIn("expected_failure_mode", row)
        leaked_ids = {r["query_id"]: r["leaked_case_ids"] for r in seed_rows if r["contains_case_id_leak"]}
        self.assertEqual(leaked_ids, {"EQ-36": ["CASE-COMP-022"], "EQ-40": ["CASE-MOT-027"]})

    def test_committed_ws10_3_bank_is_clean_and_documents_od07_differences(self):
        report = audit_query_bank(self.qbank, self.corpus)
        self.assertTrue(report["clean_for_od07_review"])
        self.assertTrue(report["expected_balance_ok"])
        self.assertEqual(report["counts"]["by_class"], {"EQ-PUMP": 13, "EQ-MOTOR": 15, "EQ-COMP": 12})
        self.assertEqual(report["checks"]["duplicate_texts"], [])
        self.assertEqual(report["checks"]["draft_case_id_leaks"], [])
        self.assertEqual(report["checks"]["contiguous_corpus_copy_leaks"], [])
        self.assertEqual(report["checks"]["unknown_subsystems"], [])
        self.assertEqual(report["checks"]["unsupported_ranking_queries"], [])
        self.assertEqual(report["checks"]["high_dev_test_overlap"], [])
        self.assertEqual(
            report["checks"]["uncovered_corpus_subsystems"],
            ["EQ-COMP :: Capacity & Pressure Controls"],
        )
        self.assertEqual(
            report["od07_differences_requiring_signoff"]["omitted_subsystem_probes"],
            ["EQ-04", "EQ-09", "EQ-15", "EQ-18", "EQ-22", "EQ-26", "EQ-29"],
        )
        self.assertEqual(report["od07_differences_requiring_signoff"]["total_queries_modified_vs_030_seed"], 40)

    def test_audit_detects_leaked_case_id_duplicate_and_unknown_subsystem(self):
        bad = copy.deepcopy(self.qbank)
        bad["queries"][0]["query_text"] = "Check CASE-PUMP-001 bearing noise"
        bad["queries"][1]["query_text"] = bad["queries"][0]["query_text"]
        bad["queries"][2]["subsystem_name"] = "Nonexistent Subsystem"
        # Copy >= 6 contiguous words verbatim from CASE-PUMP-001 symptom_text
        c0 = next(c for c in self.corpus["eligible_cases"] if c["case_reference"] == "CASE-PUMP-001")
        copied_span = " ".join(c0["symptom_text"].split()[:7])
        bad["queries"][4]["query_text"] = f"Operator noticed {copied_span} this morning."
        report = audit_query_bank(bad, self.corpus)
        self.assertFalse(report["clean_for_od07_review"])
        self.assertEqual(len(report["checks"]["draft_case_id_leaks"]), 2)
        self.assertEqual(report["checks"]["duplicate_texts"], [("EQ-01", "EQ-02")])
        self.assertGreaterEqual(len(report["checks"]["contiguous_corpus_copy_leaks"]), 1)
        self.assertEqual(report["checks"]["unknown_subsystems"][0]["query_id"], "EQ-03")
        self.assertEqual(report["checks"]["unsupported_ranking_queries"][0]["query_id"], "EQ-03")


if __name__ == "__main__":
    unittest.main()
