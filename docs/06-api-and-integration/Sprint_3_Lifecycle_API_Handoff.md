# Sprint 3 Lifecycle API Handoff

## Who owns the routes?

**Domain 2** builds the Express routes and handlers. It validates requests, derives the actor and organization from the authenticated session, and calls the lifecycle service.

**Domain 4** builds the lifecycle service. It checks permissions, state transitions, and evidence ownership, then saves the status change and audit event in one transaction.

## What contract should Domain 4 follow?

Proposed contract. All actions use POST under `/api/v1/cases/:caseId`.

| Route suffix | Service method | Allowed transition |
|---|---|---|
| `/submit` | `submit(ctx, caseId)` | DRAFT → SUBMITTED |
| `/verify` | `verify(ctx, caseId, { evidenceRef, note? })` | SUBMITTED → VERIFIED |
| `/reject` | `reject(ctx, caseId, { reason })` | SUBMITTED → REJECTED |
| `/revoke` | `revoke(ctx, caseId, { reason })` | VERIFIED → REVOKED |

- **Context** is `{ organizationId: string, actorId: string, role: Role }`. Use the existing backend Role type. The case ID is a string.
- **Return value** is a promise resolving to `{ caseId, status }`. Domain 2 maps service errors to HTTP responses.
- **Inputs** include an optional note for verification and a required reason for rejection or revocation. Domains 4 and 5 still need to agree on the format of `evidenceRef`, which identifies the evidence selected for verification.
