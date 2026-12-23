import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { createApp } from '../src/app';
import { loadConfig } from '../src/config/env';
import type { PoolLike } from '../src/database/tenant';
import { ApiError } from '../src/http/errors';
import type { Logger } from '../src/http/logger';
import { signJwtHs256, type AuthContext } from '../src/middleware/auth';
import { PostgresCaseStore } from '../src/modules/cases/case.repository';
import { CaseService } from '../src/modules/cases/case.service';
import type { CaseStore } from '../src/modules/cases/case.types';
import { PostgresDraftSyncStore } from '../src/modules/drafts/draft.repository';
import { TechnicianDraftService } from '../src/modules/drafts/draft.service';
import { validateDecision } from '../src/modules/drafts/draft.validation';
import type { AttachmentStorage } from '../src/modules/drafts/attachment-storage';
import type { DraftSyncStore } from '../src/modules/drafts/draft.types';
import { RetrievalUnavailableError, type RetrievalClient } from '../src/modules/search/retrieval.client';
import { PostgresSearchStore } from '../src/modules/search/search.repository';
import { computeEvidenceStrength, SearchService } from '../src/modules/search/search.service';
import { SIMILARITY_DISCLAIMER, type SearchCaseRecord, type SearchStore } from '../src/modules/search/search.types';

const ORG_ID = '54a0e68e-0d64-4529-a52b-77b413cff590';
const TECH_ID = '11111111-1111-4111-8111-111111111111';
const SUP_ID = '22222222-2222-4222-8222-222222222222';
const ENG_ID = '99999999-9999-4999-8999-999999999999';
const CASE_ID = '33333333-3333-4333-8333-333333333333';
const DRAFT_ID = '44444444-4444-4444-8444-444444444444';
const ATT_ID = '77777777-7777-4777-8777-777777777777';
const REC_ID = '88888888-8888-4888-8888-888888888888';
const JWT_SECRET = 'test-secret-key-at-least-thirty-two-chars-long';

const TECH_CTX: AuthContext = { userId: TECH_ID, organizationId: ORG_ID, role: 'TECHNICIAN' };
const SUP_CTX: AuthContext = { userId: SUP_ID, organizationId: ORG_ID, role: 'SUPERVISOR' };
const ENG_CTX: AuthContext = { userId: ENG_ID, organizationId: ORG_ID, role: 'RELIABILITY_ENGINEER' };

const noopLogger: Logger = {
  debug() {},
  info() {},
  warn() {},
  error() {},
};

function makeFakePool(handler: (sql: string, values?: unknown[]) => { rows: any[]; rowCount?: number }): {
  pool: PoolLike;
  queries: Array<{ sql: string; values?: unknown[] }>;
} {
  const queries: Array<{ sql: string; values?: unknown[] }> = [];
  const pool: PoolLike = {
    async connect() {
      return {
        async query(sql: string, values?: unknown[]) {
          queries.push({ sql, values });
          if (/^(BEGIN|COMMIT|ROLLBACK|SELECT set_config)/i.test(sql.trim())) {
            return { rows: [], rowCount: 0 };
          }
          const res = handler(sql, values);
          return { rows: res.rows, rowCount: res.rowCount ?? res.rows.length };
        },
        release() {},
      };
    },
  };
  return { pool, queries };
}

function makeCaseRecord(overrides: Partial<SearchCaseRecord> = {}): SearchCaseRecord {
  return {
    case_id: CASE_ID,
    case_reference: 'CASE-PUMP-001',
    case_title: 'Centrifugal pump bearing overheating',
    equipment_class_id: 'EQ-PUMP',
    subsystem_id: 1,
    subsystem_name: 'Bearing Assembly',
    model_designation: 'Kirloskar DB-100',
    component_name: 'Drive-end bearing',
    symptom_text: 'Bearing housing overheating and vibrating',
    operating_status: 'Continuous duty',
    primary_suspected_cause: 'Lubrication starvation',
    confirmed_cause: 'Lubrication starvation',
    corrective_action_text: 'Replenished grease and checked shaft alignment',
    required_spares_text: 'SKF 6308 bearing',
    observed_outcome: 'RESOLVED',
    confirmed_count: 16,
    rejected_count: 2,
    collision_cluster_id: null,
    source_reliability: 'B',
    updated_at: '2026-12-01T10:00:00.000Z',
    ...overrides,
  };
}

// ---------------------------------------------------------------------------
// 1. SearchService: Stage 1 filtering, Disclaimer, Evidence Strength, FTS fallback, Quarantine SQL
// ---------------------------------------------------------------------------
test('computeEvidenceStrength classifies Strong, Moderate, Limited, and No evidence buckets', () => {
  assert.equal(computeEvidenceStrength(15, 3), 'Strong');   // 15 / 18 = 83.3%
  assert.equal(computeEvidenceStrength(15, 5), 'Moderate'); // 15 / 20 = 75.0% (<80%, >=70% & >=7)
  assert.equal(computeEvidenceStrength(7, 3), 'Moderate');  // 7 / 10 = 70.0%
  assert.equal(computeEvidenceStrength(6, 0), 'Limited');   // >=1
  assert.equal(computeEvidenceStrength(1, 9), 'Limited');
  assert.equal(computeEvidenceStrength(0, 0), 'No evidence');
});

test('SearchService enforces Stage 1 filters, Similarity != Diagnosis disclaimer, and no probability %', async () => {
  let receivedReq: any = null;
  const mockRetrieval: RetrievalClient = {
    async searchSimilar(req) {
      receivedReq = req;
      return { matches: [{ case_id: CASE_ID, similarity_score: 0.91 }], relaxed: false };
    },
    async embedCase() { return { indexed: true }; },
    async suggestNextCheck() { return null; },
  };

  let auditedAction = '';
  const store: SearchStore = {
    async findVerifiedCasesByIds(orgId, ids, filter) {
      assert.equal(orgId, ORG_ID);
      assert.deepEqual(ids, [CASE_ID]);
      assert.equal(filter.equipmentClassId, 'EQ-PUMP');
      assert.equal(filter.subsystemId, 1);
      return [makeCaseRecord()];
    },
    async searchVerifiedFts() { return []; },
    async logRetrievalAudit(_org, _actor, _caseId, details) {
      auditedAction = String(details.evidence_strength);
    },
  };

  const svc = new SearchService(store, mockRetrieval, noopLogger);
  const res = await svc.searchSimilar(TECH_CTX, {
    case_id: CASE_ID,
    equipment_class_id: 'EQ-PUMP',
    subsystem_id: 1,
    symptom: 'Bearing housing overheating',
    operating_condition: null,
    observation: null,
    measurements: null,
    top_k: 3,
    mode: 'hybrid',
  });

  assert.equal(receivedReq.organization_id, ORG_ID);
  assert.equal(receivedReq.equipment_class_id, 'EQ-PUMP');
  assert.equal(receivedReq.subsystem_id, 1);
  assert.equal(res.disclaimer, SIMILARITY_DISCLAIMER);
  assert.equal(res.disclaimer.includes('Similarity ≠ Diagnosis'), true);
  assert.equal(res.evidence_strength, 'Strong');
  assert.equal(res.no_evidence, false);
  assert.equal(res.fallback_used, false);
  assert.equal(res.matches.length, 1);
  assert.equal('probability' in (res.matches[0] as any), false);
  assert.equal(auditedAction, 'Strong');
});

test('SearchService falls back to FTS cleanly when Python retrieval is unavailable', async () => {
  const failingRetrieval: RetrievalClient = {
    async searchSimilar() { throw new RetrievalUnavailableError('offline'); },
    async embedCase() { return { indexed: false }; },
    async suggestNextCheck() { return null; },
  };

  const store: SearchStore = {
    async findVerifiedCasesByIds() { return []; },
    async searchVerifiedFts(_org, filter) {
      if (filter.subsystemId === 99) return []; // trigger Stage 1 subsystem relaxation
      return [
        makeCaseRecord({ confirmed_count: 8, rejected_count: 2, primary_suspected_cause: 'Cause A' }),
        makeCaseRecord({ case_id: '55555555-5555-4555-8555-555555555555', confirmed_count: 2, rejected_count: 0, confirmed_cause: 'Cause B' }),
      ];
    },
    async logRetrievalAudit() {},
  };

  const svc = new SearchService(store, failingRetrieval, noopLogger);
  const res = await svc.searchCases(TECH_CTX, {
    q: 'garam bearing',
    equipment_class_id: 'EQ-PUMP',
    subsystem_id: 99,
    mode: 'hybrid',
    limit: 5,
  });

  assert.equal(res.fallback_used, true);
  assert.equal(res.stage1_filter_applied.relaxed, true);
  assert.equal(res.collision_detected, true);
  assert.equal(res.evidence_strength, 'Moderate');
  assert.equal(res.matches[0].stage1_match, 'relaxed');
});

test('PostgresSearchStore queries strictly enforce deleted_at IS NULL, VERIFIED, and eligible quarantine filter', async () => {
  const { pool, queries } = makeFakePool(() => ({ rows: [] }));
  const store = new PostgresSearchStore(pool);

  await store.findVerifiedCasesByIds(ORG_ID, [CASE_ID], { equipmentClassId: 'EQ-PUMP', subsystemId: 1 });
  await store.searchVerifiedFts(ORG_ID, { equipmentClassId: 'EQ-PUMP', subsystemId: null, query: 'vibration', limit: 5 });

  const sqlTexts = queries.map((q) => q.sql).filter((s) => s.includes('FROM operational_case'));
  assert.equal(sqlTexts.length, 2);
  for (const sql of sqlTexts) {
    assert.match(sql, /deleted_at IS NULL/i);
    assert.match(sql, /case_status = 'VERIFIED'/i);
    assert.match(sql, /retrieval_eligibility = 'eligible'/i);
    assert.match(sql, /em\.model_designation/i);
    assert.match(sql, /LEFT JOIN equipment_model em/i);
  }
  const ftsSql = queries.find((q) => q.sql.includes('search_tsv'))?.sql ?? '';
  assert.match(ftsSql, /c\.search_tsv @@ plainto_tsquery\('simple'/i);
  assert.doesNotMatch(ftsSql, /\bILIKE\b/i);
  assert.equal(queries.some((q) => q.sql.includes("set_config('app.current_org_id'")), true);
});

// ---------------------------------------------------------------------------
// 2. Draft anti-rubber-stamp validation, repeat decision 409, non-fatal embed
// ---------------------------------------------------------------------------
test('validateDecision enforces anti-rubber-stamp checklist on APPROVED and >=10-char comment on REJECTED', () => {
  assert.throws(
    () => validateDecision({ decision: 'APPROVED' }),
    (err: unknown) => err instanceof ApiError && err.status === 400 && err.code === 'INCOMPLETE_VERIFICATION_CHECKLIST',
  );

  assert.throws(
    () => validateDecision({
      decision: 'APPROVED',
      verification_checklist: { audio_transcript_reviewed: true, outcome_validated: false, safety_tier_checked: true },
    }),
    (err: unknown) => err instanceof ApiError && err.status === 400 && err.code === 'INCOMPLETE_VERIFICATION_CHECKLIST',
  );

  assert.throws(
    () => validateDecision({ decision: 'REJECTED', comment: 'too short' }),
    (err: unknown) => err instanceof ApiError && err.status === 400 && err.code === 'REJECTION_REASON_REQUIRED',
  );

  const okApprove = validateDecision({
    decision: 'APPROVED',
    risk_tier: 'TIER_3',
    evidence: [`rec_${REC_ID}`, `att_${ATT_ID}`],
    verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
    review_duration_ms: 4200,
  });
  assert.equal(okApprove.decision, 'APPROVED');
  assert.equal(okApprove.risk_tier, 'TIER_3');
  assert.equal(okApprove.review_duration_ms, 4200);
  assert.deepEqual(okApprove.evidence?.map((e) => [e.kind, e.id]), [
    ['recording', REC_ID],
    ['attachment', ATT_ID],
  ]);

  assert.throws(
    () => validateDecision({
      decision: 'APPROVED',
      evidence: [`badprefix_${REC_ID}`],
      verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
    }),
    (err: unknown) => err instanceof ApiError && err.status === 400 && err.code === 'VALIDATION_ERROR',
  );
});

test('PostgresDraftSyncStore throws 409 DRAFT_ALREADY_DECIDED on repeat decision and service handles offline embedder', async () => {
  const { pool } = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('SELECT draft_id, case_id, status')) {
      return { rows: [{ draft_id: DRAFT_ID, status: 'APPROVED' }] };
    }
    return { rows: [] };
  });
  const repo = new PostgresDraftSyncStore(pool);

  await assert.rejects(
    () =>
      repo.decideDraft(ORG_ID, SUP_ID, DRAFT_ID, {
        decision: 'APPROVED',
        comment: null,
        verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
      }),
    (err: unknown) => err instanceof ApiError && err.status === 409 && err.code === 'DRAFT_ALREADY_DECIDED',
  );

  const mockStore = {
    async decideDraft() {
      return {
        detail: { draft: { draft_id: DRAFT_ID, status: 'APPROVED' } as any, recording: null, transcription: null, extraction_draft: null, attachments: [] },
        promotedCaseId: CASE_ID,
        nextPendingDraftId: null,
      };
    },
  } as unknown as DraftSyncStore;
  const failingEmbedder: RetrievalClient = {
    async searchSimilar() { return { matches: [] }; },
    async embedCase() { throw new RetrievalUnavailableError('retrieval down'); },
    async suggestNextCheck() { return null; },
  };
  const svc = new TechnicianDraftService(mockStore, {} as AttachmentStorage, noopLogger, failingEmbedder);
  const out = await svc.decide(SUP_CTX, DRAFT_ID, {
    decision: 'APPROVED',
    comment: null,
    verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
  });
  assert.equal(out.indexed_for_retrieval, false);
  assert.equal(out.next_pending_draft_id, null);
});

// ---------------------------------------------------------------------------
// 3. CaseService Tier 3 safety gate & resolve keeps case quarantined (SUBMITTED)
// ---------------------------------------------------------------------------
test('CaseService blocks Tier 3 step without explicit supervisor approval or self-preapproval (403) and resolve locks DRAFT -> SUBMITTED (excluded)', async () => {
  const fakeCaseRow = {
    case_id: CASE_ID,
    case_reference: 'CASE-001',
    organization_id: ORG_ID,
    created_by: TECH_ID,
    client_capture_id: null,
    equipment_class_id: 'EQ-PUMP',
    subsystem_id: 1,
    subsystem_source_label: null,
    component_name: null,
    equipment_model_id: null,
    asset_id: null,
    plant_facility: null,
    production_line: null,
    case_title: null,
    symptom_category: null,
    symptom_text: 'Loud bearing noise',
    symptom_structured: null,
    operating_status: null,
    symptom_frequency: null,
    severity_proposed: null,
    primary_suspected_cause: null,
    alternative_causes: null,
    confirmed_cause: null,
    root_cause_confirmation: null,
    failure_mechanism: null,
    failure_effect: null,
    differential_diagnosis: null,
    corrective_action_text: null,
    required_spares_text: null,
    post_repair_verification: null,
    acceptance_criteria: null,
    recurrence_prevention: null,
    early_warning: null,
    case_origin: 'field_capture',
    evidence_type: null,
    source_reliability: null,
    is_synthetic: false,
    model_is_illustrative: false,
    needs_depth_expansion: false,
    risk_tier: 'TIER_1',
    required_approvals: 1,
    approval_count: 0,
    review_cycle: 1,
    case_status: 'DRAFT',
    retrieval_eligibility: 'excluded',
    verification_duration_seconds: null,
    deleted_at: null,
    created_at: '2026-12-01T00:00:00.000Z',
    updated_at: '2026-12-01T00:00:00.000Z',
  } as any;

  let currentStatus = 'DRAFT';
  const { pool, queries } = makeFakePool((sql) => {
    if (sql.includes('FROM operational_case') && sql.includes('WHERE organization_id = $1 AND case_id = $2')) {
      return { rows: [{ ...fakeCaseRow, case_status: currentStatus }] };
    }
    if (sql.startsWith('UPDATE operational_case')) {
      return {
        rows: [{
          ...fakeCaseRow,
          case_status: 'SUBMITTED',
          retrieval_eligibility: 'excluded',
          observed_outcome: 'RESOLVED',
        }],
      };
    }
    return { rows: [] };
  });

  const store = new PostgresCaseStore(pool);
  const svc = new CaseService(store, null);

  // Technician without supervisor_preapproved_by -> 403
  await assert.rejects(
    () =>
      svc.logGuidedStep(TECH_CTX, CASE_ID, {
        step_order: 1,
        tier: 3,
        recommended_check: 'Disassemble bearing housing',
        procedure_text: 'Isolate motor and open bearing end cover.',
        cited_case_ids: [],
        differentiates_between: [],
        supervisor_preapproved_by: null,
        technician_result: 'ABNORMAL',
        measurement_json: {},
        technician_notes: null,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 403 && err.code === 'TIER3_SUPERVISOR_APPROVAL_REQUIRED',
  );

  // Supervisor omitting preapproval cannot silently self-preapprove -> 403
  await assert.rejects(
    () =>
      svc.logGuidedStep(SUP_CTX, CASE_ID, {
        step_order: 1,
        tier: 3,
        recommended_check: 'Disassemble bearing housing',
        procedure_text: 'Isolate motor and open bearing end cover.',
        cited_case_ids: [],
        differentiates_between: [],
        supervisor_preapproved_by: null,
        technician_result: 'ABNORMAL',
        measurement_json: {},
        technician_notes: null,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 403 && err.code === 'TIER3_SUPERVISOR_APPROVAL_REQUIRED',
  );

  // Supervisor explicitly supplying their own userId -> 403 SELF_APPROVAL_PROHIBITED
  await assert.rejects(
    () =>
      svc.logGuidedStep(SUP_CTX, CASE_ID, {
        step_order: 1,
        tier: 3,
        recommended_check: 'Disassemble bearing housing',
        procedure_text: 'Isolate motor and open bearing end cover.',
        cited_case_ids: [],
        differentiates_between: [],
        supervisor_preapproved_by: SUP_ID,
        technician_result: 'ABNORMAL',
        measurement_json: {},
        technician_notes: null,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 403 && err.code === 'SELF_APPROVAL_PROHIBITED',
  );

  // Another technician cannot resolve someone else's DRAFT case -> 403
  await assert.rejects(
    () =>
      svc.resolveCase(SUP_CTX, CASE_ID, {
        confirmed_root_cause: 'Dry inner bearing race',
        repair_action_taken: 'Cleaned housing and lubricated bearing',
        outcome: 'RESOLVED',
        verification_photo_url: null,
        post_repair_notes: null,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 403,
  );

  // Cannot resolve a VERIFIED or REJECTED case -> 409
  currentStatus = 'VERIFIED';
  await assert.rejects(
    () =>
      svc.resolveCase(TECH_CTX, CASE_ID, {
        confirmed_root_cause: 'Dry inner bearing race',
        repair_action_taken: 'Cleaned housing and lubricated bearing',
        outcome: 'RESOLVED',
        verification_photo_url: null,
        post_repair_notes: null,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 409 && err.code === 'INVALID_CASE_TRANSITION',
  );

  currentStatus = 'DRAFT';
  const nextCheck = await svc.proposeNextCheck(TECH_CTX, CASE_ID);
  assert.equal(nextCheck.safety_banner, 'Diagnosis is not confirmed — perform one check at a time.');

  const resolved = await svc.resolveCase(TECH_CTX, CASE_ID, {
    confirmed_root_cause: 'Dry inner bearing race',
    repair_action_taken: 'Cleaned housing and lubricated bearing',
    outcome: 'RESOLVED',
    verification_photo_url: null,
    post_repair_notes: 'Temp normalized',
  });

  assert.equal(resolved.case_status, 'SUBMITTED');
  assert.equal(resolved.retrieval_eligibility, 'excluded');
  const updateSql = queries.find((q) => q.sql.startsWith('UPDATE operational_case'))?.sql ?? '';
  assert.match(updateSql, /case_status = 'SUBMITTED'/);
  assert.match(updateSql, /retrieval_eligibility = 'excluded'/);
  assert.match(updateSql, /case_status = 'DRAFT'/);
});

// ---------------------------------------------------------------------------
// 4. Express RBAC checks: TECHNICIAN gets 403 on supervisor/dashboard & draft decision
// ---------------------------------------------------------------------------
test('CORS preflight bypasses auth and protected API routes enforce role permissions', async () => {
  const allowedOrigin = 'https://frontend.example.test';
  const fakeCaseStore = {
    async getSupervisorDashboard() {
      return {
        kpis: { pending_review: 1, approved_cases: 2, rejected_drafts: 0, verified_this_shift: 1 },
        urgent_pending: [],
        recent_activity: [],
      };
    },
    async getReviewQueue() {
      return { items: [], total: 0, count: 0, limit: 20, offset: 0 };
    },
    async reopenCase() {
      return {
        case: { case_id: CASE_ID, case_status: 'DRAFT', review_cycle: 2, approval_count: 0 } as any,
        from_status: 'REJECTED',
        previous_review_cycle: 1,
        review_cycle: 2,
        caseId: CASE_ID,
        status: 'DRAFT',
        approval_count: 0,
        required_approvals: 1,
      };
    },
  } as unknown as CaseStore;

  const fakeDraftStore = {
    async decideDraft() {
      return {
        detail: {
          draft: {
            draft_id: DRAFT_ID,
            organization_id: ORG_ID,
            client_draft_id: DRAFT_ID,
            created_by: TECH_ID,
            recording_id: null,
            extraction_draft_id: null,
            case_id: CASE_ID,
            capture_mode: 'voice',
            equipment: 'Centrifugal Pump',
            subsystem: 'Bearing Assembly',
            symptom: 'Overheating',
            observation: 'Temp high',
            probable_cause: 'Dry bearing',
            action_taken: 'Greased',
            parts_used: '',
            safety_notes: '',
            duration_ms: 4000,
            recorded_at: null,
            client_created_at: null,
            client_updated_at: null,
            status: 'APPROVED',
            reviewed_by: SUP_ID,
            reviewed_at: '2026-12-01T12:00:00.000Z',
            review_comment: null,
            deleted_at: null,
            created_at: '2026-12-01T10:00:00.000Z',
            updated_at: '2026-12-01T12:00:00.000Z',
          },
          recording: null,
          transcription: null,
          extraction_draft: null,
          attachments: [],
        },
        promotedCaseId: CASE_ID,
        nextPendingDraftId: null,
      };
    },
  } as unknown as DraftSyncStore;

  const app = createApp({
    config: {
      jwtSecret: JWT_SECRET,
      maxUploadBytes: 1024 * 1024,
      allowedMimeTypes: new Set(['audio/wav']),
    },
    corsAllowedOrigins: [allowedOrigin],
    service: {} as any,
    logger: noopLogger,
    cases: { service: new CaseService(fakeCaseStore, null) },
    drafts: { service: new TechnicianDraftService(fakeDraftStore, {} as AttachmentStorage, noopLogger, null) },
    ping: async () => {},
  });

  const server = http.createServer(app);
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', () => resolve()));
  const addr = server.address() as { port: number };
  const baseUrl = `http://127.0.0.1:${addr.port}`;

  const now = Math.floor(Date.now() / 1000);
  const techToken = signJwtHs256({ sub: TECH_ID, org: ORG_ID, role: 'TECHNICIAN', exp: now + 3600 }, JWT_SECRET);
  const supToken = signJwtHs256({ sub: SUP_ID, org: ORG_ID, role: 'SUPERVISOR', exp: now + 3600 }, JWT_SECRET);

  try {
    const preflight = await fetch(`${baseUrl}/api/v1/supervisor/dashboard`, {
      method: 'OPTIONS',
      headers: {
        Origin: allowedOrigin,
        'Access-Control-Request-Method': 'GET',
        'Access-Control-Request-Headers': 'authorization',
      },
    });
    assert.equal(preflight.status, 204);
    assert.equal(preflight.headers.get('access-control-allow-origin'), allowedOrigin);
    assert.match(preflight.headers.get('access-control-allow-headers') ?? '', /\bauthorization\b/i);

    const dashTech = await fetch(`${baseUrl}/api/v1/supervisor/dashboard`, {
      headers: { Authorization: `Bearer ${techToken}`, Origin: allowedOrigin },
    });
    assert.equal(dashTech.status, 403);
    assert.equal(dashTech.headers.get('access-control-allow-origin'), allowedOrigin);

    const decideTech = await fetch(`${baseUrl}/api/v1/drafts/${DRAFT_ID}/decision`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${techToken}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        decision: 'APPROVED',
        verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
      }),
    });
    assert.equal(decideTech.status, 403);

    const dashSup = await fetch(`${baseUrl}/api/v1/supervisor/dashboard`, {
      headers: { Authorization: `Bearer ${supToken}`, Origin: 'https://other.example.test' },
    });
    assert.equal(dashSup.status, 200);
    assert.equal(dashSup.headers.get('access-control-allow-origin'), null);
    const dashJson = (await dashSup.json()) as any;
    assert.equal(dashJson.kpis.pending_review, 1);

    // /review-queue must be registered before /:id so Express does not treat "review-queue" as a UUID.
    const queueTech = await fetch(`${baseUrl}/api/v1/cases/review-queue`, {
      headers: { Authorization: `Bearer ${techToken}` },
    });
    assert.equal(queueTech.status, 403);
    const queueSup = await fetch(`${baseUrl}/api/v1/cases/review-queue`, {
      headers: { Authorization: `Bearer ${supToken}` },
    });
    assert.equal(queueSup.status, 200);
    const queueJson = (await queueSup.json()) as any;
    assert.equal(queueJson.total, 0);

    // /reopen route is mounted on /api/v1/cases/:id/reopen.
    const reopenRes = await fetch(`${baseUrl}/api/v1/cases/${CASE_ID}/reopen`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${techToken}`, 'Content-Type': 'application/json' },
      body: '{}',
    });
    assert.equal(reopenRes.status, 200);
    const reopenJson = (await reopenRes.json()) as any;
    assert.equal(reopenJson.status, 'DRAFT');
    assert.equal(reopenJson.review_cycle, 2);

    const decideSup = await fetch(`${baseUrl}/api/v1/drafts/${DRAFT_ID}/decision`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${supToken}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        decision: 'APPROVED',
        verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
      }),
    });
    assert.equal(decideSup.status, 200);
    const decideJson = (await decideSup.json()) as any;
    assert.equal(decideJson.draft.status, 'APPROVED');
    assert.equal(decideJson.indexed_for_retrieval, false);
  } finally {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

// ---------------------------------------------------------------------------
// 5. Merged 015-018 alignment: 10 MiB cap, softDeleteCase, decideDraft approval_count & self-approval
// ---------------------------------------------------------------------------
test('loadConfig defaults MAX_UPLOAD_BYTES to 10 MiB (10485760) matching DB constraints', () => {
  const cfg = loadConfig({ DATABASE_URL: 'postgresql://opsense_app:pw@127.0.0.1:5432/opsense', JWT_SECRET: JWT_SECRET });
  assert.equal(cfg.maxUploadBytes, 10 * 1024 * 1024);
});

test('PostgresCaseStore softDeleteCase avoids illegal DRAFT -> REVOKED transition and reopenCase bumps cycle on REJECTED', async () => {
  const { pool, queries } = makeFakePool((sql) => {
    if (sql.includes('RETURNING case_id')) return { rows: [{ case_id: CASE_ID }] };
    if (sql.includes('FROM operational_case') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          case_status: 'REJECTED',
          risk_tier: 'TIER_3',
          required_approvals: 2,
          approval_count: 1,
          review_cycle: 1,
          created_by: TECH_ID,
          equipment_class_id: 'EQ-PUMP',
          subsystem_id: null,
          revoked_at: null,
        }],
      };
    }
    if (sql.startsWith('UPDATE operational_case')) {
      return {
        rows: [{
          case_id: CASE_ID,
          case_reference: 'CASE-001',
          organization_id: ORG_ID,
          equipment_class_id: 'EQ-PUMP',
          symptom_text: 'Seal leak',
          case_status: 'DRAFT',
          risk_tier: 'TIER_3',
          required_approvals: 2,
          approval_count: 0,
          review_cycle: 2,
          retrieval_eligibility: 'excluded',
          confirmed_count: 0,
          rejected_count: 1,
          is_synthetic: false,
          model_is_illustrative: false,
          needs_depth_expansion: false,
          created_at: '2026-12-01T00:00:00.000Z',
          updated_at: '2026-12-01T00:00:00.000Z',
        }],
      };
    }
    return { rows: [] };
  });
  const store = new PostgresCaseStore(pool);

  const deleted = await store.softDeleteCase(ORG_ID, TECH_ID, CASE_ID);
  assert.equal(deleted, true);
  const delSql = queries.find((q) => q.sql.includes('deleted_at = NOW()'))?.sql ?? '';
  assert.match(delSql, /CASE WHEN case_status = 'VERIFIED' THEN 'REVOKED' ELSE case_status END/i);

  const reopened = await store.reopenCase(ORG_ID, TECH_ID, 'TECHNICIAN', CASE_ID);
  assert.equal(reopened?.status, 'DRAFT');
  assert.equal(reopened?.previous_review_cycle, 1);
  assert.equal(reopened?.review_cycle, 2);
  assert.equal(reopened?.approval_count, 0);
  const reopenSql = queries.find((q) => q.sql.includes("SET case_status = 'DRAFT'"))?.sql ?? '';
  assert.match(reopenSql, /review_cycle = review_cycle \+ 1/i);
  assert.match(reopenSql, /approval_count = 0/i);
  assert.match(reopenSql, /AND case_status = 'REJECTED'/i);
  assert.match(reopenSql, /AND review_cycle = \$3/i);
});

test('TechnicianDraftService.decide preserves RELIABILITY_ENGINEER role (never demotes to SUPERVISOR)', async () => {
  let seenRole = '';
  const mockStore = {
    async decideDraft(_org: string, _reviewerId: string, _draftId: string, _input: unknown, role?: string) {
      seenRole = role ?? '';
      return {
        detail: {
          draft: { draft_id: DRAFT_ID, status: 'APPROVED' } as any,
          recording: null,
          transcription: null,
          extraction_draft: null,
          attachments: [],
        },
        promotedCaseId: CASE_ID,
        nextPendingDraftId: null,
        caseStatus: 'VERIFIED',
        approvalCount: 1,
        requiredApprovals: 1,
        reviewCycle: 1,
        pendingSecondApproval: false,
      };
    },
  } as unknown as DraftSyncStore;
  const svc = new TechnicianDraftService(mockStore, {} as AttachmentStorage, noopLogger, null);
  await svc.decide(ENG_CTX, DRAFT_ID, {
    decision: 'APPROVED',
    comment: 'Verified by engineer',
    verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
  });
  assert.equal(seenRole, 'RELIABILITY_ENGINEER');
});

test('PostgresDraftSyncStore decideDraft closes Tier 3, evidence, equipment, duplicate-approver, and VERIFIED-reject bypasses', async () => {
  const CHECKLIST = { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true };

  // 1. Self-approval blocked
  const selfPool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('FOR UPDATE')) {
      return { rows: [{ draft_id: DRAFT_ID, case_id: null, status: 'PENDING_REVIEW', created_by: TECH_ID }] };
    }
    return { rows: [] };
  });
  await assert.rejects(
    () =>
      new PostgresDraftSyncStore(selfPool.pool).decideDraft(ORG_ID, TECH_ID, DRAFT_ID, {
        decision: 'APPROVED',
        comment: null,
        verification_checklist: CHECKLIST,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 403 && err.code === 'SELF_APPROVAL_PROHIBITED',
  );

  // 2. Zero evidence (no payload, no recording_id, no draft_attachment) -> 400 EVIDENCE_REQUIRED
  const noEvPool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          draft_id: DRAFT_ID, case_id: null, status: 'PENDING_REVIEW', created_by: TECH_ID,
          recording_id: null, equipment: 'Centrifugal Pump', subsystem: 'Bearing Assembly',
          symptom: 'High temp', observation: '', probable_cause: '', action_taken: '', parts_used: '',
        }],
      };
    }
    return { rows: [] };
  });
  await assert.rejects(
    () =>
      new PostgresDraftSyncStore(noEvPool.pool).decideDraft(ORG_ID, SUP_ID, DRAFT_ID, {
        decision: 'APPROVED',
        comment: null,
        verification_checklist: CHECKLIST,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 400 && err.code === 'EVIDENCE_REQUIRED',
  );

  // 3. Unknown equipment class -> 400 INVALID_EQUIPMENT_CLASS (no silent EQ-PUMP fallback)
  const badEqPool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          draft_id: DRAFT_ID, case_id: null, status: 'PENDING_REVIEW', created_by: TECH_ID,
          recording_id: REC_ID, equipment: 'Unknown Conveyor X9', subsystem: '',
          symptom: 'Weird noise', observation: '', probable_cause: '', action_taken: '', parts_used: '',
        }],
      };
    }
    if (sql.includes('FROM equipment_class')) return { rows: [] };
    return { rows: [] };
  });
  await assert.rejects(
    () =>
      new PostgresDraftSyncStore(badEqPool.pool).decideDraft(ORG_ID, SUP_ID, DRAFT_ID, {
        decision: 'APPROVED',
        comment: null,
        verification_checklist: CHECKLIST,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 400 && err.code === 'INVALID_EQUIPMENT_CLASS',
  );

  // 4. Unlinked TIER_3 draft approval creates SUBMITTED (approval_count=0, excluded) and stops at SUBMITTED (approval_count=1, excluded, pending_second_approval=true)
  const tier3Pool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          draft_id: DRAFT_ID, case_id: null, status: 'PENDING_REVIEW', created_by: TECH_ID,
          recording_id: REC_ID, equipment: 'Centrifugal Pump', subsystem: 'Bearing Assembly',
          symptom: 'High temp', observation: 'Bearing hot', probable_cause: 'Dry grease', action_taken: 'Greased', parts_used: '',
        }],
      };
    }
    if (sql.includes('FROM equipment_class')) return { rows: [{ equipment_class_id: 'EQ-PUMP' }] };
    if (sql.includes('FROM class_subsystem')) return { rows: [{ subsystem_id: 1 }] };
    if (sql.startsWith('INSERT INTO operational_case')) return { rows: [{ case_id: CASE_ID, case_reference: 'CASE-T3' }] };
    if (sql.includes('FROM operational_case') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          case_status: 'SUBMITTED', risk_tier: 'TIER_3', required_approvals: 2,
          approval_count: 0, review_cycle: 1, created_by: TECH_ID,
          equipment_class_id: 'EQ-PUMP', subsystem_id: 1, revoked_at: null,
        }],
      };
    }
    if (sql.includes('FROM audit_log')) return { rows: [] };
    if (sql.includes('FROM recording')) return { rows: [{ recording_id: REC_ID }] };
    if (sql.includes('FROM technician_draft') && sql.includes('recording_id = $2')) return { rows: [{ draft_id: DRAFT_ID, case_id: null }] };
    if (sql.startsWith('INSERT INTO case_decision_history')) return { rows: [{ decision_id: '55555555-5555-4555-8555-555555555555' }] };
    if (sql.startsWith('UPDATE operational_case')) {
      return {
        rows: [{
          case_id: CASE_ID, case_reference: 'CASE-T3', organization_id: ORG_ID,
          equipment_class_id: 'EQ-PUMP', subsystem_id: 1, symptom_text: 'High temp',
          case_status: 'SUBMITTED', risk_tier: 'TIER_3', required_approvals: 2,
          approval_count: 1, review_cycle: 1, retrieval_eligibility: 'excluded',
          is_synthetic: false, model_is_illustrative: false, needs_depth_expansion: false,
          created_at: '2026-12-01T00:00:00.000Z', updated_at: '2026-12-01T00:00:00.000Z',
        }],
      };
    }
    if (sql.includes('FROM case_decision_history h')) {
      return {
        rows: [{
          decision_id: '55555555-5555-4555-8555-555555555555', case_id: CASE_ID,
          reviewer_id: ENG_ID, reviewer_role: 'RELIABILITY_ENGINEER', decision: 'APPROVED',
          review_stage: 1, review_cycle: 1, post_repair_verified: true,
          audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true,
          review_duration_ms: 3500, comments: 'Stage 1', decided_at: '2026-12-01T12:00:00.000Z', evidence: [],
        }],
      };
    }
    if (sql.startsWith('UPDATE technician_draft')) return { rows: [{ draft_id: DRAFT_ID, case_id: CASE_ID }] };
    if (sql.includes('FROM technician_draft d')) {
      return {
        rows: [{
          draft_id: DRAFT_ID, organization_id: ORG_ID, client_draft_id: DRAFT_ID,
          created_by: TECH_ID, case_id: CASE_ID, capture_mode: 'voice',
          equipment: 'Centrifugal Pump', subsystem: 'Bearing Assembly',
          symptom: 'High temp', observation: 'Bearing hot', probable_cause: 'Dry grease',
          action_taken: 'Greased', parts_used: '', safety_notes: '',
          status: 'PENDING_REVIEW', reviewed_by: ENG_ID, reviewed_at: '2026-12-01T12:00:00.000Z',
          created_at: '2026-12-01T10:00:00.000Z', updated_at: '2026-12-01T12:00:00.000Z',
          attachments_json: [],
        }],
      };
    }
    return { rows: [] };
  });

  const tier3Res = await new PostgresDraftSyncStore(tier3Pool.pool).decideDraft(
    ORG_ID,
    ENG_ID,
    DRAFT_ID,
    {
      decision: 'APPROVED',
      comment: 'Stage 1',
      risk_tier: 'TIER_3',
      verification_checklist: CHECKLIST,
      review_duration_ms: 3500,
    },
    'RELIABILITY_ENGINEER',
  );
  assert.equal(tier3Res.promotedCaseId, null, 'Stage 1 Tier 3 must NOT index for retrieval');
  assert.equal(tier3Res.caseStatus, 'SUBMITTED');
  assert.equal(tier3Res.approvalCount, 1);
  assert.equal(tier3Res.requiredApprovals, 2);
  assert.equal(tier3Res.pendingSecondApproval, true);
  assert.equal(tier3Res.detail.draft.status, 'PENDING_REVIEW');

  const insertCaseSql = tier3Pool.queries.find((q) => q.sql.startsWith('INSERT INTO operational_case'))?.sql ?? '';
  assert.match(insertCaseSql, /'SUBMITTED', 'excluded'/);
  assert.doesNotMatch(insertCaseSql, /'VERIFIED', 'eligible'/);

  const histIdx = tier3Pool.queries.findIndex((q) => q.sql.startsWith('INSERT INTO case_decision_history'));
  const caseUpdIdx = tier3Pool.queries.findIndex((q) => q.sql.startsWith('UPDATE operational_case'));
  assert.ok(histIdx >= 0 && caseUpdIdx > histIdx, 'case_decision_history INSERT must happen BEFORE operational_case UPDATE');

  const histParams = tier3Pool.queries[histIdx].values ?? [];
  assert.equal(histParams[3], 'RELIABILITY_ENGINEER', 'reviewer_role must be preserved');

  // 5. Duplicate reviewer returns 409 and never updates operational_case
  const dupPool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          draft_id: DRAFT_ID, case_id: CASE_ID, status: 'PENDING_REVIEW', created_by: TECH_ID,
          recording_id: REC_ID, equipment: 'Centrifugal Pump', subsystem: 'Bearing Assembly',
          symptom: 'High temp', observation: 'Bearing hot', probable_cause: 'Dry grease', action_taken: 'Greased', parts_used: '',
        }],
      };
    }
    if (sql.includes('FROM equipment_class')) return { rows: [{ equipment_class_id: 'EQ-PUMP' }] };
    if (sql.includes('FROM class_subsystem')) return { rows: [{ subsystem_id: 1 }] };
    if (sql.includes('FROM operational_case') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          case_status: 'SUBMITTED', risk_tier: 'TIER_3', required_approvals: 2,
          approval_count: 1, review_cycle: 1, created_by: TECH_ID,
          equipment_class_id: 'EQ-PUMP', subsystem_id: 1, revoked_at: null,
        }],
      };
    }
    if (sql.includes('FROM recording')) return { rows: [{ recording_id: REC_ID }] };
    if (sql.includes('FROM technician_draft') && sql.includes('recording_id = $2')) return { rows: [{ draft_id: DRAFT_ID, case_id: CASE_ID }] };
    if (sql.startsWith('INSERT INTO case_decision_history')) return { rows: [], rowCount: 0 };
    return { rows: [] };
  });
  await assert.rejects(
    () =>
      new PostgresDraftSyncStore(dupPool.pool).decideDraft(ORG_ID, SUP_ID, DRAFT_ID, {
        decision: 'APPROVED',
        comment: null,
        verification_checklist: CHECKLIST,
      }),
    (err: unknown) => err instanceof ApiError && err.status === 409 && err.code === 'ALREADY_APPROVED_BY_REVIEWER',
  );
  assert.equal(dupPool.queries.some((q) => q.sql.startsWith('UPDATE operational_case')), false);

  // 6. Rejecting an already VERIFIED linked case -> 409 INVALID_CASE_TRANSITION
  const verifiedRejectPool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          draft_id: DRAFT_ID, case_id: CASE_ID, status: 'PENDING_REVIEW', created_by: TECH_ID,
          recording_id: null, equipment: 'EQ-PUMP', subsystem: '',
          symptom: 'x', observation: '', probable_cause: '', action_taken: '', parts_used: '',
        }],
      };
    }
    if (sql.includes('FROM operational_case') && sql.includes('FOR UPDATE')) {
      return {
        rows: [{
          case_status: 'VERIFIED', risk_tier: 'TIER_1', required_approvals: 1,
          approval_count: 1, review_cycle: 1, created_by: TECH_ID,
          equipment_class_id: 'EQ-PUMP', subsystem_id: null, revoked_at: null,
        }],
      };
    }
    return { rows: [] };
  });
  await assert.rejects(
    () =>
      new PostgresDraftSyncStore(verifiedRejectPool.pool).decideDraft(ORG_ID, SUP_ID, DRAFT_ID, {
        decision: 'REJECTED',
        comment: 'Trying to reject an already verified case',
      }),
    (err: unknown) => err instanceof ApiError && err.status === 409 && err.code === 'INVALID_CASE_TRANSITION',
  );
});
