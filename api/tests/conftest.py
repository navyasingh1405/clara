from __future__ import annotations

from datetime import date

import pytest

from clara.semantic.loader import load_semantic_layer
from clara.semantic.registry import SemanticLayer

# The seed data's last day. Relative windows anchor here rather than to today,
# so the same plan compiles to the same SQL on any day the suite runs.
AS_OF = date(2026, 7, 26)


@pytest.fixture(scope="session")
def layer() -> SemanticLayer:
    return load_semantic_layer()


@pytest.fixture(scope="session")
def as_of() -> date:
    return AS_OF
