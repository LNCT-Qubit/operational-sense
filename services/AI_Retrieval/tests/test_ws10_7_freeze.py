"""Tests for WS-10.7 Gate G3 freeze readiness validator & anti-premature-freeze guards."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from retrieval.ws10_4a_labeling import (
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
)
from retrieval.ws10_5_adjudication import apply_third_reviewer_adjudications, merge_independent_label_sets
from retrieval.ws10_6_runner_adapter import render_sprint4_evaluation_report_markdown, score_benchmark_runs
from retrieval.ws10_7_freeze import (
    FreezeGateError,
    build_g3_freeze_manifest,
    check_g3_readiness,
    main as ws10_7_cli_main,
    verify_g3_freeze_manifest,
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
        self.assertFalse(rep["od09_revision_pinned"])
        joined = "\n".join(rep["blockers"])
        self.assertIn("OD-05", joined)
        self.assertIn("OD-06", joined)
        self.assertIn("OD-07", joined)
        self.assertIn("OD-09", joined)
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
                embedding_model_revision="test-fixture-e5-rev-abc123",
                protocol_status_override="APPROVED",
                timestamp_utc="2026-12-23T12:00:00+00:00",
            )
            m1 = build_g3_freeze_manifest(**kwargs)
            m2 = build_g3_freeze_manifest(**kwargs)
            self.assertEqual(m1["freeze_status"], "G3_FROZEN")
            self.assertEqual(m1["freeze_bundle_sha256"], m2["freeze_bundle_sha256"])
            self.assertEqual(m1["environment"]["embedding_model_revision"], "test-fixture-e5-rev-abc123")
            self.assertIn("labeling_module", m1["artifacts"])
            self.assertIn("adjudication_module", m1["artifacts"])
            self.assertIn("query_bank_audit_module", m1["artifacts"])

            # Custom query_bank_audit_path must be forwarded rather than silently ignored
            custom_qba = td / "custom_qba.py"
            custom_qba.write_text("# custom audit stub\n", encoding="utf-8")
            m_custom = build_g3_freeze_manifest(**{**kwargs, "query_bank_audit_path": custom_qba})
            self.assertEqual(m_custom["artifacts"]["query_bank_audit_module"]["path"], str(custom_qba))

            # Removing model revision pin or using floating/placeholder name must refuse freeze
            with self.assertRaises(FreezeGateError):
                build_g3_freeze_manifest(**{**kwargs, "embedding_model_revision": None})
            with self.assertRaises(FreezeGateError):
                build_g3_freeze_manifest(**{**kwargs, "embedding_model_revision": "main"})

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
            bsql = td / "baseline_fts.sql"
            bsql.write_text("SELECT case_id FROM historical_case;\n", encoding="utf-8")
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
                "--baseline-sql", str(bsql),
                "--model-revision", "test-fixture-e5-rev-abc123",
                "--out", str(manifest_out),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(manifest_out.is_file())
            manifest_data = json.loads(manifest_out.read_text(encoding="utf-8"))
            self.assertEqual(manifest_data["environment"]["primary_mrr_k"], 3)
            self.assertEqual(manifest_data["environment"]["tie_break_rule"], "case_reference")
            self.assertEqual(manifest_data["environment"]["embedding_model_revision"], "test-fixture-e5-rev-abc123")
            self.assertIn("baseline_sql", manifest_data["artifacts"])

    def test_offline_ws10_pipeline_roundtrip_10_4a_to_10_5_to_10_7_freeze_to_10_6(self):
        # End-to-end offline synthetic contract check across WS-10.4a -> 10.5 -> 10.7 -> 10.6
        # (uses temporary fixture labels only; never mutates official repo label files).
        qb = {**json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8")), "approval_status": "APPROVED"}
        cs = {**json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8")), "approval_status": "APPROVED"}
        base_labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))

        by_cls = {}
        for c in cs["eligible_cases"]:
            by_cls.setdefault(c["equipment_class_id"], []).append(c["case_reference"])

        l1 = json.loads(json.dumps(base_labels))
        l2 = json.loads(json.dumps(base_labels))
        l2["labeler_id"] = "Ashi Jain"
        for q1, q2 in zip(l1["queries"], l2["queries"]):
            q2["labeler_id"] = "Ashi Jain"
            if q1["track"] == "ranking":
                pool = by_cls[q1["equipment_class_id"]]
                for item in (q1, q2):
                    item["labeling_status"] = "LABELED"
                    item["human_reviewed"] = True
                    item["label_source"] = "synthetic_fixture_test"
                    item["ambiguity_or_unresolved"] = False
                    item["unresolved_reason"] = None
                    item["partially_relevant_case_references"] = []
                    item["empty_relevance_confirmed"] = False
                    item["relevant_case_references"] = [pool[0]]
                if q1["query_id"] == "EQ-01":
                    q2["relevant_case_references"] = [pool[1]]

        merged = merge_independent_label_sets(l1, l2, query_bank=qb, corpus_snapshot=cs)
        adjudicated = apply_third_reviewer_adjudications(
            merged,
            [{
                "query_id": "EQ-01",
                "third_reviewer_id": "Dr. Reviewer",
                "resolved_relevant_case_references": [by_cls["EQ-PUMP"][0]],
                "empty_relevance_confirmed": False,
                "resolution_reason": "Mechanism match on fixture pump bearing case.",
            }],
            corpus_snapshot=cs,
            query_bank=qb,
        )
        adjudicated["approval_status"] = "APPROVED"

        h_runs, f_runs = [], []
        org_id = cs["evaluation_tenant_id"]
        for q in qb["queries"]:
            qid = q["query_id"]
            cls = q["equipment_class_id"]
            pool = by_cls[cls]
            filters = {"equipment_class_id": cls}
            if q["subsystem_name"] is not None:
                filters["subsystem_id"] = q["subsystem_name"]
            if q["track"] == "ranking":
                h_runs.append({
                    "query_id": qid, "organization_id": org_id, "filters": filters,
                    "eligible_candidate_ids": pool, "ranked_ids": [pool[0], pool[1], pool[2]],
                    "mode": "hybrid", "fallback_used": False,
                })
                f_runs.append({
                    "query_id": qid, "organization_id": org_id, "filters": filters,
                    "eligible_candidate_ids": pool, "ranked_ids": [pool[1], pool[2], pool[0]],
                    "mode": "fts", "fallback_used": False,
                })
            else:
                h_runs.append({
                    "query_id": qid, "organization_id": org_id, "filters": filters,
                    "eligible_candidate_ids": pool, "ranked_ids": [], "returned_rows_meta": [],
                })
                f_runs.append({
                    "query_id": qid, "organization_id": org_id, "filters": filters,
                    "eligible_candidate_ids": pool, "ranked_ids": [], "returned_rows_meta": [],
                })

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            proto, qb_p, cs_p, adj_p, bsql = td / "p.md", td / "qb.json", td / "cs.json", td / "adj.json", td / "fts.sql"
            proto.write_text("# Approved Protocol\nStatus: APPROVED\n", encoding="utf-8")
            qb_p.write_text(json.dumps(qb), encoding="utf-8")
            cs_p.write_text(json.dumps(cs), encoding="utf-8")
            adj_p.write_text(json.dumps(adjudicated), encoding="utf-8")
            bsql.write_text("SELECT 1;\n", encoding="utf-8")

            manifest = build_g3_freeze_manifest(
                protocol_path=proto,
                query_bank_path=qb_p,
                corpus_snapshot_path=cs_p,
                adjudicated_labels_path=adj_p,
                approvals={"OD-05": True, "OD-06": True, "OD-07": True, "OD-17": True},
                shared_ws03_verified=True,
                baseline_sql_locked=True,
                baseline_sql_path=bsql,
                embedding_model_revision="test-fixture-e5-rev-abc123",
                primary_mrr_k=3,
                protocol_status_override="APPROVED",
                timestamp_utc="2026-12-23T12:00:00+00:00",
            )
            self.assertEqual(manifest["freeze_status"], "G3_FROZEN")
            self.assertEqual(manifest["environment"]["primary_mrr_k"], 3)
            self.assertEqual(manifest["environment"]["embedding_model_revision"], "test-fixture-e5-rev-abc123")

            scored = score_benchmark_runs(
                adjudicated, h_runs, f_runs,
                query_bank=qb, corpus_snapshot=cs,
                split_filter="Test", require_adjudicated=True,
            )
            self.assertTrue(scored["ev04_recomputation_verified"])
            self.assertEqual(scored["overall"]["hybrid"]["primary_mrr_k"], 3)
            self.assertAlmostEqual(scored["overall"]["hybrid"]["aggregates"]["primary_mrr"], 1.0)
            self.assertAlmostEqual(scored["overall"]["fts"]["aggregates"]["primary_mrr"], 1.0 / 3.0)
            md = render_sprint4_evaluation_report_markdown(scored)
            self.assertIn("Primary MRR Window:** `MRR@3`", md)
            self.assertIn("evaluated split `Test` (`26` ranking queries:", md)

            # Domain 4 WS-06 violation (REVOKED/REJECTED case in eligible pool) must block G3
            bad_cs = json.loads(cs_p.read_text(encoding="utf-8"))
            bad_cs["eligible_cases"][0]["case_status"] = "REVOKED"
            bad_cs_p = td / "bad_cs.json"
            bad_cs_p.write_text(json.dumps(bad_cs), encoding="utf-8")
            bad_rep = check_g3_readiness(
                protocol_path=proto,
                query_bank_path=qb_p,
                corpus_snapshot_path=bad_cs_p,
                adjudicated_labels_path=adj_p,
                approvals={"OD-05": True, "OD-06": True, "OD-07": True, "OD-17": True},
                shared_ws03_verified=True,
                baseline_sql_locked=True,
                baseline_sql_path=bsql,
                embedding_model_revision="test-fixture-e5-rev-abc123",
                primary_mrr_k=3,
                protocol_status_override="APPROVED",
            )
            self.assertFalse(bad_rep["g3_ready"])
            self.assertIn("Domain 4 WS-06", "\n".join(bad_rep["blockers"]))

    def test_proposed_or_draft_baseline_sql_rejected_and_check_readiness_cli_flags(self):
        qb_orig = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
        cs_orig = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            proto = td / "p.md"
            proto.write_text("# Approved Protocol\nStatus: APPROVED\n", encoding="utf-8")
            qb_p = td / "qb.json"
            qb_p.write_text(json.dumps({**qb_orig, "approval_status": "APPROVED"}), encoding="utf-8")
            cs_p = td / "cs.json"
            cs_p.write_text(json.dumps({**cs_orig, "approval_status": "APPROVED"}), encoding="utf-8")
            adj_p = td / "adj.json"
            adj_p.write_text(json.dumps(_valid_40_query_adjudicated_fixture(qb_orig, cs_orig)), encoding="utf-8")

            draft_sql = td / "proposed.sql"
            draft_sql.write_text("-- STATUS: PROPOSED FOR OD-05 APPROVAL — NOT YET RATIFIED\nSELECT 1;\n", encoding="utf-8")

            rep = check_g3_readiness(
                protocol_path=proto,
                query_bank_path=qb_p,
                corpus_snapshot_path=cs_p,
                adjudicated_labels_path=adj_p,
                approvals={"OD-05": True, "OD-06": True, "OD-07": True, "OD-17": True},
                shared_ws03_verified=True,
                baseline_sql_locked=True,
                baseline_sql_path=draft_sql,
                embedding_model_revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
                protocol_status_override="APPROVED",
            )
            self.assertFalse(rep["g3_ready"])
            self.assertIn("NOT YET RATIFIED", "\n".join(rep["blockers"]))

            # CLI check-readiness accepts incremental flags without mutating defaults
            rc_blocked = ws10_7_cli_main([
                "check-readiness",
                "--model-revision", "614241f622f53c4eeff9890bdc4f31cfecc418b3",
                "--shared-ws03-verified",
            ])
            self.assertEqual(rc_blocked, 1)

            # Frozen manifest is protected against accidental overwrite and verifies hashes cleanly
            frozen_out = td / "immutable_g3.json"
            clean_sql = td / "clean_fts.sql"
            clean_sql.write_text("SELECT case_id FROM historical_case;\n", encoding="utf-8")
            freeze_args = [
                "--protocol", str(proto),
                "--query-bank", str(qb_p),
                "--corpus", str(cs_p),
                "--adjudicated-labels", str(adj_p),
                "--approve-od", "OD-05",
                "--approve-od", "OD-06",
                "--approve-od", "OD-07",
                "--approve-od", "OD-17",
                "--shared-ws03-verified",
                "--baseline-sql-locked",
                "--baseline-sql", str(clean_sql),
                "--model-revision", "614241f622f53c4eeff9890bdc4f31cfecc418b3",
                "--out", str(frozen_out),
            ]
            self.assertEqual(ws10_7_cli_main(["freeze", *freeze_args]), 0)
            # Refuses to overwrite existing G3_FROZEN manifest
            self.assertEqual(ws10_7_cli_main(["freeze", *freeze_args]), 1)
            # verify-manifest passes before tampering
            self.assertEqual(ws10_7_cli_main(["verify-manifest", "--manifest", str(frozen_out)]), 0)

            # Tampering with an underlying frozen artifact fails verification
            clean_sql.write_text("SELECT case_id FROM tampered;\n", encoding="utf-8")
            with self.assertRaises(FreezeGateError):
                verify_g3_freeze_manifest(frozen_out)
            self.assertEqual(ws10_7_cli_main(["verify-manifest", "--manifest", str(frozen_out)]), 1)


if __name__ == "__main__":
    unittest.main()
