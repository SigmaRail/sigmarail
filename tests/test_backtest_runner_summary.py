"""The result summary the backtest worker stores with a finished job."""

import json

from sigmarail_studio_mcp.backtest_runner import ch_client, runner


def test_lean_summary_leaves_alpha_and_beta_unknown(tmp_path):
    """#1238: LEAN's Alpha and Beta are not the run report's calculation, and read 0 on every run."""
    (tmp_path / "1-summary.json").write_text(json.dumps({"statistics": {
        "Net Profit": "12.5%", "Sharpe Ratio": "1.45", "Alpha": "0", "Beta": "0", "End Equity": "112500",
    }}))
    summary = runner._read_lean_result_summary(tmp_path)
    assert (summary["alpha"], summary["beta"]) == (None, None)
    assert (summary["total_return"], summary["sharpe_ratio"], summary["end_equity"]) == (0.125, 1.45, 112500.0)


def test_recorded_run_summary_leaves_alpha_and_beta_unknown(monkeypatch):
    stored = {"total_return": 0.125, "alpha": 0.0, "beta": 0.0, "volatility": 0.2}

    class Client:
        def query(self, sql, parameters):
            names = [name.strip() for name in sql.removeprefix("SELECT ").split(" FROM ")[0].split(",")]
            return type("Result", (), {"result_rows": [[stored.get(name) for name in names]]})

        def close(self):
            pass

    monkeypatch.setattr(ch_client, "get_client", Client)
    summary = runner._read_strategy_run_summary("job-1")
    assert (summary["alpha"], summary["beta"]) == (None, None)
    assert (summary["total_return"], summary["volatility"]) == (0.125, 0.2)
