import { withTenant, type PoolLike, type Queryable } from '../../database/tenant';
import type { SearchCaseRecord, SearchStore } from './search.types';

const iso = (v: unknown): string => new Date(v as string).toISOString();

const VERIFIED_SELECT = `
  c.case_id, c.case_reference, c.case_title,
  c.equipment_class_id, c.subsystem_id, s.subsystem_name, em.model_designation, c.component_name,
  c.symptom_text, c.operating_status,
  c.primary_suspected_cause, c.confirmed_cause,
  c.corrective_action_text, c.required_spares_text,
  c.observed_outcome, c.confirmed_count, c.rejected_count,
  c.collision_cluster_id, c.source_reliability, c.updated_at
`;

const QUARANTINE_WHERE = `
  c.organization_id = $1
  AND c.deleted_at IS NULL
  AND c.case_status = 'VERIFIED'
  AND c.retrieval_eligibility = 'eligible'
`;

const FTS_VECTOR = `
  to_tsvector(
    'simple',
    coalesce(c.symptom_text, '') || ' ' ||
    coalesce(c.symptom_structured, '') || ' ' ||
    coalesce(c.operating_status, '') || ' ' ||
    coalesce(c.failure_effect, '') || ' ' ||
    coalesce(c.primary_suspected_cause, '') || ' ' ||
    coalesce(c.confirmed_cause, '')
  )
`;

function mapSearchRow(r: any): SearchCaseRecord {
  return {
    case_id: r.case_id,
    case_reference: r.case_reference,
    case_title: r.case_title ?? null,
    equipment_class_id: r.equipment_class_id,
    subsystem_id: r.subsystem_id == null ? null : Number(r.subsystem_id),
    subsystem_name: r.subsystem_name ?? null,
    model_designation: r.model_designation ?? null,
    component_name: r.component_name ?? null,
    symptom_text: r.symptom_text,
    operating_status: r.operating_status ?? null,
    primary_suspected_cause: r.primary_suspected_cause ?? null,
    confirmed_cause: r.confirmed_cause ?? null,
    corrective_action_text: r.corrective_action_text ?? null,
    required_spares_text: r.required_spares_text ?? null,
    observed_outcome: r.observed_outcome ?? null,
    confirmed_count: Number(r.confirmed_count ?? 0),
    rejected_count: Number(r.rejected_count ?? 0),
    collision_cluster_id: r.collision_cluster_id ?? null,
    source_reliability: r.source_reliability ?? null,
    updated_at: iso(r.updated_at),
    ...(r.rank !== undefined ? { rank: Number(r.rank) } : {}),
  };
}

async function insertAudit(
  db: Queryable,
  org: string,
  actor: string,
  action: string,
  caseId: string,
  details: Record<string, unknown>,
): Promise<void> {
  await db.query(
    'INSERT INTO audit_log (organization_id, actor, action, entity_type, entity_id, details) VALUES ($1, $2, $3, $4, $5, $6::jsonb)',
    [org, actor, action, 'operational_case', caseId, JSON.stringify(details)],
  );
}

export class PostgresSearchStore implements SearchStore {
  constructor(private readonly pool: PoolLike) {}

  findVerifiedCasesByIds(
    organizationId: string,
    caseIds: string[],
    filter: { equipmentClassId: string | null; subsystemId: number | null },
  ): Promise<SearchCaseRecord[]> {
    if (caseIds.length === 0) return Promise.resolve([]);
    return withTenant(this.pool, organizationId, async (db) => {
      const res = await db.query(
        `SELECT ${VERIFIED_SELECT}
           FROM operational_case c
           LEFT JOIN subsystem s ON s.subsystem_id = c.subsystem_id
           LEFT JOIN equipment_model em ON em.equipment_model_id = c.equipment_model_id
          WHERE ${QUARANTINE_WHERE}
            AND c.case_id = ANY($2::uuid[])
            AND ($3::text IS NULL OR c.equipment_class_id = $3)
            AND ($4::bigint IS NULL OR c.subsystem_id = $4)`,
        [organizationId, caseIds, filter.equipmentClassId, filter.subsystemId],
      );
      return res.rows.map(mapSearchRow);
    });
  }

  searchVerifiedFts(
    organizationId: string,
    filter: {
      equipmentClassId: string | null;
      subsystemId: number | null;
      query: string;
      limit: number;
    },
  ): Promise<SearchCaseRecord[]> {
    return withTenant(this.pool, organizationId, async (db) => {
      const likePattern = `%${filter.query}%`;
      const res = await db.query(
        `SELECT ${VERIFIED_SELECT},
                ts_rank(${FTS_VECTOR}, plainto_tsquery('simple', $4)) AS rank
           FROM operational_case c
           LEFT JOIN subsystem s ON s.subsystem_id = c.subsystem_id
           LEFT JOIN equipment_model em ON em.equipment_model_id = c.equipment_model_id
          WHERE ${QUARANTINE_WHERE}
            AND ($2::text IS NULL OR c.equipment_class_id = $2)
            AND ($3::bigint IS NULL OR c.subsystem_id = $3)
            AND (
              ${FTS_VECTOR} @@ plainto_tsquery('simple', $4)
              OR c.symptom_text ILIKE $5
              OR coalesce(c.operating_status, '') ILIKE $5
              OR coalesce(c.primary_suspected_cause, '') ILIKE $5
              OR coalesce(c.confirmed_cause, '') ILIKE $5
              OR coalesce(c.component_name, '') ILIKE $5
              OR coalesce(c.case_title, '') ILIKE $5
              OR coalesce(em.model_designation, '') ILIKE $5
            )
          ORDER BY rank DESC, c.confirmed_count DESC, c.updated_at DESC, c.case_id
          LIMIT $6`,
        [organizationId, filter.equipmentClassId, filter.subsystemId, filter.query, likePattern, filter.limit],
      );
      return res.rows.map(mapSearchRow);
    });
  }

  logRetrievalAudit(
    organizationId: string,
    actorId: string,
    caseId: string,
    details: Record<string, unknown>,
  ): Promise<void> {
    return withTenant(this.pool, organizationId, async (db) => {
      await insertAudit(db, organizationId, actorId, 'AI_MATCH_RETRIEVED', caseId, details);
    });
  }
}
