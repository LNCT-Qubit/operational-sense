import { useState } from 'react';
import { getCurrentUser } from '../../api/session';
import {
  extensionFromAudioMime,
  formatDuration,
  resolveAudioFileMimeType,
  useAudioRecorder,
} from '../../features/useAudioRecorder';
import { DraftStorageError } from '../../features/draftStore';
import { Icon } from '../../component/technicainComponent/Icons';
import { CaptureProgress } from '../../component/technicainComponent/CaptureProgress';
import { Field, PageIntro, StorageAlertBanner } from './shared';
import type { Draft } from './helpers';

type CaptureStage = 'capture' | 'review' | 'processing' | 'success';

const emptyDraft = (): Pick<
  Draft,
  'observation' | 'equipment' | 'subsystem' | 'symptom' | 'cause' | 'action' | 'parts' | 'safety' | 'mode' | 'duration'
> => ({
  observation: '',
  equipment: '',
  subsystem: '',
  symptom: '',
  cause: '',
  action: '',
  parts: '',
  safety: '',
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
  const recorder = useAudioRecorder();
  const [mode, setMode] = useState<'voice' | 'text'>('voice');
  const [form, setForm] = useState(emptyDraft);
  const [files, setFiles] = useState<File[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [stage, setStage] = useState<CaptureStage>('capture');
  const [referenceId, setReferenceId] = useState('');
  const [savedHasAudio, setSavedHasAudio] = useState(false);

  const recording = recorder.status === 'recording';
  const paused = recorder.status === 'paused';
  const requesting = recorder.status === 'requesting';
  const preview = recorder.status === 'preview';

  const update = (key: keyof typeof form, value: string) =>
    setForm((current) => ({ ...current, [key]: value }));

  const resetToCapture = () => {
    setStage('capture');
    setReferenceId('');
    setMessage('');
    setConfirmed(false);
  };

  const save = async () => {
    if (!form.observation.trim() && !form.symptom.trim() && !recorder.audioBlob && files.length === 0) {
      setMessage('Add an observation, record audio, or attach media before saving.');
      setStage('review');
      return;
    }

    setSaving(true);
    const draftId = crypto.randomUUID();
    const recordedAt = new Date().toISOString();
    let audio: Blob | undefined = recorder.audioBlob ?? undefined;
    let audioMimeType = audio ? audio.type || recorder.mimeType || undefined : undefined;
    let remainingFiles = files;

    if (!audio && mode === 'voice') {
      const audioIndex = files.findIndex((f) => resolveAudioFileMimeType(f) !== null);
      if (audioIndex >= 0) {
        const picked = files[audioIndex];
        const resolved = resolveAudioFileMimeType(picked)!;
        audio = picked.type === resolved ? picked : new Blob([picked], { type: resolved });
        audioMimeType = resolved;
        remainingFiles = files.filter((_, i) => i !== audioIndex);
      }
    }
    const currentUser = getCurrentUser();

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
        userId: currentUser?.id,
        attachments: remainingFiles.map((file) => ({ name: file.name, type: file.type, size: file.size, blob: file })),
        syncStatus: 'pending',
      });

      setMessage('');
      setReferenceId(draftId);
      setSavedHasAudio(!!audio);
      setForm(emptyDraft());
      setFiles([]);
      recorder.discardRecording();
      setStage('success');
    } catch (error) {
      setMessage(error instanceof DraftStorageError ? '' : 'Could not save this draft. Check available device storage and try again.');
      setStage('review');
    } finally {
      setSaving(false);
    }
  };

  const startProcessing = async () => {
    if (!form.observation.trim() && !form.symptom.trim() && !recorder.audioBlob && files.length === 0) {
      setMessage('Add an observation, record audio, or attach media before continuing.');
      return;
    }
    onDismissStorageError();
    setConfirmed(true);
    setMessage('');
    setStage('processing');
    await save();
  };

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
              <label className="field">
                <span>Asset context <small>(optional)</small></span>
                <div className="input-icon">
                  <Icon name="search" />
                  <input placeholder="Search or select asset…" value={form.equipment} onChange={(e) => update('equipment', e.target.value)} />
                  <Icon name="chevron" />
                </div>
              </label>

              <div className="field-row">
                <Field label="Equipment class" value={form.subsystem} onChange={(v) => update('subsystem', v)} placeholder="Select equipment class…" />
                <Field label="Subsystem" value={form.symptom} onChange={(v) => update('symptom', v)} placeholder="Select subsystem…" />
              </div>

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
              onClick={() => {
                setMessage('');
                setStage('review');
              }}
            >
              <Icon name="check" /> Continue to review
            </button>

            {message && <p className="form-message" role="status">{message}</p>}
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

            <div className="review-fields">
              <Field label="Equipment" value={form.equipment} onChange={(v) => update('equipment', v)} placeholder="Enter equipment" />
              <Field label="Subsystem" value={form.subsystem} onChange={(v) => update('subsystem', v)} placeholder="Enter subsystem" />
              <Field label="Symptom" value={form.symptom} onChange={(v) => update('symptom', v)} placeholder="Describe the symptom" />
              <Field label="Probable cause" value={form.cause} onChange={(v) => update('cause', v)} placeholder="Add probable cause" />
              <Field label="Action taken" value={form.action} onChange={(v) => update('action', v)} placeholder="Describe action taken" />
              <Field label="Parts used" value={form.parts} onChange={(v) => update('parts', v)} placeholder="List parts used" />
              <Field label="Safety notes" value={form.safety} onChange={(v) => update('safety', v)} placeholder="Add safety notes" />
            </div>

            <div className="review-actions">
              <button
                type="button"
                className="button-light"
                onClick={() => {
                  setConfirmed(false);
                  setMessage('');
                  setStage('capture');
                }}
              >
                <Icon name="edit" /> Correct
              </button>
              <button type="button" className="button-primary" onClick={() => void startProcessing()} disabled={saving}>
                <Icon name="check" /> Confirm and continue
              </button>
            </div>

            {message && <p className="form-message" role="status">{message}</p>}

            <div className="review-note">
              <Icon name="shield" />
              <span>Similarity is not a diagnosis. Follow approved plant procedures and verify findings.</span>
            </div>
          </section>
        )}

        {stage === 'processing' && (
          <section className="panel technician-flow-panel">
            <div className="technician-processing-content">
              <div className="technician-processing-main-icon">
                <span className="technician-processing-spinner"><Icon name="refresh" /></span>
              </div>
              <h2>Saving your observation</h2>
              <p className="technician-processing-active">Saving on this device…</p>
              <p className="storage-hint" style={{ marginTop: '24px' }}>
                Next you will see the real upload, transcription and extraction progress from the server.
              </p>
            </div>
          </section>
        )}

        {stage === 'success' && (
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

              <CaptureProgress key={referenceId} draftId={referenceId} hasAudio={savedHasAudio} />

              <p className="storage-hint">
                Notes, audio, and attachments sync automatically in the background when online and signed in. Offline recordings are kept on this device and upload when you reconnect.
              </p>

              <div className="technician-flow-actions">
                <button type="button" className="button-primary" onClick={resetToCapture}>
                  <Icon name="file" /> New Observation
                </button>
                <button
                  type="button"
                  className="button-light"
                  onClick={() => {
                    resetToCapture();
                    onBackToDashboard();
                  }}
                >
                  <Icon name="arrow-left" /> Back to Dashboard
                </button>
              </div>
            </div>
          </section>
        )}
      </div>
    </>
  );
}
