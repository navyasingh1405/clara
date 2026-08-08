"""Provider selection."""

from __future__ import annotations

from functools import lru_cache

from clara.config import settings
from clara.llm.base import LLMProvider, LLMUnavailable
from clara.llm.mock import MockProvider


@lru_cache(maxsize=1)
def get_provider() -> LLMProvider:
    choice = settings.clara_llm

    if choice == "mock":
        return MockProvider()

    if choice == "anthropic":
        from clara.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider()

    if choice == "litellm":
        # The cross-provider escape hatch (SPEC §3). Kept out of the core
        # dependencies because it is only needed to route to a non-Anthropic
        # model, and pulling it in would slow every clone-and-run.
        try:
            import litellm  # noqa: F401
        except ImportError:
            raise LLMUnavailable(
                "CLARA_LLM=litellm needs the optional dependency. Install it with "
                "`uv sync --extra providers`, or use CLARA_LLM=anthropic."
            ) from None
        from clara.llm.litellm_provider import LiteLLMProvider

        return LiteLLMProvider()

    raise LLMUnavailable(f"Unknown CLARA_LLM value: {choice!r}")


def reset_provider() -> None:
    """Tests switch providers between cases."""
    get_provider.cache_clear()
