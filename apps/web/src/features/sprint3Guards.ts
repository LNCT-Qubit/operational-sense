import type { VerificationChecklist } from '../api/drafts';
import type { NextCheckProposal } from '../api/search';
import type { EvidenceStrength } from '../data/equipmentTaxonomy';

export const SIMILARITY_BANNER_TEXT =
  'Similarity ≠ Diagnosis. These verified historical cases resemble your observation on available signals. Review past evidence and verified outcomes before proceeding.';

export const DIAGNOSIS_UNCONFIRMED_BANNER =
  'Diagnosis is not confirmed — perform one check at a time. Human decision and inspection required.';

export const CHECKLIST_GATES: [keyof VerificationChecklist, string][] = [
  ['audio_transcript_reviewed', 'I have reviewed the original audio / Hinglish transcript and checked any unclear terms.'],
  ['outcome_validated', 'I have validated the recorded root cause, repair action, and outcome.'],
  ['safety_tier_checked', 'I have verified the ISO 14224 taxonomy and Tier 1/2/3 safety compliance.'],
];

export function evidenceBadgeClass(strength: EvidenceStrength): string {
  if (strength === 'Strong') return 'evidence-pill strong';
  if (strength === 'Moderate') return 'evidence-pill moderate';
  if (strength === 'Limited') return 'evidence-pill limited';
  return 'evidence-pill none';
}

export function isTier3Blocked(
  proposal: Pick<NextCheckProposal, 'tier' | 'requires_supervisor_approval'> | null,
): boolean {
  if (!proposal) return false;
  return proposal.tier === 3 || proposal.requires_supervisor_approval;
}

export function validateResolutionForm(cause: string, action: string): string | null {
  if (cause.trim().length < 5) return 'Enter a confirmed root cause (at least 5 characters).';
  if (action.trim().length < 5) return 'Enter the repair or corrective action taken (at least 5 characters).';
  return null;
}

export function isChecklistComplete(checklist: VerificationChecklist): boolean {
  return (
    checklist.audio_transcript_reviewed === true &&
    checklist.outcome_validated === true &&
    checklist.safety_tier_checked === true
  );
}

export function canRejectWithComment(comment: string): boolean {
  return comment.trim().length >= 10;
}
