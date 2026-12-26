-- verify_rls_all_26_tables.sql — DB-02 / TEN-01 / TEN-02 Full 26-Table RLS Audit
-- Runs strictly as least-privilege role opsense_app against a seeded 001–021 database.
-- All temporary fixtures run inside ONE transaction ending in ROLLBACK.
--
-- Checks:
--   1. Role privilege guard (rolsuper = false, rolbypassrls = false) + schema_migrations denied (42501)
--   2. Catalog guard: exactly 26 tables in public with ENABLE + FORCE ROW LEVEL SECURITY
--   3. Dynamic 26-table SELECT checks:
--        - Empty app.current_org_id ('') returns 0 rows on ALL 26 tables
--        - Demo Org context returns 0 Plant B rows on ALL 26 tables
--          (direct organization_id for 20 tables; Plant B case_id array for 6 child tables)
--   4. Cross-tenant INSERT (42501), cross-tenant org-reassignment UPDATE (42501),
--      and blind foreign-row UPDATE (0 rows affected / 42501) on 6 core tables:
--        operational_case, historical_case, technician_draft, guided_step_approval, recording, app_user
--
-- Usage:
--   psql "$OPSENSE_APP_DATABASE_URL" -v ON_ERROR_STOP=1 -f database/scripts/verify_rls_all_26_tables.sql

\set ON_ERROR_STOP on

BEGIN;

DO $$
DECLARE
    v_role              TEXT := current_user;
    v_rolsuper          BOOLEAN;
    v_rolbypassrls      BOOLEAN;
    v_rls_count         INTEGER;
    v_non_rls_count     INTEGER;
    v_demo_org          UUID;
    v_plant_b           UUID;
    v_plant_b_cases     UUID[];
    v_tbl               RECORD;
    v_cnt               BIGINT;
    v_rows_affected     INTEGER;
    v_empty_pass        INTEGER := 0;
    v_xread_pass        INTEGER := 0;
    v_xwrite_pass       INTEGER := 0;
    v_demo_user_id      UUID := 'f1000000-0000-4000-8000-000000000001';
    v_demo_case_id      UUID := 'f2000000-0000-4000-8000-000000000001';
    v_demo_draft_id     UUID := 'f3000000-0000-4000-8000-000000000001';
    v_demo_rec_id       UUID := 'f4000000-0000-4000-8000-000000000001';
    v_demo_gsa_id       UUID := 'f5000000-0000-4000-8000-000000000001';
    v_blocked           BOOLEAN;
BEGIN
    -- -----------------------------------------------------------------------
    -- 1. Role privilege & schema_migrations denial checks
    -- -----------------------------------------------------------------------
    SELECT rolsuper, rolbypassrls INTO v_rolsuper, v_rolbypassrls
      FROM pg_roles
     WHERE rolname = v_role;
    IF v_rolsuper IS DISTINCT FROM FALSE OR v_rolbypassrls IS DISTINCT FROM FALSE THEN
        RAISE EXCEPTION 'FAIL [DB-02 role]: % must have rolsuper=false and rolbypassrls=false', v_role;
    END IF;
    RAISE NOTICE 'PASS [DB-02 role]: % (rolsuper=false, rolbypassrls=false)', v_role;

    v_blocked := FALSE;
    BEGIN
        PERFORM 1 FROM public.schema_migrations LIMIT 1;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := TRUE;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'FAIL [DB-02 schema_migrations]: SELECT succeeded for % (expected 42501)', v_role;
    END IF;
    RAISE NOTICE 'PASS [DB-02 schema_migrations]: SELECT denied with 42501';

    -- -----------------------------------------------------------------------
    -- 2. Catalog assertion: exactly 26 tables with ENABLE + FORCE RLS
    -- -----------------------------------------------------------------------
    SELECT count(*) FILTER (WHERE c.relrowsecurity AND c.relforcerowsecurity),
           count(*) FILTER (WHERE NOT c.relrowsecurity)
      INTO v_rls_count, v_non_rls_count
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public'
       AND c.relkind = 'r';

    IF v_rls_count <> 26 THEN
        RAISE EXCEPTION 'FAIL [DB-02 catalog]: expected 26 FORCE RLS tables, found %', v_rls_count;
    END IF;
    RAISE NOTICE 'PASS [DB-02 catalog]: 26 FORCE RLS tables, % non-RLS shared/internal tables', v_non_rls_count;

    -- Resolve tenant UUIDs via SECURITY DEFINER signup_org_id()
    v_demo_org := signup_org_id('Demo Org');
    v_plant_b  := signup_org_id('Utility Plant B (RLS Tenant)');
    IF v_demo_org IS NULL OR v_plant_b IS NULL OR v_demo_org = v_plant_b THEN
        RAISE EXCEPTION 'FAIL [DB-02 setup]: could not resolve distinct Demo Org and Utility Plant B UUIDs';
    END IF;

    -- Gather Plant B case_ids under Plant B context so child-table checks are non-vacuous
    PERFORM set_config('app.current_org_id', v_plant_b::text, true);
    SELECT COALESCE(array_agg(case_id), '{}'::uuid[])
      INTO v_plant_b_cases
      FROM public.operational_case;
    IF COALESCE(array_length(v_plant_b_cases, 1), 0) = 0 THEN
        RAISE EXCEPTION 'FAIL [DB-02 setup]: expected seeded Utility Plant B operational_case rows (> 0)';
    END IF;
    RAISE NOTICE 'PASS [DB-02 setup]: collected % Plant B case_id(s) for child-table cross-tenant checks',
        array_length(v_plant_b_cases, 1);

    -- -----------------------------------------------------------------------
    -- 3a. Empty / unset org context: ALL 26 FORCE RLS tables must return 0
    -- -----------------------------------------------------------------------
    PERFORM set_config('app.current_org_id', '', true);
    FOR v_tbl IN
        SELECT c.relname AS table_name
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relkind = 'r'
           AND c.relrowsecurity
           AND c.relforcerowsecurity
         ORDER BY c.relname
    LOOP
        EXECUTE format('SELECT count(*) FROM public.%I', v_tbl.table_name) INTO v_cnt;
        IF v_cnt <> 0 THEN
            RAISE EXCEPTION 'FAIL [TEN-01 empty ctx]: table % returned % rows (expected 0)', v_tbl.table_name, v_cnt;
        END IF;
        v_empty_pass := v_empty_pass + 1;
        RAISE NOTICE 'PASS [TEN-01 empty ctx] %: 0 rows', v_tbl.table_name;
    END LOOP;

    -- -----------------------------------------------------------------------
    -- 3b. Demo Org context: ALL 26 FORCE RLS tables must expose 0 Plant B rows
    -- -----------------------------------------------------------------------
    PERFORM set_config('app.current_org_id', v_demo_org::text, true);
    FOR v_tbl IN
        SELECT c.relname AS table_name,
               EXISTS (
                   SELECT 1 FROM information_schema.columns col
                    WHERE col.table_schema = 'public'
                      AND col.table_name = c.relname
                      AND col.column_name = 'organization_id'
               ) AS has_org_id,
               EXISTS (
                   SELECT 1 FROM information_schema.columns col
                    WHERE col.table_schema = 'public'
                      AND col.table_name = c.relname
                      AND col.column_name = 'case_id'
               ) AS has_case_id
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relkind = 'r'
           AND c.relrowsecurity
           AND c.relforcerowsecurity
         ORDER BY c.relname
    LOOP
        IF v_tbl.has_org_id THEN
            EXECUTE format('SELECT count(*) FROM public.%I WHERE organization_id = $1', v_tbl.table_name)
               INTO v_cnt USING v_plant_b;
        ELSIF v_tbl.has_case_id THEN
            EXECUTE format('SELECT count(*) FROM public.%I WHERE case_id = ANY($1)', v_tbl.table_name)
               INTO v_cnt USING v_plant_b_cases;
        ELSE
            RAISE EXCEPTION 'FAIL [TEN-01 xread]: table % has neither organization_id nor case_id', v_tbl.table_name;
        END IF;

        IF v_cnt <> 0 THEN
            RAISE EXCEPTION 'FAIL [TEN-01 xread]: Demo Org saw % Plant B row(s) in %', v_cnt, v_tbl.table_name;
        END IF;
        v_xread_pass := v_xread_pass + 1;
        RAISE NOTICE 'PASS [TEN-01 xread] %: 0 Plant B rows (%)',
            v_tbl.table_name, CASE WHEN v_tbl.has_org_id THEN 'organization_id' ELSE 'parent case_id' END;
    END LOOP;

    -- -----------------------------------------------------------------------
    -- 4. TEN-02 Cross-Tenant INSERT & UPDATE negative checks (6 core tables)
    -- -----------------------------------------------------------------------
    -- Seed valid Demo Org fixtures inside this rolled-back transaction
    INSERT INTO public.app_user (user_id, organization_id, full_name, email, password_hash, role)
    VALUES (v_demo_user_id, v_demo_org, 'DB02 Audit User', 'db02-audit@test.local', 'hash-placeholder', 'TECHNICIAN');

    INSERT INTO public.operational_case (case_id, case_reference, organization_id, equipment_class_id, symptom_text, created_by)
    VALUES (v_demo_case_id, 'DB02-DEMO-CASE', v_demo_org, 'EQ-PUMP', 'DB02 fixture symptom', v_demo_user_id);

    INSERT INTO public.historical_case (case_id, organization_id, equipment_class_id, status)
    VALUES (v_demo_case_id, v_demo_org, 'EQ-PUMP', 'DRAFT');

    INSERT INTO public.technician_draft (draft_id, organization_id, client_draft_id, created_by, capture_mode, symptom)
    VALUES (v_demo_draft_id, v_demo_org, gen_random_uuid(), v_demo_user_id, 'text', 'DB02 draft fixture');

    INSERT INTO public.recording (recording_id, organization_id, client_recording_id, uploaded_by, mime_type, size_bytes, sha256, storage_uri)
    VALUES (v_demo_rec_id, v_demo_org, gen_random_uuid(), v_demo_user_id::text, 'audio/wav', 1024, repeat('a', 64), 'demo/db02.wav');

    INSERT INTO public.guided_step_approval (approval_id, organization_id, case_id, step_order, requested_by)
    VALUES (v_demo_gsa_id, v_demo_org, v_demo_case_id, 1, v_demo_user_id);

    -- 4a. operational_case
    v_blocked := FALSE;
    BEGIN
        INSERT INTO public.operational_case (case_reference, organization_id, equipment_class_id, symptom_text)
        VALUES ('DB02-X-INSERT', v_plant_b, 'EQ-PUMP', 'Cross-tenant insert probe');
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 INSERT operational_case]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    v_blocked := FALSE;
    BEGIN
        UPDATE public.operational_case SET organization_id = v_plant_b WHERE case_id = v_demo_case_id;
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE reassign operational_case]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    UPDATE public.operational_case SET symptom_text = 'tampered' WHERE organization_id = v_plant_b;
    GET DIAGNOSTICS v_rows_affected = ROW_COUNT;
    IF v_rows_affected <> 0 THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE foreign operational_case]: affected % rows', v_rows_affected; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;
    RAISE NOTICE 'PASS [TEN-02] operational_case: INSERT 42501, reassign UPDATE 42501, foreign UPDATE 0 rows';

    -- 4b. historical_case
    v_blocked := FALSE;
    BEGIN
        INSERT INTO public.historical_case (case_id, organization_id, equipment_class_id, status)
        VALUES (gen_random_uuid(), v_plant_b, 'EQ-PUMP', 'DRAFT');
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 INSERT historical_case]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    v_blocked := FALSE;
    BEGIN
        UPDATE public.historical_case SET organization_id = v_plant_b WHERE case_id = v_demo_case_id;
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE reassign historical_case]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    UPDATE public.historical_case SET status = 'DRAFT' WHERE organization_id = v_plant_b;
    GET DIAGNOSTICS v_rows_affected = ROW_COUNT;
    IF v_rows_affected <> 0 THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE foreign historical_case]: affected % rows', v_rows_affected; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;
    RAISE NOTICE 'PASS [TEN-02] historical_case: INSERT 42501, reassign UPDATE 42501, foreign UPDATE 0 rows';

    -- 4c. technician_draft
    v_blocked := FALSE;
    BEGIN
        INSERT INTO public.technician_draft (organization_id, client_draft_id, created_by, capture_mode, symptom)
        VALUES (v_plant_b, gen_random_uuid(), v_demo_user_id, 'text', 'Cross-tenant draft');
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 INSERT technician_draft]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    v_blocked := FALSE;
    BEGIN
        UPDATE public.technician_draft SET organization_id = v_plant_b WHERE draft_id = v_demo_draft_id;
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE reassign technician_draft]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    UPDATE public.technician_draft SET symptom = 'tampered' WHERE organization_id = v_plant_b;
    GET DIAGNOSTICS v_rows_affected = ROW_COUNT;
    IF v_rows_affected <> 0 THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE foreign technician_draft]: affected % rows', v_rows_affected; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;
    RAISE NOTICE 'PASS [TEN-02] technician_draft: INSERT 42501, reassign UPDATE 42501, foreign UPDATE 0 rows';

    -- 4d. guided_step_approval
    v_blocked := FALSE;
    BEGIN
        INSERT INTO public.guided_step_approval (organization_id, case_id, step_order, requested_by)
        VALUES (v_plant_b, v_plant_b_cases[1], 1, v_demo_user_id);
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 INSERT guided_step_approval]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    v_blocked := FALSE;
    BEGIN
        UPDATE public.guided_step_approval SET organization_id = v_plant_b WHERE approval_id = v_demo_gsa_id;
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE reassign guided_step_approval]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    UPDATE public.guided_step_approval SET decision_note = 'tampered' WHERE organization_id = v_plant_b;
    GET DIAGNOSTICS v_rows_affected = ROW_COUNT;
    IF v_rows_affected <> 0 THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE foreign guided_step_approval]: affected % rows', v_rows_affected; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;
    RAISE NOTICE 'PASS [TEN-02] guided_step_approval: INSERT 42501, reassign UPDATE 42501, foreign UPDATE 0 rows';

    -- 4e. recording
    v_blocked := FALSE;
    BEGIN
        INSERT INTO public.recording (organization_id, client_recording_id, uploaded_by, mime_type, size_bytes, sha256, storage_uri)
        VALUES (v_plant_b, gen_random_uuid(), v_demo_user_id::text, 'audio/wav', 1024, repeat('b', 64), 'plant-b/x.wav');
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 INSERT recording]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    v_blocked := FALSE;
    BEGIN
        UPDATE public.recording SET organization_id = v_plant_b WHERE recording_id = v_demo_rec_id;
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE reassign recording]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    UPDATE public.recording SET storage_uri = 'tampered' WHERE organization_id = v_plant_b;
    GET DIAGNOSTICS v_rows_affected = ROW_COUNT;
    IF v_rows_affected <> 0 THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE foreign recording]: affected % rows', v_rows_affected; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;
    RAISE NOTICE 'PASS [TEN-02] recording: INSERT 42501, reassign UPDATE 42501, foreign UPDATE 0 rows';

    -- 4f. app_user (SELECT+INSERT only for opsense_app; UPDATE denied by both privilege & RLS)
    v_blocked := FALSE;
    BEGIN
        INSERT INTO public.app_user (organization_id, full_name, email, password_hash, role)
        VALUES (v_plant_b, 'Cross Tenant User', 'db02-x@test.local', 'hash-placeholder', 'TECHNICIAN');
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 INSERT app_user]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    v_blocked := FALSE;
    BEGIN
        UPDATE public.app_user SET organization_id = v_plant_b WHERE user_id = v_demo_user_id;
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE reassign app_user]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;

    v_blocked := FALSE;
    BEGIN
        UPDATE public.app_user SET full_name = 'tampered' WHERE organization_id = v_plant_b;
    EXCEPTION WHEN insufficient_privilege THEN v_blocked := TRUE; END;
    IF NOT v_blocked THEN RAISE EXCEPTION 'FAIL [TEN-02 UPDATE foreign app_user]: succeeded'; END IF;
    v_xwrite_pass := v_xwrite_pass + 1;
    RAISE NOTICE 'PASS [TEN-02] app_user: INSERT 42501 (RLS), reassign UPDATE 42501 (priv), foreign UPDATE 42501 (priv)';

    -- -----------------------------------------------------------------------
    -- 5. Summary
    -- -----------------------------------------------------------------------
    IF v_empty_pass <> 26 OR v_xread_pass <> 26 OR v_xwrite_pass <> 18 THEN
        RAISE EXCEPTION 'FAIL [DB-02 summary]: empty=%/26, xread=%/26, xwrite=%/18',
            v_empty_pass, v_xread_pass, v_xwrite_pass;
    END IF;

    RAISE NOTICE 'SUMMARY [DB-02/TEN-01/TEN-02]: empty_ctx=%/26 PASS | cross_tenant_read=%/26 PASS | cross_tenant_write=%/18 PASS | total_failures=0',
        v_empty_pass, v_xread_pass, v_xwrite_pass;
    RAISE NOTICE 'ALL 26-TABLE RLS VERIFICATION CHECKS PASSED';
END $$;

ROLLBACK;
