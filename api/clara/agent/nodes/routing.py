"""Early nodes: classify, check the verified library, retrieve, detect ambiguity."""

from __future__ import annotations

from typing import Any

from clara.agent.schemas import IntentDecision
from clara.agent.state import AgentState, Clarification, Step
from clara.config import settings
from clara.llm.base import load_prompt
from clara.llm.client import get_provider
from clara.retrieval.hybrid import Retriever
from clara.retrieval.text import content_tokens
from clara.semantic.registry import SemanticLayer


def _step(state: AgentState, key: str, label: str) -> Step:
    step = Step(key=key, label=label)
    state.setdefault("steps", []).append(step)
    return step


async def classify_intent(state: AgentState) -> AgentState:
    """Route early and cheaply, on the small model.

    A question about the weather should never reach the planner, and should
    never cost a planner token."""
    step = _step(state, "classify", "Reading the question")
    provider = get_provider()

    prompt = load_prompt("classify_intent", question=state["question"])
    completion = await provider.structured(prompt, IntentDecision, tier="cheap", max_tokens=512)

    intent = completion.value.intent
    state["intent"] = intent
    state["usage"] = state.get("usage", completion.usage) + completion.usage

    # Set here rather than in the conditional edge: edge functions are pure and
    # any state they write is discarded.
    if intent in {"meta", "out_of_scope"}:
        state["outcome"] = intent  # type: ignore[typeddict-item]

    step.finish(detail=intent.replace("_", " "))
    return state


def check_verified_library(
    state: AgentState, layer: SemanticLayer, retriever: Retriever
) -> AgentState:
    """A hit here bypasses the planner entirely.

    This is the only route to the `verified` confidence tier, because it is the
    only case where a human has actually looked at the SQL.
    """
    step = _step(state, "verified", "Checking approved queries")
    match = retriever.match_verified(state["question"], settings.clara_verified_match_threshold)

    if match is None:
        state["verified_match"] = False
        step.finish("skipped", "no approved query matched")
        return state

    index, similarity = match
    verified = layer.verified_queries[index]
    state["verified_match"] = True
    state["sql"] = verified.sql
    step.finish(
        detail=f"matched an approved query ({similarity:.0%}), approved by {verified.approved_by}"
    )
    return state


def retrieve_context(state: AgentState, retriever: Retriever) -> AgentState:
    """Hybrid retrieval over the semantic layer.

    Note what is NOT done: the full schema is never dumped into the prompt. The
    model sees the definitions that plausibly relate to the question, which is
    what retrieval is for."""
    step = _step(state, "retrieve", "Finding relevant definitions")
    hits = retriever.search(state["question"], top_k=settings.clara_retrieval_top_k)

    state["retrieved"] = [
        {
            "name": h.document.name,
            "kind": h.document.kind,
            "label": h.document.label,
            "score": h.score,
        }
        for h in hits
    ]
    state["retrieval_score"] = hits[0].score if hits else 0.0
    state["unmatched_terms"] = retriever.unmatched_terms(state["question"])

    top = ", ".join(h.document.label for h in hits[:3])
    step.finish(detail=f"{len(hits)} candidates — closest: {top}" if hits else "nothing matched")
    return state


def _vocabulary(dimension: Any) -> set[str]:
    """Every content word that evokes a dimension, including its values."""
    parts = [
        dimension.name.replace("_", " "),
        dimension.label,
        *dimension.synonyms,
        *[v.replace("_", " ") for v in dimension.values],
    ]
    return content_tokens(" ".join(parts))


def detect_ambiguity(state: AgentState, layer: SemanticLayer, retriever: Retriever) -> AgentState:
    """Ask rather than guess.

    Deterministic, not a model call. When two dimensions declare each other under
    `disambiguate_against`, the semantic layer has already asserted that both
    readings are defensible — there is no judgement left to make, so a rule that
    fires every time beats a model call that fires most of the time.

    The test is about SHARED vocabulary, not per-dimension scores. "Sales by
    region" is ambiguous precisely because "region" belongs to both billing and
    shipping and picks neither. "Sales by billing region" is not ambiguous,
    because "billing" only belongs to one of them. The same logic catches
    "revenue from paid search", where the shared word is a *value* both
    dimensions can take.
    """
    step = _step(state, "ambiguity", "Checking for ambiguity")
    asked = content_tokens(state["question"])

    for left_name, right_name in layer.ambiguous_pairs():
        left = layer.dimension(left_name)
        right = layer.dimension(right_name)

        left_vocabulary = _vocabulary(left)
        right_vocabulary = _vocabulary(right)
        shared = left_vocabulary & right_vocabulary
        distinguishing = (left_vocabulary ^ right_vocabulary) & asked

        # The question reaches for something both dimensions answer to, and says
        # nothing that picks between them.
        if (asked & shared) and not distinguishing:
            trigger = ", ".join(sorted(asked & shared)[:3])
            state["clarification"] = Clarification(
                question=" ".join(left.disambiguation_question.split()),
                options=[
                    {
                        "value": left.name,
                        "label": left.label,
                        "description": " ".join(left.description.split())[:200],
                    },
                    {
                        "value": right.name,
                        "label": right.label,
                        "description": " ".join(right.description.split())[:200],
                    },
                    {
                        "value": "both",
                        "label": "They are different — show me both",
                        "description": "Answer it twice, once each way, so you can compare.",
                    },
                ],
                dimension_pair=(left.name, right.name),
            )
            state["outcome"] = "clarify"
            step.finish(detail=f"'{trigger}' could mean {left.label} or {right.label}")
            return state

    step.finish("done", "the question maps to one reading")
    return state
