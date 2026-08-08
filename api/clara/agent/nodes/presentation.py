"""Chart selection and narration — plus the guard that keeps narration honest."""

from __future__ import annotations

import json
import re
from typing import Any

from clara.agent.state import AgentState, Step
from clara.semantic.compiler import CompiledQuery

CURRENCY = {"currency_usd"}


def _step(state: AgentState, key: str, label: str) -> Step:
    step = Step(key=key, label=label)
    state.setdefault("steps", []).append(step)
    return step


def choose_chart(state: AgentState) -> AgentState:
    """A rules table, not a model call.

    The spec allows the cheap model to pick, but the decision is fully
    determined by the shape of the result — one value, a time series, a small
    set of categories, or too much for a chart. A rule gets it right every time
    and costs nothing; a model call would sometimes not, and would be one more
    thing to explain when it did.
    """
    step = _step(state, "chart", "Choosing how to show it")
    compiled: CompiledQuery | None = state.get("compiled")
    rows = state.get("rows", [])

    if not rows or compiled is None:
        state["chart"] = None
        step.finish("skipped", "nothing to plot")
        return state

    metric = compiled.metrics[0].name
    dimensions = list(compiled.dimensions)
    spec: dict[str, Any]

    if not dimensions:
        spec = {"mark": "stat", "y": metric}
    elif dimensions[0].type == "time":
        spec = {
            "mark": "line",
            "x": dimensions[0].name,
            "y": metric,
            "color": dimensions[1].name if len(dimensions) > 1 else None,
        }
    elif len(rows) <= 12 and len(dimensions) == 1:
        spec = {"mark": "bar", "x": dimensions[0].name, "y": metric}
    else:
        spec = {"mark": "table"}

    spec["format"] = compiled.metrics[0].format
    spec["label"] = compiled.metrics[0].label
    state["chart"] = spec
    step.finish(detail=str(spec["mark"]))
    return state


# ---------------------------------------------------------------------------
# Narration
# ---------------------------------------------------------------------------

_NUMBER = re.compile(r"-?\d[\d,]*\.?\d*")


def _numbers_in(text: str) -> list[float]:
    values: list[float] = []
    for match in _NUMBER.finditer(text):
        try:
            values.append(float(match.group().replace(",", "")))
        except ValueError:
            continue
    return values


def _numbers_available(rows: list[dict[str, Any]]) -> set[float]:
    """Every number a narration is allowed to state.

    Includes rounded and percentage forms, because "1.2 million" and "23%" are
    reasonable renderings of a value that is in the data. It does NOT include
    anything derived — a growth rate the model computed itself cannot be traced
    back to the query, so it is not permitted.
    """
    available: set[float] = set()
    for row in rows:
        for value in row.values():
            if isinstance(value, bool) or not isinstance(value, int | float):
                continue
            number = float(value)
            available.add(number)
            available.add(round(number))
            available.add(round(number, 1))
            available.add(round(number, 2))
            available.add(round(number / 1_000, 1))
            available.add(round(number / 1_000_000, 1))
            available.add(round(number / 1_000_000, 2))
            available.add(round(number * 100, 1))
            available.add(round(number * 100))
    return available


def verify_narration(text: str, rows: list[dict[str, Any]]) -> tuple[bool, list[float]]:
    """Check every numeral in the narration appears in the result set.

    This is the last line of defence against the failure this whole product is
    built around: a fluent sentence containing a number nobody computed. Years
    and small ordinals are ignored — "the last 3 months" is a description of the
    query, not a claim about the data.
    """
    available = _numbers_available(rows)
    unsupported = [
        value
        for value in _numbers_in(text)
        if value not in available
        and not (1900 <= value <= 2100 and value == int(value))  # a year
        and not (0 <= value <= 12 and value == int(value))  # a small count
    ]
    return not unsupported, unsupported


def _format_value(value: Any, fmt: str) -> str:
    if not isinstance(value, int | float):
        return str(value)
    if fmt == "currency_usd":
        return f"${value:,.0f}"
    if fmt == "percent":
        return f"{value * 100:.1f}%"
    if fmt == "integer":
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def narrate_deterministically(state: AgentState) -> str:
    """Build a sentence from the result itself.

    Used when running without a model, and as the fallback when a model-written
    narration fails the numeral check. It cannot state an unsupported number,
    because every figure in it is read directly out of a row.
    """
    compiled: CompiledQuery | None = state.get("compiled")
    rows = state.get("rows", [])
    if compiled is None or not rows:
        return ""

    metric = compiled.metrics[0]
    fmt = metric.format

    if not compiled.dimensions:
        value = rows[0].get(metric.name)
        if value is None:
            return f"{metric.label} came back empty for this period."
        sentence = f"{metric.label} is {_format_value(value, fmt)}."
        prior = rows[0].get(f"{metric.name}_prior")
        if isinstance(prior, int | float) and prior:
            direction = "up from" if value > prior else "down from"
            sentence += (
                f" That is {direction} {_format_value(prior, fmt)} in the comparison period."
            )
        return sentence

    dimension = compiled.dimensions[0]
    ranked = sorted(
        (r for r in rows if isinstance(r.get(metric.name), int | float)),
        key=lambda r: r[metric.name],
        reverse=True,
    )
    if not ranked:
        return f"{metric.label} came back empty across {len(rows)} groups."

    top = ranked[0]
    label = top.get(dimension.name)
    if dimension.type == "time" and isinstance(label, str):
        label = label[:10]

    return (
        f"{metric.label} across {len(rows)} {dimension.label.lower()} "
        f"{'periods' if dimension.type == 'time' else 'groups'}, "
        f"highest at {_format_value(top[metric.name], fmt)} for {label}."
    )


async def narrate(state: AgentState) -> AgentState:
    """One or two plain sentences — with every number checked against the data."""
    step = _step(state, "narrate", "Writing the summary")
    rows = state.get("rows", [])
    compiled = state.get("compiled")

    if not rows or compiled is None:
        state["narration"] = ""
        step.finish("skipped")
        return state

    from clara.config import settings
    from clara.llm.base import load_prompt
    from clara.llm.client import get_provider

    fallback = narrate_deterministically(state)

    if settings.clara_llm == "mock":
        state["narration"] = fallback
        step.finish(detail="composed from the result set")
        return state

    provider = get_provider()
    prompt = load_prompt(
        "narrate",
        question=state["question"],
        metric_summary=f"{compiled.metrics[0].label}: "
        + " ".join(compiled.metrics[0].description.split()),
        rows=json.dumps(rows[:40], indent=2, default=str),
    )
    completion = await provider.text(prompt, tier="planner", max_tokens=400)
    state["usage"] = state.get("usage", completion.usage) + completion.usage

    ok, unsupported = verify_narration(completion.text, rows)
    if ok and completion.text:
        state["narration"] = completion.text
        step.finish(detail="every figure checked against the result")
    else:
        # A number that is not in the data is exactly the failure mode this
        # product exists to prevent, so the narration is discarded rather than
        # shown with a warning.
        state["narration"] = fallback
        state.setdefault("errors", []).append(
            f"Narration mentioned figures not present in the result ({unsupported}); "
            "replaced with a summary built from the data."
        )
        step.finish("failed", "narration cited unsupported figures; replaced")
    return state
