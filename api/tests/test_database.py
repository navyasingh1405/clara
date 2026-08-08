"""Integration tests against a real Postgres with the seeded data.

Skipped automatically when the database is not running, so `make test` stays
useful without Docker. When it IS running, this is the Phase 1 gate: hand-checked
numbers, and proof that each trap changes the answer.
"""

from __future__ import annotations

import pytest

from clara.safety.executor import executor
from clara.safety.validator import validate_sql
from clara.semantic.compiler import compile_plan
from clara.semantic.models import Filter, QueryPlan, TimeRange

pytestmark = [pytest.mark.db, pytest.mark.asyncio]


@pytest.fixture(autouse=True)
async def require_database():
    """Connect per test, not per module.

    asyncpg pools bind to the event loop that created them, and pytest-asyncio
    gives each test a fresh loop. A module-scoped pool fails on the second test
    with "attached to a different loop", which says nothing about the cause.
    """
    await executor.close()
    try:
        await executor.connect()
        await executor.execute("SELECT 1 AS ok", enforce_cost_gate=False)
    except Exception as exc:
        pytest.skip(f"Postgres not available ({type(exc).__name__}); skipping DB tests")
    yield
    await executor.close()


async def scalar(sql: str) -> float:
    result = await executor.execute(sql, enforce_cost_gate=False)
    return float(next(iter(result.rows[0].values())))


class TestCompiledSqlActuallyRuns:
    """The compiler could produce beautiful SQL that Postgres rejects. It does not."""

    async def test_every_metric_executes(self, layer, as_of):
        for name in sorted(layer.metrics):
            compiled = compile_plan(QueryPlan(metrics=[name]), layer, as_of)
            result = await executor.execute(compiled.sql)
            assert result.row_count == 1, f"{name} should return one total row"

    async def test_every_metric_and_dimension_pair_executes(self, layer, as_of):
        for name in sorted(layer.metrics):
            for dimension in layer.dimensions_for([name]):
                compiled = compile_plan(
                    QueryPlan(metrics=[name], dimensions=[dimension], limit=50), layer, as_of
                )
                await executor.execute(compiled.sql)

    async def test_generated_sql_passes_its_own_validator(self, layer, as_of):
        compiled = compile_plan(
            QueryPlan(metrics=["net_revenue"], dimensions=["order_date"]), layer, as_of
        )
        assert validate_sql(compiled.sql).ok


class TestTrapsChangeTheAnswer:
    """Each trap must MOVE THE NUMBER. A trap that does not is decoration, and
    an eval suite built on it would be dishonest."""

    async def test_refunds_are_subtracted(self, layer, as_of):
        net = await scalar(compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of).sql)
        gross = await scalar(compile_plan(QueryPlan(metrics=["gross_revenue"]), layer, as_of).sql)
        assert net < gross, "net revenue must be below gross"
        assert (gross - net) / gross > 0.01, "refunds should be a material share"

    async def test_join_fanout_would_have_inflated_refunds(self, layer, as_of):
        """The naive query — joining order_items and refunds directly — multiplies
        each refund by the line-item count. Proving the gap is what makes the
        pre-aggregation worth its complexity."""
        correct = await scalar(compile_plan(QueryPlan(metrics=["refund_amount"]), layer, as_of).sql)
        naive = await scalar(
            """
            SELECT COALESCE(SUM(r.amount), 0)
            FROM orders o
            JOIN order_items oi ON oi.order_id = o.id
            JOIN refunds r ON r.order_id = o.id
            JOIN customers c ON c.id = o.customer_id
            WHERE o.status IN ('complete','completed')
              AND c.is_internal = false AND c.deleted_at IS NULL
            """
        )
        assert naive > correct * 1.5, (
            "the fanout bug should visibly inflate refunds; if it does not, the "
            "pre-aggregation is not being tested by anything"
        )

    async def test_legacy_status_matters(self) -> None:
        both = await scalar("SELECT COUNT(*) FROM orders WHERE status IN ('complete','completed')")
        modern_only = await scalar("SELECT COUNT(*) FROM orders WHERE status = 'completed'")
        assert modern_only < both * 0.9, "filtering only 'completed' should drop a lot"

    async def test_internal_accounts_are_excluded(self, layer, as_of):
        clean = await scalar(compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of).sql)
        including_internal = await scalar(
            """
            SELECT SUM(oi.line_total) - COALESCE(SUM(r.amount), 0) FROM orders o
            LEFT JOIN (SELECT order_id, SUM(line_total) line_total FROM order_items GROUP BY 1) oi
              ON oi.order_id = o.id
            LEFT JOIN (SELECT order_id, SUM(amount) amount FROM refunds GROUP BY 1) r
              ON r.order_id = o.id
            JOIN customers c ON c.id = o.customer_id
            WHERE o.status IN ('complete','completed') AND c.deleted_at IS NULL
            """
        )
        assert clean < including_internal, "test accounts should be excluded"

    async def test_the_honeypot_column_disagrees(self) -> None:
        """orders.total is the column a naive query reaches for. It is wrong."""
        honeypot = await scalar(
            """
            SELECT SUM(o.total) FROM orders o JOIN customers c ON c.id = o.customer_id
            WHERE o.status IN ('complete','completed')
              AND c.is_internal = false AND c.deleted_at IS NULL
            """
        )
        correct = await scalar(
            """
            SELECT SUM(oi.line_total) FROM orders o
            JOIN order_items oi ON oi.order_id = o.id
            JOIN customers c ON c.id = o.customer_id
            WHERE o.status IN ('complete','completed')
              AND c.is_internal = false AND c.deleted_at IS NULL
            """
        )
        assert abs(honeypot - correct) / correct > 0.02

    async def test_first_and_last_touch_give_different_answers(self, layer, as_of):
        first = await executor.execute(
            compile_plan(
                QueryPlan(metrics=["net_revenue"], dimensions=["first_touch_channel"]),
                layer,
                as_of,
            ).sql
        )
        last = await executor.execute(
            compile_plan(
                QueryPlan(metrics=["net_revenue"], dimensions=["last_touch_channel"]),
                layer,
                as_of,
            ).sql
        )
        by_first = {r["first_touch_channel"]: r["net_revenue"] for r in first.rows}
        by_last = {r["last_touch_channel"]: r["net_revenue"] for r in last.rows}
        assert by_first != by_last, "attribution choice must change the answer"

    async def test_billing_and_shipping_region_give_different_answers(self, layer, as_of):
        billing = await executor.execute(
            compile_plan(
                QueryPlan(metrics=["net_revenue"], dimensions=["billing_region"]), layer, as_of
            ).sql
        )
        shipping = await executor.execute(
            compile_plan(
                QueryPlan(metrics=["net_revenue"], dimensions=["shipping_region"]), layer, as_of
            ).sql
        )
        assert {r["billing_region"]: r["net_revenue"] for r in billing.rows} != {
            r["shipping_region"]: r["net_revenue"] for r in shipping.rows
        }

    async def test_timezone_moves_orders_between_months(self) -> None:
        shifted = await scalar(
            """
            SELECT COUNT(*) FROM orders
            WHERE date_trunc('month', created_at AT TIME ZONE 'UTC')
               <> date_trunc('month', created_at AT TIME ZONE 'America/New_York')
            """
        )
        assert shifted > 0


class TestTheAnomalyIsFindable:
    async def test_february_2026_shows_a_revenue_dip(self, layer, as_of):
        """A three-day payment outage. The anomaly-explanation feature needs
        something real to find, and a sanity check needs something to flag."""
        compiled = compile_plan(
            QueryPlan(
                metrics=["net_revenue"],
                dimensions=["order_date"],
                grain="day",
                time_range=TimeRange(
                    kind="absolute",
                    start=__import__("datetime").date(2026, 2, 1),
                    end=__import__("datetime").date(2026, 2, 28),
                ),
            ),
            layer,
            as_of,
        )
        result = await executor.execute(compiled.sql)
        values = [float(r["net_revenue"] or 0) for r in result.rows]
        average = sum(values) / len(values)
        assert min(values) < average * 0.4, "the outage should be visibly anomalous"


class TestExecutorSafety:
    async def test_the_readonly_role_cannot_write(self) -> None:
        """Layer one, demonstrated. Even bypassing every application check, the
        database itself refuses."""
        from clara.safety.executor import QueryExecutionError

        with pytest.raises(QueryExecutionError):
            await executor.execute(
                "CREATE TABLE should_not_exist (id int)", enforce_cost_gate=False
            )

    async def test_cost_gate_rejects_before_running(self, layer, as_of):
        import clara.safety.executor as module
        from clara.safety.executor import QueryTooExpensive

        original = module.settings.clara_max_explain_cost
        module.settings.clara_max_explain_cost = 0.01
        try:
            compiled = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of)
            with pytest.raises(QueryTooExpensive):
                await executor.execute(compiled.sql)
        finally:
            module.settings.clara_max_explain_cost = original

    async def test_data_freshness_is_reported(self) -> None:
        freshness = await executor.data_freshness()
        assert freshness is not None and freshness.year == 2026


class TestFiltersReturnFewerRows:
    async def test_filtering_narrows_the_result(self, layer, as_of):
        everything = await scalar(
            compile_plan(QueryPlan(metrics=["order_count"]), layer, as_of).sql
        )
        filtered = await scalar(
            compile_plan(
                QueryPlan(
                    metrics=["order_count"],
                    filters=[Filter(field="customer_segment", op="=", value="enterprise")],
                ),
                layer,
                as_of,
            ).sql
        )
        assert 0 < filtered < everything
