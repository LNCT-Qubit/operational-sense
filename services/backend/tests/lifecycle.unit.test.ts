import test from 'node:test';
import assert from 'node:assert/strict';
import { ApiError } from '../src/http/errors';
import type { AuthContext } from '../src/middleware/auth';
import {
  LIFECYCLE_TRANSITIONS,
  canTransition,
  mapLifecyclePgError,
  planDecision,
  planReopen,
  planSubmit,
  redactCaseForViewer,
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
import {
  parseEvidenceRef,
  parseReviewEvidenceRef,
  validateEmptyLifecycleBody,
  validatePatchCase,
  validateReviewDecision,
} from '../src/modules/cases/case.validation';

const ORG_ID = '54a0e68e-0d64-4529-a52b-77b413cff590';
const CASE_ID = '33333333-3333-4333-8333-333333333333';
const TECH_ID = '11111111-1111-4111-8111-111111111111';
const SUP_ID = '22222222-2222-4222-8222-222222222222';
const SUP2_ID = '55555555-5555-4555-8555-555555555555';
const EVIDENCE_ID = '66666666-6666-4666-8666-666666666666';
const ATT_ID = '77777777-7777-4777-8777-777777777777';
const REC_ID = '88888888-8888-4888-8888-888888888888';
const CHECKLIST = { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true };

const SUP_CTX: AuthContext = { userId: SUP_ID, organizationId: ORG_ID, role: 'SUPERVISOR' };
const TECH_CTX: AuthContext = { userId: TECH_ID, organizationId: ORG_ID, role: 'TECHNICIAN' };
const ENG_CTX: AuthContext = { userId: SUP2_ID, organizationId: ORG_ID, role: 'RELIABILITY_ENGINEER' };

const state = (over: Partial<LockedCaseState> = {}): LockedCaseState => ({
  status: 'SUBMITTED',
  riskTier: 'TIER_1',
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

test('transition table matches Migration 019 strictly (REJECTED -> DRAFT, no direct REJECTED -> SUBMITTED)', () => {
  const allowed = new Set([
    'DRAFT>SUBMITTED',
    'SUBMITTED>UNDER_REVIEW',
    'SUBMITTED>VERIFIED',
    'SUBMITTED>REJECTED',
    'UNDER_REVIEW>VERIFIED',
    'UNDER_REVIEW>REJECTED',
    'VERIFIED>REVOKED',
    'REJECTED>DRAFT',
    'REVOKED>SUBMITTED',
  ]);
  for (const from of ALL) {
    for (const to of ALL) {
      assert.equal(canTransition(from, to), allowed.has(`${from}>${to}`), `${from} -> ${to}`);
    }
  }
  assert.equal(canTransition('DRAFT', 'VERIFIED'), false, 'DRAFT must not jump straight to VERIFIED');
  assert.equal(canTransition('REJECTED', 'SUBMITTED'), false, 'REJECTED must reopen to DRAFT first (Migration 019)');
  assert.equal(canTransition('REVOKED', 'VERIFIED'), false, 'REVOKED must be re-reviewed, never re-verified directly');
  assert.deepEqual(LIFECYCLE_TRANSITIONS.VERIFIED, ['REVOKED']);
  assert.deepEqual(LIFECYCLE_TRANSITIONS.REJECTED, ['DRAFT']);
});

test('planDecision: approve moves SUBMITTED -> VERIFIED and makes the case eligible', () => {
  const plan = planDecision(state(), 'APPROVED', SUP_ID);
  assert.equal(plan.toStatus, 'VERIFIED');
  assert.equal(plan.finalVerified, true);
  assert.equal(plan.nextApprovalCount, 1);
  assert.equal(plan.requiredApprovals, 1);
  assert.equal(plan.reviewStage, 1);
  assert.equal(plan.retrievalEligibility, 'eligible');
});

test('planDecision: Tier 3 requires two approvals; Stage 1 stays SUBMITTED and excluded', () => {
  const first = planDecision(state({ riskTier: 'TIER_3', requiredApprovals: 2 }), 'APPROVED', SUP_ID);
  assert.equal(first.toStatus, 'SUBMITTED');
  assert.equal(first.nextApprovalCount, 1);
  assert.equal(first.requiredApprovals, 2);
  assert.equal(first.reviewStage, 1);
  assert.equal(first.finalVerified, false);
  assert.equal(first.retrievalEligibility, 'excluded');

  // Even if a stale state had requiredApprovals=1 with riskTier='TIER_3', planner enforces 2.
  const strictTier3 = planDecision(state({ riskTier: 'TIER_3', requiredApprovals: 1 }), 'APPROVED', SUP_ID);
  assert.equal(strictTier3.finalVerified, false);
  assert.equal(strictTier3.requiredApprovals, 2);
  assert.equal(strictTier3.toStatus, 'SUBMITTED');

  const second = planDecision(state({ status: 'SUBMITTED', riskTier: 'TIER_3', requiredApprovals: 2, approvalCount: 1 }), 'APPROVED', SUP2_ID);
  assert.equal(second.toStatus, 'VERIFIED');
  assert.equal(second.finalVerified, true);
  assert.equal(second.nextApprovalCount, 2);
  assert.equal(second.reviewStage, 2);
  assert.equal(second.retrievalEligibility, 'eligible');

  // Stage 2 reject also works and records stage 2.
  const stage2Reject = planDecision(state({ status: 'SUBMITTED', riskTier: 'TIER_3', requiredApprovals: 2, approvalCount: 1 }), 'REJECTED', SUP2_ID);
  assert.equal(stage2Reject.toStatus, 'REJECTED');
  assert.equal(stage2Reject.reviewStage, 2);
  assert.equal(stage2Reject.retrievalEligibility, 'excluded');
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
    ['DRAFT', 'APPROVED'],
    ['DRAFT', 'REJECTED'],
    ['DRAFT', 'REVOKED'],
    ['SUBMITTED', 'REVOKED'],
    ['UNDER_REVIEW', 'REVOKED'],
    ['VERIFIED', 'APPROVED'],
    ['VERIFIED', 'REJECTED'],
    ['REJECTED', 'APPROVED'],
    ['REJECTED', 'REJECTED'],
    ['REVOKED', 'APPROVED'],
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

test('planReopen & planSubmit enforce REJECTED -> DRAFT (cycle+1, approvals=0) -> SUBMITTED', async () => {
  const reopened = planReopen(state({ status: 'REJECTED', reviewCycle: 1, approvalCount: 1 }));
  assert.deepEqual(reopened, {
    fromStatus: 'REJECTED',
    toStatus: 'DRAFT',
    reviewCycle: 2,
    approvalCount: 0,
    retrievalEligibility: 'excluded',
  });

  for (const status of ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'VERIFIED', 'REVOKED'] as CaseStatus[]) {
    assert.equal(await code(() => planReopen(state({ status }))), '409:INVALID_CASE_TRANSITION', `reopen from ${status}`);
  }

  const fresh = planSubmit(state({ status: 'DRAFT', reviewCycle: 1 }));
  assert.deepEqual(
    { c: fresh.reviewCycle, a: fresh.approvalCount, r: fresh.isResubmission, e: fresh.retrievalEligibility },
    { c: 1, a: 0, r: false, e: 'excluded' },
  );

  const resubmittedDraft = planSubmit(state({ status: 'DRAFT', reviewCycle: 2, approvalCount: 0 }));
  assert.deepEqual(
    { c: resubmittedDraft.reviewCycle, a: resubmittedDraft.approvalCount, r: resubmittedDraft.isResubmission },
    { c: 2, a: 0, r: true },
  );

  assert.equal(await code(() => planSubmit(state({ status: 'REJECTED' }))), '409:INVALID_CASE_TRANSITION');

  const fromRevoked = planSubmit(state({ status: 'REVOKED', reviewCycle: 2, approvalCount: 1 }));
  assert.deepEqual(
    { c: fromRevoked.reviewCycle, a: fromRevoked.approvalCount, r: fromRevoked.isResubmission },
    { c: 3, a: 0, r: true },
  );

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

test('prefixed UUID strings (media_, att_, rec_) and { kind, id } parse cleanly and reject invalid inputs', async () => {
  assert.deepEqual(parseEvidenceRef(`media_${EVIDENCE_ID.toUpperCase()}`, 'evidence[0]'), {
    kind: 'media',
    id: EVIDENCE_ID,
    note: null,
  });
  assert.deepEqual(parseEvidenceRef(`att_${ATT_ID}`, 'evidence[0]'), {
    kind: 'attachment',
    id: ATT_ID,
    note: null,
  });
  assert.deepEqual(parseEvidenceRef(`rec_${REC_ID}`, 'evidence[0]'), {
    kind: 'recording',
    id: REC_ID,
    note: null,
  });

  // Case-sensitive prefix + strict UUID enforcement
  for (const bad of [
    `MEDIA_${EVIDENCE_ID}`,
    `ATT_${ATT_ID}`,
    `REC_${REC_ID}`,
    `doc_${EVIDENCE_ID}`,
    EVIDENCE_ID,
    'media_not-a-uuid',
    'att_',
    '',
  ]) {
    assert.equal(await code(() => parseEvidenceRef(bad, 'evidence[0]')), '400:VALIDATION_ERROR', bad);
  }

  // Duplicate across string and object forms collapses cleanly
  const ok = validateReviewDecision(
    {
      evidenceRef: `${CASE_ID}/MEDIA/${EVIDENCE_ID}`,
      evidence: [`media_${EVIDENCE_ID}`, { kind: 'media', id: EVIDENCE_ID, note: 'dup' }, `att_${ATT_ID}`],
      evidenceRefs: [`rec_${REC_ID}`],
      checklist: CHECKLIST,
    },
    'APPROVED',
  );
  assert.equal(ok.evidence.length, 3);
  assert.deepEqual(ok.evidence.map((e) => e.kind), ['media', 'attachment', 'recording']);
});

test('review evidenceRef accepts exact case-bound MEDIA/ATTACHMENT/RECORDING refs and rejects context-only or cross-case refs', async () => {
  assert.deepEqual(parseReviewEvidenceRef(`${CASE_ID}/MEDIA/${EVIDENCE_ID}`, 'evidenceRef', CASE_ID), {
    kind: 'media', id: EVIDENCE_ID, note: null,
  });
  assert.deepEqual(parseReviewEvidenceRef(`${CASE_ID}/ATTACHMENT/${ATT_ID}`, 'evidenceRef', CASE_ID), {
    kind: 'attachment', id: ATT_ID, note: null,
  });
  assert.deepEqual(parseReviewEvidenceRef(`${CASE_ID}/RECORDING/${REC_ID}`, 'evidenceRef', CASE_ID), {
    kind: 'recording', id: REC_ID, note: null,
  });
  for (const kind of ['SOURCE', 'STEP', 'FIELD']) {
    assert.equal(await code(() => parseReviewEvidenceRef(`${CASE_ID}/${kind}/${EVIDENCE_ID}`, 'evidenceRef', CASE_ID)), '400:INVALID_REFERENCE');
  }
  assert.equal(await code(() => parseReviewEvidenceRef(`${TECH_ID}/MEDIA/${EVIDENCE_ID}`, 'evidenceRef', CASE_ID)), '400:INVALID_REFERENCE');
  assert.equal(await code(() => parseReviewEvidenceRef(`${CASE_ID}/MEDIA/not-a-uuid`, 'evidenceRef', CASE_ID)), '400:VALIDATION_ERROR');

  const decision = validateReviewDecision({ evidenceRef: `${CASE_ID}/MEDIA/${EVIDENCE_ID}`, checklist: CHECKLIST }, 'APPROVED', CASE_ID);
  assert.deepEqual(decision.evidence, [{ kind: 'media', id: EVIDENCE_ID, note: null }]);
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

  const rej = validateReviewDecision({ comment: 'Measurements contradict the stated cause' }, 'REJECTED');
  assert.equal(rej.evidence.length, 0);
});

test('Verify requires the full anti-rubber-stamp checklist', async () => {
  const evidence = [{ kind: 'media', id: EVIDENCE_ID }];
  assert.equal(await code(() => validateReviewDecision({ evidence }, 'APPROVED')), '400:INCOMPLETE_VERIFICATION_CHECKLIST');
  for (const missing of ['audio_transcript_reviewed', 'outcome_validated', 'safety_tier_checked']) {
    assert.equal(
      await code(() => validateReviewDecision({ evidence, checklist: { ...CHECKLIST, [missing]: false } }, 'APPROVED')),
      '400:INCOMPLETE_VERIFICATION_CHECKLIST',
      missing,
    );
  }
  assert.equal(validateReviewDecision({ comment: 'Reason that is long enough' }, 'REJECTED').comment, 'Reason that is long enough');
});

test('validateReviewDecision and validateEmptyLifecycleBody reject malformed inputs and unknown fields', async () => {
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
  assert.doesNotThrow(() => validateEmptyLifecycleBody(undefined));
  assert.doesNotThrow(() => validateEmptyLifecycleBody({}));
  assert.equal(await code(() => validateEmptyLifecycleBody({ reason: 'unexpected' })), '400:VALIDATION_ERROR');
});

test('PATCH cannot change caseStatus, riskTier, or retrievalEligibility', async () => {
  assert.equal(await code(() => validatePatchCase({ caseStatus: 'VERIFIED' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  assert.equal(await code(() => validatePatchCase({ riskTier: 'TIER_1' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  assert.equal(await code(() => validatePatchCase({ retrievalEligibility: 'eligible' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  assert.equal(
    await code(() => validatePatchCase({ symptomText: 'x', caseStatus: 'REJECTED' })),
    '400:LIFECYCLE_FIELD_NOT_PATCHABLE',
  );
  assert.equal(validatePatchCase({ symptomText: 'Bearing noise' }).symptomText, 'Bearing noise');
});

test('mapLifecyclePgError translates 23514, 23505, 23503, and 42501 cleanly', () => {
  const transition = mapLifecyclePgError({ code: '23514', message: 'Illegal case_status transition from REJECTED to SUBMITTED' });
  assert.equal(transition?.status, 409);
  assert.equal(transition?.code, 'INVALID_CASE_TRANSITION');

  const selfApprove = mapLifecyclePgError({ code: '23514', message: 'Self-approval is prohibited' });
  assert.equal(selfApprove?.status, 403);
  assert.equal(selfApprove?.code, 'SELF_APPROVAL_PROHIBITED');

  const dupReviewer = mapLifecyclePgError({ code: '23505', constraint: 'uq_case_decision_one_approval_per_reviewer' });
  assert.equal(dupReviewer?.status, 409);
  assert.equal(dupReviewer?.code, 'ALREADY_APPROVED_BY_REVIEWER');

  const fk = mapLifecyclePgError({ code: '23503', message: 'foreign key violation' });
  assert.equal(fk?.status, 400);
  assert.equal(fk?.code, 'INVALID_REFERENCE');

  const appendOnly = mapLifecyclePgError({ code: '42501', message: 'Table public.audit_log is strictly append-only' });
  assert.equal(appendOnly?.status, 403);
  assert.equal(appendOnly?.code, 'FORBIDDEN');
});

test('redactCaseForViewer hides corrective_action_text from technicians except own DRAFT', () => {
  const base = { case_status: 'VERIFIED' as CaseStatus, created_by: TECH_ID, corrective_action_text: 'Restricted repair' };
  assert.equal(redactCaseForViewer(base, TECH_CTX).corrective_action_text, null);
  assert.equal(redactCaseForViewer({ ...base, case_status: 'REJECTED' }, TECH_CTX).corrective_action_text, null);
  assert.equal(redactCaseForViewer({ ...base, case_status: 'DRAFT', created_by: SUP_ID }, TECH_CTX).corrective_action_text, null);
  assert.equal(redactCaseForViewer({ ...base, case_status: 'DRAFT' }, TECH_CTX).corrective_action_text, 'Restricted repair');
  assert.equal(redactCaseForViewer(base, SUP_CTX).corrective_action_text, 'Restricted repair');
  assert.equal(redactCaseForViewer(base, ENG_CTX).corrective_action_text, 'Restricted repair');
});

function caseRow(status: CaseStatus): OperationalCaseRow {
  return { case_id: CASE_ID, case_status: status, corrective_action_text: 'Secret' } as OperationalCaseRow;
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
    async getReviewQueue() {
      calls.push('getReviewQueue');
      return { items: [], total: 0, count: 0, limit: 20, offset: 0 };
    },
    async getReviewDetail() {
      calls.push('getReviewDetail');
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

test('CaseService decisions and review queue are reviewer-only and surface 404 for unknown cases', async () => {
  const { store, calls } = makeStore('SUBMITTED');
  const svc = new CaseService(store);
  const input = { comment: 'Reason that is long enough', evidence: [] };

  assert.equal(await code(() => svc.reject(TECH_CTX, CASE_ID, input)), '403:FORBIDDEN');
  assert.equal(await code(() => svc.revoke(TECH_CTX, CASE_ID, input)), '403:FORBIDDEN');
  assert.equal(await code(() => svc.reviewQueue(TECH_CTX, 20, 0)), '403:FORBIDDEN');
  assert.equal(await code(() => svc.reviewDetail(TECH_CTX, CASE_ID)), '403:FORBIDDEN');
  assert.deepEqual(calls, [], 'a technician never reaches the store');

  assert.equal(await code(() => svc.reject(SUP_CTX, CASE_ID, input)), '404:CASE_NOT_FOUND');
  assert.equal(await code(() => svc.reviewDetail(SUP_CTX, CASE_ID)), '404:CASE_NOT_FOUND');
  assert.equal((await svc.reviewQueue(SUP_CTX, 20, 0)).total, 0);
});
