"""Deterministic seed-data generator for Clara.

Run via `make seed` (which calls `clara.scripts.seed`), or directly:

    uv run python -m clara.scripts.seed

Everything here is driven by a FIXED RNG SEED, so the same database comes out
every time. That matters more than it sounds: the eval suite asserts on exact
numbers, and a gold answer that drifts between runs is worthless.

The data is deliberately messy — see seed/schema.sql for the ten traps and why
each one exists. This module's job is to make those traps *statistically real*
rather than decorative: enough legacy-status orders that filtering on the wrong
one visibly moves the number, enough billing/delivery region disagreement that
"sales by region" genuinely has two defensible answers, and so on.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from faker import Faker

# --------------------------------------------------------------------------
# Fixed parameters. Change these and every downstream gold answer changes.
# --------------------------------------------------------------------------

SEED = 20260726

# 24 months of history. A fixed end date, not `today`, so the dataset is
# reproducible and the eval gold answers stay valid.
DATA_START = datetime(2024, 8, 1, tzinfo=UTC)
DATA_END = datetime(2026, 7, 26, tzinfo=UTC)

# TRAP 4: orders created before this date carry the legacy status 'complete'.
# Everything after carries 'completed'. Both mean the same thing.
STATUS_MIGRATION_DATE = datetime(2025, 3, 1, tzinfo=UTC)

N_CUSTOMERS = 8_000
N_INTERNAL = 200          # TRAP 7
N_ORDERS = 40_000
N_PRODUCTS = 240
N_CAMPAIGNS = 24

# The genuine anomaly: a payment processor outage. Revenue collapses for three
# days and recovers. The anomaly-explanation feature needs something real to find.
OUTAGE_START = datetime(2026, 2, 10, tzinfo=UTC)
OUTAGE_DAYS = 3

BLACK_FRIDAYS = [datetime(2024, 11, 29, tzinfo=UTC), datetime(2025, 11, 28, tzinfo=UTC)]

CHANNELS = [
    "paid_search",
    "organic_search",
    "paid_social",
    "email",
    "referral",
    "direct",
    "affiliate",
]
SEGMENTS = ["consumer", "smb", "enterprise"]
PAYMENT_METHODS = ["card", "paypal", "apple_pay", "invoice"]
CARRIERS = ["ups", "fedex", "usps", "dhl"]
CATEGORIES = [
    ("Coffee", "coffee"),
    ("Tea", "tea"),
    ("Brewing Equipment", "brewing-equipment"),
    ("Accessories", "accessories"),
    ("Gift Sets", "gift-sets"),
    ("Subscriptions", "subscriptions"),
]
REGIONS = [
    ("Northeast", "US"),
    ("Southeast", "US"),
    ("Midwest", "US"),
    ("Southwest", "US"),
    ("West", "US"),
    ("Canada East", "CA"),
    ("Canada West", "CA"),
    ("United Kingdom", "GB"),
]


@dataclass
class Dataset:
    """Every table, as lists of tuples ready for a bulk COPY."""

    regions: list[tuple]
    product_categories: list[tuple]
    products: list[tuple]
    customers: list[tuple]
    campaigns: list[tuple]
    marketing_touches: list[tuple]
    discount_codes: list[tuple]
    orders: list[tuple]
    order_items: list[tuple]
    order_discounts: list[tuple]
    refunds: list[tuple]
    shipments: list[tuple]
    subscriptions: list[tuple]
    support_tickets: list[tuple]


def _money(value: float) -> Decimal:
    return Decimal(f"{value:.2f}")


def _day_weights(days: list[datetime]) -> list[float]:
    """Shape the order-date distribution: growth, seasonality, weekly rhythm,
    a Black Friday spike, and the payment outage."""
    weights: list[float] = []
    span = (DATA_END - DATA_START).days or 1

    for day in days:
        # Gentle compounding growth across the two years.
        progress = (day - DATA_START).days / span
        w = 1.0 + 0.9 * progress

        # Retail seasonality: quiet late summer, heavy November/December.
        month_factor = {
            1: 0.85, 2: 0.82, 3: 0.95, 4: 0.98, 5: 1.02, 6: 1.00,
            7: 0.92, 8: 0.88, 9: 1.05, 10: 1.15, 11: 1.45, 12: 1.55,
        }[day.month]
        w *= month_factor

        # Weekends are lighter for this business.
        if day.weekday() >= 5:
            w *= 0.72

        # Black Friday through Cyber Monday.
        for bf in BLACK_FRIDAYS:
            if 0 <= (day - bf).days <= 3:
                w *= 4.2

        # THE ANOMALY: payments were down. Not zero — card payments failed but
        # invoice orders still landed, which is what makes it look real.
        if 0 <= (day - OUTAGE_START).days < OUTAGE_DAYS:
            w *= 0.14

        weights.append(w)
    return weights


def generate() -> Dataset:  # noqa: PLR0915 — one long, linear, readable script
    rng = random.Random(SEED)
    fake = Faker()
    Faker.seed(SEED)

    # -- reference data ----------------------------------------------------
    regions = [(i + 1, name, country) for i, (name, country) in enumerate(REGIONS)]
    categories = [(i + 1, name, slug) for i, (name, slug) in enumerate(CATEGORIES)]

    products: list[tuple] = []
    for pid in range(1, N_PRODUCTS + 1):
        category_id = rng.randint(1, len(categories))
        price = round(rng.uniform(8, 240), 2)
        cost = round(price * rng.uniform(0.35, 0.62), 2)
        # TRAP 3: ~12% of the catalogue is discontinued but still present.
        archived_at = None
        if rng.random() < 0.12:
            archived_at = DATA_START + timedelta(days=rng.randint(120, 700))
        products.append(
            (
                pid,
                f"SKU-{pid:05d}",
                f"{fake.word().title()} {fake.word().title()}",
                category_id,
                _money(price),
                _money(cost),
                archived_at,
            )
        )
    active_products = [p for p in products if p[6] is None]

    # -- customers ---------------------------------------------------------
    customers: list[tuple] = []
    internal_ids = set(rng.sample(range(1, N_CUSTOMERS + 1), N_INTERNAL))
    signup_span = (DATA_END - DATA_START).days

    for cid in range(1, N_CUSTOMERS + 1):
        is_internal = cid in internal_ids
        signup = DATA_START + timedelta(
            days=rng.randint(0, signup_span), seconds=rng.randint(0, 86_399)
        )
        # TRAP 3: ~5% of customers are soft-deleted.
        deleted_at = None
        if rng.random() < 0.05:
            deleted_at = signup + timedelta(days=rng.randint(30, 400))
            if deleted_at > DATA_END:
                deleted_at = None
        customers.append(
            (
                cid,
                (f"internal+{cid}@clara-test.example" if is_internal else f"user{cid}@{fake.free_email_domain()}"),
                "Internal Test Account" if is_internal else fake.name(),
                rng.randint(1, len(regions)),          # TRAP 10: billing region
                rng.choices(SEGMENTS, weights=[0.72, 0.22, 0.06])[0],
                None,                                   # utm_source filled in below
                is_internal,
                signup,
                deleted_at,
            )
        )

    # -- campaigns and marketing touches ----------------------------------
    campaigns: list[tuple] = []
    for kid in range(1, N_CAMPAIGNS + 1):
        started = DATA_START + timedelta(days=rng.randint(0, signup_span - 30))
        campaigns.append(
            (
                kid,
                f"{fake.word().title()} {rng.choice(['Launch', 'Retarget', 'Always On', 'Seasonal'])}",
                rng.choice(CHANNELS),
                started,
                started + timedelta(days=rng.randint(14, 120)),
                _money(rng.uniform(5_000, 90_000)),
            )
        )

    # TRAP 2: a customer's FIRST touch is their true acquisition channel;
    # customers.utm_source only ever holds the LAST one. Both are queryable and
    # they disagree for most customers, so "acquired via" has a right and a
    # wrong answer that look equally reasonable.
    marketing_touches: list[tuple] = []
    touch_id = 1
    for cid in range(1, N_CUSTOMERS + 1):
        signup = customers[cid - 1][7]
        n_touches = rng.choices([1, 2, 3, 4, 5], weights=[0.24, 0.30, 0.24, 0.14, 0.08])[0]
        # First touch skews to discovery channels; later touches skew to direct
        # and email, which is exactly why last-touch attribution misleads.
        first_channel = rng.choices(
            CHANNELS, weights=[0.26, 0.22, 0.16, 0.05, 0.11, 0.10, 0.10]
        )[0]
        touches: list[tuple[str, datetime]] = [
            (first_channel, signup - timedelta(days=rng.randint(1, 45), seconds=rng.randint(0, 86_399)))
        ]
        for _ in range(n_touches - 1):
            later_channel = rng.choices(
                CHANNELS, weights=[0.12, 0.10, 0.10, 0.24, 0.06, 0.30, 0.08]
            )[0]
            touches.append(
                (later_channel, signup + timedelta(days=rng.randint(0, 300), seconds=rng.randint(0, 86_399)))
            )
        touches.sort(key=lambda t: t[1])

        for channel, occurred in touches:
            marketing_touches.append(
                (touch_id, cid, rng.randint(1, N_CAMPAIGNS) if rng.random() < 0.6 else None, channel, occurred)
            )
            touch_id += 1

        # Overwrite utm_source with the LAST touch, as the real app would.
        row = list(customers[cid - 1])
        row[5] = touches[-1][0]
        customers[cid - 1] = tuple(row)

    # -- discount codes ----------------------------------------------------
    discount_codes: list[tuple] = []
    for did in range(1, 25):
        valid_from = DATA_START + timedelta(days=rng.randint(0, signup_span - 60))
        discount_codes.append(
            (
                did,
                f"{fake.word().upper()}{rng.randint(5, 30)}",
                _money(rng.choice([5, 10, 15, 20, 25])),
                valid_from,
                valid_from + timedelta(days=rng.randint(14, 90)),
            )
        )

    # -- orders ------------------------------------------------------------
    all_days = [DATA_START + timedelta(days=i) for i in range((DATA_END - DATA_START).days + 1)]
    order_days = rng.choices(all_days, weights=_day_weights(all_days), k=N_ORDERS)
    order_days.sort()

    # Internal accounts order too — that is precisely why they must be excluded.
    orderers = list(range(1, N_CUSTOMERS + 1))

    orders: list[tuple] = []
    order_items: list[tuple] = []
    order_discounts: list[tuple] = []
    refunds: list[tuple] = []
    shipments: list[tuple] = []
    item_id = 1
    refund_id = 1
    shipment_id = 1

    for oid, day in enumerate(order_days, start=1):
        created = day + timedelta(
            hours=rng.randint(0, 23), minutes=rng.randint(0, 59), seconds=rng.randint(0, 59)
        )
        customer_id = rng.choice(orderers)

        # TRAP 4: the legacy status value on everything before the migration.
        if rng.random() < 0.06:
            status = "cancelled"
        elif rng.random() < 0.03:
            status = "returned"
        elif rng.random() < 0.04:
            status = "pending"
        else:
            status = "complete" if created < STATUS_MIGRATION_DATE else "completed"

        # TRAP 8: most orders have no discount code, so an inner join here drops
        # the majority of revenue.
        code_row = None
        if rng.random() < 0.18:
            candidates = [d for d in discount_codes if d[3] <= created <= d[4]]
            if candidates:
                code_row = rng.choice(candidates)
        discount_code_id = code_row[0] if code_row else None
        discount_pct = float(code_row[2]) if code_row else 0.0

        n_items = rng.choices([1, 2, 3, 4, 5], weights=[0.42, 0.28, 0.17, 0.09, 0.04])[0]
        pre_discount_subtotal = 0.0
        post_discount_subtotal = 0.0
        for _ in range(n_items):
            product = rng.choice(active_products if rng.random() < 0.93 else products)
            qty = rng.choices([1, 2, 3], weights=[0.74, 0.20, 0.06])[0]
            list_price = float(product[4])
            line_pre = qty * list_price
            line_post = line_pre * (1 - discount_pct / 100.0)
            pre_discount_subtotal += line_pre
            post_discount_subtotal += line_post
            order_items.append(
                (item_id, oid, product[0], qty, _money(list_price), _money(line_post))
            )
            item_id += 1

        # TRAP 9: `orders.total` is pre-discount, and for a slice of rows it is
        # additionally stale because a backfill was never re-run. It is the
        # column a naive query reaches for, and it is wrong twice over.
        stale_total = pre_discount_subtotal
        if rng.random() < 0.15:
            stale_total *= rng.uniform(0.86, 1.14)

        # TRAP 5: shipped_at is a different date from created_at, and only
        # exists for orders that actually shipped.
        shipped_at = None
        if status in {"complete", "completed"}:
            shipped_at = created + timedelta(days=rng.randint(1, 6), hours=rng.randint(0, 23))
            if shipped_at > DATA_END:
                shipped_at = None

        orders.append(
            (
                oid,
                customer_id,
                status,
                created,
                shipped_at,
                _money(stale_total),
                discount_code_id,
                rng.choice(PAYMENT_METHODS),
            )
        )

        if code_row:
            order_discounts.append(
                (
                    len(order_discounts) + 1,
                    oid,
                    code_row[0],
                    _money(pre_discount_subtotal - post_discount_subtotal),
                )
            )

        # TRAP 1: refunds land in their own table. ~7% of completed orders get
        # one, sometimes partial, and the refund date can fall in a LATER month
        # than the order — which is why the metric attributes them to the
        # original order date, and why that caveat is documented.
        if status in {"complete", "completed"} and rng.random() < 0.07:
            portion = rng.choice([1.0, 1.0, 0.5, 0.35])
            refunded_at = created + timedelta(days=rng.randint(3, 45))
            if refunded_at <= DATA_END:
                refunds.append(
                    (
                        refund_id,
                        oid,
                        _money(post_discount_subtotal * portion),
                        rng.choice(["damaged", "not_as_described", "late_delivery", "changed_mind"]),
                        refunded_at,
                    )
                )
                refund_id += 1

        # TRAP 10: the delivery region disagrees with the billing region for
        # about a fifth of shipments (gifts, offices, relocations).
        if shipped_at is not None:
            billing_region = customers[customer_id - 1][3]
            delivery_region = (
                rng.randint(1, len(regions)) if rng.random() < 0.2 else billing_region
            )
            delivered_at = shipped_at + timedelta(days=rng.randint(1, 9))
            shipments.append(
                (
                    shipment_id,
                    oid,
                    delivery_region,
                    rng.choice(CARRIERS),
                    shipped_at,
                    delivered_at if delivered_at <= DATA_END else None,
                )
            )
            shipment_id += 1

    # -- subscriptions -----------------------------------------------------
    subscriptions: list[tuple] = []
    plan_mrr = {"starter": 12.0, "standard": 29.0, "pro": 79.0}
    for sid, cid in enumerate(rng.sample(range(1, N_CUSTOMERS + 1), 3_000), start=1):
        plan = rng.choices(list(plan_mrr), weights=[0.5, 0.35, 0.15])[0]
        started = customers[cid - 1][7] + timedelta(days=rng.randint(0, 120))
        if started > DATA_END:
            started = DATA_END - timedelta(days=1)
        cancelled_at = None
        status = "active"
        roll = rng.random()
        if roll < 0.22:
            cancelled_at = started + timedelta(days=rng.randint(30, 500))
            if cancelled_at > DATA_END:
                cancelled_at = None
            else:
                status = "cancelled"
        elif roll < 0.28:
            status = "paused"
        subscriptions.append(
            (sid, cid, plan, status, _money(plan_mrr[plan]), started, cancelled_at)
        )

    # -- support tickets ---------------------------------------------------
    support_tickets: list[tuple] = []
    for tid in range(1, 5_001):
        order = rng.choice(orders) if rng.random() < 0.7 else None
        created = (
            order[3] + timedelta(days=rng.randint(0, 20))
            if order
            else DATA_START + timedelta(days=rng.randint(0, signup_span))
        )
        if created > DATA_END:
            created = DATA_END
        resolved_at = None
        status = rng.choices(["resolved", "pending", "open"], weights=[0.72, 0.18, 0.10])[0]
        if status == "resolved":
            resolved_at = created + timedelta(hours=rng.randint(2, 240))
            if resolved_at > DATA_END:
                resolved_at = None
                status = "pending"
        support_tickets.append(
            (
                tid,
                order[1] if order else rng.randint(1, N_CUSTOMERS),
                order[0] if order else None,
                fake.sentence(nb_words=6).rstrip("."),
                status,
                rng.choices(["low", "normal", "high", "urgent"], weights=[0.3, 0.45, 0.19, 0.06])[0],
                created,
                resolved_at,
            )
        )

    return Dataset(
        regions=regions,
        product_categories=categories,
        products=products,
        customers=customers,
        campaigns=campaigns,
        marketing_touches=marketing_touches,
        discount_codes=discount_codes,
        orders=orders,
        order_items=order_items,
        order_discounts=order_discounts,
        refunds=refunds,
        shipments=shipments,
        subscriptions=subscriptions,
        support_tickets=support_tickets,
    )
