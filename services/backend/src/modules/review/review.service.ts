import { withTenant, type PoolLike } from '../../database/tenant';
import { badRequest, conflict, forbidden } from '../../http/errors';
import type { AuthContext, Role } from '../../middleware/auth';
import { caseMissing, modelJoin, readEvidence, readSteps, summaryFields } from '../retrieval/evidence';

const transitions = {
  submit: ['DRAFT', 'SUBMITTED', 'CASE_SUBMITTED'],
  verify: ['SUBMITTED', 'VERIFIED', 'CASE_VERIFIED'],
  reject: ['SUBMITTED', 'REJECTED', 'CASE_REJECTED'],
  reopen: ['REJECTED', 'DRAFT', 'CASE_REOPENED'],
  resubmit: ['DRAFT', 'SUBMITTED', 'CASE_RESUBMITTED'],
  revoke: ['VERIFIED', 'REVOKED', 'CASE_REVOKED'],
} as const;
export type Decision = keyof typeof transitions;
export interface DecisionInput { evidenceRef?: string; reason?: string; note?: string; outcome?: string; reviewDurationSeconds?: number }

const decisionRoles: Record<Decision, Role[]> = {
  submit: ['TECHNICIAN'], verify: ['SUPERVISOR'], reject: ['SUPERVISOR'],
  reopen: ['TECHNICIAN'], resubmit: ['TECHNICIAN'], revoke: ['RELIABILITY_ENGINEER', 'ADMIN'],
};

function requireReviewer(ctx: AuthContext) {
  if (ctx.role === 'TECHNICIAN') throw forbidden();
}

export class ReviewService {
  constructor(private readonly pool: PoolLike) {}

  queue(ctx: AuthContext, limit: number, offset: number) {
    requireReviewer(ctx);
    return withTenant(this.pool, ctx.organizationId, async db => {
      const where = "FROM operational_case c WHERE c.organization_id = $1 AND c.case_status = 'SUBMITTED' AND c.deleted_at IS NULL";
      const { rows } = await db.query(`WITH pending AS (SELECT ${summaryFields}, c.updated_at ${where}),
        page AS (SELECT * FROM pending ORDER BY updated_at, case_id LIMIT $2 OFFSET $3)
        SELECT (SELECT count(*)::int FROM pending) AS total,
        COALESCE(jsonb_agg(to_jsonb(page) - 'updated_at' ORDER BY updated_at, case_id), '[]') AS items FROM page`,
      [ctx.organizationId, limit, offset]);
      return { ...rows[0], count: rows[0].items.length, limit, offset };
    });
  }

  detail(ctx: AuthContext, id: string) {
    requireReviewer(ctx);
    return withTenant(this.pool, ctx.organizationId, async db => {
      const { rows } = await db.query(`SELECT ${summaryFields}, m.model_designation, c.verification_duration_seconds
        FROM operational_case c ${modelJoin} WHERE c.organization_id=$1 AND c.case_id=$2
        AND c.deleted_at IS NULL FOR SHARE OF c`, [ctx.organizationId, id]);
      if (!rows.length) throw caseMissing();
      const history = await db.query(`SELECT substr(action, 6) AS action, actor AS actor_id,
        created_at AS recorded_at, details->>'evidenceRef' AS "evidenceRef",
        details->>'note' AS note, details->>'reason' AS reason, details->>'outcome' AS outcome
        FROM audit_log WHERE organization_id=$1 AND entity_id=$2 AND entity_type='operational_case'
          AND action IN ('CASE_SUBMITTED','CASE_VERIFIED','CASE_REJECTED','CASE_REOPENED','CASE_RESUBMITTED','CASE_REVOKED')
        ORDER BY audit_id`, [ctx.organizationId, id]);
      const status = rows[0].case_status;
      return { ...rows[0], evidence: await readEvidence(db, ctx, id), steps: await readSteps(db, id, true),
        outcome: history.rows.find(event => event.action === 'VERIFIED')?.outcome ?? null,
        allowed_actions: status === 'SUBMITTED' && ctx.role === 'SUPERVISOR' ? ['VERIFY', 'REJECT']
          : status === 'VERIFIED' && decisionRoles.revoke.includes(ctx.role) ? ['REVOKE'] : [],
        history: history.rows };
    });
  }

  decide(ctx: AuthContext, id: string, action: Decision, input: DecisionInput) {
    if (!decisionRoles[action].includes(ctx.role)) throw forbidden();
    const [before, status, auditAction] = transitions[action];
    return withTenant(this.pool, ctx.organizationId, async db => {
      const ids = [ctx.organizationId, id];
      const { rows } = await db.query(`SELECT case_status FROM operational_case
        WHERE organization_id=$1 AND case_id=$2 AND deleted_at IS NULL FOR UPDATE`, ids);
      if (!rows.length) throw caseMissing();
      if (rows[0].case_status !== before) throw conflict('INVALID_CASE_TRANSITION', 'Reload the case to see available actions.');
      if (action === 'reopen') {
        // A draft promotion records the supervisor as its actor. Resolve the author from the linked draft.
        const origin = await db.query(`SELECT CASE WHEN a.action = 'CASE_CREATED' THEN a.actor
            ELSE d.created_by::text END AS creator
          FROM audit_log a LEFT JOIN technician_draft d ON a.action = 'CASE_PROMOTED_FROM_DRAFT'
            AND d.organization_id = a.organization_id AND d.case_id = $2::uuid
            AND d.draft_id::text = a.details->>'draft_id'
          WHERE a.organization_id = $1 AND a.entity_id = $2::text AND a.entity_type = 'operational_case'
            AND a.action IN ('CASE_CREATED', 'CASE_PROMOTED_FROM_DRAFT')
          ORDER BY a.audit_id LIMIT 1`, ids);
        if (origin.rows[0]?.creator !== ctx.userId) throw forbidden('Only the original technician can reopen this case.');
      }
      if (action === 'submit' || action === 'resubmit') {
        const { rows: history } = await db.query(`SELECT EXISTS (SELECT 1 FROM audit_log
          WHERE organization_id = $1 AND entity_id = $2 AND entity_type = 'operational_case'
            AND action = 'CASE_REOPENED') AS reopened`, ids);
        if (action === 'submit' && history[0].reopened) {
          throw conflict('INVALID_CASE_TRANSITION', 'Use resubmit for a reopened case.');
        }
        if (action === 'resubmit' && !history[0].reopened) {
          throw conflict('INVALID_CASE_TRANSITION', 'Only a reopened case can be resubmitted.');
        }
      }
      if (action === 'verify') {
        const evidence = await readEvidence(db, ctx, id);
        if (!evidence.some(e => e.evidenceRef === input.evidenceRef)) {
          throw badRequest('VALIDATION_ERROR', 'Select evidence for this case.', [{ field: 'evidenceRef', issue: 'Unknown case evidence.' }]);
        }
      }
      if (action === 'verify' || action === 'reject') {
        await db.query(`INSERT INTO case_verification (case_id, reviewer, review_date, overall_decision, comments)
          VALUES ($1,$2,CURRENT_DATE,$3,$4)`, [id, ctx.userId, action === 'verify' ? 'APPROVED' : 'REJECTED', input.note ?? input.reason ?? null]);
      }
      await db.query(`UPDATE operational_case SET case_status=$3, retrieval_eligibility=$4, updated_at=now(),
        verification_duration_seconds=COALESCE($5,verification_duration_seconds) WHERE organization_id=$1 AND case_id=$2`,
      [...ids, status, action === 'verify' ? 'eligible' : 'excluded', input.reviewDurationSeconds ?? null]);
      // Ingestion owns creation of real vectors. Never resurrect a stale vector on verification.
      await db.query(`UPDATE historical_case SET status=$3, embedding=NULL WHERE organization_id=$1 AND case_id=$2`, [...ids, status]);
      await db.query(`INSERT INTO audit_log (organization_id, entity_id, entity_type, actor, action, details)
        VALUES ($1,$2,'operational_case',$3,$4,$5::jsonb)`, [...ids, ctx.userId, auditAction, JSON.stringify(input)]);
      return { caseId: id, status };
    });
  }
}
