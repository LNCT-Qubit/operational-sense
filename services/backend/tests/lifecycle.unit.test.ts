import test from 'node:test';
import assert from 'node:assert/strict';
import { ApiError } from '../src/http/errors';
import type { AuthContext } from '../src/middleware/auth';
import {
  LIFECYCLE_TRANSITIONS,
  canTransition,
  planDecision,
  planSubmit,
  requireReason,
} from '../src/modules/cases/case-lifecycle';
import { CaseService } from '../src/modules/cases/case.service';
import type {
  CaseStatus,
  CaseStore,
  LockedCaseState,
  OperationalCaseRow,
  ReviewDecision,
} from '../src/modules/cases/case.types';
import { validatePatchCase, validateReviewDecision } from '../src/modules/cases/case.validation';

const ORG_ID = '54a0e68e-0d64-4529-a52b-77b413cff590';
const CASE_ID = '33333333-3333-4333-8333-333333333333';
const TECH_ID = '11111111-1111-4111-8111-111111111111';
const SUP_ID = '22222222-2222-4222-8222-222222222222';
const SUP2_ID = '55555555-5555-4555-8555-555555555555';
const EVIDENCE_ID = '66666666-6666-4666-8666-666666666666';
const CHECKLIST = { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true };

const SUP_CTX: AuthContext = { userId: SUP_ID, organizationId: ORG_ID, role: 'SUPERVISOR' };
const TECH_CTX: AuthContext = { userId: TECH_ID, organizationId: ORG_ID, role: 'TECHNICIAN' };

const state = (over: Partial<LockedCaseState> = {}): LockedCaseState => ({
  status: 'SUBMITTED',
  requiredApprovals: 1,
  approvalCount: 0,
  reviewCycle: 1,
  createdBy: TECH_ID,
  ...over,
});

const ALL: CaseStatus[] = ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'VERIFIED', 'REJECTED', 'REVOKED'];

async function code(fn: () => unknown): Promise<string> {
  try {
    await fn();
  } catch (e) {
    assert.ok(e instanceof ApiError, `expected ApiError, got ${(e as Error)?.message}`);
    return `${(e as ApiError).status}:${(e as ApiError).code}`;
  }
  return 'NO_ERROR';
}

test('transition table allows exactly the documented moves and nothing else', () => {
  const allowed = new Set([
    'DRAFT>SUBMITTED',
    'SUBMITTED>UNDER_REVIEW',
    'SUBMITTED>VERIFIED',
    'SUBMITTED>REJECTED',
    'UNDER_REVIEW>VERIFIED',
    'UNDER_REVIEW>REJECTED',
    'VERIFIED>REVOKED',
    'REJECTED>SUBMITTED',
    'REVOKED>SUBMITTED',
  ]);
  for (const from of ALL) {
    for (const to of ALL) {
      assert.equal(canTransition(from, to), allowed.has(`${from}>${to}`), `${from} -> ${to}`);
    }
  }
  // The two moves a careless implementation lets through:
  assert.equal(canTransition('DRAFT', 'VERIFIED'), false, 'DRAFT must not jump straight to VERIFIED');
  assert.equal(canTransition('REVOKED', 'VERIFIED'), false, 'REVOKED must be re-reviewed, never re-verified directly');
  assert.deepEqual(LIFECYCLE_TRANSITIONS.VERIFIED, ['REVOKED']);
});

test('planDecision: approve moves SUBMITTED -> VERIFIED and makes the case eligible', () => {
  const plan = planDecision(state(), 'APPROVED', SUP_ID);
  assert.equal(plan.toStatus, 'VERIFIED');
  assert.equal(plan.finalVerified, true);
  assert.equal(plan.nextApprovalCount, 1);
  assert.equal(plan.reviewStage, 1);
  assert.equal(plan.retrievalEligibility, 'eligible');
});

test('planDecision: Tier 3 needs two approvals; first leaves UNDER_REVIEW and NOT eligible', () => {
  const first = planDecision(state({ requiredApprovals: 2 }), 'APPROVED', SUP_ID);
  assert.equal(first.toStatus, 'UNDER_REVIEW');
  assert.equal(first.finalVerified, false);
  assert.equal(first.retrievalEligibility, 'demo_only_until_expert_review');

  const second = planDecision(state({ status: 'UNDER_REVIEW', requiredApprovals: 2, approvalCount: 1 }), 'APPROVED', SUP2_ID);
  assert.equal(second.toStatus, 'VERIFIED');
  assert.equal(second.finalVerified, true);
  assert.equal(second.reviewStage, 2);
  assert.equal(second.retrievalEligibility, 'eligible');
});

test('planDecision: reject and revoke always exclude the case from retrieval', () => {
  const rejected = planDecision(state(), 'REJECTED', SUP_ID);
  assert.equal(rejected.toStatus, 'REJECTED');
  assert.equal(rejected.retrievalEligibility, 'excluded');

  const revoked = planDecision(state({ status: 'VERIFIED', approvalCount: 1 }), 'REVOKED', SUP_ID);
  assert.equal(revoked.toStatus, 'REVOKED');
  assert.equal(revoked.retrievalEligibility, 'excluded');
  assert.equal(revoked.finalVerified, false);
});

test('planDecision rejects every invalid move with 409 INVALID_CASE_TRANSITION', async () => {
  const cases: Array<[CaseStatus, ReviewDecision]> = [
    ['DRAFT', 'APPROVED'], // must be submitted first
    ['DRAFT', 'REJECTED'],
    ['DRAFT', 'REVOKED'],
    ['SUBMITTED', 'REVOKED'], // only VERIFIED can be revoked
    ['UNDER_REVIEW', 'REVOKED'],
    ['VERIFIED', 'APPROVED'], // already verified
    ['VERIFIED', 'REJECTED'], // verified cases are revoked, not rejected
    ['REJECTED', 'APPROVED'],
    ['REJECTED', 'REJECTED'],
    ['REVOKED', 'APPROVED'], // never REVOKED -> VERIFIED directly
    ['REVOKED', 'REVOKED'],
  ];
  for (const [status, decision] of cases) {
    assert.equal(
      await code(() => planDecision(state({ status }), decision, SUP_ID)),
      '409:INVALID_CASE_TRANSITION',
      `${status} + ${decision}`,
    );
  }
});

test('planDecision blocks a reviewer from deciding on their own case (any decision)', async () => {
  for (const [status, decision] of [
    ['SUBMITTED', 'APPROVED'],
    ['SUBMITTED', 'REJECTED'],
    ['VERIFIED', 'REVOKED'],
  ] as Array<[CaseStatus, ReviewDecision]>) {
    assert.equal(
      await code(() => planDecision(state({ status, createdBy: SUP_ID }), decision, SUP_ID)),
      '403:SELF_APPROVAL_PROHIBITED',
    );
  }
});

test('planSubmit: DRAFT keeps its cycle; REJECTED/REVOKED start a new review cycle with zero approvals', async () => {
  const fresh = planSubmit(state({ status: 'DRAFT' }));
  assert.deepEqual(
    { c: fresh.reviewCycle, a: fresh.approvalCount, r: fresh.isResubmission },
    { c: 1, a: 0, r: false },
  );

  for (const status of ['REJECTED', 'REVOKED'] as CaseStatus[]) {
    const again = planSubmit(state({ status, reviewCycle: 2, approvalCount: 1 }));
    assert.deepEqual(
      { c: again.reviewCycle, a: again.approvalCount, r: again.isResubmission },
      { c: 3, a: 0, r: true },
      status,
    );
  }

  for (const status of ['SUBMITTED', 'UNDER_REVIEW', 'VERIFIED'] as CaseStatus[]) {
    assert.equal(await code(() => planSubmit(state({ status }))), '409:INVALID_CASE_TRANSITION', status);
  }
});

test('Reject and Revoke require a reason of at least 10 characters', async () => {
  assert.equal(await code(() => requireReason(null, 'REJECTED')), '400:REJECTION_REASON_REQUIRED');
  assert.equal(await code(() => requireReason('   short ', 'REJECTED')), '400:REJECTION_REASON_REQUIRED');
  assert.equal(await code(() => requireReason(undefined, 'REVOKED')), '400:REVOCATION_REASON_REQUIRED');
  assert.equal(requireReason('  Seal replacement did not fix leak  ', 'REVOKED'), 'Seal replacement did not fix leak');
});

test('validateReviewDecision enforces evidence on Verify and a reason on Reject/Revoke', async () => {
  const ev = { kind: 'media', id: EVIDENCE_ID };

  assert.equal(await code(() => validateReviewDecision({ checklist: CHECKLIST }, 'APPROVED')), '400:EVIDENCE_REQUIRED');
  assert.equal(await code(() => validateReviewDecision({ evidence: [], checklist: CHECKLIST }, 'APPROVED')), '400:EVIDENCE_REQUIRED');
  assert.equal(await code(() => validateReviewDecision({ evidence: [ev] }, 'REJECTED')), '400:REJECTION_REASON_REQUIRED');
  assert.equal(await code(() => validateReviewDecision({ evidence: [ev], comment: 'too short' }, 'REVOKED')), '400:REVOCATION_REASON_REQUIRED');

  const ok = validateReviewDecision({ evidence: [ev, { ...ev, note: 'dup' }], checklist: CHECKLIST, comment: '  looks good  ' }, 'APPROVED');
  assert.equal(ok.evidence.length, 1, 'duplicate evidence references are collapsed');
  assert.equal(ok.comment, 'looks good');

  // Reject/Revoke may carry evidence but do not need it.
  const rej = validateReviewDecision({ comment: 'Measurements contradict the stated cause' }, 'REJECTED');
  assert.equal(rej.evidence.length, 0);
});

test('Verify requires the full anti-rubber-stamp checklist (same rule as the draft decision API and the DB CHECK)', async () => {
  const evidence = [{ kind: 'media', id: EVIDENCE_ID }];
  assert.equal(await code(() => validateReviewDecision({ evidence }, 'APPROVED')), '400:INCOMPLETE_VERIFICATION_CHECKLIST');
  for (const missing of ['audio_transcript_reviewed', 'outcome_validated', 'safety_tier_checked']) {
    assert.equal(
      await code(() => validateReviewDecision({ evidence, checklist: { ...CHECKLIST, [missing]: false } }, 'APPROVED')),
      '400:INCOMPLETE_VERIFICATION_CHECKLIST',
      missing,
    );
  }
  // Reject/Revoke never need the checklist.
  assert.equal(validateReviewDecision({ comment: 'Reason that is long enough' }, 'REJECTED').comment, 'Reason that is long enough');
});

test('validateReviewDecision rejects malformed evidence ids and unknown fields', async () => {
  assert.equal(
    await code(() => validateReviewDecision({ evidence: [{ kind: 'media', id: 'not-a-uuid' }], checklist: CHECKLIST }, 'APPROVED')),
    '400:VALIDATION_ERROR',
  );
  assert.equal(
    await code(() => validateReviewDecision({ evidence: [{ kind: 'video', id: EVIDENCE_ID }], checklist: CHECKLIST }, 'APPROVED')),
    '400:VALIDATION_ERROR',
  );
  assert.equal(
    await code(() => validateReviewDecision({ evidence: [{ kind: 'media', id: EVIDENCE_ID }], checklist: CHECKLIST, case_status: 'VERIFIED' }, 'APPROVED')),
    '400:VALIDATION_ERROR',
  );
});

test('PATCH can no longer change caseStatus or retrievalEligibility', async () => {
  assert.equal(await code(() => validatePatchCase({ caseStatus: 'VERIFIED' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  assert.equal(await code(() => validatePatchCase({ retrievalEligibility: 'eligible' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  assert.equal(
    await code(() => validatePatchCase({ symptomText: 'x', caseStatus: 'REJECTED' })),
    '400:LIFECYCLE_FIELD_NOT_PATCHABLE',
  );
  assert.equal(validatePatchCase({ symptomText: 'Bearing noise' }).symptomText, 'Bearing noise');
});

function caseRow(status: CaseStatus): OperationalCaseRow {
  return { case_id: CASE_ID, case_status: status } as OperationalCaseRow;
}

function makeStore(status: CaseStatus) {
  const calls: string[] = [];
  const store = {
    async createCase() {
      calls.push('createCase');
      return { item: caseRow('DRAFT'), created: true };
    },
    async getCase() {
      return caseRow(status);
    },
    async softDeleteCase() {
      calls.push('softDeleteCase');
      return true;
    },
    async decideCase() {
      calls.push('decideCase');
      return null;
    },
  } as unknown as CaseStore;
  return { store, calls };
}

test('CaseService.create: nobody can mint a VERIFIED/REVOKED case or set eligibility directly', async () => {
  const { store, calls } = makeStore('DRAFT');
  const svc = new CaseService(store);
  const base = { equipmentClassId: 'EQ-PUMP', symptomText: 'Seal leak' };

  assert.equal(await code(() => svc.create(SUP_CTX, { ...base, caseStatus: 'VERIFIED' })), '400:LIFECYCLE_STATUS_NOT_SETTABLE');
  assert.equal(await code(() => svc.create(SUP_CTX, { ...base, caseStatus: 'REVOKED' })), '400:LIFECYCLE_STATUS_NOT_SETTABLE');
  assert.equal(await code(() => svc.create(TECH_CTX, { ...base, caseStatus: 'VERIFIED' })), '403:FORBIDDEN');
  assert.equal(await code(() => svc.create(TECH_CTX, { ...base, retrievalEligibility: 'eligible' })), '400:LIFECYCLE_FIELD_NOT_SETTABLE');
  assert.equal(await code(() => svc.create(SUP_CTX, { ...base, retrievalEligibility: 'excluded' })), '400:LIFECYCLE_FIELD_NOT_SETTABLE');
  assert.deepEqual(calls, [], 'store must not be reached for any rejected create');

  await svc.create(TECH_CTX, { ...base, caseStatus: 'SUBMITTED', retrievalEligibility: 'demo_only_until_expert_review' });
  assert.deepEqual(calls, ['createCase']);
});

test('CaseService.remove: DELETE cannot silently revoke a VERIFIED case', async () => {
  const verified = makeStore('VERIFIED');
  assert.equal(await code(() => new CaseService(verified.store).remove(SUP_CTX, CASE_ID)), '409:REVOKE_REQUIRED');
  assert.deepEqual(verified.calls, []);

  const draft = makeStore('DRAFT');
  await new CaseService(draft.store).remove(SUP_CTX, CASE_ID);
  assert.deepEqual(draft.calls, ['softDeleteCase']);
});

test('CaseService decisions are reviewer-only and surface 404 for unknown cases', async () => {
  const { store, calls } = makeStore('SUBMITTED');
  const svc = new CaseService(store);
  const input = { comment: 'Reason that is long enough', evidence: [] };

  assert.equal(await code(() => svc.reject(TECH_CTX, CASE_ID, input)), '403:FORBIDDEN');
  assert.equal(await code(() => svc.revoke(TECH_CTX, CASE_ID, input)), '403:FORBIDDEN');
  assert.deepEqual(calls, [], 'a technician never reaches the store');

  assert.equal(await code(() => svc.reject(SUP_CTX, CASE_ID, input)), '404:CASE_NOT_FOUND');
});
