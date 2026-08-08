"""Plan, compile, validate — and repair when one of those fails."""

from __future__ import annotations

import json

from clara.agent.schemas import QueryPlanOrRefusal
from clara.agent.state import AgentState, Step
from clara.config import settings
from clara.llm.base import load_prompt
from clara.llm.client import get_provider
from clara.safety.validator import validate_sql
from clara.semantic.compiler import CompilationError, compile_plan
from clara.semantic.registry import SemanticLayer


def _step(state: AgentState, key: str, label: str) -> Step:
    step = Step(key=key, label=label)
    state.setdefault("steps", []).append(step)
    return step


def describe_metrics(layer: SemanticLayer, names: list[str] | None = None) -> str:
    lines: list[str] = []
    for name in names or sorted(layer.metrics):
        metric = layer.metrics[name]
        lines.append(
            f"- **{name}** ({metric.label}) — {' '.join(metric.description.split())}\n"
            f"  - also called: {', '.join(metric.synonyms) or 'n/a'}\n"
            f"  - can be broken down by: {', '.join(metric.available_dimensions) or 'nothing'}"
        )
    return "\n".join(lines)


def describe_dimensions(layer: SemanticLayer, names: list[str] | None = None) -> str:
    lines: list[str] = []
    for name in names or sorted(layer.dimensions):
        dim = layer.dimensions[name]
        line = (
            f"- **{name}** ({dim.label}) — {' '.join(dim.description.split())}\n"
            f"  - also called: {', '.join(dim.synonyms) or 'n/a'}"
        )
        if dim.values:
            line += f"\n  - values: {', '.join(dim.values)}"
        lines.append(line)
    return "\n".join(lines)


async def plan_query(state: AgentState, layer: SemanticLayer) -> AgentState:
    """Structured output only. The model never writes SQL on this path."""
    step = _step(state, "plan", "Planning the query")
    provider = get_provider()

    prompt = load_prompt(
        "plan_query",
        question=state["question"],
        metrics=describe_metrics(layer),
        dimensions=describe_dimensions(layer),
        as_of=state["as_of"].isoformat(),
    )
    completion = await provider.structured(prompt, QueryPlanOrRefusal, tier="planner")
    state["usage"] = state.get("usage", completion.usage) + completion.usage
    result = completion.value

    if result.cannot_express:
        state["outcome"] = "abstain"
        state["abstain_reason"] = result.reason or (
            "I could not express this question with the metrics that are defined."
        )
        state["plan"] = None
        # The nearest things Clara does understand. An abstention that offers
        # nothing is a dead end; one that offers two or three neighbours is
        # still a useful answer.
        state["suggestions"] = [
            hit["name"] for hit in state.get("retrieved", []) if hit["kind"] == "metric"
        ][:3] or sorted(layer.metrics)[:3]
        step.finish("skipped", "the question cannot be expressed as a plan")
        return state

    try:
        state["plan"] = result.to_plan()
    except ValueError as exc:
        state["outcome"] = "abstain"
        state["abstain_reason"] = str(exc)
        step.finish("failed", str(exc))
        return state

    plan = state["plan"]
    assert plan is not None
    detail = ", ".join(plan.metrics)
    if plan.dimensions:
        detail += " by " + ", ".join(plan.dimensions)
    step.finish(detail=detail)
    return state


def compile_the_plan(state: AgentState, layer: SemanticLayer) -> AgentState:
    """Deterministic. No LLM.

    A CompilationError here is not a bug — it is the semantic layer refusing to
    answer a question it has no definition for, which is the mechanism that turns
    a hallucinated metric into a clean abstention.
    """
    step = _step(state, "compile", "Building the query")
    plan = state.get("plan")
    if plan is None:
        step.finish("skipped")
        return state

    try:
        compiled = compile_plan(plan, layer, state["as_of"])
    except CompilationError as exc:
        state.setdefault("errors", []).append(exc.reason)
        state["suggestions"] = exc.suggestions
        step.finish("failed", exc.reason)
        return state

    state["compiled"] = compiled
    state["sql"] = compiled.sql
    step.finish(
        detail=f"{len(compiled.tables_touched)} tables, "
        f"{len(compiled.injected_filters)} guard filters applied"
    )
    return state


def validate_the_sql(state: AgentState, layer: SemanticLayer) -> AgentState:
    step = _step(state, "validate", "Checking the query is safe")
    sql = state.get("sql")
    if not sql:
        step.finish("skipped")
        return state

    result = validate_sql(
        sql, allowed_tables=layer.known_tables(), allowed_schema=settings.clara_schema
    )

    if not result.ok:
        state.setdefault("errors", []).append(result.reason)
        step.finish("failed", result.reason)
        return state

    step.finish(detail=f"read-only, single statement, {len(result.tables)} tables")
    return state


async def repair(state: AgentState, layer: SemanticLayer) -> AgentState:
    """Feed the SPECIFIC error back and try again.

    Every retry is recorded and shown to the user, and each one costs confidence
    — a query that took three attempts is not as trustworthy as one that worked
    first time, and the score says so.
    """
    attempt = state.get("retry_count", 0) + 1
    state["retry_count"] = attempt
    step = _step(state, f"repair_{attempt}", f"Retrying (attempt {attempt + 1})")

    errors = state.get("errors", [])
    suggestions = state.get("suggestions", [])
    provider = get_provider()

    prompt = load_prompt(
        "repair",
        question=state["question"],
        error=errors[-1] if errors else "unknown failure",
        suggestions=(
            "Things that WOULD work here: " + ", ".join(suggestions) if suggestions else ""
        ),
        previous_plan=json.dumps(
            previous.model_dump(mode="json") if (previous := state.get("plan")) else {},
            indent=2,
        ),
        metrics=describe_metrics(layer),
        dimensions=describe_dimensions(layer),
    )
    completion = await provider.structured(prompt, QueryPlanOrRefusal, tier="planner")
    state["usage"] = state.get("usage", completion.usage) + completion.usage
    result = completion.value

    if result.cannot_express:
        state["outcome"] = "abstain"
        state["abstain_reason"] = result.reason or (errors[-1] if errors else "")
        step.finish("skipped", "gave up rather than guess")
        return state

    try:
        state["plan"] = result.to_plan()
        state["compiled"] = None
        state["sql"] = ""
        step.finish(detail="revised the plan")
    except ValueError as exc:
        state["outcome"] = "abstain"
        state["abstain_reason"] = str(exc)
        step.finish("failed", str(exc))
    return state
