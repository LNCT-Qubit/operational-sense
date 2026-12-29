# Sprint 3 frontend API contract

**Status:** As implemented in the current Express backend (baseline `3b24b5a`, including the Domain 4 lifecycle consolidation in `d0a4cd6`). This document describes the code, not proposed WS-06 changes. Known incompatibilities are listed explicitly below.

Use the backend origin plus `/api/v1`. The Vite development proxy supports relative URLs. Except login, the routes below require `Authorization: Bearer <access_token>`. Send JSON bodies with `Content-Type: application/json`. Case and evidence IDs are UUIDs; equipment class IDs are strings and subsystem IDs are positive integers. The backend derives tenant, actor and role from the signed session; do not send a tenant ID. Response timestamps are ISO 8601 strings.

## Routes

All routes in this table return HTTP 200 on success. Paths are relative to `/api/v1`.

- **All roles:** TECHNICIAN, SUPERVISOR, RELIABILITY_ENGINEER, ADMIN.
- **Reviewer:** SUPERVISOR, RELIABILITY_ENGINEER, ADMIN. The service also enforces state, tenant and self-review restrictions.
- **Creator/admin:** any authenticated role whose user ID matches the case's recorded `created_by`, or ADMIN in the same tenant. Merely being a technician or reviewer does not authorize changing somebody else's case.

| Method and path | Authorized roles | Request | Response |
|---|---|---|---|
| POST /search/similar | All roles | SimilarSearchInput | SearchResponse |
| GET /search/cases | All roles | KeywordSearchQuery | SearchResponse |
| GET /cases | All roles, visibility restrictions apply | Case list query (below) | { items: OperationalCaseRow[], count, total, limit, offset } |
| GET /cases/{caseId} | All roles, visibility restrictions apply | UUID | { case: OperationalCaseRow } |
| GET /cases/review-queue | Reviewer | limit 1–100, default 20; offset 0–1,000,000, default 0 | ReviewQueueResponse |
| GET /cases/{caseId}/review | Reviewer | UUID | { case: Review } |
| POST /cases/{caseId}/submit | Creator/admin | Empty body or {}. DRAFT or REVOKED | SubmitResult (SUBMITTED) |
| POST /cases/{caseId}/reopen | Creator/admin | Empty body or {}. REJECTED only | ReopenResult (DRAFT) |
| POST /cases/{caseId}/resubmit | Creator/admin | Empty body or {}. Reopened DRAFT (review_cycle > 1) or REVOKED | SubmitResult (SUBMITTED) |
| POST /cases/{caseId}/verify | Reviewer | DecisionInput; evidence and checklist required. SUBMITTED or legacy UNDER_REVIEW | VerifyResult (SUBMITTED or VERIFIED) |
| POST /cases/{caseId}/reject | Reviewer | DecisionInput; comment required. SUBMITTED or UNDER_REVIEW | DecisionResult (REJECTED) |
| POST /cases/{caseId}/revoke | Reviewer | DecisionInput; comment required. VERIFIED | DecisionResult (REVOKED) |
| GET /cases/{caseId}/decisions | Reviewer | UUID | { items: Decision[], count: number } |
| PATCH /cases/{caseId} | All roles, repository enforces edit permissions | PatchCaseInput (see case.types.ts) | { case: OperationalCaseRow } |

Sign in using `POST /auth/login` with email and password. Read `access_token` and `user.role` from its response. Use `GET /taxonomy/equipment-classes` and `GET /taxonomy/subsystems?equipment_class_id=...` for picker IDs. Both return `{ items, count, limit, offset }`.

The management case list accepts `limit` (1–100, default 20), `offset` (0–1,000,000, default 0), `status`, `equipment_class_id` (max 100 chars), `subsystem_id` (positive integer), `q` (max 200 chars) and `mine` (true/false or 1/0). A nonblank text query restricts all roles to VERIFIED, eligible cases. Without a query, technicians see verified/eligible cases by default, or their own cases when filtering DRAFT, SUBMITTED, UNDER_REVIEW or REJECTED, or when setting mine=true. The mine filter is owner-scoped for technicians only. Use the ranked search routes for the new search screens.

The previous `POST /retrieval/search` and `GET /retrieval/cases/{caseId}/citation` endpoints are **not mounted** in the current application. Do not call them or expect a citation URL or signed citation context in search results. The current public search routes are mounted through `createSearchRouter` at `/api/v1/search`. Internal AI retrieval routes are not frontend endpoints.

## Search

### POST /search/similar

~~~ts
type SearchMode = "hybrid" | "keyword_baseline"
type SimilarSearchInput = {
  equipment_class_id: string           // required, nonblank, max 100 chars
  symptom: string                      // required, nonblank, max 4000 chars
  case_id?: string | null              // UUID; if provided, logs AI_MATCH_RETRIEVED
  subsystem_id?: number | null         // positive integer
  operating_condition?: string | null  // max 4000 chars
  observation?: string | null          // max 10000 chars
  measurements?: Record<string, unknown> | null
  top_k?: number                       // integer 1–20, default 5
  mode?: SearchMode                    // default hybrid
}
~~~

Unknown JSON properties are rejected. The service concatenates symptom, operating condition, observation and measurements into the search query.

### GET /search/cases

Query parameters: `q` (required, nonblank, max 400 characters), `equipment_class_id` (optional, max 100 characters), `subsystem_id` (optional positive integer), `mode` (hybrid or keyword_baseline, default hybrid), `limit` (integer 1–50, default 10). Both search endpoints return the same response shape.

~~~ts
type EvidenceStrength = "Strong" | "Moderate" | "Limited" | "No evidence"
type SearchMatch = {
  case_id: string
  case_reference: string
  case_title: string | null
  equipment_class_id: string
  subsystem_id: number | null
  subsystem_name: string | null
  model_designation: string | null
  component_name: string | null
  symptom_text: string
  operating_status: string | null
  primary_suspected_cause: string | null
  confirmed_cause: string | null
  corrective_action_text: string | null
  required_spares_text: string | null
  observed_outcome: string | null
  confirmed_count: number
  rejected_count: number
  collision_cluster_id: string | null
  source_reliability: string | null
  updated_at: string
  rank?: number                       // PostgreSQL full-text rank when present
  evidence_strength: EvidenceStrength
  match_rank: number                  // 1-based
  stage1_match: "strict" | "relaxed"
}
type SearchResponse = {
  disclaimer: string
  no_evidence: boolean
  evidence_strength: EvidenceStrength
  collision_detected: boolean
  stage1_filter_applied: {
    equipment_class_id: string | null
    subsystem_id: number | null
    relaxed: boolean
  }
  mode_used: SearchMode
  fallback_used: boolean
  matches: SearchMatch[]
}
~~~

The backend reloads AI matches from tenant-scoped, non-deleted, VERIFIED and retrieval-eligible cases; keyword search applies the same case filters. Hybrid mode requests the AI service and falls back to PostgreSQL full-text search if it is absent or fails. The field `mode_used` remains the requested mode; check `fallback_used` to detect a fallback. Keyword search retries at the equipment-class level without the subsystem only if the initial strictly filtered keyword search returns zero hits. Hybrid matches may include relaxed matches from AI. The response is a single ranked list, not separate strict/context arrays. There is no public similarity score or model-match flag in this DTO. For technician search results, `corrective_action_text` is null. Similarity is not diagnosis and search is not field-execution authorization.

Evidence strength is computed from counts: Strong requires at least 15 confirmations and a confirmation ratio of 0.8 or higher; Moderate requires at least 7 and a ratio of 0.7 or higher; Limited requires at least 1; otherwise No evidence. The overall strength is the highest match strength. `no_evidence` means zero matches, not that every match has a nonzero confirmation count.

Example empty response:

~~~json
{
  "disclaimer": "Similarity ≠ Diagnosis. These verified historical cases resemble your observation on available signals. Perform physical checks to confirm.",
  "no_evidence": true,
  "evidence_strength": "No evidence",
  "collision_detected": false,
  "stage1_filter_applied": {
    "equipment_class_id": "EQ-PUMP",
    "subsystem_id": 1,
    "relaxed": false
  },
  "mode_used": "hybrid",
  "fallback_used": false,
  "matches": []
}
~~~

## Case lifecycle and roles

~~~ts
type Status = "DRAFT" | "SUBMITTED" | "UNDER_REVIEW" | "VERIFIED" | "REJECTED" | "REVOKED"
type RiskTier = "TIER_1" | "TIER_2" | "TIER_3"
type RetrievalEligibility = "demo_only_until_expert_review" | "eligible" | "excluded"
type ReviewerRole = "SUPERVISOR" | "RELIABILITY_ENGINEER" | "ADMIN"
~~~

| Current status | Action | Result |
|---|---|---|
| DRAFT | submit | SUBMITTED; cycle unchanged, approvals = 0 |
| REJECTED | reopen | DRAFT; review_cycle increments once, approvals reset to 0 |
| Reopened DRAFT | submit or resubmit | SUBMITTED; same new review cycle, approvals = 0 |
| SUBMITTED / UNDER_REVIEW | verify | VERIFIED for Tier 1/2; Tier 3 first approval stays SUBMITTED, second distinct approval moves to VERIFIED |
| SUBMITTED / UNDER_REVIEW | reject | REJECTED; preserves review cycle and approval count until reopening |
| VERIFIED | revoke | REVOKED; excluded from retrieval, vector cleared |
| REVOKED | submit or resubmit | SUBMITTED; review_cycle increments, approvals reset to 0 |

The normal Tier 3 first approval in Migration 019 stays SUBMITTED, not UNDER_REVIEW. UNDER_REVIEW is still a recognized status and input to decision endpoints. A legacy UNDER_REVIEW row must have sufficient prior approvals for the next approval to reach VERIFIED; an incomplete approval that attempts UNDER_REVIEW → SUBMITTED conflicts with the Migration 019 database trigger and is rejected. Only final verification makes the case retrieval-eligible. `indexed_for_retrieval` can be false even after final verification if embedding was not performed or failed; verification remains committed.

Direct REJECTED → SUBMITTED, direct DRAFT → VERIFIED, and repeated reopening are invalid. Reopen clears `verified_at` and excludes the case from retrieval. Submit clears verification/revocation timestamps and excludes it. A reopened DRAFT may be edited using PATCH; lifecycle fields `caseStatus`, `riskTier` and `retrievalEligibility` cannot be patched. A creator or admin can edit the DRAFT; the repository imposes additional restrictions on other states.

A reviewer cannot decide on a case they created, and cannot approve after reopening, submitting or editing that DRAFT in the current review cycle. Duplicate approvals by the same reviewer in that cycle are rejected. The decision, evidence links, status update and audit event are persisted transactionally. Tier 3 requires two distinct approvals in the current cycle, including after reopening. Do not treat a successful HTTP 200 as proof of final verification.

## Decision request bodies

These are the actual request fields for `POST /cases/{caseId}/verify`, `/reject` and `/revoke`.

~~~ts
type EvidenceKind = "media" | "attachment" | "recording"
type EvidenceInput = string | { kind: EvidenceKind, id: string, note?: string | null }
type DecisionInput = {
  evidence?: EvidenceInput[]          // up to 20 items
  evidenceRefs?: EvidenceInput[]      // alternative array; up to 20 items
  checklist?: {
    audio_transcript_reviewed?: boolean
    outcome_validated?: boolean
    safety_tier_checked?: boolean
    post_repair_verified?: boolean
  }
  comment?: string | null             // max 4000 chars
  review_duration_ms?: number         // integer 0–86400000
}
~~~

- **Verify:** at least one valid reference across the arrays, and `audio_transcript_reviewed`, `outcome_validated`, `safety_tier_checked` must all be true. Comment and post_repair_verified are optional.
- **Reject/revoke:** comment is required, at least 10 characters after trimming; evidence and checklist are optional.
- The arrays can be combined and are deduplicated by normalized kind and UUID (first occurrence wins). String references have a maximum of 120 characters and are trimmed. Prefixes are case-sensitive, UUIDs are normalized to lowercase. Structured notes allow up to 500 characters.
- Accepted strings: `media_<uuid>`, `att_<uuid>`, `rec_<uuid>`. Bare UUID strings, unknown prefixes and slash-separated references are rejected.
- Unknown request fields, including singular `evidenceRef`, top-level `note`, `reason`, `outcome` and `reviewDurationSeconds`, are not accepted by the current decision validator. Use `comment` for the review note/reason and `review_duration_ms` for timing. The decision API does not presently accept a separate outcome field.

Example verify request (replace the UUID with a real, valid media ID for the case):

~~~json
{
  "evidence": ["media_550e8400-e29b-41d4-a716-446655440000"],
  "checklist": {
    "audio_transcript_reviewed": true,
    "outcome_validated": true,
    "safety_tier_checked": true
  },
  "comment": "Supporting evidence reviewed.",
  "review_duration_ms": 45000
}
~~~

Equivalent evidence reference in object form: `{"kind":"media","id":"550e8400-e29b-41d4-a716-446655440000"}`.

Example reject or revoke body:

~~~json
{"comment":"Additional diagnostic measurements are required."}
~~~

### Evidence persistence and current review API mismatch (WS-06)

Migration 017 (`017_case_decision_evidence.sql`) persists exactly one of media_id, attachment_id or recording_id per decision evidence row. The API validates existence and tenant scope inside the decision transaction. Media must be live and belong to the case. Attachments must be live and linked through a live draft to the case (or to the active draft for a draft decision). Recordings must exist in the same organization; if live drafts link the recording, the repository rejects incompatible draft/case links. The current recording validation permits same-tenant recordings with no live draft link.

**Known mismatch:** GET /cases/{caseId}/review returns display evidence references as `caseId/kind/key` where kind is SOURCE, STEP, MEDIA or FIELD. These are not valid inputs to the decision parser.

| Review response kind | Current decision API support |
|---|---|
| MEDIA (uploaded media) | Only as media-prefixed UUID or explicit media object |
| MEDIA (promoted draft attachment) | Only as att-prefixed UUID or explicit attachment object |
| SOURCE | Not supported as decision evidence |
| STEP | Not supported as decision evidence |
| FIELD | Not supported as decision evidence |
| RECORDING (not currently returned as a separate display kind) | Supported as rec-prefixed UUID or recording object |

Both uploaded media and promoted draft attachments use the display kind MEDIA. The review response has no explicit decision-evidence type or selectable flag and does not separately enumerate recording IDs. Consequently the frontend must not blindly convert all MEDIA references to `media_` or pass the returned slash-separated value unchanged. It can submit the supported array/object format when the actual evidence type and UUID are reliably known; otherwise review-to-verify integration is blocked on a backend response/validator alignment. A display URL, when present, must be used as supplied; never construct a storage URL. Display evidence may exist without a download URL, and the media display query does not filter soft-deleted media, although the decision validator rejects them during persistence.

**Not implemented:** accepting singular/verbatim `evidenceRef`, emitting canonical selectable decision references, or resolving legacy slash-separated references. These are proposed compatibility changes, not part of this as-built contract. Broader evidence sufficiency policy requires Domain 4 confirmation. No modification to Migration 017 is required to use its existing three evidence types.

## Review response schemas

~~~ts
type Summary = {
  case_id: string
  case_reference: string
  case_title: string | null
  case_status: Status
  symptom_text: string
  equipment_class_id: string
  subsystem_id: number | null
}
type LifecycleFields = {
  risk_tier: RiskTier
  required_approvals: number
  approval_count: number
  review_cycle: number
  created_by: string | null
  retrieval_eligibility: RetrievalEligibility
}
type ReviewQueueItem = Summary & LifecycleFields & { status_updated_at: string }
type ReviewQueueResponse = {
  items: ReviewQueueItem[], total: number, count: number, limit: number, offset: number
}
type DisplayEvidence = {
  evidenceRef: string                 // caseId/kind/key; display only
  kind: "SOURCE" | "STEP" | "MEDIA" | "FIELD"
  label: string
  description: string | null
  url: string | null
}
type Step = {
  step_number: number
  tier: 1 | 2 | 3
  diagnostic_question: string | null
  check_measurement: string | null
  safety_warning: string | null
  supervisor_approval_required: boolean
  access: "AVAILABLE" | "APPROVAL_REQUIRED" | "INFORMATIONAL"
}
type DecisionEvidence = {
  evidence_link_id: string
  media_id: string | null
  attachment_id: string | null
  recording_id: string | null
  note: string | null
}
type Decision = {
  decision_id: string
  case_id: string
  reviewer_id: string
  reviewer_role: ReviewerRole
  decision: "APPROVED" | "REJECTED" | "REVOKED" | "CHANGES_REQUESTED"
  review_stage: 1 | 2
  review_cycle: number
  post_repair_verified: boolean
  audio_transcript_reviewed: boolean
  outcome_validated: boolean
  safety_tier_checked: boolean
  review_duration_ms: number | null
  comments: string | null
  decided_at: string
  evidence: DecisionEvidence[]
}
type Review = Summary & LifecycleFields & {
  model_designation: string | null
  verification_duration_seconds: number | null
  evidence: DisplayEvidence[]
  steps: Step[]
  outcome: string | null
  allowed_actions: ("VERIFY" | "REJECT" | "REVOKE" | "REOPEN")[]
  history: {
    action: "SUBMITTED" | "APPROVAL_RECORDED" | "VERIFIED" | "REJECTED" |
            "REOPENED" | "RESUBMITTED" | "REVOKED"
    actor_id: string | null
    recorded_at: string
    evidenceRef: string | null
    note: string | null
    reason: string | null
    outcome: string | null
    previous_review_cycle: number | null
    new_review_cycle: number | null
  }[]
  decisions: Decision[]
}
~~~

The queue includes SUBMITTED and UNDER_REVIEW cases, sorted oldest status update first (then updated_at and case_id). Empty first page: `{"items":[],"total":0,"count":0,"limit":20,"offset":0}`. The detail endpoint is reviewer-only, even though a technician creator can reopen through the separate lifecycle endpoint. Use the server's `allowed_actions` as UI guidance; it does not replace authorization/validation on submission. The current action list does not pre-check the full edit/reopen/submit self-approval guard, so a displayed action can still receive 403. Restricted steps have null diagnostic/check fields and APPROVAL_REQUIRED; this endpoint does not grant permission to execute them.

Use `decisions` (or GET /cases/{caseId}/decisions, newest first) as the durable source for evidence links, reviewer, comments and millisecond duration. The legacy audit-derived history fields `evidenceRef`, `note` and `outcome` can be null for new decisions because the consolidated engine does not write those old audit fields. Do not assume that `verification_duration_seconds` is updated by a decision's `review_duration_ms`, or fabricate a missing outcome.

## Lifecycle response schemas

`OperationalCaseRow` is the complete operational case DTO defined in `services/backend/src/modules/cases/case.types.ts` (not the compact review summary). It includes case_id, organization_id, case_status, retrieval_eligibility, review_cycle, approval_count, required_approvals and other operational fields. Lifecycle responses return the objects directly, without a further envelope.

~~~ts
type SubmitResult = {
  case: OperationalCaseRow
  from_status: Status
  review_cycle: number
  caseId: string
  status: Status
  approval_count: number
  required_approvals: number
}
type ReopenResult = SubmitResult & { previous_review_cycle: number }
type DecisionResult = SubmitResult & {
  decision: Decision
  final_verified: boolean
  pending_second_approval: boolean
}
type VerifyResult = DecisionResult & { indexed_for_retrieval: boolean }
~~~

For a Tier 3 first approval, expect `status: "SUBMITTED"`, `approval_count: 1`, `required_approvals: 2`, `final_verified: false`, `pending_second_approval: true`, `indexed_for_retrieval: false`. On final approval, expect VERIFIED and final_verified true. Rejection and revocation return final_verified false and pending_second_approval false. Refresh the case or queue after decisions.

## Errors

~~~json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Please correct the highlighted fields.",
    "correlation_id": "request-1234",
    "details": [{"field":"evidence[0]","issue":"invalid UUID"}]
  }
}
~~~

The envelope always includes code, message and correlation_id; details is optional.

| HTTP | Common codes | Client action |
|---|---|---|
| 400 | VALIDATION_ERROR, INVALID_ID, INVALID_QUERY, INVALID_JSON | Correct the request; unsupported fields are rejected by decision and similar-search body schemas. |
| 400 | EVIDENCE_REQUIRED, INVALID_REFERENCE | Provide valid evidence for the case; reload stale data. |
| 400 | INCOMPLETE_VERIFICATION_CHECKLIST | Complete the required checklist. |
| 400 | REJECTION_REASON_REQUIRED, REVOCATION_REASON_REQUIRED | Provide comment with at least 10 trimmed characters. |
| 400 | LIFECYCLE_FIELD_NOT_PATCHABLE | Use the lifecycle action instead of PATCH for status/risk tier/eligibility. |
| 401 | AUTHENTICATION_REQUIRED, INVALID_TOKEN, INVALID_CREDENTIALS | Sign in again or correct login. |
| 403 | FORBIDDEN, SELF_APPROVAL_PROHIBITED | Do not retry with the same unauthorized actor. |
| 404 | CASE_NOT_FOUND, ROUTE_NOT_FOUND | Reload the case or use a mounted endpoint. |
| 409 | INVALID_CASE_TRANSITION, ALREADY_APPROVED_BY_REVIEWER, REVOKE_REQUIRED, CONFLICT | Refresh state and respect review-cycle restrictions. |
| 413 | PAYLOAD_TOO_LARGE | Reduce request size. |
| 503 | DATABASE_UNAVAILABLE | Retry when database is available. AI search failures normally trigger keyword fallback. |
| 500 | INTERNAL_ERROR | Retain the correlation ID for support. |

## Example requests

Set API to the backend base URL including /api/v1. TOKEN is an authenticated creator token, REVIEWER a reviewer token, and CASE_ID a case UUID. Use actual IDs returned by your deployment.

~~~bash
curl -sS "$API/taxonomy/subsystems?equipment_class_id=EQ-PUMP" -H "Authorization: Bearer $TOKEN"
curl -sS "$API/search/similar" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"symptom":"bearing temperature","equipment_class_id":"EQ-PUMP","subsystem_id":1}'
curl -sS "$API/search/cases?q=bearing&equipment_class_id=EQ-PUMP" -H "Authorization: Bearer $TOKEN"
curl -sS "$API/cases/review-queue" -H "Authorization: Bearer $REVIEWER"
curl -sS "$API/cases/$CASE_ID/review" -H "Authorization: Bearer $REVIEWER"
curl -sS "$API/cases/$CASE_ID/decisions" -H "Authorization: Bearer $REVIEWER"
~~~

For a rejected case, the creator or admin can reopen, edit its DRAFT content and submit again:

~~~bash
curl -sS -X POST "$API/cases/$CASE_ID/reopen" -H "Authorization: Bearer $TOKEN"
# PATCH /cases/$CASE_ID with permitted content fields as needed.
curl -sS -X POST "$API/cases/$CASE_ID/submit" -H "Authorization: Bearer $TOKEN"
# Alternatively use /resubmit instead of /submit, not both.
~~~

For a submitted case, save the supported verify body above with a real evidence UUID in verify.json:

~~~bash
curl -sS "$API/cases/$CASE_ID/verify" -H "Authorization: Bearer $REVIEWER" \
  -H 'Content-Type: application/json' --data-binary @verify.json
~~~

## Implementation references

- [Express application wiring](../../../services/backend/src/app.ts)
- [Search routes](../../../services/backend/src/modules/search/search.routes.ts), [validation](../../../services/backend/src/modules/search/search.validation.ts), [types](../../../services/backend/src/modules/search/search.types.ts), [service](../../../services/backend/src/modules/search/search.service.ts), [repository](../../../services/backend/src/modules/search/search.repository.ts)
- [Case routes](../../../services/backend/src/modules/cases/case.routes.ts), [handlers](../../../services/backend/src/modules/cases/case.handlers.ts), [validation](../../../services/backend/src/modules/cases/case.validation.ts), [lifecycle rules](../../../services/backend/src/modules/cases/case-lifecycle.ts), [service](../../../services/backend/src/modules/cases/case.service.ts), [types](../../../services/backend/src/modules/cases/case.types.ts), [repository](../../../services/backend/src/modules/cases/case.repository.ts)
- [Review display evidence](../../../services/backend/src/modules/retrieval/evidence.ts)
- [Migration 016: lifecycle and decision history](../../../database/migrations/016_case_decision_history.sql)
- [Migration 017: decision evidence](../../../database/migrations/017_case_decision_evidence.sql)
- [Migration 018: hybrid search indexes](../../../database/migrations/018_hybrid_search_indexes.sql)
- [Migration 019: strict dual approval and resubmission](../../../database/migrations/019_tier3_strict_and_resubmission.sql)
- [Migration 020: append-only hardening](../../../database/migrations/020_domain5_security_hardening.sql)
- [Lifecycle unit tests](../../../services/backend/tests/lifecycle.unit.test.ts), [PostgreSQL lifecycle integration tests](../../../services/backend/tests/lifecycle.integration.test.ts)
