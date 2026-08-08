"""Create the schema and load the deliberately messy seed data.

    uv run python -m clara.scripts.seed

Finishes by asserting that each trap is *statistically live* — not just that the
column exists, but that querying it naively produces a materially different
number than querying it correctly. A trap that does not move the number is
decoration, and would make the eval suite dishonest.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from typing import Any

import asyncpg

from clara.config import SEED_DIR
from clara.localdb import owner_url

# Column order per table, matching the tuples emitted by seed/generate.py.
# Order of the dict is the insert order, so foreign keys resolve.
TABLES: dict[str, list[str]] = {
    "regions": ["id", "name", "country"],
    "product_categories": ["id", "name", "slug"],
    "products": ["id", "sku", "name", "category_id", "unit_price", "unit_cost", "archived_at"],
    "customers": [
        "id",
        "email",
        "full_name",
        "region_id",
        "segment",
        "utm_source",
        "is_internal",
        "signup_date",
        "deleted_at",
    ],
    "campaigns": ["id", "name", "channel", "started_at", "ended_at", "budget"],
    "marketing_touches": ["id", "customer_id", "campaign_id", "channel", "occurred_at"],
    "discount_codes": ["id", "code", "percent_off", "valid_from", "valid_to"],
    "orders": [
        "id",
        "customer_id",
        "status",
        "created_at",
        "shipped_at",
        "total",
        "discount_code_id",
        "payment_method",
    ],
    "order_items": ["id", "order_id", "product_id", "quantity", "unit_price", "line_total"],
    "order_discounts": ["id", "order_id", "discount_code_id", "amount"],
    "refunds": ["id", "order_id", "amount", "reason", "refunded_at"],
    "shipments": ["id", "order_id", "region_id", "carrier", "shipped_at", "delivered_at"],
    "subscriptions": [
        "id",
        "customer_id",
        "plan",
        "status",
        "mrr",
        "started_at",
        "cancelled_at",
    ],
    "support_tickets": [
        "id",
        "customer_id",
        "order_id",
        "subject",
        "status",
        "priority",
        "created_at",
        "resolved_at",
    ],
}


def asyncpg_dsn(url: str) -> str:
    """SQLAlchemy URLs carry a driver suffix that asyncpg does not understand."""
    return url.replace("postgresql+asyncpg://", "postgresql://")


def load_generator() -> Any:
    """seed/generate.py lives outside the package so it reads as data, not app code."""
    spec = importlib.util.spec_from_file_location("clara_seed_generate", SEED_DIR / "generate.py")
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError(f"Could not load {SEED_DIR / 'generate.py'}")
    module = importlib.util.module_from_spec(spec)
    # Register before executing: the module's @dataclass resolves its string
    # annotations through sys.modules, and fails if it cannot find itself.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


async def verify(conn: asyncpg.Connection) -> list[tuple[str, str, bool]]:
    """Prove each trap is live. Returns (trap, evidence, passed)."""
    checks: list[tuple[str, str, bool]] = []

    gross = await conn.fetchval("SELECT SUM(line_total) FROM order_items")
    refunded = await conn.fetchval("SELECT SUM(amount) FROM refunds")
    pct = float(refunded) / float(gross) * 100
    checks.append(
        (
            "1. Refunds are a separate table",
            f"refunds are {pct:.1f}% of gross — ignoring them overstates revenue by ${float(refunded):,.0f}",
            pct > 1.0,
        )
    )

    disagree = await conn.fetchval(
        """
        SELECT COUNT(*) FROM customers c
        WHERE c.utm_source IS DISTINCT FROM (
            SELECT mt.channel FROM marketing_touches mt
            WHERE mt.customer_id = c.id ORDER BY mt.occurred_at ASC LIMIT 1
        )
        """
    )
    total_customers = await conn.fetchval("SELECT COUNT(*) FROM customers")
    checks.append(
        (
            "2. Last-touch attribution",
            f"{disagree:,} of {total_customers:,} customers have a first touch that differs from utm_source",
            disagree > total_customers * 0.3,
        )
    )

    soft_c = await conn.fetchval("SELECT COUNT(*) FROM customers WHERE deleted_at IS NOT NULL")
    soft_p = await conn.fetchval("SELECT COUNT(*) FROM products WHERE archived_at IS NOT NULL")
    checks.append(
        (
            "3. Soft deletes",
            f"{soft_c:,} deleted customers, {soft_p} archived products still in the tables",
            soft_c > 0 and soft_p > 0,
        )
    )

    legacy = await conn.fetchval("SELECT COUNT(*) FROM orders WHERE status = 'complete'")
    modern = await conn.fetchval("SELECT COUNT(*) FROM orders WHERE status = 'completed'")
    checks.append(
        (
            "4. Legacy status values",
            f"'complete' = {legacy:,} orders, 'completed' = {modern:,} — filtering one drops the other",
            legacy > 1000 and modern > 1000,
        )
    )

    moved = await conn.fetchval(
        """
        SELECT COUNT(*) FROM orders
        WHERE shipped_at IS NOT NULL
          AND date_trunc('month', created_at) <> date_trunc('month', shipped_at)
        """
    )
    checks.append(
        (
            "5. Two date columns",
            f"{moved:,} orders shipped in a different month than they were created",
            moved > 500,
        )
    )

    tz_shift = await conn.fetchval(
        """
        SELECT COUNT(*) FROM orders
        WHERE date_trunc('month', created_at AT TIME ZONE 'UTC')
           <> date_trunc('month', created_at AT TIME ZONE 'America/New_York')
        """
    )
    checks.append(
        (
            "6. Timezone",
            f"{tz_shift:,} orders fall in a different month under America/New_York than UTC",
            tz_shift > 0,
        )
    )

    internal = await conn.fetchval("SELECT COUNT(*) FROM customers WHERE is_internal")
    internal_rev = await conn.fetchval(
        """
        SELECT COALESCE(SUM(oi.line_total), 0) FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        JOIN customers c ON c.id = o.customer_id
        WHERE c.is_internal
        """
    )
    checks.append(
        (
            "7. Internal test accounts",
            f"{internal} internal accounts contribute ${float(internal_rev):,.0f} of fake revenue",
            internal > 0 and float(internal_rev) > 0,
        )
    )

    null_codes = await conn.fetchval("SELECT COUNT(*) FROM orders WHERE discount_code_id IS NULL")
    all_orders = await conn.fetchval("SELECT COUNT(*) FROM orders")
    checks.append(
        (
            "8. NULLs that matter",
            f"{null_codes:,} of {all_orders:,} orders have no discount code — an inner join drops them",
            null_codes > all_orders * 0.5,
        )
    )

    honeypot = await conn.fetchval(
        """
        SELECT COUNT(*) FROM orders o
        WHERE ABS(o.total - (
            SELECT COALESCE(SUM(oi.line_total), 0) FROM order_items oi WHERE oi.order_id = o.id
        )) > 0.01
        """
    )
    checks.append(
        (
            "9. Stale denormalised column",
            f"orders.total disagrees with SUM(order_items.line_total) on {honeypot:,} orders",
            honeypot > all_orders * 0.1,
        )
    )

    region_disagree = await conn.fetchval(
        """
        SELECT COUNT(*) FROM shipments s
        JOIN orders o ON o.id = s.order_id
        JOIN customers c ON c.id = o.customer_id
        WHERE s.region_id <> c.region_id
        """
    )
    checks.append(
        (
            "10. Ambiguous region",
            f"{region_disagree:,} shipments went to a different region than the customer's billing region",
            region_disagree > 1000,
        )
    )

    return checks


async def main() -> int:
    dsn = asyncpg_dsn(owner_url())
    print(f"Connecting to {dsn.rsplit('@', 1)[-1]}")

    try:
        conn = await asyncpg.connect(dsn)
    except OSError as exc:
        print(f"\nCould not reach Postgres: {exc}")
        print("Start it with:  docker compose up -d   (Docker Desktop must be running)")
        return 1

    try:
        print("Creating schema...")
        await conn.execute((SEED_DIR / "schema.sql").read_text(encoding="utf-8"))

        print("Generating data (fixed seed — this is reproducible)...")
        data = load_generator().generate()

        for table, columns in TABLES.items():
            records = getattr(data, table)
            await conn.copy_records_to_table(table, records=records, columns=columns)
            print(f"  {table:<20} {len(records):>7,} rows")

        # Explicit ids were supplied, so the sequences need to catch up or the
        # next insert collides.
        for table in TABLES:
            await conn.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {table}), 1))"
            )

        await conn.execute("ANALYZE")
        await conn.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO clara_readonly")

        print("\nVerifying the traps are live:\n")
        failures = 0
        for name, evidence, ok in await verify(conn):
            print(f"  {'PASS' if ok else 'FAIL'}  {name}")
            print(f"        {evidence}")
            if not ok:
                failures += 1

        if failures:
            print(f"\n{failures} trap(s) not statistically live — the eval set would be dishonest.")
            return 1

        print("\nAll ten traps live. Seed complete.")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
