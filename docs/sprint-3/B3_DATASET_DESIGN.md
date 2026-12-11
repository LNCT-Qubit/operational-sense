# B3 — Noisy Speech Dataset Design (Ujjwal Pandey)

**Date:** 2026-12-09  
**Owner:** Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval)  
**Scope:** Controlled noisy Hinglish / Indian-English maintenance speech dataset built on the existing `services/ai-engine` Whisper pipeline.

---

## 1. Existing Transcription Audit & B3 Gaps

### What Already Existed
- **Pipeline (`services/ai-engine/app/transcription/`):**
  - `config.py`: `TranscriptionConfig`, `SUPPORTED_MODELS`, `HINGLISH_MODELS` (`"accurate": "Hub84/faster-whisper-hinglish-prime"`, `"fast": "MSpider3/whisper-hindi2hinglish-swift-ct2"`), `hinglish()` factory forcing `language="en"`, `beam_size=5`, `temperature=0.0`, `vad_filter=True`.
  - `whisper_provider.py`: `WhisperProvider` wrapping `faster_whisper.WhisperModel` (`device="cpu"`, `compute_type="int8"`) with `soundfile` float32 loading (PyAV 19 / Python 3.14 workaround).
  - `transcription_service.py`: `TranscriptionService` sequencing validation → `AudioDecoder` (16 kHz mono WAV) → `WhisperProvider` → `_normalize_hinglish_transcript()` (fixes only `coupleing`/`kapling` → `coupling`) → `_build_confidence_summary()`.
  - `evaluation.py` & `quality_report.py`: `normalize_text()`, `word_error_rate()`, `evaluate_rows()`, `QualityReport` (WER, CER, alignment stats).
  - `scripts/`: `transcribe_cli.py`, `evaluate_wer.py`, `evaluate_quality.py`, `manifest_hinglish.csv` (3 general Hinglish recordings), `fixture_transcriptions.json` (23 clean equipment outputs, no human references), `probe_fixtures.py` (outdated; still references legacy `CASE-COMP-*` filenames).
- **Local Model Cache Status (Verified Offline):**
  - `MSpider3/whisper-hindi2hinglish-swift-ct2` (`hinglish` / `fast`) and `tiny` (`default`) are completely cached and execute with `--offline` (`local_files_only=True`).
  - `Hub84/faster-whisper-hinglish-prime` (`accurate`) and `small` failed offline with `MODEL_INIT_FAILURE` (weights not fully cached in this environment).

### B3 Gaps Identified
1. Only clean recordings existed (`tests/transcription/fixtures/`); there were zero controlled medium/high industrial-noise variants preserving identical underlying speech.
2. None of the 23/25 equipment fixtures had reference transcripts separated from Whisper outputs, and several filenames (`PUMP_011` ↔ `CASE-PUMP-014`, `PUMP_014` ↔ `CASE-PUMP-011`, `COMP_012` ↔ `CASE-COMP-009`, `COMP_009` ↔ `CASE-COMP-012`) were swapped relative to `synthetic_cases.json`.
3. No structured handoff table existed for Ashi with noise condition, error categories, and uncertain words flagged for review.

---

## 2. Controlled Dataset Architecture (`services/ai-engine/data/b3_noisy_eval/`)

Clean source recordings in `services/ai-engine/tests/transcription/fixtures/` are **referenced directly** (not duplicated). All generated noisy WAVs, manifests, references, predictions, evaluation outputs, and Ashi handoff files live under `services/ai-engine/data/b3_noisy_eval/`.

| Sample ID | Category | Clean Source Fixture | Linked Case Script | Clean Duration | Noise Profile (Medium / High) |
|---|---|---|---|---|---|
| `B3-CAL-01` | Calibration (General Hinglish) | `Test01.wav` (+ `Test01_ref.txt`) | — (Repo verified ref) | 18.04 s | `shop_floor_hum_pink` |
| `B3-CAL-02` | Calibration (General Hinglish) | `Test02.wav` (+ `Test02_ref.txt`) | — (Repo verified ref) | 11.60 s | `shop_floor_hum_pink` |
| `B3-PUMP-01` | Centrifugal Pump (`EQ-PUMP`) | `PUMP_011.mp3` | `CASE-PUMP-014` | 12.51 s | `pump_cavitation_hum` (`1.15x` speed + bandpass on high) |
| `B3-PUMP-02` | Centrifugal Pump (`EQ-PUMP`) | `PUMP_014.mp3` | `CASE-PUMP-011` | 11.81 s | `pump_cavitation_hum` |
| `B3-MOT-01` | Induction Motor (`EQ-MOTOR`) | `MOT_005.m4a` | `CASE-MOT-005` | 10.60 s | `motor_harmonic_whine` (bandpass on high) |
| `B3-MOT-02` | Induction Motor (`EQ-MOTOR`) | `MOT_006.aac` | `CASE-MOT-006` (partial) | 12.29 s | `motor_harmonic_whine` |
| `B3-MOT-03` | Induction Motor (`EQ-MOTOR`) | `MOT_017.m4a` | `CASE-MOT-017` | 12.37 s | `motor_harmonic_whine` (`1.12x` speed on high) |
| `B3-COMP-01` | Rotary Screw Compressor (`EQ-COMP`) | `COMP_001.m4a` | `CASE-COMP-001` | 18.09 s | `compressor_pneumatic_rattle` (`1.15x` speed + bandpass on high) |
| `B3-COMP-02` | Rotary Screw Compressor (`EQ-COMP`) | `COMP_003.wav` | `CASE-COMP-003` | 12.16 s | `compressor_pneumatic_rattle` |
| `B3-COMP-03` | Rotary Screw Compressor (`EQ-COMP`) | `COMP_007.wav` | `CASE-COMP-007` | 4.73 s | `compressor_pneumatic_rattle` (bandpass on high) |
| `B3-COMP-04` | Rotary Screw Compressor (`EQ-COMP`) | `COMP_012.mp3` | `CASE-COMP-009` | 5.31 s | `compressor_pneumatic_rattle` |

**Total:** `11` clean sources × `3` acoustic conditions (`clean`, `medium`, `high`) = **`33` controlled audio samples** (`27` equipment samples + `6` calibration samples).

---

## 3. Noise Synthesis & Acoustic Transformations (`seed = 20261209`)

Implemented reproducibly in `services/ai-engine/scripts/generate_b3_noisy_eval.py`:
- **`clean`:** Original Hinglish / Indian-English recordings (no synthetic noise added).
- **`medium` (`+8.0 dB` speech-active SNR, 16 kHz PCM WAV):**
  - `pump_cavitation_hum`: 50 Hz + 100 Hz motor hum + modulated 1/f pink cavitation noise.
  - `motor_harmonic_whine`: 50/150/250 Hz electrical hum + 1.18 kHz bearing whine + pink ambient noise.
  - `compressor_pneumatic_rattle`: 18 Hz pulsed pneumatic hiss + 72 Hz mechanical tone + pink/white noise.
  - `shop_floor_hum_pink`: 50 Hz mains hum + 1/f pink noise + white floor noise.
- **`high` (`+1.0 dB` speech-active SNR, 16 kHz PCM WAV):**
  - Same equipment noise profile + periodic metallic clank impulses (420 Hz + burst every ~2.3 s).
  - Selected clips add 250–3600 Hz handheld/distant-mic bandpass and/or `1.12x`–`1.15x` linear resampling to simulate hurried technician speech under loud shop-floor conditions.

---

## 4. Reference Integrity Rules

- **Calibration (`B3-CAL-01`, `B3-CAL-02`):** Uses existing repository human-verified transcripts (`Test01_ref.txt`, `Test02_ref.txt`, `reference_status = "REPO_HUMAN_VERIFIED_REF"`). Valid WER & CER are computed via `evaluate_wer.py` / `QualityReport`.
- **Equipment Samples (`B3-PUMP-*`, `B3-MOT-*`, `B3-COMP-*`):** Linked to `synthetic_cases.json` `symptom_text` strictly as **`PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`** (`human_verified = false`), kept separate from Whisper predictions (`references/provisional_equipment_references.json`), and **never** invented from Whisper outputs. Formal equipment WER/CER is withheld until Ashi/human listening verification confirms exact spoken words and Hinglish spelling conventions.
