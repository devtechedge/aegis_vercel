"""Guard against drift between the root package tree and the Vercel bundle copy."""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "packages"
BUNDLE = ROOT / "apps" / "api" / "packages"


def _snapshot(base: Path) -> dict[str, str]:
    return {
        str(p.relative_to(base)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in base.rglob("*.py")
    }


def test_api_package_copies_match():
    source = _snapshot(SOURCE)
    bundle = _snapshot(BUNDLE)
    assert source, "expected Python package files under packages/"
    assert bundle == source, "Vercel bundle copy drifted from packages/"
