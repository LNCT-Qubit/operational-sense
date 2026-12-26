-- verify_ten03_retrieval_rls.sql — TEN-03 DB Contract Verification
-- Runs strictly as least-privilege role opsense_app against a seeded 001–021 database.
-- All test vector/status mutations execute inside ONE transaction ending in ROLLBACK.
--
-- Proves that even when retrieval SQL omits `organization_id` from WHERE, PostgreSQL RLS
-- plus canonical eligibility predicates strictly isolate tenants and return 0:
--   * cross-tenant rows
--   * quarantined (SUBMITTED) rows
--   * REVOKED rows
--   * soft-deleted (deleted_at IS NOT NULL) rows
--   * NULL-embedding rows
--
-- Usage:
--   psql "$OPSENSE_APP_DATABASE_URL" -v ON_ERROR_STOP=1 -f database/scripts/verify_ten03_retrieval_rls.sql

\set ON_ERROR_STOP on

BEGIN;

DO $$
DECLARE
    v_role            TEXT := current_user;
    v_rolsuper        BOOLEAN;
    v_rolbypassrls    BOOLEAN;
    v_demo_org        UUID;
    v_plant_b         UUID;
    v_demo_ids        UUID[];
    v_demo_d1         UUID;
    v_demo_d2         UUID;
    v_demo_revoked    UUID;
    v_demo_deleted    UUID;
    v_demo_submitted  UUID;
    v_plant_b_b1      UUID;
    v_vec             vector(384);
    v_hits            UUID[];
    v_empty_count     INTEGER;
    v_baseline_demo   INTEGER;
    v_baseline_b      INTEGER;
BEGIN
    -- 1. Confirm non-superuser, NOBYPASSRLS role
    SELECT rolsuper, rolbypassrls INTO v_rolsuper, v_rolbypassrls
      FROM pg_roles
     WHERE rolname = v_role;
    IF v_rolsuper OR v_rolbypassrls THEN
        RAISE EXCEPTION 'FAIL [TEN-03]: role % must have rolsuper=false and rolbypassrls=false', v_role;
    END IF;
    RAISE NOTICE 'PASS [TEN-03 role check]: % (rolsuper=false, rolbypassrls=false)', v_role;

    -- 2. Resolve tenant UUIDs dynamically via SECURITY DEFINER lookup
    v_demo_org := signup_org_id('Demo Org');
    v_plant_b  := signup_org_id('Utility Plant B (RLS Tenant)');
    IF v_demo_org IS NULL OR v_plant_b IS NULL OR v_demo_org = v_plant_b THEN
        RAISE EXCEPTION 'FAIL [TEN-03]: could not resolve distinct Demo Org / Utility Plant B UUIDs';
    END IF;

    -- Build a valid 384-dim unit-like test vector (rolled back at end of script)
    v_vec := ('[' || array_to_string(array_fill(0.05::float4, ARRAY[384]), ',') || ']')::vector;

    -- 3. Baseline check on seeded corpus (all 80 embeddings are NULL)
    PERFORM set_config('app.current_org_id', v_demo_org::text, true);
    SELECT count(*) INTO v_baseline_demo
      FROM historical_case h
      JOIN operational_case c ON c.case_id = h.case_id
     WHERE h.status = 'VERIFIED'
       AND c.case_status = 'VERIFIED'
       AND c.retrieval_eligibility = 'eligible'
       AND c.deleted_at IS NULL
       AND h.embedding IS NOT NULL;
    IF v_baseline_demo <> 0 THEN
        RAISE NOTICE 'INFO [TEN-03]: baseline Demo Org already has % embedded verified case(s)', v_baseline_demo;
    END IF;

    -- 4. Prepare isolated Demo Org fixture state (rolled back cleanly)
    SELECT array_agg(case_id ORDER BY case_reference)
      INTO v_demo_ids
      FROM (
          SELECT c.case_id, c.case_reference
            FROM operational_case c
            JOIN historical_case h ON h.case_id = c.case_id
           WHERE c.case_status = 'VERIFIED'
             AND c.retrieval_eligibility = 'eligible'
             AND c.deleted_at IS NULL
             AND h.embedding IS NULL
           ORDER BY c.case_reference
           LIMIT 4
      ) s;
    IF coalesce(array_length(v_demo_ids, 1), 0) < 4 THEN
        RAISE EXCEPTION 'FAIL [TEN-03]: expected >= 4 unembedded VERIFIED Demo Org cases';
    END IF;
    v_demo_d1      := v_demo_ids[1];
    v_demo_d2      := v_demo_ids[2];
    v_demo_revoked := v_demo_ids[3];
    v_demo_deleted := v_demo_ids[4];

    SELECT c.case_id INTO v_demo_submitted
      FROM operational_case c
      JOIN historical_case h ON h.case_id = c.case_id
     WHERE c.case_status = 'SUBMITTED'
       AND h.embedding IS NULL
     ORDER BY c.case_reference
     LIMIT 1;
    IF v_demo_submitted IS NULL THEN
        RAISE EXCEPTION 'FAIL [TEN-03]: expected >= 1 SUBMITTED Demo Org case';
    END IF;

    -- Embed D1, D2, revoked, deleted, and quarantined SUBMITTED rows
    UPDATE historical_case
       SET embedding = v_vec,
           embedding_model = 'intfloat/multilingual-e5-small',
           embedding_dimension = 384,
           embedding_text_sha256 = repeat('a', 64),
           embedding_text_version = 'symptom-side-v2',
           embedded_at = NOW()
     WHERE case_id IN (v_demo_d1, v_demo_d2, v_demo_revoked, v_demo_deleted, v_demo_submitted);

    -- Revoke D3 (must disappear via status/eligibility + historical_case sync)
    UPDATE operational_case SET case_status = 'REVOKED' WHERE case_id = v_demo_revoked;
    -- Soft-delete D4 (must disappear via deleted_at/eligibility)
    UPDATE operational_case SET deleted_at = NOW() WHERE case_id = v_demo_deleted;

    -- 5. Prepare isolated Utility Plant B fixture state (1 embedded VERIFIED case)
    PERFORM set_config('app.current_org_id', v_plant_b::text, true);
    SELECT count(*) INTO v_baseline_b
      FROM historical_case h
      JOIN operational_case c ON c.case_id = h.case_id
     WHERE h.status = 'VERIFIED'
       AND c.case_status = 'VERIFIED'
       AND c.retrieval_eligibility = 'eligible'
       AND c.deleted_at IS NULL
       AND h.embedding IS NOT NULL;

    SELECT c.case_id INTO v_plant_b_b1
      FROM operational_case c
      JOIN historical_case h ON h.case_id = c.case_id
     WHERE c.case_status = 'VERIFIED'
       AND c.retrieval_eligibility = 'eligible'
       AND c.deleted_at IS NULL
       AND h.embedding IS NULL
     ORDER BY c.case_reference
     LIMIT 1;
    IF v_plant_b_b1 IS NULL THEN
        RAISE EXCEPTION 'FAIL [TEN-03]: expected >= 1 unembedded VERIFIED Utility Plant B case';
    END IF;

    UPDATE historical_case
       SET embedding = v_vec,
           embedding_model = 'intfloat/multilingual-e5-small',
           embedding_dimension = 384,
           embedding_text_sha256 = repeat('b', 64),
           embedding_text_version = 'symptom-side-v2',
           embedded_at = NOW()
     WHERE case_id = v_plant_b_b1;

    -- 6. Execute canonical retrieval query WITHOUT organization_id in WHERE
    -- 6a. Demo Org context: must contain D1, D2; must exclude Plant B, SUBMITTED, REVOKED, soft-deleted, NULL embeddings
    PERFORM set_config('app.current_org_id', v_demo_org::text, true);
    SELECT COALESCE(array_agg(h.case_id), '{}'::uuid[])
      INTO v_hits
      FROM historical_case h
      JOIN operational_case c ON c.case_id = h.case_id
     WHERE h.status = 'VERIFIED'
       AND c.case_status = 'VERIFIED'
       AND c.retrieval_eligibility = 'eligible'
       AND c.deleted_at IS NULL
       AND h.embedding IS NOT NULL;

    IF NOT (v_demo_d1 = ANY(v_hits) AND v_demo_d2 = ANY(v_hits)) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Demo Org]: expected eligible embedded cases D1 & D2 in hits';
    END IF;
    IF v_plant_b_b1 = ANY(v_hits) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Demo Org]: cross-tenant Plant B case leaked!';
    END IF;
    IF v_demo_submitted = ANY(v_hits) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Demo Org]: quarantined SUBMITTED case leaked!';
    END IF;
    IF v_demo_revoked = ANY(v_hits) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Demo Org]: REVOKED case leaked!';
    END IF;
    IF v_demo_deleted = ANY(v_hits) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Demo Org]: soft-deleted case leaked!';
    END IF;
    IF array_length(v_hits, 1) <> (v_baseline_demo + 2) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Demo Org]: expected % hits (incl. NULL-embedding exclusion), got %',
            (v_baseline_demo + 2), array_length(v_hits, 1);
    END IF;
    IF EXISTS (SELECT 1 FROM operational_case WHERE case_id = ANY(v_hits) AND organization_id <> v_demo_org) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Demo Org]: foreign organization_id in hits!';
    END IF;
    RAISE NOTICE 'PASS [TEN-03 Demo Org]: % hit(s) (0 Plant B, 0 SUBMITTED, 0 REVOKED, 0 soft-deleted, 0 NULL-embedding)',
        array_length(v_hits, 1);

    -- 6b. Utility Plant B context: must contain B1 only (plus any pre-existing embedded Plant B cases)
    PERFORM set_config('app.current_org_id', v_plant_b::text, true);
    SELECT COALESCE(array_agg(h.case_id), '{}'::uuid[])
      INTO v_hits
      FROM historical_case h
      JOIN operational_case c ON c.case_id = h.case_id
     WHERE h.status = 'VERIFIED'
       AND c.case_status = 'VERIFIED'
       AND c.retrieval_eligibility = 'eligible'
       AND c.deleted_at IS NULL
       AND h.embedding IS NOT NULL;

    IF NOT (v_plant_b_b1 = ANY(v_hits)) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Plant B]: expected eligible embedded case B1 in hits';
    END IF;
    IF (v_demo_d1 = ANY(v_hits) OR v_demo_d2 = ANY(v_hits) OR v_demo_revoked = ANY(v_hits) OR v_demo_deleted = ANY(v_hits) OR v_demo_submitted = ANY(v_hits)) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Plant B]: Demo Org case leaked into Plant B retrieval!';
    END IF;
    IF array_length(v_hits, 1) <> (v_baseline_b + 1) THEN
        RAISE EXCEPTION 'FAIL [TEN-03 Plant B]: expected % hits, got %', (v_baseline_b + 1), array_length(v_hits, 1);
    END IF;
    RAISE NOTICE 'PASS [TEN-03 Plant B]: % hit(s) (0 Demo Org, 0 SUBMITTED, 0 NULL-embedding)',
        array_length(v_hits, 1);

    -- 6c. Empty/unset org context: must fail closed with 0 rows
    PERFORM set_config('app.current_org_id', '', true);
    SELECT count(*) INTO v_empty_count
      FROM historical_case h
      JOIN operational_case c ON c.case_id = h.case_id
     WHERE h.status = 'VERIFIED'
       AND c.case_status = 'VERIFIED'
       AND c.retrieval_eligibility = 'eligible'
       AND c.deleted_at IS NULL
       AND h.embedding IS NOT NULL;

    IF v_empty_count <> 0 THEN
        RAISE EXCEPTION 'FAIL [TEN-03 empty ctx]: expected 0 rows, got %', v_empty_count;
    END IF;
    RAISE NOTICE 'PASS [TEN-03 empty ctx]: 0 hit(s) (fail-closed)';

    RAISE NOTICE 'ALL TEN-03 RETRIEVAL RLS CONTRACT CHECKS PASSED';
END $$;

ROLLBACK;
