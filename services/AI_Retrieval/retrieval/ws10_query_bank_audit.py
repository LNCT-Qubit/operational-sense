"""Sprint 4 WS-10.2 / WS-10.3 query bank audit & seed-vs-draft comparison tool.

Checks query-to-corpus compatibility, leakage (CASE-* IDs, Dev-vs-Test near duplicates),
subsystem coverage, and exact differences between the seeded ``sprint4_eval_query`` pool in
``030_seed_kb_v2_adapted.sql`` and ``WS-10.3_Query_Bank_Draft.md`` — WITHOUT ever exposing
seeded ``expected_case_references`` into reports or blind-labeling inputs.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .ws10_4a_labeling import (
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_QUERY_BANK_PATH,
    DEFAULT_SEED_SQL,
    _split_sql_values,
)

_CASE_REF_RE = re.compile(r"\bCASE-[A-Z]+-\d{3}\b")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def extract_seed_query_metadata_without_answers(
    seed_sql_path: Path = DEFAULT_SEED_SQL,
) -> list[dict[str, Any]]:
    """Parse ``sprint4_eval_query`` metadata from 030 seed SQL while stripping expected_case_references."""
    sql = Path(seed_sql_path).read_text(encoding="utf-8")
    sec5_idx = sql.find("-- 5. Sprint 4 Held-Out Benchmark Queries")
    if sec5_idx < 0:
        raise ValueError("Section 5 sprint4_eval_query block not found in seed SQL.")
    sec5_sql = sql[sec5_idx:]

    pat = re.compile(
        r"INSERT INTO sprint4_eval_query\s*\((.*?)\)\s*VALUES\s*\((.*?)\)\s*ON CONFLICT",
        re.S,
    )
    rows: list[dict[str, Any]] = []
    for m in pat.finditer(sec5_sql):
        cols = [c.strip() for c in m.group(1).split(",")]
        vals = _split_sql_values(m.group(2))
        if len(cols) != len(vals):
            raise ValueError(f"Column/value mismatch in sprint4_eval_query: {len(cols)} vs {len(vals)}")
        rec = dict(zip(cols, vals))
        qtext = rec.get("query_text") or ""
        rows.append({
            "query_id": rec["query_id"],
            "query_category": rec.get("query_category"),
            "equipment_class_id": rec.get("equipment_class_id"),
            "subsystem_name": rec.get("subsystem_name"),
            "query_text": qtext,
            "contains_case_id_leak": bool(_CASE_REF_RE.search(qtext)),
            "leaked_case_ids": sorted(_CASE_REF_RE.findall(qtext)),
        })
    rows.sort(key=lambda r: r["query_id"])
    return rows


def _token_set(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _ngrams(tokens: Sequence[str], n: int = 6) -> set[tuple[str, ...]]:
    if len(tokens) < n:
        return set()
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def audit_query_bank(
    query_bank: Mapping[str, Any],
    corpus_snapshot: Mapping[str, Any],
    *,
    seed_sql_path: Path = DEFAULT_SEED_SQL,
    dev_test_similarity_warn_threshold: float = 0.55,
    copy_ngram_size: int = 6,
) -> dict[str, Any]:
    """Run structural, leakage, balance, anti-copy, compatibility, and seed-vs-draft diff audit."""
    queries = list(query_bank["queries"])
    eligible_cases = list(corpus_snapshot["eligible_cases"])
    seed_queries = extract_seed_query_metadata_without_answers(seed_sql_path)
    seed_by_id = {q["query_id"]: q for q in seed_queries}

    eligible_by_class: dict[str, list[dict[str, Any]]] = {}
    eligible_by_class_sub: dict[tuple[str, str], list[dict[str, Any]]] = {}
    all_subsystems_by_class: dict[str, set[str]] = {}
    corpus_ngrams_by_class: dict[str, list[tuple[str, set[tuple[str, ...]]]]] = {}
    for c in eligible_cases:
        cls = c["equipment_class_id"]
        sub = c["subsystem_name"]
        eligible_by_class.setdefault(cls, []).append(c)
        if sub:
            eligible_by_class_sub.setdefault((cls, sub), []).append(c)
            all_subsystems_by_class.setdefault(cls, set()).add(sub)
        case_spans: set[tuple[str, ...]] = set()
        for fld in ("symptom_text", "symptom_structured", "primary_suspected_cause", "corrective_action_text"):
            toks = _TOKEN_RE.findall(str(c.get(fld) or "").lower())
            case_spans |= _ngrams(toks, copy_ngram_size)
        corpus_ngrams_by_class.setdefault(cls, []).append((c["case_reference"], case_spans))

    seen_texts: dict[str, str] = {}
    duplicate_texts: list[tuple[str, str]] = []
    draft_case_leaks: list[dict[str, Any]] = []
    contiguous_copy_leaks: list[dict[str, Any]] = []
    unsupported_ranking_queries: list[dict[str, Any]] = []
    unknown_subsystems: list[dict[str, Any]] = []
    seed_vs_draft_diffs: list[dict[str, Any]] = []

    covered_ranking_subsystems: set[tuple[str, str]] = set()
    dev_queries = [q for q in queries if q["split"] == "Dev"]
    test_queries = [q for q in queries if q["split"] == "Test"]

    for q in queries:
        qid = q["query_id"]
        qtext = q["query_text"]
        norm_text = " ".join(qtext.lower().split())
        if norm_text in seen_texts:
            duplicate_texts.append((seen_texts[norm_text], qid))
        else:
            seen_texts[norm_text] = qid

        leaks = sorted(_CASE_REF_RE.findall(qtext))
        if leaks:
            draft_case_leaks.append({"query_id": qid, "leaked_case_ids": leaks})

        cls = q["equipment_class_id"]
        q_grams = _ngrams(_TOKEN_RE.findall(qtext.lower()), copy_ngram_size)
        if q_grams:
            for cref, c_grams in corpus_ngrams_by_class.get(cls, []):
                shared = q_grams & c_grams
                if shared:
                    contiguous_copy_leaks.append({
                        "query_id": qid,
                        "case_reference": cref,
                        "shared_ngram": " ".join(sorted(shared)[0]),
                    })

        sub = q.get("subsystem_name")
        if sub is not None and sub not in all_subsystems_by_class.get(cls, set()):
            unknown_subsystems.append({"query_id": qid, "equipment_class_id": cls, "subsystem_name": sub})

        if q["track"] == "ranking":
            if sub is not None:
                covered_ranking_subsystems.add((cls, sub))
                pool = eligible_by_class_sub.get((cls, sub), [])
            else:
                pool = eligible_by_class.get(cls, [])
            if not pool:
                unsupported_ranking_queries.append({
                    "query_id": qid,
                    "equipment_class_id": cls,
                    "subsystem_name": sub,
                })

        sq = seed_by_id.get(qid)
        if sq:
            changed_fields: list[str] = []
            if sq["equipment_class_id"] != cls:
                changed_fields.append("equipment_class_id")
            if sq["subsystem_name"] != sub:
                changed_fields.append("subsystem_name")
            if sq["query_text"] != qtext:
                changed_fields.append("query_text")
            if changed_fields:
                seed_vs_draft_diffs.append({
                    "query_id": qid,
                    "changed_fields": changed_fields,
                    "seed_subsystem": sq["subsystem_name"],
                    "draft_subsystem": sub,
                    "seed_had_case_leak": sq["contains_case_id_leak"],
                    "draft_has_case_leak": bool(leaks),
                })

    uncovered_corpus_subsystems = sorted(
        f"{cls} :: {sub}"
        for (cls, sub) in eligible_by_class_sub
        if (cls, sub) not in covered_ranking_subsystems
    )

    high_dev_test_overlap: list[dict[str, Any]] = []
    for dq in dev_queries:
        d_toks = _token_set(dq["query_text"])
        for tq in test_queries:
            if dq["equipment_class_id"] != tq["equipment_class_id"]:
                continue
            sim = _jaccard(d_toks, _token_set(tq["query_text"]))
            if sim >= dev_test_similarity_warn_threshold:
                high_dev_test_overlap.append({
                    "dev_query_id": dq["query_id"],
                    "test_query_id": tq["query_id"],
                    "jaccard_similarity": round(sim, 4),
                })

    seed_leaks = [
        {"query_id": sq["query_id"], "leaked_case_ids": sq["leaked_case_ids"]}
        for sq in seed_queries
        if sq["contains_case_id_leak"]
    ]

    actual_counts = {
        "total": len(queries),
        "ranking": sum(1 for q in queries if q["track"] == "ranking"),
        "behavior": sum(1 for q in queries if q["track"] == "behavior"),
        "dev": len(dev_queries),
        "test": len(test_queries),
        "omitted_subsystem": sum(1 for q in queries if q.get("subsystem_name") is None),
        "by_class": {
            cls: sum(1 for q in queries if q["equipment_class_id"] == cls)
            for cls in ("EQ-PUMP", "EQ-MOTOR", "EQ-COMP")
        },
    }
    expected_balance_ok = (
        actual_counts["total"] == 40
        and actual_counts["ranking"] == 32
        and actual_counts["behavior"] == 8
        and actual_counts["dev"] == 8
        and actual_counts["test"] == 32
        and actual_counts["by_class"] == {"EQ-PUMP": 13, "EQ-MOTOR": 15, "EQ-COMP": 12}
        and not ({q["query_id"] for q in dev_queries} & {q["query_id"] for q in test_queries})
    )

    return {
        "audit_status": "OK",
        "approval_status": query_bank.get("approval_status", "DRAFT_PENDING_OD07"),
        "seed_count": len(seed_queries),
        "draft_count": len(queries),
        "counts": actual_counts,
        "expected_balance_ok": expected_balance_ok,
        "checks": {
            "duplicate_texts": duplicate_texts,
            "draft_case_id_leaks": draft_case_leaks,
            "contiguous_corpus_copy_leaks": contiguous_copy_leaks,
            "seed_case_id_leaks": seed_leaks,
            "unknown_subsystems": unknown_subsystems,
            "unsupported_ranking_queries": unsupported_ranking_queries,
            "uncovered_corpus_subsystems": uncovered_corpus_subsystems,
            "high_dev_test_overlap": high_dev_test_overlap,
        },
        "od07_differences_requiring_signoff": {
            "total_queries_modified_vs_030_seed": len(seed_vs_draft_diffs),
            "omitted_subsystem_probes": [q["query_id"] for q in queries if q.get("subsystem_name") is None],
            "uncovered_corpus_subsystems": uncovered_corpus_subsystems,
            "per_query_changes": seed_vs_draft_diffs,
        },
        "clean_for_od07_review": (
            expected_balance_ok
            and not duplicate_texts
            and not draft_case_leaks
            and not contiguous_copy_leaks
            and not unknown_subsystems
            and not unsupported_ranking_queries
            and not high_dev_test_overlap
        ),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    parser.add_argument("--seed-sql", type=Path, default=DEFAULT_SEED_SQL)
    args = parser.parse_args(argv)

    qbank = json.loads(Path(args.query_bank).read_text(encoding="utf-8"))
    corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
    report = audit_query_bank(qbank, corpus, seed_sql_path=args.seed_sql)
    print(json.dumps(report, indent=2))
    return 0 if report["clean_for_od07_review"] else 1


if __name__ == "__main__":
    sys.exit(main())
