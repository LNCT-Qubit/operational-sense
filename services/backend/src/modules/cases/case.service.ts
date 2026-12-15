import { ApiError, conflict, forbidden, notFound } from '../../http/errors';
import type { AuthContext } from '../../middleware/auth';
import type { RetrievalClient } from '../search/retrieval.client';
import type {
  CaseListFilter,
  CaseStore,
  CreateCaseInput,
  GuidedSessionStepRow,
  LogGuidedStepInput,
  NextCheckProposal,
  OperationalCaseRow,
  PatchCaseInput,
  ResolveCaseInput,
  SupervisorDashboardSummary,
} from './case.types';

const SAFETY_BANNER = 'Diagnosis is not confirmed — perform one check at a time.';
const REVIEWER_ROLES = new Set(['SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN']);

export class CaseService {
  constructor(
    private readonly store: CaseStore,
    private readonly retrieval: RetrievalClient | null = null,
  ) {}

  create(ctx: AuthContext, input: CreateCaseInput) {
    if (input.caseStatus === 'SUBMITTED' && ctx.role !== 'TECHNICIAN') throw forbidden();
    if ((input.caseStatus && !['DRAFT', 'SUBMITTED'].includes(input.caseStatus)) || input.retrievalEligibility === 'eligible') {
      throw conflict('INVALID_CASE_TRANSITION', 'Use evidence-based review to change case eligibility.');
    }
    return this.store.createCase(ctx.organizationId, ctx.userId, input);
  }

  list(ctx: AuthContext, filter: CaseListFilter) {
    return this.store.listCases(ctx.organizationId, filter);
  }

  async get(ctx: AuthContext, caseId: string): Promise<OperationalCaseRow> {
    const item = await this.store.getCase(ctx.organizationId, caseId);
    if (!item) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return item;
  }

  async patch(ctx: AuthContext, caseId: string, patch: PatchCaseInput): Promise<OperationalCaseRow> {
    const updated = await this.store.patchCase(ctx.organizationId, ctx.userId, caseId, patch);
    if (!updated) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return updated;
  }

  async remove(ctx: AuthContext, caseId: string): Promise<void> {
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
          const tier = (rec.tier === 1 || rec.tier === 2 || rec.tier === 3 ? rec.tier : 1) as 1 | 2 | 3;
          proposal = {
            safety_banner: SAFETY_BANNER,
            step_order: stepOrder,
            tier,
            requires_supervisor_approval: tier === 3,
            check_title: rec.check_title,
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
      check_title: proposal.check_title,
      cited_case_ids: proposal.cited_case_ids,
    });

    return proposal;
  }

  async logGuidedStep(ctx: AuthContext, caseId: string, input: LogGuidedStepInput): Promise<GuidedSessionStepRow> {
    await this.get(ctx, caseId);

    const isReviewer = REVIEWER_ROLES.has(ctx.role);
    if (input.tier === 3 && !input.supervisor_preapproved_by && !isReviewer) {
      throw new ApiError(
        403,
        'TIER3_SUPERVISOR_APPROVAL_REQUIRED',
        'Tier 3 intrusive actions require supervisor pre-approval before logging or execution.',
      );
    }

    const preapprovedBy =
      input.tier === 3 && !input.supervisor_preapproved_by && isReviewer
        ? ctx.userId
        : input.supervisor_preapproved_by;

    return this.store.insertGuidedStep(ctx.organizationId, ctx.userId, caseId, {
      ...input,
      supervisor_preapproved_by: preapprovedBy,
    });
  }

  async resolveCase(ctx: AuthContext, caseId: string, input: ResolveCaseInput): Promise<OperationalCaseRow> {
    const resolved = await this.store.resolveCase(ctx.organizationId, ctx.userId, caseId, input);
    if (!resolved) throw notFound('Case not found.', 'CASE_NOT_FOUND');
    return resolved;
  }

  getSupervisorDashboard(ctx: AuthContext): Promise<SupervisorDashboardSummary> {
    return this.store.getSupervisorDashboard(ctx.organizationId);
  }
}
