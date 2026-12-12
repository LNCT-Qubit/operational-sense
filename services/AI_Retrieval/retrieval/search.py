"""Similarity search over eligible historical cases (top three) and relaxed/context lane policy.

SAFETY: results are SIMILAR HISTORICAL CASES, not diagnoses. Similarity is a text
similarity score, not a probability that the cause is the same. Corrective actions
and diagnostic steps are shown only for TRUSTED (verified + eligible) cases and are
labelled as historical information that still needs supervisor/site-procedure approval.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from . import eligibility
from .embedder import EmbeddingService, to_pgvector_literal, validate_query
from .errors import InvalidQueryError
from .ranking import rank_eligible_candidates
from .relaxed_lane import decide_relaxed_lane, evaluate_model_match

log = logging.getLogger("retrieval.search")

TOP_K = 3

NOTICE = (
    "These are similar HISTORICAL cases, not a diagnosis. Similarity does not show that the cause "
    "or action is the same for your equipment. Any action needs supervisor approval and your site's "
    "safety procedures (isolation / LOTO) before work."
)
DEMO_NOTICE = (
    "DEMO MODE: results include DRAFT/SUBMITTED synthetic cases that have not had expert review. "
    "They are not trusted evidence. Causes, actions and steps are withheld for them."
)
FILTER_NOTE = (
    "A subsystem filter only matches cases whose subsystem_id is set; cases with only a "
    "source subsystem label (subsystem_id NULL) are excluded by that filter."
)
RELAXED_NOTICE = (
    "Relaxed — informational context: these verified historical cases have a different or unrecorded "
    "subsystem and are never counted as strict matches."
)
BACKGROUND_NOTICE = (
    "Equipment not confirmed: results are background reading only and may be less relevant."
)

# Fields whose absence is worth telling the user about.
_TRACKED_METADATA = ("subsystem_id", "component_name", "symptom_category", "source_reliability")


@dataclass
class SearchResult:
    rank: int
    case_id: str
    case_reference: str
    similarity: float
    evidence_level: str
    case_status: str
    retrieval_eligibility: str
    equipment_class_id: Optional[str]
    subsystem_id: Optional[int]
    subsystem_source_label: Optional[str]
    component_name: Optional[str]
    symptom_category: Optional[str]
    symptom_text: Optional[str]
    symptom_structured: Optional[str]
    source_reliability: Optional[str]
    is_synthetic: Optional[bool]
    historical_suspected_cause: Optional[str] = None   # unconfirmed, TRUSTED cases only
    historical_action_text: Optional[str] = None       # TRUSTED cases only
    diagnostic_steps: list = field(default_factory=list)  # TRUSTED cases, only if requested
    missing_metadata: list = field(default_factory=list)
    details_withheld_reason: Optional[str] = None


@dataclass
class SearchResponse:
    status: str                      # "OK" or "NO_RESULTS"
    query: str
    results: list
    filters: dict
    embedding_model: str
    include_demo: bool
    notice: str = NOTICE
    warnings: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class RelaxedContextHit:
    rank: int
    case_id: str
    case_reference: str
    similarity: float
    evidence_level: str
    equipment_class_id: Optional[str]
    subsystem_id: Optional[int]
    subsystem_source_label: Optional[str]
    symptom_text: Optional[str]
    model_designation: Optional[str]
    model_match: str
    is_synthetic: Optional[bool]
    tier3_approval_required: bool
    informational_only: bool = True
    counted_as_strict: bool = False
    background_only: bool = False
    warning_required: bool = False
    lane_label: str = "Relaxed — informational context"
    warnings: list = field(default_factory=list)


@dataclass
class RelaxedSearchResponse:
    strict_status: str               # "OK" | "NO_RESULTS" | "SUBSYSTEM_NOT_CONFIRMED" | "EQUIPMENT_NOT_CONFIRMED"
    strict_results: list
    context_kind: str                # "NONE" | "RELAXED" | "BACKGROUND"
    context_results: list
    query: str
    filters: dict
    embedding_model: str
    include_demo: bool
    notice: str = NOTICE
    warnings: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _normalize_org_id(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _filter_and_rank_rows(repo: Any, rows: list[dict], *, include_demo: bool,
                          min_similarity: Optional[float], query_context: dict) -> list[tuple[dict, str, float]]:
    """Apply defense-in-depth eligibility/tenant/soft-delete checks, then A2 rank_eligible_candidates."""
    repo_org = _normalize_org_id(getattr(repo, "organization_id", None))
    if repo_org is None:
        log.error("Dropped all candidates: repository tenant identity is missing")
        return []
    eligible_rows: list[dict] = []
    for row in rows:
        if row.get("deleted_at") is not None:
            log.error("Dropped %s: soft-deleted", row.get("case_reference"))
            continue
        row_org = _normalize_org_id(row.get("organization_id"))
        if row_org is None or row_org != repo_org:
            log.error("Dropped %s: missing or wrong tenant", row.get("case_reference"))
            continue
        level = eligibility.evidence_level(row.get("case_status"), row.get("retrieval_eligibility"),
                                           include_demo=include_demo)
        if level is None:
            log.error("Dropped %s: not eligible", row.get("case_reference"))
            continue
        eligible_rows.append(dict(row, _evidence_level=level))

    ranked = rank_eligible_candidates(eligible_rows, query_context=query_context)
    out: list[tuple[dict, str, float]] = []
    for row in ranked:
        similarity = float(row["similarity"])
        if min_similarity is not None and similarity < min_similarity:
            continue
        level = row.pop("_evidence_level")
        out.append((row, level, similarity))
    return out


def _build_search_result(row: dict, level: str, similarity: float, rank: int) -> SearchResult:
    item = SearchResult(
        rank=rank, case_id=str(row["case_id"]), case_reference=row.get("case_reference"),
        similarity=round(similarity, 6), evidence_level=level,
        case_status=row.get("case_status"), retrieval_eligibility=row.get("retrieval_eligibility"),
        equipment_class_id=row.get("equipment_class_id"), subsystem_id=row.get("subsystem_id"),
        subsystem_source_label=row.get("subsystem_source_label"),
        component_name=row.get("component_name"), symptom_category=row.get("symptom_category"),
        symptom_text=row.get("symptom_text"), symptom_structured=row.get("symptom_structured"),
        source_reliability=row.get("source_reliability"), is_synthetic=row.get("is_synthetic"),
        missing_metadata=[f for f in _TRACKED_METADATA if row.get(f) in (None, "")],
    )
    if level == eligibility.TRUSTED:
        item.historical_suspected_cause = row.get("primary_suspected_cause")
        item.historical_action_text = row.get("corrective_action_text")
    else:
        item.details_withheld_reason = "Case is not verified; causes/actions/steps are not shown."
    return item


def search_similar_cases(repo: Any, service: EmbeddingService, query: str, *,
                         equipment_class_id: Optional[str] = None,
                         subsystem_id: Optional[int] = None,
                         equipment_model_id: Optional[str] = None,
                         taxonomy_code: Optional[str] = None, failure_mode_id: Optional[str] = None,
                         is_synthetic: Optional[bool] = None,
                         include_demo: bool = False, include_steps: bool = False,
                         limit: int = TOP_K, min_similarity: Optional[float] = None) -> SearchResponse:
    cleaned = validate_query(query, service.settings.max_query_chars)  # raises InvalidQueryError
    if not isinstance(limit, int) or limit < 1:
        raise InvalidQueryError("limit must be a positive whole number.")
    limit = min(limit, TOP_K)
    if min_similarity is None:
        min_similarity = service.settings.min_similarity

    log.info("Search: %d characters, class=%s, subsystem=%s, demo=%s",
             len(cleaned), equipment_class_id, subsystem_id, include_demo)

    if service.is_mock and not getattr(repo, "ALLOWS_MOCK_VECTORS", False):
        service.require_real("searching a real database")           # raises MockEmbeddingError

    repo_org = _normalize_org_id(getattr(repo, "organization_id", None))
    if repo_org is None:
        log.error("Search blocked: repository tenant identity is missing")
        warnings = [
            "Tenant identity is missing; retrieval failed closed with no results.",
            "No eligible similar historical cases were found. This does not mean the "
            "problem is new or safe; continue with your normal troubleshooting procedure.",
        ]
        return SearchResponse(
            status="NO_RESULTS", query=cleaned, results=[],
            filters={"equipment_class_id": equipment_class_id, "subsystem_id": subsystem_id,
                     "equipment_model_id": equipment_model_id, "taxonomy_code": taxonomy_code,
                     "failure_mode_id": failure_mode_id, "is_synthetic": is_synthetic},
            embedding_model=service.model_name, include_demo=include_demo, warnings=warnings,
        )

    vector = service.embed_query(cleaned)
    rows = repo.search(
        to_pgvector_literal(vector), include_demo=include_demo, limit=limit,
        equipment_class_id=equipment_class_id, subsystem_id=subsystem_id,
        equipment_model_id=equipment_model_id, taxonomy_code=taxonomy_code,
        failure_mode_id=failure_mode_id, is_synthetic=is_synthetic,
        embedding_model=service.model_name,
    )

    ranked_rows = _filter_and_rank_rows(
        repo,
        rows,
        include_demo=include_demo,
        min_similarity=min_similarity,
        query_context={"query": cleaned, "equipment_class_id": equipment_class_id, "subsystem_id": subsystem_id},
    )

    results: list[SearchResult] = []
    for idx, (row, level, similarity) in enumerate(ranked_rows[:TOP_K], start=1):
        results.append(_build_search_result(row, level, similarity, idx))

    if include_steps:
        trusted = [r for r in results if r.evidence_level == eligibility.TRUSTED]
        steps = repo.fetch_steps([r.case_id for r in trusted])
        for r in trusted:
            r.diagnostic_steps = steps.get(r.case_id, [])

    warnings = []
    if include_demo:
        warnings.append(DEMO_NOTICE)
    if subsystem_id is not None:
        warnings.append(FILTER_NOTE)
    if not results:
        warnings.append("No eligible similar historical cases were found. This does not mean the "
                        "problem is new or safe; continue with your normal troubleshooting procedure.")

    return SearchResponse(
        status="OK" if results else "NO_RESULTS", query=cleaned, results=results,
        filters={"equipment_class_id": equipment_class_id, "subsystem_id": subsystem_id,
                 "equipment_model_id": equipment_model_id, "taxonomy_code": taxonomy_code,
                 "failure_mode_id": failure_mode_id, "is_synthetic": is_synthetic},
        embedding_model=service.model_name, include_demo=include_demo, warnings=warnings,
    )


def search_with_relaxed_lane(repo: Any, service: EmbeddingService, query: str, *,
                             equipment_class_id: Optional[str] = None,
                             subsystem_id: Optional[int] = None,
                             model_designation: Optional[str] = None,
                             equipment_model_id: Optional[str] = None,
                             taxonomy_code: Optional[str] = None,
                             failure_mode_id: Optional[str] = None,
                             is_synthetic: Optional[bool] = None,
                             include_demo: bool = False,
                             include_steps: bool = False,
                             limit: int = TOP_K,
                             min_similarity: Optional[float] = None,
                             weak_match: bool = False) -> RelaxedSearchResponse:
    """Execute strict top-K search and, when strict count < 3, S3-05 relaxed/context retrieval.

    ``limit`` is capped at ``TOP_K`` (3) and bounds the maximum hits returned in each lane
    (``strict_results`` up to ``limit``, and independent ``context_results`` up to ``limit``).
    """
    cleaned = validate_query(query, service.settings.max_query_chars)
    if not isinstance(limit, int) or limit < 1:
        raise InvalidQueryError("limit must be a positive whole number.")
    limit = min(limit, TOP_K)
    if min_similarity is None:
        min_similarity = service.settings.min_similarity

    if service.is_mock and not getattr(repo, "ALLOWS_MOCK_VECTORS", False):
        service.require_real("searching a real database")

    equipment_present = bool(isinstance(equipment_class_id, str) and equipment_class_id.strip())
    subsystem_present = subsystem_id is not None

    repo_org = _normalize_org_id(getattr(repo, "organization_id", None))
    has_tenant = repo_org is not None
    if not has_tenant:
        log.error("Relaxed search blocked: repository tenant identity is missing")
        return RelaxedSearchResponse(
            strict_status="NO_RESULTS",
            strict_results=[],
            context_kind="NONE",
            context_results=[],
            query=cleaned,
            filters={"equipment_class_id": equipment_class_id, "subsystem_id": subsystem_id,
                     "model_designation": model_designation, "equipment_model_id": equipment_model_id},
            embedding_model=service.model_name,
            include_demo=include_demo,
            warnings=["Tenant identity is missing; strict and relaxed retrieval failed closed with no results."],
        )

    vector = service.embed_query(cleaned)
    query_literal = to_pgvector_literal(vector)

    strict_results: list[SearchResult] = []
    if equipment_present and subsystem_present:
        strict_rows = repo.search(
            query_literal, include_demo=include_demo, limit=limit,
            equipment_class_id=equipment_class_id, subsystem_id=subsystem_id,
            equipment_model_id=equipment_model_id, taxonomy_code=taxonomy_code,
            failure_mode_id=failure_mode_id, is_synthetic=is_synthetic,
            embedding_model=service.model_name,
        )
        ranked_strict = _filter_and_rank_rows(
            repo,
            strict_rows,
            include_demo=include_demo,
            min_similarity=min_similarity,
            query_context={"query": cleaned, "equipment_class_id": equipment_class_id, "subsystem_id": subsystem_id},
        )
        for idx, (row, level, sim) in enumerate(ranked_strict[:TOP_K], start=1):
            strict_results.append(_build_search_result(row, level, sim, idx))
        if include_steps:
            trusted = [r for r in strict_results if r.evidence_level == eligibility.TRUSTED]
            steps = repo.fetch_steps([r.case_id for r in trusted])
            for r in trusted:
                r.diagnostic_steps = steps.get(r.case_id, [])
        strict_status = "OK" if strict_results else "NO_RESULTS"
    elif not equipment_present:
        strict_status = "EQUIPMENT_NOT_CONFIRMED"
    else:
        strict_status = "SUBSYSTEM_NOT_CONFIRMED"

    warnings: list[str] = []
    if include_demo:
        warnings.append(DEMO_NOTICE)

    lane_decision = decide_relaxed_lane(
        len(strict_results),
        equipment_present=equipment_present,
        subsystem_present=subsystem_present,
        same_tenant=has_tenant,
        verified=not include_demo,
        revoked=False,
        weak_match=weak_match,
        model_mismatch=False,
        model_missing=False,
    )

    if not lane_decision.enabled:
        if include_demo and len(strict_results) < TOP_K:
            warnings.append("Relaxed lane requires verified cases and is disabled in demo mode.")
        return RelaxedSearchResponse(
            strict_status=strict_status,
            strict_results=strict_results,
            context_kind="NONE",
            context_results=[],
            query=cleaned,
            filters={"equipment_class_id": equipment_class_id, "subsystem_id": subsystem_id,
                     "model_designation": model_designation, "equipment_model_id": equipment_model_id},
            embedding_model=service.model_name,
            include_demo=include_demo,
            warnings=warnings,
        )

    strict_ids = [r.case_id for r in strict_results]
    try:
        relaxed_rows = repo.search(
            query_literal, include_demo=False, limit=limit,
            equipment_class_id=equipment_class_id if equipment_present else None,
            subsystem_id=None,
            equipment_model_id=None,
            taxonomy_code=taxonomy_code,
            failure_mode_id=failure_mode_id,
            is_synthetic=is_synthetic,
            embedding_model=service.model_name,
            exclude_case_ids=strict_ids,
        )
    except TypeError:
        # Backward compatibility if a repository double does not accept exclude_case_ids
        relaxed_rows = repo.search(
            query_literal, include_demo=False, limit=limit + len(strict_ids),
            equipment_class_id=equipment_class_id if equipment_present else None,
            subsystem_id=None,
            equipment_model_id=None,
            taxonomy_code=taxonomy_code,
            failure_mode_id=failure_mode_id,
            is_synthetic=is_synthetic,
            embedding_model=service.model_name,
        )
        strict_id_set = set(strict_ids)
        relaxed_rows = [r for r in relaxed_rows if str(r.get("case_id")) not in strict_id_set]

    ranked_relaxed = _filter_and_rank_rows(
        repo,
        relaxed_rows,
        include_demo=False,
        min_similarity=min_similarity,
        query_context={"query": cleaned, "equipment_class_id": equipment_class_id, "subsystem_id": None, "lane": "relaxed"},
    )

    candidate_decisions = []
    for row, level, sim in ranked_relaxed[:limit]:
        row_org = _normalize_org_id(row.get("organization_id"))
        cand_same_tenant = (row_org is not None and row_org == repo_org)
        cand_revoked = (
            row.get("case_status") == "REVOKED"
            or row.get("deleted_at") is not None
            or row.get("historical_status") == "REVOKED"
        )
        cand_verified = (
            level == eligibility.TRUSTED
            and row.get("case_status") in eligibility.TRUSTED_STATUSES
            and row.get("retrieval_eligibility") == eligibility.TRUSTED_ELIGIBILITY
        )
        cand_model = row.get("model_designation") or (str(row["equipment_model_id"]) if row.get("equipment_model_id") else None)
        model_status, is_mismatch, is_missing = evaluate_model_match(model_designation, cand_model)
        hit_decision = decide_relaxed_lane(
            len(strict_results),
            equipment_present=equipment_present,
            subsystem_present=(row.get("subsystem_id") is not None and subsystem_present),
            same_tenant=cand_same_tenant,
            verified=cand_verified,
            revoked=cand_revoked,
            weak_match=weak_match,
            model_mismatch=is_mismatch,
            model_missing=is_missing,
        )
        if not hit_decision.enabled:
            log.error("Dropped relaxed candidate %s: failed relaxed-lane policy gate", row.get("case_reference"))
            continue
        candidate_decisions.append((row, level, sim, cand_model, model_status, is_mismatch, is_missing, hit_decision))

    steps_map: dict[str, list[dict]] = {}
    if include_steps and candidate_decisions:
        trusted_ids = [str(row["case_id"]) for row, level, *_ in candidate_decisions if level == eligibility.TRUSTED]
        if trusted_ids:
            steps_map = repo.fetch_steps(trusted_ids)

    context_results: list[RelaxedContextHit] = []
    for idx, (row, level, sim, cand_model, model_status, is_mismatch, is_missing, hit_decision) in enumerate(candidate_decisions, start=1):
        if include_steps:
            case_steps = steps_map.get(str(row["case_id"]), [])
            # Never bypass Tier 3 / supervisor approval safety gates.
            tier3_required = bool(row.get("tier3_approval_required")) or any(
                (s.get("tier") == 3 or bool(s.get("supervisor_approval_required")))
                for s in case_steps
            ) or (level != eligibility.TRUSTED)
        else:
            # Steps were not fetched; fail closed so Tier 3 / supervisor approval gates are never bypassed.
            tier3_required = True

        hit_warnings = []
        if hit_decision.background_only:
            hit_warnings.append(BACKGROUND_NOTICE)
        if not subsystem_present or row.get("subsystem_id") is None:
            hit_warnings.append("Subsystem differs or is unrecorded; informational context only.")
        if is_mismatch:
            hit_warnings.append("Model mismatch: recorded equipment model differs from query.")
        elif is_missing:
            hit_warnings.append("Model not recorded for this historical case.")
        if weak_match:
            hit_warnings.append("Weak semantic match; review carefully.")

        context_results.append(
            RelaxedContextHit(
                rank=idx,
                case_id=str(row["case_id"]),
                case_reference=row.get("case_reference"),
                similarity=round(sim, 6),
                evidence_level=level,
                equipment_class_id=row.get("equipment_class_id"),
                subsystem_id=row.get("subsystem_id"),
                subsystem_source_label=row.get("subsystem_source_label"),
                symptom_text=row.get("symptom_text"),
                model_designation=cand_model,
                model_match=model_status,
                is_synthetic=row.get("is_synthetic"),
                tier3_approval_required=tier3_required,
                informational_only=hit_decision.informational_only,
                counted_as_strict=hit_decision.counted_as_strict,
                background_only=hit_decision.background_only,
                warning_required=hit_decision.warning_required,
                lane_label="Background reading — equipment not confirmed" if hit_decision.background_only else "Relaxed — informational context",
                warnings=hit_warnings,
            )
        )

    context_kind = "BACKGROUND" if lane_decision.background_only else "RELAXED"
    if lane_decision.background_only:
        warnings.append(BACKGROUND_NOTICE)
    else:
        warnings.append(RELAXED_NOTICE)
    if not subsystem_present and equipment_present:
        warnings.append("Subsystem not confirmed: strict retrieval skipped; showing same-class informational context only.")
    if weak_match:
        warnings.append("Weak relevance signaled; no unapproved numeric threshold applied.")
    if not strict_results and not context_results:
        warnings.append("No eligible similar historical cases were found in strict or relaxed lanes.")

    return RelaxedSearchResponse(
        strict_status=strict_status,
        strict_results=strict_results,
        context_kind=context_kind,
        context_results=context_results,
        query=cleaned,
        filters={"equipment_class_id": equipment_class_id, "subsystem_id": subsystem_id,
                 "model_designation": model_designation, "equipment_model_id": equipment_model_id},
        embedding_model=service.model_name,
        include_demo=include_demo,
        warnings=warnings,
    )
