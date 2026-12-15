"""Offline unit tests for retrieval.next_check (Sprint 3 Page T5)."""
import unittest

from retrieval.next_check import SAFETY_BANNER, suggest_next_check


class NextCheckTests(unittest.TestCase):
    def test_empty_matched_cases_returns_explicit_no_evidence(self):
        out = suggest_next_check([], {}, [])
        self.assertTrue(out["no_evidence"])
        self.assertEqual(out["safety_banner"], SAFETY_BANNER)
        self.assertEqual(out["cited_case_ids"], [])
        self.assertFalse(out["requires_supervisor_approval"])
        self.assertFalse(out["requires_loto"])
        self.assertTrue(out["can_proceed_to_resolution"])

    def test_strict_tier_ordering_and_collision_differentiation(self):
        cases = [
            {
                "case_id": "c-1",
                "case_reference": "CASE-PUMP-001",
                "equipment_class_id": "EQ-PUMP",
                "primary_suspected_cause": "Cavitation due to suction restriction",
                "differential_diagnosis": "Distinguish cavitation from bearing wear via suction gauge check",
            },
            {
                "case_id": "c-2",
                "case_reference": "CASE-PUMP-002",
                "equipment_class_id": "EQ-PUMP",
                "primary_suspected_cause": "Drive-end rolling bearing wear",
            },
        ]
        steps_by_case = {
            "c-1": [
                {
                    "step_number": 2,
                    "tier": 3,
                    "check_measurement": "Disassemble impeller casing",
                    "diagnostic_question": "Inspect impeller vane pitting",
                    "supervisor_approval_required": True,
                },
                {
                    "step_number": 1,
                    "tier": 2,
                    "check_measurement": "Measure suction strainer delta-P",
                    "diagnostic_question": "Distinguish cavitation from bearing fault",
                    "possible_failure_indication": "High suction delta-P indicates blocked strainer",
                    "supervisor_approval_required": False,
                },
            ],
            "c-2": [
                {
                    "step_number": 1,
                    "tier": 1,
                    "check_measurement": "Visual check of bearing housing seal & external grease",
                    "diagnostic_question": "Look for darkened leaking grease around bearing seal",
                    "possible_failure_indication": "Darkened grease suggests bearing wear",
                    "supervisor_approval_required": False,
                },
            ],
        }

        # Step 1: Tier 1 must come BEFORE Tier 2 and Tier 3 even when Tier 2 is on rank-1 case.
        first = suggest_next_check(cases, steps_by_case, [])
        self.assertFalse(first["no_evidence"])
        self.assertEqual(first["tier"], 1)
        self.assertEqual(first["step_order"], 1)
        self.assertEqual(first["check_title"], "Visual check of bearing housing seal & external grease")
        self.assertEqual(first["safety_banner"], SAFETY_BANNER)
        self.assertEqual(len(first["differentiates_between"]), 2)
        self.assertTrue(first["cited_case_ids"])
        self.assertFalse(first["requires_supervisor_approval"])
        self.assertFalse(first["requires_loto"])

        # Step 2: After Tier 1 completed (NORMAL), Tier 2 is next (still before Tier 3).
        second = suggest_next_check(
            cases,
            steps_by_case,
            [{"step_order": 1, "tier": 1, "recommended_check": first["check_title"], "technician_result": "NORMAL"}],
        )
        self.assertEqual(second["tier"], 2)
        self.assertEqual(second["step_order"], 2)
        self.assertEqual(second["check_title"], "Measure suction strainer delta-P")
        self.assertIn("CASE-PUMP-001", second["cited_case_ids"])
        self.assertFalse(second["requires_loto"])

        # Step 3: After Tier 1 & Tier 2 are done, Tier 3 locks supervisor approval + LOTO.
        third = suggest_next_check(
            cases,
            steps_by_case,
            [
                {"step_order": 1, "tier": 1, "recommended_check": first["check_title"], "technician_result": "NORMAL"},
                {"step_order": 2, "tier": 2, "recommended_check": second["check_title"], "technician_result": "ABNORMAL"},
            ],
        )
        self.assertEqual(third["tier"], 3)
        self.assertEqual(third["check_title"], "Disassemble impeller casing")
        self.assertTrue(third["requires_supervisor_approval"])
        self.assertTrue(third["requires_loto"])
        self.assertTrue(third["can_proceed_to_resolution"])


if __name__ == "__main__":
    unittest.main()
