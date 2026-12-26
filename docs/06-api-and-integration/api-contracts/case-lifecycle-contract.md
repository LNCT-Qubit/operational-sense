# Case lifecycle & audit contract (Sprint 3 · S3-09 · Domain 4 – Namita)

Status: **proposed working contract** for Domain 2 (routes), Domain 5 (schema/RBAC), Domain 1 (UI), Domain 3 (retrieval) and Adrika (S3-08 / S3-10).
Implementation: `services/backend/src/modules/cases/` (`case-lifecycle.ts` = rules, `case.repository.ts` = persistence).

## 1. Status vocabulary and allowed transitions

`DRAFT · SUBMITTED · UNDER_REVIEW · VERIFIED · REJECTED · REVOKED` (the status vocabulary supported by the database; the current Tier 3 approval flow does not move a case into `UNDER_REVIEW`).

| From | To | Triggered by | Notes |
|---|---|---|---|
| DRAFT | SUBMITTED | `POST /api/v1/cases/:id/submit` | Initial submission. |
| SUBMITTED | VERIFIED | `POST /api/v1/cases/:id/verify` | Tier 1/2 (`required_approvals = 1`) after valid evidence and checklist. |
| SUBMITTED | SUBMITTED | `POST /api/v1/cases/:id/verify` | Tier 3: first approval is recorded; `approval_count = 1`, status remains `SUBMITTED`, and retrieval remains excluded. |
| SUBMITTED | VERIFIED | `POST /api/v1/cases/:id/verify` (a **different** reviewer) | Tier 3: second distinct approval satisfies the two-reviewer requirement. |
| SUBMITTED / UNDER_REVIEW | REJECTED | `POST /api/v1/cases/:id/reject` | Reason required. |
| VERIFIED | REVOKED | `POST /api/v1/cases/:id/revoke` | Reason required; row and history are retained. |
| REJECTED | DRAFT | `POST /api/v1/cases/:id/reopen` | Allowed for the original case creator or a same-organization `ADMIN`; starts a new review cycle, resets `approval_count = 0`, clears `verified_at`, and sets retrieval eligibility to `excluded`. |
| DRAFT | SUBMITTED | `POST /api/v1/cases/:id/submit` or `POST /api/v1/cases/:id/resubmit` | Submit the reopened case; the new review cycle is retained and fresh approvals are required. |
| REVOKED | SUBMITTED | `POST /api/v1/cases/:id/submit` or `POST /api/v1/cases/:id/resubmit` | Starts a new review cycle, increments `review_cycle`, resets `approval_count = 0`, keeps retrieval eligibility `excluded`, and requires fresh approvals. |

Direct `REJECTED → SUBMITTED` is rejected with `409 INVALID_CASE_TRANSITION`; a rejected case must be reopened to `DRAFT` first. A `REVOKED` case may be resubmitted through the explicit `REVOKED → SUBMITTED` transition. Other unsupported transitions are rejected with `409 INVALID_CASE_TRANSITION`.

## 2. Endpoints (reviewer = SUPERVISOR | RELIABILITY_ENGINEER | ADMIN)

| Method & path | Role / authorization | Body | Success |
|---|---|---|---|
| `POST /api/v1/cases/:id/submit` | Authenticated role; technician may submit own case | – | `200 { case, from_status, review_cycle }` |
| `POST /api/v1/cases/:id/resubmit` | Authenticated role; case must have been reopened | – | `200 { case, from_status, review_cycle }` |
| `POST /api/v1/cases/:id/reopen` | Original case creator or same-organization `ADMIN` | – | `200` with reopened case and review-cycle details |
| `POST /api/v1/cases/:id/verify` | reviewer | `{ evidenceRef? , evidence[]?, evidenceRefs[]?, checklist{...}, comment?, review_duration_ms? }` | `200 { case, decision, from_status, final_verified, indexed_for_retrieval }` |
| `POST /api/v1/cases/:id/reject` | reviewer | `{ comment (≥10 chars), evidence[]?, evidenceRefs[]?, evidenceRef? }` | `200 { case, decision, from_status, final_verified:false }` |
| `POST /api/v1/cases/:id/revoke` | reviewer | `{ comment (≥10 chars), evidence[]?, evidenceRefs[]?, evidenceRef? }` | `200 { case, decision, from_status, final_verified:false }` |
| `GET /api/v1/cases/:id/decisions` | reviewer | – | `200 { items: decision[], count }` newest first, each with `evidence[]` |

### Decision evidence formats

- **Preferred single reference:** send `evidenceRef` exactly as returned by that case's review API, in the form `<caseId>/<MEDIA|ATTACHMENT|RECORDING>/<uuid>`. The reference must belong to the case being reviewed.
- **Backward-compatible array formats:** `evidence` and/or `evidenceRefs` accept arrays containing either `{ kind: "media" | "attachment" | "recording", id: <uuid>, note?: string }` objects or prefixed UUID strings: `media_<uuid>`, `att_<uuid>`, `rec_<uuid>`.
- `MEDIA`, `ATTACHMENT`, and `RECORDING` are valid decision-evidence kinds. `SOURCE`, `STEP`, and `FIELD` references are supporting context only and cannot satisfy the mandatory verification-evidence requirement.
- Verification requires at least one valid evidence reference and the checklist flags `audio_transcript_reviewed`, `outcome_validated`, and `safety_tier_checked` set to `true`. `post_repair_verified` is optional. Reject and revoke require a reason/comment of at least 10 characters; their evidence is optional.

`checklist` keys: `audio_transcript_reviewed`, `outcome_validated`, `safety_tier_checked` (must be `true` for verify), `post_repair_verified` (optional).

### Error codes (HTTP 4xx envelope from `error-handling.md`)

`400 EVIDENCE_REQUIRED` · `400 INCOMPLETE_VERIFICATION_CHECKLIST` · `400 REJECTION_REASON_REQUIRED` · `400 REVOCATION_REASON_REQUIRED` ·
`400 INVALID_REFERENCE` (evidence reference does not belong to this case/tenant or is not an allowed decision-evidence kind) · `403 SELF_APPROVAL_PROHIBITED` · `403 FORBIDDEN` ·
`404 CASE_NOT_FOUND` (also returned for another tenant's case) · `409 INVALID_CASE_TRANSITION` · `409 ALREADY_APPROVED_BY_REVIEWER` · `409 REVOKE_REQUIRED`.

## 3. What is persisted per decision (append-only)

`case_decision_history`: `reviewer_id`, `reviewer_role`, `decision` (APPROVED/REJECTED/REVOKED), `comments` (reason), `decided_at`,
`review_stage`, `review_cycle`, checklist flags, `review_duration_ms`. `case_decision_evidence`: one row per evidence reference.
`audit_log`: `CASE_SUBMITTED`, `CASE_APPROVAL_RECORDED`, `CASE_VERIFIED`, `CASE_REJECTED`, `CASE_REVOKED` with
`{decision_id, from_status, to_status, review_cycle, approval_count, reason, evidence_count, evidenceRef, evidenceRefs}` and the acting user. For a decision with evidence, `evidenceRef` is the first canonical `<caseId>/<KIND>/<uuid>` reference (used by review history), and `evidenceRefs` contains every canonical reference. A final `CASE_VERIFIED` audit event therefore retains the evidence reference(s) used for verification.
All writes for one decision happen in **one transaction** under a row lock; a failure leaves no partial state.

## 4. Behaviour changes to existing endpoints (closing lifecycle bypasses)

* `PATCH /cases/:id` – `caseStatus` / `retrievalEligibility` are no longer accepted (`400 LIFECYCLE_FIELD_NOT_PATCHABLE`).
* `POST /cases` – may only start as `DRAFT`/`SUBMITTED` for every role; `retrievalEligibility` cannot be supplied
  (`400 LIFECYCLE_STATUS_NOT_SETTABLE` / `LIFECYCLE_FIELD_NOT_SETTABLE`).
* `DELETE /cases/:id` – a `VERIFIED` case returns `409 REVOKE_REQUIRED`; it must be revoked with a reason first.

## 5. Handoffs

* **Domain 3 (S3-12):** after `revoke`, the case has `case_status = REVOKED`, `retrieval_eligibility = excluded`, `revoked_at` set,
  and `deleted_at` **NULL**. Retrieval must filter on those. The `CASE_REVOKED` audit row (case, actor, reason, time) is the
  "dedicated revocation event" called for in `services/AI_Retrieval/documentation/ai-revocation-audit.md`. Vector cleanup is still
  Domain 3's (there is no revoke hook on `RetrievalClient` yet).
* **Adrika (S3-08 / S3-10):** this layer enforces that evidence + the 3-item checklist are present on Verify and that Tier 3 needs two
  distinct reviewers (`required_approvals`). The implemented Tier 3 behavior is documented above: the first approval leaves the case `SUBMITTED`
  and excluded from retrieval; the second distinct approval moves it to `VERIFIED`.
* **Domain 5:** see open questions in the hand-over note (evidence ↔ case relationship, reviewer role names).

## 5. Sprint 4 additions (WS-07), pending D2 contract review

| Method & path | Role | Body | Success |
|---|---|---|---|
| `POST /api/v1/cases/:id/troubleshoot/approvals` | reviewer, not the case creator | `{ step_order, recommended_check, procedure_text }` | `201 { approval }` |

* `POST /cases/:id/troubleshoot/steps` accepts `supervisor_preapproved_by` only if that reviewer has recorded an unused
  approval for the same step order, check and procedure in the current review cycle. One approval covers one logged step.
* A check stored as Tier 3 (or approval-required), or proposed to this case as approval-required, needs approval whatever
  `tier` the client sends.
* After the first Tier 3 approval, content changes return `409 CONTENT_LOCKED_PENDING_SECOND_APPROVAL` (`PATCH /cases/:id`
  and draft-decision `refined_fields`). To change content, reject, reopen and resubmit.
