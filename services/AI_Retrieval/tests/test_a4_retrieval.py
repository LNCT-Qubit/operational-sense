"""A4 controlled synthetic retrieval fixtures & strict-retrieval test suite.

Uses deterministic mock embeddings (ControlledMockBackend + existing HashingBackend)
and InMemoryRepository / recording SQL fake connection.
Does NOT run real sentence-transformers inference or live PostgreSQL/pgvector.
All fixtures are test-only synthetic records, separate from synthetic_cases.json.
"""
from __future__ import annotations

import json
import math
import os
import unittest
from typing import Sequence

from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.ingest import run_ingestion
from retrieval.repository import PostgresRepository
from retrieval.search import FILTER_NOTE, TOP_K, search_similar_cases
from tests.common import ROOT
from tests.fakes import DIM, HashingBackend, InMemoryRepository, make_case, small_settings
from tests.test_repository_sql import _Conn, _Cursor

FIXTURE_DIR = os.path.join(ROOT, "tests", "fixtures", "a4")
STRICT_FIXTURES_PATH = os.path.join(FIXTURE_DIR, "a4_strict_fixtures.json")
DEMO_QUERIES_PATH = os.path.join(FIXTURE_DIR, "a4_demo_queries.json")


def _load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class ControlledMockBackend:
    """Deterministic test-only EmbeddingBackend producing exact cosine similarities.

    Query text maps to unit vector e_0 = [1, 0, ...].
    Any document text mapped to target similarity s in (-1, 1) maps to
    [s, sqrt(1 - s^2), 0, ...], yielding exact dot product / cosine similarity == s.
    """

    is_mock = True

    def __init__(self, similarity_by_marker: dict[str, float], dim: int = DIM):
        self.dim = dim
        self.similarity_by_marker = dict(similarity_by_marker)
        self.seen_texts: list[str] = []

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            self.seen_texts.append(text)
            vec = [0.0] * self.dim
            if text.startswith("query: "):
                vec[0] = 1.0
            else:
                matched_sim = None
                for marker, sim in self.similarity_by_marker.items():
                    if marker in text:
                        matched_sim = float(sim)
                        break
                if matched_sim is None:
                    matched_sim = 0.1
                vec[0] = matched_sim
                vec[1] = math.sqrt(max(0.0, 1.0 - matched_sim * matched_sim))
            out.append(vec)
        return out


def _to_repo_case(spec: dict) -> dict:
    case = make_case(
        spec["case_reference"],
        spec["symptom_text"],
        cls=spec["equipment_class_id"],
        status=spec["case_status"],
        elig=spec["retrieval_eligibility"],
        subsystem_id=spec.get("subsystem_id"),
        component=spec.get("component_name"),
        category=spec.get("symptom_category"),
        organization_id=spec["organization_id"],
        subsystem_source_label=spec.get("subsystem_source_label"),
        equipment_model_id=spec.get("equipment_model_id"),
        symptom_structured=spec.get("symptom_structured"),
        operating_status=spec.get("operating_status"),
        symptom_frequency=spec.get("symptom_frequency"),
        is_synthetic=spec.get("is_synthetic", True),
        deleted_at=spec.get("deleted_at"),
    )
    return case


def _build_controlled_stack(specs: list[dict], *, extra_embed: list[dict] | None = None, organization_id: str | None = None):
    sim_map = {s["symptom_text"]: s["target_similarity"] for s in specs}
    cases = [_to_repo_case(s) for s in specs]
    service = EmbeddingService(small_settings(), ControlledMockBackend(sim_map))
    repo = InMemoryRepository(cases, organization_id=organization_id)
    run_ingestion(repo, service, include_demo=False)
    for spec in extra_embed or []:
        row = _to_repo_case(spec["case"])
        vec = service.embed_documents([row["symptom_text"]])[0]
        model_name = spec.get("override_embedding_model", service.model_name)
        repo.upsert_embedding(row, to_pgvector_literal(vec), {"model": model_name})
    return repo, service, cases


class A4CardinalityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = _load_json(STRICT_FIXTURES_PATH)
        cls.pool = cls.data["cardinality_pool"]
        cls.query = cls.data["query_text"]
        cls.filters = cls.data["default_filters"]

    def _search(self, count: int):
        repo, service, cases = _build_controlled_stack(self.pool[:count])
        resp = search_similar_cases(
            repo,
            service,
            self.query,
            equipment_class_id=self.filters["equipment_class_id"],
            subsystem_id=self.filters["subsystem_id"],
            include_demo=False,
        )
        return resp, cases

    def test_scenario_a_zero_eligible_candidates(self):
        resp, _ = self._search(0)
        self.assertEqual(resp.status, "NO_RESULTS")
        self.assertEqual(resp.results, [])
        self.assertTrue(any("No eligible similar historical cases" in w for w in resp.warnings))

    def test_scenario_b_one_eligible_candidate(self):
        resp, cases = self._search(1)
        self.assertEqual(resp.status, "OK")
        self.assertEqual(len(resp.results), 1)
        r = resp.results[0]
        self.assertEqual(r.rank, 1)
        self.assertEqual(r.case_id, cases[0]["case_id"])
        self.assertEqual(r.case_reference, "A4-CARD-001")
        self.assertAlmostEqual(r.similarity, 0.91, places=6)
        self.assertEqual(r.equipment_class_id, "EQ-PUMP")
        self.assertEqual(r.subsystem_id, 101)
        self.assertEqual(r.subsystem_source_label, "Bearing Assembly")
        self.assertEqual(r.component_name, "Drive-End Rolling Bearing")
        self.assertEqual(r.symptom_category, "Thermal/Noise")
        self.assertEqual(r.symptom_text, cases[0]["symptom_text"])
        self.assertEqual(r.symptom_structured, "Bearing overheating with continuous grinding noise.")
        self.assertEqual(r.evidence_level, "TRUSTED")
        self.assertEqual(r.case_status, "VERIFIED")
        self.assertEqual(r.retrieval_eligibility, "eligible")
        self.assertTrue(r.is_synthetic)

    def test_scenario_c_two_eligible_candidates_no_padding(self):
        resp, cases = self._search(2)
        self.assertEqual(resp.status, "OK")
        self.assertEqual([r.case_reference for r in resp.results], ["A4-CARD-001", "A4-CARD-002"])
        self.assertEqual([r.rank for r in resp.results], [1, 2])
        self.assertEqual([r.case_id for r in resp.results], [cases[0]["case_id"], cases[1]["case_id"]])
        self.assertGreater(resp.results[0].similarity, resp.results[1].similarity)

    def test_scenario_d_three_eligible_candidates(self):
        resp, _ = self._search(3)
        self.assertEqual(resp.status, "OK")
        self.assertEqual([r.case_reference for r in resp.results], ["A4-CARD-001", "A4-CARD-002", "A4-CARD-003"])
        self.assertEqual([r.rank for r in resp.results], [1, 2, 3])
        self.assertEqual([r.similarity for r in resp.results], [0.91, 0.84, 0.76])

    def test_scenario_e_five_eligible_candidates_respects_strict_top3(self):
        resp, cases = self._search(5)
        self.assertEqual(len(resp.results), TOP_K)
        self.assertEqual([r.case_reference for r in resp.results], ["A4-CARD-001", "A4-CARD-002", "A4-CARD-003"])
        self.assertEqual([r.rank for r in resp.results], [1, 2, 3])
        self.assertNotIn("A4-CARD-004", [r.case_reference for r in resp.results])
        self.assertNotIn("A4-CARD-005", [r.case_reference for r in resp.results])
        self.assertEqual(resp.results[0].case_id, cases[0]["case_id"])

    def test_cardinalities_also_work_with_existing_hashing_backend(self):
        for count in (0, 1, 2, 3, 5):
            cases = [_to_repo_case(s) for s in self.pool[:count]]
            service = EmbeddingService(small_settings(), HashingBackend())
            repo = InMemoryRepository(cases)
            run_ingestion(repo, service, include_demo=False)
            resp = search_similar_cases(
                repo,
                service,
                "pump bearing hot grinding noise",
                equipment_class_id="EQ-PUMP",
                subsystem_id=101,
                include_demo=False,
            )
            self.assertEqual(len(resp.results), min(count, TOP_K))
            self.assertEqual([r.rank for r in resp.results], list(range(1, min(count, TOP_K) + 1)))


class A4TieBreakTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = _load_json(STRICT_FIXTURES_PATH)
        cls.tie_pool = cls.data["tie_break_pool"]
        cls.query = cls.data["query_text"]
        cls.filters = cls.data["default_filters"]

    def test_equal_similarity_orders_deterministically_by_case_reference_ascending(self):
        repo, service, _ = _build_controlled_stack(self.tie_pool)
        resp = search_similar_cases(
            repo,
            service,
            self.query,
            equipment_class_id=self.filters["equipment_class_id"],
            subsystem_id=self.filters["subsystem_id"],
            include_demo=False,
        )
        self.assertEqual([r.case_reference for r in resp.results], ["A4-TIE-001", "A4-TIE-002", "A4-TIE-003"])
        self.assertTrue(all(r.similarity == 0.8 for r in resp.results))
        self.assertEqual([r.rank for r in resp.results], [1, 2, 3])

    def test_tie_break_with_identical_text_under_hashing_backend(self):
        cases = []
        for ref in ("A4-TIE-003", "A4-TIE-001", "A4-TIE-004", "A4-TIE-002"):
            cases.append(make_case(ref, "bearing hot grinding", cls="EQ-PUMP", subsystem_id=101))
        service = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository(cases)
        run_ingestion(repo, service, include_demo=False)
        resp = search_similar_cases(
            repo, service, "bearing hot grinding", equipment_class_id="EQ-PUMP", subsystem_id=101
        )
        self.assertEqual([r.case_reference for r in resp.results], ["A4-TIE-001", "A4-TIE-002", "A4-TIE-003"])


class A4ExclusionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = _load_json(STRICT_FIXTURES_PATH)
        cls.baseline = cls.data["eligible_baseline"]
        cls.scenarios = {s["scenario_id"]: s for s in cls.data["exclusion_scenarios"]}
        cls.query = cls.data["query_text"]
        cls.filters = cls.data["default_filters"]

    def _run_exclusion(self, scenario_id: str):
        sc = self.scenarios[scenario_id]
        org_a = self.data["tenants"]["org_a"]
        specs = list(self.baseline)
        if sc.get("omit_embedding"):
            all_cases = [_to_repo_case(s) for s in self.baseline] + [_to_repo_case(sc["case"])]
            sim_map = {s["symptom_text"]: s["target_similarity"] for s in self.baseline + [sc["case"]]}
            service = EmbeddingService(small_settings(), ControlledMockBackend(sim_map))
            repo = InMemoryRepository(all_cases, organization_id=org_a)
            # Embed only baseline; leave target case with no historical_case vector
            for base in all_cases[:-1]:
                vec = service.embed_documents([base["symptom_text"]])[0]
                repo.upsert_embedding(base, to_pgvector_literal(vec), {"model": service.model_name})
        elif sc.get("force_embed") or sc.get("override_embedding_model"):
            specs_all = self.baseline + [sc["case"]]
            sim_map = {s["symptom_text"]: s["target_similarity"] for s in specs_all}
            cases = [_to_repo_case(s) for s in specs_all]
            service = EmbeddingService(small_settings(), ControlledMockBackend(sim_map))
            repo = InMemoryRepository(cases, organization_id=org_a)
            for row in cases[:-1]:
                vec = service.embed_documents([row["symptom_text"]])[0]
                repo.upsert_embedding(row, to_pgvector_literal(vec), {"model": service.model_name})
            bad_row = cases[-1]
            vec = service.embed_documents([bad_row["symptom_text"]])[0]
            model_name = sc.get("override_embedding_model", service.model_name)
            repo.upsert_embedding(bad_row, to_pgvector_literal(vec), {"model": model_name})
        else:
            specs.append(sc["case"])
            repo, service, _ = _build_controlled_stack(specs, organization_id=org_a)
            if sc.get("mutate_after_embed_status"):
                for c in repo.cases:
                    if c["case_reference"] == sc["case"]["case_reference"]:
                        c["case_status"] = sc["mutate_after_embed_status"]

        resp = search_similar_cases(
            repo,
            service,
            self.query,
            equipment_class_id=self.filters["equipment_class_id"],
            subsystem_id=self.filters["subsystem_id"],
            include_demo=False,
        )
        return resp, sc["case"]["case_reference"]

    def _assert_only_baseline(self, scenario_id: str):
        resp, excluded_ref = self._run_exclusion(scenario_id)
        refs = [r.case_reference for r in resp.results]
        self.assertNotIn(excluded_ref, refs)
        self.assertEqual(refs, ["A4-BASE-001", "A4-BASE-002"])
        self.assertEqual([r.similarity for r in resp.results], [0.72, 0.58])
        return resp

    def test_ex01_draft_excluded(self):
        self._assert_only_baseline("EX-01-DRAFT")

    def test_ex02_submitted_excluded(self):
        self._assert_only_baseline("EX-02-SUBMITTED")

    def test_ex03_revoked_excluded(self):
        self._assert_only_baseline("EX-03-REVOKED")

    def test_ex05_wrong_equipment_class_excluded(self):
        self._assert_only_baseline("EX-05-WRONG-CLASS")

    def test_ex06_wrong_subsystem_excluded(self):
        self._assert_only_baseline("EX-06-WRONG-SUBSYSTEM")

    def test_ex07_missing_embedding_excluded(self):
        self._assert_only_baseline("EX-07-MISSING-EMBEDDING")

    def test_ex08_stale_status_excluded(self):
        self._assert_only_baseline("EX-08-STALE-STATUS")

    def test_ex09_embedding_model_mismatch_excluded(self):
        self._assert_only_baseline("EX-09-MODEL-MISMATCH")

    def test_ex10_null_subsystem_excluded_with_filter_note(self):
        resp = self._assert_only_baseline("EX-10-NULL-SUBSYSTEM")
        self.assertIn(FILTER_NOTE, resp.warnings)

    def test_repository_sql_strict_predicates_and_ordering(self):
        conn = _Conn(_Cursor([], ["case_id"]))
        PostgresRepository(conn, self.data["tenants"]["org_a"]).search(
            "[0.1,0.2]",
            include_demo=False,
            limit=3,
            equipment_class_id="EQ-PUMP",
            subsystem_id=101,
            embedding_model="intfloat/multilingual-e5-small",
        )
        sql, params = conn.calls[0]
        for clause in (
            "h.embedding IS NOT NULL",
            "h.status = c.case_status",
            "c.case_status IN ('VERIFIED')",
            "c.retrieval_eligibility = 'eligible'",
            "h.embedding_model = %(emb_model)s",
            "c.equipment_class_id = %(cls)s",
            "c.subsystem_id = %(sub)s",
            "ORDER BY h.embedding <=> %(q)s::vector, c.case_reference LIMIT %(limit)s",
        ):
            self.assertIn(clause, sql)
        self.assertEqual(params["cls"], "EQ-PUMP")
        self.assertEqual(params["sub"], 101)
        self.assertEqual(params["emb_model"], "intfloat/multilingual-e5-small")

    def test_gap_soft_deleted_case_excluded_in_sql(self):
        """Regression test documenting Domain 2/3/5 gap: repository.py lacks c.deleted_at IS NULL."""
        conn = _Conn(_Cursor([], ["case_id"]))
        PostgresRepository(conn, self.data["tenants"]["org_a"]).search(
            "[0.1,0.2]",
            include_demo=False,
            limit=3,
            equipment_class_id="EQ-PUMP",
            subsystem_id=101,
            embedding_model="intfloat/multilingual-e5-small",
        )
        sql, _ = conn.calls[0]
        self.assertIn("deleted_at IS NULL", sql)

    def test_gap_wrong_tenant_isolated_in_inmemory_repository(self):
        """Regression test documenting mock-harness limitation: InMemoryRepository ignores organization_id."""
        self._assert_only_baseline("EX-04-WRONG-TENANT")


class A4DemoQueriesAndIsolationTests(unittest.TestCase):
    def test_existing_synthetic_corpus_and_m08_eval_untouched(self):
        sc = _load_json(os.path.join(ROOT, "synthetic_dataset", "synthetic_cases.json"))
        ev = _load_json(os.path.join(ROOT, "retrieval", "evaluation", "m08_eval_dataset.json"))
        self.assertEqual(len(sc["cases"]), 50)
        self.assertTrue(all(c["case_status"] == "DRAFT" for c in sc["cases"]))
        self.assertEqual(len(ev["queries"]), 17)

    def test_a4_demo_queries_cover_all_classes_and_pending_review_template(self):
        dq = _load_json(DEMO_QUERIES_PATH)
        self.assertTrue(dq["test_only"])
        self.assertFalse(dq["expert_verified"])
        classes = {q["equipment_class_id"] for q in dq["queries"]}
        self.assertEqual(classes, {"EQ-PUMP", "EQ-MOTOR", "EQ-COMP"})
        required_fields = set(dq["relevance_label_template"]["required_fields"])
        allowed_cats = set(dq["relevance_label_template"]["allowed_relevance_categories"])
        labelled_qids = set()
        for lbl in dq["provisional_relevance_labels"]:
            self.assertEqual(set(lbl.keys()), required_fields)
            self.assertIn(lbl["relevance_category"], allowed_cats)
            self.assertEqual(lbl["review_status"], "PENDING_EXPERT_REVIEW")
            self.assertIsNone(lbl["reviewer"])
            labelled_qids.add(lbl["query_id"])
        expected_qids = {q["query_id"] for q in dq["queries"]}
        self.assertEqual(labelled_qids, expected_qids)


if __name__ == "__main__":
    unittest.main()
