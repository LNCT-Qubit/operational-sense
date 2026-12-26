import { asyncHandler, type Handler } from '../../http/types';
import { headerValue, parsePagination, requireUuidParam } from '../../http/validation';
import {
  parseCaseListQuery,
  validateCreateCase,
  validateEmptyLifecycleBody,
  validateApproveGuidedStep,
  validateLogGuidedStep,
  validatePatchCase,
  validateResolveCase,
  validateReviewDecision,
} from './case.validation';
import type { CaseService } from './case.service';

export function createCaseHandlers(service: CaseService) {
  const create: Handler = asyncHandler(async (req, res) => {
    const input = validateCreateCase(req.body, headerValue(req, 'idempotency-key'));
    const { item, created } = await service.create(req.auth!, input);
    res.setHeader('Location', `/api/v1/cases/${item.case_id}`);
    res.status(created ? 201 : 200).json({ duplicate: !created, case: item });
  });

  const list: Handler = asyncHandler(async (req, res) => {
    const { limit, offset } = parsePagination(req.query);
    const filters = parseCaseListQuery(req.query);
    const result = await service.list(req.auth!, { limit, offset, ...filters });
    res.status(200).json({
      items: result.items,
      count: result.items.length,
      total: result.total,
      limit,
      offset,
    });
  });

  const reviewQueue: Handler = asyncHandler(async (req, res) => {
    const { limit, offset } = parsePagination(req.query);
    const result = await service.reviewQueue(req.auth!, limit, offset);
    res.status(200).json(result);
  });

  const reviewDetail: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const detail = await service.reviewDetail(req.auth!, caseId);
    res.status(200).json({ case: detail });
  });

  const get: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const item = await service.get(req.auth!, caseId);
    res.status(200).json({ case: item });
  });

  const patch: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const body = validatePatchCase(req.body);
    const item = await service.patch(req.auth!, caseId, body);
    res.status(200).json({ case: item });
  });

  const remove: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    await service.remove(req.auth!, caseId);
    res.status(200).json({ deleted: true, id: caseId });
  });

  const proposeNextCheck: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const proposal = await service.proposeNextCheck(req.auth!, caseId);
    res.status(200).json(proposal);
  });

  const listGuidedSteps: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const items = await service.listGuidedSteps(req.auth!, caseId);
    res.status(200).json({ items, count: items.length });
  });

  const approveGuidedStep: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const input = validateApproveGuidedStep(req.body);
    const approval = await service.approveGuidedStep(req.auth!, caseId, input);
    res.status(201).json({ approval });
  });

  const logGuidedStep: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const input = validateLogGuidedStep(req.body);
    const step = await service.logGuidedStep(req.auth!, caseId, input);
    res.status(201).json({ step });
  });

  const resolveCase: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const input = validateResolveCase(req.body);
    const resolved = await service.resolveCase(req.auth!, caseId, input);
    res.status(200).json({ case: resolved });
  });

  const submit: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    validateEmptyLifecycleBody(req.body);
    const result = await service.submit(req.auth!, caseId);
    res.status(200).json(result);
  });

  const resubmit: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    validateEmptyLifecycleBody(req.body);
    const result = await service.resubmit(req.auth!, caseId);
    res.status(200).json(result);
  });

  const reopen: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    validateEmptyLifecycleBody(req.body);
    const result = await service.reopen(req.auth!, caseId);
    res.status(200).json(result);
  });

  const verify: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const input = validateReviewDecision(req.body, 'APPROVED', caseId);
    const result = await service.verify(req.auth!, caseId, input);
    res.status(200).json(result);
  });

  const reject: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const input = validateReviewDecision(req.body, 'REJECTED', caseId);
    const result = await service.reject(req.auth!, caseId, input);
    res.status(200).json(result);
  });

  const revoke: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const input = validateReviewDecision(req.body, 'REVOKED', caseId);
    const result = await service.revoke(req.auth!, caseId, input);
    res.status(200).json(result);
  });

  const listDecisions: Handler = asyncHandler(async (req, res) => {
    const caseId = requireUuidParam(req.params.id, 'case id');
    const items = await service.listDecisions(req.auth!, caseId);
    res.status(200).json({ items, count: items.length });
  });

  const supervisorDashboard: Handler = asyncHandler(async (req, res) => {
    const summary = await service.getSupervisorDashboard(req.auth!);
    res.status(200).json(summary);
  });

  return {
    create,
    list,
    reviewQueue,
    reviewDetail,
    get,
    patch,
    remove,
    proposeNextCheck,
    listGuidedSteps,
    logGuidedStep,
    approveGuidedStep,
    resolveCase,
    submit,
    resubmit,
    reopen,
    verify,
    reject,
    revoke,
    listDecisions,
    supervisorDashboard,
  };
}
