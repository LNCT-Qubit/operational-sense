import { ApiError, badRequest, conflict } from '../../http/errors';
import type {
  CaseStatus,
  LockedCaseState,
  RetrievalEligibility,
  ReviewDecision,
} from './case.types';

/**
 * S3-09 case lifecycle rules (pure, no I/O).
 *
 * This table is the SERVICE-LAYER source of truth. The database trigger
 * `enforce_operational_case_lifecycle` (migration 016) is the last line of defence and is slightly
 * more permissive (it also allows DRAFT -> VERIFIED). The service layer must be at least as strict
 * as the trigger so that invalid moves come back as a clear 409, never as a raw constraint error.
 *
 *   DRAFT --submit--> SUBMITTED --approve--> VERIFIED --revoke--> REVOKED
 *                        |  \                  ^
 *                        |   +--approve (Tier 3, 1st of 2)--> UNDER_REVIEW --approve--+
 *                        +--reject--> REJECTED        (UNDER_REVIEW --reject--> REJECTED)
 *   REJECTED / REVOKED --resubmit--> SUBMITTED   (review_cycle + 1, approval_count = 0)
 */
export const LIFECYCLE_TRANSITIONS: Readonly<Record<CaseStatus, readonly CaseStatus[]>> = {
  DRAFT: ['SUBMITTED'],
  SUBMITTED: ['UNDER_REVIEW', 'VERIFIED', 'REJECTED'],
  UNDER_REVIEW: ['VERIFIED', 'REJECTED'],
  VERIFIED: ['REVOKED'],
  REJECTED: ['SUBMITTED'],
  REVOKED: ['SUBMITTED'],
};

/** Same minimum the draft decision API already uses for a rejection comment. */
export const MIN_REASON_LENGTH = 10;

export function canTransition(from: CaseStatus, to: CaseStatus): boolean {
  return LIFECYCLE_TRANSITIONS[from]?.includes(to) ?? false;
}

export function assertTransition(from: CaseStatus, to: CaseStatus): void {
  if (!canTransition(from, to)) {
    throw conflict('INVALID_CASE_TRANSITION', `A case in status ${from} cannot move to ${to}.`);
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
  reviewStage: 1 | 2;
  reviewCycle: number;
  retrievalEligibility: RetrievalEligibility;
  /** True when this decision completes verification (all required approvals collected). */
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
  const required = Math.max(1, state.requiredApprovals);

  if (decision === 'APPROVED') {
    // Re-approving a VERIFIED case (or approving a DRAFT) is an invalid move, not a no-op.
    assertTransition(from, 'VERIFIED');
    const nextApprovalCount = Math.min(required, state.approvalCount + 1);
    const finalVerified = nextApprovalCount >= required;
    const toStatus: CaseStatus = finalVerified ? 'VERIFIED' : 'UNDER_REVIEW';
    if (toStatus !== from) assertTransition(from, toStatus);
    return {
      decision,
      fromStatus: from,
      toStatus,
      nextApprovalCount,
      reviewStage: nextApprovalCount <= 1 ? 1 : 2,
      reviewCycle: state.reviewCycle,
      retrievalEligibility: finalVerified ? 'eligible' : 'demo_only_until_expert_review',
      finalVerified,
    };
  }

  const toStatus: CaseStatus = decision === 'REJECTED' ? 'REJECTED' : 'REVOKED';
  assertTransition(from, toStatus);
  return {
    decision,
    fromStatus: from,
    toStatus,
    nextApprovalCount: state.approvalCount,
    reviewStage: 1,
    reviewCycle: state.reviewCycle,
    retrievalEligibility: 'excluded',
    finalVerified: false,
  };
}

export interface SubmitPlan {
  fromStatus: CaseStatus;
  reviewCycle: number;
  approvalCount: number;
  /** True when the case is being re-submitted after REJECTED/REVOKED (new review cycle). */
  isResubmission: boolean;
}

export function planSubmit(state: LockedCaseState): SubmitPlan {
  assertTransition(state.status, 'SUBMITTED');
  const isResubmission = state.status === 'REJECTED' || state.status === 'REVOKED';
  return {
    fromStatus: state.status,
    reviewCycle: isResubmission ? state.reviewCycle + 1 : state.reviewCycle,
    approvalCount: isResubmission ? 0 : state.approvalCount,
    isResubmission,
  };
}
