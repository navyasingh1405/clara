"""Deterministic confidence scoring (SPEC §9).

**The model is never asked how confident it is.** Self-reported LLM confidence
is poorly calibrated — a model that hallucinated a column will report high
confidence in the hallucination, because the same faulty reasoning produces both.
Every input below is an observable fact about what happened: whether a human had
approved this query, how well retrieval matched, how many repairs were needed,
whether the result passed its sanity checks.

The output is a score, a level, and the list of signals that produced it — so the
tooltip in the UI can say *why*, and so a bad call can be argued with.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from clara.config import settings
from clara.trust.sanity import SanityFinding

Level = Literal["verified", "high", "medium", "low"]

# Ordered worst to best, so a cap is `min()` over this ordering.
_RANK: dict[Level, int] = {"low": 0, "medium": 1, "high": 2, "verified": 3}


@dataclass
class Signal:
    name: str
    detail: str
    delta: float = 0.0
    cap: Level | None = None


@dataclass
class Assessment:
    score: float
    level: Level
    signals: list[Signal] = field(default_factory=list)

    @property
    def headline(self) -> str:
        return {
            "verified": "Verified",
            "high": "High confidence",
            "medium": "Check this one",
            "low": "Not confident",
        }[self.level]

    @property
    def should_abstain(self) -> bool:
        return self.level == "low"

    def explain(self) -> list[dict[str, str]]:
        return [
            {
                "name": s.name,
                "detail": s.detail,
                "effect": (
                    f"caps at {s.cap}"
                    if s.cap
                    else ("no penalty" if s.delta == 0 else f"{s.delta:+.2f}")
                ),
            }
            for s in self.signals
        ]


def _level_for(score: float) -> Level:
    if score >= settings.clara_confidence_high:
        return "high"
    if score >= settings.clara_confidence_medium:
        return "medium"
    return "low"


def score_confidence(
    *,
    verified_match: bool = False,
    plan_resolved: bool = True,
    retrieval_score: float | None = None,
    unmatched_terms: list[str] | None = None,
    repairs_used: int = 0,
    used_raw_sql: bool = False,
    sanity_findings: list[SanityFinding] | None = None,
    empty_result: bool = False,
    execution_failed: bool = False,
) -> Assessment:
    signals: list[Signal] = []
    score = 1.0
    cap: Level = "verified"

    # A query that never ran has no confidence to report. Showing a healthy
    # score beside an abstention is exactly the kind of incoherent trust signal
    # this product exists to avoid.
    if execution_failed:
        return Assessment(
            score=0.0,
            level="low",
            signals=[
                Signal(
                    "execution_failed",
                    "The query did not run, so there is no result to be confident about.",
                    cap="low",
                )
            ],
        )

    # -- a human approved this exact query --------------------------------
    if verified_match:
        signals.append(
            Signal(
                "verified_library",
                "This question matched a query a human reviewed and approved.",
                cap="verified",
            )
        )
        return Assessment(score=1.0, level="verified", signals=signals)

    # Nothing below can exceed "high" — only human approval reaches verified.
    cap = "high"

    # -- every name in the plan resolved ----------------------------------
    if not plan_resolved:
        signals.append(
            Signal(
                "unresolved_plan",
                "The plan referred to a metric or dimension that is not defined.",
                cap="low",
            )
        )
        cap = "low"
    else:
        signals.append(
            Signal(
                "plan_resolved",
                "Every metric and dimension resolved to a definition in the semantic layer.",
            )
        )

    # -- retrieval quality -------------------------------------------------
    if retrieval_score is not None:
        if retrieval_score < settings.clara_retrieval_score_floor:
            score -= 0.25
            signals.append(
                Signal(
                    "weak_retrieval",
                    f"The closest definition scored {retrieval_score:.2f}, below the "
                    f"{settings.clara_retrieval_score_floor:.2f} floor — the question "
                    "may be about something not modelled.",
                    delta=-0.25,
                )
            )
        else:
            signals.append(
                Signal(
                    "retrieval_ok",
                    f"Matched a definition with score {retrieval_score:.2f}.",
                )
            )

    # -- vocabulary the layer has never heard of ---------------------------
    if unmatched_terms:
        penalty = min(0.10 * len(unmatched_terms), 0.20)
        score -= penalty
        signals.append(
            Signal(
                "unknown_terms",
                "No definition anywhere in the semantic layer mentions: "
                + ", ".join(unmatched_terms[:4]),
                delta=-penalty,
            )
        )

    # -- repairs -----------------------------------------------------------
    if repairs_used == 1:
        score -= 0.15
        signals.append(
            Signal("one_repair", "The first attempt failed and was repaired once.", -0.15)
        )
    elif repairs_used >= 2:
        penalty = 0.35 if repairs_used == 2 else 0.50
        score -= penalty
        signals.append(
            Signal(
                "several_repairs",
                f"It took {repairs_used} attempts to produce a query that ran.",
                -penalty,
            )
        )

    # -- raw SQL escape hatch ----------------------------------------------
    if used_raw_sql:
        score -= 0.15
        signals.append(
            Signal(
                "raw_sql",
                "The plan grammar could not express this, so the SQL was written "
                "directly rather than compiled from a definition.",
                delta=-0.15,
                cap="medium",
            )
        )
        cap = "medium" if _RANK["medium"] < _RANK[cap] else cap

    # -- sanity checks -----------------------------------------------------
    findings = sanity_findings or []
    serious = [f for f in findings if f.severity == "serious"]
    caution = [f for f in findings if f.severity == "caution"]

    if serious:
        score -= 0.30
        signals.append(
            Signal(
                "failed_sanity_check",
                serious[0].message,
                delta=-0.30,
                cap="low",
            )
        )
        cap = "low"
    elif caution:
        score -= 0.15
        signals.append(
            Signal(
                "sanity_caution",
                caution[0].message,
                delta=-0.15,
                cap="medium",
            )
        )
        cap = "medium" if _RANK["medium"] < _RANK[cap] else cap
    elif findings:
        signals.append(Signal("sanity_notes", findings[0].message))
    else:
        signals.append(Signal("sanity_passed", "All result checks passed."))

    # -- empty result ------------------------------------------------------
    # Deliberately not a failure. An honest "nothing matched" is a correct
    # answer; it just must never be rendered as a zero.
    if empty_result:
        signals.append(
            Signal(
                "empty_result",
                "The query ran correctly but nothing matched, so there is no number to report.",
                cap="medium",
            )
        )
        cap = "medium" if _RANK["medium"] < _RANK[cap] else cap

    score = max(0.0, min(1.0, score))
    level = _level_for(score)
    if _RANK[cap] < _RANK[level]:
        level = cap

    return Assessment(score=round(score, 3), level=level, signals=signals)
