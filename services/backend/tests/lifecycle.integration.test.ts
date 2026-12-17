/**
 * S3-09 lifecycle / audit — integration tests against a REAL PostgreSQL with migrations 001-018 applied.
 *
 * Skipped unless both URLs are set, so the normal unit run (no database) is unaffected:
 *   OPSENSE_TEST_DB_URL        connects as the least-privilege role  (e.g. postgres://opsense_app:opsense_app_dev@localhost:5432/opsense)
 *   OPSENSE_TEST_ADMIN_DB_URL  connects as a superuser, used ONLY to create fixtures and to read back for assertions
 *
 *   OPSENSE_TEST_DB_URL=... OPSENSE_TEST_ADMIN_DB_URL=... node --import tsx --test tests/lifecycle.integration.test.ts
 *
 * Every fixture row is created fresh per run with random ids, and removed again at the end of the run.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { Pool } from 'pg';
import { ApiError, toApiError } from '../src/http/errors';
import type { AuthContext } from '../src/middleware/auth';
import { PostgresCaseStore } from '../src/modules/cases/case.repository';
import { CaseService } from '../src/modules/cases/case.service';
import { validatePatchCase, validateReviewDecision } from '../src/modules/cases/case.validation';

const APP_URL = process.env.OPSENSE_TEST_DB_URL;
const ADMIN_URL = process.env.OPSENSE_TEST_ADMIN_DB_URL;
const skip = !APP_URL || !ADMIN_URL ? 'set OPSENSE_TEST_DB_URL and OPSENSE_TEST_ADMIN_DB_URL to run' : false;

const ORG_A = randomUUID();
const ORG_B = randomUUID();
const EQ = `EQ-LC-${ORG_A.slice(0, 8)}`;
const TECH = randomUUID();
const SUP1 = randomUUID();
const SUP2 = randomUUID();
const OTHER_ORG_SUP = randomUUID();

const ctx = (userId: string, role: AuthContext['role'], organizationId = ORG_A): AuthContext => ({ userId, organizationId, role });
const TECH_CTX = ctx(TECH, 'TECHNICIAN');
const SUP1_CTX = ctx(SUP1, 'SUPERVISOR');
const SUP2_CTX = ctx(SUP2, 'RELIABILITY_ENGINEER');
const ORG_B_SUP_CTX = ctx(OTHER_ORG_SUP, 'SUPERVISOR', ORG_B);

let app: Pool;
let admin: Pool;
let svc: CaseService;
const embedded: string[] = [];

async function code(fn: () => unknown): Promise<string> {
  try {
    await fn();
  } catch (e) {
    const api = toApiError(e); // exactly what the HTTP layer would answer
    return `${api.status}:${api.code}`;
  }
  return 'NO_ERROR';
}

/** A fresh technician-created case already SUBMITTED, plus one media evidence row owned by that case. */
async function newCase(opts: { submit?: boolean; tier3?: boolean } = {}) {
  const { item } = await svc.create(TECH_CTX, {
    equipmentClassId: EQ,
    symptomText: `Integration case ${randomUUID().slice(0, 6)}`,
    caseStatus: 'DRAFT',
  });
  const caseId = item.case_id;
  const media = await admin.query(
    `INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri)
     VALUES ($1, $2, 'photo', 'file:///fixture.jpg') RETURNING media_id`,
    [ORG_A, caseId],
  );
  if (opts.tier3) {
    await admin.query(`UPDATE operational_case SET risk_tier = 'TIER_3', required_approvals = 2 WHERE case_id = $1`, [caseId]);
  }
  if (opts.submit !== false) await svc.submit(TECH_CTX, caseId);
  return { caseId, mediaId: media.rows[0].media_id as string };
}

const CHECKLIST = { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true };
const evidenceOf = (mediaId: string) => ({ evidence: [{ kind: 'media' as const, id: mediaId }], checklist: CHECKLIST });
const row = async (caseId: string) => (await admin.query('SELECT * FROM operational_case WHERE case_id = $1', [caseId])).rows[0];
const history = async (caseId: string) =>
  (await admin.query('SELECT * FROM case_decision_history WHERE case_id = $1 ORDER BY decided_at, decision_id', [caseId])).rows;
const audit = async (caseId: string, action: string) =>
  (await admin.query('SELECT * FROM audit_log WHERE entity_id = $1 AND action = $2', [caseId, action])).rows;

test.before(async () => {
  if (skip) return;
  app = new Pool({ connectionString: APP_URL });
  admin = new Pool({ connectionString: ADMIN_URL });
  await admin.query(`INSERT INTO organization (organization_id, name) VALUES ($1, $2), ($3, $4)`, [
    ORG_A, `LC Org A ${ORG_A}`, ORG_B, `LC Org B ${ORG_B}`,
  ]);
  await admin.query(`INSERT INTO equipment_class (equipment_class_id, class_name) VALUES ($1, 'Lifecycle test class') ON CONFLICT DO NOTHING`, [EQ]);
  const retrieval = {
    async embedCase(req: { caseId: string }) {
      embedded.push(req.caseId);
      return { indexed: true };
    },
  } as any;
  svc = new CaseService(new PostgresCaseStore(app as any), retrieval);
});

test.after(async () => {
  if (skip) return;
  // Append-only tables cannot be cleaned by the app role, so use the superuser. Order matters (FKs are RESTRICT).
  await admin.query(`ALTER TABLE case_decision_history DISABLE TRIGGER USER`);
  await admin.query(`DELETE FROM case_decision_evidence WHERE organization_id IN ($1, $2)`, [ORG_A, ORG_B]);
  await admin.query(`DELETE FROM case_decision_history WHERE organization_id IN ($1, $2)`, [ORG_A, ORG_B]);
  await admin.query(`ALTER TABLE case_decision_history ENABLE TRIGGER USER`);
  await admin.query(`DELETE FROM media_evidence WHERE organization_id IN ($1, $2)`, [ORG_A, ORG_B]);
  await admin.query(`DELETE FROM case_verification WHERE case_id IN (SELECT case_id FROM operational_case WHERE organization_id IN ($1, $2))`, [ORG_A, ORG_B]);
  await admin.query(`DELETE FROM historical_case WHERE organization_id IN ($1, $2)`, [ORG_A, ORG_B]);
  await admin.query(`DELETE FROM audit_log WHERE organization_id IN ($1, $2)`, [ORG_A, ORG_B]);
  await admin.query(`DELETE FROM operational_case WHERE organization_id IN ($1, $2)`, [ORG_A, ORG_B]);
  await admin.query(`DELETE FROM organization WHERE organization_id IN ($1, $2)`, [ORG_A, ORG_B]);
  await admin.query(`DELETE FROM equipment_class WHERE equipment_class_id = $1`, [EQ]);
  await app.end();
  await admin.end();
});

test('happy path: DRAFT -> SUBMITTED -> VERIFIED persists reviewer, decision, time, evidence, audit', { skip }, async () => {
  const { caseId, mediaId } = await newCase({ submit: false });
  assert.equal((await row(caseId)).case_status, 'DRAFT');

  const submitted = await svc.submit(TECH_CTX, caseId);
  assert.equal(submitted.case.case_status, 'SUBMITTED');

  const res = await svc.verify(SUP1_CTX, caseId, validateReviewDecision({ ...evidenceOf(mediaId), comment: 'Verified on site', review_duration_ms: 4200 }, 'APPROVED'));
  assert.equal(res.case.case_status, 'VERIFIED');
  assert.equal(res.case.retrieval_eligibility, 'eligible');
  assert.equal(res.final_verified, true);
  assert.equal(res.indexed_for_retrieval, true);
  assert.ok(embedded.includes(caseId), 'verified case is sent to retrieval indexing');

  const c = await row(caseId);
  assert.equal(c.approval_count, 1);
  assert.ok(c.verified_at, 'verified_at set');

  const h = await history(caseId);
  assert.equal(h.length, 1);
  assert.equal(h[0].reviewer_id, SUP1);
  assert.equal(h[0].reviewer_role, 'SUPERVISOR');
  assert.equal(h[0].decision, 'APPROVED');
  assert.equal(h[0].comments, 'Verified on site');
  assert.equal(h[0].review_duration_ms, 4200);
  assert.equal(h[0].outcome_validated, true);
  assert.equal(h[0].audio_transcript_reviewed, true);
  assert.equal(h[0].safety_tier_checked, true);
  assert.ok(h[0].decided_at, 'timestamp persisted');

  const links = (await admin.query('SELECT * FROM case_decision_evidence WHERE decision_id = $1', [h[0].decision_id])).rows;
  assert.equal(links.length, 1);
  assert.equal(links[0].media_id, mediaId, 'evidence reference persisted');

  assert.equal((await audit(caseId, 'CASE_VERIFIED')).length, 1);
  assert.equal((await admin.query('SELECT status FROM historical_case WHERE case_id = $1', [caseId])).rows[0].status, 'VERIFIED');

  const listed = await svc.listDecisions(SUP1_CTX, caseId);
  assert.equal(listed.length, 1);
  assert.equal(listed[0].evidence[0].media_id, mediaId, 'API history view includes the evidence link');
});

test('invalid transitions are rejected with 409 and leave the case untouched', { skip }, async () => {
  const draft = await newCase({ submit: false });
  assert.equal(await code(() => svc.verify(SUP1_CTX, draft.caseId, validateReviewDecision(evidenceOf(draft.mediaId), 'APPROVED'))), '409:INVALID_CASE_TRANSITION');
  assert.equal(await code(() => svc.reject(SUP1_CTX, draft.caseId, validateReviewDecision({ comment: 'Not allowed from draft' }, 'REJECTED'))), '409:INVALID_CASE_TRANSITION');
  assert.equal(await code(() => svc.revoke(SUP1_CTX, draft.caseId, validateReviewDecision({ comment: 'Not allowed from draft' }, 'REVOKED'))), '409:INVALID_CASE_TRANSITION');

  const sub = await newCase();
  assert.equal(await code(() => svc.revoke(SUP1_CTX, sub.caseId, validateReviewDecision({ comment: 'Cannot revoke unverified' }, 'REVOKED'))), '409:INVALID_CASE_TRANSITION');
  assert.equal(await code(() => svc.submit(TECH_CTX, sub.caseId)), '409:INVALID_CASE_TRANSITION', 'cannot submit twice');

  await svc.verify(SUP1_CTX, sub.caseId, validateReviewDecision(evidenceOf(sub.mediaId), 'APPROVED'));
  assert.equal(await code(() => svc.verify(SUP2_CTX, sub.caseId, validateReviewDecision(evidenceOf(sub.mediaId), 'APPROVED'))), '409:INVALID_CASE_TRANSITION', 'cannot verify twice');
  assert.equal(await code(() => svc.reject(SUP2_CTX, sub.caseId, validateReviewDecision({ comment: 'Verified is revoked, not rejected' }, 'REJECTED'))), '409:INVALID_CASE_TRANSITION');

  assert.equal((await row(draft.caseId)).case_status, 'DRAFT');
  assert.equal((await history(draft.caseId)).length, 0, 'no decision rows written for rejected moves');
  assert.equal((await history(sub.caseId)).length, 1, 'only the one valid approval is recorded');
});

test('reject: reason persisted, case excluded from retrieval, resubmit starts review cycle 2', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  const reason = 'Measured values contradict the stated cause';

  const rej = await svc.reject(SUP1_CTX, caseId, validateReviewDecision({ comment: reason }, 'REJECTED'));
  assert.equal(rej.case.case_status, 'REJECTED');
  assert.equal(rej.case.retrieval_eligibility, 'excluded');
  assert.equal(rej.decision.comments, reason);
  assert.equal((await row(caseId)).rejected_count, 1);

  const again = await svc.submit(TECH_CTX, caseId);
  assert.equal(again.case.case_status, 'SUBMITTED');
  assert.equal(again.review_cycle, 2);
  assert.equal((await row(caseId)).approval_count, 0);

  await svc.verify(SUP2_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  const h = await history(caseId);
  assert.deepEqual(h.map((r) => [r.decision, r.review_cycle]), [['REJECTED', 1], ['APPROVED', 2]], 'audit history keeps both cycles');
});

test('revoke: reason + history kept, row NOT deleted, excluded from retrieval, audit event has actor and reason', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));

  const reason = 'Field follow-up showed the repair did not hold';
  const rev = await svc.revoke(SUP2_CTX, caseId, validateReviewDecision({ comment: reason, evidence: [{ kind: 'media', id: mediaId, note: 'follow-up photo' }] }, 'REVOKED'));
  assert.equal(rev.case.case_status, 'REVOKED');
  assert.equal(rev.case.retrieval_eligibility, 'excluded');
  assert.equal(rev.case.deleted_at, null, 'revoked case is kept, not soft-deleted');
  assert.equal(rev.decision.evidence[0].note, 'follow-up photo');

  const c = await row(caseId);
  assert.ok(c.revoked_at, 'revoked_at set');
  assert.equal((await admin.query('SELECT status FROM historical_case WHERE case_id = $1', [caseId])).rows[0].status, 'REVOKED', 'historical_case follows via trigger');

  const [ev] = await audit(caseId, 'CASE_REVOKED');
  assert.equal(ev.actor, SUP2, 'revocation audit names the actor');
  assert.equal(ev.details.reason, reason);
  assert.equal(ev.details.from_status, 'VERIFIED');

  assert.deepEqual((await svc.listDecisions(SUP1_CTX, caseId)).map((d) => d.decision).sort(), ['APPROVED', 'REVOKED']);
  assert.equal((await svc.get(SUP1_CTX, caseId)).case_status, 'REVOKED', 'revoked case is still readable with its history');

  // A revoked case is re-reviewed from scratch: resubmit -> cycle 2, never straight back to VERIFIED.
  assert.equal(await code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))), '409:INVALID_CASE_TRANSITION');
  const re = await svc.submit(SUP1_CTX, caseId);
  assert.equal(re.review_cycle, 2);
  assert.equal(re.case.revoked_at, undefined);
  assert.equal((await row(caseId)).revoked_at, null);
});

test('self-approval is blocked for every decision', { skip }, async () => {
  const { item } = await svc.create(SUP1_CTX, { equipmentClassId: EQ, symptomText: 'Supervisor-authored case' });
  const media = await admin.query(`INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri) VALUES ($1,$2,'photo','file:///x.jpg') RETURNING media_id`, [ORG_A, item.case_id]);
  await svc.submit(SUP1_CTX, item.case_id);
  assert.equal(await code(() => svc.verify(SUP1_CTX, item.case_id, validateReviewDecision(evidenceOf(media.rows[0].media_id), 'APPROVED'))), '403:SELF_APPROVAL_PROHIBITED');
  assert.equal(await code(() => svc.reject(SUP1_CTX, item.case_id, validateReviewDecision({ comment: 'Rejecting my own case' }, 'REJECTED'))), '403:SELF_APPROVAL_PROHIBITED');
  assert.equal((await row(item.case_id)).case_status, 'SUBMITTED');
});

test('Tier 3: two distinct reviewers are required; one reviewer cannot approve twice', { skip }, async () => {
  const { caseId, mediaId } = await newCase({ tier3: true });

  const first = await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(first.case.case_status, 'UNDER_REVIEW');
  assert.equal(first.final_verified, false);
  assert.equal(first.case.retrieval_eligibility, 'demo_only_until_expert_review', 'not retrievable after only one approval');
  assert.equal(first.indexed_for_retrieval, false);
  assert.equal(first.decision.review_stage, 1);

  assert.equal(await code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))), '409:ALREADY_APPROVED_BY_REVIEWER');

  const second = await svc.verify(SUP2_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(second.case.case_status, 'VERIFIED');
  assert.equal(second.final_verified, true);
  assert.equal(second.decision.review_stage, 2);
  assert.equal(second.case.retrieval_eligibility, 'eligible');
  assert.equal((await audit(caseId, 'CASE_APPROVAL_RECORDED')).length, 1);
  assert.equal((await audit(caseId, 'CASE_VERIFIED')).length, 1);
});

test('tenant isolation: another organisation cannot see, decide on, or attach evidence to this case', { skip }, async () => {
  const { caseId, mediaId } = await newCase();

  assert.equal(await code(() => svc.get(ORG_B_SUP_CTX, caseId)), '404:CASE_NOT_FOUND');
  assert.equal(await code(() => svc.listDecisions(ORG_B_SUP_CTX, caseId)), '404:CASE_NOT_FOUND');
  assert.equal(await code(() => svc.verify(ORG_B_SUP_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))), '404:CASE_NOT_FOUND');
  assert.equal(await code(() => svc.reject(ORG_B_SUP_CTX, caseId, validateReviewDecision({ comment: 'Cross-tenant reject' }, 'REJECTED'))), '404:CASE_NOT_FOUND');
  assert.equal(await code(() => svc.revoke(ORG_B_SUP_CTX, caseId, validateReviewDecision({ comment: 'Cross-tenant revoke' }, 'REVOKED'))), '404:CASE_NOT_FOUND');
  assert.equal((await row(caseId)).case_status, 'SUBMITTED', 'case untouched by the other tenant');

  // Evidence that belongs to org B must not be linkable to an org A decision, and the whole decision must roll back.
  const caseB = await admin.query(
    `INSERT INTO operational_case (case_reference, organization_id, equipment_class_id, symptom_text) VALUES ($1,$2,$3,'org B case') RETURNING case_id`,
    [`B-${randomUUID().slice(0, 8)}`, ORG_B, EQ],
  );
  const mediaB = await admin.query(
    `INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri) VALUES ($1,$2,'photo','file:///b.jpg') RETURNING media_id`,
    [ORG_B, caseB.rows[0].case_id],
  );
  assert.equal(
    await code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaB.rows[0].media_id), 'APPROVED'))),
    '400:INVALID_REFERENCE',
  );
  const after = await row(caseId);
  assert.equal(after.case_status, 'SUBMITTED', 'failed decision rolled back the status change');
  assert.equal(after.approval_count, 0);
  assert.equal((await history(caseId)).length, 0, 'and left no decision row behind');
});

test('decision history is append-only for the application role', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));

  const client = await app.connect();
  try {
    await client.query('BEGIN');
    await client.query(`SELECT set_config('app.current_org_id', $1, true)`, [ORG_A]);
    await assert.rejects(client.query(`UPDATE case_decision_history SET comments = 'tampered' WHERE case_id = $1`, [caseId]), { code: '42501' });
    await client.query('ROLLBACK');
    await client.query('BEGIN');
    await client.query(`SELECT set_config('app.current_org_id', $1, true)`, [ORG_A]);
    await assert.rejects(client.query(`DELETE FROM case_decision_history WHERE case_id = $1`, [caseId]), { code: '42501' });
    await client.query('ROLLBACK');
  } finally {
    client.release();
  }
  assert.equal((await history(caseId)).length, 1);
});

test('the old bypasses are closed: patch, create and delete cannot skip the lifecycle', { skip }, async () => {
  const { caseId, mediaId } = await newCase();

  assert.equal(await code(() => validatePatchCase({ caseStatus: 'VERIFIED' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  assert.equal(await code(() => validatePatchCase({ retrievalEligibility: 'eligible' })), '400:LIFECYCLE_FIELD_NOT_PATCHABLE');
  // even if a caller bypassed the validator and handed the store the fields directly, the store ignores them
  await svc.patch(SUP1_CTX, caseId, { caseStatus: 'VERIFIED', retrievalEligibility: 'eligible', caseTitle: 'renamed' } as any);
  const c = await row(caseId);
  assert.equal(c.case_title, 'renamed');
  assert.equal(c.case_status, 'SUBMITTED');
  assert.equal(c.retrieval_eligibility, 'demo_only_until_expert_review');

  assert.equal(await code(() => svc.create(SUP1_CTX, { equipmentClassId: EQ, symptomText: 'x', caseStatus: 'VERIFIED' })), '400:LIFECYCLE_STATUS_NOT_SETTABLE');

  await svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'));
  assert.equal(await code(() => svc.remove(SUP1_CTX, caseId)), '409:REVOKE_REQUIRED');
  assert.equal((await row(caseId)).deleted_at, null);
});

test('concurrent decisions on the same case: exactly one wins, the other gets 409', { skip }, async () => {
  const { caseId, mediaId } = await newCase();
  const results = await Promise.all([
    code(() => svc.verify(SUP1_CTX, caseId, validateReviewDecision(evidenceOf(mediaId), 'APPROVED'))),
    code(() => svc.reject(SUP2_CTX, caseId, validateReviewDecision({ comment: 'Racing reject of the same case' }, 'REJECTED'))),
  ]);
  assert.deepEqual(results.filter((r) => r === 'NO_ERROR').length, 1, `got ${results.join(' | ')}`);
  assert.deepEqual(results.filter((r) => r === '409:INVALID_CASE_TRANSITION').length, 1, `got ${results.join(' | ')}`);
  assert.equal((await history(caseId)).length, 1);
});

test('a technician can only submit their own case', { skip }, async () => {
  const { caseId } = await newCase({ submit: false });
  const otherTech = ctx(randomUUID(), 'TECHNICIAN');
  assert.equal(await code(() => svc.submit(otherTech, caseId)), '403:FORBIDDEN');
  assert.equal((await row(caseId)).case_status, 'DRAFT');
  assert.ok(!(await code(() => svc.submit(TECH_CTX, caseId))).startsWith('4'));
});

// keep ApiError referenced for readers grepping for the error type used by `code()`
void ApiError;
