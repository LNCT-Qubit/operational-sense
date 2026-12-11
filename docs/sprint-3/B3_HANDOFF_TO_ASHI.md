# B3 — Handoff to Ashi Jain (Noisy Transcripts for Labelling & Review)

**From:** Ujjwal Pandey (Domain 3 — Task B3)  
**To:** Ashi Jain (Domain 3)  
**Date:** 2026-12-09  
**Handoff Artifacts:**
- Structured JSON: `services/ai-engine/data/b3_noisy_eval/handoff/ashi_b3_handoff.json` (`33` rows)
- Spreadsheet-ready CSV: `services/ai-engine/data/b3_noisy_eval/handoff/ashi_b3_handoff.csv` (`33` rows)
- Full sample metadata: `services/ai-engine/data/b3_noisy_eval/sample_manifest.json`
- Raw Whisper predictions: `services/ai-engine/data/b3_noisy_eval/predictions/whisper_outputs.json`

---

## 1. Summary of What Is Handed Off

- **33 audio samples** (`11` clean sources × `clean`, `medium` +8 dB SNR, `high` +1 dB SNR + stressors):
  - `6` Calibration samples (`B3-CAL-01`, `B3-CAL-02`) — have `REPO_HUMAN_VERIFIED_REF` transcripts.
  - `6` Centrifugal Pump samples (`B3-PUMP-01`, `B3-PUMP-02`) — `EQ-PUMP`.
  - `9` Three-Phase Induction Motor samples (`B3-MOT-01`, `B3-MOT-02`, `B3-MOT-03`) — `EQ-MOTOR`.
  - `12` Rotary Screw Air Compressor samples (`B3-COMP-01` .. `B3-COMP-04`) — `EQ-COMP`.
- Every row preserves **separately**:
  - `reference_transcript` + `reference_status` (`REPO_HUMAN_VERIFIED_REF` vs `PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`)
  - `whisper_prediction` (raw untouched `MSpider3/whisper-hindi2hinglish-swift-ct2` output)
  - `error_categories`, `observed_errors`, and `uncertain_words`
  - `review_status = "PENDING_ASHI_REVIEW"`

---

## 2. Important Notes & Pre-Flagged Items for Ashi

1. **Filename vs. `synthetic_cases.json` mapping swaps discovered in existing repo fixtures:**
   - `B3-PUMP-01` (`tests/transcription/fixtures/PUMP_011.mp3`) speaks **`CASE-PUMP-014`**, not `CASE-PUMP-011`.
   - `B3-PUMP-02` (`tests/transcription/fixtures/PUMP_014.mp3`) speaks **`CASE-PUMP-011`**, not `CASE-PUMP-014`.
   - `B3-COMP-04` (`tests/transcription/fixtures/COMP_012.mp3`) speaks **`CASE-COMP-009`**, not `CASE-COMP-012`.
2. **Spoken vs. written script differences requiring human listening check:**
   - `B3-COMP-01` (`COMP_001.m4a`): Speaker begins with `"Haan,"` (not in `CASE-COMP-001` script).
   - `B3-MOT-02` (`MOT_006.aac`): Clean audio matches `CASE-MOT-006`; verify exact spoken phrasing (`"re lubrication"` vs `"relubrication"`, `"driving"` vs `"drive-end"`).
   - `B3-MOT-03` (`MOT_017.m4a`): Clean Whisper output has `"covering the vibration"` instead of `"coupling par vibration"` and omits `"bearing garam"`—listen to confirm whether speaker said `"covering"`/`"coupling"` and skipped words.
   - `B3-PUMP-02` (`PUMP_014.mp3`): Clean Whisper output has `"discharge form"` instead of `"discharge valve"`—confirm spoken word.
3. **High-noise failure cases preserved intentionally (do not discard):**
   - `B3-MOT-02_high` (repetition loop `"paintis"` ×28), `B3-COMP-02_medium` (`"gas"` loop), `B3-COMP-01_high` (`"Ham test ke"` loop), `B3-COMP-02_high` (3-word truncation `"Haan, actual price."`), `B3-COMP-04_high` (`"Rasindra raam sinh raam hai."`), `B3-MOT-01_high` (dropped sentences 2–3).

---

## 3. What Ashi Needs to Review / Finalise

1. Listen to the `9` clean equipment source audio files (`audio_file` in `ashi_b3_handoff.csv` where `noise_condition == "clean"`) and confirm/correct `reference_transcript` so `reference_status` can move from `PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED` to human-verified.
2. Confirm Hinglish Roman-script spelling conventions (e.g., `dheere` vs `dhire`, `zyada` vs `zyaada`, `awaaz` vs `aavaaz`, `nahi` vs `nahin`) before computing official corpus WER/CER across all `27` equipment samples.
3. Label extraction/error annotations on the noisy Whisper transcripts per her B1/B2 task scope, updating `review_status` from `PENDING_ASHI_REVIEW`.
