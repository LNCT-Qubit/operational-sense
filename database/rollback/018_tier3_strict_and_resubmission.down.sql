-- 018_tier3_strict_and_resubmission.down.sql (NOT part of migrations/*.sql, so migrate.sh never runs it by accident)
-- Reverts 018_tier3_strict_and_resubmission.sql back to Migration 015's exact definitions.

BEGIN;

-- 1. Restore 015 table-level dual-approval constraint.
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_tier_approvals;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_dual_approval_tier3;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_case_dual_approval_tier3
    CHECK (required_approvals = 1 OR risk_tier = 'TIER_3');

-- 2. Restore 015 enforce_operational_case_lifecycle() function and trigger column list.
CREATE OR REPLACE FUNCTION enforce_operational_case_lifecycle()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $fn$
BEGIN
    IF OLD.case_status = NEW.case_status THEN
        IF NEW.deleted_at IS NOT NULL AND OLD.deleted_at IS NULL THEN
            NEW.retrieval_eligibility := 'excluded';
            NEW.updated_at := now();
        END IF;
        RETURN NEW;
    END IF;

    -- Validate legal state machine transitions.
    IF OLD.case_status = 'DRAFT' THEN
        IF NEW.case_status NOT IN ('SUBMITTED', 'VERIFIED') THEN
            RAISE EXCEPTION 'Illegal case_status transition from DRAFT to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
    ELSIF OLD.case_status = 'SUBMITTED' THEN
        IF NEW.case_status NOT IN ('UNDER_REVIEW', 'VERIFIED', 'REJECTED') THEN
            RAISE EXCEPTION 'Illegal case_status transition from SUBMITTED to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
    ELSIF OLD.case_status = 'UNDER_REVIEW' THEN
        IF NEW.case_status NOT IN ('VERIFIED', 'REJECTED') THEN
            RAISE EXCEPTION 'Illegal case_status transition from UNDER_REVIEW to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
    ELSIF OLD.case_status = 'REJECTED' THEN
        IF NEW.case_status <> 'SUBMITTED' THEN
            RAISE EXCEPTION 'Illegal case_status transition from REJECTED to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_cycle <> OLD.review_cycle + 1 OR NEW.approval_count <> 0 THEN
            RAISE EXCEPTION 'Resubmitting a REJECTED case requires review_cycle = OLD.review_cycle + 1 and approval_count = 0'
                USING ERRCODE = '23514';
        END IF;
    ELSIF OLD.case_status = 'VERIFIED' THEN
        IF NEW.case_status <> 'REVOKED' THEN
            RAISE EXCEPTION 'Illegal case_status transition from VERIFIED to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        NEW.retrieval_eligibility := 'excluded';
        NEW.revoked_at := COALESCE(NEW.revoked_at, now());
    ELSIF OLD.case_status = 'REVOKED' THEN
        IF NEW.case_status <> 'SUBMITTED' THEN
            RAISE EXCEPTION 'Illegal case_status transition from REVOKED to % (direct REVOKED -> VERIFIED is prohibited)', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_cycle <> OLD.review_cycle + 1 OR NEW.approval_count <> 0 OR NEW.revoked_at IS NOT NULL THEN
            RAISE EXCEPTION 'Resubmitting a REVOKED case requires review_cycle = OLD.review_cycle + 1, approval_count = 0, and revoked_at IS NULL'
                USING ERRCODE = '23514';
        END IF;
    ELSE
        RAISE EXCEPTION 'Unknown prior case_status %', OLD.case_status
            USING ERRCODE = '23514';
    END IF;

    -- Target-state invariants.
    IF NEW.case_status = 'VERIFIED' THEN
        IF NEW.approval_count < NEW.required_approvals THEN
            RAISE EXCEPTION 'Cannot transition case % to VERIFIED: approval_count (%) < required_approvals (%)',
                NEW.case_id, NEW.approval_count, NEW.required_approvals
                USING ERRCODE = '23514';
        END IF;
        NEW.verified_at := COALESCE(NEW.verified_at, now());
        IF NEW.retrieval_eligibility = 'demo_only_until_expert_review' THEN
            NEW.retrieval_eligibility := 'eligible';
        END IF;
    ELSIF NEW.case_status = 'REJECTED' THEN
        NEW.retrieval_eligibility := 'excluded';
    END IF;

    IF NEW.deleted_at IS NOT NULL THEN
        NEW.retrieval_eligibility := 'excluded';
    END IF;

    NEW.status_updated_at := now();
    NEW.updated_at := now();
    RETURN NEW;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_operational_case_lifecycle ON operational_case;
CREATE TRIGGER trg_operational_case_lifecycle
BEFORE UPDATE OF case_status, deleted_at ON operational_case
FOR EACH ROW EXECUTE FUNCTION enforce_operational_case_lifecycle();

COMMIT;
