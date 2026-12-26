"""Offline unit tests for retrieval.server (stdlib HTTP bridge) and Sprint 4 comparison runner."""
from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import contextmanager

from retrieval import evaluate
from retrieval.embedder import EmbeddingService
from retrieval.ingest import run_ingestion
from retrieval.server import RetrievalHTTPServer
from tests.fakes import HashingBackend, InMemoryRepository, make_case, small_settings

ORG_A = "11111111-1111-4111-8111-111111111111"
ORG_B = "22222222-2222-4222-8222-222222222222"
TOKEN = "internal-test-secret-token"


_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _request(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with _DIRECT_OPENER.open(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class _FakeSentenceTransformerBackend(HashingBackend):
    def __init__(self):
        super().__init__()
        self._model = None  # mimics lazy SentenceTransformer load state

    def encode(self, texts):
        self._model = True
        return super().encode(texts)


class RetrievalServerTests(unittest.TestCase):
    def setUp(self):
        self.cases = [
            make_case(
                "CASE-PUMP-001",
                "Pump bearing housing overheating and grinding noise",
                cls="EQ-PUMP",
                subsystem_id=1,
                organization_id=ORG_A,
                confirmed_count=16,
                rejected_count=2,
                primary_suspected_cause="Dry bearing",
            ),
            make_case(
                "CASE-PUMP-002",
                "Pump seal leaking water dripping on shaft baseplate",
                cls="EQ-PUMP",
                subsystem_id=2,
                organization_id=ORG_A,
                confirmed_count=8,
                rejected_count=2,
                primary_suspected_cause="Mechanical seal wear",
            ),
            make_case(
                "CASE-PUMP-DRAFT",
                "Pump bearing noise unverified draft",
                cls="EQ-PUMP",
                subsystem_id=1,
                status="DRAFT",
                elig="demo_only_until_expert_review",
                organization_id=ORG_A,
            ),
            make_case(
                "CASE-PUMP-DEL",
                "Pump bearing noise soft deleted",
                cls="EQ-PUMP",
                subsystem_id=1,
                organization_id=ORG_A,
                deleted_at="2026-12-01T00:00:00Z",
            ),
            make_case(
                "CASE-ORG-B",
                "Pump bearing overheating tenant B secret",
                cls="EQ-PUMP",
                subsystem_id=1,
                organization_id=ORG_B,
            ),
        ]

        self.service = EmbeddingService(small_settings(), _FakeSentenceTransformerBackend())
        # Pre-seed embeddings in shared state via one global in-memory repo, then scope reads per tenant
        seed_repo = InMemoryRepository(self.cases)
        run_ingestion(seed_repo, self.service, include_demo=False)
        # Re-reset _model to simulate lazy startup (no model loaded yet before first query)
        self.service.backend._model = None

        self.shared_historical = seed_repo.historical
        self.shared_audit = seed_repo.audit
        self.steps = {
            self.cases[0]["case_id"]: [
                {
                    "case_id": self.cases[0]["case_id"],
                    "step_number": 1,
                    "tier": 1,
                    "diagnostic_question": "Inspect bearing housing grease & external temperature",
                    "check_measurement": "Visual & IR temp gun check on bearing housing",
                    "required_instrument": "IR thermometer",
                    "safety_warning": "Avoid rotating coupling",
                    "supervisor_approval_required": False,
                },
                {
                    "case_id": self.cases[0]["case_id"],
                    "step_number": 2,
                    "tier": 3,
                    "diagnostic_question": "Open bearing cover",
                    "check_measurement": "Intrusive bearing raceway inspection",
                    "required_instrument": "Puller",
                    "safety_warning": "Full LOTO required",
                    "supervisor_approval_required": True,
                },
            ]
        }

        cases = self.cases
        historical = self.shared_historical
        audit = self.shared_audit
        steps = self.steps

        @contextmanager
        def repo_factory(org_id: str):
            r = InMemoryRepository(cases, organization_id=org_id)
            r.historical = historical
            r.audit = audit
            r.steps = steps
            yield r

        self.server = RetrievalHTTPServer(
            ("127.0.0.1", 0),
            emb_settings=self.service.settings,
            internal_token=TOKEN,
            embedding_service=self.service,
            repo_factory=repo_factory,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_health_does_not_load_model_and_auth_enforced(self):
        status, body = _request(f"{self.base_url}/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertFalse(body["model_loaded"])

        status_unauth, err_unauth = _request(
            f"{self.base_url}/internal/retrieval/search",
            method="POST",
            body={"organization_id": ORG_A, "query": "bearing hot"},
        )
        self.assertEqual(status_unauth, 401)
        self.assertEqual(err_unauth["error"]["code"], "UNAUTHORIZED")

        status_bad_org, err_bad_org = _request(
            f"{self.base_url}/internal/retrieval/search",
            method="POST",
            headers={"X-Internal-Token": TOKEN},
            body={"organization_id": "not-a-uuid", "query": "bearing hot"},
        )
        self.assertEqual(status_bad_org, 400)
        self.assertEqual(err_bad_org["error"]["code"], "INVALID_BODY")

    def test_search_strict_relaxed_isolation_and_keyword_mode(self):
        status, res = _request(
            f"{self.base_url}/internal/retrieval/search",
            method="POST",
            headers={"X-Internal-Token": TOKEN},
            body={
                "organization_id": ORG_A,
                "query": "pump bearing overheating seal",
                "equipment_class_id": "EQ-PUMP",
                "subsystem_id": 1,
                "top_k": 3,
                "include_relaxed": True,
                "include_steps": True,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["strict_count"], 1)
        self.assertTrue(res["relaxed"])
        self.assertIn("Similarity ≠ Diagnosis", res["notice"])
        self.assertEqual(res["evidence_strength"], "Strong")
        self.assertTrue(res["collision_detected"])
        refs = [m["case_reference"] for m in res["matches"]]
        self.assertEqual(refs, ["CASE-PUMP-001", "CASE-PUMP-002"])
        self.assertNotIn("CASE-PUMP-DRAFT", refs)
        self.assertNotIn("CASE-PUMP-DEL", refs)
        self.assertNotIn("CASE-ORG-B", refs)
        self.assertFalse(res["matches"][0]["relaxed"])
        self.assertTrue(res["matches"][1]["relaxed"])
        self.assertTrue(res["matches"][1]["informational_only"])
        self.assertEqual(len(res["matches"][0]["diagnostic_steps"]), 2)
        self.assertTrue(all("probability" not in m for m in res["matches"]))

        # Keyword baseline mode
        kw_status, kw_res = _request(
            f"{self.base_url}/internal/retrieval/search",
            method="POST",
            headers={"X-Internal-Token": TOKEN},
            body={
                "organization_id": ORG_A,
                "query": "bearing overheating",
                "equipment_class_id": "EQ-PUMP",
                "mode": "keyword_baseline",
                "top_k": 3,
            },
        )
        self.assertEqual(kw_status, 200)
        self.assertEqual(kw_res["mode"], "keyword_baseline")
        self.assertEqual([m["case_reference"] for m in kw_res["matches"]], ["CASE-PUMP-001"])

    def test_embed_case_quarantine_and_next_check_endpoint(self):
        # Verified case in ORG_A embeds cleanly
        st1, emb1 = _request(
            f"{self.base_url}/internal/retrieval/embed-case",
            method="POST",
            headers={"X-Internal-Token": TOKEN},
            body={"organization_id": ORG_A, "case_id": self.cases[0]["case_id"]},
        )
        self.assertEqual(st1, 200)
        self.assertTrue(emb1["indexed"])

        # Draft case is refused by quarantine check
        st2, emb2 = _request(
            f"{self.base_url}/internal/retrieval/embed-case",
            method="POST",
            headers={"X-Internal-Token": TOKEN},
            body={"organization_id": ORG_A, "case_id": self.cases[2]["case_id"]},
        )
        self.assertEqual(st2, 200)
        self.assertFalse(emb2["indexed"])
        self.assertEqual(emb2["reason"], "NOT_ELIGIBLE")

        # Tenant isolation: ORG_A cannot embed ORG_B case
        st3, emb3 = _request(
            f"{self.base_url}/internal/retrieval/embed-case",
            method="POST",
            headers={"X-Internal-Token": TOKEN},
            body={"organization_id": ORG_A, "case_id": self.cases[4]["case_id"]},
        )
        self.assertEqual(st3, 200)
        self.assertFalse(emb3["indexed"])
        self.assertEqual(emb3["reason"], "NOT_FOUND")

        # Next check endpoint returns ONE check + safety banner
        nc_status, nc_body = _request(
            f"{self.base_url}/internal/retrieval/next-check",
            method="POST",
            headers={"X-Internal-Token": TOKEN},
            body={
                "organization_id": ORG_A,
                "matched_case_ids": [self.cases[0]["case_id"], self.cases[1]["case_id"]],
                "completed_steps": [],
            },
        )
        self.assertEqual(nc_status, 200)
        self.assertEqual(nc_body["tier"], 1)
        self.assertIn("Diagnosis is not confirmed", nc_body["safety_banner"])
        self.assertIn("CASE-PUMP-001", nc_body["cited_case_ids"])

    def test_sprint4_keyword_comparison_runner_and_not_run_report(self):
        repo = InMemoryRepository(self.cases[:2], organization_id=ORG_A)
        run_ingestion(repo, self.service, include_demo=False)
        ds = {
            "queries": [
                {
                    "id": "Q1",
                    "category": "near_exact",
                    "query": "bearing overheating grinding",
                    "expected_case_ids": ["CASE-PUMP-001"],
                    "filters": {"equipment_class_id": "EQ-PUMP"},
                },
                {
                    "id": "Q2",
                    "category": "irrelevant",
                    "trap_type": "no_evidence",
                    "query": "coffee machine jam",
                    "expected_case_ids": [],
                    "filters": {},
                },
            ]
        }
        cmp_res = evaluate.run_keyword_comparison(repo, self.service, ds, include_demo=False)
        self.assertEqual(cmp_res["n_scored"], 1)
        self.assertEqual(cmp_res["hybrid"]["mrr"], 1.0)
        self.assertEqual(cmp_res["traps"]["no_evidence_groundedness_rate"], 1.0)

        not_run = evaluate.render_comparison_report("NOT RUN", dataset_label="test", dataset_sha="abc", reason="no db")
        self.assertIn("NOT RUN", not_run)
        self.assertNotIn("Relative Lift |", not_run)


if __name__ == "__main__":
    unittest.main()
