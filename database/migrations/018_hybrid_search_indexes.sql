-- 018_hybrid_search_indexes.sql
-- Sprint 3 Domain 5 (Part 3): Hybrid Two-Lane Search Indexes (composite pre-filter B-tree on
-- historical_case; weighted tsvector search_tsv + verified-only GIN indexes on operational_case).
-- Apply AFTER 017_case_decision_evidence.sql. Additive and idempotent.
-- Rollback: database/migrations/rollback/018_hybrid_search_indexes.down.sql
--
-- DESIGN NOTES:
--   * Preserves 015_sprint3_guided_and_verification.sql's idx_hc_embedding_verified_hnsw (avoids duplicate HNSW graph).
--   * Preserves 006_historical_case_vector.sql's idx_case_fts untouched (existing GET /api/v1/cases?q= relies on it).
--   * Uses 'simple' text search configuration so part numbers, model codes, and Hinglish terms are
--     tokenized cleanly without English stemmer distortion.

BEGIN;

-- ===========================================================================
-- 1. Semantic Search Composite Pre-Filter B-Tree on historical_case
-- ===========================================================================
CREATE INDEX IF NOT EXISTS ix_hc_verified_org_model_class_sub
    ON historical_case (organization_id, embedding_model, equipment_class_id, subsystem_id)
    WHERE status = 'VERIFIED' AND embedding IS NOT NULL;

-- ===========================================================================
-- 2. Keyword Search Column & Verified-Only GIN Indexes on operational_case
-- ===========================================================================
ALTER TABLE operational_case
    ADD COLUMN IF NOT EXISTS search_tsv tsvector GENERATED ALWAYS AS (
        setweight(
            to_tsvector(
                'simple',
                coalesce(case_reference, '') || ' ' ||
                coalesce(case_title, '') || ' ' ||
                coalesce(component_name, '')
            ),
            'A'
        ) ||
        setweight(
            to_tsvector(
                'simple',
                coalesce(symptom_text, '') || ' ' ||
                coalesce(symptom_structured, '')
            ),
            'B'
        ) ||
        setweight(
            to_tsvector(
                'simple',
                coalesce(failure_effect, '') || ' ' ||
                coalesce(primary_suspected_cause, '') || ' ' ||
                coalesce(confirmed_cause, '') || ' ' ||
                coalesce(required_spares_text, '') || ' ' ||
                coalesce(corrective_action_text, '')
            ),
            'C'
        )
    ) STORED;

CREATE INDEX IF NOT EXISTS ix_case_search_tsv_verified_gin
    ON operational_case USING GIN (search_tsv)
    WHERE case_status = 'VERIFIED' AND retrieval_eligibility = 'eligible' AND deleted_at IS NULL;

-- Matches case.repository.ts FTS_VECTOR expression so legacy FTS queries scoped to VERIFIED + eligible
-- also benefit from a smaller partial GIN index without dropping 006's idx_case_fts.
CREATE INDEX IF NOT EXISTS ix_case_fts_verified_gin
    ON operational_case USING GIN (
        to_tsvector(
            'simple',
            coalesce(symptom_text, '') || ' ' ||
            coalesce(symptom_structured, '') || ' ' ||
            coalesce(failure_effect, '') || ' ' ||
            coalesce(primary_suspected_cause, '')
        )
    )
    WHERE case_status = 'VERIFIED' AND retrieval_eligibility = 'eligible' AND deleted_at IS NULL;

COMMIT;
