import { useState } from 'react';
import { getAccessToken } from '../../api/session';
import { upsertDraftRequest } from '../../api/drafts';
import { resolveCaseRequest, type GuidedSessionStep, type ObservedOutcome } from '../../api/search';
import { DraftStorageError, getDraftById, markDraftServerSynced, saveDraft } from '../../features/draftStore';
import { validateResolutionForm } from '../../features/sprint3Guards';
import { syncPendingDrafts } from '../../services/syncManager';
import { Icon } from '../../component/technicainComponent/Icons';

const OUTCOME_OPTIONS: Array<{ value: ObservedOutcome; label: string; hint: string }> = [
  { value: 'RESOLVED', label: 'Resolved', hint: 'Normal operation restored' },
  { value: 'PARTIALLY_RESOLVED', label: 'Partially Resolved', hint: 'Mitigated; monitor in shift' },
  { value: 'NOT_RESOLVED', label: 'Unresolved / Not Fixed', hint: 'Requires follow-up work order' },
];

export function ResolvePage({
  draftId,
  caseId,
  online,
  summary,
  initialCause = '',
  initialAction = '',
  initialOutcome = 'RESOLVED',
  guidedSteps = [],
  onBackToTroubleshoot,
  onResolved,
}: {
  draftId: string;
  caseId: string | null;
  online: boolean;
  summary: { equipment: string; subsystem: string; symptom: string; observation: string };
  initialCause?: string;
  initialAction?: string;
  initialOutcome?: ObservedOutcome;
  guidedSteps?: GuidedSessionStep[];
  onBackToTroubleshoot: () => void;
  onResolved: (noticeMessage?: string) => void;
}) {
  const [cause, setCause] = useState(initialCause);
  const [action, setAction] = useState(initialAction);
  const [outcome, setOutcome] = useState<ObservedOutcome>(initialOutcome);
  const [postNotes, setPostNotes] = useState('');
  const [photoRef, setPhotoRef] = useState('');
  const [showSummary, setShowSummary] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async () => {
    const validationError = validateResolutionForm(cause, action);
    if (validationError) {
      setError(validationError);
      return;
    }

    setSaving(true);
    setError(null);

    try {
      const existing = draftId ? await getDraftById(draftId) : null;
      const recordedAt = existing?.recordedAt ?? new Date().toISOString();
      const canSyncOnline = online && Boolean(getAccessToken());
      const resolvedCaseId = caseId ?? existing?.caseId ?? null;

      const syncedCount = existing?.syncedAttachmentKeys?.length ?? 0;
      const hasPendingAttachments = Boolean(existing?.attachments && existing.attachments.length > syncedCount);
      const effectiveDraftId = draftId || existing?.id || crypto.randomUUID();

      await saveDraft({
        ...(existing ?? {}),
        id: effectiveDraftId,
        date: existing?.date ?? recordedAt,
        recordedAt,
        equipment: existing?.equipment || summary.equipment,
        subsystem: existing?.subsystem || summary.subsystem,
        symptom: existing?.symptom || summary.symptom,
        observation: existing?.observation || summary.observation,
        cause: cause.trim(),
        action: action.trim(),
        parts: existing?.parts ?? '',
        safety: postNotes.trim() || existing?.safety || '',
        observedOutcome: outcome,
        ...(resolvedCaseId ? { caseId: resolvedCaseId } : {}),
        mode: existing?.mode ?? 'Text',
        duration: existing?.duration ?? 0,
        attachments: existing?.attachments ?? [],
        syncStatus: canSyncOnline && !hasPendingAttachments ? 'completed' : 'pending',
      });

      if (canSyncOnline) {
        if (resolvedCaseId) {
          await resolveCaseRequest(resolvedCaseId, {
            confirmed_root_cause: cause.trim(),
            repair_action_taken: action.trim(),
            outcome,
            verification_photo_url: photoRef.trim() || null,
            post_repair_notes: postNotes.trim() || null,
          });
        }
        const upRes = await upsertDraftRequest({
          clientDraftId: effectiveDraftId,
          recordingId: existing?.serverRecordingId ?? null,
          caseId: resolvedCaseId,
          captureMode: (existing?.mode ?? 'text').toLowerCase() === 'voice' ? 'voice' : 'text',
          equipment: existing?.equipment || summary.equipment,
          subsystem: existing?.subsystem || summary.subsystem,
          symptom: existing?.symptom || summary.symptom,
          observation: existing?.observation || summary.observation,
          probableCause: cause.trim(),
          actionTaken: action.trim(),
          partsUsed: existing?.parts ?? '',
          safetyNotes: postNotes.trim() || existing?.safety || '',
          durationMs: existing?.durationMs ?? existing?.duration ?? null,
          recordedAt,
          status: 'PENDING_REVIEW',
        });
        if (upRes.data?.draft?.id) {
          await markDraftServerSynced(effectiveDraftId, upRes.data.draft.id).catch(() => {});
        }
        if (hasPendingAttachments) {
          void syncPendingDrafts();
        }
        onResolved('Case submitted for Supervisor verification (PENDING_REVIEW).');
        return;
      }

      void syncPendingDrafts();
      onResolved('Offline — resolution saved locally and queued to sync upon reconnection.');
    } catch (err) {
      setError(
        err instanceof DraftStorageError
          ? err.userMessage
          : err instanceof Error
            ? err.message
            : 'Could not submit resolution.',
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="panel technician-flow-panel">
      <div className="section-heading">
        <div>
          <span className="eyebrow">STEP 6 OF 6 · RESOLUTION &amp; SUPERVISOR HANDOFF</span>
          <h2>Resolution &amp; Outcome</h2>
          <p>Record the confirmed cause, repair action, and final operating outcome for verification.</p>
        </div>
        <span className="review-badge">Quarantined Draft</span>
      </div>

      <div style={{ marginBottom: '16px', border: '1px solid var(--line)', borderRadius: '9px', background: 'var(--canvas-bg)' }}>
        <button
          type="button"
          className="button-light"
          style={{ width: '100%', justifyContent: 'space-between', border: 0, background: 'transparent' }}
          onClick={() => setShowSummary((v) => !v)}
        >
          <span>
            Case Summary · {summary.equipment || 'Field Asset'} ({summary.subsystem || 'Unspecified subsystem'}) ·{' '}
            {guidedSteps.length} check{guidedSteps.length === 1 ? '' : 's'} logged
          </span>
          <span>{showSummary ? 'Hide' : 'Show'}</span>
        </button>
        {showSummary && (
          <div style={{ padding: '0 14px 12px', fontSize: '12px', color: 'var(--muted)', display: 'grid', gap: '4px' }}>
            <div><strong>Symptom:</strong> {summary.symptom || '—'}</div>
            <div><strong>Observation:</strong> {summary.observation || '—'}</div>
            {guidedSteps.map((s) => (
              <div key={s.session_step_id}>
                <strong>Step {s.step_order} (Tier {s.tier}):</strong> {s.recommended_check} → {s.technician_result}
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="context-fields" style={{ marginTop: 0 }}>
        <label className="field">
          <span>Confirmed Root Cause *</span>
          <input
            value={cause}
            placeholder="e.g. Clogged cooler fins & fouled thermostatic bypass valve"
            onChange={(e) => {
              setCause(e.target.value);
              if (error) setError(null);
            }}
          />
        </label>

        <label className="field">
          <span>Repair / Action Taken *</span>
          <textarea
            value={action}
            placeholder="Describe repair, cleaning, or part replacement completed…"
            onChange={(e) => {
              setAction(e.target.value);
              if (error) setError(null);
            }}
          />
        </label>

        <div className="field">
          <span>Confirmed Outcome *</span>
          <div className="outcome-grid" role="radiogroup" aria-label="Confirmed Outcome">
            {OUTCOME_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={outcome === opt.value}
                className={`outcome-option ${outcome === opt.value ? 'selected' : ''}`}
                onClick={() => setOutcome(opt.value)}
              >
                <strong>{opt.label}</strong>
                <span>{opt.hint}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="field-row">
          <label className="field">
            <span>Post-repair verification notes <small>(optional)</small></span>
            <input
              value={postNotes}
              placeholder="e.g. Temperature stabilized at 74 °C after 15 min run"
              onChange={(e) => setPostNotes(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Verification photo URL / ref <small>(optional)</small></span>
            <input
              value={photoRef}
              placeholder="Photo reference or attachment note"
              onChange={(e) => setPhotoRef(e.target.value)}
            />
          </label>
        </div>
      </div>

      <div className="review-note">
        <Icon name="shield" />
        <span>
          Submitting packages this chain (Observation → Checks → Cause → Action → Outcome) for Supervisor sign-off (
          <strong>PENDING_REVIEW</strong>). It remains quarantined from search until approved.
        </span>
      </div>

      {error && <div className="field-error" role="alert">{error}</div>}

      <div className="review-actions">
        <button type="button" className="button-light" onClick={onBackToTroubleshoot} disabled={saving}>
          ← Back
        </button>
        <button type="button" className="button-primary" onClick={() => void handleSubmit()} disabled={saving}>
          <Icon name="check" /> {saving ? 'Submitting…' : 'Submit for Supervisor Verification ✓'}
        </button>
      </div>
    </section>
  );
}
