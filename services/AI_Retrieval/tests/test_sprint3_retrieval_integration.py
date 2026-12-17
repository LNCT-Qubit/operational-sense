"""Sprint 3 Domain 3 integration tests covering A2 ranking, A3 S3-05 relaxed/context lane, and A5 S3-12 revocation."""
from __future__ import annotations

import unittest
import uuid

from retrieval import ingest
from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.errors import InvalidQueryError, StorageError
from retrieval.ranking import rank_eligible_candidates
from retrieval.repository import PostgresRepository
from retrieval.search import (
    BACKGROUND_NOTICE,
    RELAXED_NOTICE,
    search_similar_cases,
    search_with_relaxed_lane,
)
from tests.fakes import HashingBackend, InMemoryRepository, make_case, small_settings
from tests.test_repository_sql import _Conn, _Cursor


ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"


def _build_corpus():
    cases = [
        # Strict EQ-PUMP subsystem 101 (3 cases)
        make_case("CASE-P-101-A", "pump bearing hot grinding noise steady", cls="EQ-PUMP", subsystem_id=101,
                  organization_id=ORG_A, model_designation="KSB-ETA-100"),
        make_case("CASE-P-101-B", "pump bearing hot whine vibration", cls="EQ-PUMP", subsystem_id=101,
                  organization_id=ORG_A, model_designation="KSB-ETA-200"),
        make_case("CASE-P-101-C", "pump bearing warm startup hum", cls="EQ-PUMP", subsystem_id=101,
                  organization_id=ORG_A, model_designation=None),
        # Same class EQ-PUMP, different or NULL subsystem (relaxed candidates)
        make_case("CASE-P-202-REL", "pump bearing seal vibration hot", cls="EQ-PUMP", subsystem_id=202,
                  organization_id=ORG_A, model_designation="KSB-ETA-100"),
        make_case("CASE-P-NULL-REL", "pump bearing hot oil darkening", cls="EQ-PUMP", subsystem_id=None,
                  organization_id=ORG_A, model_designation=None),
        # Different class EQ-MOTOR (for background reading only when equipment missing)
        make_case("CASE-M-301-BG", "motor bearing hot grinding noise", cls="EQ-MOTOR", subsystem_id=301,
                  organization_id=ORG_A, model_designation="SIEMENS-1LE"),
        # Ineligible / safety cases (must NEVER appear in strict, relaxed, or background)
        make_case("CASE-P-REVOKED", "pump bearing hot grinding noise", cls="EQ-PUMP", subsystem_id=202,
                  status="REVOKED", elig="eligible", organization_id=ORG_A),
        make_case("CASE-P-DRAFT", "pump bearing hot grinding noise", cls="EQ-PUMP", subsystem_id=202,
                  status="DRAFT", elig="demo_only_until_expert_review", organization_id=ORG_A),
        make_case("CASE-P-DELETED", "pump bearing hot grinding noise", cls="EQ-PUMP", subsystem_id=101,
                  status="VERIFIED", elig="eligible", organization_id=ORG_A, deleted_at="2026-12-10T00:00:00Z"),
        make_case("CASE-P-ORGB", "pump bearing hot grinding noise", cls="EQ-PUMP", subsystem_id=101,
                  status="VERIFIED", elig="eligible", organization_id=ORG_B),
    ]
    svc = EmbeddingService(small_settings(), HashingBackend())
    repo = InMemoryRepository(cases, organization_id=ORG_A)
    ingest.run_ingestion(repo, svc, include_demo=False)
    # Mark Tier 3 on CASE-P-202-REL to verify safety gate propagation
    rel_id = next(c["case_id"] for c in cases if c["case_reference"] == "CASE-P-202-REL")
    repo.steps[rel_id] = [{"step_number": 1, "tier": 3, "supervisor_approval_required": True}]
    return repo, svc, cases


class Sprint3A2RankingIntegrationTests(unittest.TestCase):
    def test_ranking_accepts_query_context_without_filtering(self):
        c1 = dict(make_case("CASE-2", "b"), similarity=0.5, case_status="DRAFT")
        c2 = dict(make_case("CASE-1", "a"), similarity=0.9, case_status="VERIFIED")
        ranked = rank_eligible_candidates([c1, c2], query_context={"query": "pump", "equipment_class_id": "EQ-PUMP"})
        self.assertEqual([r["case_reference"] for r in ranked], ["CASE-1", "CASE-2"])


class Sprint3A3RelaxedLaneIntegrationTests(unittest.TestCase):
    def test_strict_count_3_disables_relaxed_lane(self):
        repo, svc, _ = _build_corpus()
        resp = search_with_relaxed_lane(
            repo, svc, "pump bearing hot grinding noise",
            equipment_class_id="EQ-PUMP", subsystem_id=101,
        )
        self.assertEqual(resp.strict_status, "OK")
        self.assertEqual(len(resp.strict_results), 3)
        self.assertEqual(resp.context_kind, "NONE")
        self.assertEqual(resp.context_results, [])

    def test_strict_counts_0_1_2_trigger_informational_relaxed_lane(self):
        for strict_limit_cases in (0, 1, 2):
            cases = [
                make_case(f"CASE-S-{i}", "pump bearing hot grinding", cls="EQ-PUMP", subsystem_id=101, organization_id=ORG_A)
                for i in range(strict_limit_cases)
            ] + [
                make_case("CASE-R-1", "pump bearing hot grinding", cls="EQ-PUMP", subsystem_id=202, organization_id=ORG_A),
                make_case("CASE-R-2", "pump bearing hot noise", cls="EQ-PUMP", subsystem_id=None, organization_id=ORG_A),
            ]
            svc = EmbeddingService(small_settings(), HashingBackend())
            repo = InMemoryRepository(cases, organization_id=ORG_A)
            ingest.run_ingestion(repo, svc, include_demo=False)

            resp = search_with_relaxed_lane(
                repo, svc, "pump bearing hot grinding",
                equipment_class_id="EQ-PUMP", subsystem_id=101,
            )
            self.assertEqual(len(resp.strict_results), strict_limit_cases)
            self.assertEqual(resp.strict_status, "OK" if strict_limit_cases > 0 else "NO_RESULTS")
            self.assertEqual(resp.context_kind, "RELAXED")
            strict_ids = {r.case_id for r in resp.strict_results}
            self.assertTrue(all(c.case_id not in strict_ids for c in resp.context_results))
            self.assertEqual({c.case_reference for c in resp.context_results}, {"CASE-R-1", "CASE-R-2"})
            self.assertTrue(all(c.informational_only and not c.counted_as_strict for c in resp.context_results))
            self.assertIn(RELAXED_NOTICE, resp.warnings)

    def test_missing_subsystem_runs_relaxed_without_strict_results(self):
        repo, svc, _ = _build_corpus()
        resp = search_with_relaxed_lane(
            repo, svc, "pump bearing hot grinding noise",
            equipment_class_id="EQ-PUMP", subsystem_id=None,
        )
        self.assertEqual(resp.strict_status, "SUBSYSTEM_NOT_CONFIRMED")
        self.assertEqual(resp.strict_results, [])
        self.assertEqual(resp.context_kind, "RELAXED")
        self.assertTrue(resp.context_results)
        self.assertTrue(all(c.equipment_class_id == "EQ-PUMP" for c in resp.context_results))
        self.assertTrue(all(c.warning_required and c.informational_only and not c.counted_as_strict for c in resp.context_results))

    def test_missing_equipment_produces_background_only_with_warning(self):
        repo, svc, _ = _build_corpus()
        resp = search_with_relaxed_lane(
            repo, svc, "bearing hot grinding noise",
            equipment_class_id=None, subsystem_id=None,
        )
        self.assertEqual(resp.strict_status, "EQUIPMENT_NOT_CONFIRMED")
        self.assertEqual(resp.strict_results, [])
        self.assertEqual(resp.context_kind, "BACKGROUND")
        self.assertTrue(resp.context_results)
        self.assertTrue(all(c.background_only and c.warning_required for c in resp.context_results))
        self.assertIn(BACKGROUND_NOTICE, resp.warnings)

    def test_model_mismatch_missing_model_weak_relevance_and_tier3_gate(self):
        cases = [
            make_case("CASE-M-SAME", "pump bearing hot grinding", cls="EQ-PUMP", subsystem_id=202,
                      organization_id=ORG_A, model_designation="KSB-ETA-100"),
            make_case("CASE-M-DIFF", "pump bearing hot grinding", cls="EQ-PUMP", subsystem_id=202,
                      organization_id=ORG_A, model_designation="KSB-ETA-200"),
            make_case("CASE-M-NONE", "pump bearing hot grinding", cls="EQ-PUMP", subsystem_id=None,
                      organization_id=ORG_A, model_designation=None),
        ]
        svc = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository(cases, organization_id=ORG_A)
        ingest.run_ingestion(repo, svc, include_demo=False)
        repo.steps[cases[0]["case_id"]] = [{"step_number": 1, "tier": 3, "supervisor_approval_required": True}]

        resp = search_with_relaxed_lane(
            repo, svc, "pump bearing hot grinding",
            equipment_class_id="EQ-PUMP", subsystem_id=None,
            model_designation="KSB-ETA-100", weak_match=True,
        )
        by_ref = {c.case_reference: c for c in resp.context_results}
        self.assertEqual(by_ref["CASE-M-SAME"].model_match, "SAME")
        self.assertTrue(by_ref["CASE-M-SAME"].tier3_approval_required)
        self.assertEqual(by_ref["CASE-M-DIFF"].model_match, "DIFFERENT")
        self.assertTrue(by_ref["CASE-M-DIFF"].warning_required)
        self.assertEqual(by_ref["CASE-M-NONE"].model_match, "NOT_RECORDED")
        self.assertTrue(by_ref["CASE-M-NONE"].warning_required)
        self.assertIsNone(svc.settings.min_similarity)  # no invented threshold
        self.assertTrue(any("Weak relevance" in w for w in resp.warnings))

    def test_empty_relaxed_results_and_invalid_inputs(self):
        svc = EmbeddingService(small_settings(), HashingBackend())
        repo = InMemoryRepository([], organization_id=ORG_A)
        resp = search_with_relaxed_lane(repo, svc, "pump bearing hot", equipment_class_id="EQ-PUMP", subsystem_id=101)
        self.assertEqual(resp.strict_status, "NO_RESULTS")
        self.assertEqual(resp.context_results, [])
        self.assertTrue(any("No eligible similar historical cases" in w for w in resp.warnings))
        with self.assertRaises(InvalidQueryError):
            search_with_relaxed_lane(repo, svc, "   ")
        with self.assertRaises(InvalidQueryError):
            search_with_relaxed_lane(repo, svc, "pump", limit=0)


class Sprint3A5RevocationPropagationTests(unittest.TestCase):
    def test_revoked_deleted_and_wrong_tenant_excluded_across_all_lanes(self):
        repo, svc, cases = _build_corpus()
        # Force-store embeddings for revoked, deleted, and wrong-tenant cases to test retrieval & withdrawal defense-in-depth
        for ref in ("CASE-P-REVOKED", "CASE-P-DELETED", "CASE-P-ORGB"):
            row = next(c for c in cases if c["case_reference"] == ref)
            vec = svc.embed_documents([row["symptom_text"]])[0]
            repo.upsert_embedding(row, to_pgvector_literal(vec), {"model": svc.model_name})

        # Strict
        strict = search_similar_cases(repo, svc, "pump bearing hot grinding", equipment_class_id="EQ-PUMP", subsystem_id=101)
        strict_refs = {r.case_reference for r in strict.results}
        self.assertTrue(strict_refs.isdisjoint({"CASE-P-REVOKED", "CASE-P-DELETED", "CASE-P-ORGB", "CASE-P-DRAFT"}))

        # Relaxed (same class, missing subsystem)
        relaxed = search_with_relaxed_lane(repo, svc, "pump bearing hot grinding", equipment_class_id="EQ-PUMP", subsystem_id=None)
        relaxed_refs = {c.case_reference for c in relaxed.context_results}
        self.assertTrue(relaxed_refs.isdisjoint({"CASE-P-REVOKED", "CASE-P-DELETED", "CASE-P-ORGB", "CASE-P-DRAFT"}))

        # Background/context (missing equipment)
        bg = search_with_relaxed_lane(repo, svc, "pump bearing hot grinding", equipment_class_id=None, subsystem_id=None)
        bg_refs = {c.case_reference for c in bg.context_results}
        self.assertTrue(bg_refs.isdisjoint({"CASE-P-REVOKED", "CASE-P-DELETED", "CASE-P-ORGB", "CASE-P-DRAFT"}))

    def test_revocation_after_embedding_and_reingestion_cannot_reactivate(self):
        repo, svc, cases = _build_corpus()
        target = next(c for c in cases if c["case_reference"] == "CASE-P-202-REL")
        target_id = target["case_id"]
        self.assertIsNotNone(repo.historical[target_id]["embedding"])

        # Revoke after embedding creation -> immediately excluded before batch withdrawal
        target["case_status"] = "REVOKED"
        relaxed_now = search_with_relaxed_lane(repo, svc, "pump bearing seal vibration", equipment_class_id="EQ-PUMP", subsystem_id=None)
        self.assertNotIn("CASE-P-202-REL", {c.case_reference for c in relaxed_now.context_results})

        # Re-ingestion runs default withdraw_ineligible=True, clears vector, and cannot reactivate even with include_demo=True
        summary = ingest.run_ingestion(repo, svc, include_demo=True)
        self.assertGreaterEqual(summary.withdrawn, 1)
        self.assertIsNone(repo.historical[target_id]["embedding"])
        self.assertIsNone(repo.historical[target_id]["embedding_model"])
        self.assertEqual(repo.historical[target_id]["status"], "REVOKED")
        self.assertTrue(any(a["action"] == "EMBEDDING_RUN" for a in repo.audit))

    def test_withdraw_case_clears_vector_and_records_structured_audit_event(self):
        repo, _, cases = _build_corpus()
        target = next(c for c in cases if c["case_reference"] == "CASE-P-101-A")
        target_id = target["case_id"]
        updated = repo.withdraw_case(target_id, actor="supervisor-1", reason="Faulty repair verified")
        self.assertEqual(updated, 1)
        self.assertIsNone(repo.historical[target_id]["embedding"])
        self.assertEqual(repo.historical[target_id]["status"], "REVOKED")
        events = [a for a in repo.audit if a.get("action") == "CASE_REVOCATION_PROPAGATED"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["entity_id"], target_id)
        self.assertEqual(events[0]["details"]["reason"], "Faulty repair verified")
        self.assertEqual(events[0]["details"]["actor"], "supervisor-1")

    def test_postgres_repository_sql_withdraw_case_and_deleted_at_guards(self):
        conn = _Conn(_Cursor([], ["case_id"]))
        pg_repo = PostgresRepository(conn, ORG_A)
        uid = str(uuid.uuid4())
        pg_repo.search("[0.1,0.2]", include_demo=False, limit=3, exclude_case_ids=[uid])
        sql, params = conn.calls[0]
        self.assertIn("c.deleted_at IS NULL", sql)
        self.assertIn("exclude_ids", params)

        pg_repo.withdraw_ineligible(include_demo=False)
        withdraw_sql, _ = conn.calls[1]
        self.assertIn("c.deleted_at IS NOT NULL", withdraw_sql)
        self.assertIn("embedded_at = NULL", withdraw_sql)

        pg_repo.withdraw_case(uid, actor="sup-1", reason="Revoked post-review")
        case_sql, case_params = conn.calls[2]
        audit_sql, audit_params = conn.calls[3]
        self.assertIn("UPDATE historical_case h SET status = %s, embedding = NULL", case_sql)
        self.assertIn("FROM operational_case c WHERE h.case_id = c.case_id AND h.case_id = %s AND h.organization_id = %s AND c.organization_id = %s", case_sql)
        self.assertEqual(case_params[2], uuid.UUID(ORG_A))
        self.assertEqual(case_params[3], uuid.UUID(ORG_A))
        self.assertIn("CASE_REVOCATION_PROPAGATED", audit_sql)
        self.assertEqual(audit_params[0], uuid.UUID(ORG_A))


class _TxContext:
    def __init__(self, tx_conn):
        self.tx_conn = tx_conn
    def __enter__(self):
        self.tx_conn.tx_entered += 1
        return self
    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.tx_conn.tx_committed += 1
        else:
            self.tx_conn.tx_rolled_back += 1
        return False


class _TxConn:
    def __init__(self, rowcount=1, fail_on_sql_substring=None):
        self.calls = []
        self.rowcount = rowcount
        self.fail_on_sql_substring = fail_on_sql_substring
        self.tx_entered = 0
        self.tx_committed = 0
        self.tx_rolled_back = 0

    def transaction(self):
        return _TxContext(self)

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if self.fail_on_sql_substring and self.fail_on_sql_substring in sql:
            raise RuntimeError("simulated audit failure")
        return _Cursor([], ["case_id"]) if self.rowcount else _ZeroCursor()


class _ZeroCursor:
    rowcount = 0
    description = []
    def fetchall(self): return []
    def fetchone(self): return None


class _BypassRepoWrapper:
    """Test double that intentionally leaks cross-tenant, revoked, unverified, or orgless rows from repo.search()."""
    ALLOWS_MOCK_VECTORS = True

    def __init__(self, organization_id, leaked_rows, steps=None):
        self.organization_id = organization_id
        self._leaked_rows = list(leaked_rows)
        self.steps = dict(steps or {})
        self.search_calls = 0
        self.fetch_steps_calls = []

    def search(self, query_literal, **kwargs):
        self.search_calls += 1
        return [dict(r) for r in self._leaked_rows]

    def fetch_steps(self, case_ids):
        self.fetch_steps_calls.append(list(case_ids))
        return {cid: self.steps[cid] for cid in case_ids if cid in self.steps}


class Sprint3SecurityHardeningTests(unittest.TestCase):
    def test_withdraw_case_zero_row_skips_audit_log_and_cross_tenant_blocked(self):
        zero_conn = _TxConn(rowcount=0)
        pg_repo = PostgresRepository(zero_conn, ORG_A)
        uid = str(uuid.uuid4())
        updated = pg_repo.withdraw_case(uid, actor="sup-1", reason="Missing or wrong-tenant case")
        self.assertEqual(updated, 0)
        self.assertEqual(len(zero_conn.calls), 1)  # only UPDATE attempted; no false audit_log INSERT

        repo, _, cases = _build_corpus()
        org_b_case = next(c for c in cases if c["case_reference"] == "CASE-P-ORGB")
        org_b_repo = InMemoryRepository(cases, organization_id=ORG_B)
        svc = EmbeddingService(small_settings(), HashingBackend())
        ingest.run_ingestion(org_b_repo, svc, include_demo=False)
        self.assertIsNotNone(org_b_repo.historical[org_b_case["case_id"]]["embedding"])

        # Attempting to withdraw ORG_B case from ORG_A repository returns 0 without mutating or auditing
        self.assertEqual(repo.withdraw_case(org_b_case["case_id"], actor="sup-a", reason="Cross-tenant"), 0)
        self.assertIsNotNone(org_b_repo.historical[org_b_case["case_id"]]["embedding"])
        self.assertEqual([a for a in repo.audit if a.get("action") == "CASE_REVOCATION_PROPAGATED"], [])

    def test_withdraw_case_missing_tenant_invalid_status_and_audit_atomicity(self):
        conn = _TxConn(rowcount=1)
        uid = str(uuid.uuid4())
        with self.assertRaises(ValueError):
            PostgresRepository(conn, "").withdraw_case(uid, actor="sup-1", reason="No org")
        with self.assertRaises(ValueError):
            PostgresRepository(conn, None).withdraw_case(uid, actor="sup-1", reason="None org")
        with self.assertRaises(ValueError):
            PostgresRepository(conn, ORG_A).withdraw_case(uid, actor="sup-1", reason="Bad status", new_status="VERIFIED")
        with self.assertRaises(ValueError):
            PostgresRepository(conn, ORG_A).withdraw_case(uid, actor="sup-1", reason="Bad status", new_status="INVALID")
        self.assertEqual(conn.calls, [])

        # Atomic transaction commit when both UPDATE and INSERT succeed; REJECTED is allowed
        ok_conn = _TxConn(rowcount=1)
        ok_repo = PostgresRepository(ok_conn, ORG_A)
        ok_repo.withdraw_case(uid, actor="sup-1", reason="Supervisor rejected", new_status="REJECTED")
        self.assertEqual((ok_conn.tx_entered, ok_conn.tx_committed, ok_conn.tx_rolled_back), (1, 1, 0))
        self.assertEqual(len(ok_conn.calls), 2)

        # Atomic rollback when audit_log insertion fails after UPDATE
        fail_conn = _TxConn(rowcount=1, fail_on_sql_substring="INSERT INTO audit_log")
        with self.assertRaises(RuntimeError):
            PostgresRepository(fail_conn, ORG_A).withdraw_case(uid, actor="sup-1", reason="Audit failure")
        self.assertEqual((fail_conn.tx_entered, fail_conn.tx_committed, fail_conn.tx_rolled_back), (1, 0, 1))

        # InMemoryRepository rolls back historical mutation if audit insertion fails
        repo, _, cases = _build_corpus()
        target_id = next(c["case_id"] for c in cases if c["case_reference"] == "CASE-P-101-A")
        before_vec = list(repo.historical[target_id]["embedding"])
        before_status = repo.historical[target_id]["status"]
        repo.fail_on = {"withdraw_case_audit"}
        with self.assertRaises(StorageError):
            repo.withdraw_case(target_id, actor="sup-1", reason="Simulate audit write error")
        self.assertEqual(repo.historical[target_id]["embedding"], before_vec)
        self.assertEqual(repo.historical[target_id]["status"], before_status)
        self.assertEqual([a for a in repo.audit if a.get("action") == "CASE_REVOCATION_PROPAGATED"], [])

    def test_missing_tenant_identity_fails_closed_in_strict_and_relaxed_search(self):
        svc = EmbeddingService(small_settings(), HashingBackend())
        leaked = [
            dict(make_case("CASE-LEAK-1", "pump bearing hot grinding", cls="EQ-PUMP", subsystem_id=101,
                           organization_id=ORG_A), similarity=0.95),
        ]
        no_org_repo = _BypassRepoWrapper(None, leaked)
        strict_resp = search_similar_cases(no_org_repo, svc, "pump bearing hot grinding", equipment_class_id="EQ-PUMP", subsystem_id=101)
        relaxed_resp = search_with_relaxed_lane(no_org_repo, svc, "pump bearing hot grinding", equipment_class_id="EQ-PUMP", subsystem_id=None)
        self.assertEqual((strict_resp.status, strict_resp.results), ("NO_RESULTS", []))
        self.assertEqual((relaxed_resp.strict_status, relaxed_resp.context_kind, relaxed_resp.context_results), ("NO_RESULTS", "NONE", []))
        self.assertEqual(no_org_repo.search_calls, 0)
        self.assertEqual(no_org_repo.fetch_steps_calls, [])

    def test_relaxed_lane_rejects_leaked_wrong_tenant_unverified_orgless_and_revoked_candidates(self):
        svc = EmbeddingService(small_settings(), HashingBackend())
        leaked = [
            dict(make_case("CASE-ORGB", "pump bearing hot", cls="EQ-PUMP", subsystem_id=202, organization_id=ORG_B), similarity=0.99),
            dict(make_case("CASE-NOORG", "pump bearing hot", cls="EQ-PUMP", subsystem_id=202, organization_id=None), similarity=0.98),
            dict(make_case("CASE-REV", "pump bearing hot", cls="EQ-PUMP", subsystem_id=202, status="REVOKED", organization_id=ORG_A), similarity=0.97),
            dict(make_case("CASE-UNVER", "pump bearing hot", cls="EQ-PUMP", subsystem_id=202, status="SUBMITTED", elig="eligible", organization_id=ORG_A), similarity=0.96),
            dict(make_case("CASE-UNCERTAIN", "pump bearing hot", cls="EQ-PUMP", subsystem_id=202, status=None, elig=None, organization_id=ORG_A), similarity=0.95),
            dict(make_case("CASE-VALID", "pump bearing hot", cls="EQ-PUMP", subsystem_id=202, organization_id=ORG_A), similarity=0.80),
        ]
        bypass_repo = _BypassRepoWrapper(ORG_A, leaked)
        resp = search_with_relaxed_lane(bypass_repo, svc, "pump bearing hot", equipment_class_id="EQ-PUMP", subsystem_id=None)
        self.assertEqual([c.case_reference for c in resp.context_results], ["CASE-VALID"])
        self.assertTrue(resp.context_results[0].informational_only)
        self.assertFalse(resp.context_results[0].counted_as_strict)

        # In demo mode, relaxed lane must fail closed instead of admitting unverified cases
        demo_resp = search_with_relaxed_lane(
            bypass_repo, svc, "pump bearing hot", equipment_class_id="EQ-PUMP", subsystem_id=None, include_demo=True
        )
        self.assertEqual(demo_resp.context_kind, "NONE")
        self.assertEqual(demo_resp.context_results, [])

    def test_relaxed_lane_skips_fetch_steps_when_not_requested_and_preserves_tier3(self):
        svc = EmbeddingService(small_settings(), HashingBackend())
        c_tier1 = make_case("CASE-T1", "pump bearing hot", cls="EQ-PUMP", subsystem_id=202, organization_id=ORG_A)
        c_tier3 = make_case("CASE-T3", "pump bearing noise", cls="EQ-PUMP", subsystem_id=202, organization_id=ORG_A)
        bypass_repo = _BypassRepoWrapper(
            ORG_A,
            [dict(c_tier1, similarity=0.91), dict(c_tier3, similarity=0.89)],
            steps={
                c_tier1["case_id"]: [{"step_number": 1, "tier": 1, "supervisor_approval_required": False}],
                c_tier3["case_id"]: [{"step_number": 1, "tier": 3, "supervisor_approval_required": True}],
            },
        )
        # Default include_steps=False: must NOT call fetch_steps, and must fail closed on tier3_approval_required
        resp_no_steps = search_with_relaxed_lane(
            bypass_repo, svc, "pump bearing hot", equipment_class_id="EQ-PUMP", subsystem_id=None, include_steps=False
        )
        self.assertEqual(bypass_repo.fetch_steps_calls, [])
        self.assertTrue(all(h.tier3_approval_required for h in resp_no_steps.context_results))

        # Explicit include_steps=True: calls fetch_steps once for trusted hits and reflects actual Tier-3 gate
        resp_with_steps = search_with_relaxed_lane(
            bypass_repo, svc, "pump bearing hot", equipment_class_id="EQ-PUMP", subsystem_id=None, include_steps=True
        )
        self.assertEqual(len(bypass_repo.fetch_steps_calls), 1)
        by_ref = {h.case_reference: h for h in resp_with_steps.context_results}
        self.assertFalse(by_ref["CASE-T1"].tier3_approval_required)
        self.assertTrue(by_ref["CASE-T3"].tier3_approval_required)

    def test_relaxed_lane_respects_caller_limit_less_than_three(self):
        repo, svc, _ = _build_corpus()
        resp = search_with_relaxed_lane(
            repo, svc, "pump bearing hot grinding",
            equipment_class_id="EQ-PUMP", subsystem_id=None, limit=1,
        )
        self.assertEqual(resp.strict_status, "SUBSYSTEM_NOT_CONFIRMED")
        self.assertEqual(resp.context_kind, "RELAXED")
        self.assertEqual(len(resp.context_results), 1)
        self.assertEqual(repo.last_search_args["limit"], 1)


if __name__ == "__main__":
    unittest.main()
