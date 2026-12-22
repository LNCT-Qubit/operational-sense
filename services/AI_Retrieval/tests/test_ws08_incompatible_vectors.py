"""Task 8.5 tests: missing and incompatible vectors (NULL, wrong model, wrong dimension, stale text hash)."""
from __future__ import annotations

import os
import unittest

from retrieval import ingest
from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.errors import DimensionMismatchError, MockEmbeddingError
from retrieval.repository import PostgresRepository
from retrieval.search import search_similar_cases
from retrieval.text_builder import TEXT_BUILDER_VERSION, build_case_text, text_sha256
from tests.common import DATABASE_DIR
from tests.fakes import HashingBackend, InMemoryRepository, WrongDimensionBackend, make_case, small_settings
from tests.test_repository_sql import _Conn, _Cursor

ORG_A = "11111111-1111-4111-8111-111111111111"
SYMPTOM = "pump bearing hot grinding noise"


class WS08IncompatibleVectorsTests(unittest.TestCase):
    def test_null_embedding_row_and_missing_historical_row_excluded_until_embedded(self):
        c1 = make_case("CASE-NULL-001", SYMPTOM, organization_id=ORG_A)
        c2 = make_case("CASE-NULL-002", SYMPTOM + " loud", organization_id=ORG_A)
        svc = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository([c1, c2], organization_id=ORG_A)

        # c1 has a historical_case row with embedding=None; c2 has no historical_case row at all
        repo.historical[c1["case_id"]] = {
            "status": "VERIFIED",
            "embedding": None,
            "embedding_model": None,
            "embedding_dimension": None,
            "embedding_text_sha256": None,
            "embedding_text_version": None,
        }

        resp = search_similar_cases(repo, svc, SYMPTOM)
        self.assertEqual(resp.status, "NO_RESULTS")
        self.assertEqual(resp.results, [])

        # Ingestion embeds both missing/NULL rows cleanly without duplicates
        summary = ingest.run_ingestion(repo, svc)
        self.assertEqual((summary.selected, summary.embedded, summary.stale_replaced), (2, 2, 0))
        resp_after = search_similar_cases(repo, svc, SYMPTOM)
        self.assertEqual({r.case_reference for r in resp_after.results}, {"CASE-NULL-001", "CASE-NULL-002"})

    def test_wrong_or_missing_model_excluded_from_search_and_replaced_on_reingest(self):
        c_good = make_case("CASE-MDL-GOOD", SYMPTOM, organization_id=ORG_A)
        c_wrong = make_case("CASE-MDL-WRONG", SYMPTOM, organization_id=ORG_A)
        c_none = make_case("CASE-MDL-NONE", SYMPTOM, organization_id=ORG_A)

        svc = EmbeddingService(small_settings(model="model-v2"), HashingBackend())
        repo = InMemoryRepository([c_good, c_wrong, c_none], organization_id=ORG_A)
        vec_lit = to_pgvector_literal(svc.embed_documents([build_case_text(c_good)])[0])

        repo.upsert_embedding(
            c_good,
            vec_lit,
            {"model": "model-v2", "dimension": svc.dimension, "text_sha256": "h1", "text_version": TEXT_BUILDER_VERSION},
        )
        repo.upsert_embedding(
            c_wrong,
            vec_lit,
            {"model": "model-v1", "dimension": svc.dimension, "text_sha256": "h2", "text_version": TEXT_BUILDER_VERSION},
        )
        repo.upsert_embedding(
            c_none,
            vec_lit,
            {"model": None, "dimension": svc.dimension, "text_sha256": "h3", "text_version": TEXT_BUILDER_VERSION},
        )

        resp = search_similar_cases(repo, svc, SYMPTOM, limit=10)
        self.assertEqual([r.case_reference for r in resp.results], ["CASE-MDL-GOOD"])

        # Re-ingestion detects all 3 stale/mismatched provenance rows (wrong model, missing model, old hash)
        summary = ingest.run_ingestion(repo, svc)
        self.assertEqual(summary.embedded, 3)
        self.assertEqual(summary.stale_replaced, 3)
        self.assertEqual(
            {h["embedding_model"] for h in repo.historical.values()},
            {"model-v2"},
        )

    def test_wrong_dimension_vector_or_metadata_excluded_and_aborts_pipeline(self):
        c_good = make_case("CASE-DIM-GOOD", SYMPTOM, organization_id=ORG_A)
        c_bad_vec = make_case("CASE-DIM-BAD-VEC", SYMPTOM, organization_id=ORG_A)
        c_bad_meta = make_case("CASE-DIM-BAD-META", SYMPTOM, organization_id=ORG_A)

        svc = EmbeddingService(small_settings(dimension=256), HashingBackend(256))
        repo = InMemoryRepository([c_good, c_bad_vec, c_bad_meta], column_dim=256, organization_id=ORG_A)

        good_vec = svc.embed_documents([build_case_text(c_good)])[0]
        repo.upsert_embedding(c_good, to_pgvector_literal(good_vec), {"model": svc.model_name, "dimension": 256})
        # Inject a 128-d vector with matching model name (wrong actual vector length)
        repo.upsert_embedding(c_bad_vec, to_pgvector_literal([0.1] * 128), {"model": svc.model_name, "dimension": 128})
        # Inject a 256-d vector whose metadata claims 384 (provenance mismatch)
        repo.upsert_embedding(c_bad_meta, to_pgvector_literal(good_vec), {"model": svc.model_name, "dimension": 384})

        resp = search_similar_cases(repo, svc, SYMPTOM, limit=10)
        self.assertEqual([r.case_reference for r in resp.results], ["CASE-DIM-GOOD"])

        # Mismatched DB column or backend output aborts loudly before DB writes
        mismatch_repo = InMemoryRepository([c_good], column_dim=384, organization_id=ORG_A)
        with self.assertRaises(DimensionMismatchError):
            ingest.run_ingestion(mismatch_repo, svc)
        with self.assertRaises(DimensionMismatchError):
            search_similar_cases(mismatch_repo, svc, SYMPTOM)
        with self.assertRaises(DimensionMismatchError):
            ingest.run_ingestion(repo, EmbeddingService(small_settings(dimension=256), WrongDimensionBackend()))

    def test_stale_text_hash_and_text_version_detected_and_reembedded(self):
        c1 = make_case("CASE-HASH-001", "bearing overheating at drive end", organization_id=ORG_A)
        svc = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository([c1], organization_id=ORG_A)

        first = ingest.run_ingestion(repo, svc)
        self.assertEqual((first.embedded, first.stale_replaced), (1, 0))
        old_hash = repo.historical[c1["case_id"]]["embedding_text_sha256"]
        self.assertEqual(old_hash, text_sha256(build_case_text(c1)))

        # Rerunning unchanged case counts 0 stale_replaced
        unchanged = ingest.run_ingestion(repo, svc)
        self.assertEqual((unchanged.embedded, unchanged.stale_replaced), (1, 0))

        # Editing an embedded field changes text_sha256 -> detected as stale and replaced
        c1["symptom_text"] = "bearing overheating at drive end with metallic knock"
        after_edit = ingest.run_ingestion(repo, svc)
        self.assertEqual((after_edit.embedded, after_edit.stale_replaced), (1, 1))
        new_hash = repo.historical[c1["case_id"]]["embedding_text_sha256"]
        self.assertNotEqual(old_hash, new_hash)
        self.assertEqual(new_hash, text_sha256(build_case_text(c1)))

        # Older text_version stored in DB -> detected as stale and replaced
        repo.historical[c1["case_id"]]["embedding_text_version"] = "symptom-side-v1"
        after_ver = ingest.run_ingestion(repo, svc)
        self.assertEqual((after_ver.embedded, after_ver.stale_replaced), (1, 1))
        self.assertEqual(repo.historical[c1["case_id"]]["embedding_text_version"], TEXT_BUILDER_VERSION)

    def test_postgres_sql_and_migration_constraints_guard_null_mock_and_dimension(self):
        conn = _Conn(_Cursor([], ["case_id"]))
        repo = PostgresRepository(conn, ORG_A)
        repo.search(
            "[0.1,0.2]",
            include_demo=False,
            limit=3,
            embedding_model="intfloat/multilingual-e5-small",
            embedding_dimension=384,
        )
        sql, params = conn.calls[-1]
        self.assertIn("h.embedding IS NOT NULL", sql)
        self.assertIn("h.embedding_model = %(emb_model)s", sql)
        self.assertIn("h.embedding_dimension = %(emb_dim)s AND vector_dims(h.embedding) = %(emb_dim)s", sql)
        self.assertEqual(params["emb_dim"], 384)

        # Mock vectors cannot enter PostgresRepository
        mock_svc = EmbeddingService(small_settings(), HashingBackend())
        with self.assertRaises(MockEmbeddingError):
            ingest.run_ingestion(repo, mock_svc)
        with self.assertRaises(MockEmbeddingError):
            search_similar_cases(repo, mock_svc, SYMPTOM)

        # Migration 014 enforces provenance and non-mock constraints at DB level
        mig_014 = os.path.join(DATABASE_DIR, "migrations", "014_embedding_metadata.sql")
        mig_sql = open(mig_014, encoding="utf-8").read()
        self.assertIn("chk_embedding_has_provenance", mig_sql)
        self.assertIn("embedding_dimension = vector_dims(embedding)", mig_sql)
        self.assertIn("embedding_text_sha256 IS NOT NULL", mig_sql)
        self.assertIn("chk_embedding_not_mock", mig_sql)


if __name__ == "__main__":
    unittest.main()
