import { badRequest } from '../../http/errors';
import { compileValidator } from '../../http/validation';
import { isUuid } from '../../middleware/auth';
import type { SearchCasesQuery, SearchMode, SearchSimilarInput } from './search.types';

const SIMILAR_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['equipment_class_id', 'symptom'],
  properties: {
    case_id: { type: ['string', 'null'] },
    equipment_class_id: { type: 'string', minLength: 1, maxLength: 100 },
    subsystem_id: { type: ['integer', 'null'], minimum: 1 },
    symptom: { type: 'string', minLength: 1, maxLength: 4000 },
    operating_condition: { type: ['string', 'null'], maxLength: 4000 },
    observation: { type: ['string', 'null'], maxLength: 10000 },
    measurements: { type: ['object', 'null'] },
    top_k: { type: 'integer', minimum: 1, maximum: 20 },
    mode: { type: 'string', enum: ['hybrid', 'keyword_baseline'] },
  },
};

const checkSimilarShape = compileValidator<Record<string, unknown>>(SIMILAR_SCHEMA);

function parseMode(raw: unknown): SearchMode {
  if (raw === undefined || raw === '') return 'hybrid';
  if (typeof raw !== 'string') {
    throw badRequest('INVALID_QUERY', 'mode must be "hybrid" or "keyword_baseline".');
  }
  const lower = raw.trim().toLowerCase();
  if (lower !== 'hybrid' && lower !== 'keyword_baseline') {
    throw badRequest('INVALID_QUERY', 'mode must be "hybrid" or "keyword_baseline".');
  }
  return lower;
}

export function validateSearchSimilar(body: unknown): SearchSimilarInput {
  const raw = checkSimilarShape(body);

  const equipmentClassId = String(raw.equipment_class_id).trim();
  if (!equipmentClassId) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
      { field: 'equipment_class_id', issue: 'must not be blank' },
    ]);
  }
  const symptom = String(raw.symptom).trim();
  if (!symptom) {
    throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
      { field: 'symptom', issue: 'must not be blank' },
    ]);
  }

  let caseId: string | null = null;
  if (raw.case_id !== undefined && raw.case_id !== null && raw.case_id !== '') {
    if (typeof raw.case_id !== 'string' || !isUuid(raw.case_id)) {
      throw badRequest('VALIDATION_ERROR', 'Please correct the highlighted fields.', [
        { field: 'case_id', issue: 'must be a valid UUID' },
      ]);
    }
    caseId = raw.case_id.toLowerCase();
  }

  const subsystemId = typeof raw.subsystem_id === 'number' ? raw.subsystem_id : null;
  const operatingCondition =
    typeof raw.operating_condition === 'string' && raw.operating_condition.trim()
      ? raw.operating_condition.trim()
      : null;
  const observation =
    typeof raw.observation === 'string' && raw.observation.trim() ? raw.observation.trim() : null;
  const measurements =
    raw.measurements && typeof raw.measurements === 'object' && !Array.isArray(raw.measurements)
      ? (raw.measurements as Record<string, unknown>)
      : null;

  return {
    case_id: caseId,
    equipment_class_id: equipmentClassId,
    subsystem_id: subsystemId,
    symptom,
    operating_condition: operatingCondition,
    observation,
    measurements,
    top_k: typeof raw.top_k === 'number' ? raw.top_k : 5,
    mode: parseMode(raw.mode),
  };
}

export function parseSearchCasesQuery(query: Record<string, unknown>): SearchCasesQuery {
  if (typeof query.q !== 'string' || !query.q.trim() || query.q.length > 400) {
    throw badRequest('INVALID_QUERY', 'q is required and must be a non-blank string up to 400 characters.');
  }

  let equipmentClassId: string | null = null;
  if (query.equipment_class_id !== undefined && query.equipment_class_id !== '') {
    if (typeof query.equipment_class_id !== 'string' || query.equipment_class_id.length > 100) {
      throw badRequest('INVALID_QUERY', 'equipment_class_id must be a valid identifier.');
    }
    const trimmed = query.equipment_class_id.trim();
    if (trimmed) equipmentClassId = trimmed;
  }

  let subsystemId: number | null = null;
  if (query.subsystem_id !== undefined && query.subsystem_id !== '') {
    if (typeof query.subsystem_id !== 'string' || !/^[1-9]\d*$/.test(query.subsystem_id)) {
      throw badRequest('INVALID_QUERY', 'subsystem_id must be a positive integer.');
    }
    subsystemId = Number(query.subsystem_id);
  }

  let limit = 10;
  if (query.limit !== undefined && query.limit !== '') {
    if (typeof query.limit !== 'string' || !/^\d+$/.test(query.limit)) {
      throw badRequest('INVALID_QUERY', 'limit must be an integer between 1 and 50.');
    }
    const parsed = Number(query.limit);
    if (!Number.isSafeInteger(parsed) || parsed < 1 || parsed > 50) {
      throw badRequest('INVALID_QUERY', 'limit must be an integer between 1 and 50.');
    }
    limit = parsed;
  }

  return {
    q: query.q.trim(),
    equipment_class_id: equipmentClassId,
    subsystem_id: subsystemId,
    mode: parseMode(query.mode),
    limit,
  };
}
