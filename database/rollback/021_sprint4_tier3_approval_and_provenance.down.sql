-- 021_sprint4_tier3_approval_and_provenance.down.sql (stored in database/rollback so migrate.sh never runs it)
-- Reverts 021_sprint4_tier3_approval_and_provenance.sql cleanly.

BEGIN;

DROP INDEX IF EXISTS uq_guided_session_step_approval_id;

ALTER TABLE guided_session_step
    DROP COLUMN IF EXISTS approval_id;

DROP TABLE IF EXISTS guided_step_approval;

ALTER TABLE historical_case
    DROP COLUMN IF EXISTS embedding_model_revision;

COMMIT;
