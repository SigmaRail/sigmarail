"""The backtest run list reads only the run tables (``sigmarail.features.backtest_runs``)."""

from __future__ import annotations

from sigmarail.features.backtest_runs import list_backtest_runs


class _Result:
    def __init__(self, columns, rows):
        self.column_names = columns
        self.result_rows = rows


class FakeClient:
    def __init__(self, runs=()):
        self.runs, self.calls = list(runs), []

    def query(self, sql, parameters=None):
        parameters = parameters or {}
        self.calls.append((sql, parameters))
        rows = [r for r in self.runs if "ids" not in parameters or r["run_id"] in parameters["ids"]]
        if "count()" in sql:
            return _Result(["n"], [[len(rows)]])
        columns = list(rows[0]) if rows else []
        return _Result(columns, [[r[c] for c in columns] for r in rows])


RUN = {"run_id": "r1", "ir_id": "s", "run_timestamp": "2026-11-30 10:00:00", "period_start": "2022-06-15"}


def test_no_visible_runs_reads_nothing():
    client = FakeClient([RUN])
    assert list_backtest_runs(client, []) == {"runs": [], "total": 0}
    assert client.calls == []


def test_runs_are_limited_to_the_given_ids_and_no_strategy_table_is_read():
    client = FakeClient([RUN, {**RUN, "run_id": "other"}])
    out = list_backtest_runs(client, ["r1"])
    assert [r["run_id"] for r in out["runs"]] == ["r1"]
    assert out["runs"][0]["status"] == "done"
    assert out["total"] == 1
    assert all("has(%(ids)s" in sql for sql, _ in client.calls)
    assert not any("strategy_algorithm_specs" in sql or "backtest_jobs" in sql for sql, _ in client.calls)


def test_filters_become_bound_parameters():
    client = FakeClient([RUN])
    list_backtest_runs(client, ["r1"], ir_id=" s ", min_sharpe=1, run_type="all")
    sql, params = client.calls[-1]
    assert "ir_id = %(ir_id)s" in sql and params["ir_id"] == "s"
    assert params["min_sharpe"] == 1.0
    assert "run_type" not in sql.split("FROM", 1)[1]
