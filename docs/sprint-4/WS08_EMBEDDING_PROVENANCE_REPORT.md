# WS-08 Embedding Provenance Report

- **Generated at:** `2026-12-22T07:14:18.666311+00:00`
- **Execution status:** `NOT_RUN`
- **Reason:** Missing environment variables: POSTGRES_DB, OPSENSE_APP_PASSWORD, OPSENSE_ORG_ID. Add them to C:\Users\udrag\Desktop\Opeational sence git\operational-sense\services\AI_Retrieval\.env

No live database counts or vector provenance numbers are fabricated when the database is unreachable.
Run `python -m retrieval.provenance_report` once WS-03 PostgreSQL + pgvector is running.

## Expected Target Configuration (ADR-AI-001 / Task 8.2)

- **Model:** `intfloat/multilingual-e5-small`
- **Dimension:** `384`
- **Prefixes:** query=`query: ` | document=`passage: `
- **Text Builder:** `symptom-side-v2`
