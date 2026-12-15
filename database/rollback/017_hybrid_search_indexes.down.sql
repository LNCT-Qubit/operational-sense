-- 017_hybrid_search_indexes.down.sql (NOT part of migrations/*.sql, so migrate.sh never runs it by accident)
-- Reverts 017_hybrid_search_indexes.sql.
-- Preserves 006_historical_case_vector.sql's idx_case_fts untouched.

BEGIN;

DROP INDEX IF EXISTS ix_case_fts_verified_gin;
DROP INDEX IF EXISTS ix_case_search_tsv_verified_gin;
DROP INDEX IF EXISTS ix_hc_verified_org_model_class_sub;
DROP INDEX IF EXISTS ix_hc_embedding_verified_hnsw;

ALTER TABLE operational_case DROP COLUMN IF EXISTS search_tsv;

COMMIT;
