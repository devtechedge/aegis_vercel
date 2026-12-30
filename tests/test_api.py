"""FastAPI TestClient smokes for the public demo surface.

Playwright is skipped: /ui is an HTMLResponse, not a Next.js app.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "apps" / "api"
for p in (str(ROOT), str(API_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from security_hardening import (  # noqa: E402
    live_mode_enabled,
    require_run_token_if_configured,
)

client = TestClient(app)


def test_health_ok():
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == "1.0.0"
    assert "llm_keys" in body
    assert set(body["llm_keys"]) >= {"google", "openai", "anthropic", "langsmith"}


def test_root_points_at_ui():
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "online"
    assert body["ui"] == "/ui"


def test_ui_serves_branded_dashboard():
    r = client.get("/ui")
    assert r.status_code == 200
    html = r.text
    assert "AEGIS" in html
    assert "Operations cortex" not in html
    assert "class=\"ver\"" not in html
    assert "rel=\"icon\"" in html
    assert "Run AEGIS" in html
    assert "Live LangGraph Visualizer" in html
    assert 'id="graph-hub"' in html
    assert "graph-pill" in html
    assert "Communicator" in html
    assert "SRE Analyst" in html
    assert "sample" in html.lower() or "Investigate checkout" in html
    assert "data-theme" in html
    assert "theme-toggle" in html
    assert "aegis-theme" in html
    assert "scrollbar-color" in html
    assert "prefers-reduced-motion" in html
    assert "HITL:" in html
    assert "place-items:center" in html
    assert 'aria-modal="false"' in html
    assert "pointer-events:none" in html
    assert "background:transparent" in html
    assert "backdrop-filter:blur(8px)" not in html
    assert 'id="demo-toggle"' in html
    assert "IBM Plex" in html
    assert "out-empty" in html
    assert 'id="roster"' in html
    assert "Specialists" in html
    assert "side-head" in html
    assert "flex-direction:column" in html
    assert "minmax(380px" in html
    assert "graph-fan" in html


def test_demo_stream_emits_hitl_and_done():
    r = client.post(
        "/stream",
        json={"input": "Investigate checkout latency spike in us-east", "force_demo": True},
    )
    assert r.status_code == 200
    assert "text/event-stream" in r.headers.get("content-type", "")
    body = r.text
    frames = []
    for block in body.split("\n\n"):
        line = block.strip()
        if not line.startswith("data: "):
            continue
        payload = line[6:].strip()
        if payload == "[DONE]":
            continue
        frames.append(json.loads(payload))
    steps = [f.get("step") for f in frames if f.get("step")]
    assert "supervisor" in steps
    assert "hitl" in steps
    assert any(f.get("confidence") == 96 for f in frames)


def test_invoke_mock_or_graph_without_auth():
    """Public demo: /invoke is unauthenticated. Mock path is enough in CI."""
    r = client.post("/invoke", json={"input": "ping", "thread_id": "ci-smoke"})
    assert r.status_code == 200
    body = r.json()
    assert "thread_id" in body or "output" in body or "error" in body or "interrupted" in body


def test_debug_gated_by_default():
    r = client.get("/debug")
    assert r.status_code == 404


def test_health_reports_live_mode_flag():
    r = client.get("/health")
    assert r.status_code == 200
    assert "live_mode" in r.json()
    assert r.json()["live_mode"] is False


def test_live_mode_requires_run_token(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.delenv("LIVE_MODE", raising=False)
    monkeypatch.delenv("PUBLIC_RUN_TOKEN", raising=False)
    monkeypatch.delenv("ALLOW_PUBLIC_LIVE_MODE", raising=False)
    r = client.get("/health")
    assert r.json()["live_mode"] is False


def test_live_mode_on_when_key_and_token_present(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setenv("PUBLIC_RUN_TOKEN", "test-run-token")
    monkeypatch.delenv("LIVE_MODE", raising=False)
    monkeypatch.delenv("ALLOW_PUBLIC_LIVE_MODE", raising=False)
    r = client.get("/health")
    assert r.json()["live_mode"] is True


def test_live_mode_off_when_explicitly_disabled(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setenv("PUBLIC_RUN_TOKEN", "test-run-token")
    monkeypatch.setenv("LIVE_MODE", "false")
    r = client.get("/health")
    assert r.json()["live_mode"] is False


def test_live_endpoints_require_run_token(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setenv("PUBLIC_RUN_TOKEN", "test-run-token")
    monkeypatch.delenv("LIVE_MODE", raising=False)
    monkeypatch.delenv("ALLOW_PUBLIC_LIVE_MODE", raising=False)
    assert live_mode_enabled() is True
    assert client.post("/invoke", json={"input": "ping"}).status_code == 401
    assert client.post("/invoke", json={"input": "ping"}, headers={"x-run-token": "wrong"}).status_code == 401
    assert client.post("/threads/ci-smoke/resume", json={"approved": True}).status_code == 401
    assert client.post("/stream", json={"input": "ping"}).status_code == 401


def test_run_token_dependency_rejects_missing_and_wrong_token(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setenv("PUBLIC_RUN_TOKEN", "test-run-token")
    monkeypatch.delenv("LIVE_MODE", raising=False)
    from fastapi import HTTPException
    import pytest

    with pytest.raises(HTTPException) as missing:
        require_run_token_if_configured(x_run_token=None)
    assert missing.value.status_code == 401
    with pytest.raises(HTTPException) as wrong:
        require_run_token_if_configured(x_run_token="wrong")
    assert wrong.value.status_code == 401
    assert require_run_token_if_configured(x_run_token="test-run-token") is None


def test_explicit_public_live_mode_opt_in(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.delenv("PUBLIC_RUN_TOKEN", raising=False)
    monkeypatch.setenv("ALLOW_PUBLIC_LIVE_MODE", "1")
    monkeypatch.delenv("LIVE_MODE", raising=False)
    assert live_mode_enabled() is True
    assert require_run_token_if_configured(x_run_token=None) is None


def test_health_does_not_expose_raw_graph_error():
    r = client.get("/health")
    assert r.status_code == 200
    assert isinstance(r.json()["graph_error"], bool)


def test_debug_does_not_expose_raw_graph_error(monkeypatch):
    import main as main_module

    monkeypatch.setenv("ENABLE_DEBUG", "1")
    monkeypatch.setattr(main_module, "graph_load_error", "raw internal graph error text")
    r = client.get("/debug")
    assert r.status_code == 200
    assert r.json()["graph_error"] is True
    assert "raw internal graph error text" not in r.text


def test_ui_sets_security_headers():
    r = client.get("/ui")
    assert r.status_code == 200
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("cross-origin-opener-policy") == "same-origin"
    assert r.headers.get("strict-transport-security") == "max-age=63072000; includeSubDomains; preload"
    csp = r.headers.get("content-security-policy", "")
    assert csp.split("; ")[1] == "script-src 'self' 'unsafe-inline'"
    assert csp.split("; ")[6] == "frame-ancestors 'none'"


def test_api_routes_get_full_headers_and_docs_get_cdn_csp():
    health = client.get("/health")
    assert health.headers.get("x-frame-options") == "DENY"
    assert health.headers.get("cross-origin-opener-policy") == "same-origin"
    assert health.headers.get("content-security-policy").split("; ")[1] == "script-src 'self' 'unsafe-inline'"
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert docs.headers.get("content-security-policy").split("; ")[1] == (
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net"
    )


def test_resume_stream_flags_serverless_simulation():
    r = client.post("/threads/test-thread/resume/stream", json={"approved": True, "completed": []})
    assert r.status_code == 200
    assert '"simulated": true' in r.text

