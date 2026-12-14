import express from 'express';
import { authenticate, requireRole } from '../../middleware/auth';
import { asyncHandler } from '../../http/types';
import { badRequest } from '../../http/errors';
import { compileValidator, parsePagination, requireUuidParam } from '../../http/validation';
import type { RetrievalService } from '../retrieval/retrieval.service';
import type { SearchInput } from '../retrieval/retrieval.client';
import type { Decision, DecisionInput, ReviewService } from './review.service';

const nonblank = (maxLength: number) => ({ type: 'string', pattern: '\\S', maxLength });
const nullableText = (max: number) => ({ anyOf: [nonblank(max), { type: 'null' }] });
const searchBody = compileValidator<SearchInput>({ type: 'object', additionalProperties: false, required: ['query'],
  properties: { query: nonblank(2000), equipment_class_id: nullableText(100), model_designation: nullableText(300),
    subsystem_id: { type: ['integer', 'null'], minimum: 1, maximum: Number.MAX_SAFE_INTEGER } } });
const decisionBody = (properties: object, required: string[] = []) =>
  compileValidator<DecisionInput>({ type: 'object', properties, required, additionalProperties: false });
const validators = {
  submit: decisionBody({}),
  verify: decisionBody({ evidenceRef: nonblank(512), note: nonblank(2000), outcome: nonblank(4000),
    reviewDurationSeconds: { type: 'integer', minimum: 0, maximum: 2147483647 } }, ['evidenceRef']),
  reject: decisionBody({ reason: nonblank(2000) }, ['reason']),
  reopen: decisionBody({}),
  resubmit: decisionBody({}),
  revoke: decisionBody({ reason: nonblank(2000) }, ['reason']),
} satisfies Record<Decision, ReturnType<typeof decisionBody>>;

export function createRetrievalRouter(secret: string, service: RetrievalService) {
  const router = express.Router();
  router.use(authenticate(secret) as any);
  router.use((_req, res, next) => { res.setHeader('Cache-Control', 'no-store'); next(); });
  router.post('/search', express.json({ limit: '32kb' }), asyncHandler(async (req, res) => {
    const input = searchBody(req.body);
    if (input.subsystem_id != null && !input.equipment_class_id)
      throw badRequest('VALIDATION_ERROR', 'Select an equipment class.', [{ field: 'equipment_class_id', issue: 'Required with subsystem_id.' }]);
    res.json(await service.search(req.auth!, { ...input, query: input.query.trim(), equipment_class_id: input.equipment_class_id?.trim() }));
  }) as any);
  router.get('/cases/:id/citation', asyncHandler(async (req, res) => {
    const id = requireUuidParam(req.params.id);
    const token = req.query.context;
    if (token !== undefined && typeof token !== 'string') throw badRequest('INVALID_QUERY', 'Invalid citation context.');
    res.json({ citation: await service.citation(req.auth!, id, token) });
  }) as any);
  return router;
}

export function mountReviewRoutes(router: express.Router, service: ReviewService) {
  const reviewer = requireRole('SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN') as any;
  router.get('/review-queue', reviewer, asyncHandler(async (req, res) => {
    const { limit, offset } = parsePagination(req.query);
    res.json(await service.queue(req.auth!, limit, offset));
  }) as any);
  router.get('/:id/review', reviewer, asyncHandler(async (req, res) => {
    res.json({ case: await service.detail(req.auth!, requireUuidParam(req.params.id)) });
  }) as any);
  for (const action of Object.keys(validators) as Decision[]) {
    router.post('/:id/' + action, asyncHandler(async (req, res) => {
      const id = requireUuidParam(req.params.id);
      const input = validators[action](req.body ?? {});
      res.json(await service.decide(req.auth!, id, action, input));
    }) as any);
  }
}
