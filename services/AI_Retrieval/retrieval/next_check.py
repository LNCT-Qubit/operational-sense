"""Falsification-based guided next-check selector (Sprint 3 Page T5).

Solves symptom collision by ordering checks strictly by effort/risk tier
(Tier 1 Visual -> Tier 2 Non-Invasive -> Tier 3 Intrusive) and prioritizing
checks that discriminate between competing verified hypotheses.
Every returned check cites at least one verified case, or explicitly declares
no_evidence=True when no verified matched cases exist.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

SAFETY_BANNER = "Diagnosis is not confirmed — perform one check at a time."

_DIFF_KEYWORDS = (
    "distinguish",
    "differenti",
    "versus",
    "vs",
    "confirm",
    "rule out",
    "isolate",
    "check whether",
)


def _norm_text(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _extract_hypotheses(matched_cases: Sequence[Mapping[str, Any]]) -> list[str]:
    hypotheses: list[str] = []
    seen: set[str] = set()
    for case in matched_cases:
        cause = str(case.get("confirmed_cause") or case.get("primary_suspected_cause") or "").strip()
        key = _norm_text(cause)
        if key and key not in seen:
            seen.add(key)
            hypotheses.append(cause)
    return hypotheses


def _case_ref(case: Mapping[str, Any]) -> str:
    return str(case.get("case_reference") or case.get("case_id") or "")


def _discriminates(case: Mapping[str, Any], step: Mapping[str, Any], hypotheses: Sequence[str]) -> bool:
    if len(hypotheses) < 2:
        return False
    step_blob = " ".join(
        _norm_text(step.get(k))
        for k in ("diagnostic_question", "check_measurement", "expected_observation", "possible_failure_indication")
    )
    diff_blob = _norm_text(case.get("differential_diagnosis"))
    if step.get("possible_failure_indication") or diff_blob:
        return True
    if any(kw in step_blob for kw in _DIFF_KEYWORDS):
        return True
    matched_h = sum(1 for h in hypotheses if any(tok in step_blob for tok in re.findall(r"[a-z0-9]{4,}", h.lower())))
    return matched_h >= 1


def suggest_next_check(
    matched_cases: Sequence[Mapping[str, Any]],
    steps_by_case: Mapping[str, Sequence[Mapping[str, Any]]],
    completed_steps: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Select strictly ONE next verification step (Tier 1 -> Tier 2 -> Tier 3)."""
    step_order = len(completed_steps) + 1

    if not matched_cases:
        return {
            "no_evidence": True,
            "safety_banner": SAFETY_BANNER,
            "step_order": step_order,
            "tier": 1,
            "check_title": "Standard safe external inspection & supervisor escalation",
            "procedure": (
                "No verified historical cases matched this observation. "
                "Follow site SOP and consult a supervisor before performing any intrusive checks."
            ),
            "safety_warning": "No historical evidence supports an automated diagnostic check.",
            "requires_supervisor_approval": False,
            "requires_loto": False,
            "cited_case_ids": [],
            "differentiates_between": [],
            "can_proceed_to_resolution": True,
        }

    done_texts: set[str] = set()
    done_keys: set[tuple[int, int]] = set()
    has_abnormal_discriminating = False
    for done in completed_steps:
        for k in ("recommended_check", "check_title", "check_measurement"):
            t = _norm_text(done.get(k))
            if t:
                done_texts.add(t)
        if done.get("tier") is not None and done.get("step_number") is not None:
            done_keys.add((int(done["tier"]), int(done["step_number"])))
        res = str(done.get("technician_result") or "").upper()
        tier_done = int(done.get("tier") or 1)
        if res == "ABNORMAL" and (tier_done >= 2 or bool(done.get("differentiates_between"))):
            has_abnormal_discriminating = True

    hypotheses = _extract_hypotheses(matched_cases)
    differentiates = hypotheses[:2] if len(hypotheses) >= 2 else []

    candidates: list[tuple[tuple[int, int, int, int], Mapping[str, Any], Mapping[str, Any]]] = []
    for case_idx, case in enumerate(matched_cases):
        cid = str(case.get("case_id") or "")
        for step in steps_by_case.get(cid, ()):
            title = str(step.get("check_measurement") or step.get("check_title") or "").strip()
            norm_title = _norm_text(title)
            tier = int(step.get("tier") or 1)
            step_num = int(step.get("step_number") or 0)
            if not norm_title or norm_title in done_texts:
                continue
            if step_num and (tier, step_num) in done_keys:
                continue

            is_discriminating = _discriminates(case, step, hypotheses)
            # Strict Tier ordering (1 < 2 < 3); within same tier, prioritize collision discrimination, then case rank, then step_number.
            sort_key = (tier, 0 if is_discriminating else 1, case_idx, step_num)
            candidates.append((sort_key, case, step))

    candidates.sort(key=lambda item: item[0])

    if candidates:
        _, chosen_case, chosen_step = candidates[0]
        tier = int(chosen_step.get("tier") or 1)
        remaining_t1_t2 = sum(1 for k, _, _ in candidates[1:] if k[0] in (1, 2))
        cited_refs = [_case_ref(chosen_case)]
        if differentiates:
            for c in matched_cases:
                ref = _case_ref(c)
                if ref and ref not in cited_refs and len(cited_refs) < 2:
                    cited_refs.append(ref)

        procedure_parts = [
            str(chosen_step.get("diagnostic_question") or "").strip(),
            str(chosen_step.get("expected_observation") or "").strip(),
        ]
        procedure = " — ".join(p for p in procedure_parts if p) or f"Measure / inspect: {chosen_step['check_measurement']}"
        is_tier3 = tier == 3
        return {
            "no_evidence": False,
            "safety_banner": SAFETY_BANNER,
            "step_order": step_order,
            "tier": tier,
            "step_number": chosen_step.get("step_number"),
            "check_title": str(chosen_step.get("check_measurement") or "").strip(),
            "procedure": procedure,
            "safety_warning": chosen_step.get("safety_warning"),
            "requires_supervisor_approval": is_tier3 or bool(chosen_step.get("supervisor_approval_required")),
            "requires_loto": is_tier3,
            "cited_case_ids": [r for r in cited_refs if r],
            "differentiates_between": differentiates,
            "can_proceed_to_resolution": has_abnormal_discriminating or remaining_t1_t2 == 0,
        }

    # No remaining template rows: synthesize one grounded non-intrusive check citing verified cases.
    top_case = matched_cases[0]
    cited = [_case_ref(c) for c in matched_cases[:2] if _case_ref(c)]
    fallback_tier = 1 if not any(int(s.get("tier") or 1) == 1 for s in completed_steps) else 2
    title = (
        f"Differentiating visual & operating check for {top_case.get('equipment_class_id', 'equipment')}"
        if differentiates
        else f"Verify external symptom & operating parameters ({_case_ref(top_case)})"
    )
    diff_note = str(top_case.get("differential_diagnosis") or "").strip()
    procedure = diff_note or f"Cross-check observed symptom against verified case {_case_ref(top_case)} using non-invasive inspection."

    return {
        "no_evidence": False,
        "safety_banner": SAFETY_BANNER,
        "step_order": step_order,
        "tier": fallback_tier,
        "check_title": title,
        "procedure": procedure,
        "safety_warning": "Verify isolation and standard plant PPE before taking measurements.",
        "requires_supervisor_approval": False,
        "requires_loto": False,
        "cited_case_ids": cited,
        "differentiates_between": differentiates,
        "can_proceed_to_resolution": True,
    }
