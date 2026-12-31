"""A pull request's newer push stops the jobs of the run it replaces (#479)."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _jobs() -> dict:
    return yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]


def _self_hosted(job: dict) -> bool:
    runs_on = job.get("runs-on")
    return isinstance(runs_on, list) and "self-hosted" in runs_on


def test_no_job_but_the_gate_runs_after_its_run_is_cancelled() -> None:
    # always() runs a job even after its run is cancelled, so a superseded run's queued
    # self-hosted job still starts and holds the PR's concurrency group.
    for name, job in _jobs().items():
        condition = str(job.get("if", ""))
        if name == "ci-ok":
            assert "always()" in condition, "ci-ok must report a failed or skipped job"
            continue
        assert "always()" not in condition, f"{name}: use !cancelled(), not always()"


def test_the_test_jobs_start_together() -> None:
    # None waits for another: a slow unit job once held the heavy jobs back (ADR 0157).
    jobs = _jobs()
    for name in (
        "unit", "unit-clickhouse", "webapp", "backend", "integration",
        "lean-smoke", "lean-paper-minutes", "e2e", "e2e-lean",
    ):
        assert jobs[name]["needs"] == "changes", name


def test_lean_jobs_run_on_github_hosted_runners() -> None:
    # Since the slim LEAN image (#214) the LEAN jobs leave the staging workstation.
    jobs = _jobs()
    for name in ("lean-smoke", "e2e-lean"):
        assert jobs[name]["runs-on"] == "ubuntu-24.04", name


def test_a_cancelled_lean_job_gives_back_the_docker_slot() -> None:
    for name, job in _jobs().items():
        if not _self_hosted(job):
            continue
        for step in job.get("steps", []):
            if "docker-slot.sh release" in str(step.get("run", "")):
                assert step.get("if") == "always()", f"{name}: {step.get('name')}"


def test_e2e_lean_gives_back_the_slot_when_cancelled() -> None:
    # e2e-lean takes the slot inside scripts/e2e-local.sh; its trap gives it back on the
    # SIGINT and SIGTERM a cancel sends.
    # A signal's trap either tears down itself or exits, which runs the EXIT trap.
    script = (ROOT / "scripts/e2e-local.sh").read_text(encoding="utf-8")
    assert re.search(r'docker-slot\.sh"?\s+release', script)
    traps: dict[str, str] = {}
    for line in script.splitlines():
        words = shlex.split(line.strip()) if line.strip().startswith("trap ") else []
        if len(words) >= 3:
            for signal in words[2:]:
                traps[signal] = words[1]
    assert traps.get("EXIT") == "down" or {"INT", "TERM"} <= {s for s, a in traps.items() if a == "down"}
    for signal in ("INT", "TERM"):
        action = traps.get(signal, "")
        assert action == "down" or (action.startswith("exit") and traps.get("EXIT") == "down"), signal
