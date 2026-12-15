--
-- PostgreSQL database dump
--

\restrict 6sKhNMLh4lly271wAO23ZufuwuQIdlv0peeCIXLvfnNZg7jiexIwmum1Jn2URQx

-- Dumped from database version 16.16 (Debian 16.16-1.pgdg12+1)
-- Dumped by pg_dump version 16.16 (Debian 16.16-1.pgdg12+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;


--
-- Name: EXTENSION vector; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';


--
-- Name: compute_evidence_strength(text, text, integer, integer); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.compute_evidence_strength(case_status text, retrieval_eligibility text, confirmed integer, rejected integer) RETURNS text
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT CASE
        WHEN case_status IS DISTINCT FROM 'VERIFIED'
          OR retrieval_eligibility IS DISTINCT FROM 'eligible' THEN 'Quarantined'
        WHEN COALESCE(confirmed, 0) >= 15
         AND (COALESCE(confirmed, 0)::numeric / NULLIF(COALESCE(confirmed, 0) + COALESCE(rejected, 0), 0)) >= 0.80 THEN 'Strong'
        WHEN COALESCE(confirmed, 0) >= 7
         AND (COALESCE(confirmed, 0)::numeric / NULLIF(COALESCE(confirmed, 0) + COALESCE(rejected, 0), 0)) >= 0.70 THEN 'Moderate'
        WHEN COALESCE(confirmed, 0) >= 1 THEN 'Limited'
        ELSE 'No evidence'
    END;
$$;


--
-- Name: enforce_case_decision_history_insert(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.enforce_case_decision_history_insert() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'public', 'pg_temp'
    AS $$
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
$$;


--
-- Name: enforce_operational_case_lifecycle(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.enforce_operational_case_lifecycle() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'public', 'pg_temp'
    AS $$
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
$$;


--
-- Name: login_org_id(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.login_org_id(p_email text) RETURNS uuid
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$ SELECT organization_id FROM app_user WHERE lower(email) = lower(p_email) LIMIT 1 $$;


--
-- Name: prevent_asset_hierarchy_cycle(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.prevent_asset_hierarchy_cycle() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    would_cycle BOOLEAN;
    parent_org  UUID;
BEGIN
    PERFORM pg_advisory_xact_lock(62006, 1);   -- serialize parent edits

    IF NEW.parent_asset_id IS NULL THEN
        RETURN NEW;
    END IF;

    IF NEW.asset_id IS NOT NULL AND NEW.parent_asset_id = NEW.asset_id THEN
        RAISE EXCEPTION 'Asset hierarchy cycle rejected: a node cannot parent itself' USING ERRCODE = '23514';
    END IF;

    SELECT organization_id INTO parent_org FROM asset_node WHERE asset_id = NEW.parent_asset_id;
    IF parent_org IS DISTINCT FROM NEW.organization_id THEN
        RAISE EXCEPTION 'Asset parent must belong to the same organization' USING ERRCODE = '23514';
    END IF;

    WITH RECURSIVE ancestor_chain(asset_id, parent_asset_id) AS (
        SELECT n.asset_id, n.parent_asset_id FROM asset_node n WHERE n.asset_id = NEW.parent_asset_id
        UNION
        SELECT p.asset_id, p.parent_asset_id FROM asset_node p JOIN ancestor_chain a ON p.asset_id = a.parent_asset_id
    )
    SELECT EXISTS (SELECT 1 FROM ancestor_chain WHERE asset_id = NEW.asset_id) INTO would_cycle;

    IF would_cycle THEN
        RAISE EXCEPTION 'Asset hierarchy cycle rejected for asset_id %', NEW.asset_id USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


--
-- Name: signup_org_id(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.signup_org_id(p_name text) RETURNS uuid
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$ SELECT organization_id FROM organization WHERE name = p_name $$;


--
-- Name: sync_historical_case_status(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sync_historical_case_status() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'public', 'pg_temp'
    AS $$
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
$$;


--
-- Name: signup_org_id(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.signup_org_id(p_name text) RETURNS uuid
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'public', 'pg_temp'
    AS $$ SELECT organization_id FROM organization WHERE name = p_name $$;


--
-- Name: sync_historical_case_status(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.sync_historical_case_status() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'public', 'pg_temp'
    AS $$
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
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: app_user; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.app_user (
    user_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    full_name text NOT NULL,
    email text NOT NULL,
    password_hash text NOT NULL,
    role text NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT app_user_email_check CHECK ((((char_length(email) >= 3) AND (char_length(email) <= 254)) AND (email = lower(email)))),
    CONSTRAINT app_user_full_name_check CHECK (((char_length(full_name) >= 1) AND (char_length(full_name) <= 100))),
    CONSTRAINT app_user_role_check CHECK ((role = ANY (ARRAY['TECHNICIAN'::text, 'SUPERVISOR'::text, 'RELIABILITY_ENGINEER'::text, 'ADMIN'::text])))
);

ALTER TABLE ONLY public.app_user FORCE ROW LEVEL SECURITY;


--
-- Name: asset_criticality_assessment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.asset_criticality_assessment (
    assessment_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    asset_id bigint NOT NULL,
    method_version text NOT NULL,
    assessed_at timestamp with time zone DEFAULT now() NOT NULL,
    assessed_by text,
    total_score numeric(10,4),
    category text,
    status text DEFAULT 'DRAFT'::text NOT NULL,
    rationale text,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT asset_criticality_assessment_method_version_check CHECK ((btrim(method_version) <> ''::text)),
    CONSTRAINT asset_criticality_assessment_status_check CHECK ((status = ANY (ARRAY['DRAFT'::text, 'PENDING_REVIEW'::text, 'SUBMITTED'::text, 'APPROVED'::text, 'REJECTED'::text, 'REVOKED'::text]))),
    CONSTRAINT asset_criticality_assessment_total_score_check CHECK (((total_score IS NULL) OR (total_score >= (0)::numeric)))
);

ALTER TABLE ONLY public.asset_criticality_assessment FORCE ROW LEVEL SECURITY;


--
-- Name: app_user; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.app_user (
    user_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    full_name text NOT NULL,
    email text NOT NULL,
    password_hash text NOT NULL,
    role text NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT app_user_email_check CHECK ((((char_length(email) >= 3) AND (char_length(email) <= 254)) AND (email = lower(email)))),
    CONSTRAINT app_user_full_name_check CHECK (((char_length(full_name) >= 1) AND (char_length(full_name) <= 100))),
    CONSTRAINT app_user_role_check CHECK ((role = ANY (ARRAY['TECHNICIAN'::text, 'SUPERVISOR'::text, 'RELIABILITY_ENGINEER'::text, 'ADMIN'::text])))
);

ALTER TABLE ONLY public.app_user FORCE ROW LEVEL SECURITY;


--
-- Name: asset_criticality_assessment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.asset_criticality_assessment (
    assessment_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    asset_id bigint NOT NULL,
    method_version text NOT NULL,
    assessed_at timestamp with time zone DEFAULT now() NOT NULL,
    assessed_by text,
    total_score numeric(10,4),
    category text,
    status text DEFAULT 'DRAFT'::text NOT NULL,
    rationale text,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT asset_criticality_assessment_method_version_check CHECK ((btrim(method_version) <> ''::text)),
    CONSTRAINT asset_criticality_assessment_status_check CHECK ((status = ANY (ARRAY['DRAFT'::text, 'PENDING_REVIEW'::text, 'SUBMITTED'::text, 'APPROVED'::text, 'REJECTED'::text, 'REVOKED'::text]))),
    CONSTRAINT asset_criticality_assessment_total_score_check CHECK (((total_score IS NULL) OR (total_score >= (0)::numeric)))
);

ALTER TABLE ONLY public.asset_criticality_assessment FORCE ROW LEVEL SECURITY;


--
-- Name: asset_node; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.asset_node (
    asset_id bigint NOT NULL,
    organization_id uuid NOT NULL,
    parent_asset_id bigint,
    asset_level text NOT NULL,
    asset_name text NOT NULL,
    equipment_class_id text,
    equipment_model_id uuid,
    model_label text,
    model_is_illustrative boolean DEFAULT false NOT NULL,
    site_identifier text,
    status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    hierarchy_path text,
    CONSTRAINT asset_node_asset_level_check CHECK ((btrim(asset_level) <> ''::text)),
    CONSTRAINT asset_node_asset_name_check CHECK ((btrim(asset_name) <> ''::text)),
    CONSTRAINT asset_node_status_check CHECK ((btrim(status) <> ''::text)),
    CONSTRAINT ck_asset_node_not_self_parent CHECK (((parent_asset_id IS NULL) OR (parent_asset_id <> asset_id)))
);

ALTER TABLE ONLY public.asset_node FORCE ROW LEVEL SECURITY;


--
-- Name: asset_node_asset_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.asset_node ALTER COLUMN asset_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.asset_node_asset_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: audit_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_log (
    audit_id bigint NOT NULL,
    organization_id uuid NOT NULL,
    actor text,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_id text,
    details jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.audit_log FORCE ROW LEVEL SECURITY;


--
-- Name: audit_log_audit_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.audit_log ALTER COLUMN audit_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.audit_log_audit_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: case_decision_evidence; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.case_decision_evidence (
    evidence_link_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    decision_id uuid NOT NULL,
    media_id uuid,
    attachment_id uuid,
    recording_id uuid,
    evidence_note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_decision_evidence_single_ref CHECK ((num_nonnulls(media_id, attachment_id, recording_id) = 1))
);

ALTER TABLE ONLY public.case_decision_evidence FORCE ROW LEVEL SECURITY;


--
-- Name: case_decision_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.case_decision_history (
    decision_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    case_id uuid NOT NULL,
    reviewer_id uuid NOT NULL,
    reviewer_role text NOT NULL,
    decision text NOT NULL,
    review_stage smallint DEFAULT 1 NOT NULL,
    review_cycle integer DEFAULT 1 NOT NULL,
    post_repair_verified boolean DEFAULT false NOT NULL,
    audio_transcript_reviewed boolean DEFAULT false NOT NULL,
    outcome_validated boolean DEFAULT false NOT NULL,
    safety_tier_checked boolean DEFAULT false NOT NULL,
    review_duration_ms integer,
    edited_fields_json jsonb DEFAULT '{}'::jsonb NOT NULL,
    comments text,
    decided_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT case_decision_history_decision_check CHECK ((decision = ANY (ARRAY['APPROVED'::text, 'REJECTED'::text, 'CHANGES_REQUESTED'::text, 'REVOKED'::text]))),
    CONSTRAINT case_decision_history_review_cycle_check CHECK ((review_cycle >= 1)),
    CONSTRAINT case_decision_history_review_duration_ms_check CHECK (((review_duration_ms IS NULL) OR (review_duration_ms >= 0))),
    CONSTRAINT case_decision_history_review_stage_check CHECK ((review_stage = ANY (ARRAY[1, 2]))),
    CONSTRAINT case_decision_history_reviewer_role_check CHECK ((reviewer_role = ANY (ARRAY['SUPERVISOR'::text, 'RELIABILITY_ENGINEER'::text, 'ADMIN'::text]))),
    CONSTRAINT chk_decision_comments_required CHECK (((decision = 'APPROVED'::text) OR (length(btrim(COALESCE(comments, ''::text))) > 0)))
);

ALTER TABLE ONLY public.case_decision_history FORCE ROW LEVEL SECURITY;


--
-- Name: case_failure_mapping; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.case_failure_mapping (
    mapping_id bigint NOT NULL,
    case_id uuid NOT NULL,
    taxonomy_code text,
    failure_mode_id text,
    mapping_status text,
    review_note text,
    is_primary boolean DEFAULT false NOT NULL
    review_note text,
    is_primary boolean DEFAULT false NOT NULL
);

ALTER TABLE ONLY public.case_failure_mapping FORCE ROW LEVEL SECURITY;


--
-- Name: case_failure_mapping_mapping_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.case_failure_mapping ALTER COLUMN mapping_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.case_failure_mapping_mapping_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: case_safety_procedure; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.case_safety_procedure (
    case_id uuid NOT NULL,
    safety_procedure_id bigint NOT NULL,
    application_note text
);

ALTER TABLE ONLY public.case_safety_procedure FORCE ROW LEVEL SECURITY;


--
-- Name: case_source; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.case_source (
    case_id uuid NOT NULL,
    source_id text NOT NULL,
    relation_note text,
    evidence_role text
);

ALTER TABLE ONLY public.case_source FORCE ROW LEVEL SECURITY;


--
-- Name: case_spare_part; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.case_spare_part (
    case_id uuid NOT NULL,
    spare_part_id bigint NOT NULL,
    usage_note text
);

ALTER TABLE ONLY public.case_spare_part FORCE ROW LEVEL SECURITY;


--
-- Name: case_verification; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.case_verification (
    verification_id bigint NOT NULL,
    case_id uuid NOT NULL,
    reviewer text,
    review_date date,
    technical_accuracy_status text DEFAULT 'PENDING'::text NOT NULL,
    taxonomy_mapping_status text,
    source_verification_status text DEFAULT 'PENDING'::text NOT NULL,
    safety_review_status text DEFAULT 'PENDING'::text NOT NULL,
    measurement_validation_status text DEFAULT 'PENDING'::text NOT NULL,
    overall_decision text DEFAULT 'PENDING'::text NOT NULL,
    comments text,
    audio_transcript_reviewed boolean DEFAULT false NOT NULL,
    outcome_validated boolean DEFAULT false NOT NULL,
    safety_tier_checked boolean DEFAULT false NOT NULL,
    review_duration_ms integer,
    edited_fields_json jsonb DEFAULT '{}'::jsonb NOT NULL,
    rejection_reason text,
    CONSTRAINT case_verification_overall_decision_check CHECK ((overall_decision = ANY (ARRAY['PENDING'::text, 'APPROVED'::text, 'APPROVED WITH CHANGES'::text, 'REJECTED'::text]))),
    CONSTRAINT case_verification_review_duration_ms_check CHECK ((review_duration_ms >= 0)),
    CONSTRAINT chk_approval_has_reviewer CHECK (((overall_decision <> ALL (ARRAY['APPROVED'::text, 'APPROVED WITH CHANGES'::text])) OR ((reviewer IS NOT NULL) AND (review_date IS NOT NULL)))),
    CONSTRAINT chk_verification_anti_rubber_stamp CHECK (((overall_decision <> ALL (ARRAY['APPROVED'::text, 'APPROVED WITH CHANGES'::text])) OR ((audio_transcript_reviewed = true) AND (outcome_validated = true) AND (safety_tier_checked = true)))),
    CONSTRAINT chk_verification_rejection_reason CHECK (((overall_decision <> 'REJECTED'::text) OR ((rejection_reason IS NOT NULL) AND (length(btrim(rejection_reason)) >= 10))))
);

ALTER TABLE ONLY public.case_verification FORCE ROW LEVEL SECURITY;


--
-- Name: case_verification_verification_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.case_verification ALTER COLUMN verification_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.case_verification_verification_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: class_subsystem; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.class_subsystem (
    equipment_class_id text NOT NULL,
    subsystem_id bigint NOT NULL
);


--
-- Name: criticality_factor_score; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.criticality_factor_score (
    factor_score_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    assessment_id uuid NOT NULL,
    factor_code text NOT NULL,
    factor_name text,
    score numeric(10,4) NOT NULL,
    weight numeric(10,4) DEFAULT 1 NOT NULL,
    rationale text,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT criticality_factor_score_factor_code_check CHECK ((btrim(factor_code) <> ''::text)),
    CONSTRAINT criticality_factor_score_score_check CHECK ((score >= (0)::numeric)),
    CONSTRAINT criticality_factor_score_weight_check CHECK ((weight >= (0)::numeric))
);

ALTER TABLE ONLY public.criticality_factor_score FORCE ROW LEVEL SECURITY;


--
-- Name: draft_attachment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.draft_attachment (
    attachment_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    draft_id uuid NOT NULL,
    client_attachment_key text NOT NULL,
    media_type text NOT NULL,
    file_name text NOT NULL,
    mime_type text NOT NULL,
    size_bytes bigint NOT NULL,
    sha256 text NOT NULL,
    storage_uri text NOT NULL,
    uploaded_by uuid NOT NULL,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_draft_attachment_size_limit CHECK ((size_bytes <= 10485760)),
    CONSTRAINT draft_attachment_client_attachment_key_check CHECK ((btrim(client_attachment_key) <> ''::text)),
    CONSTRAINT draft_attachment_file_name_check CHECK ((btrim(file_name) <> ''::text)),
    CONSTRAINT draft_attachment_media_type_check CHECK ((media_type = ANY (ARRAY['photo'::text, 'video'::text, 'audio'::text, 'other'::text]))),
    CONSTRAINT draft_attachment_mime_type_check CHECK ((btrim(mime_type) <> ''::text)),
    CONSTRAINT draft_attachment_sha256_check CHECK ((sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT draft_attachment_size_bytes_check CHECK ((size_bytes > 0)),
    CONSTRAINT draft_attachment_storage_uri_check CHECK ((btrim(storage_uri) <> ''::text))
);

ALTER TABLE ONLY public.draft_attachment FORCE ROW LEVEL SECURITY;


--
-- Name: criticality_factor_score; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.criticality_factor_score (
    factor_score_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    assessment_id uuid NOT NULL,
    factor_code text NOT NULL,
    factor_name text,
    score numeric(10,4) NOT NULL,
    weight numeric(10,4) DEFAULT 1 NOT NULL,
    rationale text,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT criticality_factor_score_factor_code_check CHECK ((btrim(factor_code) <> ''::text)),
    CONSTRAINT criticality_factor_score_score_check CHECK ((score >= (0)::numeric)),
    CONSTRAINT criticality_factor_score_weight_check CHECK ((weight >= (0)::numeric))
);

ALTER TABLE ONLY public.criticality_factor_score FORCE ROW LEVEL SECURITY;


--
-- Name: draft_attachment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.draft_attachment (
    attachment_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    draft_id uuid NOT NULL,
    client_attachment_key text NOT NULL,
    media_type text NOT NULL,
    file_name text NOT NULL,
    mime_type text NOT NULL,
    size_bytes bigint NOT NULL,
    sha256 text NOT NULL,
    storage_uri text NOT NULL,
    uploaded_by uuid NOT NULL,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_draft_attachment_size_limit CHECK ((size_bytes <= 10485760)),
    CONSTRAINT draft_attachment_client_attachment_key_check CHECK ((btrim(client_attachment_key) <> ''::text)),
    CONSTRAINT draft_attachment_file_name_check CHECK ((btrim(file_name) <> ''::text)),
    CONSTRAINT draft_attachment_media_type_check CHECK ((media_type = ANY (ARRAY['photo'::text, 'video'::text, 'audio'::text, 'other'::text]))),
    CONSTRAINT draft_attachment_mime_type_check CHECK ((btrim(mime_type) <> ''::text)),
    CONSTRAINT draft_attachment_sha256_check CHECK ((sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT draft_attachment_size_bytes_check CHECK ((size_bytes > 0)),
    CONSTRAINT draft_attachment_storage_uri_check CHECK ((btrim(storage_uri) <> ''::text))
);

ALTER TABLE ONLY public.draft_attachment FORCE ROW LEVEL SECURITY;


--
-- Name: equipment_class; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.equipment_class (
    equipment_class_id text NOT NULL,
    class_name text NOT NULL,
    description text,
    review_status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    source_sheet text,
    source_row_number integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT equipment_class_review_status_check CHECK ((review_status = ANY (ARRAY['PENDING_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text])))
);


--
-- Name: equipment_model; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.equipment_model (
    equipment_model_id uuid DEFAULT gen_random_uuid() NOT NULL,
    equipment_class_id text NOT NULL,
    model_designation text NOT NULL,
    is_illustrative boolean DEFAULT true NOT NULL
);


--
-- Name: extraction_draft; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.extraction_draft (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    transcription_id uuid,
    transcript text NOT NULL,
    extraction jsonb NOT NULL,
    missing_fields text[] DEFAULT ARRAY[]::text[] NOT NULL,
    status text DEFAULT 'DRAFT'::text NOT NULL,
    review jsonb DEFAULT '{}'::jsonb NOT NULL,
    history jsonb DEFAULT '[]'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    legacy_transcription_ref text,
    recording_id uuid,
    CONSTRAINT chk_extraction_draft_transcription_has_recording CHECK (((transcription_id IS NULL) OR (recording_id IS NOT NULL))),
    CONSTRAINT ck_extraction_draft_missing_fields CHECK ((missing_fields <@ ARRAY['equipment'::text, 'symptom'::text, 'operating_condition'::text, 'observation'::text])),
    CONSTRAINT extraction_draft_extraction_check CHECK ((jsonb_typeof(extraction) = 'object'::text)),
    CONSTRAINT extraction_draft_history_check CHECK ((jsonb_typeof(history) = 'array'::text)),
    CONSTRAINT extraction_draft_review_check CHECK ((jsonb_typeof(review) = 'object'::text)),
    CONSTRAINT extraction_draft_status_check CHECK ((status = ANY (ARRAY['DRAFT'::text, 'UNDER_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text]))),
    CONSTRAINT extraction_draft_transcript_check CHECK ((length(btrim(transcript)) > 0))
);

ALTER TABLE ONLY public.extraction_draft FORCE ROW LEVEL SECURITY;


--
-- Name: extraction_draft; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.extraction_draft (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    transcription_id uuid,
    transcript text NOT NULL,
    extraction jsonb NOT NULL,
    missing_fields text[] DEFAULT ARRAY[]::text[] NOT NULL,
    status text DEFAULT 'DRAFT'::text NOT NULL,
    review jsonb DEFAULT '{}'::jsonb NOT NULL,
    history jsonb DEFAULT '[]'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    legacy_transcription_ref text,
    recording_id uuid,
    CONSTRAINT chk_extraction_draft_transcription_has_recording CHECK (((transcription_id IS NULL) OR (recording_id IS NOT NULL))),
    CONSTRAINT ck_extraction_draft_missing_fields CHECK ((missing_fields <@ ARRAY['equipment'::text, 'symptom'::text, 'operating_condition'::text, 'observation'::text])),
    CONSTRAINT extraction_draft_extraction_check CHECK ((jsonb_typeof(extraction) = 'object'::text)),
    CONSTRAINT extraction_draft_history_check CHECK ((jsonb_typeof(history) = 'array'::text)),
    CONSTRAINT extraction_draft_review_check CHECK ((jsonb_typeof(review) = 'object'::text)),
    CONSTRAINT extraction_draft_status_check CHECK ((status = ANY (ARRAY['DRAFT'::text, 'UNDER_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text]))),
    CONSTRAINT extraction_draft_transcript_check CHECK ((length(btrim(transcript)) > 0))
);

ALTER TABLE ONLY public.extraction_draft FORCE ROW LEVEL SECURITY;


--
-- Name: failure_mode_taxonomy; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.failure_mode_taxonomy (
    taxonomy_code text NOT NULL,
    equipment_class_id text NOT NULL,
    subsystem_id bigint,
    component_name text,
    failure_mode_name text NOT NULL,
    description text,
    failure_effect text,
    failure_cause text,
    corrective_action text,
    review_status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    CONSTRAINT failure_mode_taxonomy_review_status_check CHECK ((review_status = ANY (ARRAY['PENDING_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text])))
);


--
-- Name: failure_mode_vocabulary; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.failure_mode_vocabulary (
    failure_mode_id text NOT NULL,
    preferred_label text NOT NULL,
    equipment_class_id text,
    note text,
    review_status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    CONSTRAINT failure_mode_vocabulary_review_status_check CHECK ((review_status = ANY (ARRAY['PENDING_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text])))
);


--
-- Name: fmea_assessment; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.fmea_assessment (
    fmea_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    equipment_class_id text NOT NULL,
    subsystem_id bigint,
    asset_id bigint,
    taxonomy_code text,
    component_label text,
    cause text,
    effects text,
    detection_method text,
    severity smallint NOT NULL,
    occurrence smallint NOT NULL,
    detection smallint NOT NULL,
    rpn integer GENERATED ALWAYS AS (((severity * occurrence) * detection)) STORED,
    recommended_action text,
    method_version text DEFAULT 'v1'::text NOT NULL,
    review_status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT fmea_assessment_detection_check CHECK (((detection >= 1) AND (detection <= 10))),
    CONSTRAINT fmea_assessment_method_version_check CHECK ((btrim(method_version) <> ''::text)),
    CONSTRAINT fmea_assessment_occurrence_check CHECK (((occurrence >= 1) AND (occurrence <= 10))),
    CONSTRAINT fmea_assessment_review_status_check CHECK ((review_status = ANY (ARRAY['PENDING_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text]))),
    CONSTRAINT fmea_assessment_severity_check CHECK (((severity >= 1) AND (severity <= 10)))
);

ALTER TABLE ONLY public.fmea_assessment FORCE ROW LEVEL SECURITY;


--
-- Name: guided_session_step; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.guided_session_step (
    session_step_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    case_id uuid NOT NULL,
    step_order smallint NOT NULL,
    tier smallint NOT NULL,
    recommended_check text NOT NULL,
    procedure_text text NOT NULL,
    cited_case_ids text[] DEFAULT '{}'::text[] NOT NULL,
    differentiates_between text[] DEFAULT '{}'::text[] NOT NULL,
    requires_supervisor_approval boolean DEFAULT false NOT NULL,
    supervisor_preapproved_by uuid,
    technician_result text NOT NULL,
    measurement_json jsonb DEFAULT '{}'::jsonb NOT NULL,
    technician_notes text,
    performed_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_guided_tier3_needs_approval CHECK (((tier <> 3) OR (requires_supervisor_approval = true))),
    CONSTRAINT guided_session_step_step_order_check CHECK ((step_order >= 1)),
    CONSTRAINT guided_session_step_technician_result_check CHECK ((technician_result = ANY (ARRAY['NORMAL'::text, 'ABNORMAL'::text, 'UNABLE_TO_VERIFY'::text]))),
    CONSTRAINT guided_session_step_tier_check CHECK ((tier = ANY (ARRAY[1, 2, 3])))
);

ALTER TABLE ONLY public.guided_session_step FORCE ROW LEVEL SECURITY;


--
-- Name: historical_case; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.historical_case (
    case_id uuid NOT NULL,
    organization_id uuid NOT NULL,
    equipment_class_id text NOT NULL,
    subsystem_id bigint,
    equipment_model_id uuid,
    status text NOT NULL,
    embedding public.vector(384),
    promoted_at timestamp with time zone,
    embedding_model text,
    embedding_dimension integer,
    embedding_text_sha256 text,
    embedding_text_version text,
    embedded_at timestamp with time zone,
    CONSTRAINT chk_embedding_has_provenance CHECK (((embedding IS NULL) OR ((embedding_model IS NOT NULL) AND (embedding_dimension = public.vector_dims(embedding)) AND (embedding_text_sha256 IS NOT NULL)))),
    CONSTRAINT chk_embedding_not_mock CHECK (((embedding_model IS NULL) OR (embedding_model !~* '(mock|fake|hashing|test-only)'::text))),
    CONSTRAINT chk_historical_case_status CHECK ((status = ANY (ARRAY['DRAFT'::text, 'SUBMITTED'::text, 'UNDER_REVIEW'::text, 'VERIFIED'::text, 'REJECTED'::text, 'REVOKED'::text])))
    embedding_model text,
    embedding_dimension integer,
    embedding_text_sha256 text,
    embedding_text_version text,
    embedded_at timestamp with time zone,
    CONSTRAINT chk_embedding_has_provenance CHECK (((embedding IS NULL) OR ((embedding_model IS NOT NULL) AND (embedding_dimension = public.vector_dims(embedding)) AND (embedding_text_sha256 IS NOT NULL)))),
    CONSTRAINT chk_embedding_not_mock CHECK (((embedding_model IS NULL) OR (embedding_model !~* '(mock|fake|hashing|test-only)'::text))),
    CONSTRAINT chk_historical_case_status CHECK ((status = ANY (ARRAY['DRAFT'::text, 'SUBMITTED'::text, 'UNDER_REVIEW'::text, 'VERIFIED'::text, 'REJECTED'::text, 'REVOKED'::text])))
);

ALTER TABLE ONLY public.historical_case FORCE ROW LEVEL SECURITY;


--
-- Name: m06_equipment_component_reference; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.m06_equipment_component_reference (
    reference_id bigint NOT NULL,
    equipment_class_id text NOT NULL,
    equipment_class text NOT NULL,
    subsystem_assembly text NOT NULL,
    subsystem_id_source_value text NOT NULL,
    component_maintainable_item text NOT NULL,
    taxonomy_code text NOT NULL,
    source_sheet text NOT NULL,
    source_row_number integer NOT NULL,
    model_information_note text NOT NULL,
    review_status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    CONSTRAINT m06_equipment_component_refer_component_maintainable_item_check CHECK ((btrim(component_maintainable_item) <> ''::text)),
    CONSTRAINT m06_equipment_component_referen_subsystem_id_source_value_check CHECK ((btrim(subsystem_id_source_value) <> ''::text)),
    CONSTRAINT m06_equipment_component_reference_equipment_class_check CHECK ((btrim(equipment_class) <> ''::text)),
    CONSTRAINT m06_equipment_component_reference_review_status_check CHECK ((btrim(review_status) <> ''::text)),
    CONSTRAINT m06_equipment_component_reference_source_row_number_check CHECK ((source_row_number > 1)),
    CONSTRAINT m06_equipment_component_reference_subsystem_assembly_check CHECK ((btrim(subsystem_assembly) <> ''::text)),
    CONSTRAINT m06_equipment_component_reference_taxonomy_code_check CHECK ((btrim(taxonomy_code) <> ''::text))
);


--
-- Name: m06_equipment_component_reference_reference_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.m06_equipment_component_reference ALTER COLUMN reference_id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.m06_equipment_component_reference_reference_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: measurement_reference; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.measurement_reference (
    measurement_reference_id bigint NOT NULL,
    equipment_class_id text NOT NULL,
    subsystem_id bigint,
    taxonomy_code text,
    source_id text,
    parameter text NOT NULL,
    unit text,
    instrument text,
    measurement_location text,
    reference_value_policy text,
    applicability_conditions text,
    limitations text
);


--
-- Name: measurement_reference_measurement_reference_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.measurement_reference ALTER COLUMN measurement_reference_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.measurement_reference_measurement_reference_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: media_evidence; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.media_evidence (
    media_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    case_id uuid NOT NULL,
    media_type text NOT NULL,
    storage_uri text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    file_name text,
    mime_type text,
    size_bytes bigint,
    sha256 text,
    uploaded_by uuid,
    deleted_at timestamp with time zone,
    CONSTRAINT chk_media_evidence_mime_allowlist CHECK (((mime_type IS NULL) OR (mime_type = ANY (ARRAY['image/jpeg'::text, 'image/jpg'::text, 'image/png'::text, 'image/webp'::text, 'image/gif'::text, 'image/heic'::text, 'image/heif'::text, 'video/mp4'::text, 'video/webm'::text, 'video/quicktime'::text, 'audio/wav'::text, 'audio/x-wav'::text, 'audio/wave'::text, 'audio/mpeg'::text, 'audio/mp3'::text, 'audio/flac'::text, 'audio/x-flac'::text, 'audio/ogg'::text, 'audio/opus'::text, 'audio/webm'::text, 'audio/mp4'::text, 'audio/m4a'::text, 'audio/x-m4a'::text, 'audio/aac'::text, 'audio/x-aac'::text, 'audio/amr'::text, 'application/pdf'::text])))),
    CONSTRAINT chk_media_evidence_sha256 CHECK (((sha256 IS NULL) OR (sha256 ~ '^[0-9a-f]{64}$'::text))),
    CONSTRAINT chk_media_evidence_size_limit CHECK (((size_bytes IS NULL) OR ((size_bytes > 0) AND (size_bytes <= 10485760)))),
    CONSTRAINT media_evidence_media_type_check CHECK ((media_type = ANY (ARRAY['photo'::text, 'video'::text, 'audio'::text])))
);

ALTER TABLE ONLY public.media_evidence FORCE ROW LEVEL SECURITY;


--
-- Name: operational_case; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.operational_case (
    case_id uuid DEFAULT gen_random_uuid() NOT NULL,
    case_reference text NOT NULL,
    organization_id uuid NOT NULL,
    client_capture_id uuid,
    equipment_class_id text NOT NULL,
    subsystem_id bigint,
    subsystem_source_label text,
    component_name text,
    equipment_model_id uuid,
    asset_id bigint,
    plant_facility text,
    production_line text,
    symptom_category text,
    symptom_text text NOT NULL,
    symptom_structured text,
    operating_status text,
    symptom_frequency text,
    severity_proposed text,
    primary_suspected_cause text,
    alternative_causes text,
    confirmed_cause text,
    root_cause_confirmation text,
    failure_mechanism text,
    failure_effect text,
    differential_diagnosis text,
    corrective_action_text text,
    required_spares_text text,
    post_repair_verification text,
    acceptance_criteria text,
    recurrence_prevention text,
    early_warning text,
    case_origin text,
    evidence_type text,
    source_reliability text,
    is_synthetic boolean DEFAULT true NOT NULL,
    model_is_illustrative boolean DEFAULT true NOT NULL,
    needs_depth_expansion boolean DEFAULT false NOT NULL,
    case_status text DEFAULT 'DRAFT'::text NOT NULL,
    retrieval_eligibility text DEFAULT 'demo_only_until_expert_review'::text NOT NULL,
    verification_duration_seconds integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    case_title text,
    deleted_at timestamp with time zone,
    observed_outcome text,
    confirmed_count integer DEFAULT 0 NOT NULL,
    rejected_count integer DEFAULT 0 NOT NULL,
    collision_cluster_id text,
    risk_tier text DEFAULT 'TIER_1'::text NOT NULL,
    required_approvals smallint DEFAULT 1 NOT NULL,
    approval_count smallint DEFAULT 0 NOT NULL,
    review_cycle integer DEFAULT 1 NOT NULL,
    created_by uuid,
    verified_at timestamp with time zone,
    revoked_at timestamp with time zone,
    status_updated_at timestamp with time zone DEFAULT now() NOT NULL,
    search_tsv tsvector GENERATED ALWAYS AS (((setweight(to_tsvector('simple'::regconfig, ((((COALESCE(case_reference, ''::text) || ' '::text) || COALESCE(case_title, ''::text)) || ' '::text) || COALESCE(component_name, ''::text))), 'A'::"char") || setweight(to_tsvector('simple'::regconfig, ((COALESCE(symptom_text, ''::text) || ' '::text) || COALESCE(symptom_structured, ''::text))), 'B'::"char")) || setweight(to_tsvector('simple'::regconfig, ((((((((COALESCE(failure_effect, ''::text) || ' '::text) || COALESCE(primary_suspected_cause, ''::text)) || ' '::text) || COALESCE(confirmed_cause, ''::text)) || ' '::text) || COALESCE(required_spares_text, ''::text)) || ' '::text) || COALESCE(corrective_action_text, ''::text))), 'C'::"char"))) STORED,
    CONSTRAINT chk_case_approval_count_bounds CHECK ((approval_count <= required_approvals)),
    CONSTRAINT chk_case_dual_approval_tier3 CHECK (((required_approvals = 1) OR (risk_tier = 'TIER_3'::text))),
    CONSTRAINT chk_case_observed_outcome CHECK (((observed_outcome IS NULL) OR (observed_outcome = ANY (ARRAY['RESOLVED'::text, 'PARTIALLY_RESOLVED'::text, 'NOT_RESOLVED'::text])))),
    CONSTRAINT chk_case_revoked_not_eligible CHECK (((case_status <> ALL (ARRAY['REJECTED'::text, 'REVOKED'::text])) OR (retrieval_eligibility = 'excluded'::text))),
    CONSTRAINT chk_operational_case_approval_count CHECK ((approval_count >= 0)),
    CONSTRAINT chk_operational_case_required_approvals CHECK ((required_approvals = ANY (ARRAY[1, 2]))),
    CONSTRAINT chk_operational_case_review_cycle CHECK ((review_cycle >= 1)),
    CONSTRAINT chk_operational_case_risk_tier CHECK ((risk_tier = ANY (ARRAY['TIER_1'::text, 'TIER_2'::text, 'TIER_3'::text]))),
    CONSTRAINT chk_operational_case_status CHECK ((case_status = ANY (ARRAY['DRAFT'::text, 'SUBMITTED'::text, 'UNDER_REVIEW'::text, 'VERIFIED'::text, 'REJECTED'::text, 'REVOKED'::text]))),
    CONSTRAINT chk_symptom_not_blank CHECK ((length(btrim(symptom_text)) > 0)),
    CONSTRAINT operational_case_confirmed_count_check CHECK ((confirmed_count >= 0)),
    CONSTRAINT operational_case_observed_outcome_check CHECK ((observed_outcome = ANY (ARRAY['RESOLVED'::text, 'PARTIALLY_RESOLVED'::text, 'NOT_RESOLVED'::text]))),
    CONSTRAINT operational_case_rejected_count_check CHECK ((rejected_count >= 0)),
    CONSTRAINT operational_case_retrieval_eligibility_check CHECK ((retrieval_eligibility = ANY (ARRAY['demo_only_until_expert_review'::text, 'eligible'::text, 'excluded'::text]))),
    CONSTRAINT operational_case_source_reliability_check CHECK ((source_reliability = ANY (ARRAY['A'::text, 'B'::text, 'C'::text, 'D'::text]))),
    CONSTRAINT operational_case_verification_duration_seconds_check CHECK ((verification_duration_seconds >= 0))
);

ALTER TABLE ONLY public.operational_case FORCE ROW LEVEL SECURITY;


--
-- Name: organization; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.organization (
    organization_id uuid DEFAULT gen_random_uuid() NOT NULL,
    name text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.organization FORCE ROW LEVEL SECURITY;


--
-- Name: recording; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recording (
    recording_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    client_recording_id uuid NOT NULL,
    uploaded_by text NOT NULL,
    mime_type text NOT NULL,
    size_bytes bigint NOT NULL,
    sha256 text NOT NULL,
    storage_uri text NOT NULL,
    duration_ms integer,
    recorded_at timestamp with time zone,
    processing_status text DEFAULT 'RECEIVED'::text NOT NULL,
    failure_code text,
    failure_message text,
    processing_started_at timestamp with time zone,
    transcription_attempts integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_recording_failure_code CHECK (((processing_status = ANY (ARRAY['TRANSCRIPTION_FAILED'::text, 'EXTRACTION_FAILED'::text])) = (failure_code IS NOT NULL))),
    CONSTRAINT chk_recording_in_progress_has_start CHECK (((processing_status <> ALL (ARRAY['TRANSCRIBING'::text, 'EXTRACTING'::text])) OR (processing_started_at IS NOT NULL))),
    CONSTRAINT chk_recording_size_limit CHECK ((size_bytes <= 10485760)),
    CONSTRAINT recording_duration_ms_check CHECK (((duration_ms IS NULL) OR (duration_ms >= 0))),
    CONSTRAINT recording_processing_status_check CHECK ((processing_status = ANY (ARRAY['RECEIVED'::text, 'TRANSCRIBING'::text, 'TRANSCRIBED'::text, 'TRANSCRIPTION_FAILED'::text, 'EXTRACTING'::text, 'EXTRACTED'::text, 'EXTRACTION_FAILED'::text]))),
    CONSTRAINT recording_sha256_check CHECK ((sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT recording_size_bytes_check CHECK ((size_bytes > 0)),
    CONSTRAINT recording_transcription_attempts_check CHECK ((transcription_attempts >= 0))
);

ALTER TABLE ONLY public.recording FORCE ROW LEVEL SECURITY;


--
-- Name: recording; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.recording (
    recording_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    client_recording_id uuid NOT NULL,
    uploaded_by text NOT NULL,
    mime_type text NOT NULL,
    size_bytes bigint NOT NULL,
    sha256 text NOT NULL,
    storage_uri text NOT NULL,
    duration_ms integer,
    recorded_at timestamp with time zone,
    processing_status text DEFAULT 'RECEIVED'::text NOT NULL,
    failure_code text,
    failure_message text,
    processing_started_at timestamp with time zone,
    transcription_attempts integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_recording_failure_code CHECK (((processing_status = ANY (ARRAY['TRANSCRIPTION_FAILED'::text, 'EXTRACTION_FAILED'::text])) = (failure_code IS NOT NULL))),
    CONSTRAINT chk_recording_in_progress_has_start CHECK (((processing_status <> ALL (ARRAY['TRANSCRIBING'::text, 'EXTRACTING'::text])) OR (processing_started_at IS NOT NULL))),
    CONSTRAINT chk_recording_size_limit CHECK ((size_bytes <= 10485760)),
    CONSTRAINT recording_duration_ms_check CHECK (((duration_ms IS NULL) OR (duration_ms >= 0))),
    CONSTRAINT recording_processing_status_check CHECK ((processing_status = ANY (ARRAY['RECEIVED'::text, 'TRANSCRIBING'::text, 'TRANSCRIBED'::text, 'TRANSCRIPTION_FAILED'::text, 'EXTRACTING'::text, 'EXTRACTED'::text, 'EXTRACTION_FAILED'::text]))),
    CONSTRAINT recording_sha256_check CHECK ((sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT recording_size_bytes_check CHECK ((size_bytes > 0)),
    CONSTRAINT recording_transcription_attempts_check CHECK ((transcription_attempts >= 0))
);

ALTER TABLE ONLY public.recording FORCE ROW LEVEL SECURITY;


--
-- Name: safety_procedure; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.safety_procedure (
    safety_procedure_id bigint NOT NULL,
    equipment_class_id text,
    hazard text NOT NULL,
    requirement text NOT NULL,
    scope_type text,
    source_id text
);


--
-- Name: safety_procedure_safety_procedure_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.safety_procedure ALTER COLUMN safety_procedure_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.safety_procedure_safety_procedure_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: schema_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.schema_migrations (
    filename text NOT NULL,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: schema_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.schema_migrations (
    filename text NOT NULL,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: source_reference; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.source_reference (
    source_id text NOT NULL,
    title text NOT NULL,
    publisher text,
    identifier text,
    url text,
    access_level text,
    reliability_class text,
    supports text,
    verification_status text DEFAULT 'not_verified'::text NOT NULL,
    publication_version text,
    accessed_at timestamp with time zone,
    publication_version text,
    accessed_at timestamp with time zone,
    CONSTRAINT source_reference_reliability_class_check CHECK ((reliability_class = ANY (ARRAY['A'::text, 'B'::text, 'C'::text, 'D'::text]))),
    CONSTRAINT source_reference_verification_status_check CHECK ((verification_status = ANY (ARRAY['not_verified'::text, 'verified'::text, 'rejected'::text])))
);


--
-- Name: spare_part_reference; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.spare_part_reference (
    spare_part_id bigint NOT NULL,
    part_name text NOT NULL,
    function text,
    compatibility_note text,
    source_id text,
    associated_equipment text
    source_id text,
    associated_equipment text
);


--
-- Name: spare_part_reference_spare_part_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.spare_part_reference ALTER COLUMN spare_part_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.spare_part_reference_spare_part_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: sprint4_eval_query; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sprint4_eval_query (
    query_id text NOT NULL,
    query_category text NOT NULL,
    organization_id uuid NOT NULL,
    equipment_class_id text NOT NULL,
    subsystem_name text NOT NULL,
    query_text text NOT NULL,
    expected_case_references text NOT NULL,
    expected_failure_mode text NOT NULL,
    acceptance_criterion text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.sprint4_eval_query FORCE ROW LEVEL SECURITY;


--
-- Name: subsystem; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.subsystem (
    subsystem_id bigint NOT NULL,
    subsystem_name text NOT NULL,
    description text,
    review_status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT subsystem_review_status_check CHECK ((review_status = ANY (ARRAY['PENDING_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text])))
);


--
-- Name: subsystem_subsystem_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.subsystem ALTER COLUMN subsystem_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.subsystem_subsystem_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: technician_draft; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.technician_draft (
    draft_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    client_draft_id uuid NOT NULL,
    created_by uuid NOT NULL,
    recording_id uuid,
    extraction_draft_id uuid,
    case_id uuid,
    capture_mode text NOT NULL,
    equipment text DEFAULT ''::text NOT NULL,
    subsystem text DEFAULT ''::text NOT NULL,
    symptom text DEFAULT ''::text NOT NULL,
    observation text DEFAULT ''::text NOT NULL,
    probable_cause text DEFAULT ''::text NOT NULL,
    action_taken text DEFAULT ''::text NOT NULL,
    parts_used text DEFAULT ''::text NOT NULL,
    safety_notes text DEFAULT ''::text NOT NULL,
    duration_ms integer,
    recorded_at timestamp with time zone,
    client_created_at timestamp with time zone,
    client_updated_at timestamp with time zone,
    status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    reviewed_by uuid,
    reviewed_at timestamp with time zone,
    review_comment text,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT technician_draft_capture_mode_check CHECK ((capture_mode = ANY (ARRAY['voice'::text, 'text'::text]))),
    CONSTRAINT technician_draft_duration_ms_check CHECK (((duration_ms IS NULL) OR (duration_ms >= 0))),
    CONSTRAINT technician_draft_status_check CHECK ((status = ANY (ARRAY['DRAFT'::text, 'PENDING_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text])))
);

ALTER TABLE ONLY public.technician_draft FORCE ROW LEVEL SECURITY;


--
-- Name: transcription; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.transcription (
    transcription_id uuid NOT NULL,
    organization_id uuid NOT NULL,
    recording_id uuid NOT NULL,
    attempt_number integer NOT NULL,
    status text NOT NULL,
    transcript text,
    detected_language text,
    language_probability numeric(5,4),
    segments jsonb DEFAULT '[]'::jsonb NOT NULL,
    processing_duration_seconds numeric(10,3),
    error_code text,
    error_message text,
    model_name text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_transcription_completed_has_text CHECK (((status = 'COMPLETED'::text) = ((transcript IS NOT NULL) AND (length(btrim(transcript)) > 0)))),
    CONSTRAINT chk_transcription_failed_has_code CHECK (((status = 'FAILED'::text) = (error_code IS NOT NULL))),
    CONSTRAINT transcription_attempt_number_check CHECK ((attempt_number >= 1)),
    CONSTRAINT transcription_language_probability_check CHECK (((language_probability IS NULL) OR ((language_probability >= (0)::numeric) AND (language_probability <= (1)::numeric)))),
    CONSTRAINT transcription_processing_duration_seconds_check CHECK (((processing_duration_seconds IS NULL) OR (processing_duration_seconds >= (0)::numeric))),
    CONSTRAINT transcription_segments_check CHECK ((jsonb_typeof(segments) = 'array'::text)),
    CONSTRAINT transcription_status_check CHECK ((status = ANY (ARRAY['COMPLETED'::text, 'EMPTY'::text, 'FAILED'::text])))
);

ALTER TABLE ONLY public.transcription FORCE ROW LEVEL SECURITY;


--
-- Name: technician_draft; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.technician_draft (
    draft_id uuid DEFAULT gen_random_uuid() NOT NULL,
    organization_id uuid NOT NULL,
    client_draft_id uuid NOT NULL,
    created_by uuid NOT NULL,
    recording_id uuid,
    extraction_draft_id uuid,
    case_id uuid,
    capture_mode text NOT NULL,
    equipment text DEFAULT ''::text NOT NULL,
    subsystem text DEFAULT ''::text NOT NULL,
    symptom text DEFAULT ''::text NOT NULL,
    observation text DEFAULT ''::text NOT NULL,
    probable_cause text DEFAULT ''::text NOT NULL,
    action_taken text DEFAULT ''::text NOT NULL,
    parts_used text DEFAULT ''::text NOT NULL,
    safety_notes text DEFAULT ''::text NOT NULL,
    duration_ms integer,
    recorded_at timestamp with time zone,
    client_created_at timestamp with time zone,
    client_updated_at timestamp with time zone,
    status text DEFAULT 'PENDING_REVIEW'::text NOT NULL,
    reviewed_by uuid,
    reviewed_at timestamp with time zone,
    review_comment text,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT technician_draft_capture_mode_check CHECK ((capture_mode = ANY (ARRAY['voice'::text, 'text'::text]))),
    CONSTRAINT technician_draft_duration_ms_check CHECK (((duration_ms IS NULL) OR (duration_ms >= 0))),
    CONSTRAINT technician_draft_status_check CHECK ((status = ANY (ARRAY['DRAFT'::text, 'PENDING_REVIEW'::text, 'APPROVED'::text, 'REJECTED'::text])))
);

ALTER TABLE ONLY public.technician_draft FORCE ROW LEVEL SECURITY;


--
-- Name: transcription; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.transcription (
    transcription_id uuid NOT NULL,
    organization_id uuid NOT NULL,
    recording_id uuid NOT NULL,
    attempt_number integer NOT NULL,
    status text NOT NULL,
    transcript text,
    detected_language text,
    language_probability numeric(5,4),
    segments jsonb DEFAULT '[]'::jsonb NOT NULL,
    processing_duration_seconds numeric(10,3),
    error_code text,
    error_message text,
    model_name text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_transcription_completed_has_text CHECK (((status = 'COMPLETED'::text) = ((transcript IS NOT NULL) AND (length(btrim(transcript)) > 0)))),
    CONSTRAINT chk_transcription_failed_has_code CHECK (((status = 'FAILED'::text) = (error_code IS NOT NULL))),
    CONSTRAINT transcription_attempt_number_check CHECK ((attempt_number >= 1)),
    CONSTRAINT transcription_language_probability_check CHECK (((language_probability IS NULL) OR ((language_probability >= (0)::numeric) AND (language_probability <= (1)::numeric)))),
    CONSTRAINT transcription_processing_duration_seconds_check CHECK (((processing_duration_seconds IS NULL) OR (processing_duration_seconds >= (0)::numeric))),
    CONSTRAINT transcription_segments_check CHECK ((jsonb_typeof(segments) = 'array'::text)),
    CONSTRAINT transcription_status_check CHECK ((status = ANY (ARRAY['COMPLETED'::text, 'EMPTY'::text, 'FAILED'::text])))
);

ALTER TABLE ONLY public.transcription FORCE ROW LEVEL SECURITY;


--
-- Name: troubleshooting_step; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.troubleshooting_step (
    step_id bigint NOT NULL,
    step_reference text,
    case_id uuid NOT NULL,
    step_number integer NOT NULL,
    tier smallint NOT NULL,
    diagnostic_question text,
    check_measurement text NOT NULL,
    required_instrument text,
    expected_observation text,
    interpretation text,
    possible_failure_indication text,
    next_step text,
    safety_warning text,
    supervisor_approval_required boolean DEFAULT false NOT NULL,
    CONSTRAINT chk_tier3_needs_approval CHECK (((tier <> 3) OR supervisor_approval_required)),
    CONSTRAINT troubleshooting_step_step_number_check CHECK ((step_number > 0)),
    CONSTRAINT troubleshooting_step_tier_check CHECK ((tier = ANY (ARRAY[1, 2, 3])))
);

ALTER TABLE ONLY public.troubleshooting_step FORCE ROW LEVEL SECURITY;


--
-- Name: troubleshooting_step_step_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.troubleshooting_step ALTER COLUMN step_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.troubleshooting_step_step_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: app_user app_user_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.app_user
    ADD CONSTRAINT app_user_pkey PRIMARY KEY (user_id);


--
-- Name: asset_criticality_assessment asset_criticality_assessment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT asset_criticality_assessment_pkey PRIMARY KEY (assessment_id);


--
-- Name: app_user app_user_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.app_user
    ADD CONSTRAINT app_user_pkey PRIMARY KEY (user_id);


--
-- Name: asset_criticality_assessment asset_criticality_assessment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT asset_criticality_assessment_pkey PRIMARY KEY (assessment_id);


--
-- Name: asset_node asset_node_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_node
    ADD CONSTRAINT asset_node_pkey PRIMARY KEY (asset_id);


--
-- Name: audit_log audit_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log
    ADD CONSTRAINT audit_log_pkey PRIMARY KEY (audit_id);


--
-- Name: case_decision_evidence case_decision_evidence_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_evidence
    ADD CONSTRAINT case_decision_evidence_pkey PRIMARY KEY (evidence_link_id);


--
-- Name: case_decision_history case_decision_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_history
    ADD CONSTRAINT case_decision_history_pkey PRIMARY KEY (decision_id);


--
-- Name: case_decision_evidence case_decision_evidence_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_evidence
    ADD CONSTRAINT case_decision_evidence_pkey PRIMARY KEY (evidence_link_id);


--
-- Name: case_decision_history case_decision_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_history
    ADD CONSTRAINT case_decision_history_pkey PRIMARY KEY (decision_id);


--
-- Name: case_failure_mapping case_failure_mapping_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_failure_mapping
    ADD CONSTRAINT case_failure_mapping_pkey PRIMARY KEY (mapping_id);


--
-- Name: case_safety_procedure case_safety_procedure_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_safety_procedure
    ADD CONSTRAINT case_safety_procedure_pkey PRIMARY KEY (case_id, safety_procedure_id);


--
-- Name: case_source case_source_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_source
    ADD CONSTRAINT case_source_pkey PRIMARY KEY (case_id, source_id);


--
-- Name: case_spare_part case_spare_part_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_spare_part
    ADD CONSTRAINT case_spare_part_pkey PRIMARY KEY (case_id, spare_part_id);


--
-- Name: case_verification case_verification_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_verification
    ADD CONSTRAINT case_verification_pkey PRIMARY KEY (verification_id);


--
-- Name: class_subsystem class_subsystem_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.class_subsystem
    ADD CONSTRAINT class_subsystem_pkey PRIMARY KEY (equipment_class_id, subsystem_id);


--
-- Name: criticality_factor_score criticality_factor_score_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.criticality_factor_score
    ADD CONSTRAINT criticality_factor_score_pkey PRIMARY KEY (factor_score_id);


--
-- Name: draft_attachment draft_attachment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.draft_attachment
    ADD CONSTRAINT draft_attachment_pkey PRIMARY KEY (attachment_id);


--
-- Name: criticality_factor_score criticality_factor_score_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.criticality_factor_score
    ADD CONSTRAINT criticality_factor_score_pkey PRIMARY KEY (factor_score_id);


--
-- Name: draft_attachment draft_attachment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.draft_attachment
    ADD CONSTRAINT draft_attachment_pkey PRIMARY KEY (attachment_id);


--
-- Name: equipment_class equipment_class_class_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_class
    ADD CONSTRAINT equipment_class_class_name_key UNIQUE (class_name);


--
-- Name: equipment_class equipment_class_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_class
    ADD CONSTRAINT equipment_class_pkey PRIMARY KEY (equipment_class_id);


--
-- Name: equipment_model equipment_model_equipment_class_id_model_designation_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_model
    ADD CONSTRAINT equipment_model_equipment_class_id_model_designation_key UNIQUE (equipment_class_id, model_designation);


--
-- Name: equipment_model equipment_model_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_model
    ADD CONSTRAINT equipment_model_pkey PRIMARY KEY (equipment_model_id);


--
-- Name: extraction_draft extraction_draft_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction_draft
    ADD CONSTRAINT extraction_draft_pkey PRIMARY KEY (id);


--
-- Name: extraction_draft extraction_draft_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction_draft
    ADD CONSTRAINT extraction_draft_pkey PRIMARY KEY (id);


--
-- Name: failure_mode_taxonomy failure_mode_taxonomy_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failure_mode_taxonomy
    ADD CONSTRAINT failure_mode_taxonomy_pkey PRIMARY KEY (taxonomy_code);


--
-- Name: failure_mode_vocabulary failure_mode_vocabulary_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failure_mode_vocabulary
    ADD CONSTRAINT failure_mode_vocabulary_pkey PRIMARY KEY (failure_mode_id);


--
-- Name: fmea_assessment fmea_assessment_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fmea_assessment
    ADD CONSTRAINT fmea_assessment_pkey PRIMARY KEY (fmea_id);


--
-- Name: guided_session_step guided_session_step_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.guided_session_step
    ADD CONSTRAINT guided_session_step_pkey PRIMARY KEY (session_step_id);


--
-- Name: historical_case historical_case_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.historical_case
    ADD CONSTRAINT historical_case_pkey PRIMARY KEY (case_id);


--
-- Name: m06_equipment_component_reference m06_equipment_component_reference_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.m06_equipment_component_reference
    ADD CONSTRAINT m06_equipment_component_reference_pkey PRIMARY KEY (reference_id);


--
-- Name: measurement_reference measurement_reference_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.measurement_reference
    ADD CONSTRAINT measurement_reference_pkey PRIMARY KEY (measurement_reference_id);


--
-- Name: media_evidence media_evidence_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media_evidence
    ADD CONSTRAINT media_evidence_pkey PRIMARY KEY (media_id);


--
-- Name: operational_case operational_case_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT operational_case_pkey PRIMARY KEY (case_id);


--
-- Name: organization organization_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.organization
    ADD CONSTRAINT organization_name_key UNIQUE (name);


--
-- Name: organization organization_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.organization
    ADD CONSTRAINT organization_pkey PRIMARY KEY (organization_id);


--
-- Name: recording recording_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT recording_pkey PRIMARY KEY (recording_id);


--
-- Name: recording recording_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT recording_pkey PRIMARY KEY (recording_id);


--
-- Name: safety_procedure safety_procedure_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.safety_procedure
    ADD CONSTRAINT safety_procedure_pkey PRIMARY KEY (safety_procedure_id);


--
-- Name: schema_migrations schema_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (filename);


--
-- Name: schema_migrations schema_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (filename);


--
-- Name: source_reference source_reference_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_reference
    ADD CONSTRAINT source_reference_pkey PRIMARY KEY (source_id);


--
-- Name: spare_part_reference spare_part_reference_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.spare_part_reference
    ADD CONSTRAINT spare_part_reference_pkey PRIMARY KEY (spare_part_id);


--
-- Name: sprint4_eval_query sprint4_eval_query_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sprint4_eval_query
    ADD CONSTRAINT sprint4_eval_query_pkey PRIMARY KEY (query_id);


--
-- Name: subsystem subsystem_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subsystem
    ADD CONSTRAINT subsystem_pkey PRIMARY KEY (subsystem_id);


--
-- Name: subsystem subsystem_subsystem_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subsystem
    ADD CONSTRAINT subsystem_subsystem_name_key UNIQUE (subsystem_name);


--
-- Name: technician_draft technician_draft_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT technician_draft_pkey PRIMARY KEY (draft_id);


--
-- Name: transcription transcription_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcription
    ADD CONSTRAINT transcription_pkey PRIMARY KEY (transcription_id);


--
-- Name: technician_draft technician_draft_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT technician_draft_pkey PRIMARY KEY (draft_id);


--
-- Name: transcription transcription_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcription
    ADD CONSTRAINT transcription_pkey PRIMARY KEY (transcription_id);


--
-- Name: troubleshooting_step troubleshooting_step_case_id_step_number_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.troubleshooting_step
    ADD CONSTRAINT troubleshooting_step_case_id_step_number_key UNIQUE (case_id, step_number);


--
-- Name: troubleshooting_step troubleshooting_step_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.troubleshooting_step
    ADD CONSTRAINT troubleshooting_step_pkey PRIMARY KEY (step_id);


--
-- Name: asset_criticality_assessment uq_asset_criticality_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT uq_asset_criticality_org_id UNIQUE (organization_id, assessment_id);


--
-- Name: asset_node uq_asset_node_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_node
    ADD CONSTRAINT uq_asset_node_org_id UNIQUE (organization_id, asset_id);


--
-- Name: case_decision_history uq_case_decision_history_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_history
    ADD CONSTRAINT uq_case_decision_history_org_id UNIQUE (organization_id, decision_id);


--
-- Name: asset_criticality_assessment uq_asset_criticality_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT uq_asset_criticality_org_id UNIQUE (organization_id, assessment_id);


--
-- Name: asset_node uq_asset_node_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_node
    ADD CONSTRAINT uq_asset_node_org_id UNIQUE (organization_id, asset_id);


--
-- Name: case_decision_history uq_case_decision_history_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_history
    ADD CONSTRAINT uq_case_decision_history_org_id UNIQUE (organization_id, decision_id);


--
-- Name: operational_case uq_case_reference; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT uq_case_reference UNIQUE (organization_id, case_reference);


--
-- Name: draft_attachment uq_draft_attachment_org_draft_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.draft_attachment
    ADD CONSTRAINT uq_draft_attachment_org_draft_key UNIQUE (organization_id, draft_id, client_attachment_key);


--
-- Name: draft_attachment uq_draft_attachment_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.draft_attachment
    ADD CONSTRAINT uq_draft_attachment_org_id UNIQUE (organization_id, attachment_id);


--
-- Name: extraction_draft uq_extraction_draft_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction_draft
    ADD CONSTRAINT uq_extraction_draft_org_id UNIQUE (organization_id, id);


--
-- Name: guided_session_step uq_guided_session_step_order; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.guided_session_step
    ADD CONSTRAINT uq_guided_session_step_order UNIQUE (case_id, step_order);


--
-- Name: m06_equipment_component_reference uq_m06_component_reference_mapping; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.m06_equipment_component_reference
    ADD CONSTRAINT uq_m06_component_reference_mapping UNIQUE (equipment_class_id, subsystem_assembly, component_maintainable_item, taxonomy_code);


--
-- Name: m06_equipment_component_reference uq_m06_component_reference_source_row; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.m06_equipment_component_reference
    ADD CONSTRAINT uq_m06_component_reference_source_row UNIQUE (source_sheet, source_row_number);


--
-- Name: media_evidence uq_media_evidence_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media_evidence
    ADD CONSTRAINT uq_media_evidence_org_id UNIQUE (organization_id, media_id);


--
-- Name: operational_case uq_operational_case_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT uq_operational_case_org_id UNIQUE (organization_id, case_id);


--
-- Name: media_evidence uq_media_evidence_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media_evidence
    ADD CONSTRAINT uq_media_evidence_org_id UNIQUE (organization_id, media_id);


--
-- Name: operational_case uq_operational_case_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT uq_operational_case_org_id UNIQUE (organization_id, case_id);


--
-- Name: operational_case uq_org_capture; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT uq_org_capture UNIQUE (organization_id, client_capture_id);


--
-- Name: recording uq_recording_org_client; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT uq_recording_org_client UNIQUE (organization_id, client_recording_id);


--
-- Name: recording uq_recording_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT uq_recording_org_id UNIQUE (organization_id, recording_id);


--
-- Name: technician_draft uq_technician_draft_org_client; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT uq_technician_draft_org_client UNIQUE (organization_id, client_draft_id);


--
-- Name: technician_draft uq_technician_draft_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT uq_technician_draft_org_id UNIQUE (organization_id, draft_id);


--
-- Name: transcription uq_transcription_attempt; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcription
    ADD CONSTRAINT uq_transcription_attempt UNIQUE (recording_id, attempt_number);


--
-- Name: transcription uq_transcription_org_rec_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcription
    ADD CONSTRAINT uq_transcription_org_rec_id UNIQUE (organization_id, recording_id, transcription_id);


--
-- Name: recording uq_recording_org_client; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT uq_recording_org_client UNIQUE (organization_id, client_recording_id);


--
-- Name: recording uq_recording_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT uq_recording_org_id UNIQUE (organization_id, recording_id);


--
-- Name: technician_draft uq_technician_draft_org_client; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT uq_technician_draft_org_client UNIQUE (organization_id, client_draft_id);


--
-- Name: technician_draft uq_technician_draft_org_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT uq_technician_draft_org_id UNIQUE (organization_id, draft_id);


--
-- Name: transcription uq_transcription_attempt; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcription
    ADD CONSTRAINT uq_transcription_attempt UNIQUE (recording_id, attempt_number);


--
-- Name: transcription uq_transcription_org_rec_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcription
    ADD CONSTRAINT uq_transcription_org_rec_id UNIQUE (organization_id, recording_id, transcription_id);


--
-- Name: idx_audit_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_org ON public.audit_log USING btree (organization_id);


--
-- Name: idx_case_asset; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_asset ON public.operational_case USING btree (asset_id);


--
-- Name: idx_case_class_sub; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_class_sub ON public.operational_case USING btree (equipment_class_id, subsystem_id, case_status);


--
-- Name: idx_case_collision_verified; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_collision_verified ON public.operational_case USING btree (organization_id, collision_cluster_id) WHERE ((case_status = 'VERIFIED'::text) AND (deleted_at IS NULL));


--
-- Name: idx_case_fts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_fts ON public.operational_case USING gin (to_tsvector('simple'::regconfig, ((((((COALESCE(symptom_text, ''::text) || ' '::text) || COALESCE(symptom_structured, ''::text)) || ' '::text) || COALESCE(failure_effect, ''::text)) || ' '::text) || COALESCE(primary_suspected_cause, ''::text))));


--
-- Name: idx_case_model; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_model ON public.operational_case USING btree (equipment_model_id);


--
-- Name: idx_case_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_org ON public.operational_case USING btree (organization_id);


--
-- Name: idx_case_org_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_org_active ON public.operational_case USING btree (organization_id, created_at DESC) WHERE (deleted_at IS NULL);


--
-- Name: idx_case_safety_proc; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_safety_proc ON public.case_safety_procedure USING btree (safety_procedure_id);


--
-- Name: idx_case_source_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_source_source ON public.case_source USING btree (source_id);


--
-- Name: idx_case_spare_part; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_case_spare_part ON public.case_spare_part USING btree (spare_part_id);


--
-- Name: idx_class_subsystem_sub; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_class_subsystem_sub ON public.class_subsystem USING btree (subsystem_id);


--
-- Name: idx_fm_tax_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_fm_tax_class ON public.failure_mode_taxonomy USING btree (equipment_class_id);


--
-- Name: idx_fm_tax_subsystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_fm_tax_subsystem ON public.failure_mode_taxonomy USING btree (subsystem_id);


--
-- Name: idx_fm_vocab_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_fm_vocab_class ON public.failure_mode_vocabulary USING btree (equipment_class_id);


--
-- Name: idx_guided_step_org_case; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_guided_step_org_case ON public.guided_session_step USING btree (organization_id, case_id, step_order);


--
-- Name: idx_hc_embedding_verified_hnsw; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_hc_embedding_verified_hnsw ON public.historical_case USING hnsw (embedding public.vector_cosine_ops) WHERE ((status = 'VERIFIED'::text) AND (embedding IS NOT NULL));


--
-- Name: idx_hc_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_hc_org ON public.historical_case USING btree (organization_id);


--
-- Name: idx_hc_strict; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_hc_strict ON public.historical_case USING btree (equipment_class_id, subsystem_id, status);


--
-- Name: idx_mapping_case; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mapping_case ON public.case_failure_mapping USING btree (case_id);


--
-- Name: idx_mapping_taxonomy; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mapping_taxonomy ON public.case_failure_mapping USING btree (taxonomy_code);


--
-- Name: idx_mapping_vocab; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mapping_vocab ON public.case_failure_mapping USING btree (failure_mode_id);


--
-- Name: idx_meas_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_meas_class ON public.measurement_reference USING btree (equipment_class_id);


--
-- Name: idx_meas_subsystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_meas_subsystem ON public.measurement_reference USING btree (subsystem_id);


--
-- Name: idx_meas_taxonomy; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_meas_taxonomy ON public.measurement_reference USING btree (taxonomy_code);


--
-- Name: idx_media_case; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_media_case ON public.media_evidence USING btree (case_id);


--
-- Name: idx_media_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_media_org ON public.media_evidence USING btree (organization_id);


--
-- Name: idx_model_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_model_class ON public.equipment_model USING btree (equipment_class_id);


--
-- Name: idx_safety_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_safety_class ON public.safety_procedure USING btree (equipment_class_id);


--
-- Name: idx_step_case; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_step_case ON public.troubleshooting_step USING btree (case_id);


--
-- Name: idx_verification_case; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_verification_case ON public.case_verification USING btree (case_id);


--
-- Name: ix_app_user_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_app_user_org ON public.app_user USING btree (organization_id);


--
-- Name: ix_asset_criticality_org_asset; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_criticality_org_asset ON public.asset_criticality_assessment USING btree (organization_id, asset_id, assessed_at DESC) WHERE (deleted_at IS NULL);


--
-- Name: ix_asset_criticality_org_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_criticality_org_status ON public.asset_criticality_assessment USING btree (organization_id, status) WHERE (deleted_at IS NULL);


--
-- Name: ix_app_user_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_app_user_org ON public.app_user USING btree (organization_id);


--
-- Name: ix_asset_criticality_org_asset; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_criticality_org_asset ON public.asset_criticality_assessment USING btree (organization_id, asset_id, assessed_at DESC) WHERE (deleted_at IS NULL);


--
-- Name: ix_asset_criticality_org_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_criticality_org_status ON public.asset_criticality_assessment USING btree (organization_id, status) WHERE (deleted_at IS NULL);


--
-- Name: ix_asset_node_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_node_class ON public.asset_node USING btree (equipment_class_id);


--
-- Name: ix_asset_node_model; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_node_model ON public.asset_node USING btree (equipment_model_id);


--
-- Name: ix_asset_node_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_node_org ON public.asset_node USING btree (organization_id);


--
-- Name: ix_asset_node_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_asset_node_parent ON public.asset_node USING btree (parent_asset_id);


--
-- Name: ix_case_decision_history_org_case_cycle; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_case_decision_history_org_case_cycle ON public.case_decision_history USING btree (organization_id, case_id, review_cycle, decided_at DESC);


--
-- Name: ix_case_fts_verified_gin; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_case_fts_verified_gin ON public.operational_case USING gin (to_tsvector('simple'::regconfig, ((((((COALESCE(symptom_text, ''::text) || ' '::text) || COALESCE(symptom_structured, ''::text)) || ' '::text) || COALESCE(failure_effect, ''::text)) || ' '::text) || COALESCE(primary_suspected_cause, ''::text)))) WHERE ((case_status = 'VERIFIED'::text) AND (retrieval_eligibility = 'eligible'::text) AND (deleted_at IS NULL));


--
-- Name: ix_case_org_status_updated; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_case_org_status_updated ON public.operational_case USING btree (organization_id, case_status, status_updated_at DESC) WHERE (deleted_at IS NULL);


--
-- Name: ix_case_search_tsv_verified_gin; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_case_search_tsv_verified_gin ON public.operational_case USING gin (search_tsv) WHERE ((case_status = 'VERIFIED'::text) AND (retrieval_eligibility = 'eligible'::text) AND (deleted_at IS NULL));


--
-- Name: ix_criticality_factor_org_assessment; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_criticality_factor_org_assessment ON public.criticality_factor_score USING btree (organization_id, assessment_id) WHERE (deleted_at IS NULL);


--
-- Name: ix_decision_evidence_org_decision; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_decision_evidence_org_decision ON public.case_decision_evidence USING btree (organization_id, decision_id);


--
-- Name: ix_draft_attachment_org_draft; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_draft_attachment_org_draft ON public.draft_attachment USING btree (organization_id, draft_id) WHERE (deleted_at IS NULL);


--
-- Name: ix_extraction_draft_org_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_extraction_draft_org_created ON public.extraction_draft USING btree (organization_id, created_at DESC);


--
-- Name: ix_extraction_draft_org_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_extraction_draft_org_status ON public.extraction_draft USING btree (organization_id, status);


--
-- Name: ix_extraction_draft_recording; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_extraction_draft_recording ON public.extraction_draft USING btree (organization_id, recording_id) WHERE (recording_id IS NOT NULL);


--
-- Name: ix_extraction_draft_transcription; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_extraction_draft_transcription ON public.extraction_draft USING btree (organization_id, transcription_id) WHERE (transcription_id IS NOT NULL);


--
-- Name: ix_fmea_assessment_org_asset; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fmea_assessment_org_asset ON public.fmea_assessment USING btree (organization_id, asset_id) WHERE ((asset_id IS NOT NULL) AND (deleted_at IS NULL));


--
-- Name: ix_fmea_assessment_org_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fmea_assessment_org_class ON public.fmea_assessment USING btree (organization_id, equipment_class_id) WHERE (deleted_at IS NULL);


--
-- Name: ix_fmea_assessment_org_subsystem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fmea_assessment_org_subsystem ON public.fmea_assessment USING btree (organization_id, subsystem_id) WHERE ((subsystem_id IS NOT NULL) AND (deleted_at IS NULL));


--
-- Name: ix_fmea_assessment_org_taxonomy; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_fmea_assessment_org_taxonomy ON public.fmea_assessment USING btree (organization_id, taxonomy_code) WHERE ((taxonomy_code IS NOT NULL) AND (deleted_at IS NULL));


--
-- Name: ix_guided_session_step_org_case; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_guided_session_step_org_case ON public.guided_session_step USING btree (organization_id, case_id, step_order);


--
-- Name: ix_hc_verified_org_model_class_sub; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_hc_verified_org_model_class_sub ON public.historical_case USING btree (organization_id, embedding_model, equipment_class_id, subsystem_id) WHERE ((status = 'VERIFIED'::text) AND (embedding IS NOT NULL));


--
-- Name: ix_m06_component_reference_class; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_m06_component_reference_class ON public.m06_equipment_component_reference USING btree (equipment_class_id);


--
-- Name: ix_recording_org_status_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_recording_org_status_created ON public.recording USING btree (organization_id, processing_status, created_at DESC);


--
-- Name: ix_recording_org_user_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_recording_org_user_created ON public.recording USING btree (organization_id, uploaded_by, created_at DESC);


--
-- Name: ix_technician_draft_org_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_technician_draft_org_created ON public.technician_draft USING btree (organization_id, created_at DESC) WHERE (deleted_at IS NULL);


--
-- Name: ix_technician_draft_org_creator_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_technician_draft_org_creator_created ON public.technician_draft USING btree (organization_id, created_by, created_at DESC) WHERE (deleted_at IS NULL);


--
-- Name: ix_technician_draft_org_recording; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_technician_draft_org_recording ON public.technician_draft USING btree (organization_id, recording_id) WHERE (recording_id IS NOT NULL);


--
-- Name: ix_technician_draft_org_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_technician_draft_org_status ON public.technician_draft USING btree (organization_id, status) WHERE (deleted_at IS NULL);


--
-- Name: uq_app_user_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_app_user_email ON public.app_user USING btree (lower(email));


--
-- Name: uq_case_decision_one_approval_per_reviewer; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_case_decision_one_approval_per_reviewer ON public.case_decision_history USING btree (organization_id, case_id, review_cycle, reviewer_id) WHERE (decision = 'APPROVED'::text);


--
-- Name: uq_case_decision_one_approval_per_stage; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_case_decision_one_approval_per_stage ON public.case_decision_history USING btree (organization_id, case_id, review_cycle, review_stage) WHERE (decision = 'APPROVED'::text);


--
-- Name: uq_case_verification_final_decision; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_case_verification_final_decision ON public.case_verification USING btree (case_id) WHERE (overall_decision = ANY (ARRAY['APPROVED'::text, 'APPROVED WITH CHANGES'::text, 'REJECTED'::text]));


--
-- Name: uq_criticality_factor_active_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_criticality_factor_active_code ON public.criticality_factor_score USING btree (organization_id, assessment_id, factor_code) WHERE (deleted_at IS NULL);


--
-- Name: uq_decision_evidence_attachment; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_decision_evidence_attachment ON public.case_decision_evidence USING btree (organization_id, decision_id, attachment_id) WHERE (attachment_id IS NOT NULL);


--
-- Name: uq_decision_evidence_media; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_decision_evidence_media ON public.case_decision_evidence USING btree (organization_id, decision_id, media_id) WHERE (media_id IS NOT NULL);


--
-- Name: uq_decision_evidence_recording; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_decision_evidence_recording ON public.case_decision_evidence USING btree (organization_id, decision_id, recording_id) WHERE (recording_id IS NOT NULL);


--
-- Name: uq_extraction_draft_live_per_transcription; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_extraction_draft_live_per_transcription ON public.extraction_draft USING btree (transcription_id) WHERE ((transcription_id IS NOT NULL) AND (status <> 'REJECTED'::text));


--
-- Name: uq_transcription_one_completed; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_transcription_one_completed ON public.transcription USING btree (recording_id) WHERE (status = 'COMPLETED'::text);


--
-- Name: case_decision_history trg_case_decision_history_before_insert; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_case_decision_history_before_insert BEFORE INSERT ON public.case_decision_history FOR EACH ROW EXECUTE FUNCTION public.enforce_case_decision_history_insert();


--
-- Name: operational_case trg_operational_case_lifecycle; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_operational_case_lifecycle BEFORE UPDATE OF case_status, deleted_at ON public.operational_case FOR EACH ROW EXECUTE FUNCTION public.enforce_operational_case_lifecycle();


--
-- Name: operational_case trg_operational_case_sync_historical_status; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_operational_case_sync_historical_status AFTER UPDATE OF case_status, deleted_at ON public.operational_case FOR EACH ROW EXECUTE FUNCTION public.sync_historical_case_status();


--
-- Name: asset_node trg_prevent_asset_hierarchy_cycle; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_prevent_asset_hierarchy_cycle BEFORE INSERT OR UPDATE OF parent_asset_id ON public.asset_node FOR EACH ROW EXECUTE FUNCTION public.prevent_asset_hierarchy_cycle();


--
-- Name: app_user app_user_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.app_user
    ADD CONSTRAINT app_user_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: asset_criticality_assessment asset_criticality_assessment_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT asset_criticality_assessment_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: app_user app_user_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.app_user
    ADD CONSTRAINT app_user_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: asset_criticality_assessment asset_criticality_assessment_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT asset_criticality_assessment_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: asset_node asset_node_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_node
    ADD CONSTRAINT asset_node_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: asset_node asset_node_equipment_model_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_node
    ADD CONSTRAINT asset_node_equipment_model_id_fkey FOREIGN KEY (equipment_model_id) REFERENCES public.equipment_model(equipment_model_id) ON DELETE RESTRICT;


--
-- Name: asset_node asset_node_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_node
    ADD CONSTRAINT asset_node_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: audit_log audit_log_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_log
    ADD CONSTRAINT audit_log_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: case_decision_evidence case_decision_evidence_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_evidence
    ADD CONSTRAINT case_decision_evidence_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: case_decision_history case_decision_history_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_history
    ADD CONSTRAINT case_decision_history_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: case_failure_mapping case_failure_mapping_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_failure_mapping
    ADD CONSTRAINT case_failure_mapping_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: case_failure_mapping case_failure_mapping_failure_mode_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_failure_mapping
    ADD CONSTRAINT case_failure_mapping_failure_mode_id_fkey FOREIGN KEY (failure_mode_id) REFERENCES public.failure_mode_vocabulary(failure_mode_id) ON DELETE RESTRICT;


--
-- Name: case_failure_mapping case_failure_mapping_taxonomy_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_failure_mapping
    ADD CONSTRAINT case_failure_mapping_taxonomy_code_fkey FOREIGN KEY (taxonomy_code) REFERENCES public.failure_mode_taxonomy(taxonomy_code) ON DELETE RESTRICT;


--
-- Name: case_safety_procedure case_safety_procedure_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_safety_procedure
    ADD CONSTRAINT case_safety_procedure_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: case_safety_procedure case_safety_procedure_safety_procedure_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_safety_procedure
    ADD CONSTRAINT case_safety_procedure_safety_procedure_id_fkey FOREIGN KEY (safety_procedure_id) REFERENCES public.safety_procedure(safety_procedure_id) ON DELETE RESTRICT;


--
-- Name: case_source case_source_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_source
    ADD CONSTRAINT case_source_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: case_source case_source_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_source
    ADD CONSTRAINT case_source_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.source_reference(source_id) ON DELETE RESTRICT;


--
-- Name: case_spare_part case_spare_part_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_spare_part
    ADD CONSTRAINT case_spare_part_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: case_spare_part case_spare_part_spare_part_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_spare_part
    ADD CONSTRAINT case_spare_part_spare_part_id_fkey FOREIGN KEY (spare_part_id) REFERENCES public.spare_part_reference(spare_part_id) ON DELETE RESTRICT;


--
-- Name: case_verification case_verification_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_verification
    ADD CONSTRAINT case_verification_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: class_subsystem class_subsystem_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.class_subsystem
    ADD CONSTRAINT class_subsystem_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: class_subsystem class_subsystem_subsystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.class_subsystem
    ADD CONSTRAINT class_subsystem_subsystem_id_fkey FOREIGN KEY (subsystem_id) REFERENCES public.subsystem(subsystem_id) ON DELETE RESTRICT;


--
-- Name: criticality_factor_score criticality_factor_score_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.criticality_factor_score
    ADD CONSTRAINT criticality_factor_score_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: draft_attachment draft_attachment_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.draft_attachment
    ADD CONSTRAINT draft_attachment_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: criticality_factor_score criticality_factor_score_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.criticality_factor_score
    ADD CONSTRAINT criticality_factor_score_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: draft_attachment draft_attachment_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.draft_attachment
    ADD CONSTRAINT draft_attachment_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: equipment_model equipment_model_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.equipment_model
    ADD CONSTRAINT equipment_model_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: extraction_draft extraction_draft_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction_draft
    ADD CONSTRAINT extraction_draft_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: extraction_draft extraction_draft_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction_draft
    ADD CONSTRAINT extraction_draft_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: failure_mode_taxonomy failure_mode_taxonomy_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failure_mode_taxonomy
    ADD CONSTRAINT failure_mode_taxonomy_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: failure_mode_taxonomy failure_mode_taxonomy_subsystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failure_mode_taxonomy
    ADD CONSTRAINT failure_mode_taxonomy_subsystem_id_fkey FOREIGN KEY (subsystem_id) REFERENCES public.subsystem(subsystem_id) ON DELETE RESTRICT;


--
-- Name: failure_mode_vocabulary failure_mode_vocabulary_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failure_mode_vocabulary
    ADD CONSTRAINT failure_mode_vocabulary_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: asset_criticality_assessment fk_asset_criticality_asset; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT fk_asset_criticality_asset FOREIGN KEY (organization_id, asset_id) REFERENCES public.asset_node(organization_id, asset_id) ON DELETE RESTRICT;


--
-- Name: asset_criticality_assessment fk_asset_criticality_asset; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_criticality_assessment
    ADD CONSTRAINT fk_asset_criticality_asset FOREIGN KEY (organization_id, asset_id) REFERENCES public.asset_node(organization_id, asset_id) ON DELETE RESTRICT;


--
-- Name: asset_node fk_asset_node_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.asset_node
    ADD CONSTRAINT fk_asset_node_parent FOREIGN KEY (parent_asset_id) REFERENCES public.asset_node(asset_id) ON UPDATE RESTRICT ON DELETE RESTRICT;


--
-- Name: operational_case fk_case_class_subsystem; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT fk_case_class_subsystem FOREIGN KEY (equipment_class_id, subsystem_id) REFERENCES public.class_subsystem(equipment_class_id, subsystem_id) ON DELETE RESTRICT;


--
-- Name: case_decision_history fk_case_decision_history_case; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_history
    ADD CONSTRAINT fk_case_decision_history_case FOREIGN KEY (organization_id, case_id) REFERENCES public.operational_case(organization_id, case_id) ON DELETE RESTRICT;


--
-- Name: criticality_factor_score fk_criticality_factor_assessment; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.criticality_factor_score
    ADD CONSTRAINT fk_criticality_factor_assessment FOREIGN KEY (organization_id, assessment_id) REFERENCES public.asset_criticality_assessment(organization_id, assessment_id) ON DELETE RESTRICT;


--
-- Name: case_decision_evidence fk_decision_evidence_attachment; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_evidence
    ADD CONSTRAINT fk_decision_evidence_attachment FOREIGN KEY (organization_id, attachment_id) REFERENCES public.draft_attachment(organization_id, attachment_id) ON DELETE RESTRICT;


--
-- Name: case_decision_evidence fk_decision_evidence_decision; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_evidence
    ADD CONSTRAINT fk_decision_evidence_decision FOREIGN KEY (organization_id, decision_id) REFERENCES public.case_decision_history(organization_id, decision_id) ON DELETE RESTRICT;


--
-- Name: case_decision_evidence fk_decision_evidence_media; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_evidence
    ADD CONSTRAINT fk_decision_evidence_media FOREIGN KEY (organization_id, media_id) REFERENCES public.media_evidence(organization_id, media_id) ON DELETE RESTRICT;


--
-- Name: case_decision_evidence fk_decision_evidence_recording; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.case_decision_evidence
    ADD CONSTRAINT fk_decision_evidence_recording FOREIGN KEY (organization_id, recording_id) REFERENCES public.recording(organization_id, recording_id) ON DELETE RESTRICT;


--
-- Name: draft_attachment fk_draft_attachment_draft; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.draft_attachment
    ADD CONSTRAINT fk_draft_attachment_draft FOREIGN KEY (organization_id, draft_id) REFERENCES public.technician_draft(organization_id, draft_id) ON DELETE RESTRICT;


--
-- Name: extraction_draft fk_extraction_draft_recording; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction_draft
    ADD CONSTRAINT fk_extraction_draft_recording FOREIGN KEY (organization_id, recording_id) REFERENCES public.recording(organization_id, recording_id) ON DELETE RESTRICT;


--
-- Name: extraction_draft fk_extraction_draft_transcription; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction_draft
    ADD CONSTRAINT fk_extraction_draft_transcription FOREIGN KEY (organization_id, recording_id, transcription_id) REFERENCES public.transcription(organization_id, recording_id, transcription_id) ON DELETE RESTRICT;


--
-- Name: fmea_assessment fk_fmea_assessment_asset; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fmea_assessment
    ADD CONSTRAINT fk_fmea_assessment_asset FOREIGN KEY (organization_id, asset_id) REFERENCES public.asset_node(organization_id, asset_id) ON DELETE RESTRICT;


--
-- Name: guided_session_step fk_guided_session_step_org_case; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.guided_session_step
    ADD CONSTRAINT fk_guided_session_step_org_case FOREIGN KEY (organization_id, case_id) REFERENCES public.operational_case(organization_id, case_id) ON DELETE RESTRICT;


--
-- Name: media_evidence fk_media_evidence_case_org; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media_evidence
    ADD CONSTRAINT fk_media_evidence_case_org FOREIGN KEY (organization_id, case_id) REFERENCES public.operational_case(organization_id, case_id) ON DELETE RESTRICT;


--
-- Name: technician_draft fk_technician_draft_case; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT fk_technician_draft_case FOREIGN KEY (organization_id, case_id) REFERENCES public.operational_case(organization_id, case_id) ON DELETE RESTRICT;


--
-- Name: technician_draft fk_technician_draft_extraction; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT fk_technician_draft_extraction FOREIGN KEY (organization_id, extraction_draft_id) REFERENCES public.extraction_draft(organization_id, id) ON DELETE RESTRICT;


--
-- Name: technician_draft fk_technician_draft_recording; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT fk_technician_draft_recording FOREIGN KEY (organization_id, recording_id) REFERENCES public.recording(organization_id, recording_id) ON DELETE RESTRICT;


--
-- Name: transcription fk_transcription_recording; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcription
    ADD CONSTRAINT fk_transcription_recording FOREIGN KEY (organization_id, recording_id) REFERENCES public.recording(organization_id, recording_id) ON DELETE RESTRICT;


--
-- Name: fmea_assessment fmea_assessment_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fmea_assessment
    ADD CONSTRAINT fmea_assessment_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: fmea_assessment fmea_assessment_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fmea_assessment
    ADD CONSTRAINT fmea_assessment_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: fmea_assessment fmea_assessment_subsystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fmea_assessment
    ADD CONSTRAINT fmea_assessment_subsystem_id_fkey FOREIGN KEY (subsystem_id) REFERENCES public.subsystem(subsystem_id) ON DELETE RESTRICT;


--
-- Name: fmea_assessment fmea_assessment_taxonomy_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fmea_assessment
    ADD CONSTRAINT fmea_assessment_taxonomy_code_fkey FOREIGN KEY (taxonomy_code) REFERENCES public.failure_mode_taxonomy(taxonomy_code) ON DELETE RESTRICT;


--
-- Name: guided_session_step guided_session_step_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.guided_session_step
    ADD CONSTRAINT guided_session_step_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: guided_session_step guided_session_step_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.guided_session_step
    ADD CONSTRAINT guided_session_step_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: historical_case historical_case_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.historical_case
    ADD CONSTRAINT historical_case_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: historical_case historical_case_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.historical_case
    ADD CONSTRAINT historical_case_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: historical_case historical_case_equipment_model_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.historical_case
    ADD CONSTRAINT historical_case_equipment_model_id_fkey FOREIGN KEY (equipment_model_id) REFERENCES public.equipment_model(equipment_model_id) ON DELETE RESTRICT;


--
-- Name: historical_case historical_case_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.historical_case
    ADD CONSTRAINT historical_case_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: historical_case historical_case_subsystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.historical_case
    ADD CONSTRAINT historical_case_subsystem_id_fkey FOREIGN KEY (subsystem_id) REFERENCES public.subsystem(subsystem_id) ON DELETE RESTRICT;


--
-- Name: m06_equipment_component_reference m06_equipment_component_reference_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.m06_equipment_component_reference
    ADD CONSTRAINT m06_equipment_component_reference_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: measurement_reference measurement_reference_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.measurement_reference
    ADD CONSTRAINT measurement_reference_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: measurement_reference measurement_reference_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.measurement_reference
    ADD CONSTRAINT measurement_reference_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.source_reference(source_id) ON DELETE RESTRICT;


--
-- Name: measurement_reference measurement_reference_subsystem_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.measurement_reference
    ADD CONSTRAINT measurement_reference_subsystem_id_fkey FOREIGN KEY (subsystem_id) REFERENCES public.subsystem(subsystem_id) ON DELETE RESTRICT;


--
-- Name: measurement_reference measurement_reference_taxonomy_code_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.measurement_reference
    ADD CONSTRAINT measurement_reference_taxonomy_code_fkey FOREIGN KEY (taxonomy_code) REFERENCES public.failure_mode_taxonomy(taxonomy_code) ON DELETE RESTRICT;


--
-- Name: media_evidence media_evidence_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media_evidence
    ADD CONSTRAINT media_evidence_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: media_evidence media_evidence_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.media_evidence
    ADD CONSTRAINT media_evidence_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: operational_case operational_case_asset_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT operational_case_asset_id_fkey FOREIGN KEY (asset_id) REFERENCES public.asset_node(asset_id) ON DELETE RESTRICT;


--
-- Name: operational_case operational_case_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT operational_case_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: operational_case operational_case_equipment_model_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT operational_case_equipment_model_id_fkey FOREIGN KEY (equipment_model_id) REFERENCES public.equipment_model(equipment_model_id) ON DELETE RESTRICT;


--
-- Name: operational_case operational_case_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.operational_case
    ADD CONSTRAINT operational_case_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: recording recording_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT recording_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: recording recording_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.recording
    ADD CONSTRAINT recording_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: safety_procedure safety_procedure_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.safety_procedure
    ADD CONSTRAINT safety_procedure_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: safety_procedure safety_procedure_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.safety_procedure
    ADD CONSTRAINT safety_procedure_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.source_reference(source_id) ON DELETE RESTRICT;


--
-- Name: spare_part_reference spare_part_reference_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.spare_part_reference
    ADD CONSTRAINT spare_part_reference_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.source_reference(source_id) ON DELETE RESTRICT;


--
-- Name: sprint4_eval_query sprint4_eval_query_equipment_class_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sprint4_eval_query
    ADD CONSTRAINT sprint4_eval_query_equipment_class_id_fkey FOREIGN KEY (equipment_class_id) REFERENCES public.equipment_class(equipment_class_id) ON DELETE RESTRICT;


--
-- Name: sprint4_eval_query sprint4_eval_query_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sprint4_eval_query
    ADD CONSTRAINT sprint4_eval_query_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: technician_draft technician_draft_organization_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.technician_draft
    ADD CONSTRAINT technician_draft_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organization(organization_id) ON DELETE RESTRICT;


--
-- Name: troubleshooting_step troubleshooting_step_case_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.troubleshooting_step
    ADD CONSTRAINT troubleshooting_step_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.operational_case(case_id) ON DELETE RESTRICT;


--
-- Name: app_user; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.app_user ENABLE ROW LEVEL SECURITY;

--
-- Name: asset_criticality_assessment; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.asset_criticality_assessment ENABLE ROW LEVEL SECURITY;

--
-- Name: app_user; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.app_user ENABLE ROW LEVEL SECURITY;

--
-- Name: asset_criticality_assessment; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.asset_criticality_assessment ENABLE ROW LEVEL SECURITY;

--
-- Name: asset_node; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.asset_node ENABLE ROW LEVEL SECURITY;

--
-- Name: audit_log; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.audit_log ENABLE ROW LEVEL SECURITY;

--
-- Name: case_decision_evidence; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.case_decision_evidence ENABLE ROW LEVEL SECURITY;

--
-- Name: case_decision_history; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.case_decision_history ENABLE ROW LEVEL SECURITY;

--
-- Name: case_failure_mapping; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.case_failure_mapping ENABLE ROW LEVEL SECURITY;

--
-- Name: case_safety_procedure; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.case_safety_procedure ENABLE ROW LEVEL SECURITY;

--
-- Name: case_source; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.case_source ENABLE ROW LEVEL SECURITY;

--
-- Name: case_spare_part; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.case_spare_part ENABLE ROW LEVEL SECURITY;

--
-- Name: case_verification; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.case_verification ENABLE ROW LEVEL SECURITY;

--
-- Name: criticality_factor_score; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.criticality_factor_score ENABLE ROW LEVEL SECURITY;

--
-- Name: draft_attachment; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.draft_attachment ENABLE ROW LEVEL SECURITY;

--
-- Name: extraction_draft; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.extraction_draft ENABLE ROW LEVEL SECURITY;

--
-- Name: fmea_assessment; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.fmea_assessment ENABLE ROW LEVEL SECURITY;

--
-- Name: guided_session_step; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.guided_session_step ENABLE ROW LEVEL SECURITY;

--
-- Name: historical_case; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.historical_case ENABLE ROW LEVEL SECURITY;

--
-- Name: media_evidence; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.media_evidence ENABLE ROW LEVEL SECURITY;

--
-- Name: operational_case; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.operational_case ENABLE ROW LEVEL SECURITY;

--
-- Name: organization; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.organization ENABLE ROW LEVEL SECURITY;

--
-- Name: recording; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.recording ENABLE ROW LEVEL SECURITY;

--
-- Name: sprint4_eval_query; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.sprint4_eval_query ENABLE ROW LEVEL SECURITY;

--
-- Name: technician_draft; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.technician_draft ENABLE ROW LEVEL SECURITY;

--
-- Name: app_user tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.app_user FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: asset_criticality_assessment tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.asset_criticality_assessment FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: asset_node tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.asset_node FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: audit_log tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.audit_log FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_evidence tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_decision_evidence FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_history tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_decision_history FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_evidence tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_decision_evidence FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_history tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_decision_history FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_failure_mapping tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_failure_mapping FOR INSERT WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_failure_mapping.case_id))));


--
-- Name: case_safety_procedure tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_safety_procedure FOR INSERT WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_safety_procedure.case_id))));


--
-- Name: case_source tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_source FOR INSERT WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_source.case_id))));


--
-- Name: case_spare_part tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_spare_part FOR INSERT WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_spare_part.case_id))));


--
-- Name: case_verification tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.case_verification FOR INSERT WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_verification.case_id))));


--
-- Name: criticality_factor_score tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.criticality_factor_score FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: draft_attachment tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.draft_attachment FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: extraction_draft tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.extraction_draft FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: fmea_assessment tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.fmea_assessment FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: guided_session_step tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.guided_session_step FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: historical_case tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.historical_case FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: media_evidence tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.media_evidence FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: operational_case tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.operational_case FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: recording tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.recording FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: technician_draft tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.technician_draft FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: transcription tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.transcription FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: recording tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.recording FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: technician_draft tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.technician_draft FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: transcription tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.transcription FOR INSERT WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: troubleshooting_step tenant_insert; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_insert ON public.troubleshooting_step FOR INSERT WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = troubleshooting_step.case_id))));


--
-- Name: app_user tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.app_user FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: asset_criticality_assessment tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.asset_criticality_assessment FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: app_user tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.app_user FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: asset_criticality_assessment tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.asset_criticality_assessment FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: asset_node tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.asset_node FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: audit_log tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.audit_log FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_evidence tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_decision_evidence FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_history tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_decision_history FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_evidence tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_decision_evidence FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_decision_history tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_decision_history FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_failure_mapping tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_failure_mapping FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_failure_mapping.case_id))));


--
-- Name: case_safety_procedure tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_safety_procedure FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_safety_procedure.case_id))));


--
-- Name: case_source tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_source FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_source.case_id))));


--
-- Name: case_spare_part tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_spare_part FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_spare_part.case_id))));


--
-- Name: case_verification tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.case_verification FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_verification.case_id))));


--
-- Name: criticality_factor_score tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.criticality_factor_score FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: draft_attachment tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.draft_attachment FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: extraction_draft tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.extraction_draft FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: fmea_assessment tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.fmea_assessment FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: guided_session_step tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.guided_session_step FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: historical_case tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.historical_case FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: media_evidence tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.media_evidence FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: operational_case tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.operational_case FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: organization tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.organization FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: recording tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.recording FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: sprint4_eval_query tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.sprint4_eval_query FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: technician_draft tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.technician_draft FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: transcription tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.transcription FOR SELECT USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: troubleshooting_step tenant_select; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_select ON public.troubleshooting_step FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = troubleshooting_step.case_id))));


--
-- Name: asset_criticality_assessment tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.asset_criticality_assessment FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: asset_criticality_assessment tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.asset_criticality_assessment FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: asset_node tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.asset_node FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: case_failure_mapping tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.case_failure_mapping FOR UPDATE USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_failure_mapping.case_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_failure_mapping.case_id))));


--
-- Name: case_safety_procedure tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.case_safety_procedure FOR UPDATE USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_safety_procedure.case_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_safety_procedure.case_id))));


--
-- Name: case_source tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.case_source FOR UPDATE USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_source.case_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_source.case_id))));


--
-- Name: case_spare_part tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.case_spare_part FOR UPDATE USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_spare_part.case_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_spare_part.case_id))));


--
-- Name: case_verification tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.case_verification FOR UPDATE USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_verification.case_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = case_verification.case_id))));


--
-- Name: criticality_factor_score tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.criticality_factor_score FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: draft_attachment tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.draft_attachment FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: extraction_draft tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.extraction_draft FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: fmea_assessment tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.fmea_assessment FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: guided_session_step tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.guided_session_step FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: historical_case tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.historical_case FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: media_evidence tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.media_evidence FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: operational_case tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.operational_case FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: recording tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.recording FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: technician_draft tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.technician_draft FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: recording tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.recording FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: technician_draft tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.technician_draft FOR UPDATE USING ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid)) WITH CHECK ((organization_id = (NULLIF(current_setting('app.current_org_id'::text, true), ''::text))::uuid));


--
-- Name: troubleshooting_step tenant_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_update ON public.troubleshooting_step FOR UPDATE USING ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = troubleshooting_step.case_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.operational_case c
  WHERE (c.case_id = troubleshooting_step.case_id))));


--
-- Name: transcription; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.transcription ENABLE ROW LEVEL SECURITY;

--
-- Name: transcription; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.transcription ENABLE ROW LEVEL SECURITY;

--
-- Name: troubleshooting_step; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.troubleshooting_step ENABLE ROW LEVEL SECURITY;

--
-- PostgreSQL database dump complete
--

\unrestrict 6sKhNMLh4lly271wAO23ZufuwuQIdlv0peeCIXLvfnNZg7jiexIwmum1Jn2URQx

