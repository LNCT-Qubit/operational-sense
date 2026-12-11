# ASR Model Availability & Pre-Download Readiness Report

**Date:** 2026-12-09  
**Scope:** `services/ai-engine` Whisper / Hinglish transcription subsystem (`app/transcription/config.py`, `app/transcription/whisper_provider.py`)  
**Target Host Profile:** CPU-only local validation (Intel Core i7-12650H 16-thread / 16 GB RAM class target)

---

## 1. Preserved Invariants Verification

All existing shipped/default configurations, test inputs, and contracts were verified untouched:

1. **`fast` (`MSpider3/whisper-hindi2hinglish-swift-ct2`)**: Preserved unchanged (`backend="faster_whisper"`, `compute_type="int8"`, `default_language="en"`, `output_script="roman_hinglish"`).
2. **`accurate` (`Hub84/faster-whisper-hinglish-prime`)**: Preserved unchanged (`backend="faster_whisper"`, `compute_type="int8"`, `default_language="en"`, `output_script="roman_hinglish"`).
3. **`services/ai-engine/.env.example`**: Preserved unchanged (`TRANSCRIPTION_PROFILE=hinglish`, `TRANSCRIPTION_HINGLISH_QUALITY=fast`).
4. **Stock `tiny` fallback (`TranscriptionConfig()`)**: Preserved unchanged (`model_name="tiny"`, `profile="default"`, `backend="faster_whisper"`).
5. **B3 Evaluation Assets**: Original 33 audio files and reference transcripts in `services/ai-engine/data/b3_noisy_eval/` were not modified.
6. **API Contracts**: `POST /transcribe` request/response shapes and `TranscriptionResult` fields remain backwards-compatible.

---

## 2. Offline Registry, Configuration & Load Verification

Every registered model in `TRANSCRIPTION_MODELS` plus stock `default:tiny` and `default:base` was verified against `app.transcription.config`, `get_model_cache_status()`, and offline `WhisperProvider(cfg)._load_model()` (`local_files_only=True`).

### Status Definitions
- `AVAILABLE`: Required backend packages installed, weights + `config.json` + vocabulary files verified on disk, and `WhisperProvider._load_model()` succeeded offline.
- `DOWNLOAD_REQUIRED`: Backend packages installed, `local_files_only=True` fails closed cleanly because complete weights (`model.bin` or configured subdirectory) are not yet in the local Hugging Face cache.
- `BACKEND_UNAVAILABLE`: Optional runtime backend dependencies (`transformers`, `torch`) are not installed in this environment.
- `INITIALIZATION_FAILED`: Weights and backend appear present on disk/env, but model initialization fails unexpectedly (0 models in this state).

### Verification Matrix

| Registry Key / Profile | Exact `model_id` | Backend | CTranslate2 Compatible | Required Files / `model_subdirectory` | Quantization (`compute_type`) | `language` / `task` | `without_timestamps` | Script Behavior (`output_script`) | Experimental | Verified Status |
|---|---|---|---|---|---|---|---|---|---|---|
| `fast` (`hinglish`) | `MSpider3/whisper-hindi2hinglish-swift-ct2` | `faster_whisper` | Yes | Root (`None`): `model.bin` (76,396,677 B), `config.json`, `tokenizer.json`, `vocabulary.json` | `int8` | `en` / `transcribe` | `False` | `roman_hinglish` (verified across 33/33 B3 clips; Roman ratio 1.0 unprompted) | `False` | **`AVAILABLE`** (`LOADED_OK`) |
| `default:tiny` | `tiny` (`Systran/faster-whisper-tiny`) | `faster_whisper` | Yes | Root (`None`): `model.bin` (75,538,270 B), `config.json`, vocabulary | `int8` | `en` / `transcribe` | `False` | Stock multilingual forced to `en` (Roman output observed; weak Hinglish) | `False` | **`AVAILABLE`** (`LOADED_OK`) |
| `default:base` | `base` (`Systran/faster-whisper-base`) | `faster_whisper` | Yes | Root (`None`): `model.bin` (145,217,532 B), `config.json`, vocabulary | `int8` | `en` / `transcribe` | `False` | Stock multilingual forced to `en` (Roman output observed; weak Hinglish) | `False` | **`AVAILABLE`** (`LOADED_OK`) |
| `accurate` (`hinglish`) | `Hub84/faster-whisper-hinglish-prime` | `faster_whisper` | Yes | Root (`None`): `config.json`/tokenizers present in cache snapshot, **`model.bin` missing** (~1.5 GB) | `int8` | `en` / `transcribe` | `False` | `roman_hinglish` (requires download to validate on B3) | `False` | **`DOWNLOAD_REQUIRED`** |
| `base_hinglish` | `abhishekgautamm/whisper-base-hinglish` | `faster_whisper` | Yes (via subdir) | Subdir **`ct2/int8`**: requires `ct2/int8/{model.bin, config.json, vocabulary.*}` (~76 MB) | `int8` | `en` / `transcribe` | `True` | `roman_hinglish` (requires download to validate on B3) | `False` | **`DOWNLOAD_REQUIRED`** |
| `small` | `small` (`Systran/faster-whisper-small`) | `faster_whisper` | Yes | Root (`None`): metadata/tokenizers only in cache, **`model.bin` missing** (~244 MB) | `int8` | `en` / `transcribe` | `False` | `unverified_multilingual` (requires benchmark validation) | `False` | **`DOWNLOAD_REQUIRED`** |
| `medium` | `medium` (`Systran/faster-whisper-medium`) | `faster_whisper` | Yes | Root (`None`): `model.bin`, `config.json`, `vocabulary.*` (~769 MB) | `int8` | `en` / `transcribe` | `False` | `unverified_multilingual` (requires benchmark validation) | `True` | **`DOWNLOAD_REQUIRED`** |
| `large_v3_turbo` | `deepdml/faster-whisper-large-v3-turbo-ct2` | `faster_whisper` | Yes | Root (`None`): FP16/CT2 `model.bin` (~1.62 GB), dynamically quantized to `int8` by CTranslate2 | `int8` | `en` / `transcribe` | `False` | `unverified_multilingual` (requires CPU RAM + Hinglish script validation) | `True` | **`DOWNLOAD_REQUIRED`** |
| `large_v3_turbo_hinglish` | `Deepro713/whisper-large-v3-turbo-hinglish` | `transformers` | **No** (Safetensors / PyTorch) | Root (`None`): `config.json` + `.safetensors` | `float32` | `None` / `transcribe` | `False` | `mixed_script` (may emit Devanagari + Roman mix) | `True` | **`BACKEND_UNAVAILABLE`** |

**Environment Versions Observed:** `faster_whisper==1.1.0`, `ctranslate2==4.8.5`, `huggingface_hub==2.4.0`, `soundfile==0.14.0`, `numpy==2.5.4`. Optional `transformers`, `torch`, and `psutil` are not installed.

---

## 3. Verification of Fail-Closed Loading & No Silent Fallback

Offline loading and configuration routing were verified to fail closed without silently substituting another model:

1. **Missing Local Weights**: When `WhisperProvider(cfg)._load_model()` was called with `local_files_only=True` for `accurate` and `base_hinglish`, both raised `ModelInitializationError` (`FAIL_CLOSED`) instead of falling back to `fast` or `tiny`.
2. **Subdirectory Resolution (`base_hinglish`)**: `WhisperProvider._resolve_faster_whisper_target()` specifically queries `huggingface_hub.snapshot_download(..., allow_patterns=["ct2/int8/*"], local_files_only=...)` and validates `_has_complete_ct2_files(snap_dir / "ct2/int8")` (`model.bin` + `config.json` + `vocabulary.{txt,json}`) before passing the resolved subdirectory path to `WhisperModel`.
3. **Cache Isolation**: `_build_cache_key()` includes `backend`, `model_name`, `model_subdirectory`, `device`, `compute_type`, `cpu_threads`, `num_workers`, `model_dir`, and `local_files_only`, ensuring selecting one quality or thread count never hits another model's cached instance.
4. **Env Override Protection**: In `TranscriptionConfig.from_env()`, overriding `TRANSCRIPTION_MODEL_NAME` away from a profile's registered model automatically clears profile-specific `model_subdirectory` and resets default backend to `"faster_whisper"` unless explicitly set.

---

## 4. Safe Individual Pre-Download Commands (Manual Execution Only)

> **Policy:** Do **NOT** bulk-download all models blindly. Download only what you intend to benchmark, one model at a time, using an explicit Python command outside the offline sandbox.

Run these from any environment with Hugging Face network access using the project Python interpreter (`python`):

### 1) Abhishek Base Hinglish (`base_hinglish`, ~76 MB — `ct2/int8` subdirectory only)
```powershell
python -c "from huggingface_hub import snapshot_download; print(snapshot_download(repo_id='abhishekgautamm/whisper-base-hinglish', allow_patterns=['ct2/int8/*']))"
```

### 2) Whisper Small (`small`, ~244 MB)
```powershell
python -c "from faster_whisper.utils import download_model; print(download_model('small'))"
```

### 3) Whisper Medium (`medium`, ~769 MB)
```powershell
python -c "from faster_whisper.utils import download_model; print(download_model('medium'))"
```

### 4) Large-v3 Turbo CT2 (`large_v3_turbo`, ~1.62 GB)
```powershell
python -c "from faster_whisper.utils import download_model; print(download_model('deepdml/faster-whisper-large-v3-turbo-ct2'))"
```

### 5) Hub84 Prime (`accurate`, ~1.5 GB)
```powershell
python -c "from faster_whisper.utils import download_model; print(download_model('Hub84/faster-whisper-hinglish-prime'))"
```

### Post-Download Offline Readiness Check
After downloading any subset of the above, verify cache integrity offline from `services/ai-engine`:
```powershell
Push-Location "services\ai-engine"
python -c "from app.transcription.config import TRANSCRIPTION_MODELS, TranscriptionConfig; from app.transcription.whisper_provider import get_model_cache_status; [print(k, get_model_cache_status(TranscriptionConfig.hinglish(k, local_files_only=True))) for k in TRANSCRIPTION_MODELS]"
Pop-Location
```

---

## 5. Gate & Requirements for `Deepro713/whisper-large-v3-turbo-hinglish` (`large_v3_turbo_hinglish`)

> **DO NOT download `Deepro713/whisper-large-v3-turbo-hinglish` yet.** It is gated behind optional dependencies and CPU memory constraints documented below:

1. **Separate Backend Required (`transformers` + `torch`)**:
   - Unlike all CTranslate2 (`faster_whisper`) models, this repo contains PyTorch/Safetensors weights and uses `_TransformersWhisperAdapter` (`app/transcription/whisper_provider.py`).
   - Current runtime shows `BACKEND_UNAVAILABLE` because `torch` and `transformers` are intentionally optional and not installed in the base `ai-engine` environment.
2. **CPU Memory & Latency Budget on a 16 GB Host**:
   - Configured with `compute_type="float32"` for CPU inference (PyTorch CPU lacks CTranslate2 INT8 weight packing here).
   - Whisper `large-v3-turbo` (~809M parameters) occupies roughly **~3.2 GB** for float32 model weights alone, plus PyTorch + Transformers framework overhead and KV/activation buffers (~4.5–6.5 GB+ peak RSS expected during inference). On a 16 GB Windows machine running IDE, OS, and backend containers, this risks memory pressure/paging and multi-second/clip CPU RTF.
3. **Output Script Behavior (`mixed_script`)**:
   - `default_language=None` allows mixed Devanagari Hindi and Roman English output, which is **not guaranteed pure Roman Hinglish** and requires manual review / transliteration rules before production comparison.
4. **Pre-Condition Before Installing/Downloading**:
   - Only enable in an isolated benchmark virtualenv with `pip install torch transformers` when ready to dedicate 6+ GB RAM to CPU evaluation of experimental large models.
