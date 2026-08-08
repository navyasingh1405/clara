"""Execute, sanity-check, score confidence, and decide what to do with it."""

from __future__ import annotations

from datetime import date

from clara.agent.state import AgentState, Step
from clara.config import settings
from clara.safety.executor import QueryExecutionError, executor
from clara.semantic.registry import SemanticLayer
from clara.trust.confidence import score_confidence
from clara.trust.sanity import check_result, detect_possible_fanout


def _step(state: AgentState, key: str, label: str) -> Step:
    step = Step(key=key, label=label)
    state.setdefault("steps", []).append(step)
    return step


async def execute(state: AgentState) -> AgentState:
    step = _step(state, "execute", "Running the query")
    sql = state.get("sql")
    if not sql:
        step.finish("skipped")
        return state

    try:
        result = await executor.execute(sql)
    except QueryExecutionError as exc:
        state.setdefault("errors", []).append(str(exc))
        # Repairing a plan cannot fix a database that is not running. Recording
        # WHY it failed is what lets the graph avoid three pointless retries.
        state["error_kind"] = exc.kind
        step.finish("failed", str(exc))
        return state

    state["executed"] = True

    state["rows"] = result.rows
    state["columns"] = result.columns
    state["row_count"] = result.row_count
    step.finish(
        detail=f"{result.row_count:,} rows in {result.duration_ms:.0f}ms"
        + (f", cost estimate {result.estimated_cost:,.0f}" if result.estimated_cost else "")
    )
    return state


def sanity_check(
    state: AgentState, layer: SemanticLayer, data_range: tuple[date, date] | None
) -> AgentState:
    step = _step(state, "sanity", "Checking the numbers")
    compiled = state.get("compiled")
    if compiled is None:
        # Raw-SQL path: no metric definitions to check against, but the
        # structural fanout check still applies and is worth running.
        finding = detect_possible_fanout(state.get("sql", ""), layer)
        state["sanity_findings"] = [finding] if finding else []
        step.finish(detail="structural check only (raw SQL path)")
        return state

    findings = check_result(
        compiled,
        state.get("rows", []),
        row_limit=settings.clara_row_limit,
        data_range=data_range,
    )
    state["sanity_findings"] = findings

    if not findings:
        step.finish(detail="all checks passed")
    else:
        worst = max(findings, key=lambda f: {"info": 0, "caution": 1, "serious": 2}[f.severity])
        step.finish(detail=f"{len(findings)} note(s): {worst.message[:90]}")
    return state


def score(state: AgentState) -> AgentState:
    """Deterministic. The model is never asked how sure it is."""
    step = _step(state, "confidence", "Scoring confidence")

    assessment = score_confidence(
        verified_match=state.get("verified_match", False),
        plan_resolved=state.get("compiled") is not None or state.get("verified_match", False),
        retrieval_score=state.get("retrieval_score"),
        unmatched_terms=state.get("unmatched_terms", []),
        repairs_used=state.get("retry_count", 0),
        used_raw_sql=state.get("used_raw_sql", False),
        sanity_findings=state.get("sanity_findings", []),
        empty_result=state.get("row_count", 0) == 0 and bool(state.get("sql")),
        execution_failed=bool(state.get("sql")) and not state.get("executed", False),
    )
    state["confidence"] = assessment
    step.finish(detail=f"{assessment.headline} ({assessment.score:.2f})")
    return state


def route_answer(state: AgentState, layer: SemanticLayer) -> AgentState:
    """high -> answer. medium -> answer with a caution. low -> abstain."""
    assessment = state.get("confidence")

    if state.get("outcome") in {"clarify", "abstain", "meta", "out_of_scope"}:
        return state

    # Never present an unexecuted query as an answer. An empty result and a
    # query that never ran look identical downstream, and only one of them is a
    # legitimate "nothing matched".
    if not state.get("executed") and not state.get("verified_match"):
        state["outcome"] = "abstain"
        if not state.get("abstain_reason"):
            errors = state.get("errors", [])
            state["abstain_reason"] = (
                errors[-1] if errors else "The query never ran, so there is no answer to give."
            )
    elif assessment is None or assessment.should_abstain:
        state["outcome"] = "abstain"
        if not state.get("abstain_reason"):
            findings = state.get("sanity_findings", [])
            serious = [f for f in findings if f.severity == "serious"]
            state["abstain_reason"] = (
                serious[0].message
                if serious
                else "The checks on this result did not pass, so I would rather not "
                "give you a number I cannot stand behind."
            )
    else:
        state["outcome"] = "answer"

    if state["outcome"] == "abstain" and not state.get("suggestions"):
        # Always leave the user somewhere to go. An abstention that offers
        # nothing is a dead end, not an answer.
        state["suggestions"] = sorted(layer.metrics)[:3]

    return state
