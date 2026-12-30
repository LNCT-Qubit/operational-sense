"""Embedding pipeline status check & provenance report (Sprint 4 — Tasks 8.1 & 8.6).

Usage (from ``services/AI_Retrieval``):
  python -m retrieval.provenance_report
  python -m retrieval.provenance_report --write-md ../../docs/sprint-4/WS08_EMBEDDING_PROVENANCE_REPORT.md
  python -m retrieval.provenance_report --allow-pending --write-md ...
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import eligibility
from .embedding_config import ConfigError, EmbeddingSettings, load_embedding_settings
from .errors import RetrievalError
from .text_builder import TEXT_BUILDER_VERSION, build_case_text, text_sha256

_MOCK_RE = re.compile(r"(mock|fake|hashing|test-only)", re.IGNORECASE)


def audit_provenance(
    repo: Any,
    emb_settings: EmbeddingSettings,
    *,
    organization_id: Optional[str] = None,
) -> dict[str, Any]:
    """Inspect case eligibility counts and historical_case embedding provenance."""
    column_dim = repo.get_embedding_column_dimension() if hasattr(repo, "get_embedding_column_dimension") else None
    rows = repo.fetch_provenance_rows()

    counts = {
        "total_cases": len(rows),
        "trusted_eligible_cases": 0,
        "demo_eligible_cases": 0,
        "soft_deleted_cases": 0,
        "ineligible_or_revoked_cases": 0,
        "historical_rows_with_vector": 0,
        "trusted_cases_with_vector": 0,
        "trusted_cases_missing_vector": 0,
    }
    status_breakdown: Counter[str] = Counter()
    model_breakdown: Counter[str] = Counter()
    anomalies: dict[str, list[str]] = {
        "mock_vectors": [],
        "wrong_model": [],
        "missing_or_mismatched_revision": [],
        "wrong_dimension": [],
        "missing_provenance": [],
        "stale_text_hash": [],
        "stale_text_version": [],
        "ineligible_with_vector": [],
        "deleted_with_vector": [],
        "status_drift": [],
    }

    for row in rows:
        ref = row.get("case_reference") or str(row.get("case_id"))
        c_status = row.get("case_status")
        c_elig = row.get("retrieval_eligibility")
        status_breakdown[f"{c_status}/{c_elig}"] += 1

        is_deleted = row.get("deleted_at") is not None
        if is_deleted:
            counts["soft_deleted_cases"] += 1

        trusted = (not is_deleted) and (
            eligibility.evidence_level(c_status, c_elig, include_demo=False) == eligibility.TRUSTED
        )
        demo = (not is_deleted) and (
            eligibility.evidence_level(c_status, c_elig, include_demo=True) == eligibility.DEMO_UNVERIFIED
        )
        if trusted:
            counts["trusted_eligible_cases"] += 1
        elif demo:
            counts["demo_eligible_cases"] += 1
        elif not is_deleted:
            counts["ineligible_or_revoked_cases"] += 1

        has_vec = bool(row.get("has_embedding"))
        if not has_vec:
            if trusted:
                counts["trusted_cases_missing_vector"] += 1
            continue

        counts["historical_rows_with_vector"] += 1
        if trusted:
            counts["trusted_cases_with_vector"] += 1

        emb_model = row.get("embedding_model")
        emb_rev = row.get("embedding_model_revision")
        emb_dim = row.get("embedding_dimension")
        actual_dim = row.get("actual_vector_dims")
        emb_sha = row.get("embedding_text_sha256")
        emb_ver = row.get("embedding_text_version")
        hist_status = row.get("historical_status")

        model_key = f"{emb_model or 'NULL'} (rev={emb_rev or 'NULL'}, dim={emb_dim}, actual={actual_dim}, ver={emb_ver or 'NULL'})"
        model_breakdown[model_key] += 1

        if emb_model and _MOCK_RE.search(str(emb_model)):
            anomalies["mock_vectors"].append(ref)
        if emb_model is None or emb_dim is None or emb_sha is None or emb_ver is None:
            anomalies["missing_provenance"].append(ref)
        if emb_model is not None and emb_model != emb_settings.model:
            anomalies["wrong_model"].append(ref)
        if emb_settings.model_revision is not None and emb_rev != emb_settings.model_revision:
            anomalies["missing_or_mismatched_revision"].append(ref)
        if (
            (emb_dim is not None and int(emb_dim) != emb_settings.dimension)
            or (actual_dim is not None and int(actual_dim) != emb_settings.dimension)
            or (emb_dim is not None and actual_dim is not None and int(emb_dim) != int(actual_dim))
        ):
            anomalies["wrong_dimension"].append(ref)

        expected_text = build_case_text(row)
        expected_sha = text_sha256(expected_text) if expected_text is not None else None
        if expected_sha is not None and emb_sha is not None and emb_sha != expected_sha:
            anomalies["stale_text_hash"].append(ref)
        if emb_ver is not None and emb_ver != TEXT_BUILDER_VERSION:
            anomalies["stale_text_version"].append(ref)

        if is_deleted:
            anomalies["deleted_with_vector"].append(ref)
        elif not trusted and not demo:
            anomalies["ineligible_with_vector"].append(ref)
        if hist_status != c_status:
            anomalies["status_drift"].append(ref)

    holds_mock = bool(anomalies["mock_vectors"])
    ready_for_trusted_search = (
        counts["trusted_eligible_cases"] > 0
        and counts["trusted_cases_missing_vector"] == 0
        and not any(anomalies.values())
        and (column_dim is None or column_dim == emb_settings.dimension)
    )

    return {
        "status": "OK",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "organization_id": organization_id,
        "expected": {
            "provider": emb_settings.provider,
            "model": emb_settings.model,
            "model_revision": emb_settings.model_revision,
            "dimension": emb_settings.dimension,
            "query_prefix": emb_settings.query_prefix,
            "document_prefix": emb_settings.document_prefix,
            "text_builder_version": TEXT_BUILDER_VERSION,
            "database_column_dimension": column_dim,
        },
        "counts": counts,
        "status_breakdown": dict(sorted(status_breakdown.items())),
        "vector_model_breakdown": dict(sorted(model_breakdown.items())),
        "holds_mock_vectors": holds_mock,
        "anomalies": anomalies,
        "ready_for_trusted_search": ready_for_trusted_search,
    }


def render_provenance_markdown(report: dict[str, Any]) -> str:
    """Render an honest Markdown report for live or pending WS-08 provenance."""
    lines = [
        "# WS-08 Embedding Provenance Report",
        "",
        f"- **Generated at:** `{report.get('generated_at')}`",
        f"- **Execution status:** `{report.get('status')}`",
    ]
    if report.get("status") != "OK":
        lines.extend([
            f"- **Reason:** {report.get('reason', 'Live database unavailable')}",
            "",
            "No live database counts or vector provenance numbers are fabricated when the database is unreachable.",
            "Run `python -m retrieval.provenance_report` once WS-03 PostgreSQL + pgvector is running.",
            "",
            "## Expected Target Configuration (ADR-AI-001 / Task 8.2)",
            "",
            f"- **Model:** `{report['expected']['model']}`",
            f"- **Model Revision (HF SHA):** `{report['expected'].get('model_revision')}`",
            f"- **Dimension:** `{report['expected']['dimension']}`",
            f"- **Prefixes:** query=`{report['expected']['query_prefix']}` | document=`{report['expected']['document_prefix']}`",
            f"- **Text Builder:** `{report['expected']['text_builder_version']}`",
        ])
        return "\n".join(lines) + "\n"

    exp = report["expected"]
    cnt = report["counts"]
    lines.extend([
        f"- **Organization ID:** `{report.get('organization_id')}`",
        f"- **Ready for trusted search:** `{report.get('ready_for_trusted_search')}`",
        f"- **Holds mock vectors:** `{report.get('holds_mock_vectors')}`",
        "",
        "## 1. Expected Configuration",
        "",
        "| Setting | Value |",
        "|---|---|",
        f"| Model | `{exp['model']}` |",
        f"| Model Revision (HF SHA) | `{exp.get('model_revision')}` |",
        f"| Configured Dimension | `{exp['dimension']}` |",
        f"| DB Column Dimension | `{exp['database_column_dimension']}` |",
        f"| Query Prefix | `{exp['query_prefix']}` |",
        f"| Document Prefix | `{exp['document_prefix']}` |",
        f"| Text Builder Version | `{exp['text_builder_version']}` |",
        "",
        "## 2. Corpus & Vector Counts",
        "",
        "| Metric | Count |",
        "|---|---:|",
    ])
    for k, v in cnt.items():
        lines.append(f"| `{k}` | {v} |")

    lines.extend(["", "## 3. Vector Provenance Breakdown", ""])
    if report["vector_model_breakdown"]:
        lines.extend(["| Model / Provenance Signature | Rows |", "|---|---:|"])
        for sig, n in report["vector_model_breakdown"].items():
            lines.append(f"| `{sig}` | {n} |")
    else:
        lines.append("_No non-NULL vectors stored in `historical_case`._")

    lines.extend(["", "## 4. Anomaly & Compatibility Checks", "", "| Check | Count | Affected Case References |", "|---|---:|---|"])
    for key, refs in report["anomalies"].items():
        sample = ", ".join(refs[:10]) + (" ..." if len(refs) > 10 else "") if refs else "None"
        lines.append(f"| `{key}` | {len(refs)} | {sample} |")

    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write-json", type=Path, help="Optional path to write JSON report")
    p.add_argument("--write-md", type=Path, help="Optional path to write Markdown report")
    p.add_argument("--allow-pending", action="store_true", help="Exit 0 with NOT_RUN report if DB/config unavailable")
    args = p.parse_args(argv)

    try:
        emb_settings = load_embedding_settings()
    except ConfigError as exc:
        print("ERROR:", exc)
        return 2

    report: dict[str, Any]
    exit_code = 0
    try:
        from .config import load_settings
        from .db import tenant_connection
        from .repository import PostgresRepository

        db_settings = load_settings()
        with tenant_connection(db_settings) as conn:
            repo = PostgresRepository(conn, db_settings.org_id)
            report = audit_provenance(repo, emb_settings, organization_id=db_settings.org_id)
    except (ImportError, RuntimeError, RetrievalError) as exc:
        report = {
            "status": "NOT_RUN",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "reason": str(exc),
            "expected": {
                "provider": emb_settings.provider,
                "model": emb_settings.model,
                "model_revision": emb_settings.model_revision,
                "dimension": emb_settings.dimension,
                "query_prefix": emb_settings.query_prefix,
                "document_prefix": emb_settings.document_prefix,
                "text_builder_version": TEXT_BUILDER_VERSION,
            },
        }
        exit_code = 0 if args.allow_pending else 5

    if args.write_json:
        args.write_json.parent.mkdir(parents=True, exist_ok=True)
        args.write_json.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    if args.write_md:
        args.write_md.parent.mkdir(parents=True, exist_ok=True)
        args.write_md.write_text(render_provenance_markdown(report), encoding="utf-8")

    print(json.dumps(report, indent=2, default=str))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
