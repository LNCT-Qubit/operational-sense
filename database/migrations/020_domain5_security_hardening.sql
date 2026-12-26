-- 020_domain5_security_hardening.sql
-- Sprint 3 Domain 5 Security Hardening:
--   * Strictly append-only BEFORE UPDATE OR DELETE triggers on audit_log,
--     case_decision_history, case_decision_evidence, and transcription
--     (enforced even for table owner / superuser connections).
--   * Guarded REVOKE SELECT on public.schema_migrations FROM opsense_app.
--   * Cleanup of duplicate indexes left behind by older un-reset databases
--     (ix_hc_embedding_verified_hnsw and ix_guided_session_step_org_case).
-- Apply AFTER 019_tier3_strict_and_resubmission.sql. Additive and idempotent.
-- Rollback: database/rollback/020_domain5_security_hardening.down.sql

BEGIN;

-- ===========================================================================
-- 1. Strictly Append-Only Triggers (blocks UPDATE and DELETE for ALL roles)
-- ===========================================================================
CREATE OR REPLACE FUNCTION public.prevent_append_only_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $fn$
BEGIN
    RAISE EXCEPTION 'Table %.% is strictly append-only; % is prohibited',
        TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP
        USING ERRCODE = '42501';
END;
$fn$;

DROP TRIGGER IF EXISTS trg_audit_log_append_only ON public.audit_log;
CREATE TRIGGER trg_audit_log_append_only
BEFORE UPDATE OR DELETE ON public.audit_log
FOR EACH ROW EXECUTE FUNCTION public.prevent_append_only_mutation();

DROP TRIGGER IF EXISTS trg_case_decision_history_append_only ON public.case_decision_history;
CREATE TRIGGER trg_case_decision_history_append_only
BEFORE UPDATE OR DELETE ON public.case_decision_history
FOR EACH ROW EXECUTE FUNCTION public.prevent_append_only_mutation();

DROP TRIGGER IF EXISTS trg_case_decision_evidence_append_only ON public.case_decision_evidence;
CREATE TRIGGER trg_case_decision_evidence_append_only
BEFORE UPDATE OR DELETE ON public.case_decision_evidence
FOR EACH ROW EXECUTE FUNCTION public.prevent_append_only_mutation();

DROP TRIGGER IF EXISTS trg_transcription_append_only ON public.transcription;
CREATE TRIGGER trg_transcription_append_only
BEFORE UPDATE OR DELETE ON public.transcription
FOR EACH ROW EXECUTE FUNCTION public.prevent_append_only_mutation();

-- ===========================================================================
-- 2. Restrict schema_migrations metadata visibility from opsense_app
-- ===========================================================================
DO $$
BEGIN
    IF to_regclass('public.schema_migrations') IS NOT NULL
       AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'opsense_app') THEN
        EXECUTE 'REVOKE SELECT ON TABLE public.schema_migrations FROM opsense_app';
    END IF;
END $$;

-- ===========================================================================
-- 3. Drop duplicate indexes from older/mixed local Docker DBs
-- ===========================================================================
DROP INDEX IF EXISTS public.ix_hc_embedding_verified_hnsw;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relname = 'idx_guided_step_org_case'
    ) THEN
        DROP INDEX IF EXISTS public.ix_guided_session_step_org_case;
    END IF;
END $$;

COMMIT;
