"""LLM provider interface, usage accounting, and prompt loading."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "agent" / "prompts"

Tier = Literal["planner", "cheap"]
T = TypeVar("T", bound=BaseModel)

# USD per million tokens. Used for the per-answer cost shown in the UI —
# surfacing unit economics is itself a signal that the system is being run
# responsibly rather than hopefully.
PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-5": (3.00, 15.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}


@dataclass
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def cost_usd(self) -> float:
        input_rate, output_rate = PRICING.get(self.model, (0.0, 0.0))
        return (self.input_tokens * input_rate + self.output_tokens * output_rate) / 1_000_000

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            model=self.model if self.model == other.model else "mixed",
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
        )


@dataclass
class Completion[TModel: BaseModel]:
    value: TModel
    usage: Usage


@dataclass
class TextCompletion:
    text: str
    usage: Usage


def load_prompt(name: str, **context: Any) -> str:
    """Prompts live in versioned .md files, never as inline strings.

    A prompt is behaviour. Keeping it in a reviewable file means a change to how
    Clara plans shows up in a diff, rather than buried inside a function call.
    """
    path = PROMPTS_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"No prompt named '{name}' at {path}")
    template = path.read_text(encoding="utf-8")
    for key, value in context.items():
        template = template.replace(f"{{{{{key}}}}}", str(value))
    return template


class LLMProvider(ABC):
    """What every node talks to. Swapping providers must not change behaviour
    anywhere else in the graph."""

    name: str

    @abstractmethod
    async def structured(
        self,
        prompt: str,
        schema: type[T],
        tier: Tier = "planner",
        max_tokens: int = 8000,
    ) -> Completion[T]:
        """Return an instance of `schema`, validated.

        The planner path depends on this being schema-guaranteed rather than
        parsed-and-hoped: a plan that does not satisfy the grammar must never
        reach the compiler.
        """

    @abstractmethod
    async def text(
        self, prompt: str, tier: Tier = "cheap", max_tokens: int = 1000
    ) -> TextCompletion: ...


class LLMUnavailable(Exception):
    """The configured provider cannot run — a missing key, a missing package.

    Raised with an actionable message, because this is the error a person hits
    five minutes after cloning the repo.
    """
