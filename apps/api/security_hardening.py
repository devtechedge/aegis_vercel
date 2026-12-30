"""Demo-hardening helpers for the public AEGIS FastAPI surface.

In-memory rate limits reset per serverless instance - residual, documented in SECURITY.md.
"""
from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import Header, HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

DEFAULT_CORS = [
    "https://aegis-agent-api.vercel.app",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

BASE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
    "X-DNS-Prefetch-Control": "off",
}


def build_csp(*, allow_docs_cdn: bool = False) -> str:
    """Return the response CSP. Only FastAPI's Swagger/ReDoc playground needs a CDN."""
    script = "'self' 'unsafe-inline'"
    style = "'self' 'unsafe-inline' https://fonts.googleapis.com"
    font = "'self' data: https://fonts.gstatic.com"
    img = "'self' data:"
    if allow_docs_cdn:
        script += " https://cdn.jsdelivr.net"
        style += " https://cdn.jsdelivr.net"
        font += " https://cdn.jsdelivr.net"
        img += " https://cdn.jsdelivr.net"
    return (
        "default-src 'self'; "
        f"script-src {script}; "
        f"style-src {style}; "
        f"font-src {font}; "
        f"img-src {img}; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )


SECURITY_HEADERS = {**BASE_HEADERS, "Content-Security-Policy": build_csp()}
DOCS_SECURITY_HEADERS = {**BASE_HEADERS, "Content-Security-Policy": build_csp(allow_docs_cdn=True)}


def cors_origins() -> list[str]:
    raw = (os.getenv("CORS_ORIGINS") or "").strip()
    if not raw:
        return list(DEFAULT_CORS)
    return [o.strip() for o in raw.split(",") if o.strip()]


def debug_enabled() -> bool:
    return os.getenv("ENABLE_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


def public_run_token() -> str | None:
    tok = (os.getenv("PUBLIC_RUN_TOKEN") or "").strip()
    return tok or None


def allow_public_live_mode() -> bool:
    """Explicit, opt-in escape hatch for an unauthenticated public live demo."""
    raw = (os.getenv("ALLOW_PUBLIC_LIVE_MODE") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def live_mode_enabled() -> bool:
    """Live LLM path only when a key is present and live mode is safely gated.

    Unauthenticated live mode is disabled by default: set PUBLIC_RUN_TOKEN
    (recommended) or explicitly opt in with ALLOW_PUBLIC_LIVE_MODE=1.
    """
    keys = ("GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")
    if not any(bool(os.getenv(k)) for k in keys):
        return False
    raw = os.getenv("LIVE_MODE")
    if raw is not None and raw.strip().lower() in {"0", "false", "no", "off"}:
        return False
    return bool(public_run_token()) or allow_public_live_mode()


def require_run_token_if_configured(
    x_run_token: str | None = Header(default=None, alias="x-run-token"),
) -> None:
    """Require matching x-run-token for live mode unless explicitly opted out."""
    if not live_mode_enabled():
        return
    expected = public_run_token()
    if not expected:
        if allow_public_live_mode():
            return
        raise HTTPException(status_code=503, detail="Live mode requires PUBLIC_RUN_TOKEN")
    if not x_run_token or not hmac.compare_digest(x_run_token, expected):
        raise HTTPException(status_code=401, detail="Missing or invalid x-run-token")


class InMemoryRateLimiter:
    """Sliding-window per-IP limiter with bounded key storage (best-effort on serverless)."""

    def __init__(self, max_requests: int = 30, window_seconds: float = 60.0, max_keys: int = 5000) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_seconds
        for key in list(self._hits):
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if not q:
                del self._hits[key]
        while len(self._hits) >= self.max_keys:
            oldest = min(self._hits, key=lambda k: self._hits[k][0])
            del self._hits[oldest]

    def check(self, key: str) -> None:
        now = time.monotonic()
        if len(self._hits) >= self.max_keys:
            self._prune(now)
        q = self._hits[key]
        cutoff = now - self.window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= self.max_requests:
            raise HTTPException(status_code=429, detail="Rate limit exceeded; retry shortly")
        q.append(now)


# Shared limiter for invoke / stream / resume
invoke_limiter = InMemoryRateLimiter(max_requests=20, window_seconds=60.0)


def client_ip(request: Request) -> str:
    """Prefer the platform-set real IP; otherwise take the rightmost XFF hop.

    The leftmost XFF entry is client-supplied and trivially spoofable.
    """
    real = (request.headers.get("x-real-ip") or "").strip()
    if real:
        return real
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if hops:
            return hops[-1]
    if request.client:
        return request.client.host or "unknown"
    return "unknown"


def rate_limit_invoke(request: Request) -> None:
    invoke_limiter.check(client_ip(request))


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        path = request.url.path or ""
        headers = DOCS_SECURITY_HEADERS if path.startswith("/docs") or path.startswith("/redoc") else SECURITY_HEADERS
        for k, v in headers.items():
            response.headers.setdefault(k, v)
        return response
