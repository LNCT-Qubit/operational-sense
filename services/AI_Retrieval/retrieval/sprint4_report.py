
"""Sprint 4 WS-11.4/11.5/11.6: Evaluation report generator.

Supports:
1. Raw sprint4_runner.py retrieval output (provisional report).
2. Scored per-query evaluation output (full evaluation report).

Never invents relevance labels, scores, metrics, or significance.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REQUIRED_FIELDS = {"query_id", "hybrid", "fts"}

METRIC_FIELDS = (
    "hit_at_3",
    "recall_at_3",
    "mrr_at_3",
    "mrr_at_10",
)


def load_results(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError("Input JSON must contain an object.")

    # Scored evaluation format.
    if "per_query" in data:
        rows = data["per_query"]

        if not isinstance(rows, list):
            raise ValueError("Invalid 'per_query' list.")

        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise ValueError(f"Row {index} must be an object.")

            missing = REQUIRED_FIELDS - row.keys()
            if missing:
                raise ValueError(
                    f"Row {index} missing fields: "
                    f"{', '.join(sorted(missing))}"
                )

        return data

    # Raw sprint4_runner.py format.
    if "hybrid" in data and "fts" in data:
        for arm in ("hybrid", "fts"):
            if not isinstance(data[arm], list):
                raise ValueError(f"'{arm}' must be a list.")

            for index, row in enumerate(data[arm]):
                if not isinstance(row, dict):
                    raise ValueError(
                        f"{arm} row {index} must be an object."
                    )

                if not row.get("query_id"):
                    raise ValueError(
                        f"{arm} row {index} missing query_id."
                    )

                if not isinstance(row.get("results", []), list):
                    raise ValueError(
                        f"{arm} row {index} results must be a list."
                    )

        return data

    raise ValueError(
        "Input must contain either 'per_query' or both "
        "'hybrid' and 'fts' lists."
    )


def safe_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def format_metric(value: Any) -> str:
    number = safe_number(value)
    return "N/A" if number is None else f"{number:.4f}"


def clean_cell(value: Any) -> str:
    """Keep values safe for Markdown table cells."""
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def build_scored_report(data: dict[str, Any]) -> str:
    rows = data["per_query"]
    status = data.get("protocol_status", "NOT_PROVIDED")
    generated = datetime.now(timezone.utc).isoformat()

    lines = [
        "# Sprint 4 Retrieval Evaluation Report",
        "",
        f"- Generated (UTC): {generated}",
        f"- Protocol status: {status}",
        f"- Query count: {len(rows)}",
        "- Hybrid and FTS raw scores are reported separately; "
        "their scales must not be compared directly.",
        "",
        "## Per-query results",
        "",
        "| Query | Hybrid Hit@3 | FTS Hit@3 | Hybrid Recall@3 | "
        "FTS Recall@3 | Hybrid MRR@3 | FTS MRR@3 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]

    for row in rows:
        hybrid = row["hybrid"]
        fts = row["fts"]

        lines.append(
            f"| {clean_cell(row['query_id'])} "
            f"| {format_metric(hybrid.get('hit_at_3'))} "
            f"| {format_metric(fts.get('hit_at_3'))} "
            f"| {format_metric(hybrid.get('recall_at_3'))} "
            f"| {format_metric(fts.get('recall_at_3'))} "
            f"| {format_metric(hybrid.get('mrr_at_3'))} "
            f"| {format_metric(fts.get('mrr_at_3'))} |"
        )

    lines.extend([
        "",
        "## Aggregate metrics",
        "",
        "| Metric | Hybrid | FTS |",
        "|---|---:|---:|",
    ])

    aggregates = data.get("aggregate", {})

    for metric in METRIC_FIELDS:
        hybrid_value = aggregates.get("hybrid", {}).get(metric)
        fts_value = aggregates.get("fts", {}).get(metric)

        lines.append(
            f"| {metric} | {format_metric(hybrid_value)} "
            f"| {format_metric(fts_value)} |"
        )

    comparison = data.get("comparison", {})

    lines.extend([
        "",
        "## Paired comparison",
        "",
        f"- Hybrid wins: {comparison.get('hybrid_wins', 'N/A')}",
        f"- FTS wins: {comparison.get('fts_wins', 'N/A')}",
        f"- Ties: {comparison.get('ties', 'N/A')}",
        "",
        "## Limitations",
        "",
        "- Missing metrics are shown as N/A, not treated as zero.",
        "- Results depend on the supplied relevance labels.",
        "- Do not claim EV-03 candidate parity without verifying "
        "the eligible candidate universe.",
        "- Statistical significance is not calculated by this report generator.",
        "",
    ])

    return "\n".join(lines)


def build_retrieval_report(data: dict[str, Any]) -> str:
    """Build an honest report from raw runner output."""

    hybrid = {
        row["query_id"]: row
        for row in data["hybrid"]
    }

    fts = {
        row["query_id"]: row
        for row in data["fts"]
    }

    query_ids = list(dict.fromkeys(
        list(hybrid.keys()) + list(fts.keys())
    ))

    generated = datetime.now(timezone.utc).isoformat()

    lines = [
        "# Sprint 4 Hybrid vs FTS Retrieval Report",
        "",
        f"- Generated (UTC): {generated}",
        f"- Execution status: {data.get('status', 'NOT_PROVIDED')}",
        f"- Queries in bank: {data.get('query_count', 'N/A')}",
        f"- Hybrid completed: {data.get('hybrid_completed', len(hybrid))}",
        f"- FTS completed: {data.get('fts_completed', len(fts))}",
        f"- Paired completed: {data.get('paired_completed', 'N/A')}",
        f"- EV-03 parity verified: {data.get('ev03_parity_verified', False)}",
        "",
        "## Top-3 retrieval results",
        "",
        "| Query | Hybrid case IDs | Hybrid raw scores | "
        "FTS case IDs | FTS raw scores |",
        "|---|---|---|---|---|",
    ]

    for query_id in query_ids:
        hybrid_results = hybrid.get(query_id, {}).get("results", [])
        fts_results = fts.get(query_id, {}).get("results", [])

        hybrid_ids = ", ".join(
            clean_cell(item.get("case_id", ""))
            for item in hybrid_results[:3]
        )
        hybrid_scores = ", ".join(
            clean_cell(item.get("score", ""))
            for item in hybrid_results[:3]
        )
        fts_ids = ", ".join(
            clean_cell(item.get("case_id", ""))
            for item in fts_results[:3]
        )
        fts_scores = ", ".join(
            clean_cell(item.get("score", ""))
            for item in fts_results[:3]
        )

        lines.append(
            f"| {clean_cell(query_id)} | {hybrid_ids} "
            f"| {hybrid_scores} | {fts_ids} | {fts_scores} |"
        )

    lines.extend([
        "",
        "## Evaluation metrics",
        "",
        "| Metric | Hybrid | FTS |",
        "|---|---:|---:|",
        "| Hit@3 | N/A | N/A |",
        "| Recall@3 | N/A | N/A |",
        "| MRR@3 | N/A | N/A |",
        "| MRR@10 | N/A | N/A |",
        "",
        "Metrics are not calculated because approved relevance judgements "
        "and scored evaluation data have not been supplied.",
        "",
        "## Execution issues",
        "",
        f"- Unresolved queries: {len(data.get('unresolved_queries', []))}",
        f"- Execution errors: {len(data.get('execution_errors', []))}",
        "",
        "## Limitations",
        "",
        "- This is a retrieval execution report, not a scored evaluation.",
        "- Hybrid vector similarity and FTS rank are different score types "
        "and must not be compared numerically.",
        "- Top-3 outputs alone do not prove eligible candidate-universe parity.",
        "- Do not claim EV-03 parity unless independently verified.",
        "- Do not invent relevance labels or evaluation metrics.",
        "",
    ])

    return "\n".join(lines)


def build_report(data: dict[str, Any]) -> str:
    if "per_query" in data:
        return build_scored_report(data)

    return build_retrieval_report(data)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate Sprint 4 retrieval evaluation report."
    )

    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)

    args = parser.parse_args()

    try:
        data = load_results(args.input)
        report = build_report(data)

        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")

        print(f"Report generated: {args.output}")

        if "per_query" in data:
            print(f"Scored queries included: {len(data['per_query'])}")
        else:
            print(
                "Retrieval queries included: "
                f"{len(set(row['query_id'] for row in data['hybrid']) | set(row['query_id'] for row in data['fts']))}"
            )

        return 0

    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
