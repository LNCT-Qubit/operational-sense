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
