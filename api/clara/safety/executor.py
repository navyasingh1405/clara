"""Read-only query execution (SPEC §10, layers three to five).

The pool here connects as `clara_readonly`, which is a different role from the
one the application uses for its own metadata. That separation is the point: a
bug in this file cannot escalate into a write, because the role it authenticates
as has no write grants to escalate to.

On top of that: a statement timeout, a row cap, and an EXPLAIN cost gate that
refuses an expensive query with a useful message instead of hanging for fifteen
seconds and then timing out.
"""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from clara.config import settings
from clara.localdb import readonly_url


class QueryExecutionError(Exception):
    """Execution failed for a reason the repair loop may be able to act on."""

    def __init__(self, message: str, kind: str = "error") -> None:
        self.kind = kind
        super().__init__(message)


class QueryTooExpensive(QueryExecutionError):
    def __init__(self, cost: float, ceiling: float) -> None:
        self.cost = cost
        self.ceiling = ceiling
        super().__init__(
            f"The planner estimates this query at cost {cost:,.0f}, above the "
            f"{ceiling:,.0f} ceiling. Narrow the date range or add a filter.",
            kind="too_expensive",
        )


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    duration_ms: float
    estimated_cost: float | None = None
    truncated: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return self.row_count == 0


def _to_jsonable(value: Any) -> Any:
    """Postgres types the JSON encoder does not know about.

    Decimals become floats only at this boundary — the database does the
    arithmetic in exact numerics, so no money is rounded on the way in.
    """
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, memoryview | bytes):
        return None
    return value


class ReadOnlyExecutor:
    """Owns the read-only pool. One instance per process."""

    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None
        # The loop the pool was built on. asyncpg pools are bound to one loop,
        # so a pool carried into a different loop fails in a way that names the
        # symptom and not the cause. Remembering it lets us rebuild instead.
        self._loop: asyncio.AbstractEventLoop | None = None

    async def connect(self) -> None:
        if self._pool is not None:
            return
        dsn = readonly_url().replace("postgresql+asyncpg://", "postgresql://")
        self._loop = asyncio.get_running_loop()
        self._pool = await asyncpg.create_pool(
            dsn,
            min_size=1,
            max_size=5,
            command_timeout=settings.clara_statement_timeout_ms / 1000 + 5,
            server_settings={
                # Belt and braces: the role carries these too, but a session
                # that somehow arrives without them still cannot run long or write.
                "statement_timeout": str(settings.clara_statement_timeout_ms),
                "idle_in_transaction_session_timeout": str(settings.clara_statement_timeout_ms),
                "default_transaction_read_only": "on",
                "application_name": "clara_readonly",
            },
        )

    async def close(self) -> None:
        """Drop the pool, whether or not it closes cleanly.

        A pool created on a now-dead event loop raises when closed. If that
        exception escaped, `_pool` would keep pointing at the stale pool and
        every later call would fail with "attached to a different loop" — an
        error that says nothing about the actual cause.
        """
        pool, self._pool, self._loop = self._pool, None, None
        if pool is not None:
            with suppress(Exception):
                await pool.close()

    async def _ensure_pool(self) -> asyncpg.Pool:
        # Self-heal if we have crossed event loops (tests, or a restarted host).
        if self._pool is not None and self._loop is not asyncio.get_running_loop():
            await self.close()

        if self._pool is None:
            try:
                await self.connect()
            except (OSError, asyncpg.PostgresError) as exc:
                # The most common local failure by a wide margin. Say what to do
                # about it rather than surfacing a socket error.
                raise QueryExecutionError(
                    "Could not reach the database. Start it with "
                    "`docker compose up -d && make seed`, or without Docker: "
                    f"`make seed-local`. ({type(exc).__name__})",
                    kind="no_database",
                ) from None
        assert self._pool is not None
        return self._pool

    async def estimate_cost(self, sql: str) -> float:
        """Ask the planner what this will cost before paying for it."""
        pool = await self._ensure_pool()
        try:
            async with pool.acquire() as connection:
                plan = await connection.fetchval(f"EXPLAIN (FORMAT JSON) {sql}")
        except asyncpg.PostgresError as exc:
            raise QueryExecutionError(str(exc), kind="invalid_sql") from None

        parsed = json.loads(plan) if isinstance(plan, str) else plan
        return float(parsed[0]["Plan"]["Total Cost"])

    async def execute(self, sql: str, enforce_cost_gate: bool = True) -> QueryResult:
        cost: float | None = None
        if enforce_cost_gate:
            cost = await self.estimate_cost(sql)
            if cost > settings.clara_max_explain_cost:
                raise QueryTooExpensive(cost, settings.clara_max_explain_cost)

        started = time.perf_counter()
        pool = await self._ensure_pool()
        try:
            async with pool.acquire() as connection:
                records = await connection.fetch(sql)
        except asyncpg.QueryCanceledError:
            raise QueryExecutionError(
                f"The query ran longer than {settings.clara_statement_timeout_ms / 1000:.0f}s "
                "and was cancelled. Narrow the date range or add a filter.",
                kind="timeout",
            ) from None
        except asyncpg.InsufficientPrivilegeError as exc:
            # This is layer one speaking. It should be unreachable — the AST
            # validator refuses writes long before here — so if it fires, the
            # application-layer check has a gap worth knowing about.
            raise QueryExecutionError(
                f"The database refused this query for the read-only role: {exc}",
                kind="permission_denied",
            ) from None
        except asyncpg.PostgresError as exc:
            raise QueryExecutionError(str(exc), kind="invalid_sql") from None

        duration_ms = (time.perf_counter() - started) * 1000
        columns = list(records[0].keys()) if records else []
        rows = [{k: _to_jsonable(v) for k, v in record.items()} for record in records]

        truncated = len(rows) >= settings.clara_row_limit
        notes: list[str] = []
        if truncated:
            notes.append(
                f"Result hit the {settings.clara_row_limit:,} row cap and may be incomplete."
            )

        return QueryResult(
            columns=columns,
            rows=rows[: settings.clara_row_limit],
            row_count=len(rows[: settings.clara_row_limit]),
            duration_ms=duration_ms,
            estimated_cost=cost,
            truncated=truncated,
            notes=notes,
        )

    async def data_freshness(self) -> date | None:
        """The most recent order date in the data.

        Relative windows anchor here rather than to today: this dataset ends in
        the past, and "the last 30 days" measured from today would silently
        return nothing. Anchoring to the data — and telling the user what it is
        anchored to — is honest; an empty chart is not.
        """
        try:
            pool = await self._ensure_pool()
            async with pool.acquire() as connection:
                value = await connection.fetchval(
                    "SELECT MAX(created_at AT TIME ZONE 'America/New_York')::date FROM orders"
                )
        except (asyncpg.PostgresError, QueryExecutionError):
            return None
        return value if isinstance(value, date) else None


executor = ReadOnlyExecutor()
