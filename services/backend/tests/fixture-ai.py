"""Serve the real internal HTTP handlers against the disposable Sprint 3 database."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit

SERVICES = Path(__file__).resolve().parents[2]


def retrieval_server():
    sys.path.insert(0, str(SERVICES / "AI_Retrieval"))
    from retrieval.config import Settings
    from retrieval.db import tenant_connection
    from retrieval.embedder import EmbeddingService
    from retrieval.embedding_config import EmbeddingSettings
    from retrieval.repository import PostgresRepository
    from retrieval.server import make_server

    url = urlsplit(os.environ["SPRINT3_DB"])
    db = Settings(
        host=url.hostname,
        port=url.port or 5432,
        dbname=unquote(url.path.lstrip("/")),
        user=unquote(url.username),
        password=unquote(url.password),
    )
    kwargs = {"db_settings": db, "internal_token": os.environ["RETRIEVAL_INTERNAL_TOKEN"]}

    if os.getenv("SPRINT3_REAL_MODEL") != "1":
        class AnalyticBackend:
            is_mock = True

            def encode(self, texts):
                return [[1.0] + [0.0] * 383 for _ in texts]

        class FixtureRepository(PostgresRepository):
            ALLOWS_MOCK_VECTORS = True

        @contextmanager
        def open_repo(org_id):
            with tenant_connection(db, org_id) as conn:
                yield FixtureRepository(conn, org_id)

        settings = EmbeddingSettings(model="analytic-fixture")
        kwargs.update(
            emb_settings=settings,
            embedding_service=EmbeddingService(settings, AnalyticBackend()),
            repo_factory=open_repo,
        )

    return make_server("127.0.0.1", 0, **kwargs)


def transcription_server():
    sys.path.insert(0, str(SERVICES / "ai-engine"))
    from app.transcription.config import TranscriptionConfig
    from app.transcription.server import TranscriptionHTTPServer

    return TranscriptionHTTPServer(
        ("127.0.0.1", 0),
        audio_root=os.environ["TRANSCRIPTION_AUDIO_ROOT"],
        internal_token=os.environ["TRANSCRIBER_INTERNAL_TOKEN"],
        config=TranscriptionConfig.from_env() if os.getenv("SPRINT3_CAPTURE_WAV") else None,
    )


if __name__ == "__main__":
    mode, = sys.argv[1:]
    with {"retrieval": retrieval_server, "transcription": transcription_server}[mode]() as server:
        print(server.server_port, flush=True)
        server.serve_forever()
