"""`unit` and `unit-clickhouse` share the unit tests between them: each test runs in exactly one."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]


def _run_tests_step(job: str, tmp_path: Path, files: str) -> tuple[int, list[str]]:
    """Run the job's last step with a stand-in ``python`` that writes down its arguments."""
    called = tmp_path / "called"
    stand_in = tmp_path / "python"
    stand_in.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{called}"\n', encoding="utf-8")
    stand_in.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "UNIT_CLICKHOUSE_FILES": files}
    done = subprocess.run(["bash", "-e", "-c", JOBS[job]["steps"][-1]["run"]], env=env, capture_output=True)
    return done.returncode, called.read_text(encoding="utf-8").splitlines() if called.exists() else []


def test_one_job_runs_the_listed_files_and_the_other_leaves_out_the_same_ones(tmp_path):
    listed = WORKFLOW["env"]["UNIT_CLICKHOUSE_FILES"]
    files = listed.split()
    # `--ignore` says nothing about a path that is not there.
    assert [name for name in files if not (ROOT / name).is_file()] == []
    assert _run_tests_step("unit-clickhouse", tmp_path, listed) == (0, ["-m", "pytest", "-rs", *files])
    assert _run_tests_step("unit", tmp_path, listed) == (
        0, ["-m", "pytest", "-rs", *(f"--ignore={name}" for name in files)])
    for job in ("unit", "unit-clickhouse"):
        assert "UNIT_CLICKHOUSE_FILES" not in JOBS[job].get("env", {}), "one list, for both jobs"


@pytest.mark.parametrize("job", ["unit", "unit-clickhouse"])
def test_an_empty_list_fails_the_job_before_pytest_starts(job, tmp_path):
    # pytest without a path runs every test.
    code, called = _run_tests_step(job, tmp_path, "")
    assert code != 0
    assert called == []


def test_both_jobs_start_and_are_required_alike():
    unit, clickhouse = JOBS["unit"], JOBS["unit-clickhouse"]
    for key in ("needs", "if", "runs-on", "timeout-minutes"):
        assert clickhouse[key] == unit[key], key
    for gate in ("ci-ok", "publish-spec"):
        assert {"unit", "unit-clickhouse"} <= set(JOBS[gate]["needs"]), gate


def test_both_jobs_install_the_same_clickhouse_binary():
    unit, clickhouse = (
        [step["run"] for step in JOBS[job]["steps"] if step.get("name") == "Install the ClickHouse binary for the SQL tests"]
        for job in ("unit", "unit-clickhouse"))
    assert len(unit) == 1
    assert clickhouse == unit
