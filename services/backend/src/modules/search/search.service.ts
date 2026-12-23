import type { Logger } from '../../http/logger';
import type { AuthContext } from '../../middleware/auth';
import { redactCaseForViewer } from '../cases/case-lifecycle';
import type { RetrievalClient } from './retrieval.client';
import {
  SIMILARITY_DISCLAIMER,
  type EvidenceStrength,
  type RetrievalHit,
  type SearchCaseRecord,
  type SearchCasesQuery,
  type SearchMatchItem,
  type SearchMode,
  type SearchResponse,
  type SearchSimilarInput,
  type SearchStore,
} from './search.types';

type RankedCase = SearchCaseRecord & Pick<SearchMatchItem, 'stage1_match'>;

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

    const response = await this.executeSearch(ctx, {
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
    return this.executeSearch(ctx, {
      equipmentClassId: q.equipment_class_id,
      subsystemId: q.subsystem_id,
      query: q.q,
      topK: q.limit,
      mode: q.mode,
    });
  }

  private async executeSearch(
    ctx: AuthContext,
    params: {
      equipmentClassId: string | null;
      subsystemId: number | null;
      query: string;
      topK: number;
      mode: SearchMode;
    },
  ): Promise<SearchResponse> {
    const { organizationId } = ctx;
    let fallbackUsed = false;
    let records: RankedCase[];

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

        records = await this.loadHybridMatches(organizationId, res.matches, params);
      } catch (err) {
        fallbackUsed = true;
        this.logger.warn('retrieval service unavailable, falling back to PostgreSQL FTS', {
          reason: err instanceof Error ? err.message : 'unknown error',
        });
        records = await this.runFtsWithStage1(organizationId, params);
      }
    } else {
      if (params.mode === 'hybrid' && !this.retrieval) fallbackUsed = true;
      records = await this.runFtsWithStage1(organizationId, params);
    }

    const matches: SearchMatchItem[] = records.slice(0, params.topK).map((r, idx) => ({
      ...r,
      corrective_action_text: redactCaseForViewer({
        case_status: 'VERIFIED',
        corrective_action_text: r.corrective_action_text,
      }, ctx).corrective_action_text,
      evidence_strength: computeEvidenceStrength(r.confirmed_count, r.rejected_count),
      match_rank: idx + 1,
    }));

    return {
      disclaimer: SIMILARITY_DISCLAIMER,
      no_evidence: matches.length === 0,
      evidence_strength: overallStrength(matches),
      collision_detected: detectCollision(matches),
      stage1_filter_applied: {
        equipment_class_id: params.equipmentClassId,
        subsystem_id: params.subsystemId,
        relaxed: matches.some((match) => match.stage1_match === 'relaxed'),
      },
      mode_used: params.mode,
      fallback_used: fallbackUsed,
      matches,
    };
  }

  private async loadHybridMatches(
    organizationId: string,
    hits: RetrievalHit[],
    filter: { equipmentClassId: string | null; subsystemId: number | null },
  ): Promise<RankedCase[]> {
    const strictIds = hits.filter((hit) => hit.relaxed !== true).map((hit) => hit.case_id);
    const strict = strictIds.length
      ? await this.store.findVerifiedCasesByIds(organizationId, strictIds, filter)
      : [];

    // Older retrieval responses can omit per-hit labels. Keep the class-level retry
    // for those hits when the strict lookup finds nothing.
    const retryUnlabeled = strict.length === 0 && filter.subsystemId !== null;
    const relaxedIds = hits
      .filter((hit) => hit.relaxed === true || (retryUnlabeled && hit.relaxed === undefined))
      .map((hit) => hit.case_id);
    const relaxed = relaxedIds.length
      ? await this.store.findVerifiedCasesByIds(organizationId, relaxedIds, { ...filter, subsystemId: null })
      : [];

    const byId = new Map<string, RankedCase>();
    for (const record of relaxed) byId.set(record.case_id.toLowerCase(), { ...record, stage1_match: 'relaxed' });
    for (const record of strict) byId.set(record.case_id.toLowerCase(), { ...record, stage1_match: 'strict' });

    return hits.flatMap((hit) => {
      const record = byId.get(hit.case_id.toLowerCase());
      return record ? [record] : [];
    });
  }

  private async runFtsWithStage1(
    organizationId: string,
    params: {
      equipmentClassId: string | null;
      subsystemId: number | null;
      query: string;
      topK: number;
    },
  ): Promise<RankedCase[]> {
    const strict = await this.store.searchVerifiedFts(organizationId, {
      equipmentClassId: params.equipmentClassId,
      subsystemId: params.subsystemId,
      query: params.query,
      limit: params.topK,
    });
    if (strict.length > 0 || params.subsystemId === null) {
      return strict.map((record) => ({ ...record, stage1_match: 'strict' }));
    }
    const relaxed = await this.store.searchVerifiedFts(organizationId, {
      equipmentClassId: params.equipmentClassId,
      subsystemId: null,
      query: params.query,
      limit: params.topK,
    });
    return relaxed.map((record) => ({ ...record, stage1_match: 'relaxed' }));
  }
}
