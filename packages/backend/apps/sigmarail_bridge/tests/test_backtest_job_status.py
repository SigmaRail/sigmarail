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


def test_the_rest_run_and_job_routes_serve_the_runs_schedule(user, tenant, tenant_membership_factory):
    """#842: Studio's run pages read REST, so the job list, a job and the run list carry the
    schedule of the document each run used, as the GraphQL views do (ADR 0096)."""
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    from apps.sigmarail_bridge import backtest_runs

    at_close = {"kind": "sigmarail.strategy", "version": 3, "schedule": {"decide": "at_close"}}
    at_open = {"kind": "sigmarail.strategy", "version": 3, "schedule": {"decide": "before_open", "minutes": 30}}
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="job-close", run_id="job-close",
        status="running", strategy_snapshot=at_close, configuration={},
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="job-open", run_id="run-open",
        status="done", strategy_snapshot=at_open, configuration={},
    )
    close = {"decide": "at_close", "title": "Trade at the close"}
    open_ = {"decide": "before_open", "minutes": 30, "title": "Trade at the open"}

    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    headers = {"HTTP_X_TENANT_ID": to_global_id("TenantType", tenant.id)}
    listed = client.get("/api/backtests/jobs", **headers)
    assert listed.status_code == 200, listed.content
    assert {job["job_id"]: job["schedule"] for job in listed.json()["jobs"]} == {"job-close": close, "job-open": open_}
    one = client.get("/api/backtests/jobs/job-close", **headers)
    assert one.status_code == 200, one.content
    assert one.json()["schedule"] == close

    finished = {"runs": [{"run_id": "run-open", "ir_id": "spy-v3", "status": "done",
                          "run_timestamp": "2026-12-07 21:19:00"}], "total": 1}
    with patch.object(backtest_runs, "list_backtest_runs", return_value=finished):
        runs = backtest_runs.list_workspace_backtest_runs(tenant, object(), user=user)
    assert {run["run_id"]: run["schedule"] for run in runs["runs"]} == {"job-close": close, "run-open": open_}


def test_a_run_says_its_phase_and_the_sessions_simulated():
    """#861: where a run is, in words, from its job status and the stage the worker records."""
    from apps.sigmarail_bridge.backtest_runs import run_phase, run_sessions

    def code(status, stage=None):
        return run_phase(status, {"stage": stage} if stage else {})["code"]

    assert code("pending") == "queued"
    assert [code("running", s) for s in ("waiting", "capture", "backtest", "report")] == [
        "waiting", "preparing", "simulating", "reporting"]
    assert code("running") == "simulating"
    assert [code(s) for s in ("done", "failed", "cancelled")] == ["done", "failed", "cancelled"]
    assert run_phase("running", {"stage": "capture"}) == {"code": "preparing", "title": "Preparing data"}
    assert run_phase("later_status", None) is None

    assert run_sessions({"sessions_done": 120, "sessions_total": 470, "current_sim_date": "2025-06-03T00:00:00"}) == {
        "done": 120, "total": 470, "date": "2025-06-03"}
    assert run_sessions({"progress_pct": 0.4}) is None and run_sessions(None) is None
    assert run_sessions({"sessions_done": 1, "sessions_total": 0}) is None


def test_the_rest_job_routes_serve_the_phase_and_sessions(user, tenant, tenant_membership_factory):
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="job-sim", run_id="job-sim", status="running",
        progress={"stage": "backtest", "sessions_done": 12, "sessions_total": 250, "current_sim_date": "2025-01-21"},
        configuration={},
    )
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    headers = {"HTTP_X_TENANT_ID": to_global_id("TenantType", tenant.id)}
    expected = ({"code": "simulating", "title": "Simulating"}, {"done": 12, "total": 250, "date": "2025-01-21"})
    listed = client.get("/api/backtests/jobs", **headers).json()["jobs"]
    assert [(job["phase"], job["sessions"]) for job in listed] == [expected]
    one = client.get("/api/backtests/jobs/job-sim", **headers).json()
    assert (one["phase"], one["sessions"]) == expected


def test_job_and_run_views_serve_a_stored_alpha_and_beta_as_unknown(user, tenant, tenant_membership_factory):
    """#1238: jobs finished before the fix keep LEAN's 0 for both in their stored summary."""
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="job-old", run_id="job-old", status="done",
        configuration={}, result_summary={"total_return": 0.12, "alpha": 0.0, "beta": 0.0},
    )
    served = {"total_return": 0.12, "alpha": None, "beta": None}
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        assert Query.resolve_sigmarail_backtest_job(None, info, "job-old", "tenant")["result_summary"] == served
        assert Query.resolve_sigmarail_backtest_jobs(None, info, "tenant")["jobs"][0]["result_summary"] == served
        assert Query.resolve_sigmarail_backtest_runs(None, info, "tenant")["runs"][0]["result_summary"] == served

    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    headers = {"HTTP_X_TENANT_ID": to_global_id("TenantType", tenant.id)}
    assert client.get("/api/backtests/jobs", **headers).json()["jobs"][0]["result_summary"] == served
    assert client.get("/api/backtests/jobs/job-old", **headers).json()["result_summary"] == served


V3 = {"kind": "sigmarail.strategy", "version": 3}


def test_every_job_list_serves_a_title_only_to_a_user_who_may_use_the_strategy(
        user, user_factory, tenant, tenant_membership_factory):
    """A job's ``strategy_title`` follows the deployment's rule in the three lists that serve it:
    the owner reads the title; another member reads ``None`` until the strategy is shared. A
    strategy that is gone or untitled reads ``None``, never its identifier. A job with no period
    recorded serves ``None`` for each date, and one with a period serves it as stored."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    from apps.sigmarail_bridge import backtest_runs
    from apps.sigmarail_bridge.deployments import Reads
    from apps.sigmarail_bridge.models import WorkspaceStrategyReference

    for ir_id, title in (("leaders", "RS leaders"), ("untitled", "")):
        WorkspaceStrategyReference.objects.create(
            tenant=tenant, owner_user=user, ir_id=ir_id, title=title, spec=V3, spec_schema_version=3)
    periods = ({"start_date": "2025-01-02", "end_date": "2026-11-10"}, {}, {"start_date": ""}, {})
    for n, ir_id in enumerate(("leaders", "untitled", "gone", "leaders")):
        WorkspaceBacktestReference.objects.create(
            tenant=tenant, created_by=user, ir_id=ir_id, job_id=f"job-{n}", run_id=f"job-{n}",
            status="pending", configuration=periods[n])
    other = user_factory()
    for member in (user, other):
        tenant_membership_factory(user=member, tenant=tenant)
    owner_reads = {"job-0": "RS leaders", "job-1": None, "job-2": None, "job-3": "RS leaders"}
    nothing = dict.fromkeys(owner_reads)
    dates = {"job-0": ("2025-01-02", "2026-11-10"), "job-1": (None, None), "job-2": (None, None),
             "job-3": (None, None)}

    def graphql_jobs(reader):
        info = SimpleNamespace(context=SimpleNamespace(user=reader))
        with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
            return Query.resolve_sigmarail_backtest_jobs(None, info, "tenant")["jobs"]

    def rest_jobs(reader):
        client = APIClient()
        client.force_authenticate(user=reader)
        response = client.get("/api/backtests/jobs", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))
        assert response.status_code == 200, response.content
        return response.json()["jobs"]

    def run_list(reader):
        with patch.object(backtest_runs, "list_backtest_runs", return_value={"runs": [], "total": 0}):
            return backtest_runs.list_workspace_backtest_runs(tenant, object(), user=reader)["runs"]

    def titles(jobs):
        return {job["run_id"]: job["strategy_title"] for job in jobs}

    for jobs_for in (graphql_jobs, rest_jobs, run_list):
        assert titles(jobs_for(user)) == owner_reads, jobs_for.__name__
        assert titles(jobs_for(other)) == nothing, jobs_for.__name__
    for jobs_for in (graphql_jobs, rest_jobs):
        assert {job["job_id"]: (job["start_date"], job["end_date"]) for job in jobs_for(user)} == dates
    assert {job["run_id"]: (job["period_start"], job["period_end"]) for job in run_list(user)} == dates

    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(is_shared=True)
    for jobs_for in (graphql_jobs, rest_jobs, run_list):
        assert titles(jobs_for(other)) == owner_reads, jobs_for.__name__

    # One list shares its reads: two jobs of one strategy read that strategy once.
    reads = Reads(tenant, user)
    references = list(WorkspaceBacktestReference.objects.filter(ir_id="leaders"))
    with CaptureQueriesContext(connection) as queries:
        assert [backtest_runs.job_fields(r, reads)["strategy_title"] for r in references] == ["RS leaders"] * 2
    assert len(queries) == 1


def test_the_job_list_counts_what_finished_since_a_time_over_every_job_not_one_page(user, tenant, tenant_membership_factory):
    """Issue 1654: the Dashboard's "finished today" is counted by the server over all of a
    workspace's jobs, so an account with more jobs than one page still gets the right number."""
    from datetime import datetime, timezone

    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    def make(job_id, status, completed_at=None):
        progress = {"completed_at": completed_at} if completed_at else {}
        WorkspaceBacktestReference.objects.create(
            tenant=tenant, created_by=user, ir_id="spy-v3", job_id=job_id, run_id=job_id, status=status,
            progress=progress, configuration={})

    # Two finished in the day asked about, written as the worker writes them: UTC with no zone.
    make("today-a", "done", "2026-12-30T05:00:00")
    make("today-b", "done", "2026-12-30 18:30:00.250000")
    # Not counted: finished a second before the day began, failed in the day, done with no time.
    make("yesterday", "done", "2026-12-30T04:59:59")
    make("failed", "failed", "2026-12-30T12:00:00")
    make("untimed", "done")
    # 51 newer jobs, so the two that count are past the first page of 50.
    for n in range(51):
        make(f"waiting-{n}", "pending")

    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    headers = {"HTTP_X_TENANT_ID": to_global_id("TenantType", tenant.id)}
    # A viewer five hours behind UTC: their 30 Dec begins at 05:00 UTC.
    answer = client.get("/api/backtests/jobs", {"limit": 50, "finished_since": "2026-12-30T05:00:00.000Z"}, **headers)
    assert answer.status_code == 200, answer.content
    body = answer.json()
    assert len(body["jobs"]) == 50
    assert {job["status"] for job in body["jobs"]} == {"pending"}
    assert body["finished_since"] == 2
    # The same day begins five hours earlier for a viewer on UTC, which takes in "yesterday".
    assert client.get("/api/backtests/jobs", {"finished_since": "2026-12-30T00:00:00+00:00"}, **headers).json()["finished_since"] == 3
    # A job last written before the time asked about isn't read at all.
    WorkspaceBacktestReference.objects.filter(job_id="today-a").update(updated_at=datetime(2026, 12, 29, tzinfo=timezone.utc))
    assert client.get("/api/backtests/jobs", {"finished_since": "2026-12-30T05:00:00Z"}, **headers).json()["finished_since"] == 1
    # Not asked for, not served; a time that can't be read is refused.
    assert "finished_since" not in client.get("/api/backtests/jobs", **headers).json()
    refused = client.get("/api/backtests/jobs", {"finished_since": "today"}, **headers)
    assert (refused.status_code, refused.json()) == (400, {"detail": "finished_since must be an ISO 8601 time"})
