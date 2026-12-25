import { DraftApiError } from './drafts';
import { getAccessToken } from './session';
import { normalizeSubsystem, type EvidenceStrength } from '../data/equipmentTaxonomy';

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '');
const DEFAULT_TIMEOUT_MS = 20_000;

export type SearchMode = 'hybrid' | 'keyword_baseline';
export type ObservedOutcome = 'RESOLVED' | 'PARTIALLY_RESOLVED' | 'NOT_RESOLVED';
export type GuidedStepResult = 'NORMAL' | 'ABNORMAL' | 'UNABLE_TO_VERIFY';

export interface SearchMatchItem {
  case_id: string;
  case_reference: string;
  case_title: string | null;
  equipment_class_id: string;
  subsystem_id: number | null;
  subsystem_name: string | null;
  model_designation?: string | null;
  component_name: string | null;
  symptom_text: string;
  operating_status: string | null;
  primary_suspected_cause: string | null;
  confirmed_cause: string | null;
  corrective_action_text: string | null;
  required_spares_text: string | null;
  observed_outcome: string | null;
  confirmed_count: number;
  rejected_count: number;
  collision_cluster_id: string | null;
  source_reliability: string | null;
  is_synthetic?: boolean;
  recommended_first_check?: string | null;
  updated_at: string;
  rank?: number;
  evidence_strength: EvidenceStrength;
  match_rank: number;
  stage1_match: 'strict' | 'relaxed';
}

export interface SearchSimilarResponse {
  disclaimer: string;
  no_evidence: boolean;
  no_evidence_message?: string;
  evidence_strength: EvidenceStrength;
  collision_detected: boolean;
  stage1_filter_applied: {
    equipment_class_id: string | null;
    subsystem_id: number | null;
    relaxed: boolean;
  };
  mode_used: SearchMode;
  fallback_used: boolean;
  matches: SearchMatchItem[];
}

export interface SearchSimilarPayload {
  case_id?: string | null;
  equipment_class_id: string;
  subsystem_id?: number | null;
  symptom: string;
  operating_condition?: string | null;
  observation?: string | null;
  measurements?: Record<string, unknown> | null;
  top_k?: number;
  mode?: SearchMode;
}

export interface NextCheckProposal {
  safety_banner: string;
  step_order: number;
  tier: 1 | 2 | 3;
  requires_supervisor_approval: boolean;
  check_title: string;
  procedure: string;
  safety_warning: string | null;
  cited_case_ids: string[];
  differentiates_between: string[];
  can_proceed_to_resolution: boolean;
}

export interface GuidedSessionStep {
  session_step_id: string;
  organization_id: string;
  case_id: string;
  step_order: number;
  tier: 1 | 2 | 3;
  recommended_check: string;
  procedure_text: string;
  cited_case_ids: string[];
  differentiates_between: string[];
  requires_supervisor_approval: boolean;
  supervisor_preapproved_by: string | null;
  technician_result: GuidedStepResult;
  measurement_json: Record<string, unknown>;
  technician_notes: string | null;
  performed_by: string;
  created_at: string;
}

export interface LogTroubleshootStepPayload {
  step_order: number;
  tier: 1 | 2 | 3;
  recommended_check: string;
  procedure_text: string;
  cited_case_ids: string[];
  differentiates_between: string[];
  supervisor_preapproved_by?: string | null;
  technician_result: GuidedStepResult;
  measurement_json?: Record<string, unknown>;
  technician_notes?: string | null;
}

export interface ResolveCasePayload {
  confirmed_root_cause: string;
  repair_action_taken: string;
  outcome: ObservedOutcome;
  verification_photo_url?: string | null;
  post_repair_notes?: string | null;
}

export interface SupervisorDashboardSummary {
  kpis: {
    pending_review: number;
    approved_cases: number;
    rejected_drafts: number;
    verified_this_shift: number;
  };
  urgent_pending: Array<{
    draft_id: string;
    equipment: string;
    symptom: string;
    capture_mode: string;
    created_by: string;
    created_at: string;
  }>;
  recent_activity: Array<{
    audit_id: number;
    actor: string | null;
    action: string;
    entity_type: string;
    entity_id: string | null;
    details: Record<string, unknown>;
    created_at: string;
  }>;
}

export interface ApiTaxonomySubsystem {
  subsystem_id: number;
  subsystem_name: string;
}

async function authedJson<T>(path: string, init: RequestInit = {}, signal?: AbortSignal): Promise<T> {
  const token = getAccessToken();
  if (!token) {
    throw new DraftApiError(401, 'Authentication required.', 'AUTHENTICATION_REQUIRED');
  }

  const controller = new AbortController();
  let timedOut = false;
  let onExternalAbort: (() => void) | undefined;
  if (signal) {
    if (signal.aborted) controller.abort(signal.reason);
    else {
      onExternalAbort = () => controller.abort(signal.reason);
      signal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, DEFAULT_TIMEOUT_MS);

  try {
    const res = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(init.headers ?? {}),
      },
      signal: controller.signal,
    });
    if (!res.ok) {
      let code: string | undefined;
      let message = `Request failed (${res.status})`;
      try {
        const errBody = (await res.json()) as { error?: { code?: string; message?: string } } | null;
        code = errBody?.error?.code;
        if (errBody?.error?.message) message = errBody.error.message;
      } catch {
        // Keep default status message
      }
      throw new DraftApiError(res.status, message, code);
    }
    try {
      return (await res.json()) as T;
    } catch {
      throw new DraftApiError(res.status, 'Unexpected response', 'UNEXPECTED_RESPONSE');
    }
  } catch (err) {
    if (err instanceof DraftApiError) throw err;
    throw new DraftApiError(
      0,
      timedOut ? 'Request timed out. Check your connection and retry.' : 'Network unavailable. Working offline.',
    );
  } finally {
    clearTimeout(timer);
    if (signal && onExternalAbort) signal.removeEventListener('abort', onExternalAbort);
  }
}

export async function resolveServerSubsystemId(
  equipmentClassId: string | undefined,
  canonicalSubsystem: string | undefined,
  signal?: AbortSignal,
): Promise<number | null> {
  if (!equipmentClassId || !canonicalSubsystem) return null;
  try {
    const qs = new URLSearchParams({ equipment_class_id: equipmentClassId, limit: '50' });
    const res = await authedJson<{ items?: ApiTaxonomySubsystem[] }>(
      `/api/v1/taxonomy/subsystems?${qs.toString()}`,
      { method: 'GET' },
      signal,
    );
    const items = res.items ?? [];
    const normalized = normalizeSubsystem(equipmentClassId, canonicalSubsystem);
    const candidates = new Set<string>(
      [canonicalSubsystem, normalized?.name, ...(normalized?.legacyAliases ?? [])]
        .filter((v): v is string => Boolean(v))
        .map((v) => v.trim().toLowerCase()),
    );
    const match = items.find((item) => candidates.has(item.subsystem_name.trim().toLowerCase()));
    return match ? Number(match.subsystem_id) : null;
  } catch {
    return null;
  }
}

function assertSearchResponse(data: unknown): SearchSimilarResponse {
  if (
    !data ||
    typeof data !== 'object' ||
    !Array.isArray((data as SearchSimilarResponse).matches) ||
    typeof (data as SearchSimilarResponse).no_evidence !== 'boolean' ||
    typeof (data as SearchSimilarResponse).evidence_strength !== 'string'
  ) {
    throw new DraftApiError(200, 'Unexpected response', 'UNEXPECTED_RESPONSE');
  }
  return data as SearchSimilarResponse;
}

export async function searchSimilarCases(payload: SearchSimilarPayload, signal?: AbortSignal): Promise<SearchSimilarResponse> {
  const data = await authedJson<unknown>(
    '/api/v1/search/similar',
    { method: 'POST', body: JSON.stringify(payload) },
    signal,
  );
  return assertSearchResponse(data);
}

export async function searchHybridCases(
  params: {
    q: string;
    equipment_class_id?: string | null;
    subsystem_id?: number | null;
    mode?: SearchMode;
    limit?: number;
  },
  signal?: AbortSignal,
): Promise<SearchSimilarResponse> {
  const qs = new URLSearchParams({ q: params.q });
  if (params.equipment_class_id) qs.set('equipment_class_id', params.equipment_class_id);
  if (typeof params.subsystem_id === 'number' && params.subsystem_id >= 1) {
    qs.set('subsystem_id', String(params.subsystem_id));
  }
  if (params.mode) qs.set('mode', params.mode);
  if (params.limit) qs.set('limit', String(params.limit));
  const data = await authedJson<unknown>(`/api/v1/search/cases?${qs.toString()}`, { method: 'GET' }, signal);
  return assertSearchResponse(data);
}

export function requestNextCheck(
  caseId: string,
  payload?: Record<string, unknown>,
  signal?: AbortSignal,
): Promise<NextCheckProposal> {
  return authedJson<NextCheckProposal>(
    `/api/v1/cases/${encodeURIComponent(caseId)}/troubleshoot/next`,
    { method: 'POST', body: JSON.stringify(payload ?? {}) },
    signal,
  );
}

export function listTroubleshootSteps(
  caseId: string,
  signal?: AbortSignal,
): Promise<{ items: GuidedSessionStep[]; count: number }> {
  return authedJson<{ items: GuidedSessionStep[]; count: number }>(
    `/api/v1/cases/${encodeURIComponent(caseId)}/troubleshoot/steps`,
    { method: 'GET' },
    signal,
  );
}

export function logTroubleshootStep(
  caseId: string,
  payload: LogTroubleshootStepPayload,
  signal?: AbortSignal,
): Promise<{ step: GuidedSessionStep }> {
  return authedJson<{ step: GuidedSessionStep }>(
    `/api/v1/cases/${encodeURIComponent(caseId)}/troubleshoot/steps`,
    { method: 'POST', body: JSON.stringify(payload) },
    signal,
  );
}

export function resolveCaseRequest(
  caseId: string,
  payload: ResolveCasePayload,
  signal?: AbortSignal,
): Promise<{ case: Record<string, unknown> }> {
  return authedJson<{ case: Record<string, unknown> }>(
    `/api/v1/cases/${encodeURIComponent(caseId)}/resolve`,
    { method: 'POST', body: JSON.stringify(payload) },
    signal,
  );
}

export function getSupervisorDashboard(signal?: AbortSignal): Promise<SupervisorDashboardSummary> {
  return authedJson<SupervisorDashboardSummary>('/api/v1/supervisor/dashboard', { method: 'GET' }, signal);
}

export interface CreateDraftCasePayload {
  clientCaptureId: string;
  equipmentClassId: string;
  subsystemId?: number | null;
  subsystemSourceLabel?: string | null;
  symptomText: string;
  operatingStatus?: string | null;
  caseStatus?: 'DRAFT' | 'SUBMITTED';
}

export function createDraftCaseRequest(
  payload: CreateDraftCasePayload,
  signal?: AbortSignal,
): Promise<{ duplicate: boolean; case: { case_id: string; case_reference: string } }> {
  return authedJson<{ duplicate: boolean; case: { case_id: string; case_reference: string } }>(
    '/api/v1/cases',
    {
      method: 'POST',
      headers: { 'Idempotency-Key': payload.clientCaptureId },
      body: JSON.stringify(payload),
    },
    signal,
  );
}

