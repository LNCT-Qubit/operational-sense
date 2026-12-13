-- 016_case_decision_history.sql
-- Sprint 3 Domain 5 (Part 1): operational_case / historical_case lifecycle hardening,
-- risk tiers, dual sign-off support, and append-only case_decision_history with
-- anti-rubber-stamp metadata.
-- Apply AFTER 015_sprint3_guided_and_verification.sql. Additive and idempotent.
-- Rollback: database/migrations/rollback/016_case_decision_history.down.sql
--
-- DESIGN NOTES:
--   * Run as table owner/superuser (postgres), same as 007-015.
--   * Actor UUIDs (created_by, reviewer_id) are stored WITHOUT an FK to app_user(user_id),
--     matching migration 013 (tests/seeds may omit app_user rows and app_user has no
--     composite UNIQUE (organization_id, user_id) constraint).
--   * All tenant FKs carry organization_id with ON DELETE RESTRICT.
--   * case_decision_history is append-only for opsense_app (SELECT + INSERT only; no UPDATE/DELETE).

BEGIN;

-- ===========================================================================
-- PART A: operational_case & historical_case Lifecycle, Risk Tiers, Dual Sign-Off
-- ===========================================================================

-- 1. Replace inline unnamed status CHECK constraints with named constraints including UNDER_REVIEW.
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS operational_case_case_status_check;
ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_status;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_operational_case_status
    CHECK (case_status IN ('DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'VERIFIED', 'REJECTED', 'REVOKED'));

ALTER TABLE historical_case DROP CONSTRAINT IF EXISTS historical_case_status_check;
ALTER TABLE historical_case DROP CONSTRAINT IF EXISTS chk_historical_case_status;
ALTER TABLE historical_case
    ADD CONSTRAINT chk_historical_case_status
    CHECK (status IN ('DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'VERIFIED', 'REJECTED', 'REVOKED'));

-- 2. Lifecycle, risk tier, dual-approval, and actor/timestamp columns on operational_case.
ALTER TABLE operational_case
    ADD COLUMN IF NOT EXISTS risk_tier TEXT NOT NULL DEFAULT 'TIER_1',
    ADD COLUMN IF NOT EXISTS required_approvals SMALLINT NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS approval_count SMALLINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS review_cycle INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS created_by UUID NULL,
    ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS status_updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_risk_tier;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_operational_case_risk_tier
    CHECK (risk_tier IN ('TIER_1', 'TIER_2', 'TIER_3'));

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_required_approvals;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_operational_case_required_approvals
    CHECK (required_approvals IN (1, 2));

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_approval_count;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_operational_case_approval_count
    CHECK (approval_count >= 0);

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_operational_case_review_cycle;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_operational_case_review_cycle
    CHECK (review_cycle >= 1);

-- 3. Backfill existing REJECTED/REVOKED and VERIFIED rows BEFORE adding table-level constraints.
UPDATE operational_case
   SET retrieval_eligibility = 'excluded'
 WHERE case_status IN ('REJECTED', 'REVOKED')
   AND retrieval_eligibility IS DISTINCT FROM 'excluded';

UPDATE operational_case
   SET approval_count = required_approvals,
       verified_at = COALESCE(verified_at, updated_at, created_at, now())
 WHERE case_status = 'VERIFIED'
   AND approval_count = 0;

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_dual_approval_tier3;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_case_dual_approval_tier3
    CHECK (required_approvals = 1 OR risk_tier = 'TIER_3');

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_approval_count_bounds;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_case_approval_count_bounds
    CHECK (approval_count <= required_approvals);

ALTER TABLE operational_case DROP CONSTRAINT IF EXISTS chk_case_revoked_not_eligible;
ALTER TABLE operational_case
    ADD CONSTRAINT chk_case_revoked_not_eligible
    CHECK (case_status NOT IN ('REJECTED', 'REVOKED') OR retrieval_eligibility = 'excluded');

-- 4. BEFORE UPDATE trigger enforcing legal operational_case status transitions and invariants.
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

-- 5. AFTER UPDATE trigger keeping historical_case.status synchronized with operational_case.
CREATE OR REPLACE FUNCTION sync_historical_case_status()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $fn$
BEGIN
    IF NEW.deleted_at IS NOT NULL THEN
        UPDATE public.historical_case
           SET status = 'REVOKED'
         WHERE organization_id = NEW.organization_id
           AND case_id = NEW.case_id
           AND status IS DISTINCT FROM 'REVOKED';
    ELSIF NEW.case_status IS DISTINCT FROM OLD.case_status THEN
        UPDATE public.historical_case
           SET status = NEW.case_status,
               promoted_at = CASE
                   WHEN NEW.case_status = 'VERIFIED' THEN COALESCE(promoted_at, now())
                   ELSE promoted_at
               END
         WHERE organization_id = NEW.organization_id
           AND case_id = NEW.case_id;
    END IF;

    RETURN NULL;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_operational_case_sync_historical_status ON operational_case;
CREATE TRIGGER trg_operational_case_sync_historical_status
AFTER UPDATE OF case_status, deleted_at ON operational_case
FOR EACH ROW EXECUTE FUNCTION sync_historical_case_status();

-- 6. Supervisor queue lookup index on active cases.
CREATE INDEX IF NOT EXISTS ix_case_org_status_updated
    ON operational_case (organization_id, case_status, status_updated_at DESC)
    WHERE deleted_at IS NULL;

-- ===========================================================================
-- PART B: Append-Only case_decision_history Table
-- ===========================================================================

CREATE TABLE IF NOT EXISTS case_decision_history (
    decision_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id           UUID NOT NULL REFERENCES organization (organization_id) ON DELETE RESTRICT,
    case_id                   UUID NOT NULL,
    reviewer_id               UUID NOT NULL,
    reviewer_role             TEXT NOT NULL CHECK (reviewer_role IN ('SUPERVISOR', 'RELIABILITY_ENGINEER', 'ADMIN')),
    decision                  TEXT NOT NULL CHECK (decision IN ('APPROVED', 'REJECTED', 'CHANGES_REQUESTED', 'REVOKED')),
    review_stage              SMALLINT NOT NULL DEFAULT 1 CHECK (review_stage IN (1, 2)),
    review_cycle              INTEGER NOT NULL DEFAULT 1 CHECK (review_cycle >= 1),
    post_repair_verified      BOOLEAN NOT NULL DEFAULT FALSE,
    audio_transcript_reviewed BOOLEAN NOT NULL DEFAULT FALSE,
    outcome_validated         BOOLEAN NOT NULL DEFAULT FALSE,
    safety_tier_checked       BOOLEAN NOT NULL DEFAULT FALSE,
    review_duration_ms        INTEGER CHECK (review_duration_ms IS NULL OR review_duration_ms >= 0),
    edited_fields_json        JSONB NOT NULL DEFAULT '{}'::jsonb,
    comments                  TEXT,
    decided_at                TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT fk_case_decision_history_case FOREIGN KEY (organization_id, case_id)
        REFERENCES operational_case (organization_id, case_id) ON DELETE RESTRICT,
    CONSTRAINT uq_case_decision_history_org_id UNIQUE (organization_id, decision_id),
    CONSTRAINT chk_decision_comments_required CHECK (
        decision = 'APPROVED' OR length(btrim(coalesce(comments, ''))) > 0
    )
);

ALTER TABLE case_decision_history
    ADD COLUMN IF NOT EXISTS audio_transcript_reviewed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS outcome_validated         BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS safety_tier_checked       BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS review_duration_ms        INTEGER CHECK (review_duration_ms IS NULL OR review_duration_ms >= 0),
    ADD COLUMN IF NOT EXISTS edited_fields_json        JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Partial unique indexes for Tier 3 dual sign-off (scoped to APPROVED so an approver may still revoke later).
CREATE UNIQUE INDEX IF NOT EXISTS uq_case_decision_one_approval_per_reviewer
    ON case_decision_history (organization_id, case_id, review_cycle, reviewer_id)
    WHERE decision = 'APPROVED';

CREATE UNIQUE INDEX IF NOT EXISTS uq_case_decision_one_approval_per_stage
    ON case_decision_history (organization_id, case_id, review_cycle, review_stage)
    WHERE decision = 'APPROVED';

-- Lookup index for per-case decision history by cycle.
CREATE INDEX IF NOT EXISTS ix_case_decision_history_org_case_cycle
    ON case_decision_history (organization_id, case_id, review_cycle, decided_at DESC);

-- BEFORE INSERT trigger enforcing self-approval prohibition, stage bounds, and active review_cycle match.
CREATE OR REPLACE FUNCTION enforce_case_decision_history_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $fn$
DECLARE
    v_created_by         UUID;
    v_required_approvals SMALLINT;
    v_review_cycle       INTEGER;
BEGIN
    SELECT created_by, required_approvals, review_cycle
      INTO v_created_by, v_required_approvals, v_review_cycle
      FROM public.operational_case
     WHERE organization_id = NEW.organization_id
       AND case_id = NEW.case_id;

    -- Let PostgreSQL RLS / composite FK reject missing or cross-tenant case references with standard SQLSTATEs.
    IF NOT FOUND THEN
        RETURN NEW;
    END IF;

    IF v_created_by IS NOT NULL AND NEW.reviewer_id = v_created_by THEN
        RAISE EXCEPTION 'Self-approval is prohibited: reviewer_id % matches operational_case.created_by', NEW.reviewer_id
            USING ERRCODE = '23514';
    END IF;

    IF NEW.review_stage = 2 AND v_required_approvals < 2 THEN
        RAISE EXCEPTION 'review_stage 2 is prohibited when operational_case.required_approvals is %', v_required_approvals
            USING ERRCODE = '23514';
    END IF;

    IF NEW.review_cycle <> v_review_cycle THEN
        RAISE EXCEPTION 'case_decision_history.review_cycle (%) does not match operational_case.review_cycle (%)',
            NEW.review_cycle, v_review_cycle
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_case_decision_history_before_insert ON case_decision_history;
CREATE TRIGGER trg_case_decision_history_before_insert
BEFORE INSERT ON case_decision_history
FOR EACH ROW EXECUTE FUNCTION enforce_case_decision_history_insert();

-- Forced RLS (SELECT + INSERT only; append-only for opsense_app).
ALTER TABLE case_decision_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_decision_history FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_select ON case_decision_history;
DROP POLICY IF EXISTS tenant_insert ON case_decision_history;
DROP POLICY IF EXISTS tenant_update ON case_decision_history;
DROP POLICY IF EXISTS tenant_delete ON case_decision_history;

CREATE POLICY tenant_select ON case_decision_history
    FOR SELECT USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);

CREATE POLICY tenant_insert ON case_decision_history
    FOR INSERT WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);

REVOKE UPDATE, DELETE ON case_decision_history FROM opsense_app;
GRANT SELECT, INSERT ON case_decision_history TO opsense_app;

COMMIT;
