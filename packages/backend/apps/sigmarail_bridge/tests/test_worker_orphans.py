"""A worker restart fails the job it left running, with a reason (issue #195)."""

import pytest

from apps.sigmarail_bridge.models import WorkspaceBacktestReference
from sigmarail_studio_mcp.backtest_runner.worker import _fail_orphaned_jobs

pytestmark = pytest.mark.django_db

WORKER = "sigmarail-compose-backtest-worker"


def _job(user, tenant, job_id, status, runner_id):
    return WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="v3-baseline-momentum", job_id=job_id, run_id=job_id, status=status,
        progress={"runner_id": runner_id, "stage": "backtest", "last_heartbeat": "2026-12-02T06:26:24+00:00"},
        configuration={"start_date": "2025-01-02", "end_date": "2026-11-10", "strategy_schema_version": 3},
    )


def test_jobs_this_worker_left_running_are_failed_and_their_containers_stopped(user, tenant):
    _job(user, tenant, "e99c740b", "running", WORKER)
    _job(user, tenant, "other-worker", "running", "sigmarail-test-e2e-backtest-worker")
    _job(user, tenant, "finished", "done", WORKER)
    stopped, released = [], []

    failed = _fail_orphaned_jobs(WORKER, stop_container=stopped.append, release_slot=released.append)

    assert failed == ["e99c740b"]
    orphan = WorkspaceBacktestReference.objects.get(job_id="e99c740b")
    assert orphan.status == "failed"
    assert orphan.error_message.startswith("The backtest worker restarted while this job was running")
    assert "2026-12-02T06:26:24+00:00" in orphan.error_message and "submit the backtest again" in orphan.error_message
    assert orphan.progress["orphaned"] is True and orphan.progress["runner_id"] == WORKER
    assert stopped == released == ["e99c740b"]
    # Another worker's running job and a finished job are untouched.
    assert WorkspaceBacktestReference.objects.get(job_id="other-worker").status == "running"
    assert WorkspaceBacktestReference.objects.get(job_id="finished").status == "done"


def test_a_cleanup_failure_still_fails_the_job(user, tenant):
    _job(user, tenant, "job-x", "running", WORKER)

    def broken(job_id):
        raise RuntimeError("docker unavailable")

    assert _fail_orphaned_jobs(WORKER, stop_container=broken, release_slot=broken) == ["job-x"]
    assert WorkspaceBacktestReference.objects.get(job_id="job-x").status == "failed"
    assert _fail_orphaned_jobs(WORKER) == []  # nothing left to fail
