"""Domain 3 A2 semantic ranking over an already-eligible candidate set.

INTERFACE STATUS: PROVISIONAL (pending Domain 2 confirmation of S3-03/S3-04
runtime integration boundary; see docs/sprint-3/A2_RANKING_CONTRACT.md and
docs/sprint-3/A2_DOMAIN2_INTEGRATION_CLARIFICATIONS.md).

Boundary rules:
  * Eligibility filtering (tenant, VERIFIED, eligible, non-REVOKED, deleted_at,
    equipment class, subsystem) and strict TOP_K truncation belong to Domain 2
    / repository SQL and MUST happen outside this module.
  * This module does NOT query the database, generate query embeddings,
    recompute cosine similarity, filter candidates, or apply a similarity cutoff.
  * Similarity indicates semantic resemblance, not diagnostic confidence.
"""
from __future__ import annotations

import math
from decimal import Decimal
from numbers import Real
from typing import Any, Mapping, Sequence

from .errors import RankingInputError


def _extract_sort_key(candidate: object, index: int) -> tuple[float, str]:
    """Validate required ranking fields and return (-similarity, case_reference)."""
    if not isinstance(candidate, Mapping):
        raise RankingInputError(
            f"Candidate at index {index} must be a mapping, got {type(candidate).__name__}."
        )

    case_id = candidate.get("case_id")
    if case_id is None or isinstance(case_id, bool) or (isinstance(case_id, str) and not case_id.strip()):
        raise RankingInputError(f"Candidate at index {index} is missing a valid 'case_id'.")

    case_reference = candidate.get("case_reference")
    if not isinstance(case_reference, str) or not case_reference.strip():
        raise RankingInputError(
            f"Candidate at index {index} (case_id={case_id!r}) is missing a non-empty string 'case_reference'."
        )

    raw_similarity = candidate.get("similarity")
    if raw_similarity is None or isinstance(raw_similarity, (bool, str, bytes, bytearray)):
        raise RankingInputError(
            f"Candidate '{case_reference}' must have a numeric 'similarity' score (got {type(raw_similarity).__name__})."
        )
    if not isinstance(raw_similarity, (int, float, Decimal, Real)):
        raise RankingInputError(
            f"Candidate '{case_reference}' has unsupported 'similarity' type: {type(raw_similarity).__name__}."
        )
    try:
        similarity = float(raw_similarity)
    except (TypeError, ValueError, ArithmeticError):
        raise RankingInputError(
            f"Candidate '{case_reference}' has non-numeric 'similarity': {raw_similarity!r}."
        ) from None

    if not math.isfinite(similarity):
        raise RankingInputError(
            f"Candidate '{case_reference}' has non-finite 'similarity': {raw_similarity!r}."
        )

    return (-similarity, case_reference)


def rank_eligible_candidates(
    candidates: Sequence[Mapping[str, Any]],
    *,
    query_context: Mapping[str, Any] | str | None = None,
) -> list[dict[str, Any]]:
    """Order already-eligible candidate cases by similarity descending, tie-breaking by case_reference ascending.

    Parameters
    ----------
    candidates:
        Sequence of already-eligible candidate mappings (e.g., rows from
        ``PostgresRepository.search()`` or ``InMemoryRepository.search()``),
        each carrying ``case_id``, ``case_reference``, and precomputed finite
        ``similarity``.
    query_context:
        Optional query context passed by retrieval callers for interface parity.
        Never used for filtering or score invention inside the ranker.

    Notes
    -----
    Preserves duplicate ``case_id`` entries and finite out-of-range numeric
    ``similarity`` values without silent filtering, deduplication, or score
    clipping; upstream eligibility and deduplication remain caller/repository
    responsibilities.

    Returns
    -------
    list[dict[str, Any]]
        New list of shallow-copied candidate dicts preserving every original ID,
        metadata field, and similarity value, ordered deterministically without
        filtering or top-K slicing.
    """
    _ = query_context  # accepted for contract parity; ranking depends solely on precomputed similarity & case_reference
    if candidates is None or isinstance(candidates, (str, bytes, Mapping)):
        raise RankingInputError(
            f"candidates must be a sequence of candidate mappings, got {type(candidates).__name__}."
        )
    try:
        items = list(candidates)
    except TypeError:
        raise RankingInputError(
            f"candidates must be a sequence of candidate mappings, got {type(candidates).__name__}."
        ) from None

    if not items:
        return []

    keyed: list[tuple[tuple[float, str], int, dict[str, Any]]] = []
    for idx, row in enumerate(items):
        sort_key = _extract_sort_key(row, idx)
        keyed.append((sort_key, idx, dict(row)))

    keyed.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in keyed]
