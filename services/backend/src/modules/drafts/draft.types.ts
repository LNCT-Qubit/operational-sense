import type { Role } from '../../middleware/auth';
import type { CaseStatus, DecisionEvidenceRef, RiskTier } from '../cases/case.types';

export type CaptureMode = 'voice' | 'text';
export type DraftStatus = 'DRAFT' | 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED';
export type DraftDecision = 'APPROVED' | 'REJECTED';
export type AttachmentMediaType = 'photo' | 'video' | 'audio' | 'other';
export type ObservedOutcome = 'RESOLVED' | 'PARTIALLY_RESOLVED' | 'NOT_RESOLVED';

export interface VerificationChecklist {
  audio_transcript_reviewed: boolean;
  outcome_validated: boolean;
  safety_tier_checked: boolean;
}

export interface RefinedDraftFields {
  equipment?: string;
  subsystem?: string;
  symptom?: string;
  observation?: string;
  probable_cause?: string;
  action_taken?: string;
  parts_used?: string;
  observed_outcome?: ObservedOutcome;
}

export interface DecideDraftInput {
  decision: DraftDecision;
  comment: string | null;
  verification_checklist?: VerificationChecklist;
  review_duration_ms?: number;
  refined_fields?: RefinedDraftFields;
  /** Optional explicit evidence refs (`{ kind, id }` or `media_`/`att_`/`rec_` prefixed strings). */
  evidence?: DecisionEvidenceRef[];
  /** Optional risk tier when promoting an unlinked draft (defaults to TIER_1; TIER_3 requires 2 distinct approvals). */
  risk_tier?: RiskTier;
}

export interface DecideDraftRepoResult {
  detail: TechnicianDraftDetail;
  promotedCaseId: string | null;
  nextPendingDraftId: string | null;
  caseStatus?: CaseStatus | null;
  approvalCount?: number | null;
  requiredApprovals?: number | null;
  reviewCycle?: number | null;
  pendingSecondApproval?: boolean;
}

export interface DecideDraftResult {
  draft: TechnicianDraftDetail;
  indexed_for_retrieval: boolean;
  next_pending_draft_id: string | null;
  case_status: CaseStatus | null;
  approval_count: number | null;
  required_approvals: number | null;
  review_cycle: number | null;
  pending_second_approval: boolean;
}

export interface TechnicianDraftRow {
  draft_id: string;
  organization_id: string;
  client_draft_id: string;
  created_by: string;
  recording_id: string | null;
  extraction_draft_id: string | null;
  case_id: string | null;
  capture_mode: CaptureMode;
  equipment: string;
  subsystem: string;
  symptom: string;
  observation: string;
  probable_cause: string;
  action_taken: string;
  parts_used: string;
  safety_notes: string;
  duration_ms: number | null;
  recorded_at: string | null;
  client_created_at: string | null;
  client_updated_at: string | null;
  status: DraftStatus;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_comment: string | null;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DraftAttachmentRow {
  attachment_id: string;
  organization_id: string;
  draft_id: string;
  client_attachment_key: string;
  media_type: AttachmentMediaType;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  storage_uri: string;
  uploaded_by: string;
  deleted_at: string | null;
  created_at: string;
}

export interface DraftAttachmentMeta {
  attachment_id: string;
  client_attachment_key: string;
  media_type: AttachmentMediaType;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  created_at: string;
}

export interface LinkedRecordingInfo {
  id: string;
  processing_status: string;
  mime_type: string;
  size_bytes: number;
  duration_ms: number | null;
  failure_code: string | null;
  failure_message: string | null;
}

export interface LinkedTranscriptionInfo {
  id: string;
  status: string;
  transcript: string | null;
  detected_language: string | null;
  error_code: string | null;
}

export interface LinkedExtractionInfo {
  id: string;
  status: string;
  missing_fields: string[];
  extraction: Record<string, unknown>;
}

export interface SubmittedByInfo {
  id: string;
  name: string;
  email: string;
  role: string;
}

export interface TechnicianDraftDetail {
  draft: TechnicianDraftRow;
  submitted_by?: SubmittedByInfo | null;
  recording: LinkedRecordingInfo | null;
  transcription: LinkedTranscriptionInfo | null;
  extraction_draft: LinkedExtractionInfo | null;
  attachments: DraftAttachmentMeta[];
}

export interface UpsertDraftInput {
  clientDraftId: string;
  recordingId: string | null;
  extractionDraftId: string | null;
  caseId: string | null;
  captureMode: CaptureMode;
  equipment: string;
  subsystem: string;
  symptom: string;
  observation: string;
  probableCause: string;
  actionTaken: string;
  partsUsed: string;
  safetyNotes: string;
  durationMs: number | null;
  recordedAt: string | null;
  clientCreatedAt: string | null;
  clientUpdatedAt: string | null;
  status: 'DRAFT' | 'PENDING_REVIEW';
}

export interface PatchDraftInput {
  recordingId?: string | null;
  extractionDraftId?: string | null;
  caseId?: string | null;
  captureMode?: CaptureMode;
  equipment?: string;
  subsystem?: string;
  symptom?: string;
  observation?: string;
  probableCause?: string;
  actionTaken?: string;
  partsUsed?: string;
  safetyNotes?: string;
  durationMs?: number | null;
  recordedAt?: string | null;
  clientUpdatedAt?: string | null;
  status?: 'DRAFT' | 'PENDING_REVIEW';
}

export interface DraftListFilter {
  limit: number;
  offset: number;
  status?: DraftStatus;
  mode?: CaptureMode;
  q?: string;
  createdBy?: string;
}

export interface NewDraftAttachment {
  attachmentId: string;
  clientAttachmentKey: string;
  mediaType: AttachmentMediaType;
  fileName: string;
  mimeType: string;
  sizeBytes: number;
  sha256: string;
  storageUri: string;
}

export interface DraftSyncStore {
  upsertDraft(
    organizationId: string,
    actorId: string,
    role: Role,
    input: UpsertDraftInput,
  ): Promise<{ detail: TechnicianDraftDetail; created: boolean }>;

  listDrafts(
    organizationId: string,
    filter: DraftListFilter,
  ): Promise<{ items: TechnicianDraftDetail[]; total: number }>;

  getDraft(
    organizationId: string,
    draftId: string,
    createdByFilter?: string,
  ): Promise<TechnicianDraftDetail | null>;

  patchDraft(
    organizationId: string,
    actorId: string,
    role: Role,
    draftId: string,
    patch: PatchDraftInput,
  ): Promise<TechnicianDraftDetail>;

  decideDraft(
    organizationId: string,
    reviewerId: string,
    draftId: string,
    input: DecideDraftInput,
    reviewerRole?: 'SUPERVISOR' | 'RELIABILITY_ENGINEER' | 'ADMIN',
  ): Promise<DecideDraftRepoResult>;

  softDeleteDraft(
    organizationId: string,
    actorId: string,
    role: Role,
    draftId: string,
  ): Promise<boolean>;

  ensureDraftForAttachmentUpload(
    organizationId: string,
    actorId: string,
    role: Role,
    draftId: string,
  ): Promise<void>;

  insertAttachmentIfAbsent(
    organizationId: string,
    actorId: string,
    role: Role,
    draftId: string,
    input: NewDraftAttachment,
  ): Promise<{ attachment: DraftAttachmentRow; created: boolean }>;

  getAttachment(
    organizationId: string,
    draftId: string,
    attachmentId: string,
    createdByFilter?: string,
  ): Promise<DraftAttachmentRow | null>;

  softDeleteAttachment(
    organizationId: string,
    actorId: string,
    role: Role,
    draftId: string,
    attachmentId: string,
  ): Promise<boolean>;
}
