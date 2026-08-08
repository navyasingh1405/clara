"""FastAPI application (SPEC §11)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from clara.agent.runner import get_retriever, resolve_as_of, run
from clara.appdb import app_db
from clara.auth.demo import demo_credentials, ensure_demo_account
from clara.auth.routes import router as auth_router
from clara.config import settings
from clara.data.routes import router as data_router
from clara.safety.executor import executor
from clara.semantic.loader import SemanticLayerError, get_semantic_layer


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # The semantic layer is validated at boot. Refusing to start beats starting
    # with a metric that quietly lost a filter.
    get_semantic_layer()
    get_retriever()
    # The app is still useful without a database — the dictionary, the semantic
    # layer and every guard still work, and the error a user gets when they ask
    # a question names the fix.
    with suppress(Exception):
        await executor.connect()
    # Idempotent, so a fresh clone needs no separate migration step.
    with suppress(Exception):
        await app_db.migrate()
        await ensure_demo_account()
    yield
    await executor.close()
    await app_db.close()


app = FastAPI(title="Clara", version="0.1.0", lifespan=lifespan)

# allow_credentials with an explicit origin list, never "*": the session cookie
# has to ride along, and a wildcard origin with credentials is both rejected by
# browsers and wrong.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(data_router)


class AskRequest(BaseModel):
    question: str
    session_id: str = "anonymous"
    resolved_dimension: str | None = None


async def _stream(
    question: str, session_id: str, resolved: str | None
) -> AsyncIterator[dict[str, str]]:
    async for event in run(question, session_id=session_id, resolved_dimension=resolved):
        yield {"event": event["type"], "data": json.dumps(event["payload"], default=str)}


@app.get("/api/health")
async def health() -> dict[str, Any]:
    layer = get_semantic_layer()
    freshness = await resolve_as_of()
    database_ok = True
    try:
        await executor.execute("SELECT 1", enforce_cost_gate=False)
    except Exception:
        database_ok = False

    return {
        "status": "ok",
        "llm_provider": settings.clara_llm,
        "planner_model": settings.clara_planner_model,
        "has_anthropic_key": settings.has_anthropic_key,
        "database": "connected" if database_ok else "unreachable",
        "semantic_layer": layer.summary(),
        "data_through": freshness.isoformat(),
    }


@app.get("/api/ask")
async def ask_get(
    question: str = Query(..., min_length=2, max_length=500),
    session_id: str = "anonymous",
    resolved_dimension: str | None = None,
) -> EventSourceResponse:
    """SSE endpoint for the browser.

    A GET, because the native EventSource API cannot issue a POST. The POST form
    below exists for curl and for anything scripting the API.
    """
    return EventSourceResponse(_stream(question, session_id, resolved_dimension))


@app.post("/api/ask")
async def ask_post(request: AskRequest) -> EventSourceResponse:
    return EventSourceResponse(
        _stream(request.question, request.session_id, request.resolved_dimension)
    )


@app.get("/api/semantic")
async def semantic_dictionary() -> dict[str, Any]:
    """The data dictionary. Doubles as documentation of the semantic layer."""
    layer = get_semantic_layer()
    freshness = await resolve_as_of()

    return {
        "summary": layer.summary(),
        "data_through": freshness.isoformat(),
        "metrics": [
            {
                "name": name,
                "label": m.label,
                "description": " ".join(m.description.split()),
                "synonyms": m.synonyms,
                "type": m.type,
                "format": m.format,
                "sql": " ".join(m.sql.split()),
                "entity": m.entity,
                "dimensions": m.available_dimensions,
                "caveats": [" ".join(c.split()) for c in m.caveats],
                "owner": m.owner,
                "verified_by": m.verified_by,
            }
            for name, m in sorted(layer.metrics.items())
        ],
        "dimensions": [
            {
                "name": name,
                "label": d.label,
                "description": " ".join(d.description.split()),
                "synonyms": d.synonyms,
                "type": d.type,
                "sql": " ".join(d.sql.split()),
                "values": d.values,
                "entities": d.entities,
                "ambiguous_with": d.disambiguate_against,
                "caveats": [" ".join(c.split()) for c in d.caveats],
            }
            for name, d in sorted(layer.dimensions.items())
        ],
        "verified_queries": [
            {
                "question": v.question,
                "variants": v.question_variants,
                "approved_by": v.approved_by,
                "approved_at": v.approved_at.isoformat(),
            }
            for v in layer.verified_queries
        ],
    }


@app.get("/api/demo")
async def demo() -> dict[str, Any]:
    """Credentials for the published demo, or null when demo mode is off."""
    return {"credentials": demo_credentials()}


@app.get("/api/suggestions")
async def suggestions() -> dict[str, Any]:
    """The empty state is a working surface, not decoration.

    A blank input is the main reason tools like this go unused: people do not
    know what they are allowed to ask. These are grouped so the shape of the
    data is visible at a glance — including the two that deliberately trigger a
    clarification and an abstention.
    """
    return {
        "groups": [
            {
                "theme": "Revenue",
                "questions": [
                    "What was net revenue by month?",
                    "Net revenue by acquisition channel",
                ],
            },
            {
                "theme": "Customers and orders",
                "questions": [
                    "How many orders did we get each month?",
                    "What is our average order value by segment?",
                ],
            },
            {
                "theme": "Products",
                "questions": [
                    "Top 10 products by revenue",
                    "Units sold by category",
                ],
            },
            {
                "theme": "Try to break it",
                "questions": [
                    "Show me sales by region",
                    "What is our engagement score?",
                ],
            },
        ]
    }


@app.get("/api/semantic/health")
async def semantic_health() -> dict[str, Any]:
    try:
        layer = get_semantic_layer()
    except SemanticLayerError as exc:
        return {"ok": False, "problems": exc.problems}
    return {"ok": True, **layer.summary()}
