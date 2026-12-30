"""Sprint 4 WS-10.6 retrieval scoring, EV-03 candidate parity, and paired statistics.

Pure, deterministic scoring module aligned to ``docs/sprint-4 Ai Retrival/WS-10.1_Evaluation_Protocol.md``
(v1.2.0-draft) and ``docs/sprint-4 Ai Retrival/WS-10.2_Query_Set_Plan.md``.

Pending OD-06 governance notice:
  * AI Team Task Breakdown (10.1 / 11.2), ``retrieval/metrics.py``, and ``retrieval/evaluate.py``
    specify ``K = 3`` (``MRR@3``). ``MRR@3`` is therefore the default primary MRR metric here.
  * Master Plan v3.1 section 15.4 proposes ``K = 10`` (``MRR@10``). Until ``OD-06`` is formally
    signed off at Gate ``G3``, ``mrr_at_10`` is computed ONLY as a supplementary diagnostic
    alongside ``mrr_at_3`` — never as a replacement for ``MRR@3`` — without altering
    ``retrieval/metrics.py`` or ``retrieval/evaluate.py``.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from typing import AbstractSet, Any, Collection, Mapping, Optional, Sequence

from .errors import RetrievalError
from .metrics import hit_at_k, mean, recall_at_k, reciprocal_rank

PROVISIONAL_HIT_AT_3_TARGET = 0.80
PROVISIONAL_RELATIVE_LIFT_TARGET_PCT = 35.0


class ScoringValidationError(RetrievalError, ValueError):
    """Raised when scoring inputs, case IDs, rankings, or relevance sets are invalid."""


class ParityMismatchError(ScoringValidationError):
    """Raised when Hybrid and FTS violate EV-03 candidate or context parity."""


@dataclass(frozen=True)
class ScoringConfig:
    """Explicit metric-window configuration pending formal OD-06 sign-off."""

    hit_k: int = 3
    recall_k: int = 3
    primary_mrr_k: int = 3        # Sprint 4 Task Breakdown & repo spec: MRR@3 is primary
    diagnostic_mrr_k: int = 10    # Supplementary Master Plan v3.1 s15.4 K=10 window (non-replacing)
    bootstrap_resamples: int = 10_000
    bootstrap_seed: int = 42
    bootstrap_alpha: float = 0.05
    tie_tolerance: float = 1e-12
    od06_approved: bool = False


@dataclass(frozen=True)
class ArmEvaluationContext:
    """Minimal scoring-layer contract for EV-03 Hybrid vs. FTS candidate parity.

    Note: ``PostgresRepository.search()`` and ``search_keyword_fts()`` currently return only
    top-K rows and do not emit the pre-ranking eligible candidate universe ``E``. WS-11
    integration must populate ``eligible_candidate_ids`` from an explicit eligibility query
    over the active tenant and filters before calling ``assert_candidate_parity()``.
    """

    arm: str
    query_id: str
    query_text: str
    organization_id: str
    filters: Mapping[str, Any] = field(default_factory=dict)
    eligible_candidate_ids: Collection[str] = ()
    retrieved_ids: Optional[Sequence[str]] = None
    mode: Optional[str] = None
    fallback_used: Optional[bool] = None


def _validate_positive_k(k: int, name: str = "k") -> int:
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ScoringValidationError(f"{name} must be a positive integer >= 1, got {k!r}.")
    return k


def _validate_tie_tolerance(tie_tolerance: float) -> float:
    if isinstance(tie_tolerance, bool) or not isinstance(tie_tolerance, (int, float)):
        raise ScoringValidationError(
            f"tie_tolerance must be a finite non-negative float, got {tie_tolerance!r}."
        )
    val = float(tie_tolerance)
    if not math.isfinite(val) or val < 0.0:
        raise ScoringValidationError(
            f"tie_tolerance must be a finite non-negative float >= 0.0, got {tie_tolerance!r}."
        )
    return val


def _validate_scoring_config(config: ScoringConfig) -> ScoringConfig:
    if not isinstance(config, ScoringConfig):
        raise ScoringValidationError(
            f"config must be a ScoringConfig instance, got {type(config).__name__}."
        )
    _validate_positive_k(config.hit_k, "hit_k")
    _validate_positive_k(config.recall_k, "recall_k")
    _validate_positive_k(config.primary_mrr_k, "primary_mrr_k")
    _validate_positive_k(config.diagnostic_mrr_k, "diagnostic_mrr_k")
    if isinstance(config.bootstrap_resamples, bool) or not isinstance(config.bootstrap_resamples, int) or config.bootstrap_resamples < 1:
        raise ScoringValidationError(
            f"bootstrap_resamples must be >= 1, got {config.bootstrap_resamples!r}."
        )
    if isinstance(config.bootstrap_alpha, bool) or not isinstance(config.bootstrap_alpha, (int, float)) or not (0.0 < float(config.bootstrap_alpha) < 1.0):
        raise ScoringValidationError(
            f"bootstrap_alpha must lie strictly between 0 and 1, got {config.bootstrap_alpha!r}."
        )
    _validate_tie_tolerance(config.tie_tolerance)
    return config


def _validate_id(value: Any, *, field_name: str, index: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ScoringValidationError(
            f"{field_name}[{index}] must be a non-empty string identifier, got {value!r}."
        )
    return value.strip()


def validate_ranked_ids(
    ranked_ids: Sequence[str],
    *,
    known_case_ids: Optional[AbstractSet[str]] = None,
) -> list[str]:
    """Validate ordered ranked output: no unordered containers, empty strings, duplicates, or unknown IDs."""
    if ranked_ids is None or isinstance(ranked_ids, (str, bytes, bytearray, Mapping, AbstractSet)):
        raise ScoringValidationError(
            f"ranked_ids must be an ordered sequence (list/tuple), got {type(ranked_ids).__name__}."
        )
    try:
        items = list(ranked_ids)
    except TypeError:
        raise ScoringValidationError(
            f"ranked_ids must be an ordered sequence, got {type(ranked_ids).__name__}."
        ) from None

    seen: set[str] = set()
    cleaned: list[str] = []
    for idx, raw_id in enumerate(items):
        cid = _validate_id(raw_id, field_name="ranked_ids", index=idx)
        if cid in seen:
            raise ScoringValidationError(
                f"Duplicate retrieved case ID '{cid}' at rank position {idx + 1}."
            )
        if known_case_ids is not None and cid not in known_case_ids:
            raise ScoringValidationError(
                f"Unknown retrieved case ID '{cid}' is not in the known/eligible case set."
            )
        seen.add(cid)
        cleaned.append(cid)
    return cleaned


def _validate_finite_score(raw_score: Any, *, cid: str, score_key: str) -> float:
    if raw_score is None or isinstance(raw_score, (bool, str, bytes, bytearray)):
        raise ScoringValidationError(
            f"Candidate '{cid}' has invalid '{score_key}' score type {type(raw_score).__name__}."
        )
    try:
        val = float(raw_score)
    except (TypeError, ValueError, ArithmeticError):
        raise ScoringValidationError(
            f"Candidate '{cid}' has non-numeric '{score_key}' score: {raw_score!r}."
        ) from None
    if not math.isfinite(val):
        raise ScoringValidationError(
            f"Candidate '{cid}' has non-finite '{score_key}' score: {raw_score!r}."
        )
    return val


def normalize_scored_candidates(
    candidates: Sequence[Mapping[str, Any]],
    *,
    score_key: str = "similarity",
    tie_break_key: str = "case_reference",
    tie_tolerance: float = 1e-12,
    known_case_ids: Optional[AbstractSet[str]] = None,
    top_k: Optional[int] = None,
) -> list[str]:
    """Deterministically rank scored candidate mappings with explicit tie-breaking.

    Rejects booleans, strings, non-finite (NaN/inf) scores, duplicate IDs, and unknown IDs.
    When two candidates have scores within ``tie_tolerance``, breaks ties deterministically by
    ``tie_break_key`` ascending (supporting ``case_reference`` or ``case_id`` pending OD-06).
    """
    if candidates is None or isinstance(candidates, (str, bytes, bytearray, Mapping, AbstractSet)):
        raise ScoringValidationError(
            f"candidates must be a sequence of mappings, got {type(candidates).__name__}."
        )
    if tie_break_key not in ("case_reference", "case_id"):
        raise ScoringValidationError(
            f"Unsupported tie_break_key {tie_break_key!r}; expected 'case_reference' or 'case_id'."
        )
    if top_k is not None:
        _validate_positive_k(top_k, "top_k")
    tie_tolerance = _validate_tie_tolerance(tie_tolerance)

    seen_refs: set[str] = set()
    parsed: list[tuple[float, str, str]] = []
    for idx, row in enumerate(candidates):
        if not isinstance(row, Mapping):
            raise ScoringValidationError(
                f"candidates[{idx}] must be a mapping, got {type(row).__name__}."
            )
        ref_raw = row.get("case_reference") if "case_reference" in row else row.get("case_id")
        cid = _validate_id(ref_raw, field_name="candidates.case_reference", index=idx)
        if cid in seen_refs:
            raise ScoringValidationError(f"Duplicate candidate case ID '{cid}' at index {idx}.")
        if known_case_ids is not None and cid not in known_case_ids:
            raise ScoringValidationError(
                f"Unknown candidate case ID '{cid}' is not in the known/eligible case set."
            )
        tie_raw = row.get(tie_break_key)
        tie_val = _validate_id(tie_raw, field_name=f"candidates.{tie_break_key}", index=idx)
        if "rank" in row and row["rank"] is not None:
            raw_rank = row["rank"]
            if isinstance(raw_rank, bool) or not isinstance(raw_rank, int) or raw_rank < 1:
                raise ScoringValidationError(
                    f"Candidate '{cid}' has invalid 'rank' value {raw_rank!r}; expected positive integer >= 1."
                )
        score = _validate_finite_score(row.get(score_key), cid=cid, score_key=score_key)
        seen_refs.add(cid)
        parsed.append((score, tie_val, cid))

    # Quantize scores relative to tie_tolerance after initial descending sort so clustered
    # float scores break ties deterministically by tie_val ascending rather than hash/DB jitter.
    parsed.sort(key=lambda entry: (-entry[0], entry[1]))
    ordered_ids: list[str] = []
    i = 0
    while i < len(parsed):
        anchor_score = parsed[i][0]
        j = i + 1
        while j < len(parsed) and abs(anchor_score - parsed[j][0]) <= tie_tolerance:
            j += 1
        cluster = sorted(parsed[i:j], key=lambda entry: (entry[1], entry[2]))
        ordered_ids.extend(entry[2] for entry in cluster)
        i = j

    return ordered_ids[:top_k] if top_k is not None else ordered_ids


def validate_relevant_ids(
    relevant_ids: Collection[str],
    *,
    known_case_ids: Optional[AbstractSet[str]] = None,
) -> list[str]:
    """Validate binary relevant ground-truth IDs R(q); empty collection represents R(q) = empty."""
    if relevant_ids is None or isinstance(relevant_ids, (str, bytes, bytearray, Mapping)):
        raise ScoringValidationError(
            f"relevant_ids must be a collection (list/tuple/set), got {type(relevant_ids).__name__}."
        )
    try:
        items = list(relevant_ids)
    except TypeError:
        raise ScoringValidationError(
            f"relevant_ids must be iterable, got {type(relevant_ids).__name__}."
        ) from None

    # Sort sets deterministically so downstream diagnostics never depend on hash iteration order.
    if isinstance(relevant_ids, AbstractSet):
        items = sorted((_validate_id(x, field_name="relevant_ids", index=i) for i, x in enumerate(items)))

    seen: set[str] = set()
    cleaned: list[str] = []
    for idx, raw_id in enumerate(items):
        cid = _validate_id(raw_id, field_name="relevant_ids", index=idx)
        if cid in seen:
            raise ScoringValidationError(f"Duplicate relevant case ID '{cid}' in relevant_ids.")
        if known_case_ids is not None and cid not in known_case_ids:
            raise ScoringValidationError(
                f"Unknown relevant case ID '{cid}' is not in the known/eligible case set."
            )
        seen.add(cid)
        cleaned.append(cid)
    return cleaned


def score_hit_at_k(
    ranked_ids: Sequence[str],
    relevant_ids: Collection[str],
    *,
    k: int = 3,
    known_case_ids: Optional[AbstractSet[str]] = None,
) -> Optional[float]:
    """Return 1.0 if |top-k(q) & R(q)| >= 1 else 0.0; None if R(q) is empty."""
    k = _validate_positive_k(k)
    cleaned_ranked = validate_ranked_ids(ranked_ids, known_case_ids=known_case_ids)
    cleaned_rel = validate_relevant_ids(relevant_ids, known_case_ids=known_case_ids)
    hit = hit_at_k(cleaned_ranked, cleaned_rel, k=k)
    if hit is None:
        return None
    return 1.0 if hit else 0.0


def score_recall_at_k(
    ranked_ids: Sequence[str],
    relevant_ids: Collection[str],
    *,
    k: int = 3,
    known_case_ids: Optional[AbstractSet[str]] = None,
) -> Optional[float]:
    """Return |top-k(q) & R(q)| / |R(q)|; None if R(q) is empty."""
    k = _validate_positive_k(k)
    cleaned_ranked = validate_ranked_ids(ranked_ids, known_case_ids=known_case_ids)
    cleaned_rel = validate_relevant_ids(relevant_ids, known_case_ids=known_case_ids)
    return recall_at_k(cleaned_ranked, cleaned_rel, k=k)


def score_mrr_at_k(
    ranked_ids: Sequence[str],
    relevant_ids: Collection[str],
    *,
    k: int,
    known_case_ids: Optional[AbstractSet[str]] = None,
) -> Optional[float]:
    """Return 1/rank of first relevant case within top-k (0.0 if absent); None if R(q) is empty."""
    k = _validate_positive_k(k)
    cleaned_ranked = validate_ranked_ids(ranked_ids, known_case_ids=known_case_ids)
    cleaned_rel = validate_relevant_ids(relevant_ids, known_case_ids=known_case_ids)
    return reciprocal_rank(cleaned_ranked[:k], cleaned_rel)


def score_mrr_at_10(
    ranked_ids: Sequence[str],
    relevant_ids: Collection[str],
    *,
    known_case_ids: Optional[AbstractSet[str]] = None,
) -> Optional[float]:
    """Master Plan v3.1 s15.4 proposed MRR window (K=10, pending OD-06 approval)."""
    return score_mrr_at_k(ranked_ids, relevant_ids, k=10, known_case_ids=known_case_ids)


def score_mrr_at_3(
    ranked_ids: Sequence[str],
    relevant_ids: Collection[str],
    *,
    known_case_ids: Optional[AbstractSet[str]] = None,
) -> Optional[float]:
    """Diagnostic/compatibility MRR window (K=3, aligned with evaluate.py CON-01)."""
    return score_mrr_at_k(ranked_ids, relevant_ids, k=3, known_case_ids=known_case_ids)


def score_query(
    query_id: str,
    ranked_ids: Sequence[str],
    relevant_ids: Collection[str],
    *,
    known_case_ids: Optional[AbstractSet[str]] = None,
    config: ScoringConfig = ScoringConfig(),
) -> dict[str, Any]:
    """Score a single query across Hit@3, Recall@3, MRR@10, and MRR@3."""
    _validate_scoring_config(config)
    qid = _validate_id(query_id, field_name="query_id", index=0)
    cleaned_ranked = validate_ranked_ids(ranked_ids, known_case_ids=known_case_ids)
    cleaned_rel = validate_relevant_ids(relevant_ids, known_case_ids=known_case_ids)

    is_answerable = len(cleaned_rel) > 0
    return {
        "query_id": qid,
        "is_answerable": is_answerable,
        "relevant_count": len(cleaned_rel),
        "relevant_case_ids": cleaned_rel,
        "retrieved_count": len(cleaned_ranked),
        "ranked_top10": cleaned_ranked[:10],
        "hit_at_3": score_hit_at_k(cleaned_ranked, cleaned_rel, k=config.hit_k),
        "recall_at_3": score_recall_at_k(cleaned_ranked, cleaned_rel, k=config.recall_k),
        "mrr_at_10": score_mrr_at_k(cleaned_ranked, cleaned_rel, k=10),
        "mrr_at_3": score_mrr_at_k(cleaned_ranked, cleaned_rel, k=3),
        "primary_mrr_k": config.primary_mrr_k,
        "primary_mrr": score_mrr_at_k(cleaned_ranked, cleaned_rel, k=config.primary_mrr_k),
    }


def score_arm(
    query_records: Sequence[Mapping[str, Any]],
    *,
    known_case_ids: Optional[AbstractSet[str]] = None,
    config: ScoringConfig = ScoringConfig(),
) -> dict[str, Any]:
    """Score an ordered list of query records and compute macro-averaged aggregates.

    Each record requires ``query_id``, ``ranked_ids``, and ``relevant_ids``.
    Queries with empty ``relevant_ids`` (``R(q) = empty``) are excluded from macro-averages
    and counted separately in ``n_empty_relevance``.
    """
    if query_records is None or isinstance(query_records, (str, bytes, Mapping)):
        raise ScoringValidationError("query_records must be a sequence of query mappings.")
    _validate_scoring_config(config)

    seen_qids: set[str] = set()
    rows: list[dict[str, Any]] = []
    for idx, rec in enumerate(query_records):
        if not isinstance(rec, Mapping):
            raise ScoringValidationError(f"query_records[{idx}] must be a mapping.")
        if "query_id" not in rec or "ranked_ids" not in rec or "relevant_ids" not in rec:
            raise ScoringValidationError(
                f"query_records[{idx}] must include 'query_id', 'ranked_ids', and 'relevant_ids'."
            )
        row = score_query(
            rec["query_id"],
            rec["ranked_ids"],
            rec["relevant_ids"],
            known_case_ids=known_case_ids,
            config=config,
        )
        if row["query_id"] in seen_qids:
            raise ScoringValidationError(f"Duplicate query_id '{row['query_id']}' in query_records.")
        seen_qids.add(row["query_id"])
        rows.append(row)

    answerable = [r for r in rows if r["is_answerable"]]
    empty_rel = [r["query_id"] for r in rows if not r["is_answerable"]]
    return {
        "n_total_queries": len(rows),
        "n_answerable": len(answerable),
        "n_empty_relevance": len(empty_rel),
        "empty_relevance_query_ids": empty_rel,
        "od06_approved": config.od06_approved,
        "primary_mrr_k": config.primary_mrr_k,
        "diagnostic_mrr_k": config.diagnostic_mrr_k,
        "aggregates": {
            "hit_at_3": mean([r["hit_at_3"] for r in answerable]),
            "recall_at_3": mean([r["recall_at_3"] for r in answerable]),
            "mrr_at_10": mean([r["mrr_at_10"] for r in answerable]),
            "mrr_at_3": mean([r["mrr_at_3"] for r in answerable]),
            "primary_mrr": mean([r["primary_mrr"] for r in answerable]),
        },
        "per_query": rows,
    }


def _coerce_parity_context(ctx: ArmEvaluationContext | Mapping[str, Any], default_arm: str) -> ArmEvaluationContext:
    if isinstance(ctx, ArmEvaluationContext):
        return ctx
    if not isinstance(ctx, Mapping):
        raise ScoringValidationError(
            f"{default_arm} parity context must be ArmEvaluationContext or Mapping, got {type(ctx).__name__}."
        )
    missing = [k for k in ("query_id", "query_text", "organization_id", "eligible_candidate_ids") if k not in ctx]
    if missing:
        raise ScoringValidationError(
            f"{default_arm} parity context missing required keys: {', '.join(missing)}."
        )
    return ArmEvaluationContext(
        arm=str(ctx.get("arm") or default_arm),
        query_id=ctx["query_id"],
        query_text=ctx["query_text"],
        organization_id=ctx["organization_id"],
        filters=ctx.get("filters") or {},
        eligible_candidate_ids=ctx["eligible_candidate_ids"],
        retrieved_ids=ctx.get("retrieved_ids"),
        mode=ctx.get("mode"),
        fallback_used=ctx.get("fallback_used"),
    )


def _normalize_filters(filters: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(filters, Mapping):
        raise ScoringValidationError(f"filters must be a mapping, got {type(filters).__name__}.")
    return {str(k): filters[k] for k in sorted(filters.keys()) if filters[k] is not None}


def assert_candidate_parity(
    hybrid_ctx: ArmEvaluationContext | Mapping[str, Any],
    fts_ctx: ArmEvaluationContext | Mapping[str, Any],
) -> dict[str, Any]:
    """Enforce EV-03 parity between Hybrid and FTS before metric scoring.

    Verifies identical query_id, query_text, organization_id, filters, and eligible candidate
    universe, plus confirms any retrieved_ids lie within that eligible universe.
    """
    h = _coerce_parity_context(hybrid_ctx, "hybrid")
    f = _coerce_parity_context(fts_ctx, "fts")

    h_qid = _validate_id(h.query_id, field_name="hybrid.query_id", index=0)
    f_qid = _validate_id(f.query_id, field_name="fts.query_id", index=0)

    problems: list[str] = []
    if h_qid != f_qid:
        problems.append(f"query_id mismatch: hybrid={h_qid!r} vs fts={f_qid!r}")
    if h.query_text != f.query_text:
        problems.append(f"query_text mismatch for {h_qid}: hybrid={h.query_text!r} vs fts={f.query_text!r}")
    if h.organization_id != f.organization_id:
        problems.append(
            f"organization_id (tenant) mismatch for {h_qid}: hybrid={h.organization_id!r} vs fts={f.organization_id!r}"
        )

    h_filters = _normalize_filters(h.filters)
    f_filters = _normalize_filters(f.filters)
    if h_filters != f_filters:
        problems.append(f"filters mismatch for {h_qid}: hybrid={h_filters!r} vs fts={f_filters!r}")

    h_pool_list = validate_relevant_ids(h.eligible_candidate_ids)
    f_pool_list = validate_relevant_ids(f.eligible_candidate_ids)
    h_pool = frozenset(h_pool_list)
    f_pool = frozenset(f_pool_list)

    only_in_hybrid = sorted(h_pool - f_pool)
    only_in_fts = sorted(f_pool - h_pool)
    if only_in_hybrid or only_in_fts:
        problems.append(
            f"eligible_candidate_ids mismatch for {h_qid}: "
            f"hybrid_count={len(h_pool)}, fts_count={len(f_pool)}, "
            f"only_in_hybrid={only_in_hybrid[:5]}, only_in_fts={only_in_fts[:5]}"
        )

    if h.retrieved_ids is not None:
        validate_ranked_ids(h.retrieved_ids, known_case_ids=h_pool)
    if f.retrieved_ids is not None:
        validate_ranked_ids(f.retrieved_ids, known_case_ids=f_pool)

    if h.fallback_used is True:
        problems.append(
            f"hybrid fallback_used=True for {h_qid} violates EV-03 (DR-05/DR-18 silent keyword fallback forbidden)"
        )
    if h.mode is not None and str(h.mode).strip().lower() != "hybrid":
        problems.append(f"hybrid mode must be 'hybrid' for {h_qid}, got {h.mode!r}")
    if f.mode is not None and str(f.mode).strip().lower() not in ("fts", "keyword"):
        problems.append(f"fts mode must be 'fts' or 'keyword' for {h_qid}, got {f.mode!r}")

    if problems:
        raise ParityMismatchError("EV-03 parity violation: " + "; ".join(problems))

    return {
        "query_id": h_qid,
        "organization_id": h.organization_id,
        "eligible_count": len(h_pool),
        "filters": h_filters,
        "parity_verified": True,
    }


def assert_batch_parity(
    hybrid_contexts: Sequence[ArmEvaluationContext | Mapping[str, Any]],
    fts_contexts: Sequence[ArmEvaluationContext | Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Verify exact query-list parity and per-query EV-03 candidate parity across both arms."""
    if len(hybrid_contexts) != len(fts_contexts):
        raise ParityMismatchError(
            f"EV-03 batch size mismatch: hybrid has {len(hybrid_contexts)} queries, fts has {len(fts_contexts)}."
        )
    h_by_id = {_coerce_parity_context(c, "hybrid").query_id: c for c in hybrid_contexts}
    f_by_id = {_coerce_parity_context(c, "fts").query_id: c for c in fts_contexts}
    if len(h_by_id) != len(hybrid_contexts) or len(f_by_id) != len(fts_contexts):
        raise ParityMismatchError("EV-03 batch contains duplicate query_id entries.")
    if set(h_by_id.keys()) != set(f_by_id.keys()):
        raise ParityMismatchError(
            f"EV-03 query set mismatch: only_in_hybrid={sorted(set(h_by_id) - set(f_by_id))}, "
            f"only_in_fts={sorted(set(f_by_id) - set(h_by_id))}"
        )
    return [
        assert_candidate_parity(h_by_id[qid], f_by_id[qid])
        for qid in sorted(h_by_id.keys())
    ]


def compute_relative_lift(
    hybrid_score: Optional[float],
    fts_score: Optional[float],
    *,
    target_pct: Optional[float] = PROVISIONAL_RELATIVE_LIFT_TARGET_PCT,
) -> dict[str, Any]:
    """Compute absolute delta and relative improvement % with strict WS-10.1 zero-baseline handling."""
    if hybrid_score is None or fts_score is None:
        return {
            "hybrid": hybrid_score,
            "fts": fts_score,
            "absolute_diff": None,
            "relative_improvement_pct": None,
            "status": "not_computable",
            "meets_target": None,
        }
    if isinstance(hybrid_score, bool) or isinstance(fts_score, bool):
        raise ScoringValidationError("Metric scores cannot be boolean values.")
    if not math.isfinite(hybrid_score) or not math.isfinite(fts_score):
        raise ScoringValidationError("Metric scores must be finite.")
    if hybrid_score < 0.0 or fts_score < 0.0:
        raise ScoringValidationError(
            f"Metric scores cannot be negative: hybrid={hybrid_score!r}, fts={fts_score!r}."
        )
    delta = hybrid_score - fts_score
    if fts_score == 0.0:
        return {
            "hybrid": hybrid_score,
            "fts": fts_score,
            "absolute_diff": delta,
            "relative_improvement_pct": None,
            "status": "not_computable_zero_baseline",
            "meets_target": None,
        }
    pct = (delta / fts_score) * 100.0
    meets = (pct > target_pct) if target_pct is not None else None
    return {
        "hybrid": hybrid_score,
        "fts": fts_score,
        "absolute_diff": delta,
        "relative_improvement_pct": pct,
        "status": "computed",
        "meets_target": meets,
    }


def _index_rows_unique_by_qid(
    rows: Sequence[Mapping[str, Any]],
    *,
    arm_label: str,
) -> dict[str, Mapping[str, Any]]:
    mapped: dict[str, Mapping[str, Any]] = {}
    for idx, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ScoringValidationError(f"{arm_label}[{idx}] must be a mapping.")
        qid = row.get("query_id")
        if not isinstance(qid, str) or not qid.strip():
            raise ScoringValidationError(f"{arm_label}[{idx}] missing valid query_id.")
        qid = qid.strip()
        if qid in mapped:
            raise ScoringValidationError(f"Duplicate query_id '{qid}' in {arm_label} rows.")
        mapped[qid] = row
    return mapped


def compare_paired_per_query(
    hybrid_rows: Sequence[Mapping[str, Any]],
    fts_rows: Sequence[Mapping[str, Any]],
    *,
    metric: str,
    tie_tolerance: float = 1e-12,
) -> dict[str, Any]:
    """Compute per-query Hybrid vs. FTS win/loss/tie counts on answerable queries."""
    tie_tolerance = _validate_tie_tolerance(tie_tolerance)
    h_map = _index_rows_unique_by_qid(hybrid_rows, arm_label="hybrid_rows")
    f_map = _index_rows_unique_by_qid(fts_rows, arm_label="fts_rows")
    if set(h_map.keys()) != set(f_map.keys()):
        raise ScoringValidationError(
            f"Paired query_id sets do not match: {sorted(set(h_map) ^ set(f_map))}."
        )

    wins = losses = ties = skipped_empty = 0
    deltas: list[float] = []
    pair_details: list[dict[str, Any]] = []

    for qid in sorted(h_map.keys()):
        h_val = h_map[qid].get(metric)
        f_val = f_map[qid].get(metric)
        if (h_val is None) != (f_val is None):
            raise ScoringValidationError(
                f"Answerability mismatch for '{qid}' on '{metric}': hybrid={h_val!r}, fts={f_val!r}."
            )
        if h_val is None:
            skipped_empty += 1
            continue
        if isinstance(h_val, bool) or isinstance(f_val, bool):
            raise ScoringValidationError(
                f"Boolean metric value not allowed for '{qid}' on '{metric}': {h_val!r}, {f_val!r}."
            )
        h_f = float(h_val)
        f_f = float(f_val)
        if not math.isfinite(h_f) or not math.isfinite(f_f):
            raise ScoringValidationError(
                f"Non-finite metric score for '{qid}' on '{metric}': hybrid={h_val!r}, fts={f_val!r}."
            )
        diff = h_f - f_f
        if abs(diff) <= tie_tolerance:
            outcome = "tie"
            diff = 0.0
            ties += 1
        elif diff > 0.0:
            outcome = "win"
            wins += 1
        else:
            outcome = "loss"
            losses += 1
        deltas.append(diff)
        pair_details.append({
            "query_id": qid,
            "hybrid": h_f,
            "fts": f_f,
            "diff": diff,
            "outcome": outcome,
        })

    return {
        "metric": metric,
        "n_pairs": len(deltas),
        "n_skipped_empty_relevance": skipped_empty,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "discordant": wins + losses,
        "deltas": deltas,
        "per_query": pair_details,
    }


def exact_two_sided_sign_test(wins: int, losses: int) -> dict[str, Any]:
    """Exact two-sided binomial sign test over discordant pairs (ties excluded)."""
    if wins < 0 or losses < 0 or isinstance(wins, bool) or isinstance(losses, bool):
        raise ScoringValidationError(f"wins and losses must be non-negative integers, got {wins!r}, {losses!r}.")
    n_discordant = wins + losses
    if n_discordant == 0:
        return {
            "wins": wins,
            "losses": losses,
            "n_discordant": 0,
            "p_value": 1.0,
            "computable": False,
            "note": "No discordant pairs (all ties or empty).",
        }
    k = min(wins, losses)
    tail_sum = sum(math.comb(n_discordant, i) for i in range(k + 1))
    p_value = min(1.0, 2.0 * math.ldexp(float(tail_sum), -n_discordant))
    return {
        "wins": wins,
        "losses": losses,
        "n_discordant": n_discordant,
        "p_value": p_value,
        "computable": True,
        "note": None,
    }


def _percentile_sorted(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def bootstrap_mean_diff_ci(
    deltas: Sequence[float],
    *,
    n_resamples: int = 10_000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Deterministic paired bootstrap confidence interval for mean(hybrid - fts)."""
    if isinstance(n_resamples, bool) or not isinstance(n_resamples, int) or n_resamples < 1:
        raise ScoringValidationError(f"n_resamples must be >= 1, got {n_resamples!r}.")
    if not (0.0 < alpha < 1.0):
        raise ScoringValidationError(f"alpha must lie strictly between 0 and 1, got {alpha!r}.")
    vals = [float(x) for x in deltas]
    for idx, x in enumerate(vals):
        if not math.isfinite(x):
            raise ScoringValidationError(f"Non-finite paired difference at index {idx}: {x!r}.")

    n = len(vals)
    if n == 0:
        return {
            "n_pairs": 0,
            "n_resamples": n_resamples,
            "seed": seed,
            "alpha": alpha,
            "observed_mean_diff": None,
            "ci_low": None,
            "ci_high": None,
            "interpretation": "insufficient_data",
        }

    observed_mean = sum(vals) / n
    rng = random.Random(seed)
    boot_means = sorted(
        sum(vals[rng.randrange(n)] for _ in range(n)) / n
        for _ in range(n_resamples)
    )
    ci_low = _percentile_sorted(boot_means, alpha / 2.0)
    ci_high = _percentile_sorted(boot_means, 1.0 - alpha / 2.0)

    if ci_low > 0.0:
        interpretation = "consistent_with_improvement"
    elif ci_high < 0.0:
        interpretation = "consistent_with_regression"
    else:
        interpretation = "inconclusive"

    return {
        "n_pairs": n,
        "n_resamples": n_resamples,
        "seed": seed,
        "alpha": alpha,
        "observed_mean_diff": observed_mean,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "interpretation": interpretation,
    }


def evaluate_paired_comparison(
    hybrid_records: Sequence[Mapping[str, Any]],
    fts_records: Sequence[Mapping[str, Any]],
    *,
    hybrid_parity: Optional[Sequence[ArmEvaluationContext | Mapping[str, Any]]] = None,
    fts_parity: Optional[Sequence[ArmEvaluationContext | Mapping[str, Any]]] = None,
    known_case_ids: Optional[AbstractSet[str]] = None,
    config: ScoringConfig = ScoringConfig(),
) -> dict[str, Any]:
    """Full deterministic WS-10.6 scoring pipeline: EV-03 parity -> metrics -> lift -> paired stats."""
    _validate_scoring_config(config)
    parity_checks: Optional[list[dict[str, Any]]] = None
    if hybrid_parity is not None or fts_parity is not None:
        if hybrid_parity is None or fts_parity is None:
            raise ParityMismatchError("Both hybrid_parity and fts_parity must be supplied together.")
        parity_checks = assert_batch_parity(hybrid_parity, fts_parity)

    hybrid_summary = score_arm(hybrid_records, known_case_ids=known_case_ids, config=config)
    fts_summary = score_arm(fts_records, known_case_ids=known_case_ids, config=config)

    metric_names = ("hit_at_3", "recall_at_3", "mrr_at_10", "mrr_at_3")
    lift = {
        m: compute_relative_lift(hybrid_summary["aggregates"][m], fts_summary["aggregates"][m])
        for m in metric_names
    }

    paired_stats: dict[str, Any] = {}
    for m in metric_names:
        wlt = compare_paired_per_query(
            hybrid_summary["per_query"],
            fts_summary["per_query"],
            metric=m,
            tie_tolerance=config.tie_tolerance,
        )
        sign = exact_two_sided_sign_test(wlt["wins"], wlt["losses"])
        boot = bootstrap_mean_diff_ci(
            wlt["deltas"],
            n_resamples=config.bootstrap_resamples,
            seed=config.bootstrap_seed,
            alpha=config.bootstrap_alpha,
        )
        paired_stats[m] = {
            "wins": wlt["wins"],
            "losses": wlt["losses"],
            "ties": wlt["ties"],
            "discordant": wlt["discordant"],
            "n_pairs": wlt["n_pairs"],
            "sign_test": sign,
            "bootstrap_ci": boot,
            "per_query": wlt["per_query"],
        }

    h_hit3 = hybrid_summary["aggregates"]["hit_at_3"]
    return {
        "protocol_status": "DRAFT_PENDING_OD06_APPROVAL" if not config.od06_approved else "APPROVED",
        "ev03_parity_verified": parity_checks is not None,
        "parity_checks": parity_checks,
        "hybrid": hybrid_summary,
        "fts": fts_summary,
        "relative_lift": lift,
        "provisional_targets": {
            "hit_at_3_ge_80pct": (h_hit3 >= PROVISIONAL_HIT_AT_3_TARGET) if h_hit3 is not None else None,
            "relative_lift_gt_35pct": {m: lift[m]["meets_target"] for m in metric_names},
        },
        "paired_statistics": paired_stats,
    }


def _require_finite_ev04_number(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ScoringValidationError(f"EV-04 recomputation failed: {label} must be numeric, got {value!r}.")
    num = float(value)
    if not math.isfinite(num):
        raise ScoringValidationError(f"EV-04 recomputation failed: {label} must be finite, got {value!r}.")
    return num


def verify_aggregates_independently(
    paired_report: Mapping[str, Any],
    *,
    abs_tolerance: float = 1e-12,
) -> dict[str, Any]:
    """Independently recompute arm macro-means, lift, targets, W/L/T, sign-test, and mean diffs (EV-04)."""
    for arm_key in ("hybrid", "fts"):
        arm = paired_report.get(arm_key)
        if not isinstance(arm, Mapping):
            raise ScoringValidationError(f"EV-04 recomputation failed: missing '{arm_key}' section.")
        rows = arm.get("per_query")
        aggs = arm.get("aggregates")
        if not isinstance(rows, list) or not isinstance(aggs, Mapping):
            raise ScoringValidationError(f"EV-04 recomputation failed: invalid '{arm_key}' structure.")
        ans = [r for r in rows if r.get("is_answerable")]
        if len(ans) != arm.get("n_answerable"):
            raise ScoringValidationError(
                f"EV-04 recomputation failed: {arm_key}.n_answerable={arm.get('n_answerable')} != {len(ans)}."
            )
        for m_key in ("hit_at_3", "recall_at_3", "mrr_at_10", "mrr_at_3", "primary_mrr"):
            expected = (sum(float(r[m_key]) for r in ans) / len(ans)) if ans else None
            reported = aggs.get(m_key)
            if expected is None or reported is None:
                if expected is not reported:
                    raise ScoringValidationError(
                        f"EV-04 recomputation failed: {arm_key}.{m_key} expected {expected!r}, got {reported!r}."
                    )
            else:
                rep_num = _require_finite_ev04_number(reported, label=f"{arm_key}.{m_key}")
                if abs(rep_num - expected) > abs_tolerance:
                    raise ScoringValidationError(
                        f"EV-04 recomputation failed: {arm_key}.{m_key} expected {expected!r}, got {reported!r}."
                    )

    h_rows = _index_rows_unique_by_qid(paired_report["hybrid"]["per_query"], arm_label="hybrid.per_query")
    f_rows = _index_rows_unique_by_qid(paired_report["fts"]["per_query"], arm_label="fts.per_query")
    if set(h_rows.keys()) != set(f_rows.keys()):
        raise ScoringValidationError(
            f"EV-04 recomputation failed: hybrid vs fts per_query query_id mismatch {sorted(set(h_rows) ^ set(f_rows))}."
        )
    paired_stats = paired_report.get("paired_statistics") or {}
    lift_map = paired_report.get("relative_lift") or {}
    targets_map = paired_report.get("provisional_targets")

    if isinstance(targets_map, Mapping):
        h_hit3 = paired_report["hybrid"]["aggregates"].get("hit_at_3")
        expected_hit3_target = (float(h_hit3) >= PROVISIONAL_HIT_AT_3_TARGET) if h_hit3 is not None else None
        if targets_map.get("hit_at_3_ge_80pct") != expected_hit3_target:
            raise ScoringValidationError(
                f"EV-04 recomputation failed: provisional_targets.hit_at_3_ge_80pct expected "
                f"{expected_hit3_target!r}, got {targets_map.get('hit_at_3_ge_80pct')!r}."
            )
        rep_lift_targets = targets_map.get("relative_lift_gt_35pct")
        if not isinstance(rep_lift_targets, Mapping):
            raise ScoringValidationError(
                "EV-04 recomputation failed: provisional_targets.relative_lift_gt_35pct must be a mapping."
            )
    else:
        rep_lift_targets = None

    ans_qids = [qid for qid in sorted(h_rows) if h_rows[qid]["is_answerable"]]

    for m_key in ("hit_at_3", "recall_at_3", "mrr_at_10", "mrr_at_3"):
        exp_lift = compute_relative_lift(
            paired_report["hybrid"]["aggregates"].get(m_key),
            paired_report["fts"]["aggregates"].get(m_key),
        )
        rep_lift = lift_map.get(m_key) or {}
        if exp_lift.get("status") != rep_lift.get("status"):
            raise ScoringValidationError(
                f"EV-04 recomputation failed: lift status mismatch for {m_key}."
            )
        if exp_lift.get("absolute_diff") is not None:
            rep_abs = rep_lift.get("absolute_diff")
            if rep_abs is None:
                raise ScoringValidationError(
                    f"EV-04 recomputation failed: absolute_diff mismatch for {m_key}."
                )
            rep_abs_num = _require_finite_ev04_number(rep_abs, label=f"relative_lift[{m_key}].absolute_diff")
            if abs(rep_abs_num - float(exp_lift["absolute_diff"])) > abs_tolerance:
                raise ScoringValidationError(
                    f"EV-04 recomputation failed: absolute_diff mismatch for {m_key}."
                )
        if exp_lift.get("relative_improvement_pct") is not None:
            rep_pct_num = _require_finite_ev04_number(
                rep_lift.get("relative_improvement_pct"),
                label=f"relative_lift[{m_key}].relative_improvement_pct",
            )
            if abs(rep_pct_num - float(exp_lift["relative_improvement_pct"])) > abs_tolerance:
                raise ScoringValidationError(
                    f"EV-04 recomputation failed: relative_improvement_pct mismatch for {m_key}."
                )
        if rep_lift.get("meets_target") != exp_lift.get("meets_target"):
            raise ScoringValidationError(
                f"EV-04 recomputation failed: relative_lift[{m_key}].meets_target expected "
                f"{exp_lift.get('meets_target')!r}, got {rep_lift.get('meets_target')!r}."
            )
        if rep_lift_targets is not None and rep_lift_targets.get(m_key) != exp_lift.get("meets_target"):
            raise ScoringValidationError(
                f"EV-04 recomputation failed: provisional_targets.relative_lift_gt_35pct[{m_key}] expected "
                f"{exp_lift.get('meets_target')!r}, got {rep_lift_targets.get(m_key)!r}."
            )

        wins = sum(1 for qid in ans_qids if (float(h_rows[qid][m_key]) - float(f_rows[qid][m_key])) > abs_tolerance)
        losses = sum(1 for qid in ans_qids if (float(f_rows[qid][m_key]) - float(h_rows[qid][m_key])) > abs_tolerance)
        ties = sum(1 for qid in ans_qids if abs(float(h_rows[qid][m_key]) - float(f_rows[qid][m_key])) <= abs_tolerance)
        rep_stat = paired_stats.get(m_key) or {}
        if (rep_stat.get("wins"), rep_stat.get("losses"), rep_stat.get("ties")) != (wins, losses, ties):
            raise ScoringValidationError(
                f"EV-04 recomputation failed: W/L/T mismatch for {m_key}."
            )
        exp_sign = exact_two_sided_sign_test(wins, losses)
        sign_block = rep_stat.get("sign_test") or {}
        if sign_block.get("wins") != wins or sign_block.get("losses") != losses:
            raise ScoringValidationError(
                f"EV-04 recomputation failed: sign_test W/L mismatch for {m_key}: "
                f"expected ({wins}, {losses}), got ({sign_block.get('wins')!r}, {sign_block.get('losses')!r})."
            )
        if sign_block.get("discordant") is not None and sign_block.get("discordant") != wins + losses:
            raise ScoringValidationError(
                f"EV-04 recomputation failed: sign_test.discordant mismatch for {m_key}."
            )
        rep_p = sign_block.get("p_value")
        if rep_p is None:
            raise ScoringValidationError(
                f"EV-04 recomputation failed: sign_test p_value mismatch for {m_key}."
            )
        rep_p_num = _require_finite_ev04_number(rep_p, label=f"sign_test[{m_key}].p_value")
        if abs(rep_p_num - float(exp_sign["p_value"])) > abs_tolerance:
            raise ScoringValidationError(
                f"EV-04 recomputation failed: sign_test p_value mismatch for {m_key}."
            )

        bt = rep_stat.get("bootstrap_ci")
        if isinstance(bt, Mapping):
            if bt.get("n_pairs") != len(ans_qids):
                raise ScoringValidationError(
                    f"EV-04 recomputation failed: bootstrap_ci.n_pairs expected {len(ans_qids)}, got {bt.get('n_pairs')!r}."
                )
            exp_obs_diff = (
                sum(float(h_rows[qid][m_key]) - float(f_rows[qid][m_key]) for qid in ans_qids) / len(ans_qids)
                if ans_qids
                else None
            )
            rep_obs_diff = bt.get("observed_mean_diff")
            if exp_obs_diff is None or rep_obs_diff is None:
                if exp_obs_diff is not rep_obs_diff:
                    raise ScoringValidationError(
                        f"EV-04 recomputation failed: bootstrap_ci.observed_mean_diff for {m_key} expected "
                        f"{exp_obs_diff!r}, got {rep_obs_diff!r}."
                    )
            else:
                rep_obs_num = _require_finite_ev04_number(rep_obs_diff, label=f"bootstrap_ci[{m_key}].observed_mean_diff")
                if abs(rep_obs_num - exp_obs_diff) > abs_tolerance:
                    raise ScoringValidationError(
                        f"EV-04 recomputation failed: bootstrap_ci.observed_mean_diff for {m_key} expected "
                        f"{exp_obs_diff!r}, got {rep_obs_diff!r}."
                    )
            ci_low = bt.get("ci_low")
            ci_high = bt.get("ci_high")
            if exp_obs_diff is not None and (ci_low is None or ci_high is None):
                raise ScoringValidationError(
                    f"EV-04 recomputation failed: bootstrap_ci bounds missing for {m_key}."
                )
            if ci_low is not None and ci_high is not None:
                ci_low_num = _require_finite_ev04_number(ci_low, label=f"bootstrap_ci[{m_key}].ci_low")
                ci_high_num = _require_finite_ev04_number(ci_high, label=f"bootstrap_ci[{m_key}].ci_high")
                if ci_low_num > ci_high_num + abs_tolerance:
                    raise ScoringValidationError(
                        f"EV-04 recomputation failed: bootstrap_ci inverted bounds for {m_key}: "
                        f"ci_low={ci_low!r} > ci_high={ci_high!r}."
                    )
                if exp_obs_diff is not None and (
                    ci_low_num > exp_obs_diff + abs_tolerance or ci_high_num < exp_obs_diff - abs_tolerance
                ):
                    raise ScoringValidationError(
                        f"EV-04 recomputation failed: bootstrap_ci bounds [{ci_low!r}, {ci_high!r}] do not bracket observed_mean_diff={exp_obs_diff!r}."
                    )

    return {"ev04_recomputation_verified": True, "checked_metrics": 4}


def serialize_results_deterministic(results: Mapping[str, Any]) -> str:
    """Emit canonical sorted JSON so repeated runs are byte-for-byte identical."""
    return json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False)
