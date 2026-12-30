# Security Assessment - AEGIS (aegis_vercel)

**Updated:** 2026-12-31
**Scope:** Auth, XSS, injection, CORS, secrets, tool execution, HITL, evals, HTTP headers
**Context:** Public deployment at https://aegis-agent-api.vercel.app/ui. Vercel project `aegis-api`, Root Directory `apps/api`. Demo/simulation is the default; live inference is closed by default.

## Summary

| Area | Risk | Notes |
|------|------|-------|
| Authentication | Token-gated live mode | Demo/sim is public. Live mode requires an LLM key plus `PUBLIC_RUN_TOKEN` (`x-run-token`); `ALLOW_PUBLIC_LIVE_MODE=1` is an explicit unsafe opt-in |
| Authorization | Demo-only (accepted) | HITL Approve/Reject is client-side in demo mode; live resume requires `x-run-token` |
| XSS | Low | `/ui` is a single-file HTMLResponse. All streamed tokens and path labels are written with `textContent` / DOM nodes, no `innerHTML` from runtime data |
| Injection (SQL) | Low | Vercel path mocks SQL. Write verbs (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`) return `WRITE_BLOCKED` |
| Code execution | Demo residual | `code_executor` bans imports, dunders, `open`, `eval`, and restricts builtins. String-level guard on mock tools, not a production sandbox |
| Rate limits | Best-effort | Bounded in-memory per-IP sliding window (~20/min) on invoke/stream/resume; resets per serverless isolate |
| CORS | Hardened | Explicit allowlist from `CORS_ORIGINS`; no `*` with credentials |
| HTTP headers | Hardened | CSP, HSTS, COOP, frame deny, nosniff, referrer, permissions, DNS-prefetch off on every route |
| Secrets | Low | `.env` gitignored; `.env.example` has empty placeholders |
| Payments / PII | N/A | No payments, accounts, or PII store |
| Eval gate | Honest mock | Public CI has no `LANGCHAIN_API_KEY`; `scripts/run_evals.py` writes a mock report |

## Authentication and live gate

- `live_mode_enabled()` returns true only when a provider key is present, `LIVE_MODE` is not `false` / `0` / `off` / `no`, and either `PUBLIC_RUN_TOKEN` is set or `ALLOW_PUBLIC_LIVE_MODE=1` is explicitly set.
- `require_run_token_if_configured` compares `x-run-token` with `hmac.compare_digest` on `/invoke`, `/stream`, `/threads/{id}/resume`, and `/threads/{id}/resume/stream`.
- `ENABLE_DEBUG` (default off) gates `/debug`; `/health` returns key-presence booleans and a boolean `graph_error`, never secret values or raw exception text.
- Input models cap `input` at 2,000 chars, `thread_id` at 64, and `comment` at 1,000. Unexpected errors are logged server-side and returned as generic messages.

## HITL is a UX gate, not an authorization boundary

LangGraph `interrupt()` / `Command(resume=...)` pauses the graph locally. On Vercel serverless, `MemorySaver` checkpoints do not survive the next invocation, so `/threads/{id}/resume/stream` emits `{"simulated": true}` and streams the post-HITL evaluator/communicator tail. Demo-mode Approve/Reject is client-side; live-mode resume requires the same token and rate limit. Tool-level `HITL_REQUIRED` strings (GitHub PR, Slack post, email) are returned to the model, not enforced by a human identity.

## Tool guards

| Tool | Guard | Behaviour |
|------|--------|-----------|
| `postgres_sql_toolkit` | keyword block | Write SQL returns `WRITE_BLOCKED` |
| `file_system_tool` | path block | `..` or `/etc` returns `SECURITY_BLOCKED` |
| `github_toolkit` | action block | `create_pr` / `branch` returns `HITL_REQUIRED` |
| `slack_toolkit` | action block | `post_message` returns `HITL_REQUIRED` |
| `send_email_tool` | always | `HITL_REQUIRED` |
| `code_executor` | language + token ban + builtins | Non-Python refused; bans import/dunder/open/eval; tiny builtins only |
| `tavily_search` | error sanitization | Provider errors never echoed to the client |

Covered by `tests/test_tool_guards.py`. These are string-level guards on mock tools, not a policy engine.

## XSS and UI

- `/ui` is the only dashboard file (`apps/api/static/ui.html`); no external JavaScript CDN is loaded.
- Streaming tokens, activity lines, and path labels are written via `textContent` and DOM element creation, never `innerHTML` from runtime data.
- Non-OK `fetch` responses are parsed as JSON error details and rendered as text; the UI never treats an error response as an SSE stream.

## HTTP headers

`apps/api/security_hardening.py` applies the full header set to every response:

- `Content-Security-Policy`: `default-src 'self'`; `script-src 'self' 'unsafe-inline'`; `style-src 'self' 'unsafe-inline' https://fonts.googleapis.com`; `font-src 'self' data: https://fonts.gstatic.com`; `img-src 'self' data:`; `connect-src 'self'`; `frame-ancestors 'none'`; `object-src 'none'`; `base-uri 'self'`; `form-action 'self'`.
- `/docs` and `/redoc` only: `cdn.jsdelivr.net` is additionally allowed for FastAPI's Swagger/ReDoc assets.
- `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy: same-origin`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `X-DNS-Prefetch-Control: off`.

## CORS

Explicit allowlist via `CORS_ORIGINS` (default: `https://aegis-agent-api.vercel.app` plus localhost:3000 and localhost:8000). Credentials are enabled only with that allowlist.

## Rate limiting and client IP

`InMemoryRateLimiter` uses a monotonic sliding window, prunes expired keys, and caps stored keys at 5,000. `client_ip` prefers `x-real-ip`, then the rightmost `x-forwarded-for` hop (the leftmost entry is client-supplied and spoofable). Limits are not shared across serverless instances; this blocks casual abuse, not distributed traffic.

## Supply chain

- Vercel installs `apps/api/requirements-vercel.txt` (slim, no FAISS / pgvector / redis); local/Docker uses `apps/api/requirements.txt`.
- Version ranges are `>=` because LangChain / LangGraph move quickly; majors are Dependabot-ignored. `pip-audit` runs in CI with `continue-on-error: true` and reports no known vulnerabilities for the slim requirements.
- `packages/` and `apps/api/packages/` are byte-identical by design (Vercel Root Directory `apps/api` cannot see repo-root packages). `tests/test_package_sync.py` fails CI on drift.

## HTTP surface

| Path | Auth | Notes |
|------|------|-------|
| `/` | None | Status JSON |
| `/health` | None | Graph + key-presence booleans |
| `/debug` | `ENABLE_DEBUG` | 404 by default |
| `/ui` | None | Live dashboard |
| `/docs` | None | OpenAPI / Swagger playground |
| `POST /invoke` | rate limit; live token required | Mock unless live mode + token |
| `POST /stream` | rate limit; live token required | Demo SSE unless live mode + token |
| `POST /threads/{id}/resume` | rate limit; live token required | Mock when live mode off |
| `POST /threads/{id}/resume/stream` | rate limit; live token required | Post-HITL SSE simulation on serverless |
| `/fleet/*` | None | Stub list of bots |

## Residual risk

- Public demo/sim without auth (live path requires `PUBLIC_RUN_TOKEN`; mock by default).
- Best-effort in-memory rate limits; not shared across Vercel isolates.
- Restricted `exec` in `code_executor`; still not a real sandbox.
- Mock SQL / GitHub / Slack / filesystem tools on Vercel.
- Mock eval report in public CI.
- Not acceptable for an internal production copilot without real auth, identity-bound HITL, a real tool sandbox, and a live eval gate.

## Re-test

```bash
pip install -r apps/api/requirements.txt
pip install pytest pytest-cov ruff mypy pip-audit
PYTHONPATH=. pytest -q --tb=short
ruff check tests packages apps/api/packages apps/api/main.py apps/api/routers apps/api/security_hardening.py scripts
mypy packages/tools packages/evals tests --ignore-missing-imports --follow-imports=skip
PYTHONPATH=. python scripts/run_evals.py
pip-audit -r apps/api/requirements-vercel.txt
```
