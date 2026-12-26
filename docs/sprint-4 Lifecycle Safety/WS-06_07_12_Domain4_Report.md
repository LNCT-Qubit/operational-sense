# Domain 4: WS-06 / WS-07 / WS-12 acceptance and evidence

## Base
Current `main` archive plus the backend lifecycle changes from the `domain_4_final_updated` archive
(case-bound `evidenceRef`, ATTACHMENT/RECORDING evidence, Resolve submissions in history and the self-approval guard).
Architecture: Express routers -> `CaseService` -> `PostgresCaseStore.applyCaseDecisionInTx` (the one decision engine,
also used by drafts) -> PostgreSQL triggers, RLS and append-only tables. No migration, service or table was added.

## Fixed in this change (each reproduced by a failing test first, except the last two)
1. Content could be changed between the first and second Tier 3 approval.
2. Naming a supervisor's ID in a guided-step request counted as that supervisor's approval.
3. There was no way for a supervisor to record a step approval.
4. A known Tier 3 check could be logged as Tier 1.
5. An AI proposal could lower the stored tier of a check (code review; no dedicated test).
6. Web evidence adapter ignored ATTACHMENT and RECORDING references (not yet used by a screen).

## Acceptance checklist
| Requirement | Evidence |
|---|---|
| Submit, approve, reject, reopen, resubmit, revoke; invalid moves refused | `safety.e2e`, `lifecycle.integration`, `postgres.test.cjs` |
| Tier 3 needs two distinct reviewers; no self-approval | same |
| Only reviewers revoke; reason required; excluded from retrieval | `safety.e2e` |
| Revoked case not served from a stale index | `postgres.test.cjs`; retrieval joins the live case row |
| Audit trail complete; app role cannot update or delete it | `safety.e2e` |
| Step approval recorded, matched and single-use | `safety.e2e` |

## Results (local PostgreSQL 16 + pgvector 0.6.0, fresh database, migrations 001-020)
Backend build clean. Unit 36/36. Lifecycle integration + E2E 21/21. Sprint 3 PostgreSQL flow 17/17.
Web build clean, tests 20/20. `npm run test:postgres` itself (Docker) and GitHub CI were not run.
E2E here means HTTP against the real app and database; no browser was driven and embeddings were not real.

## Open items (not fixed)
| Owner | Item |
|---|---|
| D4 + D1 (P0) | The supervisor screen uses `POST /drafts/:id/decision` and sends no `risk_tier`, so a new field capture defaults to TIER_1 and needs one approval. Decide who sets the tier (OD-03). |
| D1 | No screen calls the step-approval endpoint. Tier 3 steps stay blocked in the UI. |
| D1 | `api/review.ts` (canonical review API) is not used by the supervisor screen. |
| D4 | Tier detection matches check text exactly (ignoring case and outer spaces); a reworded check is not detected. |
| D5 | From reading migration 019: the trigger trusts `approval_count` without checking decision rows, and allows DRAFT -> VERIFIED. The API blocks both; direct SQL by the app role would not be blocked. |
| D4 | A guided step needs one supervisor approval. Confirm that the two-approval rule applies to case verification only. |
