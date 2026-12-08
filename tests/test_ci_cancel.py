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


def test_lean_jobs_run_on_github_hosted_runners_when_unit_is_skipped() -> None:
    # Since the slim LEAN image (#214) the LEAN jobs leave the staging workstation.
    jobs = _jobs()
    for name in ("lean-smoke", "e2e-lean"):
        assert jobs[name]["runs-on"] == "ubuntu-24.04", name
        condition = " ".join(str(jobs[name].get("if", "")).split())
        assert "!cancelled()" in condition, name
        assert "needs.unit.result == 'success' || needs.unit.result == 'skipped'" in condition, name


def test_self_hosted_jobs_still_run_when_unit_is_skipped() -> None:
    for name, job in _jobs().items():
        if _self_hosted(job):
            assert "!cancelled()" in str(job.get("if", "")), name


def test_a_cancelled_lean_job_gives_back_the_docker_slot() -> None:
    for name, job in _jobs().items():
        if not _self_hosted(job):
            continue
        for step in job.get("steps", []):
            if "docker-slot.sh release" in str(step.get("run", "")):
                assert step.get("if") == "always()", f"{name}: {step.get('name')}"


def test_self_hosted_jobs_run_after_a_skipped_unit_only() -> None:
    for name, job in _jobs().items():
        if _self_hosted(job):
            condition = " ".join(str(job.get("if", "")).split())
            assert "needs.unit.result == 'success' || needs.unit.result == 'skipped'" in condition, name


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
