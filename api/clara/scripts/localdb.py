"""Start a local Postgres without Docker, and point .env at it.

    uv run --extra localdb python -m clara.scripts.localdb

Docker is the documented path and stays the default. This exists because a
showcase that cannot be run is not a showcase: Docker Desktop's engine fails to
start on plenty of Windows machines, and "install Docker properly first" is a
bad first impression for someone who just wanted to see the thing work.

`pgserver` ships real PostgreSQL binaries, so this is not a stand-in — it is the
same server, the same SQL, the same read-only role, and the same guarantees. The
only thing it does not provide is the pgvector extension, which Clara does not
use: retrieval runs in-process over ~25 semantic-layer documents.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import sys
from pathlib import Path

import asyncpg

from clara.config import REPO_ROOT, SEED_DIR

DATA_DIR = REPO_ROOT / "api" / ".pgdata"
ENV_FILE = REPO_ROOT / ".env"


def ensure_timezone_data() -> str | None:
    """Give the embedded server the IANA timezone database.

    The Windows pgserver build ships `timezonesets` (abbreviations) but not the
    compiled zone files, so `AT TIME ZONE 'America/New_York'` fails — which
    would silently disable the timezone trap and, worse, break every metric,
    since every time dimension converts before truncating.

    Python's `tzdata` package carries the same TZif binaries Postgres expects,
    so copying its tree across fixes it exactly.
    """
    import importlib.util

    import pgserver

    destination = Path(pgserver.__file__).parent / "pginstall" / "share" / "postgresql" / "timezone"
    if destination.exists():
        return None

    spec = importlib.util.find_spec("tzdata")
    if spec is None or spec.origin is None:
        return "tzdata is not installed; named timezones will not work"

    source = Path(spec.origin).parent / "zoneinfo"
    if not source.exists():
        return "tzdata has no zoneinfo tree; named timezones will not work"

    shutil.copytree(source, destination)
    return f"installed IANA timezone data into {destination.name}/"


def start_server() -> str:
    try:
        import pgserver
    except ImportError:
        print(
            "The embedded-Postgres extra is not installed.\n"
            "  uv sync --extra localdb\n"
            "Or use the documented path: docker compose up -d",
            file=sys.stderr,
        )
        raise SystemExit(1) from None

    note = ensure_timezone_data()
    if note:
        print(f"  {note}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(str(DATA_DIR))
    return str(server.get_uri())


async def provision(admin_dsn: str) -> tuple[str, str]:
    """Create the clara database and the read-only role.

    The role is the same one `seed/00-init.sql` creates under Docker, with the
    same grants and the same server-enforced limits — safety layer one holds
    identically on this path.
    """
    connection = await asyncpg.connect(admin_dsn)
    try:
        exists = await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = 'clara'")
        if not exists:
            await connection.execute("CREATE DATABASE clara")
    finally:
        await connection.close()

    base = admin_dsn.rsplit("/", 1)[0]
    clara_dsn = f"{base}/clara"

    connection = await asyncpg.connect(clara_dsn)
    try:
        await connection.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'clara_readonly') THEN
                    CREATE ROLE clara_readonly LOGIN PASSWORD 'clara_readonly';
                END IF;
            END
            $$;
            """
        )
        await connection.execute("GRANT CONNECT ON DATABASE clara TO clara_readonly")
        await connection.execute("GRANT USAGE ON SCHEMA public TO clara_readonly")
        await connection.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO clara_readonly")
        await connection.execute(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO clara_readonly"
        )
        await connection.execute("REVOKE CREATE ON SCHEMA public FROM clara_readonly")
        await connection.execute("ALTER ROLE clara_readonly SET statement_timeout = '15s'")
        await connection.execute("ALTER ROLE clara_readonly SET default_transaction_read_only = on")
    finally:
        await connection.close()

    host_port = base.split("@", 1)[-1]
    return (
        f"postgresql+asyncpg://postgres:@{host_port}/clara",
        f"postgresql+asyncpg://clara_readonly:clara_readonly@{host_port}/clara",
    )


def enable_in_env() -> None:
    """Turn on CLARA_LOCAL_DB in .env.

    Deliberately NOT writing the connection URL: pgserver binds an ephemeral
    port and only stays up while a process holds a reference, so any URL written
    here would be stale by the next command. The flag tells each process to
    resolve — and hold — the server itself.
    """
    if not ENV_FILE.exists():
        ENV_FILE.write_text(
            (REPO_ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8"
        )

    text = ENV_FILE.read_text(encoding="utf-8")
    if re.search(r"^CLARA_LOCAL_DB=", text, flags=re.MULTILINE):
        text = re.sub(r"^CLARA_LOCAL_DB=.*$", "CLARA_LOCAL_DB=true", text, flags=re.MULTILINE)
    else:
        text = text.replace(
            "CLARA_SCHEMA=public",
            "CLARA_SCHEMA=public\n\n# Embedded PostgreSQL, no Docker required.\nCLARA_LOCAL_DB=true",
        )
    ENV_FILE.write_text(text, encoding="utf-8")


async def main() -> int:
    print("Provisioning an embedded PostgreSQL (no Docker required)...")
    admin_dsn = start_server()
    await provision(admin_dsn)
    enable_in_env()

    print(f"  data directory : {DATA_DIR}")
    print("  database       : clara")
    print("  read-only role : clara_readonly (SELECT only, 15s statement timeout)")
    print(f"\nSet CLARA_LOCAL_DB=true in {ENV_FILE.name}. Next:\n  make seed-local")
    print(f"\n(The schema lives in {SEED_DIR / 'schema.sql'} either way.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
