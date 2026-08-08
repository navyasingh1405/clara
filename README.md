# Clara (Conversational analytics agent)

### Conversational analytics you can check

**Non-technical people need numbers from the database. Analysts are a bottleneck. Naive text-to-SQL replaces the bottleneck with a worse problem: a confident, plausible, wrong number.** Clara answers business questions in plain English and makes every answer checkable — or refuses to answer.

![Clara's landing page: a question, the pipeline that answered it step by step, and the confidence score it earned](docs/landing.png)

<p align="center">
  <em>Every answer arrives with the steps that produced it. The rail down the left is coloured by how much to trust the number.</em>
</p>

<p align="center">
  <code>Python 3.12</code> · <code>FastAPI</code> · <code>LangGraph</code> · <code>PostgreSQL</code> · <code>sqlglot</code> · <code>Next.js 15</code> · <code>TypeScript</code> ·
  <strong>148 tests</strong> · <strong>40 hostile SQL inputs rejected</strong>
</p>

---

## Try it

```bash
git clone <this repo> && cd clara
cp .env.example .env
make seed-local        # real PostgreSQL, no Docker required
make dev               # API on :8000, web on :3000
```

Then open <http://localhost:3000> and sign in with:

| | |
|---|---|
| Email | `demo@clara.app` |
| Password | `explore-clara-2026` |

No API key needed. Clara ships with a deterministic planner that runs the entire
pipeline — plan, compile, validate, execute, score, narrate — with no model calls
and no spend. Set `CLARA_LLM=anthropic` and add a key to use the real model.

**Three questions worth asking first:**

| Ask this | What happens | Why it matters |
|---|---|---|
| `What was net revenue by month?` | Answers, with the SQL and the definitions behind it | The straightforward case |
| `Show me sales by region` | **Asks which region you mean** | Billing and delivery region disagree on 6,065 orders |
| `What is our engagement score?` | **Declines**, and suggests what it can answer | No such metric is defined |

The second and third are the product. Anything can answer the first.

---

## The thesis

> The hard problem in text-to-SQL is not generating SQL. It is knowing when the
> SQL is wrong. The dangerous failure mode is a confident, plausible, wrong
> number that a non-technical user pastes into a board deck.

Everything below follows from that. Clara is built to be verifiable first and
impressive second.

---

## Architecture

```mermaid
graph LR
  Q[Question] --> C[classify intent<br/><i>cheap model</i>]
  C --> V[verified library]
  V -->|approved match| X
  V --> R[hybrid retrieval]
  R --> A[detect ambiguity<br/><i>deterministic</i>]
  A -->|two valid readings| CLAR[ask the user]
  A --> P[plan<br/><i>structured output</i>]
  P --> K[<b>compile</b><br/><i>no LLM</i>]
  K --> S[validate<br/><i>sqlglot AST</i>]
  S --> X[execute<br/><i>read-only role</i>]
  S -.error.-> RP[repair ×3] -.-> K
  X --> SC[sanity checks] --> CF[score confidence<br/><i>deterministic</i>] --> RT{route}
  RT -->|low| ABS[abstain]
  RT --> ANS[answer + chart + narration]
```

**The model plans. A compiler compiles.** The LLM never writes SQL on the primary
path — it emits a structured `QueryPlan` naming metrics and dimensions, and a
deterministic compiler turns that into SQL. This is the single most important
decision in the project, and three properties fall out of it:

| Property | Why it holds |
|---|---|
| A hallucinated column cannot execute | Every name resolves against the semantic layer. Unknown names raise instead of compiling — which is where most *correct* abstentions come from. |
| Join fanout is impossible | One-to-many joins are emitted as pre-aggregated derived tables. A refund cannot be multiplied by the line-item count. Not checked afterwards — unreachable. |
| Forgotten filters are impossible | Internal accounts, soft deletes and the legacy status split are injected from the metric definition on every query. |
| Injection has nothing to inject into | Filter values from the model become `exp.Literal` AST nodes. No code path pastes model output into SQL text. |

---

## Confidence is computed, never asked

Clara never asks the model how confident it is. Self-reported confidence is
poorly calibrated in the exact case that matters: a model that hallucinated a
column will rate the hallucination highly, because the same faulty reasoning
produced both the answer and the rating.

Every input is an observable fact about the run:

| Signal | Effect |
|---|---|
| Matched a human-approved query | → `verified` (the only route to that tier) |
| Every plan name resolved | required; failure → `low` |
| Retrieval score below the floor | −0.25 |
| Question uses vocabulary the layer has never seen | up to −0.20 |
| Repairs needed | 1 → −0.15, 2 → −0.35, 3 → −0.50 |
| Raw-SQL escape hatch used | −0.15, capped at `medium` |
| A sanity check failed | serious → `low`, caution → `medium` |
| Query never ran | → `low`, score 0 |

Hover the confidence chip in the UI and it lists exactly which signals fired.

**Operating point:** ≥0.75 high, 0.45–0.75 medium, <0.45 abstain. These are the
starting thresholds and have **not** been calibrated against an eval set yet —
see Known limitations.

---

## The data is deliberately messy

Clean toy data proves nothing. The seeded dataset (~8,000 customers, 40,000
orders, 24 months) contains ten traps, each a real pattern that breaks naive
text-to-SQL. `make seed-local` verifies every one is *statistically live* — not
merely present, but materially changing the answer:

```
PASS  1. Refunds are a separate table
      refunds are 4.2% of gross — ignoring them overstates revenue by $535,130
PASS  2. Last-touch attribution
      5,239 of 8,000 customers have a first touch that differs from utm_source
PASS  3. Soft deletes
      301 deleted customers, 31 archived products still in the tables
PASS  4. Legacy status values
      'complete' = 8,602 orders, 'completed' = 26,383 — filtering one drops the other
PASS  5. Two date columns
      4,969 orders shipped in a different month than they were created
PASS  6. Timezone
      305 orders fall in a different month under America/New_York than UTC
PASS  7. Internal test accounts
      200 internal accounts contribute $329,910 of fake revenue
PASS  8. NULLs that matter
      33,640 of 40,000 orders have no discount code — an inner join drops them
PASS  9. Stale denormalised column
      orders.total disagrees with SUM(order_items.line_total) on 11,279 orders
PASS 10. Ambiguous region
      6,065 shipments went to a different region than the customer's billing region
```

There is also a genuine anomaly: a three-day payment outage in February 2026 that
the outlier check flags without being told about it.

---

## Safety

Four layers, in order:

1. **The Postgres role.** Queries run as `clara_readonly` — `SELECT` only,
   `default_transaction_read_only`, 15s statement timeout. If every application
   check below were deleted, a write would still be refused.
2. **AST validation via sqlglot.** Never regex. Root must be `SELECT`; no
   DDL/DML anywhere in the tree; single statement; schema allowlist; no `pg_*`
   or `information_schema`; function allowlist.
3. **Injected guards.** A `LIMIT` is always present; the standard exclusion
   filters always apply.
4. **Cost gate and timeouts.** `EXPLAIN` before executing, and refuse an
   expensive query with a useful message rather than hanging.

Accounts and sessions live in a **separate schema on a separate connection
pool**. The analytics role has no grants there, so a generated query cannot
reach a password hash by construction.

The suite includes 40 hostile inputs — stacked statements, CTE-wrapped writes,
`COPY ... TO PROGRAM`, comment-obfuscated system-table access, unicode
homoglyphs — and asserts every one is rejected.

---

## What is verified

```
148 tests passing
 40 hostile SQL inputs, all rejected
 96% coverage on the compiler, plus a Hypothesis property test
 10 traps proven live against 40,000 seeded orders
 16 integration tests against real PostgreSQL
```

The integration tests assert things that matter rather than that code runs — for
example, that the naive fanout query inflates refunds by more than 50% compared
to the compiled one, which is what makes the pre-aggregation worth its
complexity.

---

## Known limitations

The most useful section in this document. Nothing here is hidden.

**Not built**
- **No eval harness.** This is the biggest gap. There are no accuracy numbers,
  no silent-wrong-answer rate, and the confidence thresholds above are
  uncalibrated guesses. Everything the README claims about *correctness* is
  demonstrated by unit and integration tests, not by a labelled question set.
- **No follow-up questions.** Each question is answered standalone; `resolve_followup` is not implemented.
- **No raw-SQL fallback.** `cannot_express` leads to abstention rather than to
  the marked, confidence-capped escape hatch the design allows for.
- **No deploy.** Local only.

**Auth is minimal.** Argon2id hashing, hashed session tokens and httpOnly
cookies are correct, but there is **no email verification, password reset, MFA,
rate limiting, or audit logging**. Do not put real customer data behind it as-is.

**Uploaded data is not yet askable.** A CSV upload creates a real table and shows
you the inferred schema, but nobody has said what its columns *mean* — so Clara
abstains on questions about it until a metric is defined. That is the correct
behaviour rather than a bug, but it means the self-serve loop is not closed.

**Retrieval is in-process.** BM25 plus character-trigram cosine over ~25
documents, fused by reciprocal rank. No pgvector, no cross-encoder reranker.
Justified at this corpus size; it will need replacing as the layer grows.

**Ambiguity detection is lexical.** It fires when a question's vocabulary
overlaps two mutually-disambiguating dimensions and nothing distinguishes them.
Precise for the cases it knows about, and blind to ambiguity nobody declared.

**Metric coverage is narrow.** Ten metrics and nine dimensions across two
entities. Net revenue cannot be broken down by product — refunds are recorded
against the order, so attributing them to a SKU is undefined. Clara says so
rather than inventing an allocation.

**The mock planner is keyword-based.** It resolves real synonyms from the
semantic layer and emits real plans, which is what makes the keyless demo
honest. It is not a language model and will decline questions phrased unusually.

---

## Deviations from the spec

| Decision | Why |
|---|---|
| Planner is `claude-opus-5`, not `claude-sonnet-4-6` | Sonnet 4.6 does not support structured outputs, which the QueryPlan contract depends on. |
| No `temperature=0` on the planner | `claude-opus-5` rejects sampling parameters with a 400. Determinism comes from `effort` and a tight prompt. |
| Ambiguity detection and chart choice are deterministic | Both are fully determined by data the system already has. A rule fires every time; a model call would not. |
| Auth exists at all | §16 specified no signup. Superseded by the request to build a self-serve platform. |
| Embedded Postgres option | Docker Desktop's engine would not start on the development machine, which blocked the entire data path. |

`DECISIONS.md` records every architectural choice, including the trims.

---

## Running it

| Command | What it does |
|---|---|
| `make seed-local` | Embedded PostgreSQL + schema + seed data (no Docker) |
| `make seed` | Same, using `docker compose` |
| `make dev` | API and web together |
| `make test` | The full suite |
| `make lint` / `make typecheck` | ruff / mypy (strict on the compiler and safety layer) |

**Requirements:** Python 3.12 (provisioned by `uv`), Node 22.

---

## Repository

```
api/clara/
  semantic/     models, loader, registry, and the COMPILER
  safety/       AST validator, read-only executor
  agent/        LangGraph nodes, prompts (versioned .md), runner
  trust/        confidence scoring, sanity checks
  auth/ data/   accounts, sessions, CSV ingest
semantic/       THE SEMANTIC LAYER — plain YAML, human-editable
seed/           deliberately messy schema and generator
web/            Next.js app: landing, auth, ask, data, dictionary
```

The semantic layer is the most valuable artefact in the repo. It is where
business meaning lives, it is reviewable in a pull request, and changing a
definition there changes every answer that uses it:

```yaml
name: net_revenue
label: Net revenue
synonyms: [revenue, sales, turnover, top line, GMV net]
description: >
  Gross merchandise value from completed orders, minus all refunds issued
  against those orders. Excludes internal test accounts, deleted customers,
  and cancelled orders. This is the figure used in board reporting.

sql: |
  SUM(order_items.line_total) - COALESCE(SUM(refunds.amount), 0)

default_filters:                                    # injected on every query
  - "orders.status IN ('complete', 'completed')"    # both mean completed
  - "customers.is_internal = false"
  - "customers.deleted_at IS NULL"

caveats:
  - "Refunds are attributed to the original order date, not the refund date."
  - "Cannot be broken down by product: refunds are recorded against the order,
     not the line item, so there is no defensible way to attribute one to a SKU."

owner: finance
verified_by: "Data team, 2026-03"
```
