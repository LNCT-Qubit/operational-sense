import type { AuthContext } from '../../middleware/auth';
import type { Queryable } from '../../database/tenant';

export const modelJoin = `LEFT JOIN equipment_model m ON m.equipment_model_id = c.equipment_model_id
  AND m.equipment_class_id = c.equipment_class_id`;

export async function readEvidence(db: Queryable, ctx: AuthContext, id: string) {
  // The caller has already checked and locked the parent in this tenant transaction.
  // A step is selectable by number. Never duplicate its restricted instruction in an evidence label.
  const { rows: evidence } = await db.query(`
    SELECT $2::text || '/' || kind || '/' || key AS "evidenceRef", kind, label, description, url
    FROM (
      SELECT 'SOURCE' AS kind, s.source_id AS key, r.title AS label, s.evidence_role AS description, NULL::text AS url
        FROM case_source s JOIN source_reference r USING (source_id) WHERE s.case_id = $2::uuid
      UNION ALL SELECT 'MEDIA', media_id::text, media_type, NULL, NULL FROM media_evidence
        WHERE case_id = $2::uuid AND organization_id = $1 AND deleted_at IS NULL
      UNION ALL SELECT 'ATTACHMENT', f.attachment_id::text, f.media_type, f.file_name,
        CASE WHEN $3::text <> 'TECHNICIAN' OR d.created_by::text=$4
          THEN '/api/v1/drafts/' || d.draft_id || '/attachments/' || f.attachment_id END
        FROM draft_attachment f JOIN technician_draft d USING (organization_id, draft_id)
        JOIN audit_log a ON a.organization_id=d.organization_id AND a.details->>'draft_id'=d.draft_id::text
          AND a.entity_type='operational_case' AND a.action='CASE_PROMOTED_FROM_DRAFT' AND a.entity_id=$2::text
        WHERE d.case_id=$2::uuid AND d.organization_id=$1 AND d.deleted_at IS NULL AND f.deleted_at IS NULL
      UNION ALL SELECT DISTINCT 'RECORDING', d.recording_id::text, 'Recording', r.mime_type, NULL
        FROM technician_draft d JOIN recording r
          ON r.organization_id=d.organization_id AND r.recording_id=d.recording_id
        WHERE d.case_id=$2::uuid AND d.organization_id=$1 AND d.deleted_at IS NULL AND d.recording_id IS NOT NULL
      UNION ALL SELECT 'STEP', step_id::text, 'Step ' || step_number, NULL, NULL
        FROM troubleshooting_step WHERE case_id = $2::uuid
      UNION ALL SELECT 'FIELD', 'root_cause_confirmation', 'Root cause confirmation', root_cause_confirmation, NULL
        FROM operational_case WHERE case_id = $2::uuid AND organization_id = $1
          AND NULLIF(btrim(root_cause_confirmation), '') IS NOT NULL
      UNION ALL SELECT 'FIELD', 'capture_observation', 'Recorded observation', a.details->>'observation', NULL
        FROM audit_log a WHERE a.organization_id = $1 AND a.entity_id = $2::text
          AND a.entity_type = 'operational_case' AND a.action = 'CASE_PROMOTED_FROM_DRAFT'
          AND NULLIF(btrim(a.details->>'observation'), '') IS NOT NULL
    ) evidence ORDER BY kind, key`, [ctx.organizationId, id, ctx.role, ctx.userId]);
  return evidence;
}

export async function readSteps(db: Queryable, id: string, showNonIntrusive: boolean) {
  const { rows } = await db.query(`
    SELECT step_number, tier, diagnostic_question, check_measurement, safety_warning,
           supervisor_approval_required FROM troubleshooting_step WHERE case_id = $1 ORDER BY step_number`, [id]);
  return rows.map(row => {
    const restricted = ![1, 2].includes(row.tier) || row.supervisor_approval_required !== false;
    const available = showNonIntrusive && !restricted;
    return {
      step_number: row.step_number, tier: restricted && ![1, 2, 3].includes(row.tier) ? 3 : row.tier,
      diagnostic_question: available ? row.diagnostic_question : null,
      check_measurement: available ? row.check_measurement : null,
      safety_warning: row.safety_warning, supervisor_approval_required: restricted,
      access: restricted ? 'APPROVAL_REQUIRED' : available ? 'AVAILABLE' : 'INFORMATIONAL',
    };
  });
}
