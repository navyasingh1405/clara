"""FastAPI application. Routes are added as each phase lands."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from clara.config import settings

app = FastAPI(
    title="Clara",
    description="A trustworthy conversational analytics agent",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    """Liveness plus enough configuration to debug a broken environment."""
    return {
        "status": "ok",
        "llm_provider": settings.clara_llm,
        "planner_model": settings.clara_planner_model,
        "has_anthropic_key": settings.has_anthropic_key,
    }
