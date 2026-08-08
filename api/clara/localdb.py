"""Resolve database URLs, including the no-Docker embedded server.

`pgserver` starts a real PostgreSQL bound to an ephemeral port and keeps it
alive only while some process holds a reference. That means the port is not
stable across runs, so it cannot be written into `.env` — every process that
needs the database has to ask for it and hold on to the handle.

Hence this module: one cached resolution per process, and a module-level
reference that keeps the server up for the life of the API or the seed script.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from clara.config import REPO_ROOT, settings

DATA_DIR = REPO_ROOT / "api" / ".pgdata"

# Module-level so the server outlives the call that started it.
_server: Any | None = None


class LocalDatabaseUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _embedded_dsns() -> tuple[str, str]:
    global _server
    try:
        import pgserver
    except ImportError:
        raise LocalDatabaseUnavailable(
            "CLARA_LOCAL_DB is on but the embedded-Postgres extra is not installed.\n"
            "  uv sync --extra localdb\n"
            "Or turn it off and use Docker: CLARA_LOCAL_DB=false, docker compose up -d"
        ) from None

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _server = pgserver.get_server(str(DATA_DIR))
    admin = str(_server.get_uri())
    base = admin.rsplit("/", 1)[0]
    host_port = base.split("@", 1)[-1]
    return (
        f"postgresql+asyncpg://postgres:@{host_port}/clara",
        f"postgresql+asyncpg://clara_readonly:clara_readonly@{host_port}/clara",
    )


def owner_url() -> str:
    """Full-privilege URL. Migrations and seeding only."""
    return _embedded_dsns()[0] if settings.clara_local_db else settings.database_url


def readonly_url() -> str:
    """The URL every user-facing query runs through, on either path."""
    return _embedded_dsns()[1] if settings.clara_local_db else settings.readonly_database_url


def admin_url() -> str:
    """Server-level URL, for creating the clara database itself."""
    if not settings.clara_local_db:
        return settings.database_url
    owner = _embedded_dsns()[0]
    return owner.rsplit("/", 1)[0] + "/postgres"
