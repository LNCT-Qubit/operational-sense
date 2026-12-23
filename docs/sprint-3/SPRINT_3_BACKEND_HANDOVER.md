# Run and verify the Sprint 3 backend

## Quick verification from the repository root

Use Node 22, npm, Python 3.12, Bash, OpenSSL and Docker or rootless Podman with access to docker.io/pgvector/pgvector:pg16. Docker is the default. On this workstation set `export CONTAINER_ENGINE=podman` before running the tests. Each run creates its own loopback database, chooses random passwords and ports, applies all migrations, starts the compiled backend and Python adapter, then stops its container.

~~~bash
npm --prefix services/backend ci
python3.12 -m venv services/AI_Retrieval/.venv
services/AI_Retrieval/.venv/bin/python -m pip install 'python-dotenv>=1,<2' 'psycopg[binary]>=3.1,<4'
export SPRINT3_PYTHON="$PWD/services/AI_Retrieval/.venv/bin/python"
npm --prefix services/backend run build
npm --prefix services/backend test
npm --prefix services/backend run test:postgres
~~~

The fast integration suite uses a deterministic analytical embedding in its disposable database. The Python retrieval HTTP server runs its usual ranking and lane policies, and a separate local server handles transcription.

For document and query inference using real multilingual E5 weights, install the retrieval requirements and run the same suite in real-model mode. The CPU wheel installation limits the test environment's dependency size. The first inference needs access to Hugging Face or a populated model cache.

~~~bash
"$SPRINT3_PYTHON" -m pip install --index-url https://download.pytorch.org/whl/cpu torch
"$SPRINT3_PYTHON" -m pip install -r services/AI_Retrieval/requirements.txt
export HF_HOME="$PWD/services/AI_Retrieval/.venv/hf"
SPRINT3_REAL_MODEL=1 npm --prefix services/backend run test:postgres
~~~

For this workspace the cache has already been populated. Set HF_HUB_OFFLINE=1 for a repeat run. The synthetic fixtures exercise filtering, provenance and gates. They provide no field accuracy or Hinglish relevance estimate.

For the optional Sprint 2 voice regression, install the ai-engine requirements in its Python environment. Supply a synthetic speech WAV via an absolute path. This mode sends its transcript to the configured Gemini provider and uses provider quota. It reads only GEMINI_API_KEY and GEMINI_MODEL from the backend environment or services/backend/.env for the API. An offline Whisper tiny model is cached on this workstation. In Bash, from the repository root:

~~~bash
speech_dir=$(mktemp -d)
espeak-ng -s 135 -w "$speech_dir/test.wav" 'The pump is making a loud noise. No repairs were made.'
SPRINT3_PYTHON="$PWD/services/ai-engine/.venv/bin/python" \
  SPRINT3_CAPTURE_WAV="$speech_dir/test.wav" TRANSCRIPTION_PROFILE=default \
  TRANSCRIPTION_LANGUAGE=en TRANSCRIPTION_MODEL_NAME=tiny TRANSCRIPTION_LOCAL_FILES_ONLY=1 \
  npm --prefix services/backend run test:postgres
~~~

For a repeat run, invoke the npm command again. The shell runner provisions a new database and runs the Node suite once. Each tenant fixture uses a UUID-derived organization name. The test file seeds global taxonomy for a fresh database.

## Database and accounts

For an isolated demo database use the disposable runner above. For your configured development database, copy database/.env.example to database/.env only on first setup. Set POSTGRES_USER, POSTGRES_DB and POSTGRES_PASSWORD for the migration owner. Start the existing database service and run the tracked migrations:

~~~bash
docker compose --env-file database/.env -f database/docker-compose.yml up -d db
CONTAINER=opsense-db DB_USER="$POSTGRES_USER" DB_NAME="$POSTGRES_DB" bash database/scripts/migrate.sh
~~~

Export DB_USER/DB_NAME values as shown from your provisioned environment. The migration script expects the container and database owner, and tracks each filename. Use migrations 001–014. For development reference taxonomy, follow the database seed instructions for your intended dataset. Shared installations need a provisioned application-role password and review accounts. Do not use the migration owner's connection string for normal operation.

The backend uses DATABASE_URL for the non-superuser, non-BYPASSRLS application role, JWT_SECRET (at least 32 characters), and SIGNUP_ORG_NAME for the configured organization. Supply these through your process environment or services/backend/.env. Never place secrets in frontend variables. Public signup creates technicians. Reconcile historical supervisor assignments from previous open registration. A role change takes effect on newly issued tokens, subject to the site's existing JWT expiration / rotation policy.

## Start the services

Set TRANSCRIBER_INTERNAL_TOKEN to the same secret in both server environments. RETRIEVAL_URL is the backend's internal origin for the Python process. It defaults to TRANSCRIBER_URL or http://127.0.0.1:8000. RETRIEVAL_TIMEOUT_MS defaults to 15000 per internal call. The local model run used 120000 to allow for a cold CPU load. Set AI_ENGINE_HOST/AI_ENGINE_PORT on the Python process when changing its bind address. Keep it internal. The runtime reuses one loaded E5 model. The public service makes no automatic retry.

Use one Python environment containing both services/ai-engine/requirements.txt and services/AI_Retrieval/requirements.txt when serving capture and retrieval together. Retrieval uses the default OPSENSE_EMBEDDING_MODEL=intfloat/multilingual-e5-small and OPSENSE_EMBEDDING_DIM=384. The model, text version and document/query prefix settings must correspond to the ingestion environment.

~~~bash
# Terminal 1, from repository root, after configuring the shared token and the Python environment
(cd services/ai-engine && python -m app.transcription.server)

# Terminal 2, from repository root
(cd services/backend && npm run build && npm start)
curl -fsS http://127.0.0.1:3000/health/ready
~~~

PORT defaults to 3000. CORS_ALLOWED_ORIGINS enables approved cross-origin browser clients. The Vite proxy supports same-origin /api calls in development. UPLOAD_DIR, TRANSCRIPTION_AUDIO_ROOT, TRANSCRIBER_URL, AUTO_PROCESS and GEMINI_API_KEY apply to the existing capture pipeline. The last key is needed for Gemini extraction. Retrieval and review can start independently.

## Index verified cases

Verification makes a case eligible. A stored, compatible vector makes it rankable. In a trusted operator session, configure DB_HOST, DB_PORT, POSTGRES_DB, OPSENSE_APP_USER, OPSENSE_APP_PASSWORD and OPSENSE_ORG_ID for one provisioned tenant. The CLI uses transaction-local tenant context. Its organization setting belongs to the operator's job configuration. It is never accepted by the public search API.

~~~bash
(cd services/AI_Retrieval && python -m retrieval.embed_cases --dry-run)
(cd services/AI_Retrieval && python -m retrieval.embed_cases --withdraw-ineligible)
~~~

Run ingestion after verification or a representation change. The API withdraws a revoked vector in the decision transaction. A live eligibility check also excludes stale index rows. There is no automatic ingestion schedule in this release.

## Frontend and troubleshooting

- Use the [API contract](../06-api-and-integration/api-contracts/Sprint_3_API_Contract.md) for login, picker endpoints, search, citations and review. Show the server's separated lanes and role-aware actions.
- A 200 with zero hits can be valid. Check the tenant, verification event, selected class/subsystem and index provenance. Check the non-strict warning when confirmation is missing.
- A 503 RETRIEVAL_UNAVAILABLE calls for checking internal origin, shared token, installed model dependencies, cached weights and the timeout. Python /health confirms process readiness only. Exercise a search to verify inference.
- A 404 citation can indicate another tenant or revoked history. A 409 decision means the case changed state. Reload review detail.
- A disabled Tier 3 step awaits the field-execution policy and approval store. The positive authorization path, optional review-integrity flags, shared deployment and frontend screens need domain integration.
- The [test report](SPRINT_3_BACKEND_TEST_REPORT.md) records the limits of existing regression suites. No new migration needs a rollback. Redeploying legacy writers after Sprint 3 approvals would reopen the former approval bypass.
