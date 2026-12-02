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
