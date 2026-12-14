import type { AuthContext } from '../../middleware/auth';
import type { Queryable } from '../../database/tenant';
import { notFound } from '../../http/errors';

export const caseMissing = () => notFound('Case not found.', 'CASE_NOT_FOUND');

// Require the evidence-bearing decision, including for legacy rows already labelled VERIFIED.
// Both search and citation open use this same join and predicate.
export const verificationQuery = `
  SELECT a.actor AS reviewer, a.created_at AS verified_at, a.details
  FROM audit_log a
  WHERE a.organization_id = c.organization_id AND a.entity_type = 'operational_case'
    AND a.entity_id = c.case_id::text AND a.action = 'CASE_VERIFIED'
    AND nullif(trim(a.actor), '') IS NOT NULL AND nullif(a.details->>'evidenceRef', '') IS NOT NULL
  ORDER BY a.audit_id DESC LIMIT 1`;
export const verificationJoin = `JOIN LATERAL (${verificationQuery}) verification ON true`;

export const eligibleCase = `c.organization_id = $1 AND c.deleted_at IS NULL
  AND c.case_status = 'VERIFIED' AND c.retrieval_eligibility = 'eligible'`;

export const summaryFields = `c.case_id, c.case_reference, c.case_title, c.symptom_text,
  c.equipment_class_id, c.subsystem_id::float8 AS subsystem_id, c.case_status`;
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
        WHERE case_id = $2::uuid AND organization_id = $1
      UNION ALL SELECT 'MEDIA', f.attachment_id::text, f.media_type, f.file_name,
        CASE WHEN $3::text <> 'TECHNICIAN' OR d.created_by::text=$4
          THEN '/api/v1/drafts/' || d.draft_id || '/attachments/' || f.attachment_id END
        FROM draft_attachment f JOIN technician_draft d USING (organization_id, draft_id)
        JOIN audit_log a ON a.organization_id=d.organization_id AND a.details->>'draft_id'=d.draft_id::text
          AND a.entity_type='operational_case' AND a.action='CASE_PROMOTED_FROM_DRAFT' AND a.entity_id=$2::text
        WHERE d.case_id=$2::uuid AND d.organization_id=$1 AND d.deleted_at IS NULL AND f.deleted_at IS NULL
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

export async function readCitation(db: Queryable, ctx: AuthContext, id: string, equipment: string | null, subsystem: number | null) {
  const { rows } = await db.query(`SELECT ${summaryFields}, c.is_synthetic, m.model_designation,
    nullif(btrim(c.corrective_action_text),'') IS NOT NULL AS has_restricted_action,
    verification.reviewer, verification.verified_at, verification.details
    FROM operational_case c ${modelJoin} ${verificationJoin}
    WHERE ${eligibleCase} AND c.case_id = $2 FOR SHARE OF c`, [ctx.organizationId, id]);
  if (!rows.length) throw caseMissing();
  const { reviewer, verified_at, details, has_restricted_action, ...summary } = rows[0];
  const strict = equipment === summary.equipment_class_id && subsystem !== null && subsystem === summary.subsystem_id;
  const steps = await readSteps(db, id, strict);
  return { ...summary, model_label: summary.model_designation || 'Model not recorded',
    evidence: await readEvidence(db, ctx, id), steps, outcome: details.outcome ?? null,
    verification: { reviewer, verified_at, evidenceRef: details.evidenceRef },
    tier3_approval_required: has_restricted_action || steps.some(s => s.supervisor_approval_required),
  };
}
