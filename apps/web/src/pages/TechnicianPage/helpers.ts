import type { ServerAttachmentMeta, ServerDraftDetail } from '../../api/drafts';
import type { DraftSyncStatus, TechnicianDraft } from '../../features/draftStore';
import { DraftStorageError } from '../../features/draftStore';
import type { PipelineSnapshot } from '../../features/pipelineStatus';

export type Page = 'capture' | 'drafts' | 'search' | 'profile';
export type Draft = TechnicianDraft;

export type DisplayDraft = Draft & {
  isServerOnly?: boolean;
  serverStatus?: ServerDraftDetail['status'];
  recordingStatus?: string;
  pipeline?: PipelineSnapshot | null;
  transcriptionText?: string | null;
  reviewComment?: string | null;
  serverAttachments?: ServerAttachmentMeta[];
};

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function normalizeSyncStatusLabel(status: Draft['syncStatus']): DraftSyncStatus {
  return status === 'local' ? 'pending' : status;
}

export function scopeDraftsToUser(allDrafts: Draft[], userId?: string): Draft[] {
  if (!userId) return allDrafts.filter((d) => !d.userId);
  return allDrafts.filter((d) => !d.userId || d.userId === userId);
}

export function extractStorageErrorMessage(error: unknown, fallback: string): string {
  return error instanceof DraftStorageError ? error.userMessage : fallback;
}
