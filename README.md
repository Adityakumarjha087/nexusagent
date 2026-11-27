# NexusAgent — Multi-Agent Autonomous Research Assistant

Ask a complex question and a team of AI agents **plans**, **searches the web**, **reads sources**, **critiques** its own findings and **writes a cited research report** — with every thought, tool call and result streamed live to the browser and the active agent animated on a graph.

Runs fully offline out of the box (deterministic fake LLM + fixture web corpus), and switches to Claude / GPT / Gemini / Ollama and Tavily / SerpAPI with one env var.

## Live demo

| | |
|---|---|
| **App** | [nexusagent-sepia.vercel.app](https://nexusagent-sepia.vercel.app) |
| **API docs** | [nexusagent-api.onrender.com/docs](https://nexusagent-api.onrender.com/docs) |
| **Health** | [nexusagent-api.onrender.com/health](https://nexusagent-api.onrender.com/health) |
| **Demo login** | `researcher@nexusagent.dev` / `research123` (also `admin@nexusagent.dev` / `admin12345`) |

> Hosted on free tiers (Vercel + Render + Neon Postgres). The backend sleeps after 15 minutes idle, so the
> first request can take about a minute — open the health link first. Demo limits: fake LLM and fixture web corpus; agents run inline (no worker), Langfuse tracing off.

## Features

- **Four cooperating agents on a LangGraph state machine** — Planner (sub-questions) → Human review → Researcher (tool-calling: `web_search` + `fetch_page`) → Critic (claim grounding + coverage gaps, loops back for more research) → Writer (markdown report with inline numbered citations).
- **Live execution view** — WebSocket stream of thoughts, tool calls/results, retries, guardrail hits, LLM calls; React Flow graph highlights the active node, visit counts show critic loops. Reconnects resume from the last event sequence number.
- **Human-in-the-loop** — the run pauses (LangGraph `interrupt`) for plan approval; edit, reorder, add or remove sub-questions. Mid-run you can **redirect** (re-plans with your guidance), **stop** (writes a report from evidence so far) or **cancel**.
- **Report page** — table of contents, clickable `[n]` citations, source list, export to **Markdown** and **PDF**.
- **Session history** — search, filter, paginate, **re-run** or **fork** (reuse or edit the plan, change depth).
- **Cost & latency per run and per agent** with a **token budget** that stops the run gracefully.
- **Tool sandboxing** — timeouts, retries with exponential backoff + jitter, URL allow/deny lists, prompt-injection and markup guardrails on untrusted pages.
- **Configurable depth** — quick / standard / deep changes sub-questions, sources per question and critic loops.
- **Tracing** — every run is a Langfuse trace (spans per node and tool, generations with token usage and cost); self-hosted Langfuse via a compose profile.
- **Per-session memory** — fetched pages are chunked into a pgvector store; the critic grounds claims against it.
- **Production plumbing** — JWT access + rotating refresh tokens, RBAC (admin / researcher / viewer), rate limiting, structured JSON logs, global error envelope, security headers, idempotent run creation, stale-run reaper, health/readiness probes, OpenAPI docs, Alembic migrations, seed data.

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[Next.js 15 + React Flow + shadcn/ui]
  end
  subgraph API[FastAPI]
    REST[REST /api/v1]
    WSS[WebSocket /ws/runs/:id]
  end
  subgraph Worker[arq worker]
    G[LangGraph run]
  end
  UI -- JWT --> REST
  UI <-- snapshot + backlog + live events --> WSS
  REST -- enqueue start/resume --> R[(Redis\nqueue · pub/sub · control · rate limits)]
  R --> Worker
  G -- events --> R
  R -- pub/sub --> WSS
  G -- runs, events, steps, checkpoints --> PG[(PostgreSQL + pgvector)]
  REST --> PG
  G -- tool calls --> T[Search: fake / Tavily / SerpAPI\nFetch: fixture corpus / HTTP + trafilatura]
  G -- LLM calls --> L[LLM: fake / Claude / GPT / Gemini / Ollama]
  G -. traces .-> LF[Langfuse]
```

```mermaid
stateDiagram-v2
  [*] --> Planner
  Planner --> HumanReview: plan proposed
  HumanReview --> Researcher: approved (interrupt / resume)
  Researcher --> Critic
  Critic --> Researcher: coverage gaps (≤ depth loops)
  Critic --> Writer: sufficient
  Researcher --> Planner: user redirect
  Researcher --> Writer: stop / budget exhausted
  Writer --> [*]
```

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS v4, shadcn/ui (Base UI), React Flow (`@xyflow/react`), react-markdown, next-themes, sonner |
| Backend | Python 3.12, FastAPI, WebSockets, SQLModel / SQLAlchemy 2 (async), Alembic, Pydantic v2, structlog, slowapi |
| Agents | LangGraph (state machine, `interrupt`, Postgres checkpointer), provider-neutral tool calling |
| LLMs | Anthropic Claude (`anthropic` SDK, default `claude-opus-5-5`), OpenAI (`openai` SDK), Google Gemini (REST), Ollama (REST), offline deterministic fake |
| Tools | Tavily / SerpAPI search, httpx + trafilatura extraction, offline BM25 fixture corpus |
| Data | PostgreSQL 16 + pgvector, Redis 7 |
| Workers | arq (async Redis queue) |
| Observability | Langfuse (self-hosted, optional profile), JSON logs with request ids |
| Testing | pytest + pytest-asyncio + coverage, Vitest + Testing Library, Playwright |
| DevOps | Docker (non-root images, healthchecks), Docker Compose, GitHub Actions |

## Screenshots

All screenshots are generated from the running stack with fixture data by [`scripts/screenshots.mjs`](scripts/screenshots.mjs).

**Live run** — the Researcher node is active while thoughts, tool calls and results stream in over the WebSocket.
![Live run with the agent graph and activity stream](docs/screenshots/live-run.png)

**Human-in-the-loop plan review** — the run pauses after planning so sub-questions can be edited, reordered, added or removed.
![Plan review](docs/screenshots/plan-review.png)

**Cited report** — table of contents, inline numbered citations and Markdown/PDF export.
![Research report](docs/screenshots/report.png)

**Cost and latency per agent** — token budget usage plus LLM/tool calls, tokens, cost and time for each agent; the critic loop shows as ×2 visits.
![Cost and latency breakdown](docs/screenshots/cost-latency.png)

**Session history** — search, filter, re-run, fork or delete past research sessions.
![Session history](docs/screenshots/history.png)

**Dark mode** — the same report in the dark theme.
![Report in dark mode](docs/screenshots/report-dark.png)

## Local setup

**Requirements:** Docker Desktop. For development without Docker: Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 24.

### Everything in Docker (recommended)

```bash
cp .env.example .env            # optional: all defaults work offline
docker compose up -d --build --wait
open http://localhost:20400     # sign in with the pre-filled demo account
./scripts/smoke.sh              # scripted end-to-end check of every feature
```

| Service | URL |
|---|---|
| Frontend | http://localhost:20400 |
| API + Swagger | http://localhost:20401/docs (ReDoc: `/redoc`) |
| PostgreSQL | `localhost:20410` (nexus / nexus) |
| Redis | `localhost:20411` |
| Langfuse (optional) | http://localhost:20420 — `docker compose --profile observability up -d` |

Demo accounts (seeded): `researcher@nexusagent.dev / research123`, `admin@nexusagent.dev / admin12345`, `viewer@nexusagent.dev / viewer12345`.

To enable tracing: start the `observability` profile, then set `LANGFUSE_HOST=http://langfuse:3000` in `.env` and `docker compose up -d backend worker` (keys default to the headless-init project keys).

### Development without Docker

```bash
# backend (SQLite + inline executor, no Redis needed)
cd backend && uv sync -p 3.12
uv run uvicorn app.main:app --reload --port 20401
uv run python -m app.seed            # demo data

# frontend
cd frontend && npm ci && npm run dev  # http://localhost:20400
```

### Tests

```bash
cd backend  && uv run ruff check app tests && uv run mypy app && uv run pytest --cov=app
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
cd frontend && npx playwright install chromium && npm run test:e2e   # needs the compose stack running
```

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `LLM_PROVIDER` | `fake` | `fake`, `anthropic`, `openai`, `gemini`, `ollama` |
| `LLM_MODEL` | provider default | e.g. `claude-opus-5-5`, `gpt-4o-mini`, `gemini-2.5-flash`, `llama3.1` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | – | Provider credentials (validated at startup) |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | Local Ollama endpoint |
| `SEARCH_PROVIDER` | `fake` | `fake`, `tavily`, `serpapi` |
| `FETCH_PROVIDER` | `fake` | `fake` (fixture corpus) or `http` (real web + trafilatura) |
| `TAVILY_API_KEY` / `SERPAPI_API_KEY` | – | Search credentials |
| `DATABASE_URL` | SQLite (dev) / Postgres (compose) | SQLAlchemy async URL |
| `REDIS_URL` | – | Enables Redis pub/sub, control channel, rate-limit storage |
| `EXECUTOR` | `inline` | `inline` (in-process) or `arq` (background worker) |
| `JWT_SECRET` | dev value | **Required ≥ 32 chars in production** (startup fails otherwise) |
| `ACCESS_TOKEN_TTL_MINUTES` / `REFRESH_TOKEN_TTL_DAYS` | `15` / `7` | Token lifetimes |
| `CORS_ORIGINS` | `http://localhost:20400` | Comma-separated; wildcard rejected in production |
| `DEFAULT_TOKEN_BUDGET` / `MAX_TOKEN_BUDGET` | `60000` / `2000000` | Per-run token budget default and cap |
| `TOOL_TIMEOUT_SECONDS` / `TOOL_MAX_RETRIES` | `15` / `3` | Tool sandbox limits |
| `TOOL_BACKOFF_BASE_SECONDS` / `TOOL_BACKOFF_MAX_SECONDS` | `0.5` / `8` | Exponential backoff |
| `URL_ALLOWLIST` / `URL_DENYLIST` | – / localhost, metadata IP, `adnetwork.example`… | Host patterns (`*.internal`, `example.com` matches subdomains) |
| `STALE_RUN_MINUTES` | `15` | Runs with no progress for this long are failed by the reaper |
| `RATE_LIMIT_DEFAULT` / `RATE_LIMIT_AUTH` / `RATE_LIMIT_RUNS` | `120/minute` / `10/minute` / `20/minute` | slowapi limits |
| `LANGFUSE_HOST` / `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | – | Enables tracing |
| `FAKE_LLM_LATENCY_MS` / `FAKE_TOOL_LATENCY_MS` | `350` / `150` (compose) | Simulated latency so the live view animates |
| `SEED_DEMO_DATA` | `true` (compose) | Seed demo users + 4 completed sessions on first start |
| `NEXT_PUBLIC_API_URL` | `http://localhost:20401` | API base URL baked into the frontend build |

See [`.env.example`](.env.example) for the complete list.

## API docs

Interactive OpenAPI docs at **http://localhost:20401/docs**. Key endpoints:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/auth/register` · `/login` · `/refresh` · `/logout` | JWT auth with refresh rotation |
| `POST` | `/api/v1/runs` | Start a run (`Idempotency-Key` header supported) |
| `GET` | `/api/v1/runs?q=&status=&page=` | Session history |
| `POST` | `/api/v1/runs/{id}/approve` | Approve (optionally edited) plan |
| `POST` | `/api/v1/runs/{id}/redirect` · `/stop` · `/cancel` | Mid-run control |
| `POST` | `/api/v1/runs/{id}/rerun` · `/fork` | Re-run / fork a session |
| `GET` | `/api/v1/runs/{id}/events?after=` · `/metrics` · `/export?format=md\|pdf` | Event log, per-agent cost/latency, export |
| `WS` | `/api/v1/ws/runs/{id}?token=&after=` | Live stream (snapshot → backlog → live); accepts `ping`, `stop`, `cancel`, `redirect` |
| `GET` | `/health` · `/health/ready` | Liveness / readiness |

## Deployment guide

1. **Images** — `docker compose build` produces `nexusagent-backend` (API + worker, same image, non-root) and `nexusagent-frontend` (Next.js standalone, non-root). Push them to your registry (GHCR / ECR).
2. **Managed services** — PostgreSQL 16 with the `pgvector` extension (RDS, Cloud SQL, Neon, Supabase) and Redis 7 (ElastiCache, Upstash, Memorystore).
3. **Run** — API: `docker-entrypoint.sh api` (runs `alembic upgrade head`, optional seed, then uvicorn); worker: `docker-entrypoint.sh worker` (scale horizontally). Put both behind a TLS-terminating load balancer that supports WebSockets (sticky sessions not required — events go through Redis).
4. **Config** — set `ENVIRONMENT=production`, a random `JWT_SECRET`, explicit `CORS_ORIGINS`, `SEED_DEMO_DATA=false`, provider keys via your secret manager; build the frontend with `NEXT_PUBLIC_API_URL=https://api.your-domain`.
5. **Platforms** — works on ECS/Fargate, Cloud Run (min instances ≥ 1 for the worker), Fly.io, Render, or Kubernetes (one Deployment each for api/worker/frontend; readiness probe `/health/ready`).
6. **Observability** — point `LANGFUSE_*` at Langfuse Cloud or your self-hosted instance; ship stdout JSON logs to your log stack.

## What I learned / Key engineering decisions

Full write-up in [docs/DECISIONS.md](docs/DECISIONS.md). Highlights:

- **Interrupts need durable checkpoints.** Plan approval is a LangGraph `interrupt()`; the worker job ends there and a *different* job resumes from the Postgres checkpoint. Mid-run redirect/stop/cancel go through a Redis control channel polled between nodes, so an approved run never blocks on the user.
- **An offline fake LLM is a product feature.** Driving the real graph with a deterministic tool-calling fake made the seed data, 120+ tests, CI and the e2e test run with zero keys, and forced a clean provider interface (Claude/GPT/Gemini/Ollama all plug into the same tool loop).
- **Never trust model citations.** Sources are renumbered by code, invalid `[n]` markers stripped and the source list appended programmatically; the critic drops claims not grounded in stored source text; fetched pages are treated as data, with prompt-injection passages and markup filtered.
- **Live streams need sequence numbers.** Gap-free per-run `seq`s (unique index + retry between API and worker writers) let the WebSocket do snapshot → backlog → live, and clients resume after reconnects without loss or duplicates.
- **Graceful degradation beats hard failure.** Budget exhaustion, user stop, search outages and flaky hosts all still produce an honest report; only unrecoverable LLM errors fail a run, and a reaper fails runs orphaned by a crashed worker instead of leaving them spinning.
