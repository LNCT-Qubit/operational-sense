import { useState } from 'react';
import { getAccessToken, getCurrentUser } from '../../api/session';
import { getServerRecordingState, upsertDraftRequest, DraftApiError } from '../../api/drafts';
import {
  createDraftCaseRequest,
  resolveServerSubsystemId,
  searchSimilarCases,
  type GuidedSessionStep,
  type SearchSimilarResponse,
} from '../../api/search';
import {
  EQUIPMENT_TAXONOMY,
  getSubsystemsForClass,
  normalizeSubsystem,
  resolveEquipmentClass,
} from '../../data/equipmentTaxonomy';
import {
  extensionFromAudioMime,
  formatDuration,
  resolveAudioFileMimeType,
  useAudioRecorder,
} from '../../features/useAudioRecorder';
import { DraftStorageError, getDraftById, markDraftServerSynced, saveDraft } from '../../features/draftStore';
import { useNetworkStatus } from '../../hooks/useNetworkStatus';
import { syncPendingDrafts } from '../../services/syncManager';
import { Icon } from '../../component/technicainComponent/Icons';
import { CaptureProgress } from '../../component/technicainComponent/CaptureProgress';
import { MatchesPage } from './MatchesPage';
import { TroubleshootPage } from './TroubleshootPage';
import { ResolvePage } from './ResolvePage';
import { Field, PageIntro, StorageAlertBanner } from './shared';
import type { Draft } from './helpers';

type CaptureStage = 'capture' | 'pipeline' | 'review' | 'matches' | 'troubleshoot' | 'resolve';

const STEPPER_ITEMS: Array<{ id: CaptureStage; label: string }> = [
  { id: 'capture', label: 'Capture' },
  { id: 'pipeline', label: 'Pipeline' },
  { id: 'review', label: 'Review' },
  { id: 'matches', label: 'Matches' },
  { id: 'troubleshoot', label: 'Troubleshoot' },
  { id: 'resolve', label: 'Resolve' },
];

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

const emptyMeasurements = () => ({ rpm: '', temp_c: '', pressure: '', load_pct: '' });

export function CapturePage({
  onSave,
  onBackToDashboard,
  storageError,
  onDismissStorageError,
}: {
  onSave: (draft: Draft) => Promise<void>;
  onBackToDashboard: (noticeMessage?: string) => void;
  storageError: string | null;
  onDismissStorageError: () => void;
}) {
  const online = useNetworkStatus();
  const recorder = useAudioRecorder();
  const [mode, setMode] = useState<'voice' | 'text'>('voice');
  const [form, setForm] = useState(emptyDraft);
  const [measurements, setMeasurements] = useState(emptyMeasurements);
  const [equipmentClassId, setEquipmentClassId] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [saving, setSaving] = useState(false);
  const [loadingReview, setLoadingReview] = useState(false);
  const [pipelineSettled, setPipelineSettled] = useState(false);
  const [message, setMessage] = useState('');
  const [stage, setStage] = useState<CaptureStage>('capture');
  const [referenceId, setReferenceId] = useState('');
  const [caseId, setCaseId] = useState<string | null>(null);
  const [transcript, setTranscript] = useState('');
  const [savedHasAudio, setSavedHasAudio] = useState(false);

  const [searchingMatches, setSearchingMatches] = useState(false);
  const [matchesError, setMatchesError] = useState<string | null>(null);
  const [matchesResponse, setMatchesResponse] = useState<SearchSimilarResponse | null>(null);
  const [guidedSteps, setGuidedSteps] = useState<GuidedSessionStep[]>([]);

  const selectedClass = EQUIPMENT_TAXONOMY.find((c) => c.id === equipmentClassId);
  const canonicalSubsystems = getSubsystemsForClass(equipmentClassId);
  const recording = recorder.status === 'recording';
  const paused = recorder.status === 'paused';
  const requesting = recorder.status === 'requesting';
  const preview = recorder.status === 'preview';

  const update = (key: keyof typeof form, value: string) =>
    setForm((current) => ({ ...current, [key]: value }));

  const buildMeasurementMap = (): Record<string, string> | null => {
    const cleaned: Record<string, string> = {};
    for (const [k, v] of Object.entries(measurements)) {
      if (v.trim()) cleaned[k] = v.trim();
    }
    return Object.keys(cleaned).length > 0 ? cleaned : null;
  };

  const resetAll = () => {
    setStage('capture');
    setForm(emptyDraft());
    setMeasurements(emptyMeasurements());
    setEquipmentClassId('');
    setFiles([]);
    setReferenceId('');
    setCaseId(null);
    setTranscript('');
    setPipelineSettled(false);
    setMessage('');
    setMatchesError(null);
    setMatchesResponse(null);
    setGuidedSteps([]);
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
    const mMap = buildMeasurementMap();

    try {
      await onSave({
        ...form,
        ...(equipmentClassId ? { equipmentClassId } : {}),
        ...(mMap ? { measurements: mMap } : {}),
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
        setForm((cur) => {
          const nextEquip = ext.equipment ?? cur.equipment;
          const normSub = normalizeSubsystem(equipmentClassId || nextEquip, cur.subsystem)?.name ?? cur.subsystem;
          return {
            ...cur,
            equipment: nextEquip,
            subsystem: normSub,
            symptom: ext.symptom ?? cur.symptom,
            operatingCondition: ext.operating_condition ?? '',
            observation: ext.observation ?? (cur.observation || text),
          };
        });
      }
    } catch {
      // Keep existing form values if server state could not be fetched
    } finally {
      setLoadingReview(false);
      setStage('review');
    }
  }

  async function persistReviewLocally(syncStatus: 'pending' | 'completed', linkedCaseId?: string | null) {
    const existing = referenceId ? await getDraftById(referenceId) : null;
    const recordedAt = existing?.recordedAt ?? new Date().toISOString();
    const resolvedClass = resolveEquipmentClass(equipmentClassId || form.equipment);
    const normSub = normalizeSubsystem(resolvedClass?.id, form.subsystem)?.name ?? form.subsystem;
    const mMap = buildMeasurementMap();

    await saveDraft({
      ...(existing ?? {}),
      ...form,
      subsystem: normSub,
      ...(resolvedClass ? { equipmentClassId: resolvedClass.id } : {}),
      ...(mMap ? { measurements: mMap } : {}),
      ...(linkedCaseId ? { caseId: linkedCaseId } : {}),
      id: referenceId || existing?.id || crypto.randomUUID(),
      date: existing?.date ?? recordedAt,
      recordedAt,
      mode: existing?.mode ?? (savedHasAudio ? 'Voice' : 'Text'),
      duration: existing?.duration ?? 0,
      attachments: existing?.attachments ?? [],
      syncStatus,
    });
    return { existing, recordedAt, resolvedClass, normSub, mMap };
  }

  async function handleSaveDraftOnly() {
    setSaving(true);
    setMessage('');
    try {
      const { existing, recordedAt, normSub } = await persistReviewLocally('pending', caseId);
      if (navigator.onLine && getAccessToken()) {
        const upRes = await upsertDraftRequest({
          clientDraftId: referenceId,
          recordingId: existing?.serverRecordingId ?? null,
          caseId,
          captureMode: (existing?.mode ?? (savedHasAudio ? 'Voice' : 'Text')).toLowerCase() === 'voice' ? 'voice' : 'text',
          equipment: form.equipment,
          subsystem: normSub,
          symptom: form.symptom,
          observation: form.observation,
          probableCause: form.cause,
          actionTaken: form.action,
          partsUsed: form.parts,
          safetyNotes: form.operatingCondition || form.safety,
          durationMs: existing?.durationMs ?? existing?.duration ?? null,
          recordedAt,
          status: 'DRAFT',
        });
        if (upRes.data?.draft?.id) {
          await markDraftServerSynced(referenceId, upRes.data.draft.id).catch(() => {});
        }
      } else {
        void syncPendingDrafts();
      }
      resetAll();
      onBackToDashboard('Draft saved locally.');
    } catch (error) {
      setMessage(error instanceof DraftStorageError ? error.userMessage : 'Could not save your draft.');
    } finally {
      setSaving(false);
    }
  }

  async function runSimilarCaseSearch(
    resolvedClassId: string,
    canonicalSub: string,
    linkedCaseId: string | null,
    mMap: Record<string, string> | null,
  ) {
    if (!navigator.onLine || !getAccessToken()) {
      setMatchesResponse(null);
      setMatchesError('Connect to the network and sign in to retrieve similar verified cases.');
      return;
    }
    setSearchingMatches(true);
    setMatchesError(null);
    try {
      const numericSubId = await resolveServerSubsystemId(resolvedClassId, canonicalSub);
      let activeCaseId = linkedCaseId;
      if (!activeCaseId && referenceId) {
        try {
          const created = await createDraftCaseRequest({
            clientCaptureId: referenceId,
            equipmentClassId: resolvedClassId,
            subsystemId: numericSubId,
            subsystemSourceLabel: canonicalSub || null,
            symptomText: form.symptom.trim() || form.observation.trim() || 'Field capture observation',
            operatingStatus: form.operatingCondition?.trim() || null,
            caseStatus: 'DRAFT',
          });
          activeCaseId = created.case.case_id;
          setCaseId(activeCaseId);
          await persistReviewLocally('completed', activeCaseId);
        } catch {
          // Non-fatal: similar case search works even without case_id audit binding
        }
      }

      const simRes = await searchSimilarCases({
        case_id: activeCaseId,
        equipment_class_id: resolvedClassId,
        subsystem_id: numericSubId,
        symptom: form.symptom.trim() || form.observation.trim() || form.equipment.trim() || 'Machine inspection',
        operating_condition: form.operatingCondition?.trim() || null,
        observation: form.observation.trim() || null,
        measurements: mMap,
        top_k: 5,
        mode: 'hybrid',
      });
      setMatchesResponse(simRes);
    } catch (err) {
      if (err instanceof DraftApiError && err.code === 'UNEXPECTED_RESPONSE') {
        setMatchesError('Unexpected response');
      } else {
        setMatchesError('Unable to retrieve cases');
      }
    } finally {
      setSearchingMatches(false);
    }
  }

  async function handleConfirmAndFindMatches() {
    setSaving(true);
    setMessage('');
    try {
      const { existing, recordedAt, resolvedClass, normSub, mMap } = await persistReviewLocally('pending', caseId);
      const effectiveClassId = equipmentClassId || resolvedClass?.id || 'EQ-PUMP';
      if (!equipmentClassId) setEquipmentClassId(effectiveClassId);
      setStage('matches');

      if (navigator.onLine && getAccessToken()) {
        await runSimilarCaseSearch(effectiveClassId, normSub, caseId, mMap);
        const currentDraft = referenceId ? await getDraftById(referenceId) : null;
        const activeCaseId = currentDraft?.caseId ?? caseId;
        const upRes = await upsertDraftRequest({
          clientDraftId: referenceId,
          recordingId: existing?.serverRecordingId ?? null,
          caseId: activeCaseId ?? null,
          captureMode: (existing?.mode ?? (savedHasAudio ? 'Voice' : 'Text')).toLowerCase() === 'voice' ? 'voice' : 'text',
          equipment: form.equipment,
          subsystem: normSub,
          symptom: form.symptom,
          observation: form.observation,
          probableCause: form.cause,
          actionTaken: form.action,
          partsUsed: form.parts,
          safetyNotes: form.operatingCondition || form.safety,
          durationMs: existing?.durationMs ?? existing?.duration ?? null,
          recordedAt,
          status: 'DRAFT',
        });
        if (upRes.data?.draft?.id) {
          await markDraftServerSynced(referenceId, upRes.data.draft.id).catch(() => {});
        }
      } else {
        setMatchesResponse(null);
        setMatchesError('Offline mode — connect to run hybrid search, or continue offline troubleshooting.');
        void syncPendingDrafts();
      }
    } catch (error) {
      setMessage(error instanceof DraftStorageError ? error.userMessage : 'Could not save your review changes.');
    } finally {
      setSaving(false);
    }
  }

  const activeStageIndex = STEPPER_ITEMS.findIndex((s) => s.id === stage);
  const resolvedClassId = equipmentClassId || resolveEquipmentClass(form.equipment)?.id || 'EQ-PUMP';

  return (
    <>
      <PageIntro
        title="Technician capture — Field Workflow"
        description="Capture observation, review structured details, check verified evidence, troubleshoot safely, and submit."
      />

      <nav className="capture-stepper" aria-label="Capture workflow steps">
        {STEPPER_ITEMS.map((item, idx) => (
          <div
            key={item.id}
            className={`stepper-item ${stage === item.id ? 'active' : idx < activeStageIndex ? 'done' : ''}`}
          >
            <span className="stepper-num">{idx < activeStageIndex ? '✓' : idx + 1}</span>
            <span>{idx + 1}. {item.label}</span>
          </div>
        ))}
      </nav>

      {storageError && <StorageAlertBanner message={storageError} onDismiss={onDismissStorageError} />}

      <div className="capture-layout" style={{ display: 'flex', justifyContent: 'center', width: '100%' }}>
        {stage === 'capture' && (
          <section className="panel capture-panel technician-flow-panel">
            <div className="section-heading">
              <div>
                <span className="eyebrow">STEP 1 OF 6 · FIELD CAPTURE</span>
                <h2>Capture observation</h2>
                <p>Select equipment &amp; subsystem, record Hinglish audio or text, and save locally.</p>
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
                      const nextId = e.target.value;
                      setEquipmentClassId(nextId);
                      update('subsystem', '');
                      if (!form.equipment.trim() && nextId) {
                        const cls = EQUIPMENT_TAXONOMY.find((c) => c.id === nextId);
                        if (cls) update('equipment', cls.name);
                      }
                    }}
                  >
                    <option value="">Select equipment class…</option>
                    {EQUIPMENT_TAXONOMY.map((c) => (
                      <option key={c.id} value={c.id}>{c.name} ({c.id})</option>
                    ))}
                  </select>
                </label>

                <label className="field">
                  <span>Canonical Subsystem</span>
                  <select
                    value={form.subsystem}
                    disabled={!selectedClass}
                    onChange={(e) => update('subsystem', e.target.value)}
                  >
                    <option value="">{selectedClass ? 'Select subsystem…' : 'Select equipment class first…'}</option>
                    {canonicalSubsystems.map((sub) => (
                      <option key={sub.code} value={sub.name}>{sub.code} · {sub.name}</option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="field">
                <span>Asset context / model <small>(optional)</small></span>
                <input
                  list="equipment-models"
                  placeholder="Pick an illustrative model or enter asset tag…"
                  value={form.equipment}
                  onChange={(e) => update('equipment', e.target.value)}
                />
                <datalist id="equipment-models">
                  {(selectedClass?.models ?? []).map((model) => (
                    <option key={model} value={model} />
                  ))}
                </datalist>
              </label>

              <div className="readings-grid">
                <label className="field">
                  <span>RPM <small>(opt)</small></span>
                  <input
                    value={measurements.rpm}
                    placeholder="e.g. 1480"
                    onChange={(e) => setMeasurements((m) => ({ ...m, rpm: e.target.value }))}
                  />
                </label>
                <label className="field">
                  <span>Temp °C <small>(opt)</small></span>
                  <input
                    value={measurements.temp_c}
                    placeholder="e.g. 92"
                    onChange={(e) => setMeasurements((m) => ({ ...m, temp_c: e.target.value }))}
                  />
                </label>
                <label className="field">
                  <span>Pressure <small>(opt)</small></span>
                  <input
                    value={measurements.pressure}
                    placeholder="e.g. 6.8 bar"
                    onChange={(e) => setMeasurements((m) => ({ ...m, pressure: e.target.value }))}
                  />
                </label>
                <label className="field">
                  <span>Load % <small>(opt)</small></span>
                  <input
                    value={measurements.load_pct}
                    placeholder="e.g. 85%"
                    onChange={(e) => setMeasurements((m) => ({ ...m, load_pct: e.target.value }))}
                  />
                </label>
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
                  ? 'Your recording is uploading and being processed. The steps below show real server status.'
                  : 'Your observation has been saved to IndexedDB on this device.'}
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
                Notes, audio, and attachments sync automatically when online and signed in.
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
                <span className="eyebrow">STEP 3 OF 6 · POST-CAPTURE REVIEW</span>
                <h2>Review extracted observation</h2>
                <p>Verify the extracted Hinglish details before retrieving matching historical cases.</p>
              </div>
              <span className="review-badge">Needs review</span>
            </div>

            {transcript && (
              <div className="review-note" style={{ marginTop: 0, marginBottom: '16px' }}>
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
                  setMessage('');
                  setStage('pipeline');
                }}
              >
                ← Back
              </button>
              <button
                type="button"
                className="button-light"
                onClick={() => void handleSaveDraftOnly()}
                disabled={saving}
              >
                Save Draft Only
              </button>
              <button
                type="button"
                className="button-primary"
                onClick={() => void handleConfirmAndFindMatches()}
                disabled={saving}
              >
                {saving ? 'Preparing…' : 'Confirm & Find Similar Cases →'}
              </button>
            </div>

            {message && <p className="form-message" role="status">{message}</p>}

            <div className="review-note">
              <Icon name="shield" />
              <span>Similarity ≠ Diagnosis. Follow approved plant procedures and verify findings physically.</span>
            </div>
          </section>
        )}

        {stage === 'matches' && (
          <MatchesPage
            equipmentClassId={resolvedClassId}
            subsystem={form.subsystem}
            symptom={form.symptom || form.observation}
            online={online}
            loading={searchingMatches}
            error={matchesError}
            response={matchesResponse}
            onRetrySearch={() =>
              void runSimilarCaseSearch(resolvedClassId, form.subsystem, caseId, buildMeasurementMap())
            }
            onBackToReview={() => setStage('review')}
            onSkipToResolution={() => setStage('resolve')}
            onStartTroubleshoot={() => setStage('troubleshoot')}
          />
        )}

        {stage === 'troubleshoot' && (
          <TroubleshootPage
            caseId={caseId}
            online={online}
            equipmentLabel={form.equipment || selectedClass?.name || resolvedClassId}
            initialSteps={guidedSteps}
            onBackToMatches={() => setStage('matches')}
            onProceedToResolution={(steps) => {
              setGuidedSteps(steps);
              setStage('resolve');
            }}
          />
        )}

        {stage === 'resolve' && (
          <ResolvePage
            draftId={referenceId}
            caseId={caseId}
            online={online}
            summary={{
              equipment: form.equipment || selectedClass?.name || resolvedClassId,
              subsystem: form.subsystem,
              symptom: form.symptom,
              observation: form.observation,
            }}
            initialCause={form.cause}
            initialAction={form.action}
            guidedSteps={guidedSteps}
            onBackToTroubleshoot={() => setStage('troubleshoot')}
            onResolved={(noticeMsg) => {
              resetAll();
              onBackToDashboard(noticeMsg);
            }}
          />
        )}
      </div>
    </>
  );
}
