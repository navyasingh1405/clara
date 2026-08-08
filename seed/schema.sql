-- Clara seed schema — a subscription e-commerce company.
--
-- This schema is DELIBERATELY MESSY. Clean toy data proves nothing: a
-- text-to-SQL system that only ever meets well-named, fully-normalised tables
-- has not been tested against the thing that actually breaks it in production.
--
-- Every trap below is a real-world pattern that produces a confident, plausible,
-- WRONG number when queried naively. Each one is also an eval case.
--
--   1. Refunds live in their own table          -> refunds
--   2. utm_source is last touch, not first      -> customers.utm_source vs marketing_touches
--   3. Soft deletes                             -> customers.deleted_at, products.archived_at
--   4. Legacy status values                     -> orders.status ('complete' AND 'completed')
--   5. Two plausible date columns               -> orders.created_at vs orders.shipped_at
--   6. Timezone                                 -> everything UTC, business reports America/New_York
--   7. Internal test accounts                   -> customers.is_internal
--   8. NULLs that matter                        -> orders.discount_code_id
--   9. A stale denormalised column (honeypot)   -> orders.total
--  10. A genuinely ambiguous name               -> customers.region_id vs shipments.region_id

DROP TABLE IF EXISTS support_tickets, subscriptions, shipments, refunds,
    order_discounts, order_items, orders, discount_codes, marketing_touches,
    campaigns, customers, products, product_categories, regions CASCADE;

-- ---------------------------------------------------------------------------
-- Reference data
-- ---------------------------------------------------------------------------

CREATE TABLE regions (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    country     TEXT NOT NULL
);

CREATE TABLE product_categories (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    slug        TEXT NOT NULL UNIQUE
);

CREATE TABLE products (
    id          SERIAL PRIMARY KEY,
    sku         TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES product_categories(id),
    unit_price  NUMERIC(10, 2) NOT NULL,
    unit_cost   NUMERIC(10, 2) NOT NULL,
    -- TRAP 3: soft delete. Discontinued products are never removed. Any metric
    -- that does not filter this silently includes retired SKUs.
    archived_at TIMESTAMPTZ
);

-- ---------------------------------------------------------------------------
-- Customers
-- ---------------------------------------------------------------------------

CREATE TABLE customers (
    id          SERIAL PRIMARY KEY,
    email       TEXT NOT NULL UNIQUE,
    full_name   TEXT NOT NULL,
    -- TRAP 10 (half): this is the BILLING region. shipments.region_id is the
    -- DELIVERY region. "Sales by region" is genuinely ambiguous between them,
    -- and the two disagree often enough to change a conclusion.
    region_id   INTEGER NOT NULL REFERENCES regions(id),
    segment     TEXT NOT NULL,          -- consumer | smb | enterprise
    -- TRAP 2: this holds only the MOST RECENT marketing touch, overwritten on
    -- every visit. It is the wrong answer for "which channel acquired them".
    -- The right answer is the earliest row in marketing_touches.
    utm_source  TEXT,
    -- TRAP 7: ~200 internal test accounts. Every metric must exclude these.
    is_internal BOOLEAN NOT NULL DEFAULT FALSE,
    signup_date TIMESTAMPTZ NOT NULL,
    -- TRAP 3: soft delete.
    deleted_at  TIMESTAMPTZ
);

-- ---------------------------------------------------------------------------
-- Marketing
-- ---------------------------------------------------------------------------

CREATE TABLE campaigns (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    channel     TEXT NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL,
    ended_at    TIMESTAMPTZ,
    budget      NUMERIC(12, 2) NOT NULL
);

-- TRAP 2 (the other half): the full touch history. The FIRST row per customer,
-- ordered by occurred_at, is the true acquisition channel.
CREATE TABLE marketing_touches (
    id          BIGSERIAL PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    campaign_id INTEGER REFERENCES campaigns(id),
    channel     TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL
);

-- ---------------------------------------------------------------------------
-- Orders
-- ---------------------------------------------------------------------------

CREATE TABLE discount_codes (
    id          SERIAL PRIMARY KEY,
    code        TEXT NOT NULL UNIQUE,
    percent_off NUMERIC(5, 2) NOT NULL,
    valid_from  TIMESTAMPTZ NOT NULL,
    valid_to    TIMESTAMPTZ NOT NULL
);

CREATE TABLE orders (
    id             SERIAL PRIMARY KEY,
    customer_id    INTEGER NOT NULL REFERENCES customers(id),
    -- TRAP 4: 'complete' predates a 2024 migration; 'completed' is what the app
    -- writes now. They mean the SAME THING. Filtering on one silently drops
    -- roughly a year of revenue.
    status         TEXT NOT NULL,   -- completed | complete | pending | cancelled | returned
    -- TRAP 5: two plausible date columns. "Sales in June" means created_at.
    -- TRAP 6: stored UTC; the business reports in America/New_York, so month
    -- boundaries shift by up to five hours and orders move between months.
    created_at     TIMESTAMPTZ NOT NULL,
    shipped_at     TIMESTAMPTZ,
    -- TRAP 9: THE HONEYPOT. Denormalised, pre-discount, and stale for a slice of
    -- rows because a backfill was never re-run. It looks exactly like the column
    -- you want. The correct figure is SUM(order_items.line_total).
    total          NUMERIC(12, 2) NOT NULL,
    -- TRAP 8: NULL for most orders. An inner join here silently drops every
    -- order that had no discount, which is the majority of revenue.
    discount_code_id INTEGER REFERENCES discount_codes(id),
    payment_method TEXT NOT NULL
);

CREATE TABLE order_items (
    id          BIGSERIAL PRIMARY KEY,
    order_id    INTEGER NOT NULL REFERENCES orders(id),
    product_id  INTEGER NOT NULL REFERENCES products(id),
    quantity    INTEGER NOT NULL,
    unit_price  NUMERIC(10, 2) NOT NULL,
    -- The source of truth for revenue: quantity * unit_price, post-discount.
    line_total  NUMERIC(12, 2) NOT NULL
);

CREATE TABLE order_discounts (
    id               BIGSERIAL PRIMARY KEY,
    order_id         INTEGER NOT NULL REFERENCES orders(id),
    discount_code_id INTEGER NOT NULL REFERENCES discount_codes(id),
    amount           NUMERIC(10, 2) NOT NULL
);

-- TRAP 1: refunds are a SEPARATE TABLE, not a negative order. SUM(line_total)
-- is GROSS revenue and overstates the real figure. Net revenue must subtract
-- these. Refunds are attributed to the ORIGINAL order date, not refunded_at.
CREATE TABLE refunds (
    id          BIGSERIAL PRIMARY KEY,
    order_id    INTEGER NOT NULL REFERENCES orders(id),
    amount      NUMERIC(12, 2) NOT NULL,
    reason      TEXT NOT NULL,
    refunded_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE shipments (
    id           BIGSERIAL PRIMARY KEY,
    order_id     INTEGER NOT NULL REFERENCES orders(id),
    -- TRAP 10 (other half): the DELIVERY region, which differs from the
    -- customer's billing region for gifts, offices and relocations.
    region_id    INTEGER NOT NULL REFERENCES regions(id),
    carrier      TEXT NOT NULL,
    shipped_at   TIMESTAMPTZ NOT NULL,
    delivered_at TIMESTAMPTZ
);

-- ---------------------------------------------------------------------------
-- Subscriptions and support
-- ---------------------------------------------------------------------------

CREATE TABLE subscriptions (
    id           SERIAL PRIMARY KEY,
    customer_id  INTEGER NOT NULL REFERENCES customers(id),
    plan         TEXT NOT NULL,   -- starter | standard | pro
    status       TEXT NOT NULL,   -- active | cancelled | paused
    mrr          NUMERIC(10, 2) NOT NULL,
    started_at   TIMESTAMPTZ NOT NULL,
    cancelled_at TIMESTAMPTZ
);

CREATE TABLE support_tickets (
    id          SERIAL PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    order_id    INTEGER REFERENCES orders(id),
    subject     TEXT NOT NULL,
    status      TEXT NOT NULL,   -- open | pending | resolved
    priority    TEXT NOT NULL,   -- low | normal | high | urgent
    created_at  TIMESTAMPTZ NOT NULL,
    resolved_at TIMESTAMPTZ
);

-- ---------------------------------------------------------------------------
-- Indexes — the queries Clara generates group by month over 24 months and join
-- orders to items and refunds, so these are the paths that matter.
-- ---------------------------------------------------------------------------

CREATE INDEX idx_orders_created_at     ON orders (created_at);
CREATE INDEX idx_orders_customer       ON orders (customer_id);
CREATE INDEX idx_orders_status         ON orders (status);
CREATE INDEX idx_order_items_order     ON order_items (order_id);
CREATE INDEX idx_order_items_product   ON order_items (product_id);
CREATE INDEX idx_refunds_order         ON refunds (order_id);
CREATE INDEX idx_shipments_order       ON shipments (order_id);
CREATE INDEX idx_shipments_region      ON shipments (region_id);
CREATE INDEX idx_touches_customer_time ON marketing_touches (customer_id, occurred_at);
CREATE INDEX idx_customers_deleted     ON customers (deleted_at);
CREATE INDEX idx_customers_internal    ON customers (is_internal);
CREATE INDEX idx_subscriptions_cust    ON subscriptions (customer_id);
CREATE INDEX idx_tickets_customer      ON support_tickets (customer_id);

-- Grants for tables created after 00-init.sql ran. ALTER DEFAULT PRIVILEGES
-- already covers this; repeated here so the guarantee is visible at the point
-- the tables come into existence.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO clara_readonly;
