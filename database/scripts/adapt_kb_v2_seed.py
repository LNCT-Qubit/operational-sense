#!/usr/bin/env python3
"""Generate idempotent PostgreSQL seed SQL from Operational_Sense_KB_v2_Fixed_and_Improved.xlsx.

Usage (from repo root or database/):
    python database/scripts/adapt_kb_v2_seed.py

Uses only Python standard library modules (zipfile + xml.etree.ElementTree) so zero external
pip dependencies are required. Outputs:
    database/seed_data/030_seed_kb_v2_adapted.sql
"""
from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_XLSX = ROOT / "seed_data" / "sources" / "Operational_Sense_KB_v2_Fixed_and_Improved.xlsx"
DEFAULT_OUT = ROOT / "seed_data" / "030_seed_kb_v2_adapted.sql"

PLANT_A_FALLBACK_UUID = "b2a7dce7-b449-4381-ba3b-b520f2c88c2e"
PLANT_B_UUID = "c3b8edf8-c550-4492-cb4c-c631a3d99d3f"
PLANT_B_NAME = "Utility Plant B (RLS Tenant)"

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

EQUIPMENT_CLASS_META = {
    "EQ-PUMP": (
        "Centrifugal Pump",
        "Rotodynamic machine that adds energy to a liquid via an impeller.",
    ),
    "EQ-MOTOR": (
        "Three-Phase Induction Motor",
        "AC machine converting electrical to mechanical energy via rotating magnetic field.",
    ),
    "EQ-COMP": (
        "Rotary Screw Air Compressor",
        "Positive-displacement compressor using meshing screw rotors, usually oil-flooded.",
    ),
}

CLASS_NAME_TO_ID = {
    "centrifugal pump": "EQ-PUMP",
    "three-phase induction motor": "EQ-MOTOR",
    "rotary screw air compressor": "EQ-COMP",
}


def _col_index(cell_ref: str) -> int:
    match = re.match(r"^([A-Z]+)", cell_ref or "")
    idx = 0
    for ch in (match.group(1) if match else ""):
        idx = idx * 26 + (ord(ch) - 64)
    return max(0, idx - 1)


def read_xlsx_sheets(xlsx_path: Path) -> dict[str, list[list[str]]]:
    sheets: dict[str, list[list[str]]] = {}
    with zipfile.ZipFile(xlsx_path) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{{{NS_MAIN}}}si"):
                shared_strings.append("".join(t.text or "" for t in si.iter(f"{{{NS_MAIN}}}t")))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rels = {r.attrib["Id"]: r.attrib["Target"].lstrip("/") for r in rels_root}

        for sh in wb_root.findall(f".//{{{NS_MAIN}}}sheet"):
            name = sh.attrib["name"]
            rid = sh.attrib[f"{{{NS_REL}}}id"]
            target = rels[rid]
            if not target.startswith("xl/"):
                target = "xl/" + target

            sheet_root = ET.fromstring(zf.read(target))
            rows: list[list[str]] = []
            for row_el in sheet_root.findall(f".//{{{NS_MAIN}}}sheetData/{{{NS_MAIN}}}row"):
                cell_map: dict[int, str] = {}
                for c in row_el.findall(f"{{{NS_MAIN}}}c"):
                    idx = _col_index(c.attrib.get("r", ""))
                    ctype = c.attrib.get("t")
                    v_el = c.find(f"{{{NS_MAIN}}}v")
                    is_el = c.find(f"{{{NS_MAIN}}}is")
                    if ctype == "s" and v_el is not None and v_el.text is not None:
                        cell_map[idx] = shared_strings[int(v_el.text)]
                    elif ctype == "inlineStr" and is_el is not None:
                        cell_map[idx] = "".join(t.text or "" for t in is_el.iter(f"{{{NS_MAIN}}}t"))
                    elif ctype == "b" and v_el is not None:
                        cell_map[idx] = "TRUE" if v_el.text == "1" else "FALSE"
                    elif v_el is not None and v_el.text is not None:
                        cell_map[idx] = v_el.text
                if cell_map:
                    max_col = max(cell_map.keys())
                    rows.append([cell_map.get(i, "") for i in range(max_col + 1)])
            sheets[name] = rows
    return sheets


def sql_str(val: object | None) -> str:
    if val is None:
        return "NULL"
    s = str(val).strip()
    if not s:
        return "NULL"
    return "'" + s.replace("'", "''") + "'"


def sql_req_str(val: object | None, default: str = "") -> str:
    s = str(val if val is not None else default).strip() or default
    return "'" + s.replace("'", "''") + "'"


def sql_int(val: object | None, default: int = 0) -> int:
    try:
        return int(float(str(val).strip()))
    except (ValueError, TypeError):
        return default


def table_dicts(rows: list[list[str]], header_row_idx: int) -> list[dict[str, str]]:
    hdr = [h.strip() for h in rows[header_row_idx]]
    out: list[dict[str, str]] = []
    for raw in rows[header_row_idx + 1 :]:
        if not any(str(cell).strip() for cell in raw):
            continue
        padded = raw + [""] * (len(hdr) - len(raw))
        out.append({hdr[i]: str(padded[i]) for i in range(len(hdr))})
    return out


def generate_seed_sql(xlsx_path: Path) -> str:
    sheets = read_xlsx_sheets(xlsx_path)

    cases = table_dicts(sheets["Import_View_v2"], 0)
    steps = table_dicts(sheets["Diagnostic_Steps_v2"], 0)

    eval_sheet = sheets["Eval_Queries_Sprint4"]
    eval_hdr_idx = next(
        idx for idx, r in enumerate(eval_sheet) if r and str(r[0]).strip() == "Query ID"
    )
    eval_queries = [
        row
        for row in table_dicts(eval_sheet, eval_hdr_idx)
        if row.get("Query ID", "").strip().startswith("EQ-")
    ]

    steps_by_case: dict[str, list[dict[str, str]]] = {}
    for st in steps:
        cid = st["Case ID"].strip()
        if cid:
            steps_by_case.setdefault(cid, []).append(st)

    canonical_subs = sorted(
        {(c["equipment_class_id"].strip(), c["subsystem_normalized"].strip()) for c in cases}
    )
    unique_sub_names = sorted({name for _, name in canonical_subs})

    vocab_map: dict[str, tuple[str, str, str]] = {}
    tax_map: dict[str, tuple[str, str, str, str]] = {}
    models_set: set[tuple[str, str]] = set()

    for c in cases:
        cls_id = c["equipment_class_id"].strip()
        sub_name = c["subsystem_normalized"].strip()
        fm_id = c["fm_id_vocab"].strip()
        fm_label = c["fm_label_vocab"].strip()
        tax_code = c["taxonomy_code"].strip()
        tax_fm = c["taxonomy_failure_mode"].strip()
        comp = c["component"].strip()
        model = c["equipment_model"].strip()

        if fm_id and fm_id not in vocab_map:
            vocab_map[fm_id] = (fm_label, cls_id, c["iso_fm_code"].strip())
        if tax_code and tax_code not in tax_map:
            tax_map[tax_code] = (cls_id, sub_name, comp, tax_fm)
        if model:
            models_set.add((cls_id, model))

    lines: list[str] = [
        "-- 030_seed_kb_v2_adapted.sql",
        "-- Generated by database/scripts/adapt_kb_v2_seed.py from Operational_Sense_KB_v2_Fixed_and_Improved.xlsx.",
        "-- Idempotent across repeated executions: aligns Demo Org + Utility Plant B, 15 canonical",
        "-- ISO 14224 subsystems, 80 cases (70 VERIFIED + 10 SUBMITTED/quarantined), 560 steps, and 40 eval queries.",
        "",
        "BEGIN;",
        "",
        "DO $$",
        "DECLARE",
        "    v_plant_a_org_id UUID;",
        "    v_plant_b_org_id UUID;",
        "    v_case_id        UUID;",
        "    v_sub_id         BIGINT;",
        "    v_model_id       UUID;",
        "BEGIN",
        "    -- ---------------------------------------------------------------------",
        "    -- 1. Equipment classes & Organizations (Demo Org + Plant B RLS Tenant)",
        "    -- ---------------------------------------------------------------------",
    ]

    for cls_id, (cls_name, cls_desc) in EQUIPMENT_CLASS_META.items():
        lines.append(
            f"    INSERT INTO equipment_class (equipment_class_id, class_name, description, review_status) "
            f"VALUES ({sql_req_str(cls_id)}, {sql_req_str(cls_name)}, {sql_req_str(cls_desc)}, 'APPROVED') "
            f"ON CONFLICT (equipment_class_id) DO UPDATE SET class_name = EXCLUDED.class_name, review_status = 'APPROVED';"
        )

    lines += [
        "",
        "    SELECT organization_id INTO v_plant_a_org_id FROM organization WHERE name = 'Demo Org' LIMIT 1;",
        "    IF v_plant_a_org_id IS NULL THEN",
        f"        INSERT INTO organization (organization_id, name) VALUES ('{PLANT_A_FALLBACK_UUID}'::uuid, 'Demo Org') ON CONFLICT (name) DO NOTHING;",
        "        SELECT organization_id INTO v_plant_a_org_id FROM organization WHERE name = 'Demo Org' LIMIT 1;",
        "    END IF;",
        "",
        f"    INSERT INTO organization (organization_id, name) VALUES ('{PLANT_B_UUID}'::uuid, {sql_req_str(PLANT_B_NAME)}) ON CONFLICT (name) DO NOTHING;",
        f"    SELECT organization_id INTO v_plant_b_org_id FROM organization WHERE name = {sql_req_str(PLANT_B_NAME)} LIMIT 1;",
        "",
        "    -- ---------------------------------------------------------------------",
        "    -- 2. Canonical ISO 14224 Subsystems (14 names -> 15 class_subsystem links)",
        "    -- ---------------------------------------------------------------------",
    ]

    for sub_name in unique_sub_names:
        lines.append(
            f"    INSERT INTO subsystem (subsystem_name, review_status) VALUES ({sql_req_str(sub_name)}, 'APPROVED') "
            f"ON CONFLICT (subsystem_name) DO UPDATE SET review_status = 'APPROVED';"
        )

    for cls_id, sub_name in canonical_subs:
        lines.append(
            f"    INSERT INTO class_subsystem (equipment_class_id, subsystem_id) "
            f"SELECT {sql_req_str(cls_id)}, s.subsystem_id FROM subsystem s WHERE s.subsystem_name = {sql_req_str(sub_name)} "
            f"ON CONFLICT DO NOTHING;"
        )

    lines += [
        "",
        "    -- ---------------------------------------------------------------------",
        "    -- 3. Failure Mode Vocabulary, Taxonomy & Illustrative Equipment Models",
        "    -- ---------------------------------------------------------------------",
    ]

    for fm_id in sorted(vocab_map):
        label, cls_id, iso_code = vocab_map[fm_id]
        lines.append(
            f"    INSERT INTO failure_mode_vocabulary (failure_mode_id, preferred_label, equipment_class_id, note, review_status) "
            f"VALUES ({sql_req_str(fm_id)}, {sql_req_str(label)}, {sql_req_str(cls_id)}, {sql_str('ISO FM: ' + iso_code if iso_code else None)}, 'APPROVED') "
            f"ON CONFLICT (failure_mode_id) DO UPDATE SET preferred_label = EXCLUDED.preferred_label, "
            f"equipment_class_id = EXCLUDED.equipment_class_id, review_status = 'APPROVED';"
        )

    for tax_code in sorted(tax_map):
        cls_id, sub_name, comp, tax_fm = tax_map[tax_code]
        lines.append(
            f"    INSERT INTO failure_mode_taxonomy (taxonomy_code, equipment_class_id, subsystem_id, component_name, failure_mode_name, review_status) "
            f"SELECT {sql_req_str(tax_code)}, {sql_req_str(cls_id)}, s.subsystem_id, {sql_str(comp)}, {sql_req_str(tax_fm)}, 'APPROVED' "
            f"FROM subsystem s WHERE s.subsystem_name = {sql_req_str(sub_name)} "
            f"ON CONFLICT (taxonomy_code) DO UPDATE SET equipment_class_id = EXCLUDED.equipment_class_id, "
            f"subsystem_id = EXCLUDED.subsystem_id, component_name = EXCLUDED.component_name, "
            f"failure_mode_name = EXCLUDED.failure_mode_name, review_status = 'APPROVED';"
        )

    for cls_id, model in sorted(models_set):
        lines.append(
            f"    INSERT INTO equipment_model (equipment_class_id, model_designation, is_illustrative) "
            f"VALUES ({sql_req_str(cls_id)}, {sql_req_str(model)}, TRUE) "
            f"ON CONFLICT (equipment_class_id, model_designation) DO NOTHING;"
        )

    for org_tag, org_var in [("ORG-PLANT-A", "v_plant_a_org_id"), ("ORG-PLANT-B", "v_plant_b_org_id")]:
        org_cases = [c for c in cases if c["organization_id"].strip() == org_tag]
        lines += [
            "",
            f"    -- ---------------------------------------------------------------------",
            f"    -- 4. {org_tag}: {len(org_cases)} operational_case rows + child records",
            f"    -- ---------------------------------------------------------------------",
            f"    PERFORM set_config('app.current_org_id', {org_var}::text, true);",
        ]

        for c in org_cases:
            cref = c["case_id"].strip()
            cls_id = c["equipment_class_id"].strip()
            sub_name = c["subsystem_normalized"].strip()
            model_name = c["equipment_model"].strip()
            vstatus = c["verification_status"].strip().upper()
            is_verified = vstatus == "VERIFIED"

            native_status = "VERIFIED" if is_verified else "SUBMITTED"
            native_elig = "eligible" if is_verified else "demo_only_until_expert_review"
            obs_outcome = "'RESOLVED'" if is_verified else "NULL"
            approval_cnt = 1 if is_verified else 0
            verified_at_insert = "NOW()" if is_verified else "NULL"
            verified_at_update = "COALESCE(operational_case.verified_at, NOW())" if is_verified else "NULL"
            conf_cnt = sql_int(c.get("confirmed_count"), 0) if is_verified else 0
            rej_cnt = sql_int(c.get("rejected_count"), 0) if is_verified else 0
            needs_exp = "TRUE" if str(c.get("needs_depth_expansion", "No")).strip().lower() in ("yes", "true", "1") else "FALSE"

            lines += [
                "",
                f"    -- Case {cref}",
                f"    SELECT s.subsystem_id INTO v_sub_id FROM class_subsystem cs JOIN subsystem s ON s.subsystem_id = cs.subsystem_id "
                f"WHERE cs.equipment_class_id = {sql_req_str(cls_id)} AND s.subsystem_name = {sql_req_str(sub_name)} LIMIT 1;",
                f"    SELECT equipment_model_id INTO v_model_id FROM equipment_model "
                f"WHERE equipment_class_id = {sql_req_str(cls_id)} AND model_designation = {sql_req_str(model_name)} LIMIT 1;",
                "",
                "    INSERT INTO operational_case (",
                "        case_reference, organization_id, equipment_class_id, subsystem_id, subsystem_source_label,",
                "        component_name, equipment_model_id, plant_facility, production_line, case_title,",
                "        symptom_category, symptom_text, symptom_structured, operating_status, symptom_frequency,",
                "        severity_proposed, primary_suspected_cause, alternative_causes, differential_diagnosis,",
                "        corrective_action_text, required_spares_text, observed_outcome, confirmed_count, rejected_count,",
                "        collision_cluster_id, case_origin, evidence_type, source_reliability,",
                "        is_synthetic, model_is_illustrative, needs_depth_expansion, case_status, retrieval_eligibility,",
                "        risk_tier, required_approvals, approval_count, verified_at",
                "    )",
                "    VALUES (",
                f"        {sql_req_str(cref)}, {org_var}, {sql_req_str(cls_id)}, v_sub_id, {sql_str(sub_name)},",
                f"        {sql_str(c.get('component'))}, v_model_id, {sql_str(c.get('plant_facility'))}, {sql_str(c.get('production_line'))}, {sql_str(c.get('taxonomy_failure_mode'))},",
                f"        {sql_str(c.get('symptom_category'))}, {sql_req_str(c.get('symptom_reported_hinglish'), 'Field observation')}, {sql_str(c.get('symptom_structured'))}, {sql_str(c.get('operating_status'))}, {sql_str(c.get('symptom_frequency'))},",
                f"        {sql_str(c.get('severity_proposed'))}, {sql_str(c.get('primary_suspected_cause'))}, {sql_str(c.get('alternative_causes'))}, {sql_str(c.get('differential_diagnosis'))},",
                f"        {sql_str(c.get('tier3_action'))}, {sql_str(c.get('required_spares'))}, {obs_outcome}, {conf_cnt}, {rej_cnt},",
                f"        {sql_str(c.get('collision_cluster_id'))}, {sql_str(c.get('case_batch') or 'Synthetic v2')}, 'Synthetic Knowledge Base v2.0', 'D',",
                f"        TRUE, TRUE, {needs_exp}, {sql_req_str(native_status)}, {sql_req_str(native_elig)},",
                f"        'TIER_1', 1, {approval_cnt}, {verified_at_insert}",
                "    )",
                "    ON CONFLICT (organization_id, case_reference) DO UPDATE SET",
                "        equipment_class_id = EXCLUDED.equipment_class_id,",
                "        subsystem_id = EXCLUDED.subsystem_id,",
                "        subsystem_source_label = EXCLUDED.subsystem_source_label,",
                "        component_name = EXCLUDED.component_name,",
                "        equipment_model_id = EXCLUDED.equipment_model_id,",
                "        plant_facility = EXCLUDED.plant_facility,",
                "        production_line = EXCLUDED.production_line,",
                "        case_title = EXCLUDED.case_title,",
                "        symptom_category = EXCLUDED.symptom_category,",
                "        symptom_text = EXCLUDED.symptom_text,",
                "        symptom_structured = EXCLUDED.symptom_structured,",
                "        operating_status = EXCLUDED.operating_status,",
                "        symptom_frequency = EXCLUDED.symptom_frequency,",
                "        severity_proposed = EXCLUDED.severity_proposed,",
                "        primary_suspected_cause = EXCLUDED.primary_suspected_cause,",
                "        alternative_causes = EXCLUDED.alternative_causes,",
                "        differential_diagnosis = EXCLUDED.differential_diagnosis,",
                "        corrective_action_text = EXCLUDED.corrective_action_text,",
                "        required_spares_text = EXCLUDED.required_spares_text,",
                "        observed_outcome = EXCLUDED.observed_outcome,",
                "        confirmed_count = EXCLUDED.confirmed_count,",
                "        rejected_count = EXCLUDED.rejected_count,",
                "        collision_cluster_id = EXCLUDED.collision_cluster_id,",
                "        is_synthetic = EXCLUDED.is_synthetic,",
                "        model_is_illustrative = EXCLUDED.model_is_illustrative,",
                "        needs_depth_expansion = EXCLUDED.needs_depth_expansion,",
                "        case_status = EXCLUDED.case_status,",
                "        retrieval_eligibility = EXCLUDED.retrieval_eligibility,",
                "        risk_tier = EXCLUDED.risk_tier,",
                "        required_approvals = EXCLUDED.required_approvals,",
                "        approval_count = EXCLUDED.approval_count,",
                f"        verified_at = {verified_at_update},",
                "        updated_at = NOW()",
                "    RETURNING case_id INTO v_case_id;",
                "",
                "    INSERT INTO historical_case (case_id, organization_id, equipment_class_id, subsystem_id, equipment_model_id, status, promoted_at)",
                f"    VALUES (v_case_id, {org_var}, {sql_req_str(cls_id)}, v_sub_id, v_model_id, {sql_req_str(native_status)}, "
                + ("NOW()" if is_verified else "NULL")
                + ")",
                "    ON CONFLICT (case_id) DO UPDATE SET",
                "        equipment_class_id = EXCLUDED.equipment_class_id,",
                "        subsystem_id = EXCLUDED.subsystem_id,",
                "        equipment_model_id = EXCLUDED.equipment_model_id,",
                "        status = EXCLUDED.status,",
                "        promoted_at = COALESCE(historical_case.promoted_at, EXCLUDED.promoted_at);",
            ]

            tax_code = c["taxonomy_code"].strip()
            fm_id = c["fm_id_vocab"].strip()
            map_status = c.get("mapping_status", "MAPPED - verified v2").strip()
            lines += [
                "    UPDATE case_failure_mapping",
                f"       SET failure_mode_id = {sql_req_str(fm_id)}, mapping_status = {sql_str(map_status)}, is_primary = TRUE",
                f"     WHERE case_id = v_case_id AND taxonomy_code = {sql_req_str(tax_code)};",
                "    INSERT INTO case_failure_mapping (case_id, taxonomy_code, failure_mode_id, mapping_status, is_primary)",
                f"    SELECT v_case_id, {sql_req_str(tax_code)}, {sql_req_str(fm_id)}, {sql_str(map_status)}, TRUE",
                f"     WHERE NOT EXISTS (SELECT 1 FROM case_failure_mapping m WHERE m.case_id = v_case_id AND m.taxonomy_code = {sql_req_str(tax_code)});",
            ]

            if is_verified:
                lines += [
                    "    UPDATE case_verification",
                    "       SET reviewer = 'synthetic-seed-v2', review_date = CURRENT_DATE,",
                    "           technical_accuracy_status = 'APPROVED', safety_review_status = 'APPROVED', measurement_validation_status = 'APPROVED',",
                    "           overall_decision = 'APPROVED', audio_transcript_reviewed = TRUE, outcome_validated = TRUE,",
                    "           safety_tier_checked = TRUE, review_duration_ms = 30000,",
                    "           comments = 'Synthetic v2.0 demo seed — marked is_synthetic=TRUE'",
                    "     WHERE case_id = v_case_id;",
                    "    INSERT INTO case_verification (",
                    "        case_id, reviewer, review_date, technical_accuracy_status, safety_review_status,",
                    "        measurement_validation_status, overall_decision, audio_transcript_reviewed,",
                    "        outcome_validated, safety_tier_checked, review_duration_ms, comments",
                    "    )",
                    "    SELECT v_case_id, 'synthetic-seed-v2', CURRENT_DATE, 'APPROVED', 'APPROVED',",
                    "           'APPROVED', 'APPROVED', TRUE, TRUE, TRUE, 30000,",
                    "           'Synthetic v2.0 demo seed — marked is_synthetic=TRUE'",
                    "     WHERE NOT EXISTS (SELECT 1 FROM case_verification cv WHERE cv.case_id = v_case_id);",
                ]
            else:
                lines += [
                    "    UPDATE case_verification",
                    "       SET reviewer = NULL, review_date = NULL, overall_decision = 'PENDING',",
                    "           audio_transcript_reviewed = FALSE, outcome_validated = FALSE, safety_tier_checked = FALSE,",
                    "           comments = 'Quarantined PENDING_REVIEW until supervisor verification'",
                    "     WHERE case_id = v_case_id;",
                    "    INSERT INTO case_verification (case_id, reviewer, review_date, overall_decision, comments)",
                    "    SELECT v_case_id, NULL, NULL, 'PENDING', 'Quarantined PENDING_REVIEW until supervisor verification'",
                    "     WHERE NOT EXISTS (SELECT 1 FROM case_verification cv WHERE cv.case_id = v_case_id);",
                ]

            case_steps = sorted(
                steps_by_case.get(cref, []),
                key=lambda s: sql_int(s.get("Step Number"), 0),
            )
            for st in case_steps:
                snum = sql_int(st.get("Step Number"), 1)
                tier = sql_int(st.get("Risk Tier Code"), 1)
                sup_req = "TRUE" if (tier == 3 or "yes" in str(st.get("Supervisor Approval Required", "")).lower()) else "FALSE"
                lines += [
                    "    INSERT INTO troubleshooting_step (",
                    "        step_reference, case_id, step_number, tier, diagnostic_question, check_measurement,",
                    "        required_instrument, expected_observation, interpretation, possible_failure_indication,",
                    "        next_step, safety_warning, supervisor_approval_required",
                    "    )",
                    "    VALUES (",
                    f"        {sql_str(st.get('Diagnostic Step ID'))}, v_case_id, {snum}, {tier}, {sql_str(st.get('Diagnostic Question'))}, {sql_req_str(st.get('Check / Measurement'), 'Inspect')},",
                    f"        {sql_str(st.get('Required Instrument'))}, {sql_str(st.get('Expected Observation'))}, {sql_str(st.get('Interpretation'))}, {sql_str(st.get('Possible Failure Indication'))},",
                    f"        {sql_str(st.get('Next Step'))}, {sql_str(st.get('Safety Warning'))}, {sup_req}",
                    "    )",
                    "    ON CONFLICT (case_id, step_number) DO UPDATE SET",
                    "        step_reference = EXCLUDED.step_reference,",
                    "        tier = EXCLUDED.tier,",
                    "        diagnostic_question = EXCLUDED.diagnostic_question,",
                    "        check_measurement = EXCLUDED.check_measurement,",
                    "        required_instrument = EXCLUDED.required_instrument,",
                    "        expected_observation = EXCLUDED.expected_observation,",
                    "        interpretation = EXCLUDED.interpretation,",
                    "        possible_failure_indication = EXCLUDED.possible_failure_indication,",
                    "        next_step = EXCLUDED.next_step,",
                    "        safety_warning = EXCLUDED.safety_warning,",
                    "        supervisor_approval_required = EXCLUDED.supervisor_approval_required;",
                ]

    lines += [
        "",
        "    -- ---------------------------------------------------------------------",
        "    -- 5. Sprint 4 Held-Out Benchmark Queries (sprint4_eval_query: EQ-01..EQ-40)",
        "    -- ---------------------------------------------------------------------",
        "    PERFORM set_config('app.current_org_id', '', true);",
    ]

    for eq in eval_queries:
        qid = eq["Query ID"].strip()
        qcat = eq["Query Category"].strip()
        tenant_tag = eq["Tenant (RLS)"].strip()
        org_var = "v_plant_b_org_id" if tenant_tag == "ORG-PLANT-B" else "v_plant_a_org_id"
        cls_raw = eq["Stage 1 Class Filter"].strip().lower()
        cls_id = CLASS_NAME_TO_ID.get(cls_raw, eq["Stage 1 Class Filter"].strip())
        sub_name = eq["Stage 1 Subsystem Filter"].strip()
        qtext = eq["Held-Out Colloquial / Adversarial Query Text"].strip()
        exp_refs = eq["Expected Ground-Truth Case ID(s)"].strip()
        exp_fm = eq["Expected Failure Mode / Rule"].strip()
        crit = eq["Evaluation Acceptance Criterion"].strip()

        lines += [
            "    INSERT INTO sprint4_eval_query (",
            "        query_id, query_category, organization_id, equipment_class_id, subsystem_name,",
            "        query_text, expected_case_references, expected_failure_mode, acceptance_criterion",
            "    )",
            "    VALUES (",
            f"        {sql_req_str(qid)}, {sql_req_str(qcat)}, {org_var}, {sql_req_str(cls_id)}, {sql_req_str(sub_name)},",
            f"        {sql_req_str(qtext)}, {sql_req_str(exp_refs)}, {sql_req_str(exp_fm)}, {sql_req_str(crit)}",
            "    )",
            "    ON CONFLICT (query_id) DO UPDATE SET",
            "        query_category = EXCLUDED.query_category,",
            "        organization_id = EXCLUDED.organization_id,",
            "        equipment_class_id = EXCLUDED.equipment_class_id,",
            "        subsystem_name = EXCLUDED.subsystem_name,",
            "        query_text = EXCLUDED.query_text,",
            "        expected_case_references = EXCLUDED.expected_case_references,",
            "        expected_failure_mode = EXCLUDED.expected_failure_mode,",
            "        acceptance_criterion = EXCLUDED.acceptance_criterion;",
        ]

    lines += [
        "END $$;",
        "",
        "COMMIT;",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    sql = generate_seed_sql(args.xlsx)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(sql, encoding="utf-8", newline="\n")
    print(f"Generated {args.out} ({len(sql.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
