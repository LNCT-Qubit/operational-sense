import type { Role } from '../../middleware/auth';

export type CaseStatus = 'DRAFT' | 'SUBMITTED' | 'UNDER_REVIEW' | 'VERIFIED' | 'REJECTED' | 'REVOKED';
export type RetrievalEligibility = 'demo_only_until_expert_review' | 'eligible' | 'excluded';
export type RiskTier = 'TIER_1' | 'TIER_2' | 'TIER_3';
export type SourceReliability = 'A' | 'B' | 'C' | 'D';
export type ObservedOutcome = 'RESOLVED' | 'PARTIALLY_RESOLVED' | 'NOT_RESOLVED';
export type GuidedStepResult = 'NORMAL' | 'ABNORMAL' | 'UNABLE_TO_VERIFY';

export interface ViewerContext {
  userId: string;
  role: Role;
}

export interface OperationalCaseRow {
  case_id: string;
  case_reference: string;
  organization_id: string;
  client_capture_id: string | null;
  equipment_class_id: string;
  subsystem_id: number | null;
  subsystem_source_label: string | null;
  component_name: string | null;
  equipment_model_id: string | null;
  asset_id: number | null;
  plant_facility: string | null;
  production_line: string | null;
  case_title: string | null;
  symptom_category: string | null;
  symptom_text: string;
  symptom_structured: string | null;
  operating_status: string | null;
  symptom_frequency: string | null;
  severity_proposed: string | null;
  primary_suspected_cause: string | null;
  alternative_causes: string | null;
  confirmed_cause: string | null;
  root_cause_confirmation: string | null;
  failure_mechanism: string | null;
  failure_effect: string | null;
  differential_diagnosis: string | null;
  corrective_action_text: string | null;
  required_spares_text: string | null;
  post_repair_verification: string | null;
  acceptance_criteria: string | null;
  recurrence_prevention: string | null;
  early_warning: string | null;
  case_origin: string | null;
  evidence_type: string | null;
  source_reliability: SourceReliability | null;
  is_synthetic: boolean;
  model_is_illustrative: boolean;
  needs_depth_expansion: boolean;
  case_status: CaseStatus;
  retrieval_eligibility: RetrievalEligibility;
  risk_tier?: RiskTier;
  required_approvals?: number;
  approval_count?: number;
  review_cycle?: number;
  created_by?: string | null;
  verified_at?: string | null;
  revoked_at?: string | null;
  status_updated_at?: string;
  verification_duration_seconds: number | null;
  observed_outcome?: ObservedOutcome | null;
  confirmed_count?: number;
  rejected_count?: number;
  collision_cluster_id?: string | null;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
  rank?: number;
}

export interface CreateCaseInput {
  caseReference?: string;
  clientCaptureId?: string | null;
  equipmentClassId: string;
  subsystemId?: number | null;
  subsystemSourceLabel?: string | null;
  componentName?: string | null;
  equipmentModelId?: string | null;
  assetId?: number | null;
  plantFacility?: string | null;
  productionLine?: string | null;
  caseTitle?: string | null;
  symptomCategory?: string | null;
  symptomText: string;
  symptomStructured?: string | null;
  operatingStatus?: string | null;
  symptomFrequency?: string | null;
  severityProposed?: string | null;
  primarySuspectedCause?: string | null;
  alternativeCauses?: string | null;
  confirmedCause?: string | null;
  rootCauseConfirmation?: string | null;
  failureMechanism?: string | null;
  failureEffect?: string | null;
  differentialDiagnosis?: string | null;
  correctiveActionText?: string | null;
  requiredSparesText?: string | null;
  postRepairVerification?: string | null;
  acceptanceCriteria?: string | null;
  recurrencePrevention?: string | null;
  earlyWarning?: string | null;
  caseOrigin?: string | null;
  evidenceType?: string | null;
  sourceReliability?: SourceReliability | null;
  isSynthetic?: boolean;
  modelIsIllustrative?: boolean;
  needsDepthExpansion?: boolean;
  riskTier?: RiskTier;
  caseStatus?: CaseStatus;
  retrievalEligibility?: RetrievalEligibility;
}

/** Lifecycle fields (status, eligibility, riskTier) are changed ONLY through the lifecycle methods, never by a generic patch. */
export type PatchCaseInput = Partial<Omit<CreateCaseInput, 'caseStatus' | 'retrievalEligibility' | 'riskTier'>>;

export interface CaseListFilter {
  limit: number;
  offset: number;
  status?: CaseStatus;
  equipmentClassId?: string;
  subsystemId?: number;
  q?: string;
  mine?: boolean;
}

export interface GuidedSessionStepRow {
  session_step_id: string;
  organization_id: string;
  case_id: string;
  step_order: number;
  tier: 1 | 2 | 3;
  recommended_check: string;
  procedure_text: string;
  cited_case_ids: string[];
  differentiates_between: string[];
  requires_supervisor_approval: boolean;
  supervisor_preapproved_by: string | null;
  technician_result: GuidedStepResult;
  measurement_json: Record<string, unknown>;
  technician_notes: string | null;
  performed_by: string;
  created_at: string;
}

export interface CandidateTroubleshootingStep {
  step_id: number;
  case_id: string;
  case_reference: string;
  step_number: number;
  tier: 1 | 2 | 3;
  diagnostic_question: string | null;
  check_measurement: string;
  expected_observation: string | null;
  safety_warning: string | null;
  supervisor_approval_required: boolean;
  primary_suspected_cause: string | null;
  confirmed_cause: string | null;
}

export interface NextCheckProposal {
  safety_banner: string;
  step_order: number;
  tier: 1 | 2 | 3;
  requires_supervisor_approval: boolean;
  check_title: string;
  procedure: string;
  safety_warning: string | null;
  cited_case_ids: string[];
  differentiates_between: string[];
  can_proceed_to_resolution: boolean;
}

export interface LogGuidedStepInput {
  step_order: number;
  tier: 1 | 2 | 3;
  recommended_check: string;
  procedure_text: string;
  cited_case_ids: string[];
  differentiates_between: string[];
  supervisor_preapproved_by: string | null;
  technician_result: GuidedStepResult;
  measurement_json: Record<string, unknown>;
  technician_notes: string | null;
}

export interface ResolveCaseInput {
  confirmed_root_cause: string;
  repair_action_taken: string;
  outcome: ObservedOutcome;
  verification_photo_url: string | null;
  post_repair_notes: string | null;
}

export interface SupervisorDashboardSummary {
  kpis: {
    pending_review: number;
    approved_cases: number;
    rejected_drafts: number;
    verified_this_shift: number;
  };
  urgent_pending: Array<{
    draft_id: string;
    equipment: string;
    symptom: string;
    capture_mode: string;
    created_by: string;
    created_at: string;
  }>;
  recent_activity: Array<{
    audit_id: number;
    actor: string | null;
    action: string;
    entity_type: string;
    entity_id: string | null;
    details: Record<string, unknown>;
    created_at: string;
  }>;
}

// ---------------------------------------------------------------------------------------------
// S3-09 / Migration 019 lifecycle / audit types
// ---------------------------------------------------------------------------------------------

export type ReviewDecision = 'APPROVED' | 'REJECTED' | 'REVOKED';
export type ReviewerRole = 'SUPERVISOR' | 'RELIABILITY_ENGINEER' | 'ADMIN';
export type EvidenceKind = 'media' | 'attachment' | 'recording';

/** Case state read under a row lock; input to the pure lifecycle planner. */
export interface LockedCaseState {
  status: CaseStatus;
  riskTier?: RiskTier;
  requiredApprovals: number;
  approvalCount: number;
  reviewCycle: number;
  createdBy: string | null;
}

/** One piece of evidence the reviewer relied on. Exactly one id per reference (DB: chk_decision_evidence_single_ref). */
export interface DecisionEvidenceRef {
  kind: EvidenceKind;
  id: string;
  note?: string | null;
}

export interface ReviewChecklist {
  post_repair_verified?: boolean;
  audio_transcript_reviewed?: boolean;
  outcome_validated?: boolean;
  safety_tier_checked?: boolean;
}

export interface ReviewDecisionInput {
  /** Required (>= 10 chars) for REJECTED and REVOKED; optional note for APPROVED. */
  comment: string | null;
  /** Canonical single evidenceRef and legacy array formats are normalized into this list. */
  evidence: DecisionEvidenceRef[];
  checklist?: ReviewChecklist;
  reviewDurationMs?: number;
}

export interface CaseDecisionEvidenceRow {
  evidence_link_id: string;
  media_id: string | null;
  attachment_id: string | null;
  recording_id: string | null;
  note: string | null;
}

export interface CaseDecisionRow {
  decision_id: string;
  case_id: string;
  reviewer_id: string;
  reviewer_role: ReviewerRole;
  decision: ReviewDecision | 'CHANGES_REQUESTED';
  review_stage: 1 | 2;
  review_cycle: number;
  post_repair_verified: boolean;
  audio_transcript_reviewed: boolean;
  outcome_validated: boolean;
  safety_tier_checked: boolean;
  review_duration_ms: number | null;
  comments: string | null;
  decided_at: string;
  evidence: CaseDecisionEvidenceRow[];
}

export interface CaseDecisionResult {
  case: OperationalCaseRow;
  decision: CaseDecisionRow;
  from_status: CaseStatus;
  /** True only when this approval completed verification (Tier 3 needs two approvals). */
  final_verified: boolean;
  caseId?: string;
  status?: CaseStatus;
  approval_count?: number;
  required_approvals?: number;
  review_cycle?: number;
  pending_second_approval?: boolean;
}

export interface CaseSubmitResult {
  case: OperationalCaseRow;
  from_status: CaseStatus;
  review_cycle: number;
  caseId?: string;
  status?: CaseStatus;
  approval_count?: number;
  required_approvals?: number;
}

export interface CaseReopenResult {
  case: OperationalCaseRow;
  from_status: CaseStatus;
  previous_review_cycle: number;
  review_cycle: number;
  caseId: string;
  status: CaseStatus;
  approval_count: number;
  required_approvals: number;
}

export interface ReviewQueueItem {
  case_id: string;
  case_reference: string;
  case_title: string | null;
  symptom_text: string;
  equipment_class_id: string;
  subsystem_id: number | null;
  case_status: CaseStatus;
  risk_tier: RiskTier;
  required_approvals: number;
  approval_count: number;
  review_cycle: number;
  created_by: string | null;
  retrieval_eligibility: RetrievalEligibility;
  status_updated_at: string;
}

export interface ReviewQueueResult {
  items: ReviewQueueItem[];
  total: number;
  count: number;
  limit: number;
  offset: number;
}

export interface CaseReviewDetail {
  case_id: string;
  case_reference: string;
  case_title: string | null;
  symptom_text: string;
  equipment_class_id: string;
  subsystem_id: number | null;
  case_status: CaseStatus;
  retrieval_eligibility: RetrievalEligibility;
  risk_tier: RiskTier;
  required_approvals: number;
  approval_count: number;
  review_cycle: number;
  created_by: string | null;
  model_designation: string | null;
  verification_duration_seconds: number | null;
  evidence: unknown[];
  steps: unknown[];
  outcome: string | null;
  allowed_actions: Array<'VERIFY' | 'REJECT' | 'REVOKE' | 'REOPEN'>;
  history: Array<{
    action: string;
    actor_id: string | null;
    recorded_at: string;
    evidenceRef: string | null;
    note: string | null;
    reason: string | null;
    outcome: string | null;
    previous_review_cycle: number | null;
    new_review_cycle: number | null;
  }>;
  decisions: CaseDecisionRow[];
}

export interface CaseStore {
  approveGuidedStep(
    organizationId: string,
    approverId: string,
    approverRole: ReviewerRole,
    caseId: string,
    input: ApproveGuidedStepInput,
  ): Promise<GuidedStepApproval | null>;
  createCase(
    organizationId: string,
    actorId: string,
    input: CreateCaseInput,
  ): Promise<{ item: OperationalCaseRow; created: boolean }>;
  listCases(
    organizationId: string,
    filter: CaseListFilter,
    viewer?: ViewerContext,
  ): Promise<{ items: OperationalCaseRow[]; total: number }>;
  getCase(organizationId: string, caseId: string, viewer?: ViewerContext): Promise<OperationalCaseRow | null>;
  patchCase(
    organizationId: string,
    actorId: string,
    actorRole: Role,
    caseId: string,
    patch: PatchCaseInput,
  ): Promise<OperationalCaseRow | null>;
  softDeleteCase(organizationId: string, actorId: string, caseId: string): Promise<boolean>;
  listGuidedSteps(organizationId: string, caseId: string): Promise<GuidedSessionStepRow[]>;
  listCandidateSteps(
    organizationId: string,
    equipmentClassId: string,
    subsystemId: number | null,
  ): Promise<CandidateTroubleshootingStep[]>;
  insertGuidedStep(
    organizationId: string,
    actorId: string,
    caseId: string,
    input: LogGuidedStepInput,
  ): Promise<GuidedSessionStepRow>;
  resolveCase(
    organizationId: string,
    actorId: string,
    actorRole: Role,
    caseId: string,
    input: ResolveCaseInput,
  ): Promise<OperationalCaseRow | null>;
  logCaseAudit(
    organizationId: string,
    actorId: string,
    caseId: string,
    action: string,
    details: Record<string, unknown>,
  ): Promise<void>;
  getSupervisorDashboard(organizationId: string): Promise<SupervisorDashboardSummary>;
  /** DRAFT -> SUBMITTED, or REVOKED -> SUBMITTED (new review cycle). Returns null if the case does not exist. */
  submitCase(
    organizationId: string,
    actorId: string,
    actorRole: string,
    caseId: string,
    options?: { requireReopened?: boolean },
  ): Promise<CaseSubmitResult | null>;
  /** REJECTED -> DRAFT (review_cycle + 1, approval_count = 0, excluded). Returns null if not found. */
  reopenCase(
    organizationId: string,
    actorId: string,
    actorRole: string,
    caseId: string,
  ): Promise<CaseReopenResult | null>;
  /**
   * Applies ONE reviewer decision atomically: locks the case, validates the transition, verifies evidence,
   * inserts case_decision_history BEFORE updating operational_case, links case_decision_evidence, and writes audit_log.
   */
  decideCase(
    organizationId: string,
    reviewerId: string,
    reviewerRole: ReviewerRole,
    caseId: string,
    decision: ReviewDecision,
    input: ReviewDecisionInput,
  ): Promise<CaseDecisionResult | null>;
  listDecisions(organizationId: string, caseId: string): Promise<CaseDecisionRow[]>;
  getReviewQueue(organizationId: string, limit: number, offset: number): Promise<ReviewQueueResult>;
  getReviewDetail(
    organizationId: string,
    viewer: { userId: string; organizationId: string; role: Role },
    caseId: string,
  ): Promise<CaseReviewDetail | null>;
}

/** A supervisor’s approval of one exact guided step, recorded in audit_log. */
export interface ApproveGuidedStepInput {
  step_order: number;
  recommended_check: string;
  procedure_text: string;
}

export interface GuidedStepApproval extends ApproveGuidedStepInput {
  case_id: string;
  approved_by: string;
  review_cycle: number;
}
