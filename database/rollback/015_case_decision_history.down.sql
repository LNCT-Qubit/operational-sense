-- 015_case_decision_history.down.sql (NOT part of migrations/*.sql, so migrate.sh never runs it by accident)
-- Reverts 015_case_decision_history.sql.
-- DATA LOSS WARNING: drops all rows in `case_decision_history` and removes the lifecycle,
-- risk-tier, dual-approval, and timestamp columns added to `operational_case`. Any rows in
-- `UNDER_REVIEW` are mapped back to `SUBMITTED` before restoring the 005/006 status CHECKs.
-- Take a backup first:  pg_dump -U postgres -d opsense -t case_decision_history -t operational_case -t historical_case > backup_015.sql

BEGIN;

-- 1. Drop Part B (case_decision_history trigger, function, and table with indexes/policies/grants).
DROP TRIGGER IF EXISTS trg_case_decision_history_before_insert ON case_decision_history;
DROP FUNCTION IF EXISTS enforce_case_decision_history_insert();
DROP TABLE IF EXISTS case_decision_history;

-- 2. Drop Part A queue index and lifecycle/sync triggers + functions.
DROP INDEX IF EXISTS ix_case_org_status_updated;

DROP TRIGGER IF EXISTS trg_operational_case_sync_historical_status ON operational_case;
DROP FUNCTION IF EXISTS sync_historical_case_status();

DROP TRIGGER IF EXISTS trg_operational_case_lifecycle ON operational_case;
DROP FUNCTION IF EXISTS enforce_operational_case_lifecycle();

-- 3. Drop table-level and column-level constraints added by 015 on operational_case.
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_revoked_not_eligible;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_approval_count_bounds;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_dual_approval_tier3;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_review_cycle;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_approval_count;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_required_approvals;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_risk_tier;

-- 4. Drop lifecycle/tier/approval columns added by 015.
ALTER TABLE operational_case
    DROP COLUMN IF EXISTS status_updated_at,
    DROP COLUMN IF EXISTS revoked_at,
    DROP COLUMN IF EXISTS verified_at,
    DROP COLUMN IF EXISTS created_by,
    DROP COLUMN IF EXISTS review_cycle,
    DROP COLUMN IF EXISTS approval_count,
    DROP COLUMN IF EXISTS required_approvals,
    DROP COLUMN IF EXISTS risk_tier;

-- 5. Restore 005/006 status CHECK constraints (normalize UNDER_REVIEW -> SUBMITTED first).
UPDATE operational_case
   SET case_status = 'SUBMITTED'
 WHERE case_status = 'UNDER_REVIEW';

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_status;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS operational_case_case_status_check;
ALTER TABLE operational_case
    ADD CONSTRAINT operational_case_case_status_check
    CHECK (case_status IN ('DRAFT', 'SUBMITTED', 'VERIFIED', 'REJECTED', 'REVOKED'));

UPDATE historical_case
   SET status = 'SUBMITTED'
 WHERE status = 'UNDER_REVIEW';

ALTER TABLE historical_case DROP CONSTRAINT IF EXISTS chk_historical_case_status;
ALTER TABLE historical_case DROP CONSTRAINT IF EXISTS historical_case_status_check;
ALTER TABLE historical_case
    ADD CONSTRAINT historical_case_status_check
    CHECK (status IN ('DRAFT', 'SUBMITTED', 'VERIFIED', 'REJECTED', 'REVOKED'));

COMMIT;
