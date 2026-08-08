"""Load and validate the semantic layer from YAML at boot.

Validation is strict and the errors name the file. This artefact encodes the
business's meaning; a typo in it is a wrong number in a board deck, so it is
better to refuse to start than to start with a metric that quietly lost a filter.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from clara.config import SEMANTIC_DIR
from clara.semantic.models import Dimension, Entity, Metric, VerifiedQuery
from clara.semantic.registry import SemanticLayer


class ClaraYamlLoader(yaml.SafeLoader):
    """SafeLoader without YAML 1.1's surprising boolean words.

    YAML 1.1 resolves `on`, `off`, `yes` and `no` to booleans. A join's `on:` key
    therefore parses as the boolean `True` rather than the string "on", and the
    join condition vanishes. Restricting the resolver to `true`/`false` matches
    YAML 1.2, and matches what a person editing this file expects — which
    matters, because the semantic layer is meant to be human-edited.
    """


ClaraYamlLoader.yaml_implicit_resolvers = {
    prefix: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:bool"]
    for prefix, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
ClaraYamlLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
    list("tTfF"),
)


class SemanticLayerError(Exception):
    """One or more problems in the YAML. Every problem is reported at once, so a
    author fixes them in one pass rather than one boot per typo."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        body = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"Semantic layer is invalid ({len(problems)} problem(s)):\n{body}")


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=ClaraYamlLoader)
    except yaml.YAMLError as exc:
        raise SemanticLayerError([f"{path.name}: not valid YAML — {exc}"]) from None
    if not isinstance(data, dict):
        raise SemanticLayerError([f"{path.name}: expected a mapping at the top level"])
    return data


def _load_all(directory: Path, model: type, problems: list[str]) -> list[Any]:
    loaded: list[Any] = []
    if not directory.exists():
        problems.append(f"missing directory: {directory}")
        return loaded

    for path in sorted(directory.glob("*.yml")) + sorted(directory.glob("*.yaml")):
        try:
            loaded.append(model(**_read_yaml(path)))
        except SemanticLayerError as exc:
            problems.extend(exc.problems)
        except ValidationError as exc:
            for err in exc.errors():
                field = ".".join(str(p) for p in err["loc"]) or "(root)"
                problems.append(f"{path.name}: `{field}` — {err['msg']}")
    return loaded


def _check_duplicates(items: list[Any], kind: str, problems: list[str]) -> dict[str, Any]:
    by_name: dict[str, Any] = {}
    for item in items:
        if item.name in by_name:
            problems.append(
                f"duplicate {kind} name '{item.name}' — two definitions would "
                f"silently shadow each other"
            )
        by_name[item.name] = item
    return by_name


def _resolve_joins(entity: Entity, names: list[str]) -> tuple[list[str], list[str]]:
    """Expand join names transitively through depends_on.

    Returns (resolved, missing). A name equal to the entity itself is already
    satisfied by the FROM clause.
    """
    resolved: list[str] = []
    missing: list[str] = []
    stack = list(names)
    seen: set[str] = set()

    while stack:
        name = stack.pop(0)
        if name in seen or name == entity.name:
            continue
        seen.add(name)
        join = entity.join_by_name(name)
        if join is None:
            missing.append(name)
            continue
        stack.extend(join.depends_on)
        resolved.append(name)

    return resolved, missing


def validate(layer: SemanticLayer) -> list[str]:
    """Cross-reference checks that a single file cannot make on its own."""
    problems: list[str] = []

    for entity in layer.entities.values():
        for join in entity.joins:
            for dep in join.depends_on:
                if dep != entity.name and entity.join_by_name(dep) is None:
                    problems.append(
                        f"entity '{entity.name}': join '{join.name}' depends on "
                        f"'{dep}', which is not a join on this entity"
                    )

    for metric in layer.metrics.values():
        metric_entity = layer.entities.get(metric.entity)
        if metric_entity is None:
            problems.append(f"metric '{metric.name}': entity '{metric.entity}' is not defined")
            continue

        _, missing = _resolve_joins(metric_entity, metric.required_joins)
        for name in missing:
            problems.append(
                f"metric '{metric.name}': required join '{name}' is not defined on "
                f"entity '{entity.name}'"
            )

        for dim_name in metric.available_dimensions:
            dim = layer.dimensions.get(dim_name)
            if dim is None:
                problems.append(
                    f"metric '{metric.name}': available_dimensions names "
                    f"'{dim_name}', which is not a defined dimension"
                )
            elif metric.entity not in dim.entities:
                problems.append(
                    f"metric '{metric.name}' sits on entity '{metric.entity}', but "
                    f"dimension '{dim_name}' is only available on "
                    f"{dim.entities} — it cannot slice this metric"
                )

    for dim in layer.dimensions.values():
        for entity_name in dim.entities:
            dim_entity = layer.entities.get(entity_name)
            if dim_entity is None:
                problems.append(f"dimension '{dim.name}': entity '{entity_name}' is not defined")
                continue
            _, missing = _resolve_joins(dim_entity, dim.required_joins)
            for name in missing:
                problems.append(
                    f"dimension '{dim.name}': required join '{name}' is not defined "
                    f"on entity '{entity_name}'"
                )

        for other in dim.disambiguate_against:
            if other not in layer.dimensions:
                problems.append(
                    f"dimension '{dim.name}': disambiguate_against names '{other}', "
                    f"which is not a defined dimension"
                )
            elif not dim.disambiguation_question.strip():
                problems.append(
                    f"dimension '{dim.name}' declares an ambiguity but has no "
                    f"`disambiguation_question` — Clara would detect the ambiguity "
                    f"and have nothing to ask"
                )

    return problems


def load_semantic_layer(directory: Path | None = None) -> SemanticLayer:
    root = directory or SEMANTIC_DIR
    problems: list[str] = []

    entities = _load_all(root / "entities", Entity, problems)
    dimensions = _load_all(root / "entities" / "dimensions", Dimension, problems)
    metrics = _load_all(root / "metrics", Metric, problems)
    verified = _load_all(root / "verified_queries", VerifiedQuery, problems)

    layer = SemanticLayer(
        entities=_check_duplicates(entities, "entity", problems),
        metrics=_check_duplicates(metrics, "metric", problems),
        dimensions=_check_duplicates(dimensions, "dimension", problems),
        verified_queries=verified,
    )

    problems.extend(validate(layer))
    if problems:
        raise SemanticLayerError(problems)
    return layer


_cached: SemanticLayer | None = None


def get_semantic_layer() -> SemanticLayer:
    """Loaded once per process, at first use."""
    global _cached
    if _cached is None:
        _cached = load_semantic_layer()
    return _cached
