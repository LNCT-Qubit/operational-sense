"""Unit tests for the offline A4 reproducible demo runner."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tests.fixtures.a4.run_a4_demo import FixtureDemoError, main, run_demo


class A4DemoRunnerTests(unittest.TestCase):
    def test_run_demo_returns_expected_scenarios_and_queries(self) -> None:
        report = run_demo()
        self.assertIn("SYNTHETIC / TEST-ONLY", report["notice"])
        self.assertEqual(report["top_k"], 3)

        strict = report["strict_scenarios"]
        # 5 cardinality scenarios + 1 tie-break + 3 exclusion spot-checks = 9
        self.assertEqual(len(strict), 9)
        self.assertEqual([len(s["results"]) for s in strict[:6]], [0, 1, 2, 3, 3, 3])
        self.assertEqual(strict[0]["status"], "NO_RESULTS")
        self.assertEqual(strict[5]["a2_rank_check"], ["A4-TIE-001", "A4-TIE-002", "A4-TIE-003"])
        for ex in strict[6:]:
            self.assertEqual([r["case_reference"] for r in ex["results"]], ["A4-BASE-001", "A4-BASE-002"])

        queries = report["demo_queries"]
        self.assertEqual(len(queries), 6)
        for q in queries:
            self.assertEqual(q["strict_status"], "NO_RESULTS")
            self.assertEqual(q["strict_eligible_count"], 0)
            self.assertEqual(q["demo_mode_status"], "OK")
            self.assertLessEqual(len(q["demo_results_unverified"]), 3)
            self.assertTrue(all(r["details_withheld"] for r in q["demo_results_unverified"]))

    def test_main_human_and_json_cli_succeed(self) -> None:
        buf_human = io.StringIO()
        with contextlib.redirect_stdout(buf_human):
            rc_human = main([])
        self.assertEqual(rc_human, 0)
        self.assertIn("CARD-0 (Zero eligible)", buf_human.getvalue())
        self.assertIn("A4-DQ-PUMP-01", buf_human.getvalue())

        buf_json = io.StringIO()
        with contextlib.redirect_stdout(buf_json):
            rc_json = main(["--json"])
        self.assertEqual(rc_json, 0)
        parsed = json.loads(buf_json.getvalue())
        self.assertEqual(len(parsed["strict_scenarios"]), 9)
        self.assertEqual(len(parsed["demo_queries"]), 6)

    def test_missing_or_invalid_fixture_fails_with_nonzero_exit(self) -> None:
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc_missing = main(["--demo-queries", "nonexistent_a4_queries.json"])
        self.assertEqual(rc_missing, 2)
        self.assertIn("ERROR: Missing A4 demo queries file", err_buf.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad_strict.json"
            bad_path.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(FixtureDemoError):
                run_demo(strict_path=bad_path)

            err_buf2 = io.StringIO()
            with contextlib.redirect_stderr(err_buf2):
                rc_bad = main(["--strict-fixtures", str(bad_path)])
            self.assertEqual(rc_bad, 2)
            self.assertIn("ERROR: Invalid JSON", err_buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
