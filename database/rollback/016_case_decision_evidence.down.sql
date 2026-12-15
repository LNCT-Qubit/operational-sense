-- 016_case_decision_evidence.down.sql (NOT part of migrations/*.sql, so migrate.sh never runs it by accident)
-- Reverts 016_case_decision_evidence.sql.
-- DATA LOSS WARNING: drops all rows in `case_decision_evidence` and removes the metadata/provenance
-- columns added to `media_evidence`.
-- Take a backup first:  pg_dump -U postgres -d opsense -t case_decision_evidence -t media_evidence > backup_016.sql

BEGIN;

-- 1. Drop case_decision_evidence (automatically drops indexes, FKs, CHECKs, RLS policies, and grants).
DROP TABLE IF EXISTS case_decision_evidence;

-- 2. Drop 10 MiB ceiling constraints added to recording and draft_attachment.
ALTER TABLE draft_attachment DROP CONSTRAINT IF EXISTS chk_draft_attachment_size_limit;
ALTER TABLE recording DROP CONSTRAINT IF EXISTS chk_recording_size_limit;

-- 3. Drop media_evidence hardening constraints, added columns, and composite case FK.
ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS chk_media_evidence_mime_allowlist;
ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS chk_media_evidence_sha256;
ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS chk_media_evidence_size_limit;

ALTER TABLE media_evidence
    DROP COLUMN IF EXISTS deleted_at,
    DROP COLUMN IF EXISTS uploaded_by,
    DROP COLUMN IF EXISTS sha256,
    DROP COLUMN IF EXISTS size_bytes,
    DROP COLUMN IF EXISTS mime_type,
    DROP COLUMN IF EXISTS file_name;

ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS fk_media_evidence_case_org;

-- 4. Drop composite tenant unique keys added in 016.
ALTER TABLE draft_attachment DROP CONSTRAINT IF EXISTS uq_draft_attachment_org_id;
ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS uq_media_evidence_org_id;

COMMIT;
