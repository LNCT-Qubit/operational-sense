
/**
 * @deprecated Unmounted legacy duplicate superseded by `modules/cases`
 * (`case-lifecycle.ts`, `case.service.ts`, `case.repository.ts`, `case.routes.ts`).
 *
 * Kept temporarily ONLY because `services/backend/tests/unit.test.cjs` (Domain 2 scope)
 * imports `ReviewService` directly. Do NOT mount or add new logic here.
 * Domain 2 should migrate `tests/unit.test.cjs` to `CaseService` and delete this file.
 */
import { withTenant, type PoolLike } from '../../database/tenant';
import { badRequest, conflict, forbidden } from '../../http/errors';
import type { AuthContext, Role } from '../../middleware/auth';
import {
  caseMissing,
  modelJoin,
  readEvidence,
  readSteps,
  summaryFields,
} from '../retrieval/evidence';

export type Decision =
  | 'submit'
  | 'verify'
  | 'reject'
  | 'reopen'
  | 'resubmit'
  | 'revoke';

export interface DecisionInput {
  evidenceRef?: string;
  reason?: string;
  note?: string;
  outcome?: string;
  reviewDurationSeconds?: number;
}

const decisionRoles: Record<Decision, Role[]> = {
  submit: ['TECHNICIAN'],
  verify: ['SUPERVISOR'],
  reject: ['SUPERVISOR'],
  reopen: ['TECHNICIAN'],
  resubmit: ['TECHNICIAN'],
  revoke: ['RELIABILITY_ENGINEER', 'ADMIN'],
};

function requireReviewer(ctx: AuthContext) {
  if (ctx.role === 'TECHNICIAN') {
    throw forbidden();
  }
}

export class ReviewService {
  constructor(private readonly pool: PoolLike) {}

  /**
   * Supervisors can see both cases awaiting their first approval
   * and Tier 3 cases awaiting their second approval.
   */
  queue(ctx: AuthContext, limit: number, offset: number) {
    requireReviewer(ctx);

    return withTenant(this.pool, ctx.organizationId, async db => {
      const where = `
        FROM operational_case c
        WHERE c.organization_id = $1
          AND c.case_status IN ('SUBMITTED', 'UNDER_REVIEW')
          AND c.deleted_at IS NULL
      `;

      const { rows } = await db.query(
        `WITH pending AS (
           SELECT ${summaryFields}, c.updated_at,
                  c.risk_tier, c.required_approvals, c.approval_count
           ${where}
         ),
         page AS (
           SELECT *
           FROM pending
           ORDER BY updated_at, case_id
           LIMIT $2 OFFSET $3
         )
         SELECT
           (SELECT count(*)::int FROM pending) AS total,
           COALESCE(
             jsonb_agg(
               to_jsonb(page) - 'updated_at'
               ORDER BY updated_at, case_id
             ),
             '[]'
           ) AS items
         FROM page`,
        [ctx.organizationId, limit, offset],
      );

      return {
        ...rows[0],
        count: rows[0].items.length,
        limit,
        offset,
      };
    });
  }

  detail(ctx: AuthContext, id: string) {
    requireReviewer(ctx);

    return withTenant(this.pool, ctx.organizationId, async db => {
      const { rows } = await db.query(
        `SELECT
           ${summaryFields},
           m.model_designation,
           c.verification_duration_seconds,
           c.risk_tier,
           c.required_approvals,
           c.approval_count,
           c.review_cycle
         FROM operational_case c
         ${modelJoin}
         WHERE c.organization_id = $1
           AND c.case_id = $2
           AND c.deleted_at IS NULL
         FOR SHARE OF c`,
        [ctx.organizationId, id],
      );

      if (!rows.length) throw caseMissing();

      const history = await db.query(
        `SELECT
           substr(action, 6) AS action,
           actor AS actor_id,
           created_at AS recorded_at,
           details->>'evidenceRef' AS "evidenceRef",
           details->>'note' AS note,
           details->>'reason' AS reason,
           details->>'outcome' AS outcome
         FROM audit_log
         WHERE organization_id = $1
           AND entity_id = $2
           AND entity_type = 'operational_case'
           AND action IN (
             'CASE_SUBMITTED',
             'CASE_VERIFIED',
             'CASE_REJECTED',
             'CASE_REOPENED',
             'CASE_RESUBMITTED',
             'CASE_REVOKED'
           )
         ORDER BY audit_id`,
        [ctx.organizationId, id],
      );

      const decisions = await db.query(
        `SELECT
           decision_id,
           reviewer_id,
           reviewer_role,
           decision,
           review_stage,
           review_cycle,
           post_repair_verified,
           comments,
           decided_at
         FROM case_decision_history
         WHERE organization_id = $1
           AND case_id = $2
         ORDER BY decided_at, decision_id`,
        [ctx.organizationId, id],
      );

      const current = rows[0];
      const status = current.case_status;

      let allowedActions: string[] = [];

      if (
        ['SUBMITTED', 'UNDER_REVIEW'].includes(status) &&
        ctx.role === 'SUPERVISOR'
      ) {
        allowedActions = ['VERIFY', 'REJECT'];
      } else if (
        status === 'VERIFIED' &&
        decisionRoles.revoke.includes(ctx.role)
      ) {
        allowedActions = ['REVOKE'];
      }

      return {
        ...current,
        evidence: await readEvidence(db, ctx, id),
        steps: await readSteps(db, id, true),
        outcome:
          history.rows.find(
            (event: { action: string }) => event.action === 'VERIFIED',
          )?.outcome ?? null,
        allowed_actions: allowedActions,
        history: history.rows,
        decisions: decisions.rows,
      };
    });
  }

  decide(
    ctx: AuthContext,
    id: string,
    action: Decision,
    input: DecisionInput,
  ) {
    if (!decisionRoles[action]?.includes(ctx.role)) {
      throw forbidden();
    }

    return withTenant(this.pool, ctx.organizationId, async db => {
      // Lock the case so two supervisors cannot approve the same stage
      // concurrently.
      const { rows } = await db.query(
        `SELECT
           case_status,
           risk_tier,
           required_approvals,
           approval_count,
           review_cycle,
           created_by,
           deleted_at
         FROM operational_case
         WHERE organization_id = $1
           AND case_id = $2
           AND deleted_at IS NULL
         FOR UPDATE`,
        [ctx.organizationId, id],
      );

      if (!rows.length) throw caseMissing();

      const current = rows[0];
      const status = current.case_status as string;
      const approvalCount = Number(current.approval_count);
      const requiredApprovals = Number(current.required_approvals);
      const reviewCycle = Number(current.review_cycle);

      let nextStatus: string;
      let auditAction: string;

      switch (action) {
        case 'submit': {
          if (status !== 'DRAFT') {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'Only a draft case can be submitted.',
            );
          }

          const previous = await db.query(
            `SELECT EXISTS (
               SELECT 1
               FROM audit_log
               WHERE organization_id = $1
                 AND entity_id = $2
                 AND entity_type = 'operational_case'
                 AND action = 'CASE_REOPENED'
             ) AS reopened`,
            [ctx.organizationId, id],
          );

          if (previous.rows[0].reopened) {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'Use resubmit for a reopened case.',
            );
          }

          nextStatus = 'SUBMITTED';
          auditAction = 'CASE_SUBMITTED';
          break;
        }

        case 'resubmit': {
          if (status !== 'DRAFT') {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'Only a revised draft can be resubmitted.',
            );
          }

          const previous = await db.query(
            `SELECT EXISTS (
               SELECT 1
               FROM audit_log
               WHERE organization_id = $1
                 AND entity_id = $2
                 AND entity_type = 'operational_case'
                 AND action = 'CASE_REOPENED'
             ) AS reopened`,
            [ctx.organizationId, id],
          );

          if (!previous.rows[0].reopened) {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'Only a reopened case can be resubmitted.',
            );
          }

          nextStatus = 'SUBMITTED';
          auditAction = 'CASE_RESUBMITTED';
          break;
        }

        case 'reopen': {
          if (status !== 'REJECTED') {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'Only a rejected case can be reopened.',
            );
          }

          const origin = await db.query(
            `SELECT
               CASE
                 WHEN a.action = 'CASE_CREATED' THEN a.actor
                 ELSE d.created_by::text
               END AS creator
             FROM audit_log a
             LEFT JOIN technician_draft d
               ON a.action = 'CASE_PROMOTED_FROM_DRAFT'
              AND d.organization_id = a.organization_id
              AND d.case_id = $2::uuid
              AND d.draft_id::text = a.details->>'draft_id'
             WHERE a.organization_id = $1
               AND a.entity_id = $2::text
               AND a.entity_type = 'operational_case'
               AND a.action IN (
                 'CASE_CREATED',
                 'CASE_PROMOTED_FROM_DRAFT'
               )
             ORDER BY a.audit_id
             LIMIT 1`,
            [ctx.organizationId, id],
          );

          if (origin.rows[0]?.creator !== ctx.userId) {
            throw forbidden(
              'Only the original technician can reopen this case.',
            );
          }

          // Migration 018 automatically increments review_cycle
          // and resets approval_count when REJECTED -> DRAFT.
          nextStatus = 'DRAFT';
          auditAction = 'CASE_REOPENED';
          break;
        }

        case 'verify': {
          if (!['SUBMITTED', 'UNDER_REVIEW'].includes(status)) {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'This case is not waiting for supervisor approval.',
            );
          }

          if (!input.evidenceRef?.trim()) {
            throw badRequest(
              'VALIDATION_ERROR',
              'Select evidence for this case.',
              [
                {
                  field: 'evidenceRef',
                  issue: 'Evidence is required for approval.',
                },
              ],
            );
          }

          const evidence = await readEvidence(db, ctx, id);

          if (
            !evidence.some(
              e => e.evidenceRef === input.evidenceRef,
            )
          ) {
            throw badRequest(
              'VALIDATION_ERROR',
              'Select evidence for this case.',
              [
                {
                  field: 'evidenceRef',
                  issue: 'Unknown case evidence.',
                },
              ],
            );
          }

          if (approvalCount >= requiredApprovals) {
            throw conflict(
              'APPROVAL_QUORUM_REACHED',
              'This case already has the required approvals.',
            );
          }

          const reviewStage = approvalCount + 1;

          // Tier 3: first approval moves to UNDER_REVIEW.
          // Final approval moves to VERIFIED.
          nextStatus =
            reviewStage < requiredApprovals
              ? 'UNDER_REVIEW'
              : 'VERIFIED';

          // Record each supervisor's decision in the append-only history.
          // Database constraints enforce distinct reviewers and valid stages.
          await db.query(
            `INSERT INTO case_decision_history (
               organization_id,
               case_id,
               reviewer_id,
               reviewer_role,
               decision,
               review_stage,
               review_cycle,
               post_repair_verified,
               comments
             )
             VALUES ($1, $2, $3, $4, 'APPROVED', $5, $6, false, $7)`,
            [
              ctx.organizationId,
              id,
              ctx.userId,
              ctx.role,
              reviewStage,
              reviewCycle,
              input.note ?? null,
            ],
          );

          // Increment the quorum count in the same transaction.
          await db.query(
            `UPDATE operational_case
             SET approval_count = $3,
                 case_status = $4,
                 retrieval_eligibility = $5,
                 verification_duration_seconds =
                   COALESCE($6, verification_duration_seconds),
                 updated_at = now()
             WHERE organization_id = $1
               AND case_id = $2`,
            [
              ctx.organizationId,
              id,
              approvalCount + 1,
              nextStatus,
              nextStatus === 'VERIFIED' ? 'eligible' : 'excluded',
              input.reviewDurationSeconds ?? null,
            ],
          );

          auditAction =
            nextStatus === 'VERIFIED'
              ? 'CASE_VERIFIED'
              : 'CASE_APPROVAL_RECORDED';

          break;
        }

        case 'reject': {
          if (!['SUBMITTED', 'UNDER_REVIEW'].includes(status)) {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'Only a case awaiting review can be rejected.',
            );
          }

          if (!input.reason?.trim() && !input.note?.trim()) {
            throw badRequest(
              'VALIDATION_ERROR',
              'A rejection reason is required.',
              [
                {
                  field: 'reason',
                  issue: 'Provide a reason for rejection.',
                },
              ],
            );
          }

          const reviewStage = Math.min(
            approvalCount + 1,
            requiredApprovals,
          );

          await db.query(
            `INSERT INTO case_decision_history (
               organization_id,
               case_id,
               reviewer_id,
               reviewer_role,
               decision,
               review_stage,
               review_cycle,
               post_repair_verified,
               comments
             )
             VALUES ($1, $2, $3, $4, 'REJECTED', $5, $6, false, $7)`,
            [
              ctx.organizationId,
              id,
              ctx.userId,
              ctx.role,
              reviewStage,
              reviewCycle,
              input.note ?? input.reason,
            ],
          );

          nextStatus = 'REJECTED';
          auditAction = 'CASE_REJECTED';

          await db.query(
            `UPDATE operational_case
             SET case_status = 'REJECTED',
                 retrieval_eligibility = 'excluded',
                 updated_at = now()
             WHERE organization_id = $1
               AND case_id = $2`,
            [ctx.organizationId, id],
          );

          break;
        }



        case 'revoke': {
          if (status !== 'VERIFIED') {
            throw conflict(
              'INVALID_CASE_TRANSITION',
              'Only a verified case can be revoked.',
            );
          }

          if (!input.reason?.trim()) {
            throw badRequest(
              'VALIDATION_ERROR',
              'A revocation reason is required.',
              [
                {
                  field: 'reason',
                  issue: 'Provide a reason for revocation.',
                },
              ],
            );
          }

          await db.query(
            `INSERT INTO case_decision_history (
               organization_id,
               case_id,
               reviewer_id,
               reviewer_role,
               decision,
               review_stage,
               review_cycle,
               post_repair_verified,
               comments
             )
             VALUES ($1, $2, $3, $4, 'REVOKED', $5, $6, false, $7)`,
            [
              ctx.organizationId,
              id,
              ctx.userId,
              ctx.role,
              requiredApprovals,
              reviewCycle,
              input.reason.trim(),
            ],
          );

          nextStatus = 'REVOKED';
          auditAction = 'CASE_REVOKED';

          await db.query(
            `UPDATE operational_case
             SET case_status = 'REVOKED',
                 retrieval_eligibility = 'excluded',
                 revoked_at = now(),
                 updated_at = now()
             WHERE organization_id = $1
               AND case_id = $2`,
            [ctx.organizationId, id],
          );

          break;
        }

        default: {
          throw badRequest(
            'VALIDATION_ERROR',
            'Unsupported review action.',
          );
        }
      }

      if (
        action === 'submit' ||
        action === 'resubmit' ||
        action === 'reopen'
      ) {
        await db.query(
          `UPDATE operational_case
           SET case_status = $3,
               retrieval_eligibility = 'excluded',
               updated_at = now()
           WHERE organization_id = $1
             AND case_id = $2`,
          [ctx.organizationId, id, nextStatus],
        );
      }

      await db.query(
        `INSERT INTO audit_log (
           organization_id,
           entity_id,
           entity_type,
           actor,
           action,
           details
         )
         VALUES ($1, $2, 'operational_case', $3, $4, $5::jsonb)`,
        [
          ctx.organizationId,
          id,
          ctx.userId,
          auditAction,
          JSON.stringify({
            ...input,
            reviewStage:
              action === 'verify' || action === 'reject'
                ? approvalCount + 1
                : undefined,
            reviewCycle,
            previousStatus: status,
            newStatus: nextStatus,
          }),
        ],
      );

      return {
        caseId: id,
        status: nextStatus,
        approvalCount:
          action === 'verify'
            ? approvalCount + 1
            : action === 'reopen'
              ? 0
              : approvalCount,
        requiredApprovals,
        reviewCycle:
          action === 'reopen' ? reviewCycle + 1 : reviewCycle,
      };
    });
  }
}
