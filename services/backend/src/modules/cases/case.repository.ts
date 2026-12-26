import { randomUUID } from 'node:crypto';
import { ApiError, badRequest, conflict, forbidden, notFound } from '../../http/errors';
import { withTenant, type PoolLike, type Queryable } from '../../database/tenant';
import { isUuid, type Role } from '../../middleware/auth';
import { modelJoin, readEvidence, readSteps } from '../retrieval/evidence';
import { mapLifecyclePgError, planDecision, planReopen, planSubmit, redactCaseForViewer, REVIEWER_ROLES } from './case-lifecycle';
import type {
  ApproveGuidedStepInput,
  CandidateTroubleshootingStep,
  CaseDecisionResult,
  CaseDecisionRow,
  CaseListFilter,
  CaseReopenResult,
  CaseReviewDetail,
  CaseStore,
  CaseSubmitResult,
  CreateCaseInput,
  DecisionEvidenceRef,
  EvidenceKind,
  GuidedSessionStepRow,
  GuidedStepApproval,
  LockedCaseState,
  LogGuidedStepInput,
  OperationalCaseRow,
  PatchCaseInput,
  ResolveCaseInput,
  ReviewChecklist,
  ReviewDecision,
  ReviewDecisionInput,
  ReviewerRole,
  ReviewQueueItem,
  ReviewQueueResult,
  RiskTier,
  SupervisorDashboardSummary,
  ViewerContext,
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
  case_status, retrieval_eligibility,
  risk_tier, required_approvals, approval_count, review_cycle,
  created_by, verified_at, revoked_at, status_updated_at,
  verification_duration_seconds,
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
    ...(r.risk_tier !== undefined ? { risk_tier: r.risk_tier as RiskTier } : {}),
    ...(r.required_approvals !== undefined ? { required_approvals: Number(r.required_approvals) } : {}),
    ...(r.approval_count !== undefined ? { approval_count: Number(r.approval_count) } : {}),
    ...(r.review_cycle !== undefined ? { review_cycle: Number(r.review_cycle) } : {}),
    ...(r.created_by !== undefined ? { created_by: r.created_by ?? null } : {}),
    ...(r.verified_at !== undefined ? { verified_at: optIso(r.verified_at) } : {}),
    ...(r.revoked_at !== undefined ? { revoked_at: optIso(r.revoked_at) } : {}),
    ...(r.status_updated_at !== undefined ? { status_updated_at: iso(r.status_updated_at) } : {}),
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

async function withMappedPgErrors<T>(fn: () => Promise<T>): Promise<T> {
  try {
    return await fn();
  } catch (err) {
    const mapped = mapLifecyclePgError(err);
    if (mapped) throw mapped;
    throw err;
  }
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
    `SELECT case_status, risk_tier, required_approvals, approval_count, review_cycle, created_by,
            equipment_class_id, subsystem_id, revoked_at
       FROM operational_case
      WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL
      FOR UPDATE`,
    [organizationId, caseId],
  );
  const r = res.rows[0];
  if (!r) return null;
  const state: LockedCaseState = {
    status: r.case_status,
    riskTier: (r.risk_tier ?? 'TIER_1') as RiskTier,
    requiredApprovals: Number(r.required_approvals ?? 1),
    approvalCount: Number(r.approval_count ?? 0),
    reviewCycle: Number(r.review_cycle ?? 1),
    createdBy: r.created_by ?? null,
  };
  return {
    state,
    equipmentClassId: r.equipment_class_id as string,
    subsystemId: (r.subsystem_id ?? null) as number | null,
    revokedAt: optIso(r.revoked_at),
  };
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

/**
 * Verifies every evidence reference belongs to `organizationId` (and is linked to this case/draft where
 * applicable) inside the active tenant transaction BEFORE writing `case_decision_evidence`.
 */
export async function verifyEvidenceRefsInTx(
  db: Queryable,
  organizationId: string,
  caseId: string,
  evidence: DecisionEvidenceRef[],
  draftId?: string | null,
): Promise<void> {
  for (const ev of evidence) {
    if (ev.kind === 'media') {
      const res = await db.query(
        `SELECT media_id, case_id
           FROM media_evidence
          WHERE organization_id = $1 AND media_id = $2 AND deleted_at IS NULL`,
        [organizationId, ev.id],
      );
      const row = res.rows[0];
      if (!row || row.case_id !== caseId) {
        throw badRequest('INVALID_REFERENCE', 'Referenced media evidence was not found for this case.');
      }
    } else if (ev.kind === 'attachment') {
      const res = await db.query(
        `SELECT a.attachment_id, a.draft_id, d.case_id
           FROM draft_attachment a
           JOIN technician_draft d
             ON d.organization_id = a.organization_id AND d.draft_id = a.draft_id
          WHERE a.organization_id = $1 AND a.attachment_id = $2
            AND a.deleted_at IS NULL AND d.deleted_at IS NULL`,
        [organizationId, ev.id],
      );
      const row = res.rows[0];
      const matchesDraft = Boolean(draftId && row?.draft_id === draftId);
      const matchesCase = Boolean(row?.case_id && row.case_id === caseId);
      if (!row || (!matchesDraft && !matchesCase)) {
        throw badRequest('INVALID_REFERENCE', 'Referenced attachment evidence was not found for this case or draft.');
      }
    } else if (ev.kind === 'recording') {
      const res = await db.query(
        `SELECT recording_id
           FROM recording
          WHERE organization_id = $1 AND recording_id = $2`,
        [organizationId, ev.id],
      );
      if (!res.rows[0]) {
        throw badRequest('INVALID_REFERENCE', 'Referenced recording evidence was not found in this organization.');
      }
      // If any non-deleted draft binds this recording to another case (or another draft when deciding a draft),
      // block cross-case/cross-draft evidence spoofing.
      const linked = await db.query(
        `SELECT draft_id, case_id
           FROM technician_draft
          WHERE organization_id = $1 AND recording_id = $2 AND deleted_at IS NULL`,
        [organizationId, ev.id],
      );
      if (linked.rows.length > 0) {
        const compatible = linked.rows.some(
          (d) =>
            (draftId && d.draft_id === draftId) ||
            (d.case_id !== null && d.case_id === caseId),
        );
        const conflictsOtherCase = linked.rows.some((d) => d.case_id !== null && d.case_id !== caseId);
        if (conflictsOtherCase || !compatible) {
          throw badRequest('INVALID_REFERENCE', 'Referenced recording evidence is linked to a different case or draft.');
        }
      }
    }
  }
}

export interface ApplyCaseDecisionParams {
  organizationId: string;
  caseId: string;
  reviewerId: string;
  reviewerRole: ReviewerRole;
  decision: ReviewDecision;
  comment: string | null;
  evidence: DecisionEvidenceRef[];
  checklist?: ReviewChecklist;
  reviewDurationMs?: number;
  editedFields?: Record<string, unknown>;
  hasEdits?: boolean;
  /** Optional draft ID when invoked from `POST /api/v1/drafts/:id/decision`. */
  draftId?: string | null;
  /** Optional refined content fields to persist atomically on APPROVED (lifecycle columns remain controlled by planDecision). */
  caseFieldUpdates?: {
    equipmentClassId: string;
    subsystemId: number | null;
    subsystemSourceLabel: string;
    symptom: string;
    observation: string;
    probableCause: string;
    actionTaken: string;
    partsUsed: string;
    observedOutcome: string | null;
  };
}

/**
 * Single canonical transactional decision engine shared by BOTH `modules/cases` and `modules/drafts`.
 *
 * Ordering guarantees concurrency safety under Migration 019/020:
 *   1. SELECT operational_case ... FOR UPDATE
 *   2. Validate transition & self-approval (+ edit/reopen/submit in same review_cycle guard)
 *   3. Verify all evidence rows in org (+ case/draft link) BEFORE mutating any state
 *   4. INSERT INTO case_decision_history ... ON CONFLICT DO NOTHING RETURNING decision_id
 *      (if 0 rows -> immediately throw 409 ALREADY_APPROVED_BY_REVIEWER and roll back)
 *   5. INSERT INTO case_decision_evidence
 *   6. Guarded UPDATE operational_case (WHERE case_status = old AND approval_count = old AND review_cycle = cycle)
 *   7. Keep case_verification and historical_case synchronized (clearing embedding = NULL on REVOKED)
 *   8. INSERT immutable audit_log row
 */
export async function applyCaseDecisionInTx(
  db: Queryable,
  params: ApplyCaseDecisionParams,
): Promise<CaseDecisionResult | null> {
  const { organizationId, caseId, reviewerId, reviewerRole, decision } = params;
  const cl = params.checklist ?? {};
  const editedFieldsJson = JSON.stringify(params.editedFields ?? {});

  // 1. Lock case row so concurrent approvals/rejections serialize deterministically.
  const locked = await lockCase(db, organizationId, caseId);
  if (!locked) return null;

  // 2. Plan & authorize decision against locked state.
  const plan = planDecision(locked.state, decision, reviewerId);

  // Edit-and-self-approve guard: block anyone who reopened/submitted (or edited a DRAFT) in this cycle.
  if (decision === 'APPROVED') {
    const selfCycleRes = await db.query(
      `SELECT 1
         FROM audit_log
        WHERE organization_id = $1
          AND entity_type = 'operational_case'
          AND entity_id = $2
          AND actor = $3
          AND (
            (
              action IN ('CASE_REOPENED', 'CASE_SUBMITTED', 'CASE_RESUBMITTED', 'CASE_SUBMITTED_FOR_VERIFICATION')
              AND (details->>'new_review_cycle' = $4::text OR details->>'review_cycle' = $4::text)
            )
            OR (
              action = 'CASE_UPDATED'
              AND details->>'from_status' = 'DRAFT'
              AND details->>'review_cycle' = $4::text
            )
          )
        LIMIT 1`,
      [organizationId, caseId, reviewerId, String(plan.reviewCycle)],
    );
    if (selfCycleRes.rows[0]) {
      throw new ApiError(
        403,
        'SELF_APPROVAL_PROHIBITED',
        'A reviewer who reopened, edited, or submitted this case in the current review cycle cannot approve it.',
      );
    }
  }

  // 3. Require & verify evidence before any mutation.
  if (decision === 'APPROVED' && params.evidence.length === 0) {
    throw badRequest(
      'EVIDENCE_REQUIRED',
      'At least one evidence reference (media, attachment or recording) must be selected before a case can be verified.',
      [{ field: 'evidence', issue: 'must contain at least one reference' }],
    );
  }
  await verifyEvidenceRefsInTx(db, organizationId, caseId, params.evidence, params.draftId ?? null);

  // 4. Insert case_decision_history FIRST with ON CONFLICT DO NOTHING so duplicate reviewers
  //    or concurrent Stage races fail with 409 BEFORE approval_count or case_status is ever modified.
  const hist = await db.query(
    `INSERT INTO case_decision_history (
       organization_id, case_id, reviewer_id, reviewer_role,
       decision, review_stage, review_cycle,
       post_repair_verified, audio_transcript_reviewed, outcome_validated, safety_tier_checked,
       review_duration_ms, edited_fields_json, comments
     )
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13::jsonb, $14)
     ON CONFLICT DO NOTHING
     RETURNING decision_id`,
    [
      organizationId,
      caseId,
      reviewerId,
      reviewerRole,
      decision,
      plan.reviewStage,
      plan.reviewCycle,
      cl.post_repair_verified ?? (decision === 'APPROVED' ? Boolean(cl.outcome_validated) : false),
      cl.audio_transcript_reviewed ?? false,
      cl.outcome_validated ?? false,
      cl.safety_tier_checked ?? false,
      params.reviewDurationMs ?? null,
      editedFieldsJson,
      params.comment,
    ],
  );
  if (!hist.rows[0]) {
    if (decision === 'APPROVED') {
      throw conflict(
        'ALREADY_APPROVED_BY_REVIEWER',
        'This reviewer has already approved this case in the current review cycle.',
      );
    }
    throw conflict('CONFLICT', 'A conflicting decision already exists for this case.');
  }
  const decisionId = hist.rows[0].decision_id as string;

  // A second approval must not rewrite what the first approver signed (draft edits or refined_fields).
  if (decision === 'APPROVED' && locked.state.approvalCount > 0 && params.caseFieldUpdates) {
    await assertContentUnchanged(db, organizationId, caseId, params.caseFieldUpdates);
  }

  // 5. Link append-only evidence rows.
  for (const ev of params.evidence) {
    const column = EVIDENCE_COLUMN[ev.kind];
    await db.query(
      `INSERT INTO case_decision_evidence (organization_id, decision_id, ${column}, evidence_note)
       VALUES ($1, $2, $3, $4)
       ON CONFLICT DO NOTHING`,
      [organizationId, decisionId, ev.id, ev.note ?? null],
    );
  }

  // 6. Guarded UPDATE on operational_case (preserves lifecycle invariants and detects races).
  let up;
  let effectiveEquipmentClassId = locked.equipmentClassId;
  let effectiveSubsystemId = locked.subsystemId;

  if (decision === 'APPROVED') {
    const f = params.caseFieldUpdates;
    if (f) {
      effectiveEquipmentClassId = f.equipmentClassId;
      effectiveSubsystemId = f.subsystemId ?? locked.subsystemId;
      up = await db.query(
        `UPDATE operational_case
            SET equipment_class_id = $8,
                subsystem_id = COALESCE($9, subsystem_id),
                subsystem_source_label = COALESCE(NULLIF(btrim($10), ''), subsystem_source_label),
                symptom_text = COALESCE(NULLIF(btrim($11), ''), NULLIF(btrim($12), ''), symptom_text),
                primary_suspected_cause = COALESCE(NULLIF(btrim($13), ''), primary_suspected_cause),
                confirmed_cause = COALESCE(NULLIF(btrim($13), ''), confirmed_cause),
                corrective_action_text = COALESCE(NULLIF(btrim($14), ''), corrective_action_text),
                required_spares_text = COALESCE(NULLIF(btrim($15), ''), required_spares_text),
                observed_outcome = COALESCE($16, observed_outcome),
                case_status = $3,
                approval_count = $4,
                retrieval_eligibility = $5,
                verified_at = CASE WHEN $3 = 'VERIFIED' THEN COALESCE(verified_at, NOW()) ELSE NULL END,
                confirmed_count = confirmed_count + CASE WHEN $3 = 'VERIFIED' THEN 1 ELSE 0 END,
                updated_at = NOW()
          WHERE organization_id = $1
            AND case_id = $2
            AND case_status = $6
            AND approval_count = $7
            AND review_cycle = $17
            AND deleted_at IS NULL
          RETURNING ${CASE_COLUMNS}`,
        [
          organizationId,
          caseId,
          plan.toStatus,
          plan.nextApprovalCount,
          plan.retrievalEligibility,
          plan.fromStatus,
          locked.state.approvalCount,
          f.equipmentClassId,
          f.subsystemId,
          f.subsystemSourceLabel,
          f.symptom,
          f.observation,
          f.probableCause,
          f.actionTaken,
          f.partsUsed,
          f.observedOutcome,
          plan.reviewCycle,
        ],
      );
    } else {
      up = await db.query(
        `UPDATE operational_case
            SET case_status = $3,
                approval_count = $4,
                retrieval_eligibility = $5,
                verified_at = CASE WHEN $3 = 'VERIFIED' THEN COALESCE(verified_at, NOW()) ELSE NULL END,
                confirmed_count = confirmed_count + CASE WHEN $3 = 'VERIFIED' THEN 1 ELSE 0 END,
                updated_at = NOW()
          WHERE organization_id = $1
            AND case_id = $2
            AND case_status = $6
            AND approval_count = $7
            AND review_cycle = $8
            AND deleted_at IS NULL
          RETURNING ${CASE_COLUMNS}`,
        [
          organizationId,
          caseId,
          plan.toStatus,
          plan.nextApprovalCount,
          plan.retrievalEligibility,
          plan.fromStatus,
          locked.state.approvalCount,
          plan.reviewCycle,
        ],
      );
    }
  } else if (decision === 'REJECTED') {
    up = await db.query(
      `UPDATE operational_case
          SET case_status = 'REJECTED',
              verified_at = NULL,
              rejected_count = rejected_count + 1,
              retrieval_eligibility = 'excluded',
              updated_at = NOW()
        WHERE organization_id = $1
          AND case_id = $2
          AND case_status = $3
          AND review_cycle = $4
          AND deleted_at IS NULL
        RETURNING ${CASE_COLUMNS}`,
      [organizationId, caseId, plan.fromStatus, plan.reviewCycle],
    );
  } else {
    up = await db.query(
      `UPDATE operational_case
          SET case_status = 'REVOKED',
              revoked_at = NOW(),
              retrieval_eligibility = 'excluded',
              updated_at = NOW()
        WHERE organization_id = $1
          AND case_id = $2
          AND case_status = 'VERIFIED'
          AND review_cycle = $3
          AND deleted_at IS NULL
        RETURNING ${CASE_COLUMNS}`,
      [organizationId, caseId, plan.reviewCycle],
    );
  }

  if (!up.rows[0]) {
    throw conflict('INVALID_CASE_TRANSITION', 'Case status or approval count changed concurrently. Reload and retry.');
  }

  // 7. Keep case_verification and historical_case synchronized.
  if (plan.finalVerified) {
    await db.query(
      `INSERT INTO case_verification (
         case_id, reviewer, review_date,
         technical_accuracy_status, safety_review_status, measurement_validation_status,
         overall_decision, comments,
         audio_transcript_reviewed, outcome_validated, safety_tier_checked,
         review_duration_ms, edited_fields_json
       )
       VALUES ($1, $2, CURRENT_DATE, 'APPROVED', 'APPROVED', 'APPROVED', $3, $4, $5, $6, $7, $8, $9::jsonb)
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
         review_duration_ms = EXCLUDED.review_duration_ms,
         edited_fields_json = EXCLUDED.edited_fields_json`,
      [
        caseId,
        reviewerId,
        params.hasEdits ? 'APPROVED WITH CHANGES' : 'APPROVED',
        params.comment,
        cl.audio_transcript_reviewed ?? false,
        cl.outcome_validated ?? false,
        cl.safety_tier_checked ?? false,
        params.reviewDurationMs ?? null,
        editedFieldsJson,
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
      [caseId, organizationId, effectiveEquipmentClassId, effectiveSubsystemId],
    );
  } else if (decision === 'REJECTED') {
    await db.query(
      `INSERT INTO case_verification (
         case_id, reviewer, review_date, overall_decision, comments, rejection_reason,
         review_duration_ms, edited_fields_json
       )
       VALUES ($1, $2, CURRENT_DATE, 'REJECTED', $3, $3, $4, $5::jsonb)
       ON CONFLICT (case_id)
       WHERE overall_decision IN ('APPROVED', 'APPROVED WITH CHANGES', 'REJECTED')
       DO UPDATE SET
         reviewer = EXCLUDED.reviewer,
         review_date = EXCLUDED.review_date,
         overall_decision = 'REJECTED',
         comments = EXCLUDED.comments,
         rejection_reason = EXCLUDED.rejection_reason,
         review_duration_ms = EXCLUDED.review_duration_ms,
         edited_fields_json = EXCLUDED.edited_fields_json`,
      [caseId, reviewerId, params.comment, params.reviewDurationMs ?? null, editedFieldsJson],
    );
    await db.query(
      `UPDATE historical_case
          SET status = 'REJECTED',
              embedding = NULL
        WHERE organization_id = $1 AND case_id = $2`,
      [organizationId, caseId],
    );
  } else if (decision === 'REVOKED') {
    // Immediately withdraw vector embedding & status from retrieval in the same transaction.
    await db.query(
      `UPDATE historical_case
          SET status = 'REVOKED',
              embedding = NULL
        WHERE organization_id = $1 AND case_id = $2`,
      [organizationId, caseId],
    );
  }

  // 8. Append-only general audit log.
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
    actor_id: reviewerId,
    actor_role: reviewerRole,
    from_status: plan.fromStatus,
    to_status: plan.toStatus,
    review_cycle: plan.reviewCycle,
    review_stage: plan.reviewStage,
    approval_count: plan.nextApprovalCount,
    required_approvals: plan.requiredApprovals,
    reason: decision === 'APPROVED' ? null : params.comment,
    evidence_count: params.evidence.length,
    // Preserve the actual evidence references in the immutable audit event.
    // The review-history reader consumes evidenceRef; evidenceRefs retains every
    // reference when a reviewer relies on more than one item.
    ...(params.evidence.length > 0
      ? {
          evidenceRef: `${caseId}/${params.evidence[0].kind.toUpperCase()}/${params.evidence[0].id}`,
          evidenceRefs: params.evidence.map(
            (item) => `${caseId}/${item.kind.toUpperCase()}/${item.id}`,
          ),
        }
      : {}),
    ...(params.draftId ? { draft_id: params.draftId } : {}),
  });

  // 9. Read back the persisted decision row.
  const back = await db.query(
    `${DECISION_SELECT} WHERE h.organization_id = $1 AND h.decision_id = $2`,
    [organizationId, decisionId],
  );
  const mappedCase = mapCaseRow(up.rows[0]);
  return {
    case: mappedCase,
    decision: mapDecisionRow(back.rows[0]),
    from_status: plan.fromStatus,
    final_verified: plan.finalVerified,
    caseId: mappedCase.case_id,
    status: mappedCase.case_status,
    approval_count: plan.nextApprovalCount,
    required_approvals: plan.requiredApprovals,
    review_cycle: plan.reviewCycle,
    pending_second_approval: decision === 'APPROVED' && !plan.finalVerified,
  };
}

const contentLocked = () =>
  conflict(
    'CONTENT_LOCKED_PENDING_SECOND_APPROVAL',
    'This case already has one approval, so its content cannot change. Approve it unchanged, or reject it and revise.',
  );

/** Mirrors the COALESCE rules of the approval UPDATE: blank values keep the stored column. */
async function assertContentUnchanged(
  db: Queryable,
  organizationId: string,
  caseId: string,
  f: NonNullable<ApplyCaseDecisionParams['caseFieldUpdates']>,
): Promise<void> {
  const same = await db.query(
    `SELECT 1 FROM operational_case
      WHERE organization_id = $1 AND case_id = $2
        AND equipment_class_id = $3
        AND subsystem_id IS NOT DISTINCT FROM COALESCE($4, subsystem_id)
        AND subsystem_source_label IS NOT DISTINCT FROM COALESCE(NULLIF(btrim($5), ''), subsystem_source_label)
        AND symptom_text IS NOT DISTINCT FROM COALESCE(NULLIF(btrim($6), ''), NULLIF(btrim($7), ''), symptom_text)
        AND primary_suspected_cause IS NOT DISTINCT FROM COALESCE(NULLIF(btrim($8), ''), primary_suspected_cause)
        AND confirmed_cause IS NOT DISTINCT FROM COALESCE(NULLIF(btrim($8), ''), confirmed_cause)
        AND corrective_action_text IS NOT DISTINCT FROM COALESCE(NULLIF(btrim($9), ''), corrective_action_text)
        AND required_spares_text IS NOT DISTINCT FROM COALESCE(NULLIF(btrim($10), ''), required_spares_text)
        AND observed_outcome IS NOT DISTINCT FROM COALESCE($11, observed_outcome)`,
    [
      organizationId, caseId, f.equipmentClassId, f.subsystemId, f.subsystemSourceLabel, f.symptom,
      f.observation, f.probableCause, f.actionTaken, f.partsUsed, f.observedOutcome,
    ],
  );
  if (!same.rows[0]) throw contentLocked();
}

export class PostgresCaseStore implements CaseStore {
  constructor(private readonly pool: PoolLike) {}

  createCase(organizationId: string, actorId: string, input: CreateCaseInput) {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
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

        const riskTier: RiskTier = input.riskTier ?? 'TIER_1';
        const requiredApprovals = riskTier === 'TIER_3' ? 2 : 1;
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
             risk_tier, required_approvals, approval_count, review_cycle,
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
             $38, $39, 0, 1,
             $40, $41, $42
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
            riskTier,
            requiredApprovals,
            input.caseStatus ?? 'DRAFT',
            input.retrievalEligibility ?? 'excluded',
            isUuid(actorId) ? actorId : null,
          ],
        );

        const createdRow = mapCaseRow(ins.rows[0]);
        await auditCase(db, organizationId, actorId, 'CASE_CREATED', createdRow.case_id, {
          case_reference: createdRow.case_reference,
          case_status: createdRow.case_status,
          risk_tier: riskTier,
          required_approvals: requiredApprovals,
          review_cycle: 1,
        });
        return { item: createdRow, created: true };
      }),
    );
  }

  listCases(organizationId: string, filter: CaseListFilter, viewer?: ViewerContext) {
    return withTenant(this.pool, organizationId, async (db) => {
      const hasQuery = Boolean(filter.q);
      const isTechnician = viewer?.role === 'TECHNICIAN';
      const ownerScopedStatus =
        isTechnician &&
        !hasQuery &&
        filter.status !== undefined &&
        ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'REJECTED'].includes(filter.status);
      const ownerScopedMine = isTechnician && !hasQuery && filter.mine === true;

      const enforceVerifiedQuarantine = hasQuery || (isTechnician && !ownerScopedStatus && !ownerScopedMine);
      const ownerFilter = ownerScopedStatus || ownerScopedMine ? viewer!.userId : null;

      const whereSql = `
        WHERE organization_id = $1
          AND deleted_at IS NULL
          AND ($2::text IS NULL OR case_status = $2)
          AND ($3::text IS NULL OR equipment_class_id = $3)
          AND ($4::bigint IS NULL OR subsystem_id = $4)
          AND ($5::text IS NULL OR ${FTS_VECTOR} @@ plainto_tsquery('simple', $5))
          AND ($6::boolean = FALSE OR (case_status = 'VERIFIED' AND retrieval_eligibility = 'eligible'))
          AND ($7::uuid IS NULL OR created_by = $7)
      `;
      const baseParams = [
        organizationId,
        filter.status ?? null,
        filter.equipmentClassId ?? null,
        filter.subsystemId ?? null,
        filter.q ?? null,
        enforceVerifiedQuarantine,
        ownerFilter,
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
          LIMIT $8 OFFSET $9`,
        [...baseParams, filter.limit, filter.offset],
      );

      return {
        items: rowsRes.rows.map((r) => redactCaseForViewer(mapCaseRow(r), viewer)),
        total,
      };
    });
  }

  getCase(organizationId: string, caseId: string, viewer?: ViewerContext) {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT ${CASE_COLUMNS}
           FROM operational_case
          WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL`,
        [organizationId, caseId],
      );
      if (!res.rows[0]) return null;
      const mapped = mapCaseRow(res.rows[0]);
      // Quarantine: technicians cannot probe another user's non-VERIFIED (DRAFT/SUBMITTED/REJECTED/REVOKED) case.
      if (viewer?.role === 'TECHNICIAN' && mapped.case_status !== 'VERIFIED' && mapped.created_by !== viewer.userId) {
        return null;
      }
      return redactCaseForViewer(mapped, viewer);
    });
  }

  patchCase(
    organizationId: string,
    actorId: string,
    actorRole: Role,
    caseId: string,
    patch: PatchCaseInput,
  ) {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
        const locked = await lockCase(db, organizationId, caseId);
        if (!locked) return null;
        const { state } = locked;

        if (state.status === 'VERIFIED' || state.status === 'REJECTED' || state.status === 'REVOKED') {
          throw conflict(
            'INVALID_CASE_TRANSITION',
            `Cases in status ${state.status} cannot be patched directly. Reopen a REJECTED case to DRAFT first or revoke a VERIFIED case.`,
          );
        }
        if (state.status === 'DRAFT') {
          if (state.createdBy !== actorId && actorRole !== 'ADMIN') {
            throw forbidden('Only the case creator or an admin can edit a DRAFT case.');
          }
        } else if (!REVIEWER_ROLES.has(actorRole)) {
          throw forbidden('Only a supervisor, reliability engineer, or admin can edit metadata on a case under review.');
        }
        // Both approvers must sign off on the same content.
        if (state.status !== 'DRAFT' && state.approvalCount > 0) {
          throw contentLocked();
        }

        const sets: string[] = [];
        const values: unknown[] = [organizationId, caseId, state.status, state.reviewCycle];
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

        // Preserve review_cycle, approval_count = 0, and retrieval_eligibility = 'excluded' on DRAFT edits.
        for (const [prop, col] of fieldMap) {
          if (patch[prop] !== undefined) push(col, patch[prop]);
        }
        if (state.status === 'DRAFT') {
          sets.push(`approval_count = 0`);
          sets.push(`retrieval_eligibility = 'excluded'`);
        }
        sets.push('updated_at = NOW()');

        const up = await db.query(
          `UPDATE operational_case
              SET ${sets.join(', ')}
            WHERE organization_id = $1
              AND case_id = $2
              AND case_status = $3
              AND review_cycle = $4
              AND deleted_at IS NULL
            RETURNING ${CASE_COLUMNS}`,
          values,
        );
        if (!up.rows[0]) {
          throw conflict('INVALID_CASE_TRANSITION', 'Case status or review cycle changed concurrently.');
        }

        await auditCase(db, organizationId, actorId, 'CASE_UPDATED', caseId, {
          updated_fields: Object.keys(patch),
          from_status: state.status,
          review_cycle: state.reviewCycle,
          actor_role: actorRole,
        });
        return mapCaseRow(up.rows[0]);
      }),
    );
  }

  softDeleteCase(organizationId: string, actorId: string, caseId: string) {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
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
      }),
    );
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

  approveGuidedStep(
    organizationId: string,
    approverId: string,
    approverRole: ReviewerRole,
    caseId: string,
    input: ApproveGuidedStepInput,
  ): Promise<GuidedStepApproval | null> {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
        const locked = await lockCase(db, organizationId, caseId);
        if (!locked) return null;
        if (locked.state.createdBy === approverId) {
          throw new ApiError(403, 'SELF_APPROVAL_PROHIBITED', 'Reviewers cannot approve steps on a case they created.');
        }
        const approval = { ...input, review_cycle: locked.state.reviewCycle };
        await auditCase(db, organizationId, approverId, 'TIER3_STEP_APPROVED', caseId, {
          ...approval,
          actor_role: approverRole,
        });
        return { case_id: caseId, approved_by: approverId, ...approval };
      }),
    );
  }

  insertGuidedStep(
    organizationId: string,
    actorId: string,
    caseId: string,
    input: LogGuidedStepInput,
  ): Promise<GuidedSessionStepRow> {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
        // Row lock makes each recorded approval single-use under concurrent requests.
        const locked = await lockCase(db, organizationId, caseId);
        if (!locked) throw notFound('Case not found.', 'CASE_NOT_FOUND');

        // The client's tier is not trusted: a check known to need approval keeps needing it.
        const known = await db.query(
          `SELECT 1 FROM troubleshooting_step ts
             JOIN operational_case c ON c.case_id = ts.case_id
            WHERE c.organization_id = $1 AND c.equipment_class_id = $3
              AND (ts.tier = 3 OR ts.supervisor_approval_required)
              AND lower(btrim(ts.check_measurement)) = lower(btrim($4))
           UNION ALL
           SELECT 1 FROM audit_log
            WHERE organization_id = $1 AND entity_type = 'operational_case' AND entity_id = $2
              AND action = 'AI_CHECK_PROPOSED' AND details->>'requires_supervisor_approval' = 'true'
              AND lower(btrim(details->>'check_title')) = lower(btrim($4))
           LIMIT 1`,
          [organizationId, caseId, locked.equipmentClassId, input.recommended_check],
        );
        const requiresApproval = input.tier === 3 || Boolean(known.rows[0]);
        if (requiresApproval) {
          if (!input.supervisor_preapproved_by) {
            throw new ApiError(
              403,
              'TIER3_SUPERVISOR_APPROVAL_REQUIRED',
              'Tier 3 intrusive actions require explicit pre-approval from a supervisor, reliability engineer, or admin.',
            );
          }
          if (input.supervisor_preapproved_by.toLowerCase() === actorId.toLowerCase()) {
            throw new ApiError(
              403,
              'SELF_APPROVAL_PROHIBITED',
              'A user cannot pre-approve their own Tier 3 guided troubleshooting step.',
            );
          }
          const approverRes = await db.query(
            `SELECT user_id, role, is_active
               FROM app_user
              WHERE organization_id = $1
                AND user_id = $2
                AND is_active = TRUE
                AND role IN ('SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN')`,
            [organizationId, input.supervisor_preapproved_by],
          );
          if (!approverRes.rows[0]) {
            throw new ApiError(
              403,
              'TIER3_SUPERVISOR_APPROVAL_REQUIRED',
              'supervisor_preapproved_by must be an active supervisor, reliability engineer, or admin in the same organization.',
            );
          }

          // Naming an approver is not enough: that approver must have recorded this exact step.
          const unused = await db.query(
            `SELECT 1 WHERE
               (SELECT count(*) FROM audit_log
                 WHERE organization_id = $1 AND entity_type = 'operational_case' AND entity_id = $2::text
                   AND action = 'TIER3_STEP_APPROVED' AND actor = $3::text
                   AND details->>'review_cycle' = $7::text AND details->>'step_order' = $4::text
                   AND details->>'recommended_check' = $5 AND details->>'procedure_text' = $6)
             > (SELECT count(*) FROM guided_session_step
                 WHERE organization_id = $1 AND case_id = $2::uuid AND supervisor_preapproved_by::text = $3::text
                   AND step_order = $4::int AND recommended_check = $5 AND procedure_text = $6)`,
            [
              organizationId, caseId, input.supervisor_preapproved_by, input.step_order,
              input.recommended_check, input.procedure_text, locked.state.reviewCycle,
            ],
          );
          if (!unused.rows[0]) {
            throw new ApiError(
              403,
              'TIER3_SUPERVISOR_APPROVAL_REQUIRED',
              'No unused approval from this supervisor matches this step (POST /cases/:id/troubleshoot/approvals).',
            );
          }
        }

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
          requires_supervisor_approval: requiresApproval,
          supervisor_preapproved_by: input.supervisor_preapproved_by,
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
      }),
    );
  }

  resolveCase(
    organizationId: string,
    actorId: string,
    actorRole: Role,
    caseId: string,
    input: ResolveCaseInput,
  ): Promise<OperationalCaseRow | null> {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
        const locked = await lockCase(db, organizationId, caseId);
        if (!locked) return null;
        const { state } = locked;

        if (state.status !== 'DRAFT') {
          throw conflict(
            'INVALID_CASE_TRANSITION',
            `Only a DRAFT case can be resolved and submitted for review (current status: ${state.status}).`,
          );
        }
        if (state.createdBy !== actorId && actorRole !== 'ADMIN') {
          throw forbidden('Only the case creator or an admin can resolve and submit this DRAFT case.');
        }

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
                  case_status = 'SUBMITTED',
                  approval_count = 0,
                  verified_at = NULL,
                  retrieval_eligibility = 'excluded',
                  updated_at = NOW()
            WHERE organization_id = $5
              AND case_id = $6
              AND case_status = 'DRAFT'
              AND review_cycle = $7
              AND deleted_at IS NULL
            RETURNING ${CASE_COLUMNS}`,
          [
            input.confirmed_root_cause,
            input.repair_action_taken,
            input.outcome,
            verificationSummary,
            organizationId,
            caseId,
            state.reviewCycle,
          ],
        );
        if (!up.rows[0]) {
          throw conflict('INVALID_CASE_TRANSITION', 'Case status or review cycle changed concurrently.');
        }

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
          actor_id: actorId,
          actor_role: actorRole,
          from_status: 'DRAFT',
          to_status: 'SUBMITTED',
          review_cycle: state.reviewCycle,
          outcome: input.outcome,
          case_status: 'SUBMITTED',
          retrieval_eligibility: 'excluded',
        });

        return mapCaseRow(up.rows[0]);
      }),
    );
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

  submitCase(
    organizationId: string,
    actorId: string,
    actorRole: string,
    caseId: string,
    options?: { requireReopened?: boolean },
  ): Promise<CaseSubmitResult | null> {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
        const locked = await lockCase(db, organizationId, caseId);
        if (!locked) return null;
        const { state } = locked;

        if (state.createdBy !== actorId && actorRole !== 'ADMIN') {
          throw forbidden('Only the original case creator or an admin can submit this case.');
        }
        if (options?.requireReopened && state.status === 'DRAFT' && state.reviewCycle <= 1) {
          throw conflict('INVALID_CASE_TRANSITION', 'Only a reopened case can be resubmitted. Use /submit for an initial draft.');
        }
        const plan = planSubmit(state);

        const up = await db.query(
          `UPDATE operational_case
              SET case_status = 'SUBMITTED',
                  review_cycle = $3,
                  approval_count = 0,
                  verified_at = NULL,
                  revoked_at = NULL,
                  retrieval_eligibility = 'excluded',
                  updated_at = NOW()
            WHERE organization_id = $1
              AND case_id = $2
              AND case_status = $4
              AND review_cycle = $5
              AND deleted_at IS NULL
            RETURNING ${CASE_COLUMNS}`,
          [organizationId, caseId, plan.reviewCycle, plan.fromStatus, state.reviewCycle],
        );
        if (!up.rows[0]) {
          throw conflict('INVALID_CASE_TRANSITION', 'Case status or review cycle changed concurrently.');
        }

        const mapped = mapCaseRow(up.rows[0]);
        await auditCase(
          db,
          organizationId,
          actorId,
          plan.isResubmission ? 'CASE_RESUBMITTED' : 'CASE_SUBMITTED',
          caseId,
          {
            actor_id: actorId,
            actor_role: actorRole,
            from_status: plan.fromStatus,
            to_status: 'SUBMITTED',
            previous_review_cycle: state.reviewCycle,
            review_cycle: plan.reviewCycle,
            resubmission: plan.isResubmission,
          },
        );
        return {
          case: mapped,
          from_status: plan.fromStatus,
          review_cycle: plan.reviewCycle,
          caseId: mapped.case_id,
          status: mapped.case_status,
          approval_count: 0,
          required_approvals: state.requiredApprovals,
        };
      }),
    );
  }

  reopenCase(
    organizationId: string,
    actorId: string,
    actorRole: string,
    caseId: string,
  ): Promise<CaseReopenResult | null> {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, async (db) => {
        const locked = await lockCase(db, organizationId, caseId);
        if (!locked) return null;
        const { state } = locked;

        // Status check first so double-reopen returns 409; non-creator on REJECTED returns 403.
        const plan = planReopen(state);
        if (state.createdBy !== actorId && actorRole !== 'ADMIN') {
          throw forbidden('Only the original technician or an admin can reopen this rejected case.');
        }

        const up = await db.query(
          `UPDATE operational_case
              SET case_status = 'DRAFT',
                  review_cycle = review_cycle + 1,
                  approval_count = 0,
                  verified_at = NULL,
                  retrieval_eligibility = 'excluded',
                  updated_at = NOW()
            WHERE organization_id = $1
              AND case_id = $2
              AND case_status = 'REJECTED'
              AND review_cycle = $3
              AND deleted_at IS NULL
            RETURNING ${CASE_COLUMNS}`,
          [organizationId, caseId, state.reviewCycle],
        );
        if (!up.rows[0]) {
          throw conflict('INVALID_CASE_TRANSITION', 'Case status or review cycle changed concurrently.');
        }

        const mapped = mapCaseRow(up.rows[0]);
        await auditCase(db, organizationId, actorId, 'CASE_REOPENED', caseId, {
          actor_id: actorId,
          actor_role: actorRole,
          from_status: 'REJECTED',
          to_status: 'DRAFT',
          previous_review_cycle: state.reviewCycle,
          new_review_cycle: plan.reviewCycle,
          review_cycle: plan.reviewCycle,
        });
        return {
          case: mapped,
          from_status: 'REJECTED',
          previous_review_cycle: state.reviewCycle,
          review_cycle: plan.reviewCycle,
          caseId: mapped.case_id,
          status: mapped.case_status,
          approval_count: 0,
          required_approvals: state.requiredApprovals,
        };
      }),
    );
  }

  decideCase(
    organizationId: string,
    reviewerId: string,
    reviewerRole: ReviewerRole,
    caseId: string,
    decision: ReviewDecision,
    input: ReviewDecisionInput,
  ): Promise<CaseDecisionResult | null> {
    return withMappedPgErrors(() =>
      withTenant(this.pool, organizationId, (db) =>
        applyCaseDecisionInTx(db, {
          organizationId,
          caseId,
          reviewerId,
          reviewerRole,
          decision,
          comment: input.comment,
          evidence: input.evidence,
          checklist: input.checklist,
          reviewDurationMs: input.reviewDurationMs,
        }),
      ),
    );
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

  getReviewQueue(organizationId: string, limit: number, offset: number): Promise<ReviewQueueResult> {
    return withTenant(this.pool, organizationId, async (db) => {
      const where = `
        FROM operational_case c
        WHERE c.organization_id = $1
          AND c.case_status IN ('SUBMITTED', 'UNDER_REVIEW')
          AND c.deleted_at IS NULL
      `;
      const countRes = await db.query(`SELECT COUNT(*)::int AS total ${where}`, [organizationId]);
      const total = Number(countRes.rows[0]?.total ?? 0);

      const rowsRes = await db.query(
        `SELECT c.case_id, c.case_reference, c.case_title, c.symptom_text,
                c.equipment_class_id, c.subsystem_id, c.case_status,
                c.risk_tier, c.required_approvals, c.approval_count, c.review_cycle,
                c.created_by, c.retrieval_eligibility, c.status_updated_at
           ${where}
          ORDER BY c.status_updated_at ASC, c.updated_at ASC, c.case_id
          LIMIT $2 OFFSET $3`,
        [organizationId, limit, offset],
      );
      const items: ReviewQueueItem[] = rowsRes.rows.map((r) => ({
        case_id: r.case_id,
        case_reference: r.case_reference,
        case_title: r.case_title ?? null,
        symptom_text: r.symptom_text,
        equipment_class_id: r.equipment_class_id,
        subsystem_id: r.subsystem_id == null ? null : Number(r.subsystem_id),
        case_status: r.case_status,
        risk_tier: (r.risk_tier ?? 'TIER_1') as RiskTier,
        required_approvals: Number(r.required_approvals ?? 1),
        approval_count: Number(r.approval_count ?? 0),
        review_cycle: Number(r.review_cycle ?? 1),
        created_by: r.created_by ?? null,
        retrieval_eligibility: r.retrieval_eligibility,
        status_updated_at: iso(r.status_updated_at),
      }));

      return { items, total, count: items.length, limit, offset };
    });
  }

  getReviewDetail(
    organizationId: string,
    viewer: { userId: string; organizationId: string; role: Role },
    caseId: string,
  ): Promise<CaseReviewDetail | null> {
    return withTenant(this.pool, organizationId, async (db) => {
      const { rows } = await db.query(
        `SELECT c.case_id, c.case_reference, c.case_title, c.symptom_text,
                c.equipment_class_id, c.subsystem_id::float8 AS subsystem_id,
                c.case_status, c.retrieval_eligibility,
                c.risk_tier, c.required_approvals, c.approval_count, c.review_cycle,
                c.created_by, m.model_designation, c.verification_duration_seconds
           FROM operational_case c
           ${modelJoin}
          WHERE c.organization_id = $1
            AND c.case_id = $2
            AND c.deleted_at IS NULL
          FOR SHARE OF c`,
        [organizationId, caseId],
      );
      if (!rows[0]) return null;
      const current = rows[0];

      const [historyRes, decisionsRes, evidence, steps] = await Promise.all([
        db.query(
          `SELECT substr(action, 6) AS action,
                  actor AS actor_id,
                  created_at AS recorded_at,
                  details->>'evidenceRef' AS "evidenceRef",
                  details->>'note' AS note,
                  details->>'reason' AS reason,
                  details->>'outcome' AS outcome,
                  NULLIF(details->>'previous_review_cycle', '')::int AS previous_review_cycle,
                  NULLIF(details->>'new_review_cycle', '')::int AS new_review_cycle
             FROM audit_log
            WHERE organization_id = $1
              AND entity_id = $2
              AND entity_type = 'operational_case'
              AND action IN (
                'CASE_SUBMITTED',
                'CASE_SUBMITTED_FOR_VERIFICATION',
                'CASE_APPROVAL_RECORDED',
                'CASE_VERIFIED',
                'CASE_REJECTED',
                'CASE_REOPENED',
                'CASE_RESUBMITTED',
                'CASE_REVOKED'
              )
            ORDER BY audit_id`,
          [organizationId, caseId],
        ),
        db.query(
          `${DECISION_SELECT}
            WHERE h.organization_id = $1 AND h.case_id = $2
            ORDER BY h.decided_at DESC, h.decision_id`,
          [organizationId, caseId],
        ),
        readEvidence(db, viewer, caseId),
        readSteps(db, caseId, true),
      ]);

      const decisions = decisionsRes.rows.map(mapDecisionRow);
      const currentCycle = Number(current.review_cycle ?? 1);
      const isCreator = Boolean(current.created_by && current.created_by === viewer.userId);
      const alreadyApprovedThisCycle = decisions.some(
        (d) => d.review_cycle === currentCycle && d.decision === 'APPROVED' && d.reviewer_id === viewer.userId,
      );

      const allowedActions: Array<'VERIFY' | 'REJECT' | 'REVOKE' | 'REOPEN'> = [];
      if (REVIEWER_ROLES.has(viewer.role)) {
        if (['SUBMITTED', 'UNDER_REVIEW'].includes(current.case_status) && !isCreator) {
          if (!alreadyApprovedThisCycle) allowedActions.push('VERIFY');
          allowedActions.push('REJECT');
        } else if (current.case_status === 'VERIFIED' && !isCreator) {
          allowedActions.push('REVOKE');
        }
      }
      if (current.case_status === 'REJECTED' && (isCreator || viewer.role === 'ADMIN')) {
        allowedActions.push('REOPEN');
      }

      return {
        case_id: current.case_id,
        case_reference: current.case_reference,
        case_title: current.case_title ?? null,
        symptom_text: current.symptom_text,
        equipment_class_id: current.equipment_class_id,
        subsystem_id: current.subsystem_id == null ? null : Number(current.subsystem_id),
        case_status: current.case_status,
        retrieval_eligibility: current.retrieval_eligibility,
        risk_tier: (current.risk_tier ?? 'TIER_1') as RiskTier,
        required_approvals: Number(current.required_approvals ?? 1),
        approval_count: Number(current.approval_count ?? 0),
        review_cycle: currentCycle,
        created_by: current.created_by ?? null,
        model_designation: current.model_designation ?? null,
        verification_duration_seconds: current.verification_duration_seconds ?? null,
        evidence,
        steps,
        outcome: historyRes.rows.find((e: { action: string }) => e.action === 'VERIFIED')?.outcome ?? null,
        allowed_actions: allowedActions,
        history: historyRes.rows.map((h: any) => ({
          action: h.action,
          actor_id: h.actor_id ?? null,
          recorded_at: iso(h.recorded_at),
          evidenceRef: h.evidenceRef ?? null,
          note: h.note ?? null,
          reason: h.reason ?? null,
          outcome: h.outcome ?? null,
          previous_review_cycle: h.previous_review_cycle ?? null,
          new_review_cycle: h.new_review_cycle ?? null,
        })),
        decisions,
      };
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
