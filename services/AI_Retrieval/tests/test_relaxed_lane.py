import unittest

from services.AI_Retrieval.retrieval.relaxed_lane import decide_relaxed_lane


class TestRelaxedLane(unittest.TestCase):

    def test_enabled_when_strict_count_is_zero(self):
        result = decide_relaxed_lane(0)
        self.assertTrue(result.enabled)

    def test_enabled_when_strict_count_is_one(self):
        result = decide_relaxed_lane(1)
        self.assertTrue(result.enabled)

    def test_enabled_when_strict_count_is_two(self):
        result = decide_relaxed_lane(2)
        self.assertTrue(result.enabled)

    def test_disabled_when_three_strict_results_exist(self):
        result = decide_relaxed_lane(3)
        self.assertFalse(result.enabled)

    def test_relaxed_results_are_informational_only(self):
        result = decide_relaxed_lane(1)
        self.assertTrue(result.informational_only)

    def test_relaxed_results_are_not_counted_as_strict(self):
        result = decide_relaxed_lane(1)
        self.assertFalse(result.counted_as_strict)

    def test_missing_equipment_requires_background_only(self):
        result = decide_relaxed_lane(1, equipment_present=False)
        self.assertTrue(result.background_only)
        self.assertTrue(result.warning_required)

    def test_missing_subsystem_requires_warning(self):
        result = decide_relaxed_lane(1, subsystem_present=False)
        self.assertTrue(result.warning_required)

    def test_different_tenant_disables_relaxed_lane(self):
        result = decide_relaxed_lane(1, same_tenant=False)
        self.assertFalse(result.enabled)

    def test_unverified_case_disables_relaxed_lane(self):
        result = decide_relaxed_lane(1, verified=False)
        self.assertFalse(result.enabled)

    def test_revoked_case_disables_relaxed_lane(self):
        result = decide_relaxed_lane(1, revoked=True)
        self.assertFalse(result.enabled)

    def test_weak_match_requires_warning(self):
        result = decide_relaxed_lane(1, weak_match=True)
        self.assertTrue(result.warning_required)

    def test_model_mismatch_requires_warning(self):
        result = decide_relaxed_lane(1, model_mismatch=True)
        self.assertTrue(result.warning_required)

    def test_missing_model_requires_warning(self):
        result = decide_relaxed_lane(1, model_missing=True)
        self.assertTrue(result.warning_required)

    def test_invalid_strict_count_raises_error(self):
        with self.assertRaises(ValueError):
            decide_relaxed_lane(4)


if __name__ == "__main__":
    unittest.main()