# ASR Model Validation & CPU Benchmarking Report

**Date:** 2026-12-09  
**Dataset:** B3 Noisy Industrial Evaluation Corpus (`33` clips; `6` human-verified calibration clips + `27` provisional equipment clips)  
**Benchmark Script:** `services/ai-engine/scripts/benchmark_b3_models.py`  
**Comparison Artifacts:**
- `services/ai-engine/data/b3_noisy_eval/evaluation/transcription_model_comparison.json`
- `services/ai-engine/data/b3_noisy_eval/evaluation/transcription_model_comparison.csv`
- `docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv`

---

## 1. Executive Summary & Production Winner Policy

**No final production winner is declared at this stage.** Two blockers remain open by design and must not be bypassed:

1. **Uncached / Unavailable Candidate Models:** Only `3` models (`fast`, `tiny`, `base`) are locally cached and executable offline right now. Five CTranslate2 candidates (`accurate`, `base_hinglish`, `small`, `medium`, `large_v3_turbo`) are **`DOWNLOAD_REQUIRED`**, and `large_v3_turbo_hinglish` is **`BACKEND_UNAVAILABLE`** (`transformers` + `torch` not installed).
2. **Unverified References on Equipment Clips:** Of the `33` clips in `ASR_MODEL_HUMAN_REVIEW.csv`, only **`6` calibration clips (`B3-CAL-01_*`, `B3-CAL-02_*`) carry `VERIFIED`** (`REPO_HUMAN_VERIFIED_REF`) transcripts. The remaining **`27` equipment clips carry `UNVERIFIED`** (`PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`) references awaiting Ashi's human review. Therefore, all `33`-clip aggregate WER scores are **provisional screening signals** rather than final ground-truth accuracy rankings.

What **was** fully validated offline:
- Fail-closed model registry, config isolation, and cache checking across all `9` configurations (`2` stock + `7` registered profiles).
- Full `33`-clip CPU execution, stability (`0` crashes/failures), latency percentiles (`p50`, `p95`, `RTF`), process working-set & peak RAM, thread sweep (`4`, `6`, `8` CPU threads), and prompt/hotwords ablation across all `3` locally available models (`fast`, `tiny`, `base`).
- Generation of the human-review spreadsheet (`docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv`) without modifying any source audio or original reference transcripts.

---

## 2. Benchmark Execution Command & Environment

Executed offline inside `services/ai-engine`:

```powershell
python scripts/benchmark_b3_models.py `
  --threads 4 6 8 `
  --prompt-ablation `
  --offline `
  --human-review-csv ../../docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv
```

- **Prompt Ablation Configuration:**
  - `initial_prompt`: `"Industrial maintenance log: centrifugal pump, mechanical seal, bearing, shaft, impeller, vibration, leakage, lubrication, discharge pressure, suction pressure, temperature, motor, gearbox, coupling, alignment, inspection, shutdown."`
  - `hotwords`: `"centrifugal pump mechanical seal bearing shaft impeller vibration leakage lubrication discharge suction pressure temperature motor gearbox coupling alignment inspection shutdown"`
- **Telemetry Note:** Memory numbers (`working_memory_mb`, `peak_memory_mb`) are Windows process RSS / PeakWorkingSetSize captured during sequential single-process runs (each model configuration clears `_model_cache` before init, while peak RSS reflects process high-water mark over the Python run).

---

## 3. Measured Results — Available Models (`33 / 33` Clips, `0` Failures)

| Run Label | Model ID | Threads | Prompt / Hotwords | Init Time (s) | Working RAM (MB) | Peak RAM (MB) | Avg Latency (s) | p50 Latency (s) | p95 Latency (s) | Avg RTF | Verified Cal-6 WER | Provisional All-33 WER (Strict / Equiv) | Avg CER | Tech Vocab Acc | Roman Hinglish Consistency | Hallucination Rate | Failures |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `fast` | `MSpider3/whisper-hindi2hinglish-swift-ct2` | 4 | Off | 0.2637 | 271.85 | 368.69 | 1.1384 | 1.0806 | 1.9660 | 0.1057 | **0.2869** | 0.5360 / 0.4969 | 0.3669 | 0.4222 | **1.0000** | **0.0909** | 0 |
| `fast_t6` | `MSpider3/whisper-hindi2hinglish-swift-ct2` | 6 | Off | 0.2666 | 321.64 | 429.86 | 1.1410 | 1.1166 | 1.9572 | 0.1050 | 0.2869 | 0.5360 / 0.4969 | 0.3669 | 0.4222 | 1.0000 | 0.0909 | 0 |
| `fast_t8` | `MSpider3/whisper-hindi2hinglish-swift-ct2` | 8 | Off | 0.2781 | 364.49 | 456.03 | 1.1283 | **1.1055** | 1.8207 | 0.1040 | 0.2869 | 0.5360 / 0.4969 | 0.3669 | 0.4222 | 1.0000 | 0.0909 | 0 |
| `fast_prompted` | `MSpider3/whisper-hindi2hinglish-swift-ct2` | 4 | **On** | 0.2832 | 367.23 | 468.82 | 1.0949 | **1.0650** | **1.4285** | 0.1033 | **0.2743** | **0.4578 / 0.4198** | **0.3419** | **0.5778** | 0.9394 | 0.0909 | 0 |
| `tiny` | `tiny` (`Systran/faster-whisper-tiny`) | 4 | Off | 0.2646 | **244.93** | 368.69 | **0.6927** | **0.6498** | 1.5045 | **0.0643** | 1.0042 | 1.5329 / 1.5329 | 1.0003 | 0.2556 | 1.0000 | 0.1212 | 0 |
| `tiny_prompted` | `tiny` (`Systran/faster-whisper-tiny`) | 4 | **On** | 0.2519 | 339.03 | 468.82 | 0.9015 | 0.6742 | 2.1507 | 0.0818 | 1.6582 | 1.8488 / 1.8488 | 1.2776 | 0.4111 | 1.0000 | **0.2424** | 0 |
| `base` | `base` (`Systran/faster-whisper-base`) | 4 | Off | 0.4279 | 299.56 | 429.86 | 1.1656 | 1.0080 | 2.8906 | 0.1145 | 0.9367 | 1.4475 / 1.4475 | 1.1270 | 0.3444 | 1.0000 | 0.0909 | 0 |
| `base_prompted` | `base` (`Systran/faster-whisper-base`) | 4 | **On** | 0.4062 | 394.03 | 525.40 | 1.1771 | 1.0913 | 1.8436 | 0.1071 | 1.0169 | 1.2356 / 1.2356 | 0.8400 | **0.5778** | 1.0000 | 0.1515 | 0 |

---

## 4. Non-Evaluated Models (Clear Separation from Measured Results)

These models were checked offline cleanly with **0 clips fabricated** and **0 silent fallbacks**:

| Registry Key | Model ID | Backend | Status | Reason Not Measured Here |
|---|---|---|---|---|
| `accurate` / `accurate_prompted` | `Hub84/faster-whisper-hinglish-prime` | `faster_whisper` (`int8`) | **`DOWNLOAD_REQUIRED`** | `model.bin` not in local cache (~1.5 GB needed). |
| `base_hinglish` / `base_hinglish_prompted` | `abhishekgautamm/whisper-base-hinglish` (`ct2/int8`) | `faster_whisper` (`int8`) | **`DOWNLOAD_REQUIRED`** | `ct2/int8` weights not in local cache (~76 MB needed). |
| `small` / `small_prompted` | `small` | `faster_whisper` (`int8`) | **`DOWNLOAD_REQUIRED`** | `model.bin` not in local cache (~244 MB needed). |
| `medium` / `medium_prompted` | `medium` | `faster_whisper` (`int8`) | **`DOWNLOAD_REQUIRED`** | Weights not in local cache (~769 MB needed). |
| `large_v3_turbo` / `large_v3_turbo_prompted` | `deepdml/faster-whisper-large-v3-turbo-ct2` | `faster_whisper` (`int8`) | **`DOWNLOAD_REQUIRED`** | Weights not in local cache (~1.62 GB needed). |
| `large_v3_turbo_hinglish` | `Deepro713/whisper-large-v3-turbo-hinglish` | `transformers` (`float32`) | **`BACKEND_UNAVAILABLE`** | Optional `transformers` and `torch` packages not installed (see `ASR_MODEL_AVAILABILITY.md` RAM warning before enabling). |

---

## 5. Key Engineering Findings

### A. Prompting & Hotwords Ablation (Disabled vs. Enabled)
1. **`fast` (`MSpider3/whisper-hindi2hinglish-swift-ct2`) — Clear Positive Gain:**
   - Verified 6-clip Calibration WER improved slightly (`0.2869 -> 0.2743`).
   - Provisional 33-clip WER improved (`0.5360 -> 0.4578` strict, `0.4969 -> 0.4198` Hinglish-equivalent).
   - Industrial Technical Vocabulary Accuracy jumped substantially (`0.4222 -> 0.5778`, +0.1556).
   - `p95` tail latency dropped (`1.9660s -> 1.4285s`), though `roman_hinglish_consistency` dropped from `1.0000` to `0.9394` (2 empty outputs under high noise — `B3-COMP-02_high` and `B3-COMP-04_high` returned empty strings cleanly instead of fabricating non-Roman text or hallucinations).
2. **`tiny` — Clear Regression Under Long Industrial Prompt:**
   - Verified Calibration WER worsened sharply (`1.0042 -> 1.6582`), and hallucination rate doubled (`0.1212 -> 0.2424`) as `tiny` echoed/hallucinated prompt vocabulary.
   - **Recommendation:** Do **not** enable `INDUSTRIAL_INITIAL_PROMPT` on stock `tiny`.
3. **`base` — Mixed Tradeoff:**
   - Technical Vocabulary Accuracy improved (`0.3444 -> 0.5778`) and provisional 33-clip WER improved (`1.4475 -> 1.2356`), **but** verified Calibration-6 WER slightly regressed (`0.9367 -> 1.0169`) and hallucination rate increased (`0.0909 -> 0.1515`).

### B. CPU Thread Sweep on Target i7-12650H Class Host (`fast`, `threads = 4 / 6 / 8`)
- Accuracy was bitwise identical across `4`, `6`, and `8` threads (`0.2869` Cal-6 WER, `0.5360` All-33 WER, `0.4222` tech accuracy).
- Latency gains beyond `4` threads on the small `~78 MB` Whisper-base CT2 model were negligible (`avg_latency_s`: `1.1384s` @4t vs `1.1410s` @6t vs `1.1283s` @8t; `avg_rtf`: `0.1057` -> `0.1050` -> `0.1040`), while working-set RAM increased noticeably (`271.85 MB` @4t -> `321.64 MB` @6t -> `364.49 MB` @8t).
- **Operational Takeaway:** **`4` threads** offers the best CPU memory/latency balance for `fast`; larger models (`accurate`, `medium`, `large_v3_turbo`) should be re-swept with `4/6/8` threads once cached.

### C. Human Reference Validation Status (`ASR_MODEL_HUMAN_REVIEW.csv`)
- Generated `docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv` (`33` rows, `17` columns):
  - **`6` `VERIFIED` rows** (`REPO_HUMAN_VERIFIED_REF`): `B3-CAL-01_*` and `B3-CAL-02_*` calibration clips.
  - **`27` `UNVERIFIED` rows** (`PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`): equipment clips (`pump`, `motor`, `compressor`, etc.) with per-model predictions (`pred_fast`, `pred_tiny`, `pred_base`, `pred_fast_prompted`, `pred_tiny_prompted`, `pred_base_prompted`), flagged `potentially_ambiguous_words`, and `industrial_terminology_needing_confirmation` ready for human review by Ashi without touching any source audio or original transcripts.

---

## 6. Next Stage Before Production Model Selection

1. Pre-download `base_hinglish`, `small`, `medium`, `large_v3_turbo`, and `accurate` (`Hub84`) individually using the commands in `docs/sprint-3/ASR_MODEL_AVAILABILITY.md`.
2. Re-run `scripts/benchmark_b3_models.py --threads 4 6 8 --prompt-ablation --offline --human-review-csv ../../docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv` once cached.
3. Obtain Ashi's review / sign-off on the `27` `UNVERIFIED` rows in `ASR_MODEL_HUMAN_REVIEW.csv` so final WER comparisons rest on 100% verified ground truth.
