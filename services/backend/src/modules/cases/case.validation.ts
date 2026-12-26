import { badRequest } from '../../http/errors';
import { compileValidator } from '../../http/validation';
import { isUuid } from '../../middleware/auth';
import { requireReason } from './case-lifecycle';
import type {
  CaseStatus,
  CreateCaseInput,
  DecisionEvidenceRef,
  EvidenceKind,
  GuidedStepResult,
  ApproveGuidedStepInput,
  LogGuidedStepInput,
  ObservedOutcome,
  PatchCaseInput,
  ResolveCaseInput,
  RetrievalEligibility,
  ReviewDecision,
  ReviewDecisionInput,
  RiskTier,
  SourceReliability,
} from './case.types';

const CASE_STATUSES: CaseStatus[] = ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'VERIFIED', 'REJECTED', 'REVOKED'];
const ELIGIBILITIES: RetrievalEligibility[] = ['demo_only_until_expert_review', 'eligible', 'excluded'];
const RISK_TIERS: RiskTier[] = ['TIER_1', 'TIER_2', 'TIER_3'];
const RELIABILITIES: SourceReliability[] = ['A', 'B', 'C', 'D'];

const PREFIXED_EVIDENCE_MAP: Readonly<Record<string, EvidenceKind>> = {
  media_: 'media',
  att_: 'attachment',
  rec_: 'recording',
};

const OPTIONAL_TEXT = { type: ['string', 'null'], maxLength: 4000 };

const CASE_PROPS = {
  caseReference: { type: 'string', minLength: 1, maxLength: 120 },
  clientCaptureId: { type: ['string', 'null'] },
  equipmentClassId: { type: 'string', minLength: 1, maxLength: 100 },
  subsystemId: { type: ['integer', 'null'], minimum: 1 },
  subsystemSourceLabel: OPTIONAL_TEXT,
  componentName: OPTIONAL_TEXT,
  equipmentModelId: { type: ['string', 'null'] },
  assetId: { type: ['integer', 'null'], minimum: 1 },
  plantFacility: OPTIONAL_TEXT,
  productionLine: OPTIONAL_TEXT,
  caseTitle: { type: ['string', 'null'], maxLength: 300 },
  symptomCategory: OPTIONAL_TEXT,
  symptomText: { type: 'string', minLength: 1, maxLength: 4000 },
  symptomStructured: OPTIONAL_TEXT,
  operatingStatus: OPTIONAL_TEXT,
  symptomFrequency: OPTIONAL_TEXT,
  severityProposed: OPTIONAL_TEXT,
  primarySuspectedCause: OPTIONAL_TEXT,
  alternativeCauses: OPTIONAL_TEXT,
  confirmedCause: OPTIONAL_TEXT,
  rootCauseConfirmation: OPTIONAL_TEXT,
  failureMechanism: OPTIONAL_TEXT,
  failureEffect: OPTIONAL_TEXT,
  differentialDiagnosis: OPTIONAL_TEXT,
  correctiveActionText: OPTIONAL_TEXT,
  requiredSparesText: OPTIONAL_TEXT,
  postRepairVerification: OPTIONAL_TEXT,
  acceptanceCriteria: OPTIONAL_TEXT,
  recurrencePrevention: OPTIONAL_TEXT,
  earlyWarning: OPTIONAL_TEXT,
  caseOrigin: OPTIONAL_TEXT,
  evidenceType: OPTIONAL_TEXT,
  sourceReliability: { type: ['string', 'null'], enum: [...RELIABILITIES, null] },
  isSynthetic: { type: 'boolean' },
  modelIsIllustrative: { type: 'boolean' },
  needsDepthExpansion: { type: 'boolean' },
  riskTier: { type: 'string', enum: RISK_TIERS },
  caseStatus: { type: 'string', enum: CASE_STATUSES },
  retrievalEligibility: { type: 'string', enum: ELIGIBILITIES },
};

const CREATE_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['equipmentClassId', 'symptomText'],
  properties: CASE_PROPS,
};

// Lifecycle fields can never be changed through a generic patch (see validatePatchCase).
const {
  caseStatus: _omitStatus,
  retrievalEligibility: _omitEligibility,
  riskTier: _omitRiskTier,
  ...PATCH_PROPS
} = CASE_PROPS;

const PATCH_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  minProperties: 1,
  properties: PATCH_PROPS,
};

const validateCreateShape = compileValidator<CreateCaseInput>(CREATE_SCHEMA);
const validatePatchShape = compileValidator<PatchCaseInput>(PATCH_SCHEMA);

function checkUuidField(value: string | null | undefined, field: string): string | null | undefined {
  if (value === undefined || value === null) return value;
  if (!isUuid(value)) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [{ field, issue: 'must be a valid UUID' }]);
  }
  return value.toLowerCase();
}

/**
 * Shared Ajv item schema accepting either canonical `{ kind, id, note? }` or prefixed UUID string
 * `"media_<uuid>"`, `"att_<uuid>"`, or `"rec_<uuid>"`.
 */
export const EVIDENCE_ITEM_SCHEMA = {
  anyOf: [
    {
      type: 'object',
      additionalProperties: false,
      required: ['kind', 'id'],
      properties: {
        kind: { type: 'string', enum: ['media', 'attachment', 'recording'] },
        id: { type: 'string' },
        note: { type: ['string', 'null'], maxLength: 500 },
      },
    },
    {
      type: 'string',
      minLength: 1,
      maxLength: 120,
    },
  ],
};

/**
 * Parses the legacy evidence forms: `{ kind, id, note? }` or a prefixed UUID string.
 * These array-based forms remain supported for backward compatibility.
 */
export function parseEvidenceRef(raw: unknown, field: string): DecisionEvidenceRef {
  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    for (const [prefix, kind] of Object.entries(PREFIXED_EVIDENCE_MAP)) {
      if (trimmed.startsWith(prefix)) {
        const uuidPart = trimmed.slice(prefix.length);
        if (!isUuid(uuidPart)) {
          throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
            { field, issue: `invalid UUID after "${prefix}" prefix` },
          ]);
        }
        return { kind, id: uuidPart.toLowerCase(), note: null };
      }
    }
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
      { field, issue: 'string evidence reference must start with "media_", "att_", or "rec_" followed by a valid UUID' },
    ]);
  }

  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    const ev = raw as Record<string, unknown>;
    const kind = ev.kind;
    if (kind !== 'media' && kind !== 'attachment' && kind !== 'recording') {
      throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
        { field: `${field}.kind`, issue: 'must be "media", "attachment", or "recording"' },
      ]);
    }
    const id = checkUuidField(typeof ev.id === 'string' ? ev.id : '', `${field}.id`) as string;
    const note = typeof ev.note === 'string' && ev.note.trim() ? ev.note.trim() : null;
    return { kind, id, note };
  }

  throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
    { field, issue: 'must be { kind, id } or a prefixed UUID string (media_/att_/rec_)' },
  ]);
}

const REVIEW_EVIDENCE_KIND_MAP: Readonly<Record<string, EvidenceKind>> = {
  MEDIA: 'media',
  ATTACHMENT: 'attachment',
  RECORDING: 'recording',
};

/**
 * Parses the canonical reference returned by GET /cases/:id/review:
 * `<caseId>/<MEDIA|ATTACHMENT|RECORDING>/<uuid>`.
 * Context-only SOURCE, STEP and FIELD references cannot satisfy verification evidence.
 */
export function parseReviewEvidenceRef(raw: unknown, field: string, expectedCaseId?: string): DecisionEvidenceRef {
  if (typeof raw !== 'string') {
    throw badRequest('VALIDATION_ERROR', 'Please select evidence returned by this case review.', [
      { field, issue: 'must be a review evidenceRef string' },
    ]);
  }

  const parts = raw.trim().split('/');
  if (parts.length !== 3 || !isUuid(parts[0]) || !isUuid(parts[2])) {
    throw badRequest('VALIDATION_ERROR', 'Please select evidence returned by this case review.', [
      { field, issue: 'must use the caseId/kind/UUID format returned by the review API' },
    ]);
  }

  const [refCaseId, rawKind, id] = parts;
  if (expectedCaseId && refCaseId.toLowerCase() !== expectedCaseId.toLowerCase()) {
    throw badRequest('INVALID_REFERENCE', 'Selected evidence does not belong to this case.');
  }

  const kind = REVIEW_EVIDENCE_KIND_MAP[rawKind];
  if (!kind) {
    throw badRequest('INVALID_REFERENCE', 'Only MEDIA, ATTACHMENT and RECORDING references can be used as mandatory verification evidence.', [
      { field, issue: 'SOURCE, STEP and FIELD are supporting context and cannot satisfy verification evidence requirements' },
    ]);
  }

  return { kind, id: id.toLowerCase(), note: null };
}

/** Parses and de-duplicates evidence references from an array (supports both object and prefixed string forms). */
export function parseEvidenceList(items: unknown[] | undefined, fieldName: string, seen = new Set<string>()): DecisionEvidenceRef[] {
  const out: DecisionEvidenceRef[] = [];
  if (!Array.isArray(items)) return out;
  items.forEach((item, i) => {
    const parsed = parseEvidenceRef(item, `${fieldName}[${i}]`);
    const key = `${parsed.kind}:${parsed.id}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(parsed);
  });
  return out;
}

export function validateCreateCase(body: unknown, idempotencyHeader?: string): CreateCaseInput {
  const input = validateCreateShape(body);
  if (!input.symptomText.trim()) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [{ field: 'symptomText', issue: 'must not be blank' }]);
  }
  if (!input.equipmentClassId.trim()) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [{ field: 'equipmentClassId', issue: 'must not be blank' }]);
  }
  const headerUuid = idempotencyHeader?.trim() ? checkUuidField(idempotencyHeader.trim(), 'Idempotency-Key') : undefined;
  const bodyUuid = checkUuidField(input.clientCaptureId, 'clientCaptureId');
  if (headerUuid && bodyUuid && headerUuid !== bodyUuid) {
    throw badRequest('VALIDATION_ERROR', 'Idempotency-Key header does not match body clientCaptureId.', [
      { field: 'clientCaptureId', issue: 'must match Idempotency-Key header' },
    ]);
  }
  const equipmentModelId = checkUuidField(input.equipmentModelId, 'equipmentModelId');
  return {
    ...input,
    equipmentClassId: input.equipmentClassId.trim(),
    symptomText: input.symptomText.trim(),
    caseReference: input.caseReference?.trim(),
    clientCaptureId: headerUuid ?? bodyUuid ?? null,
    equipmentModelId,
    riskTier: input.riskTier ?? 'TIER_1',
  };
}

export function validatePatchCase(body: unknown): PatchCaseInput {
  if (body && typeof body === 'object' && !Array.isArray(body)) {
    const lifecycleFields = ['caseStatus', 'retrievalEligibility', 'riskTier'].filter((f) => f in (body as Record<string, unknown>));
    if (lifecycleFields.length > 0) {
      throw badRequest(
        'LIFECYCLE_FIELD_NOT_PATCHABLE',
        'Case status, risk tier, and retrieval eligibility cannot be patched. Use POST /cases/:id/submit, /reopen, /verify, /reject or /revoke.',
        lifecycleFields.map((field) => ({ field, issue: 'change it through the lifecycle endpoints' })),
      );
    }
  }
  const input = validatePatchShape(body);
  if (input.symptomText !== undefined && !input.symptomText.trim()) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [{ field: 'symptomText', issue: 'must not be blank' }]);
  }
  if (input.equipmentClassId !== undefined && !input.equipmentClassId.trim()) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [{ field: 'equipmentClassId', issue: 'must not be blank' }]);
  }
  const clientCaptureId = checkUuidField(input.clientCaptureId, 'clientCaptureId');
  const equipmentModelId = checkUuidField(input.equipmentModelId, 'equipmentModelId');
  return {
    ...input,
    ...(input.equipmentClassId !== undefined ? { equipmentClassId: input.equipmentClassId.trim() } : {}),
    ...(input.symptomText !== undefined ? { symptomText: input.symptomText.trim() } : {}),
    ...(input.caseReference !== undefined ? { caseReference: input.caseReference.trim() } : {}),
    ...(clientCaptureId !== undefined ? { clientCaptureId } : {}),
    ...(equipmentModelId !== undefined ? { equipmentModelId } : {}),
  };
}

const EMPTY_BODY_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {},
};

const validateEmptyBodyShape = compileValidator<Record<string, never>>(EMPTY_BODY_SCHEMA);

export function validateEmptyLifecycleBody(body: unknown): void {
  validateEmptyBodyShape(body ?? {});
}

const REVIEW_DECISION_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    comment: { type: ['string', 'null'], maxLength: 4000 },
    evidenceRef: { type: 'string', minLength: 1, maxLength: 512 },
    evidence: {
      type: 'array',
      maxItems: 20,
      items: EVIDENCE_ITEM_SCHEMA,
    },
    evidenceRefs: {
      type: 'array',
      maxItems: 20,
      items: EVIDENCE_ITEM_SCHEMA,
    },
    checklist: {
      type: 'object',
      additionalProperties: false,
      properties: {
        post_repair_verified: { type: 'boolean' },
        audio_transcript_reviewed: { type: 'boolean' },
        outcome_validated: { type: 'boolean' },
        safety_tier_checked: { type: 'boolean' },
      },
    },
    review_duration_ms: { type: 'integer', minimum: 0, maximum: 86_400_000 },
  },
};

const validateReviewDecisionShape = compileValidator<Record<string, any>>(REVIEW_DECISION_SCHEMA);

/**
 * Body rules for POST /cases/:id/verify | /reject | /revoke.
 *   verify : one canonical case-bound `evidenceRef` string or legacy array-based evidence formats,
 *            AND the anti-rubber-stamp checklist (`audio_transcript_reviewed`, `outcome_validated`,
 *            `safety_tier_checked` all true) required; comment optional.
 *   reject : comment (reason, >= 10 chars) required; evidence optional.
 *   revoke : comment (reason, >= 10 chars) required; evidence optional.
 */
export function validateReviewDecision(body: unknown, decision: ReviewDecision, caseId?: string): ReviewDecisionInput {
  const raw = validateReviewDecisionShape(body ?? {});

  const seen = new Set<string>();
  const evidence: ReviewDecisionInput['evidence'] = [];
  if (raw.evidenceRef !== undefined) {
    const parsed = parseReviewEvidenceRef(raw.evidenceRef, 'evidenceRef', caseId);
    const key = `${parsed.kind}:${parsed.id}`;
    seen.add(key);
    evidence.push(parsed);
  }
  evidence.push(
    ...parseEvidenceList(raw.evidence, 'evidence', seen),
    ...parseEvidenceList(raw.evidenceRefs, 'evidenceRefs', seen),
  );

  if (decision === 'APPROVED' && evidence.length === 0) {
    throw badRequest(
      'EVIDENCE_REQUIRED',
      'At least one evidence reference (media, attachment or recording) must be selected before a case can be verified.',
      [{ field: 'evidence', issue: 'must contain at least one reference' }],
    );
  }

  if (decision === 'APPROVED') {
    const cl = raw.checklist;
    if (!cl || cl.audio_transcript_reviewed !== true || cl.outcome_validated !== true || cl.safety_tier_checked !== true) {
      throw badRequest(
        'INCOMPLETE_VERIFICATION_CHECKLIST',
        'All verification checklist items (audio_transcript_reviewed, outcome_validated, safety_tier_checked) must be true before approval.',
      );
    }
  }

  const trimmedComment = typeof raw.comment === 'string' && raw.comment.trim() ? raw.comment.trim() : null;
  const comment = decision === 'APPROVED' ? trimmedComment : requireReason(trimmedComment, decision);

  return {
    comment,
    evidence,
    ...(raw.checklist ? { checklist: raw.checklist } : {}),
    ...(raw.review_duration_ms !== undefined ? { reviewDurationMs: raw.review_duration_ms } : {}),
  };
}

export function parseCaseListQuery(query: Record<string, unknown>) {
  let status: CaseStatus | undefined;
  if (query.status !== undefined && query.status !== '') {
    if (typeof query.status !== 'string' || !CASE_STATUSES.includes(query.status.trim().toUpperCase() as CaseStatus)) {
      throw badRequest('INVALID_QUERY', `status must be one of ${CASE_STATUSES.join(', ')}.`);
    }
    status = query.status.trim().toUpperCase() as CaseStatus;
  }

  let equipmentClassId: string | undefined;
  if (query.equipment_class_id !== undefined && query.equipment_class_id !== '') {
    if (typeof query.equipment_class_id !== 'string' || query.equipment_class_id.length > 100) {
      throw badRequest('INVALID_QUERY', 'equipment_class_id must be a valid identifier.');
    }
    equipmentClassId = query.equipment_class_id.trim();
  }

  let subsystemId: number | undefined;
  if (query.subsystem_id !== undefined && query.subsystem_id !== '') {
    if (typeof query.subsystem_id !== 'string' || !/^[1-9]\d*$/.test(query.subsystem_id)) {
      throw badRequest('INVALID_QUERY', 'subsystem_id must be a positive integer.');
    }
    subsystemId = Number(query.subsystem_id);
  }

  let q: string | undefined;
  if (query.q !== undefined && query.q !== '') {
    if (typeof query.q !== 'string' || query.q.length > 200) {
      throw badRequest('INVALID_QUERY', 'q must be a search string up to 200 characters.');
    }
    const trimmed = query.q.trim();
    if (trimmed) q = trimmed;
  }

  let mine: boolean | undefined;
  if (query.mine !== undefined && query.mine !== '') {
    if (query.mine === 'true' || query.mine === '1') mine = true;
    else if (query.mine === 'false' || query.mine === '0') mine = false;
    else throw badRequest('INVALID_QUERY', 'mine must be "true" or "false".');
  }

  return { status, equipmentClassId, subsystemId, q, ...(mine !== undefined ? { mine } : {}) };
}

const LOG_STEP_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['step_order', 'tier', 'recommended_check', 'procedure_text', 'technician_result'],
  properties: {
    step_order: { type: 'integer', minimum: 1, maximum: 500 },
    tier: { type: 'integer', enum: [1, 2, 3] },
    recommended_check: { type: 'string', minLength: 1, maxLength: 500 },
    procedure_text: { type: 'string', minLength: 1, maxLength: 4000 },
    cited_case_ids: { type: 'array', maxItems: 20, items: { type: 'string', maxLength: 100 } },
    differentiates_between: { type: 'array', maxItems: 20, items: { type: 'string', maxLength: 300 } },
    supervisor_preapproved_by: { type: ['string', 'null'] },
    technician_result: { type: 'string', enum: ['NORMAL', 'ABNORMAL', 'UNABLE_TO_VERIFY'] },
    measurement_json: { type: 'object' },
    technician_notes: { type: ['string', 'null'], maxLength: 4000 },
  },
};

const RESOLVE_CASE_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['confirmed_root_cause', 'repair_action_taken', 'outcome'],
  properties: {
    confirmed_root_cause: { type: 'string', minLength: 1, maxLength: 4000 },
    repair_action_taken: { type: 'string', minLength: 1, maxLength: 4000 },
    outcome: { type: 'string', enum: ['RESOLVED', 'PARTIALLY_RESOLVED', 'NOT_RESOLVED'] },
    verification_photo_url: { type: ['string', 'null'], maxLength: 2000 },
    post_repair_notes: { type: ['string', 'null'], maxLength: 4000 },
  },
};

const validateLogStepShape = compileValidator<Record<string, unknown>>(LOG_STEP_SCHEMA);
const validateResolveShape = compileValidator<Record<string, unknown>>(RESOLVE_CASE_SCHEMA);

export function validateLogGuidedStep(body: unknown): LogGuidedStepInput {
  const raw = validateLogStepShape(body);
  const recommendedCheck = String(raw.recommended_check).trim();
  const procedureText = String(raw.procedure_text).trim();
  if (!recommendedCheck) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
      { field: 'recommended_check', issue: 'must not be blank' },
    ]);
  }
  if (!procedureText) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
      { field: 'procedure_text', issue: 'must not be blank' },
    ]);
  }
  const preapprovedBy = checkUuidField(raw.supervisor_preapproved_by as string | null | undefined, 'supervisor_preapproved_by') ?? null;

  return {
    step_order: Number(raw.step_order),
    tier: raw.tier as 1 | 2 | 3,
    recommended_check: recommendedCheck,
    procedure_text: procedureText,
    cited_case_ids: Array.isArray(raw.cited_case_ids) ? raw.cited_case_ids.map((s) => String(s).trim()).filter(Boolean) : [],
    differentiates_between: Array.isArray(raw.differentiates_between) ? raw.differentiates_between.map((s) => String(s).trim()).filter(Boolean) : [],
    supervisor_preapproved_by: preapprovedBy,
    technician_result: raw.technician_result as GuidedStepResult,
    measurement_json: (raw.measurement_json && typeof raw.measurement_json === 'object' && !Array.isArray(raw.measurement_json)
      ? raw.measurement_json
      : {}) as Record<string, unknown>,
    technician_notes: typeof raw.technician_notes === 'string' && raw.technician_notes.trim() ? raw.technician_notes.trim() : null,
  };
}

const validateApprovalShape = compileValidator<Record<string, unknown>>({
  type: 'object',
  additionalProperties: false,
  required: ['step_order', 'recommended_check', 'procedure_text'],
  properties: {
    step_order: { type: 'integer', minimum: 1, maximum: 1000 },
    recommended_check: { type: 'string', minLength: 1, maxLength: 2000 },
    procedure_text: { type: 'string', minLength: 1, maxLength: 4000 },
  },
});

export function validateApproveGuidedStep(body: unknown): ApproveGuidedStepInput {
  const raw = validateApprovalShape(body);
  const recommended_check = String(raw.recommended_check).trim();
  const procedure_text = String(raw.procedure_text).trim();
  if (!recommended_check || !procedure_text) {
    throw badRequest('VALIDATION_ERROR', 'recommended_check and procedure_text must not be blank.');
  }
  return { step_order: Number(raw.step_order), recommended_check, procedure_text };
}

export function validateResolveCase(body: unknown): ResolveCaseInput {
  const raw = validateResolveShape(body);
  const rootCause = String(raw.confirmed_root_cause).trim();
  const repairAction = String(raw.repair_action_taken).trim();
  if (rootCause.length < 5) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
      { field: 'confirmed_root_cause', issue: 'must be at least 5 characters' },
    ]);
  }
  if (repairAction.length < 5) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
      { field: 'repair_action_taken', issue: 'must be at least 5 characters' },
    ]);
  }

  return {
    confirmed_root_cause: rootCause,
    repair_action_taken: repairAction,
    outcome: raw.outcome as ObservedOutcome,
    verification_photo_url:
      typeof raw.verification_photo_url === 'string' && raw.verification_photo_url.trim()
        ? raw.verification_photo_url.trim()
        : null,
    post_repair_notes:
      typeof raw.post_repair_notes === 'string' && raw.post_repair_notes.trim()
        ? raw.post_repair_notes.trim()
        : null,
  };
}
