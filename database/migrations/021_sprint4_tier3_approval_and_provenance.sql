-- 021_sprint4_tier3_approval_and_provenance.sql
-- Sprint 4 Domain 5: Server-side Tier 3 guided-step approval lifecycle (OD-03 / SAF-02 / SAF-03)
-- and embedding model revision provenance column (EMB-01 / EMB-03).
-- Apply AFTER 020_domain5_security_hardening.sql. Strictly additive and idempotent.
-- Rollback: database/rollback/021_sprint4_tier3_approval_and_provenance.down.sql

BEGIN;

-- ===========================================================================
-- 1. Server-side Tier 3 guided step approval grants (OD-03 / SAF-02 / SAF-03)
-- ===========================================================================
CREATE TABLE IF NOT EXISTS guided_step_approval (
    approval_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organization (organization_id) ON DELETE RESTRICT,
    case_id         UUID NOT NULL REFERENCES operational_case (case_id) ON DELETE RESTRICT,
    step_order      INTEGER NOT NULL CHECK (step_order > 0),
    requested_by    UUID NOT NULL REFERENCES app_user (user_id) ON DELETE RESTRICT,
    approved_by     UUID REFERENCES app_user (user_id) ON DELETE RESTRICT,
    decision        TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK (decision IN ('PENDING', 'APPROVED', 'REJECTED', 'CONSUMED', 'EXPIRED')),
    decision_note   TEXT,
    requested_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at      TIMESTAMPTZ,
    consumed_at     TIMESTAMPTZ,
    expires_at      TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '4 hours'),

    CONSTRAINT fk_gsa_org_case FOREIGN KEY (organization_id, case_id)
        REFERENCES operational_case (organization_id, case_id) ON DELETE RESTRICT,
    CONSTRAINT chk_gsa_no_self_approval
        CHECK (approved_by IS NULL OR approved_by <> requested_by),
    CONSTRAINT chk_gsa_approved_fields
        CHECK (decision NOT IN ('APPROVED', 'CONSUMED') OR (approved_by IS NOT NULL AND decided_at IS NOT NULL)),
    CONSTRAINT chk_gsa_consumed_fields
        CHECK (decision <> 'CONSUMED' OR consumed_at IS NOT NULL),
    CONSTRAINT chk_gsa_expires_after_request
        CHECK (expires_at > requested_at)
);

CREATE INDEX IF NOT EXISTS idx_gsa_org_case_step
    ON guided_step_approval (organization_id, case_id, step_order);

CREATE UNIQUE INDEX IF NOT EXISTS uq_gsa_one_active_grant
    ON guided_step_approval (organization_id, case_id, step_order)
    WHERE decision = 'APPROVED';

ALTER TABLE guided_step_approval ENABLE ROW LEVEL SECURITY;
ALTER TABLE guided_step_approval FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_select ON guided_step_approval;
DROP POLICY IF EXISTS tenant_insert ON guided_step_approval;
DROP POLICY IF EXISTS tenant_update ON guided_step_approval;

CREATE POLICY tenant_select ON guided_step_approval FOR SELECT
    USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
CREATE POLICY tenant_insert ON guided_step_approval FOR INSERT
    WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
CREATE POLICY tenant_update ON guided_step_approval FOR UPDATE
    USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
    WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);

REVOKE DELETE ON guided_step_approval FROM opsense_app;
GRANT SELECT, INSERT, UPDATE ON guided_step_approval TO opsense_app;

-- ===========================================================================
-- 2. Additive link from guided_session_step to guided_step_approval
--    (keeps supervisor_preapproved_by intact until Backend migrates)
-- ===========================================================================
ALTER TABLE guided_session_step
    ADD COLUMN IF NOT EXISTS approval_id UUID REFERENCES guided_step_approval (approval_id) ON DELETE RESTRICT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_guided_session_step_approval_id
    ON guided_session_step (approval_id)
    WHERE approval_id IS NOT NULL;

-- ===========================================================================
-- 3. Embedding model revision provenance on historical_case (EMB-01 / EMB-03)
--    (keeps embedded_at canonical)
-- ===========================================================================
ALTER TABLE historical_case
    ADD COLUMN IF NOT EXISTS embedding_model_revision TEXT;

COMMIT;
