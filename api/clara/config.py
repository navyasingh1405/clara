"""Application settings, read once from the environment at import time."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# api/clara/config.py -> api/clara -> api -> repo root
REPO_ROOT = Path(__file__).resolve().parents[2]
SEMANTIC_DIR = REPO_ROOT / "semantic"
SEED_DIR = REPO_ROOT / "seed"
EVAL_RESULTS_DIR = REPO_ROOT / "evals" / "results"

LLMProvider = Literal["mock", "anthropic", "litellm"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Order matters and is the opposite of the intuitive one: pydantic-settings
        # gives LATER files priority, so the example goes first as the baseline
        # and the user's real .env overrides it. Reversing these makes a fresh
        # clone work while silently ignoring everything the user configures.
        env_file=(REPO_ROOT / ".env.example", REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://clara:clara@localhost:5433/clara"
    readonly_database_url: str = (
        "postgresql+asyncpg://clara_readonly:clara_readonly@localhost:5433/clara"
    )
    clara_schema: str = "public"

    # Local development: relaxes the Secure flag on the session cookie, because
    # localhost is plain HTTP and a Secure cookie would silently never be set.
    # Must be false anywhere reachable over a network.
    clara_dev_mode: bool = True

    # Where uploaded datasets land. Separate from the modelled analytics tables
    # so a customer's own data is never confused with the seeded demo.
    clara_upload_schema: str = "public"
    clara_max_upload_mb: int = 25

    # Creates a demo account whose credentials the landing page publishes.
    # MUST be false for any deployment holding real data — a published password
    # on a real workspace is a door, not a demo.
    clara_demo_account: bool = True

    # Start a real PostgreSQL in-process instead of using Docker. Same server,
    # same SQL, same read-only role — it exists so a machine where Docker
    # Desktop will not start can still run the whole thing.
    clara_local_db: bool = False

    # `mock` is the default on purpose: the whole pipeline must be runnable,
    # demonstrable and testable with no API key and no spend.
    clara_llm: LLMProvider = "mock"
    anthropic_api_key: str = ""

    # The planner needs schema-guaranteed structured output for the QueryPlan.
    # claude-sonnet-4-6 does not support structured outputs, which is why this
    # is not the Sonnet tier. See DECISIONS.md.
    clara_planner_model: str = "claude-opus-5"
    clara_cheap_model: str = "claude-haiku-4-5"
    # Reasoning depth. NOTE: claude-opus-5 rejects temperature/top_p/top_k with a
    # 400, so effort plus a tight prompt is how planner determinism is pursued.
    clara_planner_effort: Effort = "medium"

    clara_statement_timeout_ms: int = 15_000
    clara_row_limit: int = 10_000
    clara_max_explain_cost: float = 5_000_000.0
    clara_max_repairs: int = 3

    clara_session_query_cap: int = 100
    clara_session_spend_cap_usd: float = 1.00

    clara_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    clara_retrieval_top_k: int = 8
    clara_retrieval_score_floor: float = 0.25
    clara_verified_match_threshold: float = 0.92

    clara_confidence_high: float = 0.75
    clara_confidence_medium: float = 0.45

    langfuse_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = ""

    @property
    def has_anthropic_key(self) -> bool:
        return bool(self.anthropic_api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
