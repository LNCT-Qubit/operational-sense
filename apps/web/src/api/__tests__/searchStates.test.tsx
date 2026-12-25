import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DraftApiError } from '../drafts'
import { searchHybridCases, searchSimilarCases } from '../search'
import { setSession } from '../session'
import { MatchesPage } from '../../pages/TechnicianPage/MatchesPage'
import { SIMILARITY_BANNER_TEXT } from '../../features/sprint3Guards'

const tokenSession = {
  accessToken: 'test-token',
  expiresAt: Date.now() + 60_000,
  user: { id: 'tech-1', name: 'Tech', email: 'tech@example.test', role: 'TECHNICIAN' as const },
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('Technician search API & UI status states', () => {
  it('displays "Searching historical cases..." while a search is in progress', () => {
    const html = renderToStaticMarkup(
      <MatchesPage
        equipmentClassId="EQ-COMP"
        subsystem="Cooling & Oil System"
        symptom="compressor high temperature"
        online
        loading
        error={null}
        response={null}
        onRetrySearch={() => {}}
        onBackToReview={() => {}}
        onSkipToResolution={() => {}}
        onStartTroubleshoot={() => {}}
      />,
    )
    expect(html).toContain('Searching historical cases...')
  })

  it('displays "No matching result found" and "Evidence unavailable" when no matches exist', () => {
    const html = renderToStaticMarkup(
      <MatchesPage
        equipmentClassId="EQ-COMP"
        subsystem="Cooling & Oil System"
        symptom="laser flux anomaly"
        online
        loading={false}
        error={null}
        response={{
          disclaimer: SIMILARITY_BANNER_TEXT,
          no_evidence: true,
          evidence_strength: 'No evidence',
          collision_detected: false,
          stage1_filter_applied: { equipment_class_id: 'EQ-COMP', subsystem_id: null, relaxed: false },
          mode_used: 'hybrid',
          fallback_used: false,
          matches: [],
        }}
        onRetrySearch={() => {}}
        onBackToReview={() => {}}
        onSkipToResolution={() => {}}
        onStartTroubleshoot={() => {}}
      />,
    )
    expect(html).toContain('No matching result found')
    expect(html).toContain('Evidence unavailable')
  })

  it('displays "Unable to retrieve cases" when an error occurs and rejects on HTTP 500', async () => {
    const html = renderToStaticMarkup(
      <MatchesPage
        equipmentClassId="EQ-COMP"
        subsystem=""
        symptom="compressor high temperature"
        online
        loading={false}
        error="Unable to retrieve cases"
        response={null}
        onRetrySearch={() => {}}
        onBackToReview={() => {}}
        onSkipToResolution={() => {}}
        onStartTroubleshoot={() => {}}
      />,
    )
    expect(html).toContain('Unable to retrieve cases')

    setSession(tokenSession)
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ error: { code: 'INTERNAL_ERROR', message: 'DB error' } }), { status: 500 }),
    )
    await expect(searchHybridCases({ q: 'compressor' })).rejects.toBeInstanceOf(DraftApiError)
  })

  it('throws UNEXPECTED_RESPONSE ("Unexpected response") on malformed or incomplete API responses', async () => {
    setSession(tokenSession)

    // Case A: 200 OK with invalid JSON
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('not-json', { status: 200 }))
    await expect(searchHybridCases({ q: 'compressor' })).rejects.toMatchObject({
      code: 'UNEXPECTED_RESPONSE',
      message: 'Unexpected response',
    })

    // Case B: 200 OK with incomplete object (missing matches / no_evidence)
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ partial: true }), { status: 200 }),
    )
    await expect(
      searchSimilarCases({ equipment_class_id: 'EQ-COMP', symptom: 'high temp' }),
    ).rejects.toMatchObject({
      code: 'UNEXPECTED_RESPONSE',
      message: 'Unexpected response',
    })
  })
})
