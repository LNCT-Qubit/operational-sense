"""Tests for Task 8.1 & 8.6 embedding status & provenance report."""
from __future__ import annotations

import unittest

from retrieval import ingest
from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.provenance_report import audit_provenance, render_provenance_markdown
from retrieval.text_builder import TEXT_BUILDER_VERSION, build_case_text, text_sha256
from tests.fakes import HashingBackend, InMemoryRepository, make_case, small_settings

ORG_A = "11111111-1111-4111-8111-111111111111"


class WS08ProvenanceReportTests(unittest.TestCase):
    def test_clean_trusted_corpus_reports_ready_with_zero_anomalies(self):
        cases = [
            make_case("CASE-PR-001", "pump bearing overheating", organization_id=ORG_A),
            make_case("CASE-PR-002", "pump seal leaking", organization_id=ORG_A),
        ]
        settings = small_settings(model="intfloat/multilingual-e5-small", dimension=256)
        svc = EmbeddingService(settings, HashingBackend(256))
        repo = InMemoryRepository(cases, column_dim=256, organization_id=ORG_A)
        ingest.run_ingestion(repo, svc, include_demo=False)

        report = audit_provenance(repo, settings, organization_id=ORG_A)
        self.assertEqual(report["status"], "OK")
        self.assertTrue(report["ready_for_trusted_search"])
        self.assertFalse(report["holds_mock_vectors"])
        self.assertEqual(report["counts"]["trusted_eligible_cases"], 2)
        self.assertEqual(report["counts"]["trusted_cases_with_vector"], 2)
        self.assertEqual(report["counts"]["trusted_cases_missing_vector"], 0)
        self.assertTrue(all(len(v) == 0 for v in report["anomalies"].values()))

        md = render_provenance_markdown(report)
        self.assertIn("intfloat/multilingual-e5-small", md)
        self.assertIn("`ready_for_trusted_search`", md.replace("Ready for trusted search:", "`ready_for_trusted_search`:"))

    def test_detects_mock_wrong_model_wrong_dim_stale_hash_and_deleted_vectors(self):
        c_mock = make_case("CASE-ANOM-MOCK", "bearing hot", organization_id=ORG_A)
        c_model = make_case("CASE-ANOM-MODEL", "bearing hot", organization_id=ORG_A)
        c_dim = make_case("CASE-ANOM-DIM", "bearing hot", organization_id=ORG_A)
        c_hash = make_case("CASE-ANOM-HASH", "bearing hot", organization_id=ORG_A)
        c_del = make_case("CASE-ANOM-DEL", "bearing hot", organization_id=ORG_A, deleted_at="2026-12-20T00:00:00Z")
        c_miss = make_case("CASE-ANOM-MISS", "bearing hot", organization_id=ORG_A)

        target_settings = small_settings(model="intfloat/multilingual-e5-small", dimension=384)
        svc = EmbeddingService(target_settings, HashingBackend(384))
        repo = InMemoryRepository(
            [c_mock, c_model, c_dim, c_hash, c_del, c_miss],
            column_dim=384,
            organization_id=ORG_A,
        )
        vec384 = to_pgvector_literal(svc.embed_documents([build_case_text(c_mock)])[0])
        good_sha = text_sha256(build_case_text(c_mock))

        repo.upsert_embedding(c_mock, vec384, {"model": "fake-hashing-384", "dimension": 384, "text_sha256": good_sha, "text_version": TEXT_BUILDER_VERSION})
        repo.upsert_embedding(c_model, vec384, {"model": "other/model", "dimension": 384, "text_sha256": good_sha, "text_version": TEXT_BUILDER_VERSION})
        repo.upsert_embedding(c_dim, to_pgvector_literal([0.1] * 256), {"model": target_settings.model, "dimension": 256, "text_sha256": good_sha, "text_version": TEXT_BUILDER_VERSION})
        repo.upsert_embedding(c_hash, vec384, {"model": target_settings.model, "dimension": 384, "text_sha256": "outdated-sha", "text_version": "symptom-side-v1"})
        repo.upsert_embedding(c_del, vec384, {"model": target_settings.model, "dimension": 384, "text_sha256": good_sha, "text_version": TEXT_BUILDER_VERSION})

        report = audit_provenance(repo, target_settings, organization_id=ORG_A)
        self.assertFalse(report["ready_for_trusted_search"])
        self.assertTrue(report["holds_mock_vectors"])
        self.assertEqual(report["anomalies"]["mock_vectors"], ["CASE-ANOM-MOCK"])
        self.assertEqual(report["anomalies"]["wrong_model"], ["CASE-ANOM-MOCK", "CASE-ANOM-MODEL"])
        self.assertEqual(report["anomalies"]["wrong_dimension"], ["CASE-ANOM-DIM"])
        self.assertEqual(report["anomalies"]["stale_text_hash"], ["CASE-ANOM-HASH"])
        self.assertEqual(report["anomalies"]["stale_text_version"], ["CASE-ANOM-HASH"])
        self.assertEqual(report["anomalies"]["deleted_with_vector"], ["CASE-ANOM-DEL"])
        self.assertEqual(report["counts"]["trusted_cases_missing_vector"], 1)

    def test_not_run_markdown_does_not_fabricate_numbers(self):
        md = render_provenance_markdown({
            "status": "NOT_RUN",
            "generated_at": "2026-12-22T00:00:00Z",
            "reason": "Database unavailable",
            "expected": {
                "model": "intfloat/multilingual-e5-small",
                "dimension": 384,
                "query_prefix": "query: ",
                "document_prefix": "passage: ",
                "text_builder_version": TEXT_BUILDER_VERSION,
            },
        })
        self.assertIn("NOT_RUN", md)
        self.assertIn("No live database counts", md)

    def test_detects_missing_or_mismatched_model_revision(self):
        c_ok = make_case("CASE-REV-OK", "bearing hot", organization_id=ORG_A)
        c_miss = make_case("CASE-REV-MISS", "bearing hot", organization_id=ORG_A)
        c_bad = make_case("CASE-REV-BAD", "bearing hot", organization_id=ORG_A)
        target_settings = small_settings(
            model="intfloat/multilingual-e5-small",
            dimension=384,
            model_revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
        )
        svc = EmbeddingService(target_settings, HashingBackend(384))
        repo = InMemoryRepository([c_ok, c_miss, c_bad], column_dim=384, organization_id=ORG_A)
        vec384 = to_pgvector_literal(svc.embed_documents([build_case_text(c_ok)])[0])
        good_sha = text_sha256(build_case_text(c_ok))

        repo.upsert_embedding(c_ok, vec384, {
            "model": target_settings.model,
            "model_revision": target_settings.model_revision,
            "dimension": 384,
            "text_sha256": good_sha,
            "text_version": TEXT_BUILDER_VERSION,
        })
        repo.upsert_embedding(c_miss, vec384, {
            "model": target_settings.model,
            "dimension": 384,
            "text_sha256": good_sha,
            "text_version": TEXT_BUILDER_VERSION,
        })
        repo.upsert_embedding(c_bad, vec384, {
            "model": target_settings.model,
            "model_revision": "0000000000000000000000000000000000000000",
            "dimension": 384,
            "text_sha256": good_sha,
            "text_version": TEXT_BUILDER_VERSION,
        })

        report = audit_provenance(repo, target_settings, organization_id=ORG_A)
        self.assertFalse(report["ready_for_trusted_search"])
        self.assertEqual(report["anomalies"]["missing_or_mismatched_revision"], ["CASE-REV-BAD", "CASE-REV-MISS"])
        self.assertEqual(report["expected"]["model_revision"], "614241f622f53c4eeff9890bdc4f31cfecc418b3")
        md = render_provenance_markdown(report)
        self.assertIn("614241f622f53c4eeff9890bdc4f31cfecc418b3", md)


if __name__ == "__main__":
    unittest.main()
