"""Reproducible B3 multi-model Whisper benchmark & comparison script (CPU / offline-safe).

Evaluates registered Whisper configurations (plus optional ``--extra-models`` such
as ``tiny`` or ``base``) over the existing 33 B3 clips without modifying any audio
file, reference transcript, label, or existing baseline report.

Produces:
  * data/b3_noisy_eval/evaluation/transcription_model_comparison.json
  * data/b3_noisy_eval/evaluation/transcription_model_comparison.csv

Uncached models in offline mode are recorded as ``NOT_CACHED`` /
``DOWNLOAD_REQUIRED`` (or ``BACKEND_UNAVAILABLE`` if optional packages are not
installed) and are never counted as accuracy failures.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Optional

_AI_ENGINE_ROOT = Path(__file__).resolve().parent.parent
if str(_AI_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_AI_ENGINE_ROOT))

from app.transcription.config import HINGLISH_MODELS, TRANSCRIPTION_MODELS, TranscriptionConfig  # noqa: E402
from app.transcription.evaluation import devanagari_ratio, normalize_text, word_errors  # noqa: E402
from app.transcription.models import TranscriptionRequest  # noqa: E402
from app.transcription.quality_report import character_error_rate  # noqa: E402
from app.transcription.transcription_service import TranscriptionService  # noqa: E402
from app.transcription.whisper_provider import (  # noqa: E402
    WhisperProvider,
    clear_model_cache,
    get_model_cache_status,
)

DEFAULT_HANDOFF_JSON = (
    _AI_ENGINE_ROOT / "data" / "b3_noisy_eval" / "handoff" / "ashi_b3_handoff.json"
)
DEFAULT_OUT_JSON = (
    _AI_ENGINE_ROOT / "data" / "b3_noisy_eval" / "evaluation" / "transcription_model_comparison.json"
)
DEFAULT_OUT_CSV = (
    _AI_ENGINE_ROOT / "data" / "b3_noisy_eval" / "evaluation" / "transcription_model_comparison.csv"
)

INDUSTRIAL_INITIAL_PROMPT = (
    "Industrial maintenance log: centrifugal pump, mechanical seal, bearing, shaft, "
    "impeller, vibration, leakage, lubrication, discharge pressure, suction pressure, "
    "temperature, motor, gearbox, coupling, alignment, inspection, shutdown."
)
INDUSTRIAL_HOTWORDS = (
    "centrifugal pump mechanical seal bearing shaft impeller vibration leakage "
    "lubrication discharge suction pressure temperature motor gearbox coupling "
    "alignment inspection shutdown"
)

INDUSTRIAL_VOCAB_TERMS: tuple[str, ...] = (
    "pump",
    "motor",
    "compressor",
    "bearing",
    "seal",
    "shaft",
    "impeller",
    "vibration",
    "leak",
    "leakage",
    "lubrication",
    "pressure",
    "discharge",
    "suction",
    "temperature",
    "gearbox",
    "coupling",
    "alignment",
    "inspection",
    "shutdown",
    "valve",
    "oil",
    "separator",
    "winding",
    "current",
    "phase",
    "trip",
    "cooler",
    "fan",
    "drain",
)

# Documented Roman-Hinglish benign spelling equivalents used ONLY for the secondary
# spelling-normalized metric (strict WER always retains raw normalized words).
HINGLISH_SPELLING_EQUIVALENTS: dict[str, str] = {
    "sirph": "sirf",
    "lie": "liye",
    "mainne": "maine",
    "achchhi": "achi",
    "dhire": "dheere",
    "zyaada": "zyada",
    "aavaaz": "awaaz",
    "avaz": "awaaz",
    "nahi": "nahin",
    "me": "mein",
    "karne": "karne",
    "garam": "garam",
}


def get_memory_mb() -> tuple[Optional[float], Optional[float]]:
    """Return ``(current_rss_mb, process_peak_rss_mb)`` without requiring psutil."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.K32GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                wintypes.DWORD,
            ]
            k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            if k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                return (
                    round(counters.WorkingSetSize / (1024.0 * 1024.0), 2),
                    round(counters.PeakWorkingSetSize / (1024.0 * 1024.0), 2),
                )
        except Exception:  # noqa: BLE001
            return None, None
    try:
        import resource  # type: ignore[import]

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        mb = round(rss / 1024.0, 2) if sys.platform != "darwin" else round(rss / (1024.0 * 1024.0), 2)
        return mb, mb
    except Exception:  # noqa: BLE001
        return None, None


def get_peak_rss_mb() -> Optional[float]:
    _, peak = get_memory_mb()
    return peak


def classify_output_script(text: Optional[str]) -> tuple[str, float]:
    """Return ``(script_label, roman_hinglish_consistency)``."""
    if not text or not text.strip():
        return "empty", 0.0
    dev = devanagari_ratio(text)
    if dev == 0.0:
        return "roman", 1.0
    if dev >= 0.6:
        return "devanagari", round(1.0 - dev, 4)
    return "mixed", round(1.0 - dev, 4)


def detect_hallucination_or_loop(reference: str, hypothesis: str) -> bool:
    """Detect severe Whisper decoding repetition loops or extreme blowups."""
    hyp_words = normalize_text(hypothesis).split()
    ref_words = normalize_text(reference).split()
    if not hyp_words:
        return False
    # 4+ consecutive identical tokens or repeated bigram >= 4 consecutive times
    run = 1
    for idx in range(1, len(hyp_words)):
        if hyp_words[idx] == hyp_words[idx - 1]:
            run += 1
            if run >= 4:
                return True
        else:
            run = 1
    for i in range(len(hyp_words) - 7):
        bg = (hyp_words[i], hyp_words[i + 1])
        repeats = 1
        j = i + 2
        while j + 1 < len(hyp_words) and (hyp_words[j], hyp_words[j + 1]) == bg:
            repeats += 1
            j += 2
        if repeats >= 4:
            return True
    if ref_words and len(hyp_words) > max(20, int(len(ref_words) * 2.5)):
        return True
    return False


def technical_term_metrics(reference: str, hypothesis: str) -> tuple[int, int, list[str]]:
    """Return ``(matched_count, ref_term_count, missed_terms)`` over industrial terms."""
    ref_tokens = set(normalize_text(reference).split())
    hyp_tokens = set(normalize_text(hypothesis).split())
    expected = [t for t in INDUSTRIAL_VOCAB_TERMS if t in ref_tokens]
    missed = [t for t in expected if t not in hyp_tokens]
    return len(expected) - len(missed), len(expected), missed


def _hinglish_variant_normalize(text: str) -> str:
    tokens = normalize_text(text).split()
    return " ".join(HINGLISH_SPELLING_EQUIVALENTS.get(tok, tok) for tok in tokens)


def _percentile(values: list[float], pct: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * pct
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def _build_candidate_configs(
    qualities: list[str],
    extra_models: list[str],
    *,
    offline: bool,
    cpu_threads: int,
    initial_prompt: Optional[str] = None,
    hotwords: Optional[str] = None,
    label_suffix: str = "",
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for q in qualities:
        cfg = TranscriptionConfig.hinglish(
            q,
            local_files_only=offline,
            cpu_threads=cpu_threads,
            initial_prompt=initial_prompt,
            hotwords=hotwords,
        )
        candidates.append({
            "label": f"{q}{label_suffix}",
            "quality": q,
            "config": cfg,
            "spec": TRANSCRIPTION_MODELS[q],
        })
    for m in extra_models:
        cfg = TranscriptionConfig(
            model_name=m,
            profile="default",
            language="en",
            temperature=0.0,
            local_files_only=offline,
            cpu_threads=cpu_threads,
            initial_prompt=initial_prompt,
            hotwords=hotwords,
        )
        candidates.append({
            "label": f"{m}{label_suffix}",
            "quality": None,
            "config": cfg,
            "spec": None,
        })
    return candidates


def evaluate_candidate(
    candidate: dict[str, Any],
    items: list[dict[str, Any]],
    *,
    ai_root: Path = _AI_ENGINE_ROOT,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Evaluate one candidate config over *items*, cleanly classifying uncached models."""
    cfg: TranscriptionConfig = candidate["config"]
    label: str = candidate["label"]
    cache_info = get_model_cache_status(cfg)

    if cache_info["status"] in ("NOT_CACHED", "BACKEND_UNAVAILABLE"):
        status_label = (
            "DOWNLOAD_REQUIRED" if cache_info["status"] == "NOT_CACHED" else "BACKEND_UNAVAILABLE"
        )
        summary = {
            "label": label,
            "quality": candidate["quality"],
            "model_id": cfg.model_name,
            "backend": cfg.backend,
            "subdirectory": cfg.model_subdirectory,
            "compute_type": cfg.compute_type,
            "cpu_threads": cfg.cpu_threads,
            "experimental": cfg.experimental,
            "evaluation_status": status_label,
            "cache_status": cache_info["status"],
            "detail": cache_info.get("detail") or "Model weights not present in local cache.",
            "clips_evaluated": 0,
            "total_clips": len(items),
        }
        return summary, []

    clear_model_cache()
    provider = WhisperProvider(cfg)
    t_init0 = time.monotonic()
    try:
        provider._load_model()
    except Exception as exc:  # noqa: BLE001
        return {
            "label": label,
            "quality": candidate["quality"],
            "model_id": cfg.model_name,
            "backend": cfg.backend,
            "subdirectory": cfg.model_subdirectory,
            "compute_type": cfg.compute_type,
            "cpu_threads": cfg.cpu_threads,
            "experimental": cfg.experimental,
            "evaluation_status": "MODEL_INIT_FAILURE",
            "cache_status": cache_info["status"],
            "detail": getattr(exc, "safe_message", str(exc)),
            "clips_evaluated": 0,
            "total_clips": len(items),
        }, []
    init_seconds = round(time.monotonic() - t_init0, 4)

    service = TranscriptionService(config=cfg, provider=provider)
    rows: list[dict[str, Any]] = []

    latencies: list[float] = []
    rtfs: list[float] = []
    tot_err = 0
    tot_ref_w = 0
    norm_err = 0
    norm_ref_w = 0
    cal_err = 0
    cal_ref_w = 0
    cers: list[float] = []
    tech_hits = 0
    tech_total = 0
    script_scores: list[float] = []
    hallucinations = 0
    failures = 0

    for item in items:
        audio_abs = str((ai_root / item["audio_file"]).resolve())
        ref = item.get("reference_transcript") or ""
        res = service.transcribe(
            TranscriptionRequest(
                audio_path=audio_abs,
                language_hint=cfg.language,
            )
        )
        hyp = res.transcript or ""
        latency = res.processing_duration_seconds or 0.0
        dur = res.audio_duration_seconds or item.get("duration_seconds") or 0.0
        rtf = (latency / dur) if dur else None

        if res.status.value == "FAILED":
            failures += 1

        errs, n_ref = word_errors(ref, hyp)
        wer = (errs / n_ref) if n_ref else (0.0 if errs == 0 else 1.0)
        cer = character_error_rate(ref, hyp)

        n_errs, n_ref_norm = word_errors(_hinglish_variant_normalize(ref), _hinglish_variant_normalize(hyp))
        matched_t, total_t, missed_t = technical_term_metrics(ref, hyp)
        script_lbl, roman_score = classify_output_script(hyp)
        halluc = detect_hallucination_or_loop(ref, hyp)

        tot_err += errs
        tot_ref_w += n_ref
        norm_err += n_errs
        norm_ref_w += n_ref_norm
        if item.get("reference_status") == "REPO_HUMAN_VERIFIED_REF":
            cal_err += errs
            cal_ref_w += n_ref
        cers.append(cer)
        latencies.append(latency)
        if rtf is not None:
            rtfs.append(rtf)
        tech_hits += matched_t
        tech_total += total_t
        script_scores.append(roman_score)
        if halluc:
            hallucinations += 1

        rows.append({
            "model_id": cfg.model_name,
            "model_profile": label,
            "backend": cfg.backend,
            "audio_clip_id": item["sample_id"],
            "equipment_category": item.get("equipment_category"),
            "noise_condition": item.get("noise_condition"),
            "reference_status": item.get("reference_status"),
            "reference_transcript": ref,
            "predicted_transcript": hyp,
            "wer": round(wer, 4),
            "cer": round(cer, 4),
            "technical_terminology_errors": ",".join(missed_t),
            "technical_terms_matched": matched_t,
            "technical_terms_expected": total_t,
            "transcription_latency_s": round(latency, 4),
            "audio_duration_s": round(float(dur), 3),
            "real_time_factor": round(rtf, 4) if rtf is not None else None,
            "working_memory_mb": get_memory_mb()[0],
            "peak_memory_mb": get_memory_mb()[1],
            "model_init_time_s": init_seconds,
            "output_script": script_lbl,
            "roman_hinglish_consistency": round(roman_score, 4),
            "hallucination_or_loop": halluc,
            "status": res.status.value,
            "error_details": res.error_message or "",
        })

    working_mb, peak_mb = get_memory_mb()
    clear_model_cache()

    summary = {
        "label": label,
        "quality": candidate["quality"],
        "model_id": cfg.model_name,
        "backend": cfg.backend,
        "subdirectory": cfg.model_subdirectory,
        "compute_type": cfg.compute_type,
        "cpu_threads": cfg.cpu_threads,
        "initial_prompt_enabled": bool(cfg.initial_prompt),
        "hotwords_enabled": bool(cfg.hotwords),
        "experimental": cfg.experimental,
        "evaluation_status": "EVALUATED",
        "cache_status": cache_info["status"],
        "clips_evaluated": len(rows),
        "total_clips": len(items),
        "model_init_time_s": init_seconds,
        "working_memory_mb": working_mb,
        "peak_memory_mb": peak_mb,
        "corpus_wer_strict_all_33": round(tot_err / tot_ref_w, 4) if tot_ref_w else None,
        "corpus_wer_hinglish_equiv_all_33": round(norm_err / norm_ref_w, 4) if norm_ref_w else None,
        "calibration_6_corpus_wer_verified": round(cal_err / cal_ref_w, 4) if cal_ref_w else None,
        "avg_wer": round(statistics.mean(r["wer"] for r in rows), 4) if rows else None,
        "avg_cer": round(statistics.mean(cers), 4) if cers else None,
        "avg_latency_s": round(statistics.mean(latencies), 4) if latencies else None,
        "p50_latency_s": round(_percentile(latencies, 0.50) or 0.0, 4) if latencies else None,
        "p95_latency_s": round(_percentile(latencies, 0.95) or 0.0, 4) if latencies else None,
        "avg_rtf": round(statistics.mean(rtfs), 4) if rtfs else None,
        "technical_vocabulary_accuracy": round(tech_hits / tech_total, 4) if tech_total else None,
        "roman_hinglish_consistency": round(statistics.mean(script_scores), 4) if script_scores else None,
        "hallucination_rate": round(hallucinations / len(rows), 4) if rows else None,
        "total_failures": failures,
    }
    return summary, rows


def write_human_review_csv(
    items: list[dict[str, Any]],
    all_rows: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    out_path: Path,
) -> None:
    """Write a human-review CSV marking verified vs unverified B3 references without altering source transcripts."""
    evaluated_labels = [
        s["label"]
        for s in summaries
        if s["evaluation_status"] == "EVALUATED" and not re.search(r"_t\d+$", s["label"])
    ]
    rows_by_clip_and_label: dict[tuple[str, str], dict[str, Any]] = {
        (r["audio_clip_id"], r["model_profile"]): r for r in all_rows
    }
    equiv_tokens = {k for k, v in HINGLISH_SPELLING_EQUIVALENTS.items() if k != v} | {
        v for k, v in HINGLISH_SPELLING_EQUIVALENTS.items() if k != v
    }
    prompt_vocab_set = set(INDUSTRIAL_VOCAB_TERMS) | {
        w
        for w in normalize_text(f"{INDUSTRIAL_INITIAL_PROMPT} {INDUSTRIAL_HOTWORDS}").split()
        if w not in ("industrial", "maintenance", "log")
    }

    review_rows: list[dict[str, Any]] = []
    for item in items:
        cid = item["sample_id"]
        ref = item.get("reference_transcript") or ""
        ref_status = item.get("reference_status") or "PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED"
        ver_flag = "VERIFIED" if ref_status == "REPO_HUMAN_VERIFIED_REF" else "UNVERIFIED"
        noise_cond = item.get("noise_condition") or ""

        ref_tokens = normalize_text(ref).split()
        ref_token_set = set(ref_tokens)
        fast_divergent = list(item.get("uncertain_words") or [])
        hinglish_variants_in_ref: list[str] = []
        for tok in ref_tokens:
            if tok in equiv_tokens and tok not in hinglish_variants_in_ref:
                hinglish_variants_in_ref.append(tok)

        ambig: list[str] = []
        for tok in fast_divergent:
            if tok not in ambig:
                ambig.append(tok)
        for tok in hinglish_variants_in_ref:
            if tok not in ambig:
                ambig.append(tok)

        expected_terms = [t for t in INDUSTRIAL_VOCAB_TERMS if t in ref_token_set]
        missed_by_term: dict[str, list[str]] = {t: [] for t in expected_terms}
        predicted_non_ref_terms: list[str] = []
        empty_output_models: list[str] = []
        missing_prediction_models: list[str] = []
        failed_models: list[str] = []
        loop_flags: list[str] = []

        preds_summary: dict[str, Any] = {}
        per_model_cols: dict[str, str] = {}
        for lbl in evaluated_labels:
            r = rows_by_clip_and_label.get((cid, lbl))
            if r is None:
                missing_prediction_models.append(lbl)
                preds_summary[lbl] = {"status": "MISSING", "text": None}
                per_model_cols[f"pred_{lbl}"] = "[MISSING_PREDICTION]"
                continue

            raw_pred = r.get("predicted_transcript") or ""
            row_status = str(r.get("status") or "COMPLETED")
            if row_status == "FAILED":
                failed_models.append(lbl)
                preds_summary[lbl] = {"status": "FAILED", "text": raw_pred}
                per_model_cols[f"pred_{lbl}"] = "[FAILED]"
            elif row_status == "EMPTY" or not raw_pred.strip():
                empty_output_models.append(lbl)
                preds_summary[lbl] = {"status": "EMPTY", "text": ""}
                per_model_cols[f"pred_{lbl}"] = "[EMPTY_OUTPUT]"
            else:
                preds_summary[lbl] = {"status": row_status, "text": raw_pred}
                per_model_cols[f"pred_{lbl}"] = raw_pred

            if r.get("hallucination_or_loop"):
                loop_flags.append(lbl)

            if r.get("technical_terminology_errors"):
                for t in str(r["technical_terminology_errors"]).split(","):
                    if t in missed_by_term:
                        missed_by_term[t].append(lbl)

            hyp_tokens = set(normalize_text(raw_pred).split())
            extra_terms = sorted((hyp_tokens & prompt_vocab_set) - ref_token_set)
            if extra_terms:
                predicted_non_ref_terms.append(f"{lbl}: {', '.join(extra_terms)}")

        tech_confirm: list[str] = []
        for t in expected_terms:
            missers = missed_by_term[t]
            if missers:
                tech_confirm.append(f"{t} (missed_by: {','.join(missers)})")
            else:
                tech_confirm.append(t)

        fast_row = rows_by_clip_and_label.get((cid, "fast"))
        fast_p_row = rows_by_clip_and_label.get((cid, "fast_prompted"))
        fast_wer_val = float(fast_row["wer"]) if fast_row else None
        if ver_flag == "UNVERIFIED" and noise_cond == "clean":
            priority = "P1_CLEAN_SOURCE_VERIFY"
        elif empty_output_models or any(m.startswith("fast") for m in loop_flags):
            priority = "P2_EMPTY_OR_FAST_HALLUCINATION"
        elif ver_flag == "UNVERIFIED" and fast_wer_val is not None and fast_wer_val >= 0.70:
            priority = "P3_HIGH_WER_NOISY"
        elif ver_flag == "UNVERIFIED":
            priority = "P4_STANDARD_NOISY_CHECK"
        else:
            priority = "CAL_VERIFIED_SPOT_CHECK"

        row_dict: dict[str, Any] = {
            "clip_id": cid,
            "source_sample_id": item.get("source_sample_id") or "",
            "audio_filename": Path(item["audio_file"]).name,
            "audio_path": item["audio_file"],
            "equipment_category": item.get("equipment_category") or "",
            "noise_condition": noise_cond,
            "snr_db": "" if item.get("snr_db") is None else item["snr_db"],
            "duration_seconds": "" if item.get("duration_seconds") is None else item["duration_seconds"],
            "reference_verification_status": ver_flag,
            "reference_status_detail": ref_status,
            "review_priority": priority,
            "current_reference_transcript": ref,
            "model_predictions": json.dumps(preds_summary, ensure_ascii=False),
            **per_model_cols,
            "empty_output_models": "; ".join(empty_output_models),
            "missing_prediction_models": "; ".join(missing_prediction_models),
            "hallucination_or_loop_models": "; ".join(loop_flags),
            "expected_ref_industrial_terms": "; ".join(expected_terms),
            "predicted_non_ref_industrial_terms": "; ".join(predicted_non_ref_terms),
            "baseline_fast_divergent_tokens": "; ".join(fast_divergent),
            "hinglish_spelling_variants_in_ref": "; ".join(hinglish_variants_in_ref),
            "potentially_ambiguous_words": "; ".join(ambig),
            "industrial_terminology_needing_confirmation": "; ".join(tech_confirm),
            "reviewer_status": item.get("review_status") or "PENDING_ASHI_REVIEW",
            "reviewer_decision": "",
            "approved_human_transcript": "",
            "inaudible_or_uncertain_spans": "",
            "reviewer_notes": "",
            "reviewed_by": "",
            "reviewed_at": "",
        }
        review_rows.append(row_dict)

    fieldnames = [
        "clip_id",
        "source_sample_id",
        "audio_filename",
        "audio_path",
        "equipment_category",
        "noise_condition",
        "snr_db",
        "duration_seconds",
        "reference_verification_status",
        "reference_status_detail",
        "review_priority",
        "current_reference_transcript",
        "model_predictions",
        *[f"pred_{lbl}" for lbl in evaluated_labels],
        "empty_output_models",
        "missing_prediction_models",
        "hallucination_or_loop_models",
        "expected_ref_industrial_terms",
        "predicted_non_ref_industrial_terms",
        "baseline_fast_divergent_tokens",
        "hinglish_spelling_variants_in_ref",
        "potentially_ambiguous_words",
        "industrial_terminology_needing_confirmation",
        "reviewer_status",
        "reviewer_decision",
        "approved_human_transcript",
        "inaudible_or_uncertain_spans",
        "reviewer_notes",
        "reviewed_by",
        "reviewed_at",
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(review_rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark registered Whisper models across the 33 B3 clips.")
    parser.add_argument("--handoff-json", type=Path, default=DEFAULT_HANDOFF_JSON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-csv", type=Path, default=DEFAULT_OUT_CSV)
    parser.add_argument("--qualities", nargs="*", default=list(HINGLISH_MODELS.keys()))
    parser.add_argument("--extra-models", nargs="*", default=["tiny", "base"])
    parser.add_argument("--threads", nargs="*", type=int, default=[0])
    parser.add_argument("--prompt-ablation", action="store_true", help="Also evaluate industrial prompt/hotwords on fast.")
    parser.add_argument("--offline", action="store_true", default=True, help="Force local_files_only=True (default).")
    parser.add_argument("--allow-download", action="store_true", help="Allow network downloads when not cached.")
    parser.add_argument(
        "--human-review-csv",
        type=Path,
        default=None,
        help="Optional output path for ASR_MODEL_HUMAN_REVIEW.csv.",
    )
    parser.add_argument(
        "--from-comparison-json",
        type=Path,
        default=None,
        help="Regenerate ONLY --human-review-csv from an existing comparison JSON without re-running models.",
    )
    args = parser.parse_args(argv)

    offline = not args.allow_download
    handoff = json.loads(args.handoff_json.read_text(encoding="utf-8"))
    items = handoff["items"]

    if args.from_comparison_json is not None:
        if args.human_review_csv is None:
            parser.error("--from-comparison-json requires --human-review-csv.")
        comp = json.loads(args.from_comparison_json.read_text(encoding="utf-8"))
        write_human_review_csv(items, comp["clip_results"], comp["models"], args.human_review_csv)
        print(f"Regenerated {args.human_review_csv} from {args.from_comparison_json} ({len(items)} clips).")
        return 0

    candidates: list[dict[str, Any]] = []
    # Primary comparison across default thread count (first value in --threads)
    primary_threads = args.threads[0] if args.threads else 0
    candidates.extend(
        _build_candidate_configs(
            args.qualities,
            args.extra_models,
            offline=offline,
            cpu_threads=primary_threads,
        )
    )
    # Optional thread-count sweep on cached 'fast' model
    for t in args.threads[1:]:
        candidates.extend(
            _build_candidate_configs(
                ["fast"],
                [],
                offline=offline,
                cpu_threads=t,
                label_suffix=f"_t{t}",
            )
        )
    if args.prompt_ablation:
        prompted_qualities = [q for q in args.qualities if q != "large_v3_turbo_hinglish"]
        candidates.extend(
            _build_candidate_configs(
                prompted_qualities,
                args.extra_models,
                offline=offline,
                cpu_threads=primary_threads,
                initial_prompt=INDUSTRIAL_INITIAL_PROMPT,
                hotwords=INDUSTRIAL_HOTWORDS,
                label_suffix="_prompted",
            )
        )

    summaries: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    for cand in candidates:
        summary, rows = evaluate_candidate(cand, items)
        summaries.append(summary)
        all_rows.extend(rows)

    report = {
        "benchmark_notice": (
            "B3 33-clip comparison report. 6 calibration rows carry REPO_HUMAN_VERIFIED_REF; "
            "27 equipment rows carry PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED references (pending Ashi review)."
        ),
        "normalization_note": {
            "strict_normalizer": "app.transcription.evaluation.normalize_text (NFKC lowercase, strip punctuation)",
            "hinglish_equiv_map": HINGLISH_SPELLING_EQUIVALENTS,
        },
        "total_clips": len(items),
        "models": summaries,
        "clip_results": all_rows,
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    fieldnames = [
        "model_id",
        "model_profile",
        "backend",
        "audio_clip_id",
        "equipment_category",
        "noise_condition",
        "reference_status",
        "reference_transcript",
        "predicted_transcript",
        "wer",
        "cer",
        "technical_terminology_errors",
        "technical_terms_matched",
        "technical_terms_expected",
        "transcription_latency_s",
        "audio_duration_s",
        "real_time_factor",
        "working_memory_mb",
        "peak_memory_mb",
        "model_init_time_s",
        "output_script",
        "roman_hinglish_consistency",
        "hallucination_or_loop",
        "status",
        "error_details",
    ]
    with open(args.out_csv, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    if args.human_review_csv is not None:
        write_human_review_csv(items, all_rows, summaries, args.human_review_csv)

    for s in summaries:
        if s["evaluation_status"] == "EVALUATED":
            print(
                f"{s['label']:24s} | {s['model_id']:44s} | status=EVALUATED | "
                f"cal6_WER={s['calibration_6_corpus_wer_verified']} | all33_WER={s['corpus_wer_strict_all_33']} | "
                f"avg_CER={s['avg_cer']} | p50={s['p50_latency_s']}s | p95={s['p95_latency_s']}s | "
                f"RTF={s['avg_rtf']} | tech_acc={s['technical_vocabulary_accuracy']} | roman={s['roman_hinglish_consistency']}"
            )
        else:
            print(f"{s['label']:24s} | {s['model_id']:44s} | status={s['evaluation_status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
