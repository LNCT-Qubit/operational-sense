# Operational Sense · Sprint 3 API Contract

**Status** · Draft for Domain 2, Frontend, AI and Lifecycle review. . **Existing** routes are present in source. **Proposed** routes and payloads are for implementation and mocks after team agreement. No live API or database was exercised for this contract.

## Shared conventions

Base path is `/api/v1`. JSON request bodies use `Content-Type: application/json`. All endpoints below except login require `Authorization: Bearer <access_token>`. Reuse the web session helper. The API derives actor, organization and role from the verified token. Frontend sends no organization ID. UUIDs and timestamps are JSON strings, timestamps use ISO 8601, and new DTOs use the field names shown below. A field marked `?` may be omitted from a request. Nullable response fields are present with `null`. Lists are always arrays.

## Existing endpoints the screens can reuse

| Screen/use | Endpoint | Request | HTTP 200 response |
|---|---|---|---|
| Sign in | `POST /api/v1/auth/login` | JSON `{ email: string, password: string }` | `{ message: string, access_token: string, token_type: "Bearer", expires_in: number, user: { id: string, name: string, email: string, role: Role } }` |
| Equipment picker | `GET /api/v1/taxonomy/equipment-classes` | Optional query `review_status`, `limit`, `offset` | `{ items: EquipmentClass[], count: number, limit: number, offset: number }` |
| Subsystem picker | `GET /api/v1/taxonomy/subsystems` | Optional query `equipment_class_id`, `review_status`, `limit`, `offset`. Pass the selected class to filter the picker. | `{ items: Subsystem[], count: number, limit: number, offset: number }` |

```ts
type Role = "TECHNICIAN" | "SUPERVISOR" | "RELIABILITY_ENGINEER" | "ADMIN";
type EquipmentClass = {
  equipment_class_id: string; class_name: string; description: string | null;
  review_status: string; source_sheet: string | null;
  source_row_number: number | null; created_at: string;
};
type Subsystem = {
  subsystem_id: number; subsystem_name: string; description: string | null;
  review_status: string; created_at: string;
};
```

Taxonomy pagination defaults to `limit=50&offset=0`, with a maximum limit of 200. The review filter accepts `PENDING_REVIEW`, `APPROVED`, or `REJECTED`. Existing `GET /api/v1/cases` is a CRUD list with full-text search. Existing `POST /api/v1/drafts/:id/decision` is the draft approval flow. Sprint 3 screens should use the proposed search and review routes below once integrated.

## Technician search and citation · Proposed

### POST /api/v1/retrieval/search

```ts
type SearchRequest = {
  query: string;                      // trimmed, 1–2,000 characters
  equipment_class_id?: string | null; // send the ID only after user confirmation
  subsystem_id?: number | null;       // positive safe integer, confirmed for the selected class
  model_designation?: string | null;  // optional recorded model label for comparison
};
type SearchHit = {
  case_id: string;
  case_reference: string;
  equipment_class_id: string;
  subsystem_id: number | null;
  symptom_text: string;
  model_designation: string | null;
  model_match: "SAME" | "DIFFERENT" | "NOT_RECORDED" | "NOT_COMPARED";
  similarity: number;                 // cosine resemblance, not diagnostic confidence
  is_synthetic: boolean;
  tier3_approval_required: boolean;
};
type SearchResponse = {
  strict_status: "OK" | "NO_RESULTS" | "SUBSYSTEM_NOT_CONFIRMED" | "EQUIPMENT_NOT_CONFIRMED";
  strict_results: SearchHit[];
  context_kind: "NONE" | "RELAXED" | "BACKGROUND";
  context_results: SearchHit[];
  warnings: { code: string; message: string }[];
};
```

| Input / result | HTTP 200 behaviour |
|---|---|
| Class and subsystem confirmed | Rank same-tenant `VERIFIED`, eligible, non-deleted cases with the exact class and subsystem and a compatible stored embedding. Return up to three strict results. A stored NULL subsystem never matches strict search. |
| Fewer than three strict results | Context may show up to three same-class verified/eligible cases with another or missing subsystem. Keep it separate and label it **Relaxed — informational context**. Exclude strict IDs. At three strict results, return `context_kind: "NONE"` and an empty context array. |
| Class confirmed, subsystem absent | Return `SUBSYSTEM_NOT_CONFIRMED`, no strict results, and optional same-class informational results under the same eligibility rules. |
| Class absent | Return `EQUIPMENT_NOT_CONFIRMED` and no strict results. Optional same-tenant background reading is labelled `BACKGROUND`. Include warning code `EQUIPMENT_NOT_CONFIRMED` and message “Equipment not confirmed: results may be less relevant.” |
| No eligible ranked results | Return HTTP 200 with empty arrays. For a completed strict search use `NO_RESULTS`; missing-context statuses still take precedence. |
| Unknown IDs, subsystem without a class, or subsystem outside the selected class | Return HTTP 400 `VALIDATION_ERROR` with field details. |

The optional model label sets a display flag. It does not change strict class/subsystem eligibility. If the case has no recorded model, use `NOT_RECORDED` and show “Model not recorded”. If the request has no model and the case does, use `NOT_COMPARED`. Otherwise compare trimmed, case-insensitive labels. AI and backend must agree on the final context rules and embedding adapter before implementation. Public search never enables the current Python demo mode. A ranking-service failure returns 503 rather than appearing as an empty result.

**Mock success** · `POST /api/v1/retrieval/search` with `{"query":"bearing garam hai","equipment_class_id":"EQ-PUMP","subsystem_id":1}`

```json
{
  "strict_status": "OK",
  "strict_results": [{
    "case_id": "11111111-1111-4111-8111-111111111111",
    "case_reference": "CASE-MOCK-001",
    "equipment_class_id": "EQ-PUMP",
    "subsystem_id": 1,
    "symptom_text": "Bearing temperature increased",
    "model_designation": null,
    "model_match": "NOT_RECORDED",
    "similarity": 0.82,
    "is_synthetic": true,
    "tier3_approval_required": false
  }],
  "context_kind": "NONE",
  "context_results": [],
  "warnings": []
}
```

**Mock empty** · `{"strict_status":"NO_RESULTS","strict_results":[],"context_kind":"NONE","context_results":[],"warnings":[]}`

### GET /api/v1/retrieval/cases/:caseId/citation

No body or query parameters. HTTP 200 returns `{ citation: Citation }`. Recheck tenant, verified status, eligibility and revocation on open. The same HTTP 404 applies to missing, out-of-tenant and no-longer-eligible citations. Similarity and match flags stay in the search result because they are query-specific.

```ts
type Evidence = {
  evidenceRef: string; // opaque case-bound reference; UI sends it back verbatim
  kind: "SOURCE" | "MEDIA" | "STEP";
  label: string;
  description: string | null;
  url: string | null;  // authorized API link only; never a storage URI
};
type Step = {
  step_number: number;
  tier: 1 | 2 | 3;
  diagnostic_question: string | null;
  check_measurement: string | null;  // null when restricted
  safety_warning: string | null;
  supervisor_approval_required: boolean;
  access: "AVAILABLE" | "APPROVAL_REQUIRED";
};
type Citation = {
  case_id: string;
  case_reference: string;
  case_status: "VERIFIED";
  equipment_class_id: string;
  subsystem_id: number | null;
  model_designation: string | null;
  symptom_text: string;
  is_synthetic: boolean;
  evidence: Evidence[];
  steps: Step[];
  outcome: string | null;
  verification: { reviewer: string; verified_at: string; evidenceRef: string | null };
  tier3_approval_required: boolean;
};
```

Populate outcome and verification fields from recorded data. Never fabricate values for old cases. Legacy approvals without trustworthy reviewer/time provenance must be reconciled before Sprint 3 retrieval. Server-side policy decides Tier 3 access. For a restricted step, return the gate and warning while withholding its action content. Case verification does not grant Tier 3 approval. Approval scope and persistence depend on Domain 4 policy and Domain 5 schema.

## Supervisor queue, review and decisions · Proposed

| Screen/action | Endpoint | Request | HTTP 200 |
|---|---|---|---|
| Review queue | `GET /api/v1/cases/review-queue` | Optional query `limit` (1–100, default 20), `offset` (default 0) | `{ items: ReviewSummary[], count: number, total: number, limit: number, offset: number }` |
| Review detail | `GET /api/v1/cases/:caseId/review` | UUID path param | `{ case: ReviewDetail }` |
| Submit | `POST /api/v1/cases/:caseId/submit` | Empty body or `{}` | `{ caseId: string, status: "SUBMITTED" }` |
| Verify | `POST /api/v1/cases/:caseId/verify` | `{ evidenceRef: string, note?: string }` | `{ caseId: string, status: "VERIFIED" }` |
| Reject | `POST /api/v1/cases/:caseId/reject` | `{ reason: string }` | `{ caseId: string, status: "REJECTED" }` |
| Revoke | `POST /api/v1/cases/:caseId/revoke` | `{ reason: string }` | `{ caseId: string, status: "REVOKED" }` |

```ts
type CaseStatus = "DRAFT" | "SUBMITTED" | "VERIFIED" | "REJECTED" | "REVOKED";
type ReviewSummary = {
  case_id: string;
  case_reference: string;
  case_title: string | null;
  symptom_text: string;
  equipment_class_id: string;
  subsystem_id: number | null;
  case_status: CaseStatus;
};
type ReviewDetail = ReviewSummary & {
  model_designation: string | null;
  evidence: Evidence[];
  steps: Step[];
  outcome: string | null;
  allowed_actions: ("VERIFY" | "REJECT" | "REVOKE")[];
  history: {
    action: "SUBMITTED" | "VERIFIED" | "REJECTED" | "REVOKED";
    actor_id: string;
    recorded_at: string;
    evidenceRef: string | null;
    note: string | null;
    reason: string | null;
  }[];
};
```

Queue contains only submitted cases in the caller's tenant. Empty queue uses HTTP 200 with `items: []`, `count: 0`, and `total: 0` for a tenant with no submitted cases. Domain 4 and 5 must confirm reviewer permissions. UI uses `allowed_actions` and reloads review detail after each decision. The service must independently enforce actor permission and state transition. Verify and reject require `SUBMITTED`; revoke requires `VERIFIED`; submit requires `DRAFT`. Rejection/revocation reasons must be nonblank. Verify requires a selectable, case-bound `evidenceRef` returned by review detail. Domain 4 and 5 own how that opaque reference is stored. Status updates and audit events commit together. Existing draft approval and generic status updates must enforce the same policy before this flow is enabled.

## Errors · Existing envelope

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Please correct the highlighted fields.",
    "correlation_id": "mock-request-001",
    "details": [{ "field": "evidenceRef", "issue": "Select evidence for this case." }]
  }
}
```

`details` is optional. The proposed routes use the existing envelope and these HTTP mappings.

| HTTP | Code(s) | UI behaviour |
|---|---|---|
| 400 | `VALIDATION_ERROR`, `INVALID_QUERY` | Highlight affected field and keep user input. |
| 401 | Auth middleware codes, including `AUTHENTICATION_REQUIRED` and login `INVALID_CREDENTIALS` | Reauthenticate for protected requests. Show login error for invalid credentials. |
| 403 | `FORBIDDEN` | Show permission message. |
| 404 | `CASE_NOT_FOUND` | Show case unavailable without tenant details. |
| 409 | `INVALID_CASE_TRANSITION` (proposed) | Reload case state and available actions. |
| 503 | `RETRIEVAL_UNAVAILABLE` (proposed) | Offer retry and preserve search input. |
| 500 | `INTERNAL_ERROR` | Show a generic error and retain correlation ID. |

## Repository basis and integration decisions

- **Backend** · `services/backend/src/app.ts`, auth and error middleware, and cases/drafts/taxonomy routers establish the existing prefix, envelopes and authentication. Register the proposed literal review-queue path ahead of the existing `GET /cases/:id` matcher.
- **Database** · `005_cases.sql` supplies cases, sources, steps, verification, media and audit foundations. `006_historical_case_vector.sql` and `014_embedding_metadata.sql` supply vector storage and provenance. The proposed review history, evidence-bound verification, and Tier 3 approvals require a confirmed persistence mapping. Existing draft approval is not sufficient proof of evidence-based verification.
- **AI** · `services/AI_Retrieval/retrieval/search.py`, `repository.py` and `db.py` implement Python ranking and tenant-context helpers. Domain 2 and AI still need to wire the internal call and propagate authenticated tenant scope. Require eligibility and live case status in each lane before ranking. `services/ai-engine/app/transcription/server.py` handles the internal transcription flow; it does not provide the public retrieval API.
