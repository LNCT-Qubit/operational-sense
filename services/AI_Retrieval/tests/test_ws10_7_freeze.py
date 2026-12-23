"""Tests for WS-10.7 Gate G3 freeze readiness validator & anti-premature-freeze guards."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from retrieval.ws10_4a_labeling import DEFAULT_CORPUS_SNAPSHOT_PATH, DEFAULT_QUERY_BANK_PATH
from retrieval.ws10_7_freeze import (
    FreezeGateError,
    build_g3_freeze_manifest,
    check_g3_readiness,
    main as ws10_7_cli_main,
)


def _valid_40_query_adjudicated_fixture(qb, cs):
    by_cls = {}
    for c in cs["eligible_cases"]:
        by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])
    queries = []
    for q in qb["queries"]:
        if q["track"] == "behavior":
            queries.append({
                "query_id": q["query_id"],
                "track": "behavior",
                "adjudication_status": "BEHAVIOR_NON_RANKING",
                "relevant_case_references": [],
            })
        else:
            queries.append({
                "query_id": q["query_id"],
                "track": "ranking",
                "adjudication_status": "AGREED",
                "relevant_case_references": [by_cls[q["equipment_class_id"]][0]],
                "empty_relevance_confirmed": False,
            })
    return {
        "artifact_type": "ws10_5_adjudicated_labels",
        "approval_status": "APPROVED",
        "ready_for_g3_freeze": True,
        "first_labeler": "Ujjwal Pandey",
        "second_labeler": "Ashi Jain",
        "query_bank_sha256": qb["query_bank_sha256"],
        "corpus_snapshot_sha256": cs["corpus_snapshot_sha256"],
        "queries": queries,
    }


class WS107FreezeTests(unittest.TestCase):
    def test_current_repository_is_honestly_blocked_from_g3_freeze(self):
        rep = check_g3_readiness()
        self.assertFalse(rep["g3_ready"])
        joined = "\n".join(rep["blockers"])
        self.assertIn("OD-05", joined)
        self.assertIn("OD-06", joined)
        self.assertIn("OD-07", joined)
        self.assertIn("OD-17", joined)
        self.assertIn("WS-03", joined)
        self.assertIn("WS-10.5", joined)
        self.assertGreaterEqual(len(rep["environment"]["ordered_migrations"]), 18)

        with self.assertRaises(FreezeGateError):
            build_g3_freeze_manifest()

    def test_fully_approved_and_adjudicated_temp_fixture_produces_deterministic_manifest(self):
        qb_orig = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
        cs_orig = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            proto = td / "protocol.md"
            proto.write_text("# Approved Protocol\nStatus: APPROVED\n", encoding="utf-8")

            qb = {**qb_orig, "approval_status": "APPROVED"}
            qb_path = td / "query_bank.json"
            qb_path.write_text(json.dumps(qb), encoding="utf-8")

            cs = {**cs_orig, "approval_status": "APPROVED"}
            cs_path = td / "corpus.json"
            cs_path.write_text(json.dumps(cs), encoding="utf-8")

            adj = _valid_40_query_adjudicated_fixture(qb, cs)
            adj_path = td / "adjudicated.json"
            adj_path.write_text(json.dumps(adj), encoding="utf-8")

            kwargs = dict(
                protocol_path=proto,
                query_bank_path=qb_path,
                corpus_snapshot_path=cs_path,
                adjudicated_labels_path=adj_path,
                approvals={"OD-05": True, "OD-06": True, "OD-07": True, "OD-17": True},
                shared_ws03_verified=True,
                baseline_sql_locked=True,
                protocol_status_override="APPROVED",
                timestamp_utc="2026-12-23T12:00:00+00:00",
            )
            m1 = build_g3_freeze_manifest(**kwargs)
            m2 = build_g3_freeze_manifest(**kwargs)
            self.assertEqual(m1["freeze_status"], "G3_FROZEN")
            self.assertEqual(m1["freeze_bundle_sha256"], m2["freeze_bundle_sha256"])
            self.assertIn("labeling_module", m1["artifacts"])
            self.assertIn("adjudication_module", m1["artifacts"])
            self.assertIn("query_bank_audit_module", m1["artifacts"])

            # Removing a single approval must refuse freeze
            with self.assertRaises(FreezeGateError):
                build_g3_freeze_manifest(**{**kwargs, "approvals": {"OD-05": True, "OD-06": False, "OD-07": True, "OD-17": True}})

            # Forged ready_for_g3_freeze=True with empty queries list must refuse freeze
            forged = {**adj, "queries": []}
            forged_path = td / "forged.json"
            forged_path.write_text(json.dumps(forged), encoding="utf-8")
            with self.assertRaises(FreezeGateError):
                build_g3_freeze_manifest(**{**kwargs, "adjudicated_labels_path": forged_path})

            # CLI check-readiness & freeze fail closed on unapproved repo, and freeze CLI writes temp fixture
            self.assertEqual(ws10_7_cli_main(["check-readiness"]), 1)
            refused_out = td / "refused.json"
            self.assertEqual(ws10_7_cli_main(["freeze", "--out", str(refused_out)]), 1)
            self.assertFalse(refused_out.exists())

            manifest_out = td / "frozen_manifest.json"
            rc = ws10_7_cli_main([
                "freeze",
                "--protocol", str(proto),
                "--query-bank", str(qb_path),
                "--corpus", str(cs_path),
                "--adjudicated-labels", str(adj_path),
                "--approve-od", "OD-05",
                "--approve-od", "OD-06",
                "--approve-od", "OD-07",
                "--approve-od", "OD-17",
                "--shared-ws03-verified",
                "--baseline-sql-locked",
                "--out", str(manifest_out),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(manifest_out.is_file())


if __name__ == "__main__":
    unittest.main()
