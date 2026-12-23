-- 020_domain5_security_hardening.down.sql (stored in database/rollback so migrate.sh never runs it)
-- Reverts 020_domain5_security_hardening.sql.
-- NOTE: Intentionally does NOT re-create dropped duplicate indexes
-- (ix_hc_embedding_verified_hnsw, ix_guided_session_step_org_case) and does NOT
-- re-grant SELECT on public.schema_migrations to opsense_app (least privilege).

BEGIN;

DROP TRIGGER IF EXISTS trg_transcription_append_only ON public.transcription;
DROP TRIGGER IF EXISTS trg_case_decision_evidence_append_only ON public.case_decision_evidence;
DROP TRIGGER IF EXISTS trg_case_decision_history_append_only ON public.case_decision_history;
DROP TRIGGER IF EXISTS trg_audit_log_append_only ON public.audit_log;

DROP FUNCTION IF EXISTS public.prevent_append_only_mutation();

COMMIT;
