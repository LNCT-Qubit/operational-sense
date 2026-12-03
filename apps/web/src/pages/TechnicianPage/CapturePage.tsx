import { useState } from 'react';
import { getAccessToken, getCurrentUser } from '../../api/session';
import { getServerRecordingState, upsertDraftRequest } from '../../api/drafts';
import { EQUIPMENT_TAXONOMY } from '../../data/equipmentTaxonomy';
import {
  extensionFromAudioMime,
  formatDuration,
  resolveAudioFileMimeType,
  useAudioRecorder,
} from '../../features/useAudioRecorder';
import { DraftStorageError, getDraftById, saveDraft } from '../../features/draftStore';
import { useNetworkStatus } from '../../hooks/useNetworkStatus';
import { syncPendingDrafts } from '../../services/syncManager';
import { Icon } from '../../component/technicainComponent/Icons';
import { CaptureProgress } from '../../component/technicainComponent/CaptureProgress';
import { Field, PageIntro, StorageAlertBanner } from './shared';
import type { Draft } from './helpers';

type CaptureStage = 'capture' | 'pipeline' | 'review';

const emptyDraft = (): Pick<
  Draft,
  | 'observation'
  | 'equipment'
  | 'subsystem'
  | 'symptom'
  | 'cause'
  | 'action'
  | 'parts'
  | 'safety'
  | 'operatingCondition'
  | 'mode'
  | 'duration'
> => ({
  observation: '',
  equipment: '',
  subsystem: '',
  symptom: '',
  cause: '',
  action: '',
  parts: '',
  safety: '',
  operatingCondition: '',
  mode: 'Text',
  duration: 0,
});

export function CapturePage({
  onSave,
  onBackToDashboard,
  storageError,
  onDismissStorageError,
}: {
  onSave: (draft: Draft) => Promise<void>;
  onBackToDashboard: () => void;
  storageError: string | null;
  onDismissStorageError: () => void;
}) {
  const online = useNetworkStatus();
  const recorder = useAudioRecorder();
  const [mode, setMode] = useState<'voice' | 'text'>('voice');
  const [form, setForm] = useState(emptyDraft);
  const [equipmentClassId, setEquipmentClassId] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [saving, setSaving] = useState(false);
  const [loadingReview, setLoadingReview] = useState(false);
  const [pipelineSettled, setPipelineSettled] = useState(false);
  const [message, setMessage] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [stage, setStage] = useState<CaptureStage>('capture');
  const [referenceId, setReferenceId] = useState('');
  const [transcript, setTranscript] = useState('');
  const [savedHasAudio, setSavedHasAudio] = useState(false);

  const selectedClass = EQUIPMENT_TAXONOMY.find((c) => c.id === equipmentClassId);
  const recording = recorder.status === 'recording';
  const paused = recorder.status === 'paused';
  const requesting = recorder.status === 'requesting';
  const preview = recorder.status === 'preview';

  const update = (key: keyof typeof form, value: string) =>
    setForm((current) => ({ ...current, [key]: value }));

  const resetAll = () => {
    setStage('capture');
    setForm(emptyDraft());
    setEquipmentClassId('');
    setFiles([]);
    setReferenceId('');
    setTranscript('');
    setPipelineSettled(false);
    setMessage('');
    setConfirmed(false);
    recorder.discardRecording();
  };

  const getSelectedAudio = () => {
    let audio: Blob | undefined = recorder.audioBlob ?? undefined;
    let audioMimeType = audio ? audio.type || recorder.mimeType || undefined : undefined;
    let remainingFiles = files;

    if (!audio && mode === 'voice') {
      const idx = files.findIndex((f) => resolveAudioFileMimeType(f) !== null);
      if (idx >= 0) {
        const picked = files[idx];
        const resolved = resolveAudioFileMimeType(picked)!;
        audio = picked.type === resolved ? picked : new Blob([picked], { type: resolved });
        audioMimeType = resolved;
        remainingFiles = files.filter((_, i) => i !== idx);
      }
    }
    return { audio, audioMimeType, remainingFiles };
  };

  async function handleSaveAndProcess() {
    const { audio, audioMimeType, remainingFiles } = getSelectedAudio();
    if (!form.observation.trim() && !form.symptom.trim() && !audio && files.length === 0) {
      setMessage('Add an observation, record audio, or attach media before saving.');
      return;
    }

    onDismissStorageError();
    setSaving(true);
    setMessage('');
    const draftId = crypto.randomUUID();
    const recordedAt = new Date().toISOString();

    try {
      await onSave({
        ...form,
        id: draftId,
        date: recordedAt,
        recordedAt,
        mode: mode === 'voice' ? 'Voice' : 'Text',
        duration: recorder.durationMs,
        durationMs: recorder.durationMs,
        audio,
        audioType: audioMimeType,
        audioMimeType,
        audioSizeBytes: audio?.size,
        userId: getCurrentUser()?.id,
        attachments: remainingFiles.map((file) => ({ name: file.name, type: file.type, size: file.size, blob: file })),
        syncStatus: 'pending',
      });

      setReferenceId(draftId);
      setSavedHasAudio(!!audio);
      setPipelineSettled(!audio);
      setFiles([]);
      recorder.discardRecording();
      setStage('pipeline');
    } catch (error) {
      if (!(error instanceof DraftStorageError)) {
        setMessage('Could not save this draft. Check available device storage and try again.');
      }
    } finally {
      setSaving(false);
    }
  }

  async function openReview() {
    setLoadingReview(true);
    setMessage('');
    try {
      const localDraft = referenceId ? await getDraftById(referenceId) : null;
      if (localDraft?.serverRecordingId && navigator.onLine && getAccessToken()) {
        const state = await getServerRecordingState(localDraft.serverRecordingId);
        const text = state.transcription?.transcript ?? '';
        const ext = (state.draft?.extraction ?? {}) as Record<string, string | null | undefined>;
        setTranscript(text);
        setForm((cur) => ({
          ...cur,
          equipment: ext.equipment ?? cur.equipment,
          symptom: ext.symptom ?? cur.symptom,
          operatingCondition: ext.operating_condition ?? '',
          observation: ext.observation ?? (cur.observation || text),
        }));
      }
    } catch {
      // Keep existing form values if server state could not be fetched
    } finally {
      setLoadingReview(false);
      setStage('review');
    }
  }

  async function handleConfirmAndFinish() {
    setSaving(true);
    setConfirmed(true);
    setMessage('');
    try {
      const existing = referenceId ? await getDraftById(referenceId) : null;
      const recordedAt = existing?.recordedAt ?? new Date().toISOString();

      await saveDraft({
        ...(existing ?? {}),
        ...form,
        id: referenceId,
        date: existing?.date ?? recordedAt,
        recordedAt,
        mode: existing?.mode ?? (savedHasAudio ? 'Voice' : 'Text'),
        duration: existing?.duration ?? 0,
        attachments: existing?.attachments ?? [],
        syncStatus: 'pending',
      });

      if (navigator.onLine && getAccessToken()) {
        await upsertDraftRequest({
          clientDraftId: referenceId,
          recordingId: existing?.serverRecordingId ?? null,
          captureMode: (existing?.mode ?? (savedHasAudio ? 'Voice' : 'Text')).toLowerCase() === 'voice' ? 'voice' : 'text',
          equipment: form.equipment,
          subsystem: form.subsystem,
          symptom: form.symptom,
          observation: form.observation,
          probableCause: form.cause,
          actionTaken: form.action,
          partsUsed: form.parts,
          safetyNotes: form.operatingCondition || form.safety,
          durationMs: existing?.durationMs ?? existing?.duration ?? null,
          recordedAt,
          status: 'PENDING_REVIEW',
        });
      } else {
        void syncPendingDrafts();
      }

      resetAll();
      onBackToDashboard();
    } catch (error) {
      setMessage(error instanceof DraftStorageError ? error.userMessage : 'Could not save your review changes.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <PageIntro
        title="Technician capture — Field Note"
        description="Record a voice note or enter text, add context, and attach media as needed."
      />

      {storageError && <StorageAlertBanner message={storageError} onDismiss={onDismissStorageError} />}

      <div className="capture-layout" style={{ display: 'flex', justifyContent: 'center', width: '100%' }}>
        {stage === 'capture' && (
          <section className="panel capture-panel technician-flow-panel">
            <div className="section-heading">
              <div>
                <h2>Capture observation</h2>
                <p>Start with what you noticed in the field.</p>
              </div>
              <span className="required-tag">30 sec max</span>
            </div>

            <div className="mode-switch">
              <button type="button" className={mode === 'voice' ? 'selected' : ''} onClick={() => setMode('voice')}>
                <Icon name="mic" /> Voice
              </button>
              <button type="button" className={mode === 'text' ? 'selected' : ''} onClick={() => setMode('text')}>
                <Icon name="file" /> Text
              </button>
            </div>

            {mode === 'voice' && (
              <div className={`voice-recorder ${recording ? 'recording' : ''} ${paused ? 'paused' : ''}`}>
                <button
                  type="button"
                  className={`mic-button ${recording ? 'live' : ''}`}
                  onClick={() => void recorder.startRecording()}
                  disabled={recording || paused || requesting || preview}
                  aria-label="Start voice recording"
                >
                  <Icon name="mic" />
                </button>
                <div className="timer-block">
                  <strong>
                    {formatDuration(recorder.durationMs)} <small>/ 00:30</small>
                  </strong>
                  <span>
                    {requesting
                      ? 'Requesting microphone access…'
                      : recording
                        ? 'Recording in progress'
                        : paused
                          ? 'Recording paused'
                          : preview
                            ? 'Preview ready'
                            : recorder.status === 'error'
                              ? 'Microphone needs attention'
                              : 'Ready when you are'}
                  </span>
                  <div className="progress-track">
                    <i style={{ width: `${Math.min(100, (recorder.durationMs / 30000) * 100)}%` }} />
                  </div>
                </div>
                <div className="voice-actions">
                  {requesting && <button type="button" className="button-primary" disabled>Starting…</button>}
                  {recording && (
                    <>
                      <button type="button" className="button-light" onClick={recorder.pauseRecording}><Icon name="pause" /> Pause</button>
                      <button type="button" className="button-danger" onClick={recorder.stopRecording}><Icon name="stop" /> Finish</button>
                    </>
                  )}
                  {paused && (
                    <>
                      <button type="button" className="button-primary" onClick={recorder.resumeRecording}><Icon name="play" /> Resume</button>
                      <button type="button" className="button-danger" onClick={recorder.stopRecording}><Icon name="stop" /> Finish</button>
                    </>
                  )}
                  {preview && (
                    <button type="button" className="button-light" onClick={recorder.discardRecording}>
                      <Icon name="refresh" /> Record again
                    </button>
                  )}
                  {!recording && !paused && !requesting && !preview && (
                    <>
                      <button type="button" className="button-primary" onClick={() => void recorder.startRecording()}>
                        <Icon name="mic" />
                        {recorder.status === 'error' ? 'Try again' : 'Start recording'}
                      </button>
                      <label className="button-light" style={{ cursor: 'pointer' }}>
                        <Icon name="file" /> Upload audio
                        <input
                          type="file"
                          accept=".wav,.mp3,.webm,.m4a,.mp4,.ogg,.flac,audio/*"
                          style={{ display: 'none' }}
                          onChange={(e) => {
                            const picked = e.target.files?.[0];
                            if (picked) recorder.loadAudioFile(picked);
                            e.target.value = '';
                          }}
                        />
                      </label>
                    </>
                  )}
                </div>
                {recorder.errorMessage && <p className="error-message">{recorder.errorMessage}</p>}
                {preview && recorder.audioUrl && (
                  <div className="audio-preview">
                    <audio controls src={recorder.audioUrl} />
                    <a href={recorder.audioUrl} download={`workshop-note-audio.${extensionFromAudioMime(recorder.mimeType)}`}>
                      <Icon name="download" /> Download audio
                    </a>
                  </div>
                )}
              </div>
            )}

            <div className="context-fields">
              <div className="field-row">
                <label className="field">
                  <span>Equipment class</span>
                  <select
                    value={equipmentClassId}
                    onChange={(e) => {
                      setEquipmentClassId(e.target.value);
                      update('subsystem', '');
                    }}
                  >
                    <option value="">Select equipment class…</option>
                    {EQUIPMENT_TAXONOMY.map((c) => (
                      <option key={c.id} value={c.id}>{c.name}</option>
                    ))}
                  </select>
                </label>

                <label className="field">
                  <span>Subsystem</span>
                  <select
                    value={form.subsystem}
                    disabled={!selectedClass}
                    onChange={(e) => update('subsystem', e.target.value)}
                  >
                    <option value="">{selectedClass ? 'Select subsystem…' : 'Select equipment class first…'}</option>
                    {(selectedClass?.subsystems ?? []).map((sub) => (
                      <option key={sub} value={sub}>{sub}</option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="field">
                <span>Asset context <small>(optional)</small></span>
                <input
                  list="equipment-models"
                  placeholder="Pick a model or enter asset tag…"
                  value={form.equipment}
                  onChange={(e) => update('equipment', e.target.value)}
                />
                <datalist id="equipment-models">
                  {(selectedClass?.models ?? []).map((model) => (
                    <option key={model} value={model} />
                  ))}
                </datalist>
              </label>

              <div className="attach-row">
                <strong><Icon name="paperclip" /> Attach media <small>(optional)</small></strong>
                <label className="attach-button">
                  <Icon name="camera" /> Photo
                  <input type="file" accept="image/*" capture="environment" onChange={(e) => setFiles((c) => [...c, ...Array.from(e.target.files ?? [])])} />
                </label>
                <label className="attach-button">
                  <Icon name="video" /> Video
                  <input type="file" accept="video/*" onChange={(e) => setFiles((c) => [...c, ...Array.from(e.target.files ?? [])])} />
                </label>
                <label className="attach-button">
                  <Icon name="mic" /> Audio
                  <input type="file" accept="audio/*" onChange={(e) => setFiles((c) => [...c, ...Array.from(e.target.files ?? [])])} />
                </label>
              </div>

              {files.length > 0 && (
                <div className="attached-files">
                  {files.map((file, index) => (
                    <span key={`${file.name}-${index}`}>
                      {file.name}
                      <button type="button" aria-label={`Remove ${file.name}`} onClick={() => setFiles((c) => c.filter((_, i) => i !== index))}>
                        ×
                      </button>
                    </span>
                  ))}
                </div>
              )}

              <Field
                label="Observation"
                value={form.observation}
                onChange={(v) => update('observation', v)}
                placeholder="Type or transcribe your observation here…"
                multiline
              />
            </div>

            <button
              type="button"
              className="button-primary save-button"
              disabled={saving}
              onClick={() => void handleSaveAndProcess()}
            >
              <Icon name="check" /> {saving ? 'Saving…' : 'Save & Process'}
            </button>

            {message && <p className="form-message" role="status">{message}</p>}
          </section>
        )}

        {stage === 'pipeline' && (
          <section className="panel technician-flow-panel">
            <div className="technician-processing-content">
              <div className="technician-success-icon"><Icon name="check" /></div>
              <h2>Observation saved on this device.</h2>
              <p>
                {savedHasAudio
                  ? 'Your recording is uploading and being processed. The steps below show the real status from the server.'
                  : 'Your observation has been saved on this device.'}
              </p>

              <div className="technician-reference">
                <span className="eyebrow">LOCAL CASE ID</span>
                <p style={{ margin: '8px 0 0', fontWeight: 600 }}>{referenceId}</p>
              </div>

              <CaptureProgress
                key={referenceId}
                draftId={referenceId}
                hasAudio={savedHasAudio}
                onSettled={setPipelineSettled}
              />

              <p className="storage-hint">
                Notes, audio, and attachments sync automatically in the background when online and signed in. Offline recordings are kept on this device and upload when you reconnect.
              </p>

              <div className="technician-flow-actions">
                <button
                  type="button"
                  className="button-primary"
                  disabled={(savedHasAudio && online && !pipelineSettled) || loadingReview}
                  onClick={() => void openReview()}
                >
                  {loadingReview
                    ? 'Loading review…'
                    : savedHasAudio && online && !pipelineSettled
                      ? 'Waiting for extraction…'
                      : 'Continue to Post-Capture Review →'}
                </button>
                {savedHasAudio && online && !pipelineSettled && (
                  <button
                    type="button"
                    className="button-light"
                    disabled={loadingReview}
                    onClick={() => void openReview()}
                  >
                    Skip &amp; Review Manually
                  </button>
                )}
              </div>
            </div>
          </section>
        )}

        {stage === 'review' && (
          <section className="panel review-panel technician-flow-panel">
            <div className="section-heading">
              <div>
                <h2>Post-capture review</h2>
                <p>Review the captured information and complete the fields below.</p>
              </div>
              <span className={confirmed ? 'review-badge confirmed' : 'review-badge'}>
                {confirmed ? 'Confirmed' : 'Needs review'}
              </span>
            </div>

            {transcript && (
              <div className="review-note" style={{ marginBottom: '16px' }}>
                <Icon name="mic" />
                <span><strong>Transcribed Audio:</strong> {transcript}</span>
              </div>
            )}

            <div className="review-fields">
              <Field label="Equipment" value={form.equipment} onChange={(v) => update('equipment', v)} placeholder="Enter equipment" />
              <Field label="Symptom" value={form.symptom} onChange={(v) => update('symptom', v)} placeholder="Describe the symptom" />
              <Field
                label="Operating condition"
                value={form.operatingCondition ?? ''}
                onChange={(v) => update('operatingCondition', v)}
                placeholder="Describe operating condition"
              />
              <Field
                label="Observation"
                value={form.observation}
                onChange={(v) => update('observation', v)}
                placeholder="Describe the observation"
                multiline
              />
            </div>

            <div className="review-actions">
              <button
                type="button"
                className="button-light"
                onClick={() => {
                  setConfirmed(false);
                  setMessage('');
                  setStage('pipeline');
                }}
              >
                ← Back
              </button>
              <button type="button" className="button-primary" onClick={() => void handleConfirmAndFinish()} disabled={saving}>
                <Icon name="check" /> {saving ? 'Saving…' : 'Confirm & Finish'}
              </button>
            </div>

            {message && <p className="form-message" role="status">{message}</p>}

            <div className="review-note">
              <Icon name="shield" />
              <span>Similarity is not a diagnosis. Follow approved plant procedures and verify findings.</span>
            </div>
          </section>
        )}
      </div>
    </>
  );
}
