
"""Sprint 4 WS-10.4b: Independent relevance-label record utility.

Creates a blank labelling CSV and validates manually entered labels.
Does not generate or assume relevance judgements.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

QUERY_IDS = {f"EQ-{number:02d}" for number in range(1, 41)}

FIELDS = [
    "query_id",
    "case_id",
    "relevance_label",
    "rationale",
    "labeler_id",
    "labeled_at_utc",
]


def create_template(output: Path) -> None:
    """Create an empty CSV ready for independent labelling."""
    output.parent.mkdir(parents=True, exist_ok=True)

    with output.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()

    print(f"Template created: {output}")
    print("No relevance labels have been generated.")


def validate_labels(source: Path) -> bool:
    """Validate structure and completeness without judging relevance."""
    if not source.is_file():
        print(f"ERROR: File not found: {source}")
        return False

    errors = []
    seen = set()
    row_count = 0

    with source.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)

        missing_columns = [
            field for field in FIELDS
            if field not in (reader.fieldnames or [])
        ]

        if missing_columns:
            print("ERROR: Missing columns:", ", ".join(missing_columns))
            return False

        for line_number, row in enumerate(reader, start=2):
            row_count += 1
            values = {
                field: (row.get(field) or "").strip()
                for field in FIELDS
            }

            missing = [
                field for field, value in values.items()
                if not value
            ]

            if missing:
                errors.append(
                    f"Row {line_number}: empty fields: {', '.join(missing)}"
                )
                continue

            if values["query_id"] not in QUERY_IDS:
                errors.append(
                    f"Row {line_number}: unknown query ID "
                    f"{values['query_id']}"
                )

            key = (values["query_id"], values["case_id"])
            if key in seen:
                errors.append(
                    f"Row {line_number}: duplicate query-case pair {key}"
                )
            seen.add(key)

    if row_count == 0:
        errors.append("No labelled query-case records found.")

    if errors:
        print("VALIDATION FAILED")
        for error in errors:
            print("-", error)
        return False

    print("STRUCTURAL VALIDATION PASSED")
    print(f"Records checked: {row_count}")
    print("Note: This validates completeness, not label correctness.")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="WS-10.4b independent labelling utility"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    template_parser = commands.add_parser(
        "template", help="Create an empty labelling CSV"
    )
    template_parser.add_argument("--output", required=True, type=Path)

    validate_parser = commands.add_parser(
        "validate", help="Validate a completed labelling CSV"
    )
    validate_parser.add_argument("input", type=Path)

    args = parser.parse_args()

    if args.command == "template":
        create_template(args.output)
        return 0

    return 0 if validate_labels(args.input) else 1


if __name__ == "__main__":
    sys.exit(main())
