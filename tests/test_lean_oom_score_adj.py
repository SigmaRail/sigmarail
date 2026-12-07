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


def _stub_lean(monkeypatch: pytest.MonkeyPatch) -> type:
    """Stand-ins for the LEAN CLI modules ``main`` patches, so it runs without Docker."""
    import sys
    import types

    class DockerManager:
        def run_image(self, image, **kwargs):
            return kwargs

    class LeanRunner:
        def run_lean(self, lean_config, *args, **kwargs):
            return lean_config

    def lean_main():
        raise SystemExit(0)

    modules = {
        "lean": types.ModuleType("lean"),
        "lean.components": types.ModuleType("lean.components"),
        "lean.components.docker": types.ModuleType("lean.components.docker"),
        "lean.components.docker.docker_manager": types.ModuleType("lean.components.docker.docker_manager"),
        "lean.components.docker.lean_runner": types.ModuleType("lean.components.docker.lean_runner"),
        "lean.main": types.ModuleType("lean.main"),
    }
    modules["lean.components.docker.docker_manager"].DockerManager = DockerManager
    modules["lean.components.docker.docker_manager"].DOCKER_NETWORK = "lean_cli"
    modules["lean.components.docker"].docker_manager = modules["lean.components.docker.docker_manager"]
    modules["lean.components.docker.lean_runner"].LeanRunner = LeanRunner
    modules["lean.main"].main = lean_main
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    # ``main`` rewrites sys.argv for the LEAN CLI.
    monkeypatch.setattr(sys, "argv", list(sys.argv))
    return DockerManager


def test_main_starts_the_lean_container_with_it(monkeypatch: pytest.MonkeyPatch) -> None:
    wrapper = _wrapper()
    manager = _stub_lean(monkeypatch)
    monkeypatch.setenv(wrapper.OOM_SCORE_ADJ_ENV, "-500")
    assert wrapper.main(["project"]) == 0
    assert manager().run_image("lean", name="sigmarail-lean-job")["oom_score_adj"] == -500


def test_main_leaves_the_container_alone_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    wrapper = _wrapper()
    manager = _stub_lean(monkeypatch)
    monkeypatch.delenv(wrapper.OOM_SCORE_ADJ_ENV, raising=False)
    assert wrapper.main(["project"]) == 0
    assert "oom_score_adj" not in manager().run_image("lean")
