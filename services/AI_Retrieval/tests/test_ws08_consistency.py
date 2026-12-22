"""Task 8.7 tests: query & document consistency (model, prefix, normalisation, dimension)."""
from __future__ import annotations

import math
import unittest
from pathlib import Path

from retrieval import ingest, search
from retrieval.consistency import (
    check_l2_unit_norm,
    run_consistency_check,
    verify_repo_yaml_and_sql_alignment,
    verify_settings_consistency,
)
from retrieval.embedder import EmbeddingService
from retrieval.embedding_config import (
    DEFAULT_DIMENSION,
    DEFAULT_DOCUMENT_PREFIX,
    DEFAULT_MODEL,
    DEFAULT_QUERY_PREFIX,
    EmbeddingSettings,
    load_embedding_settings,
)
from retrieval.errors import DimensionMismatchError, EmbeddingUnavailableError
from retrieval.text_builder import TEXT_BUILDER_VERSION, build_case_text, text_sha256
from tests.common import DATABASE_DIR, ROOT
from tests.fakes import HashingBackend, InMemoryRepository, make_case, small_settings


class _UnnormalizedBackend:
    """Returns non-unit vectors so tests can verify EmbeddingService enforces L2 normalization."""

    is_mock = True

    def __init__(self, dim: int = 384):
        self.dim = dim
        self.seen_texts: list[str] = []

    def encode(self, texts):
        out = []
        for idx, t in enumerate(texts, start=1):
            self.seen_texts.append(t)
            vec = [0.0] * self.dim
            vec[0] = 10.0 * idx
            vec[1] = 25.0
            out.append(vec)
        return out


class WS08ConsistencyTests(unittest.TestCase):
    def test_default_model_prefix_dimension_and_yaml_sql_alignment(self):
        settings = load_embedding_settings(load_env_file=False)
        self.assertEqual(settings.model, DEFAULT_MODEL)
        self.assertEqual(settings.model, "intfloat/multilingual-e5-small")
        self.assertEqual(settings.dimension, DEFAULT_DIMENSION)
        self.assertEqual(settings.dimension, 384)
        self.assertEqual(settings.query_prefix, DEFAULT_QUERY_PREFIX)
        self.assertEqual(settings.document_prefix, DEFAULT_DOCUMENT_PREFIX)
        self.assertEqual(settings.query_prefix, "query: ")
        self.assertEqual(settings.document_prefix, "passage: ")

        self.assertEqual(verify_settings_consistency(settings, require_real_model=True), [])
        self.assertEqual(verify_repo_yaml_and_sql_alignment(Path(ROOT), Path(DATABASE_DIR)), [])

    def test_e5_missing_or_swapped_prefixes_flagged(self):
        no_q_prefix = EmbeddingSettings(model="intfloat/multilingual-e5-small", dimension=384, query_prefix="")
        errs = verify_settings_consistency(no_q_prefix)
        self.assertTrue(any("query_prefix" in e for e in errs))

        same_prefix = EmbeddingSettings(
            model="intfloat/multilingual-e5-small",
            dimension=384,
            query_prefix="query: ",
            document_prefix="query: ",
        )
        errs_same = verify_settings_consistency(same_prefix)
        self.assertTrue(any("document_prefix" in e for e in errs_same))
        self.assertTrue(any("distinct" in e for e in errs_same))

    def test_mock_model_name_rejected_when_real_required(self):
        errs = verify_settings_consistency(small_settings(), require_real_model=True)
        self.assertTrue(any("forbidden in real mode" in e for e in errs))

    def test_query_and_document_prefixes_and_l2_normalization_match(self):
        backend = _UnnormalizedBackend(dim=384)
        settings = small_settings(model="intfloat/multilingual-e5-small", dimension=384)
        service = EmbeddingService(settings, backend=backend)

        case = make_case("CASE-87-001", "Pump bearing housing hot with grinding noise")
        doc_text = build_case_text(case)
        self.assertIsNotNone(doc_text)
        doc_vec = service.embed_documents([doc_text])[0]
        qry_vec = service.embed_query("pump bearing hot grinding noise")

        self.assertTrue(backend.seen_texts[0].startswith("passage: "))
        self.assertTrue(backend.seen_texts[1].startswith("query: "))
        self.assertEqual(len(doc_vec), 384)
        self.assertEqual(len(qry_vec), 384)
        self.assertAlmostEqual(check_l2_unit_norm(doc_vec), 1.0, places=6)
        self.assertAlmostEqual(check_l2_unit_norm(qry_vec), 1.0, places=6)

        dot = sum(a * b for a, b in zip(doc_vec, qry_vec))
        norm_prod = math.sqrt(sum(a * a for a in doc_vec)) * math.sqrt(sum(b * b for b in qry_vec))
        self.assertAlmostEqual(dot, dot / norm_prod, places=6)

    def test_run_consistency_check_passes_with_aligned_repo_and_detects_db_mismatch(self):
        svc = EmbeddingService(small_settings(dimension=384), HashingBackend(384))
        aligned_repo = InMemoryRepository([], column_dim=384)
        report = run_consistency_check(svc, repo=aligned_repo, require_real_model=False)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.text_builder_version, TEXT_BUILDER_VERSION)

        mismatched_repo = InMemoryRepository([], column_dim=768)
        bad_report = run_consistency_check(svc, repo=mismatched_repo, require_real_model=False)
        self.assertFalse(bad_report.ok)
        self.assertTrue(any("vector(768)" in e for e in bad_report.errors))

    def test_search_and_ingest_both_reject_db_column_dimension_mismatch(self):
        case = make_case("CASE-87-002", "Compressor discharge high temperature")
        svc = EmbeddingService(small_settings(dimension=256), HashingBackend(256))
        repo = InMemoryRepository([case], column_dim=384)

        with self.assertRaises(DimensionMismatchError):
            ingest.run_ingestion(repo, svc)
        with self.assertRaises(DimensionMismatchError):
            search.search_similar_cases(repo, svc, "compressor high temperature")

    def test_check_l2_unit_norm_rejects_unnormalized_zero_and_nan(self):
        with self.assertRaises(EmbeddingUnavailableError):
            check_l2_unit_norm([2.0, 0.0, 0.0])
        with self.assertRaises(EmbeddingUnavailableError):
            check_l2_unit_norm([0.0, 0.0, 0.0])
        with self.assertRaises(EmbeddingUnavailableError):
            check_l2_unit_norm([1.0, float("nan")])

    def test_case_text_hash_and_whitespace_normalization_deterministic(self):
        c1 = make_case("CASE-87-003", "  pump   seal   leaking \n water ")
        c2 = make_case("CASE-87-003", "pump seal leaking water")
        t1 = build_case_text(c1)
        t2 = build_case_text(c2)
        self.assertEqual(t1, t2)
        self.assertEqual(text_sha256(t1), text_sha256(t2))


if __name__ == "__main__":
    unittest.main()
