import { withTenant, type PoolLike, type Queryable } from '../../database/tenant';
import { CitationContext } from './citation-context';
import { badRequest } from '../../http/errors';
import type { AuthContext } from '../../middleware/auth';
import { eligibleCase, modelJoin, readCitation, verificationJoin } from './evidence';
import type { Candidate, Ranked, RankingClient, SearchInput } from './retrieval.client';

async function validateTaxonomy(db: Queryable, equipment: string | null, subsystem: number | null) {
  if (!equipment && subsystem === null) return;
  const { rows } = await db.query(`SELECT EXISTS (SELECT FROM equipment_class WHERE equipment_class_id=$1) AS class_ok,
    EXISTS (SELECT FROM class_subsystem WHERE equipment_class_id=$1 AND subsystem_id=$2) AS pair_ok`, [equipment, subsystem]);
  if (!rows[0].class_ok || (subsystem !== null && !rows[0].pair_ok)) {
    throw badRequest('VALIDATION_ERROR', 'Select a valid class and subsystem.',
      [{ field: rows[0].class_ok ? 'subsystem_id' : 'equipment_class_id', issue: 'Unknown equipment context.' }]);
  }
}

export class RetrievalService {
  constructor(private readonly pool: PoolLike, private readonly ai: RankingClient,
    private readonly citations: CitationContext) {}

  async search(ctx: AuthContext, input: SearchInput) {
    const org = ctx.organizationId;
    const equipment = input.equipment_class_id ?? null, subsystem = input.subsystem_id ?? null;
    await withTenant(this.pool, org, db => validateTaxonomy(db, equipment, subsystem));
    const embedding = await this.ai.embed(input.query);
    // PostgreSQL selects the best three per eligible lane; A2 applies its order to those candidates.
    const candidateSelect = `SELECT c.case_id, c.case_reference, c.equipment_class_id, c.subsystem_id::float8 AS subsystem_id,
        c.symptom_text, c.is_synthetic, m.model_designation, 1-(h.embedding <=> $4::vector) AS similarity,
        EXISTS (SELECT FROM troubleshooting_step s WHERE s.case_id=c.case_id AND
          (s.tier NOT IN (1,2) OR s.supervisor_approval_required)) OR
          nullif(btrim(c.corrective_action_text),'') IS NOT NULL AS tier3_approval_required
      FROM operational_case c JOIN historical_case h ON h.case_id=c.case_id AND h.organization_id=c.organization_id
      ${verificationJoin} ${modelJoin}
      WHERE ${eligibleCase} AND h.status='VERIFIED' AND h.embedding IS NOT NULL
        AND h.equipment_class_id=c.equipment_class_id AND h.subsystem_id IS NOT DISTINCT FROM c.subsystem_id
        AND h.embedding_model=$5 AND h.embedding_dimension=384 AND h.embedding_text_version=$6
        AND (h.embedding <=> $4::vector) BETWEEN 0 AND 2`;
    const topThree = 'ORDER BY similarity DESC, c.case_reference COLLATE "C" LIMIT 3';
    const { rows } = await withTenant(this.pool, org, db => db.query(`
      WITH top_strict AS (
        ${candidateSelect} AND c.equipment_class_id=$2 AND c.subsystem_id=$3 ${topThree}
      ), top_context AS (
        ${candidateSelect} AND (SELECT count(*) FROM top_strict)<3
          AND ($2::text IS NULL OR c.equipment_class_id=$2)
          AND ($3::bigint IS NULL OR c.subsystem_id IS DISTINCT FROM $3) ${topThree}
      ) SELECT *, true AS strict FROM top_strict UNION ALL SELECT *, false AS strict FROM top_context`,
    [org, equipment, subsystem, JSON.stringify(embedding.vector), embedding.model, embedding.text_version]));
    const candidates = (strict: boolean): Candidate[] => rows.filter(row => row.strict === strict)
      .map(({ strict: _lane, ...hit }) => hit as Candidate);
    const ranked = await this.ai.rank(input, candidates(true), candidates(false));
    // A decision may commit while the ranking request is in flight. Recheck before disclosure.
    const ids = rows.map(row => row.case_id);
    if (ids.length) {
      const visible = await withTenant(this.pool, org, db => db.query(`SELECT c.case_id
        FROM operational_case c ${verificationJoin} WHERE ${eligibleCase} AND c.case_id=ANY($2::uuid[])`, [org, ids]));
      const current = new Set(visible.rows.map(row => row.case_id));
      ranked.strict = ranked.strict.filter(hit => current.has(hit.case_id));
      ranked.context = ranked.context.filter(hit => current.has(hit.case_id));
    }
    const strictStatus = !equipment ? 'EQUIPMENT_NOT_CONFIRMED' : subsystem === null ? 'SUBSYSTEM_NOT_CONFIRMED'
      : ranked.strict.length ? 'OK' : 'NO_RESULTS';
    const contextKind = ranked.context.length === 0 ? 'NONE' : equipment ? 'RELAXED' : 'BACKGROUND';
    const warnings: {code: string; message: string}[] = [];
    if (!equipment) warnings.push({ code: strictStatus, message: 'Equipment not confirmed: results may be less relevant.' });
    else if (subsystem === null) warnings.push({ code: strictStatus, message: 'Select a subsystem to search for strict matches.' });
    else if (ranked.strict.length < 3) warnings.push({ code: ranked.strict.length ? 'LIMITED_HISTORY' : 'NO_RESULTS',
      message: ranked.strict.length ? `Only ${ranked.strict.length} strict verified match(es) on record for this equipment and subsystem.` : 'No verified history for this equipment and subsystem yet.' });
    if (ranked.context.length) warnings.push({ code: contextKind, message: 'Informational context only.' });
    const present = (hit: Ranked, match_type: string) => {
      const base = `/api/v1/retrieval/cases/${hit.case_id}/citation`;
      const query = new URLSearchParams();
      if (match_type === 'STRICT') {
        query.set('context', this.citations.issue(ctx, hit.case_id, equipment!, subsystem!));
      }
      return { ...hit, match_type, informational_only: match_type !== 'STRICT',
        model_label: hit.model_designation || 'Model not recorded', case_status: 'VERIFIED',
        citation_url: query.size ? base + '?' + query : base };
    };
    return { strict_status: strictStatus, strict_results: ranked.strict.map(h => present(h, 'STRICT')),
      context_kind: contextKind, context_results: ranked.context.map(h => present(h, contextKind)), warnings };
  }

  citation(ctx: AuthContext, id: string, token?: string) {
    const [equipment, subsystem] = token ? this.citations.read(ctx, id, token) : [null, null];
    return withTenant(this.pool, ctx.organizationId, db => readCitation(db, ctx, id, equipment, subsystem));
  }
}
