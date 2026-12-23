-- 019_tier3_strict_and_resubmission.sql
-- Sprint 3 Domain 5: Strict TIER_3 Dual-Approval Quorum & REJECTED -> DRAFT -> SUBMITTED Resubmission.
-- Apply AFTER 018_hybrid_search_indexes.sql. Additive and idempotent.
-- Rollback: database/rollback/019_tier3_strict_and_resubmission.down.sql
--
-- DESIGN NOTES:
--   * Strictly enforces (risk_tier IN ('TIER_1', 'TIER_2') AND required_approvals = 1)
--     OR (risk_tier = 'TIER_3' AND required_approvals = 2).
--   * Replaces direct REJECTED -> SUBMITTED with REJECTED -> DRAFT -> SUBMITTED so technicians
--     must revise rejected cases in DRAFT before resubmitting under a new review_cycle.
--   * Preserves all RLS policies, append-only grants, composite FKs, sync_historical_case_status(),
--     and all 5 anti-rubber-stamp columns added to case_decision_history in migration 016.

BEGIN;

-- ===========================================================================
-- 1. Strict TIER_3 Dual-Approval Quorum on operational_case
-- ===========================================================================
UPDATE operational_case
   SET required_approvals = 2,
       approval_count = CASE
           WHEN case_status = 'VERIFIED' AND approval_count < 2 THEN 2
           ELSE approval_count
       END
 WHERE risk_tier = 'TIER_3'
   AND required_approvals <> 2;

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_dual_approval_tier3;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_tier_approvals;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_operational_case_tier_approvals
    CHECK (
        (risk_tier IN ('TIER_1', 'TIER_2') AND required_approvals = 1)
        OR (risk_tier = 'TIER_3' AND required_approvals = 2)
    );

-- ===========================================================================
-- 2. Resubmission & Quorum-Preserving Lifecycle Trigger on operational_case
-- ===========================================================================
CREATE OR REPLACE FUNCTION enforce_operational_case_lifecycle()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $fn$
BEGIN
    IF NEW.review_cycle < OLD.review_cycle THEN
        RAISE EXCEPTION 'Cannot decrease operational_case.review_cycle from % to %',
            OLD.review_cycle, NEW.review_cycle
            USING ERRCODE = '23514';
    END IF;

    -- Same-status updates (metadata/field edits, approval adjustments, or soft-delete).
    IF OLD.case_status = NEW.case_status THEN
        IF NEW.review_cycle <> OLD.review_cycle THEN
            RAISE EXCEPTION 'Cannot change operational_case.review_cycle without resubmission (% -> %)',
                OLD.case_status, NEW.case_status
                USING ERRCODE = '23514';
        END IF;

        IF OLD.case_status = 'DRAFT' THEN
            IF NEW.approval_count <> 0 THEN
                RAISE EXCEPTION 'DRAFT operational_case % must keep approval_count = 0 (got %)',
                    NEW.case_id, NEW.approval_count
                    USING ERRCODE = '23514';
            END IF;
            NEW.retrieval_eligibility := 'excluded';
        ELSIF OLD.case_status = 'VERIFIED' THEN
            IF NEW.approval_count < NEW.required_approvals THEN
                RAISE EXCEPTION 'VERIFIED operational_case % cannot have approval_count (%) < required_approvals (%)',
                    NEW.case_id, NEW.approval_count, NEW.required_approvals
                    USING ERRCODE = '23514';
            END IF;
        END IF;

        IF NEW.deleted_at IS NOT NULL AND OLD.deleted_at IS NULL THEN
            NEW.retrieval_eligibility := 'excluded';
        END IF;

        NEW.updated_at := now();
        RETURN NEW;
    END IF;

    -- Validate legal state machine transitions.
    IF OLD.case_status = 'DRAFT' THEN
        IF NEW.case_status = 'SUBMITTED' THEN
            IF NEW.deleted_at IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot submit soft-deleted case %', NEW.case_id
                    USING ERRCODE = '23514';
            END IF;
            IF NEW.approval_count <> 0 THEN
                RAISE EXCEPTION 'Cannot submit DRAFT case % with non-zero approval_count (%)',
                    NEW.case_id, NEW.approval_count
                    USING ERRCODE = '23514';
            END IF;
            IF NEW.review_cycle <> OLD.review_cycle THEN
                RAISE EXCEPTION 'Submitting DRAFT case % cannot change review_cycle (% -> %)',
                    NEW.case_id, OLD.review_cycle, NEW.review_cycle
                    USING ERRCODE = '23514';
            END IF;
            NEW.verified_at := NULL;
            NEW.retrieval_eligibility := 'excluded';
        ELSIF NEW.case_status = 'VERIFIED' THEN
            IF NEW.review_cycle <> OLD.review_cycle THEN
                RAISE EXCEPTION 'Transitioning DRAFT -> VERIFIED cannot change review_cycle'
                    USING ERRCODE = '23514';
            END IF;
        ELSE
            RAISE EXCEPTION 'Illegal case_status transition from DRAFT to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;

    ELSIF OLD.case_status = 'SUBMITTED' THEN
        IF NEW.case_status NOT IN ('UNDER_REVIEW', 'VERIFIED', 'REJECTED') THEN
            RAISE EXCEPTION 'Illegal case_status transition from SUBMITTED to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_cycle <> OLD.review_cycle THEN
            RAISE EXCEPTION 'Cannot change review_cycle during transition % -> %',
                OLD.case_status, NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.case_status = 'UNDER_REVIEW' AND NEW.deleted_at IS NOT NULL THEN
            RAISE EXCEPTION 'Cannot move soft-deleted case % to UNDER_REVIEW', NEW.case_id
                USING ERRCODE = '23514';
        END IF;

    ELSIF OLD.case_status = 'UNDER_REVIEW' THEN
        IF NEW.case_status NOT IN ('VERIFIED', 'REJECTED') THEN
            RAISE EXCEPTION 'Illegal case_status transition from UNDER_REVIEW to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_cycle <> OLD.review_cycle THEN
            RAISE EXCEPTION 'Cannot change review_cycle during transition % -> %',
                OLD.case_status, NEW.case_status
                USING ERRCODE = '23514';
        END IF;

    ELSIF OLD.case_status = 'REJECTED' THEN
        IF NEW.case_status <> 'DRAFT' THEN
            RAISE EXCEPTION 'Illegal case_status transition from REJECTED to % (resubmissions must pass through DRAFT)', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.deleted_at IS NOT NULL THEN
            RAISE EXCEPTION 'Cannot reopen soft-deleted REJECTED case % to DRAFT', NEW.case_id
                USING ERRCODE = '23514';
        END IF;
        IF NEW.revoked_at IS NOT NULL THEN
            RAISE EXCEPTION 'Cannot reopen REJECTED case % with non-null revoked_at to DRAFT', NEW.case_id
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_cycle = OLD.review_cycle THEN
            NEW.review_cycle := OLD.review_cycle + 1;
        ELSIF NEW.review_cycle <> OLD.review_cycle + 1 THEN
            RAISE EXCEPTION 'Transitioning REJECTED -> DRAFT requires review_cycle = OLD.review_cycle + 1'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.approval_count = OLD.approval_count THEN
            NEW.approval_count := 0;
        ELSIF NEW.approval_count <> 0 THEN
            RAISE EXCEPTION 'Transitioning REJECTED -> DRAFT requires approval_count = 0'
                USING ERRCODE = '23514';
        END IF;
        NEW.verified_at := NULL;
        NEW.retrieval_eligibility := 'excluded';

    ELSIF OLD.case_status = 'VERIFIED' THEN
        IF NEW.case_status <> 'REVOKED' THEN
            RAISE EXCEPTION 'Illegal case_status transition from VERIFIED to %', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_cycle <> OLD.review_cycle THEN
            RAISE EXCEPTION 'Cannot change review_cycle when revoking case %', NEW.case_id
                USING ERRCODE = '23514';
        END IF;
        NEW.retrieval_eligibility := 'excluded';
        NEW.revoked_at := COALESCE(NEW.revoked_at, now());

    ELSIF OLD.case_status = 'REVOKED' THEN
        IF NEW.case_status <> 'SUBMITTED' THEN
            RAISE EXCEPTION 'Illegal case_status transition from REVOKED to % (direct REVOKED -> VERIFIED is prohibited)', NEW.case_status
                USING ERRCODE = '23514';
        END IF;
        IF NEW.deleted_at IS NOT NULL THEN
            RAISE EXCEPTION 'Cannot resubmit soft-deleted REVOKED case %', NEW.case_id
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_cycle <> OLD.review_cycle + 1 OR NEW.approval_count <> 0 OR NEW.revoked_at IS NOT NULL THEN
            RAISE EXCEPTION 'Resubmitting a REVOKED case requires review_cycle = OLD.review_cycle + 1, approval_count = 0, and revoked_at IS NULL'
                USING ERRCODE = '23514';
        END IF;
        NEW.verified_at := NULL;
        NEW.retrieval_eligibility := 'excluded';

    ELSE
        RAISE EXCEPTION 'Unknown prior case_status %', OLD.case_status
            USING ERRCODE = '23514';
    END IF;

    -- Target-state invariants.
    IF NEW.case_status = 'VERIFIED' THEN
        IF NEW.deleted_at IS NOT NULL THEN
            RAISE EXCEPTION 'Cannot transition soft-deleted case % to VERIFIED', NEW.case_id
                USING ERRCODE = '23514';
        END IF;
        IF NEW.approval_count < NEW.required_approvals THEN
            RAISE EXCEPTION 'Cannot transition case % to VERIFIED: approval_count (%) < required_approvals (%)',
                NEW.case_id, NEW.approval_count, NEW.required_approvals
                USING ERRCODE = '23514';
        END IF;
        NEW.verified_at := COALESCE(NEW.verified_at, now());
        IF NEW.retrieval_eligibility IN ('demo_only_until_expert_review', 'excluded') THEN
            NEW.retrieval_eligibility := 'eligible';
        END IF;
    ELSIF NEW.case_status = 'REJECTED' THEN
        NEW.verified_at := NULL;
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
BEFORE UPDATE OF case_status, deleted_at, approval_count, required_approvals, review_cycle, risk_tier ON operational_case
FOR EACH ROW EXECUTE FUNCTION enforce_operational_case_lifecycle();

COMMIT;
