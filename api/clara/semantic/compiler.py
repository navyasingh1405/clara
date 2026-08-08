"""QueryPlan -> SQL. Deterministic, no LLM, no string concatenation.

This is the crown jewel of the architecture (SPEC §2). Everything Clara claims
about trustworthiness reduces to properties of this module:

* **A hallucinated column cannot execute.** Every name in a plan is resolved
  against the semantic layer. An unknown metric or dimension raises rather than
  compiles, and that rejection is a primary source of correct abstention.

* **Join fanout is impossible by construction.** One-to-many joins are emitted as
  pre-aggregated derived tables, so a refund cannot be multiplied by the number
  of line items on its order. This is not checked after the fact; it cannot
  happen.

* **Forgotten filters are impossible.** Internal accounts, soft-deleted rows and
  legacy status values are injected from the metric definition on every query.

* **Values are literals, never text.** Filter values from the model become
  `exp.Literal` nodes. There is no code path that pastes a model-supplied string
  into SQL text, so there is nothing for an injection to inject into.

The output SQL is built as a sqlglot AST and generated once at the end.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, cast

from sqlglot import exp, parse_one

from clara.semantic.models import (
    REPORTING_TIMEZONE,
    Comparison,
    Dimension,
    Entity,
    Filter,
    Grain,
    Metric,
    QueryPlan,
    TimeRange,
)
from clara.semantic.registry import SemanticLayer, UnknownReference

DIALECT = "postgres"


def _expr(value: Any) -> exp.Expression:
    """Narrow a sqlglot builder result to Expression.

    sqlglot's builder helpers (`alias_`, `cast`, the comparison constructors) are
    annotated with an unbound TypeVar, so a type checker cannot see that they
    return an Expression. Doing the narrowing in one named place beats scattering
    `cast` calls, and keeps `semantic/` under strict mypy.
    """
    return cast(exp.Expression, value)


class CompilationError(Exception):
    """The plan cannot be compiled. Carries a user-facing reason and, where one
    exists, a concrete suggestion — because this message becomes the abstention
    the user reads."""

    def __init__(self, reason: str, suggestions: list[str] | None = None) -> None:
        self.reason = reason
        self.suggestions = suggestions or []
        super().__init__(reason)


@dataclass
class CompiledQuery:
    sql: str
    entity: str
    metrics: list[Metric]
    dimensions: list[Dimension]
    joins_applied: list[str]
    tables_touched: list[str]
    injected_filters: list[str]
    plan_filters: list[str]
    grain: Grain | None
    timezone: str = REPORTING_TIMEZONE
    notes: list[str] = field(default_factory=list)

    @property
    def caveats(self) -> list[str]:
        """Every caveat attached to anything this query used, de-duplicated."""
        seen: list[str] = []
        groups: list[list[str]] = [m.caveats for m in self.metrics]
        groups += [d.caveats for d in self.dimensions]
        for caveats in groups:
            for caveat in caveats:
                text = " ".join(caveat.split())
                if text not in seen:
                    seen.append(text)
        return seen

    def provenance(self) -> dict[str, Any]:
        return {
            "entity": self.entity,
            "tables_touched": self.tables_touched,
            "joins_applied": self.joins_applied,
            "metrics": [
                {
                    "name": m.name,
                    "label": m.label,
                    "definition": " ".join(m.sql.split()),
                    "description": " ".join(m.description.split()),
                    "type": m.type,
                    "format": m.format,
                    "owner": m.owner,
                    "verified_by": m.verified_by,
                }
                for m in self.metrics
            ],
            "dimensions": [
                {"name": d.name, "label": d.label, "definition": " ".join(d.sql.split())}
                for d in self.dimensions
            ],
            "filters_injected": self.injected_filters,
            "filters_from_question": self.plan_filters,
            "grain": self.grain,
            "reporting_timezone": self.timezone,
            "caveats": self.caveats,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Expression helpers
# ---------------------------------------------------------------------------


def _parse(fragment: str) -> exp.Expression:
    """Parse an authored SQL fragment into an AST.

    Fragments come from the semantic layer YAML, which a human wrote and
    reviewed. Parsing rather than pasting means a malformed fragment fails here,
    at compile time, instead of becoming part of a query.
    """
    try:
        parsed = parse_one(fragment.strip(), dialect=DIALECT)
    except Exception as exc:  # sqlglot raises a family of parse errors
        raise CompilationError(f"Semantic layer contains unparseable SQL: {exc}") from None
    if parsed is None:
        raise CompilationError("Semantic layer contains an empty SQL fragment")
    return _expr(parsed)


def _literal(value: str | float | int | bool) -> exp.Expression:
    """Turn a model-supplied value into a literal node.

    This is the only route a value from the LLM takes into the query, and it
    lands as data in the AST rather than as text. sqlglot escapes it on
    generation.
    """
    if isinstance(value, bool):
        return exp.Boolean(this=value)
    if isinstance(value, int | float):
        return exp.Literal.number(value)
    return exp.Literal.string(str(value))


def _date_literal(value: date) -> exp.Expression:
    return _expr(exp.cast(exp.Literal.string(value.isoformat()), "DATE"))


def _local_time(expression: exp.Expression) -> exp.Expression:
    """Convert a stored-UTC timestamp into the reporting timezone.

    Applied before any truncation. Without it a 9pm order on the 31st lands in
    the following month (SPEC §6, trap 6).
    """
    return exp.AtTimeZone(this=expression, zone=exp.Literal.string(REPORTING_TIMEZONE))


def _truncate(expression: exp.Expression, grain: Grain) -> exp.Expression:
    return exp.Anonymous(
        this="DATE_TRUNC",
        expressions=[exp.Literal.string(grain), _local_time(expression)],
    )


def _filter_aggregates(expression: exp.Expression, condition: exp.Expression) -> exp.Expression:
    """Attach a FILTER (WHERE ...) clause to every aggregate in an expression.

    Used for period comparison. A metric's SQL may be a compound expression such
    as `SUM(a) - COALESCE(SUM(b), 0)`; the window has to apply to each aggregate
    individually, so this walks the AST rather than wrapping the whole thing.
    """

    def apply(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.AggFunc):
            return exp.Filter(this=node, expression=exp.Where(this=condition.copy()))
        return node

    return expression.copy().transform(apply)


# ---------------------------------------------------------------------------
# Compiler
# ---------------------------------------------------------------------------


class Compiler:
    def __init__(self, layer: SemanticLayer) -> None:
        self.layer = layer

    # -- resolution --------------------------------------------------------

    def _resolve_metrics(self, names: list[str]) -> list[Metric]:
        metrics: list[Metric] = []
        for name in names:
            try:
                metrics.append(self.layer.metric(name))
            except UnknownReference as exc:
                raise CompilationError(str(exc), exc.suggestions) from None

        entities = {m.entity for m in metrics}
        if len(entities) > 1:
            grains = ", ".join(f"{m.name} ({m.entity})" for m in metrics)
            raise CompilationError(
                "Those metrics live at different grains and cannot be combined in "
                f"one query: {grains}. Ask about them separately.",
                [m.name for m in metrics],
            )
        return metrics

    def _resolve_dimensions(self, names: list[str], metrics: list[Metric]) -> list[Dimension]:
        dimensions: list[Dimension] = []
        for name in names:
            try:
                dim = self.layer.dimension(name)
            except UnknownReference as exc:
                raise CompilationError(str(exc), exc.suggestions) from None

            for metric in metrics:
                if name not in metric.available_dimensions:
                    raise CompilationError(
                        f"'{metric.label}' cannot be broken down by '{dim.label}'. "
                        + (
                            " ".join(dim.caveats[0].split())
                            if dim.caveats
                            else "That combination is not defined in the semantic layer."
                        ),
                        self.layer.dimensions_for([m.name for m in metrics]),
                    )
            dimensions.append(dim)
        return dimensions

    def _collect_joins(self, entity: Entity, wanted: list[str]) -> list[str]:
        """Expand requested joins through their dependencies, preserving order."""
        ordered: list[str] = []
        seen: set[str] = set()

        def visit(name: str) -> None:
            if name in seen or name == entity.name:
                return
            seen.add(name)
            join = entity.join_by_name(name)
            if join is None:
                raise CompilationError(
                    f"Internal error: join '{name}' is not defined on entity "
                    f"'{entity.name}'. The semantic layer should have caught this at boot."
                )
            for dependency in join.depends_on:
                visit(dependency)
            ordered.append(name)

        for name in wanted:
            visit(name)
        return ordered

    # -- clause builders ---------------------------------------------------

    def _join_source(self, entity: Entity, name: str) -> exp.Expression:
        join = entity.join_by_name(name)
        assert join is not None  # _collect_joins already verified this

        if join.cardinality == "one":
            return _expr(exp.alias_(exp.to_table(join.table), name, table=True))

        # One-to-many: collapse to the parent's grain BEFORE joining. This is
        # what makes fanout structurally impossible rather than merely unlikely.
        pre = join.preaggregate
        assert pre is not None  # enforced by the Join model validator

        projections: list[exp.Expression] = [exp.column(pre.key)]
        for column, aggregation in pre.measures.items():
            projections.append(
                _expr(
                    exp.alias_(
                        exp.Anonymous(this=aggregation.upper(), expressions=[exp.column(column)]),
                        column,
                    )
                )
            )
        derived = (
            exp.select(*projections).from_(exp.to_table(join.table)).group_by(exp.column(pre.key))
        )
        return _expr(exp.alias_(derived.subquery(), name, table=True))

    def _dimension_expression(self, dim: Dimension, grain: Grain | None) -> exp.Expression:
        expression = _parse(dim.sql)
        if dim.type == "time":
            return _truncate(expression, grain or "month")
        return expression

    def _filter_expression(self, flt: Filter) -> exp.Expression:
        try:
            dim = self.layer.dimension(flt.field)
        except UnknownReference as exc:
            raise CompilationError(
                f"Cannot filter on '{flt.field}': {exc}", exc.suggestions
            ) from None

        column = self._dimension_expression(dim, None)

        if flt.op == "is_null":
            return exp.Is(this=column, expression=exp.null())
        if flt.op == "is_not_null":
            return exp.Not(this=exp.Is(this=column, expression=exp.null()))
        if flt.op == "contains":
            return exp.ILike(this=column, expression=exp.Literal.string(f"%{flt.value}%"))
        if flt.op in {"in", "not_in"}:
            assert isinstance(flt.value, list)
            values = [_literal(v) for v in flt.value]
            predicate: exp.Expression = exp.In(this=column, expressions=values)
            return exp.Not(this=predicate) if flt.op == "not_in" else predicate

        assert flt.value is not None and not isinstance(flt.value, list)
        literal = _literal(flt.value)
        builders = {
            "=": exp.EQ,
            "!=": exp.NEQ,
            ">": exp.GT,
            ">=": exp.GTE,
            "<": exp.LT,
            "<=": exp.LTE,
        }
        return _expr(builders[flt.op](this=column, expression=literal))

    def _time_bounds(self, time_range: TimeRange, as_of: date) -> tuple[date, date]:
        if time_range.kind == "absolute":
            assert time_range.start is not None and time_range.end is not None
            return time_range.start, time_range.end

        assert time_range.last_n is not None and time_range.unit is not None
        n, unit = time_range.last_n, time_range.unit
        days = {"day": 1, "week": 7, "month": 30, "quarter": 91, "year": 365}[unit]
        return as_of - timedelta(days=n * days), as_of

    def _time_predicate(self, dim: Dimension, start: date, end: date) -> exp.Expression:
        local = _local_time(_parse(dim.sql))
        return exp.And(
            this=exp.GTE(this=local, expression=_date_literal(start)),
            expression=exp.LT(this=local, expression=_date_literal(end + timedelta(days=1))),
        )

    def _time_dimension_for(self, metrics: list[Metric]) -> Dimension | None:
        """The time dimension a metric can be filtered on, for time ranges and
        comparisons even when the user did not ask to group by date."""
        for name in metrics[0].available_dimensions:
            dim = self.layer.dimensions.get(name)
            if dim is not None and dim.type == "time":
                return dim
        return None

    def _shift(self, start: date, end: date, comparison: Comparison) -> tuple[date, date]:
        if comparison.kind == "year_over_year":
            return (
                start.replace(year=start.year - 1),
                end.replace(year=end.year - 1),
            )
        span = (end - start) + timedelta(days=1)
        return start - span, end - span

    # -- entry point -------------------------------------------------------

    def compile(self, plan: QueryPlan, as_of: date) -> CompiledQuery:
        metrics = self._resolve_metrics(plan.metrics)
        dimensions = self._resolve_dimensions(plan.dimensions, metrics)
        entity = self.layer.entity(metrics[0].entity)

        grain = plan.grain or (
            metrics[0].default_grain if any(d.type == "time" for d in dimensions) else None
        )

        # Every join anything needs, including those pulled in by filters.
        wanted: list[str] = []
        for metric in metrics:
            wanted.extend(metric.required_joins)
        for dim in dimensions:
            wanted.extend(dim.required_joins)
        for flt in plan.filters:
            filter_dim = self.layer.dimensions.get(flt.field)
            if filter_dim is not None:
                wanted.extend(filter_dim.required_joins)

        time_dim = self._time_dimension_for(metrics)
        if plan.time_range is not None and time_dim is not None:
            wanted.extend(time_dim.required_joins)

        join_names = self._collect_joins(entity, wanted)

        # -- WHERE ---------------------------------------------------------
        conditions: list[exp.Expression] = []
        injected: list[str] = []
        for metric in metrics:
            for clause in metric.default_filters:
                text = " ".join(clause.split())
                if text not in injected:
                    injected.append(text)
                    conditions.append(_parse(clause))

        plan_filter_texts: list[str] = []
        for flt in plan.filters:
            expression = self._filter_expression(flt)
            conditions.append(expression)
            plan_filter_texts.append(expression.sql(dialect=DIALECT))

        notes: list[str] = []
        window: tuple[date, date] | None = None
        if plan.time_range is not None:
            if time_dim is None:
                raise CompilationError(
                    f"'{metrics[0].label}' has no time dimension, so it cannot be "
                    "restricted to a date range."
                )
            window = self._time_bounds(plan.time_range, as_of)

        # -- SELECT --------------------------------------------------------
        projections: list[exp.Expression] = []
        group_by: list[exp.Expression] = []
        for dim in dimensions:
            expression = self._dimension_expression(dim, grain)
            projections.append(_expr(exp.alias_(expression, dim.name)))
            group_by.append(expression.copy())

        comparison_window: tuple[date, date] | None = None
        if plan.comparison is not None:
            if window is None or time_dim is None:
                raise CompilationError(
                    "A period comparison needs a time range to compare against. "
                    "Ask for a specific period, such as the last 6 months."
                )
            comparison_window = self._shift(window[0], window[1], plan.comparison)
            notes.append(
                f"Comparison window: {comparison_window[0].isoformat()} to "
                f"{comparison_window[1].isoformat()}"
            )

        for metric in metrics:
            expression = _parse(metric.sql)
            if comparison_window is not None and window is not None and time_dim is not None:
                current = self._time_predicate(time_dim, *window)
                prior = self._time_predicate(time_dim, *comparison_window)
                projections.append(
                    _expr(exp.alias_(_filter_aggregates(expression, current), metric.name))
                )
                projections.append(
                    _expr(exp.alias_(_filter_aggregates(expression, prior), f"{metric.name}_prior"))
                )
            else:
                projections.append(_expr(exp.alias_(expression, metric.name)))

        # With a comparison the WHERE has to admit both windows; the FILTER
        # clauses then split them apart per aggregate.
        if window is not None and time_dim is not None:
            if comparison_window is not None:
                conditions.append(
                    exp.Or(
                        this=self._time_predicate(time_dim, *window),
                        expression=self._time_predicate(time_dim, *comparison_window),
                    )
                )
            else:
                conditions.append(self._time_predicate(time_dim, *window))

        # -- assemble ------------------------------------------------------
        query = exp.select(*projections).from_(
            _expr(exp.alias_(exp.to_table(entity.table), entity.name, table=True))
        )

        for name in join_names:
            join = entity.join_by_name(name)
            assert join is not None
            query = query.join(
                self._join_source(entity, name), on=_parse(join.on), join_type="LEFT"
            )

        for condition in conditions:
            query = query.where(condition)

        for expression in group_by:
            query = query.group_by(expression)

        known = {m.name for m in metrics} | {d.name for d in dimensions}
        for order in plan.order_by:
            if order.field not in known:
                raise CompilationError(
                    f"Cannot order by '{order.field}': it is not one of the metrics "
                    f"or dimensions in this query.",
                    sorted(known),
                )
            query = query.order_by(
                exp.Ordered(this=exp.column(order.field), desc=order.direction == "desc")
            )
        if not plan.order_by and dimensions:
            # Deterministic output beats arbitrary row order; a chart of months
            # in random order is not an answer.
            query = query.order_by(exp.Ordered(this=exp.column(dimensions[0].name)))

        # SPEC §10, layer three: a LIMIT is always present, whether or not the
        # plan asked for one.
        query = query.limit(plan.limit)

        tables = [entity.table] + [j.table for j in entity.joins if j.name in join_names]

        return CompiledQuery(
            sql=query.sql(dialect=DIALECT, pretty=True),
            entity=entity.name,
            metrics=metrics,
            dimensions=dimensions,
            joins_applied=join_names,
            tables_touched=sorted(set(tables)),
            injected_filters=injected,
            plan_filters=plan_filter_texts,
            grain=grain if any(d.type == "time" for d in dimensions) else None,
            notes=notes,
        )


def compile_plan(plan: QueryPlan, layer: SemanticLayer, as_of: date) -> CompiledQuery:
    return Compiler(layer).compile(plan, as_of)
