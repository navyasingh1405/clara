"""The semantic layer's type system, and the QueryPlan grammar.

Two things live here and it is worth being precise about the difference:

* **Semantic layer models** (Entity, Metric, Dimension, VerifiedQuery) describe
  *authored* content. A human data person writes the YAML; it is trusted, and it
  may contain SQL fragments. Those fragments still go through sqlglot, so they
  are parsed rather than pasted, but their authority comes from a human.

* **QueryPlan** is what the *model* emits. It contains no SQL at all — only
  names that must resolve against the semantic layer, and structured filters.
  This is the whole architectural bet (SPEC §2): the LLM plans, the compiler
  compiles. A plan naming a metric that does not exist cannot be compiled, so a
  hallucinated column cannot reach the database.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Grain = Literal["day", "week", "month", "quarter", "year"]
FilterOp = Literal[
    "=", "!=", ">", ">=", "<", "<=", "in", "not_in", "contains", "is_null", "is_not_null"
]
MetricType = Literal["additive", "non_additive", "ratio"]
MetricFormat = Literal["currency_usd", "integer", "decimal", "percent"]
DimensionType = Literal["categorical", "time", "numeric"]
Cardinality = Literal["one", "many"]
Aggregation = Literal["sum", "count", "min", "max", "avg"]

# The business reports here. Rows are stored UTC, so every time dimension is
# converted before truncation — otherwise month boundaries land five hours off
# and orders silently move between months (SPEC §6, trap 6).
REPORTING_TIMEZONE = "America/New_York"


class StrictModel(BaseModel):
    """Unknown keys are an error, not a shrug.

    A typo in a YAML key would otherwise be silently ignored, and the metric
    would quietly lose the filter the author thought they had written.
    """

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Semantic layer
# ---------------------------------------------------------------------------


class PreAggregate(StrictModel):
    """How to collapse a one-to-many join before joining it.

    This is the single most important field in the entity definition. Joining
    `orders -> order_items` and `orders -> refunds` directly multiplies each
    refund by the number of items on the order — the classic join-fanout bug
    that produces a confidently wrong number. Declaring the measures here makes
    the compiler emit a pre-aggregated derived table instead, so fanout is
    impossible by construction rather than caught after the fact.
    """

    key: str = Field(description="Column to group by; joins back to the parent entity")
    measures: dict[str, Aggregation] = Field(
        description="column -> aggregation applied inside the derived table"
    )


class Join(StrictModel):
    name: str = Field(description="Alias the metric and dimension SQL refer to")
    table: str
    on: str = Field(description="Join condition, in SQL. Authored, parsed by sqlglot.")
    cardinality: Cardinality = "one"
    preaggregate: PreAggregate | None = None
    # Joins that must be present first, e.g. billing_region hangs off customers.
    # The compiler resolves these transitively so a metric never has to list the
    # whole chain.
    depends_on: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def many_joins_must_preaggregate(self) -> Self:
        if self.cardinality == "many" and self.preaggregate is None:
            raise ValueError(
                f"join '{self.name}' is one-to-many but declares no `preaggregate`. "
                "Without it the compiler would fan out rows and silently multiply "
                "every measure on the other side of the join."
            )
        if self.cardinality == "one" and self.preaggregate is not None:
            raise ValueError(
                f"join '{self.name}' is one-to-one but declares `preaggregate`; remove it."
            )
        return self


class Entity(StrictModel):
    name: str
    table: str
    primary_key: str = "id"
    description: str = ""
    joins: list[Join] = Field(default_factory=list)

    def join_by_name(self, name: str) -> Join | None:
        return next((j for j in self.joins if j.name == name), None)


class Metric(StrictModel):
    name: str
    label: str
    synonyms: list[str] = Field(default_factory=list)
    description: str = ""
    type: MetricType = "additive"
    format: MetricFormat = "decimal"
    sql: str = Field(description="Aggregate expression. Authored, parsed by sqlglot.")
    entity: str
    required_joins: list[str] = Field(default_factory=list)
    default_filters: list[str] = Field(default_factory=list)
    default_grain: Grain | None = None
    available_dimensions: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    owner: str = ""
    verified_by: str = ""
    # Drives a sanity check: a negative value on a metric declared non-negative
    # is a bug in the query, not a fact about the business.
    non_negative: bool = True


class Dimension(StrictModel):
    name: str
    label: str
    synonyms: list[str] = Field(default_factory=list)
    description: str = ""
    type: DimensionType = "categorical"
    sql: str = Field(description="Expression yielding the dimension value.")
    # A dimension can be available on more than one entity — "order date" means
    # the same thing whether you are counting orders or line items. Join names
    # are resolved against whichever entity the chosen metric sits on, and a
    # name matching the entity itself is already satisfied by the FROM clause.
    entities: Annotated[list[str], Field(min_length=1)]
    required_joins: list[str] = Field(default_factory=list)
    values: list[str] = Field(default_factory=list)
    # When two dimensions are both plausible readings of the same phrase, name
    # each other here. The agent must then ASK rather than pick one — silently
    # coercing an ambiguous question into one interpretation is the exact
    # failure this product exists to prevent (SPEC §18).
    disambiguate_against: list[str] = Field(default_factory=list)
    disambiguation_question: str = ""
    caveats: list[str] = Field(default_factory=list)


class ChartHint(StrictModel):
    mark: str = "bar"
    x: str | None = None
    y: str | None = None
    color: str | None = None


class VerifiedQuery(StrictModel):
    """Human-approved SQL. A hit here bypasses the planner entirely and is the
    highest confidence tier Clara can report, because a person signed it off."""

    question: str
    question_variants: list[str] = Field(default_factory=list)
    sql: str
    approved_by: str
    approved_at: date
    chart: ChartHint | None = None
    notes: str = ""


# ---------------------------------------------------------------------------
# QueryPlan — the only thing the planner may emit
# ---------------------------------------------------------------------------

FilterValue = str | float | int | bool | list[str] | list[float] | list[int] | None


class Filter(StrictModel):
    """A filter names a *dimension*, never a column, and carries a typed value.

    The model never writes a SQL predicate, so there is no string for it to get
    creative in. The compiler builds the expression.
    """

    field: str
    op: FilterOp
    value: FilterValue = None

    @model_validator(mode="after")
    def value_must_match_operator(self) -> Self:
        if self.op in {"is_null", "is_not_null"}:
            if self.value is not None:
                raise ValueError(f"operator '{self.op}' takes no value")
        elif self.op in {"in", "not_in"}:
            if not isinstance(self.value, list) or not self.value:
                raise ValueError(f"operator '{self.op}' needs a non-empty list value")
        else:
            if self.value is None or isinstance(self.value, list):
                raise ValueError(f"operator '{self.op}' needs a single scalar value")
        return self


class TimeRange(StrictModel):
    """Either a relative window ('last 6 months') or an absolute one."""

    kind: Literal["relative", "absolute"]
    last_n: int | None = None
    unit: Grain | None = None
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def shape_must_match_kind(self) -> Self:
        if self.kind == "relative":
            if self.last_n is None or self.unit is None:
                raise ValueError("relative time_range needs both `last_n` and `unit`")
            if self.last_n <= 0:
                raise ValueError("`last_n` must be positive")
        else:
            if self.start is None or self.end is None:
                raise ValueError("absolute time_range needs both `start` and `end`")
            if self.start > self.end:
                raise ValueError("`start` must not be after `end`")
        return self


class OrderBy(StrictModel):
    field: str
    direction: Literal["asc", "desc"] = "desc"


class Comparison(StrictModel):
    kind: Literal["prior_period", "year_over_year"]


class QueryPlan(StrictModel):
    """What the planner emits. No SQL, no column names — only resolvable names."""

    metrics: Annotated[list[str], Field(min_length=1)]
    dimensions: list[str] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    time_range: TimeRange | None = None
    grain: Grain | None = None
    order_by: list[OrderBy] = Field(default_factory=list)
    limit: int = Field(default=1000, ge=1, le=10_000)
    comparison: Comparison | None = None


class CannotExpress(StrictModel):
    """The planner's honest way out.

    When a question cannot be said in the plan grammar, saying so is a better
    outcome than contorting it into a plan that compiles but answers something
    else. This routes to the marked, confidence-capped raw-SQL path — or to an
    abstention.
    """

    cannot_express: Literal[True] = True
    reason: str
