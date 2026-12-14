# Sprint 3 Backend & API test report

## Environment and scope

The working tree was tested on Linux with Node 22.23.4, Python 3.12, PostgreSQL 16 and pgvector. Every database run creates a disposable container, applies migrations 001–014, starts the compiled Express service and sends authenticated HTTP requests. A fixture owner provisions synthetic records. Express and E5 ingestion use the restricted application role. The Python adapter serves loopback HTTP with an internal token. The final runs used rootless Podman.

## Executed checks

| Check | Expected behaviour | Observed result |
|---|---|---|
| Backend and frontend production builds | TypeScript compiles and Vite bundles the web app | Both passed. The emitted backend also loaded the capture provider module. |
| Backend unit suite | Reject forbidden roles, missing tenant, malformed vectors and invalid ranking responses. Limit calls to a slow service. | 5 passed. Failure payloads use test doubles. The deadline test opens a real loopback socket. |
| Fast database/API suite | Authenticate against real PostgreSQL, persist review decisions, restrict tenants and return separate result groups | 9 subtests passed. TAP counts 10 including the parent. Only query and document vectors are analytical fixtures. Python executes the Domain 3 ranking and lane rules. |
| Real E5 integration | Ingest five approved cases with the Domain 3 CLI and query the resulting vectors | Verified stored model, dimension 384 and text version. Four strict cases produced three hits. Successive revocations produced strict counts of 3, 2, 1 and 0. The separate context case appeared below three. Saved citations returned 404 after revocation. |
| Sprint 2 live capture | Upload generated English speech, transcribe, extract and save the result under the caller's tenant | Passed. Whisper produced a nonempty transcript, the configured Gemini service produced an extraction and the API returned the persisted draft. A different tenant received 404. |
| Focused Domain 3 regression | Exercise embedding, search, SQL construction, eligibility, metrics, text building and ingestion | 78 passed. These include library-level tests with fixtures. |
| Broad Domain 3 pytest | Run all collected tests, including legacy dataset and migration checks | 126 passed, 31 failed, 3 skipped, 21 errors. All 52 failed/error identifiers also occurred on the clean starting commit 4ad9a45. Tests reference missing or differently located seed files, scripts and legacy migrations. |
| Root asset-hierarchy regression | Run the existing package validation, seed and migration checks | 5 failed on both trees with the same test identifiers. The tests expect package-relative assets and a validator absent from those locations. |
| Transcription test discovery | Run the Python service's existing pytest suite | No tests discovered in this checkout. The live voice regression above exercised the service through HTTP. |

## Final fixture rerun

The earlier run logged a successful E5 scenario followed by a second fixture setup that collided with the fixed organization names. The fixture now derives both names from their tenant UUIDs. The shell reads the complete runner function before starting the container. On separate fresh databases, the fast run emitted one TAP stream with 10 passes and the real E5 run emitted one with 2 passes (scenario plus parent). Both commands exited 0 with zero failures or skips. PostgreSQL retained its organization uniqueness constraint.

## Security and lifecycle evidence

- Two organizations exercised the same routes. A forged organization header could not widen search. An organization ID in the search body was rejected. An application-role write for the wrong tenant failed with PostgreSQL 42501. A reused pooled connection saw zero organizations outside a tenant transaction, including after rollback.
- The supervisor queue contained only submitted cases in the caller's tenant. Verification without a case-bound evidence reference failed. Two concurrent verification requests returned one 200 and one 409. Verification duration, evidence, outcome and decision history survived reload.
- Rejection and revocation required reasons. A stale historical vector could not restore a withdrawn case to search. Public signup rejected the supervisor role. A technician could upload audio twice with the same idempotency key and retrieve one stored recording. Another tenant could not open its audio.
- Bare citations returned informational steps. A signed strict citation exposed a recorded nonintrusive check. Forged or wrong-user context failed. Tier 3 instruction text stayed masked. Tests covered missing and exact model labels and case-insensitive model comparison.
- Stopping the Python adapter caused the public search route to return HTTP 503. A test double supplied malformed responses for validation and the unit suite exercised an actual timeout. Empty search results remained a successful HTTP 200 response.

## Reproduction

Run from the repository root with dependencies provisioned as in the [handover](SPRINT_3_BACKEND_HANDOVER.md).

~~~bash
export CONTAINER_ENGINE=podman
export SPRINT3_PYTHON="$PWD/services/AI_Retrieval/.venv/bin/python"
npm --prefix services/backend run build
npm --prefix apps/web run build
npm --prefix services/backend test
npm --prefix services/backend run test:postgres
HF_HOME="$PWD/services/AI_Retrieval/.venv/hf" HF_HUB_OFFLINE=1 SPRINT3_REAL_MODEL=1 npm --prefix services/backend run test:postgres
(cd services/AI_Retrieval && ../ai-engine/.venv/bin/python -m pytest -q tests/test_{embedder,search,repository_sql,eligibility,metrics,text_builder,ingest}.py)
(cd services/AI_Retrieval && ../ai-engine/.venv/bin/python -m pytest -q --continue-on-collection-errors tests)
services/ai-engine/.venv/bin/python -m pytest -q tests/unit
~~~

The handover includes the separate opt-in live capture command. The PR workflow uses the fast suite. Hosted CI, shared deployment, browser offline behaviour, field retrieval accuracy and a positive Tier 3 execution approval remain unverified. The latter depends on the Domain 4 authorization policy and Domain 5 approval store.
