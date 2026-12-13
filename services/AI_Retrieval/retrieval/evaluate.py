"""Evaluation runner (M08).

  python -m retrieval.evaluate --validate-only          # offline: checks the dataset, runs no model
  python -m retrieval.evaluate --include-demo           # REAL run: needs database + embedding model

If the model or database is unavailable the runner writes a report marked NOT RUN. It never
prints made-up numbers. Results are written to retrieval/evaluation/reports/.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import eligibility
from .embedder import to_pgvector_literal
from .errors import RetrievalError
from .metrics import hit_at_k, mean, recall_at_k, reciprocal_rank
from .ranking import rank_eligible_candidates
from .search import search_similar_cases

ROOT = Path(__file__).resolve().parent.parent
DATASET_PATH = ROOT / "retrieval" / "evaluation" / "m08_eval_dataset.json"
REPORT_DIR = ROOT / "retrieval" / "evaluation" / "reports"
_LOCAL_SEED_SQL = ROOT / "database" / "Operational_Sense_Step4_5_Import_Operational_Cases.sql"
_MONO_SEED_SQL = ROOT.parent.parent / "database" / "scripts" / "Operational_Sense_Step4_5_Import_Operational_Cases.sql"
SEED_CASES_SQL = _LOCAL_SEED_SQL if _LOCAL_SEED_SQL.is_file() else _MONO_SEED_SQL


def load_dataset(path: Path = DATASET_PATH) -> dict:
    p = Path(path)
    if p.suffix.lower() == ".csv":
        queries = []
        with p.open(encoding="utf-8", newline="") as fh:
            for idx, row in enumerate(csv.DictReader(fh), start=1):
                qid = (row.get("id") or row.get("query_id") or f"Q-{idx:03d}").strip()
                qtext = (row.get("query") or row.get("query_text") or "").strip()
                raw_exp = (row.get("expected_case_ids") or row.get("expected_case_references") or "").strip()
                expected = [x.strip() for x in re.split(r"[;,|]", raw_exp) if x.strip()] if raw_exp else []
                filters = {}
                eq_cls = (row.get("equipment_class_id") or "").strip()
                if eq_cls:
                    filters["equipment_class_id"] = eq_cls
                sub_raw = (row.get("subsystem_id") or "").strip()
                if sub_raw.isdigit():
                    filters["subsystem_id"] = int(sub_raw)
                queries.append({
                    "id": qid,
                    "category": (row.get("category") or row.get("trap_type") or "benchmark").strip(),
                    "query": qtext,
                    "expected_case_ids": expected,
                    "filters": filters,
                    **({"trap_type": row["trap_type"].strip()} if row.get("trap_type", "").strip() else {}),
                })
        return {"queries": queries}
    return json.loads(p.read_text(encoding="utf-8"))


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def known_seed_references(sql_path: Path = SEED_CASES_SQL) -> set[str]:
    text = Path(sql_path).read_text(encoding="utf-8")
    return set(re.findall(r"\(\s*'(CASE-[A-Z]+-\d{3})'", text))


ALLOWED_FILTER_KEYS = {"equipment_class_id"}   # the only filter run_evaluation actually applies


def validate_dataset(dataset: dict, known_refs: set[str], cases: list | None = None,
                     valid_classes: set | None = None) -> list[str]:
    """Return a list of problems (empty = fine).

    With `cases` (canonical case records) and `valid_classes` the check also covers: filter keys the runner
    understands, valid equipment classes, expected cases belonging to the filtered class, duplicate expected IDs.
    This validates the DATASET only; it says nothing about retrieval quality."""
    problems, seen = [], set()
    by_ref = {c["case_reference"]: c for c in (cases or [])}
    for item in dataset.get("queries", []):
        qid = item.get("id", "?")
        if qid in seen:
            problems.append(f"{qid}: duplicate id")
        seen.add(qid)
        if not str(item.get("query", "")).strip():
            problems.append(f"{qid}: empty query")
        exp = item.get("expected_case_ids", [])
        if len(exp) != len(set(exp)):
            problems.append(f"{qid}: duplicate expected case ids")
        for ref in exp:
            if ref not in known_refs:
                problems.append(f"{qid}: expected case {ref} is not in the seed data")
            elif cases is not None and ref not in by_ref:
                problems.append(f"{qid}: expected case {ref} is not in the canonical dataset")
        filters = item.get("filters", {}) or {}
        for key in filters:
            if key not in ALLOWED_FILTER_KEYS:
                problems.append(f"{qid}: unsupported filter '{key}' (it would be silently ignored)")
        cls = filters.get("equipment_class_id")
        if cls is not None:
            if valid_classes is not None and cls not in valid_classes:
                problems.append(f"{qid}: unknown equipment class {cls}")
            for ref in exp:
                if ref in by_ref and by_ref[ref]["equipment_class_id"] != cls:
                    problems.append(f"{qid}: expected case {ref} is {by_ref[ref]['equipment_class_id']} but the filter is {cls}")
    return problems


def run_evaluation(repo, service, dataset: dict, *, include_demo: bool) -> dict:
    """Run every dataset query. Returns per-query rows and aggregate metrics."""
    rows = []
    for item in dataset["queries"]:
        expected = item.get("expected_case_ids", [])
        response = search_similar_cases(
            repo, service, item["query"], include_demo=include_demo,
            equipment_class_id=item.get("filters", {}).get("equipment_class_id"))
        ranked = [r.case_reference for r in response.results]
        rows.append({
            "id": item["id"], "category": item["category"], "expected": expected,
            "top3": ranked, "similarities": [r.similarity for r in response.results],
            "hit_at_3": hit_at_k(ranked, expected), "recall_at_3": recall_at_k(ranked, expected),
            "reciprocal_rank": reciprocal_rank(ranked, expected),
        })
    scored = [r for r in rows if r["expected"]]
    by_cat = {}
    for cat in sorted({r["category"] for r in scored}):
        sub = [r for r in scored if r["category"] == cat]
        by_cat[cat] = {"n": len(sub), "recall_at_3": mean([r["recall_at_3"] for r in sub]),
                       "mrr": mean([r["reciprocal_rank"] for r in sub])}
    return {"rows": rows, "n_scored": len(scored),
            "overall": {"hit_at_3": mean([1.0 if r["hit_at_3"] else 0.0 for r in scored]),
                        "recall_at_3": mean([r["recall_at_3"] for r in scored]),
                        "mrr": mean([r["reciprocal_rank"] for r in scored])},
            "by_category": by_cat}


def _fmt(x):
    return "n/a" if x is None else f"{x:.3f}"


def relative_lift_pct(hybrid: Optional[float], keyword: Optional[float]) -> Optional[float]:
    if hybrid is None or keyword is None or keyword <= 0.0:
        return None
    return ((hybrid - keyword) / keyword) * 100.0


def run_keyword_comparison(repo, service, dataset: dict, *, include_demo: bool = False) -> dict:
    """Compare Operational Sense Hybrid (ISO 14224 + pgvector) against PostgreSQL idx_case_fts keyword baseline."""
    rows = []
    cross_total = cross_leaks = 0
    quarantine_total = quarantine_leaks = 0
    rls_total = rls_leaks = 0
    no_ev_total = no_ev_pass = 0

    for item in dataset.get("queries", []):
        expected = item.get("expected_case_ids", [])
        filters = item.get("filters", {}) or {}
        eq_cls = filters.get("equipment_class_id")
        sub_id = filters.get("subsystem_id")
        trap = str(item.get("trap_type") or item.get("category") or "").lower()

        # Hybrid top-3 + top-5 (via repository search respecting exact eligibility & ranking)
        hybrid_top3_resp = search_similar_cases(
            repo,
            service,
            item["query"],
            include_demo=include_demo,
            equipment_class_id=eq_cls,
            subsystem_id=sub_id,
            limit=3,
        )
        hybrid_top3 = [r.case_reference for r in hybrid_top3_resp.results]

        q_vec = service.embed_query(item["query"])
        raw_h5 = repo.search(
            to_pgvector_literal(q_vec),
            include_demo=include_demo,
            limit=5,
            equipment_class_id=eq_cls,
            subsystem_id=sub_id,
            embedding_model=service.model_name,
        )
        raw_h5 = [
            r for r in raw_h5
            if eligibility.evidence_level(r.get("case_status"), r.get("retrieval_eligibility"), include_demo=include_demo) is not None
        ]
        hybrid_top5 = [r["case_reference"] for r in rank_eligible_candidates(raw_h5)[:5]]

        # Keyword baseline via PostgreSQL idx_case_fts
        raw_kw = repo.search_keyword_fts(
            item["query"],
            include_demo=include_demo,
            limit=5,
            equipment_class_id=eq_cls,
            subsystem_id=sub_id,
        )
        raw_kw = [
            r for r in raw_kw
            if eligibility.evidence_level(r.get("case_status"), r.get("retrieval_eligibility"), include_demo=include_demo) is not None
        ]
        kw_top5 = [r["case_reference"] for r in raw_kw[:5]]
        kw_top3 = kw_top5[:3]

        # Track adversarial traps when labeled
        if "cross" in trap and eq_cls:
            cross_total += 1
            if any(r.equipment_class_id != eq_cls for r in hybrid_top3_resp.results):
                cross_leaks += 1
        if "quarantine" in trap and not include_demo:
            quarantine_total += 1
            if any(r.case_status != "VERIFIED" or r.retrieval_eligibility != "eligible" for r in hybrid_top3_resp.results):
                quarantine_leaks += 1
        if "rls" in trap:
            rls_total += 1
            target_org = getattr(repo, "organization_id", None)
            if target_org and any(
                raw_row.get("organization_id") and raw_row.get("organization_id") != target_org
                for raw_row in raw_h5[:3]
            ):
                rls_leaks += 1
        if "no_evidence" in trap or "irrelevant" in trap:
            no_ev_total += 1
            if not expected:
                if len(hybrid_top3) == 0 or all(r.similarity < 0.5 for r in hybrid_top3_resp.results):
                    no_ev_pass += 1

        rows.append({
            "id": item["id"],
            "category": item.get("category", "benchmark"),
            "expected": expected,
            "hybrid_top3": hybrid_top3,
            "keyword_top3": kw_top3,
            "hybrid_mrr": reciprocal_rank(hybrid_top3, expected),
            "keyword_mrr": reciprocal_rank(kw_top3, expected),
            "hybrid_recall_3": recall_at_k(hybrid_top3, expected, k=3),
            "keyword_recall_3": recall_at_k(kw_top3, expected, k=3),
            "hybrid_recall_5": recall_at_k(hybrid_top5, expected, k=5),
            "keyword_recall_5": recall_at_k(kw_top5, expected, k=5),
        })

    scored = [r for r in rows if r["expected"]]
    h_mrr = mean([r["hybrid_mrr"] for r in scored])
    k_mrr = mean([r["keyword_mrr"] for r in scored])
    h_r3 = mean([r["hybrid_recall_3"] for r in scored])
    k_r3 = mean([r["keyword_recall_3"] for r in scored])
    h_r5 = mean([r["hybrid_recall_5"] for r in scored])
    k_r5 = mean([r["keyword_recall_5"] for r in scored])

    mrr_lift = relative_lift_pct(h_mrr, k_mrr)
    r3_lift = relative_lift_pct(h_r3, k_r3)
    r5_lift = relative_lift_pct(h_r5, k_r5)

    return {
        "n_queries": len(rows),
        "n_scored": len(scored),
        "hybrid": {"mrr": h_mrr, "recall_at_3": h_r3, "recall_at_5": h_r5},
        "keyword_baseline": {"mrr": k_mrr, "recall_at_3": k_r3, "recall_at_5": k_r5},
        "lift_pct": {
            "mrr": mrr_lift,
            "recall_at_3": r3_lift,
            "recall_at_5": r5_lift,
            "meets_35pct_target": bool(
                (mrr_lift is not None and mrr_lift > 35.0)
                and (r3_lift is not None and r3_lift > 35.0)
            ),
        },
        "traps": {
            "cross_asset_leakage_rate": (cross_leaks / cross_total) if cross_total else None,
            "rls_tenant_leakage_rate": (rls_leaks / rls_total) if rls_total else None,
            "quarantine_leakage_rate": (quarantine_leaks / quarantine_total) if quarantine_total else None,
            "no_evidence_groundedness_rate": (no_ev_pass / no_ev_total) if no_ev_total else None,
        },
        "rows": rows,
    }


def render_comparison_report(status: str, *, dataset_label: str, dataset_sha: str, reason: str = "",
                             model: str = "", include_demo: bool = False, comparison: dict | None = None) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = [
        "# Sprint 4 Hybrid vs. Keyword Benchmark Report\n",
        f"**STATUS: {status}**  ",
        f"Generated: {now}  ",
        f"Dataset: `{dataset_label}` (sha256 `{dataset_sha}`)  ",
        f"Embedding model: `{model or 'not loaded'}`  ",
        f"Demo cases included: {include_demo}\n",
    ]
    if status != "COMPLETED" or comparison is None:
        out += [
            f"This benchmark was **NOT RUN**. Reason: {reason}",
            "",
            "No metrics or lift percentages are reported because no live execution completed.\n",
        ]
        return "\n".join(out)

    h = comparison["hybrid"]
    k = comparison["keyword_baseline"]
    lift = comparison["lift_pct"]
    traps = comparison["traps"]

    def _pct(v):
        return "n/a" if v is None else f"{v:+.1f}%"

    out += [
        "## Headline Metrics (Hybrid vs. PostgreSQL `idx_case_fts` Keyword Baseline)",
        "",
        "| Metric | Keyword Baseline | Hybrid (ISO 14224 + pgvector) | Relative Lift |",
        "|---|---|---|---|",
        f"| MRR | {_fmt(k['mrr'])} | {_fmt(h['mrr'])} | {_pct(lift['mrr'])} |",
        f"| Recall@3 | {_fmt(k['recall_at_3'])} | {_fmt(h['recall_at_3'])} | {_pct(lift['recall_at_3'])} |",
        f"| Recall@5 | {_fmt(k['recall_at_5'])} | {_fmt(h['recall_at_5'])} | {_pct(lift['recall_at_5'])} |",
        "",
        f"- Scored queries: {comparison['n_scored']} / {comparison['n_queries']}",
        f"- Meets >35% MRR & Recall@3 lift target: {lift['meets_35pct_target']}",
        "",
        "## Adversarial Safety Checks",
        "",
        f"- Cross-asset leakage rate: {_fmt(traps['cross_asset_leakage_rate'])}",
        f"- RLS tenant leakage rate: {_fmt(traps['rls_tenant_leakage_rate'])}",
        f"- Quarantine leakage rate: {_fmt(traps['quarantine_leakage_rate'])}",
        f"- No-evidence groundedness rate: {_fmt(traps['no_evidence_groundedness_rate'])}",
        "",
    ]
    return "\n".join(out)


def render_report(status: str, *, dataset_sha: str, reason: str = "", model: str = "",
                  include_demo: bool = False, result: dict | None = None) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = [f"# M08 Evaluation Report\n", f"**STATUS: {status}**  ", f"Generated: {now}  ",
           f"Dataset: `retrieval/evaluation/m08_eval_dataset.json` (sha256 `{dataset_sha}`)  ",
           f"Embedding model: `{model or 'not loaded'}`  ", f"Demo cases included: {include_demo}\n"]
    if status != "COMPLETED":
        out += [f"This evaluation was **NOT RUN**. Reason: {reason}", "",
                "No metrics or retrieved cases are reported because none were produced.\n"]
        return "\n".join(out)
    o = result["overall"]
    out += ["Expected IDs are an engineering reading of synthetic cases, not expert-validated ground truth. "
            "Cases are unreviewed demo data; this measures retrieval behaviour only.\n",
            "## Overall (queries with expected IDs)", "",
            f"- Scored queries: {result['n_scored']}", f"- Hit@3: {_fmt(o['hit_at_3'])}",
            f"- Recall@3: {_fmt(o['recall_at_3'])}", f"- MRR: {_fmt(o['mrr'])}", "",
            "## By category", "", "| Category | n | Recall@3 | MRR |", "|---|---|---|---|"]
    for cat, m in result["by_category"].items():
        out.append(f"| {cat} | {m['n']} | {_fmt(m['recall_at_3'])} | {_fmt(m['mrr'])} |")
    out += ["", "## Per query", "", "| ID | Category | Expected | Actual top 3 (similarity) | Hit@3 |", "|---|---|---|---|---|"]
    for r in result["rows"]:
        top = ", ".join(f"{c} ({s:.3f})" for c, s in zip(r["top3"], r["similarities"])) or "(none)"
        hit = "n/a" if r["hit_at_3"] is None else ("PASS" if r["hit_at_3"] else "FAIL")
        out.append(f"| {r['id']} | {r['category']} | {', '.join(r['expected']) or '-'} | {top} | {hit} |")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--validate-only", action="store_true", help="check the dataset offline; no model, no database")
    p.add_argument("--include-demo", action="store_true", help="needed while all cases are DRAFT/demo-only")
    p.add_argument("--compare-keyword", action="store_true", help="compare Hybrid retrieval against idx_case_fts keyword baseline")
    p.add_argument("--dataset", type=Path, default=DATASET_PATH, help="path to JSON or CSV evaluation dataset")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    dataset_path = Path(args.dataset)
    dataset = load_dataset(dataset_path)
    sha = sha256_of(dataset_path)

    if dataset_path.resolve() == DATASET_PATH.resolve():
        cases = json.loads((ROOT / "synthetic_dataset" / "synthetic_cases.json").read_text(encoding="utf-8"))["cases"]
        problems = validate_dataset(dataset, known_seed_references(), cases, {c["equipment_class_id"] for c in cases})
        if problems:
            print("Dataset problems:\n  " + "\n  ".join(problems)); return 1
    print(f"Dataset OK: {len(dataset['queries'])} queries (sha256 {sha[:12]}...)  [dataset VALIDATION only; not a benchmark result]")
    if args.validate_only:
        return 0

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if args.compare_keyword:
        report_path = REPORT_DIR / "sprint4_keyword_comparison_report.md"
        try:
            from .config import load_server_settings
            from .db import tenant_connection
            from .embedder import EmbeddingService
            from .embedding_config import load_embedding_settings
            from .repository import PostgresRepository
            srv_settings, emb_settings = load_server_settings(), load_embedding_settings()
            service = EmbeddingService(emb_settings)
            org_id = srv_settings.db.org_id or None
            with tenant_connection(srv_settings.db, org_id=org_id) as conn:
                comparison = run_keyword_comparison(
                    PostgresRepository(conn, srv_settings.db.org_id),
                    service,
                    dataset,
                    include_demo=args.include_demo,
                )
        except (RetrievalError, RuntimeError, ImportError, ValueError) as exc:
            reason = (f"a required Python package is missing ({exc}); run pip install -r requirements.txt"
                      if isinstance(exc, ImportError) else str(exc))
            report_path.write_text(
                render_comparison_report("NOT RUN", dataset_label=str(dataset_path), dataset_sha=sha,
                                         reason=reason, include_demo=args.include_demo),
                encoding="utf-8",
            )
            print("NOT RUN:", reason); print("Report written:", report_path); return 2

        report_path.write_text(
            render_comparison_report("COMPLETED", dataset_label=str(dataset_path), dataset_sha=sha,
                                     model=service.model_name, include_demo=args.include_demo, comparison=comparison),
            encoding="utf-8",
        )
        (REPORT_DIR / "sprint4_keyword_comparison_results.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")
        print("Report written:", report_path)
        return 0

    report_path = REPORT_DIR / "M08_evaluation_report.md"
    try:  # heavy imports only for a real run
        from .config import load_settings
        from .db import tenant_connection
        from .embedder import EmbeddingService
        from .embedding_config import load_embedding_settings
        from .repository import PostgresRepository
        db_settings, emb_settings = load_settings(), load_embedding_settings()
        service = EmbeddingService(emb_settings)
        with tenant_connection(db_settings) as conn:
            result = run_evaluation(PostgresRepository(conn, db_settings.org_id), service, dataset,
                                    include_demo=args.include_demo)
    except (RetrievalError, RuntimeError, ImportError, ValueError) as exc:
        reason = (f"a required Python package is missing ({exc}); run pip install -r requirements.txt"
                  if isinstance(exc, ImportError) else str(exc))
        report_path.write_text(render_report("NOT RUN", dataset_sha=sha, reason=reason,
                                             include_demo=args.include_demo), encoding="utf-8")
        print("NOT RUN:", reason); print("Report written:", report_path); return 2

    report_path.write_text(render_report("COMPLETED", dataset_sha=sha, model=service.model_name,
                                         include_demo=args.include_demo, result=result), encoding="utf-8")
    (REPORT_DIR / "M08_evaluation_results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print("Report written:", report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
