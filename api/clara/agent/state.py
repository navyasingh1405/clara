"""The state every node reads and writes."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, TypedDict

from clara.llm.base import Usage
from clara.semantic.compiler import CompiledQuery
from clara.semantic.models import QueryPlan
from clara.trust.confidence import Assessment
from clara.trust.sanity import SanityFinding

Outcome = Literal["answer", "clarify", "abstain", "meta", "out_of_scope"]


@dataclass
class Step:
    """One node's entry in the audit trail.

    Named for what the user controls, not for system internals — these strings
    are what the provenance rail shows, so "Checking the numbers" beats
    "sanity_check_node".
    """

    key: str
    label: str
    status: Literal["running", "done", "skipped", "failed"] = "running"
    detail: str = ""
    duration_ms: float = 0.0
    started_at: float = field(default_factory=time.perf_counter)

    def finish(self, status: str = "done", detail: str = "") -> Step:
        self.status = status  # type: ignore[assignment]
        self.detail = detail or self.detail
        self.duration_ms = round((time.perf_counter() - self.started_at) * 1000, 1)
        return self

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "status": self.status,
            "detail": self.detail,
            "duration_ms": self.duration_ms,
        }


@dataclass
class Clarification:
    """A question Clara asks instead of guessing.

    Silently coercing an ambiguous question into one interpretation is the exact
    failure this product exists to prevent, so this is a first-class outcome
    rather than an error path.
    """

    question: str
    options: list[dict[str, str]]
    dimension_pair: tuple[str, str]


class AgentState(TypedDict, total=False):
    # input
    question: str
    session_id: str
    conversation_history: list[dict[str, str]]
    as_of: date

    # working
    intent: str
    retrieved: list[dict[str, Any]]
    retrieval_score: float
    unmatched_terms: list[str]
    plan: QueryPlan | None
    compiled: CompiledQuery | None
    sql: str
    rows: list[dict[str, Any]]
    columns: list[str]
    row_count: int
    used_raw_sql: bool
    verified_match: bool
    executed: bool
    error_kind: str

    # trust
    sanity_findings: list[SanityFinding]
    confidence: Assessment | None

    # output
    outcome: Outcome
    narration: str
    chart: dict[str, Any] | None
    clarification: Clarification | None
    abstain_reason: str
    suggestions: list[str]

    # bookkeeping
    steps: list[Step]
    retry_count: int
    errors: list[str]
    usage: Usage
    duration_ms: float
