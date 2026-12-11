# AI Engine

Scaffold for ingestion, preprocessing, taxonomy mapping, embeddings, graph/vector/hybrid retrieval, reranking, evidence packaging, answer generation, and evaluation. Implementations and model/provider choices are intentionally not assumed outside implemented modules.

## Transcription Service (US-05 — Local Whisper / Hinglish)

US-05 runs locally via `faster-whisper` and CTranslate2 (`cpu` / `int8`) with **no paid external APIs**.

### 1. Dependencies & Python Environment

```bash
cd services/ai-engine
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

- Core packages pinned in `requirements.txt`: `faster-whisper==1.1.0`, `ctranslate2==4.8.5`, `av==19.0.2`, `soundfile==0.14.0`, `numpy==2.5.4`, `python-dotenv==1.2.4`, `pytest==8.3.4`, `pytest-mock==3.14.0`.
- `PyAV` (`av`) provides container probing and decoding fallback for formats not supported directly by `soundfile` (such as `.webm`, `.m4a`, `.aac`).

### 2. Configuration

Copy `.env.example` to `.env` inside `services/ai-engine/`:

- `TRANSCRIPTION_AUDIO_ROOT`: Directory holding uploaded audio. Must resolve to the **exact same folder** configured as `UPLOAD_DIR` in `services/backend/.env`. Requests outside this root fail with `403 PATH_NOT_ALLOWED`.
- `TRANSCRIPTION_PROFILE`: `hinglish` (recommended) or `default`.
- `TRANSCRIPTION_HINGLISH_QUALITY`: `fast` (`MSpider3/whisper-hindi2hinglish-swift-ct2`, ~78 MB CTranslate2 `int8`, CPU-friendly) or `accurate` (`Hub84/faster-whisper-hinglish-prime`).
- `TRANSCRIBER_INTERNAL_TOKEN`: Shared secret sent by the backend in `X-Internal-Token` (must match `services/backend/.env`; never commit real tokens).
- `TRANSCRIPTION_LOCAL_FILES_ONLY`: Set `true` after initial download to force offline cache use.

### 3. Model & Hardware Notes

- On first transcription under `hinglish` (`fast`), `MSpider3/whisper-hindi2hinglish-swift-ct2` downloads from Hugging Face into the local cache.
- Runs on CPU (`device=cpu`, `compute_type=int8`, no GPU required; typical inference ~1–3s per 10–18s clip after model load).
- Supported formats in AI Engine: `.wav`, `.mp3`, `.flac`, `.ogg`, `.m4a`, `.webm`, `.aac` (max `30s`, `15 MB`). Note: the backend/frontend upload endpoints currently enforce `audio/wav`, `audio/mpeg` (`.mp3`), `audio/flac`, `audio/ogg`, `audio/webm`, `audio/mp4`/`audio/m4a`.

### 4. Starting the HTTP Service & Connecting the Backend

`services/ai-engine/app/transcription/server.py` automatically loads `services/ai-engine/.env`:

```bash
cd services/ai-engine
python -m app.transcription.server   # listens on 127.0.0.1:8000
```

Endpoints:
- `GET /health` -> `200 {"status": "ok"}` (does not load the model).
- `GET /info` -> `200` with active `profile`, `model_name`, `language`, `beam_size`, `vad_filter`, `model_loaded`, `audio_root_configured`, and `auth_required` (secret-free).
- `POST /transcribe` -> JSON `{audio_path, recording_id, transcription_id, attempt_number}` returning `TranscriptionResult` (`COMPLETED`, `EMPTY`, or `FAILED` with segment `avg_logprob`, `no_speech_prob`, `confidence_summary`, and `audio_duration_seconds`).

In `services/backend/.env`, set `TRANSCRIBER_URL=http://127.0.0.1:8000`, `UPLOAD_DIR` equal to `TRANSCRIPTION_AUDIO_ROOT`, and the matching `TRANSCRIBER_INTERNAL_TOKEN`.

### 5. CLI & Evaluation Tools

```bash
cd services/ai-engine
python scripts/transcribe_cli.py tests/transcription/fixtures/PUMP_011.mp3 --profile hinglish --quality fast
python scripts/evaluate_wer.py scripts/manifest_hinglish.csv --profile hinglish --quality fast
python scripts/evaluate_quality.py --audio tests/transcription/fixtures/Test01.wav --ref-file tests/transcription/fixtures/Test01_ref.txt --profile hinglish --quality fast
```

### 6. Running Tests

```bash
cd services/ai-engine
python -m pytest tests/transcription
python -m unittest tests.transcription.test_server -v
# Optional real Hinglish model smoke tests (downloads ~78 MB on first run):
# PowerShell: $env:RUN_HINGLISH_SMOKE='1'; python -m pytest tests/transcription -m integration -v
# Bash:       RUN_HINGLISH_SMOKE=1 python -m pytest tests/transcription -m integration -v
```

---

### 7. Extended Model Registry & Configuration (Multi-Model Benchmarking Extension)

Zero modifications were made to the two existing models (`fast` = `MSpider3/whisper-hindi2hinglish-swift-ct2` and `accurate` = `Hub84/faster-whisper-hinglish-prime`), `.env.example` defaults (`TRANSCRIPTION_PROFILE=hinglish`, `TRANSCRIPTION_HINGLISH_QUALITY=fast`), or the default fallback (`tiny`). All new models are optional, lazily loaded, and never silently substitute for a failed model load.

| Quality Key (`TRANSCRIPTION_HINGLISH_QUALITY`) | Category | Exact Model ID | Backend | Quantization / Subdir | Approx. Size | Output Script | License / Attribution | Experimental |
|---|---|---|---|---|---|---|---|---|
| `fast` *(unchanged)* | **Current production default** & **Fastest usable Roman Hinglish** | `MSpider3/whisper-hindi2hinglish-swift-ct2` | `faster_whisper` | `int8` | ~78 MB | Roman Hinglish (`language="en"`) | Apache-2.0 (Oriserve Swift derivative) | No |
| `accurate` *(unchanged)* | **High-accuracy candidate** | `Hub84/faster-whisper-hinglish-prime` | `faster_whisper` | `int8` | ~1.5 GB | Roman Hinglish (`language="en"`) | Apache-2.0 (Oriserve Prime derivative) | No |
| `base_hinglish` | **Roman Hinglish candidate** | `abhishekgautamm/whisper-base-hinglish` | `faster_whisper` | `int8` (`ct2/int8`) | ~76 MB | Roman Hinglish (`language="en"`, `without_timestamps=True`) | MIT base (verify training dataset licenses) | No |
| `small` | **General multilingual candidate** | `small` (`Systran/faster-whisper-small`) | `faster_whisper` | `int8` | ~244 MB | Unverified multilingual | MIT (OpenAI Whisper / Systran) | No |
| `medium` | **High-accuracy / Multilingual candidate** | `medium` (`Systran/faster-whisper-medium`) | `faster_whisper` | `int8` | ~769 MB | Unverified multilingual | MIT (OpenAI Whisper / Systran) | Yes |
| `large_v3_turbo` | **Experimental large model** | `deepdml/faster-whisper-large-v3-turbo-ct2` | `faster_whisper` | `int8` runtime over FP16 weights | ~1.62 GB | Unverified multilingual | MIT | Yes |
| `large_v3_turbo_hinglish` | **Experimental large model** | `Deepro713/whisper-large-v3-turbo-hinglish` | `transformers` *(optional `torch`+`transformers`)* | `float32` (CPU) | Safetensors LoRA merge | Mixed script (Hindi may be Devanagari; English Roman) | MIT (verify dataset licenses) | Yes |
| `--model tiny` / `--model base` (`profile=default`) | **Fastest candidate** (`tiny`) / baseline multilingual | `tiny` (~75 MB) / `base` (~145 MB) | `faster_whisper` | `int8` | ~75 / ~145 MB | English/multilingual (`language="en"` benchmarked `100.4%` / `93.7%` cal6 WER) | MIT | No |

#### Switching Models via `.env`
Keep `TRANSCRIPTION_PROFILE=hinglish` and set `TRANSCRIPTION_HINGLISH_QUALITY` to one of:
- `fast` *(current default in `.env.example`)*
- `accurate`
- `base_hinglish`
- `small`
- `medium`
- `large_v3_turbo`
- `large_v3_turbo_hinglish` *(requires `transformers` and `torch`)*

Optional CPU/memory/prompt env variables:
- `TRANSCRIPTION_CPU_THREADS=4` (`0` = runtime default; benchmarked `4`, `6`, `8` on i7-12650H)
- `TRANSCRIPTION_SINGLE_MODEL_CACHE=true` (release previously loaded model references from RAM when switching models)
- `TRANSCRIPTION_INITIAL_PROMPT="..."` and `TRANSCRIPTION_HOTWORDS="..."`
- `TRANSCRIPTION_WITHOUT_TIMESTAMPS=true|false`, `TRANSCRIPTION_REPETITION_PENALTY`, `TRANSCRIPTION_NO_REPEAT_NGRAM_SIZE`

#### Pre-Downloading / Caching Optional Models
```bash
cd services/ai-engine
# Pre-cache Model C (ct2/int8 subdirectory only):
python -c "from huggingface_hub import snapshot_download; print(snapshot_download('abhishekgautamm/whisper-base-hinglish', allow_patterns=['ct2/int8/*']))"

# Pre-cache faster-whisper models (e.g. small, medium, Hub84/faster-whisper-hinglish-prime, deepdml/faster-whisper-large-v3-turbo-ct2):
python -c "from faster_whisper.utils import download_model; print(download_model('small'))"
```
Once downloaded, set `TRANSCRIPTION_LOCAL_FILES_ONLY=true` for strict offline operation. Uncached models fail closed with `MODEL_INIT_FAILURE` and never silently fall back to `"fast"`.

#### Running the 33-Clip B3 Model Comparison Benchmark
```bash
cd services/ai-engine
python scripts/benchmark_b3_models.py --threads 4 6 8 --prompt-ablation --offline
```
Outputs are written separately to `data/b3_noisy_eval/evaluation/transcription_model_comparison.{json,csv}` without altering the 33 B3 audio clips or existing baseline reports. See `docs/sprint-3/ASR_MODEL_COMPARISON_AND_EXTENSION_REPORT.md` for measured offline benchmark results and limitations.
