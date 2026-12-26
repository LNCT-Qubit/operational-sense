# Case lifecycle & audit contract (Sprint 3 · S3-09 · Domain 4 – Namita)

Status: **proposed working contract** for Domain 2 (routes), Domain 5 (schema/RBAC), Domain 1 (UI), Domain 3 (retrieval) and Adrika (S3-08 / S3-10).
Implementation: `services/backend/src/modules/cases/` (`case-lifecycle.ts` = rules, `case.repository.ts` = persistence).

## 1. Status vocabulary and allowed transitions

`DRAFT · SUBMITTED · UNDER_REVIEW · VERIFIED · REJECTED · REVOKED` (same values as the DB CHECK in migration 016).

| From | To | Triggered by | Notes |
|---|---|---|---|
| DRAFT | SUBMITTED | `POST /cases/:id/submit` (creator or reviewer) | |
| SUBMITTED | VERIFIED | `POST /cases/:id/verify` | Tier 1/2 (`required_approvals = 1`) |
| SUBMITTED | UNDER_REVIEW | `POST /cases/:id/verify` | Tier 3: first of two approvals. Not retrievable yet |
| UNDER_REVIEW | VERIFIED | `POST /cases/:id/verify` (a **different** reviewer) | second approval |
| SUBMITTED / UNDER_REVIEW | REJECTED | `POST /cases/:id/reject` | reason required |
| VERIFIED | REVOKED | `POST /cases/:id/revoke` | reason required; row is kept, history kept |
| REJECTED / REVOKED | SUBMITTED | `POST /cases/:id/submit` | new `review_cycle`, `approval_count = 0` |

Everything else is `409 INVALID_CASE_TRANSITION`. In particular: `DRAFT → VERIFIED` and `REVOKED → VERIFIED` are not allowed
(the DB trigger permits `DRAFT → VERIFIED`; the service layer is deliberately stricter).

## 2. Endpoints (reviewer = SUPERVISOR | RELIABILITY_ENGINEER | ADMIN)

| Method & path | Role | Body | Success |
|---|---|---|---|
| `POST /api/v1/cases/:id/submit` | any (technician only for own case) | – | `200 { case, from_status, review_cycle }` |
| `POST /api/v1/cases/:id/verify` | reviewer | `{ evidence[≥1], checklist{3×true}, comment?, review_duration_ms? }` | `200 { case, decision, from_status, final_verified, indexed_for_retrieval }` |
| `POST /api/v1/cases/:id/reject` | reviewer | `{ comment (≥10 chars), evidence[]?, … }` | `200 { case, decision, from_status, final_verified:false }` |
| `POST /api/v1/cases/:id/revoke` | reviewer | `{ comment (≥10 chars), evidence[]?, … }` | `200 { case, decision, from_status, final_verified:false }` |
| `GET  /api/v1/cases/:id/decisions` | reviewer | – | `200 { items: decision[], count }` newest first, each with `evidence[]` |

`evidence[]` item: `{ kind: "media" | "attachment" | "recording", id: <uuid>, note?: string }`.
`checklist` keys: `audio_transcript_reviewed`, `outcome_validated`, `safety_tier_checked` (must be `true` for verify), `post_repair_verified` (optional).

### Error codes (HTTP 4xx envelope from `error-handling.md`)

`400 EVIDENCE_REQUIRED` · `400 INCOMPLETE_VERIFICATION_CHECKLIST` · `400 REJECTION_REASON_REQUIRED` · `400 REVOCATION_REASON_REQUIRED` ·
`400 INVALID_REFERENCE` (evidence id not in this tenant) · `403 SELF_APPROVAL_PROHIBITED` · `403 FORBIDDEN` ·
`404 CASE_NOT_FOUND` (also returned for another tenant's case) · `409 INVALID_CASE_TRANSITION` · `409 ALREADY_APPROVED_BY_REVIEWER` · `409 REVOKE_REQUIRED`.

## 3. What is persisted per decision (append-only)

`case_decision_history`: `reviewer_id`, `reviewer_role`, `decision` (APPROVED/REJECTED/REVOKED), `comments` (reason), `decided_at`,
`review_stage`, `review_cycle`, checklist flags, `review_duration_ms`. `case_decision_evidence`: one row per evidence reference.
`audit_log`: `CASE_SUBMITTED`, `CASE_APPROVAL_RECORDED`, `CASE_VERIFIED`, `CASE_REJECTED`, `CASE_REVOKED` with
`{decision_id, from_status, to_status, review_cycle, approval_count, reason, evidence_count}` and the acting user.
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
* **Adrika (S3-08 / S3-10):** this layer enforces *that* evidence + the 3-item checklist are present on Verify and that Tier 3 needs two
  distinct reviewers (`required_approvals`). *Which* evidence is sufficient and Tier 3 approval semantics are hers.
* **Domain 5:** see open questions in the hand-over note (evidence ↔ case relationship, reviewer role names).
