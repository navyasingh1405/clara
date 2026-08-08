"""Runs the graph and turns state changes into SSE events."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any

from clara.agent.graph import build_graph
from clara.agent.state import AgentState
from clara.config import settings
from clara.llm.base import Usage
from clara.retrieval.hybrid import Retriever
from clara.safety.executor import executor
from clara.semantic.loader import get_semantic_layer

# The seeded data ends here. Used when the database is unreachable so the graph
# still runs (and still explains itself) in a mock-only environment.
FALLBACK_AS_OF = date(2026, 7, 26)
DATA_START = date(2024, 8, 1)


@lru_cache(maxsize=1)
def get_retriever() -> Retriever:
    return Retriever(get_semantic_layer())


async def resolve_as_of() -> date:
    """Anchor relative windows to the data, not to today.

    This dataset ends in the past. "The last 30 days" measured from today would
    quietly return nothing, and an empty chart is a worse answer than a correct
    one about a period that is clearly labelled.
    """
    try:
        freshness = await executor.data_freshness()
    except Exception:
        return FALLBACK_AS_OF
    return freshness or FALLBACK_AS_OF


def _event(kind: str, payload: Any) -> dict[str, Any]:
    return {"type": kind, "payload": payload}


async def run(
    question: str,
    session_id: str = "anonymous",
    resolved_dimension: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run one question, yielding events as the pipeline progresses.

    Events mirror SPEC §11: step | plan | sql | rows | chart | narration |
    confidence | provenance | clarify | done | error.
    """
    started = time.perf_counter()
    layer = get_semantic_layer()
    as_of = await resolve_as_of()
    # One day of slack at each end. Every time dimension is converted to
    # America/New_York before truncation, so orders at the very start of the
    # data land in the previous local day — a boundary artifact of the
    # conversion, not a date that should not exist. Flagging it would be a false
    # alarm, and a caution the user cannot act on is worse than none.
    graph = build_graph(
        layer,
        get_retriever(),
        data_range=(DATA_START - timedelta(days=1), as_of + timedelta(days=1)),
    )

    # A clarification answer arrives as an extra hint appended to the question,
    # so the resumed run plans against the reading the user chose.
    effective_question = question
    if resolved_dimension and resolved_dimension != "both":
        dimension = layer.dimensions.get(resolved_dimension)
        if dimension:
            effective_question = f"{question} (by {dimension.label})"

    state: AgentState = {
        "question": effective_question,
        "session_id": session_id,
        "as_of": as_of,
        "steps": [],
        "retry_count": 0,
        "errors": [],
        "usage": Usage(model=settings.clara_planner_model),
    }

    emitted = 0
    final: AgentState = state

    try:
        async for snapshot in graph.astream(state, stream_mode="values"):
            final = snapshot
            steps = snapshot.get("steps", [])
            # Stream each step exactly once, as it completes.
            while emitted < len(steps):
                step = steps[emitted]
                if step.status == "running" and emitted == len(steps) - 1:
                    break
                yield _event("step", step.to_json())
                emitted += 1
    except Exception as exc:
        yield _event(
            "error",
            {
                "message": str(exc),
                "kind": type(exc).__name__,
                "hint": (
                    "If this mentions a connection, Postgres is not running: "
                    "`docker compose up -d && make seed`."
                ),
            },
        )
        return

    for step in final.get("steps", [])[emitted:]:
        yield _event("step", step.to_json())

    async for event in _final_events(final, layer, as_of, started):
        yield event


async def _final_events(
    state: AgentState, layer: Any, as_of: date, started: float
) -> AsyncIterator[dict[str, Any]]:
    outcome = state.get("outcome", "abstain")
    usage: Usage = state.get("usage", Usage(model="none"))
    duration_ms = round((time.perf_counter() - started) * 1000, 1)

    clarification = state.get("clarification")
    if outcome == "clarify" and clarification is not None:
        yield _event(
            "clarify",
            {
                "question": clarification.question,
                "options": clarification.options,
                "pair": list(clarification.dimension_pair),
            },
        )
        yield _event("done", {"outcome": outcome, "duration_ms": duration_ms})
        return

    if outcome in {"meta", "out_of_scope"}:
        yield _event(
            "meta",
            {
                "outcome": outcome,
                "summary": layer.summary(),
                "metrics": [
                    {"name": n, "label": m.label, "description": " ".join(m.description.split())}
                    for n, m in sorted(layer.metrics.items())
                ],
            },
        )
        yield _event("done", {"outcome": outcome, "duration_ms": duration_ms})
        return

    plan = state.get("plan")
    if plan is not None:
        yield _event("plan", plan.model_dump(mode="json"))

    if state.get("sql"):
        yield _event("sql", {"sql": state["sql"]})

    compiled = state.get("compiled")
    confidence = state.get("confidence")

    if outcome == "abstain":
        yield _event(
            "abstain",
            {
                "reason": state.get("abstain_reason", "I am not confident in this answer."),
                "attempted_sql": state.get("sql", ""),
                "suggestions": _suggestion_details(layer, state.get("suggestions", [])),
                "handoff": {
                    "question": state.get("question", ""),
                    "sql": state.get("sql", ""),
                    "errors": state.get("errors", []),
                },
            },
        )
    else:
        yield _event(
            "rows",
            {
                "columns": state.get("columns", []),
                "rows": state.get("rows", []),
                "row_count": state.get("row_count", 0),
            },
        )
        if state.get("chart"):
            yield _event("chart", state["chart"])
        if state.get("narration"):
            yield _event("narration", {"text": state["narration"]})

    if confidence is not None:
        yield _event(
            "confidence",
            {
                "level": confidence.level,
                "headline": confidence.headline,
                "score": confidence.score,
                "signals": confidence.explain(),
            },
        )

    yield _event(
        "provenance",
        {
            **(compiled.provenance() if compiled else {}),
            "sanity": [
                {"check": f.check, "severity": f.severity, "message": f.message}
                for f in state.get("sanity_findings", [])
            ],
            "retrieved": state.get("retrieved", []),
            "repairs": state.get("retry_count", 0),
            "verified": state.get("verified_match", False),
            "data_through": as_of.isoformat(),
            "generated_at": datetime.now(UTC).isoformat(),
            "cost_usd": round(usage.cost_usd, 6),
            "tokens": {"input": usage.input_tokens, "output": usage.output_tokens},
            "model": usage.model,
            "provider": settings.clara_llm,
        },
    )
    yield _event("done", {"outcome": outcome, "duration_ms": duration_ms})


def _suggestion_details(layer: Any, names: list[str]) -> list[dict[str, str]]:
    """Turn bare names into things a person can click.

    An abstention that says "I cannot answer that" and stops is a dead end. One
    that offers two or three nearby questions is still useful.
    """
    details: list[dict[str, str]] = []
    for name in names[:4]:
        metric = layer.metrics.get(name)
        if metric is not None:
            details.append(
                {
                    "name": name,
                    "label": metric.label,
                    "question": f"What is {metric.label.lower()} by month?",
                }
            )
            continue
        dimension = layer.dimensions.get(name)
        if dimension is not None:
            details.append(
                {
                    "name": name,
                    "label": dimension.label,
                    "question": f"Show net revenue by {dimension.label.lower()}",
                }
            )
    return details
