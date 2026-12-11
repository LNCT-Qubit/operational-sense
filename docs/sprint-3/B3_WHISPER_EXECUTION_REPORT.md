# B3 — Whisper Execution & Error Analysis Report (Ujjwal Pandey)

**Date:** 2026-12-09  
**Pipeline Used:** `services/ai-engine` (`TranscriptionService`, `WhisperProvider`, `evaluate_rows`, `QualityReport`, `scripts/evaluate_wer.py`, `scripts/evaluate_quality.py`)  
**Model & Configuration:** `MSpider3/whisper-hindi2hinglish-swift-ct2` (`profile="hinglish"`, `quality="fast"`, `language="en"`, `beam_size=5`, `temperature=0.0`, `vad_filter=True`, `device="cpu"`, `compute_type="int8"`, `local_files_only=True`).

---

## 1. Commands Executed & Observed Outcomes

1. **Generate 22 noisy WAVs & transcribe all 33 B3 variants:**
   ```powershell
   Push-Location services\ai-engine
   python scripts/generate_b3_noisy_eval.py
   Pop-Location
   ```
   **Result:** Exit `0` — `33/33` variants `COMPLETED` (0 failures), wrote `sample_manifest.json`, `predictions/whisper_outputs.json`, `references/`, and `evaluation/wer_calibration_report.json`.

2. **Existing `evaluate_wer.py` CLI on human-verified calibration manifest (6 rows):**
   ```powershell
   Push-Location services\ai-engine
   python scripts/evaluate_wer.py data/b3_noisy_eval/references/verified_calibration_manifest.csv --profile hinglish --quality fast --offline
   Pop-Location
   ```
   **Result:** Exit `0` — `Samples: 6  Corpus WER: 0.287 (28.7%)` (`68` total word errors across `237` reference words).

3. **Existing `evaluate_quality.py` CLI on high-noise calibration sample:**
   ```powershell
   Push-Location services\ai-engine
   python scripts/evaluate_quality.py --audio data/b3_noisy_eval/audio/high/B3-CAL-01_high.wav --ref-file tests/transcription/fixtures/Test01_ref.txt --profile hinglish --quality fast --offline
   Pop-Location
   ```
   **Result:** Exit `0` — `WER: 48.8%`, `CER: 25.1%`, `16 substitutions`, `4 insertions`, `avg_logprob: -0.3607`.

4. **Blocked / Offline Model Checks (Documented Honestly):**
   - `Hub84/faster-whisper-hinglish-prime` (`--quality accurate --offline`) and `small` (`--model small --offline`) both failed with `MODEL_INIT_FAILURE` because their full model weights are not cached locally in this offline environment.
   - `tiny` (`--model tiny --offline`) ran on `Test01.wav` clean and produced `WER: 92.7%`, `CER: 53.2%` (confirming stock `tiny` fails on Romanized Hinglish).

---

## 2. Measured Calibration WER & CER (Human-Verified References Only)

| Variant | Condition | Errors / Ref Words | WER | CER | Avg Logprob | Confidence Proxy |
|---|---|---:|---:|---:|---:|---|
| `B3-CAL-01_clean` | `clean` | 0 / 41 | **0.0%** | **0.0%** | -0.0980 | 90.7% (High) |
| `B3-CAL-01_medium` | `medium` (+8 dB) | 6 / 41 | **14.6%** | **6.8%** | -0.1463 | 86.4% (High) |
| `B3-CAL-01_high` | `high` (+1 dB + impulses) | 20 / 41 | **48.8%** | **25.1%** | -0.3607 | 69.7% (High) |
| `B3-CAL-02_clean` | `clean` | 6 / 38 | **15.8%** | **8.2%** | -0.1302 | 87.8% (High) |
| `B3-CAL-02_medium` | `medium` (+8 dB) | 11 / 38 | **28.9%** | **17.0%** | -0.2552 | 77.5% (High) |
| `B3-CAL-02_high` | `high` (+1 dB + impulses) | 25 / 38 | **65.8%** | **51.1%** | -0.4480 | 63.9% (High) |

**Key Takeaways:**
- **Hinglish spelling inflation:** Even on clean `B3-CAL-02_clean`, 4 of 6 errors are benign Roman-script spelling variants (`sirf`→`sirph`, `liye`→`lie`, `maine`→`mainne`, `achi`→`achchhi`), showing why agreed Hinglish normalization rules are needed before interpreting absolute WER.
- **Confidence ≠ Accuracy:** `B3-CAL-01_high` (`48.8%` WER) and `B3-CAL-02_high` (`65.8%` WER) still report `"High"` confidence proxy (`> -0.5` logprob). Likewise, `B3-MOT-02_high` looped `"paintis"` 28 times at `73.1%` confidence proxy.

---

## 3. Observed Whisper Error Categories Across All 33 Samples

Preserved raw in `services/ai-engine/data/b3_noisy_eval/predictions/whisper_outputs.json` and `handoff/ashi_b3_handoff.json`:

1. **Technical & Equipment Term Substitutions:**
   - `Pump` → `Bump` (`B3-PUMP-01_medium`), `Pampan` (`B3-PUMP-02_clean`), `Vam` (`B3-PUMP-02_high`), `sharp` (`B3-PUMP-01_high`)
   - `coupling` → `covering` (`B3-MOT-03_clean`), `opening` (`B3-MOT-03_medium`), `company` (`B3-PUMP-01_high`), `Aphalan` (`B3-MOT-01_medium`), `Caffeine guard` (`B3-PUMP-01_high`)
   - `compressor` → `compressive` (`B3-COMP-01_clean`), `Comprison` (`B3-COMP-01_medium`), `Comforce` (`B3-COMP-03_medium`)
   - `axial vibration` → `Exil vibration` (`B3-MOT-03_clean/medium`) → `Accident regulation` (`B3-MOT-03_high`)
   - `separator` → `Sector` (`B3-COMP-01_medium`); `discharge valve` → `discharge form` (`B3-PUMP-02_clean`); `drain` → `train` (`B3-COMP-04_clean`); `rattling` → `raddling` (`B3-COMP-03_clean`)
2. **Repetition / Decoding Loops Under Noise:**
   - `B3-MOT-02_high`: `"...paintis, paintis, paintis..."` repeated 28 times.
   - `B3-COMP-02_medium`: `"...gas, gas, gas..."` repeated 50+ times.
   - `B3-COMP-01_high`: `"Ham test ke test ke test ke test ke test ke test ke"`.
3. **Words Lost / Severe Truncation Under Noise:**
   - `B3-COMP-02_high`: 12.16 s audio collapsed to `"Haan, actual price."` (3 words).
   - `B3-MOT-01_high`: Sentences 2 and 3 lost completely.
   - `B3-COMP-04_high`: Entire sentence collapsed to `"Rasindra raam sinh raam hai."`.
4. **Hinglish Transliteration & Colloquial Variants:**
   - `dheere` vs `dhire`, `zyada` vs `zyaada`, `awaaz` vs `aavaaz`, `dheele` vs `dhili`, `sukhi` vs `sookhi`, `nahi` vs `nahin`, `me` vs `mein`, plus spoken prefix `"Haan,"` in `COMP_001.m4a`.

---

## 4. Limitations

- Small controlled set (`11` sources, `33` variants) using synthetic industrial noise mixed onto existing repository recordings; does not represent a production accuracy benchmark.
- Only `MSpider3/whisper-hindi2hinglish-swift-ct2` (`hinglish` `fast`) could run offline across the full set (`Hub84/faster-whisper-hinglish-prime` weights not cached).
- Equipment reference transcripts remain `PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED` pending Ashi's human listening review.
