
"""Sprint 4: provisional Hybrid vs PostgreSQL FTS retrieval runner.

Runs the same WS-10.3 queries through both retrieval methods and saves
top-3 case IDs, references and native scores.

Does not calculate relevance metrics without approved WS-10.4 labels.
Does not claim EV-03 candidate parity without the full eligible universe.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import types
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------
# Optional python-dotenv fallback. No package installation required.
# Existing environment variables take precedence over .env values.
# ---------------------------------------------------------------------

def _load_dotenv_fallback(dotenv_path=None, *args, **kwargs):
    if dotenv_path is None:
        return False

    path = Path(dotenv_path)

    if not path.is_file():
        return False

    loaded = False

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        if line.startswith("export "):
            line = line[7:].strip()

        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()

        if not key or key in os.environ:
            continue

        if (
            len(value) >= 2
            and value[0] == value[-1]
            and value[0] in ("'", '"')
        ):
            value = value[1:-1]

        os.environ[key] = value
        loaded = True

    return loaded


try:
    import dotenv  # noqa: F401
except ModuleNotFoundError as exc:
    if exc.name != "dotenv":
        raise

    dotenv_module = types.ModuleType("dotenv")
    dotenv_module.load_dotenv = _load_dotenv_fallback
    sys.modules["dotenv"] = dotenv_module


# ---------------------------------------------------------------------
# Actual project imports
# ---------------------------------------------------------------------

from .config import load_server_settings
from .embedding_config import load_embedding_settings
from .db import tenant_connection
from .repository import PostgresRepository
from .embedder import EmbeddingService
from .search import search_similar_cases


# ---------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[3]

DEFAULT_QUERY_BANK = (
    ROOT
    / "docs"
    / "sprint-4 Ai Retrival"
    / "WS-10.3_Query_Bank_Draft.md"
)

DEFAULT_OUTPUT = (
    Path(__file__).resolve().parent
    / "evaluation"
    / "sprint4"
)


# ---------------------------------------------------------------------
# Query-bank parsing
# ---------------------------------------------------------------------

def clean_cell(value: str) -> str:
    """Remove surrounding Markdown formatting and quotation marks."""

    value = value.strip()

    while len(value) >= 4 and (
        (value.startswith("**") and value.endswith("**"))
        or (value.startswith("__") and value.endswith("__"))
    ):
        value = value[2:-2].strip()

    while len(value) >= 2 and (
        (value.startswith("*") and value.endswith("*"))
        or (value.startswith("_") and value.endswith("_"))
    ):
        value = value[1:-1].strip()

    while len(value) >= 2 and (
        value.startswith("`") and value.endswith("`")
    ):
        value = value[1:-1].strip()

    while len(value) >= 2 and (
        (value.startswith('"') and value.endswith('"'))
        or (value.startswith("'") and value.endswith("'"))
    ):
        value = value[1:-1].strip()

    return value.strip()


def normalize_header(value: str) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        "_",
        clean_cell(value).lower(),
    ).strip("_")


def find_column(headers: list[str], field: str):
    """Find a query-bank column using exact and descriptive aliases."""

    aliases = {
        "query_id": {
            "id",
            "query_id",
            "query_number",
            "query_no",
            "query_identifier",
        },
        "query_text": {
            "query",
            "query_text",
            "query_string",
            "search_query",
            "natural_language_query",
            "query_description",
            "user_query",
        },
        "equipment_class_id": {
            "equipment_class_id",
            "equipment_class",
            "class_id",
            "class",
        },
        "subsystem_name": {
            "subsystem_name",
            "subsystem",
            "subsystem_assembly",
            "subsystem_filter",
        },
        "split": {
            "split",
            "dataset_split",
            "dev_test",
            "set",
        },
    }

    for index, header in enumerate(headers):
        if header in aliases[field]:
            return index

    for index, header in enumerate(headers):

        if field == "query_id":
            if (
                "query_id" in header
                or "query_identifier" in header
                or header in {"query_number", "query_no"}
            ):
                return index

        elif field == "query_text":
            if "query" in header and any(
                term in header
                for term in (
                    "text",
                    "natural",
                    "search",
                    "description",
                    "string",
                )
            ):
                return index

        elif field == "equipment_class_id":
            if (
                "equipment_class" in header
                or header.startswith("class_")
            ):
                return index

        elif field == "subsystem_name":
            if "subsystem" in header:
                return index

        elif field == "split":
            if "split" in header or header == "dataset":
                return index

    return None


def read_query_bank(path: Path) -> list[dict[str, Any]]:
    """Read query records from WS-10.3 Markdown tables."""

    if not path.exists():
        raise FileNotFoundError(f"Query bank not found: {path}")

    lines = path.read_text(encoding="utf-8").splitlines()

    queries = []
    positions = None

    for raw_line in lines:
        line = raw_line.strip()

        if not line.startswith("|"):
            positions = None
            continue

        cells = [
            clean_cell(cell)
            for cell in line.strip("|").split("|")
        ]

        if not cells:
            continue

        if all(
            re.fullmatch(r":?-{3,}:?", cell.replace(" ", ""))
            for cell in cells
        ):
            continue

        normalized = [
            normalize_header(cell)
            for cell in cells
        ]

        if positions is None:
            detected = {
                field: find_column(normalized, field)
                for field in (
                    "query_id",
                    "query_text",
                    "equipment_class_id",
                    "subsystem_name",
                    "split",
                )
            }

            required = (
                "query_id",
                "query_text",
                "equipment_class_id",
            )

            if all(
                detected[field] is not None
                for field in required
            ):
                positions = detected

            continue

        required_indices = [
            positions["query_id"],
            positions["query_text"],
            positions["equipment_class_id"],
        ]

        if any(index >= len(cells) for index in required_indices):
            continue

        query_id = clean_cell(cells[positions["query_id"]])
        query_text = clean_cell(cells[positions["query_text"]])
        class_id = clean_cell(
            cells[positions["equipment_class_id"]]
        )

        if not query_id or not query_text or not class_id:
            continue

        if normalize_header(query_id) in {
            "id",
            "query_id",
            "query_number",
            "query_no",
        }:
            continue

        subsystem_name = None
        split = "UNSPECIFIED"

        subsystem_index = positions["subsystem_name"]

        if (
            subsystem_index is not None
            and subsystem_index < len(cells)
        ):
            subsystem_name = clean_cell(cells[subsystem_index])

        split_index = positions["split"]

        if split_index is not None and split_index < len(cells):
            split = clean_cell(cells[split_index]) or "UNSPECIFIED"

        if subsystem_name and subsystem_name.lower() in {
            "null",
            "none",
            "n/a",
            "-",
            "not applicable",
        }:
            subsystem_name = None

        queries.append({
            "query_id": query_id,
            "query_text": query_text,
            "equipment_class_id": class_id,
            "subsystem_name": subsystem_name,
            "split": split,
        })

    if not queries:
        raise ValueError(
            "No query records parsed from WS-10.3. "
            "The table headers or layout need inspection."
        )

    query_ids = [query["query_id"] for query in queries]

    if len(query_ids) != len(set(query_ids)):
        raise ValueError("Duplicate query IDs found in WS-10.3.")

    return queries


# ---------------------------------------------------------------------
# Subsystem resolution
# ---------------------------------------------------------------------

def resolve_subsystem_id(
    conn,
    class_id: str,
    subsystem_name: str,
) -> int:
    """Resolve the generated BIGINT ID using canonical reference tables."""

    row = conn.execute(
        """
        SELECT s.subsystem_id
        FROM subsystem s
        JOIN class_subsystem cs
          ON cs.subsystem_id = s.subsystem_id
        WHERE cs.equipment_class_id = %(class_id)s
          AND s.subsystem_name = %(subsystem_name)s
        """,
        {
            "class_id": class_id,
            "subsystem_name": subsystem_name,
        },
    ).fetchone()

    if row is None:
        raise ValueError(
            f"Unresolved subsystem: {class_id} / {subsystem_name}"
        )

    return int(row[0])


# ---------------------------------------------------------------------
# Result serialization
# ---------------------------------------------------------------------

def value_of(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)

    return getattr(obj, key, default)


def serialize_result(
    item,
    score_type: str,
) -> dict[str, Any]:
    """Preserve case identifiers and each arm's native score."""

    case_id = value_of(item, "case_id")

    if case_id is None:
        raise ValueError(
            "Retrieval result does not contain case_id."
        )

    return {
        "case_id": str(case_id),
        "case_reference": value_of(item, "case_reference"),
        "score": value_of(item, "similarity"),
        "score_type": score_type,
    }


def get_hybrid_results(response):
    results = value_of(response, "results", [])
    return results or []


# ---------------------------------------------------------------------
# Retrieval execution
# ---------------------------------------------------------------------

def run(
    output_dir: Path,
    query_bank: Path,
) -> Path:

    queries = read_query_bank(query_bank)

    server_settings = load_server_settings()
    embedding_settings = load_embedding_settings()

    service = EmbeddingService(embedding_settings)

    db_settings = server_settings.db
    organization_id = str(db_settings.org_id)

    hybrid_rows = []
    fts_rows = []
    unresolved = []
    execution_errors = []

    with tenant_connection(
        db_settings,
        org_id=db_settings.org_id,
    ) as conn:

        repo = PostgresRepository(
            conn,
            db_settings.org_id,
        )

        for query in queries:

            query_id = query["query_id"]
            query_text = query["query_text"]
            class_id = query["equipment_class_id"]
            subsystem_name = query["subsystem_name"]

            try:
                subsystem_id = (
                    resolve_subsystem_id(
                        conn,
                        class_id,
                        subsystem_name,
                    )
                    if subsystem_name
                    else None
                )

            except ValueError as exc:
                unresolved.append({
                    "query_id": query_id,
                    "reason": str(exc),
                })
                continue

            common_filters = {
                "equipment_class_id": class_id,
                "subsystem_id": subsystem_id,
                "subsystem_name": subsystem_name,
                "equipment_model_id": None,
            }

            # ---------------------------------------------------------
            # Hybrid retrieval
            # ---------------------------------------------------------

            try:
                hybrid_response = search_similar_cases(
                    repo,
                    service,
                    query_text,
                    equipment_class_id=class_id,
                    subsystem_id=subsystem_id,
                    include_demo=False,
                    limit=3,
                )

                hybrid_results = get_hybrid_results(
                    hybrid_response
                )

                hybrid_rows.append({
                    "query_id": query_id,
                    "query_text": query_text,
                    "organization_id": organization_id,
                    "filters": common_filters,
                    "split": query["split"],
                    "results": [
                        serialize_result(
                            item,
                            "vector_similarity",
                        )
                        for item in hybrid_results[:3]
                    ],
                })

            except Exception as exc:
                execution_errors.append({
                    "query_id": query_id,
                    "arm": "hybrid",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })

            # ---------------------------------------------------------
            # PostgreSQL FTS retrieval
            # ---------------------------------------------------------

            try:
                fts_results = repo.search_keyword_fts(
                    query_text,
                    include_demo=False,
                    limit=3,
                    equipment_class_id=class_id,
                    subsystem_id=subsystem_id,
                )

                fts_rows.append({
                    "query_id": query_id,
                    "query_text": query_text,
                    "organization_id": organization_id,
                    "filters": common_filters,
                    "split": query["split"],
                    "results": [
                        serialize_result(
                            item,
                            "fts_rank",
                        )
                        for item in fts_results[:3]
                    ],
                })

            except Exception as exc:
                execution_errors.append({
                    "query_id": query_id,
                    "arm": "fts",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })

    # -----------------------------------------------------------------
    # Save results
    # -----------------------------------------------------------------

    output_dir.mkdir(parents=True, exist_ok=True)

    hybrid_ids = {
        row["query_id"]
        for row in hybrid_rows
    }

    fts_ids = {
        row["query_id"]
        for row in fts_rows
    }

    output = {
        "document": "Sprint 4 Hybrid vs FTS Retrieval Results",
        "status": "PROVISIONAL_QUERY_BANK_NOT_FROZEN",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "query_bank": str(query_bank),
        "organization_id": organization_id,
        "query_count": len(queries),
        "hybrid_completed": len(hybrid_rows),
        "fts_completed": len(fts_rows),
        "paired_completed": len(hybrid_ids.intersection(fts_ids)),
        "unresolved_queries": unresolved,
        "execution_errors": execution_errors,
        "ev03_parity_verified": False,
        "ev03_note": (
            "Full eligible candidate universes have not been collected. "
            "Top-3 outputs alone do not establish EV-03 candidate parity."
        ),
        "hybrid": hybrid_rows,
        "fts": fts_rows,
        "metrics_status": (
            "NOT_CALCULATED: approved WS-10.4 relevance labels "
            "are required."
        ),
    }

    output_file = output_dir / "sprint4_retrieval_results.json"

    output_file.write_text(
        json.dumps(
            output,
            indent=2,
            ensure_ascii=False,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    print("\nSprint 4 retrieval run")
    print("----------------------")
    print(f"Queries in bank: {len(queries)}")
    print(f"Hybrid completed: {len(hybrid_rows)}")
    print(f"FTS completed: {len(fts_rows)}")
    print(f"Paired completed: {output['paired_completed']}")
    print(f"Unresolved queries: {len(unresolved)}")
    print(f"Execution errors: {len(execution_errors)}")
    print("EV-03 parity verified: False")
    print(f"Saved: {output_file}")

    return output_file


# ---------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description=(
            "Run provisional Sprint 4 Hybrid vs PostgreSQL FTS retrieval."
        )
    )

    parser.add_argument(
        "--query-bank",
        type=Path,
        default=DEFAULT_QUERY_BANK,
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT,
    )

    args = parser.parse_args()

    run(
        args.output_dir,
        args.query_bank,
    )


if __name__ == "__main__":
    main()
