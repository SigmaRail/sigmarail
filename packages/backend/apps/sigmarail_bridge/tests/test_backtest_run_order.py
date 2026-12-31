"""The run list orders job rows and finished runs by time, not text (#607)."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.sigmarail_bridge import backtest_runs
from apps.sigmarail_bridge.backtest_runs import run_time

# The suite's autouse fixtures (a free plan price) write to the database, so every test needs it.
pytestmark = pytest.mark.django_db


def test_run_time_reads_both_stored_forms_as_utc():
    # A job row's ISO time with a zone, and ClickHouse's UTC time with no zone.
    assert run_time("2026-12-07T17:04:00+00:00") == run_time("2026-12-07 17:04:00")
    assert run_time("2026-12-07T12:04:00-05:00") == run_time("2026-12-07 17:04:00")
    assert run_time("2026-12-07T17:04:00Z") == run_time("2026-12-07 17:04:00")
    assert run_time(datetime(2026, 12, 7, 17, 4)) == run_time("2026-12-07 17:04:00")
    assert run_time(datetime(2026, 12, 7, 17, 4, tzinfo=timezone.utc)) == run_time("2026-12-07 17:04:00")


def test_run_time_puts_missing_or_unreadable_times_last():
    assert run_time(None) == float("-inf")
    assert run_time("") == float("-inf")
    assert run_time("not a time") == float("-inf")


class _Manager:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, **_kwargs):
        return _Rows(self.rows)


class _Rows(list):
    def first(self):
        return self[0] if self else None


READER = SimpleNamespace(id=1)


def _job(job_id: str, status: str, created: str):
    return SimpleNamespace(
        job_id=job_id, run_id="", ir_id="ir-1", status=status, error_message="",
        configuration={}, progress={}, created_at=datetime.fromisoformat(created), updated_at=None,
        strategy_content_hash="", strategy_snapshot=None,
    )


def test_list_orders_mixed_forms_by_time_before_taking_the_newest():
    # Text order would put "2026-12-07T09:00…" above "2026-12-07 21:19" ("T" sorts after " "),
    # though the finished run is twelve hours newer.
    references = [
        _job("job-morning", "failed", "2026-12-07T09:00:00+00:00"),
        _job("job-older", "cancelled", "2026-12-06T23:00:00+00:00"),
        SimpleNamespace(job_id="run-evening", run_id="run-evening", ir_id="ir-1", status="done",
                        error_message="", configuration={}, progress={}, created_at=None,
                        strategy_content_hash="", strategy_snapshot=None),
    ]
    finished = {
        "runs": [{"run_id": "run-evening", "ir_id": "ir-1", "status": "done",
                  "run_timestamp": "2026-12-07 21:19:00"}],
        "total": 1,
    }
    with (
        patch.object(backtest_runs.WorkspaceBacktestReference, "objects", _Manager(references)),
        patch.object(backtest_runs.WorkspaceStrategyReference, "objects", _Manager([])),
        patch.object(backtest_runs, "list_backtest_runs", return_value=finished),
    ):
        result = backtest_runs.list_workspace_backtest_runs(object(), object(), user=READER, limit=2)

    assert [run["run_id"] for run in result["runs"]] == ["run-evening", "job-morning"]
    assert result["total"] == 3


def test_a_failed_job_row_in_the_run_list_carries_its_reason():
    """Issue #445: Studio's run list gets the failure's reason beside the recorded error."""
    failed = _job("job-restarted", "failed", "2026-12-07T09:00:00+00:00")
    failed.error_message = "Stopped because the backtest worker restarted while this job was running (worker w1)."
    with (
        patch.object(backtest_runs.WorkspaceBacktestReference, "objects", _Manager([failed])),
        patch.object(backtest_runs.WorkspaceStrategyReference, "objects", _Manager([])),
        patch.object(backtest_runs, "list_backtest_runs", return_value={"runs": [], "total": 0}),
    ):
        result = backtest_runs.list_workspace_backtest_runs(object(), object(), user=READER, limit=5)

    (row,) = result["runs"]
    assert row["failure"]["code"] == "worker_restarted"
    assert row["failure"]["retry_may_help"] is True
    assert row["error_message"].startswith("Stopped because the backtest worker restarted")
