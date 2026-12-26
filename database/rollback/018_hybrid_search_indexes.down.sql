-- 018_hybrid_search_indexes.down.sql (stored in database/rollback so migrate.sh never runs it)
-- Reverts 018_hybrid_search_indexes.sql.
-- Preserves 015_sprint3_guided_and_verification.sql's idx_hc_embedding_verified_hnsw and
-- 006_historical_case_vector.sql's idx_case_fts untouched.

BEGIN;

DROP INDEX IF EXISTS ix_case_fts_verified_gin;
DROP INDEX IF EXISTS ix_case_search_tsv_verified_gin;
DROP INDEX IF EXISTS ix_hc_verified_org_model_class_sub;

ALTER TABLE operational_case DROP COLUMN IF EXISTS search_tsv;

COMMIT;
