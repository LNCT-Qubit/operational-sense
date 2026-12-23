
from dataclasses import dataclass


@dataclass
class RelaxedLaneDecision:
    enabled: bool
    background_only: bool
    informational_only: bool
    warning_required: bool
    counted_as_strict: bool


def decide_relaxed_lane(
    strict_count,
    equipment_present=True,
    subsystem_present=True,
    same_tenant=True,
    verified=True,
    revoked=False,
    weak_match=False,
    model_mismatch=False,
    model_missing=False
):
    if strict_count not in (0, 1, 2, 3):
        raise ValueError("strict_count must be 0, 1, 2 or 3")

    eligible = same_tenant and verified and not revoked

    enabled = strict_count < 3 and eligible

    background_only = enabled and not equipment_present

    warning_required = (
        background_only
        or (enabled and not subsystem_present)
        or (enabled and weak_match)
        or (enabled and model_mismatch)
        or (enabled and model_missing)
    )

    return RelaxedLaneDecision(
        enabled=enabled,
        background_only=background_only,
        informational_only=enabled,
        warning_required=warning_required,
        counted_as_strict=False
    )


def evaluate_model_match(
    query_model_designation: str | None,
    candidate_model_designation: str | None,
) -> tuple[str, bool, bool]:
    """Compare requested vs. candidate equipment model designation.

    Returns ``(status, model_mismatch, model_missing)`` where ``status`` aligns with
    ``Sprint_3_API_Contract.md`` (``SAME``, ``DIFFERENT``, ``NOT_RECORDED``, ``NOT_COMPARED``).
    """
    q_clean = query_model_designation.strip() if isinstance(query_model_designation, str) else ""
    if not q_clean:
        return ("NOT_COMPARED", False, False)
    c_clean = candidate_model_designation.strip() if isinstance(candidate_model_designation, str) else ""
    if not c_clean:
        return ("NOT_RECORDED", False, True)
    if q_clean.casefold() == c_clean.casefold():
        return ("SAME", False, False)
    return ("DIFFERENT", True, False)
