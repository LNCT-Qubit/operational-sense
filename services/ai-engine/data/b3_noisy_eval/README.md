# B3 — Noisy Speech Evaluation Dataset (`services/ai-engine/data/b3_noisy_eval`)

**Owner:** Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval, Task B3)  
**Handoff Target:** Ashi Jain (Domain 3) for human review / labelling  
**Status:** Audio variants generated (`seed=20261209`), Whisper Hinglish `fast` executed offline (`33/33` `COMPLETED`), provisional vs. verified references kept strictly separated.

## Directory Layout

- `sample_manifest.json` — Metadata for all 33 variants (`11` source recordings × `clean` / `medium` / `high`), recording `snr_db`, `noise_profile`, `duration_seconds`, `transformation`, `audio_path`, and `reference_status`.
- `audio/medium/` — 11 synthesized 16 kHz mono WAVs mixed at `+8.0 dB` speech-active SNR using equipment-specific industrial noise (`pump_cavitation_hum`, `motor_harmonic_whine`, `compressor_pneumatic_rattle`, `shop_floor_hum_pink`). Clean source files remain in `tests/transcription/fixtures/` without duplication.
- `audio/high/` — 11 synthesized 16 kHz mono WAVs mixed at `+1.0 dB` speech-active SNR plus periodic metallic impulses, optional 250–3600 Hz handheld-mic bandpass, and `1.12x–1.15x` fast-speech scaling on selected clips.
- `references/verified_calibration_manifest.csv` — 6 calibration rows (`B3-CAL-01`, `B3-CAL-02` across `clean`/`medium`/`high`) paired with existing repo human-verified transcripts (`Test01_ref.txt`, `Test02_ref.txt`).
- `references/provisional_equipment_references.json` — Provisional script text from `synthetic_cases.json` for the 9 equipment sources (`PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`, `human_verified: false`).
- `predictions/whisper_outputs.json` — Raw untouched Whisper predictions (`MSpider3/whisper-hindi2hinglish-swift-ct2`, `profile="hinglish"`, `language="en"`, `beam_size=5`, `temperature=0.0`, `vad_filter=True`, `device="cpu"`, `compute_type="int8"`, `local_files_only=True`).
- `evaluation/wer_calibration_report.json` — Valid WER & CER results over the 6 human-verified calibration rows (`evaluate_rows` + `QualityReport`).
- `handoff/ashi_b3_handoff.json` & `handoff/ashi_b3_handoff.csv` — Ready-to-label handoff package for Ashi (`review_status = "PENDING_ASHI_REVIEW"`).

## Reproduce

```powershell
cd services\ai-engine
python scripts\generate_b3_noisy_eval.py
python scripts\evaluate_wer.py data\b3_noisy_eval\references\verified_calibration_manifest.csv --profile hinglish --quality fast --offline
```
