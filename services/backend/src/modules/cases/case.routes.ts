import express from 'express';
import { authenticate, requireRole } from '../../middleware/auth';
import { createCaseHandlers } from './case.handlers';
import type { CaseService } from './case.service';

export function createCaseRouter(jwtSecret: string, service: CaseService) {
  const router = express.Router();
  const h = createCaseHandlers(service);

  router.use(authenticate(jwtSecret) as any);
  router.use(express.json({ limit: '1mb' }));

  const anyRole = requireRole('TECHNICIAN', 'SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN');
  const reviewerRole = requireRole('SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN');

  router.post('/', anyRole as any, h.create as any);
  router.get('/', anyRole as any, h.list as any);
  // Register /review-queue BEFORE /:id so Express never parses "review-queue" as a UUID param.
  router.get('/review-queue', reviewerRole as any, h.reviewQueue as any);
  router.get('/:id', anyRole as any, h.get as any);
  router.get('/:id/review', reviewerRole as any, h.reviewDetail as any);
  // Owner-scoped DRAFT edits (creator or ADMIN) and reviewer metadata edits on SUBMITTED enforced in store.
  router.patch('/:id', anyRole as any, h.patch as any);
  router.delete('/:id', reviewerRole as any, h.remove as any);

  router.post('/:id/troubleshoot/next', anyRole as any, h.proposeNextCheck as any);
  router.get('/:id/troubleshoot/steps', anyRole as any, h.listGuidedSteps as any);
  router.post('/:id/troubleshoot/steps', anyRole as any, h.logGuidedStep as any);
  router.post('/:id/troubleshoot/approvals', reviewerRole as any, h.approveGuidedStep as any);
  router.post('/:id/resolve', anyRole as any, h.resolveCase as any);

  // S3-09 / Migration 019 canonical lifecycle routes.
  router.post('/:id/submit', anyRole as any, h.submit as any);
  router.post('/:id/resubmit', anyRole as any, h.resubmit as any);
  router.post('/:id/reopen', anyRole as any, h.reopen as any);
  router.post('/:id/verify', reviewerRole as any, h.verify as any);
  router.post('/:id/reject', reviewerRole as any, h.reject as any);
  router.post('/:id/revoke', reviewerRole as any, h.revoke as any);
  router.get('/:id/decisions', reviewerRole as any, h.listDecisions as any);

  return router;
}

export function createSupervisorRouter(jwtSecret: string, service: CaseService) {
  const router = express.Router();
  const h = createCaseHandlers(service);

  router.use(authenticate(jwtSecret) as any);
  const reviewerRole = requireRole('SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN');
  router.get('/dashboard', reviewerRole as any, h.supervisorDashboard as any);

  return router;
}
