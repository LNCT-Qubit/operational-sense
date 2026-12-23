-- verify_sprint3_domain5.sql : live-database checks for migrations 015-020 (Sprint 3 Domain 5).
-- Run as a SUPERUSER after migrations 001-020 (switches to opsense_app internally):
--   docker exec -i opsense-db psql -v ON_ERROR_STOP=1 -U postgres -d opsense < database/scripts/verify_sprint3_domain5.sql
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f database/scripts/verify_sprint3_domain5.sql
-- Everything executes inside ONE transaction ending in ROLLBACK, leaving zero test data behind.

BEGIN;

CREATE FUNCTION public.s3d5_expect_error(label TEXT, stmt TEXT, expected TEXT)
RETURNS VOID
LANGUAGE plpgsql
AS $f$
DECLARE
    succeeded BOOLEAN := FALSE;
BEGIN
    BEGIN
        EXECUTE stmt;
        succeeded := TRUE;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE <> expected THEN
            RAISE EXCEPTION 'FAIL [%]: expected SQLSTATE % but got % (%)', label, expected, SQLSTATE, SQLERRM;
        END IF;
        RAISE NOTICE 'PASS [%]: rejected with %', label, expected;
    END;
    IF succeeded THEN
        RAISE EXCEPTION 'FAIL [%]: statement succeeded but SQLSTATE % was expected', label, expected;
    END IF;
END
$f$;

CREATE FUNCTION public.s3d5_expect(label TEXT, ok BOOLEAN)
RETURNS VOID
LANGUAGE plpgsql
AS $f$
BEGIN
    IF ok THEN
        RAISE NOTICE 'PASS [%]', label;
    ELSE
        RAISE EXCEPTION 'FAIL [%]', label;
    END IF;
END
$f$;

-- ===========================================================================
-- 0. Superuser Fixtures (Org A, Org B, test taxonomy, eval rows)
-- ===========================================================================
INSERT INTO organization (organization_id, name) VALUES
    ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'S3D5 Verify Org A'),
    ('bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', 'S3D5 Verify Org B');

INSERT INTO equipment_class (equipment_class_id, class_name)
VALUES ('EQ-S3D5-TEST', 'S3D5 Test Centrifugal Pump')
ON CONFLICT (equipment_class_id) DO NOTHING;

INSERT INTO subsystem (subsystem_name)
VALUES ('S3D5 Test Bearing Assembly')
ON CONFLICT (subsystem_name) DO NOTHING;

INSERT INTO class_subsystem (equipment_class_id, subsystem_id)
SELECT 'EQ-S3D5-TEST', subsystem_id
  FROM subsystem
 WHERE subsystem_name = 'S3D5 Test Bearing Assembly'
ON CONFLICT DO NOTHING;

INSERT INTO sprint4_eval_query (
    query_id, query_category, organization_id, equipment_class_id, subsystem_name,
    query_text, expected_case_references, expected_failure_mode, acceptance_criterion
)
VALUES
    ('S3D5-EQ-A', 'keyword', 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'EQ-S3D5-TEST',
     'S3D5 Test Bearing Assembly', 'Org A query', 'CASE-S3D5-A1', 'Seal leak', 'Org A visible'),
    ('S3D5-EQ-B', 'keyword', 'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', 'EQ-S3D5-TEST',
     'S3D5 Test Bearing Assembly', 'Org B query', 'CASE-S3D5-B1', 'Motor vib', 'Org B isolated');

-- Verify structural preconditions before switching to opsense_app
SELECT public.s3d5_expect(
    'RLS enabled+forced on case_decision_history, case_decision_evidence, guided_session_step, sprint4_eval_query',
    (SELECT count(*) = 4
       FROM pg_class
      WHERE relname IN ('case_decision_history', 'case_decision_evidence', 'guided_session_step', 'sprint4_eval_query')
        AND relrowsecurity
        AND relforcerowsecurity)
);

SELECT public.s3d5_expect(
    'opsense_app is neither superuser nor BYPASSRLS',
    (SELECT NOT rolsuper AND NOT rolbypassrls FROM pg_roles WHERE rolname = 'opsense_app')
);

SELECT public.s3d5_expect(
    '015+018 search indexes exist and are valid without duplicate HNSW/guided indexes (plus 006 idx_case_fts preserved)',
    (SELECT count(*) = 5
       FROM pg_class c
       JOIN pg_index i ON i.indexrelid = c.oid
       JOIN pg_namespace n ON n.oid = c.relnamespace
      WHERE n.nspname = 'public'
        AND c.relname IN (
            'idx_hc_embedding_verified_hnsw',
            'ix_hc_verified_org_model_class_sub',
            'ix_case_search_tsv_verified_gin',
            'ix_case_fts_verified_gin',
            'idx_case_fts'
        )
        AND i.indisvalid)
    AND NOT EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN ('ix_hc_embedding_verified_hnsw', 'ix_guided_session_step_org_case')
    )
    AND (SELECT pg_get_indexdef(c.oid) LIKE '%m=''16''%' AND pg_get_indexdef(c.oid) LIKE '%ef_construction=''64''%'
           FROM pg_class c
           JOIN pg_namespace n ON n.oid = c.relnamespace
          WHERE n.nspname = 'public' AND c.relname = 'idx_hc_embedding_verified_hnsw')
);

SELECT public.s3d5_expect(
    '020 append-only BEFORE UPDATE OR DELETE triggers exist on all 4 immutable tables',
    (SELECT count(*) = 4
       FROM pg_trigger t
       JOIN pg_class c ON c.oid = t.tgrelid
       JOIN pg_namespace n ON n.oid = c.relnamespace
      WHERE n.nspname = 'public'
        AND NOT t.tgisinternal
        AND t.tgname IN (
            'trg_audit_log_append_only',
            'trg_case_decision_history_append_only',
            'trg_case_decision_evidence_append_only',
            'trg_transcription_append_only'
        ))
);

-- Switch to least-privilege application role for all functional & security tests
SET LOCAL ROLE opsense_app;

-- ===========================================================================
-- 1. Seed Org A & Org B test records as opsense_app under respective tenants
-- ===========================================================================
SELECT set_config('app.current_org_id', 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', true);

INSERT INTO operational_case (
    case_id, case_reference, organization_id, equipment_class_id, subsystem_id,
    case_title, component_name, symptom_text, primary_suspected_cause, corrective_action_text,
    risk_tier, required_approvals, created_by, case_status
)
VALUES
    (
        'ca000001-0000-4000-8000-000000000001', 'CASE-S3D5-A1',
        'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'EQ-S3D5-TEST',
        (SELECT subsystem_id FROM subsystem WHERE subsystem_name = 'S3D5 Test Bearing Assembly'),
        'Tier 1 Pump Seal Leak', 'Mechanical Seal',
        'Drive end seal leaking water during pump startup', 'Dry-run seal face wear', 'Replace seal cartridge under LOTO',
        'TIER_1', 1, '10000000-0000-4000-8000-000000000001', 'DRAFT'
    ),
    (
        'ca000002-0000-4000-8000-000000000002', 'CASE-S3D5-A2',
        'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'EQ-S3D5-TEST',
        (SELECT subsystem_id FROM subsystem WHERE subsystem_name = 'S3D5 Test Bearing Assembly'),
        'Tier 3 High-Energy Bearing Overheat', 'Rolling Element Bearing SKF6310',
        'DE bearing housing vibration spike and overheat SKF6310', 'Lubricant water contamination', 'Full bearing housing overhaul with LOTO',
        'TIER_3', 2, '10000000-0000-4000-8000-000000000001', 'DRAFT'
    ),
    (
        'ca000003-0000-4000-8000-000000000003', 'CASE-S3D5-A3',
        'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'EQ-S3D5-TEST',
        (SELECT subsystem_id FROM subsystem WHERE subsystem_name = 'S3D5 Test Bearing Assembly'),
        'Tier 2 Coupling Misalignment', 'Flexible Coupling',
        'Excessive axial vibration near pump coupling', 'Parallel shaft misalignment', 'Laser-align motor and pump shafts',
        'TIER_2', 1, '10000000-0000-4000-8000-000000000001', 'DRAFT'
    ),
    (
        'ca000004-0000-4000-8000-000000000004', 'CASE-S3D5-A4',
        'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'EQ-S3D5-TEST',
        (SELECT subsystem_id FROM subsystem WHERE subsystem_name = 'S3D5 Test Bearing Assembly'),
        'Draft Pending Soft Delete', 'Inlet Strainer',
        'High differential pressure across strainer', 'Strainer basket fouled', 'Isolate and clean strainer basket',
        'TIER_1', 1, '10000000-0000-4000-8000-000000000001', 'DRAFT'
    );

INSERT INTO guided_session_step (
    session_step_id, organization_id, case_id, step_order, tier,
    recommended_check, procedure_text, requires_supervisor_approval,
    supervisor_preapproved_by, technician_result, performed_by
)
VALUES (
    'aa900001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000002-0000-4000-8000-000000000002',
    1, 3, 'Disassemble bearing housing', 'LOTO and inspect SKF6310 raceway',
    TRUE, '10000000-0000-4000-8000-000000000002',
    'UNABLE_TO_VERIFY', '10000000-0000-4000-8000-000000000001'
);

INSERT INTO historical_case (
    case_id, organization_id, equipment_class_id, subsystem_id, status
)
SELECT case_id, organization_id, equipment_class_id, subsystem_id, case_status
  FROM operational_case
 WHERE case_id IN (
     'ca000001-0000-4000-8000-000000000001',
     'ca000002-0000-4000-8000-000000000002'
 );

INSERT INTO media_evidence (
    media_id, organization_id, case_id, media_type, storage_uri,
    file_name, mime_type, size_bytes, sha256, uploaded_by
)
VALUES (
    'ea000001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000001-0000-4000-8000-000000000001',
    'photo', 'media/org-a/seal_leak.jpg',
    'seal_leak.jpg', 'image/jpeg', 204800, repeat('a', 64),
    '10000000-0000-4000-8000-000000000001'
);

INSERT INTO recording (
    recording_id, organization_id, client_recording_id, uploaded_by,
    mime_type, size_bytes, sha256, storage_uri
)
VALUES (
    'aa000001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ac000001-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000001',
    'audio/wav', 512000, repeat('b', 64), 'org-a/rec1.wav'
);

INSERT INTO transcription (
    transcription_id, organization_id, recording_id, attempt_number,
    status, transcript, model_name
)
VALUES (
    '7a000001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'aa000001-0000-4000-8000-000000000001',
    1, 'COMPLETED', 'pump seal leak during startup', 'test-model'
);

INSERT INTO technician_draft (
    draft_id, organization_id, client_draft_id, created_by, case_id, capture_mode, symptom
)
VALUES (
    'da000001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'dc000001-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000001',
    'ca000001-0000-4000-8000-000000000001',
    'text', 'Seal leak follow-up'
);

INSERT INTO draft_attachment (
    attachment_id, organization_id, draft_id, client_attachment_key,
    media_type, file_name, mime_type, size_bytes, sha256, storage_uri, uploaded_by
)
VALUES (
    'fa000001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'da000001-0000-4000-8000-000000000001',
    'att-key-1',
    'other', 'inspection.pdf', 'application/pdf', 102400, repeat('c', 64),
    'attachments/org-a/inspection.pdf',
    '10000000-0000-4000-8000-000000000001'
);

INSERT INTO audit_log (organization_id, actor, action, entity_type, entity_id, details)
VALUES (
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    '10000000-0000-4000-8000-000000000001',
    'CASE_CREATED', 'operational_case', 'ca000001-0000-4000-8000-000000000001', '{}'::jsonb
);

-- Seed Org B records
SELECT set_config('app.current_org_id', 'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', true);

INSERT INTO operational_case (
    case_id, case_reference, organization_id, equipment_class_id, subsystem_id,
    symptom_text, risk_tier, required_approvals, created_by, case_status
)
VALUES (
    'cb000001-0000-4000-8000-000000000001', 'CASE-S3D5-B1',
    'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', 'EQ-S3D5-TEST',
    (SELECT subsystem_id FROM subsystem WHERE subsystem_name = 'S3D5 Test Bearing Assembly'),
    'Org B motor vibration', 'TIER_1', 1, '20000000-0000-4000-8000-000000000001', 'DRAFT'
);

INSERT INTO case_decision_history (
    decision_id, organization_id, case_id, reviewer_id, reviewer_role,
    decision, review_stage, review_cycle, comments
)
VALUES (
    'db000001-0000-4000-8000-000000000001',
    'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb',
    'cb000001-0000-4000-8000-000000000001',
    '20000000-0000-4000-8000-000000000002',
    'SUPERVISOR', 'APPROVED', 1, 1, 'Org B check'
);

-- ===========================================================================
-- 2. Test 1: RLS Tenant Isolation, Fail-Closed & 015 Security Patches
-- ===========================================================================
SELECT set_config('app.current_org_id', '', true);
SELECT public.s3d5_expect('fail-closed empty org sees 0 operational_case', (SELECT count(*) = 0 FROM operational_case));
SELECT public.s3d5_expect('fail-closed empty org sees 0 historical_case', (SELECT count(*) = 0 FROM historical_case));
SELECT public.s3d5_expect('fail-closed empty org sees 0 case_decision_history', (SELECT count(*) = 0 FROM case_decision_history));
SELECT public.s3d5_expect('fail-closed empty org sees 0 case_decision_evidence', (SELECT count(*) = 0 FROM case_decision_evidence));
SELECT public.s3d5_expect('fail-closed empty org sees 0 media_evidence', (SELECT count(*) = 0 FROM media_evidence));
SELECT public.s3d5_expect('fail-closed empty org sees 0 sprint4_eval_query', (SELECT count(*) = 0 FROM sprint4_eval_query));

SELECT set_config('app.current_org_id', 'bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb', true);
SELECT public.s3d5_expect('Org B sees 0 of Org A operational_case',
    (SELECT count(*) = 0 FROM operational_case WHERE organization_id = 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa'));
SELECT public.s3d5_expect('Org B sees 0 of Org A historical_case',
    (SELECT count(*) = 0 FROM historical_case WHERE organization_id = 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa'));
SELECT public.s3d5_expect('Org B sees 0 of Org A media_evidence',
    (SELECT count(*) = 0 FROM media_evidence WHERE organization_id = 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa'));
SELECT public.s3d5_expect('Org B sees 0 of Org A sprint4_eval_query',
    (SELECT count(*) = 0 FROM sprint4_eval_query WHERE organization_id = 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa'));
SELECT public.s3d5_expect('Org B sees only its own sprint4_eval_query row',
    (SELECT count(*) = 1 FROM sprint4_eval_query WHERE query_id = 'S3D5-EQ-B'));

DO $$
DECLARE
    n INT;
BEGIN
    UPDATE operational_case
       SET symptom_text = 'tampered by Org B'
     WHERE case_id = 'ca000001-0000-4000-8000-000000000001';
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM public.s3d5_expect('Org B UPDATE on Org A operational_case affects 0 rows', n = 0);
END $$;

SELECT public.s3d5_expect_error(
    'Org B cannot link Org A media_evidence into Org B case_decision_evidence',
    $$INSERT INTO case_decision_evidence (organization_id, decision_id, media_id)
      VALUES ('bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb',
              'db000001-0000-4000-8000-000000000001',
              'ea000001-0000-4000-8000-000000000001')$$,
    '23503'
);

SELECT public.s3d5_expect_error(
    'Org B cannot insert case_decision_history into Org A',
    $$INSERT INTO case_decision_history (organization_id, case_id, reviewer_id, reviewer_role, decision)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
              'ca000001-0000-4000-8000-000000000001',
              '20000000-0000-4000-8000-000000000002',
              'SUPERVISOR', 'APPROVED')$$,
    '42501'
);

-- ===========================================================================
-- 3. Test 2: Append-Only Enforcement (opsense_app) & guided_session_step Column Grants
-- ===========================================================================
SELECT set_config('app.current_org_id', 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', true);

SELECT public.s3d5_expect_error('opsense_app UPDATE case_decision_history denied',
    $$UPDATE case_decision_history SET comments = 'tamper'$$, '42501');
SELECT public.s3d5_expect_error('opsense_app DELETE case_decision_history denied',
    $$DELETE FROM case_decision_history$$, '42501');
SELECT public.s3d5_expect_error('opsense_app UPDATE case_decision_evidence denied',
    $$UPDATE case_decision_evidence SET evidence_note = 'tamper'$$, '42501');
SELECT public.s3d5_expect_error('opsense_app DELETE case_decision_evidence denied',
    $$DELETE FROM case_decision_evidence$$, '42501');
SELECT public.s3d5_expect_error('opsense_app UPDATE audit_log denied',
    $$UPDATE audit_log SET action = 'tamper'$$, '42501');
SELECT public.s3d5_expect_error('opsense_app DELETE audit_log denied',
    $$DELETE FROM audit_log$$, '42501');
SELECT public.s3d5_expect_error('opsense_app UPDATE transcription denied',
    $$UPDATE transcription SET transcript = 'tamper'$$, '42501');
SELECT public.s3d5_expect_error('opsense_app DELETE transcription denied',
    $$DELETE FROM transcription$$, '42501');
SELECT public.s3d5_expect_error('opsense_app DELETE operational_case denied',
    $$DELETE FROM operational_case WHERE case_id = 'ca000001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('UPDATE guided_session_step.tier denied for opsense_app',
    $$UPDATE guided_session_step SET tier = 1 WHERE session_step_id = 'aa900001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('UPDATE guided_session_step.requires_supervisor_approval denied for opsense_app',
    $$UPDATE guided_session_step SET requires_supervisor_approval = FALSE WHERE session_step_id = 'aa900001-0000-4000-8000-000000000001'$$, '42501');

DO $$
BEGIN
    IF to_regclass('public.schema_migrations') IS NOT NULL THEN
        PERFORM public.s3d5_expect_error(
            'opsense_app cannot SELECT from schema_migrations (020)',
            $q$SELECT 1 FROM public.schema_migrations LIMIT 1$q$,
            '42501'
        );
    ELSE
        RAISE NOTICE 'SKIP [opsense_app cannot SELECT from schema_migrations]: table not present';
    END IF;
END $$;

UPDATE guided_session_step
   SET technician_result = 'ABNORMAL',
       measurement_json = '{"pitting_mm": 0.4}'::jsonb,
       technician_notes = 'Outer race spalling visible after LOTO'
 WHERE session_step_id = 'aa900001-0000-4000-8000-000000000001';

SELECT public.s3d5_expect(
    'guided_session_step permits technician result/measurement/note updates cleanly',
    (SELECT technician_result = 'ABNORMAL' AND technician_notes = 'Outer race spalling visible after LOTO'
       FROM guided_session_step
      WHERE session_step_id = 'aa900001-0000-4000-8000-000000000001')
);

-- ===========================================================================
-- 4. Test 3: Self-Approval Block & Anti-Rubber-Stamp Metadata on case_decision_history
-- ===========================================================================
SELECT public.s3d5_expect_error(
    'Self-approval blocked when reviewer_id = operational_case.created_by',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, review_stage, review_cycle
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000001-0000-4000-8000-000000000001',
          '10000000-0000-4000-8000-000000000001',
          'SUPERVISOR', 'APPROVED', 1, 1
      )$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'Negative review_duration_ms rejected on case_decision_history',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, review_duration_ms
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000001-0000-4000-8000-000000000001',
          '10000000-0000-4000-8000-000000000002',
          'SUPERVISOR', 'APPROVED', -1
      )$$,
    '23514'
);

-- ===========================================================================
-- 5. Test 4: Tier 1/2 Single Approval & Mandatory Comments
-- ===========================================================================
UPDATE operational_case
   SET case_status = 'SUBMITTED'
 WHERE case_id = 'ca000001-0000-4000-8000-000000000001';

SELECT public.s3d5_expect_error(
    'REJECTED decision with NULL comments fails',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, comments
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000001-0000-4000-8000-000000000001',
          '10000000-0000-4000-8000-000000000002',
          'SUPERVISOR', 'REJECTED', NULL
      )$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'REVOKED decision with blank comments fails',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, comments
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000001-0000-4000-8000-000000000001',
          '10000000-0000-4000-8000-000000000002',
          'SUPERVISOR', 'REVOKED', '   '
      )$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'review_stage 2 rejected when required_approvals = 1',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, review_stage, review_cycle
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000001-0000-4000-8000-000000000001',
          '10000000-0000-4000-8000-000000000002',
          'SUPERVISOR', 'APPROVED', 2, 1
      )$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'SUBMITTED -> VERIFIED fails when approval_count = 0 < required_approvals',
    $$UPDATE operational_case
         SET case_status = 'VERIFIED'
       WHERE case_id = 'ca000001-0000-4000-8000-000000000001'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'SUBMITTED -> REVOKED illegal transition fails',
    $$UPDATE operational_case
         SET case_status = 'REVOKED'
       WHERE case_id = 'ca000001-0000-4000-8000-000000000001'$$,
    '23514'
);

INSERT INTO case_decision_history (
    decision_id, organization_id, case_id, reviewer_id, reviewer_role,
    decision, review_stage, review_cycle,
    audio_transcript_reviewed, outcome_validated, safety_tier_checked, review_duration_ms, edited_fields_json,
    comments
)
VALUES (
    'da100001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000001-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000002',
    'SUPERVISOR', 'APPROVED', 1, 1,
    TRUE, TRUE, TRUE, 5400, '{"symptom": {"from": "leak", "to": "seal leak"}}'::jsonb,
    'Verified against photo evidence'
);

UPDATE operational_case
   SET case_status = 'VERIFIED',
       approval_count = 1
 WHERE case_id = 'ca000001-0000-4000-8000-000000000001';

SELECT public.s3d5_expect(
    'Tier 1 single approval sets VERIFIED, stamps verified_at, promotes retrieval_eligibility, syncs historical_case & anti-rubber-stamp cols',
    (SELECT c.case_status = 'VERIFIED'
            AND c.verified_at IS NOT NULL
            AND c.retrieval_eligibility = 'eligible'
            AND h.status = 'VERIFIED'
            AND h.promoted_at IS NOT NULL
            AND d.audio_transcript_reviewed
            AND d.outcome_validated
            AND d.safety_tier_checked
            AND d.review_duration_ms = 5400
       FROM operational_case c
       JOIN historical_case h ON h.case_id = c.case_id
       JOIN case_decision_history d ON d.decision_id = 'da100001-0000-4000-8000-000000000001'
      WHERE c.case_id = 'ca000001-0000-4000-8000-000000000001')
);

-- ===========================================================================
-- 6. Test 5: Tier 3 Strict Dual Sign-Off (019), Revocation, and Resubmission Cycles
-- ===========================================================================
SELECT public.s3d5_expect_error(
    'required_approvals = 2 on TIER_2 fails chk_operational_case_tier_approvals',
    $$UPDATE operational_case
         SET required_approvals = 2
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'TIER_3 with required_approvals = 1 fails chk_operational_case_tier_approvals',
    $$INSERT INTO operational_case (
          case_id, case_reference, organization_id, equipment_class_id, subsystem_id,
          symptom_text, risk_tier, required_approvals, created_by, case_status
      ) VALUES (
          gen_random_uuid(), 'CASE-S3D5-BAD-T3',
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'EQ-S3D5-TEST',
          (SELECT subsystem_id FROM subsystem WHERE subsystem_name = 'S3D5 Test Bearing Assembly'),
          'Invalid Tier 3 single approval check', 'TIER_3', 1,
          '10000000-0000-4000-8000-000000000001', 'DRAFT'
      )$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'Updating TIER_2 to TIER_3 while keeping required_approvals = 1 fails chk_operational_case_tier_approvals',
    $$UPDATE operational_case
         SET risk_tier = 'TIER_3'
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

-- Case A2: DRAFT -> SUBMITTED -> UNDER_REVIEW (Sup 1) -> VERIFIED (Sup 2)
UPDATE operational_case
   SET case_status = 'SUBMITTED'
 WHERE case_id = 'ca000002-0000-4000-8000-000000000002';

INSERT INTO case_decision_history (
    decision_id, organization_id, case_id, reviewer_id, reviewer_role,
    decision, review_stage, review_cycle, post_repair_verified, comments
)
VALUES (
    'da200001-0000-4000-8000-000000000001',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000002-0000-4000-8000-000000000002',
    '10000000-0000-4000-8000-000000000002',
    'SUPERVISOR', 'APPROVED', 1, 1, TRUE, 'Stage 1 supervisor approval'
);

UPDATE operational_case
   SET case_status = 'UNDER_REVIEW',
       approval_count = 1
 WHERE case_id = 'ca000002-0000-4000-8000-000000000002';

SELECT public.s3d5_expect(
    'Tier 3 Stage 1 moves case to UNDER_REVIEW with approval_count = 1 and syncs historical_case',
    (SELECT c.case_status = 'UNDER_REVIEW' AND c.approval_count = 1 AND h.status = 'UNDER_REVIEW'
       FROM operational_case c
       JOIN historical_case h ON h.case_id = c.case_id
      WHERE c.case_id = 'ca000002-0000-4000-8000-000000000002')
);

SELECT public.s3d5_expect_error(
    'UNDER_REVIEW -> VERIFIED fails with only 1 of 2 approvals',
    $$UPDATE operational_case
         SET case_status = 'VERIFIED'
       WHERE case_id = 'ca000002-0000-4000-8000-000000000002'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'Same supervisor cannot approve Stage 2 in same review_cycle',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, review_stage, review_cycle
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000002-0000-4000-8000-000000000002',
          '10000000-0000-4000-8000-000000000002',
          'SUPERVISOR', 'APPROVED', 2, 1
      )$$,
    '23505'
);

SELECT public.s3d5_expect_error(
    'Different reviewer cannot duplicate Stage 1 approval in same review_cycle',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, review_stage, review_cycle
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000002-0000-4000-8000-000000000002',
          '10000000-0000-4000-8000-000000000003',
          'RELIABILITY_ENGINEER', 'APPROVED', 1, 1
      )$$,
    '23505'
);

INSERT INTO case_decision_history (
    decision_id, organization_id, case_id, reviewer_id, reviewer_role,
    decision, review_stage, review_cycle, post_repair_verified, comments
)
VALUES (
    'da200002-0000-4000-8000-000000000002',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000002-0000-4000-8000-000000000002',
    '10000000-0000-4000-8000-000000000003',
    'RELIABILITY_ENGINEER', 'APPROVED', 2, 1, TRUE, 'Stage 2 Tier 3 sign-off'
);

UPDATE operational_case
   SET case_status = 'VERIFIED',
       approval_count = 2
 WHERE case_id = 'ca000002-0000-4000-8000-000000000002';

SELECT public.s3d5_expect(
    'Tier 3 Stage 2 moves case to VERIFIED with approval_count = 2 and syncs historical_case',
    (SELECT c.case_status = 'VERIFIED'
            AND c.approval_count = 2
            AND c.retrieval_eligibility = 'eligible'
            AND h.status = 'VERIFIED'
       FROM operational_case c
       JOIN historical_case h ON h.case_id = c.case_id
      WHERE c.case_id = 'ca000002-0000-4000-8000-000000000002')
);

-- ===========================================================================
-- 7. Test 6: Evidence & Media Security (017)
-- ===========================================================================
SELECT public.s3d5_expect_error(
    'media_evidence rejects > 10485760 bytes',
    $$INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri, size_bytes)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'ca000001-0000-4000-8000-000000000001',
              'photo', 'media/too_big.jpg', 10485761)$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'media_evidence rejects bad sha256',
    $$INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri, sha256)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'ca000001-0000-4000-8000-000000000001',
              'photo', 'media/bad_hash.jpg', 'not-a-valid-sha256')$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'media_evidence rejects disallowed MIME type',
    $$INSERT INTO media_evidence (organization_id, case_id, media_type, storage_uri, mime_type)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'ca000001-0000-4000-8000-000000000001',
              'photo', 'media/bad_mime.exe', 'application/x-msdownload')$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'recording rejects > 10485760 bytes',
    $$INSERT INTO recording (organization_id, client_recording_id, uploaded_by, mime_type, size_bytes, sha256, storage_uri)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', gen_random_uuid(), 'tech', 'audio/wav', 10485761, repeat('d', 64), 'org-a/big.wav')$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'draft_attachment rejects > 10485760 bytes',
    $$INSERT INTO draft_attachment (
          organization_id, draft_id, client_attachment_key, media_type, file_name, mime_type, size_bytes, sha256, storage_uri, uploaded_by
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'da000001-0000-4000-8000-000000000001',
          'too-big', 'photo', 'big.jpg', 'image/jpeg', 10485761, repeat('e', 64), 'attachments/big.jpg',
          '10000000-0000-4000-8000-000000000001'
      )$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'case_decision_evidence rejects 0 evidence refs',
    $$INSERT INTO case_decision_evidence (organization_id, decision_id)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'da100001-0000-4000-8000-000000000001')$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'case_decision_evidence rejects 2 evidence refs',
    $$INSERT INTO case_decision_evidence (organization_id, decision_id, media_id, attachment_id)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'da100001-0000-4000-8000-000000000001',
              'ea000001-0000-4000-8000-000000000001', 'fa000001-0000-4000-8000-000000000001')$$,
    '23514'
);

INSERT INTO case_decision_evidence (organization_id, decision_id, media_id, evidence_note)
VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'da100001-0000-4000-8000-000000000001',
        'ea000001-0000-4000-8000-000000000001', 'Photo evidence');

INSERT INTO case_decision_evidence (organization_id, decision_id, attachment_id, evidence_note)
VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'da100001-0000-4000-8000-000000000001',
        'fa000001-0000-4000-8000-000000000001', 'PDF report attachment');

INSERT INTO case_decision_evidence (organization_id, decision_id, recording_id, evidence_note)
VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'da100001-0000-4000-8000-000000000001',
        'aa000001-0000-4000-8000-000000000001', 'Voice recording evidence');

SELECT public.s3d5_expect(
    'case_decision_evidence accepted 1 media + 1 attachment + 1 recording link',
    (SELECT count(*) = 3
       FROM case_decision_evidence
      WHERE decision_id = 'da100001-0000-4000-8000-000000000001')
);

SELECT public.s3d5_expect_error(
    'case_decision_evidence rejects duplicate media link for same decision',
    $$INSERT INTO case_decision_evidence (organization_id, decision_id, media_id)
      VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'da100001-0000-4000-8000-000000000001',
              'ea000001-0000-4000-8000-000000000001')$$,
    '23505'
);

-- ===========================================================================
-- 8. Test 7 & Test 5 (cont.): Hybrid Search, Provenance, Revocation, Resubmit (019)
-- ===========================================================================
SELECT public.s3d5_expect_error(
    'chk_embedding_not_mock rejects mock model',
    $$UPDATE historical_case
         SET embedding = (SELECT ('[' || array_to_string(array_fill(0.05::float4, ARRAY[384]), ',') || ']')::vector),
             embedding_model = 'mock-hashing-model',
             embedding_dimension = 384,
             embedding_text_sha256 = repeat('a', 64)
       WHERE case_id = 'ca000002-0000-4000-8000-000000000002'$$,
    '23514'
);

UPDATE historical_case
   SET embedding = (SELECT ('[' || array_to_string(array_fill(0.05::float4, ARRAY[384]), ',') || ']')::vector),
       embedding_model = 'intfloat/multilingual-e5-small',
       embedding_dimension = 384,
       embedding_text_sha256 = repeat('a', 64),
       embedding_text_version = 'symptom-side-v2',
       embedded_at = now()
 WHERE case_id = 'ca000002-0000-4000-8000-000000000002';

SELECT public.s3d5_expect(
    'Verified hybrid search (<=> cosine + search_tsv) finds Case A2',
    (SELECT count(*) = 1
       FROM historical_case h
       JOIN operational_case c ON c.case_id = h.case_id
      WHERE h.case_id = 'ca000002-0000-4000-8000-000000000002'
        AND h.status = 'VERIFIED'
        AND h.embedding IS NOT NULL
        AND h.embedding_model = 'intfloat/multilingual-e5-small'
        AND c.case_status = 'VERIFIED'
        AND c.retrieval_eligibility = 'eligible'
        AND c.deleted_at IS NULL
        AND c.search_tsv @@ plainto_tsquery('simple', 'SKF6310 overheat')
        AND (1 - (h.embedding <=> (SELECT ('[' || array_to_string(array_fill(0.05::float4, ARRAY[384]), ',') || ']')::vector))) > 0.99)
);

-- Unverified soft-delete does NOT violate lifecycle trigger (016/019)
UPDATE operational_case
   SET deleted_at = NOW()
 WHERE case_id = 'ca000004-0000-4000-8000-000000000004';

SELECT public.s3d5_expect(
    'Unverified soft-delete marks deleted_at and retrieval_eligibility = excluded without illegal REVOKED transition',
    (SELECT deleted_at IS NOT NULL AND case_status = 'DRAFT' AND retrieval_eligibility = 'excluded'
       FROM operational_case
      WHERE case_id = 'ca000004-0000-4000-8000-000000000004')
);

INSERT INTO case_decision_history (
    decision_id, organization_id, case_id, reviewer_id, reviewer_role,
    decision, review_stage, review_cycle, comments
)
VALUES (
    'da200003-0000-4000-8000-000000000003',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000002-0000-4000-8000-000000000002',
    '10000000-0000-4000-8000-000000000002',
    'SUPERVISOR', 'REVOKED', 1, 1, 'Field test found unsafe LOTO sequence'
);

UPDATE operational_case
   SET case_status = 'REVOKED'
 WHERE case_id = 'ca000002-0000-4000-8000-000000000002';

SELECT public.s3d5_expect(
    'Revocation forces excluded, stamps revoked_at, syncs historical_case, and drops Case A2 from hybrid search',
    (SELECT c.case_status = 'REVOKED'
            AND c.retrieval_eligibility = 'excluded'
            AND c.revoked_at IS NOT NULL
            AND h.status = 'REVOKED'
       FROM operational_case c
       JOIN historical_case h ON h.case_id = c.case_id
      WHERE c.case_id = 'ca000002-0000-4000-8000-000000000002')
    AND NOT EXISTS (
        SELECT 1
          FROM historical_case h
          JOIN operational_case c ON c.case_id = h.case_id
         WHERE h.case_id = 'ca000002-0000-4000-8000-000000000002'
           AND h.status = 'VERIFIED'
           AND h.embedding IS NOT NULL
           AND c.case_status = 'VERIFIED'
           AND c.retrieval_eligibility = 'eligible'
           AND c.deleted_at IS NULL
    )
    AND NOT EXISTS (
        SELECT 1
          FROM operational_case c
         WHERE c.case_id = 'ca000002-0000-4000-8000-000000000002'
           AND c.case_status = 'VERIFIED'
           AND c.retrieval_eligibility = 'eligible'
           AND c.deleted_at IS NULL
           AND c.search_tsv @@ plainto_tsquery('simple', 'SKF6310 overheat')
    )
);

SELECT public.s3d5_expect_error(
    'Direct REVOKED -> VERIFIED transition is prohibited',
    $$UPDATE operational_case
         SET case_status = 'VERIFIED'
       WHERE case_id = 'ca000002-0000-4000-8000-000000000002'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'REVOKED -> SUBMITTED fails if revoked_at is not cleared',
    $$UPDATE operational_case
         SET case_status = 'SUBMITTED',
             review_cycle = review_cycle + 1,
             approval_count = 0
       WHERE case_id = 'ca000002-0000-4000-8000-000000000002'$$,
    '23514'
);

-- REJECTED -> DRAFT -> SUBMITTED cycle 2 flow on Case A3 (019)
UPDATE operational_case
   SET case_status = 'SUBMITTED'
 WHERE case_id = 'ca000003-0000-4000-8000-000000000003';

SELECT public.s3d5_expect(
    'DRAFT -> SUBMITTED keeps review_cycle = 1, approval_count = 0, verified_at IS NULL, and retrieval_eligibility = excluded',
    (SELECT case_status = 'SUBMITTED'
            AND review_cycle = 1
            AND approval_count = 0
            AND verified_at IS NULL
            AND retrieval_eligibility = 'excluded'
       FROM operational_case
      WHERE case_id = 'ca000003-0000-4000-8000-000000000003')
);

INSERT INTO case_decision_history (
    organization_id, case_id, reviewer_id, reviewer_role,
    decision, review_stage, review_cycle, comments
)
VALUES (
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000003-0000-4000-8000-000000000003',
    '10000000-0000-4000-8000-000000000002',
    'SUPERVISOR', 'REJECTED', 1, 1, 'Need alignment tolerance values'
);

UPDATE operational_case
   SET case_status = 'REJECTED'
 WHERE case_id = 'ca000003-0000-4000-8000-000000000003';

SELECT public.s3d5_expect(
    'REJECTED forces retrieval_eligibility = excluded',
    (SELECT retrieval_eligibility = 'excluded' FROM operational_case WHERE case_id = 'ca000003-0000-4000-8000-000000000003')
);

SELECT public.s3d5_expect_error(
    'Direct REJECTED -> SUBMITTED is prohibited (must pass through DRAFT)',
    $$UPDATE operational_case
         SET case_status = 'SUBMITTED',
             review_cycle = review_cycle + 1,
             approval_count = 0
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'REJECTED -> DRAFT rejects non-adjacent review_cycle increment',
    $$UPDATE operational_case
         SET case_status = 'DRAFT',
             review_cycle = review_cycle + 2
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'REJECTED -> DRAFT rejects non-zero approval_count',
    $$UPDATE operational_case
         SET case_status = 'DRAFT',
             approval_count = 1
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

-- Reopen REJECTED -> DRAFT (auto-increments review_cycle 1 -> 2 and resets approval_count to 0)
UPDATE operational_case
   SET case_status = 'DRAFT'
 WHERE case_id = 'ca000003-0000-4000-8000-000000000003';

SELECT public.s3d5_expect(
    'REJECTED -> DRAFT increments review_cycle (1 -> 2), resets approval_count = 0, clears verified_at, and sets excluded',
    (SELECT case_status = 'DRAFT'
            AND review_cycle = 2
            AND approval_count = 0
            AND verified_at IS NULL
            AND retrieval_eligibility = 'excluded'
       FROM operational_case
      WHERE case_id = 'ca000003-0000-4000-8000-000000000003')
);

SELECT public.s3d5_expect_error(
    'Decreasing review_cycle on any update is rejected',
    $$UPDATE operational_case
         SET review_cycle = review_cycle - 1
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'DRAFT -> DRAFT cannot bump review_cycle',
    $$UPDATE operational_case
         SET case_status = 'DRAFT',
             review_cycle = review_cycle + 1
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

SELECT public.s3d5_expect_error(
    'DRAFT -> DRAFT cannot set non-zero approval_count',
    $$UPDATE operational_case
         SET case_status = 'DRAFT',
             approval_count = 1
       WHERE case_id = 'ca000003-0000-4000-8000-000000000003'$$,
    '23514'
);

-- Edit DRAFT -> DRAFT
UPDATE operational_case
   SET case_status = 'DRAFT',
       symptom_text = 'Excessive axial vibration near pump coupling (offset 0.18 mm)'
 WHERE case_id = 'ca000003-0000-4000-8000-000000000003';

SELECT public.s3d5_expect(
    'DRAFT -> DRAFT edit preserves review_cycle = 2, approval_count = 0, and retrieval_eligibility = excluded',
    (SELECT case_status = 'DRAFT'
            AND review_cycle = 2
            AND approval_count = 0
            AND retrieval_eligibility = 'excluded'
       FROM operational_case
      WHERE case_id = 'ca000003-0000-4000-8000-000000000003')
);

-- Resubmit DRAFT -> SUBMITTED (stays in review_cycle = 2)
UPDATE operational_case
   SET case_status = 'SUBMITTED'
 WHERE case_id = 'ca000003-0000-4000-8000-000000000003';

SELECT public.s3d5_expect(
    'DRAFT -> SUBMITTED keeps review_cycle = 2, approval_count = 0, verified_at IS NULL, and retrieval_eligibility = excluded',
    (SELECT case_status = 'SUBMITTED'
            AND review_cycle = 2
            AND approval_count = 0
            AND verified_at IS NULL
            AND retrieval_eligibility = 'excluded'
       FROM operational_case
      WHERE case_id = 'ca000003-0000-4000-8000-000000000003')
);

SELECT public.s3d5_expect_error(
    'Stale review_cycle = 1 decision rejected when case is in review_cycle = 2',
    $$INSERT INTO case_decision_history (
          organization_id, case_id, reviewer_id, reviewer_role, decision, review_stage, review_cycle
      ) VALUES (
          'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
          'ca000003-0000-4000-8000-000000000003',
          '10000000-0000-4000-8000-000000000002',
          'SUPERVISOR', 'APPROVED', 1, 1
      )$$,
    '23514'
);

INSERT INTO case_decision_history (
    organization_id, case_id, reviewer_id, reviewer_role,
    decision, review_stage, review_cycle, comments
)
VALUES (
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa',
    'ca000003-0000-4000-8000-000000000003',
    '10000000-0000-4000-8000-000000000002',
    'SUPERVISOR', 'APPROVED', 1, 2, 'Resubmission approved after tolerance added'
);

UPDATE operational_case
   SET case_status = 'VERIFIED',
       approval_count = 1
 WHERE case_id = 'ca000003-0000-4000-8000-000000000003';

SELECT public.s3d5_expect(
    'Cycle 2 approval transitions REJECTED -> DRAFT -> SUBMITTED -> VERIFIED with eligible status',
    (SELECT case_status = 'VERIFIED'
            AND review_cycle = 2
            AND verified_at IS NOT NULL
            AND retrieval_eligibility = 'eligible'
       FROM operational_case
      WHERE case_id = 'ca000003-0000-4000-8000-000000000003')
);

-- Also verify TIER_3 Stage 1 approved -> Stage 2 REJECTED -> REJECTED -> DRAFT auto-resets approval_count (1 -> 0) and cycle (1 -> 2)
-- Uses Case A5 (ca000005-...) so Track B's soft-delete Case A4 (ca000004-...) stays intact.
INSERT INTO operational_case (
    case_id, case_reference, organization_id, equipment_class_id, subsystem_id,
    case_title, symptom_text, risk_tier, required_approvals, created_by, case_status
)
VALUES (
    'ca000005-0000-4000-8000-000000000005', 'CASE-S3D5-A5',
    'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'EQ-S3D5-TEST',
    (SELECT subsystem_id FROM subsystem WHERE subsystem_name = 'S3D5 Test Bearing Assembly'),
    'Tier 3 Resubmission Auto-Reset', 'Compressor surge pressure trip',
    'TIER_3', 2, '10000000-0000-4000-8000-000000000001', 'DRAFT'
);

UPDATE operational_case SET case_status = 'SUBMITTED' WHERE case_id = 'ca000005-0000-4000-8000-000000000005';
INSERT INTO case_decision_history (organization_id, case_id, reviewer_id, reviewer_role, decision, review_stage, review_cycle, comments)
VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'ca000005-0000-4000-8000-000000000005',
        '10000000-0000-4000-8000-000000000002', 'SUPERVISOR', 'APPROVED', 1, 1, 'Stage 1 pass');
UPDATE operational_case SET case_status = 'UNDER_REVIEW', approval_count = 1 WHERE case_id = 'ca000005-0000-4000-8000-000000000005';
INSERT INTO case_decision_history (organization_id, case_id, reviewer_id, reviewer_role, decision, review_stage, review_cycle, comments)
VALUES ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa', 'ca000005-0000-4000-8000-000000000005',
        '10000000-0000-4000-8000-000000000003', 'RELIABILITY_ENGINEER', 'REJECTED', 2, 1, 'Missing Stage 2 vibration plot');
UPDATE operational_case SET case_status = 'REJECTED' WHERE case_id = 'ca000005-0000-4000-8000-000000000005';
UPDATE operational_case SET case_status = 'DRAFT' WHERE case_id = 'ca000005-0000-4000-8000-000000000005';

SELECT public.s3d5_expect(
    'TIER_3 Stage 2 REJECTED -> DRAFT auto-resets approval_count (1 -> 0) and increments review_cycle (1 -> 2)',
    (SELECT case_status = 'DRAFT' AND review_cycle = 2 AND approval_count = 0 AND retrieval_eligibility = 'excluded'
       FROM operational_case
      WHERE case_id = 'ca000005-0000-4000-8000-000000000005')
);

-- ===========================================================================
-- 9. Test 8: Migration 020 Append-Only Trigger Enforcement for Table Owner/Superuser
-- ===========================================================================
RESET ROLE;

SELECT public.s3d5_expect_error('owner UPDATE audit_log blocked by 020 trigger',
    $$UPDATE public.audit_log SET action = 'owner_tamper' WHERE entity_id = 'ca000001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('owner DELETE audit_log blocked by 020 trigger',
    $$DELETE FROM public.audit_log WHERE entity_id = 'ca000001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('owner UPDATE case_decision_history blocked by 020 trigger',
    $$UPDATE public.case_decision_history SET comments = 'owner_tamper' WHERE decision_id = 'da100001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('owner DELETE case_decision_history blocked by 020 trigger',
    $$DELETE FROM public.case_decision_history WHERE decision_id = 'da100001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('owner UPDATE case_decision_evidence blocked by 020 trigger',
    $$UPDATE public.case_decision_evidence SET evidence_note = 'owner_tamper' WHERE decision_id = 'da100001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('owner DELETE case_decision_evidence blocked by 020 trigger',
    $$DELETE FROM public.case_decision_evidence WHERE decision_id = 'da100001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('owner UPDATE transcription blocked by 020 trigger',
    $$UPDATE public.transcription SET transcript = 'owner_tamper' WHERE transcription_id = '7a000001-0000-4000-8000-000000000001'$$, '42501');
SELECT public.s3d5_expect_error('owner DELETE transcription blocked by 020 trigger',
    $$DELETE FROM public.transcription WHERE transcription_id = '7a000001-0000-4000-8000-000000000001'$$, '42501');

SELECT 'ALL SPRINT 3 DOMAIN 5 DATABASE CHECKS PASSED' AS result;
ROLLBACK;
