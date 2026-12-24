import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'
import { DraftApiError, fetchRecordingAudioUrl } from '../../api/drafts'
import {
  getReviewDetail,
  submitReviewDecision,
  toDecisionEvidence,
  type ReviewAction,
  type ReviewDetail,
  type ReviewEvidence,
} from '../../api/review'
import EmptyState from '../../component/supervisorComponent/EmptyState'
import { Icon } from '../../component/supervisorComponent/Icons'
import PageIntro from '../../component/supervisorComponent/PageIntro'
import Panel from '../../component/supervisorComponent/Panel'
import { useCases } from '../../content/CasesContext'

const actionLabel: Record<string, string> = {
  SUBMITTED: 'Submitted', VERIFIED: 'Verified', REJECTED: 'Rejected', REVOKED: 'Revoked',
  REOPENED: 'Reopened', RESUBMITTED: 'Resubmitted', UNDER_REVIEW: 'Awaiting second approval',
}

function evidenceDecisionKind(item: ReviewEvidence) {
  return toDecisionEvidence(item)
}

export default function ApproveReject() {
  const { id } = useParams()
  const { cases } = useCases()
  const [detail, setDetail] = useState<ReviewDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [selectedEvidence, setSelectedEvidence] = useState<string[]>([])
  const [comment, setComment] = useState('')
  const [checklist, setChecklist] = useState({ audio_transcript_reviewed: false, outcome_validated: false, safety_tier_checked: false })
  const [submitting, setSubmitting] = useState(false)
  const [openedAt] = useState(() => Date.now())
  const [audioUrl, setAudioUrl] = useState<string | null>(null)
  const legacyCapture = cases.find((item) => item.caseId === detail?.case_id)

  const loadDetail = useCallback(async (signal?: AbortSignal) => {
    if (!id) {
      setLoading(false)
      setLoadError('Select a case from the supervisor review queue.')
      return
    }
    setLoading(true)
    setLoadError('')
    try {
      const result = await getReviewDetail(id, signal)
      setDetail(result)
      setSelectedEvidence([])
      setComment('')
      setChecklist({ audio_transcript_reviewed: false, outcome_validated: false, safety_tier_checked: false })
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') return
      const apiError = error instanceof DraftApiError ? error : null
      setLoadError(apiError?.status === 401
        ? 'Your session has expired. Sign in again.'
        : apiError?.status === 403
          ? 'Your account is not authorized to inspect this review.'
          : apiError?.status === 404
            ? 'This case is no longer available in your organization. Return to the queue and refresh.'
            : error instanceof Error ? error.message : 'Could not load case details.')
      setDetail(null)
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [id])

  useEffect(() => {
    const controller = new AbortController()
    void loadDetail(controller.signal)
    return () => controller.abort()
  }, [loadDetail])


  useEffect(() => {
    if (!legacyCapture?.recordingId) {
      setAudioUrl(null)
      return
    }
    const controller = new AbortController()
    let activeUrl: string | null = null
    let cancelled = false
    void fetchRecordingAudioUrl(legacyCapture.recordingId, controller.signal)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url)
          return
        }
        activeUrl = url
        setAudioUrl(url)
      })
      .catch(() => setAudioUrl(null))
    return () => {
      cancelled = true
      controller.abort()
      if (activeUrl) URL.revokeObjectURL(activeUrl)
    }
  }, [legacyCapture?.recordingId])

  const selectableEvidence = useMemo(() => (detail?.evidence ?? []).filter((item) => evidenceDecisionKind(item) !== null), [detail])
  const selectedDecisionEvidence = useMemo(() => selectableEvidence
    .filter((item) => selectedEvidence.includes(item.evidenceRef))
    .map((item) => evidenceDecisionKind(item))
    .filter((item): item is NonNullable<ReturnType<typeof evidenceDecisionKind>> => item !== null), [selectableEvidence, selectedEvidence])

  const allowed = (action: ReviewAction) => Boolean(detail?.allowed_actions.includes(action))
  const canVerify = allowed('VERIFY') && selectedDecisionEvidence.length > 0 && Object.values(checklist).every(Boolean)
  const canReject = allowed('REJECT') && comment.trim().length >= 10
  const canRevoke = allowed('REVOKE') && comment.trim().length >= 10

  const decide = async (action: 'VERIFY' | 'REJECT' | 'REVOKE') => {
    if (!detail || submitting) return
    setActionError('')
    setNotice('')
    if (action === 'VERIFY' && !canVerify) {
      setActionError('Select at least one case-linked media/attachment evidence item and complete all three verification checks.')
      return
    }
    if ((action === 'REJECT' || action === 'REVOKE') && comment.trim().length < 10) {
      setActionError(`${action === 'REJECT' ? 'Rejection' : 'Revocation'} requires a reason of at least 10 characters.`)
      return
    }

    setSubmitting(true)
    try {
      const payload = {
        comment: comment.trim() || null,
        evidence: action === 'VERIFY' ? selectedDecisionEvidence : [],
        ...(action === 'VERIFY' ? { checklist, review_duration_ms: Math.max(0, Date.now() - openedAt) } : {}),
      }
      const result = await submitReviewDecision(detail.case_id, action, payload)
      const resultCase = result.case as { case_status?: string; approval_count?: number; required_approvals?: number } | undefined
      const status = resultCase?.case_status ?? (typeof result.status === 'string' ? result.status : '')
      if (action === 'VERIFY' && status === 'UNDER_REVIEW') {
        setNotice('Your approval was recorded. This Tier 3 case remains unavailable until a different reviewer completes the required approval.')
      } else if (action === 'VERIFY') {
        setNotice('Verification decision recorded by the backend.')
      } else if (action === 'REJECT') {
        setNotice('Rejection recorded by the backend.')
      } else {
        setNotice('Revocation recorded by the backend. The case remains in audit history and is excluded from retrieval.')
      }
      await loadDetail()
    } catch (error) {
      const apiError = error instanceof DraftApiError ? error : null
      setActionError(apiError?.status === 401
        ? 'Your session has expired. Sign in again; no success is assumed.'
        : apiError?.status === 403
          ? 'The backend denied this action. Your role or approval is not authorized.'
          : apiError?.status === 409
            ? 'The case lifecycle changed before this decision could be saved. Refreshing the latest case state is required.'
            : error instanceof Error ? error.message : 'The decision could not be saved.')
      if (apiError?.status === 409 || apiError?.status === 404) await loadDetail()
    } finally {
      setSubmitting(false)
    }
  }

  if (loading) return <><PageIntro title="Supervisor case review" description="Loading canonical case details and supporting evidence." /><p role="status" className="muted-copy">Loading case review…</p></>

  if (!detail) return <><PageIntro title="Supervisor case review" description="Inspect the current backend review record." /><Panel><EmptyState title="Case details unavailable" text={loadError || 'Select a case from the review queue.'} /><Link to="/supervisor/queue" className="button-light">Back to review queue</Link></Panel></>

  const isTier3 = detail.risk_tier === 'TIER_3' || detail.steps.some((step) => step.tier === 3 || step.access === 'APPROVAL_REQUIRED')

  return (
    <>
      <PageIntro title="Supervisor case review" description="Inspect case-linked evidence, lifecycle history and safety restrictions before recording a backend-persisted decision." />
      <div className="split-layout layout-decide">
        <Panel title="Case details & evidence" subtitle="Evidence references and instructions are displayed exactly as returned by the backend." badge={<span className="review-badge">{actionLabel[detail.case_status] ?? detail.case_status}</span>}>
          <div className="decide-summary">
            <div className="meta-pill">{detail.case_reference} · {detail.case_id}</div>
            {legacyCapture && <div className="submitted-by-card">
              <div className="submitted-by-row"><span>Submitted by: <strong>{legacyCapture.byName || 'Technician'}</strong></span></div>
              <div className="submitted-by-id">Technician ID: {legacyCapture.by || detail.created_by || 'Not recorded'}</div>
            </div>}
            {legacyCapture?.transcriptionText && <div className="review-note"><Icon name="file" /><span><strong>Recorded transcript:</strong> {legacyCapture.transcriptionText}</span></div>}
            {legacyCapture?.recordingId && <div className="field"><span>Original field audio</span>{audioUrl ? <audio controls src={audioUrl} style={{ width: '100%' }} /> : <small>Audio preview is unavailable or still loading.</small>}</div>}
            <div className="review-fields">
              <div className="field"><span>Equipment class</span><strong>{detail.equipment_class_id}</strong></div>
              <div className="field"><span>Subsystem ID</span><strong>{detail.subsystem_id ?? 'Not recorded'}</strong></div>
              <div className="field"><span>Model</span><strong>{detail.model_designation || 'Not recorded'}</strong></div>
              <div className="field"><span>Symptom</span><p>{detail.symptom_text}</p></div>
              <div className="field"><span>Recorded outcome</span><p>{detail.outcome || 'Not recorded'}</p></div>
            </div>
          </div>
          <div className="review-note"><Icon name="shield" /><span><strong>Lifecycle:</strong> {detail.case_status}. Retrieval eligibility: {detail.retrieval_eligibility}. Review cycle: {detail.review_cycle}.</span></div>
          <h3 className="eyebrow">SUPPORTING EVIDENCE ({detail.evidence.length})</h3>
          {detail.evidence.length ? <div className="draft-list">
            {detail.evidence.map((item) => {
              const selectable = evidenceDecisionKind(item) !== null
              return <label key={item.evidenceRef} className="draft-item" style={{ cursor: selectable && allowed('VERIFY') ? 'pointer' : 'default' }}>
                {selectable && allowed('VERIFY') && <input type="checkbox" checked={selectedEvidence.includes(item.evidenceRef)} onChange={(event) => setSelectedEvidence((current) => event.target.checked ? [...current, item.evidenceRef] : current.filter((ref) => ref !== item.evidenceRef))} />}
                <span className="draft-icon"><Icon name={item.kind === 'MEDIA' ? 'paperclip' : item.kind === 'STEP' ? 'list' : 'file'} /></span>
                <span className="draft-copy"><strong>{item.label} · {item.kind}</strong><small>{item.description || 'No additional description'}</small>{item.url && <a href={item.url} target="_blank" rel="noreferrer">Open linked evidence</a>}{!selectable && <small>This reference is visible for context; the current decision API does not accept this evidence type for verification.</small>}</span>
              </label>
            })}
          </div> : <EmptyState title="No supporting evidence returned" text="Verification cannot proceed without at least one accepted case-linked evidence reference." />}
          <h3 className="eyebrow" style={{ marginTop: 22 }}>GUIDED CHECKS & SAFETY</h3>
          {detail.steps.length ? <div className="history-trail">{detail.steps.map((step) => <div className="history-step" key={step.step_number}>
            <div><strong>Step {step.step_number} · Tier {step.tier}</strong>{step.access === 'APPROVAL_REQUIRED' ? <p className="muted-copy">Restricted: explicit field-execution approval is required. Procedure details are withheld by the backend.</p> : <p>{step.diagnostic_question || step.check_measurement || 'No instruction recorded.'}</p>}{step.safety_warning && <small>{step.safety_warning}</small>}</div>
            <span className={`status-tag ${step.access === 'APPROVAL_REQUIRED' ? 'rejected' : 'approved'}`}>{step.access.replaceAll('_', ' ')}</span>
          </div>)}</div> : <p className="muted-copy">No guided steps are associated with this case.</p>}
          {isTier3 && <div className="safety-banner critical" role="note"><Icon name="shield" /><span><strong>Tier 3 restriction:</strong> This review approval count is not field-execution authorization. Restricted procedures remain unavailable; the current API exposes no separate field-execution approval action.</span></div>}
          <h3 className="eyebrow" style={{ marginTop: 22 }}>AUDIT HISTORY ({detail.history.length})</h3>
          {detail.history.length ? <div className="history-trail">{detail.history.map((event, index) => <div className="history-step" key={`${event.action}-${event.recorded_at}-${index}`}><div><strong>{actionLabel[event.action] ?? event.action}</strong><small>{event.actor_id || 'Unknown actor'} · {new Date(event.recorded_at).toLocaleString()}</small>{(event.reason || event.note) && <p>{event.reason || event.note}</p>}</div></div>)}</div> : <p className="muted-copy">No lifecycle events are recorded.</p>}
          <Link to="/supervisor/queue" className="button-light"><Icon name="list" /> Back to review queue</Link>
        </Panel>

        <Panel title="Review decision" subtitle="The backend's allowed_actions list is authoritative. Every decision is persisted server-side.">
          <div className="stat-grid">
            <div className="stat-card"><span className="draft-icon"><Icon name="shield" /></span><div><b>{detail.risk_tier.replace('_', ' ')}</b><span>Risk tier</span></div></div>
            <div className="stat-card"><span className="draft-icon"><Icon name="check" /></span><div><b>{detail.approval_count}/{detail.required_approvals}</b><span>Case verification approvals</span></div></div>
          </div>
          {detail.case_status === 'UNDER_REVIEW' && <div className="safety-banner" role="status">A first approval has been recorded. A different authorized reviewer must complete the remaining approval.</div>}
          {notice && <div className="safety-banner" role="status"><Icon name="check" /><span>{notice}</span></div>}
          {actionError && <div className="safety-banner critical" role="alert"><Icon name="alert" /><span>{actionError}</span></div>}

          {allowed('VERIFY') && <>
            <h3 className="eyebrow">VERIFICATION CHECKLIST</h3>
            {([
              ['audio_transcript_reviewed', 'Audio/transcript reviewed'],
              ['outcome_validated', 'Recorded outcome validated'],
              ['safety_tier_checked', 'Safety tier and restrictions checked'],
            ] as const).map(([key, label]) => <label className="checklist-item" key={key}><input type="checkbox" checked={checklist[key]} onChange={(event) => setChecklist((current) => ({ ...current, [key]: event.target.checked }))} /><span>{label}</span></label>)}
            <p className="muted-copy">Select at least one case-linked media or attachment item from the evidence list. The server validates evidence ownership and checklist completion.</p>
            <button type="button" className="button-primary" disabled={!canVerify || submitting} onClick={() => void decide('VERIFY')}><Icon name="check" /> {submitting ? 'Saving…' : 'Record verification'}</button>
          </>}

          {(allowed('REJECT') || allowed('REVOKE')) && <label className="field" style={{ marginTop: 18 }}><span>{allowed('REVOKE') ? 'Revocation reason' : 'Rejection reason'}</span><textarea value={comment} onChange={(event) => setComment(event.target.value)} rows={4} maxLength={2000} placeholder="Explain the reason (at least 10 characters)…" /><small>{comment.trim().length}/2000 characters · minimum 10</small></label>}
          <div className="review-actions">
            {allowed('REJECT') && <button type="button" className="button-danger" disabled={!canReject || submitting} onClick={() => void decide('REJECT')}><Icon name="close" /> {submitting ? 'Saving…' : 'Reject case'}</button>}
            {allowed('REVOKE') && <button type="button" className="button-danger" disabled={!canRevoke || submitting} onClick={() => void decide('REVOKE')}><Icon name="shield" /> {submitting ? 'Saving…' : 'Revoke verified case'}</button>}
          </div>
          {!detail.allowed_actions.length && <EmptyState title="No actions available" text="The backend has not authorized any lifecycle action for your current role and this case state." />}
          <div className="review-note"><Icon name="info" /><span>HTTP 401/403/404/409 responses are treated as failures. The UI never marks a decision successful unless the backend returns a successful response.</span></div>
        </Panel>
      </div>
    </>
  )
}
