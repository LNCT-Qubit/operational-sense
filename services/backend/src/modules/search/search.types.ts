export type EvidenceStrength = 'Strong' | 'Moderate' | 'Limited' | 'No evidence';
export type SearchMode = 'hybrid' | 'keyword_baseline';

export const SIMILARITY_DISCLAIMER =
  'Similarity ≠ Diagnosis. These verified historical cases resemble your observation on available signals. Perform physical checks to confirm.';

export interface RetrievalSearchRequest {
  organization_id: string;
  equipment_class_id: string | null;
  subsystem_id: number | null;
  query: string;
  top_k: number;
  include_relaxed: boolean;
}

export interface RetrievalHit {
  case_id: string;
  similarity_score?: number;
  rank?: number;
  relaxed?: boolean;
}

export interface RetrievalSearchResponse {
  matches: RetrievalHit[];
  relaxed?: boolean;
}

export interface RetrievalEmbedRequest {
  organizationId: string;
  caseId: string;
}

export interface RetrievalNextCheckRequest {
  organization_id: string;
  case_id: string;
  equipment_class_id: string;
  subsystem_id: number | null;
  symptom: string;
  prior_steps: Array<{ step_order: number; tier: number; recommended_check: string; technician_result: string }>;
  candidate_checks: Array<{
    step_id: number;
    step_number: number;
    tier: number;
    check_measurement: string;
    expected_observation: string | null;
    safety_warning: string | null;
    supervisor_approval_required: boolean;
  }>;
}

export interface RetrievalNextCheckResponse {
  recommended_step_id?: number;
  check_title?: string;
  procedure?: string;
  tier?: 1 | 2 | 3;
  safety_warning?: string | null;
  cited_case_ids?: string[];
  differentiates_between?: string[];
}

export interface SearchSimilarInput {
  case_id: string | null;
  equipment_class_id: string;
  subsystem_id: number | null;
  symptom: string;
  operating_condition: string | null;
  observation: string | null;
  measurements: Record<string, unknown> | null;
  top_k: number;
  mode: SearchMode;
}

export interface SearchCasesQuery {
  q: string;
  equipment_class_id: string | null;
  subsystem_id: number | null;
  mode: SearchMode;
  limit: number;
}

export interface SearchCaseRecord {
  case_id: string;
  case_reference: string;
  case_title: string | null;
  equipment_class_id: string;
  subsystem_id: number | null;
  subsystem_name: string | null;
  model_designation?: string | null;
  component_name: string | null;
  symptom_text: string;
  operating_status: string | null;
  primary_suspected_cause: string | null;
  confirmed_cause: string | null;
  corrective_action_text: string | null;
  required_spares_text: string | null;
  observed_outcome: string | null;
  confirmed_count: number;
  rejected_count: number;
  collision_cluster_id: string | null;
  source_reliability: string | null;
  updated_at: string;
  rank?: number;
}

export interface SearchMatchItem extends SearchCaseRecord {
  evidence_strength: EvidenceStrength;
  match_rank: number;
  stage1_match: 'strict' | 'relaxed';
}

export interface SearchResponse {
  disclaimer: string;
  no_evidence: boolean;
  evidence_strength: EvidenceStrength;
  collision_detected: boolean;
  stage1_filter_applied: {
    equipment_class_id: string | null;
    subsystem_id: number | null;
    relaxed: boolean;
  };
  mode_used: SearchMode;
  fallback_used: boolean;
  matches: SearchMatchItem[];
}

export interface SearchStore {
  findVerifiedCasesByIds(
    organizationId: string,
    caseIds: string[],
    filter: { equipmentClassId: string | null; subsystemId: number | null },
  ): Promise<SearchCaseRecord[]>;

  searchVerifiedFts(
    organizationId: string,
    filter: {
      equipmentClassId: string | null;
      subsystemId: number | null;
      query: string;
      limit: number;
    },
  ): Promise<SearchCaseRecord[]>;

  logRetrievalAudit(
    organizationId: string,
    actorId: string,
    caseId: string,
    details: Record<string, unknown>,
  ): Promise<void>;
}
