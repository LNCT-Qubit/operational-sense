import { afterEach, describe, expect, it, vi } from 'vitest'
import { getReviewDetail, getReviewQueue, getVerifiedCases, submitReviewDecision, toDecisionEvidence, type ReviewEvidence } from '../review'
import { setSession } from '../session'

const tokenSession = {
  accessToken: 'test-token',
  expiresAt: Date.now() + 60_000,
  user: { id: 'reviewer-1', name: 'Reviewer', email: 'reviewer@example.test', role: 'SUPERVISOR' as const },
}

const evidence: ReviewEvidence = {
  evidenceRef: '11111111-1111-4111-8111-111111111111/MEDIA/22222222-2222-4222-8222-222222222222',
  kind: 'MEDIA',
  label: 'Photo evidence',
  description: null,
  url: null,
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('canonical supervisor review API client', () => {
  it('converts case-linked media references to the decision API evidence shape', () => {
    expect(toDecisionEvidence(evidence)).toEqual({ kind: 'media', id: '22222222-2222-4222-8222-222222222222' })
    expect(toDecisionEvidence({ ...evidence, kind: 'SOURCE' })).toBeNull()
    // Draft attachments and recordings are valid decision evidence, with or without a download URL.
    expect(toDecisionEvidence({ ...evidence, kind: 'ATTACHMENT', url: null })?.kind).toBe('attachment')
    expect(toDecisionEvidence({ ...evidence, kind: 'RECORDING', url: null })?.kind).toBe('recording')
    expect(toDecisionEvidence({ ...evidence, evidenceRef: 'case/MEDIA/not-a-uuid' })).toBeNull()
  })

  it('loads the canonical review queue with bearer authentication and pagination', async () => {
    setSession(tokenSession)
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ items: [], total: 0, count: 0, limit: 50, offset: 10 }), { status: 200 }))
    const result = await getReviewQueue({ limit: 50, offset: 10 })
    expect(result.total).toBe(0)
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/cases/review-queue?limit=50&offset=10', expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer test-token' }) }))
  })

  it('loads verified cases separately so revocation remains reachable', async () => {
    setSession(tokenSession)
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }))
    await expect(getVerifiedCases()).resolves.toMatchObject({ items: [], total: 0 })
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/cases?status=VERIFIED&limit=50&offset=0', expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer test-token' }) }))
  })

  it('loads case details from the canonical review endpoint', async () => {
    setSession(tokenSession)
    const detail = { case_id: 'case-1', evidence: [], steps: [], history: [], decisions: [], allowed_actions: [] }
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ case: detail }), { status: 200 }))
    await expect(getReviewDetail('case-1')).resolves.toMatchObject(detail)
  })

  it('persists decisions using the canonical lifecycle route and body', async () => {
    setSession(tokenSession)
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ status: 'VERIFIED' }), { status: 200 }))
    await submitReviewDecision('case-1', 'VERIFY', {
      comment: null,
      evidence: [{ kind: 'media', id: '22222222-2222-4222-8222-222222222222' }],
      checklist: { audio_transcript_reviewed: true, outcome_validated: true, safety_tier_checked: true },
      review_duration_ms: 1000,
    })
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/cases/case-1/verify', expect.objectContaining({ method: 'POST', body: expect.stringContaining('audio_transcript_reviewed') }))
  })

  it('surfaces forbidden responses instead of treating them as success', async () => {
    setSession(tokenSession)
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ error: { code: 'FORBIDDEN', message: 'Not permitted' } }), { status: 403 }))
    await expect(getReviewQueue()).rejects.toMatchObject({ status: 403, code: 'FORBIDDEN' })
  })
})
