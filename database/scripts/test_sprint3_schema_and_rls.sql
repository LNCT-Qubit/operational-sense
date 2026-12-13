-- test_sprint3_schema_and_rls.sql
-- Comprehensive Sprint 3 Schema, Anti-Rubber-Stamp, Tier 3, RLS & KB v2.0 Seed Verification Suite.
-- Run: docker exec -i opsense-db psql -U postgres -d opsense_dev < database/scripts/test_sprint3_schema_and_rls.sql
-- Every check emits PASS or FAIL as a NOTICE. Rolled back cleanly at the end.

BEGIN;

-- ---------- Setup synthetic test fixtures (superuser) ----------
INSERT INTO organization (organization_id, name) VALUES
  ('aaaaaaaa-0000-0000-0000-000000000001', 'Test Org A'),
  ('bbbbbbbb-0000-0000-0000-000000000002', 'Test Org B')
ON CONFLICT (name) DO NOTHING;

INSERT INTO equipment_class (equipment_class_id, class_name) VALUES ('EQ-TEST', 'Test Class')
ON CONFLICT (equipment_class_id) DO NOTHING;

INSERT INTO subsystem (subsystem_name) VALUES ('Test Subsystem')
ON CONFLICT (subsystem_name) DO NOTHING;

INSERT INTO class_subsystem (equipment_class_id, subsystem_id)
  SELECT 'EQ-TEST', subsystem_id FROM subsystem WHERE subsystem_name = 'Test Subsystem'
ON CONFLICT DO NOTHING;

INSERT INTO operational_case (case_reference, organization_id, equipment_class_id, symptom_text)
  VALUES ('TEST-B-1', 'bbbbbbbb-0000-0000-0000-000000000002', 'EQ-TEST', 'Org B symptom');

INSERT INTO guided_session_step (
  organization_id, case_id, step_order, tier, recommended_check, procedure_text,
  technician_result, performed_by
)
SELECT 'bbbbbbbb-0000-0000-0000-000000000002', case_id, 1, 1,
       'Org B visual seal check', 'Inspect Org B seal face from safe distance',
       'NORMAL', 'bbbbbbbb-0000-0000-0000-000000000099'::uuid
  FROM operational_case
 WHERE case_reference = 'TEST-B-1' AND organization_id = 'bbbbbbbb-0000-0000-0000-000000000002';

-- ---------- Switch to least-privilege app role as Org A ----------
SET LOCAL ROLE opsense_app;
SELECT set_config('app.current_org_id', 'aaaaaaaa-0000-0000-0000-000000000001', true);

-- T1-T6: Core operational_case RLS & DELETE denial
DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM operational_case WHERE organization_id = 'bbbbbbbb-0000-0000-0000-000000000002';
  RAISE NOTICE '% T1 read Org B cases as Org A (expect 0): %', CASE WHEN n = 0 THEN 'PASS' ELSE 'FAIL' END, n;
END $$;

DO $$
BEGIN
  INSERT INTO operational_case (case_reference, organization_id, equipment_class_id, symptom_text)
    VALUES ('TEST-A-1', 'aaaaaaaa-0000-0000-0000-000000000001', 'EQ-TEST', 'Org A symptom');
  RAISE NOTICE 'PASS T2 insert case with own organization';
EXCEPTION WHEN OTHERS THEN
  RAISE NOTICE 'FAIL T2 insert case with own organization: %', SQLERRM;
END $$;

DO $$
BEGIN
  INSERT INTO operational_case (case_reference, organization_id, equipment_class_id, symptom_text)
    VALUES ('TEST-X', 'bbbbbbbb-0000-0000-0000-000000000002', 'EQ-TEST', 'wrong org');
  RAISE NOTICE 'FAIL T3 insert with other organization was accepted';
EXCEPTION WHEN insufficient_privilege THEN
  RAISE NOTICE 'PASS T3 insert with other organization rejected';
END $$;

DO $$
DECLARE n int;
BEGIN
  UPDATE operational_case SET symptom_text = 'changed' WHERE organization_id = 'bbbbbbbb-0000-0000-0000-000000000002';
  GET DIAGNOSTICS n = ROW_COUNT;
  RAISE NOTICE '% T4 update Org B row as Org A (expect 0): %', CASE WHEN n = 0 THEN 'PASS' ELSE 'FAIL' END, n;
END $$;

DO $$
BEGIN
  UPDATE operational_case SET organization_id = 'bbbbbbbb-0000-0000-0000-000000000002' WHERE case_reference = 'TEST-A-1';
  RAISE NOTICE 'FAIL T5 moving a row to another organization was accepted';
EXCEPTION WHEN insufficient_privilege THEN
  RAISE NOTICE 'PASS T5 moving a row to another organization rejected';
END $$;

DO $$
BEGIN
  DELETE FROM operational_case WHERE case_reference = 'TEST-A-1';
  RAISE NOTICE 'FAIL T6 delete on operational_case was allowed';
EXCEPTION WHEN insufficient_privilege THEN
  RAISE NOTICE 'PASS T6 delete on operational_case denied (42501)';
END $$;

-- T7-T9: troubleshooting_step & case_status constraints
DO $$
DECLARE cid uuid;
BEGIN
  SELECT case_id INTO cid FROM operational_case WHERE case_reference = 'TEST-A-1';
  BEGIN
    INSERT INTO troubleshooting_step (case_id, step_number, tier, check_measurement, supervisor_approval_required)
      VALUES (cid, 1, 3, 'open casing', false);
    RAISE NOTICE 'FAIL T7 Tier 3 step without supervisor approval was accepted';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS T7 Tier 3 step without supervisor approval rejected (23514)';
  END;

  INSERT INTO troubleshooting_step (case_id, step_number, tier, check_measurement) VALUES (cid, 1, 1, 'look for leak');
  BEGIN
    INSERT INTO troubleshooting_step (case_id, step_number, tier, check_measurement) VALUES (cid, 1, 2, 'duplicate number');
    RAISE NOTICE 'FAIL T8 duplicate step_number was accepted';
  EXCEPTION WHEN unique_violation THEN
    RAISE NOTICE 'PASS T8 duplicate step_number rejected (23505)';
  END;

  BEGIN
    UPDATE operational_case SET case_status = 'MAYBE' WHERE case_id = cid;
    RAISE NOTICE 'FAIL T9 invalid case_status was accepted';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS T9 invalid case_status rejected (23514)';
  END;
END $$;

-- T11: asset hierarchy cycle prevention
DO $$
DECLARE r bigint; c bigint;
BEGIN
  INSERT INTO asset_node (organization_id, asset_level, asset_name)
    VALUES ('aaaaaaaa-0000-0000-0000-000000000001', 'Plant', 'Test Plant') RETURNING asset_id INTO r;
  INSERT INTO asset_node (organization_id, parent_asset_id, asset_level, asset_name)
    VALUES ('aaaaaaaa-0000-0000-0000-000000000001', r, 'Equipment', 'Test Pump') RETURNING asset_id INTO c;
  BEGIN
    UPDATE asset_node SET parent_asset_id = c WHERE asset_id = r;
    RAISE NOTICE 'FAIL T11 hierarchy cycle was accepted';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS T11 hierarchy cycle rejected (23514)';
  END;
END $$;

-- T12: guided_session_step RLS, Tier 3 gate & DELETE denial
DO $$
DECLARE
  n int;
  cid_a uuid;
BEGIN
  SELECT count(*) INTO n FROM guided_session_step WHERE organization_id = 'bbbbbbbb-0000-0000-0000-000000000002';
  RAISE NOTICE '% T12a Org A reads Org B guided_session_step (expect 0): %', CASE WHEN n = 0 THEN 'PASS' ELSE 'FAIL' END, n;

  BEGIN
    INSERT INTO guided_session_step (
      organization_id, case_id, step_order, tier, recommended_check, procedure_text,
      technician_result, performed_by
    )
    VALUES (
      'bbbbbbbb-0000-0000-0000-000000000002',
      gen_random_uuid(),
      2, 1, 'Cross-tenant check', 'Should fail RLS',
      'NORMAL', 'aaaaaaaa-0000-0000-0000-000000000099'::uuid
    );
    RAISE NOTICE 'FAIL T12b Org A insert into Org B guided_session_step was accepted';
  EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'PASS T12b Org A insert into Org B guided_session_step rejected (42501)';
  END;

  SELECT case_id INTO cid_a FROM operational_case WHERE case_reference = 'TEST-A-1';

  BEGIN
    INSERT INTO guided_session_step (
      organization_id, case_id, step_order, tier, recommended_check, procedure_text,
      requires_supervisor_approval, technician_result, performed_by
    )
    VALUES (
      'aaaaaaaa-0000-0000-0000-000000000001', cid_a, 1, 3,
      'Open bearing housing', 'Intrusive disassembly',
      FALSE, 'ABNORMAL', 'aaaaaaaa-0000-0000-0000-000000000099'::uuid
    );
    RAISE NOTICE 'FAIL T12c guided Tier 3 without requires_supervisor_approval was accepted';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS T12c guided Tier 3 without requires_supervisor_approval rejected (23514)';
  END;

  INSERT INTO guided_session_step (
    organization_id, case_id, step_order, tier, recommended_check, procedure_text,
    requires_supervisor_approval, technician_result, performed_by
  )
  VALUES (
    'aaaaaaaa-0000-0000-0000-000000000001', cid_a, 1, 1,
    'Visual grease check', 'Inspect bearing housing seal externally',
    FALSE, 'NORMAL', 'aaaaaaaa-0000-0000-0000-000000000099'::uuid
  );

  BEGIN
    DELETE FROM guided_session_step WHERE case_id = cid_a;
    RAISE NOTICE 'FAIL T12d DELETE on guided_session_step was allowed';
  EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'PASS T12d DELETE on guided_session_step denied (42501)';
  END;
END $$;

-- T13: case_verification Anti-Rubber-Stamp & Single-Decision 409 Lock
DO $$
DECLARE cid_a uuid;
BEGIN
  SELECT case_id INTO cid_a FROM operational_case WHERE case_reference = 'TEST-A-1';

  BEGIN
    INSERT INTO case_verification (
      case_id, reviewer, review_date, overall_decision,
      audio_transcript_reviewed, outcome_validated, safety_tier_checked
    )
    VALUES (cid_a, 'sup-1', CURRENT_DATE, 'APPROVED', FALSE, TRUE, TRUE);
    RAISE NOTICE 'FAIL T13a APPROVED with audio_transcript_reviewed=FALSE was accepted';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS T13a APPROVED without full checklist rejected (23514)';
  END;

  BEGIN
    INSERT INTO case_verification (
      case_id, reviewer, review_date, overall_decision, rejection_reason
    )
    VALUES (cid_a, 'sup-1', CURRENT_DATE, 'REJECTED', 'nope');
    RAISE NOTICE 'FAIL T13b REJECTED with 4-char rejection_reason was accepted';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS T13b REJECTED with <10 char reason rejected (23514)';
  END;

  INSERT INTO case_verification (
    case_id, reviewer, review_date, overall_decision,
    audio_transcript_reviewed, outcome_validated, safety_tier_checked, comments
  )
  VALUES (cid_a, 'sup-1', CURRENT_DATE, 'APPROVED', TRUE, TRUE, TRUE, 'Verified checks and transcript');

  BEGIN
    INSERT INTO case_verification (
      case_id, reviewer, review_date, overall_decision, rejection_reason
    )
    VALUES (cid_a, 'sup-2', CURRENT_DATE, 'REJECTED', 'Second conflicting decision test');
    RAISE NOTICE 'FAIL T13c second final decision for same case_id was accepted';
  EXCEPTION WHEN unique_violation THEN
    RAISE NOTICE 'PASS T13c second final decision rejected at DB level (23505)';
  END;
END $$;

-- T14: operational_case.observed_outcome Constraint
DO $$
DECLARE cid_a uuid;
BEGIN
  SELECT case_id INTO cid_a FROM operational_case WHERE case_reference = 'TEST-A-1';
  UPDATE operational_case SET observed_outcome = 'INVALID_OUTCOME' WHERE case_id = cid_a;
  RAISE NOTICE 'FAIL T14 invalid observed_outcome was accepted';
EXCEPTION WHEN check_violation THEN
  RAISE NOTICE 'PASS T14 invalid observed_outcome rejected (23514)';
END $$;

-- T10: empty tenant context fails closed
SELECT set_config('app.current_org_id', '', true);
DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM operational_case;
  RAISE NOTICE '% T10 no tenant context fails closed (expect 0): %', CASE WHEN n = 0 THEN 'PASS' ELSE 'FAIL' END, n;
END $$;

-- T15: v2.0 Seed & Quarantine Audit
RESET ROLE;
DO $$
DECLARE
  v_demo_org uuid;
  v_plant_b  uuid;
  n_total    int;
  n_demo     int;
  n_b        int;
  n_ver      int;
  n_sub      int;
  n_null_sub int;
  n_steps    int;
  n_eval     int;
BEGIN
  SELECT organization_id INTO v_demo_org FROM organization WHERE name = 'Demo Org' LIMIT 1;
  SELECT organization_id INTO v_plant_b  FROM organization WHERE name = 'Utility Plant B (RLS Tenant)' LIMIT 1;

  SELECT count(*) INTO n_total    FROM operational_case WHERE case_reference ~ '^CASE-(PUMP|MOT|COMP)-';
  SELECT count(*) INTO n_demo     FROM operational_case WHERE organization_id = v_demo_org AND case_reference ~ '^CASE-(PUMP|MOT|COMP)-';
  SELECT count(*) INTO n_b        FROM operational_case WHERE organization_id = v_plant_b  AND case_reference ~ '^CASE-(PUMP|MOT|COMP)-';
  SELECT count(*) INTO n_ver      FROM operational_case WHERE case_reference ~ '^CASE-(PUMP|MOT|COMP)-' AND case_status = 'VERIFIED' AND retrieval_eligibility = 'eligible';
  SELECT count(*) INTO n_sub      FROM operational_case WHERE case_reference ~ '^CASE-(PUMP|MOT|COMP)-' AND case_status = 'SUBMITTED' AND retrieval_eligibility = 'demo_only_until_expert_review';
  SELECT count(*) INTO n_null_sub FROM operational_case WHERE case_reference ~ '^CASE-(PUMP|MOT|COMP)-' AND subsystem_id IS NULL;
  SELECT count(*) INTO n_steps    FROM troubleshooting_step ts JOIN operational_case c ON c.case_id = ts.case_id WHERE c.case_reference ~ '^CASE-(PUMP|MOT|COMP)-';
  SELECT count(*) INTO n_eval     FROM sprint4_eval_query;

  RAISE NOTICE '% T15a v2.0 seeded operational_case total (expect 80): %', CASE WHEN n_total = 80 THEN 'PASS' ELSE 'FAIL' END, n_total;
  RAISE NOTICE '% T15b Demo Org cases (expect 65) & Plant B cases (expect 15): demo=%, plant_b=%', CASE WHEN n_demo = 65 AND n_b = 15 THEN 'PASS' ELSE 'FAIL' END, n_demo, n_b;
  RAISE NOTICE '% T15c Verified eligible (expect 70) & SUBMITTED quarantined (expect 10): verified=%, submitted=%', CASE WHEN n_ver = 70 AND n_sub = 10 THEN 'PASS' ELSE 'FAIL' END, n_ver, n_sub;
  RAISE NOTICE '% T15d Zero NULL subsystem_id on v2.0 seed cases (expect 0): %', CASE WHEN n_null_sub = 0 THEN 'PASS' ELSE 'FAIL' END, n_null_sub;
  RAISE NOTICE '% T15e Seeded troubleshooting_step count (expect 560): %', CASE WHEN n_steps = 560 THEN 'PASS' ELSE 'FAIL' END, n_steps;
  RAISE NOTICE '% T15f Seeded sprint4_eval_query count (expect 40): %', CASE WHEN n_eval = 40 THEN 'PASS' ELSE 'FAIL' END, n_eval;
END $$;

-- T15g: Verify Demo Org RLS session cannot see Plant B CASE-COMP-022
DO $$
DECLARE
  v_demo_org uuid;
  n_b_visible int;
BEGIN
  SELECT organization_id INTO v_demo_org FROM organization WHERE name = 'Demo Org' LIMIT 1;
  PERFORM set_config('app.current_org_id', v_demo_org::text, true);
  EXECUTE 'SET LOCAL ROLE opsense_app';
  SELECT count(*) INTO n_b_visible FROM operational_case WHERE case_reference = 'CASE-COMP-022';
  RAISE NOTICE '% T15g Demo Org RLS visibility of Plant B CASE-COMP-022 (expect 0): %', CASE WHEN n_b_visible = 0 THEN 'PASS' ELSE 'FAIL' END, n_b_visible;
END $$;

ROLLBACK;
