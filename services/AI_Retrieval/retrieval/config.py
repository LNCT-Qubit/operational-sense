"""Reads connection settings from the project's .env file."""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
_BACKEND_ENV_PATH = Path(__file__).resolve().parents[3] / "services" / "backend" / ".env"


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    dbname: str
    user: str
    password: str = field(repr=False)  # repr=False: never shown if the object is printed
    org_id: str = ""


@dataclass(frozen=True)
class ServerSettings:
    host: str
    port: int
    internal_token: Optional[str]
    db: Settings


def _parse_database_url(url: str) -> tuple[str, int, str, str, str]:
    parsed = urlparse(url)
    if not parsed.scheme.startswith("postgres") or not parsed.hostname:
        raise RuntimeError("DATABASE_URL must be a valid PostgreSQL connection URL.")
    dbname = parsed.path.lstrip("/")
    if not dbname:
        raise RuntimeError("DATABASE_URL is missing a database name.")
    return (
        parsed.hostname,
        int(parsed.port or 5432),
        dbname,
        unquote(parsed.username or "opsense_app"),
        unquote(parsed.password or ""),
    )


def load_settings() -> Settings:
    load_dotenv(ENV_PATH)

    needed = ("POSTGRES_DB", "OPSENSE_APP_PASSWORD", "OPSENSE_ORG_ID")
    missing = [name for name in needed if not os.getenv(name)]
    if missing:
        raise RuntimeError(
            "Missing environment variables: " + ", ".join(missing)
            + f". Add them to {ENV_PATH}"
        )

    org_id = os.environ["OPSENSE_ORG_ID"]
    try:
        uuid.UUID(org_id)
    except ValueError:
        raise RuntimeError("OPSENSE_ORG_ID is not a valid UUID.") from None

    return Settings(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.environ["POSTGRES_DB"],
        user=os.getenv("OPSENSE_APP_USER", "opsense_app"),
        password=os.environ["OPSENSE_APP_PASSWORD"],
        org_id=org_id,
    )


def load_server_settings(*, load_env_file: bool = True) -> ServerSettings:
    """Load HTTP retrieval server + PostgreSQL settings (supporting DATABASE_URL fallback)."""
    if load_env_file:
        load_dotenv(ENV_PATH)
        if not os.getenv("POSTGRES_DB") and not os.getenv("DATABASE_URL") and _BACKEND_ENV_PATH.is_file():
            load_dotenv(_BACKEND_ENV_PATH, override=False)

    org_id = (os.getenv("OPSENSE_ORG_ID") or "").strip()
    if org_id:
        try:
            org_id = str(uuid.UUID(org_id))
        except ValueError:
            raise RuntimeError("OPSENSE_ORG_ID is not a valid UUID.") from None

    db_url = (os.getenv("DATABASE_URL") or "").strip()
    if db_url and (not os.getenv("POSTGRES_DB") or not os.getenv("OPSENSE_APP_PASSWORD")):
        host, port, dbname, user, password = _parse_database_url(db_url)
    else:
        needed = ("POSTGRES_DB", "OPSENSE_APP_PASSWORD")
        missing = [name for name in needed if not os.getenv(name)]
        if missing:
            raise RuntimeError(
                "Missing database configuration: set DATABASE_URL or " + ", ".join(missing)
            )
        host = os.getenv("DB_HOST", "127.0.0.1")
        port = int(os.getenv("DB_PORT", "5432"))
        dbname = os.environ["POSTGRES_DB"]
        user = os.getenv("OPSENSE_APP_USER", "opsense_app")
        password = os.environ["OPSENSE_APP_PASSWORD"]

    host_bind = (os.getenv("RETRIEVAL_HOST") or "127.0.0.1").strip()
    port_num = int(os.getenv("RETRIEVAL_PORT") or "8001")
    token = (os.getenv("RETRIEVAL_INTERNAL_TOKEN") or "").strip() or None

    return ServerSettings(
        host=host_bind,
        port=port_num,
        internal_token=token,
        db=Settings(
            host=host,
            port=port,
            dbname=dbname,
            user=user,
            password=password,
            org_id=org_id,
        ),
    )
