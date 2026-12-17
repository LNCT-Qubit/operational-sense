"""
Reproducible B3 Noisy Speech Dataset generator and Whisper runner (Ujjwal Pandey).

Uses the existing `services/ai-engine` transcription pipeline (`AudioDecoder`,
`TranscriptionConfig.hinglish(quality="fast")`, `TranscriptionService`,
`evaluate_rows`, `QualityReport`) with `local_files_only=True` to:
  1. Reuse existing clean recordings in `tests/transcription/fixtures/`
     (no unnecessary duplication of clean files).
  2. Synthesize deterministic `medium` (+8 dB SNR) and `high` (+1 dB SNR +
     shop-floor stressors) noisy WAV variants under `data/b3_noisy_eval/audio/`.
  3. Run every clean/medium/high sample through the unmodified Whisper pipeline
     and preserve raw predictions, segment confidence signals, and durations.
  4. Run unmodified `evaluate_rows` / `QualityReport` on the human-verified
     calibration set (`Test01`, `Test02`), while keeping provisional
     equipment script references strictly separate and marked unverified.
"""
from __future__ import annotations

import csv
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

_AI_ENGINE_ROOT = Path(__file__).resolve().parent.parent
_REPO_ROOT = _AI_ENGINE_ROOT.parent.parent
if str(_AI_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_AI_ENGINE_ROOT))

from app.transcription.audio_decoder import AudioDecoder  # noqa: E402
from app.transcription.config import TranscriptionConfig  # noqa: E402
from app.transcription.evaluation import evaluate_rows, load_manifest  # noqa: E402
from app.transcription.models import TranscriptionRequest  # noqa: E402
from app.transcription.quality_report import QualityReport  # noqa: E402
from app.transcription.transcription_service import TranscriptionService  # noqa: E402

SEED = 20261209
TARGET_SR = 16000
FIXTURES_DIR = _AI_ENGINE_ROOT / "tests" / "transcription" / "fixtures"
SYNTHETIC_CASES_PATH = (
    _REPO_ROOT / "services" / "AI_Retrieval" / "synthetic_dataset" / "synthetic_cases.json"
)
OUT_DIR = _AI_ENGINE_ROOT / "data" / "b3_noisy_eval"

# Source definitions: (sample_id, equipment_category, fixture_filename, linked_case_ref, verified_ref_file)
SOURCES: list[dict[str, Any]] = [
    {
        "sample_id": "B3-CAL-01",
        "equipment_category": "Calibration (General Hinglish)",
        "source_file": "Test01.wav",
        "linked_case_reference": None,
        "verified_ref_file": "Test01_ref.txt",
        "noise_profile": "shop_floor_hum_pink",
        "high_speed_factor": 1.0,
        "high_bandpass": False,
    },
    {
        "sample_id": "B3-CAL-02",
        "equipment_category": "Calibration (General Hinglish)",
        "source_file": "Test02.wav",
        "linked_case_reference": None,
        "verified_ref_file": "Test02_ref.txt",
        "noise_profile": "shop_floor_hum_pink",
        "high_speed_factor": 1.0,
        "high_bandpass": False,
    },
    {
        "sample_id": "B3-PUMP-01",
        "equipment_category": "Centrifugal Pump (EQ-PUMP)",
        "source_file": "PUMP_011.mp3",
        "linked_case_reference": "CASE-PUMP-014",
        "verified_ref_file": None,
        "noise_profile": "pump_cavitation_hum",
        "high_speed_factor": 1.15,
        "high_bandpass": True,
        "notes": "Repo filename PUMP_011.mp3 corresponds to CASE-PUMP-014 script in synthetic_cases.json.",
    },
    {
        "sample_id": "B3-PUMP-02",
        "equipment_category": "Centrifugal Pump (EQ-PUMP)",
        "source_file": "PUMP_014.mp3",
        "linked_case_reference": "CASE-PUMP-011",
        "verified_ref_file": None,
        "noise_profile": "pump_cavitation_hum",
        "high_speed_factor": 1.0,
        "high_bandpass": False,
        "notes": "Repo filename PUMP_014.mp3 corresponds to CASE-PUMP-011 script in synthetic_cases.json.",
    },
    {
        "sample_id": "B3-MOT-01",
        "equipment_category": "Three-Phase Induction Motor (EQ-MOTOR)",
        "source_file": "MOT_005.m4a",
        "linked_case_reference": "CASE-MOT-005",
        "verified_ref_file": None,
        "noise_profile": "motor_harmonic_whine",
        "high_speed_factor": 1.0,
        "high_bandpass": True,
    },
    {
        "sample_id": "B3-MOT-02",
        "equipment_category": "Three-Phase Induction Motor (EQ-MOTOR)",
        "source_file": "MOT_006.aac",
        "linked_case_reference": "CASE-MOT-006",
        "verified_ref_file": None,
        "noise_profile": "motor_harmonic_whine",
        "high_speed_factor": 1.0,
        "high_bandpass": False,
        "notes": "Speaker appears to read only the first sentence of CASE-MOT-006; human check needed.",
    },
    {
        "sample_id": "B3-MOT-03",
        "equipment_category": "Three-Phase Induction Motor (EQ-MOTOR)",
        "source_file": "MOT_017.m4a",
        "linked_case_reference": "CASE-MOT-017",
        "verified_ref_file": None,
        "noise_profile": "motor_harmonic_whine",
        "high_speed_factor": 1.12,
        "high_bandpass": False,
    },
    {
        "sample_id": "B3-COMP-01",
        "equipment_category": "Rotary Screw Air Compressor (EQ-COMP)",
        "source_file": "COMP_001.m4a",
        "linked_case_reference": "CASE-COMP-001",
        "verified_ref_file": None,
        "noise_profile": "compressor_pneumatic_rattle",
        "high_speed_factor": 1.15,
        "high_bandpass": True,
    },
    {
        "sample_id": "B3-COMP-02",
        "equipment_category": "Rotary Screw Air Compressor (EQ-COMP)",
        "source_file": "COMP_003.wav",
        "linked_case_reference": "CASE-COMP-003",
        "verified_ref_file": None,
        "noise_profile": "compressor_pneumatic_rattle",
        "high_speed_factor": 1.0,
        "high_bandpass": False,
    },
    {
        "sample_id": "B3-COMP-03",
        "equipment_category": "Rotary Screw Air Compressor (EQ-COMP)",
        "source_file": "COMP_007.wav",
        "linked_case_reference": "CASE-COMP-007",
        "verified_ref_file": None,
        "noise_profile": "compressor_pneumatic_rattle",
        "high_speed_factor": 1.0,
        "high_bandpass": True,
    },
    {
        "sample_id": "B3-COMP-04",
        "equipment_category": "Rotary Screw Air Compressor (EQ-COMP)",
        "source_file": "COMP_012.mp3",
        "linked_case_reference": "CASE-COMP-009",
        "verified_ref_file": None,
        "noise_profile": "compressor_pneumatic_rattle",
        "high_speed_factor": 1.0,
        "high_bandpass": False,
        "notes": "Repo filename COMP_012.mp3 corresponds to CASE-COMP-009 script in synthetic_cases.json.",
    },
]


def _pink_noise(rng: np.random.Generator, n: int) -> np.ndarray:
    """Generate approximate 1/f pink noise using frequency-domain shaping."""
    white = rng.standard_normal(n)
    spec = np.fft.rfft(white)
    freqs = np.fft.rfftfreq(n, d=1.0 / TARGET_SR)
    scale = np.where(freqs > 0, 1.0 / np.sqrt(np.maximum(freqs, 20.0)), 0.0)
    pink = np.fft.irfft(spec * scale, n=n)
    std = float(np.std(pink)) or 1.0
    return (pink / std).astype(np.float32)


def _apply_phone_bandpass(signal: np.ndarray) -> np.ndarray:
    """Mild 250-3600 Hz bandpass simulating distant/handheld shop-floor mic."""
    n = len(signal)
    spec = np.fft.rfft(signal)
    freqs = np.fft.rfftfreq(n, d=1.0 / TARGET_SR)
    mask = ((freqs >= 250.0) & (freqs <= 3600.0)).astype(np.float32)
    # Soft rolloff edges
    low_t = np.clip((freqs - 150.0) / 150.0, 0.0, 1.0)
    high_t = np.clip((4000.0 - freqs) / 600.0, 0.0, 1.0)
    filt = low_t * high_t
    out = np.fft.irfft(spec * np.maximum(mask * 0.85, filt), n=n)
    return out.astype(np.float32)


def _speed_scale(signal: np.ndarray, factor: float) -> np.ndarray:
    """Deterministic linear resampling to simulate faster technician speech."""
    if abs(factor - 1.0) < 1e-4:
        return signal
    n_out = max(1, int(round(len(signal) / factor)))
    x_old = np.linspace(0.0, 1.0, len(signal), endpoint=False)
    x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
    return np.interp(x_new, x_old, signal).astype(np.float32)


def _make_industrial_noise(
    rng: np.random.Generator, n: int, profile: str, *, include_impulses: bool
) -> np.ndarray:
    t = np.arange(n, dtype=np.float32) / TARGET_SR
    pink = _pink_noise(rng, n)
    white = rng.standard_normal(n).astype(np.float32)

    if profile == "pump_cavitation_hum":
        hum = 0.55 * np.sin(2 * np.pi * 50.0 * t) + 0.30 * np.sin(2 * np.pi * 100.0 * t)
        cav = 0.65 * pink + 0.25 * white * (0.6 + 0.4 * np.sin(2 * np.pi * 4.5 * t))
        noise = hum + cav
    elif profile == "motor_harmonic_whine":
        hum = (
            0.45 * np.sin(2 * np.pi * 50.0 * t)
            + 0.30 * np.sin(2 * np.pi * 150.0 * t)
            + 0.25 * np.sin(2 * np.pi * 1180.0 * t)
        )
        noise = hum + 0.60 * pink + 0.20 * white
    elif profile == "compressor_pneumatic_rattle":
        pulse = 0.55 + 0.45 * np.sin(2 * np.pi * 18.0 * t)
        noise = 0.50 * pink + 0.55 * white * pulse + 0.30 * np.sin(2 * np.pi * 72.0 * t)
    else:  # shop_floor_hum_pink
        noise = 0.70 * pink + 0.35 * np.sin(2 * np.pi * 50.0 * t) + 0.15 * white

    if include_impulses and n > TARGET_SR:
        # Add brief metallic knock/clank bursts every ~2.3 seconds
        step = int(2.3 * TARGET_SR)
        for start in range(int(0.8 * TARGET_SR), n - 1200, step):
            burst_len = 900
            decay = np.exp(-np.arange(burst_len, dtype=np.float32) / 180.0)
            clank = decay * (
                1.8 * np.sin(2 * np.pi * 420.0 * np.arange(burst_len) / TARGET_SR)
                + 1.2 * rng.standard_normal(burst_len)
            )
            noise[start : start + burst_len] += clank.astype(np.float32)

    rms = float(np.sqrt(np.mean(noise**2))) or 1.0
    return (noise / rms).astype(np.float32)


def _active_rms(signal: np.ndarray) -> float:
    """Estimate speech-active RMS (frames above 25% of global RMS) for honest SNR."""
    global_rms = float(np.sqrt(np.mean(signal**2)))
    if global_rms == 0.0:
        return 1e-6
    mask = np.abs(signal) > (0.25 * global_rms)
    if not np.any(mask):
        return global_rms
    return float(np.sqrt(np.mean(signal[mask] ** 2)))


def _mix_snr(speech: np.ndarray, unit_noise: np.ndarray, snr_db: float) -> np.ndarray:
    s_rms = _active_rms(speech)
    target_n_rms = s_rms / (10.0 ** (snr_db / 20.0))
    mixed = speech + unit_noise * target_n_rms
    peak = float(np.max(np.abs(mixed)))
    if peak > 0.98:
        mixed = mixed * (0.95 / peak)
    return mixed.astype(np.float32)


def _summarize_result(res) -> dict[str, Any]:
    logprobs = [s.avg_logprob for s in res.segments if s.avg_logprob is not None]
    no_speech = [s.no_speech_prob for s in res.segments if s.no_speech_prob is not None]
    mean_lp = sum(logprobs) / len(logprobs) if logprobs else None
    mean_ns = sum(no_speech) / len(no_speech) if no_speech else None
    conf_pct = round(math.exp(mean_lp) * 100.0, 1) if mean_lp is not None else None
    conf_tier = (
        "High" if mean_lp > -0.5 else ("Medium" if mean_lp > -1.0 else "Low")
    ) if mean_lp is not None else None
    return {
        "status": res.status.value,
        "transcript": res.transcript,
        "model_name": res.model_name,
        "profile": res.profile,
        "detected_language": res.detected_language,
        "language_probability": round(res.language_probability, 4) if res.language_probability else None,
        "num_segments": len(res.segments),
        "avg_logprob": round(mean_lp, 4) if mean_lp is not None else None,
        "avg_no_speech_prob": round(mean_ns, 6) if mean_ns is not None else None,
        "confidence_pct_proxy": conf_pct,
        "confidence_tier_proxy": conf_tier,
        "processing_seconds": round(res.processing_duration_seconds or 0.0, 3),
        "error_code": res.error_code.value if res.error_code else None,
        "error_message": res.error_message,
    }


def main() -> int:
    (OUT_DIR / "audio" / "medium").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "audio" / "high").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "references").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "predictions").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "evaluation").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "handoff").mkdir(parents=True, exist_ok=True)

    synthetic_cases = json.loads(SYNTHETIC_CASES_PATH.read_text(encoding="utf-8"))["cases"]
    case_by_ref = {c["case_reference"]: c for c in synthetic_cases}

    decode_cfg = TranscriptionConfig()
    whisper_cfg = TranscriptionConfig.hinglish(quality="fast", local_files_only=True)
    service = TranscriptionService(config=whisper_cfg)

    rng = np.random.default_rng(SEED)
    manifest_samples: list[dict[str, Any]] = []
    provisional_refs: list[dict[str, Any]] = []
    cal_csv_rows: list[tuple[str, str]] = []
    whisper_predictions: list[dict[str, Any]] = []

    for src in SOURCES:
        sid = src["sample_id"]
        src_path = FIXTURES_DIR / src["source_file"]
        with AudioDecoder(decode_cfg) as dec:
            prepared_wav = dec.prepare_audio(str(src_path))
            clean_audio, sr = sf.read(prepared_wav, dtype="float32")
        assert sr == TARGET_SR
        clean_dur = round(len(clean_audio) / sr, 3)

        if src["verified_ref_file"]:
            ref_text = (FIXTURES_DIR / src["verified_ref_file"]).read_text(encoding="utf-8").strip()
            ref_status = "REPO_HUMAN_VERIFIED_REF"
            human_verified = True
        else:
            case = case_by_ref[src["linked_case_reference"]]
            ref_text = case["symptom_text"]
            ref_status = "PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED"
            human_verified = False
            provisional_refs.append({
                "sample_id": sid,
                "equipment_category": src["equipment_category"],
                "linked_case_reference": src["linked_case_reference"],
                "provisional_source_script": ref_text,
                "reference_status": ref_status,
                "human_verified": False,
                "notes": src.get("notes", "Derived from synthetic_cases.json script; listen to confirm exact spoken words."),
            })

        # Variant definitions: clean (existing fixture), medium (+8 dB), high (+1 dB + stressors)
        med_path = OUT_DIR / "audio" / "medium" / f"{sid}_medium.wav"
        high_path = OUT_DIR / "audio" / "high" / f"{sid}_high.wav"

        med_noise = _make_industrial_noise(rng, len(clean_audio), src["noise_profile"], include_impulses=False)
        med_audio = _mix_snr(clean_audio, med_noise, snr_db=8.0)
        sf.write(str(med_path), med_audio, TARGET_SR, subtype="PCM_16")

        high_speech = _speed_scale(clean_audio, src["high_speed_factor"])
        if src["high_bandpass"]:
            high_speech = _apply_phone_bandpass(high_speech)
        high_noise = _make_industrial_noise(rng, len(high_speech), src["noise_profile"], include_impulses=True)
        high_audio = _mix_snr(high_speech, high_noise, snr_db=1.0)
        sf.write(str(high_path), high_audio, TARGET_SR, subtype="PCM_16")

        variants = [
            {
                "variant_id": f"{sid}_clean",
                "noise_condition": "clean",
                "audio_path": src_path,
                "duration_seconds": clean_dur,
                "snr_db": None,
                "transformation": "Original source fixture (no synthetic noise added)",
            },
            {
                "variant_id": f"{sid}_medium",
                "noise_condition": "medium",
                "audio_path": med_path,
                "duration_seconds": round(len(med_audio) / TARGET_SR, 3),
                "snr_db": 8.0,
                "transformation": f"{src['noise_profile']} mixed at +8.0 dB speech-active SNR (seed={SEED})",
            },
            {
                "variant_id": f"{sid}_high",
                "noise_condition": "high",
                "audio_path": high_path,
                "duration_seconds": round(len(high_audio) / TARGET_SR, 3),
                "snr_db": 1.0,
                "transformation": (
                    f"{src['noise_profile']} + periodic impulses at +1.0 dB SNR"
                    + (f"; speed={src['high_speed_factor']}x" if src["high_speed_factor"] != 1.0 else "")
                    + ("; bandpass=250-3600Hz" if src["high_bandpass"] else "")
                    + f" (seed={SEED})"
                ),
            },
        ]

        for v in variants:
            rel_audio = os.path.relpath(v["audio_path"], _AI_ENGINE_ROOT).replace("\\", "/")
            sample_meta = {
                "variant_id": v["variant_id"],
                "source_sample_id": sid,
                "equipment_category": src["equipment_category"],
                "linked_case_reference": src["linked_case_reference"],
                "noise_condition": v["noise_condition"],
                "noise_profile": src["noise_profile"] if v["noise_condition"] != "clean" else "none",
                "snr_db": v["snr_db"],
                "duration_seconds": v["duration_seconds"],
                "transformation": v["transformation"],
                "audio_path": rel_audio,
                "reference_status": ref_status,
                "human_verified": human_verified,
            }
            manifest_samples.append(sample_meta)

            if human_verified:
                rel_from_ref = os.path.relpath(v["audio_path"], OUT_DIR / "references").replace("\\", "/")
                cal_csv_rows.append((rel_from_ref, ref_text))

            print(f"Transcribing {v['variant_id']} ({rel_audio})...", flush=True)
            res = service.transcribe(TranscriptionRequest(audio_path=str(v["audio_path"])))
            pred_info = _summarize_result(res)
            pred_info.update({
                "variant_id": v["variant_id"],
                "source_sample_id": sid,
                "equipment_category": src["equipment_category"],
                "noise_condition": v["noise_condition"],
                "audio_path": rel_audio,
                "config_snapshot": {
                    "model_name": whisper_cfg.model_name,
                    "profile": whisper_cfg.profile,
                    "language": whisper_cfg.language,
                    "beam_size": whisper_cfg.beam_size,
                    "temperature": whisper_cfg.temperature,
                    "vad_filter": whisper_cfg.vad_filter,
                    "device": whisper_cfg.device,
                    "compute_type": whisper_cfg.compute_type,
                    "local_files_only": whisper_cfg.local_files_only,
                },
            })
            whisper_predictions.append(pred_info)

    # Write manifest & reference files
    (OUT_DIR / "sample_manifest.json").write_text(
        json.dumps(
            {
                "dataset_id": "b3-noisy-speech-eval-v1",
                "author": "Ujjwal Pandey (Domain 3 — B3)",
                "seed": SEED,
                "total_sources": len(SOURCES),
                "total_variants": len(manifest_samples),
                "samples": manifest_samples,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    (OUT_DIR / "references" / "provisional_equipment_references.json").write_text(
        json.dumps(
            {
                "notice": "PROVISIONAL source scripts from synthetic_cases.json. NOT human-verified against the actual recordings; do not publish final equipment WER/CER until Ashi/human reviewer verifies spoken content.",
                "items": provisional_refs,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    cal_csv_path = OUT_DIR / "references" / "verified_calibration_manifest.csv"
    with cal_csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["audio", "reference"])
        w.writerows(cal_csv_rows)

    (OUT_DIR / "predictions" / "whisper_outputs.json").write_text(
        json.dumps(whisper_predictions, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # Evaluate the 6 human-verified calibration rows using existing evaluation pipeline
    eval_rows = load_manifest(str(cal_csv_path))
    eval_report = evaluate_rows(
        eval_rows,
        lambda p: service.transcribe(TranscriptionRequest(audio_path=p)),
    )
    cal_items_with_cer = []
    for row, item in zip(eval_rows, eval_report.items):
        res = service.transcribe(TranscriptionRequest(audio_path=row.audio_path))
        qr = QualityReport.build(res, config=whisper_cfg, reference=row.reference)
        d = dict(item.__dict__)
        d["cer"] = qr.cer
        d["word_accuracy_proxy_pct"] = qr.word_accuracy_proxy
        d["avg_logprob"] = qr.avg_logprob
        cal_items_with_cer.append(d)

    (OUT_DIR / "evaluation" / "wer_calibration_report.json").write_text(
        json.dumps(
            {
                "scope": "Human-verified calibration set only (Test01 + Test02 across clean/medium/high)",
                "corpus_wer": eval_report.corpus_wer,
                "total_errors": eval_report.total_errors,
                "total_reference_words": eval_report.total_ref_words,
                "items": cal_items_with_cer,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("B3 generation and Whisper execution complete.")
    print(f"Total variants: {len(whisper_predictions)}; Calibration corpus WER: {eval_report.corpus_wer:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
