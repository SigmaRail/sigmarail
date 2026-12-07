"""The live LEAN container yields to test containers when Docker's VM runs out of memory (#447)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "trading_lab" / "scripts" / "lean_backtest_composite.py"


def _wrapper():
    spec = importlib.util.spec_from_file_location("lean_backtest_composite_under_test", WRAPPER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_unset_leaves_docker_default() -> None:
    wrapper = _wrapper()
    assert wrapper.oom_score_adj({}) is None
    assert wrapper.oom_score_adj({wrapper.OOM_SCORE_ADJ_ENV: "  "}) is None


@pytest.mark.parametrize("raw, value", [("-500", -500), (" 0 ", 0), ("-1000", -1000), ("1000", 1000)])
def test_reads_an_integer_in_range(raw: str, value: int) -> None:
    wrapper = _wrapper()
    assert wrapper.oom_score_adj({wrapper.OOM_SCORE_ADJ_ENV: raw}) == value


@pytest.mark.parametrize("raw", ["-1001", "1001", "low", "-0.5"])
def test_refuses_a_bad_value(raw: str) -> None:
    wrapper = _wrapper()
    with pytest.raises(SystemExit, match=wrapper.OOM_SCORE_ADJ_ENV):
        wrapper.oom_score_adj({wrapper.OOM_SCORE_ADJ_ENV: raw})


def test_container_starts_with_the_adjustment() -> None:
    wrapper = _wrapper()
    seen: list[dict] = []

    def run_image(self, image, **kwargs):
        seen.append(kwargs)
        return True

    wrapped = wrapper._with_oom_score_adj(run_image, -500)
    assert wrapped(object(), "lean", name="sigmarail-lean-job", environment={"A": "1"}) is True
    assert seen == [{"name": "sigmarail-lean-job", "environment": {"A": "1"}, "oom_score_adj": -500}]
    # A caller's own value is kept.
    wrapped(object(), "lean", oom_score_adj=100)
    assert seen[-1]["oom_score_adj"] == 100


def test_live_worker_sets_it() -> None:
    compose = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text(encoding="utf-8"))
    env = compose["services"]["backtest-worker"]["environment"]
    adj = int(env["SIGMARAIL_LEAN_OOM_SCORE_ADJ"])
    # Below zero so a test container is killed first; above -1000 so a runaway LEAN can still be.
    assert -1000 < adj < 0
