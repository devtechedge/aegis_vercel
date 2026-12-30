"""Unit tests for the security hardening helpers."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.requests import Request

API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from security_hardening import (
    InMemoryRateLimiter,
    build_csp,
    client_ip,
)


def _request(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": raw})


def test_client_ip_prefers_real_ip_and_rightmost_xff():
    assert client_ip(_request({"x-real-ip": "203.0.113.10", "x-forwarded-for": "1.2.3.4, 5.6.7.8"})) == "203.0.113.10"
    assert client_ip(_request({"x-forwarded-for": "1.2.3.4, 5.6.7.8"})) == "5.6.7.8"
    assert client_ip(_request({})) == "unknown"


def test_rate_limiter_bounds_key_storage():
    limiter = InMemoryRateLimiter(max_requests=2, window_seconds=60.0, max_keys=3)
    for i in range(20):
        limiter.check(f"10.0.0.{i}")
    assert len(limiter._hits) <= 3


def test_rate_limiter_enforces_limit():
    limiter = InMemoryRateLimiter(max_requests=1, window_seconds=60.0)
    limiter.check("198.51.100.1")
    with pytest.raises(HTTPException) as exc:
        limiter.check("198.51.100.1")
    assert exc.value.status_code == 429


def test_csp_does_not_allow_external_scripts_on_ui():
    ui_directives = build_csp().split("; ")
    assert ui_directives[1] == "script-src 'self' 'unsafe-inline'"
    assert ui_directives[6] == "frame-ancestors 'none'"
    assert ui_directives[7] == "object-src 'none'"
    docs_directives = build_csp(allow_docs_cdn=True).split("; ")
    assert docs_directives[1] == "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net"
