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
    assert orphan.error_message.startswith("Stopped because the backtest worker restarted while this job was running")
    assert "2026-12-02T06:26:24+00:00" in orphan.error_message and "Submit the backtest again." in orphan.error_message
    assert "so the run was stopped" in orphan.error_message
    assert orphan.progress["orphaned"] is True and orphan.progress["runner_id"] == WORKER
    assert stopped == released == ["e99c740b"]
    # Another worker's running job and a finished job are untouched.
    assert WorkspaceBacktestReference.objects.get(job_id="other-worker").status == "running"
    assert WorkspaceBacktestReference.objects.get(job_id="finished").status == "done"


def test_a_job_whose_worker_was_killed_for_memory_says_so(user, tenant):
    job = _job(user, tenant, "be56dc8f", "running", WORKER)
    asked = []

    def killed_for_memory(since):
        asked.append(since)
        return True

    assert _fail_orphaned_jobs(WORKER, killed_for_memory=killed_for_memory) == ["be56dc8f"]

    orphan = WorkspaceBacktestReference.objects.get(job_id="be56dc8f")
    assert orphan.status == "failed"
    assert orphan.error_message == (
        "The run was stopped because the backtest worker ran out of memory (the system reported an "
        "out-of-memory kill). The job's last update was 2026-12-02T06:26:24+00:00. Running it again unchanged may end "
        "the same way. Shorten the date range or narrow the universe to use less memory, then submit the "
        "backtest again."
    )
    # The previous process was alive at the job's last update, so its end is looked for from there.
    assert asked == [job.updated_at.timestamp()]


def test_a_restart_for_another_reason_keeps_the_restart_message(user, tenant):
    _job(user, tenant, "job-z", "running", WORKER)

    assert _fail_orphaned_jobs(WORKER, killed_for_memory=lambda since: False) == ["job-z"]

    message = WorkspaceBacktestReference.objects.get(job_id="job-z").error_message
    assert message.startswith("Stopped because the backtest worker restarted while this job was running")


def test_a_failed_stop_fails_the_job_but_keeps_its_slot(user, tenant):
    _job(user, tenant, "job-x", "running", WORKER)
    released = []

    def broken(job_id):
        raise RuntimeError("docker unavailable")

    assert _fail_orphaned_jobs(WORKER, stop_container=broken, release_slot=released.append) == ["job-x"]
    assert WorkspaceBacktestReference.objects.get(job_id="job-x").status == "failed"
    # Its container may still run, so the slot is not released (it goes stale once the container is gone).
    assert released == []
    assert _fail_orphaned_jobs(WORKER) == []  # nothing left to fail


def test_a_failed_release_still_fails_the_job(user, tenant):
    _job(user, tenant, "job-y", "running", WORKER)
    stopped = []

    def broken(job_id):
        raise RuntimeError("docker unavailable")

    assert _fail_orphaned_jobs(WORKER, stop_container=stopped.append, release_slot=broken) == ["job-y"]
    assert stopped == ["job-y"]
    assert WorkspaceBacktestReference.objects.get(job_id="job-y").status == "failed"


def test_run_worker_fails_orphans_before_its_first_claim(user, tenant, monkeypatch):
    from sigmarail_studio_mcp.backtest_runner import runner, worker

    _job(user, tenant, "orphan", "running", WORKER)
    _job(user, tenant, "queued", "pending", "")
    order = []
    monkeypatch.setenv("RUNNER_ID", WORKER)
    monkeypatch.setattr(worker, "_django_setup", lambda: None)
    monkeypatch.setattr(worker, "_touch_heartbeat", lambda: None)
    monkeypatch.setattr(runner, "preflight", lambda: {"ready": True})
    monkeypatch.setattr(worker, "_previous_process_killed_for_memory", lambda since: True)
    monkeypatch.setattr(worker, "_stop_orphan_container", lambda job_id: order.append(("stop", job_id)))
    monkeypatch.setattr(worker, "_release_orphan_slot", lambda job_id: order.append(("release", job_id)))

    def claim():
        order.append(("claim", WorkspaceBacktestReference.objects.get(job_id="orphan").status))
        return None  # nothing to run; with once=True the worker then exits

    monkeypatch.setattr(worker, "_claim_pending_job", claim)

    assert worker.run_worker(once=True) == 0
    assert order == [("stop", "orphan"), ("release", "orphan"), ("claim", "failed")]
    assert "ran out of memory" in WorkspaceBacktestReference.objects.get(job_id="orphan").error_message
