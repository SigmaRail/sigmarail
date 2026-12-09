"""The backtest job status the MCP reads (GetSigmaRailBacktestJob, ListSigmaRailBacktestJobs)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.sigmarail_bridge.graphql import Query
from apps.sigmarail_bridge.models import WorkspaceBacktestReference

pytestmark = pytest.mark.django_db

CAPTURE_PROGRESS = {
    "stage": "capture",
    "capture_phase": "members",
    "capture_dates_done": 120,
    "capture_dates_total": 470,
    "started_at": "2026-12-02T03:00:00",
    "last_heartbeat": "2026-12-02T03:04:10",
    "last_log_line": "Capturing Universe rows (members): 120 of 470 decision dates",
}


def test_job_status_shows_the_capture_stage_and_dates_done_of_total(user, tenant):
    """Issues #135 and #183: a job capturing its Universe rows says so, and how far it is."""
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="job-capturing", run_id="job-capturing",
        status="running", progress=CAPTURE_PROGRESS,
        configuration={"start_date": "2025-01-02", "end_date": "2026-11-10", "strategy_schema_version": 3},
    )
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        one = Query.resolve_sigmarail_backtest_job(None, info, "job-capturing", "tenant")
        listed = Query.resolve_sigmarail_backtest_jobs(None, info, "tenant")

    assert one["status"] == "running"
    assert one["progress"] == CAPTURE_PROGRESS
    job = next(j for j in listed["jobs"] if j["job_id"] == "job-capturing")
    progress = job["progress"]
    assert (progress["stage"], progress["capture_dates_done"], progress["capture_dates_total"]) == ("capture", 120, 470)


PERSISTENCE_TRACEBACK = (
    "Backtest result persistence failed: insert_strategy_run.py failed (rc=1): Traceback (most recent call last):\n"
    '  File "/Users/someone/sigmarail/trading_lab/scripts/insert_strategy_run.py", line 301, in <module>\n'
    "RuntimeError: Artifact too large (> 15000000 bytes): /Users/someone/backtests/x/sigmarail-v3-sessions.json"
)


def test_a_failed_job_says_why_in_words_with_a_next_step_and_whether_a_retry_may_help(user, tenant):
    """Issue #445: GraphQL (and so the MCP) serves a failed job's reason, not only its traceback."""
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="job-too-large", run_id="job-too-large",
        status="failed", error_message=PERSISTENCE_TRACEBACK,
        configuration={"start_date": "2025-01-02", "end_date": "2026-11-10", "strategy_schema_version": 3},
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="job-running", run_id="job-running",
        status="running", configuration={"start_date": "2025-01-02", "end_date": "2026-11-10"},
    )
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        one = Query.resolve_sigmarail_backtest_job(None, info, "job-too-large", "tenant")
        listed = Query.resolve_sigmarail_backtest_jobs(None, info, "tenant")
        runs = Query.resolve_sigmarail_backtest_runs(None, info, "tenant")

    failure = one["failure"]
    assert failure["code"] == "result_too_large"
    assert failure["label"] == "Result too large to store"
    assert failure["sentence"] == "The backtest finished, but its results were too large to store."
    assert failure["retry_may_help"] is False
    assert "date range" in failure["next_step"]
    assert "Artifact too large" in failure["details"] and "/Users/" not in failure["details"]
    # The recorded error is unchanged: the reason is read from it.
    assert one["error_message"] == PERSISTENCE_TRACEBACK

    by_id = {job["job_id"]: job for job in listed["jobs"]}
    assert by_id["job-too-large"]["failure"] == failure
    assert by_id["job-running"]["failure"] is None
    assert {run["job_id"]: run["failure"] for run in runs["runs"]} == {"job-too-large": failure, "job-running": None}


def test_a_run_shows_its_documents_schedule_and_title():
    """ADR 0096: run views show the schedule of the document the run used."""
    from apps.sigmarail_bridge.graphql import run_schedule

    assert run_schedule({"schedule": {"decide": "at_close"}}) == {"decide": "at_close", "title": "Trade at the close"}
    assert run_schedule({"schedule": {"decide": "before_open", "minutes": 30}}) == {
        "decide": "before_open", "minutes": 30, "title": "Trade at the open"}
    assert run_schedule({"schedule": {"decide": "later_mode"}}) == {"decide": "later_mode", "title": None}
    assert run_schedule(None) is None and run_schedule({}) is None
