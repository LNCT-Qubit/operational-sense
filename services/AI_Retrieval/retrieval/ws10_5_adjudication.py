"""Sprint 4 WS-10.5 independent label merge, agreement statistics, and third-reviewer adjudication.

Aligned to ``Master Plan v3.1`` §15.6 (p. 21), ``EV-02`` (p. 18), and ``AI Team Task Breakdown`` (p. 2):
  * Merges Ujjwal's ``WS-10.4a`` and Ashi's ``WS-10.4b`` blind label sets.
  * Computes exact-set query agreement, pairwise binary percent agreement, and Cohen's kappa.
  * Detects all disagreements and unresolved queries and enforces third-reviewer resolution
    (distinct from both primary labellers) before marking adjudication complete.
  * Never fabricates human labels or claims completion before ``WS-10.4a`` and ``WS-10.4b`` exist.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .errors import RetrievalError
from .ws10_4a_labeling import (
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
    DEFAULT_SEED_SQL,
    EXPECTED_LABELER_ID,
    PROTOCOL_VERSION,
    SPRINT4_DOCS_DIR,
    LabelingValidationError,
    _scan_forbidden_contamination,
    _split_sql_values,
    apply_review_judgments_to_dataset,
    build_provisional_labeling_dataset,
    canonical_sha256,
    validate_labeling_dataset,
)

EXPECTED_SECOND_LABELER_ID = "Ashi Jain"
DEFAULT_SECOND_CSV_PATH = SPRINT4_DOCS_DIR / "WS-10.4b_Independent_Labels.csv"
_FORBIDDEN_THIRD_REVIEWER_TOKEN_RE = re.compile(r"\b(?:ai|llm|auto|model|seed|bot)\b", re.I)


class AdjudicationError(RetrievalError, ValueError):
    """Raised when WS-10.4a / WS-10.4b merge or third-reviewer adjudication violates invariants."""


def _validate_primary_set(
    dataset: Mapping[str, Any],
    *,
    expected_labeler: str,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
) -> None:
    # Validate with an adjusted labeler_id copy without mutating caller input.
    probe = dict(dataset)
    if probe.get("labeler_id") != expected_labeler:
        raise AdjudicationError(
            f"Expected labeler_id {expected_labeler!r}, got {probe.get('labeler_id')!r}."
        )
    # Reuse WS-10.4a validator logic by normalizing top/query labeler_id on a temporary copy
    # when validating the second labeller (Ashi Jain).
    norm = copy.deepcopy(dict(dataset))
    norm["labeler_id"] = EXPECTED_LABELER_ID
    for q in norm.get("queries", []):
        if isinstance(q, Mapping):
            if q.get("labeler_id") != expected_labeler:
                raise AdjudicationError(
                    f"{q.get('query_id')}: expected labeler_id {expected_labeler!r}, got {q.get('labeler_id')!r}."
                )
            q["labeler_id"] = EXPECTED_LABELER_ID

    validate_labeling_dataset(
        norm,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        require_all_ranking_labeled=False,
    )


def compute_cohens_kappa(
    both_pos: int,
    first_only: int,
    second_only: int,
    both_neg: int,
) -> dict[str, Any]:
    """Compute binary percent agreement and Cohen's kappa over a 2x2 contingency table."""
    total = both_pos + first_only + second_only + both_neg
    if total <= 0:
        return {
            "total_pairs": 0,
            "percent_agreement": None,
            "kappa": None,
            "computable": False,
            "note": "Zero evaluation pairs.",
        }

    p_o = (both_pos + both_neg) / total
    p1_yes = (both_pos + first_only) / total
    p2_yes = (both_pos + second_only) / total
    p1_no = 1.0 - p1_yes
    p2_no = 1.0 - p2_yes
    p_e = (p1_yes * p2_yes) + (p1_no * p2_no)

    if abs(1.0 - p_e) <= 1e-12:
        return {
            "total_pairs": total,
            "both_positive": both_pos,
            "first_only": first_only,
            "second_only": second_only,
            "both_negative": both_neg,
            "percent_agreement": p_o,
            "expected_agreement": p_e,
            "kappa": None,
            "computable": False,
            "note": "Expected chance agreement p_e == 1.0 (degenerate constant labels).",
        }

    kappa = (p_o - p_e) / (1.0 - p_e)
    return {
        "total_pairs": total,
        "both_positive": both_pos,
        "first_only": first_only,
        "second_only": second_only,
        "both_negative": both_neg,
        "percent_agreement": p_o,
        "expected_agreement": p_e,
        "kappa": kappa,
        "computable": True,
        "note": None,
    }


def merge_independent_label_sets(
    first_dataset: Mapping[str, Any],
    second_dataset: Mapping[str, Any],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    first_labeler: str = EXPECTED_LABELER_ID,
    second_labeler: str = EXPECTED_SECOND_LABELER_ID,
    allow_incomplete_preview: bool = False,
    timestamp_utc: Optional[str] = None,
) -> dict[str, Any]:
    """Merge WS-10.4a and WS-10.4b label sets, compute agreement, and log all disagreements."""
    if first_labeler.lower() == second_labeler.lower():
        raise AdjudicationError("First and second labellers must be distinct individuals.")

    _validate_primary_set(
        first_dataset,
        expected_labeler=first_labeler,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
    )
    _validate_primary_set(
        second_dataset,
        expected_labeler=second_labeler,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
    )

    if first_dataset.get("corpus_snapshot_sha256") != second_dataset.get("corpus_snapshot_sha256"):
        raise AdjudicationError("WS-10.4a and WS-10.4b used different corpus_snapshot_sha256 values.")
    if first_dataset.get("query_bank_sha256") != second_dataset.get("query_bank_sha256"):
        raise AdjudicationError("WS-10.4a and WS-10.4b used different query_bank_sha256 values.")

    q1_map = {q["query_id"]: q for q in first_dataset["queries"]}
    q2_map = {q["query_id"]: q for q in second_dataset["queries"]}

    cases_by_class: dict[str, set[str]] = {}
    for c in corpus_snapshot["eligible_cases"]:
        cases_by_class.setdefault(c["equipment_class_id"], set()).add(c["case_reference"])

    both_pos = first_only = second_only = both_neg = 0
    exact_agreements = 0
    disagreements = 0
    incomplete_count = 0

    merged_queries: list[dict[str, Any]] = []
    adjudication_log: list[dict[str, Any]] = []

    for q in query_bank["queries"]:
        qid = q["query_id"]
        r1 = q1_map[qid]
        r2 = q2_map[qid]

        if q["track"] == "behavior":
            merged_queries.append({
                "query_id": qid,
                "query_text": q["query_text"],
                "query_category": q["query_category"],
                "track": "behavior",
                "split": q["split"],
                "equipment_class_id": q["equipment_class_id"],
                "subsystem_name": q["subsystem_name"],
                "adjudication_status": "BEHAVIOR_NON_RANKING",
                "relevant_case_references": [],
                "behavior_expectation": r1.get("behavior_expectation"),
            })
            continue

        s1 = r1.get("labeling_status")
        s2 = r2.get("labeling_status")
        h1 = bool(r1.get("human_reviewed"))
        h2 = bool(r2.get("human_reviewed"))
        if not allow_incomplete_preview:
            if s1 == "PENDING_HUMAN_REVIEW" or not h1:
                raise AdjudicationError(f"{qid}: {first_labeler} review is incomplete ({s1}).")
            if s2 == "PENDING_HUMAN_REVIEW" or not h2:
                raise AdjudicationError(f"{qid}: {second_labeler} review is incomplete ({s2}).")

        rel1 = sorted(set(r1.get("relevant_case_references") or []))
        rel2 = sorted(set(r2.get("relevant_case_references") or []))
        set1, set2 = set(rel1), set(rel2)

        class_pool = cases_by_class.get(q["equipment_class_id"], set())
        if s1 != "PENDING_HUMAN_REVIEW" and s2 != "PENDING_HUMAN_REVIEW":
            for cref in class_pool:
                in1 = cref in set1
                in2 = cref in set2
                if in1 and in2:
                    both_pos += 1
                elif in1 and not in2:
                    first_only += 1
                elif not in1 and in2:
                    second_only += 1
                else:
                    both_neg += 1

        is_pending_any = s1 == "PENDING_HUMAN_REVIEW" or s2 == "PENDING_HUMAN_REVIEW"
        is_unresolved_any = s1 == "UNRESOLVED_AMBIGUOUS" or s2 == "UNRESOLVED_AMBIGUOUS"
        sets_equal = (set1 == set2) and (s1 == "LABELED") and (s2 == "LABELED")

        if is_pending_any:
            incomplete_count += 1
            adj_status = "INCOMPLETE_PENDING_PRIMARY_REVIEW"
            resolved_refs: list[str] = []
        elif sets_equal and not is_unresolved_any:
            exact_agreements += 1
            adj_status = "AGREED"
            resolved_refs = rel1
        else:
            disagreements += 1
            adj_status = "PENDING_THIRD_REVIEWER"
            resolved_refs = []
            adjudication_log.append({
                "query_id": qid,
                "equipment_class_id": q["equipment_class_id"],
                "first_labeler": first_labeler,
                "first_status": s1,
                "first_relevant": rel1,
                "first_notes": r1.get("evidence_notes"),
                "second_labeler": second_labeler,
                "second_status": s2,
                "second_relevant": rel2,
                "second_notes": r2.get("evidence_notes"),
                "resolution_status": "PENDING_THIRD_REVIEWER",
                "third_reviewer_id": None,
                "resolved_relevant_case_references": [],
                "empty_relevance_confirmed": False,
                "resolution_reason": None,
            })

        merged_queries.append({
            "query_id": qid,
            "query_text": q["query_text"],
            "query_category": q["query_category"],
            "track": "ranking",
            "split": q["split"],
            "equipment_class_id": q["equipment_class_id"],
            "subsystem_name": q["subsystem_name"],
            "adjudication_status": adj_status,
            "first_labeler_relevant": rel1,
            "second_labeler_relevant": rel2,
            "relevant_case_references": resolved_refs,
            "empty_relevance_confirmed": (adj_status == "AGREED" and len(resolved_refs) == 0),
            "third_reviewer_id": None,
            "resolution_reason": None,
        })

    ts = timestamp_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    kappa_stats = compute_cohens_kappa(both_pos, first_only, second_only, both_neg)
    n_ranking = sum(1 for q in query_bank["queries"] if q["track"] == "ranking")

    return {
        "artifact_type": "ws10_5_adjudicated_labels",
        "approval_status": "PROVISIONAL_NOT_FROZEN",
        "protocol_version": PROTOCOL_VERSION,
        "query_bank_version": query_bank["query_bank_version"],
        "query_bank_sha256": query_bank["query_bank_sha256"],
        "corpus_snapshot_version": corpus_snapshot["corpus_snapshot_version"],
        "corpus_snapshot_sha256": corpus_snapshot["corpus_snapshot_sha256"],
        "first_labeler": first_labeler,
        "second_labeler": second_labeler,
        "merged_at_utc": ts,
        "ready_for_g3_freeze": (disagreements == 0 and incomplete_count == 0),
        "agreement": {
            "ranking_queries_total": n_ranking,
            "exact_set_agreements": exact_agreements,
            "exact_set_agreement_rate": (exact_agreements / n_ranking) if n_ranking else None,
            "disagreements_or_unresolved": disagreements,
            "incomplete_primary_reviews": incomplete_count,
            "pairwise_binary_kappa": kappa_stats,
        },
        "adjudication_log": adjudication_log,
        "queries": merged_queries,
    }


def apply_third_reviewer_adjudications(
    merged_bundle: Mapping[str, Any],
    decisions: Sequence[Mapping[str, Any]],
    *,
    corpus_snapshot: Mapping[str, Any],
    query_bank: Mapping[str, Any],
    seeded_expected_by_query: Optional[Mapping[str, Sequence[str]]] = None,
) -> dict[str, Any]:
    """Apply third-reviewer decisions to all PENDING_THIRD_REVIEWER queries (Master Plan §15.6)."""
    updated = copy.deepcopy(dict(merged_bundle))
    first_lbl = updated["first_labeler"]
    second_lbl = updated["second_labeler"]

    eligible_by_ref = {c["case_reference"]: c for c in corpus_snapshot["eligible_cases"]}
    bank_by_id = {q["query_id"]: q for q in query_bank["queries"]}

    decisions_by_id: dict[str, Mapping[str, Any]] = {}
    for dec in decisions:
        qid = dec.get("query_id")
        if not qid or qid in decisions_by_id:
            raise AdjudicationError(f"Duplicate or missing query_id in third-reviewer decisions: {qid!r}.")
        decisions_by_id[qid] = dec

    pending_ids = {
        rec["query_id"]
        for rec in updated["queries"]
        if rec["track"] == "ranking" and rec["adjudication_status"] == "PENDING_THIRD_REVIEWER"
    }
    extra_ids = sorted(set(decisions_by_id) - pending_ids)
    if extra_ids:
        raise AdjudicationError(
            f"Third-reviewer decisions contain unexpected or non-disputed query_id entries: {extra_ids}."
        )

    log_by_id = {entry["query_id"]: entry for entry in updated["adjudication_log"]}

    for rec in updated["queries"]:
        if rec["track"] != "ranking":
            continue
        qid = rec["query_id"]
        if rec["adjudication_status"] == "INCOMPLETE_PENDING_PRIMARY_REVIEW":
            raise AdjudicationError(f"{qid}: cannot adjudicate while primary reviews are incomplete.")
        if rec["adjudication_status"] == "AGREED":
            continue

        if qid not in decisions_by_id:
            raise AdjudicationError(f"{qid}: missing third-reviewer adjudication decision.")
        dec = decisions_by_id[qid]

        third = str(dec.get("third_reviewer_id") or "").strip()
        if not third:
            raise AdjudicationError(f"{qid}: third_reviewer_id is required by Master Plan §15.6.")
        if third.lower() in (first_lbl.lower(), second_lbl.lower()):
            raise AdjudicationError(
                f"{qid}: third_reviewer_id ({third!r}) must be distinct from primary labellers ({first_lbl!r}, {second_lbl!r})."
            )
        if _FORBIDDEN_THIRD_REVIEWER_TOKEN_RE.search(third):
            raise AdjudicationError(
                f"{qid}: third_reviewer_id ({third!r}) cannot be a synthetic/automated identifier."
            )

        reason = str(dec.get("resolution_reason") or "").strip()
        if not reason:
            raise AdjudicationError(f"{qid}: resolution_reason is required for third-reviewer adjudication.")

        raw_refs = dec.get("resolved_relevant_case_references")
        if not isinstance(raw_refs, list):
            raise AdjudicationError(f"{qid}: resolved_relevant_case_references must be a list.")

        seen: set[str] = set()
        cleaned_refs: list[str] = []
        q_cls = bank_by_id[qid]["equipment_class_id"]
        for cref in raw_refs:
            if not isinstance(cref, str) or not cref.strip():
                raise AdjudicationError(f"{qid}: invalid case reference {cref!r}.")
            if cref in seen:
                raise AdjudicationError(f"{qid}: duplicate case reference {cref!r}.")
            if cref not in eligible_by_ref:
                raise AdjudicationError(f"{qid}: unknown or ineligible case reference {cref!r}.")
            if eligible_by_ref[cref]["equipment_class_id"] != q_cls:
                raise AdjudicationError(f"{qid}: cross-class case reference {cref!r} for {q_cls}.")
            seen.add(cref)
            cleaned_refs.append(cref)

        empty_conf = bool(dec.get("empty_relevance_confirmed"))
        if not cleaned_refs and not empty_conf:
            raise AdjudicationError(f"{qid}: empty resolved_relevant_case_references requires empty_relevance_confirmed=True.")

        rec["adjudication_status"] = "ADJUDICATED_BY_THIRD_REVIEWER"
        rec["relevant_case_references"] = cleaned_refs
        rec["empty_relevance_confirmed"] = empty_conf
        rec["third_reviewer_id"] = third
        rec["resolution_reason"] = reason

        if qid in log_by_id:
            log_by_id[qid]["resolution_status"] = "ADJUDICATED_BY_THIRD_REVIEWER"
            log_by_id[qid]["third_reviewer_id"] = third
            log_by_id[qid]["resolved_relevant_case_references"] = cleaned_refs
            log_by_id[qid]["empty_relevance_confirmed"] = empty_conf
            log_by_id[qid]["resolution_reason"] = reason

    # Optional post-adjudication count of differences vs. 030 seeded labels (Master Plan §15.6 / EV-02).
    if seeded_expected_by_query is not None:
        changed = 0
        for rec in updated["queries"]:
            if rec["track"] != "ranking":
                continue
            qid = rec["query_id"]
            seed_set = set(seeded_expected_by_query.get(qid, ()))
            if set(rec["relevant_case_references"]) != seed_set:
                changed += 1
        updated["seeded_labels_changed_count"] = changed

    updated["ready_for_g3_freeze"] = all(
        rec["adjudication_status"] in ("AGREED", "ADJUDICATED_BY_THIRD_REVIEWER")
        for rec in updated["queries"]
        if rec["track"] == "ranking"
    )
    updated["adjudicated_bundle_sha256"] = canonical_sha256(updated["queries"])
    return updated


def render_adjudication_report_markdown(merged_bundle: Mapping[str, Any]) -> str:
    """Render reviewer comparison & adjudication summary report (WS-10.5)."""
    ag = merged_bundle["agreement"]
    kp = ag["pairwise_binary_kappa"]
    kappa_str = f"{kp['kappa']:.4f}" if kp.get("computable") else f"N/A ({kp.get('note')})"
    pct_str = f"{kp['percent_agreement'] * 100:.2f}%" if kp.get("percent_agreement") is not None else "N/A"
    seed_chg = merged_bundle.get("seeded_labels_changed_count")
    seed_chg_str = f"`{seed_chg}`" if seed_chg is not None else "`Not compared` *(computed only post-adjudication via seeded_expected_by_query)*"

    lines = [
        "# WS-10.5 — Dual-Labeller Comparison & Third-Reviewer Adjudication Report",
        "",
        f"- **First Labeller (`WS-10.4a`):** `{merged_bundle['first_labeler']}`",
        f"- **Second Labeller (`WS-10.4b`):** `{merged_bundle['second_labeler']}`",
        f"- **Corpus Snapshot:** `{merged_bundle['corpus_snapshot_version']}` (`{merged_bundle['corpus_snapshot_sha256']}`)",
        f"- **Query Bank:** `{merged_bundle['query_bank_version']}` (`{merged_bundle['query_bank_sha256']}`)",
        f"- **Ready for Gate `G3` Freeze:** `{merged_bundle['ready_for_g3_freeze']}`",
        "",
        "## Agreement Summary",
        "",
        f"- Ranking Queries Total: `{ag['ranking_queries_total']}`",
        f"- Exact-Set Agreements: `{ag['exact_set_agreements']}`",
        f"- Disagreements / Unresolved: `{ag['disagreements_or_unresolved']}`",
        f"- Pairwise Binary Percent Agreement: `{pct_str}`",
        f"- Pairwise Cohen's Kappa: `{kappa_str}`",
        f"- Seeded Labels Changed Count (§15.6 / `EV-02`): {seed_chg_str}",
        "",
        "## Adjudication Log",
        "",
        "| Query ID | First (`10.4a`) | Second (`10.4b`) | Status | Third Reviewer | Resolved `R(q)` | Reason |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in merged_bundle.get("adjudication_log", []):
        lines.append(
            f"| `{item['query_id']}` | `{item['first_relevant']}` ({item['first_status']}) | "
            f"`{item['second_relevant']}` ({item['second_status']}) | `{item['resolution_status']}` | "
            f"`{item.get('third_reviewer_id') or 'PENDING'}` | `{item.get('resolved_relevant_case_references')}` | "
            f"{item.get('resolution_reason') or '_Pending_'} |"
        )
    if not merged_bundle.get("adjudication_log"):
        lines.append("| — | — | — | `NO_DISAGREEMENTS` | — | — | 100% exact agreement |")
    lines.append("")
    return "\n".join(lines)


def validate_adjudicated_bundle(
    bundle: Mapping[str, Any],
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    require_ready_for_g3: bool = True,
) -> dict[str, Any]:
    """Validate structural, snapshot, eligibility, and third-reviewer invariants of a WS-10.5 bundle."""
    if bundle.get("artifact_type") != "ws10_5_adjudicated_labels":
        raise AdjudicationError(f"Invalid artifact_type: {bundle.get('artifact_type')!r}.")
    if bundle.get("query_bank_sha256") != query_bank.get("query_bank_sha256"):
        raise AdjudicationError("WS-10.5 query_bank_sha256 does not match query_bank.")
    if bundle.get("corpus_snapshot_sha256") != corpus_snapshot.get("corpus_snapshot_sha256"):
        raise AdjudicationError("WS-10.5 corpus_snapshot_sha256 does not match corpus_snapshot.")

    first_lbl = str(bundle.get("first_labeler") or "").strip()
    second_lbl = str(bundle.get("second_labeler") or "").strip()
    if not first_lbl or not second_lbl or first_lbl.lower() == second_lbl.lower():
        raise AdjudicationError("WS-10.5 requires two distinct non-empty primary labellers.")

    queries = bundle.get("queries")
    if not isinstance(queries, list):
        raise AdjudicationError("WS-10.5 bundle['queries'] must be a list.")
    if (
        bundle.get("adjudicated_bundle_sha256") is not None
        and bundle.get("adjudicated_bundle_sha256") != canonical_sha256(queries)
    ):
        raise AdjudicationError("WS-10.5 adjudicated_bundle_sha256 does not match queries payload (tampered or stale bundle).")

    bank_by_id = {q["query_id"]: q for q in query_bank["queries"]}
    eligible_by_ref = {c["case_reference"]: c for c in corpus_snapshot["eligible_cases"]}
    seen: set[str] = set()
    agreed_count = adjudicated_count = pending_count = behavior_count = 0

    for rec in queries:
        qid = rec.get("query_id")
        if qid not in bank_by_id:
            raise AdjudicationError(f"Unknown query_id {qid!r} in WS-10.5 bundle.")
        if qid in seen:
            raise AdjudicationError(f"Duplicate query_id {qid!r} in WS-10.5 bundle.")
        seen.add(qid)
        q_meta = bank_by_id[qid]
        status = rec.get("adjudication_status")
        if q_meta["track"] == "behavior":
            if status != "BEHAVIOR_NON_RANKING" or rec.get("relevant_case_references") != []:
                raise AdjudicationError(f"{qid}: invalid behavior record state in WS-10.5 bundle.")
            behavior_count += 1
            continue

        refs = rec.get("relevant_case_references")
        if not isinstance(refs, list) or len(refs) != len(set(refs)):
            raise AdjudicationError(f"{qid}: relevant_case_references must be a duplicate-free list.")
        for cref in refs:
            if cref not in eligible_by_ref:
                raise AdjudicationError(f"{qid}: unknown or ineligible case_reference {cref!r}.")
            if eligible_by_ref[cref]["equipment_class_id"] != q_meta["equipment_class_id"]:
                raise AdjudicationError(f"{qid}: cross-class case_reference {cref!r}.")

        if status == "AGREED":
            agreed_count += 1
        elif status == "ADJUDICATED_BY_THIRD_REVIEWER":
            third = str(rec.get("third_reviewer_id") or "").strip()
            if not third or third.lower() in (first_lbl.lower(), second_lbl.lower()) or _FORBIDDEN_THIRD_REVIEWER_TOKEN_RE.search(third):
                raise AdjudicationError(f"{qid}: invalid third_reviewer_id {third!r}.")
            if not str(rec.get("resolution_reason") or "").strip():
                raise AdjudicationError(f"{qid}: missing resolution_reason.")
            adjudicated_count += 1
        elif status in ("PENDING_THIRD_REVIEWER", "INCOMPLETE_PENDING_PRIMARY_REVIEW"):
            pending_count += 1
        else:
            raise AdjudicationError(f"{qid}: unknown adjudication_status {status!r}.")

        if status in ("AGREED", "ADJUDICATED_BY_THIRD_REVIEWER") and not refs and not rec.get("empty_relevance_confirmed"):
            raise AdjudicationError(f"{qid}: empty relevant_case_references requires empty_relevance_confirmed=True.")

    missing = sorted(set(bank_by_id) - seen)
    if missing:
        raise AdjudicationError(f"WS-10.5 bundle is missing query_id entries: {missing}.")

    ready = pending_count == 0
    if require_ready_for_g3 and not ready:
        raise AdjudicationError(
            f"WS-10.5 bundle has {pending_count} unresolved/incomplete ranking queries; not ready for Gate G3."
        )

    return {
        "valid": True,
        "ready_for_g3_freeze": ready,
        "counts": {
            "total": len(seen),
            "agreed": agreed_count,
            "adjudicated_by_third_reviewer": adjudicated_count,
            "pending_or_incomplete": pending_count,
            "behavior_non_ranking": behavior_count,
        },
    }


def build_third_reviewer_decision_template(merged_bundle: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Create an empty third-reviewer decision scaffold for every disputed/unresolved query (no fabricated decisions)."""
    out: list[dict[str, Any]] = []
    for entry in merged_bundle.get("adjudication_log", []):
        if entry.get("resolution_status") != "PENDING_THIRD_REVIEWER":
            continue
        out.append({
            "query_id": entry["query_id"],
            "equipment_class_id": entry.get("equipment_class_id"),
            "first_labeler_relevant": list(entry.get("first_relevant") or []),
            "second_labeler_relevant": list(entry.get("second_relevant") or []),
            "third_reviewer_id": "",
            "resolved_relevant_case_references": [],
            "empty_relevance_confirmed": False,
            "resolution_reason": "",
        })
    return out


REQUIRED_SECOND_CSV_COLUMNS = (
    "query_id",
    "case_id",
    "relevance_label",
    "rationale",
    "labeler_id",
    "labeled_at_utc",
)


def load_second_labeler_csv(
    csv_path: Path,
    *,
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    allow_incomplete_preview: bool = False,
) -> dict[str, Any]:
    """Load Ashi's WS-10.4b CSV into a WS-10.4a-compatible dataset for WS-10.5 merge.

    Accepts ``RELEVANT`` / ``1``, ``EMPTY_RELEVANT`` / ``0``, and ``UNRESOLVED``.
    Fails closed on header-only CSVs, mismatched snapshot/labeler provenance,
    mixed per-query statuses, or missing ranking queries unless previewing.
    """
    path = Path(csv_path)
    if not path.exists():
        raise AdjudicationError(f"Second-reviewer CSV not found: {path}")

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise AdjudicationError(f"Second-reviewer CSV is missing a header row: {path}")
            fieldnames = [f.strip() for f in reader.fieldnames]
            missing_cols = [col for col in REQUIRED_SECOND_CSV_COLUMNS if col not in fieldnames]
            if missing_cols:
                raise AdjudicationError(f"Second-reviewer CSV missing columns {missing_cols}: {path}")
            rows = [
                {k.strip(): (v or "").strip() for k, v in raw.items() if k is not None}
                for raw in reader
                if any((v or "").strip() for v in raw.values())
            ]
    except UnicodeDecodeError as exc:
        raise AdjudicationError(
            f"Second-reviewer CSV contains invalid UTF-8 bytes ({path}): {exc}"
        ) from exc

    if not rows:
        raise AdjudicationError(f"Second-reviewer CSV has 0 label rows (header-only): {path}")

    queries_by_id = {q["query_id"]: q for q in query_bank["queries"]}
    eligible_refs = {c["case_reference"] for c in corpus_snapshot.get("eligible_cases", [])}
    grouped: dict[str, dict[str, Any]] = {}
    labeler_ids: set[str] = set()

    for idx, row in enumerate(rows, start=2):
        _scan_forbidden_contamination(row, f"ws10_4b_csv_row[{idx}]")
        qid = row.get("query_id", "")
        if qid not in queries_by_id:
            raise AdjudicationError(f"Row {idx}: unknown query_id {qid!r} in WS-10.4b CSV.")
        if queries_by_id[qid].get("track") != "ranking":
            raise AdjudicationError(f"Row {idx}: behavior query {qid} cannot be assigned ranking CSV labels.")
        labeler = row.get("labeler_id", "")
        if not labeler or labeler.lower() == EXPECTED_LABELER_ID.lower():
            raise AdjudicationError(
                f"Row {idx}: WS-10.4b CSV labeler_id {labeler!r} must be an independent non-Ujjwal reviewer."
            )
        labeler_ids.add(labeler)

        raw_label = row.get("relevance_label", "").upper()
        case_ref = row.get("case_id", "")
        if raw_label in {"RELEVANT", "1"}:
            norm_label = "RELEVANT"
            is_pair_exclusion = False
        elif raw_label == "EMPTY_RELEVANT":
            norm_label = "EMPTY_RELEVANT"
            is_pair_exclusion = False
        elif raw_label in {"0", "NOT_RELEVANT"}:
            if case_ref:
                norm_label = "NOT_RELEVANT_PAIR"
                is_pair_exclusion = True
            else:
                norm_label = "EMPTY_RELEVANT"
                is_pair_exclusion = False
        elif raw_label == "UNRESOLVED":
            norm_label = "UNRESOLVED"
            is_pair_exclusion = False
        else:
            raise AdjudicationError(
                f"Row {idx} ({qid}): unsupported relevance_label {row.get('relevance_label')!r}; "
                "expected RELEVANT/1, EMPTY_RELEVANT, NOT_RELEVANT/0, or UNRESOLVED."
            )

        if norm_label == "RELEVANT":
            if not case_ref or case_ref not in eligible_refs:
                raise AdjudicationError(
                    f"Row {idx} ({qid}): RELEVANT row must name an eligible case_reference; got {case_ref!r}."
                )
        elif case_ref and case_ref not in eligible_refs:
            raise AdjudicationError(f"Row {idx} ({qid}): unknown case_id {case_ref!r}.")

        rationale = row.get("rationale", "")
        if not rationale:
            raise AdjudicationError(f"Row {idx} ({qid}): rationale is required for auditability.")

        bucket = grouped.setdefault(
            qid,
            {
                "statuses": set(),
                "has_pair_exclusions": False,
                "relevant": [],
                "non_relevant": [],
                "rationales": [],
                "timestamps": [],
            },
        )
        if is_pair_exclusion:
            bucket["has_pair_exclusions"] = True
        else:
            bucket["statuses"].add(norm_label)
        if norm_label == "RELEVANT" and case_ref not in bucket["relevant"]:
            bucket["relevant"].append(case_ref)
        elif case_ref and case_ref not in bucket["non_relevant"]:
            bucket["non_relevant"].append(case_ref)
        if rationale not in bucket["rationales"]:
            bucket["rationales"].append(rationale)
        if row.get("labeled_at_utc"):
            bucket["timestamps"].append(row["labeled_at_utc"])

    if len(labeler_ids) != 1:
        raise AdjudicationError(f"WS-10.4b CSV must have exactly one consistent labeler_id; got {sorted(labeler_ids)}.")
    second_labeler = next(iter(labeler_ids))

    missing_ranking = [
        q["query_id"]
        for q in query_bank["queries"]
        if q.get("track") == "ranking" and q["query_id"] not in grouped
    ]
    if missing_ranking and not allow_incomplete_preview:
        raise AdjudicationError(
            f"WS-10.4b CSV is incomplete; missing ranking queries: {missing_ranking}."
        )

    review_judgments: dict[str, dict[str, Any]] = {}
    latest_ts: Optional[str] = None
    for q in query_bank["queries"]:
        if q.get("track") != "ranking":
            continue
        qid = q["query_id"]
        bucket = grouped.get(qid)
        if bucket is None:
            review_judgments[qid] = {
                "query_id": qid,
                "decision": "PENDING",
                "relevant_case_references": [],
                "partially_relevant_case_references": [],
                "reason": "",
                "human_reviewed": False,
            }
            continue
        statuses = set(bucket["statuses"])
        if not statuses and bucket["has_pair_exclusions"]:
            statuses.add("EMPTY_RELEVANT")
        if len(statuses) > 1:
            raise AdjudicationError(
                f"Query {qid} mixes incompatible CSV statuses {sorted(statuses)} in {path}."
            )
        status = next(iter(statuses))
        if bucket["timestamps"]:
            latest_ts = bucket["timestamps"][-1]
        review_judgments[qid] = {
            "query_id": qid,
            "decision": status,
            "relevant_case_references": bucket["relevant"] if status == "RELEVANT" else [],
            "partially_relevant_case_references": bucket["non_relevant"],
            "reason": " | ".join(bucket["rationales"]),
            "human_reviewed": True,
        }

    base_ds = build_provisional_labeling_dataset(query_bank, corpus_snapshot)
    converted, _ = apply_review_judgments_to_dataset(
        base_ds,
        review_judgments,
        query_bank=query_bank,
        corpus_snapshot=corpus_snapshot,
        timestamp_utc=latest_ts,
    )
    converted["workstream"] = "WS-10.4b"
    converted["approval_status"] = "INDEPENDENT_LABEL_CSV_IMPORT"
    converted["labeler_id"] = second_labeler
    for rec in converted["queries"]:
        rec["labeler_id"] = second_labeler
        if rec.get("human_reviewed"):
            rec["label_source"] = "ashi_ws10_4b_csv_import"
    return converted


def extract_seed_expected_for_adjudication(
    seed_sql_path: Path = DEFAULT_SEED_SQL,
) -> dict[str, list[str]]:
    """Extract seeded expected_case_references strictly for post-adjudication diff counting (§15.6 / EV-02)."""
    sql = Path(seed_sql_path).read_text(encoding="utf-8")
    sec5_idx = sql.find("-- 5. Sprint 4 Held-Out Benchmark Queries")
    if sec5_idx < 0:
        raise AdjudicationError("Section 5 sprint4_eval_query block not found in seed SQL.")
    sec5_sql = sql[sec5_idx:]
    pat = re.compile(
        r"INSERT INTO sprint4_eval_query\s*\((.*?)\)\s*VALUES\s*\((.*?)\)\s*ON CONFLICT",
        re.S,
    )
    case_ref_re = re.compile(r"\bCASE-[A-Z]+-\d{3}\b")
    out: dict[str, list[str]] = {}
    for m in pat.finditer(sec5_sql):
        cols = [c.strip() for c in m.group(1).split(",")]
        vals = _split_sql_values(m.group(2))
        if len(cols) != len(vals):
            raise AdjudicationError(f"Column/value mismatch in sprint4_eval_query: {len(cols)} vs {len(vals)}")
        rec = dict(zip(cols, vals))
        qid = rec.get("query_id")
        if qid:
            out[qid] = sorted(set(case_ref_re.findall(rec.get("expected_case_references") or "")))
    return out


def _write_json(path: Path, payload: Mapping[str, Any] | Sequence[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def check_ws10_5_readiness(
    *,
    first_labels_path: Path = DEFAULT_LABELS_PATH,
    second_labels_json_path: Optional[Path] = None,
    second_labels_csv_path: Path = DEFAULT_SECOND_CSV_PATH,
    query_bank_path: Path = DEFAULT_QUERY_BANK_PATH,
    corpus_snapshot_path: Path = DEFAULT_CORPUS_SNAPSHOT_PATH,
) -> dict[str, Any]:
    """Check whether WS-10.4a and WS-10.4b inputs are both complete for WS-10.5 merge."""
    qbank = json.loads(Path(query_bank_path).read_text(encoding="utf-8"))
    corpus = json.loads(Path(corpus_snapshot_path).read_text(encoding="utf-8"))
    blockers: list[str] = []

    first_ready = False
    first_counts: Optional[dict[str, Any]] = None
    try:
        first_ds = json.loads(Path(first_labels_path).read_text(encoding="utf-8"))
        val = validate_labeling_dataset(
            first_ds,
            query_bank=qbank,
            corpus_snapshot=corpus,
            require_all_ranking_labeled=True,
        )
        first_ready = bool(val["ready_for_ws10_5_adjudication"])
        first_counts = dict(val["counts"])
    except (OSError, json.JSONDecodeError, LabelingValidationError) as exc:
        blockers.append(f"WS-10.4a first-pass labels incomplete/invalid: {exc}")

    second_ready = False
    second_source = str(second_labels_json_path or second_labels_csv_path)
    try:
        if second_labels_json_path is not None:
            second_ds = json.loads(Path(second_labels_json_path).read_text(encoding="utf-8"))
            _validate_primary_set(
                second_ds,
                expected_labeler=str(second_ds.get("labeler_id") or EXPECTED_SECOND_LABELER_ID),
                query_bank=qbank,
                corpus_snapshot=corpus,
            )
        else:
            second_ds = load_second_labeler_csv(
                second_labels_csv_path,
                query_bank=qbank,
                corpus_snapshot=corpus,
                allow_incomplete_preview=False,
            )
        incomplete_second = [
            q["query_id"]
            for q in second_ds["queries"]
            if q.get("track") == "ranking" and (q.get("labeling_status") != "LABELED" or q.get("human_reviewed") is not True)
        ]
        if incomplete_second:
            raise AdjudicationError(f"WS-10.4b incomplete on queries: {incomplete_second}")
        second_ready = True
    except (OSError, json.JSONDecodeError, AdjudicationError, LabelingValidationError) as exc:
        blockers.append(f"WS-10.4b second-reviewer labels incomplete/missing ({second_source}): {exc}")

    return {
        "ws10_5_merge_ready": first_ready and second_ready and len(blockers) == 0,
        "first_labeler_ready": first_ready,
        "first_labeler_counts": first_counts,
        "second_labeler_ready": second_ready,
        "second_labeler_source": second_source,
        "third_reviewer_rule": "Must be a distinct human reviewer (neither Ujjwal Pandey nor Ashi Jain) if any disagreement or UNRESOLVED occurs.",
        "blockers": blockers,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_ready = sub.add_parser("check-readiness", help="Check whether WS-10.4a and WS-10.4b inputs are ready for WS-10.5 merge")
    p_ready.add_argument("--first", type=Path, default=DEFAULT_LABELS_PATH)
    ready_sec = p_ready.add_mutually_exclusive_group(required=False)
    ready_sec.add_argument("--second", type=Path, default=None)
    ready_sec.add_argument("--second-csv", type=Path, default=DEFAULT_SECOND_CSV_PATH)
    p_ready.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_ready.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)

    p_merge = sub.add_parser("merge", help="Merge WS-10.4a and WS-10.4b label files and log disagreements")
    p_merge.add_argument("--first", type=Path, default=DEFAULT_LABELS_PATH)
    second_group = p_merge.add_mutually_exclusive_group(required=True)
    second_group.add_argument("--second", type=Path, default=None)
    second_group.add_argument("--second-csv", type=Path, default=None)
    p_merge.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_merge.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_merge.add_argument("--out", type=Path, required=True)
    p_merge.add_argument("--report-out", type=Path, default=None)
    p_merge.add_argument("--decisions-template-out", type=Path, default=None)
    p_merge.add_argument("--allow-incomplete-preview", action="store_true")

    p_adj = sub.add_parser("adjudicate", help="Apply distinct third-reviewer decisions to a merged WS-10.5 bundle")
    p_adj.add_argument("--merged", type=Path, required=True)
    p_adj.add_argument("--decisions", type=Path, required=True)
    p_adj.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_adj.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_adj.add_argument(
        "--compare-seed-sql",
        type=Path,
        default=None,
        help="Optional 030 seed SQL to compute post-adjudication seeded_labels_changed_count (§15.6 / EV-02; never use pre-lock)",
    )
    p_adj.add_argument("--out", type=Path, required=True)
    p_adj.add_argument("--report-out", type=Path, default=None)

    p_val = sub.add_parser("validate", help="Validate a WS-10.5 merged/adjudicated bundle")
    p_val.add_argument("--bundle", type=Path, required=True)
    p_val.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_val.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_val.add_argument("--require-complete", action="store_true")

    p_val2 = sub.add_parser(
        "validate-second-csv",
        help="Validate Ashi's WS-10.4b CSV independently without reading Ujjwal's WS-10.4a labels (strictly blind)",
    )
    p_val2.add_argument("--second-csv", type=Path, default=DEFAULT_SECOND_CSV_PATH)
    p_val2.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    p_val2.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    p_val2.add_argument("--allow-incomplete", action="store_true")

    args = parser.parse_args(argv)
    try:
        qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
        corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
        if args.command == "check-readiness":
            rep = check_ws10_5_readiness(
                first_labels_path=args.first,
                second_labels_json_path=args.second,
                second_labels_csv_path=args.second_csv,
                query_bank_path=args.query_bank,
                corpus_snapshot_path=args.corpus,
            )
            print(json.dumps(rep, indent=2))
            return 0 if rep["ws10_5_merge_ready"] else 1
        if args.command == "merge":
            first_ds = json.loads(Path(args.first).read_text(encoding="utf-8"))
            if args.second_csv is not None:
                second_ds = load_second_labeler_csv(
                    args.second_csv,
                    query_bank=qbank,
                    corpus_snapshot=corpus,
                    allow_incomplete_preview=args.allow_incomplete_preview,
                )
            else:
                second_ds = json.loads(Path(args.second).read_text(encoding="utf-8"))
            merged = merge_independent_label_sets(
                first_ds,
                second_ds,
                query_bank=qbank,
                corpus_snapshot=corpus,
                second_labeler=str(second_ds.get("labeler_id") or EXPECTED_SECOND_LABELER_ID),
                allow_incomplete_preview=args.allow_incomplete_preview,
            )
            _write_json(args.out, merged)
            if args.report_out is not None:
                args.report_out.parent.mkdir(parents=True, exist_ok=True)
                args.report_out.write_text(render_adjudication_report_markdown(merged), encoding="utf-8")
            if args.decisions_template_out is not None:
                _write_json(args.decisions_template_out, build_third_reviewer_decision_template(merged))
            print(json.dumps({"merged": True, "out": str(args.out), "agreement": merged["agreement"], "ready_for_g3_freeze": merged["ready_for_g3_freeze"]}, indent=2))
            return 0
        if args.command == "adjudicate":
            merged_ds = json.loads(Path(args.merged).read_text(encoding="utf-8"))
            dec_raw = json.loads(Path(args.decisions).read_text(encoding="utf-8"))
            decisions = dec_raw["decisions"] if isinstance(dec_raw, Mapping) else dec_raw
            seeded_map: Optional[dict[str, list[str]]] = None
            if args.compare_seed_sql is not None:
                seeded_map = extract_seed_expected_for_adjudication(args.compare_seed_sql)
            final = apply_third_reviewer_adjudications(
                merged_ds,
                decisions,
                corpus_snapshot=corpus,
                query_bank=qbank,
                seeded_expected_by_query=seeded_map,
            )
            _write_json(args.out, final)
            if args.report_out is not None:
                args.report_out.parent.mkdir(parents=True, exist_ok=True)
                args.report_out.write_text(render_adjudication_report_markdown(final), encoding="utf-8")
            print(json.dumps({"adjudicated": True, "out": str(args.out), "ready_for_g3_freeze": final["ready_for_g3_freeze"], "seeded_labels_changed_count": final.get("seeded_labels_changed_count")}, indent=2))
            return 0
        if args.command == "validate":
            bundle = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
            summary = validate_adjudicated_bundle(
                bundle,
                query_bank=qbank,
                corpus_snapshot=corpus,
                require_ready_for_g3=args.require_complete,
            )
            print(json.dumps(summary, indent=2))
            return 0
        if args.command == "validate-second-csv":
            converted = load_second_labeler_csv(
                args.second_csv,
                query_bank=qbank,
                corpus_snapshot=corpus,
                allow_incomplete_preview=args.allow_incomplete,
            )
            ranking_rows = [q for q in converted["queries"] if q.get("track") == "ranking"]
            labeled = [q for q in ranking_rows if q.get("labeling_status") == "LABELED" and q.get("human_reviewed") is True]
            unresolved = [q["query_id"] for q in ranking_rows if q.get("labeling_status") == "UNRESOLVED_AMBIGUOUS"]
            pending = [q["query_id"] for q in ranking_rows if q.get("labeling_status") == "PENDING_HUMAN_REVIEW"]
            empty_rel = [q["query_id"] for q in labeled if q.get("empty_relevance_confirmed") is True]
            print(json.dumps({
                "valid": True,
                "labeler_id": converted["labeler_id"],
                "second_csv": str(args.second_csv),
                "total_ranking_queries": len(ranking_rows),
                "labeled_queries": len(labeled),
                "empty_relevant_queries": empty_rel,
                "unresolved_queries": unresolved,
                "pending_queries": pending,
                "ready_for_ws10_5_merge": len(pending) == 0,
            }, indent=2))
            return 0
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, AdjudicationError, LabelingValidationError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
