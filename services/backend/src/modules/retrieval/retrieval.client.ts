import { ApiError } from '../../http/errors';

export interface Candidate {
  case_id: string; case_reference: string; equipment_class_id: string; subsystem_id: number | null;
  model_designation: string | null; symptom_text: string; similarity: number;
  is_synthetic: boolean; tier3_approval_required: boolean;
}
export interface SearchInput {
  query: string; equipment_class_id?: string | null; subsystem_id?: number | null; model_designation?: string | null;
}
export interface Embedding { model: string; text_version: string; vector: number[] }
const modelFlags = ['SAME', 'DIFFERENT', 'NOT_RECORDED', 'NOT_COMPARED'] as const;
export type ModelFlag = typeof modelFlags[number];
export type Ranked = Candidate & { model_match: ModelFlag };
export interface RankingClient {
  embed(query: string): Promise<Embedding>;
  rank(input: SearchInput, strict: Candidate[], context: Candidate[]): Promise<{ strict: Ranked[]; context: Ranked[] }>;
}
const unavailable = () => new ApiError(503, 'RETRIEVAL_UNAVAILABLE', 'Retrieval is temporarily unavailable. Please retry.');

export class HttpRankingClient implements RankingClient {
  constructor(private readonly config: { baseUrl: string; timeoutMs: number; internalToken: string | null }) {}

  private async post(method: string, body: object) {
    if (!this.config.internalToken) throw unavailable();
    try {
      const res = await fetch(`${this.config.baseUrl}/internal/retrieval/${method}`, {
        method: 'POST', redirect: 'error', signal: AbortSignal.timeout(this.config.timeoutMs),
        headers: { 'Content-Type': 'application/json', 'X-Internal-Token': this.config.internalToken },
        body: JSON.stringify(body),
      });
      if (!res.ok) { await res.body?.cancel(); throw unavailable(); }
      return await res.json();
    } catch { throw unavailable(); }
  }

  async embed(query: string): Promise<Embedding> {
    const r = await this.post('embed', { query });
    if (!r || typeof r.model !== 'string' || !r.model.trim() || /mock|fake|hashing|test-only/i.test(r.model)
      || typeof r.text_version !== 'string' || !r.text_version.trim()
      || !Array.isArray(r.vector) || r.vector.length !== 384 || !r.vector.every(Number.isFinite)
      || Math.abs(Math.hypot(...r.vector) - 1) > 0.001) throw unavailable();
    return { model: r.model, text_version: r.text_version, vector: r.vector };
  }

  async rank(input: SearchInput, strict: Candidate[], context: Candidate[]) {
    const project = ({ case_id, case_reference, similarity, model_designation }: Candidate) =>
      ({ case_id, case_reference, similarity, model_designation });
    const r = await this.post('rank', { strict: strict.map(project), context: context.map(project),
      equipment_present: !!input.equipment_class_id, subsystem_present: input.subsystem_id != null,
      model_designation: input.model_designation ?? null });
    // Only a permutation of the supplied eligible IDs in each lane may leave the API.
    const join = (received: unknown, sent: Candidate[]): Ranked[] => {
      const remaining = new Map(sent.map(c => [c.case_id, c]));
      if (!Array.isArray(received) || received.length !== remaining.size) throw unavailable();
      return received.map(hit => {
        const candidate = remaining.get(hit?.case_id);
        if (!candidate || !modelFlags.includes(hit.model_match)) throw unavailable();
        remaining.delete(candidate.case_id);
        return { ...candidate, model_match: hit.model_match };
      });
    };
    return { strict: join(r?.strict, strict), context: join(r?.context, context) };
  }
}
