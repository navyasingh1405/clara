"""Structured-output schemas the model is asked to fill.

Kept separate from `semantic/models.py` because these are *request shapes* for
the LLM, whereas QueryPlan is the contract the compiler consumes. The planner
emits `QueryPlanOrRefusal`, which is a QueryPlan plus a way to decline — because
"I cannot say this in the plan grammar" is a better answer than a plan that
compiles and means something else.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from clara.semantic.models import (
    Comparison,
    Filter,
    Grain,
    OrderBy,
    QueryPlan,
    TimeRange,
)


class IntentDecision(BaseModel):
    """Cheap early routing, so a question about the weather never reaches the
    planner and never costs a planner token."""

    intent: Literal["data_question", "followup", "meta", "out_of_scope"]
    reason: str = ""


class QueryPlanOrRefusal(BaseModel):
    """A plan, or an honest refusal to produce one.

    Every plan field is optional here so that a refusal does not have to invent
    a metric to satisfy the schema. `to_plan()` enforces the real grammar.
    """

    cannot_express: bool = Field(
        default=False,
        description=(
            "Set true when the question cannot be expressed with the available "
            "metrics and dimensions. Prefer this over a plan that approximates."
        ),
    )
    reason: str = Field(
        default="",
        description="When cannot_express is true, a plain-language explanation.",
    )

    metrics: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    time_range: TimeRange | None = None
    grain: Grain | None = None
    order_by: list[OrderBy] = Field(default_factory=list)
    limit: int = 1000
    comparison: Comparison | None = None

    def to_plan(self) -> QueryPlan:
        if self.cannot_express:
            raise ValueError("this is a refusal, not a plan")
        return QueryPlan(
            metrics=self.metrics,
            dimensions=self.dimensions,
            filters=self.filters,
            time_range=self.time_range,
            grain=self.grain,
            order_by=self.order_by,
            limit=min(max(self.limit, 1), 10_000),
            comparison=self.comparison,
        )


class ChartSpec(BaseModel):
    """A constrained Vega-Lite shape.

    The model chooses a mark and which fields map to which channel; it never
    writes chart code. A bad choice produces an odd chart, not an exception.
    """

    mark: Literal["line", "bar", "point", "area", "stat", "table"]
    x: str | None = None
    y: str | None = None
    color: str | None = None
    reason: str = ""
