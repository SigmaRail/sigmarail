"""A pull request's newer push stops the jobs of the run it replaces (#479)."""

from __future__ import annotations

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


def test_self_hosted_jobs_still_run_when_unit_is_skipped() -> None:
    hosted = {name: job for name, job in _jobs().items() if _self_hosted(job)}
    assert {"lean-smoke", "e2e-lean"} <= set(hosted)
    for name, job in hosted.items():
        assert "!cancelled()" in str(job.get("if", "")), name


def test_a_cancelled_lean_job_gives_back_the_docker_slot() -> None:
    for name, job in _jobs().items():
        if not _self_hosted(job):
            continue
        for step in job.get("steps", []):
            if "docker-slot.sh release" in str(step.get("run", "")):
                assert step.get("if") == "always()", f"{name}: {step.get('name')}"
