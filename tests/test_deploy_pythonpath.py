"""The live services load this checkout's sigmarail_lab, not an old copy in the venv (#210)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_services_that_import_sigmarail_lab_pin_pythonpath_over_the_env_file():
    compose = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text())
    for name in ("backend", "backtest-worker"):
        service = compose["services"][name]
        path = service["environment"]["PYTHONPATH"].split(":")
        assert service.get("env_file"), name  # the env file that sets its own PYTHONPATH
        assert path.index("/workspace/src") < path.index("/pkgs/.venv/lib/python3.11/site-packages"), name


def test_the_worker_checks_where_sigmarail_lab_comes_from_at_startup():
    entrypoint = (ROOT / "packages" / "backtest-worker" / "entrypoint.sh").read_text()
    check = entrypoint.index('"/workspace/src/sigmarail_lab"')
    assert check < entrypoint.index("exec python -m sigmarail_studio_mcp.backtest_runner.worker")
    assert "import sigmarail_lab.docker_slot" in entrypoint


def test_the_live_backend_runs_six_workers_even_in_debug():
    """#604: debug mode alone would give gunicorn 2 workers, and page requests queued. #484: 6,
    the most that fits beside a LEAN run and a test ClickHouse in Docker's memory."""
    compose = yaml.safe_load((ROOT / "deploy" / "compose.primary.yml").read_text())
    assert compose["services"]["backend"]["environment"]["WEB_CONCURRENCY"] == "6"
