"""Runnable A4 synthetic retrieval & demo-query demonstration (OFFLINE / MOCK ONLY).

Run from ``services/AI_Retrieval``:
    python -m tests.fixtures.a4.run_a4_demo
    python -m tests.fixtures.a4.run_a4_demo --json

WHAT THIS DEMONSTRATES:
  1. Controlled strict-retrieval cardinality scenarios (0, 1, 2, 3, 5 eligible),
     deterministic case_reference tie-breaking, and exclusion scenarios using
     ``tests/fixtures/a4/a4_strict_fixtures.json`` (mock vectors, in-memory).
  2. Equipment demo queries from ``tests/fixtures/a4/a4_demo_queries.json``
     across EQ-PUMP, EQ-MOTOR, and EQ-COMP against ``synthetic_dataset/synthetic_cases.json``
     (read-only), showing both strict mode (0 results because all 50 corpus
     cases are DRAFT) and demo mode (DEMO_UNVERIFIED with details withheld).

SAFETY: All records are SYNTHETIC / TEST-ONLY. Uses mock embeddings and
InMemoryRepository only. Never writes to production data or real databases.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from retrieval import eligibility
from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.ingest import run_ingestion
from retrieval.ranking import rank_eligible_candidates
from retrieval.search import TOP_K, search_similar_cases
from tests.common import ROOT
from tests.fakes import DIM, HashingBackend, InMemoryRepository, make_case, small_settings

_A4_DIR = Path(__file__).resolve().parent
DEFAULT_STRICT_FIXTURES = _A4_DIR / "a4_strict_fixtures.json"
DEFAULT_DEMO_QUERIES = _A4_DIR / "a4_demo_queries.json"
DEFAULT_SYNTHETIC_CORPUS = Path(ROOT) / "synthetic_dataset" / "synthetic_cases.json"


class FixtureDemoError(RuntimeError):
    """Raised when an A4 fixture or demo-query JSON file is missing or invalid."""


class _DeterministicAngleBackend:
    """Mock EmbeddingBackend mapping target_similarity s to [s, sqrt(1-s^2), 0, ...]."""

    is_mock = True

    def __init__(self, similarity_by_marker: dict[str, float], dim: int = DIM) -> None:
        self.dim = dim
        self.similarity_by_marker = dict(similarity_by_marker)

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            if text.startswith("query: "):
                vec[0] = 1.0
            else:
                sim = 0.1
                for marker, target in self.similarity_by_marker.items():
                    if marker in text:
                        sim = float(target)
                        break
                vec[0] = sim
                vec[1] = math.sqrt(max(0.0, 1.0 - sim * sim))
            out.append(vec)
        return out


def _load_required_json(path: Path, required_keys: tuple[str, ...], label: str) -> dict[str, Any]:
    if not path.is_file():
        raise FixtureDemoError(f"Missing {label} file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FixtureDemoError(f"Invalid JSON in {label} ({path}): {exc}") from None
    if not isinstance(data, dict):
        raise FixtureDemoError(f"{label} must be a JSON object: {path}")
    missing = [k for k in required_keys if k not in data]
    if missing:
        raise FixtureDemoError(f"{label} is missing required keys {missing}: {path}")
    return data


def _to_repo_case(spec: dict[str, Any]) -> dict[str, Any]:
    return make_case(
        spec["case_reference"],
        spec["symptom_text"],
        cls=spec["equipment_class_id"],
        status=spec["case_status"],
        elig=spec["retrieval_eligibility"],
        subsystem_id=spec.get("subsystem_id"),
        component=spec.get("component_name"),
        category=spec.get("symptom_category"),
        organization_id=spec["organization_id"],
        subsystem_source_label=spec.get("subsystem_source_label"),
        equipment_model_id=spec.get("equipment_model_id"),
        symptom_structured=spec.get("symptom_structured"),
        operating_status=spec.get("operating_status"),
        symptom_frequency=spec.get("symptom_frequency"),
        is_synthetic=spec.get("is_synthetic", True),
        deleted_at=spec.get("deleted_at"),
    )


def _count_eligible(repo: InMemoryRepository, cls_id: str, sub_id: int | None, model: str) -> int:
    count = 0
    for cid, h in repo.historical.items():
        if h["embedding"] is None:
            continue
        if h.get("embedding_model") not in (None, model):
            continue
        c = next(row for row in repo.cases if row["case_id"] == cid)
        if h["status"] != c["case_status"]:
            continue
        if not eligibility.evidence_level(c["case_status"], c["retrieval_eligibility"], include_demo=False):
            continue
        if c["equipment_class_id"] != cls_id:
            continue
        if sub_id is not None and c["subsystem_id"] != sub_id:
            continue
        count += 1
    return count


def run_demo(
    strict_path: Path = DEFAULT_STRICT_FIXTURES,
    demo_queries_path: Path = DEFAULT_DEMO_QUERIES,
    corpus_path: Path = DEFAULT_SYNTHETIC_CORPUS,
) -> dict[str, Any]:
    strict_data = _load_required_json(
        strict_path,
        ("query_text", "default_filters", "cardinality_pool", "tie_break_pool", "eligible_baseline", "exclusion_scenarios"),
        "A4 strict fixtures",
    )
    demo_data = _load_required_json(
        demo_queries_path,
        ("queries", "provisional_relevance_labels"),
        "A4 demo queries",
    )
    corpus_data = _load_required_json(corpus_path, ("cases",), "synthetic corpus")

    filters = strict_data["default_filters"]
    cls_id = filters["equipment_class_id"]
    sub_id = filters["subsystem_id"]
    query_text = strict_data["query_text"]

    # 1. Strict cardinality scenarios (0, 1, 2, 3, 5) + deterministic tie-break
    strict_scenarios: list[dict[str, Any]] = []
    pool = strict_data["cardinality_pool"]
    scenario_specs = [
        ("CARD-0 (Zero eligible)", pool[:0], query_text),
        ("CARD-1 (One eligible)", pool[:1], query_text),
        ("CARD-2 (Two eligible, no padding)", pool[:2], query_text),
        ("CARD-3 (Three eligible)", pool[:3], query_text),
        ("CARD-5 (Five eligible -> strict TOP_K=3)", pool[:5], query_text),
        ("TIE-BREAK (4 tied at 0.80 -> case_reference ASC)", strict_data["tie_break_pool"], query_text),
    ]

    for label, specs, q in scenario_specs:
        sim_map = {s["symptom_text"]: s["target_similarity"] for s in specs}
        cases = [_to_repo_case(s) for s in specs]
        svc = EmbeddingService(small_settings(), _DeterministicAngleBackend(sim_map))
        repo = InMemoryRepository(cases)
        run_ingestion(repo, svc, include_demo=False)
        eligible_count = _count_eligible(repo, cls_id, sub_id, svc.model_name)
        resp = search_similar_cases(
            repo, svc, q, equipment_class_id=cls_id, subsystem_id=sub_id, include_demo=False
        )
        # Verify A2 ranking helper consistency on the returned items
        ranked_dicts = rank_eligible_candidates(
            [{"case_id": r.case_id, "case_reference": r.case_reference, "similarity": r.similarity} for r in resp.results]
        )
        strict_scenarios.append({
            "scenario": label,
            "query_id": "A4-STRICT-QUERY",
            "query": q,
            "filters": {"equipment_class_id": cls_id, "subsystem_id": sub_id},
            "eligible_count": eligible_count,
            "status": resp.status,
            "synthetic": True,
            "results": [
                {
                    "rank": r.rank,
                    "case_reference": r.case_reference,
                    "similarity": r.similarity,
                    "evidence_level": r.evidence_level,
                    "is_synthetic": r.is_synthetic,
                }
                for r in resp.results
            ],
            "a2_rank_check": [x["case_reference"] for x in ranked_dicts],
        })

    # 2. Exclusion spot-checks (DRAFT, REVOKED, STALE-STATUS) with 0.96 ineligible vs 0.72/0.58 baseline
    exclusion_map = {s["scenario_id"]: s for s in strict_data["exclusion_scenarios"]}
    for ex_id in ("EX-01-DRAFT", "EX-03-REVOKED", "EX-08-STALE-STATUS"):
        sc = exclusion_map[ex_id]
        specs = list(strict_data["eligible_baseline"]) + [sc["case"]]
        sim_map = {s["symptom_text"]: s["target_similarity"] for s in specs}
        cases = [_to_repo_case(s) for s in specs]
        svc = EmbeddingService(small_settings(), _DeterministicAngleBackend(sim_map))
        repo = InMemoryRepository(cases)
        for row in cases:
            vec = svc.embed_documents([row["symptom_text"]])[0]
            repo.upsert_embedding(row, to_pgvector_literal(vec), {"model": svc.model_name})
        if sc.get("mutate_after_embed_status"):
            for c in repo.cases:
                if c["case_reference"] == sc["case"]["case_reference"]:
                    c["case_status"] = sc["mutate_after_embed_status"]
        eligible_count = _count_eligible(repo, cls_id, sub_id, svc.model_name)
        resp = search_similar_cases(
            repo, svc, query_text, equipment_class_id=cls_id, subsystem_id=sub_id, include_demo=False
        )
        strict_scenarios.append({
            "scenario": f"{ex_id} ({sc['case']['case_reference']} @ 0.96 excluded)",
            "query_id": "A4-STRICT-QUERY",
            "query": query_text,
            "filters": {"equipment_class_id": cls_id, "subsystem_id": sub_id},
            "eligible_count": eligible_count,
            "status": resp.status,
            "synthetic": True,
            "results": [
                {
                    "rank": r.rank,
                    "case_reference": r.case_reference,
                    "similarity": r.similarity,
                    "evidence_level": r.evidence_level,
                    "is_synthetic": r.is_synthetic,
                }
                for r in resp.results
            ],
        })

    # 3. Equipment demo queries from a4_demo_queries.json over read-only synthetic_cases.json
    corpus_rows = []
    for raw in corpus_data["cases"]:
        corpus_rows.append(
            make_case(
                raw["case_reference"],
                raw["symptom_text"],
                cls=raw["equipment_class_id"],
                status=raw["case_status"],
                elig=raw["retrieval_eligibility"],
                subsystem_id=None,
                component=raw.get("component_name"),
                category=raw.get("symptom_category"),
                subsystem_source_label=raw.get("subsystem_source_label"),
                symptom_structured=raw.get("symptom_structured"),
                operating_status=raw.get("operating_status"),
                symptom_frequency=raw.get("symptom_frequency"),
                is_synthetic=raw.get("is_synthetic", True),
            )
        )
    demo_svc = EmbeddingService(small_settings(), HashingBackend())
    demo_repo = InMemoryRepository(corpus_rows)
    run_ingestion(demo_repo, demo_svc, include_demo=True)

    demo_query_runs: list[dict[str, Any]] = []
    for q in demo_data["queries"]:
        q_cls = q["equipment_class_id"]
        strict_resp = search_similar_cases(
            demo_repo, demo_svc, q["query"], equipment_class_id=q_cls, include_demo=False
        )
        demo_resp = search_similar_cases(
            demo_repo, demo_svc, q["query"], equipment_class_id=q_cls, include_demo=True
        )
        demo_query_runs.append({
            "query_id": q["query_id"],
            "equipment_class_id": q_cls,
            "operating_condition": q.get("operating_condition"),
            "query": q["query"],
            "strict_eligible_count": 0,
            "strict_status": strict_resp.status,
            "demo_mode_status": demo_resp.status,
            "synthetic": True,
            "demo_results_unverified": [
                {
                    "rank": r.rank,
                    "case_reference": r.case_reference,
                    "mock_similarity": r.similarity,
                    "evidence_level": r.evidence_level,
                    "details_withheld": bool(r.details_withheld_reason),
                    "is_synthetic": r.is_synthetic,
                }
                for r in demo_resp.results
            ],
        })

    return {
        "notice": "SYNTHETIC / TEST-ONLY DEMO OUTPUT. Mock vectors and InMemoryRepository only; no production data or real DB used.",
        "top_k": TOP_K,
        "strict_scenarios": strict_scenarios,
        "demo_queries": demo_query_runs,
    }


def _print_human(report: dict[str, Any]) -> None:
    print("=" * 72)
    print("OPERATIONAL SENSE — A4 SYNTHETIC RETRIEVAL DEMO (TEST-ONLY / MOCK)")
    print(report["notice"])
    print("=" * 72)
    print("\n--- PART 1: CONTROLLED STRICT RETRIEVAL SCENARIOS (include_demo=False) ---")
    for sc in report["strict_scenarios"]:
        print(f"\n[{sc['scenario']}]  query_id={sc['query_id']}  eligible_candidates={sc['eligible_count']}  status={sc['status']}")
        if not sc["results"]:
            print("  -> (0 eligible candidates; no placeholder or padded results returned)")
        for r in sc["results"]:
            print(f"  #{r['rank']} {r['case_reference']}  similarity={r['similarity']:.4f}  [{r['evidence_level']} | SYNTHETIC={r['is_synthetic']}]")

    print("\n--- PART 2: A4 EQUIPMENT DEMO QUERIES (over synthetic_cases.json, read-only) ---")
    for dq in report["demo_queries"]:
        print(f"\n[{dq['query_id']}] class={dq['equipment_class_id']}  strict_eligible={dq['strict_eligible_count']} ({dq['strict_status']})  demo_status={dq['demo_mode_status']}")
        print(f"  query: {dq['query']}")
        for r in dq["demo_results_unverified"]:
            print(f"  #{r['rank']} {r['case_reference']}  MOCK-sim={r['mock_similarity']:.4f}  [{r['evidence_level']} | SYNTHETIC={r['is_synthetic']} | details_withheld={r['details_withheld']}]")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run reproducible A4 synthetic retrieval demo (offline mock).")
    parser.add_argument("--strict-fixtures", type=Path, default=DEFAULT_STRICT_FIXTURES)
    parser.add_argument("--demo-queries", type=Path, default=DEFAULT_DEMO_QUERIES)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_SYNTHETIC_CORPUS)
    parser.add_argument("--json", action="store_true", help="Print structured JSON output.")
    args = parser.parse_args(argv)

    try:
        report = run_demo(args.strict_fixtures, args.demo_queries, args.corpus)
    except FixtureDemoError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _print_human(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
