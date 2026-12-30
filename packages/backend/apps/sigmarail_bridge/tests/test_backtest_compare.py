"""Comparing two of a workspace's runs (ADR 0147 rules 1 and 9, #1557)."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.sigmarail_bridge.graphql import Query
from apps.sigmarail_bridge.models import WorkspaceBacktestReference

pytestmark = pytest.mark.django_db

DAYS = ["2025-01-02", "2025-01-03", "2025-01-06"]
NOT_FOUND = {
    "error": "One or more backtest runs were not found.", "code": "not_found",
    "reason": "One or both backtests weren't found in this workspace. List the workspace's runs to find the right "
              "ones.",
}


def _record(equity):
    return {
        "kind": "sigmarail.v3.sessions", "version": 0,
        "run_spec": {"benchmark": "SPY", "cash": 1000.0,
                     "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 5}},
        "decisions": [{"session": day, "data_through": day, "skipped": False} for day in DAYS],
        "slot_records": [], "orders": [],
        "sessions": [{"session": day, "cash": 0.0, "equity": value, "total_fees": 0.0, "positions": {}, "orders": []}
                     for day, value in zip(DAYS, equity, strict=True)],
    }


RECORDS = {"run-a": _record([1000.0, 800.0, 1100.0]), "run-b": _record([1000.0, 900.0, 1200.0])}
#: run-a's figures and run-b's: a missing Sharpe, a whole number and a fraction.
REPORTS = {
    run_id: {"run_id": run_id, "ir_id": "alpha", "status": "completed",
             "period": {"start": DAYS[0], "end": DAYS[-1]}, "metrics": metrics}
    for run_id, metrics in {
        "run-a": {"total_return": 0.1, "max_drawdown": 0.2, "sharpe_ratio": None, "total_orders": 3},
        "run-b": {"total_return": 0.2, "max_drawdown": 0.1, "sharpe_ratio": 1.5, "total_orders": 7},
    }.items()
}


class _Rows:
    def __init__(self, rows):
        self.column_names, self.result_rows = ["artifact_json"], rows


class _Client:
    closed = False

    def __init__(self, records):
        self.records = records

    def query(self, sql, parameters=None):
        assert not self.closed, "the comparison is read before the client closes"
        record = self.records.get(parameters["run_id"])
        return _Rows([] if record is None else [(json.dumps(record),)])

    def close(self):
        self.closed = True


def _run(user, tenant, run_id, status="done", **fields):
    return WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, job_id=run_id, run_id=run_id, status=status,
        **{"ir_id": "alpha", "strategy_content_hash": "aa", "configuration": {}} | fields)


def _compare(user, tenant, a="run-a", b="run-b", reports=REPORTS, records=RECORDS):
    client = _Client(records)

    def report(_client, run_id):
        return reports.get(run_id) or {"error": f"run not found: {run_id}", "code": "not_found"}

    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant), \
            patch("apps.sigmarail_bridge.graphql._clickhouse_client", return_value=client) as opened, \
            patch("sigmarail.features.backtest_report.get_backtest_report", side_effect=report):
        result = Query.resolve_sigmarail_backtest_compare(
            None, SimpleNamespace(context=SimpleNamespace(user=user)), a, b, "tenant")
    assert client.closed is opened.called
    return result, opened.called


def test_todays_fields_keep_their_names_and_values(user, tenant):
    _run(user, tenant, "run-a")
    _run(user, tenant, "run-b")
    result, _ = _compare(user, tenant)

    missing = {"a": None, "b": None, "delta": None}
    period = {"start": "2025-01-02", "end": "2025-01-06"}
    assert {key: result[key] for key in ("run_a", "run_b", "diff")} == {
        "run_a": {"run_id": "run-a", "ir_id": "alpha", "period": period},
        "run_b": {"run_id": "run-b", "ir_id": "alpha", "period": period},
        "diff": {
            "total_return": {"a": 0.1, "b": 0.2, "delta": 0.1}, "annual_return": missing,
            "sharpe_ratio": {"a": None, "b": 1.5, "delta": None}, "sortino_ratio": missing,
            "max_drawdown": {"a": 0.2, "b": 0.1, "delta": -0.1}, "win_rate": missing, "profit_factor": missing,
            "total_orders": {"a": 3, "b": 7, "delta": 4}, "total_fees": missing,
        },
    }
    assert "error" not in result and "code" not in result


def test_the_shared_sessions_and_differences_come_beside_them(user, tenant):
    _run(user, tenant, "run-a", strategy_snapshot={"kind": "sigmarail.strategy", "version": 3, "name": "Alpha One"})
    _run(user, tenant, "run-b", ir_id="beta",
         strategy_snapshot={"kind": "sigmarail.strategy", "version": 3, "name": "Alpha Two"})
    result, _ = _compare(user, tenant)

    assert result["differences"][:2] == [
        "These runs are of different strategies: Alpha One in run A, Alpha Two in run B.",
        "Both runs cover the same 3 sessions, from 2025-01-02 to 2025-01-06."]
    shared = result["shared_sessions"]
    assert [(shared[run]["total_return"], shared[run]["max_drawdown"]) for run in ("run_a", "run_b")] == [
        (0.1, 0.2), (0.2, 0.1)]
    assert result["reason"] is None
    assert result["run_states"] == {"run_a": "done", "run_b": "done"}


def test_the_versions_come_from_the_stored_hashes(user, tenant):
    _run(user, tenant, "run-a")
    _run(user, tenant, "run-b", strategy_content_hash="bb")

    assert _compare(user, tenant)[0]["differences"][0] == "Both runs are of the same strategy, in different versions."


def test_a_saved_report_answers_whatever_the_stored_status(user, tenant):
    _run(user, tenant, "run-a")
    _run(user, tenant, "run-b", status="running")
    result, _ = _compare(user, tenant)

    assert result["diff"]["total_return"] == {"a": 0.1, "b": 0.2, "delta": 0.1}
    assert result["shared_sessions"]["sessions"] == 3
    assert result["reason"] is None
    assert result["run_states"] == {"run_a": "done", "run_b": "running"}


def test_a_run_without_a_session_record_keeps_todays_figures(user, tenant):
    _run(user, tenant, "run-a")
    # Run B's settings come from its stored configuration: 10 bps where run A's record states 5.
    spec = RECORDS["run-b"]["run_spec"]
    _run(user, tenant, "run-b",
         configuration={"v3_run_spec": spec | {"costs": spec["costs"] | {"slippage_bps": 10}}})
    result, _ = _compare(user, tenant, records={"run-a": RECORDS["run-a"]})

    assert result["diff"]["total_return"] == {"a": 0.1, "b": 0.2, "delta": 0.1}
    assert result["differences"] == ["Both runs used the same version of the same strategy.",
                                     "Slippage differs: 5 bps in run A, 10 bps in run B."]
    assert result["shared_sessions"] is None
    assert result["reason"] == ("Run B has no session record, so the runs can't be compared session by session. "
                                "Its report is still available.")


@pytest.mark.parametrize("status, sentence", [
    ("pending", "Run B is waiting to start, so there is nothing to compare yet. Compare the runs again when it has "
                "finished."),
    ("running", "Run B is still running, so there is nothing to compare yet. Compare the runs again when it has "
                "finished."),
])
def test_a_run_not_finished_says_so_beside_todays_error(user, tenant, status, sentence):
    _run(user, tenant, "run-a")
    _run(user, tenant, "run-b", status=status)
    result, _ = _compare(user, tenant, reports={"run-a": REPORTS["run-a"]})

    assert result == {
        "error": "run_b: run not found: run-b", "code": "not_found",
        "differences": [], "shared_sessions": None, "reason": sentence,
        "run_states": {"run_a": "done", "run_b": status},
    }


def test_a_failed_run_keeps_todays_error_and_gives_its_reason(user, tenant):
    _run(user, tenant, "run-a", status="failed")
    _run(user, tenant, "run-b")
    failed = {"run_id": "run-a", "status": "failed", "metrics": None}
    result, _ = _compare(user, tenant, reports={"run-a": failed, "run-b": REPORTS["run-b"]})

    assert (result["error"], result["code"]) == ("run_a: the run failed and has no metrics", "run_failed")
    assert result["reason"] == (
        "Run A failed, so it has no results to compare. Pick a finished run. The run stopped with an error, and no "
        "error message was recorded.")
    assert result["run_states"] == {"run_a": "failed", "run_b": "done"}


def test_another_workspaces_run_answers_as_two_unknown_ids_do(user, tenant, tenant_factory):
    _run(user, tenant, "run-a", status="running")
    _run(user, tenant_factory(), "run-b")

    assert _compare(user, tenant) == (NOT_FOUND, False)
    assert _compare(user, tenant, "run-b", "run-a") == (NOT_FOUND, False)
    assert _compare(user, tenant, "no-such-run", "nor-this") == (NOT_FOUND, False)
