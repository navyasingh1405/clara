"""Anthropic-backed provider.

Two model-specific things matter here and both are easy to get wrong:

* `claude-opus-5` **rejects `temperature`, `top_p` and `top_k` with a 400.** The
  spec's "temperature 0" for planning is not available on this model; reasoning
  depth is controlled with `output_config.effort` instead.

* **Thinking is on by default** on `claude-opus-5`, and `max_tokens` caps
  thinking *plus* response text. A budget sized around the QueryPlan JSON alone
  truncates the response mid-plan, so the planner is given real headroom.
"""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

from clara.config import settings
from clara.llm.base import (
    Completion,
    LLMProvider,
    LLMUnavailable,
    TextCompletion,
    Tier,
    Usage,
)

T = TypeVar("T", bound=BaseModel)


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self) -> None:
        if not settings.has_anthropic_key:
            raise LLMUnavailable(
                "CLARA_LLM=anthropic but ANTHROPIC_API_KEY is empty. Add a key to "
                ".env, or set CLARA_LLM=mock to run the full pipeline without one."
            )
        try:
            from anthropic import AsyncAnthropic
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise LLMUnavailable(f"The anthropic package is not installed: {exc}") from None

        self._client = AsyncAnthropic(api_key=settings.anthropic_api_key)

    def _model(self, tier: Tier) -> str:
        return settings.clara_planner_model if tier == "planner" else settings.clara_cheap_model

    async def structured(
        self, prompt: str, schema: type[T], tier: Tier = "planner", max_tokens: int = 8000
    ) -> Completion[T]:
        model = self._model(tier)
        response = await self._client.messages.parse(
            model=model,
            # Headroom for thinking as well as the answer — see the module note.
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
        )
        parsed = response.parsed_output
        if parsed is None:
            raise LLMUnavailable(
                f"{model} returned no parseable {schema.__name__} "
                f"(stop_reason={response.stop_reason})"
            )
        return Completion(
            value=parsed,
            usage=Usage(
                model=model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            ),
        )

    async def text(
        self, prompt: str, tier: Tier = "cheap", max_tokens: int = 1000
    ) -> TextCompletion:
        model = self._model(tier)
        # `output_config` is newer than the installed SDK's type stubs in some
        # releases, so it goes through extra_body rather than being dropped.
        extra: dict[str, Any] = {}
        if tier == "planner":
            extra["output_config"] = {"effort": settings.clara_planner_effort}

        response = await self._client.messages.create(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
            extra_body=extra or None,
        )
        text = "".join(block.text for block in response.content if block.type == "text")
        return TextCompletion(
            text=text.strip(),
            usage=Usage(
                model=model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            ),
        )
