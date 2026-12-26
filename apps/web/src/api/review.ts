import { DraftApiError } from './drafts'
import { getAccessToken } from './session'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')

export type ReviewStatus = 'SUBMITTED' | 'UNDER_REVIEW' | 'VERIFIED' | 'REJECTED' | 'REVOKED' | 'DRAFT'
export type ReviewAction = 'VERIFY' | 'REJECT' | 'REVOKE' | 'REOPEN'
export type ReviewEvidenceKind = 'SOURCE' | 'STEP' | 'MEDIA' | 'ATTACHMENT' | 'RECORDING' | 'FIELD'

export interface ReviewQueueItem {
  case_id: string
  case_reference: string
  case_title: string | null
  symptom_text: string
  equipment_class_id: string
  subsystem_id: number | null
  case_status: ReviewStatus
  risk_tier: 'TIER_1' | 'TIER_2' | 'TIER_3'
  required_approvals: number
  approval_count: number
  review_cycle: number
  created_by: string | null
  retrieval_eligibility: string
  status_updated_at: string
}

export interface ReviewEvidence {
  evidenceRef: string
  kind: ReviewEvidenceKind
  label: string
  description: string | null
  url: string | null
}

export interface ReviewStep {
  step_number: number
  tier: 1 | 2 | 3
  diagnostic_question: string | null
  check_measurement: string | null
  safety_warning: string | null
  supervisor_approval_required: boolean
  access: 'AVAILABLE' | 'APPROVAL_REQUIRED' | 'INFORMATIONAL'
}

export interface ReviewHistoryItem {
  action: string
  actor_id: string | null
  recorded_at: string
  evidenceRef: string | null
  note: string | null
  reason: string | null
  outcome: string | null
  previous_review_cycle: number | null
  new_review_cycle: number | null
}

export interface ReviewDecisionRecord {
  decision_id: string
  reviewer_id: string
  reviewer_role: string
  decision: string
  review_stage: number
  review_cycle: number
  post_repair_verified: boolean
  audio_transcript_reviewed: boolean
  outcome_validated: boolean
  safety_tier_checked: boolean
  review_duration_ms: number | null
  comments: string | null
  decided_at: string
  evidence: Array<{ media_id: string | null; attachment_id: string | null; recording_id: string | null; note: string | null }>
}

export interface ReviewDetail extends Omit<ReviewQueueItem, 'status_updated_at'> {
  retrieval_eligibility: string
  model_designation: string | null
  verification_duration_seconds: number | null
  evidence: ReviewEvidence[]
  steps: ReviewStep[]
  outcome: string | null
  allowed_actions: ReviewAction[]
  history: ReviewHistoryItem[]
  decisions: ReviewDecisionRecord[]
}

export interface ReviewQueueResponse {
  items: ReviewQueueItem[]
  total: number
  count: number
  limit: number
  offset: number
}

export type VerifiedCaseItem = Pick<ReviewQueueItem,
  'case_id' | 'case_reference' | 'case_title' | 'symptom_text' | 'equipment_class_id' |
  'subsystem_id' | 'case_status' | 'risk_tier' | 'required_approvals' | 'approval_count' | 'review_cycle'
>

export interface ReviewDecisionPayload {
  comment: string | null
  evidence: Array<{ kind: 'media' | 'attachment' | 'recording'; id: string; note?: string | null }>
  checklist?: {
    audio_transcript_reviewed: boolean
    outcome_validated: boolean
    safety_tier_checked: boolean
  }
  review_duration_ms?: number
}

async function reviewRequest<T>(path: string, init: RequestInit = {}, signal?: AbortSignal): Promise<T> {
  const token = getAccessToken()
  if (!token) throw new DraftApiError(401, 'Authentication required. Sign in again.', 'AUTHENTICATION_REQUIRED')

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/api/v1${path}`, {
      ...init,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...init.headers,
      },
      signal,
    })
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') throw error
    throw new DraftApiError(0, 'Could not reach the server. Check your connection and try again.')
  }

  if (!response.ok) {
    let code: string | undefined
    let message = `Request failed with HTTP ${response.status}.`
    try {
      const body = (await response.json()) as { error?: { code?: unknown; message?: unknown } }
      if (typeof body.error?.code === 'string') code = body.error.code
      if (typeof body.error?.message === 'string') message = body.error.message
    } catch {
      // Keep the HTTP fallback message.
    }
    throw new DraftApiError(response.status, message, code)
  }
  return (await response.json()) as T
}

export function getReviewQueue(params: { limit?: number; offset?: number } = {}, signal?: AbortSignal) {
  const query = new URLSearchParams()
  if (params.limit !== undefined) query.set('limit', String(params.limit))
  if (params.offset !== undefined) query.set('offset', String(params.offset))
  return reviewRequest<ReviewQueueResponse>(`/cases/review-queue${query.size ? `?${query}` : ''}`, {}, signal)
}

export function getVerifiedCases(signal?: AbortSignal) {
  const query = new URLSearchParams({ status: 'VERIFIED', limit: '50', offset: '0' })
  return reviewRequest<{ items: VerifiedCaseItem[]; total: number }>(`/cases?${query}`, {}, signal)
}

export async function getReviewDetail(caseId: string, signal?: AbortSignal): Promise<ReviewDetail> {
  const result = await reviewRequest<{ case: ReviewDetail }>(`/cases/${encodeURIComponent(caseId)}/review`, {}, signal)
  return result.case
}

export function submitReviewDecision(
  caseId: string,
  action: Exclude<ReviewAction, 'REOPEN'>,
  payload: ReviewDecisionPayload,
  signal?: AbortSignal,
) {
  return reviewRequest<Record<string, unknown>>(
    `/cases/${encodeURIComponent(caseId)}/${action.toLowerCase()}`,
    { method: 'POST', body: JSON.stringify(payload) },
    signal,
  )
}

/** Converts the backend's case-scoped evidence path into the UUID/kind shape accepted by its decision validator. */
export function toDecisionEvidence(item: ReviewEvidence): ReviewDecisionPayload['evidence'][number] | null {
  if (item.kind !== 'MEDIA' && item.kind !== 'ATTACHMENT' && item.kind !== 'RECORDING') return null
  const id = item.evidenceRef.split('/').at(-1)
  if (!id || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(id)) return null
  const kind = item.kind === 'RECORDING' ? 'recording'
    : item.kind === 'ATTACHMENT' || item.url?.includes('/attachments/') ? 'attachment' : 'media'
  return { kind, id }
}
