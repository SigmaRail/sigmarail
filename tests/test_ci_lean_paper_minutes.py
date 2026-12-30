"""CI's lean-paper-minutes job: a skipped proof fails it, and it has the time its waits need (#1579)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.test_v3_lean_paper_minutes import LIMIT, MINUTE, RESTART_LIMIT, RUN

ROOT = Path(__file__).resolve().parents[1]
JOB = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]["lean-paper-minutes"]
PASSES = "def test_one():\n    pass\n"


@pytest.mark.parametrize("body, code", [
    (PASSES, 0),
    (PASSES + "import pytest\n@pytest.mark.skip\ndef test_two():\n    pass\n", 1),
    (PASSES + "def test_two():\n    assert False\n", 1),
])
def test_the_step_fails_when_a_test_is_skipped_or_fails(tmp_path: Path, body: str, code: int) -> None:
    (step,) = [s for s in JOB["steps"] if "pytest" in s.get("run", "") and "env" in s]
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_v3_lean_paper_minutes.py").write_text(body)
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    ran = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp_path, capture_output=True, text=True,
                         env={**os.environ, "PATH": path, "RUNNER_TEMP": str(tmp_path / "runner")})
    assert ran.returncode == code, ran.stdout + ran.stderr


def test_the_time_limit_covers_every_run_and_a_wait_for_midnight() -> None:
    runs = 2 * (LIMIT + 60) + 2 * (RESTART_LIMIT + 60)  # run_lean allows a minute over the container's own limit
    wait = (RUN + MINUTE).total_seconds()  # only one run can need it
    setup = 10 * 60
    assert JOB["timeout-minutes"] * 60 >= runs + wait + setup


def test_only_leans_log_is_uploaded() -> None:
    (upload,) = [s for s in JOB["steps"] if "upload-artifact" in s.get("uses", "")]
    assert upload["if"] == "failure()"
    assert upload["with"]["path"] == "${{ runner.temp }}/lean-paper-minutes/*/lean-backtest.log"
