"""A failed run's report shows what the run left instead of not_found (#148)."""

from __future__ import annotations

import json

import pytest

from sigmarail.features.backtest_report import get_backtest_report
from tests.test_session_record_file import in_parts

FAILURE = {
    "kind": "sigmarail.run_failure", "version": 1, "status": "failed", "returncode": 1,
    "error_message": "lean exited rc=1", "cause": "AAA: no raw close for the decision date",
    "runtime_errors": [{"at": "09/09/2025 13:00:00 UTC", "context": "Scheduled event",
                        "message": "AAA: no raw close for the decision date"}],
    "algorithm_log_tail": ["2025-09-09 16:00:00 Runtime Error: AAA: no raw close for the decision date"],
    "partial_statistics": {"Total Orders": "1", "End Equity": "100500"},
}
PARTIAL_SESSIONS = {
    "kind": "sigmarail.v3.sessions", "version": 0,
    "run_spec": {"benchmark": "SPY", "cash": 100000.0, "start": "2025-09-01", "end": "2025-12-31",
                 "costs": {"commission_minimum": 1.0, "commission_per_share": 0.005, "slippage_bps": 0.0}},
    "decisions": [], "slot_records": [], "corporate_actions": [], "orders": [],
    "sessions": [{"session": "2025-09-08", "cash": 90000.0, "equity": 100500.0, "total_fees": 1.0,
                  "positions": {"BBB": {"quantity": 100, "close": 105.0, "value": 10500.0}}, "orders": []}],
    "failure": {"session": "2025-09-09", "error": "NotRunnable: AAA: no raw close for the decision date"},
}


class _Rows:
    def __init__(self, columns, rows):
        self.column_names, self.result_rows = columns, rows


class _Client:
    """A run with no strategy_runs row, only the given artifacts."""

    def __init__(self, artifacts):
        self.artifacts = artifacts

    def query(self, sql, parameters=None):
        if "FROM strategy_runs" in sql:
            return _Rows([], [])
        stored = {t: p if isinstance(p, str) else json.dumps(p) for t, p in self.artifacts.items()}
        if "artifact_type = 'v3_sessions'" in sql:
            return _Rows(["artifact_json"], [(p,) for t, p in stored.items() if t == "v3_sessions"])
        if "artifact_json" not in sql:
            return _Rows(["artifact_type"], [(t,) for t in stored])
        assert "artifact_type != 'v3_sessions'" in sql  # the large one is never read with the others
        return _Rows(["artifact_type", "artifact_json"], [(t, p) for t, p in stored.items() if t != "v3_sessions"])


@pytest.mark.parametrize("sessions", [PARTIAL_SESSIONS, in_parts(PARTIAL_SESSIONS)], ids=["plain", "in parts"])
def test_a_failed_run_report_shows_the_failure_and_partial_sessions(sessions):
    client = _Client({"algorithm_log": FAILURE, "order_events": [], "v3_sessions": sessions})

    report = get_backtest_report(client, "failed-run")

    assert (report["run_id"], report["status"], report["metrics"]) == ("failed-run", "failed", None)
    assert report["failure"]["cause"] == "AAA: no raw close for the decision date"
    assert report["failure"]["partial_statistics"]["End Equity"] == "100500"
    assert report["warnings"] == ["The run failed and has no metrics: AAA: no raw close for the decision date"]
    assert report["v3_sessions"]["failure"]["session"] == "2025-09-09"
    assert float(report["accounting_evidence"]["final_equity"]) == 100500.0
    assert report["accounting_evidence"]["final_holdings_count"] == 1
    assert {r["artifact_type"] for r in report["artifact_refs"]} == {"algorithm_log", "order_events", "v3_sessions"}


def test_a_run_with_neither_a_row_nor_a_failure_record_is_not_found():
    assert get_backtest_report(_Client({}), "missing")["code"] == "not_found"
    other_log = {"kind": "something.else"}
    assert get_backtest_report(_Client({"algorithm_log": other_log}), "missing")["code"] == "not_found"
