import { ApiError, badRequest, conflict } from '../../http/errors';
import type {
  CaseStatus,
  LockedCaseState,
  RetrievalEligibility,
  ReviewDecision,
} from './case.types';

/**
 * Canonical S3-09 / Migration 019 case lifecycle rules (pure, no I/O).
 *
 * Service-layer source of truth aligned 100% with `enforce_operational_case_lifecycle` (migration 019).
 * The database trigger is the last line of defence; invalid moves return 409 here instead of raw SQL errors.
 *
 *   DRAFT --submit--> SUBMITTED --approve--> VERIFIED --revoke--> REVOKED
 *                        |  \                  ^
 *                        |   +--approve (Tier 3, 1st of 2: stays SUBMITTED, excluded)--> --approve (2nd distinct)--> VERIFIED
 *                        +--reject--> REJECTED --reopen (cycle + 1, approvals = 0)--> DRAFT --submit/resubmit--> SUBMITTED
 *   REVOKED --submit/resubmit (cycle + 1, approvals = 0)--> SUBMITTED
 */
export const LIFECYCLE_TRANSITIONS: Readonly<Record<CaseStatus, readonly CaseStatus[]>> = {
  DRAFT: ['SUBMITTED'],
  SUBMITTED: ['UNDER_REVIEW', 'VERIFIED', 'REJECTED'],
  UNDER_REVIEW: ['VERIFIED', 'REJECTED'],
  VERIFIED: ['REVOKED'],
  REJECTED: ['DRAFT'],
  REVOKED: ['SUBMITTED'],
};

/** Same minimum the draft decision API already uses for a rejection/revocation comment. */
export const MIN_REASON_LENGTH = 10;

export const REVIEWER_ROLES: ReadonlySet<string> = new Set(['SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN']);

export function canTransition(from: CaseStatus, to: CaseStatus): boolean {
  return LIFECYCLE_TRANSITIONS[from]?.includes(to) ?? false;
}

export function assertTransition(from: CaseStatus, to: CaseStatus, message?: string): void {
  if (!canTransition(from, to)) {
    throw conflict('INVALID_CASE_TRANSITION', message ?? `A case in status ${from} cannot move to ${to}.`);
  }
}

/** Reject and Revoke must carry a human reason (also enforced by CHECK chk_decision_comments_required). */
export function requireReason(reason: string | null | undefined, decision: 'REJECTED' | 'REVOKED'): string {
  const trimmed = typeof reason === 'string' ? reason.trim() : '';
  if (trimmed.length < MIN_REASON_LENGTH) {
    const code = decision === 'REJECTED' ? 'REJECTION_REASON_REQUIRED' : 'REVOCATION_REASON_REQUIRED';
    const verb = decision === 'REJECTED' ? 'rejection' : 'revocation';
    throw badRequest(code, `A ${verb} reason of at least ${MIN_REASON_LENGTH} characters is required.`);
  }
  return trimmed;
}

export interface DecisionPlan {
  decision: ReviewDecision;
  fromStatus: CaseStatus;
  toStatus: CaseStatus;
  nextApprovalCount: number;
  requiredApprovals: number;
  reviewStage: 1 | 2;
  reviewCycle: number;
  retrievalEligibility: RetrievalEligibility;
  /** True when this decision completes verification (Tier 3 needs two distinct approvals). */
  finalVerified: boolean;
}

/**
 * Decides what a reviewer decision does to a case that is ALREADY LOCKED (SELECT ... FOR UPDATE),
 * or throws the right 4xx. Pure so every branch is unit-testable without a database.
 */
export function planDecision(state: LockedCaseState, decision: ReviewDecision, reviewerId: string): DecisionPlan {
  if (state.createdBy && state.createdBy === reviewerId) {
    throw new ApiError(403, 'SELF_APPROVAL_PROHIBITED', 'Reviewers cannot decide on a case they created.');
  }

  const from = state.status;
  const required = state.riskTier === 'TIER_3' ? 2 : Math.max(1, state.requiredApprovals);

  if (decision === 'APPROVED') {
    // Re-approving a VERIFIED case, approving a DRAFT, or approving REJECTED/REVOKED is invalid.
    assertTransition(from, 'VERIFIED');
    const nextApprovalCount = Math.min(required, state.approvalCount + 1);
    const finalVerified = nextApprovalCount >= required;
    // Migration 019 strict Tier 3 rule: Stage 1 stays SUBMITTED (excluded) awaiting a 2nd distinct reviewer.
    const toStatus: CaseStatus = finalVerified ? 'VERIFIED' : 'SUBMITTED';
    const reviewStage: 1 | 2 = state.approvalCount >= 1 && required >= 2 ? 2 : 1;
    return {
      decision,
      fromStatus: from,
      toStatus,
      nextApprovalCount,
      requiredApprovals: required,
      reviewStage,
      reviewCycle: state.reviewCycle,
      retrievalEligibility: finalVerified ? 'eligible' : 'excluded',
      finalVerified,
    };
  }

  if (decision === 'REJECTED' && from === 'VERIFIED') {
    throw conflict('INVALID_CASE_TRANSITION', 'Verified cases must be revoked, not rejected.');
  }

  const toStatus: CaseStatus = decision === 'REJECTED' ? 'REJECTED' : 'REVOKED';
  assertTransition(from, toStatus);
  const reviewStage: 1 | 2 =
    decision === 'REVOKED'
      ? (required >= 2 ? 2 : 1)
      : (state.approvalCount >= 1 && required >= 2 ? 2 : 1);

  return {
    decision,
    fromStatus: from,
    toStatus,
    nextApprovalCount: state.approvalCount,
    requiredApprovals: required,
    reviewStage,
    reviewCycle: state.reviewCycle,
    retrievalEligibility: 'excluded',
    finalVerified: false,
  };
}

export interface SubmitPlan {
  fromStatus: CaseStatus;
  reviewCycle: number;
  approvalCount: number;
  retrievalEligibility: RetrievalEligibility;
  /** True when the case is being resubmitted in review_cycle > 1 or after REVOKED. */
  isResubmission: boolean;
}

export function planSubmit(state: LockedCaseState): SubmitPlan {
  if (state.status === 'REJECTED') {
    throw conflict(
      'INVALID_CASE_TRANSITION',
      'A REJECTED case cannot be submitted directly. Reopen it to DRAFT (POST /cases/:id/reopen) first.',
    );
  }
  assertTransition(state.status, 'SUBMITTED');
  const fromRevoked = state.status === 'REVOKED';
  return {
    fromStatus: state.status,
    reviewCycle: fromRevoked ? state.reviewCycle + 1 : state.reviewCycle,
    approvalCount: 0,
    retrievalEligibility: 'excluded',
    isResubmission: fromRevoked || state.reviewCycle > 1,
  };
}

export interface ReopenPlan {
  fromStatus: CaseStatus;
  toStatus: 'DRAFT';
  reviewCycle: number;
  approvalCount: 0;
  retrievalEligibility: 'excluded';
}

export function planReopen(state: LockedCaseState): ReopenPlan {
  assertTransition(
    state.status,
    'DRAFT',
    `Only a REJECTED case can be reopened to DRAFT (current status: ${state.status}).`,
  );
  return {
    fromStatus: state.status,
    toStatus: 'DRAFT',
    reviewCycle: state.reviewCycle + 1,
    approvalCount: 0,
    retrievalEligibility: 'excluded',
  };
}

/**
 * Redacts untiered `corrective_action_text` for non-authorized viewers.
 * - Technicians always see `null` (including on VERIFIED cases, matching Sprint 3 API contract),
 *   EXCEPT when the technician is the creator viewing their own DRAFT case to revise/resubmit it.
 * - Reviewers (SUPERVISOR / RELIABILITY_ENGINEER / ADMIN) see the stored text.
 */
export function redactCaseForViewer<
  T extends { case_status: CaseStatus; created_by?: string | null; corrective_action_text: string | null },
>(row: T, viewer?: { userId: string; role: string }): T {
  if (!viewer) return row;
  if (viewer.role !== 'TECHNICIAN') return row;
  const isOwnDraft = row.case_status === 'DRAFT' && Boolean(row.created_by) && row.created_by === viewer.userId;
  if (isOwnDraft) return row;
  return { ...row, corrective_action_text: null };
}

/**
 * Maps PostgreSQL lifecycle/security SQLSTATE codes (`23514`, `23505`, `23503`, `42501`)
 * cleanly to HTTP 400/403/409 ApiErrors so raw 500s never leak from migrations 016–020 triggers.
 */
export function mapLifecyclePgError(err: unknown): ApiError | null {
  if (err instanceof ApiError) return err;
  const e = err as { code?: string; message?: string; constraint?: string } | null;
  const sqlState = e?.code;
  if (!sqlState) return null;
  const msg = String(e?.message ?? '');
  const constraint = String(e?.constraint ?? '');

  switch (sqlState) {
    case '23514':
      if (/self-approval/i.test(msg)) {
        return new ApiError(403, 'SELF_APPROVAL_PROHIBITED', 'Reviewers cannot decide on a case they created.');
      }
      if (
        /illegal case_status transition|review_cycle|approval_count|reopen|resubmit|soft-deleted|revoked_at|cannot transition case/i.test(
          msg,
        )
      ) {
        return conflict('INVALID_CASE_TRANSITION', 'The requested lifecycle transition is not valid for the current case state.');
      }
      return badRequest('CONSTRAINT_VIOLATION', 'The supplied values violate a validation constraint.');
    case '23505':
      if (/uq_case_decision_one_approval_per_reviewer/i.test(constraint) || /uq_case_decision_one_approval_per_reviewer/i.test(msg)) {
        return conflict('ALREADY_APPROVED_BY_REVIEWER', 'This reviewer has already approved this case in the current review cycle.');
      }
      if (/uq_case_decision_one_approval_per_stage/i.test(constraint) || /uq_case_decision_one_approval_per_stage/i.test(msg)) {
        return conflict('APPROVAL_STAGE_CONFLICT', 'This review stage has already been approved in the current review cycle.');
      }
      return conflict('CONFLICT', 'A conflicting record already exists.');
    case '23503':
      return badRequest('INVALID_REFERENCE', 'Referenced record does not exist or cannot be linked.');
    case '42501':
      return new ApiError(403, 'FORBIDDEN', 'Operation is not permitted on an append-only or restricted record.');
    default:
      return null;
  }
}
