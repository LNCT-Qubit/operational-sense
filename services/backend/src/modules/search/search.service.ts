import type { Logger } from '../../http/logger';
import type { AuthContext } from '../../middleware/auth';
import type { RetrievalClient } from './retrieval.client';
import {
  SIMILARITY_DISCLAIMER,
  type EvidenceStrength,
  type SearchCaseRecord,
  type SearchCasesQuery,
  type SearchMatchItem,
  type SearchMode,
  type SearchResponse,
  type SearchSimilarInput,
  type SearchStore,
} from './search.types';

const STRENGTH_RANK: Record<EvidenceStrength, number> = {
  Strong: 3,
  Moderate: 2,
  Limited: 1,
  'No evidence': 0,
};

export function computeEvidenceStrength(confirmedCount: number, rejectedCount: number): EvidenceStrength {
  const total = confirmedCount + rejectedCount;
  const ratio = total > 0 ? confirmedCount / total : 0;
  if (confirmedCount >= 15 && ratio >= 0.8) return 'Strong';
  if (confirmedCount >= 7 && ratio >= 0.7) return 'Moderate';
  if (confirmedCount >= 1) return 'Limited';
  return 'No evidence';
}

export function detectCollision(matches: readonly SearchCaseRecord[]): boolean {
  if (matches.length < 2) return false;
  const causes = new Set<string>();
  const clusterCounts = new Map<string, number>();

  for (const m of matches) {
    const cause = (m.confirmed_cause || m.primary_suspected_cause || '').trim().toLowerCase();
    if (cause) causes.add(cause);
    if (m.collision_cluster_id) {
      clusterCounts.set(m.collision_cluster_id, (clusterCounts.get(m.collision_cluster_id) ?? 0) + 1);
    }
  }
  return causes.size >= 2 || Array.from(clusterCounts.values()).some((n) => n >= 2);
}

function overallStrength(matches: readonly SearchMatchItem[]): EvidenceStrength {
  let best: EvidenceStrength = 'No evidence';
  for (const m of matches) {
    if (STRENGTH_RANK[m.evidence_strength] > STRENGTH_RANK[best]) {
      best = m.evidence_strength;
    }
  }
  return best;
}

export class SearchService {
  constructor(
    private readonly store: SearchStore,
    private readonly retrieval: RetrievalClient | null,
    private readonly logger: Logger,
  ) {}

  async searchSimilar(ctx: AuthContext, input: SearchSimilarInput): Promise<SearchResponse> {
    const measurementText = input.measurements
      ? Object.entries(input.measurements)
          .map(([k, v]) => `${k} ${v}`)
          .join(' ')
      : '';
    const query = [input.symptom, input.operating_condition, input.observation, measurementText]
      .filter((s): s is string => Boolean(s && s.trim()))
      .join(' ');

    const response = await this.executeSearch(ctx.organizationId, {
      equipmentClassId: input.equipment_class_id,
      subsystemId: input.subsystem_id,
      query,
      topK: input.top_k,
      mode: input.mode,
    });

    if (input.case_id) {
      await this.store.logRetrievalAudit(ctx.organizationId, ctx.userId, input.case_id, {
        equipment_class_id: input.equipment_class_id,
        subsystem_id: input.subsystem_id,
        mode_used: response.mode_used,
        fallback_used: response.fallback_used,
        match_count: response.matches.length,
        matched_case_ids: response.matches.map((m) => m.case_id),
        evidence_strength: response.evidence_strength,
        collision_detected: response.collision_detected,
      });
    }

    return response;
  }

  searchCases(ctx: AuthContext, q: SearchCasesQuery): Promise<SearchResponse> {
    return this.executeSearch(ctx.organizationId, {
      equipmentClassId: q.equipment_class_id,
      subsystemId: q.subsystem_id,
      query: q.q,
      topK: q.limit,
      mode: q.mode,
    });
  }

  private async executeSearch(
    organizationId: string,
    params: {
      equipmentClassId: string | null;
      subsystemId: number | null;
      query: string;
      topK: number;
      mode: SearchMode;
    },
  ): Promise<SearchResponse> {
    let fallbackUsed = false;
    let relaxed = false;
    let records: SearchCaseRecord[] = [];

    if (params.mode === 'hybrid' && this.retrieval) {
      try {
        const res = await this.retrieval.searchSimilar({
          organization_id: organizationId,
          equipment_class_id: params.equipmentClassId,
          subsystem_id: params.subsystemId,
          query: params.query,
          top_k: params.topK,
          include_relaxed: params.subsystemId !== null,
        });

        const orderedIds = res.matches.map((h) => h.case_id);
        if (orderedIds.length > 0) {
          let verified = await this.store.findVerifiedCasesByIds(organizationId, orderedIds, {
            equipmentClassId: params.equipmentClassId,
            subsystemId: params.subsystemId,
          });
          if (verified.length === 0 && params.subsystemId !== null) {
            verified = await this.store.findVerifiedCasesByIds(organizationId, orderedIds, {
              equipmentClassId: params.equipmentClassId,
              subsystemId: null,
            });
            if (verified.length > 0) relaxed = true;
          }
          const byId = new Map(verified.map((v) => [v.case_id.toLowerCase(), v]));
          records = orderedIds.map((id) => byId.get(id.toLowerCase())).filter((v): v is SearchCaseRecord => Boolean(v));
        }
        if (res.relaxed) relaxed = true;
      } catch (err) {
        fallbackUsed = true;
        this.logger.warn('retrieval service unavailable, falling back to PostgreSQL FTS', {
          reason: err instanceof Error ? err.message : 'unknown error',
        });
        const fts = await this.runFtsWithStage1(organizationId, params);
        records = fts.records;
        relaxed = fts.relaxed;
      }
    } else {
      if (params.mode === 'hybrid' && !this.retrieval) fallbackUsed = true;
      const fts = await this.runFtsWithStage1(organizationId, params);
      records = fts.records;
      relaxed = fts.relaxed;
    }

    const matches: SearchMatchItem[] = records.slice(0, params.topK).map((r, idx) => ({
      ...r,
      evidence_strength: computeEvidenceStrength(r.confirmed_count, r.rejected_count),
      match_rank: idx + 1,
      stage1_match: relaxed ? 'relaxed' : 'strict',
    }));

    return {
      disclaimer: SIMILARITY_DISCLAIMER,
      no_evidence: matches.length === 0,
      evidence_strength: overallStrength(matches),
      collision_detected: detectCollision(matches),
      stage1_filter_applied: {
        equipment_class_id: params.equipmentClassId,
        subsystem_id: params.subsystemId,
        relaxed,
      },
      mode_used: params.mode,
      fallback_used: fallbackUsed,
      matches,
    };
  }

  private async runFtsWithStage1(
    organizationId: string,
    params: {
      equipmentClassId: string | null;
      subsystemId: number | null;
      query: string;
      topK: number;
    },
  ): Promise<{ records: SearchCaseRecord[]; relaxed: boolean }> {
    const strict = await this.store.searchVerifiedFts(organizationId, {
      equipmentClassId: params.equipmentClassId,
      subsystemId: params.subsystemId,
      query: params.query,
      limit: params.topK,
    });
    if (strict.length > 0 || params.subsystemId === null) {
      return { records: strict, relaxed: false };
    }
    const relaxed = await this.store.searchVerifiedFts(organizationId, {
      equipmentClassId: params.equipmentClassId,
      subsystemId: null,
      query: params.query,
      limit: params.topK,
    });
    return { records: relaxed, relaxed: relaxed.length > 0 };
  }
}
