# Sprint 3 Backend & API task matrix

Baseline for branch sprint-3-backend-work at 4ad9a45. Scope follows the domain allocation, pp. 6–8. Status at audit precedes the implementation and verification columns in the final matrix.

| ID | Backend assignment and acceptance | Audit status and gap | Dependencies | Files / required checks |
|---|---|---|---|---|
| S3-01 | Record runtime, branch, routes, auth, gaps and deployment evidence | Partially implemented. Reports use conflicting stacks | Repository and QA | Implementation report, build |
| S3-02 | Provide Sprint 2 regression evidence | Partially implemented. CI is a scaffold | Capture / QA | Capture, Python regression suites |
| S3-03 | Frontend contract including null inputs, model, lanes, counts, errors | Partially implemented. Proposed contract only | AI, lifecycle, frontend | Existing contract, HTTP tests |
| S3-04 | Tenant and verified class/subsystem prefilter, rank up to three, never pad | Not implemented in Express | A1/A2, pgvector | Retrieval service, SQL and HTTP cardinality tests |
| S3-05 | Expose independent informational lane when fewer than three strict | Not implemented in Express | A3 | Retrieval client and lane tests |
| S3-06 | Persisted case citation with evidence, model, outcome, verification and safe steps | Not implemented | DB, lifecycle | Citation query and authorization tests |
| S3-07 | Supply search / citation contract to technician UI | Not implemented | Frontend | Contract, empty/success response tests |
| S3-08 | Supervisor queue, evidence detail and decision API | Not implemented | Lifecycle, frontend | Review routes and API tests |
| S3-09 | Validate and delegate audited legal transitions | Not implemented. Legacy writes bypass review | Domain 4 rules, Domain 5 schema | Review and legacy writers, concurrent decision tests |
| S3-10 | Enforce Tier 3 policy on server, including direct calls | Blocked by dependency for positive authorization. No execution approval store or approved scope | Domains 4/5 | Gate and restricted-content tests |
| S3-11 | Accept review timing if implemented; integrity policy is optional | Partially implemented. Duration column exists | Domain 4 | Verification API, validation tests |
| S3-12 | Revoke atomically and remove from search and citations | Not implemented | AI, lifecycle | Lifecycle/index queries, revoke tests |
| S3-13 | Server-derived scope and real app role on all new routes | Partially implemented. Existing transaction helper and role guard | DB security | Cross-tenant / pooled session tests |
| S3-14 | API, service and regression evidence | Not implemented for these routes | QA | Test suite, test report |
| S3-15 | API docs, README, reproducible handover | Not implemented for these routes | QA | Handover and run commands |

## Final Domain 2 verification

Status covers the backend share of each module. Other owners' acceptance is identified separately. The primary deliverables are the architecture audit, retrieval contract, strict retrieval and citations. Tests named “API” below are the authenticated PostgreSQL suite. “E5” is its real-model mode. “Capture” is its opt-in voice mode. The [test source](../../services/backend/tests/postgres.test.cjs), [unit tests](../../services/backend/tests/unit.test.cjs) and [test report](SPRINT_3_BACKEND_TEST_REPORT.md) identify the fixtures, commands, results and limits.

| Task | Final status | Implementation and acceptance evidence | Outstanding dependency |
|---|---|---|---|
| S3-01 | Locally verified | [Architecture baseline and API gap register](SPRINT_3_BACKEND_IMPLEMENTATION.md), Express app.ts/server.ts, branch comparison and local build/readiness | Shared deployment state unverified |
| S3-02 | Backend regression verified, wider regression partial | Capture mode persisted a real Whisper transcript and Gemini extraction. API covered duplicate audio upload, playback, technician draft promotion and login. Frontend production build passed. | Browser offline journey belongs to Domain 1. Inherited test-package failures are recorded. |
| S3-03 | Implemented and verified | sprint.routes.ts and the [handoff contract](../06-api-and-integration/api-contracts/Sprint_3_API_Contract.md). API covers missing inputs, labels, status, counts, warnings, empty results, validation, roles and dependency error. | Frontend adoption and joint sign-off |
| S3-04 | Implemented and verified | retrieval.service.ts and retrieval.client.ts. SQL filters eligible records before ranking. API and E5 cover zero through more than three, NULL subsystem, no padding, tie order and stale/revoked candidates. RLS tests run as the application role. | Representative field relevance evaluation belongs to Domain 3 |
| S3-05 | Backend share verified | retrieval.service.ts, retrieval_api.py, relaxed_lane.py. API distinguishes background, class-only context and strict hits. E5 exposes the separate context row only below three strict hits. | — |
| S3-06 | Implemented and verified | evidence.ts, citation-context.ts. API opens case-bound citations, checks missing and exact model, recorded outcome, evidence, role-aware media references and protected steps. E5 reopens the saved link after revocation and receives 404. | Legacy approvals without evidence need reconciliation before inclusion. |
| S3-07 | Backend share verified | Search and citation routes return authenticated, persisted results and links. Contract defines display behaviour, similarity, retry and warnings. | Technician screen integration and UI tests belong to Domain 1. |
| S3-08 | Backend share verified | review.service.ts supplies the submitted queue, detail, evidence list, role-specific decisions and history. API tests empty and populated queues, foreign tenant, reject, verify and revoke. | Supervisor UI integration belongs to Domain 1. |
| S3-09 | Backend share verified | review.service.ts and the legacy case/draft writers constrain transitions inside transactions. Concurrent approval produces one 200 and one 409. Evidence, actor, reason and decision survive reloads. | — |
| S3-10 | Partially implemented, positive authorization blocked | evidence.ts and citation-context.ts enforce restricted fields and signed strict context. API checks bare, signed, forged and foreign-context requests. Knowledge verification cannot release Tier 3 content. | Domain 4 defines scope and one-execution consumption. Domain 5 supplies approval persistence. No valid-approval execution test can run. |
| S3-11 | Backend duration support verified | sprint.routes.ts validates optional duration. review.service.ts stores it with verification. API reads back the submitted duration. | Optional flags, timing policy and secondary-review sampling belong to Domain 4. |
| S3-12 | Backend share verified | review.service.ts withdraws the indexed vector with the decision. retrieval.service.ts, evidence.ts and case.repository.ts recheck live eligibility. API/E5 verify withdrawal from both search paths and saved citations. | — |
| S3-13 | Backend share verified | Existing database/tenant.ts and role guard, retrieval/review modules, technician-only public registration. API exercises no tenant, pool reuse, foreign write/read/evidence attempts, forged organization data and forbidden decisions. | Existing installations must reconcile earlier self-registered supervisors. |
| S3-14 | Backend suites verified locally, shared QA partial | Unit, API, E5 and capture suites, plus the scoped PR workflow in .github/workflows/ci.yml. Broader baseline failure IDs were compared. | Hosted CI, legacy test-package repairs and joint QA sign-off |
| S3-15 | Backend handover delivered | [Backend runbook](SPRINT_3_BACKEND_HANDOVER.md), [test report](SPRINT_3_BACKEND_TEST_REPORT.md), frontend contract and service README give commands, role rules, data flow and blockers. | Integrated UI demo and deployment belong to the participating domains. |
