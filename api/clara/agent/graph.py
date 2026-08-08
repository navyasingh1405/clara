"""LangGraph assembly.

The flow is cyclic — plan, compile, validate, and on failure repair and try
again — which is what a graph buys over a linear pipeline. Everything else is
sequenced so that the cheap and deterministic checks happen before the expensive
ones: intent routing before retrieval, the verified library before the planner,
ambiguity detection before any planning at all.
"""

from __future__ import annotations

from datetime import date
from functools import partial
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from clara.agent.nodes import execution, planning, presentation, routing
from clara.agent.state import AgentState
from clara.config import settings
from clara.retrieval.hybrid import Retriever
from clara.semantic.registry import SemanticLayer


def _last_step_failed(state: AgentState) -> bool:
    steps = state.get("steps", [])
    return bool(steps) and steps[-1].status == "failed"


# Failures a different plan could plausibly fix. Everything else — the database
# being down, a statement timeout — is infrastructure, and retrying the plan
# just burns three more attempts arriving at the same wall.
REPAIRABLE_ERROR_KINDS = {"invalid_sql"}


def _can_retry(state: AgentState) -> bool:
    if state.get("retry_count", 0) >= settings.clara_max_repairs:
        return False
    kind = state.get("error_kind")
    return kind is None or kind in REPAIRABLE_ERROR_KINDS


# ---------------------------------------------------------------------------
# Edges
# ---------------------------------------------------------------------------


def after_classify(state: AgentState) -> Literal["verified", "finish"]:
    # Pure. A conditional edge decides where to go; it must not write state,
    # because LangGraph does not persist mutations made here. The outcome is set
    # in the classify node itself.
    return "finish" if state.get("outcome") in {"meta", "out_of_scope"} else "verified"


def after_verified(state: AgentState) -> Literal["execute", "retrieve"]:
    # A human already approved this SQL; there is nothing for the planner to add.
    return "execute" if state.get("verified_match") else "retrieve"


def after_ambiguity(state: AgentState) -> Literal["plan", "finish"]:
    return "finish" if state.get("outcome") == "clarify" else "plan"


def after_plan(state: AgentState) -> Literal["compile", "finish"]:
    return "finish" if state.get("outcome") == "abstain" else "compile"


def after_compile(state: AgentState) -> Literal["validate", "repair", "score"]:
    if not _last_step_failed(state):
        return "validate"
    return "repair" if _can_retry(state) else "score"


def after_validate(state: AgentState) -> Literal["execute", "repair", "score"]:
    if not _last_step_failed(state):
        return "execute"
    return "repair" if _can_retry(state) else "score"


def after_execute(state: AgentState) -> Literal["sanity", "repair", "score"]:
    if not _last_step_failed(state):
        return "sanity"
    return "repair" if _can_retry(state) else "score"


def after_repair(state: AgentState) -> Literal["compile", "finish"]:
    return "finish" if state.get("outcome") == "abstain" else "compile"


def after_route(state: AgentState) -> Literal["chart", "finish"]:
    return "chart" if state.get("outcome") == "answer" else "finish"


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def build_graph(
    layer: SemanticLayer, retriever: Retriever, data_range: tuple[date, date] | None = None
) -> Any:
    graph: StateGraph = StateGraph(AgentState)

    graph.add_node("classify", routing.classify_intent)
    graph.add_node(
        "verified", partial(routing.check_verified_library, layer=layer, retriever=retriever)
    )
    graph.add_node("retrieve", partial(routing.retrieve_context, retriever=retriever))
    graph.add_node("ambiguity", partial(routing.detect_ambiguity, layer=layer, retriever=retriever))
    graph.add_node("plan", partial(planning.plan_query, layer=layer))
    graph.add_node("compile", partial(planning.compile_the_plan, layer=layer))
    graph.add_node("validate", partial(planning.validate_the_sql, layer=layer))
    graph.add_node("repair", partial(planning.repair, layer=layer))
    graph.add_node("execute", execution.execute)
    graph.add_node("sanity", partial(execution.sanity_check, layer=layer, data_range=data_range))
    graph.add_node("score", execution.score)
    graph.add_node("route", partial(execution.route_answer, layer=layer))
    graph.add_node("chart", presentation.choose_chart)
    graph.add_node("narrate", presentation.narrate)
    graph.add_node("finish", lambda state: state)

    graph.add_edge(START, "classify")
    graph.add_conditional_edges("classify", after_classify)
    graph.add_conditional_edges("verified", after_verified)
    graph.add_edge("retrieve", "ambiguity")
    graph.add_conditional_edges("ambiguity", after_ambiguity)
    graph.add_conditional_edges("plan", after_plan)
    graph.add_conditional_edges("compile", after_compile)
    graph.add_conditional_edges("validate", after_validate)
    graph.add_conditional_edges("execute", after_execute)
    graph.add_conditional_edges("repair", after_repair)
    graph.add_edge("sanity", "score")
    graph.add_edge("score", "route")
    graph.add_conditional_edges("route", after_route)
    graph.add_edge("chart", "narrate")
    graph.add_edge("narrate", "finish")
    graph.add_edge("finish", END)

    return graph.compile()
