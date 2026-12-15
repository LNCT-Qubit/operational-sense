# Sprint 3 backend implementation and architecture baseline

## Baseline decision

Keep the Express/TypeScript backend. The application factory is `services/backend/src/app.ts`, the composition root is `src/server.ts`, and the compiler emits `dist/src/server.js`. The repository has a React/Vite PWA, a separate Python AI process, PostgreSQL with pgvector, pg pools and HS256 JWT login. The Spring reference in planning material does not match the runnable service. The root Compose file is a placeholder. The database Compose file and the repository migration script are operational entry points. Verification used a disposable local deployment.

The starting working tree on `sprint-3-backend-work` was clean at `4ad9a45`. Local main was `f741316`. Read-only remote inspection confirmed main at `70e66cc`, with two commits unique to the working branch and twelve unique to main. Main includes the Domain 3 work through PRs 73, 75 and 76. The AI QA attachment describes another checkout, so its counts cannot certify this one. Only three required AI helper files were taken verbatim from the verified main reference. No branch merge is required to run the implementation.

The primary backend assignments are S3-01, S3-03, S3-04 and S3-06. The [task matrix](SPRINT_3_TASK_MATRIX.md) records each supporting share. The task allocation, Domain 2 section on pp. 6–8, defines ownership. The technical proposal defines retrieval in section 3, governance in section 5, tenancy in section 6 and safety in section 7.

The runnable baseline exposes process health and database readiness, signup and login, recording upload/playback/processing, technician drafts and attachments, case and asset CRUD, and taxonomy lists. Express mounts business routes under `/api/v1`. The Python service exposes health, information and transcription. The [contract](../06-api-and-integration/api-contracts/Sprint_3_API_Contract.md) lists all eight public additions. A local deployment of the compiled backend was exercised. A shared deployment URL and hosted test run were unavailable for verification.

## API gaps and changes

| Before | Implemented decision | Consumer impact |
|---|---|---|
| Technician page used case full-text search and field notes | Dedicated strict and informational lanes, authenticated citations and a published response contract | Frontend search integration still belongs to Domain 1. Legacy text search now excludes unverified, revoked and unproven records. |
| Python exposed transcription over HTTP and retrieval through library/CLI calls | Two token-protected internal calls on the existing Python process reuse the E5 embedder, A2 order and A3 policy | Deploy the retrieval requirements in that Python environment and set the same internal token in both processes. |
| Draft decisions could directly promote a case to VERIFIED and assign a fallback pump class | Draft approval submits the captured observation and records the exact linked class and mapped subsystem. Missing mapping stays null. An unknown class or missing observation blocks promotion. | The case needs a separate evidence decision. Existing draft response shape is retained. |
| Case create/patch/delete could bypass review | Only draft content is editable. Verified knowledge is revoked with a reason. Legacy case DTOs withhold the untiered corrective-action field. | Clients use the decision routes for lifecycle changes. |
| Anyone could select supervisor at signup | Server and signup form accept technician self-registration. Existing provisioned reviewers use ordinary login. | Before using an existing installation, the organization must reconcile previously self-registered supervisors and outstanding tokens. |
| Default dev launcher started an unauthenticated database viewer | The viewer is excluded from the shared app launcher. Its standalone script remains a local database administration tool. | Run API demonstrations through the authenticated application. |

## Request and data flow

1. Login verifies the password and signs a token containing the database account's role, actor ID and organization. Each database transaction sets the authenticated organization using transaction-local set_config. The backend refuses privileged database roles at startup.
2. Express validates search input and checks the class/subsystem pair in the taxonomy. The internal embed call receives only the query. Domain 3 supplies a normalized 384-dimensional vector, model name and text strategy version. The client checks finite values, dimension, norm and provenance.
3. PostgreSQL joins the index to the live case and its evidence-bearing approval. Each lane filters tenant, state, eligibility, class/subsystem and vector provenance before ordering by cosine distance. The context query is conditional on the strict count. Each eligible shortlist goes to the A2/A3 adapter. The response may reorder only those IDs in the same lane. The backend rechecks live eligibility after ranking. No AI or database retry can silently produce an empty response.
4. The citation route locks the verified parent for the duration of the read and assembles the source identity, exact stored designation, synthetic flag, selected verification event, media/field/step evidence and any recorded outcome. Plain citations show informational steps. A signed, user-bound context issued only with strict search hits can expose recorded Tier 1/2 checks. Restricted instructions stay masked. Search similarity and match type belong to the originating query.
5. Review locks the case before checking its state. Verification checks the selected evidence against the tenant and locked parent. Case status, eligibility, verification record, audit history, optional duration and index withdrawal commit together. A second decision sees the committed state and receives 409. Reject and revoke keep the audit history. Indexing after verification runs through the real Domain 3 ingestion command.

## Persistence and API security

Migrations 001–014 already supply the required storage. No schema migration or backfill was added. The operational case holds authoritative status and eligibility. Historical case holds the vector and its model, dimension, input hash and text version. Verification and rejection also write case_verification. Audit_log stores the precise timestamp, actor and decision details, including the case-bound evidenceRef and optional recorded outcome. Approval provenance must be present for retrieval. Imported rows labelled VERIFIED without that provenance require separate reconciliation.

The technical proposal's lifecycle table authorizes technicians to submit, supervisors to verify/reject, and reliability engineers or administrators to revoke. The proposed API contract had left reviewer permissions open. Role-dependent allowed_actions is computed on the server. A privileged viewer cannot grant themselves a field execution approval. Duration is client-reported telemetry. Domain 4 owns thresholds, audit sampling and second-review policy.

## Change inventory

| Area | New files | Updated files |
|---|---|---|
| Backend retrieval | src/modules/retrieval/citation-context.ts, evidence.ts, retrieval.client.ts, retrieval.service.ts | src/app.ts, src/server.ts, src/config/env.ts, .env.example |
| Review and compatibility | src/modules/review/review.service.ts, sprint.routes.ts | src/modules/cases/case.routes.ts, case.service.ts, case.repository.ts, src/modules/drafts/draft.repository.ts, src/modules/users/auth.handlers.ts, signup.validation.ts and user.types.ts |
| AI integration | services/ai-engine/app/retrieval_api.py; services/AI_Retrieval/retrieval/ranking.py and relaxed_lane.py from main | services/ai-engine/app/transcription/server.py and services/AI_Retrieval/retrieval/errors.py |
| Tests and local execution | services/backend/tests/unit.test.cjs, postgres.test.cjs, fixture-ai.py and run-postgres.sh | services/backend/package.json, .github/workflows/ci.yml, start.js and database/scripts/migrate.sh (optional container engine for the same migration SQL) |
| Frontend compatibility | — | apps/web/src/pages/LandingPage.tsx and apps/web/src/api/auth.ts limit public registration to technicians |
| Handover | This report, backend test report, handover and task matrix in docs/sprint-3 | Existing Sprint_3_API_Contract.md, Sprint_3_Lifecycle_API_Handoff.md and services/backend/README.md |

## Release dependencies

Domain 4 and Domain 5 still need to supply the binding, persistence and consumption rules for a supervisor's one-execution Tier 3 approval. Field execution and equipment override remain unavailable. Legacy review provenance, previous supervisor enrollment, representative indexed cases, frontend screen integration, a hosted CI run and deployment verification are release work. The [test report](SPRINT_3_BACKEND_TEST_REPORT.md) distinguishes real infrastructure and model tests from fixture-based tests and inherited failures.
