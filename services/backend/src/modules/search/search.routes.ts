import express from 'express';
import { authenticate, requireRole } from '../../middleware/auth';
import { createSearchHandlers } from './search.handlers';
import type { SearchService } from './search.service';

export function createSearchRouter(jwtSecret: string, service: SearchService) {
  const router = express.Router();
  const h = createSearchHandlers(service);

  router.use(authenticate(jwtSecret) as any);
  const anyRole = requireRole('TECHNICIAN', 'SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN');

  router.post('/similar', anyRole as any, express.json({ limit: '256kb' }), h.searchSimilar as any);
  router.get('/cases', anyRole as any, h.searchCases as any);

  return router;
}
