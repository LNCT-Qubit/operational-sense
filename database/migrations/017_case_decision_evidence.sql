-- 017_case_decision_evidence.sql
-- Sprint 3 Domain 5 (Part 2): media_evidence metadata hardening, consistent 10 MiB evidence
-- ceiling across evidence tables, and append-only case_decision_evidence links.
-- Apply AFTER 016_case_decision_history.sql. Additive and idempotent.
-- Rollback: database/migrations/rollback/017_case_decision_evidence.down.sql
--
-- DESIGN NOTES:
--   * Run as table owner/superuser (postgres), same as 007-016.
--   * Evidence ceiling is 10485760 bytes (10 MiB, matching draft.validation.ts MAX_ATTACHMENT_BYTES
--     and services/backend/src/config/env.ts MAX_UPLOAD_BYTES).
--     chk_recording_size_limit is added NOT VALID and validated safely so any legacy >10 MiB
--     recordings do not break migration while enforcing <= 10 MiB on all new/updated rows.
--   * uploaded_by on media_evidence is stored as UUID WITHOUT an FK to app_user(user_id), matching 013/016.
--   * All tenant FKs carry (organization_id, <id>) with ON DELETE RESTRICT.
--   * case_decision_evidence is append-only for opsense_app (SELECT + INSERT only; no UPDATE/DELETE).

BEGIN;

-- ===========================================================================
-- 1. Composite tenant unique keys for multi-column FKs
-- ===========================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_media_evidence_org_id') THEN
        ALTER TABLE media_evidence
            ADD CONSTRAINT uq_media_evidence_org_id UNIQUE (organization_id, media_id);
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_draft_attachment_org_id') THEN
        ALTER TABLE draft_attachment
            ADD CONSTRAINT uq_draft_attachment_org_id UNIQUE (organization_id, attachment_id);
    END IF;
END $$;

-- ===========================================================================
-- 2. Harden media_evidence & align 10 MiB ceiling on recording/draft_attachment
-- ===========================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_media_evidence_case_org') THEN
        ALTER TABLE media_evidence
            ADD CONSTRAINT fk_media_evidence_case_org
            FOREIGN KEY (organization_id, case_id)
            REFERENCES operational_case (organization_id, case_id) ON DELETE RESTRICT;
    END IF;
END $$;

ALTER TABLE media_evidence
    ADD COLUMN IF NOT EXISTS file_name TEXT,
    ADD COLUMN IF NOT EXISTS mime_type TEXT,
    ADD COLUMN IF NOT EXISTS size_bytes BIGINT,
    ADD COLUMN IF NOT EXISTS sha256 TEXT,
    ADD COLUMN IF NOT EXISTS uploaded_by UUID,
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;

ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS chk_media_evidence_size_limit;
ALTER TABLE media_evidence
    ADD CONSTRAINT chk_media_evidence_size_limit
    CHECK (size_bytes IS NULL OR (size_bytes > 0 AND size_bytes <= 10485760));

ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS chk_media_evidence_sha256;
ALTER TABLE media_evidence
    ADD CONSTRAINT chk_media_evidence_sha256
    CHECK (sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$');

-- Exact union of allowed photo/video/audio/pdf MIME types from draft.validation.ts (MIME_TO_EXT)
-- and audio-format.ts (KNOWN_FORMATS) / env.ts (DEFAULT_MIME).
ALTER TABLE media_evidence DROP CONSTRAINT IF EXISTS chk_media_evidence_mime_allowlist;
ALTER TABLE media_evidence
    ADD CONSTRAINT chk_media_evidence_mime_allowlist
    CHECK (
        mime_type IS NULL OR mime_type IN (
            'image/jpeg', 'image/jpg', 'image/png', 'image/webp', 'image/gif', 'image/heic', 'image/heif',
            'video/mp4', 'video/webm', 'video/quicktime',
            'audio/wav', 'audio/x-wav', 'audio/wave', 'audio/mpeg', 'audio/mp3', 'audio/flac', 'audio/x-flac',
            'audio/ogg', 'audio/opus', 'audio/webm', 'audio/mp4', 'audio/m4a', 'audio/x-m4a',
            'audio/aac', 'audio/x-aac', 'audio/amr',
            'application/pdf'
        )
    );

-- Enforce consistent 10 MiB ceiling across recording and draft_attachment (NOT VALID first for safety).
DO $$
DECLARE
    v_rec_col TEXT;
BEGIN
    SELECT column_name
      INTO v_rec_col
      FROM information_schema.columns
     WHERE table_schema = 'public'
       AND table_name = 'recording'
       AND column_name IN ('size_bytes', 'file_size_bytes')
     ORDER BY (column_name = 'size_bytes') DESC
     LIMIT 1;

    IF v_rec_col IS NOT NULL AND NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_recording_size_limit') THEN
        EXECUTE format(
            'ALTER TABLE recording ADD CONSTRAINT chk_recording_size_limit CHECK (%I <= 10485760) NOT VALID',
            v_rec_col
        );
    END IF;

    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_recording_size_limit' AND NOT convalidated) THEN
        BEGIN
            ALTER TABLE recording VALIDATE CONSTRAINT chk_recording_size_limit;
        EXCEPTION WHEN check_violation THEN
            RAISE NOTICE '017: existing recording row(s) exceed 10485760 bytes; chk_recording_size_limit stays NOT VALID (enforced on new/updated rows)';
        END;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = 'draft_attachment' AND column_name = 'size_bytes'
    ) AND NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_draft_attachment_size_limit') THEN
        ALTER TABLE draft_attachment
            ADD CONSTRAINT chk_draft_attachment_size_limit
            CHECK (size_bytes <= 10485760) NOT VALID;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_draft_attachment_size_limit' AND NOT convalidated) THEN
        BEGIN
            ALTER TABLE draft_attachment VALIDATE CONSTRAINT chk_draft_attachment_size_limit;
        EXCEPTION WHEN check_violation THEN
            RAISE NOTICE '017: existing draft_attachment row(s) exceed 10485760 bytes; chk_draft_attachment_size_limit stays NOT VALID (enforced on new/updated rows)';
        END;
    END IF;
END $$;

-- ===========================================================================
-- 3. Append-only case_decision_evidence link table
-- ===========================================================================
CREATE TABLE IF NOT EXISTS case_decision_evidence (
    evidence_link_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id  UUID NOT NULL REFERENCES organization (organization_id) ON DELETE RESTRICT,
    decision_id      UUID NOT NULL,
    media_id         UUID NULL,
    attachment_id    UUID NULL,
    recording_id     UUID NULL,
    evidence_note    TEXT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT fk_decision_evidence_decision FOREIGN KEY (organization_id, decision_id)
        REFERENCES case_decision_history (organization_id, decision_id) ON DELETE RESTRICT,
    CONSTRAINT fk_decision_evidence_media FOREIGN KEY (organization_id, media_id)
        REFERENCES media_evidence (organization_id, media_id) ON DELETE RESTRICT,
    CONSTRAINT fk_decision_evidence_attachment FOREIGN KEY (organization_id, attachment_id)
        REFERENCES draft_attachment (organization_id, attachment_id) ON DELETE RESTRICT,
    CONSTRAINT fk_decision_evidence_recording FOREIGN KEY (organization_id, recording_id)
        REFERENCES recording (organization_id, recording_id) ON DELETE RESTRICT,
    CONSTRAINT chk_decision_evidence_single_ref CHECK (num_nonnulls(media_id, attachment_id, recording_id) = 1)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_decision_evidence_media
    ON case_decision_evidence (organization_id, decision_id, media_id)
    WHERE media_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_decision_evidence_attachment
    ON case_decision_evidence (organization_id, decision_id, attachment_id)
    WHERE attachment_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_decision_evidence_recording
    ON case_decision_evidence (organization_id, decision_id, recording_id)
    WHERE recording_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_decision_evidence_org_decision
    ON case_decision_evidence (organization_id, decision_id);

-- ===========================================================================
-- 4. Forced RLS & append-only grants for opsense_app
-- ===========================================================================
ALTER TABLE case_decision_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_decision_evidence FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_select ON case_decision_evidence;
DROP POLICY IF EXISTS tenant_insert ON case_decision_evidence;
DROP POLICY IF EXISTS tenant_update ON case_decision_evidence;
DROP POLICY IF EXISTS tenant_delete ON case_decision_evidence;

CREATE POLICY tenant_select ON case_decision_evidence
    FOR SELECT USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);

CREATE POLICY tenant_insert ON case_decision_evidence
    FOR INSERT WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);

REVOKE UPDATE, DELETE ON case_decision_evidence FROM opsense_app;
GRANT SELECT, INSERT ON case_decision_evidence TO opsense_app;

COMMIT;
