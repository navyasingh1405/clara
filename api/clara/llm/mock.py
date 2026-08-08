"""A deterministic, keyless LLM provider.

This is not a stub that returns fixed strings. It is a small rule-based planner
that resolves a question against the real semantic layer using the synonyms
already declared there, and emits a real `QueryPlan`. That has three benefits
worth the extra hundred lines:

* **The whole product is demonstrable with no API key and no spend.** Clone,
  seed, run — you get a working answer, a provenance rail and a SQL panel.
* **The suite tests the graph, not the model.** Every node, the repair loop, the
  confidence scoring and the SSE stream are exercised deterministically.
* **Abstention is exercised honestly.** When the rules cannot resolve a question,
  they say so, and Clara abstains — which is exactly the behaviour a real model
  should produce for an undefined metric.

It is intentionally NOT clever. It resolves what the semantic layer declares and
declines everything else, which makes its failures legible.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TypeVar

from pydantic import BaseModel

from clara.llm.base import Completion, LLMProvider, TextCompletion, Tier, Usage
from clara.retrieval.text import phrase_score as _phrase_score
from clara.retrieval.text import tokens as _tokens
from clara.semantic.loader import get_semantic_layer
from clara.semantic.models import (
    Comparison,
    Filter,
    Grain,
    OrderBy,
    QueryPlan,
    TimeRange,
)

T = TypeVar("T", bound=BaseModel)

GRAIN_WORDS: dict[str, Grain] = {
    "daily": "day",
    "day": "day",
    "days": "day",
    "weekly": "week",
    "week": "week",
    "weeks": "week",
    "monthly": "month",
    "month": "month",
    "months": "month",
    "quarterly": "quarter",
    "quarter": "quarter",
    "quarters": "quarter",
    "yearly": "year",
    "annual": "year",
    "annually": "year",
    "year": "year",
    "years": "year",
}

UNIT_WORDS: dict[str, Grain] = {
    "day": "day",
    "days": "day",
    "week": "week",
    "weeks": "week",
    "month": "month",
    "months": "month",
    "quarter": "quarter",
    "quarters": "quarter",
    "year": "year",
    "years": "year",
}


class MockProvider(LLMProvider):
    name = "mock"

    def __init__(self, as_of: date | None = None) -> None:
        self.as_of = as_of or date(2026, 7, 26)

    # -- interface ---------------------------------------------------------

    async def structured(
        self, prompt: str, schema: type[T], tier: Tier = "planner", max_tokens: int = 8000
    ) -> Completion[T]:
        question = self._question_from(prompt)
        usage = Usage(model="mock", input_tokens=len(prompt) // 4, output_tokens=60)

        if schema is QueryPlan or schema is QueryPlanOrRefusal:
            result = self._plan(question)
            return Completion(value=schema.model_validate(result.model_dump()), usage=usage)  # type: ignore[arg-type]

        if schema is IntentDecision:
            return Completion(
                value=schema.model_validate(self._classify(question).model_dump()),  # type: ignore[arg-type]
                usage=usage,
            )

        raise NotImplementedError(f"MockProvider cannot produce {schema.__name__}")

    async def text(
        self, prompt: str, tier: Tier = "cheap", max_tokens: int = 1000
    ) -> TextCompletion:
        # Narration is generated deterministically from the result set by the
        # narrate node when running mock, so this is only a fallback.
        return TextCompletion(text="", usage=Usage(model="mock", input_tokens=len(prompt) // 4))

    # -- rules -------------------------------------------------------------

    @staticmethod
    def _question_from(prompt: str) -> str:
        """The prompt files put the question last, after a QUESTION marker."""
        marker = "## Question"
        if marker in prompt:
            return prompt.rsplit(marker, 1)[-1].strip()
        return prompt.strip()

    def _classify(self, question: str) -> IntentDecision:
        text = question.lower()
        if any(w in text for w in ("what can you", "what can i ask", "which metrics", "help")):
            return IntentDecision(intent="meta")
        if any(w in text for w in ("weather", "joke", "who are you", "capital of")):
            return IntentDecision(intent="out_of_scope")
        return IntentDecision(intent="data_question")

    def _plan(self, question: str) -> QueryPlanOrRefusal:
        layer = get_semantic_layer()
        text = question.lower()

        # -- metric ---------------------------------------------------------
        scored = [
            (_phrase_score(question, [m.name.replace("_", " "), m.label, *m.synonyms]), name)
            for name, m in layer.metrics.items()
        ]
        scored.sort(reverse=True)
        if not scored or scored[0][0] == 0:
            return QueryPlanOrRefusal(
                cannot_express=True,
                reason=(
                    "I could not map this question to any metric defined in the semantic layer."
                ),
            )
        metric_name = scored[0][1]

        # "revenue" alone means net revenue; only say gross when asked.
        if metric_name == "gross_revenue" and "gross" not in text and "before refund" not in text:
            metric_name = "net_revenue"

        metric = layer.metric(metric_name)

        # -- dimensions -----------------------------------------------------
        dimensions: list[str] = []
        for name in metric.available_dimensions:
            dim = layer.dimension(name)
            if _phrase_score(question, [name.replace("_", " "), dim.label, *dim.synonyms]) >= 10:
                dimensions.append(name)

        # A time word implies a time series even without "by date".
        grain: Grain | None = next(
            (g for word, g in GRAIN_WORDS.items() if word in _tokens(question)), None
        )
        if grain and "order_date" in metric.available_dimensions and "order_date" not in dimensions:
            dimensions.append("order_date")

        # Ambiguous pairs are resolved by detect_ambiguity before planning; if
        # both survive to here, keep only the first so the plan stays coherent.
        for left, right in layer.ambiguous_pairs():
            if left in dimensions and right in dimensions:
                dimensions.remove(right)

        dimensions = dimensions[:2]

        # -- filters --------------------------------------------------------
        filters: list[Filter] = []
        for name in metric.available_dimensions:
            dim = layer.dimension(name)
            if name in dimensions:
                continue
            for value in dim.values:
                if value.lower() in text or value.lower().replace("_", " ") in text:
                    filters.append(Filter(field=name, op="=", value=value))
                    break

        # -- time range -----------------------------------------------------
        time_range: TimeRange | None = None
        relative = re.search(
            r"last (\d+|\w+) (day|days|week|weeks|month|months|quarter|quarters|year|years)", text
        )
        if relative:
            raw, unit_word = relative.groups()
            words = {
                "one": 1,
                "two": 2,
                "three": 3,
                "four": 4,
                "five": 5,
                "six": 6,
                "seven": 7,
                "eight": 8,
                "nine": 9,
                "ten": 10,
                "twelve": 12,
            }
            count = int(raw) if raw.isdigit() else words.get(raw, 0)
            if count:
                time_range = TimeRange(kind="relative", last_n=count, unit=UNIT_WORDS[unit_word])
        else:
            year = re.search(r"\b(20\d\d)\b", text)
            if year:
                y = int(year.group(1))
                time_range = TimeRange(kind="absolute", start=date(y, 1, 1), end=date(y, 12, 31))

        # -- comparison -----------------------------------------------------
        comparison: Comparison | None = None
        if "year over year" in text or "yoy" in text or "vs last year" in text:
            comparison = Comparison(kind="year_over_year")
            time_range = time_range or TimeRange(kind="relative", last_n=3, unit="month")
        elif "compared to" in text or "vs previous" in text or "prior period" in text:
            comparison = Comparison(kind="prior_period")
            time_range = time_range or TimeRange(kind="relative", last_n=3, unit="month")

        # -- ordering and limit ---------------------------------------------
        order_by: list[OrderBy] = []
        limit = 1000
        top = re.search(r"top (\d+)", text)
        if top or "biggest" in text or "largest" in text or "best" in text:
            order_by = [OrderBy(field=metric_name, direction="desc")]
            limit = int(top.group(1)) if top else 10
        elif "worst" in text or "smallest" in text or "lowest" in text:
            order_by = [OrderBy(field=metric_name, direction="asc")]
            limit = 10

        return QueryPlanOrRefusal(
            metrics=[metric_name],
            dimensions=dimensions,
            filters=filters,
            time_range=time_range,
            grain=grain,
            order_by=order_by,
            limit=limit,
            comparison=comparison,
        )


# Imported at the bottom to avoid a circular import: these live with the nodes
# that consume them, but the mock needs to recognise them.
from clara.agent.schemas import IntentDecision, QueryPlanOrRefusal  # noqa: E402
