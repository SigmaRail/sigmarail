"""The backtest run list reads only the run tables (``sigmarail.features.backtest_runs``)."""

from __future__ import annotations

from sigmarail.features.backtest_runs import list_backtest_runs, unknown_alpha_beta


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


def test_alpha_and_beta_stored_by_lean_read_unknown():
    """#1238: the table holds LEAN's own Alpha and Beta, stored as 0; the run report calculates them itself."""
    client = FakeClient([{**RUN, "sharpe_ratio": 1.45, "alpha": 0.0, "beta": 0.0}])
    run = list_backtest_runs(client, ["r1"])["runs"][0]
    assert (run["alpha"], run["beta"], run["sharpe_ratio"]) == (None, None, 1.45)


def test_a_stored_summary_reads_alpha_and_beta_as_unknown():
    stored = {"total_return": 0.12, "alpha": 0.0, "beta": 0.0}
    assert unknown_alpha_beta(stored) == {"total_return": 0.12, "alpha": None, "beta": None}
    assert stored == {"total_return": 0.12, "alpha": 0.0, "beta": 0.0}
    # A summary without the two figures gains none, and a job without a summary keeps none.
    assert unknown_alpha_beta({"total_return": 0.12}) == {"total_return": 0.12}
    assert unknown_alpha_beta(None) is None
