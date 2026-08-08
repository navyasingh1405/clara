"""Clara's own metadata store: accounts, sessions, workspaces, data sources.

Kept deliberately separate from the analytics data:

* A **different schema** (`clara_app`), so a question about revenue can never
  reach a password hash — the AST validator only allows the analytics schema,
  so these tables are unreachable from a generated query by construction.
* A **different connection pool**, running as the owner rather than
  `clara_readonly`. The read-only role has no grants here at all.

That separation is why "the model writes a query" and "the app stores
credentials" never meet.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress

import asyncpg

from clara.localdb import owner_url

APP_SCHEMA = "clara_app"

SCHEMA_SQL = f"""
CREATE SCHEMA IF NOT EXISTS {APP_SCHEMA};

CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.workspaces (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    slug        TEXT NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.users (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    full_name     TEXT NOT NULL DEFAULT '',
    -- Argon2id. The plaintext password is never stored, never logged, and
    -- never leaves the request that carried it.
    password_hash TEXT NOT NULL,
    workspace_id  BIGINT NOT NULL REFERENCES {APP_SCHEMA}.workspaces(id),
    role          TEXT NOT NULL DEFAULT 'analyst',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at  TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.sessions (
    -- The SHA-256 of the cookie value, not the value itself: a leaked database
    -- dump does not hand out live sessions.
    token_hash  TEXT PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES {APP_SCHEMA}.users(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    user_agent  TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON {APP_SCHEMA}.sessions (user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON {APP_SCHEMA}.sessions (expires_at);

CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.data_sources (
    id            BIGSERIAL PRIMARY KEY,
    workspace_id  BIGINT NOT NULL REFERENCES {APP_SCHEMA}.workspaces(id),
    display_name  TEXT NOT NULL,
    table_name    TEXT NOT NULL,
    row_count     BIGINT NOT NULL DEFAULT 0,
    columns       JSONB NOT NULL DEFAULT '[]'::jsonb,
    status        TEXT NOT NULL DEFAULT 'ready',
    uploaded_by   BIGINT REFERENCES {APP_SCHEMA}.users(id),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, table_name)
);
"""


class AppDatabase:
    """Owner-privilege pool for Clara's own tables."""

    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def pool(self) -> asyncpg.Pool:
        if self._pool is not None and self._loop is not asyncio.get_running_loop():
            await self.close()
        if self._pool is None:
            dsn = owner_url().replace("postgresql+asyncpg://", "postgresql://")
            self._pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)
            self._loop = asyncio.get_running_loop()
        assert self._pool is not None
        return self._pool

    async def close(self) -> None:
        pool, self._pool, self._loop = self._pool, None, None
        if pool is not None:
            with suppress(Exception):
                await pool.close()

    async def migrate(self) -> None:
        """Idempotent. Runs at boot so a fresh clone needs no migration step."""
        pool = await self.pool()
        async with pool.acquire() as connection:
            await connection.execute(SCHEMA_SQL)
            # The analytics role must never be able to read this schema.
            with suppress(asyncpg.PostgresError):
                await connection.execute(f"REVOKE ALL ON SCHEMA {APP_SCHEMA} FROM clara_readonly")
                await connection.execute(
                    f"REVOKE ALL ON ALL TABLES IN SCHEMA {APP_SCHEMA} FROM clara_readonly"
                )

    async def fetch(self, sql: str, *args: object) -> list[asyncpg.Record]:
        pool = await self.pool()
        async with pool.acquire() as connection:
            return await connection.fetch(sql, *args)

    async def fetchrow(self, sql: str, *args: object) -> asyncpg.Record | None:
        pool = await self.pool()
        async with pool.acquire() as connection:
            return await connection.fetchrow(sql, *args)

    async def fetchval(self, sql: str, *args: object) -> object:
        pool = await self.pool()
        async with pool.acquire() as connection:
            return await connection.fetchval(sql, *args)

    async def execute(self, sql: str, *args: object) -> str:
        pool = await self.pool()
        async with pool.acquire() as connection:
            return await connection.execute(sql, *args)


app_db = AppDatabase()
