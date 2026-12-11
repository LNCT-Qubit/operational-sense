# ASR Multi-Model Extension & B3 Benchmark Report

**Date:** 2026-12-09  
**Workstream:** Operational Sense AI Engine (`services/ai-engine/app/transcription/`)  
**Hardware Context:** 16-thread CPU (`Intel Core i7-12650H` target / 16 logical CPUs detected), CPU-only `int8` inference (no GPU).

---

## 1. Preservation Confirmation (Zero Breaking Changes)

- **Existing Model A (`fast`, shipped `.env.example` default):** `MSpider3/whisper-hindi2hinglish-swift-ct2` (`HINGLISH_MODELS["fast"]`) — **unchanged**.
- **Existing Model B (`accurate`, code `HINGLISH_DEFAULT_QUALITY`):** `Hub84/faster-whisper-hinglish-prime` (`HINGLISH_MODELS["accurate"]`) — **unchanged** (no silent fallback when weights are missing from local cache).
- **Existing Fallback (`default` profile):** `tiny` — **unchanged**.
- **Existing `.env.example`:** Remains `TRANSCRIPTION_PROFILE=hinglish` and `TRANSCRIPTION_HINGLISH_QUALITY=fast` — **unchanged**.
- **Existing B3 Dataset:** All `33` audio clips, `sample_manifest.json`, `whisper_outputs.json`, `verified_calibration_manifest.csv`, and `ashi_b3_handoff.{csv,json}` — **untouched**.

---

## 2. Integrated Model Registry & Backends

| Quality Key | Model ID | Backend | Quantization / Subdir | Language / Output Script | Cache Status in Sandbox |
|---|---|---|---|---|---|
| `fast` | `MSpider3/whisper-hindi2hinglish-swift-ct2` | `faster_whisper` | `int8` | `en` / Roman Hinglish | **CACHED & EVALUATED** |
| `accurate` | `Hub84/faster-whisper-hinglish-prime` | `faster_whisper` | `int8` | `en` / Roman Hinglish | `DOWNLOAD_REQUIRED` (`model.bin` missing) |
| `base_hinglish` | `abhishekgautamm/whisper-base-hinglish` | `faster_whisper` | `int8` (`ct2/int8`) | `en` / Roman Hinglish (`without_timestamps=True`) | `DOWNLOAD_REQUIRED` |
| `small` | `small` | `faster_whisper` | `int8` | `en` / Unverified multilingual | `DOWNLOAD_REQUIRED` (`model.bin` missing) |
| `medium` *(exp)* | `medium` | `faster_whisper` | `int8` | `en` / Unverified multilingual | `DOWNLOAD_REQUIRED` |
| `large_v3_turbo` *(exp)* | `deepdml/faster-whisper-large-v3-turbo-ct2` | `faster_whisper` | `int8` runtime over FP16 weights | `en` / Unverified multilingual | `DOWNLOAD_REQUIRED` |
| `large_v3_turbo_hinglish` *(exp)* | `Deepro713/whisper-large-v3-turbo-hinglish` | `transformers` | `float32` CPU | `None` / Mixed script (Devanagari+Roman) | `BACKEND_UNAVAILABLE` (`transformers`/`torch` absent) |
| `--model tiny` *(baseline)* | `tiny` | `faster_whisper` | `int8` | `en` / English-biased multilingual | **CACHED & EVALUATED** |
| `--model base` *(baseline)* | `base` | `faster_whisper` | `int8` | `en` / English-biased multilingual | **CACHED & EVALUATED** |

---

## 3. Observed 33-Clip B3 Benchmark Results (Offline Cached Models)

Command executed (`services/ai-engine`):
```powershell
python scripts/benchmark_b3_models.py --threads 4 6 8 --prompt-ablation --offline
```
Outputs saved separately to `data/b3_noisy_eval/evaluation/transcription_model_comparison.{json,csv}`.  
*(Note: `cal6_WER` uses the 6 `REPO_HUMAN_VERIFIED_REF` rows; `all33_WER` includes 27 `PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED` equipment rows pending Ashi's human review.)*

| Candidate Label | Status | Threads | Init (s) | Working / Peak RSS (MiB) | `cal6` Verified WER | `all33` Strict WER | `all33` Equiv WER | Avg CER | p50 / p95 Latency (s) | Avg RTF | Tech Vocab Acc | Roman Script | Halluc. Rate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| **`fast`** (`MSpider3 Swift`) | `EVALUATED` | `4` | `0.255` | `271.6 / 370.3` | `0.2869` | `0.5360` | `0.4969` | `0.3669` | `1.004 / 1.789` | `0.0982` | `0.4222` | `1.0000` | `0.0909` |
| **`fast_t6`** (`MSpider3 Swift`) | `EVALUATED` | `6` | `0.237` | `320.7 / 429.9` | `0.2869` | `0.5360` | `0.4969` | `0.3669` | `1.123 / 2.054` | `0.1073` | `0.4222` | `1.0000` | `0.0909` |
| **`fast_t8`** (`MSpider3 Swift`) | `EVALUATED` | `8` | `0.253` | `352.7 / 453.5` | `0.2869` | `0.5360` | `0.4969` | `0.3669` | `1.097 / 2.037` | `0.1065` | `0.4222` | `1.0000` | `0.0909` |
| **`fast_prompted`** (`MSpider3` + industrial prompt & hotwords) | `EVALUATED` | `4` | `0.273` | `367.1 / 468.9` | **`0.2743`** | **`0.4578`** | **`0.4198`** | **`0.3419`** | `1.120 / 1.470` | `0.1034` | **`0.5778`** | `0.9394`* | `0.0909` |
| **`tiny`** (`Systran tiny`, `lang=en`) | `EVALUATED` | `4` | `0.266` | `244.9 / 370.3` | `1.0042` | `1.5329` | `1.5329` | `1.0003` | **`0.597 / 1.424`** | **`0.0604`** | `0.2556` | `1.0000` | `0.1212` |
| **`base`** (`Systran base`, `lang=en`) | `EVALUATED` | `4` | `0.404` | `299.6 / 429.9` | `0.9367` | `1.4475` | `1.4475` | `1.1270` | `0.979 / 2.890` | `0.1107` | `0.3444` | `1.0000` | `0.0909` |
| `accurate` (`Hub84 Prime`) | `DOWNLOAD_REQUIRED` | — | — | — | — | — | — | — | — | — | — | — | — |
| `base_hinglish` (`ct2/int8`) | `DOWNLOAD_REQUIRED` | — | — | — | — | — | — | — | — | — | — | — | — |
| `small` | `DOWNLOAD_REQUIRED` | — | — | — | — | — | — | — | — | — | — | — | — |
| `medium` | `DOWNLOAD_REQUIRED` | — | — | — | — | — | — | — | — | — | — | — | — |
| `large_v3_turbo` | `DOWNLOAD_REQUIRED` | — | — | — | — | — | — | — | — | — | — | — | — |
| `large_v3_turbo_hinglish` | `BACKEND_UNAVAILABLE` | — | — | — | — | — | — | — | — | — | — | — | — |

*\*`fast_prompted` `roman_hinglish_consistency = 0.9394` occurred solely because `B3-COMP-02_high` and `B3-COMP-04_high` (`+1 dB` severe noise) returned empty (`EMPTY`) instead of hallucinating (`0.0` Devanagari ratio across all non-empty transcripts).*

### Key Empirical Findings
1. **CPU Thread Sweep (`4` vs `6` vs `8`):** For the 78 MB `MSpider3 Swift` model on 16 logical CPUs, `cpu_threads=4` yielded the best latency (`p50=1.004s`, `RTF=0.0982`) and lowest memory (`271.6 MiB` working set) compared to `6` (`1.123s`) and `8` (`1.097s`) threads.
2. **Industrial Prompting + Hotwords (`fast_prompted`):** Passing industrial vocabulary via `initial_prompt` + `hotwords` improved technical vocabulary recall from **`42.2%` to `57.8%`** (`+15.6` points), improved `cal6_WER` from `0.2869` to `0.2743`, and reduced `all33` strict WER from `0.5360` to `0.4578`.
3. **Stock `tiny` & `base` under `language="en"`:** Unusable for Hinglish (`cal6_WER = 100.4%` and `93.7%`), confirming Hinglish-specialized fine-tuned checkpoints are required when outputting Roman Hinglish.
4. **Uncached Models:** `accurate`, `base_hinglish`, `small`, `medium`, and `large_v3_turbo` require network download into the local HF cache before live CPU benchmarking; `large_v3_turbo_hinglish` additionally requires `transformers` + `torch` and outputs mixed Devanagari/Roman script.

---

## 4. Category Classification Summary (Evidence-Grounded)

- **Current production default:** `fast` (`MSpider3/whisper-hindi2hinglish-swift-ct2`) — verified on all 33 clips (`RTF 0.098`, `cal6_WER 28.7%`).
- **Fastest candidate:** `tiny` achieved the lowest latency (`p50 0.60s`, `RTF 0.060`) **but failed Hinglish accuracy (`100.4%` WER)**; `fast` (`MSpider3`) is the fastest usable Roman Hinglish model measured so far.
- **Roman Hinglish candidate:** `base_hinglish` (`abhishekgautamm/whisper-base-hinglish`, `ct2/int8`) + existing `fast` / `accurate` (`base_hinglish` & `accurate` await cache download for live comparison).
- **General multilingual candidate:** `small`, `base`, `tiny` (`base`/`tiny` measured `93.7%`–`100.4%` `cal6_WER` under `language="en"`).
- **High-accuracy candidate:** `accurate` (`Hub84/faster-whisper-hinglish-prime`) and experimental `medium` (neither assigned as winner yet because weights are uncached offline).
- **Experimental large model:** `large_v3_turbo` (`deepdml/faster-whisper-large-v3-turbo-ct2`) and `large_v3_turbo_hinglish` (`Deepro713/whisper-large-v3-turbo-hinglish`, `transformers` backend, mixed script).
