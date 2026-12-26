-- 015_sprint3_guided_and_verification.down.sql (stored in database/rollback so migrate.sh never runs it)
-- Rollback for 015_sprint3_guided_and_verification.sql.
-- Removes Sprint 3 additive schema changes in reverse order.

BEGIN;

DROP FUNCTION IF EXISTS compute_evidence_strength(TEXT, TEXT, INTEGER, INTEGER);

DROP INDEX IF EXISTS idx_hc_embedding_verified_hnsw;

DROP TABLE IF EXISTS sprint4_eval_query;

DROP TABLE IF EXISTS guided_session_step;

DROP INDEX IF EXISTS uq_case_verification_final_decision;
DROP INDEX IF EXISTS uq_case_verification_single_decision;

ALTER TABLE case_verification
    DROP CONSTRAINT IF EXISTS chk_verification_rejection_reason,
    DROP CONSTRAINT IF EXISTS chk_verification_anti_rubber_stamp;

ALTER TABLE case_verification
    DROP COLUMN IF EXISTS edited_fields_json,
    DROP COLUMN IF EXISTS rejection_reason,
    DROP COLUMN IF EXISTS review_duration_ms,
    DROP COLUMN IF EXISTS safety_tier_checked,
    DROP COLUMN IF EXISTS outcome_validated,
    DROP COLUMN IF EXISTS audio_transcript_reviewed;

DROP INDEX IF EXISTS idx_case_collision_verified;

ALTER TABLE operational_case
    DROP CONSTRAINT IF EXISTS chk_case_observed_outcome;

ALTER TABLE operational_case
    DROP COLUMN IF EXISTS collision_cluster_id,
    DROP COLUMN IF EXISTS rejected_count,
    DROP COLUMN IF EXISTS confirmed_count,
    DROP COLUMN IF EXISTS observed_outcome;

COMMIT;
