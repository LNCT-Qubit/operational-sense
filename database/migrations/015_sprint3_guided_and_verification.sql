-- 015_sprint3_guided_and_verification.sql
-- Sprint 3 Database Pod Deliverables:
--   * operational_case outcome tracking, feedback counters & collision clusters
--   * case_verification anti-rubber-stamp gates, rejection reason & single-decision lock
--   * guided_session_step (live Page T5 execution log, separate from troubleshooting_step)
--   * sprint4_eval_query (40-query held-out benchmark suite)
--   * pgvector HNSW index on verified historical_case embeddings
--   * compute_evidence_strength() SQL helper
-- Apply AFTER 014_embedding_metadata.sql. Strictly additive and idempotent.
-- Rollback: database/rollback/015_sprint3_guided_and_verification.down.sql

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. operational_case extensions (outcome tracking + evidence counters)
-- ---------------------------------------------------------------------------
ALTER TABLE operational_case
    ADD COLUMN IF NOT EXISTS observed_outcome TEXT,
    ADD COLUMN IF NOT EXISTS confirmed_count INTEGER NOT NULL DEFAULT 0 CHECK (confirmed_count >= 0),
    ADD COLUMN IF NOT EXISTS rejected_count INTEGER NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
    ADD COLUMN IF NOT EXISTS collision_cluster_id TEXT;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_case_observed_outcome') THEN
    ALTER TABLE operational_case
      ADD CONSTRAINT chk_case_observed_outcome
      CHECK (observed_outcome IS NULL OR observed_outcome IN ('RESOLVED', 'PARTIALLY_RESOLVED', 'NOT_RESOLVED'));
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_case_collision_verified
    ON operational_case (organization_id, collision_cluster_id)
    WHERE case_status = 'VERIFIED' AND deleted_at IS NULL;

-- ---------------------------------------------------------------------------
-- 2. case_verification anti-rubber-stamp extensions & single-decision lock
-- ---------------------------------------------------------------------------
ALTER TABLE case_verification
    ADD COLUMN IF NOT EXISTS audio_transcript_reviewed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS outcome_validated         BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS safety_tier_checked       BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS review_duration_ms        INTEGER CHECK (review_duration_ms IS NULL OR review_duration_ms >= 0),
    ADD COLUMN IF NOT EXISTS rejection_reason          TEXT,
    ADD COLUMN IF NOT EXISTS edited_fields_json        JSONB NOT NULL DEFAULT '{}'::jsonb;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_verification_anti_rubber_stamp') THEN
    ALTER TABLE case_verification
      ADD CONSTRAINT chk_verification_anti_rubber_stamp CHECK (
        overall_decision NOT IN ('APPROVED', 'APPROVED WITH CHANGES')
        OR (audio_transcript_reviewed = TRUE AND outcome_validated = TRUE AND safety_tier_checked = TRUE)
      );
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_verification_rejection_reason') THEN
    ALTER TABLE case_verification
      ADD CONSTRAINT chk_verification_rejection_reason CHECK (
        overall_decision <> 'REJECTED'
        OR (rejection_reason IS NOT NULL AND length(btrim(rejection_reason)) >= 10)
      );
  END IF;
END $$;

DROP INDEX IF EXISTS uq_case_verification_single_decision;

CREATE UNIQUE INDEX IF NOT EXISTS uq_case_verification_final_decision
    ON case_verification (case_id)
    WHERE overall_decision IN ('APPROVED', 'APPROVED WITH CHANGES', 'REJECTED');

-- ---------------------------------------------------------------------------
-- 3. guided_session_step (live Page T5 execution log, distinct from template troubleshooting_step)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS guided_session_step (
    session_step_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id              UUID NOT NULL REFERENCES organization (organization_id) ON DELETE RESTRICT,
    case_id                      UUID NOT NULL,
    step_order                   SMALLINT NOT NULL CHECK (step_order >= 1),
    tier                         SMALLINT NOT NULL CHECK (tier IN (1, 2, 3)),
    recommended_check            TEXT NOT NULL CHECK (length(btrim(recommended_check)) > 0),
    procedure_text               TEXT NOT NULL CHECK (length(btrim(procedure_text)) > 0),
    cited_case_ids               TEXT[] NOT NULL DEFAULT '{}',
    differentiates_between       TEXT[] NOT NULL DEFAULT '{}',
    requires_supervisor_approval BOOLEAN NOT NULL DEFAULT FALSE,
    supervisor_preapproved_by    UUID,
    technician_result            TEXT NOT NULL CHECK (technician_result IN ('NORMAL', 'ABNORMAL', 'UNABLE_TO_VERIFY')),
    measurement_json             JSONB NOT NULL DEFAULT '{}'::jsonb,
    technician_notes             TEXT,
    performed_by                 UUID NOT NULL,
    created_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_guided_step_org_case FOREIGN KEY (organization_id, case_id)
        REFERENCES operational_case (organization_id, case_id) ON DELETE RESTRICT,
    CONSTRAINT uq_guided_step_case_order UNIQUE (case_id, step_order),
    CONSTRAINT chk_guided_tier3_requires_approval CHECK (tier <> 3 OR requires_supervisor_approval = TRUE)
);

CREATE INDEX IF NOT EXISTS idx_guided_step_org_case
    ON guided_session_step (organization_id, case_id, step_order);

ALTER TABLE guided_session_step ENABLE ROW LEVEL SECURITY;
ALTER TABLE guided_session_step FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_select ON guided_session_step;
DROP POLICY IF EXISTS tenant_insert ON guided_session_step;
DROP POLICY IF EXISTS tenant_update ON guided_session_step;

CREATE POLICY tenant_select ON guided_session_step FOR SELECT
    USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
CREATE POLICY tenant_insert ON guided_session_step FOR INSERT
    WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
CREATE POLICY tenant_update ON guided_session_step FOR UPDATE
    USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
    WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);

REVOKE UPDATE, DELETE ON guided_session_step FROM opsense_app;
GRANT SELECT, INSERT ON guided_session_step TO opsense_app;
GRANT UPDATE (technician_result, measurement_json, technician_notes) ON guided_session_step TO opsense_app;

-- ---------------------------------------------------------------------------
-- 4. sprint4_eval_query (held-out 40-query evaluation benchmark table)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sprint4_eval_query (
    query_id                 TEXT PRIMARY KEY,
    query_category           TEXT NOT NULL,
    organization_id          UUID NOT NULL REFERENCES organization (organization_id) ON DELETE RESTRICT,
    equipment_class_id       TEXT NOT NULL REFERENCES equipment_class (equipment_class_id) ON DELETE RESTRICT,
    subsystem_name           TEXT NOT NULL,
    query_text               TEXT NOT NULL,
    expected_case_references TEXT NOT NULL,
    expected_failure_mode    TEXT NOT NULL,
    acceptance_criterion     TEXT NOT NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE sprint4_eval_query ENABLE ROW LEVEL SECURITY;
ALTER TABLE sprint4_eval_query FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_select ON sprint4_eval_query;
CREATE POLICY tenant_select ON sprint4_eval_query FOR SELECT
    USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);

REVOKE INSERT, UPDATE, DELETE ON sprint4_eval_query FROM opsense_app;
GRANT SELECT ON sprint4_eval_query TO opsense_app;

-- ---------------------------------------------------------------------------
-- 5. pgvector HNSW index for verified historical_case embeddings
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_hc_embedding_verified_hnsw
    ON historical_case USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64)
    WHERE status = 'VERIFIED' AND embedding IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 6. compute_evidence_strength() immutable helper
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION compute_evidence_strength(
    case_status TEXT,
    retrieval_eligibility TEXT,
    confirmed INTEGER,
    rejected INTEGER
)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE
        WHEN case_status IS DISTINCT FROM 'VERIFIED'
          OR retrieval_eligibility IS DISTINCT FROM 'eligible' THEN 'Quarantined'
        WHEN COALESCE(confirmed, 0) >= 15
         AND (COALESCE(confirmed, 0)::numeric / NULLIF(COALESCE(confirmed, 0) + COALESCE(rejected, 0), 0)) >= 0.80 THEN 'Strong'
        WHEN COALESCE(confirmed, 0) >= 7
         AND (COALESCE(confirmed, 0)::numeric / NULLIF(COALESCE(confirmed, 0) + COALESCE(rejected, 0), 0)) >= 0.70 THEN 'Moderate'
        WHEN COALESCE(confirmed, 0) >= 1 THEN 'Limited'
        ELSE 'No evidence'
    END;
$$;

GRANT EXECUTE ON FUNCTION compute_evidence_strength(TEXT, TEXT, INTEGER, INTEGER) TO opsense_app;

COMMIT;
