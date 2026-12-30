"""The backtest worker and the paper runner hold no database connection while they wait (#1254).

Neither is a web request, so Django never closes their connections for them: the worker kept one
between polls and through a whole LEAN run, and the paper runner kept one between its passes.
"""

import sys
import threading
import time
from datetime import datetime

import pytest
from django.db import connection

from apps.sigmarail_bridge.models import WorkspaceBacktestReference, WorkspaceDeploymentReference
from sigmarail_lab.live.store import DjangoStore
from sigmarail_studio_mcp.backtest_runner import runner, worker

# A plain database test runs inside a transaction, whose connection is always kept.
pytestmark = pytest.mark.django_db(transaction=True)


def _holds_a_connection():
    """Whether the calling thread has a database connection open."""
    return connection.connection is not None


def _job(user, tenant, job_id, status):
    return WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="ir-1", job_id=job_id, run_id=job_id, status=status,
        strategy_snapshot={"kind": "sigmarail.strategy"},
        configuration={"start_date": "2025-01-02", "end_date": "2025-03-31", "strategy_schema_version": 3,
                       "v3_run_spec": {"start": "2025-01-02", "end": "2025-03-31"}},
    )


@pytest.fixture
def started_worker(monkeypatch):
    """The worker past its start-up checks, stopping at its first wait between polls."""
    held = []
    test_thread, real_sleep = threading.get_ident(), time.sleep

    def wait(seconds):
        # ``worker.time`` is the shared module: a background thread's retry waits here too.
        if threading.get_ident() != test_thread:
            real_sleep(seconds)
            return
        held.append((seconds, _holds_a_connection()))
        worker._STOP = True

    monkeypatch.setattr(worker, "_STOP", False)
    monkeypatch.setattr(worker, "_django_setup", lambda: None)
    monkeypatch.setattr(worker, "_add_log_file", lambda: None)
    monkeypatch.setattr(worker, "_touch_heartbeat", lambda: None)
    monkeypatch.setattr(runner, "preflight", lambda: {"ready": True})
    monkeypatch.setattr(worker.time, "sleep", wait)
    return held


def test_the_worker_holds_no_connection_between_polls(started_worker):
    assert worker.run_worker(poll_seconds=5.0) == 0
    assert started_worker == [(5.0, False)]


def test_the_worker_starts_a_claimed_run_without_a_connection(started_worker, user, tenant, monkeypatch):
    _job(user, tenant, "job-1", "pending")
    runs = []
    monkeypatch.setattr(worker, "_run_claimed_job", lambda job: runs.append((job["job_id"], _holds_a_connection())))

    assert worker.run_worker(once=True) == 0
    assert runs == [("job-1", False)]
    assert WorkspaceBacktestReference.objects.get(job_id="job-1").status == "running"


def test_a_failed_claim_gives_its_connection_back(started_worker, user, tenant, monkeypatch):
    _job(user, tenant, "job-1", "pending")

    def broken(self, **kwargs):
        raise RuntimeError("the save failed")

    monkeypatch.setattr(WorkspaceBacktestReference, "save", broken)
    assert worker.run_worker(poll_seconds=5.0) == 0
    assert started_worker == [(5.0, False)]
    # The claim's transaction was rolled back, so the job is still queued.
    assert WorkspaceBacktestReference.objects.get(job_id="job-1").status == "pending"


def test_a_run_holds_no_connection_after_each_look_at_its_job(user, tenant):
    _job(user, tenant, "job-1", "running")
    assert _holds_a_connection() is True

    assert runner._postgres_job_status("job-1") == "running"
    assert _holds_a_connection() is False

    assert runner._update_postgres_job("job-1", status="running", stage="waiting") is True
    assert _holds_a_connection() is False
    assert WorkspaceBacktestReference.objects.get(job_id="job-1").progress == {"stage": "waiting"}


def test_the_thread_following_lean_ends_without_a_connection(user, tenant, tmp_path, monkeypatch):
    _job(user, tenant, "job-1", "cancelled")
    stopped, held_at_end = [], []

    class ClickHouse:
        def close(self):  # the last thing the following thread does
            held_at_end.append(_holds_a_connection())

    monkeypatch.setattr(runner, "_stop_lean_container", stopped.append)
    returncode = runner._run_lean_process(
        [sys.executable, "-c", "import time; time.sleep(30)"], lean_root=tmp_path, log_path=tmp_path / "lean.log",
        job_id="job-1", ir_id="ir-1", start_date="2025-01-02", end_date="2025-03-31",
        started_at=datetime.utcnow(), output_path=tmp_path, postgres_control=True, runner_id="worker",
        merged_env={}, original_submitted_at=datetime.utcnow(), lean_project="SigmaRailTradingLab",
        get_client=ClickHouse,
    )
    assert returncode == -15  # ended by the cancellation, not by itself
    assert stopped == ["job-1"]
    assert held_at_end == [False]


def test_the_paper_runner_holds_no_connection_between_passes(user, tenant):
    WorkspaceDeploymentReference.objects.create(
        tenant=tenant, created_by=user, deployment_id="paper-1", ir_id="ir-1", requested_action="start")
    assert _holds_a_connection() is True

    assert [d.deployment_id for d in DjangoStore().deployments()] == ["paper-1"]
    assert _holds_a_connection() is False

    assert DjangoStore().report("paper-1", "running", action="start") is True
    assert _holds_a_connection() is False
    assert WorkspaceDeploymentReference.objects.get(deployment_id="paper-1").runner_status == "running"


@pytest.mark.django_db  # inside a transaction, unlike the tests above
def test_a_connection_inside_a_transaction_is_kept(user, tenant):
    _job(user, tenant, "job-1", "running")
    assert connection.in_atomic_block is True

    assert runner._postgres_job_status("job-1") == "running"
    # Closed, the transaction would be lost: the job unsaved and every later query refused.
    assert WorkspaceBacktestReference.objects.get(job_id="job-1").status == "running"
