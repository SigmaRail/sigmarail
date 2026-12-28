"""The production services run the LEAN image that CI's LEAN jobs test."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _ci_image() -> str:
    """The one image every LEAN job in CI pins."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    pins = {name: job["env"]["LEAN_IMAGE"] for name, job in jobs.items() if "LEAN_IMAGE" in job.get("env", {})}
    assert set(pins) == {"lean-smoke", "lean-paper-minutes", "e2e-lean"}
    assert len(set(pins.values())) == 1, pins
    return pins["lean-smoke"]


def _service(name: str) -> dict:
    return yaml.safe_load((ROOT / "deploy/compose.primary.yml").read_text())["services"][name]


@pytest.mark.parametrize("service", ["backtest-worker", "paper-runner", "backend"])
def test_each_service_and_ci_pin_the_same_lean_image_by_digest(service):
    """The backend records the image a paper start runs (#1578), so it must be the runner's."""
    assert "@sha256:" in _ci_image()
    assert _service(service)["environment"]["LEAN_IMAGE"] == f"${{SIGMARAIL_LEAN_IMAGE:-{_ci_image()}}}"


def test_the_paper_runner_is_given_the_data_key_and_no_trading_key():
    runner = _service("paper-runner")
    assert runner["secrets"] == ["alpaca_credentials"]
    assert "SIGMARAIL_PAPER_BROKER_KEYS" not in runner["environment"]
    for name in ("SIGMARAIL_ALPACA_CREDENTIALS_FILE", "SIGMARAIL_PAPER_PRICE_SOURCE", "SIGMARAIL_PAPER_TIME_SERVER"):
        assert runner["environment"][name]
