"""The backtest run list reads only the run tables (``sigmarail.features.backtest_runs``)."""

from __future__ import annotations

from sigmarail.features.backtest_runs import list_backtest_runs


class _Result:
    def __init__(self, columns, rows):
        self.column_names = columns
        self.result_rows = rows


class FakeClient:
    def __init__(self, runs=(), jobs=()):
        self.runs, self.jobs, self.calls = list(runs), list(jobs), []

    def query(self, sql, parameters=None):
        parameters = parameters or {}
        self.calls.append((sql, parameters))
        table = self.jobs if "backtest_jobs" in sql else self.runs
        key = "run_id"
        rows = [r for r in table if "ids" not in parameters or r[key] in parameters["ids"]]
        if "count()" in sql:
            return _Result(["n"], [[len(rows)]])
        columns = list(rows[0]) if rows else []
        return _Result(columns, [[r[c] for c in columns] for r in rows])


RUN = {"run_id": "r1", "ir_id": "s", "run_timestamp": "2026-11-30 10:00:00", "period_start": "2022-06-15"}
JOB = {"run_id": "j1", "ir_id": "s", "status": "running", "run_timestamp": "2026-11-29 09:00:00"}


def test_no_visible_runs_reads_nothing():
    client = FakeClient([RUN])
    assert list_backtest_runs(client, []) == {"runs": [], "total": 0}
    assert client.calls == []


def test_runs_are_limited_to_the_given_ids_and_no_strategy_table_is_read():
    client = FakeClient([RUN, {**RUN, "run_id": "other"}])
    out = list_backtest_runs(client, ["r1"], include_jobs=False)
    assert [r["run_id"] for r in out["runs"]] == ["r1"]
    assert out["runs"][0]["status"] == "done"
    assert out["total"] == 1
    assert all("has(%(ids)s" in sql for sql, _ in client.calls)
    assert not any("strategy_algorithm_specs" in sql for sql, _ in client.calls)


def test_unfinished_jobs_come_first_with_empty_metrics():
    client = FakeClient([RUN], [JOB, {**JOB, "run_id": "r1", "status": "failed"}])
    out = list_backtest_runs(client, ["r1", "j1"])
    assert [(r["run_id"], r["status"]) for r in out["runs"]] == [("j1", "running"), ("r1", "done")]
    assert out["runs"][0]["total_return"] is None and out["runs"][0]["total_orders"] == 0


def test_an_active_status_filter_skips_completed_runs():
    client = FakeClient([RUN], [JOB])
    out = list_backtest_runs(client, None, status="running")
    assert [r["run_id"] for r in out["runs"]] == ["j1"]
    assert not any("strategy_runs" in sql for sql, _ in client.calls)
    assert client.calls[0][1]["j_status"] == "running"
