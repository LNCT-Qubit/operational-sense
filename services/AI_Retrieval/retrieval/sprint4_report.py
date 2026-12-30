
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


def normalize_adapter_scored_data(data: dict[str, Any]) -> dict[str, Any]:
    """Convert WS-10.6 adapter output into the WS-11 scored-report schema."""
    overall = data.get("overall")
    if not isinstance(overall, dict):
        raise ValueError("Adapter output requires an 'overall' object.")

    arm_rows = {}
    for arm_name in ("hybrid", "fts"):
        arm = overall.get(arm_name)
        if not isinstance(arm, dict) or not isinstance(arm.get("per_query"), list):
            raise ValueError(f"Adapter output requires {arm_name}.per_query.")

        indexed = {}
        for index, row in enumerate(arm["per_query"]):
            if not isinstance(row, dict) or not row.get("query_id"):
                raise ValueError(f"Invalid {arm_name} query row at index {index}.")
            qid = str(row["query_id"])
            if qid in indexed:
                raise ValueError(f"Duplicate {arm_name} query_id: {qid}")
            indexed[qid] = dict(row)
        arm_rows[arm_name] = indexed

    hybrid_ids = set(arm_rows["hybrid"])
    fts_ids = set(arm_rows["fts"])
    if hybrid_ids != fts_ids:
        raise ValueError("Hybrid and FTS query_id sets do not match.")

    metadata = data.get("per_query_metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("'per_query_metadata' must be an object.")

    rows = []
    for qid in arm_rows["hybrid"]:
        paired = {"query_id": qid}
        for arm_name in ("hybrid", "fts"):
            arm_row = arm_rows[arm_name][qid]
            meta = metadata.get(qid)
            if isinstance(meta, dict) and isinstance(meta.get("relevant_ids"), list):
                arm_row["relevant_case_ids"] = meta["relevant_ids"]
            else:
                arm_row["relevant_case_ids"] = None
            paired[arm_name] = arm_row
        rows.append(paired)

    paired_stats = overall.get("paired_statistics", {})
    metric_stats = (
        paired_stats.get("mrr_at_3", {})
        if isinstance(paired_stats, dict) else {}
    )
    if not isinstance(metric_stats, dict):
        metric_stats = {}

    return {
        "protocol_status": overall.get("protocol_status", "NOT_PROVIDED"),
        "ev03_parity_verified": overall.get("ev03_parity_verified", False),
        "per_query": rows,
        "aggregate": {
            "hybrid": overall["hybrid"].get("aggregates", {}),
            "fts": overall["fts"].get("aggregates", {}),
        },
        "comparison": {
            "hybrid_wins": metric_stats.get("wins", "N/A"),
            "fts_wins": metric_stats.get("losses", "N/A"),
            "ties": metric_stats.get("ties", "N/A"),
            "metric": "mrr_at_3",
        },
        "paired_statistics": paired_stats,
        "relative_lift": overall.get("relative_lift", {}),
        "source_format": "ws10_6_adapter",
    }


def load_results(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError("Input JSON must contain an object.")

    # WS-10.6 adapter scored evaluation format.
    if "overall" in data:
        return normalize_adapter_scored_data(data)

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



def build_failure_analysis(rows: list[dict[str, Any]]) -> list[str]:
    """Describe query-level retrieval failures using supplied relevance labels."""
    lines = [
        "",
        "## Query-level Failure Analysis",
        "",
        "Only scored rows with relevance labels are analysed. "
        "Empty relevance sets are treated as insufficient evidence.",
        "",
        "| Query | Arm | Missed Top-10 | Relevant at ranks 4-10 | "
        "Irrelevant Top-3 | Hit@3 |",
        "|---|---|---|---|---|---|",
    ]

    for row in rows:
        query_id = clean_cell(row.get("query_id", ""))
        arm_results = {}

        for arm_name in ("hybrid", "fts"):
            arm = row.get(arm_name, {})
            if not isinstance(arm, dict):
                arm = {}

            relevant_raw = arm.get("relevant_case_ids")
            ranked_raw = arm.get("ranked_top10")

            if relevant_raw is None:
                relevant_raw = []

            if not isinstance(relevant_raw, list) or not isinstance(ranked_raw, list):
                arm_results[arm_name] = None
                lines.append(
                    f"| {query_id} | {arm_name.upper()} | N/A | N/A | N/A | N/A |"
                )
                continue

            relevant = set(str(case_id) for case_id in relevant_raw)
            ranked = [str(case_id) for case_id in ranked_raw]
            top3 = ranked[:3]
            top10 = ranked[:10]

            if not relevant:
                arm_results[arm_name] = {
                    "retrieved_relevant_top10": set(),
                    "insufficient": True,
                }
                lines.append(
                    f"| {query_id} | {arm_name.upper()} | "
                    "N/A | N/A | N/A | INSUFFICIENT EVIDENCE |"
                )
                continue

            retrieved_top10 = set(top10) & relevant
            missed_top10 = sorted(relevant - set(top10))
            below_top3 = [
                case_id for case_id in top10[3:]
                if case_id in relevant
            ]
            irrelevant_top3 = [
                case_id for case_id in top3
                if case_id not in relevant
            ]
            hit_at_3 = bool(set(top3) & relevant)

            arm_results[arm_name] = {
                "retrieved_relevant_top10": retrieved_top10,
                "insufficient": False,
            }

            lines.append(
                f"| {query_id} | {arm_name.upper()} | "
                f"{', '.join(clean_cell(x) for x in missed_top10) or 'None'} | "
                f"{', '.join(clean_cell(x) for x in below_top3) or 'None'} | "
                f"{', '.join(clean_cell(x) for x in irrelevant_top3) or 'None'} | "
                f"{'Yes' if hit_at_3 else 'No'} |"
            )

        hybrid_result = arm_results.get("hybrid")
        fts_result = arm_results.get("fts")

        if (
            hybrid_result is not None
            and fts_result is not None
            and not hybrid_result["insufficient"]
            and not fts_result["insufficient"]
        ):
            hybrid_hits = hybrid_result["retrieved_relevant_top10"]
            fts_hits = fts_result["retrieved_relevant_top10"]
            hybrid_only = sorted(hybrid_hits - fts_hits)
            fts_only = sorted(fts_hits - hybrid_hits)

            lines.append(
                f"| {query_id} | TOP-10 DIFFERENCE | "
                f"Hybrid only: {', '.join(clean_cell(x) for x in hybrid_only) or 'None'} | "
                f"FTS only: {', '.join(clean_cell(x) for x in fts_only) or 'None'} "
                "| | |"
            )

    lines.append("")
    return lines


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

    lines.extend(build_failure_analysis(rows))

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
        "- Paired statistics are passed through from the scoring output; this report generator does not recompute them.",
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
