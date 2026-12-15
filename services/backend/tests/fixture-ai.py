"""Run the real internal HTTP handler and A2/A3 on loopback. Use analytic vectors only in this test fixture."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ai-engine"))
from app import retrieval_api
from app.transcription.config import TranscriptionConfig
from app.transcription.server import TranscriptionHTTPServer

if os.getenv("SPRINT3_REAL_MODEL") != "1":
    retrieval_api.embed = lambda body: {"model": "analytic-fixture", "text_version": "symptom-side-v2",
                                         "vector": [1.0] + [0.0] * 383}

server = TranscriptionHTTPServer(("127.0.0.1", 0), audio_root=os.environ["TRANSCRIPTION_AUDIO_ROOT"],
                                 internal_token=os.environ["TRANSCRIBER_INTERNAL_TOKEN"],
                                 config=TranscriptionConfig.from_env() if os.getenv("SPRINT3_CAPTURE_WAV") else None)
print(server.server_port, flush=True)
server.serve_forever()
