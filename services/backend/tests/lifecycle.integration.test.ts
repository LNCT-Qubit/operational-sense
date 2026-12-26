/**
 * Domain 4 Lifecycle & Review Governance — live integration tests against PostgreSQL 16
 * with migrations 001–020 applied (including Migration 019 strict Tier 3 / REJECTED -> DRAFT -> SUBMITTED
 * and Migration 020 append-only triggers blocking UPDATE/DELETE even for postgres superuser).
 *
 * Skipped unless both URLs are set:
 *   OPSENSE_TEST_DB_URL        least-privilege role (opsense_app)
 *   OPSENSE_TEST_ADMIN_DB_URL  superuser/owner used ONLY to seed fixtures & inspect assertions
 *
 * Because Migration 020 makes audit_log, case_decision_history, case_decision_evidence, and transcription
 * strictly append-only even for superuser, tests isolate via unique per-run UUID org/equipment fixtures
 * without deleting immutable rows or disabling triggers.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { Pool } from 'pg';
import { toApiError } from '../src/http/errors';
import type { AuthContext } from '../src/middleware/auth';
import { PostgresCaseStore } from '../src/modules/cases/case.repository';
import { CaseService } from '../src/modules/cases/case.service';
import { validatePatchCase, validateReviewDecision } from '../src/modules/cases/case.validation';
import { PostgresDraftSyncStore } from '../src/modules/drafts/draft.repository';
import { TechnicianDraftService } from '../src/modules/drafts/draft.service';
import { validateDecision } from '../src/modules/drafts/draft.validation';
import type { AttachmentStorage } from '../src/modules/drafts/attachment-storage';

const APP_URL = process.env.OPSENSE_TEST_DB_URL;
const ADMIN_URL = process.env.OPSENSE_TEST_ADMIN_DB_URL;
const skip = !APP_URL || !ADMIN_URL ? 'set OPSENSE_TEST_DB_URL and OPSENSE_TEST_ADMIN_DB_URL to run' : false;

const ORG_A = randomUUID();
const ORG_B = randomUUID();
const EQ = `EQ-LC-${ORG_A.slice(0, 8)}`;
const TECH = randomUUID();
const OTHER_TECH = randomUUID();
const SUP1 = randomUUID();
const SUP2 = randomUUID();
const ADMIN_USER = randomUUID();
const OTHER_ORG_SUP = randomUUID();

const ctx = (userId: string, role: AuthContext['role'], organizationId = ORG_A): AuthContext => ({
  userId,
  organizationId,
  role,
});
const TECH_CTX = ctx(TECH, 'TECHNICIAN');
const OTHER_TECH_CTX = ctx(OTHER_TECH, 'TECHNICIAN');
const SUP1_CTX = ctx(SUP1, 'SUPERVISOR');
const SUP2_CTX = ctx(SUP2, 'RELIABILITY_ENGINEER');
const ADMIN_CTX = ctx(ADMIN_USER, 'ADMIN');
const ORG_B_SUP_CTX = ctx(OTHER_ORG_SUP, 'SUPERVISOR', ORG_B);

const CHECKLIST = { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true };
const noopLogger = { debug() {}, info() {}, warn() {}, error() {} };

let app: Pool;
let admin: Pool;
let svc: CaseService;
let draftSvc: TechnicianDraftService;
const embedded: string[] = [];

async function code(fn: () => unknown): Promise<string> {
  try {
    await fn();
  } catch (e) {
    const api = toApiError(e);
    return `${api.status}:${api.code}`;
  }
  return 'NO_ERROR';
}

async function newCase(opts: { submit?: boolean; tier?: 'TIER_1' | 'TIER_2' | 'TIER_3'; creator?: AuthContext; symptom?: string } = {}) {
  const creator = opts.creator ?? TECH_CTX;
  const { item } = await svc.create(creator, {
    equipmentClassId: EQ,
    symptomText: opts.symptom ?? `Integration case ${randomUUID().slice(0, 6)}`,
    correctiveActionText: 'Restricted repair instruction',
    riskTier: opts.tier ?? 'TIER_1',
    caseStatus: 'DRAFT',
  });
  const caseId = item.case_id;
  const media = await admin.query(
    `INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri)
     VALUES ($1, $2, 'photo', 'file:///fixture.jpg') RETURNING media_id`,
    [creator.organizationId, caseId],
  );
  if (opts.submit !== false) await svc.submit(creator, caseId);
  return { caseId, mediaId: media.rows[0].media_id as string };
}

async function newDraftWithEvidence(opts: {
  orgId?: string;
  creator?: string;
  equipment?: string;
  withRecording?: boolean;
  withAttachment?: boolean;
  caseId?: string | null;
} = {}) {
  const orgId = opts.orgId ?? ORG_A;
  const creator = opts.creator ?? TECH;
  let recordingId: string | null = null;
  if (opts.withRecording) {
    const rec = await admin.query(
      `INSERT INTO recording (organization_id, client_recording_id, uploaded_by, mime_type, size_bytes, sha256, storage_uri)
       VALUES ($1, $2, $3, 'audio/wav', 128, $4, 'rel/fixture.wav')
       RETURNING recording_id`,
      [orgId, randomUUID(), creator, 'a'.repeat(64)],
    );
    recordingId = rec.rows[0].recording_id as string;
  }
  const dr = await admin.query(
    `INSERT INTO technician_draft (
       organization_id, client_draft_id, created_by, recording_id, case_id,
       capture_mode, equipment, subsystem, symptom, observation, probable_cause, action_taken, status
     )
     VALUES ($1, $2, $3, $4, $5, $6, $7, '', 'Bearing whine', 'Temp rising', 'Dry bearing', 'Greased bearing', 'PENDING_REVIEW')
     RETURNING draft_id`,
    [orgId, randomUUID(), creator, recordingId, opts.caseId ?? null, recordingId ? 'voice' : 'text', opts.equipment ?? EQ],
  );
  const draftId = dr.rows[0].draft_id as string;
  let attachmentId: string | null = null;
  if (opts.withAttachment) {
    const att = await admin.query(
      `INSERT INTO draft_attachment (
         organization_id, draft_id, client_attachment_key, media_type, file_name, mime_type, size_bytes, sha256, storage_uri, uploaded_by
       )
       VALUES ($1, $2, $3, 'photo', 'seal.jpg', 'image/jpeg', 256, $4, 'rel/seal.jpg', $5)
       RETURNING attachment_id`,
      [orgId, draftId, randomUUID(), 'b'.repeat(64), creator],
    );
    attachmentId = att.rows[0].attachment_id as string;
  }
  return { draftId, recordingId, attachmentId };
}

const evidenceOf = (mediaId: string) => ({ evidence: [{ kind: 'media' as const, id: mediaId }], checklist: CHECKLIST });
const row = async (caseId: string) => (await admin.query('SELECT * FROM operational_case WHERE case_id = $1', [caseId])).rows[0];
const history = async (caseId: string) =>
  (await admin.query('SELECT * FROM case_decision_history WHERE case_id = $1 ORDER BY decided_at, decision_id', [caseId])).rows;
const audit = async (caseId: string, action: string) =>
  (await admin.query('SELECT * FROM audit_log WHERE entity_id = $1 AND action = $2 ORDER BY audit_id', [caseId, action])).rows;

test.before(async () => {
  if (skip) return;
  app = new Pool({ connectionString: APP_URL });
  admin = new Pool({ connectionString: ADMIN_URL });
  await admin.query(`INSERT INTO organization (organization_id, name) VALUES ($1, $2), ($3, $4)`, [
    ORG_A, `LC Org A ${ORG_A}`, ORG_B, `LC Org B ${ORG_B}`,
  ]);
  await admin.query(`INSERT INTO equipment_class (equipment_class_id, class_name) VALUES ($1, $2) ON CONFLICT DO NOTHING`, [
    EQ,
    `Lifecycle test class ${ORG_A}`,
  ]);
  for (const [id, role] of [
    [TECH, 'TECHNICIAN'],
    [OTHER_TECH, 'TECHNICIAN'],
    [SUP1, 'SUPERVISOR'],
    [SUP2, 'RELIABILITY_ENGINEER'],
    [ADMIN_USER, 'ADMIN'],
  ] as const) {
    await admin.query(
      `INSERT INTO app_user (user_id, organization_id, full_name, email, password_hash, role, is_active)
       VALUES ($1, $2, $3, $4, 'fixture-hash', $5, TRUE)`,
      [id, ORG_A, `Fixture ${role}`, `${id}@example.test`, role],
    );
  }

  const retrieval = {
    async embedCase(req: { caseId: string }) {
      embedded.push(req.caseId);
      return { indexed: true };
    },
  } as any;
  svc = new CaseService(new PostgresCaseStore(app as any), retrieval, noopLogger);
  draftSvc = new TechnicianDraftService(new PostgresDraftSyncStore(app as any), {} as AttachmentStorage, noopLogger, retrieval);
});

test.after(async () => {
  if (skip) return;
  // Migration 020 enforces strict append-only triggers even for superuser; never mutate/delete immutable rows.
  await app.end();
  await admin.end();
});

test('TIER_1 & TIER_2 happy path: DRAFT -> SUBMITTED -> VERIFIED + eligible + prefixed evidence', { skip }, async () => {
  for (const tier of ['TIER_1', 'TIER_2'] as const) {
    const { caseId, mediaId } = await newCase({ submit: false, tier });
    assert.equal((await row(caseId)).case_status, 'DRAFT');

    const submitted = await svc.submit(TECH_CTX, caseId);
    assert.equal(submitted.case.case_status, 'SUBMITTED');
    assert.equal(submitted.case.retrieval_eligibility, 'excluded');

    const res = await svc.verify(
      SUP1_CTX,
      caseId,
      validateReviewDecision({ evidence: [`media_${mediaId}`], checklist: CHECKLIST, comment: `Verified ${tier}`, review_duration_ms: 4200 }, 'APPROVED'),
    );
    assert.equal(res.case.case_status, 'VERIFIED');
    assert.equal(res.case.retrieval_eligibility, 'eligible');
    assert.equal(res.final_verified, true);
    assert.equal(res.indexed_for_retrieval, true);
    assert.ok(embedded.includes(caseId));

    const c = await row(caseId);
    assert.equal(c.risk_tier, tier);
    assert.equal(c.required_approvals, 1);
    assert.equal(c.approval_count, 1);
    assert.ok(c.verified_at);

    const h = await history(caseId);
    assert.equal(h.length, 1);
    assert.equal(h[0].reviewer_role, 'SUPERVISOR');
    assert.equal(h[0].audio_transcript_reviewed, true);
    assert.equal(h[0].outcome_validated, true);
    assert.equal(h[0].safety_tier_checked, true);
    assert.equal(h[0].review_duration_ms, 4200);

    const links = (await admin.query('SELECT * FROM case_decision_evidence WHERE decision_id = $1', [h[0].decision_id])).rows;
    assert.equal(links.length, 1);
    assert.equal(links[0].media_id, mediaId);
    assert.equal((await admin.query('SELECT status FROM historical_case WHERE case_id = $1', [caseId])).rows[0].status, 'VERIFIED');
  }
});

test('review API evidenceRef string is accepted verbatim and persisted to the matching evidence column', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  const detail = await svc.reviewDetail(SUP1_CTX, caseId);
  const selected = detail.evidence.find((item: any) => item.kind === 'MEDIA' && item.evidenceRef === `${caseId}/MEDIA/${mediaId}`);
  assert.ok(selected, 'review detail must expose the canonical case-bound media reference');

  const verified = await svc.verify(
    SUP1_CTX,
    caseId,
    validateReviewDecision({ evidenceRef: selected.evidenceRef, checklist: CHECKLIST }, 'APPROVED', caseId),
  );
  assert.equal(verified.case.case_status, 'VERIFIED');
  const decision = (await history(caseId))[0];
  const links = (await admin.query('SELECT media_id, attachment_id, recording_id FROM case_decision_evidence WHERE decision_id = $1', [decision.decision_id])).rows;
  assert.equal(links.length, 1);
  assert.equal(links[0].media_id, mediaId);
  assert.equal(links[0].attachment_id, null);
  assert.equal(links[0].recording_id, null);
});

test('review API exposes ATTACHMENT and RECORDING refs that can be submitted verbatim', { skip }, async () => {
  const { caseId } = await newCase({ submit: false });
  const { draftId, recordingId, attachmentId } = await newDraftWithEvidence({
    caseId,
    withRecording: true,
    withAttachment: true,
  });
  await admin.query(
    `INSERT INTO audit_log (organization_id, actor, action, entity_type, entity_id, details)
     VALUES ($1, $2, 'CASE_PROMOTED_FROM_DRAFT', 'operational_case', $3, $4::jsonb)`,
    [ORG_A, TECH, caseId, JSON.stringify({ draft_id: draftId })],
  );
  await svc.submit(TECH_CTX, caseId);

  const detail = await svc.reviewDetail(SUP1_CTX, caseId);
  const attachment = detail.evidence.find((item: any) => item.kind === 'ATTACHMENT' && item.evidenceRef === `${caseId}/ATTACHMENT/${attachmentId}`);
  const recording = detail.evidence.find((item: any) => item.kind === 'RECORDING' && item.evidenceRef === `${caseId}/RECORDING/${recordingId}`);
  assert.ok(attachment, 'review detail must expose a case-bound attachment reference');
  assert.ok(recording, 'review detail must expose a case-bound recording reference');

  await svc.verify(
    SUP1_CTX,
    caseId,
    validateReviewDecision({ evidenceRef: attachment.evidenceRef, evidence: [`rec_${recordingId}`], checklist: CHECKLIST }, 'APPROVED', caseId),
  );
  const decision = (await history(caseId))[0];
  const links = (await admin.query('SELECT media_id, attachment_id, recording_id FROM case_decision_evidence WHERE decision_id = $1', [decision.decision_id])).rows;
  assert.equal(links.length, 2);
  assert.ok(links.some((link) => link.attachment_id === attachmentId));
  assert.ok(links.some((link) => link.recording_id === recordingId));
});

test('TIER_3 dual approval: Stage 1 stays SUBMITTED (excluded), duplicate reviewer 409, self-approval 403, Stage 2 VERIFIED', { skip }, async () => {
  const { caseId, mediaId } = await newCase({ tier: 'TIER_3' });

  // Creator self-approval blocked
  assert.equal(
    await code(() => svc.verify(TECH_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))),
    '403:FORBIDDEN',
  );

  // Stage 1: stays SUBMITTED, approval_count = 1, excluded, not indexed
  const first = await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(first.case.case_status, 'SUBMITTED');
  assert.equal(first.final_verified, false);
  assert.equal(first.pending_second_approval, true);
  assert.equal(first.approval_count, 1);
  assert.equal(first.required_approvals, 2);
  assert.equal(first.case.retrieval_eligibility, 'excluded');
  assert.equal(first.indexed_for_retrieval, false);
  assert.equal(first.decision.review_stage, 1);

  // Duplicate approval by same reviewer -> 409
  assert.equal(
    await code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))),
    '409:ALREADY_APPROVED_BY_REVIEWER',
  );

  // Review queue still contains Stage 1 Tier 3 case
  const queue = await svc.reviewQueue(SUP2_CTX, 50, 0);
  assert.ok(queue.items.some((q) => q.case_id === caseId && q.approval_count === 1 && q.required_approvals === 2));

  // Stage 2 by distinct RELIABILITY_ENGINEER -> VERIFIED, eligible
  const second = await svc.verify(SUP2_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(second.case.case_status, 'VERIFIED');
  assert.equal(second.final_verified, true);
  assert.equal(second.approval_count, 2);
  assert.equal(second.decision.review_stage, 2);
  assert.equal(second.decision.reviewer_role, 'RELIABILITY_ENGINEER');
  assert.equal(second.case.retrieval_eligibility, 'eligible');
  assert.equal((await audit(caseId, 'CASE_APPROVAL_RECORDED')).length, 1);
  assert.equal((await audit(caseId, 'CASE_VERIFIED')).length, 1);
});

test('REJECTED -> DRAFT reopen, direct REJECTED -> SUBMITTED blocked, DRAFT edit keeps cycle 2, Tier 3 Stage 2 reject resets approvals', { skip }, async () => {
  const { caseId, mediaId } = await newCase({ tier: 'TIER_3' });

  // Stage 1 approved by SUP1
  await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal((await row(caseId)).approval_count, 1);

  // Stage 2 rejected by SUP2
  const rej = await svc.reject(SUP2_CTX, caseId, validateReviewDecision({ comment: 'Missing pressure delta reading' }, 'REJECTED'));
  assert.equal(rej.case.case_status, 'REJECTED');
  assert.equal(rej.case.retrieval_eligibility, 'excluded');
  assert.equal(rej.decision.review_stage, 2);

  // Direct REJECTED -> SUBMITTED blocked (409)
  assert.equal(await code(() => svc.submit(TECH_CTX, caseId)), '409:INVALID_CASE_TRANSITION');

  // Wrong technician & non-creator supervisor cannot reopen (403)
  assert.equal(await code(() => svc.reopen(OTHER_TECH_CTX, caseId)), '403:FORBIDDEN');
  assert.equal(await code(() => svc.reopen(SUP1_CTX, caseId)), '403:FORBIDDEN');

  // Creator reopens: REJECTED -> DRAFT (review_cycle 1 -> 2, approval_count = 0, excluded)
  const reopened = await svc.reopen(TECH_CTX, caseId);
  assert.equal(reopened.status, 'DRAFT');
  assert.equal(reopened.previous_review_cycle, 1);
  assert.equal(reopened.review_cycle, 2);
  assert.equal(reopened.approval_count, 0);
  assert.equal(reopened.case.retrieval_eligibility, 'excluded');

  // Double / concurrent reopen -> 409
  assert.equal(await code(() => svc.reopen(TECH_CTX, caseId)), '409:INVALID_CASE_TRANSITION');

  // Audit log recorded CASE_REOPENED
  const reopenEvents = await audit(caseId, 'CASE_REOPENED');
  assert.equal(reopenEvents.length, 1);
  assert.equal(reopenEvents[0].actor, TECH);
  assert.equal(reopenEvents[0].details.previous_review_cycle, 1);
  assert.equal(reopenEvents[0].details.new_review_cycle, 2);

  // Creator edits DRAFT -> DRAFT while preserving review_cycle = 2 and approval_count = 0
  const edited = await svc.patch(TECH_CTX, caseId, { symptomText: 'Updated bearing whine with delta-P reading' });
  assert.equal(edited.case_status, 'DRAFT');
  assert.equal(edited.review_cycle, 2);
  assert.equal(edited.approval_count, 0);
  assert.equal(edited.retrieval_eligibility, 'excluded');

  // Resubmit via /submit (cycle 2)
  const resub = await svc.submit(TECH_CTX, caseId);
  assert.equal(resub.case.case_status, 'SUBMITTED');
  assert.equal(resub.review_cycle, 2);
  assert.equal(resub.approval_count, 0);

  // Must collect 2 FRESH distinct approvals in cycle 2
  const c2s1 = await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(c2s1.case.case_status, 'SUBMITTED');
  assert.equal(c2s1.approval_count, 1);
  assert.equal(await code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))), '409:ALREADY_APPROVED_BY_REVIEWER');

  const c2s2 = await svc.verify(SUP2_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(c2s2.case.case_status, 'VERIFIED');
  assert.equal(c2s2.approval_count, 2);
  assert.equal(c2s2.case.retrieval_eligibility, 'eligible');

  const h = await history(caseId);
  assert.deepEqual(
    h.map((x) => [x.decision, x.review_cycle, x.review_stage]),
    [
      ['APPROVED', 1, 1],
      ['REJECTED', 1, 2],
      ['APPROVED', 2, 1],
      ['APPROVED', 2, 2],
    ],
  );
});

test('ADMIN edit-and-self-approve guard: ADMIN who reopens a case cannot approve it in that new cycle', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  await svc.reject(SUP1_CTX, caseId, validateReviewDecision({ comment: 'Needs additional diagnostic data' }, 'REJECTED'));
  await svc.reopen(ADMIN_CTX, caseId);
  await svc.submit(TECH_CTX, caseId);

  assert.equal(
    await code(() => svc.verify(ADMIN_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))),
    '403:SELF_APPROVAL_PROHIBITED',
  );
  // Independent reviewer can approve cleanly
  const ok = await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(ok.case.case_status, 'VERIFIED');
});

test('VERIFIED -> REVOKED excludes case from search/quarantine and clears historical_case embedding', { skip }, async () => {
  const uniqueToken = `quarantineword${randomUUID().slice(0, 6)}`;
  const { caseId, mediaId } = await newCase({ symptom: `Pump ${uniqueToken} issue` });
  await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));

  // Put a fixture embedding on historical_case to confirm revoke clears it
  await admin.query(
    `UPDATE historical_case SET embedding = $2::vector, embedding_model = 'analytic-fixture', embedding_dimension = 384, embedding_text_sha256 = 'analytic-fixture', embedding_text_version = 'v1' WHERE case_id = $1`,
    [caseId, JSON.stringify([1, ...Array(383).fill(0)])],
  );

  const beforeSearch = await svc.list(TECH_CTX, { limit: 20, offset: 0, q: uniqueToken });
  assert.equal(beforeSearch.total, 1);
  assert.equal(beforeSearch.items[0].corrective_action_text, null, 'technician sees redacted corrective_action_text on VERIFIED');

  const reason = 'Field follow-up showed repair failed';
  const rev = await svc.revoke(SUP2_CTX, caseId, validateReviewDecision({ comment: reason }, 'REVOKED'));
  assert.equal(rev.case.case_status, 'REVOKED');
  assert.equal(rev.case.retrieval_eligibility, 'excluded');

  const hc = (await admin.query('SELECT status, embedding IS NULL AS cleared FROM historical_case WHERE case_id = $1', [caseId])).rows[0];
  assert.deepEqual(hc, { status: 'REVOKED', cleared: true });

  const afterSearch = await svc.list(TECH_CTX, { limit: 20, offset: 0, q: uniqueToken });
  assert.equal(afterSearch.total, 0, 'revoked case disappears from search immediately');

  // Cannot approve/reject revoked directly; must submit into cycle 2
  assert.equal(await code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))), '409:INVALID_CASE_TRANSITION');
  const resub = await svc.submit(TECH_CTX, caseId);
  assert.equal(resub.review_cycle, 2);
  assert.equal((await row(caseId)).revoked_at, null);
});

test('Prefixed UUID evidence (media_, att_, rec_) and { kind, id } persist in case_decision_evidence', { skip }, async () => {
  const { draftId, recordingId, attachmentId } = await newDraftWithEvidence({ withRecording: true, withAttachment: true });
  const approved = await draftSvc.decide(
    SUP2_CTX,
    draftId,
    validateDecision({
      decision: 'APPROVED',
      evidence: [`rec_${recordingId}`, { kind: 'attachment', id: attachmentId! }],
      verification_checklist: CHECKLIST,
      review_duration_ms: 2100,
    }),
  );
  assert.equal(approved.case_status, 'VERIFIED');
  assert.equal(approved.approval_count, 1);

  const caseId = approved.draft.draft.case_id!;
  const h = await history(caseId);
  assert.equal(h.length, 1);
  assert.equal(h[0].reviewer_role, 'RELIABILITY_ENGINEER', 'draft decision preserves RELIABILITY_ENGINEER role');

  const links = (await admin.query('SELECT recording_id, attachment_id, media_id FROM case_decision_evidence WHERE decision_id = $1', [h[0].decision_id])).rows;
  assert.equal(links.length, 2);
  assert.ok(links.some((l) => l.recording_id === recordingId));
  assert.ok(links.some((l) => l.attachment_id === attachmentId));
});

test('Draft decision bypasses closed: unlinked TIER_3 stops at SUBMITTED, duplicate 409, unknown equipment 400, zero evidence 400, VERIFIED reject 409', { skip }, async () => {
  // Zero evidence -> 400
  const emptyDraft = await newDraftWithEvidence();
  assert.equal(
    await code(() =>
      draftSvc.decide(SUP1_CTX, emptyDraft.draftId, validateDecision({ decision: 'APPROVED', verification_checklist: CHECKLIST })),
    ),
    '400:EVIDENCE_REQUIRED',
  );

  // Unknown equipment -> 400
  const badEqDraft = await newDraftWithEvidence({ equipment: 'Mystery Crusher 99', withRecording: true });
  assert.equal(
    await code(() =>
      draftSvc.decide(SUP1_CTX, badEqDraft.draftId, validateDecision({ decision: 'APPROVED', verification_checklist: CHECKLIST })),
    ),
    '400:INVALID_EQUIPMENT_CLASS',
  );

  // Unlinked TIER_3 draft stops at SUBMITTED (approval_count = 1, excluded, draft stays PENDING_REVIEW)
  const t3Draft = await newDraftWithEvidence({ withRecording: true, withAttachment: true });
  const stage1 = await draftSvc.decide(
    SUP1_CTX,
    t3Draft.draftId,
    validateDecision({ decision: 'APPROVED', risk_tier: 'TIER_3', verification_checklist: CHECKLIST }),
  );
  assert.equal(stage1.case_status, 'SUBMITTED');
  assert.equal(stage1.approval_count, 1);
  assert.equal(stage1.required_approvals, 2);
  assert.equal(stage1.pending_second_approval, true);
  assert.equal(stage1.indexed_for_retrieval, false);
  assert.equal(stage1.draft.draft.status, 'PENDING_REVIEW');

  const t3CaseId = stage1.draft.draft.case_id!;
  assert.equal((await row(t3CaseId)).retrieval_eligibility, 'excluded');

  // Duplicate reviewer on draft -> 409
  assert.equal(
    await code(() =>
      draftSvc.decide(SUP1_CTX, t3Draft.draftId, validateDecision({ decision: 'APPROVED', verification_checklist: CHECKLIST })),
    ),
    '409:ALREADY_APPROVED_BY_REVIEWER',
  );

  // Second distinct reviewer completes Stage 2 -> VERIFIED
  const stage2 = await draftSvc.decide(
    SUP2_CTX,
    t3Draft.draftId,
    validateDecision({ decision: 'APPROVED', verification_checklist: CHECKLIST }),
  );
  assert.equal(stage2.case_status, 'VERIFIED');
  assert.equal(stage2.approval_count, 2);
  assert.equal(stage2.pending_second_approval, false);
  assert.equal(stage2.draft.draft.status, 'APPROVED');

  // Rejecting a draft linked to an already VERIFIED case -> 409
  const draftOnVerified = await newDraftWithEvidence({ caseId: t3CaseId });
  assert.equal(
    await code(() =>
      draftSvc.decide(SUP1_CTX, draftOnVerified.draftId, validateDecision({ decision: 'REJECTED', comment: 'Should not reject verified case' })),
    ),
    '409:INVALID_CASE_TRANSITION',
  );
});

test('resolveCase locks DRAFT, blocks non-creators (403) and VERIFIED/REJECTED cases (409)', { skip }, async () => {
  const { caseId, mediaId } = await newCase({ submit: false });
  assert.equal(
    await code(() =>
      svc.resolveCase(OTHER_TECH_CTX, caseId, {
        confirmed_root_cause: 'Wear on bearing',
        repair_action_taken: 'Replaced bearing',
        outcome: 'RESOLVED',
        verification_photo_url: null,
        post_repair_notes: null,
      }),
    ),
    '403:FORBIDDEN',
  );

  const resolved = await svc.resolveCase(TECH_CTX, caseId, {
    confirmed_root_cause: 'Wear on bearing',
    repair_action_taken: 'Replaced bearing',
    outcome: 'RESOLVED',
    verification_photo_url: null,
    post_repair_notes: null,
  });
  assert.equal(resolved.case_status, 'SUBMITTED');
  assert.equal(resolved.retrieval_eligibility, 'excluded');

  // Resolving SUBMITTED -> 409
  assert.equal(
    await code(() =>
      svc.resolveCase(TECH_CTX, caseId, {
        confirmed_root_cause: 'Overwriting cause',
        repair_action_taken: 'Overwriting action',
        outcome: 'RESOLVED',
        verification_photo_url: null,
        post_repair_notes: null,
      }),
    ),
    '409:INVALID_CASE_TRANSITION',
  );

  await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(
    await code(() =>
      svc.resolveCase(TECH_CTX, caseId, {
        confirmed_root_cause: 'Overwriting verified',
        repair_action_taken: 'Overwriting verified',
        outcome: 'RESOLVED',
        verification_photo_url: null,
        post_repair_notes: null,
      }),
    ),
    '409:INVALID_CASE_TRANSITION',
  );
});

test('resolveCase submission is visible in review history and blocks same-cycle ADMIN self-approval', { skip }, async () => {
  // The ADMIN is not the case creator, but submits the creator's DRAFT through the
  // legacy Resolve workflow. That submission must count as participation in this cycle.
  const { caseId, mediaId } = await newCase({ submit: false, creator: TECH_CTX });
  const resolved = await svc.resolveCase(ADMIN_CTX, caseId, {
    confirmed_root_cause: 'Wear on bearing',
    repair_action_taken: 'Replaced bearing',
    outcome: 'RESOLVED',
    verification_photo_url: null,
    post_repair_notes: null,
  });
  assert.equal(resolved.case_status, 'SUBMITTED');

  const detail = await svc.reviewDetail(SUP1_CTX, caseId);
  assert.ok(
    detail.history.some((entry) => entry.action === 'SUBMITTED_FOR_VERIFICATION' && entry.actor_id === ADMIN_USER),
    'legacy resolve submission must appear in review history',
  );

  assert.equal(
    await code(() => svc.verify(ADMIN_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))),
    '403:SELF_APPROVAL_PROHIBITED',
  );
});

test('quarantine and corrective_action_text redaction on GET /cases and GET /cases/:id', { skip }, async () => {
  const token = `hiddenqword${randomUUID().slice(0, 6)}`;
  const draft = await newCase({ submit: false, symptom: `Draft ${token}` });
  const submitted = await newCase({ submit: true, symptom: `Submitted ${token}` });

  // Creator sees own DRAFT corrective_action_text; another technician gets 404
  assert.equal((await svc.get(TECH_CTX, draft.caseId)).corrective_action_text, 'Restricted repair instruction');
  assert.equal(await code(() => svc.get(OTHER_TECH_CTX, draft.caseId)), '404:CASE_NOT_FOUND');

  // On SUBMITTED, even creator sees redacted corrective_action_text; reviewer sees it
  assert.equal((await svc.get(TECH_CTX, submitted.caseId)).corrective_action_text, null);
  assert.equal((await svc.get(SUP1_CTX, submitted.caseId)).corrective_action_text, 'Restricted repair instruction');

  // Search q= strictly excludes DRAFT and SUBMITTED for ALL roles
  assert.equal((await svc.list(TECH_CTX, { limit: 20, offset: 0, q: token })).total, 0);
  assert.equal((await svc.list(SUP1_CTX, { limit: 20, offset: 0, q: token })).total, 0);

  // Technician status=DRAFT filter only returns their own drafts
  const ownDrafts = await svc.list(TECH_CTX, { limit: 20, offset: 0, status: 'DRAFT' });
  assert.ok(ownDrafts.items.some((i) => i.case_id === draft.caseId));
  const otherDrafts = await svc.list(OTHER_TECH_CTX, { limit: 20, offset: 0, status: 'DRAFT' });
  assert.ok(otherDrafts.items.every((i) => i.case_id !== draft.caseId));
});

test('Migration 020 append-only triggers block UPDATE/DELETE even for superuser, and tenant isolation holds', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  assert.equal(await code(() => svc.get(ORG_B_SUP_CTX, caseId)), '404:CASE_NOT_FOUND');
  assert.equal(await code(() => svc.verify(ORG_B_SUP_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))), '404:CASE_NOT_FOUND');

  await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));

  // Cross-tenant media evidence rejected with 400 INVALID_REFERENCE and rolled back
  const otherCase = await admin.query(
    `INSERT INTO operational_case (case_reference, organization_id, equipment_class_id, symptom_text, case_status)
     VALUES ($1, $2, $3, 'org B case', 'SUBMITTED') RETURNING case_id`,
    [`B-${randomUUID().slice(0, 8)}`, ORG_B, EQ],
  );
  const mediaB = await admin.query(
    `INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri)
     VALUES ($1, $2, 'photo', 'file:///b.jpg') RETURNING media_id`,
    [ORG_B, otherCase.rows[0].case_id],
  );
  const targetA = await newCase();
  assert.equal(
    await code(() => svc.verify(SUP1_CTX, targetA.caseId, validateReviewDecision(evidenceOf(mediaB.rows[0].media_id), 'APPROVED'))),
    '400:INVALID_REFERENCE',
  );
  assert.equal((await row(targetA.caseId)).case_status, 'SUBMITTED');
  assert.equal((await history(targetA.caseId)).length, 0);

  // Even admin (superuser) cannot UPDATE or DELETE immutable tables (Migration 020 SQLSTATE 42501)
  for (const tbl of ['audit_log', 'case_decision_history', 'case_decision_evidence']) {
    await assert.rejects(admin.query(`DELETE FROM ${tbl}`), { code: '42501' }, `${tbl} DELETE must raise 42501`);
  }
  await assert.rejects(
    admin.query(`UPDATE case_decision_history SET comments = 'tampered' WHERE case_id = $1`, [caseId]),
    { code: '42501' },
  );

  // Also ensure old bypasses stay closed
  assert.equal(await code(() => validatePatchCase({ caseStatus: 'VERIFIED' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  assert.equal(await code(() => svc.remove(SUP1_CTX, caseId)), '409:REVOKE_REQUIRED');
});

test('concurrent decisions on the same case: exactly one wins, the other gets 409', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  const results = await Promise.all([
    code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))),
    code(() => svc.reject(SUP2_CTX, caseId, validateReviewDecision({ comment: 'Racing reject of the same case' }, 'REJECTED'))),
  ]);
  assert.equal(results.filter((r) => r === 'NO_ERROR').length, 1, `got ${results.join(' | ')}`);
  assert.equal(results.filter((r) => r === '409:INVALID_CASE_TRANSITION').length, 1, `got ${results.join(' | ')}`);
  assert.equal((await history(caseId)).length, 1);
});

test('draft decision: second Tier 3 approval cannot rewrite content, unchanged approval verifies', { skip }, async () => {
  const { draftId } = await newDraftWithEvidence({ withRecording: true });
  const decide = (who: AuthContext, extra: Record<string, unknown> = {}) =>
    draftSvc.decide(who, draftId, validateDecision({
      decision: 'APPROVED', risk_tier: 'TIER_3', verification_checklist: CHECKLIST, ...extra,
    }));
  await decide(SUP1_CTX);
  assert.equal(
    await code(() => decide(SUP2_CTX, { refined_fields: { action_taken: 'Bypassed the interlock' } })),
    '409:CONTENT_LOCKED_PENDING_SECOND_APPROVAL',
  );
  await decide(SUP2_CTX);
  const linked = (await admin.query(
    `SELECT c.case_status, c.corrective_action_text FROM operational_case c
       JOIN technician_draft d ON d.case_id = c.case_id WHERE d.draft_id = $1`, [draftId])).rows[0];
  assert.deepEqual([linked.case_status, linked.corrective_action_text], ['VERIFIED', 'Greased bearing']);
});

test('Tier 3 guided step checks supervisor role & blocks self-preapproval', { skip }, async () => {
  const { caseId } = await newCase({ submit: false });
  assert.equal(
    await code(() =>
      svc.logGuidedStep(SUP1_CTX, caseId, {
        step_order: 1,
        tier: 3,
        recommended_check: 'Open casing',
        procedure_text: 'Isolate and open casing.',
        cited_case_ids: [],
        differentiates_between: [],
        supervisor_preapproved_by: SUP1,
        technician_result: 'NORMAL',
        measurement_json: {},
        technician_notes: null,
      }),
    ),
    '403:SELF_APPROVAL_PROHIBITED',
  );
  // Technician cannot preapprove a Tier 3 step
  assert.equal(
    await code(() =>
      svc.logGuidedStep(TECH_CTX, caseId, {
        step_order: 1,
        tier: 3,
        recommended_check: 'Open casing',
        procedure_text: 'Isolate and open casing.',
        cited_case_ids: [],
        differentiates_between: [],
        supervisor_preapproved_by: OTHER_TECH,
        technician_result: 'NORMAL',
        measurement_json: {},
        technician_notes: null,
      }),
    ),
    '403:TIER3_SUPERVISOR_APPROVAL_REQUIRED',
  );
  // Active supervisor in same org succeeds, once they have recorded their approval
  await svc.approveGuidedStep(SUP1_CTX, caseId, {
    step_order: 1,
    recommended_check: 'Open casing',
    procedure_text: 'Isolate and open casing.',
  });
  const step = await svc.logGuidedStep(TECH_CTX, caseId, {
    step_order: 1,
    tier: 3,
    recommended_check: 'Open casing',
    procedure_text: 'Isolate and open casing.',
    cited_case_ids: [],
    differentiates_between: [],
    supervisor_preapproved_by: SUP1,
    technician_result: 'NORMAL',
    measurement_json: {},
    technician_notes: null,
  });
  assert.equal(step.requires_supervisor_approval, true);
  assert.equal(step.supervisor_preapproved_by, SUP1);
});
