"""Unit tests for Domain 3 A2 ranking helper (retrieval/ranking.py).

All data is synthetic. Verifies ordering, deterministic tie-breaking, metadata
and similarity preservation, fail-closed validation, and the Domain 2 / Domain 3
boundary (eligibility filtering happens BEFORE ranking, never inside it).
"""
from __future__ import annotations

import uuid
import unittest
from decimal import Decimal

from retrieval import eligibility
from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.errors import RankingInputError, RetrievalError
from retrieval.ranking import rank_eligible_candidates
from tests.fakes import HashingBackend, InMemoryRepository, make_case, small_settings


def _candidate(
    ref: str,
    similarity,
    *,
    case_id=None,
    status: str = "VERIFIED",
    elig: str = "eligible",
    cls: str = "EQ-PUMP",
    subsystem_id: int | None = 101,
    **extra,
) -> dict:
    row = make_case(
        ref,
        f"synthetic symptom for {ref}",
        cls=cls,
        status=status,
        elig=elig,
        subsystem_id=subsystem_id,
    )
    if case_id is not None:
        row["case_id"] = case_id
    row["similarity"] = similarity
    row.update(extra)
    return row


class A2RankingTests(unittest.TestCase):
    def test_empty_candidate_list_returns_empty_list(self):
        self.assertEqual(rank_eligible_candidates([]), [])
        self.assertEqual(rank_eligible_candidates(()), [])

    def test_single_eligible_candidate_preserved(self):
        uid = uuid.uuid4()
        c = _candidate(
            "CASE-PUMP-001",
            0.87654321,
            case_id=uid,
            equipment_model_id=None,
            component_name="Mechanical Seal",
        )
        ranked = rank_eligible_candidates([c])
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["case_id"], uid)
        self.assertEqual(ranked[0]["case_reference"], "CASE-PUMP-001")
        self.assertEqual(ranked[0]["similarity"], 0.87654321)
        self.assertEqual(ranked[0]["component_name"], "Mechanical Seal")
        self.assertIsNone(ranked[0]["equipment_model_id"])

    def test_multiple_unsorted_candidates_ordered_descending_without_top3_truncation(self):
        inputs = [
            _candidate("CASE-PUMP-004", 0.42),
            _candidate("CASE-PUMP-001", 0.91),
            _candidate("CASE-PUMP-005", -0.15),
            _candidate("CASE-PUMP-002", 0.78),
            _candidate("CASE-PUMP-003", 0.65),
        ]
        snapshot = [dict(x) for x in inputs]
        ranked = rank_eligible_candidates(inputs)

        # Must return all 5 candidates (Domain 2 owns strict TOP_K slicing)
        self.assertEqual(
            [r["case_reference"] for r in ranked],
            ["CASE-PUMP-001", "CASE-PUMP-002", "CASE-PUMP-003", "CASE-PUMP-004", "CASE-PUMP-005"],
        )
        self.assertEqual([r["similarity"] for r in ranked], [0.91, 0.78, 0.65, 0.42, -0.15])
        # Caller input sequence and dicts were not mutated
        self.assertEqual(inputs, snapshot)

    def test_equal_similarity_uses_deterministic_case_reference_ascending_tie_break(self):
        inputs = [
            _candidate("CASE-PUMP-010", 0.80),
            _candidate("CASE-COMP-005", 0.80, cls="EQ-COMP"),
            _candidate("CASE-PUMP-002", 0.80),
            _candidate("CASE-MOT-001", 0.80, cls="EQ-MOTOR"),
            _candidate("CASE-PUMP-099", 0.95),
        ]
        ranked = rank_eligible_candidates(inputs)
        self.assertEqual(
            [r["case_reference"] for r in ranked],
            ["CASE-PUMP-099", "CASE-COMP-005", "CASE-MOT-001", "CASE-PUMP-002", "CASE-PUMP-010"],
        )

    def test_metadata_and_exact_similarity_precision_are_preserved(self):
        exact_sim = 0.812345678912345
        c = _candidate(
            "CASE-PUMP-007",
            exact_sim,
            subsystem_source_label="Bearing Assembly",
            symptom_category="Noise",
            primary_suspected_cause="Bearing wear (unconfirmed)",
            corrective_action_text="LOTO and inspect bearing",
            custom_extra="kept",
        )
        ranked = rank_eligible_candidates([c])
        self.assertEqual(ranked[0]["similarity"], exact_sim)
        self.assertEqual(ranked[0]["subsystem_source_label"], "Bearing Assembly")
        self.assertEqual(ranked[0]["primary_suspected_cause"], "Bearing wear (unconfirmed)")
        self.assertEqual(ranked[0]["corrective_action_text"], "LOTO and inspect bearing")
        self.assertEqual(ranked[0]["custom_extra"], "kept")

    def test_numeric_int_and_decimal_similarities_are_accepted(self):
        inputs = [
            _candidate("CASE-PUMP-002", Decimal("0.75")),
            _candidate("CASE-PUMP-003", Decimal("-0.25")),
            _candidate("CASE-PUMP-004", 0),
            _candidate("CASE-PUMP-001", 1),
        ]
        snapshot = [dict(x) for x in inputs]
        ranked = rank_eligible_candidates(inputs)
        self.assertEqual(
            [r["case_reference"] for r in ranked],
            ["CASE-PUMP-001", "CASE-PUMP-002", "CASE-PUMP-004", "CASE-PUMP-003"],
        )
        self.assertEqual(ranked[0]["similarity"], 1)
        self.assertIsInstance(ranked[0]["similarity"], int)
        self.assertEqual(ranked[1]["similarity"], Decimal("0.75"))
        self.assertIsInstance(ranked[1]["similarity"], Decimal)
        self.assertEqual(ranked[2]["similarity"], 0)
        self.assertEqual(ranked[3]["similarity"], Decimal("-0.25"))
        self.assertEqual(inputs, snapshot)

    def test_no_filtering_or_cutoff_inside_ranking_function(self):
        # Proves rank_eligible_candidates does NOT filter statuses, classes, or low scores itself.
        inputs = [
            _candidate("CASE-PUMP-002", 0.001, status="DRAFT", elig="demo_only_until_expert_review"),
            _candidate("CASE-PUMP-001", 0.50, status="VERIFIED", elig="eligible"),
        ]
        ranked = rank_eligible_candidates(inputs)
        self.assertEqual(len(ranked), 2)
        self.assertEqual([r["case_reference"] for r in ranked], ["CASE-PUMP-001", "CASE-PUMP-002"])

    def test_boundary_eligibility_excludes_ineligible_before_ranking(self):
        # Demonstrates Domain 2 / eligibility boundary: ineligible high-similarity cases
        # are excluded BEFORE calling rank_eligible_candidates, so they cannot affect order.
        corpus = [
            _candidate("CASE-EXCL-DRAFT", 0.99, status="DRAFT", elig="demo_only_until_expert_review"),
            _candidate("CASE-EXCL-SUBMITTED", 0.98, status="SUBMITTED", elig="demo_only_until_expert_review"),
            _candidate("CASE-EXCL-REVOKED", 0.97, status="REVOKED", elig="eligible"),
            _candidate("CASE-EXCL-FLAG", 0.96, status="VERIFIED", elig="excluded"),
            _candidate("CASE-ELIG-002", 0.64, status="VERIFIED", elig="eligible"),
            _candidate("CASE-ELIG-001", 0.78, status="VERIFIED", elig="eligible"),
        ]
        eligible_only = [
            c for c in corpus
            if eligibility.evidence_level(c["case_status"], c["retrieval_eligibility"], include_demo=False)
            == eligibility.TRUSTED
        ]
        ranked = rank_eligible_candidates(eligible_only)
        self.assertEqual([r["case_reference"] for r in ranked], ["CASE-ELIG-001", "CASE-ELIG-002"])

    def test_matches_inmemory_repository_ordering(self):
        cases = [
            make_case("CASE-PUMP-003", "bearing hot grinding", subsystem_id=101),
            make_case("CASE-PUMP-001", "bearing hot grinding", subsystem_id=101),
            make_case("CASE-PUMP-002", "seal leaking water", subsystem_id=101),
        ]
        service = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository(cases)
        for c in cases:
            vec = service.embed_documents([c["symptom_text"]])[0]
            repo.upsert_embedding(c, to_pgvector_literal(vec), {"model": service.model_name})
        q_lit = to_pgvector_literal(service.embed_query("bearing hot grinding"))
        repo_hits = repo.search(q_lit, include_demo=False, limit=10, embedding_model=service.model_name)

        reversed_hits = list(reversed(repo_hits))
        ranked = rank_eligible_candidates(reversed_hits)
        self.assertEqual([r["case_reference"] for r in ranked], [r["case_reference"] for r in repo_hits])

    def test_invalid_container_raises_ranking_input_error(self):
        for bad in (None, "not-a-list", b"bytes", {"case_id": "1", "case_reference": "A", "similarity": 0.5}, 42):
            with self.assertRaises(RankingInputError):
                rank_eligible_candidates(bad)  # type: ignore[arg-type]

    def test_invalid_candidate_or_similarity_fails_closed(self):
        bad_rows = [
            "not-a-dict",
            {"case_reference": "CASE-PUMP-001", "similarity": 0.5},                      # missing case_id
            {"case_id": None, "case_reference": "CASE-PUMP-001", "similarity": 0.5},
            {"case_id": "   ", "case_reference": "CASE-PUMP-001", "similarity": 0.5},
            {"case_id": "id-1", "similarity": 0.5},                                     # missing case_reference
            {"case_id": "id-1", "case_reference": "", "similarity": 0.5},
            {"case_id": "id-1", "case_reference": None, "similarity": 0.5},
            {"case_id": "id-1", "case_reference": 123, "similarity": 0.5},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001"},                     # missing similarity
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": None},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": True}, # bool rejected
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": False},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": "0.5"},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": "-0.5"},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": b"0.5"},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": bytearray(b"0.5")},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": "bad"},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": float("nan")},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": float("inf")},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": float("-inf")},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": Decimal("NaN")},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": Decimal("Infinity")},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": Decimal("-Infinity")},
            {"case_id": "id-1", "case_reference": "CASE-PUMP-001", "similarity": complex(0.5, 0.0)},
            {"case_id": True, "case_reference": "CASE-PUMP-001", "similarity": 0.5},
            {"case_id": False, "case_reference": "CASE-PUMP-001", "similarity": 0.5},
        ]
        for bad in bad_rows:
            with self.assertRaises(RankingInputError, msg=f"Should reject {bad!r}"):
                rank_eligible_candidates([bad])  # type: ignore[list-item]
        self.assertTrue(issubclass(RankingInputError, RetrievalError))

    def test_duplicate_case_ids_and_finite_out_of_range_scores_documented_behavior(self):
        dup_and_wide = [
            _candidate("CASE-PUMP-002", -5.0, case_id="dup-1", status="DRAFT", elig="excluded"),
            _candidate("CASE-PUMP-003", 0.90, case_id="dup-1"),
            _candidate("CASE-PUMP-001", 2.50, case_id="dup-1"),
        ]
        ranked = rank_eligible_candidates(dup_and_wide)
        self.assertEqual([r["case_reference"] for r in ranked], ["CASE-PUMP-001", "CASE-PUMP-003", "CASE-PUMP-002"])
        self.assertEqual([r["similarity"] for r in ranked], [2.50, 0.90, -5.0])


if __name__ == "__main__":
    unittest.main()
