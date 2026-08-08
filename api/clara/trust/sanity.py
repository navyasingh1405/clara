"""Result-level sanity checks (SPEC §9).

These run on the numbers that came back, not on the query that produced them.
The distinction matters: a query can be syntactically perfect, pass every AST
guard, and still return an impossible figure because of a join the modeller got
wrong. Checking the *result* is the last chance to notice.

Every check is deterministic and explains itself in language a non-technical
reader can act on, because these become the caution banner they see.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from sqlglot import exp, parse_one

from clara.semantic.compiler import CompiledQuery
from clara.semantic.registry import SemanticLayer

Severity = Literal["info", "caution", "serious"]


@dataclass
class SanityFinding:
    check: str
    severity: Severity
    message: str


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def check_result(
    compiled: CompiledQuery,
    rows: list[dict[str, Any]],
    row_limit: int,
    data_range: tuple[date, date] | None = None,
) -> list[SanityFinding]:
    findings: list[SanityFinding] = []

    # -- 1. no rows -------------------------------------------------------
    # Never render this as a zero. "No rows matched" and "the answer is zero"
    # are different facts, and conflating them is how a filter bug becomes a
    # confident business conclusion (SPEC §18).
    if not rows:
        findings.append(
            SanityFinding(
                "empty_result",
                "caution",
                "No rows matched these filters. That is not the same as a value of "
                "zero — it means nothing in the data met the conditions.",
            )
        )
        return findings

    # -- 2. truncation ----------------------------------------------------
    if len(rows) >= row_limit:
        findings.append(
            SanityFinding(
                "truncated",
                "serious",
                f"The result hit the {row_limit:,} row cap, so this is a partial "
                "answer. Narrow the question or add a filter.",
            )
        )

    for metric in compiled.metrics:
        values = [v for v in (_numeric(row.get(metric.name)) for row in rows) if v is not None]

        # -- 3. all null --------------------------------------------------
        if not values:
            findings.append(
                SanityFinding(
                    "all_null",
                    "serious",
                    f"Every value for {metric.label} came back empty, which usually "
                    "means a join matched nothing.",
                )
            )
            continue

        # -- 4. impossible sign -------------------------------------------
        if metric.non_negative and min(values) < 0:
            findings.append(
                SanityFinding(
                    "negative_value",
                    "serious",
                    f"{metric.label} came back negative, which should not be possible. "
                    "This points at a problem with the query rather than the business.",
                )
            )

        # -- 5. outliers ---------------------------------------------------
        # Three sigma over the returned series. With the seeded data this is
        # what surfaces the three-day payment outage as a flagged point rather
        # than an unremarked dip.
        if len(values) >= 6:
            mean = statistics.fmean(values)
            spread = statistics.pstdev(values)
            if spread > 0:
                outliers = [v for v in values if abs(v - mean) > 3 * spread]
                if outliers:
                    findings.append(
                        SanityFinding(
                            "outlier",
                            "caution",
                            f"{len(outliers)} point(s) in {metric.label} sit more than "
                            "three standard deviations from the average for this "
                            "series. Worth a look before quoting the trend.",
                        )
                    )

        # -- 6. ratios do not add up ---------------------------------------
        if metric.type == "ratio" and compiled.dimensions:
            findings.append(
                SanityFinding(
                    "ratio_grouped",
                    "info",
                    f"{metric.label} is a ratio, so these values cannot be added "
                    "together — there is no meaningful total row.",
                )
            )

    # -- 7. dates outside the data's real range ---------------------------
    if data_range is not None:
        for dimension in compiled.dimensions:
            if dimension.type != "time":
                continue
            for row in rows:
                raw = row.get(dimension.name)
                if not isinstance(raw, str):
                    continue
                try:
                    value = date.fromisoformat(raw[:10])
                except ValueError:
                    continue
                if value < data_range[0] or value > data_range[1]:
                    findings.append(
                        SanityFinding(
                            "date_out_of_range",
                            "caution",
                            f"A period in this result ({raw[:10]}) falls outside the "
                            f"range the data actually covers "
                            f"({data_range[0]} to {data_range[1]}).",
                        )
                    )
                    break

    return findings


def detect_possible_fanout(sql: str, layer: SemanticLayer) -> SanityFinding | None:
    """Structural check for the raw-SQL fallback path.

    Compiled queries cannot fan out — one-to-many joins are pre-aggregated
    before they are joined, so the bug is unreachable. Raw SQL has no such
    guarantee, so any join to a table the semantic layer declares one-to-many
    is flagged unless it is wrapped in its own aggregation.
    """
    many_tables = {
        join.table
        for entity in layer.entities.values()
        for join in entity.joins
        if join.cardinality == "many"
    }
    if not many_tables:
        return None

    try:
        statement = parse_one(sql, dialect="postgres")
    except Exception:
        return None
    if statement is None:
        return None

    joined_directly: set[str] = set()
    for join in statement.find_all(exp.Join):
        target = join.this
        # A join onto a derived table is already collapsed to the parent grain.
        if isinstance(target, exp.Subquery | exp.Select):
            continue
        if isinstance(target, exp.Alias):
            target = target.this
        if isinstance(target, exp.Table) and target.name.lower() in many_tables:
            joined_directly.add(target.name.lower())

    if len(joined_directly) >= 2:
        names = ", ".join(sorted(joined_directly))
        return SanityFinding(
            "possible_fanout",
            "serious",
            f"This query joins {names} directly. Both have many rows per order, so "
            "the totals are likely multiplied. Treat this number as unverified.",
        )
    return None
