import { ApiError, badRequest, conflict, notFound } from '../../http/errors';
import { withTenant, type PoolLike, type Queryable } from '../../database/tenant';
import type { Role } from '../../middleware/auth';
import { mapLifecyclePgError } from '../cases/case-lifecycle';
import { applyCaseDecisionInTx } from '../cases/case.repository';
import type { CaseStatus, DecisionEvidenceRef, RiskTier } from '../cases/case.types';
import type {
  DecideDraftInput,
  DecideDraftRepoResult,
  DraftAttachmentRow,
  DraftListFilter,
  DraftSyncStore,
  NewDraftAttachment,
  PatchDraftInput,
  TechnicianDraftDetail,
  TechnicianDraftRow,
  UpsertDraftInput,
} from './draft.types';

const iso = (v: unknown): string => new Date(v as string).toISOString();
const optIso = (v: unknown): string | null => (v == null ? null : new Date(v as string).toISOString());

const DRAFT_COLUMNS = `
  d.draft_id, d.organization_id, d.client_draft_id, d.created_by,
  d.recording_id, d.extraction_draft_id, d.case_id,
  d.capture_mode, d.equipment, d.subsystem, d.symptom, d.observation,
  d.probable_cause, d.action_taken, d.parts_used, d.safety_notes,
  d.duration_ms, d.recorded_at, d.client_created_at, d.client_updated_at,
  d.status, d.reviewed_by, d.reviewed_at, d.review_comment,
  d.deleted_at, d.created_at, d.updated_at
`;

const ATTACHMENT_COLUMNS = `
  attachment_id, organization_id, draft_id, client_attachment_key,
  media_type, file_name, mime_type, size_bytes, sha256, storage_uri,
  uploaded_by, deleted_at, created_at
`;

const DETAIL_JOINS = `
  LEFT JOIN app_user u
    ON u.organization_id = d.organization_id AND u.user_id = d.created_by
  LEFT JOIN recording r
    ON r.organization_id = d.organization_id AND r.recording_id = d.recording_id
  LEFT JOIN LATERAL (
    SELECT t.transcription_id, t.status AS t_status, t.transcript, t.detected_language, t.error_code
      FROM transcription t
     WHERE t.organization_id = d.organization_id AND t.recording_id = d.recording_id
     ORDER BY t.attempt_number DESC
     LIMIT 1
  ) lt ON d.recording_id IS NOT NULL
  LEFT JOIN LATERAL (
    SELECT ed.id AS ed_id, ed.status AS ed_status, ed.missing_fields, ed.extraction
      FROM extraction_draft ed
     WHERE ed.organization_id = d.organization_id
       AND (ed.id = d.extraction_draft_id OR (d.extraction_draft_id IS NULL AND ed.recording_id = d.recording_id AND ed.status <> 'REJECTED'))
     ORDER BY (ed.status <> 'REJECTED') DESC, ed.created_at DESC
     LIMIT 1
  ) ed ON (d.extraction_draft_id IS NOT NULL OR d.recording_id IS NOT NULL)
  LEFT JOIN LATERAL (
    SELECT COALESCE(
      json_agg(
        json_build_object(
          'attachment_id', a.attachment_id,
          'client_attachment_key', a.client_attachment_key,
          'media_type', a.media_type,
          'file_name', a.file_name,
          'mime_type', a.mime_type,
          'size_bytes', a.size_bytes,
          'created_at', a.created_at
        )
        ORDER BY a.created_at ASC
      ),
      '[]'::json
    ) AS attachments
    FROM draft_attachment a
    WHERE a.organization_id = d.organization_id AND a.draft_id = d.draft_id AND a.deleted_at IS NULL
  ) att ON TRUE
`;

const DETAIL_SELECT_COLUMNS = `
  ${DRAFT_COLUMNS},
  u.full_name AS creator_name, u.email AS creator_email, u.role AS creator_role,
  r.recording_id AS rec_id, r.processing_status AS rec_status, r.mime_type AS rec_mime_type,
  r.size_bytes AS rec_size_bytes, r.duration_ms AS rec_duration_ms,
  r.failure_code AS rec_failure_code, r.failure_message AS rec_failure_message,
  lt.transcription_id AS tr_id, lt.t_status AS tr_status, lt.transcript AS tr_transcript,
  lt.detected_language AS tr_lang, lt.error_code AS tr_error_code,
  ed.ed_id, ed.ed_status, ed.missing_fields AS ed_missing_fields, ed.extraction AS ed_extraction,
  att.attachments AS attachments_json
`;

function mapDraftRow(r: any): TechnicianDraftRow {
  return {
    draft_id: r.draft_id,
    organization_id: r.organization_id,
    client_draft_id: r.client_draft_id,
    created_by: r.created_by,
    recording_id: r.recording_id ?? null,
    extraction_draft_id: r.extraction_draft_id ?? null,
    case_id: r.case_id ?? null,
    capture_mode: r.capture_mode,
    equipment: r.equipment ?? '',
    subsystem: r.subsystem ?? '',
    symptom: r.symptom ?? '',
    observation: r.observation ?? '',
    probable_cause: r.probable_cause ?? '',
    action_taken: r.action_taken ?? '',
    parts_used: r.parts_used ?? '',
    safety_notes: r.safety_notes ?? '',
    duration_ms: r.duration_ms ?? null,
    recorded_at: optIso(r.recorded_at),
    client_created_at: optIso(r.client_created_at),
    client_updated_at: optIso(r.client_updated_at),
    status: r.status,
    reviewed_by: r.reviewed_by ?? null,
    reviewed_at: optIso(r.reviewed_at),
    review_comment: r.review_comment ?? null,
    deleted_at: optIso(r.deleted_at),
    created_at: iso(r.created_at),
    updated_at: iso(r.updated_at),
  };
}

function mapDetail(r: any): TechnicianDraftDetail {
  const attachmentsRaw = Array.isArray(r.attachments_json) ? r.attachments_json : [];
  return {
    draft: mapDraftRow(r),
    submitted_by: r.creator_name
      ? {
          id: r.created_by,
          name: r.creator_name,
          email: r.creator_email ?? '',
          role: r.creator_role ?? 'TECHNICIAN',
        }
      : null,
    recording: r.rec_id
      ? {
          id: r.rec_id,
          processing_status: r.rec_status,
          mime_type: r.rec_mime_type,
          size_bytes: Number(r.rec_size_bytes),
          duration_ms: r.rec_duration_ms ?? null,
          failure_code: r.rec_failure_code ?? null,
          failure_message: r.rec_failure_message ?? null,
        }
      : null,
    transcription: r.tr_id
      ? {
          id: r.tr_id,
          status: r.tr_status,
          transcript: r.tr_transcript ?? null,
          detected_language: r.tr_lang ?? null,
          error_code: r.tr_error_code ?? null,
        }
      : null,
    extraction_draft: r.ed_id
      ? {
          id: r.ed_id,
          status: r.ed_status,
          missing_fields: Array.isArray(r.ed_missing_fields) ? r.ed_missing_fields : [],
          extraction: (r.ed_extraction && typeof r.ed_extraction === 'object' ? r.ed_extraction : {}) as Record<string, unknown>,
        }
      : null,
    attachments: attachmentsRaw.map((a: any) => ({
      attachment_id: a.attachment_id,
      client_attachment_key: a.client_attachment_key,
      media_type: a.media_type,
      file_name: a.file_name,
      mime_type: a.mime_type,
      size_bytes: Number(a.size_bytes),
      created_at: iso(a.created_at),
    })),
  };
}

function mapAttachmentRow(r: any): DraftAttachmentRow {
  return {
    attachment_id: r.attachment_id,
    organization_id: r.organization_id,
    draft_id: r.draft_id,
    client_attachment_key: r.client_attachment_key,
    media_type: r.media_type,
    file_name: r.file_name,
    mime_type: r.mime_type,
    size_bytes: Number(r.size_bytes),
    sha256: r.sha256,
    storage_uri: r.storage_uri,
    uploaded_by: r.uploaded_by,
    deleted_at: optIso(r.deleted_at),
    created_at: iso(r.created_at),
  };
}

async function insertAudit(
  db: Queryable,
  org: string,
  actor: string,
  action: string,
  entityType: string,
  entityId: string,
  details: Record<string, unknown>,
): Promise<void> {
  await db.query(
    'INSERT INTO audit_log (organization_id, actor, action, entity_type, entity_id, details) VALUES ($1, $2, $3, $4, $5, $6::jsonb)',
    [org, actor, action, entityType, entityId, JSON.stringify(details)],
  );
}

async function verifyReferences(
  db: Queryable,
  org: string,
  actor: string,
  role: Role,
  refs: { recordingId?: string | null; extractionDraftId?: string | null; caseId?: string | null },
): Promise<void> {
  if (refs.recordingId) {
    const rec = await db.query(
      'SELECT recording_id, uploaded_by FROM recording WHERE organization_id = $1 AND recording_id = $2',
      [org, refs.recordingId],
    );
    const row = rec.rows[0];
    if (!row || (role === 'TECHNICIAN' && row.uploaded_by !== actor)) {
      throw notFound('Referenced recording was not found.', 'RECORDING_NOT_FOUND');
    }
  }
  if (refs.extractionDraftId) {
    const ed = await db.query(
      'SELECT id FROM extraction_draft WHERE organization_id = $1 AND id = $2',
      [org, refs.extractionDraftId],
    );
    if (!ed.rows[0]) {
      throw notFound('Referenced extraction draft was not found.', 'EXTRACTION_DRAFT_NOT_FOUND');
    }
  }
  if (refs.caseId) {
    const oc = await db.query(
      'SELECT case_id FROM operational_case WHERE organization_id = $1 AND case_id = $2 AND deleted_at IS NULL',
      [org, refs.caseId],
    );
    if (!oc.rows[0]) {
      throw notFound('Referenced operational case was not found.', 'CASE_NOT_FOUND');
    }
  }
}

async function readDetailById(db: Queryable, org: string, draftId: string): Promise<TechnicianDraftDetail | null> {
  const res = await db.query(
    `SELECT ${DETAIL_SELECT_COLUMNS}
       FROM technician_draft d
       ${DETAIL_JOINS}
      WHERE d.organization_id = $1 AND d.draft_id = $2 AND d.deleted_at IS NULL`,
    [org, draftId],
  );
  return res.rows[0] ? mapDetail(res.rows[0]) : null;
}

async function resolveEquipmentClassIdInTx(db: Queryable, equipment: string): Promise<string> {
  const trimmed = equipment.trim();
  if (!trimmed) {
    throw badRequest(
      'INVALID_EQUIPMENT_CLASS',
      'Equipment class is required before approving a draft.',
      [{ field: 'equipment', issue: 'must match a known equipment_class id or class_name' }],
    );
  }
  const res = await db.query(
    `SELECT equipment_class_id
       FROM equipment_class
      WHERE lower(btrim(equipment_class_id)) = lower(btrim($1))
         OR lower(btrim(class_name)) = lower(btrim($1))
      LIMIT 1`,
    [trimmed],
  );
  if (!res.rows[0]?.equipment_class_id) {
    throw badRequest(
      'INVALID_EQUIPMENT_CLASS',
      `Unknown equipment class "${trimmed}". Select a valid equipment class before approving.`,
      [{ field: 'equipment', issue: 'must match a known equipment_class id or class_name' }],
    );
  }
  return String(res.rows[0].equipment_class_id);
}

async function resolveDraftEvidenceInTx(
  db: Queryable,
  organizationId: string,
  draftId: string,
  recordingId: string | null,
  explicit: DecisionEvidenceRef[] | undefined,
): Promise<DecisionEvidenceRef[]> {
  if (explicit && explicit.length > 0) {
    return explicit;
  }
  const out: DecisionEvidenceRef[] = [];
  if (recordingId) {
    out.push({ kind: 'recording', id: recordingId, note: 'Technician voice recording' });
  }
  const attRes = await db.query(
    `SELECT attachment_id
       FROM draft_attachment
      WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL
      ORDER BY created_at ASC, attachment_id ASC`,
    [organizationId, draftId],
  );
  for (const row of attRes.rows) {
    out.push({ kind: 'attachment', id: String(row.attachment_id), note: 'Technician draft attachment' });
  }
  return out;
}

export class PostgresDraftSyncStore implements DraftSyncStore {
  constructor(private readonly pool: PoolLike) {}

  upsertDraft(organizationId: string, actorId: string, role: Role, input: UpsertDraftInput) {
    return withTenant(this.pool, organizationId, async (db) => {
      await verifyReferences(db, organizationId, actorId, role, input);

      const existingCheck = await db.query(
        `SELECT draft_id, created_by, status, deleted_at
           FROM technician_draft
          WHERE organization_id = $1 AND client_draft_id = $2`,
        [organizationId, input.clientDraftId],
      );
      const prior = existingCheck.rows[0];
      if (prior) {
        if (role === 'TECHNICIAN' && prior.created_by !== actorId) {
          throw conflict('IDEMPOTENCY_KEY_REUSED', 'This clientDraftId belongs to another user.');
        }
        if (prior.deleted_at !== null) {
          throw conflict('DRAFT_DELETED', 'This draft has been deleted and cannot be updated.');
        }
        if (prior.status === 'APPROVED' || prior.status === 'REJECTED') {
          throw conflict('DRAFT_ALREADY_DECIDED', 'This draft has already been decided and cannot be overwritten.');
        }
      }

      const up = await db.query(
        `INSERT INTO technician_draft (
           organization_id, client_draft_id, created_by,
           recording_id, extraction_draft_id, case_id,
           capture_mode, equipment, subsystem, symptom, observation,
           probable_cause, action_taken, parts_used, safety_notes,
           duration_ms, recorded_at, client_created_at, client_updated_at, status
         )
         VALUES (
           $1, $2, $3,
           $4, $5, $6,
           $7, $8, $9, $10, $11,
           $12, $13, $14, $15,
           $16, $17, $18, $19, $20
         )
         ON CONFLICT (organization_id, client_draft_id) DO UPDATE SET
           recording_id        = COALESCE(EXCLUDED.recording_id, technician_draft.recording_id),
           extraction_draft_id = COALESCE(EXCLUDED.extraction_draft_id, technician_draft.extraction_draft_id),
           case_id             = COALESCE(EXCLUDED.case_id, technician_draft.case_id),
           capture_mode        = EXCLUDED.capture_mode,
           equipment           = EXCLUDED.equipment,
           subsystem           = EXCLUDED.subsystem,
           symptom             = EXCLUDED.symptom,
           observation         = EXCLUDED.observation,
           probable_cause      = EXCLUDED.probable_cause,
           action_taken        = EXCLUDED.action_taken,
           parts_used          = EXCLUDED.parts_used,
           safety_notes        = EXCLUDED.safety_notes,
           duration_ms         = COALESCE(EXCLUDED.duration_ms, technician_draft.duration_ms),
           recorded_at         = COALESCE(EXCLUDED.recorded_at, technician_draft.recorded_at),
           client_created_at   = COALESCE(technician_draft.client_created_at, EXCLUDED.client_created_at),
           client_updated_at   = COALESCE(EXCLUDED.client_updated_at, technician_draft.client_updated_at),
           status              = EXCLUDED.status,
           updated_at          = NOW()
         WHERE technician_draft.deleted_at IS NULL
           AND technician_draft.status IN ('DRAFT', 'PENDING_REVIEW')
         RETURNING draft_id, (xmax = 0) AS was_inserted`,
        [
          organizationId,
          input.clientDraftId,
          actorId,
          input.recordingId,
          input.extractionDraftId,
          input.caseId,
          input.captureMode,
          input.equipment,
          input.subsystem,
          input.symptom,
          input.observation,
          input.probableCause,
          input.actionTaken,
          input.partsUsed,
          input.safetyNotes,
          input.durationMs,
          input.recordedAt,
          input.clientCreatedAt,
          input.clientUpdatedAt,
          input.status,
        ],
      );

      if (!up.rows[0]) {
        throw conflict('DRAFT_ALREADY_DECIDED', 'This draft has already been decided or deleted and cannot be overwritten.');
      }

      const draftId = up.rows[0].draft_id as string;
      const created = up.rows[0].was_inserted === true;
      await insertAudit(
        db,
        organizationId,
        actorId,
        created ? 'DRAFT_CREATED' : 'DRAFT_SYNCED',
        'technician_draft',
        draftId,
        { client_draft_id: input.clientDraftId, capture_mode: input.captureMode, status: input.status },
      );

      const detail = await readDetailById(db, organizationId, draftId);
      if (!detail) throw notFound('Draft not found', 'DRAFT_NOT_FOUND');
      return { detail, created };
    });
  }

  listDrafts(organizationId: string, filter: DraftListFilter) {
    return withTenant(this.pool, organizationId, async (db) => {
      const searchPattern = filter.q ? `%${filter.q}%` : null;
      const whereSql = `
        WHERE d.organization_id = $1
          AND d.deleted_at IS NULL
          AND ($2::uuid IS NULL OR d.created_by = $2)
          AND ($3::text IS NULL OR d.status = $3)
          AND ($4::text IS NULL OR d.capture_mode = $4)
          AND (
            $5::text IS NULL
            OR d.equipment ILIKE $5
            OR d.subsystem ILIKE $5
            OR d.symptom ILIKE $5
            OR d.observation ILIKE $5
            OR d.probable_cause ILIKE $5
            OR d.action_taken ILIKE $5
            OR d.parts_used ILIKE $5
            OR d.safety_notes ILIKE $5
          )
      `;
      const baseParams = [
        organizationId,
        filter.createdBy ?? null,
        filter.status ?? null,
        filter.mode ?? null,
        searchPattern,
      ];
      const countRes = await db.query(
        `SELECT COUNT(*)::int AS total FROM technician_draft d ${whereSql}`,
        baseParams,
      );
      const total = Number(countRes.rows[0]?.total ?? 0);

      const rowsRes = await db.query(
        `SELECT ${DETAIL_SELECT_COLUMNS}
           FROM technician_draft d
           ${DETAIL_JOINS}
           ${whereSql}
          ORDER BY d.created_at DESC, d.draft_id
          LIMIT $6 OFFSET $7`,
        [...baseParams, filter.limit, filter.offset],
      );
      return { items: rowsRes.rows.map(mapDetail), total };
    });
  }

  getDraft(organizationId: string, draftId: string, createdByFilter?: string) {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT ${DETAIL_SELECT_COLUMNS}
           FROM technician_draft d
           ${DETAIL_JOINS}
          WHERE d.organization_id = $1
            AND d.draft_id = $2
            AND d.deleted_at IS NULL
            AND ($3::uuid IS NULL OR d.created_by = $3)`,
        [organizationId, draftId, createdByFilter ?? null],
      );
      return res.rows[0] ? mapDetail(res.rows[0]) : null;
    });
  }

  patchDraft(organizationId: string, actorId: string, role: Role, draftId: string, patch: PatchDraftInput) {
    return withTenant(this.pool, organizationId, async (db) => {
      const existing = await db.query(
        `SELECT draft_id, created_by, status
           FROM technician_draft
          WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL`,
        [organizationId, draftId],
      );
      const row = existing.rows[0];
      if (!row || (role === 'TECHNICIAN' && row.created_by !== actorId)) {
        throw notFound('Draft not found.', 'DRAFT_NOT_FOUND');
      }
      if (row.status === 'APPROVED' || row.status === 'REJECTED') {
        throw conflict('DRAFT_ALREADY_DECIDED', 'Decided drafts cannot be modified.');
      }

      await verifyReferences(db, organizationId, actorId, role, patch);

      const sets: string[] = [];
      const values: unknown[] = [organizationId, draftId];
      const push = (col: string, val: unknown) => {
        values.push(val);
        sets.push(`${col} = $${values.length}`);
      };

      if (patch.recordingId !== undefined) push('recording_id', patch.recordingId);
      if (patch.extractionDraftId !== undefined) push('extraction_draft_id', patch.extractionDraftId);
      if (patch.caseId !== undefined) push('case_id', patch.caseId);
      if (patch.captureMode !== undefined) push('capture_mode', patch.captureMode);
      if (patch.equipment !== undefined) push('equipment', patch.equipment);
      if (patch.subsystem !== undefined) push('subsystem', patch.subsystem);
      if (patch.symptom !== undefined) push('symptom', patch.symptom);
      if (patch.observation !== undefined) push('observation', patch.observation);
      if (patch.probableCause !== undefined) push('probable_cause', patch.probableCause);
      if (patch.actionTaken !== undefined) push('action_taken', patch.actionTaken);
      if (patch.partsUsed !== undefined) push('parts_used', patch.partsUsed);
      if (patch.safetyNotes !== undefined) push('safety_notes', patch.safetyNotes);
      if (patch.durationMs !== undefined) push('duration_ms', patch.durationMs);
      if (patch.recordedAt !== undefined) push('recorded_at', patch.recordedAt);
      if (patch.clientUpdatedAt !== undefined) push('client_updated_at', patch.clientUpdatedAt);
      if (patch.status !== undefined) push('status', patch.status);
      sets.push('updated_at = NOW()');

      const up = await db.query(
        `UPDATE technician_draft
            SET ${sets.join(', ')}
          WHERE organization_id = $1
            AND draft_id = $2
            AND deleted_at IS NULL
            AND status IN ('DRAFT', 'PENDING_REVIEW')
          RETURNING draft_id`,
        values,
      );
      if (!up.rows[0]) {
        throw conflict('DRAFT_ALREADY_DECIDED', 'Decided drafts cannot be modified.');
      }

      await insertAudit(db, organizationId, actorId, 'DRAFT_UPDATED', 'technician_draft', draftId, {
        updated_fields: Object.keys(patch),
      });

      const detail = await readDetailById(db, organizationId, draftId);
      if (!detail) throw notFound('Draft not found.', 'DRAFT_NOT_FOUND');
      return detail;
    });
  }

  decideDraft(
    organizationId: string,
    reviewerId: string,
    draftId: string,
    input: DecideDraftInput,
    reviewerRole: 'SUPERVISOR' | 'RELIABILITY_ENGINEER' | 'ADMIN' = 'SUPERVISOR',
  ): Promise<DecideDraftRepoResult> {
    return (async () => {
      try {
        return await withTenant(this.pool, organizationId, async (db) => {
          // 1. Lock the draft row so concurrent decisions serialize cleanly.
          const priorRes = await db.query(
            `SELECT draft_id, case_id, status, created_by, recording_id, equipment, subsystem,
                    symptom, observation, probable_cause, action_taken, parts_used
               FROM technician_draft
              WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL
              FOR UPDATE`,
            [organizationId, draftId],
          );
          const prior = priorRes.rows[0];
          if (!prior) {
            throw notFound('Draft not found.', 'DRAFT_NOT_FOUND');
          }
          if (prior.status !== 'DRAFT' && prior.status !== 'PENDING_REVIEW') {
            throw conflict('DRAFT_ALREADY_DECIDED', `Draft has already been ${String(prior.status).toLowerCase()}.`);
          }
          if (prior.created_by && prior.created_by === reviewerId) {
            throw new ApiError(403, 'SELF_APPROVAL_PROHIBITED', 'Supervisors cannot decide their own field capture.');
          }

          const rf = input.refined_fields ?? {};
          const editedFields: Record<string, { from: unknown; to: unknown }> = {};
          const editableKeys = [
            'equipment',
            'subsystem',
            'symptom',
            'observation',
            'probable_cause',
            'action_taken',
            'parts_used',
          ] as const;
          const merged: Record<string, string> = {};
          for (const key of editableKeys) {
            const before = String(prior[key] ?? '');
            const after = rf[key] !== undefined ? String(rf[key]) : before;
            merged[key] = after;
            if (rf[key] !== undefined && after !== before) {
              editedFields[key] = { from: before, to: after };
            }
          }
          if (rf.observed_outcome !== undefined) {
            editedFields.observed_outcome = { from: null, to: rf.observed_outcome };
          }
          const hasEdits = Object.keys(editedFields).length > 0;

          let targetCaseId: string | null = (prior.case_id as string | null) ?? null;
          let promotedCaseId: string | null = null;
          let caseStatus: CaseStatus | null = null;
          let approvalCount: number | null = null;
          let requiredApprovals: number | null = null;
          let reviewCycle: number | null = null;
          let pendingSecondApproval = false;
          let draftNextStatus: 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED' =
            input.decision === 'APPROVED' ? 'APPROVED' : 'REJECTED';

          if (input.decision === 'APPROVED') {
            // 2. Mandatory evidence: explicit payload OR auto-resolved from draft's recording / attachments.
            const evidence = await resolveDraftEvidenceInTx(
              db,
              organizationId,
              draftId,
              (prior.recording_id as string | null) ?? null,
              input.evidence,
            );
            if (evidence.length === 0) {
              throw badRequest(
                'EVIDENCE_REQUIRED',
                'At least one evidence reference (payload evidence, linked recording, or draft attachment) is required before approval.',
                [{ field: 'evidence', issue: 'must contain at least one reference' }],
              );
            }

            // 3. Strict DB-backed equipment_class lookup (never silently fall back to EQ-PUMP).
            const equipmentClassId = await resolveEquipmentClassIdInTx(db, merged.equipment);
            let subsystemId: number | null = null;
            if (merged.subsystem.trim()) {
              const subRes = await db.query(
                `SELECT s.subsystem_id
                   FROM class_subsystem cs
                   JOIN subsystem s ON s.subsystem_id = cs.subsystem_id
                  WHERE cs.equipment_class_id = $1
                    AND lower(btrim(s.subsystem_name)) = lower(btrim($2))
                  LIMIT 1`,
                [equipmentClassId, merged.subsystem],
              );
              if (subRes.rows[0]) subsystemId = Number(subRes.rows[0].subsystem_id);
            }

            // 4. Unlinked draft: ALWAYS insert as SUBMITTED (approval_count = 0, excluded), NEVER directly VERIFIED.
            if (targetCaseId == null) {
              const tier: RiskTier = input.risk_tier ?? 'TIER_1';
              const reqApprovals = tier === 'TIER_3' ? 2 : 1;
              const promoted = await db.query(
                `INSERT INTO operational_case (
                   case_reference, organization_id, created_by, equipment_class_id, subsystem_id, subsystem_source_label,
                   symptom_text, primary_suspected_cause, confirmed_cause, corrective_action_text, required_spares_text,
                   observed_outcome, risk_tier, required_approvals, approval_count, review_cycle,
                   confirmed_count, verified_at, case_origin, is_synthetic, case_status, retrieval_eligibility
                 )
                 VALUES (
                   'CASE-' || upper(substring(gen_random_uuid()::text, 1, 8)),
                   $1, $2, $3, $4, NULLIF(btrim($5), ''),
                   COALESCE(NULLIF(btrim($6), ''), NULLIF(btrim($7), ''), 'Field capture observation'),
                   NULLIF(btrim($8), ''),
                   NULLIF(btrim($8), ''),
                   NULLIF(btrim($9), ''),
                   NULLIF(btrim($10), ''),
                   $11, $12, $13, 0, 1,
                   0, NULL, 'field_capture', FALSE, 'SUBMITTED', 'excluded'
                 )
                 RETURNING case_id, case_reference`,
                [
                  organizationId,
                  prior.created_by ?? null,
                  equipmentClassId,
                  subsystemId,
                  merged.subsystem,
                  merged.symptom,
                  merged.observation,
                  merged.probable_cause,
                  merged.action_taken,
                  merged.parts_used,
                  rf.observed_outcome ?? null,
                  tier,
                  reqApprovals,
                ],
              );
              targetCaseId = promoted.rows[0].case_id as string;
              await insertAudit(
                db,
                organizationId,
                reviewerId,
                'CASE_PROMOTED_FROM_DRAFT',
                'operational_case',
                targetCaseId,
                {
                  draft_id: draftId,
                  case_reference: promoted.rows[0].case_reference,
                  equipment_class_id: equipmentClassId,
                  subsystem_id: subsystemId,
                  risk_tier: tier,
                  required_approvals: reqApprovals,
                  observation: merged.observation || null,
                },
              );
            }

            // 5. Delegate approval to the ONE canonical transactional lifecycle engine.
            //    Enforces FOR UPDATE lock, status === SUBMITTED|UNDER_REVIEW, self-approval block,
            //    INSERT case_decision_history ON CONFLICT DO NOTHING BEFORE incrementing approval_count,
            //    evidence validation, Tier 3 dual sign-off (Stage 1 stays SUBMITTED/excluded), and audit logging.
            const cl = input.verification_checklist!;
            const decisionRes = await applyCaseDecisionInTx(db, {
              organizationId,
              caseId: targetCaseId,
              reviewerId,
              reviewerRole,
              decision: 'APPROVED',
              comment: input.comment,
              evidence,
              checklist: {
                post_repair_verified: cl.outcome_validated,
                audio_transcript_reviewed: cl.audio_transcript_reviewed,
                outcome_validated: cl.outcome_validated,
                safety_tier_checked: cl.safety_tier_checked,
              },
              reviewDurationMs: input.review_duration_ms,
              editedFields,
              hasEdits,
              draftId,
              caseFieldUpdates: {
                equipmentClassId,
                subsystemId,
                subsystemSourceLabel: merged.subsystem,
                symptom: merged.symptom,
                observation: merged.observation,
                probableCause: merged.probable_cause,
                actionTaken: merged.action_taken,
                partsUsed: merged.parts_used,
                observedOutcome: rf.observed_outcome ?? null,
              },
            });
            if (!decisionRes) {
              throw notFound('Linked operational case was not found.', 'CASE_NOT_FOUND');
            }

            caseStatus = decisionRes.case.case_status;
            approvalCount = decisionRes.approval_count ?? null;
            requiredApprovals = decisionRes.required_approvals ?? null;
            reviewCycle = decisionRes.review_cycle ?? null;
            pendingSecondApproval = !decisionRes.final_verified;
            // Keep draft PENDING_REVIEW after Tier 3 Stage 1 so a 2nd distinct reviewer can finalize Stage 2.
            draftNextStatus = decisionRes.final_verified ? 'APPROVED' : 'PENDING_REVIEW';
            promotedCaseId = decisionRes.final_verified ? targetCaseId : null;
          } else if (targetCaseId != null) {
            // Rejecting a draft with a linked case MUST go through the canonical lifecycle engine:
            // blocks rejecting VERIFIED cases (409) and removes silent DRAFT -> SUBMITTED auto-transitions.
            const evidence = input.evidence ?? [];
            const decisionRes = await applyCaseDecisionInTx(db, {
              organizationId,
              caseId: targetCaseId,
              reviewerId,
              reviewerRole,
              decision: 'REJECTED',
              comment: input.comment,
              evidence,
              reviewDurationMs: input.review_duration_ms,
              editedFields,
              hasEdits,
              draftId,
            });
            if (!decisionRes) {
              throw notFound('Linked operational case was not found.', 'CASE_NOT_FOUND');
            }
            caseStatus = decisionRes.case.case_status;
            approvalCount = decisionRes.approval_count ?? null;
            requiredApprovals = decisionRes.required_approvals ?? null;
            reviewCycle = decisionRes.review_cycle ?? null;
          }

          // 6. Update the draft row cleanly within the same transaction.
          const up = await db.query(
            `UPDATE technician_draft
                SET status = $1,
                    case_id = $2,
                    reviewed_by = $3,
                    reviewed_at = NOW(),
                    review_comment = $4,
                    equipment = $5,
                    subsystem = $6,
                    symptom = $7,
                    observation = $8,
                    probable_cause = $9,
                    action_taken = $10,
                    parts_used = $11,
                    updated_at = NOW()
              WHERE organization_id = $12
                AND draft_id = $13
                AND status IN ('DRAFT', 'PENDING_REVIEW')
                AND deleted_at IS NULL
              RETURNING draft_id, case_id`,
            [
              draftNextStatus,
              targetCaseId,
              reviewerId,
              input.comment,
              merged.equipment,
              merged.subsystem,
              merged.symptom,
              merged.observation,
              merged.probable_cause,
              merged.action_taken,
              merged.parts_used,
              organizationId,
              draftId,
            ],
          );
          if (!up.rows[0]) {
            throw conflict('DRAFT_ALREADY_DECIDED', 'Draft has already been decided.');
          }

          await insertAudit(
            db,
            organizationId,
            reviewerId,
            input.decision === 'APPROVED'
              ? pendingSecondApproval
                ? 'DRAFT_STAGE1_APPROVED'
                : 'DRAFT_APPROVED'
              : 'DRAFT_REJECTED',
            'technician_draft',
            draftId,
            {
              decision: input.decision,
              actor_id: reviewerId,
              actor_role: reviewerRole,
              comment: input.comment,
              case_id: targetCaseId,
              case_status: caseStatus,
              approval_count: approvalCount,
              required_approvals: requiredApprovals,
              review_cycle: reviewCycle,
              pending_second_approval: pendingSecondApproval,
              edited_fields: Object.keys(editedFields),
            },
          );

          const nextRes = await db.query(
            `SELECT draft_id
               FROM technician_draft
              WHERE organization_id = $1 AND status = 'PENDING_REVIEW' AND deleted_at IS NULL
              ORDER BY created_at ASC, draft_id
              LIMIT 1`,
            [organizationId],
          );
          const nextPendingDraftId = (nextRes.rows[0]?.draft_id as string | undefined) ?? null;

          const detail = await readDetailById(db, organizationId, draftId);
          if (!detail) throw notFound('Draft not found.', 'DRAFT_NOT_FOUND');
          return {
            detail,
            promotedCaseId,
            nextPendingDraftId,
            caseStatus,
            approvalCount,
            requiredApprovals,
            reviewCycle,
            pendingSecondApproval,
          };
        });
      } catch (err) {
        const mapped = mapLifecyclePgError(err);
        if (mapped) throw mapped;
        throw err;
      }
    })();
  }

  softDeleteDraft(organizationId: string, actorId: string, role: Role, draftId: string) {
    return withTenant(this.pool, organizationId, async (db) => {
      const existing = await db.query(
        `SELECT draft_id, created_by, status
           FROM technician_draft
          WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL`,
        [organizationId, draftId],
      );
      const row = existing.rows[0];
      if (!row || (role === 'TECHNICIAN' && row.created_by !== actorId)) {
        return false;
      }
      if (role === 'TECHNICIAN' && (row.status === 'APPROVED' || row.status === 'REJECTED')) {
        throw conflict('DRAFT_FINALIZED', 'Finalized drafts cannot be deleted by a technician.');
      }

      const up = await db.query(
        `UPDATE technician_draft
            SET deleted_at = NOW(), updated_at = NOW()
          WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL
          RETURNING draft_id`,
        [organizationId, draftId],
      );
      if (!up.rows[0]) return false;

      await insertAudit(db, organizationId, actorId, 'DRAFT_DELETED', 'technician_draft', draftId, {});
      return true;
    });
  }

  ensureDraftForAttachmentUpload(organizationId: string, actorId: string, role: Role, draftId: string) {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT draft_id, created_by, status
           FROM technician_draft
          WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL`,
        [organizationId, draftId],
      );
      const row = res.rows[0];
      if (!row || (role === 'TECHNICIAN' && row.created_by !== actorId)) {
        throw notFound('Draft not found.', 'DRAFT_NOT_FOUND');
      }
      if (row.status === 'APPROVED' || row.status === 'REJECTED') {
        throw conflict('DRAFT_ALREADY_DECIDED', 'Cannot attach files to a finalized draft.');
      }
    });
  }

  insertAttachmentIfAbsent(
    organizationId: string,
    actorId: string,
    role: Role,
    draftId: string,
    input: NewDraftAttachment,
  ) {
    return withTenant(this.pool, organizationId, async (db) => {
      const draftRes = await db.query(
        `SELECT draft_id, created_by, status
           FROM technician_draft
          WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL`,
        [organizationId, draftId],
      );
      const draft = draftRes.rows[0];
      if (!draft || (role === 'TECHNICIAN' && draft.created_by !== actorId)) {
        throw notFound('Draft not found.', 'DRAFT_NOT_FOUND');
      }
      if (draft.status === 'APPROVED' || draft.status === 'REJECTED') {
        throw conflict('DRAFT_ALREADY_DECIDED', 'Cannot attach files to a finalized draft.');
      }

      const ins = await db.query(
        `INSERT INTO draft_attachment (
           attachment_id, organization_id, draft_id, client_attachment_key,
           media_type, file_name, mime_type, size_bytes, sha256, storage_uri, uploaded_by
         )
         VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
         ON CONFLICT (organization_id, draft_id, client_attachment_key) DO NOTHING
         RETURNING ${ATTACHMENT_COLUMNS}`,
        [
          input.attachmentId,
          organizationId,
          draftId,
          input.clientAttachmentKey,
          input.mediaType,
          input.fileName,
          input.mimeType,
          input.sizeBytes,
          input.sha256,
          input.storageUri,
          actorId,
        ],
      );

      if (ins.rows[0]) {
        await insertAudit(db, organizationId, actorId, 'DRAFT_ATTACHMENT_ADDED', 'draft_attachment', input.attachmentId, {
          draft_id: draftId,
          media_type: input.mediaType,
          size_bytes: input.sizeBytes,
        });
        return { attachment: mapAttachmentRow(ins.rows[0]), created: true };
      }

      const existing = await db.query(
        `SELECT ${ATTACHMENT_COLUMNS}
           FROM draft_attachment
          WHERE organization_id = $1 AND draft_id = $2 AND client_attachment_key = $3`,
        [organizationId, draftId, input.clientAttachmentKey],
      );
      const row = existing.rows[0];
      if (!row || row.deleted_at !== null) {
        throw conflict('ATTACHMENT_DELETED', 'This attachment key was previously deleted.');
      }
      if (row.sha256 !== input.sha256) {
        throw conflict('IDEMPOTENCY_KEY_REUSED', 'This Idempotency-Key was already used for a different attachment.');
      }
      return { attachment: mapAttachmentRow(row), created: false };
    });
  }

  getAttachment(organizationId: string, draftId: string, attachmentId: string, createdByFilter?: string) {
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT a.attachment_id, a.organization_id, a.draft_id, a.client_attachment_key,
                a.media_type, a.file_name, a.mime_type, a.size_bytes, a.sha256, a.storage_uri,
                a.uploaded_by, a.deleted_at, a.created_at
           FROM draft_attachment a
           JOIN technician_draft d
             ON d.organization_id = a.organization_id AND d.draft_id = a.draft_id
          WHERE a.organization_id = $1
            AND a.draft_id = $2
            AND a.attachment_id = $3
            AND a.deleted_at IS NULL
            AND d.deleted_at IS NULL
            AND ($4::uuid IS NULL OR d.created_by = $4)`,
        [organizationId, draftId, attachmentId, createdByFilter ?? null],
      );
      return res.rows[0] ? mapAttachmentRow(res.rows[0]) : null;
    });
  }

  softDeleteAttachment(
    organizationId: string,
    actorId: string,
    role: Role,
    draftId: string,
    attachmentId: string,
  ) {
    return withTenant(this.pool, organizationId, async (db) => {
      const draftRes = await db.query(
        `SELECT draft_id, created_by, status
           FROM technician_draft
          WHERE organization_id = $1 AND draft_id = $2 AND deleted_at IS NULL`,
        [organizationId, draftId],
      );
      const draft = draftRes.rows[0];
      if (!draft || (role === 'TECHNICIAN' && draft.created_by !== actorId)) {
        return false;
      }
      if (role === 'TECHNICIAN' && (draft.status === 'APPROVED' || draft.status === 'REJECTED')) {
        throw conflict('DRAFT_FINALIZED', 'Attachments on a finalized draft cannot be deleted by a technician.');
      }

      const up = await db.query(
        `UPDATE draft_attachment
            SET deleted_at = NOW()
          WHERE organization_id = $1 AND draft_id = $2 AND attachment_id = $3 AND deleted_at IS NULL
          RETURNING attachment_id`,
        [organizationId, draftId, attachmentId],
      );
      if (!up.rows[0]) return false;

      await insertAudit(db, organizationId, actorId, 'DRAFT_ATTACHMENT_DELETED', 'draft_attachment', attachmentId, {
        draft_id: draftId,
      });
      return true;
    });
  }
}
