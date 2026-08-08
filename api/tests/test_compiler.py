"""Compiler tests.

The compiler is the load-bearing component: if it is wrong, every downstream
trust signal is decoration. These tests assert the properties the architecture
claims, not merely that it produces a string.
"""

from __future__ import annotations

from datetime import date

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlglot import exp, parse, parse_one

from clara.semantic.compiler import CompilationError, compile_plan
from clara.semantic.models import (
    Comparison,
    Filter,
    OrderBy,
    QueryPlan,
    TimeRange,
)
from clara.semantic.registry import SemanticLayer


def sql_for(plan: QueryPlan, layer: SemanticLayer, as_of: date) -> str:
    return compile_plan(plan, layer, as_of).sql


# ---------------------------------------------------------------------------
# The architectural guarantees
# ---------------------------------------------------------------------------


class TestFanoutIsImpossible:
    """Joining orders->order_items and orders->refunds directly multiplies every
    refund by the number of line items. The compiler must pre-aggregate."""

    def test_many_joins_are_emitted_as_preaggregated_subqueries(self, layer, as_of):
        sql = sql_for(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        assert "GROUP BY\n    order_id" in sql
        # The raw table is never joined directly at order grain.
        assert "LEFT JOIN order_items" not in sql
        assert "LEFT JOIN refunds" not in sql

    def test_one_to_one_joins_are_not_preaggregated(self, layer, as_of):
        sql = sql_for(QueryPlan(metrics=["order_count"]), layer, as_of)
        assert "LEFT JOIN customers AS customers" in sql

    def test_refund_measure_is_summed_once_per_order(self, layer, as_of):
        """The derived table sums refunds per order, so the outer SUM adds each
        order's refund total exactly once regardless of line-item count."""
        sql = sql_for(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        assert "SUM(amount) AS amount" in sql
        assert "COALESCE(SUM(refunds.amount), 0)" in sql


class TestForgottenFiltersAreImpossible:
    @pytest.mark.parametrize(
        "clause",
        [
            "orders.status IN ('complete', 'completed')",  # legacy + modern
            "customers.is_internal = FALSE",  # test accounts
            "customers.deleted_at IS NULL",  # soft deletes
        ],
    )
    def test_default_filters_are_always_injected(self, layer, as_of, clause):
        sql = sql_for(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        assert clause in sql

    def test_both_legacy_and_modern_status_are_included(self, layer, as_of):
        """Filtering only 'completed' silently drops roughly a year of revenue."""
        compiled = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        assert "'complete'" in compiled.sql and "'completed'" in compiled.sql

    def test_injected_filters_are_reported_in_provenance(self, layer, as_of):
        compiled = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of)
        assert len(compiled.provenance()["filters_injected"]) == 3


class TestHallucinatedNamesCannotCompile:
    def test_unknown_metric_is_rejected(self, layer, as_of):
        with pytest.raises(CompilationError, match="engagement_score"):
            compile_plan(QueryPlan(metrics=["engagement_score"]), layer, as_of)

    def test_unknown_dimension_is_rejected(self, layer, as_of):
        with pytest.raises(CompilationError, match="salesperson"):
            compile_plan(
                QueryPlan(metrics=["net_revenue"], dimensions=["salesperson"]), layer, as_of
            )

    def test_rejection_suggests_what_is_available(self, layer, as_of):
        with pytest.raises(CompilationError) as caught:
            compile_plan(
                QueryPlan(metrics=["net_revenue"], dimensions=["product_category"]),
                layer,
                as_of,
            )
        assert "order_date" in caught.value.suggestions

    def test_metrics_at_different_grains_cannot_be_combined(self, layer, as_of):
        with pytest.raises(CompilationError, match="different grains"):
            compile_plan(QueryPlan(metrics=["net_revenue", "units_sold"]), layer, as_of)

    def test_order_by_must_name_something_in_the_query(self, layer, as_of):
        with pytest.raises(CompilationError, match="Cannot order by"):
            compile_plan(
                QueryPlan(metrics=["net_revenue"], order_by=[OrderBy(field="profit")]),
                layer,
                as_of,
            )


class TestValuesAreLiteralsNotText:
    @pytest.mark.parametrize(
        "hostile",
        [
            "x'; DROP TABLE orders; --",
            "' OR '1'='1",
            "'; DELETE FROM customers WHERE 't'='t",
            "\\'; TRUNCATE orders; --",
        ],
    )
    def test_filter_values_cannot_break_out_of_their_literal(self, layer, as_of, hostile):
        sql = sql_for(
            QueryPlan(
                metrics=["order_count"],
                filters=[Filter(field="customer_segment", op="=", value=hostile)],
            ),
            layer,
            as_of,
        )

        # The property that matters is not "the string contains no semicolons" —
        # a semicolon inside a quoted literal is harmless. It is that the whole
        # thing is ONE statement, it is a SELECT, and the payload survives only
        # as data that round-trips unchanged.
        statements = parse(sql, dialect="postgres")
        assert len(statements) == 1, "a filter value must not be able to add a statement"
        assert statements[0].key == "select"

        strings = [node.this for node in statements[0].find_all(exp.Literal) if node.is_string]
        assert hostile in strings, "the payload should survive verbatim, as data"


class TestSafetyDefaults:
    def test_limit_is_always_present(self, layer, as_of):
        assert "LIMIT" in sql_for(QueryPlan(metrics=["net_revenue"]), layer, as_of)

    def test_plan_limit_is_respected(self, layer, as_of):
        assert "LIMIT 25" in sql_for(QueryPlan(metrics=["net_revenue"], limit=25), layer, as_of)

    def test_results_are_deterministically_ordered_when_grouped(self, layer, as_of):
        sql = sql_for(QueryPlan(metrics=["net_revenue"], dimensions=["order_date"]), layer, as_of)
        assert "ORDER BY" in sql


class TestTimezone:
    def test_time_dimensions_convert_before_truncating(self, layer, as_of):
        sql = sql_for(
            QueryPlan(metrics=["net_revenue"], dimensions=["order_date"], grain="month"),
            layer,
            as_of,
        )
        assert "DATE_TRUNC('month', orders.created_at AT TIME ZONE 'America/New_York')" in sql

    def test_time_filters_also_convert(self, layer, as_of):
        sql = sql_for(
            QueryPlan(
                metrics=["net_revenue"],
                time_range=TimeRange(
                    kind="absolute", start=date(2026, 1, 1), end=date(2026, 3, 31)
                ),
            ),
            layer,
            as_of,
        )
        assert "AT TIME ZONE 'America/New_York'" in sql

    @pytest.mark.parametrize("grain", ["day", "week", "month", "quarter", "year"])
    def test_every_grain_compiles(self, layer, as_of, grain):
        sql = sql_for(
            QueryPlan(metrics=["net_revenue"], dimensions=["order_date"], grain=grain),
            layer,
            as_of,
        )
        assert f"DATE_TRUNC('{grain}'" in sql


class TestTimeRanges:
    def test_absolute_range_is_end_inclusive(self, layer, as_of):
        sql = sql_for(
            QueryPlan(
                metrics=["net_revenue"],
                time_range=TimeRange(
                    kind="absolute", start=date(2026, 1, 1), end=date(2026, 1, 31)
                ),
            ),
            layer,
            as_of,
        )
        # Half-open upper bound at the following day, so the last day is included
        # in full rather than truncated at midnight.
        assert "CAST('2026-02-01' AS DATE)" in sql

    def test_relative_range_anchors_to_as_of_not_today(self, layer, as_of):
        sql = sql_for(
            QueryPlan(
                metrics=["net_revenue"],
                time_range=TimeRange(kind="relative", last_n=1, unit="month"),
            ),
            layer,
            as_of,
        )
        assert "CAST('2026-07-27' AS DATE)" in sql


class TestComparison:
    def test_year_over_year_produces_a_prior_column(self, layer, as_of):
        sql = sql_for(
            QueryPlan(
                metrics=["net_revenue"],
                time_range=TimeRange(kind="relative", last_n=3, unit="month"),
                comparison=Comparison(kind="year_over_year"),
            ),
            layer,
            as_of,
        )
        assert "AS net_revenue_prior" in sql
        assert "FILTER(WHERE" in sql.replace("FILTER (WHERE", "FILTER(WHERE")

    def test_filter_is_applied_to_each_aggregate_separately(self, layer, as_of):
        """net_revenue is SUM(a) - COALESCE(SUM(b), 0); the window must apply to
        both aggregates, not wrap the compound expression."""
        sql = sql_for(
            QueryPlan(
                metrics=["net_revenue"],
                time_range=TimeRange(kind="relative", last_n=3, unit="month"),
                comparison=Comparison(kind="prior_period"),
            ),
            layer,
            as_of,
        )
        normalised = sql.replace("FILTER (WHERE", "FILTER(WHERE")
        assert normalised.count("FILTER(WHERE") >= 4

    def test_comparison_without_a_time_range_is_rejected(self, layer, as_of):
        with pytest.raises(CompilationError, match="needs a time range"):
            compile_plan(
                QueryPlan(metrics=["net_revenue"], comparison=Comparison(kind="prior_period")),
                layer,
                as_of,
            )


class TestFilters:
    @pytest.mark.parametrize(
        ("op", "value", "expected"),
        [
            ("=", "consumer", "= 'consumer'"),
            ("!=", "consumer", "<> 'consumer'"),
            ("in", ["consumer", "smb"], "IN ('consumer', 'smb')"),
            ("not_in", ["consumer"], "NOT "),
            ("contains", "ent", "ILIKE '%ent%'"),
            ("is_null", None, "IS NULL"),
            ("is_not_null", None, "NOT "),
        ],
    )
    def test_operators_compile(self, layer, as_of, op, value, expected):
        sql = sql_for(
            QueryPlan(
                metrics=["order_count"],
                filters=[Filter(field="customer_segment", op=op, value=value)],
            ),
            layer,
            as_of,
        )
        assert expected in sql

    @pytest.mark.parametrize(
        ("op", "value"),
        [("=", ["a", "b"]), ("in", "single"), ("in", []), ("is_null", "x")],
    )
    def test_malformed_filters_are_rejected_by_the_grammar(self, op, value):
        with pytest.raises(ValueError):
            Filter(field="customer_segment", op=op, value=value)

    def test_filtering_pulls_in_the_joins_the_dimension_needs(self, layer, as_of):
        """A filter on billing region must bring in customers AND regions, even
        though no metric asked for them."""
        compiled = compile_plan(
            QueryPlan(
                metrics=["order_count"],
                filters=[Filter(field="billing_region", op="=", value="West")],
            ),
            layer,
            None or as_of,
        )
        assert "billing_region" in compiled.joins_applied
        assert "customers" in compiled.joins_applied


class TestProvenance:
    def test_provenance_names_every_table_touched(self, layer, as_of):
        compiled = compile_plan(
            QueryPlan(metrics=["net_revenue"], dimensions=["billing_region"]), layer, as_of
        )
        assert {"orders", "order_items", "refunds", "customers", "regions"} <= set(
            compiled.tables_touched
        )

    def test_caveats_come_from_everything_used(self, layer, as_of):
        compiled = compile_plan(
            QueryPlan(metrics=["net_revenue"], dimensions=["first_touch_channel"]),
            layer,
            as_of,
        )
        joined = " ".join(compiled.caveats)
        assert "original order date" in joined  # from the metric
        assert "last-touch" in joined  # from the dimension

    def test_metric_definition_is_carried_for_the_sql_panel(self, layer, as_of):
        provenance = compile_plan(QueryPlan(metrics=["net_revenue"]), layer, as_of).provenance()
        assert provenance["metrics"][0]["definition"].startswith("SUM(order_items.line_total)")
        assert provenance["reporting_timezone"] == "America/New_York"


# ---------------------------------------------------------------------------
# Property test: any valid plan compiles to parseable SQL
# ---------------------------------------------------------------------------


def _plans(layer: SemanticLayer) -> st.SearchStrategy[QueryPlan]:
    """Only plans the grammar considers valid: metrics of one entity, paired
    with dimensions that entity actually supports."""

    def for_metric(name: str) -> st.SearchStrategy[QueryPlan]:
        available = layer.metric(name).available_dimensions
        return st.builds(
            QueryPlan,
            metrics=st.just([name]),
            dimensions=st.lists(st.sampled_from(available), max_size=2, unique=True)
            if available
            else st.just([]),
            grain=st.sampled_from(["day", "week", "month", "quarter", "year"]) | st.none(),
            limit=st.integers(min_value=1, max_value=10_000),
        )

    return st.sampled_from(sorted(layer.metrics)).flatmap(for_metric)


@settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.data())
def test_any_valid_plan_compiles_to_parseable_sql(layer, as_of, data):
    plan = data.draw(_plans(layer))
    sql = compile_plan(plan, layer, as_of).sql

    statement = parse_one(sql, dialect="postgres")
    assert statement is not None
    assert statement.key == "select", "the compiler must only ever emit a SELECT"
    assert "LIMIT" in sql, "every compiled query carries a row limit"
    assert ";" not in sql, "a compiled query is always a single statement"
