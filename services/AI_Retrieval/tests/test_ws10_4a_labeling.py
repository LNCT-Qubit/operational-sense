"""Tests for Sprint 4 WS-10.4a blind labeling workflow, validation, and anti-contamination guards."""
from __future__ import annotations

import copy
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from retrieval.ws10_4a_labeling import (
    DEFAULT_BLIND_CSV_PATH,
    DEFAULT_BLIND_SHEET_PATH,
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
    LabelingValidationError,
    apply_review_judgments_to_dataset,
    build_provisional_labeling_dataset,
    compare_locked_human_vs_sealed_ai,
    extract_blind_corpus_from_seed_sql,
    extract_query_bank_from_ws10_3,
    main as ws10_4a_cli_main,
    parse_blind_review_csv,
    parse_blind_review_sheet,
    render_blind_review_csv,
    render_blind_review_sheet_markdown,
    render_completed_labels_csv,
    render_post_lock_ai_comparison_markdown,
    to_scoring_relevant_map,
    validate_corpus_snapshot,
    validate_labeling_dataset,
)


def _load_committed_artifacts():
    corpus = json.loads(DEFAULT_CORPUS_SNAPSHOT_PATH.read_text(encoding="utf-8"))
    qbank = json.loads(DEFAULT_QUERY_BANK_PATH.read_text(encoding="utf-8"))
    labels = json.loads(DEFAULT_LABELS_PATH.read_text(encoding="utf-8"))
    return corpus, qbank, labels


def _make_complete_human_reviewed_copy(labels, corpus):
    """Build a synthetic test fixture simulating Ujjwal completing human review (in-memory only)."""
    completed = copy.deepcopy(labels)
    by_class = {}
    for case in corpus["eligible_cases"]:
        by_class.setdefault(case["equipment_class_id"], []).append(case["case_reference"])

    for q in completed["queries"]:
        if q["track"] == "ranking":
            q["labeling_status"] = "LABELED"
            q["human_reviewed"] = True
            q["label_source"] = "test_simulated_human_review"
            q["ambiguity_or_unresolved"] = False
            q["unresolved_reason"] = None
            # Assign first eligible case of same class, or explicit empty R(q) for EQ-32 to exercise both.
            q["partially_relevant_case_references"] = []
            if q["query_id"] == "EQ-32":
                q["relevant_case_references"] = []
                q["empty_relevance_confirmed"] = True
            else:
                q["relevant_case_references"] = [by_class[q["equipment_class_id"]][0]]
                q["empty_relevance_confirmed"] = False
        else:
            q["labeling_status"] = "BEHAVIOR_CONFIRMED_NON_RANKING"
            q["human_reviewed"] = True
    return completed


class WS104aExtractionAndArtifactTests(unittest.TestCase):
    def test_seed_extraction_produces_57_eligible_demo_org_cases_and_excludes_15_plant_b_and_8_quarantined(self):
        corpus = extract_blind_corpus_from_seed_sql()
        self.assertEqual(corpus["counts"]["total_seed_cases"], 80)
        self.assertEqual(corpus["counts"]["eligible_demo_org_cases"], 57)
        self.assertEqual(corpus["counts"]["excluded_quarantined_demo_org_cases"], 8)
        self.assertEqual(corpus["counts"]["excluded_other_tenant_plant_b_cases"], 15)
        self.assertEqual(corpus["schema_caveats"]["confirmed_cause_populated_count"], 0)
        # Ensure quarantined & Plant B cases are strictly outside eligible_case_references
        elig = set(corpus["eligible_case_references"])
        self.assertNotIn("CASE-PUMP-016", elig)
        self.assertNotIn("CASE-MOT-027", elig)
        self.assertNotIn("CASE-COMP-022", elig)
        self.assertNotIn("CASE-PUMP-002", elig)

    def test_query_bank_extraction_produces_eq01_through_eq40(self):
        qbank = extract_query_bank_from_ws10_3()
        self.assertEqual(qbank["counts"]["total"], 40)
        self.assertEqual(qbank["counts"]["ranking"], 32)
        self.assertEqual(qbank["counts"]["behavior"], 8)
        self.assertEqual(qbank["counts"]["dev"], 8)
        self.assertEqual(qbank["counts"]["test"], 32)
        self.assertEqual(qbank["counts"]["omitted_subsystem"], 7)
        eq37 = next(q for q in qbank["queries"] if q["query_id"] == "EQ-37")
        self.assertEqual(eq37["query_category"], "Out-of-Domain (No Evidence)")

    def test_committed_artifacts_match_sources_and_pass_provisional_validation(self):
        corpus, qbank, labels = _load_committed_artifacts()
        live_corpus = extract_blind_corpus_from_seed_sql()
        live_qbank = extract_query_bank_from_ws10_3()
        self.assertEqual(corpus["corpus_snapshot_sha256"], live_corpus["corpus_snapshot_sha256"])
        self.assertEqual(qbank["query_bank_sha256"], live_qbank["query_bank_sha256"])

        self.assertEqual(labels["approval_status"], "PROVISIONAL_DRAFT_NOT_FROZEN")
        self.assertNotEqual(labels["data_status"], "adjudicated_gold")
        self.assertFalse(labels["shared_ws03_db_verified"])

        res = validate_labeling_dataset(
            labels,
            query_bank=qbank,
            corpus_snapshot=corpus,
            require_all_ranking_labeled=False,
        )
        self.assertTrue(res["valid"])
        self.assertTrue(res["ready_for_ws10_5_adjudication"])
        self.assertEqual(res["counts"]["total_queries"], 40)
        self.assertEqual(res["counts"]["ranking_labeled"], 32)
        self.assertEqual(res["counts"]["ranking_pending_human_review"], 0)
        self.assertEqual(res["counts"]["ranking_unresolved_ambiguous"], 0)
        self.assertEqual(res["counts"]["behavior_non_ranking"], 8)

        res_complete = validate_labeling_dataset(
            labels,
            query_bank=qbank,
            corpus_snapshot=corpus,
            require_all_ranking_labeled=True,
        )
        self.assertTrue(res_complete["valid"])
        self.assertTrue(res_complete["ready_for_ws10_5_adjudication"])

        fresh_provisional = build_provisional_labeling_dataset(qbank, corpus)
        fresh_res = validate_labeling_dataset(
            fresh_provisional,
            query_bank=qbank,
            corpus_snapshot=corpus,
            require_all_ranking_labeled=False,
        )
        self.assertTrue(fresh_res["valid"])
        self.assertFalse(fresh_res["ready_for_ws10_5_adjudication"])
        self.assertEqual(fresh_res["counts"]["ranking_pending_human_review"], 32)

    def test_simulated_complete_40_query_dataset_passes_require_complete_and_scoring_export(self):
        corpus, qbank, labels = _load_committed_artifacts()
        completed = _make_complete_human_reviewed_copy(labels, corpus)
        res = validate_labeling_dataset(
            completed,
            query_bank=qbank,
            corpus_snapshot=corpus,
            require_all_ranking_labeled=True,
        )
        self.assertTrue(res["valid"])
        self.assertTrue(res["ready_for_ws10_5_adjudication"])
        self.assertEqual(res["counts"]["ranking_labeled"], 32)

        rel_map = to_scoring_relevant_map(completed, query_bank=qbank, corpus_snapshot=corpus)
        self.assertEqual(len(rel_map), 32)
        self.assertEqual(rel_map["EQ-32"], [])
        self.assertNotIn("EQ-33", rel_map)
        self.assertNotIn("EQ-40", rel_map)


class WS104aValidationFailureTests(unittest.TestCase):
    def setUp(self):
        self.corpus, self.qbank, self.labels = _load_committed_artifacts()

    def test_missing_query_fails(self):
        bad = copy.deepcopy(self.labels)
        bad["queries"] = [q for q in bad["queries"] if q["query_id"] != "EQ-12"]
        with self.assertRaises(LabelingValidationError) as ctx:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("Missing required query IDs: EQ-12", str(ctx.exception))

    def test_duplicate_query_id_fails(self):
        bad = copy.deepcopy(self.labels)
        bad["queries"].append(copy.deepcopy(bad["queries"][0]))
        with self.assertRaises(LabelingValidationError) as ctx:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("Duplicate query_id 'EQ-01'", str(ctx.exception))

    def test_unknown_query_id_fails(self):
        bad = copy.deepcopy(self.labels)
        extra = copy.deepcopy(bad["queries"][0])
        extra["query_id"] = "EQ-99"
        bad["queries"].append(extra)
        with self.assertRaises(LabelingValidationError) as ctx:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("Unknown query_id 'EQ-99'", str(ctx.exception))

    def test_unknown_case_id_fails(self):
        bad = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        bad["queries"][0]["relevant_case_references"] = ["CASE-PUMP-999"]
        with self.assertRaises(LabelingValidationError) as ctx:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("unknown case reference 'CASE-PUMP-999'", str(ctx.exception))

    def test_ineligible_quarantined_and_cross_tenant_case_ids_fail(self):
        # Quarantined SUBMITTED Demo Org case
        bad_q = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        bad_q["queries"][0]["relevant_case_references"] = ["CASE-PUMP-016"]
        with self.assertRaises(LabelingValidationError) as ctx1:
            validate_labeling_dataset(bad_q, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("ineligible case reference 'CASE-PUMP-016'", str(ctx1.exception))
        self.assertIn("SUBMITTED", str(ctx1.exception))

        # Other-tenant Utility Plant B case
        bad_b = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        bad_b["queries"][0]["relevant_case_references"] = ["CASE-PUMP-002"]
        with self.assertRaises(LabelingValidationError) as ctx2:
            validate_labeling_dataset(bad_b, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("ineligible case reference 'CASE-PUMP-002'", str(ctx2.exception))
        self.assertIn("Utility Plant B", str(ctx2.exception))

    def test_duplicate_relevant_case_reference_and_partial_overlap_fail(self):
        bad = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        bad["queries"][0]["relevant_case_references"] = ["CASE-PUMP-001", "CASE-PUMP-001"]
        with self.assertRaises(LabelingValidationError) as ctx1:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("duplicate relevant case reference 'CASE-PUMP-001'", str(ctx1.exception))

        bad2 = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        bad2["queries"][0]["relevant_case_references"] = ["CASE-PUMP-001"]
        bad2["queries"][0]["partially_relevant_case_references"] = ["CASE-PUMP-001"]
        with self.assertRaises(LabelingValidationError) as ctx2:
            validate_labeling_dataset(bad2, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("cannot be in both relevant and partially_relevant sets", str(ctx2.exception))

    def test_empty_r_q_requires_explicit_confirmation_and_list_type(self):
        bad = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        bad["queries"][0]["relevant_case_references"] = []
        bad["queries"][0]["empty_relevance_confirmed"] = False
        with self.assertRaises(LabelingValidationError) as ctx1:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("empty_relevance_confirmed=True", str(ctx1.exception))

        bad["queries"][0]["relevant_case_references"] = None
        with self.assertRaises(LabelingValidationError) as ctx2:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("must be a list", str(ctx2.exception))

    def test_ambiguous_or_non_human_labeled_states_are_enforced(self):
        # UNRESOLVED_AMBIGUOUS requires ambiguity_or_unresolved=True and blocks require_all_ranking_labeled=True
        amb = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        amb["queries"][0]["labeling_status"] = "UNRESOLVED_AMBIGUOUS"
        amb["queries"][0]["relevant_case_references"] = []
        amb["queries"][0]["ambiguity_or_unresolved"] = True
        amb["queries"][0]["unresolved_reason"] = "Insufficient evidence to distinguish between two modes."
        res = validate_labeling_dataset(amb, query_bank=self.qbank, corpus_snapshot=self.corpus, require_all_ranking_labeled=False)
        self.assertFalse(res["ready_for_ws10_5_adjudication"])

        with self.assertRaises(LabelingValidationError) as ctx1:
            validate_labeling_dataset(amb, query_bank=self.qbank, corpus_snapshot=self.corpus, require_all_ranking_labeled=True)
        self.assertIn("UNRESOLVED_AMBIGUOUS", str(ctx1.exception))

        # Model-only label masquerading as human-reviewed LABELED must fail
        fake_human = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        fake_human["queries"][0]["human_reviewed"] = False
        with self.assertRaises(LabelingValidationError) as ctx2:
            validate_labeling_dataset(fake_human, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("human_reviewed=True", str(ctx2.exception))

    def test_behavior_query_non_ranking_semantics_enforced(self):
        bad = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        eq33 = next(q for q in bad["queries"] if q["query_id"] == "EQ-33")
        eq33["relevant_case_references"] = ["CASE-PUMP-001"]
        with self.assertRaises(LabelingValidationError) as ctx1:
            validate_labeling_dataset(bad, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("behavior query must have empty relevant_case_references=[]", str(ctx1.exception))

        bad2 = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        eq33_2 = next(q for q in bad2["queries"] if q["query_id"] == "EQ-33")
        eq33_2["labeling_status"] = "LABELED"
        with self.assertRaises(LabelingValidationError) as ctx2:
            validate_labeling_dataset(bad2, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("behavior query cannot use ranking status", str(ctx2.exception))

        # Empty R(q)=[] on behavior query without explicit expected_strict_result_rule must fail
        bad3 = copy.deepcopy(self.labels)
        eq36 = next(q for q in bad3["queries"] if q["query_id"] == "EQ-36")
        eq36["behavior_expectation"]["expected_strict_result_rule"] = ""
        with self.assertRaises(LabelingValidationError) as ctx3:
            validate_labeling_dataset(bad3, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("expected_strict_result_rule", str(ctx3.exception))

        # BEHAVIOR_CONFIRMED_NON_RANKING without human_reviewed=True must fail
        bad4 = copy.deepcopy(self.labels)
        eq36_4 = next(q for q in bad4["queries"] if q["query_id"] == "EQ-36")
        eq36_4["labeling_status"] = "BEHAVIOR_CONFIRMED_NON_RANKING"
        eq36_4["human_reviewed"] = False
        with self.assertRaises(LabelingValidationError) as ctx4:
            validate_labeling_dataset(bad4, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("human_reviewed=True", str(ctx4.exception))

    def test_wrong_corpus_snapshot_and_wrong_query_bank_version_fail(self):
        bad_corpus = copy.deepcopy(self.labels)
        bad_corpus["corpus_snapshot_sha256"] = "0" * 64
        with self.assertRaises(LabelingValidationError) as ctx1:
            validate_labeling_dataset(bad_corpus, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("corpus_snapshot_sha256 mismatch", str(ctx1.exception))

        bad_qbank = copy.deepcopy(self.labels)
        bad_qbank["query_bank_version"] = "WS-10.3_v0.0.0-old"
        bad_qbank["queries"][0]["query_text"] = "silently modified query text"
        with self.assertRaises(LabelingValidationError) as ctx2:
            validate_labeling_dataset(bad_qbank, query_bank=self.qbank, corpus_snapshot=self.corpus)
        msg = str(ctx2.exception)
        self.assertIn("query_bank_version mismatch", msg)
        self.assertIn("query_text does not match WS-10.3 query bank", msg)

    def test_forbidden_retrieval_output_or_seeded_ids_rejected_in_validation_and_builder(self):
        for bad_key in ("expected_case_references", "expected_case_ids", "hybrid_top3", "fts_top3", "similarity", "ranked_ids"):
            bad_labels = copy.deepcopy(self.labels)
            bad_labels["queries"][0][bad_key] = ["CASE-PUMP-001"]
            with self.assertRaises(LabelingValidationError) as ctx:
                validate_labeling_dataset(bad_labels, query_bank=self.qbank, corpus_snapshot=self.corpus)
            self.assertIn("contamination", str(ctx.exception).lower())

        contaminated_qbank = copy.deepcopy(self.qbank)
        contaminated_qbank["queries"][0]["expected_case_references"] = "CASE-PUMP-001"
        with self.assertRaises(LabelingValidationError):
            build_provisional_labeling_dataset(contaminated_qbank, self.corpus)

        # Model/AI-derived label_source cannot masquerade as human-reviewed LABELED
        fake_src = _make_complete_human_reviewed_copy(self.labels, self.corpus)
        fake_src["queries"][0]["label_source"] = "model_generated_labels"
        with self.assertRaises(LabelingValidationError) as ctx_src:
            validate_labeling_dataset(fake_src, query_bank=self.qbank, corpus_snapshot=self.corpus)
        self.assertIn("invalid human label_source", str(ctx_src.exception))


class WS104aReviewSheetTransferTests(unittest.TestCase):
    def setUp(self):
        self.corpus, self.qbank, self.labels = _load_committed_artifacts()
        self.sheet_md = DEFAULT_BLIND_SHEET_PATH.read_text(encoding="utf-8")

    def _replace_judgment(self, md: str, qid: str, new_block: str) -> str:
        import re
        pattern = re.compile(
            rf"<!--\s*WS10_4A_JUDGMENT_START\s+{qid}\s*-->.*?<!--\s*WS10_4A_JUDGMENT_END\s+{qid}\s*-->",
            re.S,
        )
        replaced, count = pattern.subn(
            f"<!-- WS10_4A_JUDGMENT_START {qid} -->\n{new_block}\n<!-- WS10_4A_JUDGMENT_END {qid} -->",
            md,
        )
        self.assertEqual(count, 1)
        return replaced

    def test_committed_blind_review_sheet_presents_all_32_ranking_queries_and_parses_cleanly(self):
        # Verify sheet contains sanitized queries, inline case fields, and zero forbidden outputs/IDs
        self.assertIn("Technician Symptom & Structured Summary", self.sheet_md)
        self.assertIn("Primary Suspected Cause (`confirmed_cause=NULL`)", self.sheet_md)
        self.assertIn("Differential Diagnosis & Outcome", self.sheet_md)
        self.assertNotIn("expected_case_ids", self.sheet_md)
        self.assertNotIn("hybrid_top3", self.sheet_md)
        for excl in self.corpus["excluded_quarantined_demo_org"]:
            self.assertNotIn(excl, self.sheet_md)

        judgments = parse_blind_review_sheet(
            self.sheet_md,
            expected_query_bank_sha256=self.qbank["query_bank_sha256"],
            expected_corpus_snapshot_sha256=self.corpus["corpus_snapshot_sha256"],
        )
        self.assertEqual(len(judgments), 32)
        self.assertTrue(
            all(
                j["decision"] in {"RELEVANT", "EMPTY_RELEVANT", "UNRESOLVED"}
                and j["human_reviewed"] is True
                and bool(j["reason"])
                for j in judgments.values()
            )
        )

        fresh_md = render_blind_review_sheet_markdown(self.qbank, self.corpus)
        fresh_judgments = parse_blind_review_sheet(
            fresh_md,
            expected_query_bank_sha256=self.qbank["query_bank_sha256"],
            expected_corpus_snapshot_sha256=self.corpus["corpus_snapshot_sha256"],
        )
        self.assertEqual(len(fresh_judgments), 32)
        self.assertTrue(all(j["decision"] == "PENDING" and not j["human_reviewed"] for j in fresh_judgments.values()))

    def test_transfer_relevant_empty_and_unresolved_preserves_unrelated_data_and_provenance(self):
        fresh_sheet_md = render_blind_review_sheet_markdown(self.qbank, self.corpus)
        md = self._replace_judgment(
            fresh_sheet_md,
            "EQ-01",
            "- **Decision:** `RELEVANT`\n"
            "- **Relevant Cases (R(q)):** `[CASE-PUMP-001]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[CASE-PUMP-009]`\n"
            "- **Reason / Evidence Note:** `Test fixture: drive-end bearing noise/heat with normal flow.`\n"
            "- **Reviewer Attestation (human_reviewed):** `true`",
        )
        md = self._replace_judgment(
            md,
            "EQ-02",
            "- **Decision:** `EMPTY_RELEVANT`\n"
            "- **Relevant Cases (R(q)):** `[]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[]`\n"
            "- **Reason / Evidence Note:** `Test fixture: intentionally testing explicit empty R(q).`\n"
            "- **Reviewer Attestation (human_reviewed):** `true`",
        )
        md = self._replace_judgment(
            md,
            "EQ-03",
            "- **Decision:** `UNRESOLVED`\n"
            "- **Relevant Cases (R(q)):** `[]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[CASE-PUMP-006]`\n"
            "- **Reason / Evidence Note:** `Test fixture: ambiguous without flush line inspection.`\n"
            "- **Reviewer Attestation (human_reviewed):** `true`",
        )
        judgments = parse_blind_review_sheet(
            md,
            expected_query_bank_sha256=self.qbank["query_bank_sha256"],
            expected_corpus_snapshot_sha256=self.corpus["corpus_snapshot_sha256"],
        )
        base_labels = build_provisional_labeling_dataset(self.qbank, self.corpus)
        base_labels["queries"][3]["custom_note_preserved"] = "keep-me"

        updated, summary = apply_review_judgments_to_dataset(
            base_labels,
            judgments,
            query_bank=self.qbank,
            corpus_snapshot=self.corpus,
            timestamp_utc="2026-12-23T10:00:00+00:00",
        )
        self.assertEqual(summary["transferred_query_ids"], ["EQ-01", "EQ-02", "EQ-03"])
        self.assertEqual(summary["unchanged_pending_count"], 29)
        self.assertFalse(summary["validation"]["ready_for_ws10_5_adjudication"])

        # Unrelated metadata, custom notes, and behavior queries remain preserved
        self.assertEqual(updated["approval_status"], "PROVISIONAL_DRAFT_NOT_FROZEN")
        self.assertEqual(updated["queries"][3]["custom_note_preserved"], "keep-me")
        self.assertEqual(updated["queries"][32]["labeling_status"], "PROVISIONAL_BEHAVIOR_NON_RANKING")

        q1 = updated["queries"][0]
        self.assertEqual(q1["labeling_status"], "LABELED")
        self.assertTrue(q1["human_reviewed"])
        self.assertEqual(q1["label_source"], "ujjwal_blind_human_review")
        self.assertEqual(q1["relevant_case_references"], ["CASE-PUMP-001"])
        self.assertEqual(q1["partially_relevant_case_references"], ["CASE-PUMP-009"])
        self.assertEqual(q1["reviewed_at_utc"], "2026-12-23T10:00:00+00:00")

        q2 = updated["queries"][1]
        self.assertEqual(q2["labeling_status"], "LABELED")
        self.assertTrue(q2["human_reviewed"])
        self.assertTrue(q2["empty_relevance_confirmed"])
        self.assertEqual(q2["relevant_case_references"], [])

        q3 = updated["queries"][2]
        self.assertEqual(q3["labeling_status"], "UNRESOLVED_AMBIGUOUS")
        self.assertTrue(q3["human_reviewed"])
        self.assertTrue(q3["ambiguity_or_unresolved"])
        self.assertEqual(q3["relevant_case_references"], [])

        # Refuses accidental downgrade back to PENDING without allow_reset_labeled=True
        pending_judgments = parse_blind_review_sheet(fresh_sheet_md)
        with self.assertRaises(LabelingValidationError) as ctx_reset:
            apply_review_judgments_to_dataset(
                updated,
                pending_judgments,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
            )
        self.assertIn("allow-reset", str(ctx_reset.exception))

        # Incomplete dataset remains rejected by require_all_ranking_labeled=True
        with self.assertRaises(LabelingValidationError):
            validate_labeling_dataset(
                updated,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
                require_all_ranking_labeled=True,
            )

    def test_invalid_review_decisions_unattested_or_missing_blocks_rejected(self):
        # Invalid decision token
        bad_dec = self._replace_judgment(
            self.sheet_md,
            "EQ-01",
            "- **Decision:** `AUTO_LABEL`\n"
            "- **Relevant Cases (R(q)):** `[CASE-PUMP-001]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[]`\n"
            "- **Reason / Evidence Note:** `Test`\n"
            "- **Reviewer Attestation (human_reviewed):** `true`",
        )
        with self.assertRaises(LabelingValidationError) as ctx1:
            parse_blind_review_sheet(bad_dec)
        self.assertIn("invalid Decision", str(ctx1.exception))

        # RELEVANT without Reviewer Attestation=true
        unattested = self._replace_judgment(
            self.sheet_md,
            "EQ-01",
            "- **Decision:** `RELEVANT`\n"
            "- **Relevant Cases (R(q)):** `[CASE-PUMP-001]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[]`\n"
            "- **Reason / Evidence Note:** `Test`\n"
            "- **Reviewer Attestation (human_reviewed):** `false`",
        )
        with self.assertRaises(LabelingValidationError) as ctx2:
            parse_blind_review_sheet(unattested)
        self.assertIn("Reviewer Attestation", str(ctx2.exception))

        # Missing query block in review sheet
        missing_block = self.sheet_md.replace("WS10_4A_JUDGMENT_START EQ-32", "WS10_4A_JUDGMENT_REMOVED EQ-32")
        with self.assertRaises(LabelingValidationError) as ctx3:
            parse_blind_review_sheet(missing_block)
        self.assertIn("missing judgment blocks for: EQ-32", str(ctx3.exception))

        # Ineligible case ID fails during transfer before touching dataset
        bad_inelig = self._replace_judgment(
            self.sheet_md,
            "EQ-01",
            "- **Decision:** `RELEVANT`\n"
            "- **Relevant Cases (R(q)):** `[CASE-PUMP-016]`\n"
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[]`\n"
            "- **Reason / Evidence Note:** `Attempted quarantined case`\n"
            "- **Reviewer Attestation (human_reviewed):** `true`",
        )
        judgments = parse_blind_review_sheet(bad_inelig)
        with self.assertRaises(LabelingValidationError) as ctx4:
            apply_review_judgments_to_dataset(
                self.labels,
                judgments,
                query_bank=self.qbank,
                corpus_snapshot=self.corpus,
            )
        self.assertIn("ineligible case reference 'CASE-PUMP-016'", str(ctx4.exception))

    def test_cli_import_review_dry_run_on_unreviewed_sheet_succeeds_with_zero_transfers(self):
        rc = ws10_4a_cli_main(["import-review", "--dry-run"])
        self.assertEqual(rc, 0)

    def test_domain4_ws06_corpus_snapshot_validation_and_lifecycle_exclusions(self):
        summary = validate_corpus_snapshot(self.corpus, require_domain4_metadata=True)
        self.assertTrue(summary["valid_snapshot"])
        self.assertEqual(summary["eligible_count"], 57)
        self.assertEqual(len(self.corpus["case_provenance_index"]), 57)
        self.assertEqual(set(self.corpus["eligibility_criteria"]["excluded_lifecycle_statuses"]), {"DRAFT", "SUBMITTED", "UNDER_REVIEW", "REJECTED", "REVOKED"})

        for bad_status in ("REJECTED", "REVOKED", "SUBMITTED", "DRAFT"):
            bad = copy.deepcopy(self.corpus)
            bad["eligible_cases"][0]["case_status"] = bad_status
            with self.assertRaises(LabelingValidationError):
                validate_corpus_snapshot(bad, require_domain4_metadata=True)

    def test_blind_csv_export_parse_and_cli_import_workflow(self):
        csv_text = render_blind_review_csv(self.qbank, self.corpus)
        parsed_default = parse_blind_review_csv(csv_text)
        self.assertEqual(len(parsed_default), 32)
        self.assertTrue(all(v["decision"] == "PENDING" for v in parsed_default.values()))

        rows = list(csv.DictReader(io.StringIO(csv_text)))
        rows[0]["decision"] = "RELEVANT"
        rows[0]["relevant_case_references"] = "CASE-PUMP-001"
        rows[0]["rationale"] = "Confirmed cause/failure mode match."
        rows[0]["human_reviewed"] = "true"
        rows[1]["decision"] = "EMPTY_RELEVANT"
        rows[1]["rationale"] = "No matching cause/mode in blind pool."
        rows[1]["human_reviewed"] = "true"
        rows[2]["decision"] = "UNRESOLVED"
        rows[2]["rationale"] = "Equally plausible differential mechanisms."
        rows[2]["human_reviewed"] = "true"

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            csv_p = td / "review.csv"
            lbl_p = td / "labels.json"
            lbl_p.write_text(
                json.dumps(build_provisional_labeling_dataset(self.qbank, self.corpus)),
                encoding="utf-8",
            )
            with csv_p.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)

            self.assertEqual(
                ws10_4a_cli_main(["import-review", "--csv", str(csv_p), "--labels", str(lbl_p)]),
                0,
            )
            saved = json.loads(lbl_p.read_text(encoding="utf-8"))
            by_q = {q["query_id"]: q for q in saved["queries"]}
            self.assertEqual(by_q["EQ-01"]["relevant_case_references"], ["CASE-PUMP-001"])
            self.assertEqual(by_q["EQ-02"]["empty_relevance_confirmed"], True)
            self.assertEqual(by_q["EQ-03"]["labeling_status"], "UNRESOLVED_AMBIGUOUS")
            self.assertEqual(
                ws10_4a_cli_main(["export-blind-csv", "--out", str(td / "reexported.csv")]),
                0,
            )

    def test_ai_assisted_draft_and_audit_csvs_preserve_human_pending_isolation(self):
        eval_dir = DEFAULT_LABELS_PATH.parent
        draft_csv = eval_dir / "ws10_4a_ai_assisted_labels_draft.csv"
        audit_csv = eval_dir / "ws10_4a_ai_assisted_audit.csv"
        if not draft_csv.is_file() or not audit_csv.is_file():
            self.skipTest("Optional AI-assisted draft/audit CSVs not present.")

        eligible = {c["case_reference"]: c for c in self.corpus["eligible_cases"]}
        excluded = set(self.corpus["excluded_quarantined_demo_org"]) | set(
            self.corpus["excluded_other_tenant_plant_b"]
        )
        ranking_q = {q["query_id"]: q for q in self.qbank["queries"] if q["track"] == "ranking"}

        with draft_csv.open("r", encoding="utf-8") as handle:
            d_rows = list(csv.DictReader(handle))
        with audit_csv.open("r", encoding="utf-8") as handle:
            a_rows = list(csv.DictReader(handle))

        self.assertEqual(len(d_rows), 32)
        self.assertEqual(len(a_rows), 32)
        self.assertEqual({r["query_id"] for r in d_rows}, set(ranking_q))
        self.assertEqual({r["query_id"] for r in a_rows}, set(ranking_q))

        for dr, ar in zip(d_rows, a_rows):
            self.assertEqual(dr["decision"], "PENDING")
            self.assertEqual(dr["human_reviewed"], "false")
            self.assertEqual(ar["official_human_decision"], "PENDING")
            self.assertEqual(ar["human_reviewed"], "false")
            qcls = ranking_q[dr["query_id"]]["equipment_class_id"]
            for cid in (
                [x for x in dr["ai_proposed_relevant_cases"].split(";") if x]
                + [x for x in dr["ai_proposed_partially_relevant_cases"].split(";") if x]
            ):
                self.assertNotIn(cid, excluded)
                self.assertIn(cid, eligible)
                self.assertEqual(eligible[cid]["equipment_class_id"], qcls)

        # Confirm sealed AI draft/audit provenance remains isolated and never copied into human label_source
        self.assertEqual(self.labels["approval_status"], "PROVISIONAL_DRAFT_NOT_FROZEN")
        for q in self.labels["queries"]:
            if q["track"] == "ranking":
                self.assertEqual(q.get("label_source"), "ujjwal_blind_human_review")
                self.assertTrue(q.get("human_reviewed") is True)
            else:
                self.assertFalse(q.get("human_reviewed"))
                self.assertEqual(q.get("relevant_case_references"), [])

    def test_blind_execution_pack_has_zero_ai_bias_and_sealed_comparison_is_isolated(self):
        docs_dir = DEFAULT_BLIND_SHEET_PATH.parent
        pack_path = docs_dir / "WS-10.4a_Human_Review_Execution_Pack.md"
        sealed_audit_path = docs_dir / "WS-10.4a_AI_Assisted_Draft_Quality_Audit.md"
        if not pack_path.is_file() or not sealed_audit_path.is_file():
            self.skipTest("Optional blind execution pack / sealed AI audit doc not present.")

        pack_text = pack_path.read_text(encoding="utf-8")
        # 1. Parses natively via parse_blind_review_sheet for all 32 human-reviewed ranking queries
        parsed = parse_blind_review_sheet(
            pack_text,
            expected_query_bank_sha256=self.qbank["query_bank_sha256"],
            expected_corpus_snapshot_sha256=self.corpus["corpus_snapshot_sha256"],
        )
        self.assertEqual(len(parsed), 32)
        self.assertTrue(
            all(
                v["decision"] in {"RELEVANT", "EMPTY_RELEVANT", "UNRESOLVED"}
                and v["human_reviewed"] is True
                and bool(v["reason"])
                for v in parsed.values()
            )
        )

        # 2. Zero AI decision/confidence/verdict/batching/shortlisting leakage in the blind pack
        forbidden_ai_markers = (
            "UPHOLD_WITH_CAUTION",
            "UPHOLD_UNRESOLVED",
            "UPHOLD",
            "AI Provisional",
            "Proposed R(q)",
            "PROPOSED RELEVANT",
            "NEAR-MISS / EXCLUDED",
            "Audit Verdict",
            "Audit Reasoning",
            "False-Positive Risk",
            "Batch 1",
            "Batch 2",
            "Batch 3",
            "OD-06 Proxy Warning",
        )
        for marker in forbidden_ai_markers:
            self.assertNotIn(marker, pack_text, f"Blind pack must not expose {marker!r}")

        # 3. Every eligible case (all 57 across classes) & required blind evidence fields are present
        for c in self.corpus["eligible_cases"]:
            self.assertIn(c["case_reference"], pack_text)
        for required_field in (
            "Exact Sanitized Query Text",
            "Operating Conditions & Severity",
            "Contradictory / Alternative Causes & Differential Evidence",
            "Completion Status:",
        ):
            self.assertIn(required_field, pack_text)

        # 4. Separate sealed comparison doc holds all 6 comparison columns + post-lock seal rule + EQ-18/22/28 UNRESOLVED
        sealed_text = sealed_audit_path.read_text(encoding="utf-8")
        self.assertIn("SEALED ARTIFACT — DO NOT OPEN BEFORE HUMAN FIRST-PASS REVIEW IS RECORDED & LOCKED", sealed_text)
        for col in (
            "Original Provisional AI Decision",
            "Confidence",
            "Independent Audit Verdict",
            "Candidate Matches",
            "False-Positive Cautions",
            "AI Draft Rationale",
        ):
            self.assertIn(col, sealed_text)
        for qid in ("EQ-18", "EQ-22", "EQ-28"):
            self.assertIn(f"| **`{qid}`** | `UNRESOLVED` |", sealed_text)

    def test_post_lock_ai_comparison_and_completed_csv_export_fail_closed_when_incomplete_and_succeed_on_32_of_32(self):
        corpus, qbank, labels = _load_committed_artifacts()
        incomplete = build_provisional_labeling_dataset(qbank, corpus)

        # Must fail closed when WS-10.4a labels are still PENDING
        with self.assertRaises(LabelingValidationError):
            compare_locked_human_vs_sealed_ai(incomplete, query_bank=qbank, corpus_snapshot=corpus)
        with self.assertRaises(LabelingValidationError):
            render_completed_labels_csv(incomplete, query_bank=qbank, corpus_snapshot=corpus)

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            inc_p = td / "incomplete.json"
            inc_p.write_text(json.dumps(incomplete), encoding="utf-8")
            self.assertEqual(ws10_4a_cli_main(["compare-sealed-ai", "--labels", str(inc_p)]), 1)
            self.assertEqual(ws10_4a_cli_main(["export-labels-csv", "--labels", str(inc_p), "--out", str(td / "no.csv")]), 1)

            # Validated read-only post-lock comparison on committed 32/32 Ujjwal labels
            md_p = td / "post_lock.md"
            json_p = td / "post_lock.json"
            csv_p = td / "ujjwal_labels.csv"
            self.assertEqual(
                ws10_4a_cli_main([
                    "compare-sealed-ai",
                    "--json-out", str(json_p),
                    "--markdown-out", str(md_p),
                ]),
                0,
            )
            comp = json.loads(json_p.read_text(encoding="utf-8"))
            self.assertEqual(comp["comparison_status"], "POST_LOCK_COMPARISON_COMPLETE")
            self.assertEqual(comp["summary"]["human_labeled_count"], 32)
            self.assertEqual(comp["summary"]["exact_rq_matches"], 29)
            self.assertEqual(comp["summary"]["divergences"], 3)
            self.assertEqual(comp["summary"]["human_resolved_ai_unresolved_query_ids"], ["EQ-18", "EQ-22", "EQ-28"])
            md_txt = md_p.read_text(encoding="utf-8")
            self.assertIn("CASE-MOT-005", md_txt)
            self.assertIn("CASE-MOT-008", md_txt)
            self.assertIn("CASE-COMP-019", md_txt)

            self.assertEqual(ws10_4a_cli_main(["export-labels-csv", "--out", str(csv_p)]), 0)
            with csv_p.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            # 32 ranking queries with 33 total relevant links (EQ-19 emits 2 rows)
            self.assertEqual(len(rows), 33)
            self.assertEqual({r["query_id"] for r in rows}, {f"EQ-{i:02d}" for i in range(1, 33)})
            self.assertEqual([r["case_id"] for r in rows if r["query_id"] == "EQ-19"], ["CASE-MOT-003", "CASE-MOT-025"])


if __name__ == "__main__":
    unittest.main()
