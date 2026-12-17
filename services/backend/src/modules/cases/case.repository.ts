import { randomUUID } from 'node:crypto';
import { conflict, forbidden } from '../../http/errors';
import { withTenant, type PoolLike, type Queryable } from '../../database/tenant';
import { isUuid } from '../../middleware/auth';
import { planDecision, planSubmit } from './case-lifecycle';
import type {
  CandidateTroubleshootingStep,
  CaseDecisionResult,
  CaseDecisionRow,
  CaseListFilter,
  CaseStore,
  CaseSubmitResult,
  EvidenceKind,
  CreateCaseInput,
  GuidedSessionStepRow,
  LockedCaseState,
  LogGuidedStepInput,
  OperationalCaseRow,
  PatchCaseInput,
  ResolveCaseInput,
  ReviewDecision,
  ReviewDecisionInput,
  ReviewerRole,
  SupervisorDashboardSummary,
} from './case.types';

const iso = (v: unknown): string => new Date(v as string).toISOString();
const optIso = (v: unknown): string | null => (v == null ? null : new Date(v as string).toISOString());

const CASE_COLUMNS = `
  case_id, case_reference, organization_id, client_capture_id,
  equipment_class_id, subsystem_id, subsystem_source_label, component_name,
  equipment_model_id, asset_id, plant_facility, production_line, case_title,
  symptom_category, symptom_text, symptom_structured, operating_status,
  symptom_frequency, severity_proposed, primary_suspected_cause,
  alternative_causes, confirmed_cause, root_cause_confirmation,
  failure_mechanism, failure_effect, differential_diagnosis,
  corrective_action_text, required_spares_text, post_repair_verification,
  acceptance_criteria, recurrence_prevention, early_warning,
  case_origin, evidence_type, source_reliability,
  is_synthetic, model_is_illustrative, needs_depth_expansion,
  case_status, retrieval_eligibility, verification_duration_seconds,
  observed_outcome, confirmed_count, rejected_count, collision_cluster_id,
  deleted_at, created_at, updated_at
`;

const FTS_VECTOR = `
  to_tsvector(
    'simple',
    coalesce(symptom_text, '') || ' ' ||
    coalesce(symptom_structured, '') || ' ' ||
    coalesce(failure_effect, '') || ' ' ||
    coalesce(primary_suspected_cause, '')
  )
`;

function mapCaseRow(r: any): OperationalCaseRow {
  return {
    case_id: r.case_id,
    case_reference: r.case_reference,
    organization_id: r.organization_id,
    client_capture_id: r.client_capture_id ?? null,
    equipment_class_id: r.equipment_class_id,
    subsystem_id: r.subsystem_id == null ? null : Number(r.subsystem_id),
    subsystem_source_label: r.subsystem_source_label ?? null,
    component_name: r.component_name ?? null,
    equipment_model_id: r.equipment_model_id ?? null,
    asset_id: r.asset_id == null ? null : Number(r.asset_id),
    plant_facility: r.plant_facility ?? null,
    production_line: r.production_line ?? null,
    case_title: r.case_title ?? null,
    symptom_category: r.symptom_category ?? null,
    symptom_text: r.symptom_text,
    symptom_structured: r.symptom_structured ?? null,
    operating_status: r.operating_status ?? null,
    symptom_frequency: r.symptom_frequency ?? null,
    severity_proposed: r.severity_proposed ?? null,
    primary_suspected_cause: r.primary_suspected_cause ?? null,
    alternative_causes: r.alternative_causes ?? null,
    confirmed_cause: r.confirmed_cause ?? null,
    root_cause_confirmation: r.root_cause_confirmation ?? null,
    failure_mechanism: r.failure_mechanism ?? null,
    failure_effect: r.failure_effect ?? null,
    differential_diagnosis: r.differential_diagnosis ?? null,
    corrective_action_text: r.corrective_action_text ?? null,
    required_spares_text: r.required_spares_text ?? null,
    post_repair_verification: r.post_repair_verification ?? null,
    acceptance_criteria: r.acceptance_criteria ?? null,
    recurrence_prevention: r.recurrence_prevention ?? null,
    early_warning: r.early_warning ?? null,
    case_origin: r.case_origin ?? null,
    evidence_type: r.evidence_type ?? null,
    source_reliability: r.source_reliability ?? null,
    is_synthetic: r.is_synthetic === true,
    model_is_illustrative: r.model_is_illustrative === true,
    needs_depth_expansion: r.needs_depth_expansion === true,
    case_status: r.case_status,
    retrieval_eligibility: r.retrieval_eligibility,
    verification_duration_seconds: r.verification_duration_seconds ?? null,
    observed_outcome: r.observed_outcome ?? null,
    confirmed_count: Number(r.confirmed_count ?? 0),
    rejected_count: Number(r.rejected_count ?? 0),
    collision_cluster_id: r.collision_cluster_id ?? null,
    deleted_at: optIso(r.deleted_at),
    created_at: iso(r.created_at),
    updated_at: iso(r.updated_at),
    ...(r.rank !== undefined ? { rank: Number(r.rank) } : {}),
  };
}

async function auditCase(
  db: Queryable,
  org: string,
  actor: string,
  action: string,
  caseId: string,
  details: Record<string, unknown>,
): Promise<void> {
  await db.query(
    'INSERT INTO audit_log (organization_id, actor, action, entity_type, entity_id, details) VALUES ($1, $2, $3, $4, $5, $6::jsonb)',
    [org, actor, action, 'operational_case', caseId, JSON.stringify(details)],
  );
}

const EVIDENCE_COLUMN: Record<EvidenceKind, 'media_id' | 'attachment_id' | 'recording_id'> = {
  media: 'media_id',
  attachment: 'attachment_id',
  recording: 'recording_id',
};

async function lockCase(db: Queryable, organizationId: string, caseId: string) {
  const res = await db.query(
    `SELECT case_status, required_approvals, approval_count, review_cycle, created_by,
            equipment_class_id, subsystem_id
       FROM operational_case
      WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
      FOR UPDATE`,
    [organizationId, caseId],
  );
  const r = res.rows[0];
  if (!r) return null;
  const state: LockedCaseState = {
    status: r.case_status,
    requiredApprovals: Number(r.required_approvals ?? 1),
    approvalCount: Number(r.approval_count ?? 0),
    reviewCycle: Number(r.review_cycle ?? 1),
    createdBy: r.created_by ?? null,
  };
  return { state, equipmentClassId: r.equipment_class_id as string, subsystemId: (r.subsystem_id ?? null) as number | null };
}

const DECISION_SELECT = `
  SELECT h.decision_id, h.case_id, h.reviewer_id, h.reviewer_role, h.decision, h.review_stage, h.review_cycle,
         h.post_repair_verified, h.audio_transcript_reviewed, h.outcome_validated, h.safety_tier_checked,
         h.review_duration_ms, h.comments, h.decided_at,
         COALESCE((
           SELECT json_agg(json_build_object(
                    'evidence_link_id', e.evidence_link_id,
                    'media_id', e.media_id,
                    'attachment_id', e.attachment_id,
                    'recording_id', e.recording_id,
                    'note', e.evidence_note
                  ) ORDER BY e.created_at, e.evidence_link_id)
             FROM case_decision_evidence e
            WHERE e.organization_id = h.organization_id AND e.decision_id = h.decision_id
         ), '[]'::json) AS evidence
    FROM case_decision_history h`;

function mapDecisionRow(r: Record<string, any>): CaseDecisionRow {
  return {
    decision_id: r.decision_id,
    case_id: r.case_id,
    reviewer_id: r.reviewer_id,
    reviewer_role: r.reviewer_role,
    decision: r.decision,
    review_stage: Number(r.review_stage) as 1 | 2,
    review_cycle: Number(r.review_cycle),
    post_repair_verified: Boolean(r.post_repair_verified),
    audio_transcript_reviewed: Boolean(r.audio_transcript_reviewed),
    outcome_validated: Boolean(r.outcome_validated),
    safety_tier_checked: Boolean(r.safety_tier_checked),
    review_duration_ms: r.review_duration_ms == null ? null : Number(r.review_duration_ms),
    comments: r.comments ?? null,
    decided_at: iso(r.decided_at),
    evidence: Array.isArray(r.evidence) ? r.evidence : [],
  };
}

export class PostgresCaseStore implements CaseStore {
  constructor(private readonly pool: PoolLike) {}

  createCase(organizationId: string, actorId: string, input: CreateCaseInput) {
    return withTenant(this.pool, organizationId, async (db) => {
      if (input.clientCaptureId) {
        const existing = await db.query(
          `SELECT ${CASE_COLUMNS}
             FROM operational_case
            WHERE organization_id = $1 AND client_capture_id = $2`,
          [organizationId, input.clientCaptureId],
        );
        if (existing.rows[0]) {
          if (existing.rows[0].deleted_at !== null) {
            throw conflict('CASE_DELETED', 'This clientCaptureId belongs to a retired case.');
          }
          return { item: mapCaseRow(existing.rows[0]), created: false };
        }
      }

      const caseReference = input.caseReference || `CASE-${randomUUID().slice(0, 8).toUpperCase()}`;
      const ins = await db.query(
        `INSERT INTO operational_case (
           organization_id, case_reference, client_capture_id,
           equipment_class_id, subsystem_id, subsystem_source_label, component_name,
           equipment_model_id, asset_id, plant_facility, production_line, case_title,
           symptom_category, symptom_text, symptom_structured, operating_status,
           symptom_frequency, severity_proposed, primary_suspected_cause,
           alternative_causes, confirmed_cause, root_cause_confirmation,
           failure_mechanism, failure_effect, differential_diagnosis,
           corrective_action_text, required_spares_text, post_repair_verification,
           acceptance_criteria, recurrence_prevention, early_warning,
           case_origin, evidence_type, source_reliability,
           is_synthetic, model_is_illustrative, needs_depth_expansion,
           case_status, retrieval_eligibility, created_by
         )
         VALUES (
           $1, $2, $3,
           $4, $5, $6, $7,
           $8, $9, $10, $11, $12,
           $13, $14, $15, $16,
           $17, $18, $19,
           $20, $21, $22,
           $23, $24, $25,
           $26, $27, $28,
           $29, $30, $31,
           $32, $33, $34,
           $35, $36, $37,
           $38, $39, $40
         )
         RETURNING ${CASE_COLUMNS}`,
        [
          organizationId,
          caseReference,
          input.clientCaptureId ?? null,
          input.equipmentClassId,
          input.subsystemId ?? null,
          input.subsystemSourceLabel ?? null,
          input.componentName ?? null,
          input.equipmentModelId ?? null,
          input.assetId ?? null,
          input.plantFacility ?? null,
          input.productionLine ?? null,
          input.caseTitle ?? null,
          input.symptomCategory ?? null,
          input.symptomText,
          input.symptomStructured ?? null,
          input.operatingStatus ?? null,
          input.symptomFrequency ?? null,
          input.severityProposed ?? null,
          input.primarySuspectedCause ?? null,
          input.alternativeCauses ?? null,
          input.confirmedCause ?? null,
          input.rootCauseConfirmation ?? null,
          input.failureMechanism ?? null,
          input.failureEffect ?? null,
          input.differentialDiagnosis ?? null,
          input.correctiveActionText ?? null,
          input.requiredSparesText ?? null,
          input.postRepairVerification ?? null,
          input.acceptanceCriteria ?? null,
          input.recurrencePrevention ?? null,
          input.earlyWarning ?? null,
          input.caseOrigin ?? 'field_capture',
          input.evidenceType ?? null,
          input.sourceReliability ?? null,
          input.isSynthetic ?? false,
          input.modelIsIllustrative ?? false,
          input.needsDepthExpansion ?? false,
          input.caseStatus ?? 'DRAFT',
          input.retrievalEligibility ?? 'demo_only_until_expert_review',
          isUuid(actorId) ? actorId : null,
        ],
      );

      const createdRow = mapCaseRow(ins.rows[0]);
      await auditCase(db, organizationId, actorId, 'CASE_CREATED', createdRow.case_id, {
        case_reference: createdRow.case_reference,
        case_status: createdRow.case_status,
      });
      return { item: createdRow, created: true };
    });
  }

  listCases(organizationId: string, filter: CaseListFilter) {
    return withTenant(this.pool, organizationId, async (db) => {
      const hasQuery = Boolean(filter.q);
      const whereSql = `
        WHERE organization_id = $1
          AND deleted_at IS NULL
          AND ($2::text IS NULL OR case_status = $2)
          AND ($3::text IS NULL OR equipment_class_id = $3)
          AND ($4::bigint IS NULL OR subsystem_id = $4)
          AND ($5::text IS NULL OR ${FTS_VECTOR} @@ plainto_tsquery('simple', $5))
      `;
      const baseParams = [
        organizationId,
        filter.status ?? null,
        filter.equipmentClassId ?? null,
        filter.subsystemId ?? null,
        filter.q ?? null,
      ];

      const countRes = await db.query(
        `SELECT COUNT(*)::int AS total FROM operational_case ${whereSql}`,
        baseParams,
      );
      const total = Number(countRes.rows[0]?.total ?? 0);

      const rankSelect = hasQuery
        ? `, ts_rank(${FTS_VECTOR}, plainto_tsquery('simple', $5)) AS rank`
        : '';
      const orderBy = hasQuery ? 'ORDER BY rank DESC, created_at DESC, case_id' : 'ORDER BY created_at DESC, case_id';

      const rowsRes = await db.query(
        `SELECT ${CASE_COLUMNS} ${rankSelect}
           FROM operational_case
           ${whereSql}
          ${orderBy}
          LIMIT $6 OFFSET $7`,
        [...baseParams, filter.limit, filter.offset],
      );

      return { items: rowsRes.rows.map(mapCaseRow), total };
    });
  }

  getCase(organizationId: string, caseId: string) {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT ${CASE_COLUMNS}
           FROM operational_case
          WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL`,
        [organizationId, caseId],
      );
      return res.rows[0] ? mapCaseRow(res.rows[0]) : null;
    });
  }

  patchCase(organizationId: string, actorId: string, caseId: string, patch: PatchCaseInput) {
    return withTenant(this.pool, organizationId, async (db) => {
      const sets: string[] = [];
      const values: unknown[] = [organizationId, caseId];
      const push = (col: string, val: unknown) => {
        values.push(val);
        sets.push(`${col} = $${values.length}`);
      };

      const fieldMap: Array<[keyof PatchCaseInput, string]> = [
        ['caseReference', 'case_reference'],
        ['clientCaptureId', 'client_capture_id'],
        ['equipmentClassId', 'equipment_class_id'],
        ['subsystemId', 'subsystem_id'],
        ['subsystemSourceLabel', 'subsystem_source_label'],
        ['componentName', 'component_name'],
        ['equipmentModelId', 'equipment_model_id'],
        ['assetId', 'asset_id'],
        ['plantFacility', 'plant_facility'],
        ['productionLine', 'production_line'],
        ['caseTitle', 'case_title'],
        ['symptomCategory', 'symptom_category'],
        ['symptomText', 'symptom_text'],
        ['symptomStructured', 'symptom_structured'],
        ['operatingStatus', 'operating_status'],
        ['symptomFrequency', 'symptom_frequency'],
        ['severityProposed', 'severity_proposed'],
        ['primarySuspectedCause', 'primary_suspected_cause'],
        ['alternativeCauses', 'alternative_causes'],
        ['confirmedCause', 'confirmed_cause'],
        ['rootCauseConfirmation', 'root_cause_confirmation'],
        ['failureMechanism', 'failure_mechanism'],
        ['failureEffect', 'failure_effect'],
        ['differentialDiagnosis', 'differential_diagnosis'],
        ['correctiveActionText', 'corrective_action_text'],
        ['requiredSparesText', 'required_spares_text'],
        ['postRepairVerification', 'post_repair_verification'],
        ['acceptanceCriteria', 'acceptance_criteria'],
        ['recurrencePrevention', 'recurrence_prevention'],
        ['earlyWarning', 'early_warning'],
        ['caseOrigin', 'case_origin'],
        ['evidenceType', 'evidence_type'],
        ['sourceReliability', 'source_reliability'],
        ['isSynthetic', 'is_synthetic'],
        ['modelIsIllustrative', 'model_is_illustrative'],
        ['needsDepthExpansion', 'needs_depth_expansion'],
      ];

      // case_status / retrieval_eligibility are intentionally NOT patchable: they change only through
      // submitCase / decideCase so every move is validated, audited and recorded in case_decision_history.
      for (const [prop, col] of fieldMap) {
        if (patch[prop] !== undefined) push(col, patch[prop]);
      }
      sets.push('updated_at = NOW()');

      const up = await db.query(
        `UPDATE operational_case
            SET ${sets.join(', ')}
          WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
          RETURNING ${CASE_COLUMNS}`,
        values,
      );
      if (!up.rows[0]) return null;

      await auditCase(db, organizationId, actorId, 'CASE_UPDATED', caseId, {
        updated_fields: Object.keys(patch),
      });
      return mapCaseRow(up.rows[0]);
    });
  }

  softDeleteCase(organizationId: string, actorId: string, caseId: string) {
    return withTenant(this.pool, organizationId, async (db) => {
      const up = await db.query(
        `UPDATE operational_case
            SET deleted_at = NOW(),
                case_status = CASE WHEN case_status = 'VERIFIED' THEN 'REVOKED' ELSE case_status END,
                updated_at = NOW()
          WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
          RETURNING case_id`,
        [organizationId, caseId],
      );
      if (!up.rows[0]) return false;

      await auditCase(db, organizationId, actorId, 'CASE_RETIRED', caseId, {});
      return true;
    });
  }

  listGuidedSteps(organizationId: string, caseId: string): Promise<GuidedSessionStepRow[]> {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT session_step_id, organization_id, case_id, step_order, tier,
                recommended_check, procedure_text, cited_case_ids, differentiates_between,
                requires_supervisor_approval, supervisor_preapproved_by, technician_result,
                measurement_json, technician_notes, performed_by, created_at
           FROM guided_session_step
          WHERE organization_id = $1 AND case_id = $2
          ORDER BY step_order ASC, created_at ASC`,
        [organizationId, caseId],
      );
      return res.rows.map((r) => ({
        session_step_id: r.session_step_id,
        organization_id: r.organization_id,
        case_id: r.case_id,
        step_order: Number(r.step_order),
        tier: Number(r.tier) as 1 | 2 | 3,
        recommended_check: r.recommended_check,
        procedure_text: r.procedure_text,
        cited_case_ids: Array.isArray(r.cited_case_ids) ? r.cited_case_ids : [],
        differentiates_between: Array.isArray(r.differentiates_between) ? r.differentiates_between : [],
        requires_supervisor_approval: r.requires_supervisor_approval === true,
        supervisor_preapproved_by: r.supervisor_preapproved_by ?? null,
        technician_result: r.technician_result,
        measurement_json: (r.measurement_json && typeof r.measurement_json === 'object' ? r.measurement_json : {}) as Record<string, unknown>,
        technician_notes: r.technician_notes ?? null,
        performed_by: r.performed_by,
        created_at: iso(r.created_at),
      }));
    });
  }

  listCandidateSteps(
    organizationId: string,
    equipmentClassId: string,
    subsystemId: number | null,
  ): Promise<CandidateTroubleshootingStep[]> {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT ts.step_id, ts.case_id, c.case_reference, ts.step_number, ts.tier,
                ts.diagnostic_question, ts.check_measurement, ts.expected_observation,
                ts.safety_warning, ts.supervisor_approval_required,
                c.primary_suspected_cause, c.confirmed_cause
           FROM troubleshooting_step ts
           JOIN operational_case c ON c.case_id = ts.case_id
          WHERE c.organization_id = $1
            AND c.deleted_at IS NULL
            AND c.case_status = 'VERIFIED'
            AND c.retrieval_eligibility = 'eligible'
            AND c.equipment_class_id = $2
            AND ($3::bigint IS NULL OR c.subsystem_id = $3 OR c.subsystem_id IS NULL)
          ORDER BY (CASE WHEN c.subsystem_id = $3 THEN 0 ELSE 1 END) ASC,
                   ts.tier ASC,
                   ts.step_number ASC
          LIMIT 30`,
        [organizationId, equipmentClassId, subsystemId],
      );
      return res.rows.map((r) => ({
        step_id: Number(r.step_id),
        case_id: r.case_id,
        case_reference: r.case_reference,
        step_number: Number(r.step_number),
        tier: Number(r.tier) as 1 | 2 | 3,
        diagnostic_question: r.diagnostic_question ?? null,
        check_measurement: r.check_measurement,
        expected_observation: r.expected_observation ?? null,
        safety_warning: r.safety_warning ?? null,
        supervisor_approval_required: r.supervisor_approval_required === true,
        primary_suspected_cause: r.primary_suspected_cause ?? null,
        confirmed_cause: r.confirmed_cause ?? null,
      }));
    });
  }

  insertGuidedStep(
    organizationId: string,
    actorId: string,
    caseId: string,
    input: LogGuidedStepInput,
  ): Promise<GuidedSessionStepRow> {
    return withTenant(this.pool, organizationId, async (db) => {
      const requiresApproval = input.tier === 3;
      const ins = await db.query(
        `INSERT INTO guided_session_step (
           organization_id, case_id, step_order, tier,
           recommended_check, procedure_text, cited_case_ids, differentiates_between,
           requires_supervisor_approval, supervisor_preapproved_by,
           technician_result, measurement_json, technician_notes, performed_by
         )
         VALUES ($1, $2, $3, $4, $5, $6, $7::text[], $8::text[], $9, $10, $11, $12::jsonb, $13, $14)
         RETURNING session_step_id, organization_id, case_id, step_order, tier,
                   recommended_check, procedure_text, cited_case_ids, differentiates_between,
                   requires_supervisor_approval, supervisor_preapproved_by, technician_result,
                   measurement_json, technician_notes, performed_by, created_at`,
        [
          organizationId,
          caseId,
          input.step_order,
          input.tier,
          input.recommended_check,
          input.procedure_text,
          input.cited_case_ids,
          input.differentiates_between,
          requiresApproval,
          input.supervisor_preapproved_by,
          input.technician_result,
          JSON.stringify(input.measurement_json),
          input.technician_notes,
          actorId,
        ],
      );
      const r = ins.rows[0];
      await auditCase(db, organizationId, actorId, 'TECH_STEP_LOGGED', caseId, {
        session_step_id: r.session_step_id,
        step_order: input.step_order,
        tier: input.tier,
        technician_result: input.technician_result,
      });
      return {
        session_step_id: r.session_step_id,
        organization_id: r.organization_id,
        case_id: r.case_id,
        step_order: Number(r.step_order),
        tier: Number(r.tier) as 1 | 2 | 3,
        recommended_check: r.recommended_check,
        procedure_text: r.procedure_text,
        cited_case_ids: Array.isArray(r.cited_case_ids) ? r.cited_case_ids : [],
        differentiates_between: Array.isArray(r.differentiates_between) ? r.differentiates_between : [],
        requires_supervisor_approval: r.requires_supervisor_approval === true,
        supervisor_preapproved_by: r.supervisor_preapproved_by ?? null,
        technician_result: r.technician_result,
        measurement_json: (r.measurement_json && typeof r.measurement_json === 'object' ? r.measurement_json : {}) as Record<string, unknown>,
        technician_notes: r.technician_notes ?? null,
        performed_by: r.performed_by,
        created_at: iso(r.created_at),
      };
    });
  }

  resolveCase(
    organizationId: string,
    actorId: string,
    caseId: string,
    input: ResolveCaseInput,
  ): Promise<OperationalCaseRow | null> {
    return withTenant(this.pool, organizationId, async (db) => {
      const verificationSummary = [
        input.post_repair_notes,
        input.verification_photo_url ? `Verification photo: ${input.verification_photo_url}` : null,
      ]
        .filter(Boolean)
        .join('\n') || null;

      const up = await db.query(
        `UPDATE operational_case
            SET confirmed_cause = $1,
                corrective_action_text = $2,
                observed_outcome = $3,
                post_repair_verification = COALESCE($4, post_repair_verification),
                review_cycle = CASE
                  WHEN case_status IN ('REJECTED', 'REVOKED') THEN review_cycle + 1
                  ELSE review_cycle
                END,
                approval_count = CASE
                  WHEN case_status IN ('REJECTED', 'REVOKED') THEN 0
                  ELSE approval_count
                END,
                revoked_at = CASE
                  WHEN case_status = 'REVOKED' THEN NULL
                  ELSE revoked_at
                END,
                case_status = 'SUBMITTED',
                retrieval_eligibility = 'demo_only_until_expert_review',
                updated_at = NOW()
          WHERE organization_id = $5 AND case_id = $6 AND deleted_at IS NULL
          RETURNING ${CASE_COLUMNS}`,
        [
          input.confirmed_root_cause,
          input.repair_action_taken,
          input.outcome,
          verificationSummary,
          organizationId,
          caseId,
        ],
      );
      if (!up.rows[0]) return null;

      await db.query(
        `UPDATE technician_draft
            SET probable_cause = $1,
                action_taken = $2,
                status = 'PENDING_REVIEW',
                updated_at = NOW()
          WHERE organization_id = $3
            AND case_id = $4
            AND deleted_at IS NULL
            AND status IN ('DRAFT', 'PENDING_REVIEW')`,
        [input.confirmed_root_cause, input.repair_action_taken, organizationId, caseId],
      );

      await auditCase(db, organizationId, actorId, 'CASE_SUBMITTED_FOR_VERIFICATION', caseId, {
        outcome: input.outcome,
        case_status: 'SUBMITTED',
        retrieval_eligibility: 'demo_only_until_expert_review',
      });

      return mapCaseRow(up.rows[0]);
    });
  }

  logCaseAudit(
    organizationId: string,
    actorId: string,
    caseId: string,
    action: string,
    details: Record<string, unknown>,
  ): Promise<void> {
    return withTenant(this.pool, organizationId, async (db) => {
      await auditCase(db, organizationId, actorId, action, caseId, details);
    });
  }

  submitCase(organizationId: string, actorId: string, actorRole: string, caseId: string): Promise<CaseSubmitResult | null> {
    return withTenant(this.pool, organizationId, async (db) => {
      const locked = await lockCase(db, organizationId, caseId);
      if (!locked) return null;
      const { state } = locked;

      if (actorRole === 'TECHNICIAN' && state.createdBy !== actorId) {
        throw forbidden('Only the technician who created this case, or a reviewer, can submit it.');
      }
      const plan = planSubmit(state);

      const up = await db.query(
        `UPDATE operational_case
            SET case_status = 'SUBMITTED',
                review_cycle = $3,
                approval_count = $4,
                revoked_at = NULL,
                retrieval_eligibility = 'demo_only_until_expert_review',
                updated_at = NOW()
          WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
          RETURNING ${CASE_COLUMNS}`,
        [organizationId, caseId, plan.reviewCycle, plan.approvalCount],
      );
      if (!up.rows[0]) return null;

      await auditCase(db, organizationId, actorId, 'CASE_SUBMITTED', caseId, {
        from_status: plan.fromStatus,
        to_status: 'SUBMITTED',
        review_cycle: plan.reviewCycle,
        resubmission: plan.isResubmission,
      });
      return { case: mapCaseRow(up.rows[0]), from_status: plan.fromStatus, review_cycle: plan.reviewCycle };
    });
  }

  decideCase(
    organizationId: string,
    reviewerId: string,
    reviewerRole: ReviewerRole,
    caseId: string,
    decision: ReviewDecision,
    input: ReviewDecisionInput,
  ): Promise<CaseDecisionResult | null> {
    return withTenant(this.pool, organizationId, async (db) => {
      // 1. Lock the row so two reviewers cannot race the same transition, then validate it.
      const locked = await lockCase(db, organizationId, caseId);
      if (!locked) return null;
      const plan = planDecision(locked.state, decision, reviewerId);

      if (decision === 'APPROVED') {
        const dup = await db.query(
          `SELECT 1 FROM case_decision_history
            WHERE organization_id = $1 AND case_id = $2 AND review_cycle = $3
              AND reviewer_id = $4 AND decision = 'APPROVED'
            LIMIT 1`,
          [organizationId, caseId, plan.reviewCycle, reviewerId],
        );
        if (dup.rows[0]) {
          throw conflict('ALREADY_APPROVED_BY_REVIEWER', 'This reviewer has already approved this case in the current review cycle.');
        }
      }

      // 2. Update the case. The BEFORE UPDATE trigger re-checks the same rules in the database.
      let up;
      if (decision === 'APPROVED') {
        up = await db.query(
          `UPDATE operational_case
              SET case_status = $3,
                  approval_count = $4,
                  retrieval_eligibility = $5,
                  verified_at = CASE WHEN $3 = 'VERIFIED' THEN COALESCE(verified_at, NOW()) ELSE verified_at END,
                  confirmed_count = confirmed_count + CASE WHEN $3 = 'VERIFIED' THEN 1 ELSE 0 END,
                  updated_at = NOW()
            WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
            RETURNING ${CASE_COLUMNS}`,
          [organizationId, caseId, plan.toStatus, plan.nextApprovalCount, plan.retrievalEligibility],
        );
      } else if (decision === 'REJECTED') {
        up = await db.query(
          `UPDATE operational_case
              SET case_status = 'REJECTED',
                  rejected_count = rejected_count + 1,
                  retrieval_eligibility = 'excluded',
                  updated_at = NOW()
            WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
            RETURNING ${CASE_COLUMNS}`,
          [organizationId, caseId],
        );
      } else {
        // REVOKED: the row is kept (NOT soft-deleted) so history stays readable; eligibility = excluded
        // removes it from every retrieval lane.
        up = await db.query(
          `UPDATE operational_case
              SET case_status = 'REVOKED',
                  revoked_at = NOW(),
                  retrieval_eligibility = 'excluded',
                  updated_at = NOW()
            WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
            RETURNING ${CASE_COLUMNS}`,
          [organizationId, caseId],
        );
      }
      if (!up.rows[0]) return null;

      // 3. Append-only decision record (who / what / when / why).
      const cl = input.checklist ?? {};
      const hist = await db.query(
        `INSERT INTO case_decision_history (
           organization_id, case_id, reviewer_id, reviewer_role,
           decision, review_stage, review_cycle,
           post_repair_verified, audio_transcript_reviewed, outcome_validated, safety_tier_checked,
           review_duration_ms, edited_fields_json, comments
         )
         VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, '{}'::jsonb, $13)
         RETURNING decision_id`,
        [
          organizationId,
          caseId,
          reviewerId,
          reviewerRole,
          decision,
          plan.reviewStage,
          plan.reviewCycle,
          cl.post_repair_verified ?? false,
          cl.audio_transcript_reviewed ?? false,
          cl.outcome_validated ?? false,
          cl.safety_tier_checked ?? false,
          input.reviewDurationMs ?? null,
          input.comment,
        ],
      );
      const decisionId = hist.rows[0].decision_id as string;

      // 4. Evidence references (append-only link rows; composite FKs reject other tenants' ids).
      for (const ev of input.evidence) {
        const column = EVIDENCE_COLUMN[ev.kind];
        await db.query(
          `INSERT INTO case_decision_evidence (organization_id, decision_id, ${column}, evidence_note)
           VALUES ($1, $2, $3, $4)
           ON CONFLICT DO NOTHING`,
          [organizationId, decisionId, ev.id, ev.note ?? null],
        );
      }

      // 5. Keep the legacy review tables the dashboard/retrieval already read in step with the decision.
      if (plan.finalVerified) {
        await db.query(
          `INSERT INTO case_verification (
             case_id, reviewer, review_date,
             technical_accuracy_status, safety_review_status, measurement_validation_status,
             overall_decision, comments,
             audio_transcript_reviewed, outcome_validated, safety_tier_checked,
             review_duration_ms, edited_fields_json
           )
           VALUES ($1, $2, CURRENT_DATE, 'APPROVED', 'APPROVED', 'APPROVED', 'APPROVED', $3, $4, $5, $6, $7, '{}'::jsonb)
           ON CONFLICT (case_id)
           WHERE overall_decision IN ('APPROVED', 'APPROVED WITH CHANGES', 'REJECTED')
           DO UPDATE SET
             reviewer = EXCLUDED.reviewer,
             review_date = EXCLUDED.review_date,
             overall_decision = EXCLUDED.overall_decision,
             comments = EXCLUDED.comments,
             audio_transcript_reviewed = EXCLUDED.audio_transcript_reviewed,
             outcome_validated = EXCLUDED.outcome_validated,
             safety_tier_checked = EXCLUDED.safety_tier_checked,
             review_duration_ms = EXCLUDED.review_duration_ms`,
          [
            caseId,
            reviewerId,
            input.comment,
            cl.audio_transcript_reviewed ?? false,
            cl.outcome_validated ?? false,
            cl.safety_tier_checked ?? false,
            input.reviewDurationMs ?? null,
          ],
        );
        await db.query(
          `INSERT INTO historical_case (case_id, organization_id, equipment_class_id, subsystem_id, status, promoted_at)
           VALUES ($1, $2, $3, $4, 'VERIFIED', NOW())
           ON CONFLICT (case_id) DO UPDATE SET
             equipment_class_id = EXCLUDED.equipment_class_id,
             subsystem_id = EXCLUDED.subsystem_id,
             status = 'VERIFIED',
             promoted_at = COALESCE(historical_case.promoted_at, NOW())`,
          [caseId, organizationId, locked.equipmentClassId, locked.subsystemId],
        );
      } else if (decision === 'REJECTED') {
        await db.query(
          `INSERT INTO case_verification (
             case_id, reviewer, review_date, overall_decision, comments, rejection_reason,
             review_duration_ms, edited_fields_json
           )
           VALUES ($1, $2, CURRENT_DATE, 'REJECTED', $3, $3, $4, '{}'::jsonb)
           ON CONFLICT (case_id)
           WHERE overall_decision IN ('APPROVED', 'APPROVED WITH CHANGES', 'REJECTED')
           DO UPDATE SET
             reviewer = EXCLUDED.reviewer,
             review_date = EXCLUDED.review_date,
             overall_decision = 'REJECTED',
             comments = EXCLUDED.comments,
             rejection_reason = EXCLUDED.rejection_reason,
             review_duration_ms = EXCLUDED.review_duration_ms`,
          [caseId, reviewerId, input.comment, input.reviewDurationMs ?? null],
        );
      }

      // 6. General audit trail (also the "revocation event" Domain 3 asked for: case, actor, reason, time).
      const auditAction =
        decision === 'REJECTED'
          ? 'CASE_REJECTED'
          : decision === 'REVOKED'
            ? 'CASE_REVOKED'
            : plan.finalVerified
              ? 'CASE_VERIFIED'
              : 'CASE_APPROVAL_RECORDED';
      await auditCase(db, organizationId, reviewerId, auditAction, caseId, {
        decision_id: decisionId,
        decision,
        from_status: plan.fromStatus,
        to_status: plan.toStatus,
        review_cycle: plan.reviewCycle,
        review_stage: plan.reviewStage,
        approval_count: plan.nextApprovalCount,
        reason: decision === 'APPROVED' ? null : input.comment,
        evidence_count: input.evidence.length,
      });

      // 7. Read the decision back exactly as the API will return it.
      const back = await db.query(
        `${DECISION_SELECT} WHERE h.organization_id = $1 AND h.decision_id = $2`,
        [organizationId, decisionId],
      );
      return {
        case: mapCaseRow(up.rows[0]),
        decision: mapDecisionRow(back.rows[0]),
        from_status: plan.fromStatus,
        final_verified: plan.finalVerified,
      };
    });
  }

  listDecisions(organizationId: string, caseId: string): Promise<CaseDecisionRow[]> {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `${DECISION_SELECT}
          WHERE h.organization_id = $1 AND h.case_id = $2
          ORDER BY h.decided_at DESC, h.decision_id`,
        [organizationId, caseId],
      );
      return res.rows.map(mapDecisionRow);
    });
  }

  getSupervisorDashboard(organizationId: string): Promise<SupervisorDashboardSummary> {
    return withTenant(this.pool, organizationId, async (db) => {
      const kpiRes = await db.query(
        `SELECT
           (SELECT COUNT(*)::int FROM technician_draft
             WHERE organization_id = $1 AND status = 'PENDING_REVIEW' AND deleted_at IS NULL) AS pending_review,
           (SELECT COUNT(*)::int FROM operational_case
             WHERE organization_id = $1 AND case_status = 'VERIFIED' AND deleted_at IS NULL) AS approved_cases,
           (SELECT COUNT(*)::int FROM technician_draft
             WHERE organization_id = $1 AND status = 'REJECTED' AND deleted_at IS NULL) AS rejected_drafts,
           (SELECT COUNT(*)::int FROM case_verification cv
             JOIN operational_case c ON c.case_id = cv.case_id
             WHERE c.organization_id = $1
               AND cv.overall_decision IN ('APPROVED', 'APPROVED WITH CHANGES')
               AND cv.review_date = CURRENT_DATE) AS verified_this_shift`,
        [organizationId],
      );
      const k = kpiRes.rows[0] ?? {};

      const urgentRes = await db.query(
        `SELECT draft_id, equipment, symptom, capture_mode, created_by, created_at
           FROM technician_draft
          WHERE organization_id = $1 AND status = 'PENDING_REVIEW' AND deleted_at IS NULL
          ORDER BY created_at ASC, draft_id
          LIMIT 5`,
        [organizationId],
      );

      const actRes = await db.query(
        `SELECT audit_id, actor, action, entity_type, entity_id, details, created_at
           FROM audit_log
          WHERE organization_id = $1
          ORDER BY created_at DESC, audit_id DESC
          LIMIT 10`,
        [organizationId],
      );

      return {
        kpis: {
          pending_review: Number(k.pending_review ?? 0),
          approved_cases: Number(k.approved_cases ?? 0),
          rejected_drafts: Number(k.rejected_drafts ?? 0),
          verified_this_shift: Number(k.verified_this_shift ?? 0),
        },
        urgent_pending: urgentRes.rows.map((r) => ({
          draft_id: r.draft_id,
          equipment: r.equipment ?? '',
          symptom: r.symptom ?? '',
          capture_mode: r.capture_mode,
          created_by: r.created_by,
          created_at: iso(r.created_at),
        })),
        recent_activity: actRes.rows.map((r) => ({
          audit_id: Number(r.audit_id),
          actor: r.actor ?? null,
          action: r.action,
          entity_type: r.entity_type,
          entity_id: r.entity_id ?? null,
          details: (r.details && typeof r.details === 'object' ? r.details : {}) as Record<string, unknown>,
          created_at: iso(r.created_at),
        })),
      };
    });
  }
}
