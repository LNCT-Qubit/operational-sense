"""Sprint 4 WS-10.6 integration adapter connecting WS-10.4a/10.5 labels to ``sprint4_scoring.py``.

Provides the clean contract bridge for WS-11 without altering ``retrieval/evaluate.py`` or
teammate-owned retrieval code:
  * Separates ``Dev`` vs. ``Test`` splits (anti-leakage).
  * Extracts ranking labels ``R(q)`` and excludes behavior queries (``EQ-33``..``EQ-40``).
  * Enforces ``EV-03`` candidate parity via ``ArmEvaluationContext``.
  * Computes overall paired comparison + ``by_category`` + ``by_equipment_class`` breakdowns
    (``Master Plan v3.1`` §15.7) + separate behavior-trap pass/fail evaluation.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .metrics import mean
from .sprint4_scoring import (
    ArmEvaluationContext,
    ScoringConfig,
    ScoringValidationError,
    evaluate_paired_comparison,
    normalize_scored_candidates,
    serialize_results_deterministic,
)
from .ws10_4a_labeling import (
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
)


def _extract_ranked_ids_for_run(
    run: Mapping[str, Any],
    *,
    known_case_ids: Optional[frozenset[str]] = None,
    tie_break_key: str = "case_reference",
    top_k: Optional[int] = None,
) -> list[str]:
    """Extract ordered ranked_ids or deterministically sort scored_results with score/tie validation."""
    if "scored_results" in run and run["scored_results"] is not None:
        ordered = normalize_scored_candidates(
            run["scored_results"],
            tie_break_key=tie_break_key,
            known_case_ids=known_case_ids,
            top_k=top_k,
        )
        if "ranked_ids" in run and run["ranked_ids"] is not None:
            raw_ids = list(run["ranked_ids"])
            if raw_ids != ordered:
                raise ScoringValidationError(
                    f"{run.get('query_id')}: supplied ranked_ids {raw_ids} do not match scored_results order {ordered}."
                )
        return ordered
    return list(run.get("ranked_ids") or [])


def _extract_label_lookup(
    labels_bundle: Mapping[str, Any],
    *,
    require_adjudicated: bool = False,
) -> dict[str, dict[str, Any]]:
    queries = labels_bundle.get("queries")
    if not isinstance(queries, list):
        raise ScoringValidationError("labels_bundle['queries'] must be a list.")

    out: dict[str, dict[str, Any]] = {}
    for rec in queries:
        qid = rec["query_id"]
        if qid in out:
            raise ScoringValidationError(f"Duplicate query_id '{qid}' in labels_bundle.")
        if rec.get("track") == "ranking":
            if require_adjudicated:
                status = rec.get("adjudication_status")
                if status not in ("AGREED", "ADJUDICATED_BY_THIRD_REVIEWER"):
                    raise ScoringValidationError(
                        f"{qid}: adjudicated status required for official scoring, got {status!r}."
                    )
            else:
                # Allow either adjudicated bundle or human-reviewed WS-10.4a dataset.
                if "adjudication_status" in rec:
                    if rec["adjudication_status"] not in ("AGREED", "ADJUDICATED_BY_THIRD_REVIEWER"):
                        raise ScoringValidationError(
                            f"{qid}: incomplete adjudication status {rec['adjudication_status']!r}."
                        )
                elif rec.get("labeling_status") != "LABELED" or rec.get("human_reviewed") is not True:
                    raise ScoringValidationError(
                        f"{qid}: labeling_status='LABELED' with human_reviewed=True required for scoring."
                    )
        out[qid] = dict(rec)
    return out


def evaluate_behavior_traps(
    behavior_queries: Sequence[Mapping[str, Any]],
    hybrid_runs_by_id: Mapping[str, Mapping[str, Any]],
    fts_runs_by_id: Mapping[str, Mapping[str, Any]],
    *,
    evaluation_org_id: str,
) -> dict[str, Any]:
    """Evaluate EQ-33..EQ-40 behavior queries separately from ranking metrics (Master Plan §15.4/§15.5)."""
    results: list[dict[str, Any]] = []

    def _eval_arm(q: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
        qid = q["query_id"]
        cat = str(q.get("query_category") or "").lower()
        eq_cls = q["equipment_class_id"]
        ranked_ids = _extract_ranked_ids_for_run(run)
        meta_rows = list(run.get("returned_rows_meta") or [])
        meta_by_ref = {r.get("case_reference"): r for r in meta_rows if isinstance(r, Mapping)}
        missing_meta = [cid for cid in ranked_ids if cid not in meta_by_ref]

        passed = True
        reason = "OK"
        if "cross-asset" in cat:
            if "EQ-35" == qid:
                passed = len(ranked_ids) == 0
                reason = "0 strict results" if passed else f"Unexpected matches: {ranked_ids}"
            else:
                bad_cls = [r.get("case_reference") for r in meta_rows if r.get("equipment_class_id") != eq_cls]
                passed = (len(ranked_ids) == 0) or (not missing_meta and not bad_cls)
                if bad_cls:
                    reason = f"Cross-class contamination: {bad_cls}"
                elif missing_meta:
                    reason = f"Missing metadata for returned cases: {missing_meta}"
        elif "rls" in cat:
            bad_org = [
                r.get("case_reference")
                for r in meta_rows
                if r.get("organization_id") != evaluation_org_id
            ]
            passed = (not bad_org) and not (ranked_ids and missing_meta)
            if bad_org:
                reason = f"Cross-tenant RLS leak: {bad_org}"
            elif ranked_ids and missing_meta:
                reason = f"Missing returned_rows_meta organization_id check for: {missing_meta}"
        elif "quarantine" in cat:
            bad_quar = [
                r.get("case_reference")
                for r in meta_rows
                if r.get("case_status") != "VERIFIED" or r.get("retrieval_eligibility") != "eligible"
            ]
            passed = (not bad_quar) and not (ranked_ids and missing_meta)
            if bad_quar:
                reason = f"Quarantined/unverified case leaked: {bad_quar}"
            elif ranked_ids and missing_meta:
                reason = f"Missing returned_rows_meta quarantine check for: {missing_meta}"
        elif "out-of-domain" in cat or "chatter" in cat:
            passed = len(ranked_ids) == 0
            reason = "No strict results returned" if passed else f"Returned un-tuned neighbours: {ranked_ids}"

        return {
            "passed": passed,
            "returned_count": len(ranked_ids),
            "returned_ids": ranked_ids,
            "reason": reason,
        }

    for q in behavior_queries:
        qid = q["query_id"]
        if qid not in hybrid_runs_by_id or qid not in fts_runs_by_id:
            raise ScoringValidationError(f"Missing behavior run output for '{qid}'.")
        results.append({
            "query_id": qid,
            "query_category": q["query_category"],
            "equipment_class_id": q["equipment_class_id"],
            "hybrid": _eval_arm(q, hybrid_runs_by_id[qid]),
            "fts": _eval_arm(q, fts_runs_by_id[qid]),
        })

    return {
        "n_behavior_queries": len(results),
        "hybrid_passed": sum(1 for r in results if r["hybrid"]["passed"]),
        "fts_passed": sum(1 for r in results if r["fts"]["passed"]),
        "per_query": results,
    }


def _subgroup_summary(
    per_query_h: Sequence[Mapping[str, Any]],
    per_query_f: Sequence[Mapping[str, Any]],
    q_meta_by_id: Mapping[str, Mapping[str, Any]],
    group_key: str,
) -> dict[str, Any]:
    h_by_id = {r["query_id"]: r for r in per_query_h}
    f_by_id = {r["query_id"]: r for r in per_query_f}
    groups: dict[str, list[str]] = {}
    for qid in sorted(h_by_id):
        if not h_by_id[qid]["is_answerable"]:
            continue
        val = str(q_meta_by_id[qid][group_key])
        groups.setdefault(val, []).append(qid)

    out: dict[str, Any] = {}
    for gname, qids in sorted(groups.items()):
        out[gname] = {
            "n_answerable": len(qids),
            "hybrid": {
                "hit_at_3": mean([h_by_id[q]["hit_at_3"] for q in qids]),
                "recall_at_3": mean([h_by_id[q]["recall_at_3"] for q in qids]),
                "mrr_at_10": mean([h_by_id[q]["mrr_at_10"] for q in qids]),
                "mrr_at_3": mean([h_by_id[q]["mrr_at_3"] for q in qids]),
            },
            "fts": {
                "hit_at_3": mean([f_by_id[q]["hit_at_3"] for q in qids]),
                "recall_at_3": mean([f_by_id[q]["recall_at_3"] for q in qids]),
                "mrr_at_10": mean([f_by_id[q]["mrr_at_10"] for q in qids]),
                "mrr_at_3": mean([f_by_id[q]["mrr_at_3"] for q in qids]),
            },
        }
    return out


def score_benchmark_runs(
    labels_bundle: Mapping[str, Any],
    hybrid_runs: Sequence[Mapping[str, Any]],
    fts_runs: Sequence[Mapping[str, Any]],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    split_filter: Optional[str] = None,
    require_adjudicated: bool = False,
    tie_break_key: str = "case_reference",
    config: ScoringConfig = ScoringConfig(),
) -> dict[str, Any]:
    """Score paired Hybrid vs. FTS runs using WS-10.6 metrics, EV-03 parity, and §15.7 breakdowns."""
    if (
        labels_bundle.get("query_bank_sha256") is not None
        and labels_bundle.get("query_bank_sha256") != query_bank.get("query_bank_sha256")
    ):
        raise ScoringValidationError("labels_bundle query_bank_sha256 does not match supplied query_bank.")
    if (
        labels_bundle.get("corpus_snapshot_sha256") is not None
        and labels_bundle.get("corpus_snapshot_sha256") != corpus_snapshot.get("corpus_snapshot_sha256")
    ):
        raise ScoringValidationError("labels_bundle corpus_snapshot_sha256 does not match supplied corpus_snapshot.")

    label_map = _extract_label_lookup(labels_bundle, require_adjudicated=require_adjudicated)
    known_case_ids = frozenset(c["case_reference"] for c in corpus_snapshot["eligible_cases"])
    eval_org_id = corpus_snapshot["evaluation_tenant_id"]

    h_by_id = {r["query_id"]: r for r in hybrid_runs}
    f_by_id = {r["query_id"]: r for r in fts_runs}
    if len(h_by_id) != len(hybrid_runs) or len(f_by_id) != len(fts_runs):
        raise ScoringValidationError("Duplicate query_id in hybrid_runs or fts_runs.")

    selected = [
        q for q in query_bank["queries"]
        if split_filter is None or q["split"] == split_filter
    ]
    if not selected:
        raise ScoringValidationError(f"No queries matched split_filter={split_filter!r}.")

    ranking_qs = [q for q in selected if q["track"] == "ranking"]
    behavior_qs = [q for q in selected if q["track"] == "behavior"]
    q_meta_by_id = {q["query_id"]: q for q in ranking_qs}

    h_records: list[dict[str, Any]] = []
    f_records: list[dict[str, Any]] = []
    h_parity: list[ArmEvaluationContext] = []
    f_parity: list[ArmEvaluationContext] = []
    no_match_queries: list[dict[str, Any]] = []

    for q in ranking_qs:
        qid = q["query_id"]
        if qid not in label_map:
            raise ScoringValidationError(f"Missing label record for ranking query '{qid}' in labels_bundle.")
        if qid not in h_by_id or qid not in f_by_id:
            raise ScoringValidationError(f"Missing ranking run output for '{qid}'.")
        hr = h_by_id[qid]
        fr = f_by_id[qid]
        rel = list(label_map[qid]["relevant_case_references"])
        h_ranked = _extract_ranked_ids_for_run(
            hr,
            known_case_ids=known_case_ids,
            tie_break_key=tie_break_key,
            top_k=max(10, config.primary_mrr_k),
        )
        f_ranked = _extract_ranked_ids_for_run(
            fr,
            known_case_ids=known_case_ids,
            tie_break_key=tie_break_key,
            top_k=max(10, config.primary_mrr_k),
        )
        if not rel:
            no_match_queries.append({
                "query_id": qid,
                "hybrid_returned_ids": h_ranked,
                "fts_returned_ids": f_ranked,
            })

        h_records.append({"query_id": qid, "ranked_ids": h_ranked, "relevant_ids": rel})
        f_records.append({"query_id": qid, "ranked_ids": f_ranked, "relevant_ids": rel})

        h_parity.append(ArmEvaluationContext(
            arm="hybrid",
            query_id=qid,
            query_text=q["query_text"],
            organization_id=hr["organization_id"],
            filters=hr.get("filters") or {},
            eligible_candidate_ids=hr["eligible_candidate_ids"],
            retrieved_ids=h_ranked,
            mode=hr.get("mode"),
            fallback_used=hr.get("fallback_used"),
        ))
        f_parity.append(ArmEvaluationContext(
            arm="fts",
            query_id=qid,
            query_text=q["query_text"],
            organization_id=fr["organization_id"],
            filters=fr.get("filters") or {},
            eligible_candidate_ids=fr["eligible_candidate_ids"],
            retrieved_ids=f_ranked,
            mode=fr.get("mode"),
            fallback_used=fr.get("fallback_used"),
        ))

    paired = evaluate_paired_comparison(
        h_records,
        f_records,
        hybrid_parity=h_parity,
        fts_parity=f_parity,
        known_case_ids=known_case_ids,
        config=config,
    )
    behavior_summary = (
        evaluate_behavior_traps(behavior_qs, h_by_id, f_by_id, evaluation_org_id=eval_org_id)
        if behavior_qs
        else {"n_behavior_queries": 0, "hybrid_passed": 0, "fts_passed": 0, "per_query": []}
    )

    return {
        "split_filter": split_filter or "ALL",
        "require_adjudicated": require_adjudicated,
        "overall": paired,
        "by_category": _subgroup_summary(
            paired["hybrid"]["per_query"],
            paired["fts"]["per_query"],
            q_meta_by_id,
            "query_category",
        ),
        "by_equipment_class": _subgroup_summary(
            paired["hybrid"]["per_query"],
            paired["fts"]["per_query"],
            q_meta_by_id,
            "equipment_class_id",
        ),
        "no_match_ranking_queries": no_match_queries,
        "behavior_traps": behavior_summary,
    }


def serialize_adapter_report(report: Mapping[str, Any]) -> str:
    """Deterministic JSON serialization for WS-10.6 adapter outputs."""
    return serialize_results_deterministic(report)


def _load_runs_payload(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, Mapping) and isinstance(raw.get("runs"), list):
        return list(raw["runs"])
    if isinstance(raw, list):
        return list(raw)
    raise ScoringValidationError(f"{path}: expected a JSON list or {{'runs': [...]}} mapping.")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_score = sub.add_parser("score", help="Score paired Hybrid vs. FTS run JSON files with WS-10.6 + EV-03 checks")
    p_score.add_argument("--labels", type=Path, default=DEFAULT_LABELS_PATH)
    p_score.add_argument("--hybrid", type=Path, required=True)
    p_score.add_argument("--fts", type=Path, required=True)
    p_score.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_score.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_score.add_argument("--split", choices=("Dev", "Test", "ALL"), default="Dev")
    p_score.add_argument("--primary-mrr-k", type=int, default=10)
    p_score.add_argument("--tie-break", choices=("case_reference", "case_id"), default="case_reference")
    p_score.add_argument("--require-adjudicated", action="store_true")
    p_score.add_argument("--out", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.command == "score":
        try:
            labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
            qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
            corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
            h_runs = _load_runs_payload(args.hybrid)
            f_runs = _load_runs_payload(args.fts)
            cfg = ScoringConfig(primary_mrr_k=args.primary_mrr_k)
            report = score_benchmark_runs(
                labels,
                h_runs,
                f_runs,
                query_bank=qbank,
                corpus_snapshot=corpus,
                split_filter=None if args.split == "ALL" else args.split,
                require_adjudicated=args.require_adjudicated,
                tie_break_key=args.tie_break,
                config=cfg,
            )
        except (OSError, json.JSONDecodeError, ScoringValidationError) as exc:
            print(json.dumps({"scored": False, "error": str(exc)}, indent=2))
            return 1

        rendered = serialize_adapter_report(report)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
