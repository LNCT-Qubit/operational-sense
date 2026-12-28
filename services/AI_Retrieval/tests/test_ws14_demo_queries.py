"""Tests for WS-14 demo handover queries (anti-leakage vs held-out Test split and schema checks)."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from retrieval.ws10_4a_labeling import (
    AI_RETRIEVAL_ROOT,
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
)

WS14_DEMO_PATH = AI_RETRIEVAL_ROOT / "retrieval" / "evaluation" / "ws14_demo_queries.json"


class WS14DemoQueriesTests(unittest.TestCase):
    def setUp(self):
        self.demo = json.loads(WS14_DEMO_PATH.read_text(encoding="utf-8"))
        self.qbank = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
        self.corpus = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        self.labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))

    def test_demo_queries_are_synthetic_flagged_and_never_reuse_held_out_test_split(self):
        self.assertIn("SYNTHETIC", self.demo["data_status"].upper())
        by_qid = {q["query_id"]: q for q in self.qbank["queries"]}
        valid_subsystems = {
            c["equipment_class_id"]: set()
            for c in self.corpus["eligible_cases"]
        }
        for c in self.corpus["eligible_cases"]:
            if c.get("subsystem_name"):
                valid_subsystems[c["equipment_class_id"]].add(c["subsystem_name"])

        held_out_test_texts = {
            " ".join(q["query_text"].lower().split())
            for q in self.qbank["queries"]
            if q["split"] == "Test"
        }

        queries = self.demo["demo_queries"]
        self.assertEqual(len(queries), 6)
        seen_ids = set()
        for q in queries:
            did = q["demo_id"]
            self.assertNotIn(did, seen_ids)
            seen_ids.add(did)
            self.assertTrue(q["query_text"].strip())
            self.assertIn(q["equipment_class_id"], ("EQ-PUMP", "EQ-MOTOR", "EQ-COMP"))
            if q["subsystem_name"] is not None:
                self.assertIn(q["subsystem_name"], valid_subsystems[q["equipment_class_id"]])
            self.assertEqual(re.findall(r"\bCASE-[A-Z]+-\d{3}\b", q["query_text"]), [])
            norm = " ".join(q["query_text"].lower().split())
            self.assertNotIn(norm, held_out_test_texts, f"{did} must not leak a held-out Test query")

            # Verify Dev-split origin matches ws10_4a_query_bank.json cleanly
            m = re.search(r"\b(EQ-\d{2})\b", q.get("source_origin", ""))
            if m:
                src_q = by_qid[m.group(1)]
                self.assertEqual(src_q["split"], "Dev")
                self.assertEqual(src_q["query_text"], q["query_text"])
                self.assertEqual(src_q["equipment_class_id"], q["equipment_class_id"])
                self.assertEqual(src_q["subsystem_name"], q["subsystem_name"])

    def test_demo_queries_align_with_completed_ws10_4a_labels_and_tenant_exclusions(self):
        label_by_id = {q["query_id"]: q for q in self.labels["queries"]}
        eligible_refs = set(self.corpus["eligible_case_references"])
        # Dev-split ranking demos (DEMO-Q01->EQ-06, DEMO-Q02->EQ-02, DEMO-Q04->EQ-22, DEMO-Q05->EQ-30)
        for qid in ("EQ-06", "EQ-02", "EQ-22", "EQ-30"):
            rec = label_by_id[qid]
            self.assertEqual(rec["labeling_status"], "LABELED")
            self.assertTrue(rec["human_reviewed"])
            self.assertTrue(len(rec["relevant_case_references"]) >= 1)
            for cref in rec["relevant_case_references"]:
                self.assertIn(cref, eligible_refs)
        # DEMO-Q03 maps to EQ-37 behavior trap (non-ranking)
        self.assertEqual(label_by_id["EQ-37"]["labeling_status"], "PROVISIONAL_BEHAVIOR_NON_RANKING")
        self.assertEqual(label_by_id["EQ-37"]["relevant_case_references"], [])
        # DEMO-Q06 tests Demo Org vs Utility Plant B tenant boundary
        self.assertGreaterEqual(len(self.corpus["excluded_other_tenant_plant_b"]), 15)


if __name__ == "__main__":
    unittest.main()
