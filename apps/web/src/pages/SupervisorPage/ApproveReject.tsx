import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  fetchRecordingAudioUrl,
  type ObservedOutcome,
  type RefinedDraftFields,
  type VerificationChecklist,
} from '../../api/drafts'
import { listTroubleshootSteps, type GuidedSessionStep } from '../../api/search'
import EmptyState from '../../component/supervisorComponent/EmptyState'
import { Icon } from '../../component/supervisorComponent/Icons'
import PageIntro from '../../component/supervisorComponent/PageIntro'
import Panel from '../../component/supervisorComponent/Panel'
import { useCases } from '../../content/CasesContext'
import {
  EQUIPMENT_TAXONOMY,
  getSubsystemsForClass,
  resolveEquipmentClass,
} from '../../data/equipmentTaxonomy'
import {
  canRejectWithComment,
  CHECKLIST_GATES,
  isChecklistComplete,
} from '../../features/sprint3Guards'
import type { Case, Decision } from '../../types'

interface EditableReviewState {
  equipment: string
  subsystem: string
  symptom: string
  operating_condition: string
  observation: string
  probable_cause: string
  action_taken: string
  observed_outcome: '' | ObservedOutcome
}

function buildInitialState(current?: Case): EditableReviewState {
  return {
    equipment: current?.equipment ?? '',
    subsystem: current?.subsystem ?? '',
    symptom: current?.issue ?? '',
    operating_condition: current?.operatingCondition ?? '',
    observation: current?.observation ?? '',
    probable_cause: current?.probableCause ?? '',
    action_taken: current?.actionTaken ?? '',
    observed_outcome: '',
  }
}

function renderHighlightedTranscript(text: string) {
  const parts = text.split(/(\(unclear, please check\))/gi)
  return parts.map((part, idx) =>
    /^\(unclear, please check\)$/i.test(part) ? (
      <mark
        key={idx}
        style={{
          padding: '1px 5px',
          borderRadius: '4px',
          background: 'var(--amber-soft)',
          color: 'var(--amber)',
          fontWeight: 700,
        }}
      >
        {part}
      </mark>
    ) : (
      <span key={idx}>{part}</span>
    ),
  )
}

function ReviewForm({ current }: { current?: Case }) {
  const navigate = useNavigate()
  const { cases, decide, createDecided, flash } = useCases()
  const [initial] = useState<EditableReviewState>(() => buildInitialState(current))
  const [form, setForm] = useState<EditableReviewState>(() => buildInitialState(current))
  const [by, setBy] = useState(current?.by ?? '')
  const [comment, setComment] = useState('')
  const [checklist, setChecklist] = useState<VerificationChecklist>({
    audio_transcript_reviewed: false,
    outcome_validated: false,
    safety_tier_checked: false,
  })
  const reviewOpenedAtRef = useRef<number>(0)
  const [formError, setFormError] = useState('')
  const [conflictBanner, setConflictBanner] = useState('')
  const [nextPendingId, setNextPendingId] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)

  const [audioUrl, setAudioUrl] = useState<string | null>(null)
  const [guidedSteps, setGuidedSteps] = useState<GuidedSessionStep[]>([])

  useEffect(() => {
    if (!profileOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setProfileOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [profileOpen])

  useEffect(() => {
    reviewOpenedAtRef.current = Date.now()
  }, [])

  useEffect(() => {
    if (!current?.recordingId) return
    const controller = new AbortController()
    let activeUrl: string | null = null
    let cancelled = false

    void fetchRecordingAudioUrl(current.recordingId, controller.signal)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url)
          return
        }
        activeUrl = url
        setAudioUrl(url)
      })
      .catch(() => {
        // Ignore transient audio preview failure
      })

    return () => {
      cancelled = true
      controller.abort()
      if (activeUrl) URL.revokeObjectURL(activeUrl)
    }
  }, [current?.recordingId])

  useEffect(() => {
    if (!current?.caseId) return
    const controller = new AbortController()
    void listTroubleshootSteps(current.caseId, controller.signal)
      .then((res) => setGuidedSteps(res.items))
      .catch(() => {
        // Ignore non-fatal guided step load failure
      })
    return () => controller.abort()
  }, [current?.caseId])

  const locked = !!current && current.status !== 'Pending'
  const checkedCount = Object.values(checklist).filter(Boolean).length
  const allChecked = isChecklistComplete(checklist)
  const rejectValid = canRejectWithComment(comment)
  const matchedClass = resolveEquipmentClass(form.equipment)
  const subsystemSuggestions = getSubsystemsForClass(matchedClass?.id)

  const buildRefinedFields = (): RefinedDraftFields | undefined => {
    if (!current) return undefined
    const diff: RefinedDraftFields = {}
    if (form.equipment.trim() !== initial.equipment.trim()) diff.equipment = form.equipment.trim()
    if (form.subsystem.trim() !== initial.subsystem.trim()) diff.subsystem = form.subsystem.trim()
    if (form.symptom.trim() !== initial.symptom.trim()) diff.symptom = form.symptom.trim()
    if (form.observation.trim() !== initial.observation.trim()) diff.observation = form.observation.trim()
    if (form.probable_cause.trim() !== initial.probable_cause.trim()) diff.probable_cause = form.probable_cause.trim()
    if (form.action_taken.trim() !== initial.action_taken.trim()) diff.action_taken = form.action_taken.trim()
    if (form.observed_outcome) diff.observed_outcome = form.observed_outcome
    return Object.keys(diff).length > 0 ? diff : undefined
  }

  const submit = async (status: Decision) => {
    if (submitting || locked) return
    setFormError('')
    setConflictBanner('')

    const trimmedComment = comment.trim()
    if (status === 'Approved' && !allChecked) {
      setFormError('Complete all 3 verification gates before approving.')
      return
    }
    if (status === 'Rejected' && !canRejectWithComment(trimmedComment)) {
      setFormError('Rejection requires a reason note of at least 10 characters.')
      return
    }

    const reviewDurationMs = reviewOpenedAtRef.current > 0 ? Math.max(0, Date.now() - reviewOpenedAtRef.current) : 0
    const decisionOptions = {
      comment: trimmedComment || null,
      review_duration_ms: reviewDurationMs,
      ...(status === 'Approved' ? { verification_checklist: checklist } : {}),
      refined_fields: buildRefinedFields(),
    }

    setSubmitting(true)
    try {
      if (current) {
        const outcome = await decide(current.id, status, decisionOptions)
        if (outcome.conflict) {
          setConflictBanner(outcome.conflictMessage ?? 'This case was already decided (409 Conflict). Queue refreshed.')
          return
        }
        if (outcome.ok) {
          if (outcome.nextPendingDraftId && outcome.nextPendingDraftId !== current.id) {
            setNextPendingId(outcome.nextPendingDraftId)
          } else {
            navigate('/supervisor/queue')
          }
        }
      } else {
        const error = await createDecided(
          {
            id: '',
            equipment: form.equipment.trim(),
            subsystem: form.subsystem.trim(),
            issue: form.symptom.trim(),
            observation: form.observation.trim(),
            probableCause: form.probable_cause.trim(),
            actionTaken: form.action_taken.trim(),
            safetyNotes: form.operating_condition.trim(),
            by: by.trim(),
          },
          status,
          decisionOptions,
        )
        if (error) {
          setFormError(error)
          flash(error)
          return
        }
        navigate('/supervisor/queue')
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="split-layout layout-decide">
      <Panel title="Evidence & Audio" subtitle="Inspect field audio, transcript, and guided checks before deciding.">
        <label className="field">
          <span>Selected Case</span>
          <select
            value={current?.id ?? ''}
            onChange={(e) => navigate(e.target.value ? `/supervisor/decide/${e.target.value}` : '/supervisor/decide')}
          >
            <option value="">New case</option>
            <CaseOptions />
          </select>
        </label>

        <div className="decide-summary" style={{ marginTop: '14px' }}>
          {current ? (
            <>
              <div className="meta-pill">Case ID: {current.id}</div>
              <div className="submitted-by-card">
                <div className="submitted-by-row">
                  <span>
                    Submitted by: <strong>{current.byName || 'Unknown technician'}</strong>
                  </span>
                  <button
                    type="button"
                    className="button-light view-profile-btn"
                    onClick={() => setProfileOpen(true)}
                  >
                    <Icon name="user" /> View Profile
                  </button>
                </div>
                <div className="submitted-by-id">Technician ID: {current.by || 'Unknown'}</div>
              </div>
            </>
          ) : (
            <EmptyState
              title="No case selected"
              text="Pick a pending case from the Review Queue or create a direct verification entry."
            />
          )}

          {current?.recordingId && (
            <div style={{ marginTop: '6px' }}>
              <span className="eyebrow">FIELD VOICE RECORDING</span>
              {audioUrl ? (
                <audio controls src={audioUrl} style={{ width: '100%', marginTop: '6px', height: '38px' }} />
              ) : (
                <p style={{ margin: '6px 0 0', fontSize: '12px', color: 'var(--muted)' }}>Loading audio player…</p>
              )}
            </div>
          )}

          {current?.transcriptionText && (
            <div
              style={{
                padding: '12px',
                border: '1px solid var(--line)',
                borderRadius: '9px',
                background: 'var(--canvas-bg)',
              }}
            >
              <span className="eyebrow">HINGLISH TRANSCRIPT</span>
              <p style={{ margin: '6px 0 0', fontSize: '13px', lineHeight: 1.5, color: 'var(--ink)' }}>
                {renderHighlightedTranscript(current.transcriptionText)}
              </p>
            </div>
          )}

          {guidedSteps.length > 0 && (
            <div className="history-trail" style={{ marginTop: '6px' }}>
              <span className="eyebrow">GUIDED TROUBLESHOOTING LOG ({guidedSteps.length})</span>
              {guidedSteps.map((s) => (
                <div className="history-step" key={s.session_step_id}>
                  <div>
                    <strong>Step {s.step_order} (Tier {s.tier}): {s.recommended_check}</strong>
                    {s.technician_notes && (
                      <div style={{ color: 'var(--muted)', marginTop: '2px' }}>{s.technician_notes}</div>
                    )}
                  </div>
                  <span
                    className={`status-tag ${
                      s.technician_result === 'NORMAL'
                        ? 'approved'
                        : s.technician_result === 'ABNORMAL'
                          ? 'rejected'
                          : 'pending'
                    }`}
                  >
                    {s.technician_result}
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="review-note">
            <Icon name="shield" />
            <span>
              <strong>Audit Integrity Lock:</strong> First approval or rejection permanently locks this review record (HTTP 409 Conflict on repeat submission).
            </span>
          </div>

          <Link to="/supervisor/queue" className="button-light">
            <Icon name="list" /> Open Review Queue
          </Link>
        </div>
      </Panel>

      <Panel
        title="Editable Review & Decision Gate"
        subtitle="Refine structured fields if needed, verify all 3 gates, then Approve & Publish or Reject."
        badge={<span className={`review-badge ${current ? current.status.toLowerCase() : ''}`}>{current?.status ?? 'New case'}</span>}
      >
        {conflictBanner && (
          <div className="safety-banner critical" role="alert">
            <Icon name="alert" />
            <span>{conflictBanner}</span>
          </div>
        )}

        {nextPendingId && (
          <div className="safety-banner" role="status">
            <Icon name="check" />
            <div style={{ display: 'flex', flex: 1, flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
              <span>Decision recorded. Another pending submission is waiting in queue.</span>
              <div className="pill-row">
                <button
                  type="button"
                  className="button-primary"
                  style={{ minHeight: '32px', padding: '5px 11px' }}
                  onClick={() => navigate(`/supervisor/decide/${nextPendingId}`)}
                >
                  Open Next Pending →
                </button>
                <button
                  type="button"
                  className="button-light"
                  style={{ minHeight: '32px', padding: '5px 11px' }}
                  onClick={() => navigate('/supervisor/queue')}
                >
                  Back to Queue
                </button>
              </div>
            </div>
          </div>
        )}

        <div className="review-fields">
          <label className="field">
            <span>Equipment</span>
            <input
              list="supervisor-equipment-options"
              value={form.equipment}
              readOnly={locked}
              placeholder="e.g. Rotary Screw Air Compressor"
              onChange={(e) => setForm({ ...form, equipment: e.target.value })}
            />
          </label>

          <label className="field">
            <span>Subsystem</span>
            <input
              list="supervisor-subsystem-options"
              value={form.subsystem}
              readOnly={locked}
              placeholder="Canonical ISO 14224 subsystem…"
              onChange={(e) => setForm({ ...form, subsystem: e.target.value })}
            />
          </label>

          <label className="field">
            <span>Symptom</span>
            <input
              value={form.symptom}
              readOnly={locked}
              placeholder="Observed machine symptom"
              onChange={(e) => setForm({ ...form, symptom: e.target.value })}
            />
          </label>

          <label className="field">
            <span>Operating Condition</span>
            <input
              value={form.operating_condition}
              readOnly={locked}
              placeholder="Ambient/load conditions"
              onChange={(e) => setForm({ ...form, operating_condition: e.target.value })}
            />
          </label>

          {!current && (
            <label className="field">
              <span>Submitted by</span>
              <input
                value={by}
                placeholder="Technician user ID or name"
                onChange={(e) => setBy(e.target.value)}
              />
            </label>
          )}

          <label className="field">
            <span>Observation</span>
            <textarea
              value={form.observation}
              readOnly={locked}
              placeholder="Technician field notes…"
              onChange={(e) => setForm({ ...form, observation: e.target.value })}
            />
          </label>

          <label className="field">
            <span>Confirmed Cause</span>
            <input
              value={form.probable_cause}
              readOnly={locked}
              placeholder="Confirmed or suspected root cause"
              onChange={(e) => setForm({ ...form, probable_cause: e.target.value })}
            />
          </label>

          <label className="field">
            <span>Repair Action</span>
            <input
              value={form.action_taken}
              readOnly={locked}
              placeholder="Corrective action performed"
              onChange={(e) => setForm({ ...form, action_taken: e.target.value })}
            />
          </label>

          <label className="field">
            <span>Outcome</span>
            <select
              value={form.observed_outcome}
              disabled={locked}
              onChange={(e) => setForm({ ...form, observed_outcome: e.target.value as '' | ObservedOutcome })}
            >
              <option value="">Not specified</option>
              <option value="RESOLVED">Resolved</option>
              <option value="PARTIALLY_RESOLVED">Partially resolved</option>
              <option value="NOT_RESOLVED">Not resolved</option>
            </select>
          </label>

          <label className="field">
            <span>Review comment</span>
            <input
              value={locked ? (current?.reviewComment ?? '') : comment}
              readOnly={locked}
              placeholder="Optional note to approve; min 10 characters required to reject…"
              onChange={(e) => {
                setComment(e.target.value)
                if (formError) setFormError('')
              }}
            />
          </label>
        </div>

        <datalist id="supervisor-equipment-options">
          {EQUIPMENT_TAXONOMY.map((cls) => (
            <option key={cls.id} value={cls.name} />
          ))}
        </datalist>
        <datalist id="supervisor-subsystem-options">
          {subsystemSuggestions.map((s) => (
            <option key={s.code} value={s.name} />
          ))}
        </datalist>

        {!locked && (
          <div className="verification-checklist">
            <div className="checklist-header">
              <span>3-Point Verification Checklist (Anti-Rubber-Stamp Gate)</span>
              <span className={`checklist-count ${allChecked ? 'ready' : ''}`}>{checkedCount}/3 verified</span>
            </div>
            {CHECKLIST_GATES.map(([key, label]) => (
              <label key={key} className="checklist-item">
                <input
                  type="checkbox"
                  checked={checklist[key]}
                  onChange={(e) => {
                    setChecklist({ ...checklist, [key]: e.target.checked })
                    if (formError) setFormError('')
                  }}
                />
                <span>{label}</span>
              </label>
            ))}
          </div>
        )}

        {!locked && comment.trim().length > 0 && !rejectValid && (
          <small style={{ display: 'block', marginTop: '8px', color: 'var(--amber)' }}>
            Enter at least 10 characters ({10 - comment.trim().length} more) to enable Reject Draft.
          </small>
        )}

        {formError && <div className="field-error" role="alert">{formError}</div>}

        <div className="review-actions">
          <button
            type="button"
            className="button-danger"
            disabled={locked || submitting}
            onClick={() => void submit('Rejected')}
          >
            <Icon name="close" /> {submitting ? 'Submitting…' : 'Reject Draft'}
          </button>
          <button
            type="button"
            className="button-primary"
            disabled={!allChecked || locked || submitting}
            onClick={() => void submit('Approved')}
          >
            <Icon name="check" /> {submitting ? 'Publishing…' : 'Approve & Publish'}
          </button>
        </div>

        <div className="review-note">
          <Icon name="info" />
          <span>
            {locked
              ? 'This case has already been decided and is locked.'
              : 'Approve & Publish unlocks only after all 3 verification gates are checked.'}
          </span>
        </div>
      </Panel>

      {profileOpen && current && (
        <TechnicianProfileModal
          technician={{
            id: current.by,
            name: current.byName || 'Unknown technician',
            email: current.byEmail || 'Not recorded',
            role: current.byRole || 'TECHNICIAN',
          }}
          submissions={cases.filter((c) => c.by === current.by)}
          onSelectCase={(caseId) => {
            setProfileOpen(false)
            navigate(`/supervisor/decide/${caseId}`)
          }}
          onClose={() => setProfileOpen(false)}
        />
      )}
    </div>
  )
}

function TechnicianProfileModal({
  technician,
  submissions,
  onSelectCase,
  onClose,
}: {
  technician: { id: string; name: string; email: string; role: string }
  submissions: Case[]
  onSelectCase: (caseId: string) => void
  onClose: () => void
}) {
  const initial = (technician.name[0] ?? 'T').toUpperCase()
  const pendingCount = submissions.filter((c) => c.status === 'Pending').length
  const approvedCount = submissions.filter((c) => c.status === 'Approved').length
  const rejectedCount = submissions.filter((c) => c.status === 'Rejected').length

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="tech-profile-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="profile-modal">
        <div className="profile-modal-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px', minWidth: 0 }}>
            <div className="profile-avatar" style={{ width: '44px', height: '44px', fontSize: '18px' }}>{initial}</div>
            <div style={{ minWidth: 0 }}>
              <h3 id="tech-profile-title" style={{ margin: 0, fontSize: '16px', color: 'var(--ink)' }}>{technician.name}</h3>
              <span style={{ fontSize: '11px', fontWeight: 700, color: 'var(--accent)', textTransform: 'uppercase' }}>
                {technician.role}
              </span>
            </div>
          </div>
          <button type="button" className="button-light" style={{ minHeight: '34px', padding: '5px 10px' }} onClick={onClose}>
            <Icon name="close" /> Close
          </button>
        </div>

        <div className="profile-modal-body">
          <div className="contact-row">
            <Icon name="mail" />
            <strong>Email</strong>
            <span>{technician.email}</span>
          </div>
          <div className="contact-row">
            <Icon name="gear" />
            <strong>Technician ID</strong>
            <span style={{ fontFamily: 'ui-monospace, monospace' }}>{technician.id || '—'}</span>
          </div>

          <div className="profile-stats-row">
            <div className="meta-pill">Total submissions: {submissions.length}</div>
            <div className="meta-pill">Pending: {pendingCount}</div>
            <div className="meta-pill">Approved: {approvedCount}</div>
            <div className="meta-pill">Rejected: {rejectedCount}</div>
          </div>

          {submissions.length > 0 && (
            <div style={{ display: 'grid', gap: '6px', marginTop: '4px' }}>
              <span className="eyebrow">RECENT SUBMISSIONS IN QUEUE</span>
              <div className="profile-recent-list">
                {submissions.slice(0, 5).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="profile-recent-item"
                    onClick={() => onSelectCase(item.id)}
                  >
                    <span style={{ fontWeight: 700, color: 'var(--ink)' }}>
                      {item.id.slice(0, 8)} · {item.equipment}
                    </span>
                    <span style={{ color: 'var(--muted)', fontSize: '11px' }}>
                      {item.status} — {item.issue.slice(0, 72)}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function CaseOptions() {
  const { cases } = useCases()
  return (
    <>
      {cases.map((c) => (
        <option key={c.id} value={c.id}>
          {c.id.slice(0, 8)} · {c.equipment} ({c.status})
        </option>
      ))}
    </>
  )
}

export default function ApproveReject() {
  const { id } = useParams()
  const { cases } = useCases()
  const current = cases.find((c) => c.id === id)

  return (
    <>
      <PageIntro
        title="Approve / Reject Draft"
        description="Verify Hinglish transcripts, guided steps, taxonomy, and safety checks before promoting a case."
      />
      <ReviewForm key={current?.id ?? 'new'} current={current} />
    </>
  )
}
