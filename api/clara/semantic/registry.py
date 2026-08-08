"""In-memory view of the semantic layer, with lookup and synonym resolution."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from clara.semantic.models import Dimension, Entity, Metric, VerifiedQuery


class UnknownReference(KeyError):
    """A plan named something the semantic layer does not define.

    This is not an incidental error — it is the mechanism that makes a
    hallucinated column impossible to execute, and it is a primary source of
    correct abstention (SPEC §7). The message carries suggestions so the
    abstention can tell the user what Clara *can* answer.
    """

    def __init__(self, kind: str, name: str, suggestions: list[str]) -> None:
        self.kind = kind
        self.name = name
        self.suggestions = suggestions
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
        super().__init__(f"No {kind} named '{name}' is defined in the semantic layer.{hint}")


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if t}


@dataclass
class SemanticLayer:
    entities: dict[str, Entity] = field(default_factory=dict)
    metrics: dict[str, Metric] = field(default_factory=dict)
    dimensions: dict[str, Dimension] = field(default_factory=dict)
    verified_queries: list[VerifiedQuery] = field(default_factory=list)

    # -- lookup ------------------------------------------------------------

    def metric(self, name: str) -> Metric:
        try:
            return self.metrics[name]
        except KeyError:
            raise UnknownReference("metric", name, self._near(name, self.metrics)) from None

    def dimension(self, name: str) -> Dimension:
        try:
            return self.dimensions[name]
        except KeyError:
            raise UnknownReference("dimension", name, self._near(name, self.dimensions)) from None

    def entity(self, name: str) -> Entity:
        try:
            return self.entities[name]
        except KeyError:
            raise UnknownReference("entity", name, self._near(name, self.entities)) from None

    def _near(self, name: str, pool: Mapping[str, Any]) -> list[str]:
        """Cheap lexical neighbours, for a message that helps rather than scolds."""
        wanted = _tokens(name)
        scored = [
            (len(wanted & _tokens(candidate)), candidate)
            for candidate in pool
            if wanted & _tokens(candidate)
        ]
        scored.sort(reverse=True)
        return [name for _, name in scored[:3]]

    # -- discovery ---------------------------------------------------------

    def dimensions_for(self, metric_names: list[str]) -> list[str]:
        """Dimensions valid for *every* metric named. Slicing by something one
        metric supports and another does not is not a partial answer, it is a
        different question."""
        available: set[str] | None = None
        for name in metric_names:
            allowed = set(self.metric(name).available_dimensions)
            available = allowed if available is None else (available & allowed)
        return sorted(available or set())

    def search_terms(self) -> dict[str, set[str]]:
        """Every name and synonym in the layer, for the no-match-anywhere signal
        that feeds confidence scoring."""
        terms: dict[str, set[str]] = {}
        for name, metric in self.metrics.items():
            terms[name] = _tokens(name) | _tokens(metric.label)
            for syn in metric.synonyms:
                terms[name] |= _tokens(syn)
        for name, dim in self.dimensions.items():
            terms[name] = _tokens(name) | _tokens(dim.label)
            for syn in dim.synonyms:
                terms[name] |= _tokens(syn)
        return terms

    def covers_any_term(self, question: str) -> bool:
        asked = _tokens(question)
        return any(asked & terms for terms in self.search_terms().values())

    def ambiguous_pairs(self) -> list[tuple[str, str]]:
        """Dimension pairs that must trigger a clarifying question rather than a
        guess. Silently coercing an ambiguous question into one interpretation is
        the exact failure this product exists to prevent (SPEC §18)."""
        pairs: set[tuple[str, str]] = set()
        for name, dim in self.dimensions.items():
            for other in dim.disambiguate_against:
                pairs.add((min(name, other), max(name, other)))
        return sorted(pairs)

    def known_tables(self) -> set[str]:
        """Every table the semantic layer can legitimately reach.

        Entity and join tables are the obvious ones. The subtle ones are tables
        that appear only inside a dimension's SQL — `first_touch_channel` reads
        `marketing_touches` in a correlated subquery and is named nowhere else.
        Parsing the fragments is the only way to get this right; a hand-written
        list silently drifts and starts rejecting valid queries.
        """
        from sqlglot import exp, parse_one

        tables: set[str] = set()
        for entity in self.entities.values():
            tables.add(entity.table.lower())
            for join in entity.joins:
                tables.add(join.table.lower())

        fragments = [m.sql for m in self.metrics.values()]
        fragments += [d.sql for d in self.dimensions.values()]
        fragments += [j.on for e in self.entities.values() for j in e.joins]
        fragments += [f for m in self.metrics.values() for f in m.default_filters]

        for fragment in fragments:
            try:
                parsed = parse_one(fragment.strip(), dialect="postgres")
            except Exception:
                continue
            if parsed is None:
                continue
            for node in parsed.find_all(exp.Table):
                if node.name:
                    tables.add(node.name.lower())
        return tables

    def summary(self) -> dict[str, int]:
        return {
            "metrics": len(self.metrics),
            "dimensions": len(self.dimensions),
            "entities": len(self.entities),
            "verified_queries": len(self.verified_queries),
        }
