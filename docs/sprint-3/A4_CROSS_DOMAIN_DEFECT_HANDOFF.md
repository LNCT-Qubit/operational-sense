# A4 — Cross-Domain Defect Handoff

**Reported By:** Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval, A4 Workstream)  
**Allocation Authority:** `Operational Sense — Sprint 3: Fair Domain-wise Work Allocation and Responsibilities`  
**Date:** 2026-12-09  
**Policy Note:** Neither test failure is hidden or skipped, and no Domain 2 / Domain 5 production code or shared test fake was altered under this workstream.

---

## Reproduction Command (Observed)

Run from `services/AI_Retrieval`:
```powershell
python -m pytest tests/test_a4_retrieval.py -k "test_gap_" -v
```
**Observed Output:** `2 failed, 20 deselected in 0.26s` (exit code `1`).

---

## Issue 1 — Missing `c.deleted_at IS NULL` Filtering in PostgreSQL Retrieval SQL

| Field | Detail |
|---|---|
| **Test Name** | `tests/test_a4_retrieval.py::A4ExclusionTests::test_gap_soft_deleted_case_excluded_in_sql` |
| **Responsible Domain** | **Domain 2 (Backend & API — S3-04 Strict Retrieval / S3-12 API-level checks)** jointly with **Domain 5 (Database, RBAC & Tenant Security — S3-04 schema mapping / S3-12 database exclusion)** *(with Domain 3 verifying revocation/exclusion across retrieval paths per S3-12)* |
| **Relevant Files / Components** | - `services/AI_Retrieval/retrieval/repository.py` (`PostgresRepository.search()`, lines 136–181)<br>- `database/migrations/012_m04_erd_completion.sql` (line 20: adds `operational_case.deleted_at TIMESTAMPTZ`; line 24: `WHERE deleted_at IS NULL`)<br>- Compare with backend repository `services/backend/src/modules/cases/case.repository.ts` (lines 207, 250, 315 filter `deleted_at IS NULL`; line 332 `softDeleteCase` sets `deleted_at = NOW(), case_status = 'REVOKED'`) |
| **Actual Observed Behavior** | `PostgresRepository.search()` builds a `WHERE` clause containing `h.embedding IS NOT NULL`, `h.status = c.case_status`, `c.case_status IN ('VERIFIED') AND c.retrieval_eligibility = 'eligible'`, `h.embedding_model = %(emb_model)s`, `c.equipment_class_id = %(cls)s`, and `c.subsystem_id = %(sub)s`, **without** `c.deleted_at IS NULL`. The test fails at `tests/test_a4_retrieval.py:358` with `AssertionError: 'deleted_at IS NULL' not found in "SELECT ... FROM historical_case h JOIN operational_case c ..."` |
| **Expected Behavior** | Every retrieval SQL query (`strict` and `relaxed/context`) must enforce `c.deleted_at IS NULL` in SQL (in addition to `c.case_status = 'VERIFIED'`, `c.retrieval_eligibility = 'eligible'`, and `h.status = c.case_status`) so soft-deleted cases are excluded before similarity scoring and `LIMIT`. |
| **Suggested Fix** | Add `"c.deleted_at IS NULL"` to the base `where` predicates in `PostgresRepository.search()` (`retrieval/repository.py:142-146`), and ensure the Node.js Domain 2 search service/query builder (`services/backend/src/modules/search/`) includes `c.deleted_at IS NULL` in all retrieval queries. Also ensure `InMemoryRepository.search()` respects `deleted_at is None` (or `c.get("deleted_at") is not None` -> exclude) if used for parity tests. |
| **Acceptance Criteria** | 1. A soft-deleted case (`deleted_at IS NOT NULL`) never appears in strict or relaxed retrieval results, even if `historical_case.embedding` is present or its `similarity` (`0.96`) outranks eligible cases.<br>2. All existing `tests/test_repository_sql.py` and `tests/test_a4_retrieval.py` SQL predicate assertions pass. |
| **Required Regression Test** | - `tests/test_a4_retrieval.py::A4ExclusionTests::test_gap_soft_deleted_case_excluded_in_sql` passes.<br>- Add/verify Domain 2 + Domain 5 live PostgreSQL integration test covering `EX-11-SOFT-DELETED` (and Domain 4/2 `softDeleteCase` -> retrieval exclusion under **REL-01 / RET-09**). |

---

## Issue 2 — Missing `organization_id` Isolation in `InMemoryRepository` Test Double (and Unverified Live RLS Execution)

| Field | Detail |
|---|---|
| **Test Name** | `tests/test_a4_retrieval.py::A4ExclusionTests::test_gap_wrong_tenant_isolated_in_inmemory_repository` |
| **Responsible Domain** | **Domain 5 (Database, RBAC & Tenant Security — S3-13 Tenant Isolation, live RLS & app-role verification)** + **Domain 2 (Backend & API — S3-04 / S3-13 server-derived `organization_id` in retrieval endpoints)** *(with Domain 3 test-harness parity in `tests/fakes.py` if approved)* |
| **Relevant Files / Components** | - `services/AI_Retrieval/tests/fakes.py` (`InMemoryRepository`, lines 135–167 — does not accept or filter `organization_id`)<br>- `services/AI_Retrieval/tests/fixtures/a4/a4_strict_fixtures.json` (`EX-04-WRONG-TENANT`, `A4-EXCL-TENANT` in `org_b`)<br>- Production tenant enforcement: `database/migrations/007_row_level_security.sql` (`app.current_org_id` RLS on `operational_case` and `historical_case`) and `services/AI_Retrieval/retrieval/db.py` (`tenant_connection()`) |
| **Actual Observed Behavior** | `InMemoryRepository.__init__` and `InMemoryRepository.search()` accept no `organization_id` parameter and never compare `c["organization_id"]`. Executing `EX-04-WRONG-TENANT` returns `['A4-EXCL-TENANT', 'A4-BASE-001', 'A4-BASE-002']`, failing at `tests/test_a4_retrieval.py:362` (`AssertionError: 'A4-EXCL-TENANT' unexpectedly found in ['A4-EXCL-TENANT', 'A4-BASE-001', 'A4-BASE-002']`). Live PostgreSQL RLS (`007_row_level_security.sql`) could not be executed in the offline Windows sandbox. |
| **Expected Behavior** | Searching under `org_a` (`11111111-...`) must **never** return a `VERIFIED` + `eligible` case belonging to `org_b` (`22222222-...`) (`A4-EXCL-TENANT`), returning only `['A4-BASE-001', 'A4-BASE-002']`. |
| **Suggested Fix** | 1. **Domain 5 + Domain 2 (Production verification — S3-13):** Execute `EX-04-WRONG-TENANT` and `TEN-01`..`TEN-04` against live PostgreSQL with the non-superuser application role, `withTenant` / `set_config('app.current_org_id', ..., true)`, and explicit tenant derivation in Domain 2's backend search API.<br>2. **Offline test-fake parity:** Update `InMemoryRepository` in `services/AI_Retrieval/tests/fakes.py` (with `organization_id` optional parameter defaulting cleanly for existing unit tests) so offline `test_a4_retrieval.py` enforces tenant filtering consistently with `PostgresRepository(conn, organization_id)`. |
| **Acceptance Criteria** | 1. Offline suite: `InMemoryRepository` configured for `org_a` excludes `org_b` cases (`A4-EXCL-TENANT`).<br>2. Integrated/Live DB suite (Domain 5 / Domain 2): Querying as `org_a` with `EX-04-WRONG-TENANT` present in `org_b` returns only `org_a` cases, and pooled transactions reset `app.current_org_id` cleanly (`TEN-04`). |
| **Required Regression Test** | - `tests/test_a4_retrieval.py::A4ExclusionTests::test_gap_wrong_tenant_isolated_in_inmemory_repository` passes.<br>- Live PostgreSQL RLS cross-tenant negative test (**TEN-01 / TEN-03 / RET-09**) passes under Domain 5 CI evidence. |
