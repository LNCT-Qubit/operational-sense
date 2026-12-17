import { useCallback, useEffect, useMemo, useState } from 'react';
import { getAccessToken } from '../../api/session';
import {
  fetchAttachmentBlobUrl,
  fetchRecordingAudioUrl,
  processServerRecordingRequest,
  type ServerAttachmentMeta,
} from '../../api/drafts';
import { formatDuration } from '../../features/useAudioRecorder';
import type { DraftSyncStatus, StorageQuotaStatus } from '../../features/draftStore';
import { Icon } from '../../component/technicainComponent/Icons';
import { PipelineStatus } from '../../component/technicainComponent/PipelineStatus';
import { PageIntro, StorageAlertBanner } from './shared';
import { formatBytes, normalizeSyncStatusLabel, type DisplayDraft } from './helpers';

type DraftMediaUrls = { audioUrl?: string; attachmentUrls: string[] };

function SyncStatusBadge({ status }: { status: DraftSyncStatus }) {
  const stylesByStatus: Record<DraftSyncStatus, { label: string; color: string; background: string }> = {
    pending: { label: 'Pending Sync', color: 'var(--amber)', background: 'var(--amber-soft)' },
    uploading: { label: 'Uploading', color: 'var(--info)', background: 'var(--info-soft)' },
    completed: { label: 'Synced', color: 'var(--green)', background: 'var(--green-soft)' },
    failed: { label: 'Failed', color: 'var(--red)', background: 'var(--red-soft)' },
  };
  const style = stylesByStatus[status];
  return (
    <span className="pending-tag" data-sync-status={status} style={{ color: style.color, background: style.background, whiteSpace: 'nowrap' }}>
      {style.label}
    </span>
  );
}

function ReviewStatusBadge({ status }: { status: NonNullable<DisplayDraft['serverStatus']> }) {
  const cls =
    status === 'APPROVED'
      ? 'approved'
      : status === 'REJECTED'
        ? 'rejected'
        : 'pending';
  return <span className={`status-tag ${cls}`}>{status}</span>;
}

function DraftMedia({
  draft,
  mediaUrls,
  serverAudioUrl,
  onDownloadServerAttachment,
}: {
  draft: DisplayDraft;
  mediaUrls?: DraftMediaUrls;
  serverAudioUrl?: string;
  onDownloadServerAttachment: (serverDraftId: string, att: ServerAttachmentMeta) => void;
}) {
  const audioUrl = mediaUrls?.audioUrl ?? serverAudioUrl;
  const attachmentUrls = mediaUrls?.attachmentUrls ?? [];
  const serverAttachments = draft.attachments.length === 0 ? (draft.serverAttachments ?? []) : [];

  if (!audioUrl && draft.attachments.length === 0 && serverAttachments.length === 0) return null;

  return (
    <div className="draft-media">
      {audioUrl && <audio controls src={audioUrl} />}
      {draft.attachments.map((file, index) => {
        const href = attachmentUrls[index];
        return href ? <a key={`${file.name}-${index}`} href={href} download={file.name}>{file.name}</a> : null;
      })}
      {draft.serverDraftId &&
        serverAttachments.map((att) => (
          <button
            key={att.id}
            type="button"
            className="button-light"
            style={{ minHeight: '28px', padding: '4px 10px', fontSize: '12px' }}
            onClick={() => onDownloadServerAttachment(draft.serverDraftId!, att)}
          >
            <Icon name="download" /> {att.file_name}
          </button>
        ))}
    </div>
  );
}

export function DraftsPage({
  drafts,
  online,
  loadingServer,
  quotaStatus,
  storageError,
  onDismissStorageError,
  onRemove,
  onRetry,
  onRefreshServer,
  onRecover,
  onNavigateToCapture,
}: {
  drafts: DisplayDraft[];
  online: boolean;
  loadingServer: boolean;
  quotaStatus: StorageQuotaStatus | null;
  storageError: string | null;
  onDismissStorageError: () => void;
  onRemove: (draft: DisplayDraft) => void;
  onRetry: (id: string) => void;
  onRefreshServer: () => void;
  onRecover: () => void;
  onNavigateToCapture: () => void;
}) {
  const [filter, setFilter] = useState('all');
  const [retryingIds, setRetryingIds] = useState<Record<string, boolean>>({});
  const [retryErrors, setRetryErrors] = useState<Record<string, string>>({});
  const [serverAudioUrlsById, setServerAudioUrlsById] = useState<Record<string, string>>({});

  const visible = useMemo(
    () => drafts.filter((draft) => filter === 'all' || draft.mode.toLowerCase() === filter),
    [drafts, filter],
  );

  // Create object URLs for local blobs and revoke them cleanly on change/unmount.
  const mediaUrlsById = useMemo(() => {
    const nextRecord: Record<string, DraftMediaUrls> = {};
    for (const draft of visible) {
      nextRecord[draft.id] = {
        audioUrl: draft.audio ? URL.createObjectURL(draft.audio) : undefined,
        attachmentUrls: draft.attachments.map((file) => URL.createObjectURL(file.blob)),
      };
    }
    return nextRecord;
  }, [visible]);

  useEffect(() => {
    return () => {
      for (const entry of Object.values(mediaUrlsById)) {
        if (entry.audioUrl) URL.revokeObjectURL(entry.audioUrl);
        entry.attachmentUrls.forEach((url) => URL.revokeObjectURL(url));
      }
    };
  }, [mediaUrlsById]);

  // Fetch server audio previews for cloud-only recordings when online.
  useEffect(() => {
    if (!online || !getAccessToken()) return;
    const candidates = visible.filter((d) => !d.audio && d.serverRecordingId);
    if (candidates.length === 0) return;

    const controller = new AbortController();
    let cancelled = false;
    const created: Record<string, string> = {};

    void Promise.all(
      candidates.map(async (d) => {
        try {
          const url = await fetchRecordingAudioUrl(d.serverRecordingId!, controller.signal);
          if (cancelled) URL.revokeObjectURL(url);
          else created[d.id] = url;
        } catch {
          // Ignore transient audio preview failures
        }
      }),
    ).then(() => {
      if (!cancelled) setServerAudioUrlsById(created);
    });

    return () => {
      cancelled = true;
      controller.abort();
      Object.values(created).forEach((url) => URL.revokeObjectURL(url));
    };
  }, [visible, online]);

  const retryProcessing = useCallback(
    async (recordingId: string) => {
      setRetryingIds((cur) => ({ ...cur, [recordingId]: true }));
      setRetryErrors((cur) => {
        const next = { ...cur };
        delete next[recordingId];
        return next;
      });
      const outcome = await processServerRecordingRequest(recordingId);
      setRetryingIds((cur) => ({ ...cur, [recordingId]: false }));
      if (!outcome.ok) {
        setRetryErrors((cur) => ({
          ...cur,
          [recordingId]: outcome.authError
            ? 'Your session expired. Sign in again to retry.'
            : (outcome.errorMessage ?? 'Could not restart processing. Please try again.'),
        }));
      }
      onRefreshServer();
    },
    [onRefreshServer],
  );

  const handleDownloadServerAttachment = useCallback(async (serverDraftId: string, att: ServerAttachmentMeta) => {
    try {
      const blobUrl = await fetchAttachmentBlobUrl(serverDraftId, att.id);
      const link = document.createElement('a');
      link.href = blobUrl;
      link.download = att.file_name;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(blobUrl), 10_000);
    } catch {
      // Ignore failed download click
    }
  }, []);

  return (
    <>
      <PageIntro
        title="Technician saved notes"
        description="Manage locally saved and server-synced notes, review observations, and track review status."
      />
      {storageError && <StorageAlertBanner message={storageError} onDismiss={onDismissStorageError} />}
      <section className="panel drafts-panel">
        <div className="draft-toolbar">
          <div>
            <h2>Saved notes (drafts){loadingServer ? ' · Refreshing…' : ''}</h2>
            <p>Notes and media saved on this device and synced with the server.</p>
            <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '10px', marginTop: '8px' }}>
              <button type="button" className="button-light" onClick={onRecover}>
                <Icon name="refresh" /> Refresh &amp; recover drafts
              </button>
              {quotaStatus && (
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    padding: '6px 10px',
                    borderRadius: '7px',
                    border: '1px solid var(--line)',
                    background: 'var(--canvas-bg)',
                    color: 'var(--muted)',
                    fontSize: '11px',
                    fontWeight: 600,
                  }}
                >
                  <Icon name="database" style={{ width: '14px', height: '14px', color: 'var(--accent)' }} />
                  {quotaStatus.quotaBytes > 0
                    ? `Storage: ${formatBytes(quotaStatus.usageBytes)} / ${formatBytes(quotaStatus.quotaBytes)} (${quotaStatus.percentUsed.toFixed(1)}%)`
                    : `Storage: ${formatBytes(quotaStatus.usageBytes)} used`}
                  {quotaStatus.isPersisted ? ' · Persistent' : ''}
                </span>
              )}
            </div>
          </div>
          <div className="filter-tabs">
            {(['all', 'voice', 'text'] as const).map((tab) => (
              <button key={tab} type="button" className={filter === tab ? 'active' : ''} onClick={() => setFilter(tab)}>
                {tab[0].toUpperCase() + tab.slice(1)}
              </button>
            ))}
          </div>
        </div>

        {visible.length ? (
          <div className="draft-list">
            {visible.map((draft) => {
              const syncStatus = normalizeSyncStatusLabel(draft.syncStatus);
              const durationMs = draft.durationMs ?? draft.duration;
              const audioBytes = draft.audioSizeBytes ?? draft.audio?.size ?? 0;
              const attachmentCount = draft.attachments.length || draft.serverAttachments?.length || 0;
              const attachmentBytes =
                draft.attachments.length > 0
                  ? draft.attachments.reduce((sum, item) => sum + (item.size ?? item.blob.size ?? 0), 0)
                  : (draft.serverAttachments ?? []).reduce((sum, item) => sum + item.size_bytes, 0);

              return (
                <article className="draft-item" key={draft.id}>
                  <span className="draft-icon">
                    <Icon name={draft.mode.toLowerCase() === 'voice' ? 'mic' : 'file'} />
                  </span>
                  <div className="draft-copy">
                    <strong>{draft.equipment || 'Field observation'}</strong>
                    <p>{draft.observation || draft.symptom || draft.transcriptionText || 'No observation text added'}</p>
                    <small>
                      {new Date(draft.recordedAt ?? draft.date).toLocaleString()} · {draft.mode}
                      {durationMs > 0 ? ` · ${formatDuration(durationMs)}` : ''}
                      {audioBytes > 0 ? ` · Audio ${formatBytes(audioBytes)}` : ''}
                      {attachmentCount > 0 ? ` · ${attachmentCount} file(s) (${formatBytes(attachmentBytes)})` : ''}
                      {draft.serverStatus ? ` · Review: ${draft.serverStatus}` : ''}
                      {draft.recordingStatus ? ` · Pipeline: ${draft.recordingStatus}` : ''}
                      {draft.isServerOnly ? ' · Cloud copy' : ''}
                    </small>
                    {draft.pipeline && (
                      <PipelineStatus
                        snapshot={draft.pipeline}
                        retrying={!!retryingIds[draft.pipeline.recordingId]}
                        retryError={retryErrors[draft.pipeline.recordingId]}
                        onRetry={() => void retryProcessing(draft.pipeline!.recordingId)}
                      />
                    )}
                    {!draft.pipeline && draft.transcriptionText && (
                      <small style={{ display: 'block', color: 'var(--accent)', marginTop: '4px' }}>
                        Transcript: {draft.transcriptionText}
                      </small>
                    )}
                    {draft.reviewComment && (
                      <small style={{ display: 'block', color: 'var(--muted)', marginTop: '4px' }}>
                        Supervisor note: {draft.reviewComment}
                      </small>
                    )}
                    {syncStatus === 'failed' && draft.lastError && (
                      <small style={{ display: 'block', color: 'var(--red)', marginTop: '4px' }}>
                        Sync error: {draft.lastError}
                      </small>
                    )}
                    <DraftMedia
                      draft={draft}
                      mediaUrls={mediaUrlsById[draft.id]}
                      serverAudioUrl={serverAudioUrlsById[draft.id]}
                      onDownloadServerAttachment={(sId, att) => void handleDownloadServerAttachment(sId, att)}
                    />
                  </div>
                  <div className="pill-row" style={{ flexShrink: 0 }}>
                    {draft.serverStatus && <ReviewStatusBadge status={draft.serverStatus} />}
                    <SyncStatusBadge status={syncStatus} />
                  </div>
                  {syncStatus === 'failed' && !draft.isServerOnly && (
                    <button
                      type="button"
                      className="button-light"
                      aria-label="Retry sync"
                      onClick={() => onRetry(draft.id)}
                      style={{ minHeight: '34px', padding: '6px 10px' }}
                    >
                      <Icon name="refresh" /> Retry
                    </button>
                  )}
                  <button type="button" className="icon-button" aria-label="Delete draft" onClick={() => onRemove(draft)}>
                    <Icon name="trash" />
                  </button>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="empty-state">
            <span className="empty-icon"><Icon name="file" /></span>
            <h3>No saved notes yet</h3>
            <p>Notes you save from Capture will appear here and sync automatically with the server.</p>
            <button type="button" className="button-primary" onClick={onNavigateToCapture}>
              Go to capture
            </button>
          </div>
        )}
      </section>
      <p className="storage-hint">
        Saved notes, audio, and attachments stay stored locally on this device and sync automatically when online and signed in.
      </p>
    </>
  );
}
