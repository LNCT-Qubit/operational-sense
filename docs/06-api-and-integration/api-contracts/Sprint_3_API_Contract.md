# Sprint 3 frontend API contract

Implemented in the Express application. Use the backend origin plus `/api/v1`. The Vite development proxy supports relative URLs. All Sprint 3 routes require `Authorization: Bearer <access_token>`. POST bodies use `Content-Type: application/json`. IDs for cases and organizations are UUID strings. Dates in responses are ISO 8601 timestamps. Send the IDs selected in the equipment pickers. The server obtains tenant, actor and role from the signed session.

## Routes

The routes below return HTTP 200 on success. A decision returns `{ "caseId": "<uuid>", "status": "<new state>" }`. The API validates the current state under a database lock. Parameters in braces below represent one path segment.

| Method and path below /api/v1 | Authorized roles | Request | Response |
|---|---|---|---|
| POST /retrieval/search | All authenticated roles | SearchInput | SearchResponse |
| GET /retrieval/cases/{caseId}/citation | All authenticated roles | Follow citation_url. Optional opaque context string issued by search | { citation: Citation } |
| GET /cases/review-queue | Supervisor, reliability engineer, admin | Optional integer limit 1–100, default 20. Offset 0–1,000,000, default 0 | { items: Summary[], total: number, count: number, limit: number, offset: number } |
| GET /cases/{caseId}/review | Supervisor, reliability engineer, admin | UUID, no body | { case: Review } |
| POST /cases/{caseId}/submit | Technician | Empty or {}. Requires an initial DRAFT | SUBMITTED |
| POST /cases/{caseId}/verify | Supervisor | { evidenceRef: string, checklist: ReviewChecklist, comment?: string, review_duration_ms?: number }. Legacy `evidence` and `evidenceRefs` arrays remain accepted for backward compatibility. Requires SUBMITTED | VERIFIED |
| POST /cases/{caseId}/reject | Supervisor | { reason: string }. Requires SUBMITTED | REJECTED |
| POST /cases/{caseId}/reopen | Original technician | Empty or {}. Requires REJECTED and recorded creator provenance | DRAFT |
| POST /cases/{caseId}/resubmit | Technician | Empty or {}. Requires a reopened DRAFT | SUBMITTED |
| POST /cases/{caseId}/revoke | Reliability engineer, admin | { reason: string }. Requires VERIFIED | REVOKED |

Sign in using `POST /auth/login` with email and password. Read `access_token` and `user.role` from the response. The web client already has session helpers. Use `GET /taxonomy/equipment-classes` and `GET /taxonomy/subsystems?equipment_class_id=...` for class/subsystem IDs. Both return an items array with pagination. The case list remains a management route. A text query on that list searches verified, evidence-backed cases. New technician screens use the ranked search route.

## Search

~~~ts
type SearchInput = {
  query: string                       // nonblank, at most 2,000 characters
  equipment_class_id?: string | null  // confirmed class ID, 1–100 characters
  subsystem_id?: number | null        // positive safe integer belonging to that class
  model_designation?: string | null   // nonblank, at most 300 characters
}
type Hit = {
  case_id: string
  case_reference: string
  case_status: "VERIFIED"
  citation_url: string
  equipment_class_id: string
  subsystem_id: number | null
  symptom_text: string
  model_designation: string | null   // stored designation, as recorded
  model_label: string                // displays “Model not recorded” when missing
  model_match: "SAME" | "DIFFERENT" | "NOT_RECORDED" | "NOT_COMPARED"
  similarity: number                // cosine resemblance in [-1, 1]
  is_synthetic: boolean
  tier3_approval_required: boolean
  match_type: "STRICT" | "RELAXED" | "BACKGROUND"
  informational_only: boolean
}
type Warning = { code: string, message: string }
type SearchResponse = {
  strict_status: "OK" | "NO_RESULTS" | "SUBSYSTEM_NOT_CONFIRMED" | "EQUIPMENT_NOT_CONFIRMED"
  strict_results: Hit[]
  context_kind: "NONE" | "RELAXED" | "BACKGROUND"
  context_results: Hit[]
  warnings: Warning[]
}
~~~

Strict results require the same organization, live verified case, supporting review record, eligible status, compatible vector, class and subsystem. The server returns the three closest candidates at most. Equal scores are ordered by case reference. With one or two matches, display those counts and the server warning. At zero, show the empty state. With fewer than three, display up to three qualifying same-class cases with a different or unknown subsystem in a separate informational group. With only a class confirmed, the entire result is informational. With neither identifier, tenant-scoped background reading is possible. A subsystem without its class is invalid. An empty context array has kind NONE.

Use the supplied model flag to display a difference when both labels are present. A missing stored model always yields NOT_RECORDED. A missing requested model with a recorded result yields NOT_COMPARED. Present similarity as resemblance. The strict flag establishes historical comparability. It confers no permission to execute an intrusive step.

Illustrative successful response for one strict synthetic case:

~~~json
{
  "strict_status": "OK",
  "strict_results": [{
    "case_id": "11111111-1111-4111-8111-111111111111",
    "case_reference": "STRICT-A",
    "case_status": "VERIFIED",
    "citation_url": "/api/v1/retrieval/cases/11111111-1111-4111-8111-111111111111/citation?context=EXAMPLE_REPLACE_WITH_RETURNED_TOKEN",
    "equipment_class_id": "EQ-PUMP", "subsystem_id": 1,
    "symptom_text": "bearing temperature", "model_designation": null,
    "model_label": "Model not recorded", "model_match": "NOT_RECORDED",
    "similarity": 0.82, "is_synthetic": true, "tier3_approval_required": true,
    "match_type": "STRICT", "informational_only": false
  }],
  "context_kind": "NONE", "context_results": [],
  "warnings": [{"code":"LIMITED_HISTORY","message":"Only 1 strict verified match(es) on record for this equipment and subsystem."}]
}
~~~

An empty completed strict search returns:

~~~json
{"strict_status":"NO_RESULTS","strict_results":[],"context_kind":"NONE","context_results":[],"warnings":[{"code":"NO_RESULTS","message":"No verified history for this equipment and subsystem yet."}]}
~~~

## Citation and review schemas

~~~ts
type Status = "DRAFT" | "SUBMITTED" | "VERIFIED" | "REJECTED" | "REVOKED"
type Summary = {
  case_id: string, case_reference: string, case_title: string | null,
  case_status: Status, symptom_text: string, equipment_class_id: string, subsystem_id: number | null
}
type Evidence = {
  // Canonical format: `${case_id}/${kind}/${key}`; send this value verbatim when verifying.
  evidenceRef: string, kind: "SOURCE" | "STEP" | "MEDIA" | "ATTACHMENT" | "RECORDING" | "FIELD",
  label: string, description: string | null, url: string | null
}
type ReviewChecklist = {
  audio_transcript_reviewed: true,
  outcome_validated: true,
  safety_tier_checked: true
}
type Step = {
  step_number: number, tier: 1 | 2 | 3, diagnostic_question: string | null,
  check_measurement: string | null, safety_warning: string | null,
  supervisor_approval_required: boolean, access: "AVAILABLE" | "APPROVAL_REQUIRED" | "INFORMATIONAL"
}
type Citation = Summary & {
  case_status: "VERIFIED", is_synthetic: boolean, model_designation: string | null,
  model_label: string, evidence: Evidence[], steps: Step[], outcome: string | null,
  verification: { reviewer: string, verified_at: string, evidenceRef: string },
  tier3_approval_required: boolean
}
type Review = Summary & {
  model_designation: string | null, verification_duration_seconds: number | null,
  evidence: Evidence[], steps: Step[], outcome: string | null,
  allowed_actions: ("VERIFY" | "REJECT" | "REVOKE")[],
  history: {
    action: "SUBMITTED" | "VERIFIED" | "REJECTED" | "REOPENED" | "RESUBMITTED" | "REVOKED",
    actor_id: string, recorded_at: string, evidenceRef: string | null,
    note: string | null, reason: string | null, outcome: string | null
  }[]
}
~~~

Open the authenticated citation URL supplied with the hit. The unqualified URL shows historical evidence. A strict URL carries a signed 15-minute context for that user, tenant, case and confirmed pair. Follow the URL verbatim. The server validates the signature and live case before showing recorded Tier 1/2 steps. A stale or invalid context returns 400 INVALID_QUERY. A fresh search refreshes it. A restricted step contains null instruction fields and APPROVAL_REQUIRED. The current release has no endpoint to authorize field execution. Use the match and similarity from the originating hit alongside the citation. A missing or withdrawn citation returns the same 404 as an inaccessible case.

Evidence references identify fields, linked sources, steps, media, promoted draft attachments and recordings. Send the selected `evidenceRef` verbatim in the single-string field; do not normalize it in the frontend. The backend validates the case binding, resolves the evidence kind and verifies tenant/case ownership. Legacy array-based `evidence` and `evidenceRefs` request formats remain accepted for backward compatibility. Only MEDIA, ATTACHMENT and RECORDING references qualify as mandatory verification evidence. SOURCE, STEP and FIELD are supporting context only and cannot satisfy the verification evidence requirement. Media can have an identifier without a download URL. A promoted draft attachment can have an authorized download URL when the caller may read the underlying draft. Never construct a storage URL. Display missing outcomes as unrecorded. The outcome field contains a reviewer-recorded result. Post-repair procedures and acceptance criteria describe work to do and do not populate it.

The queue returns submitted cases oldest update first. An empty first page is `{"items":[],"total":0,"count":0,"limit":20,"offset":0}`. Render decision controls from allowed_actions. Verification requires a nonblank evidenceRef up to 512 characters returned by this case and the full verification checklist. Optional note and decision reasons are nonblank strings up to 2,000 characters. The optional recorded outcome allows up to 4,000 characters. Optional whole-number review duration is 0–2,147,483,647 seconds as reported by the reviewer client. Refresh detail after each decision. For example, a successful verification returns `{"caseId":"11111111-1111-4111-8111-111111111111","status":"VERIFIED"}`.

## Errors

~~~json
{"error":{"code":"VALIDATION_ERROR","message":"Select evidence for this case.","correlation_id":"request-1234","details":[{"field":"evidenceRef","issue":"Unknown case evidence."}]}}
~~~

| HTTP | Common codes | Client action |
|---|---|---|
| 400 | VALIDATION_ERROR, INVALID_QUERY, INVALID_ID, INVALID_JSON | Correct the highlighted body, path or query parameter. Unknown body fields are rejected on the new endpoints. |
| 401 | AUTHENTICATION_REQUIRED, INVALID_TOKEN, INVALID_CREDENTIALS at login | Sign in. |
| 403 | FORBIDDEN | Hide the decision for this role. |
| 404 | CASE_NOT_FOUND | Remove stale results or reload the queue. |
| 409 | INVALID_CASE_TRANSITION | Reload current state before deciding again. |
| 413 | PAYLOAD_TOO_LARGE | Reduce request size. |
| 503 | RETRIEVAL_UNAVAILABLE, DATABASE_UNAVAILABLE | Retain the query and offer retry. AI timeout, unavailable service and invalid AI output produce RETRIEVAL_UNAVAILABLE. |
| 500 | INTERNAL_ERROR | Retain the correlation ID for support. |

## Example requests

Set API to the backend base URL including /api/v1. TOKEN is a technician token. REVIEWER is a supervisor token. CASE_ID is a submitted case UUID. Use the subsystem ID from your own taxonomy.

~~~bash
curl -sS "$API/taxonomy/subsystems?equipment_class_id=EQ-PUMP" -H "Authorization: Bearer $TOKEN"
curl -sS "$API/retrieval/search" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"query":"bearing temperature","equipment_class_id":"EQ-PUMP","subsystem_id":1}'
curl -sS "$API/retrieval/cases/$CASE_ID/citation" -H "Authorization: Bearer $TOKEN"
curl -sS "$API/cases/review-queue" -H "Authorization: Bearer $REVIEWER"
curl -sS "$API/cases/$CASE_ID/review" -H "Authorization: Bearer $REVIEWER"
~~~

For verification, save a body containing the selected evidenceRef and optional outcome in verify.json, then run:

~~~bash
curl -sS "$API/cases/$CASE_ID/verify" -H "Authorization: Bearer $REVIEWER" \
  -H 'Content-Type: application/json' --data-binary @verify.json
~~~
