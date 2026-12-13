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
const CASE_ID = '33333333-3333-4333-8333-333333333333';
const DRAFT_ID = '44444444-4444-4444-8444-444444444444';
const JWT_SECRET = 'test-secret-key-at-least-thirty-two-chars-long';

const TECH_CTX: AuthContext = { userId: TECH_ID, organizationId: ORG_ID, role: 'TECHNICIAN' };
const SUP_CTX: AuthContext = { userId: SUP_ID, organizationId: ORG_ID, role: 'SUPERVISOR' };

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
    verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
    review_duration_ms: 4200,
  });
  assert.equal(okApprove.decision, 'APPROVED');
  assert.equal(okApprove.review_duration_ms, 4200);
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
test('CaseService blocks Tier 3 step without supervisor approval (403) and resolve keeps case quarantined', async () => {
  const fakeCaseRow = {
    case_id: CASE_ID,
    case_reference: 'CASE-001',
    organization_id: ORG_ID,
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
    case_status: 'DRAFT',
    retrieval_eligibility: 'demo_only_until_expert_review',
    verification_duration_seconds: null,
    deleted_at: null,
    created_at: '2026-12-01T00:00:00.000Z',
    updated_at: '2026-12-01T00:00:00.000Z',
  } as any;

  const { pool, queries } = makeFakePool((sql) => {
    if (sql.includes('FROM operational_case') && sql.includes('WHERE organization_id = $1 AND case_id = $2')) {
      return { rows: [fakeCaseRow] };
    }
    if (sql.startsWith('UPDATE operational_case')) {
      return {
        rows: [{
          ...fakeCaseRow,
          case_status: 'SUBMITTED',
          retrieval_eligibility: 'demo_only_until_expert_review',
          observed_outcome: 'RESOLVED',
        }],
      };
    }
    return { rows: [] };
  });

  const store = new PostgresCaseStore(pool);
  const svc = new CaseService(store, null);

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
  assert.equal(resolved.retrieval_eligibility, 'demo_only_until_expert_review');
  const updateSql = queries.find((q) => q.sql.startsWith('UPDATE operational_case'))?.sql ?? '';
  assert.match(updateSql, /case_status = 'SUBMITTED'/);
  assert.match(updateSql, /retrieval_eligibility = 'demo_only_until_expert_review'/);
});

// ---------------------------------------------------------------------------
// 4. Express RBAC checks: TECHNICIAN gets 403 on supervisor/dashboard & draft decision
// ---------------------------------------------------------------------------
test('RBAC blocks TECHNICIAN with 403 on GET /api/v1/supervisor/dashboard and POST /api/v1/drafts/:id/decision', async () => {
  const fakeCaseStore = {
    async getSupervisorDashboard() {
      return {
        kpis: { pending_review: 1, approved_cases: 2, rejected_drafts: 0, verified_this_shift: 1 },
        urgent_pending: [],
        recent_activity: [],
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
    const dashTech = await fetch(`${baseUrl}/api/v1/supervisor/dashboard`, {
      headers: { Authorization: `Bearer ${techToken}` },
    });
    assert.equal(dashTech.status, 403);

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
      headers: { Authorization: `Bearer ${supToken}` },
    });
    assert.equal(dashSup.status, 200);
    const dashJson = (await dashSup.json()) as any;
    assert.equal(dashJson.kpis.pending_review, 1);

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

test('PostgresCaseStore softDeleteCase avoids illegal DRAFT -> REVOKED transition and resolveCase bumps cycle on REJECTED', async () => {
  const { pool, queries } = makeFakePool((sql) => {
    if (sql.includes('RETURNING case_id')) return { rows: [{ case_id: CASE_ID }] };
    if (sql.startsWith('UPDATE operational_case')) {
      return {
        rows: [{
          case_id: CASE_ID,
          case_reference: 'CASE-001',
          organization_id: ORG_ID,
          equipment_class_id: 'EQ-PUMP',
          symptom_text: 'Seal leak',
          case_status: 'SUBMITTED',
          retrieval_eligibility: 'demo_only_until_expert_review',
          confirmed_count: 0,
          rejected_count: 0,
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

  await store.resolveCase(ORG_ID, TECH_ID, CASE_ID, {
    confirmed_root_cause: 'Dry seal',
    repair_action_taken: 'Replaced seal',
    outcome: 'RESOLVED',
    verification_photo_url: null,
    post_repair_notes: null,
  });
  const resolveSql = queries.find((q) => q.sql.includes('observed_outcome = $3'))?.sql ?? '';
  assert.match(resolveSql, /WHEN case_status IN \('REJECTED', 'REVOKED'\) THEN review_cycle \+ 1/i);
  assert.match(resolveSql, /WHEN case_status IN \('REJECTED', 'REVOKED'\) THEN 0/i);
});

test('PostgresDraftSyncStore decideDraft sets approval_count = 1, writes case_decision_history, and blocks self-approval', async () => {
  const selfPool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('SELECT draft_id, case_id, status')) {
      return { rows: [{ draft_id: DRAFT_ID, case_id: null, status: 'PENDING_REVIEW', created_by: TECH_ID }] };
    }
    return { rows: [] };
  });
  const selfRepo = new PostgresDraftSyncStore(selfPool.pool);
  await assert.rejects(
    () =>
      selfRepo.decideDraft(ORG_ID, TECH_ID, DRAFT_ID, {
        decision: 'APPROVED',
        comment: null,
        verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
      }),
    (err: unknown) => err instanceof ApiError && err.status === 403 && err.code === 'SELF_APPROVAL_PROHIBITED',
  );

  const okPool = makeFakePool((sql) => {
    if (sql.includes('FROM technician_draft') && sql.includes('SELECT draft_id, case_id, status')) {
      return {
        rows: [{
          draft_id: DRAFT_ID,
          case_id: null,
          status: 'PENDING_REVIEW',
          created_by: TECH_ID,
          recording_id: null,
          equipment: 'Centrifugal Pump',
          subsystem: 'Bearing Assembly',
          symptom: 'High temp',
          observation: 'Bearing hot',
          probable_cause: 'Dry grease',
          action_taken: 'Greased',
          parts_used: '',
        }],
      };
    }
    if (sql.startsWith('UPDATE technician_draft') && sql.includes('RETURNING draft_id, case_id')) {
      return { rows: [{ draft_id: DRAFT_ID, case_id: null }] };
    }
    if (sql.startsWith('INSERT INTO operational_case')) {
      return { rows: [{ case_id: CASE_ID, case_reference: 'CASE-NEW1' }] };
    }
    if (sql.startsWith('INSERT INTO case_decision_history')) {
      return { rows: [{ decision_id: '55555555-5555-4555-8555-555555555555' }] };
    }
    if (sql.includes('FROM technician_draft d')) {
      return {
        rows: [{
          draft_id: DRAFT_ID,
          organization_id: ORG_ID,
          client_draft_id: DRAFT_ID,
          created_by: TECH_ID,
          case_id: CASE_ID,
          capture_mode: 'text',
          equipment: 'Centrifugal Pump',
          subsystem: 'Bearing Assembly',
          symptom: 'High temp',
          observation: 'Bearing hot',
          probable_cause: 'Dry grease',
          action_taken: 'Greased',
          parts_used: '',
          safety_notes: '',
          status: 'APPROVED',
          reviewed_by: SUP_ID,
          reviewed_at: '2026-12-01T12:00:00.000Z',
          created_at: '2026-12-01T10:00:00.000Z',
          updated_at: '2026-12-01T12:00:00.000Z',
          attachments_json: [],
        }],
      };
    }
    return { rows: [] };
  });

  const okRepo = new PostgresDraftSyncStore(okPool.pool);
  const res = await okRepo.decideDraft(ORG_ID, SUP_ID, DRAFT_ID, {
    decision: 'APPROVED',
    comment: 'Verified cleanly',
    verification_checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
    review_duration_ms: 3500,
  });

  assert.equal(res.promotedCaseId, CASE_ID);
  const insertCaseSql = okPool.queries.find((q) => q.sql.includes('INSERT INTO operational_case'))?.sql ?? '';
  assert.match(insertCaseSql, /\bapproval_count\b/i);
  assert.match(insertCaseSql, /\bverified_at\b/i);
  assert.match(insertCaseSql, /\bcreated_by\b/i);
  const insertHistSql = okPool.queries.find((q) => q.sql.includes('INSERT INTO case_decision_history'))?.sql ?? '';
  assert.match(insertHistSql, /\baudio_transcript_reviewed\b/i);
  assert.match(insertHistSql, /\boutcome_validated\b/i);
  assert.match(insertHistSql, /\bsafety_tier_checked\b/i);
});
