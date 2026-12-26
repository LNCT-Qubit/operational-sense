import { ApiError, badRequest, conflict, forbidden, notFound } from '../../http/errors';
import type { AuthContext } from '../../middleware/auth';
import type { RetrievalClient } from '../search/retrieval.client';
import type { Logger } from '../../http/logger';
import { redactCaseForViewer, REVIEWER_ROLES } from './case-lifecycle';
import type {
  ApproveGuidedStepInput,
  CaseDecisionResult,
  CaseDecisionRow,
  CaseListFilter,
  CaseReopenResult,
  CaseReviewDetail,
  CaseStore,
  CaseSubmitResult,
  CreateCaseInput,
  GuidedSessionStepRow,
  LogGuidedStepInput,
  NextCheckProposal,
  OperationalCaseRow,
  PatchCaseInput,
  ResolveCaseInput,
  ReviewDecision,
  ReviewDecisionInput,
  ReviewerRole,
  ReviewQueueResult,
  SupervisorDashboardSummary,
} from './case.types';

const SAFETY_BANNER = 'Diagnosis is not confirmed — perform one check at a time.';

export class CaseService {
  constructor(
    private readonly store: CaseStore,
    private readonly retrieval: RetrievalClient | null = null,
    private readonly logger: Logger | null = null,
  ) {}

  create(ctx: AuthContext, input: CreateCaseInput) {
    // A case is born DRAFT or SUBMITTED for EVERY role. VERIFIED/REJECTED/REVOKED are reachable only via
    // the review decisions, otherwise a reviewer could mint a "verified" case with no decision record.
    if (input.caseStatus && !['DRAFT', 'SUBMITTED'].includes(input.caseStatus)) {
      if (ctx.role === 'TECHNICIAN') {
        throw forbidden('Technicians may only create cases with status DRAFT or SUBMITTED.');
      }
      throw badRequest(
        'LIFECYCLE_STATUS_NOT_SETTABLE',
        'A new case can only start as DRAFT or SUBMITTED. Use the review decision endpoints for other statuses.',
      );
    }
    // Retrieval eligibility is derived from the lifecycle, never supplied by the client.
    if (input.retrievalEligibility && input.retrievalEligibility !== 'demo_only_until_expert_review') {
      throw badRequest(
        'LIFECYCLE_FIELD_NOT_SETTABLE',
        'retrievalEligibility is set by the review lifecycle and cannot be supplied when creating a case.',
        [{ field: 'retrievalEligibility', issue: 'derived from case status' }],
      );
    }
    return this.store.createCase(ctx.organizationId, ctx.userId, input);
  }

  async list(ctx: AuthContext, filter: CaseListFilter) {
    const viewer = { userId: ctx.userId, role: ctx.role };
    const result = await this.store.listCases(ctx.organizationId, filter, viewer);
    return {
      ...result,
      items: result.items.map((row) => redactCaseForViewer(row, viewer)),
    };
  }

  async get(ctx: AuthContext, caseId: string): Promise<OperationalCaseRow> {
    const viewer = { userId: ctx.userId, role: ctx.role };
    const item = await this.store.getCase(ctx.organizationId, caseId, viewer);
    if (!item) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return redactCaseForViewer(item, viewer);
  }

  async patch(ctx: AuthContext, caseId: string, patch: PatchCaseInput): Promise<OperationalCaseRow> {
    const updated = await this.store.patchCase(ctx.organizationId, ctx.userId, ctx.role, caseId, patch);
    if (!updated) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return redactCaseForViewer(updated, { userId: ctx.userId, role: ctx.role });
  }

  async remove(ctx: AuthContext, caseId: string): Promise<void> {
    // A VERIFIED case must be revoked WITH a reason first; DELETE must not be a silent revoke.
    const current = await this.get(ctx, caseId);
    if (current.case_status === 'VERIFIED') {
      throw conflict(
        'REVOKE_REQUIRED',
        'Verified cases must be revoked with a reason (POST /cases/:id/revoke) before they can be retired.',
      );
    }
    const deleted = await this.store.softDeleteCase(ctx.organizationId, ctx.userId, caseId);
    if (!deleted) throw notFound('Case not found.', 'CASE_NOT_FOUND');
  }

  async listGuidedSteps(ctx: AuthContext, caseId: string): Promise<GuidedSessionStepRow[]> {
    await this.get(ctx, caseId);
    return this.store.listGuidedSteps(ctx.organizationId, caseId);
  }

  async proposeNextCheck(ctx: AuthContext, caseId: string): Promise<NextCheckProposal> {
    const item = await this.get(ctx, caseId);
    const [priorSteps, candidates] = await Promise.all([
      this.store.listGuidedSteps(ctx.organizationId, caseId),
      this.store.listCandidateSteps(ctx.organizationId, item.equipment_class_id, item.subsystem_id),
    ]);

    const stepOrder = priorSteps.length + 1;
    const doneChecks = new Set(priorSteps.map((s) => s.recommended_check.trim().toLowerCase()));
    const remaining = candidates.filter((c) => !doneChecks.has(c.check_measurement.trim().toLowerCase()));

    let proposal: NextCheckProposal | null = null;
    if (this.retrieval && remaining.length > 0) {
      try {
        const rec = await this.retrieval.suggestNextCheck({
          organization_id: ctx.organizationId,
          case_id: caseId,
          equipment_class_id: item.equipment_class_id,
          subsystem_id: item.subsystem_id,
          symptom: item.symptom_text,
          prior_steps: priorSteps.map((s) => ({
            step_order: s.step_order,
            tier: s.tier,
            recommended_check: s.recommended_check,
            technician_result: s.technician_result,
          })),
          candidate_checks: remaining.map((c) => ({
            step_id: c.step_id,
            step_number: c.step_number,
            tier: c.tier,
            check_measurement: c.check_measurement,
            expected_observation: c.expected_observation,
            safety_warning: c.safety_warning,
            supervisor_approval_required: c.supervisor_approval_required,
          })),
        });
        if (rec?.check_title && rec?.procedure) {
          const checkTitle = rec.check_title;
          const aiTier = (rec.tier === 1 || rec.tier === 2 || rec.tier === 3 ? rec.tier : 1) as 1 | 2 | 3;
          const matchedCandidate = remaining.find(
            (c) => c.check_measurement.trim().toLowerCase() === checkTitle.trim().toLowerCase(),
          );
          // The AI may raise a stored tier, never lower it.
          const tier = Math.max(aiTier, matchedCandidate?.tier ?? 1) as 1 | 2 | 3;
          const requiresApproval = tier === 3 || Boolean(matchedCandidate?.supervisor_approval_required);
          proposal = {
            safety_banner: SAFETY_BANNER,
            step_order: stepOrder,
            tier,
            requires_supervisor_approval: requiresApproval,
            check_title: checkTitle,
            procedure: rec.procedure,
            safety_warning: rec.safety_warning ?? null,
            cited_case_ids: rec.cited_case_ids ?? [],
            differentiates_between: rec.differentiates_between ?? [],
            can_proceed_to_resolution: priorSteps.length >= 1,
          };
        }
      } catch {
        // Fall through to deterministic DB selection below
      }
    }

    if (!proposal && remaining.length > 0) {
      const sorted = [...remaining].sort((a, b) => a.tier - b.tier || a.step_number - b.step_number);
      const picked = sorted[0];
      const causes = Array.from(
        new Set(
          remaining
            .map((c) => c.confirmed_cause || c.primary_suspected_cause)
            .filter((v): v is string => Boolean(v && v.trim())),
        ),
      ).slice(0, 4);

      proposal = {
        safety_banner: SAFETY_BANNER,
        step_order: stepOrder,
        tier: picked.tier,
        requires_supervisor_approval: picked.tier === 3 || picked.supervisor_approval_required,
        check_title: picked.check_measurement,
        procedure: picked.diagnostic_question || picked.expected_observation || `Inspect and measure: ${picked.check_measurement}`,
        safety_warning: picked.safety_warning,
        cited_case_ids: [picked.case_reference],
        differentiates_between: causes,
        can_proceed_to_resolution: priorSteps.length >= 1,
      };
    }

    if (!proposal) {
      const defaultTier: 1 | 2 | 3 = stepOrder === 1 ? 1 : 2;
      proposal = {
        safety_banner: SAFETY_BANNER,
        step_order: stepOrder,
        tier: defaultTier,
        requires_supervisor_approval: false,
        check_title: stepOrder === 1 ? 'External visual & temperature check' : 'Operating vibration & load check',
        procedure:
          stepOrder === 1
            ? `Inspect ${item.equipment_class_id} exterior, seals, cooling airflow, and loose fittings without disassembly.`
            : `Verify operating load, pressure/temperature reading, and abnormal noise/vibration under safe running conditions.`,
        safety_warning: 'Follow site PPE and isolation requirements before inspection.',
        cited_case_ids: [],
        differentiates_between: [],
        can_proceed_to_resolution: priorSteps.length >= 1,
      };
    }

    await this.store.logCaseAudit(ctx.organizationId, ctx.userId, caseId, 'AI_CHECK_PROPOSED', {
      step_order: proposal.step_order,
      tier: proposal.tier,
      requires_supervisor_approval: proposal.requires_supervisor_approval,
      check_title: proposal.check_title,
      cited_case_ids: proposal.cited_case_ids,
    });

    return proposal;
  }

  async approveGuidedStep(ctx: AuthContext, caseId: string, input: ApproveGuidedStepInput) {
    if (!REVIEWER_ROLES.has(ctx.role)) {
      throw forbidden('Only a supervisor, reliability engineer or admin can approve a Tier 3 step.');
    }
    const res = await this.store.approveGuidedStep(
      ctx.organizationId, ctx.userId, ctx.role as ReviewerRole, caseId, input,
    );
    if (!res) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return res;
  }

  async logGuidedStep(ctx: AuthContext, caseId: string, input: LogGuidedStepInput): Promise<GuidedSessionStepRow> {
    await this.get(ctx, caseId);

    if (input.tier === 3) {
      if (!input.supervisor_preapproved_by) {
        throw new ApiError(
          403,
          'TIER3_SUPERVISOR_APPROVAL_REQUIRED',
          'Tier 3 intrusive actions require explicit pre-approval from another supervisor, reliability engineer, or admin.',
        );
      }
      if (input.supervisor_preapproved_by.toLowerCase() === ctx.userId.toLowerCase()) {
        throw new ApiError(
          403,
          'SELF_APPROVAL_PROHIBITED',
          'A user cannot pre-approve their own Tier 3 guided troubleshooting step.',
        );
      }
    }

    return this.store.insertGuidedStep(ctx.organizationId, ctx.userId, caseId, input);
  }

  async resolveCase(ctx: AuthContext, caseId: string, input: ResolveCaseInput): Promise<OperationalCaseRow> {
    const resolved = await this.store.resolveCase(ctx.organizationId, ctx.userId, ctx.role, caseId, input);
    if (!resolved) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return redactCaseForViewer(resolved, { userId: ctx.userId, role: ctx.role });
  }

  // ---- S3-09 / Migration 019 lifecycle / review queue / audit -----------------------------

  async submit(ctx: AuthContext, caseId: string): Promise<CaseSubmitResult> {
    const res = await this.store.submitCase(ctx.organizationId, ctx.userId, ctx.role, caseId);
    if (!res) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return res;
  }

  async resubmit(ctx: AuthContext, caseId: string): Promise<CaseSubmitResult> {
    const res = await this.store.submitCase(ctx.organizationId, ctx.userId, ctx.role, caseId, { requireReopened: true });
    if (!res) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return res;
  }

  async reopen(ctx: AuthContext, caseId: string): Promise<CaseReopenResult> {
    const res = await this.store.reopenCase(ctx.organizationId, ctx.userId, ctx.role, caseId);
    if (!res) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return res;
  }

  /** Verify (approve). Tier 3 cases need two distinct reviewers; the first keeps the case SUBMITTED (excluded). */
  async verify(ctx: AuthContext, caseId: string, input: ReviewDecisionInput) {
    const res = await this.decide(ctx, caseId, 'APPROVED', input);
    let indexed = false;
    if (res.final_verified && this.retrieval) {
      try {
        indexed = (await this.retrieval.embedCase({ organizationId: ctx.organizationId, caseId })).indexed;
      } catch (err) {
        // Verification is already committed; indexing can be retried by the ingest job.
        this.logger?.warn('case verified but retrieval embedding skipped', {
          case_id: caseId,
          reason: err instanceof Error ? err.message : 'unknown error',
        });
      }
    }
    return { ...res, indexed_for_retrieval: indexed };
  }

  reject(ctx: AuthContext, caseId: string, input: ReviewDecisionInput) {
    return this.decide(ctx, caseId, 'REJECTED', input);
  }

  revoke(ctx: AuthContext, caseId: string, input: ReviewDecisionInput) {
    return this.decide(ctx, caseId, 'REVOKED', input);
  }

  async listDecisions(ctx: AuthContext, caseId: string): Promise<CaseDecisionRow[]> {
    await this.get(ctx, caseId);
    return this.store.listDecisions(ctx.organizationId, caseId);
  }

  reviewQueue(ctx: AuthContext, limit: number, offset: number): Promise<ReviewQueueResult> {
    if (!REVIEWER_ROLES.has(ctx.role)) {
      throw forbidden('Only a supervisor, reliability engineer or admin can access the review queue.');
    }
    return this.store.getReviewQueue(ctx.organizationId, limit, offset);
  }

  async reviewDetail(ctx: AuthContext, caseId: string): Promise<CaseReviewDetail> {
    if (!REVIEWER_ROLES.has(ctx.role)) {
      throw forbidden('Only a supervisor, reliability engineer or admin can inspect case review details.');
    }
    const detail = await this.store.getReviewDetail(ctx.organizationId, ctx, caseId);
    if (!detail) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return detail;
  }

  private async decide(
    ctx: AuthContext,
    caseId: string,
    decision: ReviewDecision,
    input: ReviewDecisionInput,
  ): Promise<CaseDecisionResult> {
    if (!REVIEWER_ROLES.has(ctx.role)) {
      throw forbidden('Only a supervisor, reliability engineer or admin can record a review decision.');
    }
    const res = await this.store.decideCase(
      ctx.organizationId,
      ctx.userId,
      ctx.role as ReviewerRole,
      caseId,
      decision,
      input,
    );
    if (!res) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return res;
  }

  getSupervisorDashboard(ctx: AuthContext): Promise<SupervisorDashboardSummary> {
    return this.store.getSupervisorDashboard(ctx.organizationId);
  }
}
