
"""Sprint 4 WS-11.2/11.3: Export Hybrid and FTS top-3 results.

Supports both:
1. Runner format: separate hybrid and fts query lists.
2. Legacy format: queries list containing hybrid and fts results.
"""

import argparse
import csv
import json
from pathlib import Path


FIELDS = [
    "query_id",
    "arm",
    "rank",
    "case_id",
    "case_reference",
    "raw_score",
    "score_type",
]


def normalize_input(data):
    """Normalize supported input formats into per-arm query records."""

    if not isinstance(data, dict):
        raise ValueError("Input JSON must contain an object.")

    # Current sprint4_runner.py output format.
    if "hybrid" in data or "fts" in data:
        normalized = {}

        for arm in ("hybrid", "fts"):
            rows = data.get(arm)

            if not isinstance(rows, list):
                raise ValueError(
                    f"Input JSON must contain a '{arm}' list."
                )

            normalized[arm] = rows

        return normalized

    # Original utility/test format.
    queries = data.get("queries")

    if not isinstance(queries, list):
        raise ValueError(
            "Input JSON must contain 'hybrid'/'fts' lists "
            "or a 'queries' list."
        )

    normalized = {"hybrid": [], "fts": []}

    for query in queries:
        if not isinstance(query, dict):
            raise ValueError("Each query must be an object.")

        query_id = query.get("query_id", query.get("id"))

        if not query_id:
            raise ValueError("A query is missing query_id.")

        for arm in ("hybrid", "fts"):
            results = query.get(arm, [])

            if not isinstance(results, list):
                raise ValueError(
                    f"{query_id}: {arm} results must be a list."
                )

            normalized[arm].append({
                "query_id": query_id,
                "results": results,
            })

    return normalized


def export_results(source: Path, output_dir: Path) -> int:
    """Export top-three results for Hybrid and FTS."""

    if not source.is_file():
        raise FileNotFoundError(f"Input file not found: {source}")

    data = json.loads(source.read_text(encoding="utf-8"))
    arms = normalize_input(data)

    output_dir.mkdir(parents=True, exist_ok=True)

    files = {
        "hybrid": output_dir / "WS-11.2_Hybrid_Top3.csv",
        "fts": output_dir / "WS-11.3_FTS_Top3.csv",
    }

    handles = {}
    writers = {}

    try:
        for arm, path in files.items():
            handles[arm] = path.open(
                "w", newline="", encoding="utf-8-sig"
            )
            writers[arm] = csv.DictWriter(
                handles[arm], fieldnames=FIELDS
            )
            writers[arm].writeheader()

        count = 0

        for arm in ("hybrid", "fts"):
            for query in arms[arm]:
                if not isinstance(query, dict):
                    raise ValueError(
                        f"{arm}: query record must be an object."
                    )

                query_id = query.get("query_id", query.get("id"))

                if not query_id:
                    raise ValueError(
                        f"{arm}: query record is missing query_id."
                    )

                results = query.get("results", [])

                if not isinstance(results, list):
                    raise ValueError(
                        f"{query_id}: {arm} results must be a list."
                    )

                for rank, result in enumerate(results[:3], start=1):
                    if not isinstance(result, dict):
                        raise ValueError(
                            f"{query_id}: result must be an object."
                        )

                    writers[arm].writerow({
                        "query_id": query_id,
                        "arm": arm,
                        "rank": rank,
                        "case_id": result.get("case_id", ""),
                        "case_reference": result.get(
                            "case_reference", ""
                        ) or "",
                        "raw_score": result.get(
                            "raw_score",
                            result.get("score", "")
                        ),
                        "score_type": result.get("score_type", ""),
                    })

                    count += 1

        print(f"Exported {count} retrieval records.")

        for path in files.values():
            print(f"Created: {path}")

        return count

    finally:
        for handle in handles.values():
            handle.close()


def main():
    parser = argparse.ArgumentParser(
        description="Export Sprint 4 Hybrid and FTS top-3 results."
    )

    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)

    args = parser.parse_args()
    export_results(args.input, args.output_dir)


if __name__ == "__main__":
    main()
