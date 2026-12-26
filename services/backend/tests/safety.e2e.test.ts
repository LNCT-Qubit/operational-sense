/**
 * WS-06 / WS-07 / WS-12: end-to-end lifecycle and Tier 3 safety over HTTP against real PostgreSQL.
 * Uses the real app factory, routers, auth middleware, services and stores (app role, RLS active).
 * Skipped unless OPSENSE_TEST_DB_URL and OPSENSE_TEST_ADMIN_DB_URL are set (see run-postgres.sh).
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import type { AddressInfo } from 'node:net';
import { Pool } from 'pg';
import { createApp } from '../src/app';
import { signJwtHs256, type Role } from '../src/middleware/auth';
import { PostgresCaseStore } from '../src/modules/cases/case.repository';
import { CaseService } from '../src/modules/cases/case.service';
import { PostgresDraftSyncStore } from '../src/modules/drafts/draft.repository';
import { TechnicianDraftService } from '../src/modules/drafts/draft.service';

const APP_URL = process.env.OPSENSE_TEST_DB_URL;
const ADMIN_URL = process.env.OPSENSE_TEST_ADMIN_DB_URL;
const skip = !APP_URL || !ADMIN_URL ? 'set OPSENSE_TEST_DB_URL and OPSENSE_TEST_ADMIN_DB_URL to run' : false;

const SECRET = 'e2e-only-secret-0123456789-abcdefghij';
const ORG = randomUUID();
const EQ = `EQ-E2E-${ORG.slice(0, 8)}`;
const TECH = randomUUID();
const SUP1 = randomUUID();
const SUP2 = randomUUID();
const CHECKLIST = { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true };
const logger = { debug() {}, info() {}, warn() {}, error() {} };
const ROLE: Record<string, Role> = { [TECH]: 'TECHNICIAN', [SUP1]: 'SUPERVISOR', [SUP2]: 'SUPERVISOR' };

let app: Pool;
let admin: Pool;
let server: import('node:http').Server;
let base = '';

async function http(user: string, method: string, path: string, body?: unknown) {
  const token = signJwtHs256({ sub: user, org: ORG, role: ROLE[user], exp: Math.floor(Date.now() / 1000) + 600 }, SECRET);
  const res = await fetch(`${base}/api/v1${path}`, {
    method,
    headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const json: any = await res.json().catch(() => null);
  return { status: res.status, code: json?.error?.code ?? json?.code, json };
}

async function newCase(riskTier: 'TIER_1' | 'TIER_3', submit = true) {
  const created = await http(TECH, 'POST', '/cases', {
    equipmentClassId: EQ, symptomText: `E2E ${randomUUID().slice(0, 8)}`, riskTier, caseStatus: 'DRAFT',
  });
  assert.equal(created.status, 201, JSON.stringify(created.json));
  const caseId: string = created.json.case.case_id;
  const media = await admin.query(
    `INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri)
     VALUES ($1, $2, 'photo', 'file:///e2e.jpg') RETURNING media_id`, [ORG, caseId]);
  if (submit) assert.equal((await http(TECH, 'POST', `/cases/${caseId}/submit`, {})).status, 200);
  return { caseId, approval: { evidence: [{ kind: 'media', id: media.rows[0].media_id }], checklist: CHECKLIST } };
}

const caseRow = async (id: string) => (await admin.query('SELECT * FROM operational_case WHERE case_id = $1', [id])).rows[0];
const actions = async (id: string) =>
  (await admin.query(`SELECT action, actor FROM audit_log WHERE entity_id = $1 ORDER BY created_at, audit_id`, [id])).rows;

test.before(async () => {
  if (skip) return;
  app = new Pool({ connectionString: APP_URL });
  admin = new Pool({ connectionString: ADMIN_URL });
  await admin.query(`INSERT INTO organization (organization_id, name) VALUES ($1, $2)`, [ORG, `E2E ${ORG}`]);
  await admin.query(
    `INSERT INTO equipment_class (equipment_class_id, class_name) VALUES ($1, $1)`, [EQ]);
  for (const [id, role] of Object.entries(ROLE)) {
    await admin.query(
      `INSERT INTO app_user (user_id, organization_id, email, password_hash, role, full_name, is_active)
       VALUES ($1, $2, $3, 'x', $4, 'E2E user', TRUE)`, [id, ORG, `${id}@e2e.test`, role]);
  }
  const cases = { service: new CaseService(new PostgresCaseStore(app), null, logger) };
  const drafts = {
    service: new TechnicianDraftService(new PostgresDraftSyncStore(app), {
      save: async () => '', open: async () => { throw new Error('unused'); }, remove: async () => {},
    } as any, logger, null as any),
  };
  server = createApp({
    config: { jwtSecret: SECRET, maxUploadBytes: 1024, allowedMimeTypes: [] as any },
    service: {} as any, logger, cases, drafts, ping: async () => {},
  }).listen(0);
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.after(async () => {
  if (skip) return;
  server.close();
  await Promise.all([app.end(), admin.end()]);
});

test('E2E: submit, reject, reopen, resubmit, Tier 3 dual approval, revoke, with full audit trail', { skip }, async () => {
  const { caseId, approval } = await newCase('TIER_3');
  assert.equal((await http(TECH, 'POST', `/cases/${caseId}/verify`, approval)).status, 403);
  assert.equal((await http(SUP1, 'POST', `/cases/${caseId}/reject`, { comment: 'Bearing reading is missing' })).status, 200);
  assert.equal((await http(TECH, 'POST', `/cases/${caseId}/reopen`, {})).status, 200);
  assert.equal((await http(TECH, 'POST', `/cases/${caseId}/resubmit`, {})).status, 200);

  assert.equal((await http(SUP1, 'POST', `/cases/${caseId}/verify`, approval)).status, 200);
  let row = await caseRow(caseId);
  assert.deepEqual([row.case_status, Number(row.approval_count), row.retrieval_eligibility], ['SUBMITTED', 1, 'excluded']);
  assert.equal((await http(SUP1, 'POST', `/cases/${caseId}/verify`, approval)).code, 'ALREADY_APPROVED_BY_REVIEWER');
  assert.equal((await http(SUP2, 'POST', `/cases/${caseId}/verify`, approval)).status, 200);
  row = await caseRow(caseId);
  assert.deepEqual([row.case_status, Number(row.approval_count), row.retrieval_eligibility], ['VERIFIED', 2, 'eligible']);

  assert.equal((await http(TECH, 'POST', `/cases/${caseId}/revoke`, { comment: 'Technician may not revoke' })).status, 403);
  assert.equal((await http(SUP1, 'POST', `/cases/${caseId}/revoke`, {})).status, 400);
  assert.equal((await http(SUP1, 'POST', `/cases/${caseId}/revoke`, { comment: 'Procedure found to be unsafe' })).status, 200);
  row = await caseRow(caseId);
  assert.deepEqual([row.case_status, row.retrieval_eligibility], ['REVOKED', 'excluded']);

  const log = (await actions(caseId)).map((a) => a.action);
  for (const action of ['CASE_CREATED', 'CASE_SUBMITTED', 'CASE_REJECTED', 'CASE_REOPENED', 'CASE_RESUBMITTED',
    'CASE_APPROVAL_RECORDED', 'CASE_VERIFIED', 'CASE_REVOKED']) {
    assert.ok(log.includes(action), `audit log is missing ${action}: ${log.join(', ')}`);
  }
  await assert.rejects(app.query('DELETE FROM audit_log'), /permission denied|append-only/i);
  await assert.rejects(app.query(`UPDATE audit_log SET actor = 'x'`), /permission denied|append-only/i);
});

test('WS-07: content cannot change between the first and second Tier 3 approval', { skip }, async () => {
  const { caseId, approval } = await newCase('TIER_3');
  assert.equal((await http(SUP1, 'POST', `/cases/${caseId}/verify`, approval)).status, 200);
  const patch = await http(SUP2, 'PATCH', `/cases/${caseId}`, { correctiveActionText: 'Bypass the guard interlock' });
  assert.equal(patch.code, 'CONTENT_LOCKED_PENDING_SECOND_APPROVAL', JSON.stringify(patch.json));
  assert.equal((await caseRow(caseId)).corrective_action_text, null);
});

const step = (approver: string | null, extra: Record<string, unknown> = {}) => ({
  step_order: 1, tier: 3, recommended_check: 'Open motor terminal box', procedure_text: 'Isolate, then open.',
  supervisor_preapproved_by: approver, technician_result: 'NORMAL', ...extra,
});

test('WS-07: naming a supervisor in the request body is not an approval', { skip }, async () => {
  const { caseId } = await newCase('TIER_3', false);
  const res = await http(TECH, 'POST', `/cases/${caseId}/troubleshoot/steps`, step(SUP1));
  assert.equal(res.status, 403, JSON.stringify(res.json));
});

test('WS-07: a recorded supervisor approval allows exactly that step, once', { skip }, async () => {
  const { caseId } = await newCase('TIER_3', false);
  const steps = `/cases/${caseId}/troubleshoot/steps`;
  const approvals = `/cases/${caseId}/troubleshoot/approvals`;
  const body = { step_order: 1, recommended_check: 'Open motor terminal box', procedure_text: 'Isolate, then open.' };
  assert.equal((await http(TECH, 'POST', approvals, body)).status, 403);
  assert.equal((await http(SUP1, 'POST', approvals, body)).status, 201);
  assert.equal((await http(TECH, 'POST', steps, step(SUP2))).status, 403);
  assert.equal((await http(TECH, 'POST', steps, step(SUP1, { procedure_text: 'Open while energised.' }))).status, 403);
  assert.equal((await http(TECH, 'POST', steps, step(SUP1))).status, 201);
  assert.equal((await http(TECH, 'POST', steps, step(SUP1))).status, 403);
  assert.ok((await actions(caseId)).some((a) => a.action === 'TIER3_STEP_APPROVED' && a.actor === SUP1));
});

test('WS-07: a known Tier 3 check cannot be logged as Tier 1', { skip }, async () => {
  const source = await newCase('TIER_1');
  await admin.query(
    `INSERT INTO troubleshooting_step (case_id, step_number, tier, check_measurement, supervisor_approval_required)
     VALUES ($1, 1, 3, 'Open gearbox cover', TRUE)`, [source.caseId]);
  assert.equal((await http(SUP1, 'POST', `/cases/${source.caseId}/verify`, source.approval)).status, 200);

  const { caseId } = await newCase('TIER_1', false);
  const res = await http(TECH, 'POST', `/cases/${caseId}/troubleshoot/steps`,
    step(null, { tier: 1, recommended_check: '  open GEARBOX cover ' }));
  assert.equal(res.code, 'TIER3_SUPERVISOR_APPROVAL_REQUIRED', JSON.stringify(res.json));
});
