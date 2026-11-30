"""The production backtest worker runs the LEAN image that CI's lean-smoke tests."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _ci_image() -> str:
    match = re.search(r"^\s*LEAN_IMAGE:\s*(\S+)\s*$", (ROOT / ".github/workflows/ci.yml").read_text(), re.M)
    assert match, "ci.yml sets no LEAN_IMAGE"
    return match.group(1)


def _worker_image() -> str:
    compose = (ROOT / "deploy/compose.primary.yml").read_text()
    worker = compose[compose.index("\n  backtest-worker:"):]
    match = re.search(r"^\s*LEAN_IMAGE:\s*\$\{SIGMARAIL_LEAN_IMAGE:-(\S+)\}\s*$", worker, re.M)
    assert match, "backtest-worker sets no LEAN_IMAGE default"
    return match.group(1)


def test_worker_and_ci_pin_the_same_lean_image_by_digest():
    assert "@sha256:" in _ci_image()
    assert _worker_image() == _ci_image()
