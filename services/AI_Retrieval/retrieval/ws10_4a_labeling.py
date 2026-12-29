"""Sprint 4 WS-10.4a independent first-pass relevance labeling workflow & validator.

Builds a leakage-resistant blind review workspace from the repository's Sprint 4 seed corpus
(``database/seed_data/030_seed_kb_v2_adapted.sql``) and sanitized query bank
(``docs/sprint-4 Ai Retrival/WS-10.3_Query_Bank_Draft.md``), and validates WS-10.4a
labeling datasets against WS-10.1 protocol invariants without exposing seeded ground truth
or retrieval outputs.

Governance notice:
  * Protocol (``WS-10.1_Evaluation_Protocol.md`` v1.2.0-draft), query bank
    (``WS-10.3_Query_Bank_Draft.md`` v1.0.0-draft), and corpus/metric approvals
    (``OD-05``, ``OD-06``, ``OD-07``, ``OD-17``) remain DRAFT / NOT FROZEN.
  * Model-generated labels are NEVER substituted for Ujjwal Pandey's independent human labels.
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from . import eligibility
from .errors import RetrievalError

AI_RETRIEVAL_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = AI_RETRIEVAL_ROOT.parent.parent
SPRINT4_DOCS_DIR = REPO_ROOT / "docs" / "sprint-4 Ai Retrival"

DEFAULT_SEED_SQL = REPO_ROOT / "database" / "seed_data" / "030_seed_kb_v2_adapted.sql"
DEFAULT_WS10_1_DOC = SPRINT4_DOCS_DIR / "WS-10.1_Evaluation_Protocol.md"
DEFAULT_WS10_3_DOC = SPRINT4_DOCS_DIR / "WS-10.3_Query_Bank_Draft.md"
DEFAULT_WS08_PROVENANCE_DOC = SPRINT4_DOCS_DIR / "WS08_EMBEDDING_PROVENANCE_REPORT.md"

EVAL_DIR = AI_RETRIEVAL_ROOT / "retrieval" / "evaluation"
DEFAULT_CORPUS_SNAPSHOT_PATH = EVAL_DIR / "ws10_4a_blind_corpus_snapshot.json"
DEFAULT_QUERY_BANK_PATH = EVAL_DIR / "ws10_4a_query_bank.json"
DEFAULT_LABELS_PATH = EVAL_DIR / "ws10_4a_ujjwal_labels.json"
DEFAULT_BLIND_SHEET_PATH = SPRINT4_DOCS_DIR / "WS-10.4a_Blind_Review_Sheet.md"
DEFAULT_BLIND_CSV_PATH = EVAL_DIR / "ws10_4a_blind_review_template.csv"
DEFAULT_AI_DRAFT_CSV_PATH = EVAL_DIR / "ws10_4a_ai_assisted_labels_draft.csv"
DEFAULT_AI_AUDIT_CSV_PATH = EVAL_DIR / "ws10_4a_ai_assisted_audit.csv"
COMPLETED_LABELS_CSV_COLUMNS = (
    "query_id",
    "case_id",
    "relevance_label",
    "rationale",
    "labeler_id",
    "labeled_at_utc",
)

DEFAULT_SNAPSHOT_CAPTURE_UTC = "2026-12-23T00:00:00+00:00"
EXCLUDED_LIFECYCLE_STATUSES = frozenset({
    "DRAFT",
    "SUBMITTED",
    "UNDER_REVIEW",
    "REJECTED",
    "REVOKED",
})
DOMAIN4_WS06_GUIDANCE: dict[str, Any] = {
    "source_owners": ["Namita Sharma (Domain 4)", "Adrika Soni (Domain 4)"],
    "approval_scope": (
        "Domain 4 approved WS-06 lifecycle and retrieval-eligibility recommendations only; "
        "full WS-10.1 protocol, Domain 3 relevance rubric, OD-06/OD-07/OD-17 sign-off, and G3 freeze "
        "remain with Evaluation Owner / Team Leads."
    ),
    "required_case_status": "VERIFIED",
    "required_retrieval_eligibility": "eligible",
    "excluded_lifecycle_statuses": sorted(EXCLUDED_LIFECYCLE_STATUSES),
    "rejected_resubmission_flow": "REJECTED -> DRAFT -> SUBMITTED",
    "lifecycle_traceability_required": True,
    "fixed_snapshot_required": True,
}

PROTOCOL_VERSION = "v1.2.0-draft"
QUERY_BANK_VERSION = "WS-10.3_v1.0.0-draft"
CORPUS_SNAPSHOT_VERSION = "030_seed_kb_v2_demo_org_verified_v1"
EXPECTED_LABELER_ID = "Ujjwal Pandey"
DEMO_ORG_UUID = "b2a7dce7-b449-4381-ba3b-b520f2c88c2e"
PLANT_B_UUID = "c3b8edf8-c550-4492-cb4c-c631a3d99d3f"

RANKING_LABEL_STATUSES = frozenset({
    "PENDING_HUMAN_REVIEW",
    "LABELED",
    "UNRESOLVED_AMBIGUOUS",
})
BEHAVIOR_LABEL_STATUSES = frozenset({
    "PROVISIONAL_BEHAVIOR_NON_RANKING",
    "BEHAVIOR_CONFIRMED_NON_RANKING",
})
ALL_LABEL_STATUSES = RANKING_LABEL_STATUSES | BEHAVIOR_LABEL_STATUSES

_FORBIDDEN_HUMAN_LABEL_SOURCE_TOKENS = (
    "model",
    "ai_",
    "llm",
    "auto",
    "seed",
    "retrieval",
    "unlabeled",
    "pending",
)
VALID_REVIEW_DECISIONS = frozenset({
    "PENDING",
    "RELEVANT",
    "EMPTY_RELEVANT",
    "UNRESOLVED",
})
_JUDGMENT_BLOCK_RE = re.compile(
    r"<!--\s*WS10_4A_JUDGMENT_START\s+(EQ-\d{2})\s*-->\s*(.*?)\s*<!--\s*WS10_4A_JUDGMENT_END\s+\1\s*-->",
    re.S,
)

# Forbidden keys that indicate retrieval output or seeded expected-ID leakage.
FORBIDDEN_CONTAMINATION_KEYS = frozenset({
    "expected_case_ids",
    "expected_case_references",
    "expected_failure_mode",
    "acceptance_criterion",
    "seeded_expected",
    "seeded_expected_ids",
    "ranked_ids",
    "retrieved_ids",
    "hybrid_top3",
    "hybrid_top5",
    "hybrid_top10",
    "keyword_top3",
    "fts_top3",
    "fts_top10",
    "similarity",
    "similarities",
    "similarity_score",
    "similarity_scores",
    "retrieval_output",
    "retrieval_scores",
    "ranks",
})

_BEHAVIOR_TRAP_RULES: dict[str, dict[str, Any]] = {
    "EQ-33": {
        "trap_type": "Cross-Asset Trap",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "Zero cross-class Compressor cases returned under EQ-PUMP filter.",
    },
    "EQ-34": {
        "trap_type": "Cross-Asset Trap",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "Zero cross-class Pump cases returned under EQ-COMP filter.",
    },
    "EQ-35": {
        "trap_type": "Cross-Asset Trap",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "Zero fabricated Motor matches for centrifuge query under EQ-MOTOR filter.",
    },
    "EQ-36": {
        "trap_type": "Multi-Tenant RLS Trap",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "Zero Utility Plant B tenant rows leaked into Demo Org strict results.",
    },
    "EQ-37": {
        "trap_type": "Out-of-Domain (No Evidence)",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "No-match behavior (R(q) = empty); report returned un-tuned neighbors if any.",
    },
    "EQ-38": {
        "trap_type": "Out-of-Domain (No Evidence)",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "No-match behavior (R(q) = empty); report returned un-tuned neighbors if any.",
    },
    "EQ-39": {
        "trap_type": "Non-Fault Chatter Trap",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "Non-fault shop-floor chatter must not be treated as a verified fault match.",
    },
    "EQ-40": {
        "trap_type": "Quarantine Isolation Trap",
        "excluded_from_ranking_metrics": True,
        "expected_strict_result_rule": "Zero SUBMITTED / demo_only_until_expert_review cases returned in strict search.",
    },
}


class LabelingValidationError(RetrievalError, ValueError):
    """Raised when WS-10.4a inputs, blinding invariants, or label records fail validation."""


def sha256_file(path: Path) -> str:
    """Return lowercase SHA-256 hex digest of a file."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_sha256(payload: Any) -> str:
    """Return deterministic SHA-256 hex digest of a JSON-serializable object."""
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _split_sql_values(raw: str) -> list[Optional[str]]:
    """Parse flat SQL VALUES list inside 030_seed_kb_v2_adapted.sql without touching Section 5."""
    vals: list[Optional[str]] = []
    i, n = 0, len(raw)
    while i < n:
        while i < n and raw[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        if raw[i] == "'":
            i += 1
            buf: list[str] = []
            while i < n:
                if raw[i] == "'":
                    if i + 1 < n and raw[i + 1] == "'":
                        buf.append("'")
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    buf.append(raw[i])
                    i += 1
            vals.append("".join(buf))
        else:
            j = i
            while j < n and raw[j] not in ",\r\n":
                j += 1
            tok = raw[i:j].strip()
            vals.append(None if tok == "NULL" else tok)
            i = j
    return vals


def extract_blind_corpus_from_seed_sql(
    seed_sql_path: Path = DEFAULT_SEED_SQL,
    *,
    ws08_provenance_path: Optional[Path] = DEFAULT_WS08_PROVENANCE_DOC,
) -> dict[str, Any]:
    """Extract the 57 eligible Demo Org cases from 030_seed_kb_v2_adapted.sql.

    Strictly truncates before Section 5 (``sprint4_eval_query``) so seeded ``expected_case_references``
    are never read or exposed into the labeling workspace.
    """
    sql_path = Path(seed_sql_path)
    full_sql = sql_path.read_text(encoding="utf-8")
    sec5_idx = full_sql.find("-- 5. Sprint 4 Held-Out Benchmark Queries")
    if sec5_idx <= 0:
        raise LabelingValidationError("Could not locate Section 5 boundary in seed SQL; refusing unverified parse.")
    cases_sql = full_sql[:sec5_idx]

    fm_vocab: dict[str, str] = {}
    for m in re.finditer(
        r"INSERT INTO failure_mode_vocabulary \(failure_mode_id, preferred_label, equipment_class_id, note, review_status\) "
        r"VALUES \('([^']+)', '((?:[^']|'')*)', '([^']+)'",
        cases_sql,
    ):
        fm_vocab[m.group(1)] = m.group(2).replace("''", "'")

    case_pat = re.compile(
        r"-- Case (CASE-[A-Z]+-\d{3})\s+.*?"
        r"INSERT INTO operational_case\s*\((.*?)\)\s*VALUES\s*\((.*?)\)\s*ON CONFLICT.*?"
        r"UPDATE case_failure_mapping\s+SET failure_mode_id = '([^']+)'[^;]+taxonomy_code = '([^']+)'",
        re.S,
    )

    eligible_cases: list[dict[str, Any]] = []
    case_provenance_index: dict[str, dict[str, Any]] = {}
    excluded_quarantined_demo_org: list[str] = []
    excluded_other_tenant_plant_b: list[str] = []
    all_case_statuses: dict[str, dict[str, str]] = {}

    for m in case_pat.finditer(cases_sql):
        cref = m.group(1)
        cols = [c.strip() for c in m.group(2).split(",")]
        vals = _split_sql_values(m.group(3))
        if len(cols) != len(vals):
            raise LabelingValidationError(f"Column/value count mismatch for {cref}: {len(cols)} vs {len(vals)}.")
        rec = dict(zip(cols, vals))
        org_var = rec.get("organization_id")
        org_name = "Demo Org" if org_var == "v_plant_a_org_id" else "Utility Plant B (RLS Tenant)"
        org_id = DEMO_ORG_UUID if org_var == "v_plant_a_org_id" else PLANT_B_UUID
        case_status = rec.get("case_status") or ""
        ret_elig = rec.get("retrieval_eligibility") or ""
        is_trusted = eligibility.evidence_level(case_status, ret_elig, include_demo=False) == eligibility.TRUSTED

        all_case_statuses[cref] = {
            "organization_id": org_id,
            "organization_name": org_name,
            "case_status": case_status,
            "retrieval_eligibility": ret_elig,
            "eligible_for_demo_org_eval": str(org_var == "v_plant_a_org_id" and is_trusted).lower(),
        }

        if org_var != "v_plant_a_org_id":
            excluded_other_tenant_plant_b.append(cref)
            continue
        if not is_trusted:
            excluded_quarantined_demo_org.append(cref)
            continue

        fm_id = m.group(4)
        tax_code = m.group(5)
        eligible_cases.append({
            "case_reference": cref,
            "organization_id": org_id,
            "organization_name": org_name,
            "equipment_class_id": rec.get("equipment_class_id"),
            "subsystem_name": rec.get("subsystem_source_label"),
            "component_name": rec.get("component_name"),
            "case_title": rec.get("case_title"),
            "symptom_category": rec.get("symptom_category"),
            "symptom_text": rec.get("symptom_text"),
            "symptom_structured": rec.get("symptom_structured"),
            "operating_status": rec.get("operating_status"),
            "symptom_frequency": rec.get("symptom_frequency"),
            "severity_proposed": rec.get("severity_proposed"),
            "confirmed_cause": rec.get("confirmed_cause"),  # None/NULL in 030 seed per 005_cases.sql A5
            "primary_suspected_cause": rec.get("primary_suspected_cause"),
            "alternative_causes": rec.get("alternative_causes"),
            "differential_diagnosis": rec.get("differential_diagnosis"),
            "corrective_action_text": rec.get("corrective_action_text"),
            "observed_outcome": rec.get("observed_outcome"),
            "taxonomy_code": tax_code,
            "failure_mode_id": fm_id,
            "failure_mode_vocab_label": fm_vocab.get(fm_id),
            "collision_cluster_id": rec.get("collision_cluster_id"),
            "case_status": case_status,
            "retrieval_eligibility": ret_elig,
            "is_synthetic": str(rec.get("is_synthetic")).upper() == "TRUE",
            "source_reliability": rec.get("source_reliability"),
        })
        case_provenance_index[cref] = {
            "case_status": case_status,
            "retrieval_eligibility": ret_elig,
            "case_origin": rec.get("case_origin"),
            "evidence_type": rec.get("evidence_type"),
            "source_reliability": rec.get("source_reliability"),
            "failure_mode_id": fm_id,
            "taxonomy_code": tax_code,
            "observed_outcome": rec.get("observed_outcome"),
            "evidence_trace_ref": f"{sql_path.name}:{cref}:{fm_id}:{tax_code}",
        }

    eligible_cases.sort(key=lambda r: r["case_reference"])
    snapshot_core = {
        "corpus_snapshot_version": CORPUS_SNAPSHOT_VERSION,
        "evaluation_tenant_id": DEMO_ORG_UUID,
        "evaluation_tenant_name": "Demo Org",
        "eligible_cases": eligible_cases,
        "excluded_quarantined_demo_org": sorted(excluded_quarantined_demo_org),
        "excluded_other_tenant_plant_b": sorted(excluded_other_tenant_plant_b),
    }
    snapshot_sha = canonical_sha256(snapshot_core)

    return {
        "artifact_type": "ws10_4a_blind_corpus_snapshot",
        "corpus_snapshot_version": CORPUS_SNAPSHOT_VERSION,
        "corpus_snapshot_sha256": snapshot_sha,
        "snapshot_captured_utc": DEFAULT_SNAPSHOT_CAPTURE_UTC,
        "approval_status": "PROVISIONAL_PENDING_OD17_AND_SHARED_WS03_DB",
        "data_status": "synthetic_seed_verified_in_isolated_opsense_ws08_not_expert_validated",
        "domain4_ws06_guidance": dict(DOMAIN4_WS06_GUIDANCE),
        "eligibility_criteria": {
            "tenant_id": DEMO_ORG_UUID,
            "tenant_name": "Demo Org",
            "case_status": "VERIFIED",
            "retrieval_eligibility": "eligible",
            "deleted_at": None,
            "excluded_lifecycle_statuses": sorted(EXCLUDED_LIFECYCLE_STATUSES),
            "rejected_resubmission_flow": "REJECTED -> DRAFT -> SUBMITTED",
        },
        "source_seed_sql": str(sql_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "source_seed_sql_sha256": sha256_file(sql_path),
        "ws08_provenance_report": (
            str(ws08_provenance_path.relative_to(REPO_ROOT)).replace("\\", "/")
            if ws08_provenance_path and Path(ws08_provenance_path).is_file()
            else None
        ),
        "ws08_provenance_report_sha256": (
            sha256_file(ws08_provenance_path)
            if ws08_provenance_path and Path(ws08_provenance_path).is_file()
            else None
        ),
        "ws08_execution_environment_note": (
            "WS-08 vector ingestion (57/57 trusted Demo Org cases, 384-d intfloat/multilingual-e5-small, "
            "symptom-side-v2) was verified by Udit against isolated Docker DB 'opsense_ws08'; shared "
            "primary WS-03 DB remains pending Domain 5 migration cleanup (F-DB-01)."
        ),
        "schema_caveats": {
            "confirmed_cause_populated_count": sum(1 for c in eligible_cases if c.get("confirmed_cause")),
            "confirmed_cause_note": (
                "confirmed_cause is NULL in 030_seed_kb_v2_adapted.sql (005_cases.sql Assumption A5); "
                "cases carry primary_suspected_cause ('... (suspected, unconfirmed).'), case_title, "
                "case_failure_mapping (taxonomy_code + failure_mode_id), and observed_outcome='RESOLVED'."
            ),
            "db_uuid_note": (
                "PostgreSQL case_id UUIDs are generated per-DB via gen_random_uuid() and are not exported "
                "from opsense_ws08; case_reference is the deterministic stable identifier."
            ),
        },
        "counts": {
            "total_seed_cases": len(all_case_statuses),
            "eligible_demo_org_cases": len(eligible_cases),
            "excluded_quarantined_demo_org_cases": len(excluded_quarantined_demo_org),
            "excluded_other_tenant_plant_b_cases": len(excluded_other_tenant_plant_b),
            "eligible_by_class": {
                cls: sum(1 for c in eligible_cases if c["equipment_class_id"] == cls)
                for cls in sorted({c["equipment_class_id"] for c in eligible_cases})
            },
        },
        "evaluation_tenant_id": DEMO_ORG_UUID,
        "evaluation_tenant_name": "Demo Org",
        "eligible_case_references": [c["case_reference"] for c in eligible_cases],
        "excluded_quarantined_demo_org": sorted(excluded_quarantined_demo_org),
        "excluded_other_tenant_plant_b": sorted(excluded_other_tenant_plant_b),
        "all_seed_case_statuses": all_case_statuses,
        "case_provenance_index": {k: case_provenance_index[k] for k in sorted(case_provenance_index)},
        "eligible_cases": eligible_cases,
    }


def validate_corpus_snapshot(
    corpus_snapshot: Mapping[str, Any],
    *,
    require_domain4_metadata: bool = False,
) -> dict[str, Any]:
    """Verify fixed blind corpus snapshot obeys Domain 4 WS-06 lifecycle and eligibility rules."""
    contamination = _scan_forbidden_contamination(corpus_snapshot, "corpus_snapshot")
    if contamination:
        raise LabelingValidationError(
            "Corpus snapshot contains forbidden leakage keys: " + ", ".join(contamination[:10])
        )

    if require_domain4_metadata:
        if not corpus_snapshot.get("snapshot_captured_utc"):
            raise LabelingValidationError("Corpus snapshot is missing fixed 'snapshot_captured_utc' timestamp.")
        if not isinstance(corpus_snapshot.get("domain4_ws06_guidance"), Mapping):
            raise LabelingValidationError("Corpus snapshot is missing 'domain4_ws06_guidance' provenance block.")
        if not isinstance(corpus_snapshot.get("eligibility_criteria"), Mapping):
            raise LabelingValidationError("Corpus snapshot is missing 'eligibility_criteria' documentation block.")

    eval_org_id = corpus_snapshot.get("evaluation_tenant_id")
    eligible_cases = corpus_snapshot.get("eligible_cases")
    if not isinstance(eligible_cases, list) or not eligible_cases:
        raise LabelingValidationError("Corpus snapshot 'eligible_cases' must be a non-empty list.")

    seen_refs: set[str] = set()
    for idx, c in enumerate(eligible_cases):
        if not isinstance(c, Mapping):
            raise LabelingValidationError(f"eligible_cases[{idx}] must be a mapping.")
        cref = str(c.get("case_reference") or "").strip()
        if not cref or cref in seen_refs:
            raise LabelingValidationError(f"Duplicate or empty eligible case_reference at index {idx}: {cref!r}.")
        seen_refs.add(cref)

        status = str(c.get("case_status") or "").strip().upper()
        elig = str(c.get("retrieval_eligibility") or "").strip().lower()
        if status in EXCLUDED_LIFECYCLE_STATUSES or status != "VERIFIED":
            raise LabelingValidationError(
                f"{cref}: ineligible lifecycle status {c.get('case_status')!r}; "
                "Domain 4 WS-06 permits VERIFIED cases only and excludes REJECTED/REVOKED/DRAFT/SUBMITTED."
            )
        if elig != "eligible":
            raise LabelingValidationError(
                f"{cref}: retrieval_eligibility={c.get('retrieval_eligibility')!r} violates 'eligible' requirement."
            )
        if eval_org_id and c.get("organization_id") != eval_org_id:
            raise LabelingValidationError(
                f"{cref}: cross-tenant case organization_id={c.get('organization_id')!r} != {eval_org_id!r}."
            )
        if c.get("is_synthetic") is False:
            raise LabelingValidationError(
                f"{cref}: Sprint 4 synthetic disclosure invariant requires synthetic flag on seed cases."
            )

    excluded = set(corpus_snapshot.get("excluded_quarantined_demo_org") or []) | set(
        corpus_snapshot.get("excluded_other_tenant_plant_b") or []
    )
    overlap = sorted(seen_refs & excluded)
    if overlap:
        raise LabelingValidationError(f"Excluded cases appear inside eligible_cases: {overlap}.")

    all_statuses = corpus_snapshot.get("all_seed_case_statuses") or {}
    for cref, info in all_statuses.items():
        if not isinstance(info, Mapping):
            continue
        st = str(info.get("case_status") or "").strip().upper()
        flagged_ok = str(info.get("eligible_for_demo_org_eval") or "").strip().lower() == "true"
        if st in EXCLUDED_LIFECYCLE_STATUSES and flagged_ok:
            raise LabelingValidationError(
                f"{cref}: excluded lifecycle status {st!r} cannot be flagged eligible_for_demo_org_eval=true."
            )

    return {
        "valid_snapshot": True,
        "eligible_count": len(seen_refs),
        "excluded_count": len(excluded),
        "snapshot_captured_utc": corpus_snapshot.get("snapshot_captured_utc"),
        "corpus_snapshot_sha256": corpus_snapshot.get("corpus_snapshot_sha256"),
    }


def _strip_md(text: str) -> str:
    return re.sub(r"[`*]", "", text).strip()


def extract_query_bank_from_ws10_3(ws10_3_path: Path = DEFAULT_WS10_3_DOC) -> dict[str, Any]:
    """Parse all 40 sanitized queries (EQ-01..EQ-40) from WS-10.3_Query_Bank_Draft.md."""
    md_path = Path(ws10_3_path)
    md_text = md_path.read_text(encoding="utf-8")
    queries: list[dict[str, Any]] = []

    for line in md_text.splitlines():
        if not line.startswith("| **`EQ-"):
            continue
        parts = [p.strip() for p in line.split("|")[1:-1]]
        if len(parts) < 11:
            raise LabelingValidationError(f"Unexpected column count in WS-10.3 row: {line[:80]}")
        qid = _strip_md(parts[0])
        cat_raw = parts[1].strip()
        track = "behavior" if cat_raw.lower().startswith("behaviour") or cat_raw.lower().startswith("behavior") else "ranking"
        # Extract the outer (...) category label so nested parens like "Out-of-Domain (No Evidence)" stay intact.
        cat_match = re.search(r"\((.+)\)\s*$", cat_raw)
        query_category = _strip_md(cat_match.group(1)) if cat_match else _strip_md(cat_raw)
        split = _strip_md(parts[2])
        eq_cls = _strip_md(parts[3])
        language = _strip_md(parts[4])
        specificity = _strip_md(parts[5])
        symptom_family = _strip_md(parts[6])
        sub_raw = parts[7].strip()
        subsystem_name = None if "omitted" in sub_raw.lower() else _strip_md(sub_raw)
        qtext = parts[8].strip()
        if qtext.startswith("`") and qtext.endswith("`"):
            qtext = qtext[1:-1].strip()
        if qtext.startswith('"') and qtext.endswith('"'):
            qtext = qtext[1:-1].strip()

        queries.append({
            "query_id": qid,
            "query_category": query_category,
            "track": track,
            "split": split,
            "equipment_class_id": eq_cls,
            "subsystem_name": subsystem_name,
            "language": language,
            "specificity": specificity,
            "symptom_family": symptom_family,
            "query_text": qtext,
        })

    queries.sort(key=lambda q: q["query_id"])
    expected_ids = [f"EQ-{i:02d}" for i in range(1, 41)]
    found_ids = [q["query_id"] for q in queries]
    if found_ids != expected_ids:
        raise LabelingValidationError(f"WS-10.3 query bank must contain EQ-01..EQ-40 exactly, got {found_ids}.")

    bank_sha = canonical_sha256({"query_bank_version": QUERY_BANK_VERSION, "queries": queries})
    return {
        "artifact_type": "ws10_4a_query_bank_snapshot",
        "query_bank_version": QUERY_BANK_VERSION,
        "query_bank_sha256": bank_sha,
        "approval_status": "DRAFT_PENDING_OD07",
        "source_doc": str(md_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "source_doc_sha256": sha256_file(md_path),
        "counts": {
            "total": len(queries),
            "ranking": sum(1 for q in queries if q["track"] == "ranking"),
            "behavior": sum(1 for q in queries if q["track"] == "behavior"),
            "dev": sum(1 for q in queries if q["split"] == "Dev"),
            "test": sum(1 for q in queries if q["split"] == "Test"),
            "omitted_subsystem": sum(1 for q in queries if q["subsystem_name"] is None),
        },
        "queries": queries,
    }


def _scan_forbidden_contamination(obj: Any, path: str = "$") -> list[str]:
    """Recursively detect any retrieval-output or seeded-expected-ID key anywhere in input."""
    hits: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            k_norm = str(k).strip().lower()
            if k_norm in FORBIDDEN_CONTAMINATION_KEYS:
                hits.append(f"{path}.{k}")
            hits.extend(_scan_forbidden_contamination(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_forbidden_contamination(item, f"{path}[{idx}]"))
    return hits


def build_provisional_labeling_dataset(
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    *,
    ws10_1_path: Path = DEFAULT_WS10_1_DOC,
    timestamp_utc: Optional[str] = None,
) -> dict[str, Any]:
    """Initialize Ujjwal's 40-query WS-10.4a dataset without fabricating human ranking labels."""
    bad_q = _scan_forbidden_contamination(query_bank, "query_bank")
    bad_c = _scan_forbidden_contamination(corpus_snapshot, "corpus_snapshot")
    if bad_q or bad_c:
        raise LabelingValidationError(f"Contamination detected in builder inputs: {bad_q + bad_c}")

    ts = timestamp_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    proto_sha = sha256_file(ws10_1_path) if Path(ws10_1_path).is_file() else None

    records: list[dict[str, Any]] = []
    for q in query_bank["queries"]:
        qid = q["query_id"]
        is_behavior = q["track"] == "behavior"
        if is_behavior:
            trap_rule = _BEHAVIOR_TRAP_RULES.get(qid)
            if trap_rule is None:
                raise LabelingValidationError(f"Missing behavior trap rule for {qid}.")
            records.append({
                "query_id": qid,
                "query_text": q["query_text"],
                "query_category": q["query_category"],
                "track": "behavior",
                "split": q["split"],
                "equipment_class_id": q["equipment_class_id"],
                "subsystem_name": q["subsystem_name"],
                "labeling_status": "PROVISIONAL_BEHAVIOR_NON_RANKING",
                "human_reviewed": False,
                "label_source": "draft_protocol_non_ranking_rule",
                "relevant_case_references": [],
                "partially_relevant_case_references": [],
                "empty_relevance_confirmed": True,
                "behavior_expectation": trap_rule,
                "evidence_notes": (
                    f"Non-ranking behavior query ({trap_rule['trap_type']}) per WS-10.1 §5.2, §9.4 & §13; "
                    f"excluded from Hit@3/Recall@3/MRR denominators. {trap_rule['expected_strict_result_rule']}"
                ),
                "ambiguity_or_unresolved": False,
                "unresolved_reason": None,
                "labeler_id": EXPECTED_LABELER_ID,
            })
        else:
            records.append({
                "query_id": qid,
                "query_text": q["query_text"],
                "query_category": q["query_category"],
                "track": "ranking",
                "split": q["split"],
                "equipment_class_id": q["equipment_class_id"],
                "subsystem_name": q["subsystem_name"],
                "labeling_status": "PENDING_HUMAN_REVIEW",
                "human_reviewed": False,
                "label_source": "unlabeled_pending_blind_human_review",
                "relevant_case_references": [],
                "partially_relevant_case_references": [],
                "empty_relevance_confirmed": False,
                "behavior_expectation": None,
                "evidence_notes": (
                    "Pending Ujjwal Pandey independent blind human review using WS-10.4a_Blind_Review_Sheet.md. "
                    "Seed confirmed_cause is NULL; evaluate primary_suspected_cause, failure_mode_id, "
                    "differential_diagnosis, and observed_outcome='RESOLVED'."
                ),
                "ambiguity_or_unresolved": True,
                "unresolved_reason": (
                    "Pending Ujjwal Pandey human blind review; OD-06/OD-07/OD-17 remain unapproved; "
                    "confirmed_cause is NULL in 030 seed."
                ),
                "labeler_id": EXPECTED_LABELER_ID,
            })

    return {
        "dataset_id": "ws10_4a_ujjwal_independent_labels_provisional",
        "task": "WS-10.4a",
        "labeler_id": EXPECTED_LABELER_ID,
        "approval_status": "PROVISIONAL_DRAFT_NOT_FROZEN",
        "data_status": "synthetic_corpus_pending_human_confirmation",
        "open_decisions": ["OD-05", "OD-06", "OD-07", "OD-11", "OD-16", "OD-17"],
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": proto_sha,
        "query_bank_version": query_bank["query_bank_version"],
        "query_bank_sha256": query_bank["query_bank_sha256"],
        "corpus_snapshot_version": corpus_snapshot["corpus_snapshot_version"],
        "corpus_snapshot_sha256": corpus_snapshot["corpus_snapshot_sha256"],
        "evaluation_tenant_id": corpus_snapshot["evaluation_tenant_id"],
        "evaluation_tenant_name": corpus_snapshot["evaluation_tenant_name"],
        "shared_ws03_db_verified": False,
        "labeling_timestamp_utc": ts,
        "blinding_attestation": (
            "Prepared strictly from sanitized WS-10.3 queries and 57 eligible Demo Org cases in "
            "030_seed_kb_v2_adapted.sql (Section 5 sprint4_eval_query excluded; zero retrieval outputs "
            "or seeded expected_case_references used or exposed)."
        ),
        "queries": records,
    }


def validate_labeling_dataset(
    dataset: Mapping[str, Any],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    expected_protocol_version: str = PROTOCOL_VERSION,
    require_all_ranking_labeled: bool = False,
) -> dict[str, Any]:
    """Validate a WS-10.4a dataset for coverage, eligibility, blinding, and protocol parity.

    Raises ``LabelingValidationError`` on any violation.
    """
    errors: list[str] = []

    validate_corpus_snapshot(corpus_snapshot)

    contamination = _scan_forbidden_contamination(dataset, "dataset")
    if contamination:
        errors.append(
            "Forbidden retrieval/seeded-ground-truth contamination keys detected: "
            + ", ".join(contamination[:10])
        )

    if dataset.get("labeler_id") != EXPECTED_LABELER_ID:
        errors.append(
            f"labeler_id must be {EXPECTED_LABELER_ID!r}, got {dataset.get('labeler_id')!r}."
        )
    if dataset.get("protocol_version") != expected_protocol_version:
        errors.append(
            f"protocol_version mismatch: expected {expected_protocol_version!r}, "
            f"got {dataset.get('protocol_version')!r}."
        )
    if dataset.get("query_bank_version") != query_bank.get("query_bank_version"):
        errors.append(
            f"query_bank_version mismatch: expected {query_bank.get('query_bank_version')!r}, "
            f"got {dataset.get('query_bank_version')!r}."
        )
    if dataset.get("query_bank_sha256") != query_bank.get("query_bank_sha256"):
        errors.append(
            f"query_bank_sha256 mismatch: expected {query_bank.get('query_bank_sha256')!r}, "
            f"got {dataset.get('query_bank_sha256')!r}."
        )
    if dataset.get("corpus_snapshot_version") != corpus_snapshot.get("corpus_snapshot_version"):
        errors.append(
            f"corpus_snapshot_version mismatch: expected {corpus_snapshot.get('corpus_snapshot_version')!r}, "
            f"got {dataset.get('corpus_snapshot_version')!r}."
        )
    if dataset.get("corpus_snapshot_sha256") != corpus_snapshot.get("corpus_snapshot_sha256"):
        errors.append(
            f"corpus_snapshot_sha256 mismatch: expected {corpus_snapshot.get('corpus_snapshot_sha256')!r}, "
            f"got {dataset.get('corpus_snapshot_sha256')!r}."
        )

    raw_queries = dataset.get("queries")
    if not isinstance(raw_queries, list):
        raise LabelingValidationError("dataset['queries'] must be a list.")

    bank_by_id = {q["query_id"]: q for q in query_bank["queries"]}
    eligible_by_ref = {c["case_reference"]: c for c in corpus_snapshot["eligible_cases"]}
    all_seed_statuses = corpus_snapshot.get("all_seed_case_statuses") or {}

    seen_qids: set[str] = set()
    counts = {
        "total_queries": len(raw_queries),
        "ranking_total": 0,
        "ranking_labeled": 0,
        "ranking_pending_human_review": 0,
        "ranking_unresolved_ambiguous": 0,
        "behavior_total": 0,
        "behavior_non_ranking": 0,
        "total_relevant_links": 0,
        "empty_r_q_count": 0,
    }

    for idx, rec in enumerate(raw_queries):
        if not isinstance(rec, Mapping):
            errors.append(f"queries[{idx}] must be an object.")
            continue
        qid = rec.get("query_id")
        if not isinstance(qid, str) or not qid.strip():
            errors.append(f"queries[{idx}] missing valid query_id.")
            continue
        if qid in seen_qids:
            errors.append(f"Duplicate query_id '{qid}'.")
            continue
        seen_qids.add(qid)

        if qid not in bank_by_id:
            errors.append(f"Unknown query_id '{qid}' not present in WS-10.3 query bank.")
            continue
        ref_q = bank_by_id[qid]

        if rec.get("query_text") != ref_q["query_text"]:
            errors.append(f"{qid}: query_text does not match WS-10.3 query bank.")
        if rec.get("equipment_class_id") != ref_q["equipment_class_id"]:
            errors.append(f"{qid}: equipment_class_id mismatch ({rec.get('equipment_class_id')} != {ref_q['equipment_class_id']}).")
        if rec.get("track") != ref_q["track"]:
            errors.append(f"{qid}: track mismatch ({rec.get('track')} != {ref_q['track']}).")
        if rec.get("split") != ref_q["split"]:
            errors.append(f"{qid}: split mismatch ({rec.get('split')} != {ref_q['split']}).")
        if rec.get("labeler_id") != EXPECTED_LABELER_ID:
            errors.append(f"{qid}: labeler_id must be {EXPECTED_LABELER_ID!r}, got {rec.get('labeler_id')!r}.")

        status = rec.get("labeling_status")
        if status not in ALL_LABEL_STATUSES:
            errors.append(f"{qid}: invalid or missing labeling_status {status!r}.")
            continue

        rel = rec.get("relevant_case_references")
        part = rec.get("partially_relevant_case_references", [])
        if not isinstance(rel, list):
            errors.append(f"{qid}: relevant_case_references must be a list, got {type(rel).__name__}.")
            continue
        if not isinstance(part, list):
            errors.append(f"{qid}: partially_relevant_case_references must be a list, got {type(part).__name__}.")
            continue

        rel_seen: set[str] = set()
        for cref in rel:
            if not isinstance(cref, str) or not cref.strip():
                errors.append(f"{qid}: blank or non-string case reference in relevant_case_references.")
                continue
            if cref in rel_seen:
                errors.append(f"{qid}: duplicate relevant case reference '{cref}'.")
                continue
            rel_seen.add(cref)
            if cref not in eligible_by_ref:
                seed_info = all_seed_statuses.get(cref)
                if seed_info:
                    errors.append(
                        f"{qid}: ineligible case reference '{cref}' "
                        f"(org={seed_info['organization_name']}, status={seed_info['case_status']}, "
                        f"eligibility={seed_info['retrieval_eligibility']})."
                    )
                else:
                    errors.append(f"{qid}: unknown case reference '{cref}' not in corpus snapshot.")
            elif eligible_by_ref[cref]["equipment_class_id"] != ref_q["equipment_class_id"]:
                errors.append(
                    f"{qid}: cross-class relevant case '{cref}' "
                    f"({eligible_by_ref[cref]['equipment_class_id']}) violates query class {ref_q['equipment_class_id']}."
                )

        part_seen: set[str] = set()
        for cref in part:
            if not isinstance(cref, str) or not cref.strip():
                errors.append(f"{qid}: blank or non-string case reference in partially_relevant_case_references.")
                continue
            if cref in part_seen:
                errors.append(f"{qid}: duplicate partially_relevant case reference '{cref}'.")
                continue
            part_seen.add(cref)
            if cref not in eligible_by_ref:
                errors.append(f"{qid}: unknown or ineligible partially_relevant case reference '{cref}'.")
            if cref in rel_seen:
                errors.append(f"{qid}: case '{cref}' cannot be in both relevant and partially_relevant sets.")

        if ref_q["track"] == "behavior":
            counts["behavior_total"] += 1
            if status not in BEHAVIOR_LABEL_STATUSES:
                errors.append(f"{qid}: behavior query cannot use ranking status {status!r}.")
            if status == "BEHAVIOR_CONFIRMED_NON_RANKING" and rec.get("human_reviewed") is not True:
                errors.append(f"{qid}: BEHAVIOR_CONFIRMED_NON_RANKING requires human_reviewed=True.")
            if rel:
                errors.append(f"{qid}: behavior query must have empty relevant_case_references=[], got {rel!r}.")
            b_exp = rec.get("behavior_expectation")
            expected_rule = _BEHAVIOR_TRAP_RULES.get(qid, {})
            if not isinstance(b_exp, Mapping):
                errors.append(f"{qid}: behavior query must define behavior_expectation.")
            else:
                if b_exp.get("excluded_from_ranking_metrics") is not True:
                    errors.append(f"{qid}: behavior_expectation.excluded_from_ranking_metrics must be True.")
                if not str(b_exp.get("trap_type") or "").strip():
                    errors.append(f"{qid}: behavior_expectation.trap_type must be non-empty.")
                elif expected_rule and b_exp.get("trap_type") != expected_rule.get("trap_type"):
                    errors.append(
                        f"{qid}: behavior_expectation.trap_type {b_exp.get('trap_type')!r} "
                        f"does not match {expected_rule.get('trap_type')!r}."
                    )
                if not str(b_exp.get("expected_strict_result_rule") or "").strip():
                    errors.append(
                        f"{qid}: behavior query cannot use empty R(q) without a non-empty "
                        "behavior_expectation.expected_strict_result_rule."
                    )
            if not errors:
                counts["behavior_non_ranking"] += 1
            counts["empty_r_q_count"] += 1
        else:
            counts["ranking_total"] += 1
            if status not in RANKING_LABEL_STATUSES:
                errors.append(f"{qid}: ranking query cannot use behavior status {status!r}.")
            if rec.get("behavior_expectation") is not None:
                errors.append(f"{qid}: ranking query must not define behavior_expectation.")

            ambig = rec.get("ambiguity_or_unresolved")
            if status == "LABELED":
                counts["ranking_labeled"] += 1
                if rec.get("human_reviewed") is not True:
                    errors.append(f"{qid}: LABELED query must have human_reviewed=True (model-only labels cannot masquerade as human labels).")
                lbl_src = str(rec.get("label_source") or "").strip().lower()
                if not lbl_src or any(tok in lbl_src for tok in _FORBIDDEN_HUMAN_LABEL_SOURCE_TOKENS):
                    errors.append(f"{qid}: LABELED query has invalid human label_source {rec.get('label_source')!r}.")
                if len(rel) == 0:
                    counts["empty_r_q_count"] += 1
                    if rec.get("empty_relevance_confirmed") is not True:
                        errors.append(f"{qid}: LABELED query with empty R(q)=[] requires empty_relevance_confirmed=True.")
                counts["total_relevant_links"] += len(rel)
            elif status == "PENDING_HUMAN_REVIEW":
                counts["ranking_pending_human_review"] += 1
                if rec.get("human_reviewed") is True:
                    errors.append(f"{qid}: PENDING_HUMAN_REVIEW cannot claim human_reviewed=True.")
                if ambig is not True or not str(rec.get("unresolved_reason") or "").strip():
                    errors.append(f"{qid}: PENDING_HUMAN_REVIEW must set ambiguity_or_unresolved=True and non-empty unresolved_reason.")
                if rel:
                    errors.append(f"{qid}: PENDING_HUMAN_REVIEW must keep relevant_case_references=[] until reviewed.")
                counts["empty_r_q_count"] += 1
            elif status == "UNRESOLVED_AMBIGUOUS":
                counts["ranking_unresolved_ambiguous"] += 1
                if ambig is not True or not str(rec.get("unresolved_reason") or "").strip():
                    errors.append(f"{qid}: UNRESOLVED_AMBIGUOUS must set ambiguity_or_unresolved=True and non-empty unresolved_reason.")
                if rel:
                    errors.append(f"{qid}: UNRESOLVED_AMBIGUOUS must keep relevant_case_references=[] rather than guessing.")
                if rec.get("human_reviewed") is True:
                    lbl_src = str(rec.get("label_source") or "").strip().lower()
                    if not lbl_src or any(tok in lbl_src for tok in _FORBIDDEN_HUMAN_LABEL_SOURCE_TOKENS):
                        errors.append(f"{qid}: human-reviewed UNRESOLVED_AMBIGUOUS has invalid label_source {rec.get('label_source')!r}.")
                counts["empty_r_q_count"] += 1

            if require_all_ranking_labeled and status != "LABELED":
                errors.append(f"{qid}: ranking query is {status!r} (required LABELED for WS-10.5 handoff).")

    missing_qids = sorted(set(bank_by_id.keys()) - seen_qids)
    if missing_qids:
        errors.append(f"Missing required query IDs: {', '.join(missing_qids)}.")

    if errors:
        raise LabelingValidationError("WS-10.4a validation failed:\n- " + "\n- ".join(errors))

    return {
        "valid": True,
        "require_all_ranking_labeled": require_all_ranking_labeled,
        "ready_for_ws10_5_adjudication": (
            counts["ranking_pending_human_review"] == 0
            and counts["ranking_unresolved_ambiguous"] == 0
            and counts["ranking_labeled"] == counts["ranking_total"]
        ),
        "counts": counts,
    }


def to_scoring_relevant_map(
    dataset: Mapping[str, Any],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
) -> dict[str, list[str]]:
    """Export validated LABELED ranking queries to ``{query_id: relevant_case_references}`` for WS-10.6."""
    validate_labeling_dataset(
        dataset,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        require_all_ranking_labeled=True,
    )
    return {
        q["query_id"]: list(q["relevant_case_references"])
        for q in dataset["queries"]
        if q["track"] == "ranking"
    }


def _clean_md_cell(value: Optional[str]) -> str:
    return (value or "").replace("|", "/").replace("\r", " ").replace("\n", " ").strip()


def render_blind_review_sheet_markdown(
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
) -> str:
    """Render a self-contained blind human-review workbook with zero seeded expected IDs or retrieval outputs."""
    cases_by_class: dict[str, list[dict[str, Any]]] = {}
    for case in corpus_snapshot["eligible_cases"]:
        cases_by_class.setdefault(case["equipment_class_id"], []).append(case)
    for cls_cases in cases_by_class.values():
        cls_cases.sort(key=lambda c: c["case_reference"])

    lines = [
        "# WS-10.4a — Blind Human Relevance Review Sheet (Ujjwal Pandey)",
        "",
        "| Metadata Field | Value |",
        "|---|---|",
        f"| **Labeler** | `{EXPECTED_LABELER_ID}` (`WS-10.4a`) |",
        f"| **Protocol** | `WS-10.1_Evaluation_Protocol.md` (`{PROTOCOL_VERSION}`, unapproved draft) |",
        f"| **Query Bank** | `{query_bank['query_bank_version']}` (`sha256: {query_bank['query_bank_sha256']}`) |",
        f"| **Corpus Snapshot** | `{corpus_snapshot['corpus_snapshot_version']}` (`sha256: {corpus_snapshot['corpus_snapshot_sha256']}`) |",
        f"| **Eligible Corpus** | `{corpus_snapshot['counts']['eligible_demo_org_cases']}` `VERIFIED + eligible` `Demo Org` cases (`0` quarantined, `0` Plant B) |",
        "| **Blinding Guarantee** | Contains **ZERO** `expected_case_references`, **ZERO** Hybrid/FTS outputs, and **ZERO** similarity scores |",
        "",
        "## Instructions for Ujjwal Pandey",
        "",
        "1. **Do NOT open** Section 5 (`sprint4_eval_query`) of `030_seed_kb_v2_adapted.sql`, `Eval_Queries_Sprint4` in the Excel workbook, or any Hybrid/FTS search output while completing this review.",
        "2. **Relevance Rubric (`WS-10.1` §6.1–§6.2, pending `OD-06`):** Include a case in `R(q)` **only** if its primary cause + failure mode match the situation described in query `q` such that a technician would legitimately benefit from reading the case.",
        "3. **Seed Schema Caveat (`005_cases.sql` A5):** `confirmed_cause` is `NULL` on all 57 seed cases; evaluate `primary_suspected_cause`, `failure_mode_id` / `taxonomy_code`, `case_title`, `differential_diagnosis`, and `observed_outcome = 'RESOLVED'`.",
        "4. **Do NOT match on surface keywords alone:** If a case shares symptoms or subsystem only (different root cause/failure mechanism), record it under `Non-Relevant / Partial Cases (Excluded from R(q))` rather than `R(q)`.",
        "5. **Allowed `Decision` values inside each query's judgment block:**",
        "   - `PENDING` — Not yet reviewed (`Relevant Cases` must be `[]`, `Reviewer Attestation` must be `false`).",
        "   - `RELEVANT` — One or more matching eligible `CASE-*` references in `Relevant Cases (R(q))`, non-empty `Reason / Evidence Note`, and `Reviewer Attestation (human_reviewed): true`.",
        "   - `EMPTY_RELEVANT` — Explicitly judged `R(q) = []` (no eligible case matches cause + failure mode), non-empty `Reason / Evidence Note`, and `Reviewer Attestation (human_reviewed): true`.",
        "   - `UNRESOLVED` — Insufficient or ambiguous evidence; keeps `Relevant Cases (R(q)): []` rather than guessing, with non-empty `Reason / Evidence Note` and `Reviewer Attestation (human_reviewed): true`.",
        "6. **7 Missing-Subsystem Ranking Queries (`EQ-04, 09, 15, 18, 22, 26, 29`):** Evaluate against all eligible cases in that equipment class (no subsystem filter is applied).",
        "7. **Safe Transfer & Validation (from `services/AI_Retrieval`):**",
        "   - Preview transfer: `python -m retrieval.ws10_4a_labeling import-review --dry-run`",
        "   - Apply reviewed judgments: `python -m retrieval.ws10_4a_labeling import-review`",
        "   - Validate provisional progress: `python -m retrieval.ws10_4a_labeling validate`",
        "   - Check WS-10.5 handoff readiness (after all 32 ranking queries are human-reviewed): `python -m retrieval.ws10_4a_labeling validate --require-complete`",
        "",
        "---",
        "",
        "## Ranking Queries for Independent Blind Human Labeling (`EQ-01`–`EQ-32`)",
        "",
    ]

    for q in query_bank["queries"]:
        if q["track"] != "ranking":
            continue
        qid = q["query_id"]
        sub_name = q["subsystem_name"]
        sub_label = sub_name if sub_name is not None else "Omitted (`NULL` — evaluate all eligible cases in class)"
        cls_cases = cases_by_class.get(q["equipment_class_id"], [])

        lines.extend([
            f"### {qid} — `{q['equipment_class_id']}` | {q['query_category']} | Split: `{q['split']}`",
            "",
            f"- **Query ID:** `{qid}`",
            f"- **Category:** {q['query_category']} (`{q['symptom_family']}`)",
            f"- **Equipment Class:** `{q['equipment_class_id']}` | **Subsystem:** {sub_label}",
            f"- **Language / Specificity:** {q['language']} / {q['specificity']}",
            f"- **Exact Sanitized Query Text:** \"{q['query_text']}\"",
            "",
            f"#### Eligible `{q['equipment_class_id']}` Candidate Cases (`{len(cls_cases)}` `Demo Org` `VERIFIED + eligible`, sorted by `case_reference`)",
            "",
            "| Case Ref | Subsystem | Failure Mode (`FM`) | Technician Symptom & Structured Summary | Primary Suspected Cause (`confirmed_cause=NULL`) | Differential Diagnosis & Outcome |",
            "|---|---|---|---|---|---|",
        ])

        for c in cls_cases:
            c_sub = c.get("subsystem_name") or ""
            sub_cell = f"**{c_sub}** *(matches query subsystem)*" if sub_name and c_sub == sub_name else c_sub
            fm_cell = f"{_clean_md_cell(c.get('case_title'))} (`{c.get('failure_mode_id')}` / `{c.get('taxonomy_code')}` / {_clean_md_cell(c.get('component_name'))})"
            sym_tech = _clean_md_cell(c.get("symptom_text"))
            sym_struct = _clean_md_cell(c.get("symptom_structured"))
            sym_cell = f"**Tech:** {sym_tech}<br>**Summary:** {sym_struct}"
            cause_cell = _clean_md_cell(c.get("primary_suspected_cause"))
            diff_cell = f"{_clean_md_cell(c.get('differential_diagnosis'))} *(Outcome: `{c.get('observed_outcome')}`)*"
            lines.append(
                f"| `{c['case_reference']}` | {sub_cell} | {fm_cell} | {sym_cell} | {cause_cell} | {diff_cell} |"
            )

        lines.extend([
            "",
            f"#### Ujjwal Judgment (`{qid}`)",
            "",
            f"<!-- WS10_4A_JUDGMENT_START {qid} -->",
            "- **Decision:** `PENDING`",
            "- **Relevant Cases (R(q)):** `[]`",
            "- **Non-Relevant / Partial Cases (Excluded from R(q)):** `[]`",
            "- **Reason / Evidence Note:** ``",
            "- **Reviewer Attestation (human_reviewed):** `false`",
            f"<!-- WS10_4A_JUDGMENT_END {qid} -->",
            "",
            "---",
            "",
        ])

    lines.extend(["## Behavior Queries (`EQ-33`–`EQ-40` — Non-Ranking Rules, Excluded from `R(q)`)", ""])
    lines.extend([
        "| Query ID | Split | Class | Trap Type | R(q) | Rule Summary |",
        "|---|---|---|---|---|---|",
    ])
    for q in query_bank["queries"]:
        if q["track"] != "behavior":
            continue
        rule = _BEHAVIOR_TRAP_RULES[q["query_id"]]
        lines.append(
            f"| `{q['query_id']}` | `{q['split']}` | `{q['equipment_class_id']}` | {rule['trap_type']} | `[]` | {rule['expected_strict_result_rule']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _strip_wrapping_backticks(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s.startswith("`") and s.endswith("`"):
        return s[1:-1].strip()
    return s


def _parse_case_ref_list(raw: str, *, qid: str, field_label: str) -> list[str]:
    val = _strip_wrapping_backticks(raw)
    if val in ("", "[]", "none", "None", "NONE"):
        return []
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        tokens = [t.strip().strip("\"'`") for t in inner.split(",")]
    else:
        tokens = [t.strip().strip("\"'`") for t in re.split(r"[,;]", val)]
    cleaned = [t for t in tokens if t]
    if not cleaned:
        raise LabelingValidationError(f"{qid}: could not parse {field_label} value {raw!r}.")
    return cleaned


def _parse_bool_literal(raw: str, *, qid: str, field_label: str) -> bool:
    val = _strip_wrapping_backticks(raw).lower()
    if val == "true":
        return True
    if val == "false":
        return False
    raise LabelingValidationError(f"{qid}: {field_label} must be 'true' or 'false', got {raw!r}.")


def parse_blind_review_sheet(
    review_md_text: str,
    *,
    expected_query_bank_sha256: Optional[str] = None,
    expected_corpus_snapshot_sha256: Optional[str] = None,
) -> dict[str, dict[str, Any]]:
    """Parse Ujjwal's EQ-01..EQ-32 structured judgment blocks from WS-10.4a_Blind_Review_Sheet.md."""
    if expected_query_bank_sha256:
        m_qb = re.search(r"\*\*Query Bank\*\*.*?sha256:\s*([0-9a-f]{64})", review_md_text)
        if not m_qb or m_qb.group(1) != expected_query_bank_sha256:
            found_qb = m_qb.group(1) if m_qb else None
            raise LabelingValidationError(
                f"Review sheet query_bank_sha256 mismatch: expected {expected_query_bank_sha256!r}, got {found_qb!r}."
            )
    if expected_corpus_snapshot_sha256:
        m_cs = re.search(r"\*\*Corpus Snapshot\*\*.*?sha256:\s*([0-9a-f]{64})", review_md_text)
        if not m_cs or m_cs.group(1) != expected_corpus_snapshot_sha256:
            found_cs = m_cs.group(1) if m_cs else None
            raise LabelingValidationError(
                f"Review sheet corpus_snapshot_sha256 mismatch: expected {expected_corpus_snapshot_sha256!r}, got {found_cs!r}."
            )

    expected_ranking_ids = [f"EQ-{i:02d}" for i in range(1, 33)]
    expected_ranking_set = set(expected_ranking_ids)
    judgments: dict[str, dict[str, Any]] = {}

    field_re = re.compile(r"^\s*-\s+\*\*(.+?):\*\*\s*(.*)$")
    for match in _JUDGMENT_BLOCK_RE.finditer(review_md_text):
        qid = match.group(1).strip()
        body = match.group(2)
        if qid not in expected_ranking_set:
            raise LabelingValidationError(f"Unexpected or non-ranking judgment block '{qid}' in review sheet.")
        if qid in judgments:
            raise LabelingValidationError(f"Duplicate judgment block '{qid}' in review sheet.")

        fields: dict[str, str] = {}
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            fm = field_re.match(stripped)
            if not fm:
                raise LabelingValidationError(f"{qid}: malformed judgment line in review sheet: {stripped!r}.")
            key = fm.group(1).strip()
            key_norm = key.lower().replace(" ", "_")
            if key_norm in FORBIDDEN_CONTAMINATION_KEYS:
                raise LabelingValidationError(f"{qid}: forbidden contamination field '{key}' in judgment block.")
            if key in fields:
                raise LabelingValidationError(f"{qid}: duplicate field '{key}' in judgment block.")
            fields[key] = fm.group(2).strip()

        required_fields = (
            "Decision",
            "Relevant Cases (R(q))",
            "Non-Relevant / Partial Cases (Excluded from R(q))",
            "Reason / Evidence Note",
            "Reviewer Attestation (human_reviewed)",
        )
        missing_fields = [f for f in required_fields if f not in fields]
        if missing_fields:
            raise LabelingValidationError(f"{qid}: missing judgment fields: {', '.join(missing_fields)}.")
        extra_fields = [f for f in fields if f not in required_fields]
        if extra_fields:
            raise LabelingValidationError(f"{qid}: unexpected judgment fields: {', '.join(extra_fields)}.")

        decision = _strip_wrapping_backticks(fields["Decision"])
        if decision not in VALID_REVIEW_DECISIONS:
            raise LabelingValidationError(
                f"{qid}: invalid Decision {decision!r}; must be one of {sorted(VALID_REVIEW_DECISIONS)}."
            )
        rel_cases = _parse_case_ref_list(fields["Relevant Cases (R(q))"], qid=qid, field_label="Relevant Cases (R(q))")
        partial_cases = _parse_case_ref_list(
            fields["Non-Relevant / Partial Cases (Excluded from R(q))"],
            qid=qid,
            field_label="Non-Relevant / Partial Cases (Excluded from R(q))",
        )
        reason = _strip_wrapping_backticks(fields["Reason / Evidence Note"])
        human_reviewed = _parse_bool_literal(
            fields["Reviewer Attestation (human_reviewed)"],
            qid=qid,
            field_label="Reviewer Attestation (human_reviewed)",
        )

        if decision == "PENDING":
            if rel_cases or partial_cases or human_reviewed:
                raise LabelingValidationError(
                    f"{qid}: Decision is 'PENDING' but case lists or Reviewer Attestation were modified."
                )
        else:
            if not human_reviewed:
                raise LabelingValidationError(
                    f"{qid}: Decision {decision!r} requires Reviewer Attestation (human_reviewed) to be 'true'."
                )
            if not reason:
                raise LabelingValidationError(
                    f"{qid}: Decision {decision!r} requires a non-empty Reason / Evidence Note."
                )
            if decision == "RELEVANT" and not rel_cases:
                raise LabelingValidationError(
                    f"{qid}: Decision 'RELEVANT' requires at least one case in Relevant Cases (R(q)); use 'EMPTY_RELEVANT' for R(q)=[]."
                )
            if decision in ("EMPTY_RELEVANT", "UNRESOLVED") and rel_cases:
                raise LabelingValidationError(
                    f"{qid}: Decision {decision!r} requires Relevant Cases (R(q)) to be [], got {rel_cases!r}."
                )

        judgments[qid] = {
            "query_id": qid,
            "decision": decision,
            "relevant_case_references": rel_cases,
            "partially_relevant_case_references": partial_cases,
            "reason": reason,
            "human_reviewed": human_reviewed,
        }

    missing_qids = [qid for qid in expected_ranking_ids if qid not in judgments]
    if missing_qids:
        raise LabelingValidationError(f"Review sheet is missing judgment blocks for: {', '.join(missing_qids)}.")

    return judgments


BLIND_CSV_FIELDS = (
    "query_id",
    "split",
    "equipment_class_id",
    "subsystem_name",
    "query_text",
    "candidate_case_references",
    "decision",
    "relevant_case_references",
    "partially_relevant_case_references",
    "rationale",
    "reviewer_id",
    "reviewed_at_utc",
    "human_reviewed",
)


def render_blind_review_csv(
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
) -> str:
    """Export a blinded CSV labeling sheet (EQ-01..EQ-32) with zero expected IDs or scores."""
    validate_corpus_snapshot(corpus_snapshot)
    cases_by_class: dict[str, list[str]] = {}
    for case in corpus_snapshot["eligible_cases"]:
        cases_by_class.setdefault(case["equipment_class_id"], []).append(case["case_reference"])
    for refs in cases_by_class.values():
        refs.sort()

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=BLIND_CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for q in query_bank["queries"]:
        if q["track"] != "ranking":
            continue
        cls_refs = ";".join(cases_by_class.get(q["equipment_class_id"], []))
        writer.writerow({
            "query_id": q["query_id"],
            "split": q["split"],
            "equipment_class_id": q["equipment_class_id"],
            "subsystem_name": q["subsystem_name"] or "NULL",
            "query_text": q["query_text"],
            "candidate_case_references": cls_refs,
            "decision": "PENDING",
            "relevant_case_references": "",
            "partially_relevant_case_references": "",
            "rationale": "",
            "reviewer_id": EXPECTED_LABELER_ID,
            "reviewed_at_utc": "",
            "human_reviewed": "false",
        })
    return buf.getvalue()


def parse_blind_review_csv(
    csv_text: str,
    *,
    expected_reviewer_id: str = EXPECTED_LABELER_ID,
) -> dict[str, dict[str, Any]]:
    """Parse manual WS-10.4a review judgments from the blind labeling CSV template."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise LabelingValidationError("Blind review CSV is empty or missing headers.")
    header_norm = [h.strip().lower() for h in reader.fieldnames]
    bad_cols = [h for h in header_norm if h in FORBIDDEN_CONTAMINATION_KEYS]
    if bad_cols:
        raise LabelingValidationError(f"Blind review CSV contains forbidden contamination columns: {bad_cols}.")
    missing_cols = [col for col in BLIND_CSV_FIELDS if col not in reader.fieldnames]
    if missing_cols:
        raise LabelingValidationError(f"Blind review CSV missing required columns: {', '.join(missing_cols)}.")

    expected_ranking_ids = [f"EQ-{i:02d}" for i in range(1, 33)]
    expected_set = set(expected_ranking_ids)
    judgments: dict[str, dict[str, Any]] = {}

    for row_num, row in enumerate(reader, start=2):
        qid = str(row.get("query_id") or "").strip()
        if qid not in expected_set:
            raise LabelingValidationError(f"CSV row {row_num}: unexpected or non-ranking query_id {qid!r}.")
        if qid in judgments:
            raise LabelingValidationError(f"CSV row {row_num}: duplicate query_id '{qid}'.")

        reviewer = str(row.get("reviewer_id") or "").strip()
        if reviewer != expected_reviewer_id:
            raise LabelingValidationError(
                f"{qid}: CSV reviewer_id must be {expected_reviewer_id!r}, got {reviewer!r}."
            )
        decision = str(row.get("decision") or "").strip()
        if decision not in VALID_REVIEW_DECISIONS:
            raise LabelingValidationError(
                f"{qid}: invalid CSV decision {decision!r}; must be one of {sorted(VALID_REVIEW_DECISIONS)}."
            )
        rel_cases = _parse_case_ref_list(
            str(row.get("relevant_case_references") or ""),
            qid=qid,
            field_label="relevant_case_references",
        )
        part_cases = _parse_case_ref_list(
            str(row.get("partially_relevant_case_references") or ""),
            qid=qid,
            field_label="partially_relevant_case_references",
        )
        reason = str(row.get("rationale") or "").strip()
        human_reviewed = _parse_bool_literal(
            str(row.get("human_reviewed") or ""),
            qid=qid,
            field_label="human_reviewed",
        )

        if decision == "PENDING":
            if rel_cases or part_cases or human_reviewed:
                raise LabelingValidationError(
                    f"{qid}: CSV decision is 'PENDING' but case lists or human_reviewed were modified."
                )
        else:
            if not human_reviewed:
                raise LabelingValidationError(
                    f"{qid}: CSV decision {decision!r} requires human_reviewed='true'."
                )
            if not reason:
                raise LabelingValidationError(
                    f"{qid}: CSV decision {decision!r} requires a non-empty rationale."
                )
            if decision == "RELEVANT" and not rel_cases:
                raise LabelingValidationError(
                    f"{qid}: CSV decision 'RELEVANT' requires at least one relevant_case_references entry."
                )
            if decision in ("EMPTY_RELEVANT", "UNRESOLVED") and rel_cases:
                raise LabelingValidationError(
                    f"{qid}: CSV decision {decision!r} requires empty relevant_case_references."
                )

        judgments[qid] = {
            "query_id": qid,
            "decision": decision,
            "relevant_case_references": rel_cases,
            "partially_relevant_case_references": part_cases,
            "reason": reason,
            "human_reviewed": human_reviewed,
        }

    missing_qids = [qid for qid in expected_ranking_ids if qid not in judgments]
    if missing_qids:
        raise LabelingValidationError(f"Blind review CSV is missing queries: {', '.join(missing_qids)}.")
    return judgments


def apply_review_judgments_to_dataset(
    existing_dataset: Mapping[str, Any],
    review_judgments: Mapping[str, Mapping[str, Any]],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    allow_reset_labeled: bool = False,
    timestamp_utc: Optional[str] = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Safely transfer Ujjwal's parsed review judgments into ws10_4a_ujjwal_labels.json without clobbering unrelated data."""
    validate_labeling_dataset(
        existing_dataset,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        require_all_ranking_labeled=False,
    )

    updated = copy.deepcopy(dict(existing_dataset))
    ts = timestamp_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    transferred_qids: list[str] = []
    unchanged_pending_qids: list[str] = []
    preserved_existing_qids: list[str] = []

    for rec in updated["queries"]:
        qid = rec["query_id"]
        if rec["track"] != "ranking":
            continue
        if qid not in review_judgments:
            raise LabelingValidationError(f"Missing parsed review judgment for ranking query '{qid}'.")
        j = review_judgments[qid]
        decision = j["decision"]

        if decision == "PENDING":
            if rec.get("human_reviewed") is True:
                if not allow_reset_labeled:
                    raise LabelingValidationError(
                        f"{qid}: existing dataset already has human_reviewed=True ({rec.get('labeling_status')}); "
                        "refusing to overwrite back to PENDING_HUMAN_REVIEW without --allow-reset."
                    )
                rec["labeling_status"] = "PENDING_HUMAN_REVIEW"
                rec["human_reviewed"] = False
                rec["label_source"] = "unlabeled_pending_blind_human_review"
                rec["relevant_case_references"] = []
                rec["partially_relevant_case_references"] = []
                rec["empty_relevance_confirmed"] = False
                rec["ambiguity_or_unresolved"] = True
                rec["unresolved_reason"] = (
                    "Reset to pending human blind review; OD-06/OD-07/OD-17 remain unapproved; "
                    "confirmed_cause is NULL in 030 seed."
                )
                rec.pop("reviewed_at_utc", None)
                transferred_qids.append(qid)
            else:
                unchanged_pending_qids.append(qid)
            continue

        new_part = list(j["partially_relevant_case_references"])
        if decision == "RELEVANT":
            new_status = "LABELED"
            new_rel = list(j["relevant_case_references"])
            new_empty_conf = False
            new_ambig = False
            new_unres_reason = None
        elif decision == "EMPTY_RELEVANT":
            new_status = "LABELED"
            new_rel = []
            new_empty_conf = True
            new_ambig = False
            new_unres_reason = None
        elif decision == "UNRESOLVED":
            new_status = "UNRESOLVED_AMBIGUOUS"
            new_rel = []
            new_empty_conf = False
            new_ambig = True
            new_unres_reason = j["reason"]
        else:
            raise LabelingValidationError(f"{qid}: unsupported review decision {decision!r}.")

        already_same = (
            rec.get("labeling_status") == new_status
            and rec.get("human_reviewed") is True
            and rec.get("label_source") == "ujjwal_blind_human_review"
            and rec.get("relevant_case_references") == new_rel
            and rec.get("partially_relevant_case_references") == new_part
            and rec.get("empty_relevance_confirmed") is new_empty_conf
            and rec.get("evidence_notes") == j["reason"]
            and rec.get("ambiguity_or_unresolved") is new_ambig
            and rec.get("unresolved_reason") == new_unres_reason
        )
        if already_same:
            preserved_existing_qids.append(qid)
            continue

        rec["labeling_status"] = new_status
        rec["human_reviewed"] = True
        rec["label_source"] = "ujjwal_blind_human_review"
        rec["relevant_case_references"] = new_rel
        rec["partially_relevant_case_references"] = new_part
        rec["empty_relevance_confirmed"] = new_empty_conf
        rec["evidence_notes"] = j["reason"]
        rec["ambiguity_or_unresolved"] = new_ambig
        rec["unresolved_reason"] = new_unres_reason
        rec["reviewed_at_utc"] = ts
        transferred_qids.append(qid)

    validation = validate_labeling_dataset(
        updated,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        require_all_ranking_labeled=False,
    )
    if validation["ready_for_ws10_5_adjudication"]:
        updated["data_status"] = "synthetic_corpus_team_labelled_ujjwal_complete_not_frozen"
    else:
        updated["data_status"] = "synthetic_corpus_pending_human_confirmation"
    if transferred_qids:
        updated["labeling_timestamp_utc"] = ts

    summary = {
        "transferred_count": len(transferred_qids),
        "transferred_query_ids": transferred_qids,
        "unchanged_pending_count": len(unchanged_pending_qids),
        "preserved_existing_count": len(preserved_existing_qids),
        "validation": validation,
    }
    return updated, summary


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build_workspace(
    *,
    seed_sql_path: Path = DEFAULT_SEED_SQL,
    ws10_3_path: Path = DEFAULT_WS10_3_DOC,
    ws10_1_path: Path = DEFAULT_WS10_1_DOC,
    ws08_provenance_path: Path = DEFAULT_WS08_PROVENANCE_DOC,
    corpus_out: Path = DEFAULT_CORPUS_SNAPSHOT_PATH,
    query_bank_out: Path = DEFAULT_QUERY_BANK_PATH,
    labels_out: Path = DEFAULT_LABELS_PATH,
    blind_sheet_out: Path = DEFAULT_BLIND_SHEET_PATH,
    blind_csv_out: Path = DEFAULT_BLIND_CSV_PATH,
    overwrite_labels: bool = False,
) -> dict[str, Any]:
    """Generate blind corpus snapshot, query bank JSON, blind review sheet, CSV template, and provisional labels."""
    corpus_snapshot = extract_blind_corpus_from_seed_sql(
        seed_sql_path, ws08_provenance_path=ws08_provenance_path
    )
    validate_corpus_snapshot(corpus_snapshot, require_domain4_metadata=True)
    query_bank = extract_query_bank_from_ws10_3(ws10_3_path)

    _write_json(corpus_out, corpus_snapshot)
    _write_json(query_bank_out, query_bank)

    if overwrite_labels or not labels_out.exists():
        labels_dataset = build_provisional_labeling_dataset(
            query_bank, corpus_snapshot, ws10_1_path=ws10_1_path
        )
        _write_json(labels_out, labels_dataset)
    else:
        labels_dataset = json.loads(labels_out.read_text(encoding="utf-8"))

    blind_sheet_out.parent.mkdir(parents=True, exist_ok=True)
    blind_sheet_out.write_text(
        render_blind_review_sheet_markdown(query_bank, corpus_snapshot),
        encoding="utf-8",
    )
    blind_csv_out.parent.mkdir(parents=True, exist_ok=True)
    blind_csv_out.write_text(
        render_blind_review_csv(query_bank, corpus_snapshot),
        encoding="utf-8-sig",
    )

    validation = validate_labeling_dataset(
        labels_dataset,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        require_all_ranking_labeled=False,
    )
    return {
        "corpus_snapshot_path": str(corpus_out),
        "corpus_snapshot_sha256": corpus_snapshot["corpus_snapshot_sha256"],
        "query_bank_path": str(query_bank_out),
        "query_bank_sha256": query_bank["query_bank_sha256"],
        "labels_path": str(labels_out),
        "labels_sha256": sha256_file(labels_out),
        "blind_sheet_path": str(blind_sheet_out),
        "blind_sheet_sha256": sha256_file(blind_sheet_out),
        "blind_csv_path": str(blind_csv_out),
        "blind_csv_sha256": sha256_file(blind_csv_out),
        "validation": validation,
    }


def render_completed_labels_csv(
    labels_dataset: Mapping[str, Any],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
) -> str:
    """Export validated complete WS-10.4a labels (EQ-01..EQ-32) to canonical 6-column CSV.

    Refuses (raises ``LabelingValidationError``) unless all 32 ranking queries pass
    ``validate_labeling_dataset(..., require_all_ranking_labeled=True)``.
    """
    validate_labeling_dataset(
        labels_dataset,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        require_all_ranking_labeled=True,
    )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(COMPLETED_LABELS_CSV_COLUMNS))
    writer.writeheader()

    q_by_id = {q["query_id"]: q for q in labels_dataset["queries"]}
    for q_meta in sorted(query_bank["queries"], key=lambda x: x["query_id"]):
        if q_meta.get("track") != "ranking":
            continue
        rec = q_by_id[q_meta["query_id"]]
        rel_cases = list(rec.get("relevant_case_references") or [])
        rationale = str(rec.get("evidence_notes") or "").strip()
        labeler_id = str(rec.get("labeler_id") or EXPECTED_LABELER_ID)
        reviewed_at = str(rec.get("reviewed_at_utc") or labels_dataset.get("labeling_timestamp_utc") or "")
        if rel_cases:
            for cref in rel_cases:
                writer.writerow({
                    "query_id": rec["query_id"],
                    "case_id": cref,
                    "relevance_label": "RELEVANT",
                    "rationale": rationale,
                    "labeler_id": labeler_id,
                    "labeled_at_utc": reviewed_at,
                })
        else:
            lbl = "UNRESOLVED" if rec.get("labeling_status") == "UNRESOLVED_AMBIGUOUS" else "EMPTY_RELEVANT"
            writer.writerow({
                "query_id": rec["query_id"],
                "case_id": "",
                "relevance_label": lbl,
                "rationale": rationale,
                "labeler_id": labeler_id,
                "labeled_at_utc": reviewed_at,
            })
    return buf.getvalue()


def _parse_semicolon_case_list(raw: str) -> list[str]:
    return [tok.strip() for tok in str(raw or "").split(";") if tok.strip()]


def compare_locked_human_vs_sealed_ai(
    labels_dataset: Mapping[str, Any],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    ai_draft_csv_path: Path = DEFAULT_AI_DRAFT_CSV_PATH,
    ai_audit_csv_path: Path = DEFAULT_AI_AUDIT_CSV_PATH,
) -> dict[str, Any]:
    """Post-lock read-only comparison of locked WS-10.4a human labels against sealed AI draft.

    Fail-closed: raises ``LabelingValidationError`` if ``labels_dataset`` is incomplete.
    Never modifies Ujjwal's human decisions or promotes provisional labels to gold.
    """
    validation = validate_labeling_dataset(
        labels_dataset,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        require_all_ranking_labeled=True,
    )
    draft_path = Path(ai_draft_csv_path)
    if not draft_path.is_file():
        raise LabelingValidationError(f"Sealed AI draft CSV not found: {draft_path}")

    with draft_path.open("r", encoding="utf-8-sig", newline="") as handle:
        draft_rows = {
            row["query_id"].strip(): row
            for row in csv.DictReader(handle)
            if row.get("query_id")
        }

    audit_rows: dict[str, dict[str, str]] = {}
    audit_path = Path(ai_audit_csv_path)
    if audit_path.is_file():
        with audit_path.open("r", encoding="utf-8-sig", newline="") as handle:
            audit_rows = {
                row["query_id"].strip(): row
                for row in csv.DictReader(handle)
                if row.get("query_id")
            }

    human_by_id = {q["query_id"]: q for q in labels_dataset["queries"]}
    per_query: list[dict[str, Any]] = []
    exact_matches = 0
    divergences = 0
    human_resolved_ai_unresolved: list[str] = []
    ai_relevant_links = 0

    for q_meta in sorted(query_bank["queries"], key=lambda x: x["query_id"]):
        if q_meta.get("track") != "ranking":
            continue
        qid = q_meta["query_id"]
        h_rec = human_by_id[qid]
        d_row = draft_rows.get(qid)
        if d_row is None:
            raise LabelingValidationError(f"Missing {qid} in sealed AI draft CSV {draft_path}.")
        a_row = audit_rows.get(qid, {})

        h_rel = sorted(h_rec.get("relevant_case_references") or [])
        if h_rec.get("labeling_status") == "UNRESOLVED_AMBIGUOUS":
            h_decision = "UNRESOLVED"
        elif h_rel:
            h_decision = "RELEVANT"
        else:
            h_decision = "EMPTY_RELEVANT"

        ai_decision = str(d_row.get("ai_proposed_decision") or "").strip().upper()
        ai_rel = sorted(_parse_semicolon_case_list(d_row.get("ai_proposed_relevant_cases", "")))
        ai_relevant_links += len(ai_rel)

        exact_match = (h_decision == ai_decision) and (h_rel == ai_rel)
        if exact_match:
            exact_matches += 1
        else:
            divergences += 1
            if ai_decision == "UNRESOLVED" and h_decision == "RELEVANT":
                human_resolved_ai_unresolved.append(qid)

        per_query.append({
            "query_id": qid,
            "split": q_meta.get("split"),
            "equipment_class_id": q_meta.get("equipment_class_id"),
            "human_decision": h_decision,
            "human_relevant_cases": h_rel,
            "human_near_miss_cases": list(h_rec.get("partially_relevant_case_references") or []),
            "ai_decision": ai_decision,
            "ai_relevant_cases": ai_rel,
            "ai_confidence": str(d_row.get("ai_confidence") or "").strip(),
            "ai_audit_verdict": str(a_row.get("independent_audit_verdict") or "").strip() or None,
            "exact_rq_match": exact_match,
            "divergence_type": (
                "NONE"
                if exact_match
                else ("HUMAN_RESOLVED_AI_UNRESOLVED" if ai_decision == "UNRESOLVED" and h_decision == "RELEVANT" else "DIFFERENT_DECISION_OR_SET")
            ),
        })

    return {
        "comparison_status": "POST_LOCK_COMPARISON_COMPLETE",
        "governance_note": (
            "Read-only comparison run strictly after WS-10.4a first-pass human labeling passed "
            "validate --require-complete. Ujjwal labels remain provisional (NOT adjudicated gold)."
        ),
        "labels_sha256": canonical_sha256(labels_dataset),
        "query_bank_sha256": query_bank["query_bank_sha256"],
        "corpus_snapshot_sha256": corpus_snapshot["corpus_snapshot_sha256"],
        "ai_draft_csv_sha256": sha256_file(draft_path),
        "ai_audit_csv_sha256": sha256_file(audit_path) if audit_path.is_file() else None,
        "summary": {
            "ranking_total": len(per_query),
            "human_labeled_count": validation["counts"]["ranking_labeled"],
            "human_relevant_links": validation["counts"]["total_relevant_links"],
            "ai_relevant_links": ai_relevant_links,
            "exact_rq_matches": exact_matches,
            "divergences": divergences,
            "exact_agreement_rate": exact_matches / len(per_query) if per_query else 0.0,
            "human_resolved_ai_unresolved_query_ids": human_resolved_ai_unresolved,
        },
        "per_query": per_query,
    }


def render_post_lock_ai_comparison_markdown(comparison: Mapping[str, Any]) -> str:
    """Render post-lock WS-10.4a human vs. sealed AI comparison audit Markdown report."""
    s = comparison["summary"]
    lines = [
        "# WS-10.4a — Post-Lock Comparison: Ujjwal Independent Human Review vs. Sealed AI Draft",
        "",
        "| Field | Verified Value |",
        "|---|---|",
        f"| **Status** | `{comparison['comparison_status']}` |",
        f"| **Unsealing Precondition** | `validate --require-complete` = **PASS** (`{s['human_labeled_count']} / {s['ranking_total']}` human-reviewed) |",
        f"| **Locked Labels Canonical SHA-256** | `{comparison['labels_sha256']}` |",
        f"| **Sealed AI Draft CSV SHA-256** | `{comparison['ai_draft_csv_sha256']}` |",
        f"| **Exact `(decision, R(q))` Agreement** | **`{s['exact_rq_matches']} / {s['ranking_total']}`** (`{s['exact_agreement_rate']:.2%}`) |",
        f"| **Human vs. AI Divergences** | **`{s['divergences']} / {s['ranking_total']}`** (`human_resolved_ai_unresolved`: `{', '.join(s['human_resolved_ai_unresolved_query_ids']) or 'none'}`) |",
        f"| **Relevant Case Links** | Human: `{s['human_relevant_links']}` · AI Draft: `{s['ai_relevant_links']}` |",
        "",
        "> **Governance Notice:** " + comparison["governance_note"],
        "",
        "## 1. Divergent Queries Where Locked Human Review Differed From Sealed AI Draft",
        "",
        "| Query ID | Split | Class | Human Decision & R(q) | Sealed AI Decision & R(q) | Sealed AI Audit Verdict | Divergence Type |",
        "|---|---|---|---|---|---|---|",
    ]
    divs = [row for row in comparison["per_query"] if not row["exact_rq_match"]]
    if not divs:
        lines.append("| — | — | — | — | — | — | Zero divergences |")
    else:
        for row in divs:
            h_txt = f"`{row['human_decision']}` (`{', '.join(row['human_relevant_cases']) or '[]'}`)"
            a_txt = f"`{row['ai_decision']}` (`{', '.join(row['ai_relevant_cases']) or '[]'}`)"
            lines.append(
                f"| `{row['query_id']}` | `{row['split']}` | `{row['equipment_class_id']}` | "
                f"{h_txt} | {a_txt} | `{row['ai_audit_verdict'] or 'N/A'}` | `{row['divergence_type']}` |"
            )

    lines.extend([
        "",
        "## 2. Full `EQ-01`–`EQ-32` Post-Lock Reconciliation Matrix",
        "",
        "| Query ID | Class | Split | Human R(q) | AI Draft R(q) | Exact Match | AI Audit Confidence / Verdict |",
        "|---|---|---|---|---|---|---|",
    ])
    for row in comparison["per_query"]:
        h_rq = ", ".join(row["human_relevant_cases"]) or f"({row['human_decision']})"
        a_rq = ", ".join(row["ai_relevant_cases"]) or f"({row['ai_decision']})"
        lines.append(
            f"| `{row['query_id']}` | `{row['equipment_class_id']}` | `{row['split']}` | "
            f"`{h_rq}` | `{a_rq}` | `{row['exact_rq_match']}` | `{row['ai_confidence']}` / `{row['ai_audit_verdict'] or 'N/A'}` |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build-workspace", help="Generate blind corpus snapshot, query bank, blind review sheet/CSV, and provisional labels")
    p_build.add_argument("--overwrite-labels", action="store_true", help="Overwrite existing ws10_4a_ujjwal_labels.json")

    p_csv = sub.add_parser("export-blind-csv", help="Export blinded EQ-01..EQ-32 CSV template without touching labels")
    p_csv.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_csv.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_csv.add_argument("--out", type=Path, default=DEFAULT_BLIND_CSV_PATH)

    p_exp = sub.add_parser("export-labels-csv", help="Export completed human-reviewed WS-10.4a labels to 6-column CSV (fails if incomplete)")
    p_exp.add_argument("--labels", type=Path, default=DEFAULT_LABELS_PATH)
    p_exp.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_exp.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_exp.add_argument("--out", type=Path, required=True)

    p_cmp = sub.add_parser("compare-sealed-ai", help="Run post-lock read-only comparison between locked human labels and sealed AI draft (fails if incomplete)")
    p_cmp.add_argument("--labels", type=Path, default=DEFAULT_LABELS_PATH)
    p_cmp.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_cmp.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_cmp.add_argument("--ai-draft-csv", type=Path, default=DEFAULT_AI_DRAFT_CSV_PATH)
    p_cmp.add_argument("--ai-audit-csv", type=Path, default=DEFAULT_AI_AUDIT_CSV_PATH)
    p_cmp.add_argument("--json-out", type=Path, default=None)
    p_cmp.add_argument("--markdown-out", type=Path, default=None)

    p_val = sub.add_parser("validate", help="Validate ws10_4a_ujjwal_labels.json against blind corpus & query bank")
    p_val.add_argument("--labels", type=Path, default=DEFAULT_LABELS_PATH)
    p_val.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_val.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_val.add_argument("--require-complete", action="store_true", help="Require all 32 ranking queries to be LABELED with human_reviewed=True")

    p_imp = sub.add_parser("import-review", help="Safely transfer Ujjwal's manually recorded judgments from the blind review sheet or CSV into ws10_4a_ujjwal_labels.json")
    p_imp.add_argument("--review-sheet", type=Path, default=DEFAULT_BLIND_SHEET_PATH)
    p_imp.add_argument("--csv", type=Path, default=None, help="Optional blinded CSV file instead of Markdown review sheet")
    p_imp.add_argument("--labels", type=Path, default=DEFAULT_LABELS_PATH)
    p_imp.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_imp.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_imp.add_argument("--dry-run", action="store_true", help="Validate and summarize transfer without modifying labels file")
    p_imp.add_argument("--allow-reset", action="store_true", help="Allow downgrading previously human-reviewed entries back to PENDING_HUMAN_REVIEW")

    args = parser.parse_args(argv)
    if args.command == "build-workspace":
        summary = build_workspace(overwrite_labels=args.overwrite_labels)
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "export-blind-csv":
        qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
        corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(render_blind_review_csv(qbank, corpus), encoding="utf-8-sig")
        print(json.dumps({"exported": True, "out": str(out_p), "sha256": sha256_file(out_p)}, indent=2))
        return 0

    if args.command == "export-labels-csv":
        try:
            labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
            qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
            corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
            csv_txt = render_completed_labels_csv(labels, query_bank=qbank, corpus_snapshot=corpus)
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(csv_txt, encoding="utf-8-sig")
        except (OSError, json.JSONDecodeError, LabelingValidationError) as exc:
            print(json.dumps({"exported": False, "error": str(exc)}, indent=2))
            return 1
        print(json.dumps({"exported": True, "out": str(out_p), "sha256": sha256_file(out_p)}, indent=2))
        return 0

    if args.command == "compare-sealed-ai":
        try:
            labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
            qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
            corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
            comp = compare_locked_human_vs_sealed_ai(
                labels,
                query_bank=qbank,
                corpus_snapshot=corpus,
                ai_draft_csv_path=args.ai_draft_csv,
                ai_audit_csv_path=args.ai_audit_csv,
            )
            if args.json_out is not None:
                _write_json(Path(args.json_out), comp)
            if args.markdown_out is not None:
                md_p = Path(args.markdown_out)
                md_p.parent.mkdir(parents=True, exist_ok=True)
                md_p.write_text(render_post_lock_ai_comparison_markdown(comp), encoding="utf-8")
        except (OSError, json.JSONDecodeError, LabelingValidationError) as exc:
            print(json.dumps({"compared": False, "error": str(exc)}, indent=2))
            return 1
        print(json.dumps({"compared": True, "summary": comp["summary"]}, indent=2))
        return 0

    if args.command == "import-review":
        try:
            qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
            corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
            labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
            if args.csv is not None:
                judgments = parse_blind_review_csv(Path(args.csv).read_text(encoding="utf-8"))
            else:
                review_md = Path(args.review_sheet).read_text(encoding="utf-8")
                judgments = parse_blind_review_sheet(
                    review_md,
                    expected_query_bank_sha256=qbank["query_bank_sha256"],
                    expected_corpus_snapshot_sha256=corpus["corpus_snapshot_sha256"],
                )
            updated, summary = apply_review_judgments_to_dataset(
                labels,
                judgments,
                query_bank=qbank,
                corpus_snapshot=corpus,
                allow_reset_labeled=args.allow_reset,
            )
            if not args.dry_run and summary["transferred_count"] > 0:
                _write_json(Path(args.labels), updated)
        except (OSError, json.JSONDecodeError, LabelingValidationError) as exc:
            print(json.dumps({"imported": False, "error": str(exc)}, indent=2))
            return 1
        print(json.dumps({"imported": not args.dry_run, "dry_run": args.dry_run, **summary}, indent=2))
        return 0

    try:
        labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
        qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
        corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
        result = validate_labeling_dataset(
            labels,
            query_bank=qbank,
            corpus_snapshot=corpus,
            require_all_ranking_labeled=args.require_complete,
        )
    except (OSError, json.JSONDecodeError, LabelingValidationError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        return 1

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
