# Decisions

Every architectural choice not already fixed by `SPEC.md`, with a one-line
justification. Newest at the bottom of each section.

## Deviations from the spec

| Decision | Why |
|---|---|
| **Planner is `claude-opus-5`, not `claude-sonnet-4-6`** | The QueryPlan depends on schema-guaranteed structured output. `claude-sonnet-4-6` is not on Anthropic's supported-models list for `output_config.format` / strict tool use; Opus 5 is. Without it the compiler's "the model cannot hallucinate a column" guarantee leans on prompt compliance instead of the API. |
| **No `temperature=0` on the planner** | §8 specifies temperature 0 for `plan_query`, but `claude-opus-5` rejects `temperature`, `top_p` and `top_k` with a 400. Determinism is pursued through `output_config.effort` and a tight prompt instead. |
| **Planner `max_tokens` sized for thinking, not just the plan** | Thinking is on by default on `claude-opus-5` and `max_tokens` caps thinking plus response text together. A budget sized around the QueryPlan JSON alone truncates mid-plan. |
| **Next.js pinned to 15.5** | `create-next-app@latest` installs 16.x. The spec pins 15, so it was downgraded rather than silently substituted. |
| **14 seed tables, not 20** | The 14 chosen tables carry all ten §6 traps. The other six added row count without adding a failure mode worth evaluating. |

## Trims for the MVP

Scope agreed with the user: SPEC Phases 0–4 plus a lean eval harness. No deploy,
no Phase 6.

| Cut | Replacement | Why |
|---|---|---|
| Self-hosted Langfuse | Structured JSON traces per run, rendered in-app; Langfuse kept behind `LANGFUSE_ENABLED` | A second compose service and its own Postgres is a large setup tax for a local showcase. Runs stay fully auditable. |
| `bge-reranker-v2-m3` cross-encoder | Hybrid retrieval without the rerank stage, behind a `Reranker` interface | ~2GB CPU model download. Over a corpus of ~25 metric and dimension docs, fusion carries most of the benefit; the interface means the reranker drops in unchanged later. |
| `sentence-transformers` as a core dependency | Dependency-free hashing embedder by default; real encoder via `uv sync --extra embeddings` | `sentence-transformers` pulls torch (~2.5GB). A clone-and-run showcase should not require that before the first question can be asked. |
| `litellm` as a core dependency | Optional `--extra providers`; the provider raises a clear install message | Only needed to route to a non-Anthropic model, which is the cross-model comparison chart — itself cut. |
| Cross-model cost-vs-accuracy chart | — | Needs a second provider's API key. |
| Deploy (Vercel / Fly / Neon) | `make dev` | Out of MVP scope. |
| Phase 6 (follow-ups, drill-down, history, saved questions, exports, RLS) | — | Out of MVP scope. |

## Direction change: self-serve platform

The spec (§16) called for a public demo with **no signup and no API key** —
"every gate you add loses most of your visitors". That was superseded by a
request to ship this to companies as a self-serve platform, which necessarily
means accounts.

The tension is resolved rather than ignored: there is a real sign-in, and the
landing page **publishes working demo credentials**, so a curious visitor still
pays nothing to look. `CLARA_DEMO_ACCOUNT=false` turns that off for any
deployment holding real data.

| Decision | Why |
|---|---|
| Argon2id, hashed session tokens, httpOnly SameSite=Lax cookies | The boring correct choices. A dummy hash is verified on unknown emails so the login form is not an account-enumeration oracle. |
| Accounts in a separate schema on a separate pool | The analytics role has no grants on `clara_app`, so a generated query cannot reach a password hash by construction rather than by filtering. |
| CSV identifiers are **rebuilt**, not escaped | Column names reach DDL. Reducing them to `[a-z0-9_]` and re-checking against a strict pattern before interpolation is safer than trusting an escape function, and the original name is kept as a display label so nothing is lost. |
| Type inference is conservative | A column becomes numeric only if every non-empty value parses. Guessing wrong and silently dropping rows is exactly the quiet wrongness this product exists to prevent. |
| Uploaded tables are not immediately askable | The table loads, but no metric defines what its columns mean, so Clara abstains until one is written. Auto-generating metrics would mean inventing business definitions nobody reviewed. |
| Landing page animates | The app stays still by design; the landing page is allowed motion, under the same rule — every animation shows something. The hero replays recorded pipeline runs, including the two where Clara refuses. |

## Implementation choices

| Choice | Why |
|---|---|
| Postgres on host port **5433** | Avoids colliding with a local Postgres already on 5432. |
| `default_transaction_read_only = on` set on the `clara_readonly` role | Makes the read-only guarantee a server-side property of the role, not a client-side convention. Application checks are defense in depth on top. |
| `ALTER DEFAULT PRIVILEGES ... GRANT SELECT` in `00-init.sql` | Tables created later by the seed script inherit SELECT and nothing else, so the guarantee holds as the schema grows. |
| Mock LLM provider is the **default** | The pipeline, compiler, safety suite, evals and UI must be demonstrable with no API key and no spend. A key upgrades the experience; it is not a prerequisite for seeing it work. |
| `settings` reads `.env.example` as a fallback env file | A fresh clone runs before the user has copied `.env`, and the example holds only non-secret defaults. |
| mypy strict scoped to `semantic/`, `safety/`, `trust/` | These are the modules where a type error is a wrong number or an unsafe query rather than a cosmetic bug. |
| `.env.example` listed BEFORE `.env` in the settings config | pydantic-settings gives later env files priority. The intuitive order silently makes the example override everything the user configures. |
| The read-only pool records its event loop and rebuilds on mismatch | asyncpg pools bind to one loop. Without this the failure is "attached to a different loop", which names the symptom and not the cause. |
| Embedded Postgres copies IANA timezone data from `tzdata` | The Windows `pgserver` build ships timezone abbreviations but not the compiled zone files, so `AT TIME ZONE 'America/New_York'` fails — breaking every metric, since every time dimension converts before truncating. |
| Retrieval runs in-process, not in pgvector | The corpus is ~25 documents. Standing up a vector store and a 2.5GB encoder to rank twenty-five short documents is machinery without benefit; the `Retriever` interface means a dense index drops in when the layer grows. |
