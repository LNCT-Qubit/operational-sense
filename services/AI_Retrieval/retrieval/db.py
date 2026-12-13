"""Database connections. Everything runs as the app role, so row-level security applies."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Optional
import uuid

try:
    import psycopg
except ImportError:  # pragma: no cover - lets offline unit tests run without psycopg installed
    psycopg = None  # type: ignore[assignment]

from .config import Settings


def connect(settings: Settings) -> Any:
    """Plain connection with NO tenant set (row-level security will hide tenant rows)."""
    if psycopg is None:
        raise RuntimeError(
            "The 'psycopg' package is not installed. Run: pip install -r requirements.txt"
        )
    try:
        return psycopg.connect(
            host=settings.host,
            port=settings.port,
            dbname=settings.dbname,
            user=settings.user,
            password=settings.password,
            connect_timeout=5,
        )
    except psycopg.OperationalError as exc:
        first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else "unknown error"
        raise RuntimeError(
            f"Could not connect to PostgreSQL at {settings.host}:{settings.port}/{settings.dbname} "
            f"as '{settings.user}'. Is the Docker container running and are the .env values right? "
            f"Detail: {first_line}"
        ) from None


@contextmanager
def tenant_connection(settings: Settings, org_id: Optional[str] = None):
    """One transaction with app.current_org_id set. Commits on success, rolls back on error."""
    target_org = org_id if org_id is not None else settings.org_id
    if not target_org:
        raise ValueError("A valid organization_id UUID is required for tenant_connection.")
    try:
        validated_org = str(uuid.UUID(str(target_org)))
    except ValueError:
        raise ValueError(f"Invalid organization_id UUID: {target_org!r}") from None

    conn = connect(settings)
    try:
        with conn.transaction():
            # third argument true = the setting lasts only for this transaction
            conn.execute(
                "SELECT set_config('app.current_org_id', %s, true)", (validated_org,)
            )
            yield conn
    finally:
        conn.close()
