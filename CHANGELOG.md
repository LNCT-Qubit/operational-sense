# Changelog

## Unreleased
- Sprint 3 / S3-09 (Domain 4): service-layer case lifecycle (`case-lifecycle.ts`) with `POST /cases/:id/{submit,verify,reject,revoke}` and `GET /cases/:id/decisions`; every decision is one transaction writing `case_decision_history`, `case_decision_evidence` and `audit_log`. Closed lifecycle bypasses in `PATCH /cases/:id`, `POST /cases` and `DELETE /cases/:id`. See `docs/06-api-and-integration/api-contracts/case-lifecycle-contract.md`.
- Sprint 2 Block 3: added the missing `services/ai-engine/app/transcription/server.py` HTTP wrapper (the backend's `HttpTranscriptionClient` had nothing to call); Gemini calls now have a timeout and retry 429/504 as well as 503 (`llm-guard.js`); the technician Drafts view shows real pipeline status, transcript, extracted fields, failure reason and a "Retry processing" action; the fake client-side processing animation labels were made truthful.
- Login: `POST /api/v1/auth/login` (bcrypt compare, `is_active` check, HS256 JWT via the existing `signJwtHs256`), migration `011_login_lookup.sql` (`login_org_id()` narrow SECURITY DEFINER lookup), and the web login form now calls the real API (token kept in memory only).
- Restructured the Asset Criticality Framework starter materials into the supplied `operational-sense/` repository layout.
- Added project documentation scaffolds and repository contribution/security templates.
- Preserved the original framework document and scoring workbook as source artifacts.
- Runtime services and workflows are scaffolds and must be configured and tested before production use.
