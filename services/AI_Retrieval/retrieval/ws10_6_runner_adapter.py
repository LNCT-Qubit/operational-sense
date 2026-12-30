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
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .metrics import mean
from .sprint4_scoring import (
    ArmEvaluationContext,
    ParityMismatchError,
    ScoringConfig,
    ScoringValidationError,
    evaluate_paired_comparison,
    normalize_scored_candidates,
    serialize_results_deterministic,
    verify_aggregates_independently,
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


def _percentile_sorted(sorted_vals: Sequence[float], q: float) -> float:
    """Nearest-rank quantile over non-empty ascending finite numeric values."""
    idx = max(0, min(len(sorted_vals) - 1, math.ceil(q * len(sorted_vals)) - 1))
    return float(sorted_vals[idx])


def _validate_latency_samples(raw: Any, *, query_id: Any, field_name: str) -> list[float]:
    """Validate scalar or non-empty sequence of non-negative finite millisecond measurements."""
    if raw is None:
        return []
    seq = list(raw) if isinstance(raw, (list, tuple)) else [raw]
    if isinstance(raw, (list, tuple)) and not seq:
        raise ScoringValidationError(f"{query_id}: {field_name} must not be empty when provided.")
    out: list[float] = []
    for val in seq:
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) < 0:
            raise ScoringValidationError(
                f"{query_id}: {field_name} must be non-negative finite number(s), got {val!r}."
            )
        out.append(float(val))
    return out


def _empty_or_stats(vals: Sequence[float]) -> dict[str, Any]:
    if not vals:
        return {"n": 0, "p50_ms": None, "p95_ms": None, "mean_ms": None}
    s = sorted(vals)
    return {
        "n": len(s),
        "p50_ms": _percentile_sorted(s, 0.50),
        "p95_ms": _percentile_sorted(s, 0.95),
        "mean_ms": sum(s) / len(s),
    }


def summarize_arm_latency_ms(
    hybrid_runs: Sequence[Mapping[str, Any]],
    fts_runs: Sequence[Mapping[str, Any]],
    *,
    query_ids: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    """Summarize optional overall, warm, and cold per-query latencies (p50 / p95 / mean) for EV-06."""
    wanted = set(query_ids) if query_ids is not None else None

    def _stats(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        all_vals: list[float] = []
        warm_vals: list[float] = []
        cold_vals: list[float] = []
        for r in runs:
            qid = r.get("query_id")
            if wanted is not None and qid not in wanted:
                continue
            phase = r.get("latency_phase")
            if phase is not None:
                if not isinstance(phase, str) or phase.strip().lower() not in ("warm", "cold"):
                    raise ScoringValidationError(
                        f"{qid}: latency_phase must be 'warm' or 'cold', got {phase!r}."
                    )
                phase = phase.strip().lower()

            base = _validate_latency_samples(r.get("latency_ms"), query_id=qid, field_name="latency_ms")
            warm = _validate_latency_samples(r.get("warm_latency_ms"), query_id=qid, field_name="warm_latency_ms")
            cold = _validate_latency_samples(r.get("cold_latency_ms"), query_id=qid, field_name="cold_latency_ms")

            if phase == "warm":
                warm.extend(base)
            elif phase == "cold":
                cold.extend(base)
            all_vals.extend(base or (warm + cold))
            warm_vals.extend(warm)
            cold_vals.extend(cold)

        overall_s = _empty_or_stats(all_vals)
        return {
            **overall_s,
            "warm": _empty_or_stats(warm_vals),
            "cold": _empty_or_stats(cold_vals),
        }

    h_lat = _stats(hybrid_runs)
    f_lat = _stats(fts_runs)
    return {
        "available": (h_lat["n"] > 0 or f_lat["n"] > 0),
        "warm_available": (h_lat["warm"]["n"] > 0 or f_lat["warm"]["n"] > 0),
        "cold_available": (h_lat["cold"]["n"] > 0 or f_lat["cold"]["n"] > 0),
        "hybrid": h_lat,
        "fts": f_lat,
    }


def _normalize_execution_metadata(execution_metadata: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Normalize EV-06 hardware & query-embedding-time metadata without inventing missing claims."""
    if execution_metadata is None:
        return {"hardware_spec": None, "includes_query_embedding_time": None}
    if not isinstance(execution_metadata, Mapping):
        raise ScoringValidationError("execution_metadata must be a mapping when provided.")
    hw = execution_metadata.get("hardware_spec")
    if hw is not None:
        if not isinstance(hw, str) or not hw.strip():
            raise ScoringValidationError(f"hardware_spec must be a non-empty string or None, got {hw!r}.")
        hw = hw.strip()
    inc_emb = execution_metadata.get("includes_query_embedding_time")
    if inc_emb is not None and not isinstance(inc_emb, bool):
        raise ScoringValidationError(
            f"includes_query_embedding_time must be bool or None, got {inc_emb!r}."
        )
    return {
        "hardware_spec": hw,
        "includes_query_embedding_time": inc_emb,
    }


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
    execution_metadata: Optional[Mapping[str, Any]] = None,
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
    per_query_metadata: dict[str, dict[str, Any]] = {}

    for q in ranking_qs:
        qid = q["query_id"]
        if qid not in label_map:
            raise ScoringValidationError(f"Missing label record for ranking query '{qid}' in labels_bundle.")
        if qid not in h_by_id or qid not in f_by_id:
            raise ScoringValidationError(f"Missing ranking run output for '{qid}'.")
        hr = h_by_id[qid]
        fr = f_by_id[qid]
        rel = list(label_map[qid]["relevant_case_references"])
        per_query_metadata[qid] = {
            "query_category": q.get("query_category"),
            "equipment_class_id": q.get("equipment_class_id"),
            "relevant_ids": rel,
        }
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
    ev04_check = verify_aggregates_independently(paired)
    exec_meta = _normalize_execution_metadata(execution_metadata)
    latency_summary = summarize_arm_latency_ms(
        hybrid_runs,
        fts_runs,
        query_ids=[q["query_id"] for q in selected],
    )
    behavior_summary = (
        evaluate_behavior_traps(behavior_qs, h_by_id, f_by_id, evaluation_org_id=eval_org_id)
        if behavior_qs
        else {"n_behavior_queries": 0, "hybrid_passed": 0, "fts_passed": 0, "per_query": []}
    )

    return {
        "split_filter": split_filter or "ALL",
        "require_adjudicated": require_adjudicated,
        "ev04_recomputation_verified": ev04_check["ev04_recomputation_verified"],
        "overall": paired,
        "per_query_metadata": per_query_metadata,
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
        "latency_metrics": latency_summary,
        "execution_metadata": exec_meta,
        "provenance_hashes": {
            "query_bank_sha256": query_bank.get("query_bank_sha256"),
            "corpus_snapshot_sha256": corpus_snapshot.get("corpus_snapshot_sha256"),
            "adjudicated_bundle_sha256": labels_bundle.get("adjudicated_bundle_sha256"),
        },
    }


def _fmt_metric(val: Optional[float]) -> str:
    return "N/A" if val is None else f"{val:.4f}"


def _fmt_md_cell(val: Any) -> str:
    return str(val).replace("|", "/")


def _fmt_id_list(ids: Any, *, empty_text: str = "(none)") -> str:
    if ids is None:
        return "Unavailable"
    seq = list(ids)
    if not seq:
        return empty_text
    return ", ".join(_fmt_md_cell(x) for x in seq)


def render_sprint4_evaluation_report_markdown(
    report: Mapping[str, Any],
    *,
    baseline_label: str = "PostgreSQL FTS (pending OD-05 confirmation)",
    corpus_summary: Optional[str] = None,
    adjudication_summary: Optional[str] = None,
    latency_summary: Optional[str] = None,
) -> str:
    """Render Master Plan v3.1 §15.7 / EV-06 compliant Markdown report from score_benchmark_runs() output."""
    overall = report["overall"]
    verify_aggregates_independently(overall)
    h_agg = overall["hybrid"]["aggregates"]
    f_agg = overall["fts"]["aggregates"]
    lift = overall["relative_lift"]
    stats = overall["paired_statistics"]
    targets = overall["provisional_targets"]
    status_banner = (
        "APPROVED / ADJUDICATED"
        if report.get("require_adjudicated") and overall.get("protocol_status") == "APPROVED"
        else f"PROVISIONAL / NOT FROZEN ({overall.get('protocol_status')}, split={report.get('split_filter')})"
    )

    def _fmt_arm_lat(arm_lat: Mapping[str, Any]) -> str:
        if not arm_lat or not arm_lat.get("n"):
            return "Not recorded"
        w = arm_lat.get("warm") or {}
        c = arm_lat.get("cold") or {}
        if w.get("n") or c.get("n"):
            w_s = f"warm(p50={w['p50_ms']:.2f}ms, p95={w['p95_ms']:.2f}ms, n={w['n']})" if w.get("n") else "warm=Not recorded"
            c_s = f"cold(p50={c['p50_ms']:.2f}ms, p95={c['p95_ms']:.2f}ms, n={c['n']})" if c.get("n") else "cold=Not recorded"
            return f"p50={arm_lat['p50_ms']:.2f}ms, p95={arm_lat['p95_ms']:.2f}ms (n={arm_lat['n']}; {w_s}; {c_s})"
        return f"p50={arm_lat['p50_ms']:.2f}ms, p95={arm_lat['p95_ms']:.2f}ms (n={arm_lat['n']}; warm/cold split not recorded)"

    computed_latency_str = latency_summary
    if computed_latency_str is None:
        lat = report.get("latency_metrics") or {}
        if lat.get("available"):
            hl, fl = lat.get("hybrid") or {}, lat.get("fts") or {}
            computed_latency_str = f"Hybrid: `{_fmt_arm_lat(hl)}` | FTS: `{_fmt_arm_lat(fl)}`"

    exec_meta = report.get("execution_metadata") or {}
    hw_str = exec_meta.get("hardware_spec") or "Not recorded"
    inc_emb = exec_meta.get("includes_query_embedding_time")
    inc_emb_str = "Not recorded" if inc_emb is None else str(bool(inc_emb))
    prov = report.get("provenance_hashes") or {}
    prov_str = (
        f"query_bank={str(prov.get('query_bank_sha256') or 'N/A')[:12]}, "
        f"corpus={str(prov.get('corpus_snapshot_sha256') or 'N/A')[:12]}, "
        f"labels={str(prov.get('adjudicated_bundle_sha256') or 'provisional')[:12]}"
    )

    primary_k = overall["hybrid"].get("primary_mrr_k", 3)
    mrr_window_note = (
        "`MRR@3` primary per Sprint 4 specification; `mrr_at_10` retained as supplementary diagnostic only"
        if primary_k == 3
        else f"`MRR@{primary_k}` primary; `mrr_at_3` and `mrr_at_10` reported transparently"
    )
    lines = [
        "# Sprint 4 Retrieval Evaluation Report (EV-06 Format)",
        "",
        f"- **Governance Status:** `{status_banner}`",
        f"- **Split Evaluated:** `{report.get('split_filter')}` (`require_adjudicated={report.get('require_adjudicated')}`)",
        f"- **Baseline Arm:** {baseline_label}",
        f"- **Primary MRR Window:** `MRR@{primary_k}` ({mrr_window_note})",
        f"- **EV-03 Candidate Parity Verified:** `{overall.get('ev03_parity_verified')}`",
        f"- **EV-04 Independent Recomputation Verified:** `{report.get('ev04_recomputation_verified', True)}`",
        f"- **Provenance Digests (`EV-05`):** `{prov_str}`",
        f"- **Corpus Snapshot / Exclusions:** {corpus_summary or 'See manifest (synthetic corpus; team-labelled)'}",
        f"- **WS-10.5 Adjudication Summary:** {adjudication_summary or 'See WS-10.5 adjudication log'}",
        f"- **Latency (p50 / p95):** {computed_latency_str or 'Pending live PostgreSQL + E5 timing from WS-11'}",
        f"- **Execution Hardware (`EV-06`):** `{_fmt_md_cell(hw_str)}`",
        f"- **Query Embedding Time Included (`EV-06`):** `{inc_emb_str}`",
        "",
        "## 1. Overall Aggregates, Lift & Paired Statistics (`§15.4`, `§15.7`)",
        "",
        "| Metric | Hybrid | FTS Baseline | Absolute Delta | Relative Lift (%) | >35% Target | W / L / T | Sign Test p | 95% Bootstrap CI & Interpretation |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for m in ("hit_at_3", "recall_at_3", "mrr_at_3", "mrr_at_10"):
        li = lift[m]
        st = stats[m]
        bt = st["bootstrap_ci"]
        pct_s = "not computable (zero baseline)" if li["status"] == "not_computable_zero_baseline" else (
            f"{li['relative_improvement_pct']:.2f}%" if li["relative_improvement_pct"] is not None else "N/A"
        )
        tgt_s = "N/A" if li["meets_target"] is None else ("MET" if li["meets_target"] else "MISSED")
        ci_s = (
            f"[{bt['ci_low']:.4f}, {bt['ci_high']:.4f}] ({bt['interpretation']})"
            if bt["ci_low"] is not None
            else str(bt["interpretation"])
        )
        lines.append(
            f"| `{m}` | `{_fmt_metric(h_agg.get(m))}` | `{_fmt_metric(f_agg.get(m))}` | "
            f"`{_fmt_metric(li.get('absolute_diff'))}` | `{pct_s}` | `{tgt_s}` | "
            f"`{st['wins']}/{st['losses']}/{st['ties']}` | `{st['sign_test']['p_value']:.4f}` | `{ci_s}` |"
        )

    lines.extend([
        "",
        f"- **Provisional `Hit@3 >= 80%` Target:** `{targets.get('hit_at_3_ge_80pct')}`",
        f"- **Answerable Queries:** `{overall['hybrid']['n_answerable']}` | **Empty `R(q)` Ranking Queries:** `{overall['hybrid']['n_empty_relevance']}`",
        "",
        "## 2. Subgroup Breakdowns (`by_equipment_class` & `by_category`)",
        "",
        "| Dimension | Group | Answerable | Hybrid Hit@3 | FTS Hit@3 | Hybrid Recall@3 | FTS Recall@3 | Hybrid MRR@3 | FTS MRR@3 | Hybrid MRR@10 | FTS MRR@10 |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ])
    for dim_name, key in (("Class", "by_equipment_class"), ("Category", "by_category")):
        for grp, vals in sorted((report.get(key) or {}).items()):
            hy = vals.get("hybrid") or {}
            ft = vals.get("fts") or {}
            lines.append(
                f"| {dim_name} | {_fmt_md_cell(grp)} | `{vals['n_answerable']}` | "
                f"`{_fmt_metric(hy.get('hit_at_3'))}` | `{_fmt_metric(ft.get('hit_at_3'))}` | "
                f"`{_fmt_metric(hy.get('recall_at_3'))}` | `{_fmt_metric(ft.get('recall_at_3'))}` | "
                f"`{_fmt_metric(hy.get('mrr_at_3'))}` | `{_fmt_metric(ft.get('mrr_at_3'))}` | "
                f"`{_fmt_metric(hy.get('mrr_at_10'))}` | `{_fmt_metric(ft.get('mrr_at_10'))}` |"
            )

    lines.extend([
        "",
        "## 3. Per-Query Ranking Results",
        "",
        "| Query ID | Category | Equipment Class | Answerable | R(q) Relevant IDs | Hybrid Top-10 | FTS Top-10 | Hybrid Hit@3 | FTS Hit@3 | Hybrid Recall@3 | FTS Recall@3 | Hybrid RR@3 | FTS RR@3 | Hybrid RR@10 | FTS RR@10 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ])
    h_by_q = {r["query_id"]: r for r in overall["hybrid"]["per_query"]}
    f_by_q = {r["query_id"]: r for r in overall["fts"]["per_query"]}
    meta_map = report.get("per_query_metadata") or {}
    has_missing_meta = False
    for qid in sorted(h_by_q):
        hq, fq = h_by_q[qid], f_by_q[qid]
        qm = meta_map.get(qid)
        if isinstance(qm, Mapping):
            cat_s = _fmt_md_cell(qm.get("query_category") or "Unavailable")
            cls_s = _fmt_md_cell(qm.get("equipment_class_id") or "Unavailable")
            rq_s = _fmt_id_list(qm.get("relevant_ids"), empty_text="[] (no-match)")
        else:
            has_missing_meta = True
            cat_s = "Unavailable"
            cls_s = "Unavailable"
            rq_s = "Unavailable"
        lines.append(
            f"| `{qid}` | {cat_s} | {cls_s} | `{hq['is_answerable']}` | `{rq_s}` | "
            f"`{_fmt_id_list(hq.get('ranked_top10'))}` | `{_fmt_id_list(fq.get('ranked_top10'))}` | "
            f"`{_fmt_metric(hq.get('hit_at_3'))}` | `{_fmt_metric(fq.get('hit_at_3'))}` | "
            f"`{_fmt_metric(hq.get('recall_at_3'))}` | `{_fmt_metric(fq.get('recall_at_3'))}` | "
            f"`{_fmt_metric(hq.get('mrr_at_3'))}` | `{_fmt_metric(fq.get('mrr_at_3'))}` | "
            f"`{_fmt_metric(hq.get('mrr_at_10'))}` | `{_fmt_metric(fq.get('mrr_at_10'))}` |"
        )
    if has_missing_meta:
        lines.extend([
            "",
            "- *Note:* `per_query_metadata` was absent from the input report payload for one or more queries; `Category`, `Equipment Class`, and `R(q)` are shown as `Unavailable` rather than inferred.",
        ])

    bt_rep = report.get("behavior_traps") or {}
    bt_per_q = bt_rep.get("per_query")
    n_beh = bt_rep.get("n_behavior_queries", 0)
    lines.extend([
        "",
        "## 4. Behavior Traps & No-Match Queries",
        "",
        f"- **Behavior Traps Passed:** Hybrid `{bt_rep.get('hybrid_passed', 0)}/{n_beh}` · FTS `{bt_rep.get('fts_passed', 0)}/{n_beh}`",
    ])
    if isinstance(bt_per_q, list) and bt_per_q:
        lines.extend([
            "",
            "| Query ID | Category | Equipment Class | Hybrid Pass | Hybrid Returned | Hybrid Reason | FTS Pass | FTS Returned | FTS Reason |",
            "|---|---|---|---|---|---|---|---|---|",
        ])
        for row in sorted(bt_per_q, key=lambda x: str(x.get("query_id", ""))):
            hy = row.get("hybrid") or {}
            ft = row.get("fts") or {}
            lines.append(
                f"| `{row.get('query_id', 'Unavailable')}` | {_fmt_md_cell(row.get('query_category', 'Unavailable'))} | "
                f"{_fmt_md_cell(row.get('equipment_class_id', 'Unavailable'))} | "
                f"`{hy.get('passed')}` | `{_fmt_id_list(hy.get('returned_ids'))}` | {_fmt_md_cell(hy.get('reason', 'Unavailable'))} | "
                f"`{ft.get('passed')}` | `{_fmt_id_list(ft.get('returned_ids'))}` | {_fmt_md_cell(ft.get('reason', 'Unavailable'))} |"
            )
    elif n_beh > 0:
        lines.append("- *Per-query behavior outcomes (`EQ-33`–`EQ-40`) are unavailable in this report payload.*")
    else:
        lines.append("- *No behavior queries in the evaluated split.*")

    no_match_raw = report.get("no_match_ranking_queries")
    n_empty_agg = overall["hybrid"].get("n_empty_relevance", 0)
    lines.append("")
    if isinstance(no_match_raw, list):
        lines.append(f"- **No-Match Ranking Queries (`R(q) = []`):** `{len(no_match_raw)}`")
        if no_match_raw:
            h_strict = sum(1 for nm in no_match_raw if len(nm.get("hybrid_returned_ids") or []) == 0)
            f_strict = sum(1 for nm in no_match_raw if len(nm.get("fts_returned_ids") or []) == 0)
            n_nm = len(no_match_raw)
            lines.extend([
                f"- **No-Strict-Result Share (`[]` returned):** Hybrid `{h_strict}/{n_nm}` · FTS `{f_strict}/{n_nm}`",
                "",
                "| Query ID | Hybrid Strict Empty? | Hybrid Returned Case IDs | FTS Strict Empty? | FTS Returned Case IDs |",
                "|---|---|---|---|---|",
            ])
            for nm in sorted(no_match_raw, key=lambda x: str(x.get("query_id", ""))):
                h_ids = nm.get("hybrid_returned_ids")
                f_ids = nm.get("fts_returned_ids")
                h_empty = (len(h_ids) == 0) if h_ids is not None else "Unavailable"
                f_empty = (len(f_ids) == 0) if f_ids is not None else "Unavailable"
                lines.append(
                    f"| `{nm.get('query_id', 'Unavailable')}` | `{h_empty}` | `{_fmt_id_list(h_ids)}` | `{f_empty}` | `{_fmt_id_list(f_ids)}` |"
                )
        elif n_empty_agg > 0:
            lines.append("- *No-match returned case IDs unavailable in report payload (`n_empty_relevance > 0` but `no_match_ranking_queries` is empty).*")
        else:
            lines.append("- *None in the evaluated split.*")
    else:
        lines.append("- **No-Match Ranking Queries (`R(q) = []`):** `Unavailable` *(field omitted from report payload)*")

    split_val = report.get("split_filter", "unknown")
    n_ranking = overall["hybrid"].get("n_total_queries", len(h_by_q))
    n_ans = overall["hybrid"].get("n_answerable", 0)

    miss_rows = [
        qid
        for qid in sorted(h_by_q)
        if h_by_q[qid]["is_answerable"] and (h_by_q[qid]["hit_at_3"] == 0.0 or f_by_q[qid]["hit_at_3"] == 0.0)
    ]
    failed_bt_rows = [
        row
        for row in (bt_per_q or [])
        if not ((row.get("hybrid") or {}).get("passed") and (row.get("fts") or {}).get("passed"))
    ]
    lines.extend([
        "",
        "## 4b. Error Analysis (Ranking Top-3 Misses & Behavior Trap Failures)",
        "",
    ])
    if not miss_rows and not failed_bt_rows:
        lines.append("- Zero top-3 misses (`Hit@3 == 0`) or behavior trap failures in this evaluated run.")
    else:
        lines.extend([
            "| Query ID | Failure Scope | Expected R(q) / Rule | Hybrid Observed | FTS Observed |",
            "|---|---|---|---|---|",
        ])
        for qid in miss_rows:
            hq, fq = h_by_q[qid], f_by_q[qid]
            qm = meta_map.get(qid) or {}
            rq_s = _fmt_id_list(qm.get("relevant_ids"), empty_text="[]") if qm else "Unavailable"
            arm_miss = "Hybrid + FTS" if (hq["hit_at_3"] == 0.0 and fq["hit_at_3"] == 0.0) else ("Hybrid" if hq["hit_at_3"] == 0.0 else "FTS")
            lines.append(
                f"| `{qid}` | Top-3 Miss ({arm_miss}) | `{rq_s}` | `{_fmt_id_list(hq.get('ranked_top10'))}` | `{_fmt_id_list(fq.get('ranked_top10'))}` |"
            )
        for row in sorted(failed_bt_rows, key=lambda x: str(x.get("query_id", ""))):
            hy = row.get("hybrid") or {}
            ft = row.get("fts") or {}
            lines.append(
                f"| `{row.get('query_id', 'Unavailable')}` | Behavior Trap Failure | `{_fmt_md_cell(row.get('query_category', 'behavior'))}` | "
                f"`pass={hy.get('passed')}` ({_fmt_md_cell(hy.get('reason', ''))}) | `pass={ft.get('passed')}` ({_fmt_md_cell(ft.get('reason', ''))}) |"
            )

    lines.extend([
        "",
        "## 5. Limitations & Governance (`§15.7`, `§16`)",
        "",
        f"- Synthetic evaluation corpus (`030_seed_kb_v2_adapted.sql`), evaluated split `{split_val}` (`{n_ranking}` ranking queries: `{n_ans}` answerable, `{n_empty_agg}` empty `R(q)`; `{n_beh}` behavior queries), and team-labelled ground truth unless `OD-11` practitioner review is completed.",
        f"- Small-sample limitation (`Master Plan v3.1` §15.4 / `R-07`): `{n_ans}` answerable ranking queries indicate direction only, not precise effect size; no post-freeze label, query, or threshold tuning is permitted (`EV-07`).",
        "",
    ])
    return "\n".join(lines)


def serialize_adapter_report(report: Mapping[str, Any]) -> str:
    """Deterministic JSON serialization for WS-10.6 adapter outputs."""
    return serialize_results_deterministic(report)


def adapt_ws11_runner_payload(
    runner_payload: Mapping[str, Any],
    *,
    corpus_snapshot: Mapping[str, Any],
    eligible_universes_by_query: Optional[Mapping[str, Sequence[str]]] = None,
    require_ev03_universe: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert Ashi's ``sprint4_runner.py`` JSON payload into validated WS-10.6 arm run lists.

    Preserves native score scales separately (`score_type`), checks ``unresolved_queries`` /
    ``execution_errors`` honesty, and fails closed if full EV-03 candidate universes
    (``eligible_candidate_ids``) are absent unless supplied explicitly via
    ``eligible_universes_by_query``.
    """
    if not isinstance(runner_payload, Mapping):
        raise ScoringValidationError("WS-11 runner payload must be a JSON object mapping.")
    for err_field in ("execution_errors", "unresolved_queries"):
        raw_val = runner_payload.get(err_field)
        has_issue = False
        if isinstance(raw_val, bool):
            has_issue = raw_val
        elif isinstance(raw_val, (int, float)):
            has_issue = (not math.isfinite(float(raw_val))) or float(raw_val) > 0
        elif isinstance(raw_val, str):
            has_issue = bool(raw_val.strip())
        elif isinstance(raw_val, (list, tuple, set, Mapping)):
            has_issue = len(raw_val) > 0
        elif raw_val is not None:
            has_issue = True
        if has_issue:
            raise ScoringValidationError(
                f"WS-11 runner payload contains non-empty '{err_field}': {raw_val!r}."
            )
    if "hybrid" not in runner_payload or "fts" not in runner_payload:
        raise ScoringValidationError("WS-11 runner payload must include 'hybrid' and 'fts' run lists.")

    ref_by_case_id = {
        str(c["case_reference"]): str(c["case_reference"])
        for c in corpus_snapshot.get("eligible_cases", [])
    }

    def _build_candidate_uuid_map(row: Mapping[str, Any], arm_name: str, qid: str) -> dict[str, str]:
        raw_meta = row.get("candidate_metadata")
        if raw_meta is None:
            return {}
        if not isinstance(raw_meta, list):
            raise ScoringValidationError(f"WS-11 {arm_name} {qid}: 'candidate_metadata' must be a list.")
        uuid_to_ref: dict[str, str] = {}
        ref_to_uuid: dict[str, str] = {}
        for m_idx, meta in enumerate(raw_meta):
            if not isinstance(meta, Mapping):
                raise ScoringValidationError(
                    f"WS-11 {arm_name} {qid}.candidate_metadata[{m_idx}] must be an object."
                )
            cid = meta.get("case_id")
            cref = meta.get("case_reference")
            if cid is None:
                continue
            cid_s = str(cid).strip()
            if not cid_s:
                raise ScoringValidationError(
                    f"WS-11 {arm_name} {qid}.candidate_metadata[{m_idx}] has empty case_id."
                )
            if not isinstance(cref, str) or not cref.strip():
                raise ScoringValidationError(
                    f"WS-11 {arm_name} {qid}.candidate_metadata[{m_idx}] (case_id={cid_s!r}) missing case_reference."
                )
            cref_s = cref.strip()
            if cid_s in uuid_to_ref and uuid_to_ref[cid_s] != cref_s:
                raise ScoringValidationError(
                    f"WS-11 {arm_name} {qid}: conflicting case_reference for case_id {cid_s!r}."
                )
            if cref_s in ref_to_uuid and ref_to_uuid[cref_s] != cid_s:
                raise ScoringValidationError(
                    f"WS-11 {arm_name} {qid}: conflicting case_id for case_reference {cref_s!r}."
                )
            uuid_to_ref[cid_s] = cref_s
            ref_to_uuid[cref_s] = cid_s
        return uuid_to_ref

    def _convert_arm(arm_name: str, rows: Any) -> list[dict[str, Any]]:
        if not isinstance(rows, list):
            raise ScoringValidationError(f"WS-11 runner payload '{arm_name}' must be a list.")
        converted: list[dict[str, Any]] = []
        for idx, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise ScoringValidationError(f"WS-11 {arm_name}[{idx}] must be an object.")
            qid = row.get("query_id")
            if not isinstance(qid, str) or not qid.strip():
                raise ScoringValidationError(f"WS-11 {arm_name}[{idx}] missing query_id.")
            qid = qid.strip()
            org_id = row.get("organization_id") or runner_payload.get("organization_id")
            if not org_id:
                raise ScoringValidationError(f"WS-11 {arm_name} {qid}: missing organization_id.")

            uuid_to_ref = _build_candidate_uuid_map(row, arm_name, qid)

            pool = row.get("eligible_candidate_ids")
            if pool is None and eligible_universes_by_query is not None:
                pool = eligible_universes_by_query.get(qid)
            if pool is None:
                if require_ev03_universe:
                    raise ParityMismatchError(
                        f"EV-03 parity incomplete for {qid} ({arm_name}): WS-11 runner payload lacks "
                        "'eligible_candidate_ids' and ev03_parity_verified=False; top-3 results alone "
                        "cannot establish EV-03 candidate-universe parity."
                    )
                pool = []
            if not isinstance(pool, (list, tuple)):
                raise ScoringValidationError(
                    f"WS-11 {arm_name} {qid}: 'eligible_candidate_ids' must be a list."
                )

            normalized_pool: list[str] = []
            for p_idx, raw_pid in enumerate(pool):
                if not isinstance(raw_pid, str) or not raw_pid.strip():
                    raise ScoringValidationError(
                        f"WS-11 {arm_name} {qid}.eligible_candidate_ids[{p_idx}] must be a non-empty string."
                    )
                pid = raw_pid.strip()
                if pid in uuid_to_ref:
                    mapped_ref = uuid_to_ref[pid]
                    if ref_by_case_id and mapped_ref not in ref_by_case_id:
                        raise ScoringValidationError(
                            f"WS-11 {arm_name} {qid}: mapped case_reference {mapped_ref!r} is not in corpus_snapshot."
                        )
                    normalized_pool.append(mapped_ref)
                elif not ref_by_case_id or pid in ref_by_case_id:
                    normalized_pool.append(pid)
                else:
                    raise ScoringValidationError(
                        f"WS-11 {arm_name} {qid}: eligible_candidate_ids[{p_idx}]={pid!r} is neither a known "
                        "case_reference in corpus_snapshot nor present in candidate_metadata."
                    )

            raw_results = row.get("results")
            if not isinstance(raw_results, list):
                raise ScoringValidationError(f"WS-11 {arm_name} {qid}: 'results' must be a list.")

            scored_results: list[dict[str, Any]] = []
            for r_idx, item in enumerate(raw_results):
                if not isinstance(item, Mapping):
                    raise ScoringValidationError(f"WS-11 {arm_name} {qid}.results[{r_idx}] must be an object.")
                raw_cid = item.get("case_id")
                cid_str = str(raw_cid).strip() if raw_cid is not None else ""
                raw_cref = item.get("case_reference")
                cref_str = raw_cref.strip() if isinstance(raw_cref, str) else ""
                if cid_str in uuid_to_ref:
                    expected_ref = uuid_to_ref[cid_str]
                    if cref_str and cref_str != expected_ref:
                        raise ScoringValidationError(
                            f"WS-11 {arm_name} {qid}.results[{r_idx}]: case_reference {cref_str!r} "
                            f"conflicts with candidate_metadata mapping {expected_ref!r} for case_id {cid_str!r}."
                        )
                    cref = expected_ref
                else:
                    cref = cref_str or cid_str
                if not cref:
                    raise ScoringValidationError(
                        f"WS-11 {arm_name} {qid}.results[{r_idx}] missing case_reference/case_id."
                    )
                if "rank" in item and item["rank"] is not None:
                    raw_rank = item["rank"]
                    if isinstance(raw_rank, bool) or not isinstance(raw_rank, int) or raw_rank != r_idx + 1:
                        raise ScoringValidationError(
                            f"WS-11 {arm_name} {qid}.results[{r_idx}] has invalid 'rank' {raw_rank!r}; "
                            f"expected sequential 1-based rank {r_idx + 1}."
                        )
                cref = ref_by_case_id.get(cref, cref)
                score_val = item.get("similarity", item.get("raw_score", item.get("score")))
                scored_item: dict[str, Any] = {
                    "case_reference": cref,
                    "case_id": cid_str or cref,
                    "similarity": score_val,
                    "score_type": item.get("score_type") or ("vector_similarity" if arm_name == "hybrid" else "fts_rank"),
                }
                if "rank" in item and item["rank"] is not None:
                    scored_item["rank"] = item["rank"]
                scored_results.append(scored_item)

            raw_meta_rows = row.get("returned_rows_meta")
            if raw_meta_rows is None:
                norm_meta: list[dict[str, Any]] = []
            elif not isinstance(raw_meta_rows, list):
                raise ScoringValidationError(
                    f"WS-11 {arm_name} {qid}: 'returned_rows_meta' must be a list."
                )
            else:
                norm_meta = []
                for mr_idx, mrow in enumerate(raw_meta_rows):
                    if not isinstance(mrow, Mapping):
                        raise ScoringValidationError(
                            f"WS-11 {arm_name} {qid}.returned_rows_meta[{mr_idx}] must be an object."
                        )
                    m_copy = dict(mrow)
                    mcid = str(m_copy.get("case_id") or "").strip()
                    mref = m_copy.get("case_reference")
                    mref_s = mref.strip() if isinstance(mref, str) else ""
                    if mcid in uuid_to_ref:
                        if mref_s and mref_s != uuid_to_ref[mcid]:
                            raise ScoringValidationError(
                                f"WS-11 {arm_name} {qid}.returned_rows_meta[{mr_idx}]: case_reference "
                                f"{mref_s!r} conflicts with candidate_metadata {uuid_to_ref[mcid]!r}."
                            )
                        if not mref_s:
                            m_copy["case_reference"] = uuid_to_ref[mcid]
                    norm_meta.append(m_copy)

            conv_row = {
                "query_id": qid,
                "organization_id": str(org_id),
                "filters": dict(row.get("filters") or {}),
                "eligible_candidate_ids": normalized_pool,
                "scored_results": scored_results,
                "returned_rows_meta": norm_meta,
                "mode": row.get("mode", arm_name),
                "fallback_used": row.get("fallback_used"),
            }
            for opt_key in ("latency_ms", "warm_latency_ms", "cold_latency_ms", "latency_phase"):
                if opt_key in row:
                    conv_row[opt_key] = row[opt_key]
            converted.append(conv_row)
        return converted

    return (
        _convert_arm("hybrid", runner_payload["hybrid"]),
        _convert_arm("fts", runner_payload["fts"]),
    )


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
    p_score.add_argument("--runner-json", type=Path, default=None, help="Combined WS-11 sprint4_runner.py output JSON (adapted via adapt_ws11_runner_payload)")
    p_score.add_argument("--hybrid", type=Path, default=None)
    p_score.add_argument("--fts", type=Path, default=None)
    p_score.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_score.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_score.add_argument("--split", choices=("Dev", "Test", "ALL"), default="Dev")
    p_score.add_argument("--primary-mrr-k", type=int, default=3)
    p_score.add_argument("--tie-break", choices=("case_reference", "case_id"), default="case_reference")
    p_score.add_argument("--require-adjudicated", action="store_true")
    p_score.add_argument("--hardware-spec", default=None)
    p_score.add_argument("--query-embedding-time-included", choices=("true", "false", "unknown"), default="unknown")
    p_score.add_argument("--baseline-label", default="PostgreSQL FTS (pending OD-05 confirmation)")
    p_score.add_argument("--corpus-summary", default=None)
    p_score.add_argument("--adjudication-summary", default=None)
    p_score.add_argument("--out", type=Path, default=None)
    p_score.add_argument("--markdown-out", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.command == "score":
        try:
            if args.runner_json is not None and (args.hybrid is not None or args.fts is not None):
                raise ScoringValidationError("Provide either --runner-json OR --hybrid and --fts, not both.")
            if args.runner_json is None and (args.hybrid is None or args.fts is None):
                raise ScoringValidationError("Provide either --runner-json OR both --hybrid and --fts.")

            labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
            qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
            corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
            inc_map = {"true": True, "false": False, "unknown": None}

            if args.runner_json is not None:
                raw_runner = json.loads(Path(args.runner_json).read_text(encoding="utf-8"))
                if not isinstance(raw_runner, Mapping):
                    raise ScoringValidationError(f"{args.runner_json}: expected a JSON object mapping.")
                h_runs, f_runs = adapt_ws11_runner_payload(raw_runner, corpus_snapshot=corpus)
                runner_meta = (
                    raw_runner.get("execution_metadata")
                    if isinstance(raw_runner.get("execution_metadata"), Mapping)
                    else {}
                )
                hw_spec = args.hardware_spec if args.hardware_spec is not None else runner_meta.get("hardware_spec")
                inc_emb = (
                    inc_map[args.query_embedding_time_included]
                    if args.query_embedding_time_included != "unknown"
                    else runner_meta.get("includes_query_embedding_time")
                )
            else:
                h_runs = _load_runs_payload(args.hybrid)
                f_runs = _load_runs_payload(args.fts)
                hw_spec = args.hardware_spec
                inc_emb = inc_map[args.query_embedding_time_included]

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
                execution_metadata={
                    "hardware_spec": hw_spec,
                    "includes_query_embedding_time": inc_emb,
                },
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ScoringValidationError) as exc:
            print(json.dumps({"scored": False, "error": str(exc)}, indent=2))
            return 1

        rendered = serialize_adapter_report(report)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(rendered + "\n", encoding="utf-8")
        if args.markdown_out is not None:
            args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_out.write_text(
                render_sprint4_evaluation_report_markdown(
                    report,
                    baseline_label=args.baseline_label,
                    corpus_summary=args.corpus_summary,
                    adjudication_summary=args.adjudication_summary,
                ),
                encoding="utf-8",
            )
        print(rendered)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
