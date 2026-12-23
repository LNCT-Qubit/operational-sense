"""Task 8.8 tests: retrieval eligibility, revocation, soft-delete, and tenant isolation."""
from __future__ import annotations

import unittest

from retrieval import eligibility, ingest
from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.repository import PostgresRepository
from retrieval.search import search_similar_cases
from tests.fakes import HashingBackend, InMemoryRepository, make_case, small_settings
from tests.test_repository_sql import _Conn, _Cursor

ORG_A = "11111111-1111-4111-8111-111111111111"
ORG_B = "22222222-2222-4222-8222-222222222222"
SYMPTOM = "pump bearing housing hot grinding noise continuous vibration"


class _LeakyRepo(InMemoryRepository):
    """Simulates a buggy repository that ignores SQL filters to prove Python defense-in-depth."""

    def fetch_cases_for_embedding(self, include_demo, limit=None):
        return list(self.cases)

    def search(self, query_literal, *, include_demo, limit, **kwargs):
        out = []
        for c in self.cases:
            row = dict(c)
            row["similarity"] = 0.95
            out.append(row)
        return out[:limit]


class WS08EligibilityAndIsolationTests(unittest.TestCase):
    def _build_corpus(self):
        cases = [
            make_case("CASE-ELIG-OK", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_A),
            make_case("CASE-ELIG-DRAFT", SYMPTOM, status="DRAFT", elig="demo_only_until_expert_review", organization_id=ORG_A),
            make_case("CASE-ELIG-SUB", SYMPTOM, status="SUBMITTED", elig="demo_only_until_expert_review", organization_id=ORG_A),
            make_case("CASE-ELIG-REJ", SYMPTOM, status="REJECTED", elig="eligible", organization_id=ORG_A),
            make_case("CASE-ELIG-REV", SYMPTOM, status="REVOKED", elig="eligible", organization_id=ORG_A),
            make_case("CASE-ELIG-EXCL", SYMPTOM, status="VERIFIED", elig="excluded", organization_id=ORG_A),
            make_case("CASE-ELIG-VER-DEMO", SYMPTOM, status="VERIFIED", elig="demo_only_until_expert_review", organization_id=ORG_A),
            make_case("CASE-ELIG-DRAFT-ELIG", SYMPTOM, status="DRAFT", elig="eligible", organization_id=ORG_A),
            make_case(
                "CASE-ELIG-DELETED",
                SYMPTOM,
                status="VERIFIED",
                elig="eligible",
                organization_id=ORG_A,
                deleted_at="2026-12-20T00:00:00Z",
            ),
            make_case("CASE-ELIG-ORGB", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_B),
        ]
        svc = EmbeddingService(small_settings(), HashingBackend())
        # Force-embed all rows into shared historical store to prove retrieval/tenant guards block bad rows
        repo = InMemoryRepository(cases, organization_id=ORG_A)
        for c in cases:
            vec = svc.embed_documents([c["symptom_text"]])[0]
            repo.upsert_embedding(
                c,
                to_pgvector_literal(vec),
                {"model": svc.model_name, "dimension": svc.dimension},
            )
        return repo, svc, cases

    def test_only_verified_eligible_non_deleted_same_tenant_appear_in_default_search(self):
        repo, svc, _ = self._build_corpus()
        resp = search_similar_cases(repo, svc, SYMPTOM, include_demo=False, limit=10)
        self.assertEqual([r.case_reference for r in resp.results], ["CASE-ELIG-OK"])
        self.assertEqual(resp.results[0].evidence_level, eligibility.TRUSTED)

    def test_demo_mode_never_leaks_revoked_rejected_excluded_deleted_or_other_tenant(self):
        repo, svc, _ = self._build_corpus()
        resp = search_similar_cases(repo, svc, SYMPTOM, include_demo=True, limit=10)
        refs = {r.case_reference for r in resp.results}
        self.assertEqual(refs, {"CASE-ELIG-OK", "CASE-ELIG-DRAFT", "CASE-ELIG-SUB"})
        for bad in (
            "CASE-ELIG-REJ",
            "CASE-ELIG-REV",
            "CASE-ELIG-EXCL",
            "CASE-ELIG-VER-DEMO",
            "CASE-ELIG-DRAFT-ELIG",
            "CASE-ELIG-DELETED",
            "CASE-ELIG-ORGB",
        ):
            self.assertNotIn(bad, refs)

    def test_revocation_and_soft_delete_immediately_hide_and_withdraw_vectors(self):
        c_ok = make_case("CASE-REV-001", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_A)
        c_del = make_case("CASE-DEL-001", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_A)
        svc = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository([c_ok, c_del], organization_id=ORG_A)
        summary1 = ingest.run_ingestion(repo, svc, include_demo=False)
        self.assertEqual(summary1.embedded, 2)

        # Revoke first, soft-delete second
        c_ok["case_status"] = "REVOKED"
        c_del["deleted_at"] = "2026-12-21T10:00:00Z"

        # Immediately excluded from search even before withdrawal
        resp = search_similar_cases(repo, svc, SYMPTOM, include_demo=False)
        self.assertEqual(resp.status, "NO_RESULTS")
        self.assertEqual(resp.results, [])

        # Re-ingestion with withdraw_ineligible=True clears both vectors
        summary2 = ingest.run_ingestion(repo, svc, include_demo=False, withdraw_ineligible=True)
        self.assertEqual(summary2.selected, 0)
        self.assertEqual(summary2.embedded, 0)
        self.assertEqual(summary2.withdrawn, 2)
        self.assertIsNone(repo.historical[c_ok["case_id"]]["embedding"])
        self.assertIsNone(repo.historical[c_del["case_id"]]["embedding"])

    def test_python_defense_in_depth_blocks_leaky_repository_on_ingest_and_search(self):
        cases = [
            make_case("CASE-LEAK-OK", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_A),
            make_case("CASE-LEAK-REV", SYMPTOM, status="REVOKED", elig="eligible", organization_id=ORG_A),
            make_case("CASE-LEAK-DEL", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_A, deleted_at="2026-12-20T00:00:00Z"),
            make_case("CASE-LEAK-ORGB", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_B),
        ]
        svc = EmbeddingService(small_settings(), HashingBackend())
        leaky = _LeakyRepo(cases, organization_id=ORG_A)

        summary = ingest.run_ingestion(leaky, svc, include_demo=False)
        self.assertEqual(summary.embedded, 1)
        self.assertEqual(set(leaky.historical.keys()), {cases[0]["case_id"]})

        resp = search_similar_cases(leaky, svc, SYMPTOM, include_demo=False, limit=10)
        self.assertEqual([r.case_reference for r in resp.results], ["CASE-LEAK-OK"])

    def test_embed_single_case_blocks_ineligible_deleted_and_other_tenant(self):
        cases = [
            make_case("CASE-SGL-OK", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_A),
            make_case("CASE-SGL-REV", SYMPTOM, status="REVOKED", elig="eligible", organization_id=ORG_A),
            make_case("CASE-SGL-DEL", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_A, deleted_at="2026-12-20T00:00:00Z"),
            make_case("CASE-SGL-ORGB", SYMPTOM, status="VERIFIED", elig="eligible", organization_id=ORG_B),
        ]
        svc = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository(cases, organization_id=ORG_A)

        self.assertTrue(ingest.embed_single_case(repo, svc, cases[0]["case_id"])["indexed"])
        self.assertEqual(ingest.embed_single_case(repo, svc, cases[1]["case_id"]), {"indexed": False, "case_id": cases[1]["case_id"], "reason": "NOT_ELIGIBLE"})
        self.assertEqual(ingest.embed_single_case(repo, svc, cases[2]["case_id"]), {"indexed": False, "case_id": cases[2]["case_id"], "reason": "NOT_FOUND"})
        self.assertEqual(ingest.embed_single_case(repo, svc, cases[3]["case_id"]), {"indexed": False, "case_id": cases[3]["case_id"], "reason": "NOT_FOUND"})

    def test_postgres_repository_sql_enforces_eligibility_deleted_at_and_withdrawal(self):
        conn = _Conn(_Cursor([], ["case_id"]))
        repo = PostgresRepository(conn, ORG_A)

        repo.fetch_cases_for_embedding(include_demo=False)
        sql_fetch, _ = conn.calls[-1]
        self.assertIn("c.deleted_at IS NULL", sql_fetch)
        self.assertIn("c.case_status IN ('VERIFIED')", sql_fetch)
        self.assertIn("c.retrieval_eligibility = 'eligible'", sql_fetch)

        repo.withdraw_ineligible(include_demo=False)
        sql_wd, _ = conn.calls[-1]
        self.assertIn("c.deleted_at IS NOT NULL OR NOT", sql_wd)
        self.assertIn("embedded_at = NULL", sql_wd)

        repo.search("[0.1,0.2]", include_demo=False, limit=3, embedding_model="intfloat/multilingual-e5-small", embedding_dimension=384)
        sql_search, params = conn.calls[-1]
        self.assertIn("c.deleted_at IS NULL", sql_search)
        self.assertIn("h.status = c.case_status", sql_search)
        self.assertIn("c.case_status IN ('VERIFIED')", sql_search)
        self.assertIn("c.retrieval_eligibility = 'eligible'", sql_search)
        self.assertIn("c.organization_id", sql_search)
        self.assertEqual(params["emb_model"], "intfloat/multilingual-e5-small")
        self.assertEqual(params["emb_dim"], 384)


if __name__ == "__main__":
    unittest.main()
