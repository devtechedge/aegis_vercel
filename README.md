# AEGIS - Autonomous Enterprise Graph Intelligence System

A LangGraph supervisor with six specialist sub-agents, a streaming operations console, and human-in-the-loop gates. Built with FastAPI, LangChain, LangGraph, LangSmith, and a single-file dashboard.

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Vercel-black?logo=vercel)](https://aegis-agent-api.vercel.app/ui)
[![CI](https://img.shields.io/github/actions/workflow/status/devtechedge/aegis_vercel/ci.yml?branch=main)](https://github.com/devtechedge/aegis_vercel/actions)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)]()
[![Security](https://img.shields.io/badge/Security-threat%20model-informational)](SECURITY.md)

## Live Demo

Open [aegis-agent-api.vercel.app/ui](https://aegis-agent-api.vercel.app/ui) and click **Run AEGIS**.

> **Status:** The public deployment defaults to **Demo mode**, an instant local simulation with canned incident telemetry and mock tools. Live inference requires an LLM key **and** `PUBLIC_RUN_TOKEN` (sent as `x-run-token`), with `LIVE_MODE` not set to `false`. On Vercel serverless, post-HITL resume is simulated because in-memory checkpoints do not survive a new invocation; the SSE stream flags this with `simulated: true`. No login, no user data.

What you see in `/ui`:

- **Real-time LangGraph visualizer** - supervisor and specialist pills animate through the path
- **Specialist roster** - idle / live / done for each agent
- **Streaming specialist cards** - findings appear as they execute, with confidence and artifact counts
- **HITL gate** - approve or reject the Coder's patch before the tail of the run
- **Demo / Live toggle** - Live is only enabled when `/health` reports `live_mode: true`
- **Info panel** - step count, confidence %, artifact count, elapsed time
- **Light / dark theme** - persisted to `localStorage`, applied before first paint

### Screenshots

![Live run with specialist streaming](docs/screenshots/01-live-run-streaming.png)

![Demo mode HITL approval gate](docs/screenshots/02-demo-hitl-gate.png)

![Demo completed with confidence chips](docs/screenshots/03-demo-completed.png)

![Light mode operations console](docs/screenshots/04-light-console.png)

Threat model: [SECURITY.md](SECURITY.md).

## Architecture

```
[Single-file dashboard /ui] <-SSE-> [FastAPI /stream, /invoke, /threads]
                                        |
                              [LangGraph Supervisor]
                   /      |       |       |       |       \
            Researcher Knowledge SRE Coder  Evaluator Communicator
                                        |
                   Optional PostgresSaver / MemorySaver + LangSmith
```

| Layer | Implementation | Status on public Vercel demo |
|---|---|---|
| Supervisor + 6 subgraphs | `packages/aegis_graph/` via LangGraph | Compiled; fake model fallback without keys |
| LLM routing | `packages/core/llm_router.py` with provider fallbacks | Live when key + token are configured |
| RAG | `packages/rag/` MultiQuery, grader, HyDE loop | Mock document fallback without PGVector |
| Tool registry | 14 guarded tools with `HITL_REQUIRED` / `WRITE_BLOCKED` / `SECURITY_BLOCKED` | Most tools are mocks on Vercel; no E2B, Slack, or Postgres attached |
| Evals | `packages/evals/`, `scripts/run_evals.py` | Mock report in public CI; real LangSmith when `LANGCHAIN_API_KEY` is set |

No LangServe dependency; FastAPI routes are implemented directly.

## Quickstart

### Vercel

1. Fork this repo and import it into Vercel with root directory `apps/api`.
2. Vercel installs `apps/api/requirements-vercel.txt` and serves `/ui`, `/docs`, and `/og.png`.
3. Without keys the UI falls back to Demo mode. For Live mode set `GOOGLE_API_KEY` (or another provider key) **and** `PUBLIC_RUN_TOKEN`, then send `x-run-token` from the client.

### Docker (local / self-hosted)

```bash
cp .env.example .env
docker-compose -f infra/docker-compose.yml up --build
```

- Dashboard: http://localhost:8000/ui
- API playground: http://localhost:8000/docs
- LangGraph Studio: `langgraph dev`

### API Endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/ui` | GET | Live dashboard (SSE, visualizer, HITL) |
| `/stream` | POST | Streaming inference (SSE) |
| `/invoke` | POST | Single-shot inference (JSON) |
| `/threads/{id}/resume` | POST | Resume after HITL (JSON) |
| `/threads/{id}/resume/stream` | POST | Post-HITL tail (SSE, simulated on serverless) |
| `/health` | GET | Graph status, key-presence booleans, live mode |
| `/docs` | GET | OpenAPI / Swagger playground |

## Tests and CI

```bash
pip install -r apps/api/requirements.txt
pip install pytest pytest-cov ruff mypy pip-audit
PYTHONPATH=. pytest -q --tb=short
ruff check tests packages apps/api/packages apps/api/main.py apps/api/routers apps/api/security_hardening.py scripts
mypy packages/tools packages/evals tests --ignore-missing-imports --follow-imports=skip
PYTHONPATH=. python scripts/run_evals.py
```

CI runs lint, typecheck, 37 pytest tests (graph compile, RAG loop, tool guards, security headers, rate limiter, package sync, API smokes), a Docker-style import check, and an informational `pip-audit`. Without `LANGCHAIN_API_KEY`, `scripts/run_evals.py` writes a mock report and exits 0; it is not a live LangSmith faithfulness score. With the key set, datasets `aegis_rag_qa`, `aegis_tool_use`, and `aegis_incident_triage` target LangSmith project `aegis-production`.

## Environment Variables

| Var | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Gemini LLM (primary) |
| `OPENAI_API_KEY` | OpenAI fallback |
| `ANTHROPIC_API_KEY` | Coding fallback |
| `LANGCHAIN_API_KEY` | LangSmith tracing and evals |
| `LANGCHAIN_TRACING_V2=true` | Enable tracing |
| `DATABASE_URL` | Postgres + PGVector (local / self-hosted) |
| `REDIS_URL` | Short-term memory (local / self-hosted) |
| `TAVILY_API_KEY` | Web search |
| `LIVE_MODE` | `false` forces demo even with keys |
| `PUBLIC_RUN_TOKEN` | Required `x-run-token` for live mode |
| `ALLOW_PUBLIC_LIVE_MODE=1` | Explicit unsafe opt-in for open live mode |
| `ENABLE_DEBUG` | Enables `/debug` (404 by default) |
| `CORS_ORIGINS` | Comma-separated allowlist |

All provider keys are optional; fake models and fallbacks keep Vercel green without them.

## Repo Structure

```
aegis/
├── apps/api/              # FastAPI entry, security headers, single-file UI, Vercel bundle copy of packages/
├── packages/aegis_graph/  # Supervisor + 6 subgraphs
├── packages/tools/        # 14 guarded demo tools
├── packages/rag/          # Retrieval loop and vectorstore fallback
├── packages/memory/
├── packages/evals/
├── infra/docker-compose.yml
├── tests/
└── scripts/run_evals.py
```

`packages/` and `apps/api/packages/` are kept byte-identical (checked by `tests/test_package_sync.py`) because Vercel's root directory `apps/api` cannot see repo-root packages.

MIT License. Built with LangChain, LangGraph, LangSmith.
