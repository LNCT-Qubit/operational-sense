import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { clearSession, getAccessToken, getCurrentUser } from '../api/session';
import { deleteServerDraft, listServerDrafts, type ServerDraftDetail } from '../api/drafts';
import {
  deleteDraft,
  getDrafts,
  getStorageQuotaStatus,
  retryFailedDraft,
  saveDraft,
  type StorageQuotaStatus,
} from '../features/draftStore';
import { useNetworkStatus } from '../hooks/useNetworkStatus';
import { useResizableSidebar } from '../hooks/useResizableSidebar';
import { useSyncStatus } from '../hooks/useSyncStatus';
import { syncPendingDrafts, type SyncStateSnapshot } from '../services/syncManager';
import { Brand } from '../component/technicainComponent/Brand';
import { Icon } from '../component/technicainComponent/Icons';
import { buildPipelineSnapshot, isInFlightStatus } from '../features/pipelineStatus';
import { CapturePage } from './TechnicianPage/CapturePage';
import { DraftsPage } from './TechnicianPage/DraftsPage';
import { SearchPage } from './TechnicianPage/SearchPage';
import { ProfilePage } from './TechnicianPage/ProfilePage';
import {
  extractStorageErrorMessage,
  formatBytes,
  normalizeSyncStatusLabel,
  scopeDraftsToUser,
  type DisplayDraft,
  type Draft,
  type Page,
} from './TechnicianPage/helpers';

function Status({ online }: { online: boolean }) {
  return (
    <span className={`network-status ${online ? 'online' : 'offline'}`} role="status">
      <Icon name="wifi" />
      <i />
      {online ? 'Online' : 'Offline'}
    </span>
  );
}

function formatHeaderSyncLabel(online: boolean, syncState: SyncStateSnapshot, pendingCount: number): string {
  if (!online || syncState.phase === 'paused_offline') return 'Sync paused (offline)';
  if (syncState.phase === 'paused_auth') return 'Sign in to sync';
  if (syncState.isSyncing) return 'Syncing…';
  if (syncState.phase === 'backoff') return pendingCount > 0 ? `Retry queued (${pendingCount})` : 'Retry queued';
  if (pendingCount > 0) return `Pending (${pendingCount})`;
  if (syncState.lastSyncAt) return 'Synced';
  return 'Synced';
}

function getServiceWorkerLabel(): string {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return 'SW Unavailable';
  if (navigator.serviceWorker.controller) return 'SW Active';
  return import.meta.env.PROD ? 'SW Registering' : 'SW Dev Mode';
}

function Sidebar({
  page,
  online,
  draftsCount,
  pendingCount,
  syncState,
  quotaStatus,
  onSyncNow,
  navigate,
}: {
  page: Page;
  online: boolean;
  draftsCount: number;
  pendingCount: number;
  syncState: SyncStateSnapshot;
  quotaStatus: StorageQuotaStatus | null;
  onSyncNow: () => void;
  navigate: (page: Page) => void;
}) {
  const navigateToRoute = useNavigate();
  const currentUser = getCurrentUser();
  const logout = () => {
    clearSession();
    navigateToRoute('/', { replace: true });
  };
  const syncLabel = formatHeaderSyncLabel(online, syncState, pendingCount);
  const swLabel = getServiceWorkerLabel();
  const usageLabel = formatBytes(quotaStatus?.usageBytes ?? 0);
  const quotaLabel =
    quotaStatus && quotaStatus.quotaBytes > 0 ? formatBytes(quotaStatus.quotaBytes) : '100 MB';

  const links: { id: Page; label: string; icon: 'mic' | 'file' | 'search' | 'user' }[] = [
    { id: 'capture', label: 'Capture Note', icon: 'mic' },
    { id: 'drafts', label: 'Saved Drafts', icon: 'file' },
    { id: 'search', label: 'Search Cases', icon: 'search' },
    { id: 'profile', label: 'Profile', icon: 'user' },
  ];

  return (
    <aside className="sidebar" aria-label="Technician navigation">
      <div className="sidebar-brand">
        <Link to="/" style={{ textDecoration: 'none', color: 'inherit' }} title="Back to Landing Page">
          <Brand />
        </Link>
        <div className="plant-pill">
          <Icon name="gear" />
          <span>LNCT Plant 04 · Shift B</span>
        </div>
      </div>

      <nav className="sidebar-nav" aria-label="Main navigation">
        {links.map((link) => (
          <button
            key={link.id}
            type="button"
            className={page === link.id ? 'sidebar-link active' : 'sidebar-link'}
            onClick={() => navigate(link.id)}
          >
            <Icon name={link.icon} />
            <span>{link.label}</span>
            {link.id === 'drafts' && draftsCount > 0 && (
              <span className="nav-badge">{pendingCount > 0 ? `${pendingCount}/${draftsCount}` : draftsCount}</span>
            )}
          </button>
        ))}
      </nav>

      <div className="sidebar-telemetry">
        <div className="telemetry-row">
          <Status online={online} />
          <button
            type="button"
            className="telemetry-sync-btn"
            onClick={onSyncNow}
            disabled={!online || syncState.isSyncing}
            aria-label="Sync pending drafts"
            title={online ? 'Sync pending drafts now' : 'Offline — sync paused'}
          >
            <Icon name="refresh" />
            <span>{syncLabel}</span>
          </button>
        </div>

        <div className="telemetry-meta">
          <span>IndexedDB: {usageLabel} / {quotaLabel}</span>
          <span>Offline shell: {swLabel}</span>
        </div>

        <div className="sidebar-user">
          <div className="sidebar-user-info">
            <strong>{currentUser?.name ?? 'Technician'}</strong>
            <span>{currentUser?.email ?? 'Field session'}</span>
          </div>
          {currentUser && (
            <button type="button" className="logout-btn" onClick={logout}>
              Sign Out
            </button>
          )}
        </div>
      </div>
    </aside>
  );
}

export const TechnicianPage: React.FC = () => {
  const online = useNetworkStatus();
  const { syncState, triggerSync } = useSyncStatus();
  const { resizing, shellStyle, resizerProps } = useResizableSidebar();
  const currentUserId = getCurrentUser()?.id;
  const [page, setPage] = useState<Page>('capture');
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [serverDrafts, setServerDrafts] = useState<ServerDraftDetail[]>([]);
  const [loadingServer, setLoadingServer] = useState(false);
  const [quotaStatus, setQuotaStatus] = useState<StorageQuotaStatus | null>(null);
  const [storageReady, setStorageReady] = useState(false);
  const [notice, setNotice] = useState('');
  const [storageError, setStorageError] = useState<string | null>(null);

  const refreshQuotaStatus = useCallback(async () => {
    try {
      setQuotaStatus(await getStorageQuotaStatus());
    } catch {
      // Ignore storage quota unavailability
    }
  }, []);

  const loadScopedDrafts = useCallback(async (): Promise<Draft[]> => {
    return scopeDraftsToUser(await getDrafts(), currentUserId);
  }, [currentUserId]);

  const refreshServerDrafts = useCallback(async (silent = false) => {
    if (!navigator.onLine || !getAccessToken()) return;
    if (!silent) setLoadingServer(true);
    try {
      const res = await listServerDrafts({ limit: 50, offset: 0 });
      setServerDrafts(res.items);
    } catch {
      // Ignore background fetch failures while offline or expired
    } finally {
      if (!silent) setLoadingServer(false);
    }
  }, []);

  const recover = async () => {
    try {
      setDrafts(await loadScopedDrafts());
      setStorageError(null);
      setStorageReady(true);
      await Promise.all([refreshQuotaStatus(), refreshServerDrafts()]);
      setNotice('Offline and server drafts refreshed.');
      setTimeout(() => setNotice(''), 2500);
    } catch (error) {
      setStorageError(extractStorageErrorMessage(error, 'Local draft storage is unavailable in this browser.'));
      setStorageReady(true);
    }
  };

  useEffect(() => {
    let active = true;
    Promise.all([loadScopedDrafts(), getStorageQuotaStatus()])
      .then(([saved, quota]) => {
        if (!active) return;
        setDrafts(saved);
        setQuotaStatus(quota);
        setStorageError(null);
      })
      .catch((error) => {
        if (active) setStorageError(extractStorageErrorMessage(error, 'Local draft storage is unavailable in this browser.'));
      })
      .finally(() => {
        if (active) setStorageReady(true);
      });
    void Promise.resolve().then(() => (active ? refreshServerDrafts() : undefined));
    return () => {
      active = false;
    };
  }, [loadScopedDrafts, refreshServerDrafts]);

  useEffect(() => {
    if (page === 'drafts' && online && getAccessToken()) {
      void Promise.resolve().then(() => refreshServerDrafts());
    }
  }, [page, online, refreshServerDrafts]);

  const hasInFlightRecording = serverDrafts.some((s) => isInFlightStatus(s.recording?.processing_status));
  useEffect(() => {
    if (page !== 'drafts' || !online || !hasInFlightRecording) return;
    const timer = window.setInterval(() => void refreshServerDrafts(true), 5000);
    return () => window.clearInterval(timer);
  }, [page, online, hasInFlightRecording, refreshServerDrafts]);

  useEffect(() => {
    if (syncState.revision === 0) return;
    let active = true;
    void loadScopedDrafts()
      .then((saved) => {
        if (!active) return;
        setDrafts(saved);
        return Promise.all([refreshQuotaStatus(), refreshServerDrafts()]);
      })
      .catch(() => {
        // Ignore background refresh failures
      });
    return () => {
      active = false;
    };
  }, [syncState.revision, loadScopedDrafts, refreshQuotaStatus, refreshServerDrafts]);

  const mergedDrafts = useMemo<DisplayDraft[]>(() => {
    const serverByClientId = new Map(serverDrafts.map((s) => [s.client_draft_id, s]));
    const seenClientIds = new Set<string>();

    const combined: DisplayDraft[] = drafts.map((local) => {
      seenClientIds.add(local.id);
      const match = serverByClientId.get(local.id);
      if (!match) return local;
      return {
        ...local,
        serverDraftId: local.serverDraftId ?? match.id,
        serverRecordingId: local.serverRecordingId ?? match.recording_id ?? undefined,
        serverStatus: match.status,
        recordingStatus: match.recording?.processing_status,
        pipeline: buildPipelineSnapshot(match),
        transcriptionText: match.transcription?.transcript ?? null,
        reviewComment: match.review_comment,
        serverAttachments: match.attachments,
      };
    });

    for (const s of serverDrafts) {
      if (seenClientIds.has(s.client_draft_id)) continue;
      combined.push({
        id: s.client_draft_id,
        date: s.recorded_at ?? s.created_at,
        recordedAt: s.recorded_at ?? s.created_at,
        createdAt: Date.parse(s.client_created_at ?? s.created_at),
        updatedAt: Date.parse(s.client_updated_at ?? s.updated_at),
        observation: s.observation,
        equipment: s.equipment,
        subsystem: s.subsystem,
        symptom: s.symptom,
        cause: s.probable_cause,
        action: s.action_taken,
        parts: s.parts_used,
        safety: s.safety_notes,
        mode: s.capture_mode === 'voice' ? 'Voice' : 'Text',
        duration: s.duration_ms ?? 0,
        durationMs: s.duration_ms ?? 0,
        audioSizeBytes: s.recording?.size_bytes,
        audioMimeType: s.recording?.mime_type,
        attachments: [],
        syncStatus: 'completed',
        userId: s.created_by,
        serverDraftId: s.id,
        serverRecordingId: s.recording_id ?? undefined,
        isServerOnly: true,
        serverStatus: s.status,
        recordingStatus: s.recording?.processing_status,
        pipeline: buildPipelineSnapshot(s),
        transcriptionText: s.transcription?.transcript ?? null,
        reviewComment: s.review_comment,
        serverAttachments: s.attachments,
      });
    }

    return combined.sort((a, b) => (b.createdAt ?? 0) - (a.createdAt ?? 0));
  }, [drafts, serverDrafts]);

  const save = async (draft: Draft) => {
    try {
      await saveDraft(draft);
      setStorageError(null);
      try {
        setDrafts(await loadScopedDrafts());
      } catch {
        setDrafts((current) => [draft, ...current.filter((item) => item.id !== draft.id)]);
      }
      await refreshQuotaStatus();
      if (navigator.onLine) void syncPendingDrafts();
    } catch (error) {
      setStorageError(extractStorageErrorMessage(error, 'Could not save this draft. Check available device storage and try again.'));
      throw error;
    }
  };

  const retry = async (id: string) => {
    try {
      await retryFailedDraft(id);
      setStorageError(null);
      setDrafts(await loadScopedDrafts());
      if (navigator.onLine) void syncPendingDrafts({ manual: true });
    } catch (error) {
      setStorageError(extractStorageErrorMessage(error, 'Could not reset this draft for retry.'));
    }
  };

  const remove = async (draft: DisplayDraft) => {
    try {
      if (!draft.isServerOnly) {
        await deleteDraft(draft.id);
        setDrafts((current) => current.filter((item) => item.id !== draft.id));
      }
      if (draft.serverDraftId && navigator.onLine && getAccessToken()) {
        try {
          await deleteServerDraft(draft.serverDraftId);
          setServerDrafts((current) => current.filter((item) => item.id !== draft.serverDraftId));
        } catch (err) {
          if (err instanceof Error && !err.message.includes('404')) {
            setStorageError(err.message);
            return;
          }
        }
      }
      setStorageError(null);
      await refreshQuotaStatus();
    } catch (error) {
      setStorageError(extractStorageErrorMessage(error, 'Could not delete this draft.'));
    }
  };

  const pendingCount = useMemo(
    () =>
      drafts.filter((draft) => {
        const status = normalizeSyncStatusLabel(draft.syncStatus);
        return status === 'pending' || status === 'uploading';
      }).length,
    [drafts],
  );

  const title = {
    capture: 'Capture Note',
    drafts: 'Saved Drafts',
    search: 'Search Cases',
    profile: 'Profile',
  }[page];

  return (
    <div className="workshop-page" style={shellStyle}>
      <Sidebar
        page={page}
        online={online}
        draftsCount={mergedDrafts.length}
        pendingCount={pendingCount}
        syncState={syncState}
        quotaStatus={quotaStatus}
        onSyncNow={() => void triggerSync()}
        navigate={setPage}
      />
      <div className={`sidebar-resizer${resizing ? ' resizing' : ''}`} {...resizerProps} />

      <div className="main-shell">
        <div className="mobile-page-label">
          <span>{title}</span>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <Status online={online} />
            <span style={{ fontSize: '10px', color: '#D6CEC5', fontWeight: 600 }}>
              {formatHeaderSyncLabel(online, syncState, pendingCount)}
            </span>
          </div>
        </div>

        <div className="breadcrumb-bar">
          <span>
            Operational Sense / Technician / <strong>{title}</strong>
          </span>
          <span>LNCT Plant 04 · Shift B</span>
        </div>

        <main className="workspace">
          {notice && <p className="success-message" role="status">{notice}</p>}
          {!storageReady && <p className="storage-hint">Restoring saved drafts…</p>}

          {page === 'capture' && (
            <CapturePage
              onSave={save}
              onBackToDashboard={(msg) => {
                setPage('drafts');
                if (msg) {
                  setNotice(msg);
                  setTimeout(() => setNotice(''), 3500);
                }
                void refreshServerDrafts(true);
              }}
              storageError={storageError}
              onDismissStorageError={() => setStorageError(null)}
            />
          )}
          {page === 'drafts' && (
            <DraftsPage
              drafts={mergedDrafts}
              online={online}
              loadingServer={loadingServer}
              quotaStatus={quotaStatus}
              storageError={storageError}
              onDismissStorageError={() => setStorageError(null)}
              onRemove={(draft) => void remove(draft)}
              onRetry={(id) => void retry(id)}
              onRefreshServer={() => void refreshServerDrafts(true)}
              onRecover={() => void recover()}
              onNavigateToCapture={() => setPage('capture')}
            />
          )}
          {page === 'search' && <SearchPage online={online} />}
          {page === 'profile' && <ProfilePage online={online} />}
        </main>
      </div>

      <nav className="mobile-nav" aria-label="Technician navigation">
        {(['capture', 'drafts', 'search', 'profile'] as Page[]).map((item) => (
          <button key={item} type="button" className={page === item ? 'active' : ''} onClick={() => setPage(item)}>
            <Icon name={item === 'capture' ? 'mic' : item === 'drafts' ? 'file' : item === 'search' ? 'search' : 'user'} />
            <span>
              {item === 'search'
                ? 'Search'
                : item === 'drafts' && mergedDrafts.length > 0
                  ? `Drafts (${mergedDrafts.length})`
                  : item === 'capture'
                    ? 'Capture'
                    : 'Profile'}
            </span>
          </button>
        ))}
      </nav>
    </div>
  );
};

export default TechnicianPage;
