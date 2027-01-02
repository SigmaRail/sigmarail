"""Run artifacts / equity curve unit tests (mocked CH)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
from django.test import Client

from screens.run_artifacts import get_run_day_snapshots, get_run_equity_curve, get_run_orders, list_run_artifacts


def _equity_payload() -> dict:
    return {
        "charts": {
            "Strategy Equity": {
                "series": {
                    "Equity": {
                        "values": [
                            [1700000000, 100000.0, 100000.0],
                            [1700086400, 101500.0, 101500.0],
                        ]
                    }
                }
            }
        }
    }


def test_get_run_equity_curve_from_backtest_results() -> None:
    client = MagicMock()
    result = MagicMock()
    result.result_rows = [(json.dumps(_equity_payload()),)]
    client.query.return_value = result
    out = get_run_equity_curve(client, "run-1")
    assert out["source"] == "backtest_results"
    assert out["count"] == 2
    assert out["points"][0]["equity"] == 100000.0


def test_list_run_artifacts() -> None:
    client = MagicMock()
    result = MagicMock()
    result.column_names = ["artifact_type", "json_bytes", "created_at"]
    result.result_rows = [("summary", 120, None), ("backtest_results", 9000, None)]
    client.query.return_value = result
    out = list_run_artifacts(client, "run-1")
    assert out["count"] == 2


def test_day_snapshots_returns_only_recorded_decision_events() -> None:
    client = MagicMock()
    result = MagicMock()
    event = {"ticker": "AAPL", "stage": "alpha", "outcome": "prediction emitted"}
    snapshots = [{"date": "2026-11-18", "decision_events": [event]}, {"date": "2026-11-19"}]
    result.result_rows = [(json.dumps(snapshots),)]
    client.query.return_value = result

    out = get_run_day_snapshots(client, "run-1")

    assert out["decision_events"] == [event]
    assert out["snapshots"] == snapshots


def test_synthesized_day_snapshots_do_not_claim_recorded_explanations() -> None:
    client = MagicMock()
    client.query.side_effect = [
        MagicMock(result_rows=[]),
    ]
    with patch("screens.run_artifacts._load_backtest_results_payload", return_value=None):
        out = get_run_day_snapshots(client, "legacy-run")
    assert out["decision_events"] == []


def test_get_run_orders_from_dict() -> None:
    client = MagicMock()
    empty = MagicMock()
    empty.result_rows = []
    payload = MagicMock()
    payload.result_rows = [
        (
            json.dumps(
                {
                    "orders": {
                        "1": {"symbolValue": "AAPL", "status": "filled"},
                        "2": {"symbolValue": "MSFT", "status": "filled"},
                    }
                }
            ),
        )
    ]
    client.query.side_effect = [empty, payload]
    out = get_run_orders(client, "run-1", limit=10)
    assert out["source"] == "backtest_results.orders"
    assert out["total"] == 2


def test_get_run_orders_from_array() -> None:
    client = MagicMock()
    result = MagicMock()
    result.result_rows = [(json.dumps([{"symbolValue": "AAPL", "status": "filled"}]),)]
    client.query.return_value = result
    out = get_run_orders(client, "run-1", limit=10)
    assert out["source"] == "order_events"
    assert out["count"] == 1


def test_get_run_artifact_preview() -> None:
    from screens.run_artifacts import get_run_artifact_preview

    client = MagicMock()
    result = MagicMock()
    result.result_rows = [(json.dumps({"ok": True, "n": 1}),)]
    client.query.return_value = result
    out = get_run_artifact_preview(client, "run-1", "summary")
    assert out["error"] is None
    assert out["preview"] is not None
    assert '"ok": true' in out["preview"].lower() or '"ok": true' in out["preview"]


def test_a_session_records_preview_shows_its_head_and_its_lists_lengths() -> None:
    import io

    from screens.run_artifacts import get_run_artifact_preview
    from sigmarail_lab.v3.session_record_file import write_record

    file = io.BytesIO()
    write_record(file, {"kind": "sigmarail.v3.sessions", "decisions": [{"session": "2025-01-02"}], "orders": []})
    client = MagicMock()
    client.query.return_value.result_rows = [(file.getvalue().decode(),)]
    preview = json.loads(get_run_artifact_preview(client, "run-1", "v3_sessions")["preview"])
    assert preview["kind"] == "sigmarail.v3.sessions"
    assert preview["decisions"] == "1 items, not shown in this preview"


@pytest.mark.django_db
def test_equity_endpoint_mocked() -> None:
    with patch("api.views.get_ch_client") as mock_ch, patch(
        "api.views.get_run_equity_curve",
        return_value={"run_id": "r1", "points": [{"t": 1, "equity": 1.0}], "count": 1},
    ):
        mock_ch.return_value = MagicMock()
        c = Client()
        resp = c.get("/api/backtests/runs/r1/equity")
    assert resp.status_code == 200
    assert resp.json()["count"] == 1


def test_get_run_monthly_returns_from_rolling_window() -> None:
    from screens.run_artifacts import get_run_monthly_returns

    client = MagicMock()
    result = MagicMock()
    payload = {
        "rollingWindow": {
            "M1_20250831": {"portfolioStatistics": {"totalNetProfit": "0.025"}},
            "M1_20250930": {"portfolioStatistics": {"totalNetProfit": "-0.010"}},
        }
    }
    result.result_rows = [(json.dumps(payload),)]
    client.query.return_value = result
    out = get_run_monthly_returns(client, "run-1")
    assert out["years"] == [2025]
    assert out["matrix"]["2025"]["8"] == 0.025
    assert out["matrix"]["2025"]["9"] == -0.010
    assert out["total_months"] == 2
    assert out["win_months"] == 1


def test_get_run_trade_analytics() -> None:
    from screens.run_artifacts import get_run_trade_analytics

    client = MagicMock()
    result = MagicMock()
    payload = {
        "totalPerformance": {
            "tradeStatistics": {
                "totalNumberOfTrades": 10,
                "numberOfWinningTrades": 7,
                "numberOfLosingTrades": 3,
                "averageProfit": "150.0",
                "averageLoss": "-80.0",
                "expectancy": "0.45",
            },
            "portfolioStatistics": {
                "winRate": "0.70",
                "profitLossRatio": "1.875",
            },
            "closedTrades": [
                {
                    "id": "t1",
                    "symbols": [{"value": "NVDA"}],
                    "entryPrice": 100.0,
                    "exitPrice": 110.0,
                    "direction": 0,
                    "quantity": 10.0,
                    "profitLoss": 100.0,
                    "mae": 2.0,
                    "mfe": 12.0,
                    "duration": "2.00:00:00",
                    "isWin": True,
                }
            ],
        }
    }
    result.result_rows = [(json.dumps(payload),)]
    client.query.return_value = result
    out = get_run_trade_analytics(client, "run-1")
    assert out["trade_statistics"]["total_trades"] == 10
    assert out["trade_statistics"]["winning_trades"] == 7
    assert len(out["excursions"]) == 1
    assert out["excursions"][0]["symbol"] == "NVDA"
    assert out["excursions"][0]["is_win"] is True
    # #598: streaks LEAN didn't record are unknown, not zero.
    assert out["trade_statistics"]["max_consecutive_wins"] is None
    assert out["trade_statistics"]["max_consecutive_losses"] is None


def test_trade_analytics_without_backtest_results_makes_nothing_up() -> None:
    """#598: no LEAN results means no trade statistics, not invented ones."""
    from screens.run_artifacts import get_run_trade_analytics

    client = MagicMock()
    client.query.return_value = MagicMock(result_rows=[])
    out = get_run_trade_analytics(client, "run-1")
    assert out["trade_statistics"] is None
    assert out["excursions"] == []
    assert "not recorded" in out["error"]


def _comparison(equity: list[float], bench: list[float]) -> dict:
    return {
        "series": [
            {"date": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", "strategy_equity": e,
             "strategy_normalized": e / equity[0] * 100, "benchmark_price": b, "benchmark_normalized": b}
            for i, (e, b) in enumerate(zip(equity, bench))
        ]
    }


def test_rolling_statistics_read_the_comparison_series() -> None:
    """#598: rolling statistics come from the served equity and benchmark level, not a default 100."""
    from screens.run_artifacts import get_run_rolling_statistics

    n = 70  # one 1M and one 3M window, no 6M window
    equity = [100000.0 * (1 + 0.004 * ((-1) ** i) + 0.001 * i) for i in range(n)]
    bench = [100.0 * (1 + 0.002 * ((-1) ** i) + 0.0005 * i) for i in range(n)]
    with patch("screens.run_artifacts.get_run_benchmark_comparison", return_value=_comparison(equity, bench)):
        out = get_run_rolling_statistics(MagicMock(), "run-1")
    m = out["summary_matrix"]
    assert m["sharpe"]["1M"] not in (None, 0.0)
    assert m["volatility"]["1M"] not in (None, "0.0%")
    assert m["beta"]["1M"] not in (None, 1.0)
    assert m["sharpe"]["3M"] is not None
    # A 6-month window is longer than this run: not recorded, never the whole run renamed.
    assert m["sharpe"]["6M"] is None and m["volatility"]["6M"] is None and m["beta"]["6M"] is None


def test_rolling_statistics_leave_flat_or_missing_windows_unrecorded() -> None:
    from screens.run_artifacts import get_run_rolling_statistics

    n = 30
    equity = [100000.0] * n  # never moves: Sharpe is undefined
    bench = [100.0] * n  # never moves: beta is undefined
    with patch("screens.run_artifacts.get_run_benchmark_comparison", return_value=_comparison(equity, bench)):
        out = get_run_rolling_statistics(MagicMock(), "run-1")
    m = out["summary_matrix"]
    assert m["sharpe"]["1M"] is None
    assert m["beta"]["1M"] is None
    assert m["volatility"]["1M"] == "0.0%"  # a flat portfolio really has zero volatility


@pytest.mark.django_db
def test_monthly_returns_and_trade_analytics_endpoints() -> None:
    with patch("api.views.get_ch_client") as mock_ch:
        mock_ch.return_value = MagicMock()
        with patch("api.views.get_run_monthly_returns", return_value={"run_id": "r1", "years": [2025]}):
            c = Client()
            resp = c.get("/api/backtests/runs/r1/monthly-returns")
            assert resp.status_code == 200
            assert resp.json()["years"] == [2025]

        with patch("api.views.get_run_trade_analytics", return_value={"run_id": "r1", "trade_statistics": {"total_trades": 5}}):
            resp = c.get("/api/backtests/runs/r1/trade-analytics")
            assert resp.status_code == 200
            assert resp.json()["trade_statistics"]["total_trades"] == 5


def test_compare_runs_logic() -> None:
    from screens.run_artifacts import compare_runs

    client = MagicMock()
    # Mock query result for strategy_runs
    runs_res = MagicMock()
    runs_res.column_names = ["run_id", "ir_id", "total_return", "annual_return", "sharpe_ratio", "sortino_ratio", "max_drawdown", "win_rate", "profit_factor", "total_orders", "total_fees", "start_equity", "end_equity", "period_start", "period_end", "trigger", "run_timestamp", "git_commit", "git_branch"]
    runs_res.result_rows = [
        ("r1", "ir-1", 0.05, 0.05, 1.2, 1.5, 0.04, 0.65, 1.8, 20, 50.0, 100000.0, 105000.0, "2025-01-01", "2025-12-31", "manual", None, None, None),
        ("r2", "ir-2", 0.10, 0.10, 1.8, 2.1, 0.06, 0.70, 2.2, 30, 80.0, 100000.0, 110000.0, "2025-01-01", "2025-12-31", "manual", None, None, None),
    ]

    # Mock equity artifact query
    eq_res = MagicMock()
    eq_res.result_rows = [(json.dumps(_equity_payload()),)]

    # Side effect: first query is strategy_runs, then artifacts for r1, then artifacts for r2
    client.query.side_effect = [runs_res, eq_res, eq_res, eq_res, eq_res]

    out = compare_runs(client, ["r1", "r2"])
    assert out["count"] == 2
    assert out["runs"][0]["run_id"] == "r1"
    assert out["runs"][1]["run_id"] == "r2"
    assert out["runs"][0]["metrics"]["total_return"] == 0.05
    assert out["runs"][1]["metrics"]["total_return"] == 0.10
    assert out["runs"][0]["metrics"]["profit_factor"] == 1.8


def test_compare_runs_shows_no_profit_factor_when_none_is_stored() -> None:
    """#1379: with no stored profit factor, Compare showed LEAN's average win over average loss
    under that name. It now shows none."""
    from screens.run_artifacts import compare_runs

    columns = ["run_id", "ir_id", "total_return", "annual_return", "sharpe_ratio", "sortino_ratio", "max_drawdown", "win_rate", "profit_factor", "total_orders", "total_fees", "start_equity", "end_equity", "period_start", "period_end", "trigger", "run_timestamp", "git_commit", "git_branch"]
    runs_res = MagicMock()
    runs_res.column_names = columns
    runs_res.result_rows = [
        ("r1", "ir-1", 0.05, 0.05, 1.2, 1.5, 0.04, 0.65, None, 20, 50.0, 100000.0, 105000.0, "2025-01-01", "2025-12-31", "manual", None, None, None),
    ]
    payload = {**_equity_payload(), "totalPerformance": {"portfolioStatistics": {"profitLossRatio": "3.0"}}}
    artifact = MagicMock()
    artifact.result_rows = [(json.dumps(payload),)]
    client = MagicMock()
    client.query.side_effect = [runs_res, artifact, artifact, artifact, artifact]

    out = compare_runs(client, ["r1"])

    assert out["runs"][0]["metrics"]["profit_factor"] is None


@pytest.mark.django_db
def test_compare_runs_endpoint() -> None:
    with patch("api.views.get_ch_client") as mock_ch:
        mock_ch.return_value = MagicMock()
        with patch("api.views.compare_runs", return_value={"runs": [{"run_id": "r1"}], "count": 1}):
            c = Client()
            resp = c.get("/api/backtests/compare?run_ids=r1,r2")
            assert resp.status_code == 200
            assert resp.json()["count"] == 1


def test_get_run_attribution() -> None:
    from datetime import date
    from screens.run_artifacts import get_run_attribution

    client = MagicMock()
    # Mock backtest_results artifact
    art_res = MagicMock()
    payload = {
        "totalPerformance": {
            "closedTrades": [
                {
                    "id": "t1",
                    "symbols": [{"value": "NVDA"}],
                    "entryTime": "2026-02-01 09:30:00",
                    "exitTime": "2026-02-05 16:00:00",
                    "profitLoss": 250.0,
                    "return_pct": 0.05,
                    "isWin": True,
                },
                {
                    "id": "t2",
                    "symbols": [{"value": "PFE"}],
                    "entryTime": "2026-02-01 09:30:00",
                    "exitTime": "2026-02-05 16:00:00",
                    "profitLoss": -100.0,
                    "return_pct": -0.02,
                    "isWin": False,
                },
            ]
        }
    }
    art_res.result_rows = [(json.dumps(payload),)]

    # Mock tickers query
    sec_res = MagicMock()
    sec_res.result_rows = [
        ("NVDA", "Technology", "Semiconductors"),
        ("PFE", "Healthcare", "Biotechnology"),
    ]

    # Mock market_regime_signals query
    reg_res = MagicMock()
    reg_res.result_rows = [
        (date(2026, 1, 26), 65.0, 0, 100.0),
    ]

    client.query.side_effect = [art_res, sec_res, reg_res]

    out = get_run_attribution(client, "run-1")
    assert len(out["sectors"]) == 2
    assert out["sectors"][0]["sector"] == "Technology"
    assert out["sectors"][0]["total_pnl"] == 250.0
    assert out["sectors"][1]["sector"] == "Healthcare"
    assert out["sectors"][1]["total_pnl"] == -100.0
    assert out["summary"]["total_pnl"] == 150.0
    assert len(out["regimes"]) >= 1


@pytest.mark.django_db
def test_attribution_endpoint() -> None:
    with patch("api.views.get_ch_client") as mock_ch:
        mock_ch.return_value = MagicMock()
        with patch("api.views.get_run_attribution", return_value={"run_id": "r1", "sectors": []}):
            c = Client()
            resp = c.get("/api/backtests/runs/r1/attribution")
            assert resp.status_code == 200
            assert resp.json()["run_id"] == "r1"


def test_get_ticker_candles() -> None:
    from datetime import date
    from screens.run_artifacts import get_ticker_candles

    client = MagicMock()
    sep_res = MagicMock()
    sep_res.result_rows = [
        (date(2026, 1, 2), 100.0, 105.0, 99.0, 104.0, 1000000.0, 104.0, 208.0),
        (date(2026, 1, 5), 104.0, 108.0, 103.0, 107.0, 1200000.0, 107.0, None),
    ]

    t_res = MagicMock()
    t_res.result_rows = [("NVIDIA CORP", "Technology", "Semiconductors")]

    client.query.side_effect = [sep_res, t_res]

    out = get_ticker_candles(client, "NVDA", "2026-01-01", "2026-01-10")
    assert out["ticker"] == "NVDA"
    assert out["count"] == 2
    assert out["candles"][0]["open"] == 100.0
    assert out["meta"]["name"] == "NVIDIA CORP"
    # The close as it traded, before a later 2-for-1; a missing one is unknown, never 0 (#1499).
    assert [c["closeunadj"] for c in out["candles"]] == [208.0, None]


def test_get_ticker_candles_reads_the_close_as_traded_from_the_second_table_too() -> None:
    """With no row in daily_prices the bars come from screener_price_tech_daily, whose closeunadj
    is served as stored: $208 as traded beside $104 adjusted for a later 2-for-1 (#1499)."""
    from datetime import date
    from screens.run_artifacts import get_ticker_candles

    row = {"date": date(2026, 1, 2), "open": 100.0, "high": 105.0, "low": 99.0, "close": 104.0,
           "volume": 1000000.0, "closeadj": 103.0, "closeunadj": 208.0}

    def query(sql, parameters=None):
        if "FROM screener_price_tech_daily" not in sql:
            return MagicMock(result_rows=[])
        columns = sql.split("SELECT ")[1].split(" FROM ")[0].split(",")
        return MagicMock(result_rows=[tuple(row.get(column.strip()) for column in columns)])

    client = MagicMock()
    client.query.side_effect = query
    out = get_ticker_candles(client, "NVDA", "2026-01-01", "2026-01-10")
    assert (out["source"], out["count"]) == ("screener_price_tech_daily", 1)
    assert (out["candles"][0]["close"], out["candles"][0]["closeunadj"]) == (104.0, 208.0)


@pytest.mark.django_db
def test_candles_endpoint() -> None:
    with patch("api.views.get_ch_client") as mock_ch:
        mock_ch.return_value = MagicMock()
        with patch("api.views.get_ticker_candles", return_value={"ticker": "NVDA", "candles": [], "count": 0}):
            c = Client()
            resp = c.get("/api/backtests/candles?ticker=NVDA&start_date=2026-01-01&end_date=2026-01-10")
            assert resp.status_code == 200
            assert resp.json()["ticker"] == "NVDA"


def test_get_run_orders_filtered_by_symbol_and_id() -> None:
    client = MagicMock()
    result = MagicMock()
    result.result_rows = [(json.dumps([
        {"id": "o-1", "symbol": {"value": "AAPL"}, "status": "filled", "quantity": 10},
        {"id": "o-2", "symbol": {"value": "UBER"}, "status": "filled", "quantity": 20},
        {"id": "o-3", "symbol": {"value": "UBER"}, "status": "filled", "quantity": 30},
    ]),)]
    client.query.return_value = result

    # Filter by symbol
    out = get_run_orders(client, "run-1", symbol="UBER")
    assert out["count"] == 2
    assert all(o["symbol"]["value"] == "UBER" for o in out["orders"])

    # Filter by order_id
    out_id = get_run_orders(client, "run-1", order_id="o-1")
    assert out_id["count"] == 1
    assert out_id["orders"][0]["id"] == "o-1"


def test_get_run_closed_trades_filtered_by_symbol_and_id() -> None:
    from screens.run_artifacts import get_run_closed_trades

    client = MagicMock()
    payload = {
        "totalPerformance": {
            "closedTrades": [
                {"id": "t-1", "symbol": "AAPL", "entryPrice": 150, "exitPrice": 160, "profit_loss": 100},
                {"id": "t-2", "symbol": "UBER", "entryPrice": 60, "exitPrice": 75, "profit_loss": 300},
            ]
        }
    }
    result = MagicMock()
    result.result_rows = [(json.dumps(payload),)]
    client.query.return_value = result

    # Filter by symbol
    out_sym = get_run_closed_trades(client, "run-1", symbol="UBER")
    assert out_sym["count"] == 1
    assert out_sym["trades"][0]["id"] == "t-2"

    # Filter by trade_id
    out_id = get_run_closed_trades(client, "run-1", trade_id="t-1")
    assert out_id["count"] == 1
    assert out_id["trades"][0]["id"] == "t-1"


def _v3_benchmark_run(*, captured: bool = True, ticker: str = "SPY"):
    """A three-session version 3 run whose SPY paid a dividend, so price and total return differ."""
    from datetime import datetime, timezone

    days = ["2026-09-01", "2026-09-02", "2026-09-03"]
    stamp = lambda d: int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())  # noqa: E731
    # LEAN's stored candles: [time, open, high, low, close].
    equity = {"charts": {"Strategy Equity": {"series": {"Equity": {"values": [
        [stamp(d), eq, eq, eq, eq] for d, eq in zip(days, (100000.0, 100400.0, 99800.0))
    ]}}}}}
    v3_sessions = {
        "run_spec": {"benchmark": ticker},
        "sessions": [{"session": d, "equity": eq} for d, eq in zip(days, (100000.0, 100400.0, 99800.0))],
    }
    if captured:
        v3_sessions["benchmark"] = {
            "symbol": ticker, "price_basis": "raw", "captured": True,
            "closes": [{"session": d, "close": c} for d, c in zip(days, (100.0, 99.0, 98.0))],
            "corporate_actions": [{"session": "2026-09-02", "type": "dividend", "distribution": 0.5}],
        }

    class Client:
        def __init__(self):
            self.price_reads = []

        def query(self, sql, parameters=None):
            result = MagicMock()
            result.result_rows = []
            if "strategy_run_artifacts" in sql:
                if "'v3_sessions'" in sql:
                    result.result_rows = [(json.dumps(v3_sessions),)]
                elif (parameters or {}).get("atype") == "backtest_results":
                    result.result_rows = [(json.dumps(equity),)]
            elif "screener_price_tech_daily" in sql or "FROM sep" in sql:
                self.price_reads.append(parameters["sym"])
                result.result_rows = [(d, c) for d, c in zip(days, (100.0, 99.0, 98.0))]
            return result

    return Client(), v3_sessions


def test_v3_benchmark_strip_and_report_show_one_return() -> None:
    """#565: the benchmark strip read SPY's raw close (a price return) while the run report chained
    the run's captured closes and dividends (a total return), so one run showed two SPY returns.
    Both now read the captured series: same period, same basis, same number."""
    from sigmarail.features.backtest_report import v3_benchmark_metrics
    from screens.run_artifacts import get_run_benchmark_comparison

    client, v3_sessions = _v3_benchmark_run()
    strip = get_run_benchmark_comparison(client, "run-1", benchmark="SPY")
    report = v3_benchmark_metrics(None, v3_sessions)

    assert report["status"] == "available" and report["price_basis"] == "total_return"
    assert (report["base_session"], report["end_session"]) == ("2026-09-01", "2026-09-03")
    assert strip["metrics"]["benchmark_total_return"] == round(report["benchmark_return"], 4) == -0.0151
    assert client.price_reads == []  # no warehouse close read for the captured benchmark
    assert [row["date"] for row in strip["series"]] == ["2026-09-01", "2026-09-02", "2026-09-03"]
    assert [row["benchmark_price"] for row in strip["series"]] == [100.0, 99.0, 98.0]
    assert strip["series"][-1]["benchmark_normalized"] == round((1 + report["benchmark_return"]) * 100, 2)

    # The page asks for "SPY"; a run spec may spell its benchmark in lower case.
    client, _ = _v3_benchmark_run(ticker="spy")
    assert get_run_benchmark_comparison(client, "run-1", benchmark="SPY")["metrics"]["benchmark_total_return"] == -0.0151
    assert client.price_reads == []


def test_benchmark_strip_without_a_captured_series_reads_the_price_return() -> None:
    """Runs recorded before the capture, and benchmarks other than the run's, keep the raw-close
    price return."""
    from screens.run_artifacts import get_run_benchmark_comparison

    client, _ = _v3_benchmark_run(captured=False)
    strip = get_run_benchmark_comparison(client, "run-1", benchmark="SPY")
    assert strip["metrics"]["benchmark_total_return"] == -0.02
    assert client.price_reads == ["SPY"]

    client, _ = _v3_benchmark_run()
    strip = get_run_benchmark_comparison(client, "run-1", benchmark="QQQ")
    assert strip["metrics"]["benchmark_total_return"] == -0.02
    assert client.price_reads == ["QQQ"]


SUMMARY_POINTS_NOTE = (
    "This chart uses equity from a backtest's summary. Those points can be up to about a week apart, "
    "so a short rise or fall may not show."
)


def _candle_run(stored_in="backtest_results"):
    """A run with no recorded daily equity: LEAN's candles [time, open, high, low, close] only,
    in the artifact ``stored_in``.

    By close the run goes 100,000 → 110,000 → 99,000 (−1%, 10% below its peak); by open it would go
    100,000 → 100,000 → 110,000 (+10%, no drawdown).
    """
    days = ("2026-09-01", "2026-09-02", "2026-09-03")
    stamps = (1788220800, 1788307200, 1788393600)
    candles = [
        [stamps[0], 100000.0, 100000.0, 100000.0, 100000.0],
        [stamps[1], 100000.0, 112000.0, 100000.0, 110000.0],
        [stamps[2], 110000.0, 110000.0, 98000.0, 99000.0],
    ]
    payload = {"charts": {"Strategy Equity": {"series": {
        "Equity": {"values": candles},
        "Return": {"values": [[stamps[0], 0.0], [stamps[1], 10.0]]},
    }}}}

    class Client:
        def query(self, sql, parameters=None):
            result = MagicMock(result_rows=[], column_names=["run_id"])
            if "FROM strategy_runs" in sql:
                result.result_rows = [("run-1",)]
            elif "strategy_run_artifacts" in sql and "'v3_sessions'" not in sql:
                if (parameters or {}).get("atype", "backtest_results") == stored_in:
                    result.result_rows = [(json.dumps(payload),)]
            elif "screener_price_tech_daily" in sql:
                result.result_rows = [(day, 100.0) for day in days]
            return result

    return Client(), stamps


def test_equity_reads_each_candles_close_and_a_two_value_point_its_value() -> None:
    from screens.run_artifacts import get_run_chart_series

    client, stamps = _candle_run()
    curve = get_run_equity_curve(client, "run-1")
    assert curve["points"] == [
        {"t": stamps[0], "equity": 100000.0}, {"t": stamps[1], "equity": 110000.0}, {"t": stamps[2], "equity": 99000.0},
    ]
    series = get_run_chart_series(client, "run-1", chart="Strategy Equity", series="Return")
    assert series["points"] == [{"t": stamps[0], "value": 0.0}, {"t": stamps[1], "value": 10.0}]


def test_a_candle_without_a_readable_close_is_left_out() -> None:
    from screens.run_artifacts import _extract_equity_points

    payload = {"charts": {"Strategy Equity": {"series": {"Equity": {"values": [
        [1, 100.0, 100.0, 100.0, None], [2, 100.0, 120.0, 100.0, 120.0],
    ]}}}}}
    assert _extract_equity_points(payload) == [{"t": 2, "equity": 120.0}]


def test_drawdown_and_the_normalized_curve_without_recorded_daily_equity_use_the_closes() -> None:
    from screens.run_artifacts import compare_runs, get_run_benchmark_comparison, get_run_drawdown_analytics

    client, _ = _candle_run()
    # The run stored no total return, and none is worked out from the curve (#1546).
    assert get_run_benchmark_comparison(client, "run-1")["metrics"]["strategy_total_return"] is None
    assert get_run_drawdown_analytics(client, "run-1")["max_drawdown"] == -0.1
    normalized = [round(p["normalized"], 6) for p in compare_runs(client, ["run-1"])["runs"][0]["points"]]
    assert normalized == [100.0, 110.0, 99.0]


@pytest.mark.parametrize("stored_in, note", [("summary", SUMMARY_POINTS_NOTE), ("backtest_results", None)])
def test_only_a_curve_from_the_summary_carries_the_note(stored_in, note) -> None:
    from screens.run_artifacts import compare_runs, get_run_benchmark_comparison, get_run_drawdown_analytics

    client, _ = _candle_run(stored_in)
    curve = get_run_equity_curve(client, "run-1")
    assert (curve["source"], curve["count"], curve["points_note"]) == (stored_in, 3, note)
    assert get_run_drawdown_analytics(client, "run-1")["points_note"] == note
    assert get_run_benchmark_comparison(client, "run-1")["points_note"] == note
    assert compare_runs(client, ["run-1"])["runs"][0]["points_note"] == note


def test_a_curve_from_neither_artifact_carries_no_note() -> None:
    from screens.run_artifacts import get_run_benchmark_comparison

    # A run that recorded its equity at each session draws those.
    recorded, _ = _v3_benchmark_run()
    assert get_run_benchmark_comparison(recorded, "run-1")["points_note"] is None
    empty = MagicMock()
    empty.query.return_value = MagicMock(result_rows=[])
    assert get_run_equity_curve(empty, "run-1")["points_note"] is None


def _run_client(*, results=None, sessions=None, prices=(), broken_prices=False):
    """A finished run that made 20% on $50,000, with only the artifacts given.

    ``results`` is the stored ``backtest_results`` text, ``sessions`` the recorded sessions and
    ``prices`` the warehouse's (date, close) rows for any benchmark.
    """
    run = {"run_id": "run-1", "period_start": "2026-01-05", "period_end": "2026-03-31", "start_equity": 50000.0,
           "end_equity": 60000.0, "total_return": 0.2, "max_drawdown": 0.1}

    class Client:
        def query(self, sql, parameters=None):
            result = MagicMock(result_rows=[], column_names=[])
            if "FROM strategy_runs" in sql:
                result.column_names = [c.strip() for c in sql.split("SELECT ")[1].split(" FROM ")[0].split(",")]
                result.result_rows = [tuple(run.get(c) for c in result.column_names)]
            elif "'v3_sessions'" in sql:
                if sessions is not None:
                    result.result_rows = [(json.dumps({"sessions": sessions}),)]
            elif "strategy_run_artifacts" in sql:
                if results is not None and (parameters or {}).get("atype", "backtest_results") == "backtest_results":
                    result.result_rows = [(results,)]
            elif "screener_price_tech_daily" in sql or "FROM sep" in sql:
                if broken_prices:
                    raise RuntimeError("connection reset by 10.0.0.1")
                result.result_rows = list(prices)
            return result

    return Client()


@pytest.mark.parametrize("results", [None, "{not json"])
def test_a_run_without_readable_results_has_no_invented_figures(results) -> None:
    """#1450: such a run was served a made-up equity curve, made-up months, a drawdown and an 85%
    exposure worked out from its start, end and total return."""
    from screens.run_artifacts import (
        compare_runs, get_run_drawdown_analytics, get_run_monthly_returns, get_run_portfolio_exposure,
    )

    client = _run_client(results=results)

    curve = get_run_equity_curve(client, "run-1")
    assert (curve["points"], curve["count"], curve["source"]) == ([], 0, None)
    months = get_run_monthly_returns(client, "run-1")
    assert (months["matrix"], months["years"], months["total_months"], months["win_rate_months"]) == ({}, [], 0, None)
    drawdown = get_run_drawdown_analytics(client, "run-1")
    assert (drawdown["series"], drawdown["episodes"]) == ([], [])
    assert (drawdown["max_drawdown"], drawdown["current_drawdown"]) == (None, None)
    assert get_run_portfolio_exposure(client, "run-1") == {
        "run_id": "run-1", "series": [], "count": 0, "max_holdings": None, "avg_long_pct": None, "error": None,
    }
    compared = compare_runs(client, ["run-1"])["runs"][0]
    assert (compared["points"], compared["point_count"]) == ([], 0)
    assert compared["metrics"]["total_return"] == 0.2  # the stored result is still shown


def test_compared_curves_leave_out_a_point_without_equity() -> None:
    from screens.run_artifacts import compare_runs

    points = [{"t": 1, "equity": None}, {"t": 2, "equity": 80000.0}, {"t": 3, "equity": None}, {"t": 4, "equity": 60000.0}]
    with patch("screens.run_artifacts.get_run_equity_curve", return_value={"points": points}):
        run = compare_runs(_run_client(), ["run-1"])["runs"][0]
    assert run["points"] == [
        {"t": 2, "equity": 80000.0, "normalized": 100.0}, {"t": 4, "equity": 60000.0, "normalized": 75.0},
    ]


def test_a_month_with_no_recorded_return_is_left_out_and_its_year_has_no_total() -> None:
    from screens.run_artifacts import get_run_monthly_returns

    results = json.dumps({"rollingWindow": {
        "M1_20260131": {"portfolioStatistics": {"totalNetProfit": "0"}},
        "M1_20260228": {"portfolioStatistics": {}},
        "M1_20260331": {"portfolioStatistics": {"totalNetProfit": "-0.05"}},
    }})
    out = get_run_monthly_returns(_run_client(results=results), "run-1")
    assert {month: round(value, 6) for month, value in out["matrix"]["2026"].items()} == {"1": 0.0, "3": -0.05}
    assert (out["total_months"], out["win_months"], out["win_rate_months"]) == (2, 0, 0.0)


def _curve(*points) -> str:
    """Stored results holding only an equity curve, from (month, day, UTC hour, equity) in 2026."""
    from datetime import datetime, timezone

    values = [[datetime(2026, mo, day, hour, tzinfo=timezone.utc).timestamp(), equity] for mo, day, hour, equity in points]
    return json.dumps({"charts": {"Strategy Equity": {"series": {"Equity": {"values": values}}}}})


def _year_2026(results: str) -> dict:
    from screens.run_artifacts import get_run_monthly_returns

    out = get_run_monthly_returns(_run_client(results=results), "run-1")
    served = {month: round(value, 6) for month, value in out["matrix"]["2026"].items()}
    return served | {"months": out["total_months"], "profitable": out["win_months"], "share": out["win_rate_months"]}


def test_a_month_with_one_equity_point_has_no_return_and_its_year_no_total() -> None:
    """The run is 5 January to 31 March: January rises 10%, February has one point, March is flat."""
    results = _curve((1, 6, 5, 50000), (1, 30, 5, 55000), (2, 10, 5, 60000), (3, 3, 5, 66000), (3, 31, 4, 66000))
    assert _year_2026(results) == {"1": 0.1, "3": 0.0, "months": 2, "profitable": 1, "share": 0.5}


def test_a_partial_first_year_with_no_gap_keeps_its_total() -> None:
    # 1.1 x 0.9 - 1 = -1%. The run ends on 31 March, whose equity is stamped midnight in New York: 1 April in UTC.
    results = _curve((2, 3, 5, 50000), (2, 27, 5, 55000), (3, 3, 5, 60000), (3, 31, 4, 54000), (4, 1, 4, 54000))
    assert _year_2026(results) == {"2": 0.1, "3": -0.1, "YTD": -0.01, "months": 2, "profitable": 1, "share": 0.5}


EXPOSURE_SESSIONS = [
    {"session": "2026-01-05", "equity": 50000.0, "cash": 50000.0, "positions": {}},
    {"session": "2026-01-06", "equity": 50000.0, "cash": 20000.0, "positions": {"AAA": {}, "BBB": {}}},
    {"session": "2026-01-07", "equity": 40000.0, "cash": -10000.0, "positions": {"AAA": {}, "BBB": {}, "CCC": {}}},
    {"session": "2026-01-08", "equity": 40000.0, "positions": {"AAA": {}}},
    {"session": "2026-01-09", "equity": 0.0, "cash": 0.0, "positions": {}},
]


def test_exposure_is_what_each_session_recorded() -> None:
    """An all-cash session is a real 0%, borrowed cash goes above 100%, and a session without cash
    or without equity has no point."""
    from screens.run_artifacts import get_run_portfolio_exposure
    from sigmarail.features.run_facts import _account

    out = get_run_portfolio_exposure(_run_client(sessions=EXPOSURE_SESSIONS), "run-1")

    assert out["series"] == [
        {"date": "2026-01-05", "equity": 50000.0, "long_value": 0.0, "cash_value": 50000.0,
         "long_pct": 0.0, "cash_pct": 100.0, "holdings_count": 0},
        {"date": "2026-01-06", "equity": 50000.0, "long_value": 30000.0, "cash_value": 20000.0,
         "long_pct": 60.0, "cash_pct": 40.0, "holdings_count": 2},
        {"date": "2026-01-07", "equity": 40000.0, "long_value": 50000.0, "cash_value": -10000.0,
         "long_pct": 125.0, "cash_pct": -25.0, "holdings_count": 3},
    ]
    assert (out["count"], out["max_holdings"], out["avg_long_pct"], out["error"]) == (3, 3, 61.7, None)
    # The run facts view shows the same shares, and none for the same two sessions.
    assert [_account(session)["exposure"] for session in EXPOSURE_SESSIONS] == [0.0, 0.6, 1.25, None, None]


_FIVE_DAYS = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09"]
_FIVE_SESSIONS = [{"session": d, "equity": 100.0 + i} for i, d in enumerate(_FIVE_DAYS)]
_FIVE_PRICES = [(d, 200.0 + 2 * i) for i, d in enumerate(_FIVE_DAYS)]


@pytest.mark.parametrize("run, reason, rolling_reason", [
    ({"prices": _FIVE_PRICES}, "no_run_equity", "no_run_equity"),
    ({"sessions": _FIVE_SESSIONS}, "no_benchmark_prices", "no_benchmark_prices"),
    # Prices exist, but on none of the run's dates.
    ({"sessions": _FIVE_SESSIONS, "prices": [("2026-01-10", 200.0)]}, "no_benchmark_prices", "no_benchmark_prices"),
    ({"sessions": _FIVE_SESSIONS, "prices": [(d, None) for d in _FIVE_DAYS]}, "no_benchmark_prices", "no_benchmark_prices"),
    ({"sessions": _FIVE_SESSIONS, "broken_prices": True}, "benchmark_read_failed", "benchmark_read_failed"),
    ({"sessions": _FIVE_SESSIONS, "prices": _FIVE_PRICES[:4]}, None, "too_few_sessions"),
    ({"sessions": _FIVE_SESSIONS, "prices": _FIVE_PRICES}, None, None),
])
def test_the_benchmark_comparison_and_rolling_statistics_say_why_they_are_missing(run, reason, rolling_reason) -> None:
    from screens.run_artifacts import get_run_benchmark_comparison, get_run_rolling_statistics

    comparison = get_run_benchmark_comparison(_run_client(**run), "run-1")
    assert comparison["reason"] == reason
    if reason:
        assert (comparison["series"], comparison["metrics"]) == ([], None)
        assert "10.0.0.1" not in comparison["error"]
    else:
        assert comparison["metrics"]["strategy_total_return"] == 0.2  # stored; the curve's is 0.04
        assert comparison["metrics"]["benchmark_total_return"] == (0.03 if rolling_reason else 0.04)
        assert comparison["error"] is None

    rolling = get_run_rolling_statistics(_run_client(**run), "run-1")
    assert rolling["reason"] == rolling_reason
    assert len(rolling["rolling_series"]) == (0 if rolling_reason else 4)


# ----- #1486: a closed-trade count that wasn't recorded is unknown, not 0 -------------------------

NOT_RECORDED = "Closed trades weren't recorded for this run, so their count isn't known."


def _stored_result(payload: dict | None) -> MagicMock:
    """A ClickHouse client whose every query returns the run's stored result, or no row."""
    client = MagicMock()
    client.query.return_value = MagicMock(result_rows=[] if payload is None else [(json.dumps(payload),)])
    return client


def _order(order_id: str, symbol: str, quantity: int, price: float, day: str, status: str = "filled") -> dict:
    return {"id": order_id, "symbol": {"value": symbol}, "quantity": quantity, "price": price,
            "status": status, "lastFillTime": f"{day}T21:00:00Z"}


#: 100 AAA bought at $10, 40 sold at $12: one trade closed and a lot of 60 is still held.
_BOUGHT_THEN_SOLD_PART = [_order("o-1", "AAA", 100, 10.0, "2026-01-05"), _order("o-2", "AAA", -40, 12.0, "2026-01-06")]


def test_closed_trades_recorded_are_counted() -> None:
    from screens.run_artifacts import get_run_closed_trades

    payload = {
        "orders": _BOUGHT_THEN_SOLD_PART,
        "totalPerformance": {"closedTrades": [
            {"id": "t-1", "symbol": "AAA", "entryPrice": 10, "exitPrice": 12, "quantity": 40, "profitLoss": 80},
        ]},
    }
    out = get_run_closed_trades(_stored_result(payload), "run-1")
    assert (out["total"], out["total_reason"], out["error"]) == (1, None, None)
    assert [t["id"] for t in out["trades"]] == ["t-1"]
    assert [(t["symbol"], t["quantity"]) for t in out["open_trades"]] == [("AAA", 60.0)]


@pytest.mark.parametrize(
    "orders, open_lots",
    [
        ([_order("o-1", "AAA", 100, 10.0, "2026-01-05")], 1),  # bought, never sold
        ([_order("o-1", "AAA", 100, 10.0, "2026-01-05"), _order("o-2", "AAA", -40, 12.0, "2026-01-06", "canceled")], 1),
        ([_order("o-1", "AAA", -40, 12.0, "2026-01-06")], 0),  # a sale with nothing held reduces no lot
        ([], 0),
    ],
)
def test_no_trade_closed_reads_zero(orders: list, open_lots: int) -> None:
    """No filled sale reduced a held lot, so the empty list means none closed: a real 0, and no error."""
    from screens.run_artifacts import get_run_closed_trades

    out = get_run_closed_trades(_stored_result({"orders": orders, "totalPerformance": {"closedTrades": []}}), "run-1")
    assert (out["total"], out["total_reason"], out["error"]) == (0, None, None)
    assert out["open_count"] == open_lots


@pytest.mark.parametrize(
    "payload",
    [
        {"orders": _BOUGHT_THEN_SOLD_PART, "totalPerformance": {"closedTrades": []}},
        {"orders": _BOUGHT_THEN_SOLD_PART},  # no list at all
        None,  # no stored result
    ],
)
def test_closed_trades_not_recorded_have_no_count(payload: dict | None) -> None:
    from screens.run_artifacts import get_run_closed_trades

    out = get_run_closed_trades(_stored_result(payload), "run-1")
    assert out["total"] is None
    assert out["total_reason"] == NOT_RECORDED
    assert out["error"] is None  # an unknown is not a failure
    assert out["trades"] == []
    # The open lot is still rebuilt from the fills: 100 bought, 40 sold.
    assert [t["quantity"] for t in out["open_trades"]] == ([60.0] if payload else [])


def _run_with_sessions(payload: dict, v3_sessions: dict | None) -> MagicMock:
    """A ClickHouse client that returns the run's stored result, and its session record to the
    query that asks for the ``v3_sessions`` artifact (no row when the run has none)."""
    def query(sql: str, parameters: dict | None = None) -> MagicMock:
        if "'v3_sessions'" in sql:
            return MagicMock(result_rows=[] if v3_sessions is None else [(json.dumps(v3_sessions),)])
        return MagicMock(result_rows=[(json.dumps(payload),)])

    client = MagicMock()
    client.query.side_effect = query
    return client


def _session_record(positions: dict, actions: list | None = None) -> dict:
    return {"kind": "sigmarail.v3.sessions", "corporate_actions": actions or [],
            "sessions": [{"session": "2026-01-05", "positions": {}}, {"session": "2026-03-31", "positions": positions}]}


def test_an_open_lot_is_priced_at_the_final_sessions_close_not_its_last_order() -> None:
    """#1494. 100 AAA bought at $10 on 5 Jan, 40 sold at $12 on 6 Jan; nothing after. The last
    session, 31 Mar, closed at $14.50: the 60 left gain (14.50 - 10) x 60 = $270.00, 0.45.
    The last order's $12 would have read $120.00 and 0.20."""
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({"AAA": {"quantity": 60, "close": 14.5, "close_session": "2026-03-31"}})
    out = get_run_closed_trades(_run_with_sessions({"orders": _BOUGHT_THEN_SOLD_PART}, record), "run-1")
    assert out["open_trades"] == [{
        "id": "open_o-1", "symbol": "AAA", "entry_time": "2026-01-05T21:00:00Z", "entry_price": 10.0, "quantity": 60.0,
        "restated_from": None, "exit_time": None, "exit_price": None, "current_price": 14.5, "current_price_session": "2026-03-31",
        "current_price_on_last_session": True, "current_price_reason": None, "direction": "buy",
        "profit_loss": 270.0, "profit_loss_reason": None, "return_pct": 0.45, "duration": "Open (2026-01-05)",
        "is_win": True, "status": "OPEN",
    }]


@pytest.mark.parametrize(
    "record, reason",
    [
        (None, "This run has no session records, so its open lots can't be priced."),
        (_session_record({"AAA": {"quantity": 60, "close": None, "close_session": None}}),
         "The run's last session recorded no close for this symbol."),
        (_session_record({}), "The run's last session recorded no close for this symbol."),
        (_session_record({"AAA": {"quantity": 120, "close": 7.0, "close_session": "2026-03-31"}},
                         [{"session": "2026-02-02", "symbol": "AAA", "type": "split", "split_factor": 0.5}]),
         "The shares in this run's orders can't be matched to the shares it recorded holding, so this lot can't be priced."),
    ],
)
def test_an_open_lot_without_a_usable_close_is_unknown_with_the_reason(record: dict | None, reason: str) -> None:
    """#1494: never a $0 gain, never the entry or last-order price, never a win."""
    from screens.run_artifacts import get_run_closed_trades

    out = get_run_closed_trades(_run_with_sessions({"orders": _BOUGHT_THEN_SOLD_PART}, record), "run-1")
    (lot,) = out["open_trades"]
    assert (lot["quantity"], lot["entry_price"]) == (60.0, 10.0)
    assert [lot[key] for key in ("current_price", "exit_price", "profit_loss", "return_pct", "is_win")] == [None] * 5
    assert (lot["current_price_reason"], lot["profit_loss_reason"]) == (reason, reason)
    assert out["open_count"] == 1


_SHARES_NOT_MATCHED = "The shares in this run's orders can't be matched to the shares it recorded holding, so this lot can't be priced."


def test_lots_that_dont_add_up_to_the_shares_the_run_held_are_not_priced() -> None:
    """#1494. 100 AAA bought, 40 sold: the orders leave a lot of 60. The run held 50, for no reason
    the record gives. At the last close of $14.50 the lot would read (14.5 - 10) x 60 = +$270.00;
    it is unknown, because 60 is not 50."""
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({"AAA": {"quantity": 50, "close": 14.5, "close_session": "2026-03-31"}})
    (lot,) = get_run_closed_trades(_run_with_sessions({"orders": _BOUGHT_THEN_SOLD_PART}, record), "run-1")["open_trades"]
    assert (lot["id"], lot["quantity"], lot["entry_price"]) == ("open_o-1", 60.0, 10.0)
    assert [lot[key] for key in ("current_price", "profit_loss", "return_pct", "is_win")] == [None] * 4
    assert (lot["current_price_reason"], lot["profit_loss_reason"]) == (_SHARES_NOT_MATCHED, _SHARES_NOT_MATCHED)


def _split_of(symbol: str, session: str, split_factor: float | None, quantity_after: int | None,
              reference_price: float | None = None) -> dict:
    """A recorded split: 0.5 is a 2-for-1, 10 a 1-for-10 reverse split; ``quantity_after`` is the
    whole shares the run held once the split was applied. ``None`` leaves a key out."""
    action = {"session": session, "symbol": symbol, "type": "split", "split_factor": split_factor,
              "quantity_after": quantity_after, "reference_price": reference_price}
    return {key: value for key, value in action.items() if value is not None}


def _open_lots(orders: list, positions: dict, actions: list) -> list[dict]:
    from screens.run_artifacts import get_run_closed_trades

    return get_run_closed_trades(_run_with_sessions({"orders": orders}, _session_record(positions, actions)), "run-1")["open_trades"]


def test_a_position_held_after_a_sale_across_a_split_has_its_open_row() -> None:
    """#1499. 100 BBB bought at $40 on 5 Jan, a 2-for-1 split on 20 Jan, 100 bought at $21 on
    21 Jan, 200 sold on 2 Feb. The first lot is 200 shares at the sale, which takes all of it:
    the run holds the 100 bought at $21. At the last close of $25:
    (25 - 21) x 100 = $400.00, 4 / 21 = 0.1905. With no split the sale took both lots."""
    orders = [_order("b-1", "BBB", 100, 40.0, "2026-01-05"), _order("b-2", "BBB", 100, 21.0, "2026-01-21"),
              _order("b-3", "BBB", -200, 22.0, "2026-02-02")]
    (lot,) = _open_lots(orders, {"BBB": {"quantity": 100, "close": 25.0, "close_session": "2026-03-31"}},
                        [_split_of("BBB", "2026-01-20", 0.5, 200)])
    assert (lot["id"], lot["quantity"], lot["entry_price"]) == ("open_b-2", 100.0, 21.0)
    assert (lot["current_price"], lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (25.0, 400.0, 0.1905, None)
    assert "shares" not in lot and lot["restated_from"] is None


def test_a_sale_after_a_split_is_taken_off_the_older_lot_in_the_new_shares() -> None:
    """#1499. 100 BBB at $40, a 2-for-1 split, 100 at $21, 150 sold. The first lot is 200 shares
    at the sale and keeps 50 of them at $20 each; it is still served as the 100 bought at $40.
    With the 100 bought after the split that is the 150 the run held. At the last close of $25
    the older lot gains (25 - 20) x 50 = $250.00, 5 / 20 = 0.25, and the newer one
    (25 - 21) x 100 = $400.00, 0.1905."""
    orders = [_order("b-1", "BBB", 100, 40.0, "2026-01-05"), _order("b-2", "BBB", 100, 21.0, "2026-01-21"),
              _order("b-3", "BBB", -150, 26.0, "2026-02-02")]
    older, newer = _open_lots(orders, {"BBB": {"quantity": 150, "close": 25.0, "close_session": "2026-03-31"}},
                              [_split_of("BBB", "2026-01-20", 0.5, 200)])
    assert (older["id"], older["quantity"], older["entry_price"]) == ("open_b-1", 50.0, 20.0)
    assert older["restated_from"] == {"quantity": 100.0, "entry_price": 40.0, "splits": ["2026-01-20"], "paid_out": []}
    assert (older["current_price"], older["profit_loss"], older["return_pct"], older["current_price_reason"]) == (25.0, 250.0, 0.25, None)
    assert (newer["id"], newer["quantity"], newer["profit_loss"], newer["return_pct"]) == ("open_b-2", 100.0, 400.0, 0.1905)
    assert newer["restated_from"] is None


def test_a_reverse_split_leaves_no_lot_the_run_sold() -> None:
    """#1499. 1,000 CCC bought at $1, a 1-for-10 reverse split (recorded as 10) makes them 100,
    and 100 are sold: nothing is held. With no split the sale left 900."""
    orders = [_order("c-1", "CCC", 1000, 1.0, "2026-01-05"), _order("c-2", "CCC", -100, 11.0, "2026-02-02")]
    assert _open_lots(orders, {}, [_split_of("CCC", "2026-01-20", 10, 100)]) == []
    # 40 sold of the 100: 60 are left at $10 each, of the 1,000 the lot was bought as at $1.
    # At the last close of $12: (12 - 10) x 60 = $120.00, 2 / 10 = 0.2.
    part = [orders[0], _order("c-2", "CCC", -40, 11.0, "2026-02-02")]
    (lot,) = _open_lots(part, {"CCC": {"quantity": 60, "close": 12.0, "close_session": "2026-03-31"}},
                        [_split_of("CCC", "2026-01-20", 10, 100)])
    assert (lot["quantity"], lot["entry_price"], lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (
        60.0, 10.0, 120.0, 0.2, None)
    assert lot["restated_from"] == {"quantity": 1000.0, "entry_price": 1.0, "splits": ["2026-01-20"], "paid_out": []}


def test_a_fill_on_a_splits_session_is_already_in_the_new_shares() -> None:
    """#1499. 50 DDD bought at $40 on 5 Jan; a 2-for-1 split on 20 Jan makes them 100; 100 more
    bought at $20 on 20 Jan itself, which the split doesn't touch; 100 sold on 2 Feb takes the
    whole older lot. The run holds the 100 bought on the split's session, at a last close of
    $22: (22 - 20) x 100 = $200.00, 2 / 20 = 0.1."""
    orders = [_order("d-1", "DDD", 50, 40.0, "2026-01-05"), _order("d-2", "DDD", 100, 20.0, "2026-01-20"),
              _order("d-3", "DDD", -100, 21.0, "2026-02-02")]
    (lot,) = _open_lots(orders, {"DDD": {"quantity": 100, "close": 22.0, "close_session": "2026-03-31"}},
                        [_split_of("DDD", "2026-01-20", 0.5, 100)])
    assert (lot["id"], lot["quantity"], lot["profit_loss"], lot["return_pct"]) == ("open_d-2", 100.0, 200.0, 0.1)


def test_several_splits_are_applied_in_order() -> None:
    """#1499. 10 EEE bought at $600; a 2-for-1 on 20 Jan and a 3-for-1 on 10 Feb make them 60;
    5 bought at $110 on 2 Mar; 60 sold on 3 Mar takes the whole older lot and the 5 are held.
    Last close $120: (120 - 110) x 5 = $50.00, 10 / 110 = 0.0909. With no split the sale took both lots."""
    orders = [_order("e-1", "EEE", 10, 600.0, "2026-01-05"), _order("e-3", "EEE", 5, 110.0, "2026-03-02"),
              _order("e-2", "EEE", -60, 105.0, "2026-03-03")]
    (lot,) = _open_lots(orders, {"EEE": {"quantity": 5, "close": 120.0, "close_session": "2026-03-31"}},
                        [_split_of("EEE", "2026-02-10", 1 / 3, 60), _split_of("EEE", "2026-01-20", 0.5, 20)])
    assert (lot["id"], lot["quantity"], lot["profit_loss"], lot["return_pct"]) == ("open_e-3", 5.0, 50.0, 0.0909)
    # Never sold: the 10 bought at $600 are 60 at $100. Last close $120: (120 - 100) x 60 = $1,200.00, 0.2.
    (lot,) = _open_lots(orders[:1], {"EEE": {"quantity": 60, "close": 120.0, "close_session": "2026-03-31"}},
                        [_split_of("EEE", "2026-02-10", 1 / 3, 60), _split_of("EEE", "2026-01-20", 0.5, 20)])
    assert (lot["quantity"], lot["entry_price"], lot["profit_loss"], lot["return_pct"]) == (60.0, 100.0, 1200.0, 0.2)
    assert lot["restated_from"] == {"quantity": 10.0, "entry_price": 600.0, "splits": ["2026-01-20", "2026-02-10"], "paid_out": []}


def test_a_part_share_a_split_leaves_is_not_held() -> None:
    """#1499. 7 FFF bought at $30; a 3-for-2 split (recorded as 2/3) makes them 10.5. LEAN holds
    whole shares and pays the half in cash: the run recorded 10. All 10 sold: nothing is held,
    where the half share stayed as a lot. Then 10 bought at $21 and held to a last close of $25:
    that lot is the 10 the run held, (25 - 21) x 10 = $40.00, 4 / 21 = 0.1905."""
    orders = [_order("f-1", "FFF", 7, 30.0, "2026-01-05"), _order("f-2", "FFF", -10, 21.0, "2026-02-02")]
    split = _split_of("FFF", "2026-01-20", 2 / 3, 10, 31.5)
    assert _open_lots(orders, {}, [split]) == []
    (lot,) = _open_lots([*orders, _order("f-3", "FFF", 10, 21.0, "2026-02-03")],
                        {"FFF": {"quantity": 10, "close": 25.0, "close_session": "2026-03-31"}}, [split])
    assert (lot["id"], lot["quantity"], lot["entry_price"]) == ("open_f-3", 10.0, 21.0)
    assert (lot["current_price"], lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (25.0, 40.0, 0.1905, None)


def test_a_reverse_split_that_leaves_a_part_share_holds_the_whole_shares_recorded() -> None:
    """#1499. 105 CCC bought at $1; a 1-for-10 reverse split makes them 10.5 and the run recorded
    10: the half share was paid in cash. All 10 sold: nothing is held. 4 sold instead: 6 are
    held at $10 each, served with the whole 105 bought and the whole half share the split took
    from the lot, whatever was sold since. At the last close of $12: (12 - 10) x 6 = $12.00, 0.2."""
    bought = _order("c-1", "CCC", 105, 1.0, "2026-01-05")
    split = _split_of("CCC", "2026-01-20", 10, 10, 1.1)
    assert _open_lots([bought, _order("c-2", "CCC", -10, 11.0, "2026-02-02")], {}, [split]) == []
    (lot,) = _open_lots([bought, _order("c-2", "CCC", -4, 11.0, "2026-02-02")],
                        {"CCC": {"quantity": 6, "close": 12.0, "close_session": "2026-03-31"}}, [split])
    assert (lot["quantity"], lot["entry_price"], lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (
        6.0, 10.0, 12.0, 0.2, None)
    assert lot["restated_from"] == {"quantity": 105.0, "entry_price": 1.0, "splits": ["2026-01-20"],
                                    "paid_out": [{"session": "2026-01-20", "shares": pytest.approx(0.5, abs=1e-9)}]}


def test_two_lots_that_share_one_part_share_add_up_to_the_whole_shares_recorded() -> None:
    """#1499. 3 FFF at $30 and 4 at $32: a 3-for-2 makes them 4.5 and 6, 10.5 together, and the
    run recorded 10: LEAN rounds the holding, not each lot. All 10 sold: nothing is held. Then
    10 bought at $21 are the 10 the run held: (25 - 21) x 10 = $40.00."""
    orders = [_order("f-1", "FFF", 3, 30.0, "2026-01-05"), _order("f-2", "FFF", 4, 32.0, "2026-01-06"),
              _order("f-3", "FFF", -10, 21.0, "2026-02-02")]
    split = _split_of("FFF", "2026-01-20", 2 / 3, 10, 31.5)
    assert _open_lots(orders, {}, [split]) == []
    (lot,) = _open_lots([*orders, _order("f-4", "FFF", 10, 21.0, "2026-02-03")],
                        {"FFF": {"quantity": 10, "close": 25.0, "close_session": "2026-03-31"}}, [split])
    assert (lot["id"], lot["quantity"], lot["profit_loss"], lot["current_price_reason"]) == ("open_f-4", 10.0, 40.0, None)


def test_the_oldest_lot_gives_up_the_part_share_and_no_lot_is_rounded() -> None:
    """#1499. 3 FFF at $30 and 4 at $32 held through a 3-for-2: 4.5 at $20 and 6 at $21.33. The
    half share comes off the older lot, which is 4; the newer stays 6: the 10 the run recorded.
    At the last close of $25: (25 - 20) x 4 = $20.00, 0.25; (25 - 21.333333) x 6 = $22.00,
    3.666667 / 21.333333 = 0.1719."""
    orders = [_order("f-1", "FFF", 3, 30.0, "2026-01-05"), _order("f-2", "FFF", 4, 32.0, "2026-01-06")]
    older, newer = _open_lots(orders, {"FFF": {"quantity": 10, "close": 25.0, "close_session": "2026-03-31"}},
                              [_split_of("FFF", "2026-01-20", 2 / 3, 10, 31.5)])
    assert (older["quantity"], older["entry_price"], older["profit_loss"], older["return_pct"]) == (4.0, pytest.approx(20.0, abs=1e-9), 20.0, 0.25)
    assert older["restated_from"] == {"quantity": 3.0, "entry_price": 30.0, "splits": ["2026-01-20"], "paid_out": [{"session": "2026-01-20", "shares": 0.5}]}
    assert (newer["quantity"], newer["entry_price"]) == (pytest.approx(6.0, abs=1e-9), pytest.approx(21.333333, abs=1e-6))
    assert (newer["profit_loss"], newer["return_pct"], newer["current_price_reason"]) == (22.0, 0.1719, None)
    assert newer["restated_from"] == {"quantity": 4.0, "entry_price": 32.0, "splits": ["2026-01-20"], "paid_out": []}


def test_a_lot_that_keeps_part_of_a_share_is_served_with_it() -> None:
    """#1499. 3 FFF at $40 and 7 at $30 through a 3-for-2 are 4.5 and 10.5: 15 whole shares, no
    part share. No lot is rounded: the older is 4.5 shares at $26.67. At the last close of $30:
    (30 - 26.666667) x 4.5 = $15.00, 3.333333 / 26.666667 = 0.125."""
    orders = [_order("f-1", "FFF", 3, 40.0, "2026-01-05"), _order("f-2", "FFF", 7, 30.0, "2026-01-06")]
    older, newer = _open_lots(orders, {"FFF": {"quantity": 15, "close": 30.0, "close_session": "2026-03-31"}},
                              [_split_of("FFF", "2026-01-20", 2 / 3, 15, 31.5)])
    assert (older["quantity"], older["entry_price"]) == (4.5, pytest.approx(26.666667, abs=1e-6))
    assert (older["profit_loss"], older["return_pct"], older["current_price_reason"]) == (15.0, 0.125, None)
    assert older["restated_from"] == {"quantity": 3.0, "entry_price": 40.0, "splits": ["2026-01-20"], "paid_out": []}
    assert (newer["quantity"], newer["restated_from"]["paid_out"]) == (10.5, [])


def test_a_whole_share_paid_out_by_a_run_stored_before_the_engine_fix_is_a_part_share() -> None:
    """#1499. 3 MMM at $380 through a 38-for-1 are 114 at $10, and the run recorded 113: before
    2026-12-08 the engine paid 0.99999 of a share in cash. The lot is the 113 held, with 1 share
    paid out. At the last close of $12: (12 - 10) x 113 = $226.00, 2 / 10 = 0.2."""
    (lot,) = _open_lots([_order("m-1", "MMM", 3, 380.0, "2026-01-05")],
                        {"MMM": {"quantity": 113, "close": 12.0, "close_session": "2026-03-31"}},
                        [_split_of("MMM", "2026-01-20", 1 / 38, 113, 380.0)])
    assert (lot["quantity"], lot["entry_price"]) == (113.0, pytest.approx(10.0, abs=1e-9))
    assert (lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (226.0, 0.2, None)
    assert lot["restated_from"] == {"quantity": 3.0, "entry_price": 380.0, "splits": ["2026-01-20"], "paid_out": [{"session": "2026-01-20", "shares": pytest.approx(1.0, abs=1e-9)}]}


def test_a_lot_whose_symbols_last_close_is_older_than_its_split_is_restated_and_not_priced() -> None:
    """#1499. 100 BBB at $40 are 200 at $20 after the 2-for-1 of 20 Jan, but the record's last
    close for BBB, $41, is from 16 Jan: a price in the old shares. The lot is not priced; at
    that close it would read (41 - 20) x 200 = +$4,200.00."""
    (lot,) = _open_lots([_order("b-1", "BBB", 100, 40.0, "2026-01-05")],
                        {"BBB": {"quantity": 200, "close": 41.0, "close_session": "2026-01-16"}},
                        [_split_of("BBB", "2026-01-20", 0.5, 200)])
    reason = "The run's last close for BBB is from before its split on 20 Jan 2026, so this lot can't be priced."
    assert (lot["quantity"], lot["entry_price"]) == (200.0, 20.0)
    assert [lot[key] for key in ("current_price", "profit_loss", "return_pct", "is_win")] == [None] * 4
    assert (lot["current_price_reason"], lot["profit_loss_reason"]) == (reason, reason)


def test_the_recorded_count_after_a_split_is_the_holding_not_a_rounding_done_here() -> None:
    """#1499. 100 III at a 3-for-1 recorded as 0.33333333333333337 are 299.99999999999994 shares,
    and the run recorded 299: LEAN rounded down and paid the rest in cash. The 299 sold leave
    nothing held; rounding to the nearest share here would leave one."""
    orders = [_order("i-1", "III", 100, 90.0, "2026-01-05"), _order("i-2", "III", -299, 31.0, "2026-02-02")]
    assert _open_lots(orders, {}, [_split_of("III", "2026-01-20", 0.33333333333333337, 299, 90.0)]) == []


@pytest.mark.parametrize("recorded", [201, 198, None])
def test_a_recorded_count_the_fills_dont_make_leaves_the_symbols_lots_unknown(recorded: int | None) -> None:
    """#1499. 100 JJJ at $40 are 200 after a 2-for-1, but the run recorded holding 201 (more than
    the fills make), 198 (more than a share fewer: no part share) or no count. What it held
    isn't known from the fills, so both lots stay as traded. 10 more bought at $21: the lots as
    replayed are 210 shares, and the newer lot is not priced even where the record holds 210 at
    the end, though its gain would read (25 - 21) x 10 = $40.00."""
    orders = [_order("j-1", "JJJ", 100, 40.0, "2026-01-05"), _order("j-2", "JJJ", 10, 21.0, "2026-01-21")]
    older, newer = _open_lots(orders, {"JJJ": {"quantity": 210, "close": 25.0, "close_session": "2026-03-31"}},
                              [_split_of("JJJ", "2026-01-20", 0.5, recorded)])
    assert (older["quantity"], older["entry_price"], older["restated_from"], older["current_price_reason"]) == (
        100.0, 40.0, None, _SHARES_NOT_MATCHED)
    assert (newer["quantity"], newer["profit_loss"], newer["current_price_reason"]) == (10.0, None, _SHARES_NOT_MATCHED)


def test_an_unknown_holding_stays_unknown_until_the_record_says_none_is_held() -> None:
    """#1499. 100 HHH held through a split with no recorded size, 200 sold, then 30 bought at $21
    and held. The fills alone don't show the first lot sold out (its size after the split isn't
    known), so the 30 are not priced. With a later split recorded as holding 0 shares, before
    the 30 were bought, the record says the run was flat: the 30 are the 30 it held,
    (25 - 21) x 30 = $120.00, 4 / 21 = 0.1905."""
    orders = [_order("h-1", "HHH", 100, 40.0, "2026-01-05"), _order("h-2", "HHH", -200, 21.0, "2026-02-02"),
              _order("h-3", "HHH", 30, 21.0, "2026-02-11")]
    held = {"HHH": {"quantity": 30, "close": 25.0, "close_session": "2026-03-31"}}
    unsized = _split_of("HHH", "2026-01-20", None, 200)
    (lot,) = _open_lots(orders, held, [unsized])
    assert (lot["id"], lot["profit_loss"], lot["current_price_reason"]) == ("open_h-3", None, _SHARES_NOT_MATCHED)
    (lot,) = _open_lots(orders, held, [unsized, _split_of("HHH", "2026-02-10", 0.5, 0)])
    assert (lot["id"], lot["quantity"], lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (
        "open_h-3", 30.0, 120.0, 0.1905, None)


def test_a_split_after_the_last_fill_that_leaves_no_whole_share_leaves_no_lot() -> None:
    """#1499. 5 KKK bought at $1 and never sold; a 1-for-10 reverse split makes them half a
    share, which LEAN pays in cash: the run recorded 0 held, and there is no open lot."""
    assert _open_lots([_order("k-1", "KKK", 5, 1.0, "2026-01-05")], {}, [_split_of("KKK", "2026-01-20", 10, 0, 1.2)]) == []


def test_a_lot_sold_out_in_two_sales_after_a_split_leaves_no_dust() -> None:
    """#1499. 10 LLL at a 3-for-1 recorded as 0.3333333333333333 are 30; 26 sold, then 4. The
    arithmetic leaves 0.000000000000002 of a share, which is no lot."""
    orders = [_order("l-1", "LLL", 10, 90.0, "2026-01-05"), _order("l-2", "LLL", -26, 31.0, "2026-02-02"),
              _order("l-3", "LLL", -4, 31.0, "2026-02-03")]
    assert _open_lots(orders, {}, [_split_of("LLL", "2026-01-20", 0.3333333333333333, 30)]) == []


def test_shares_sold_in_parts_of_a_share_leave_no_dust() -> None:
    """0.1 and 0.2 of a share bought and 0.3 sold: in floating point 0.3 - 0.1 is a hair under
    0.2, and the 0.00000000000000003 of a share left is no lot."""
    orders = [_order("n-1", "NNN", 0.1, 50.0, "2026-01-05"), _order("n-2", "NNN", 0.2, 50.0, "2026-01-06"),
              _order("n-3", "NNN", -0.3, 51.0, "2026-02-02")]
    assert _open_lots(orders, {}, []) == []


def test_a_part_share_larger_than_the_oldest_lot_takes_the_rest_from_the_next() -> None:
    """#1499. 1 PPP at $2 and 14 at $3 through a 1-for-10 are 0.1 and 1.4 of a share, and the run
    recorded 1: half a share was paid in cash. The older lot is all paid out and gone; the
    newer gave up 0.4 and is 1 share at $30. At the last close of $33: (33 - 30) x 1 = $3.00, 0.1."""
    orders = [_order("p-1", "PPP", 1, 2.0, "2026-01-05"), _order("p-2", "PPP", 14, 3.0, "2026-01-06")]
    (lot,) = _open_lots(orders, {"PPP": {"quantity": 1, "close": 33.0, "close_session": "2026-03-31"}},
                        [_split_of("PPP", "2026-01-20", 10, 1, 2.9)])
    assert (lot["id"], lot["quantity"], lot["entry_price"]) == ("open_p-2", pytest.approx(1.0, abs=1e-9), 30.0)
    assert (lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (3.0, 0.1, None)
    assert lot["restated_from"] == {"quantity": 14.0, "entry_price": 3.0, "splits": ["2026-01-20"], "paid_out": [{"session": "2026-01-20", "shares": pytest.approx(0.4, abs=1e-9)}]}


def test_a_sale_larger_than_the_older_lot_takes_the_rest_from_the_next() -> None:
    """#1499. 100 GGG at $40 are 200 after a 2-for-1; 10 more bought at $21. A sale of 205 takes
    the 200 and 5 of the 10: the run holds 5, (25 - 21) x 5 = $20.00. With no split it took all
    110. A sale of more than the 210 held takes them all and leaves no lot."""
    orders = [_order("g-1", "GGG", 100, 40.0, "2026-01-05"), _order("g-2", "GGG", 10, 21.0, "2026-02-02"),
              _order("g-3", "GGG", -205, 22.0, "2026-02-03")]
    (lot,) = _open_lots(orders, {"GGG": {"quantity": 5, "close": 25.0, "close_session": "2026-03-31"}},
                        [_split_of("GGG", "2026-01-20", 0.5, 200)])
    assert (lot["id"], lot["quantity"], lot["profit_loss"]) == ("open_g-2", 5.0, 20.0)
    assert _open_lots([*orders[:2], _order("g-3", "GGG", -250, 22.0, "2026-02-03")], {}, [_split_of("GGG", "2026-01-20", 0.5, 200)]) == []


def test_a_split_with_no_recorded_size_prices_none_of_its_symbols_lots() -> None:
    """#1499. 100 HHH at $40 held through a split whose factor the record doesn't give, then 100
    at $21. What the older lot is now isn't known, so the symbol's shares can't be added up:
    the newer lot is not priced, though the 200 shares as bought are the 200 the record holds
    and its gain would read (25 - 21) x 100 = $400.00."""
    orders = [_order("h-1", "HHH", 100, 40.0, "2026-01-05"), _order("h-2", "HHH", 100, 21.0, "2026-01-21")]
    older, newer = _open_lots(orders, {"HHH": {"quantity": 200, "close": 25.0, "close_session": "2026-03-31"}},
                              [_split_of("HHH", "2026-01-20", None, 200)])
    assert (older["quantity"], older["entry_price"], older["restated_from"], older["current_price_reason"]) == (
        100.0, 40.0, None, _SHARES_NOT_MATCHED)
    assert (newer["quantity"], newer["profit_loss"], newer["current_price_reason"]) == (100.0, None, _SHARES_NOT_MATCHED)


def test_the_runs_recorded_splits_are_served_with_its_trades() -> None:
    """#1499: the trade chart puts a symbol's fills on one share basis with them. A part share
    is paid at the price before the split in the new shares, $42 x 0.5 = $21.00, less a dividend
    of the same session: (30 - 0.25) x 0.5 = $14.875. A run with no
    list of splits serves none, and so does a caller that asked for no open lots."""
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({}, [
        _split_of("BBB", "2026-01-20", 0.5, 200, 42.0), _split_of("BBB", "2026-03-10", 0.5, 400, 30.0),
        {"session": "2026-03-10", "symbol": "BBB", "type": "dividend", "distribution": 0.25},
        {"session": "2026-02-10", "symbol": "AAA", "type": "dividend", "distribution": 1.0}])
    client = _run_with_sessions({"orders": _BOUGHT_THEN_SOLD_PART}, record)
    assert get_run_closed_trades(client, "run-1")["splits"] == {"BBB": [
        {"session": "2026-01-20", "split_factor": 0.5, "quantity_after": 200.0, "reference_price": 42.0, "part_share_price": 21.0},
        {"session": "2026-03-10", "split_factor": 0.5, "quantity_after": 400.0, "reference_price": 30.0, "part_share_price": 14.875}]}
    assert get_run_closed_trades(client, "run-1", with_open_lots=False)["splits"] is None
    del record["corporate_actions"]
    assert get_run_closed_trades(_run_with_sessions({"orders": _BOUGHT_THEN_SOLD_PART}, record), "run-1")["splits"] is None


#: 60 AAA at $10 and 40 at $12 held to the end, and 5 of a symbol the orders write in lower case.
_TWO_LOTS_AND_A_LOWER_CASE_SYMBOL = [
    _order("o-1", "AAA", 60, 10.0, "2026-01-05"), _order("o-2", "AAA", 40, 12.0, "2026-01-06"),
    _order("o-3", "bbb", 5, 16.0, "2026-01-07"),
]


def test_one_lot_asked_for_by_id_is_checked_against_all_its_symbols_lots() -> None:
    """The run held 100 AAA: the lots of 60 and 40 together. Asked for alone, the lot of 40 is still
    priced: (14.5 - 12) x 40 = $100.00, 2.5 / 12 = 0.2083. Asked for by a lower-case symbol too."""
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({"AAA": {"quantity": 100, "close": 14.5, "close_session": "2026-03-31"}})
    client = _run_with_sessions({"orders": _TWO_LOTS_AND_A_LOWER_CASE_SYMBOL}, record)
    (lot,) = get_run_closed_trades(client, "run-1", trade_id="open_o-2")["open_trades"]
    assert (lot["quantity"], lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (40.0, 100.0, 0.2083, None)
    by_symbol = get_run_closed_trades(client, "run-1", symbol="aaa")["open_trades"]
    assert [(t["id"], t["profit_loss"]) for t in by_symbol] == [("open_o-1", 270.0), ("open_o-2", 100.0)]


def test_a_symbol_in_lower_case_in_the_orders_is_priced_from_the_record() -> None:
    """5 "bbb" bought at $16; the record's "BBB" closed at $20: (20 - 16) x 5 = $20.00, 0.25."""
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({"BBB": {"quantity": 5, "close": 20.0, "close_session": "2026-03-31"}})
    out = get_run_closed_trades(_run_with_sessions({"orders": _TWO_LOTS_AND_A_LOWER_CASE_SYMBOL}, record), "run-1", symbol="BBB")
    (lot,) = out["open_trades"]
    assert (lot["current_price"], lot["profit_loss"], lot["return_pct"]) == (20.0, 20.0, 0.25)


def test_a_record_with_no_list_of_splits_prices_no_lot_through_the_endpoint() -> None:
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({"AAA": {"quantity": 60, "close": 14.5, "close_session": "2026-03-31"}})
    del record["corporate_actions"]
    (lot,) = get_run_closed_trades(_run_with_sessions({"orders": _BOUGHT_THEN_SOLD_PART}, record), "run-1")["open_trades"]
    assert [lot[key] for key in ("current_price", "profit_loss", "return_pct", "is_win")] == [None] * 4
    assert lot["current_price_reason"] == "This run has no record of splits, so its open lots can't be priced."


@pytest.mark.parametrize("close_session, on_last_session", [("2026-03-12", False), (None, None)])
def test_an_older_close_or_one_with_no_date_prices_the_lot_and_says_which(close_session: str | None, on_last_session: bool | None) -> None:
    """60 AAA at $10; the record's close is $13.00: (13 - 10) x 60 = $180.00, 0.30. A close from
    12 Mar is not the last session's; one with no date claims no session."""
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({"AAA": {"quantity": 60, "close": 13.0, "close_session": close_session}})
    (lot,) = get_run_closed_trades(_run_with_sessions({"orders": _BOUGHT_THEN_SOLD_PART}, record), "run-1")["open_trades"]
    assert (lot["current_price"], lot["current_price_session"], lot["current_price_on_last_session"]) == (13.0, close_session, on_last_session)
    assert (lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (180.0, 0.3, None)


def test_a_lot_with_no_entry_price_keeps_its_close_and_says_why_it_has_no_gain() -> None:
    """#1494: 60 AAA bought at a recorded $0. The last close, $14.50, is known; a gain isn't."""
    from screens.run_artifacts import get_run_closed_trades

    record = _session_record({"AAA": {"quantity": 60, "close": 14.5, "close_session": "2026-03-31"}})
    orders = [_order("o-1", "AAA", 60, 0.0, "2026-01-05")]
    (lot,) = get_run_closed_trades(_run_with_sessions({"orders": orders}, record), "run-1")["open_trades"]
    assert (lot["current_price"], lot["current_price_reason"]) == (14.5, None)
    assert [lot[key] for key in ("profit_loss", "return_pct", "is_win")] == [None] * 3
    assert lot["profit_loss_reason"] == "The run's orders show no entry price above $0 for this lot, so its gain and return are unknown."


def _reads_of_the_session_record(client: MagicMock) -> int:
    return len([call for call in client.query.call_args_list if "'v3_sessions'" in call.args[0]])


def test_a_caller_that_wants_no_open_lots_reads_no_session_record() -> None:
    """The closed trades and their count are the same; the open lots are not served as none held."""
    from screens.run_artifacts import get_run_closed_trades

    payload = {"orders": _BOUGHT_THEN_SOLD_PART, "totalPerformance": {"closedTrades": [
        {"id": "t-1", "symbol": "AAA", "entryPrice": 10, "exitPrice": 12, "quantity": 40, "profitLoss": 80}]}}
    client = _run_with_sessions(payload, _session_record({"AAA": {"quantity": 60, "close": 14.5}}))
    out = get_run_closed_trades(client, "run-1", with_open_lots=False)
    assert ([t["id"] for t in out["trades"]], out["total"]) == (["t-1"], 1)
    assert (out["open_trades"], out["open_count"]) == (None, None)
    assert _reads_of_the_session_record(client) == 0


def test_the_asset_treemap_reads_no_session_record() -> None:
    """It adds up closed trades only: 40 AAA from $10 to $12 is $480 traded and $80 made."""
    from screens.run_artifacts import get_run_asset_allocation_treemap

    payload = {"orders": _BOUGHT_THEN_SOLD_PART, "totalPerformance": {"closedTrades": [
        {"id": "t-1", "symbol": "AAA", "entryPrice": 10, "exitPrice": 12, "quantity": 40, "profitLoss": 80}]}}
    client = _run_with_sessions(payload, _session_record({"AAA": {"quantity": 60, "close": 14.5}}))
    out = get_run_asset_allocation_treemap(client, "run-1")
    assert [(s["symbol"], s["traded_volume"], s["realized_pnl"]) for s in out["items"]] == [("AAA", 480.0, 80.0)]
    assert _reads_of_the_session_record(client) == 0


def test_the_session_record_is_read_once_for_a_run_with_orders_and_not_for_one_without() -> None:
    """Its splits decide which lots are held, so it is read even when the orders alone leave none (#1499)."""
    from screens.run_artifacts import get_run_closed_trades

    sold_out = [_order("o-1", "AAA", 100, 10.0, "2026-01-05"), _order("o-2", "AAA", -100, 12.0, "2026-01-06")]
    client = _run_with_sessions({"orders": sold_out}, _session_record({}))
    assert get_run_closed_trades(client, "run-1")["open_trades"] == []
    assert _reads_of_the_session_record(client) == 1
    no_orders = _run_with_sessions({"orders": []}, _session_record({}))
    assert get_run_closed_trades(no_orders, "run-1")["open_trades"] == []
    assert _reads_of_the_session_record(no_orders) == 0


def test_a_run_with_closed_trades_and_no_orders_serves_the_splits_it_recorded() -> None:
    """#1499: the trade chart needs them to value the bars of such a trade. An empty list is no
    split; no record at all is unknown."""
    from screens.run_artifacts import get_run_closed_trades

    payload = {"totalPerformance": {"closedTrades": [
        {"id": "t-1", "symbol": "BBB", "entryPrice": 20, "exitPrice": 21, "quantity": 200, "profitLoss": 200}]}}
    split = _split_of("BBB", "2026-01-20", 0.5, 200, 42.0)
    client = _run_with_sessions(payload, _session_record({}, [split]))
    assert get_run_closed_trades(client, "run-1")["splits"] == {"BBB": [
        {"session": "2026-01-20", "split_factor": 0.5, "quantity_after": 200.0, "reference_price": 42.0, "part_share_price": 21.0}]}
    assert _reads_of_the_session_record(client) == 1
    assert get_run_closed_trades(_run_with_sessions(payload, _session_record({})), "run-1")["splits"] == {}
    assert get_run_closed_trades(_run_with_sessions(payload, None), "run-1")["splits"] is None


def test_a_filter_that_matches_nothing_is_not_an_unknown_count() -> None:
    from screens.run_artifacts import get_run_closed_trades

    recorded = {"totalPerformance": {"closedTrades": [{"id": "t-1", "symbol": "AAA", "profitLoss": 80}]}}
    out = get_run_closed_trades(_stored_result(recorded), "run-1", symbol="ZZZ")
    assert (out["total"], out["total_reason"]) == (0, None)
    assert out["error"] == "trades not found in backtest_results"
    out = get_run_closed_trades(_stored_result(recorded), "run-1", trade_id="t-9")
    assert (out["total"], out["total_reason"]) == (0, None)

    # And a filter never makes an unknown count known: the run's list is still missing.
    missing = {"orders": _BOUGHT_THEN_SOLD_PART, "totalPerformance": {"closedTrades": []}}
    for symbol in ("AAA", "ZZZ"):
        out = get_run_closed_trades(_stored_result(missing), "run-1", symbol=symbol)
        assert (out["total"], out["total_reason"]) == (None, NOT_RECORDED)


def test_trade_analytics_and_attribution_do_not_turn_an_unknown_count_into_zero() -> None:
    from screens.run_artifacts import get_run_attribution, get_run_trade_analytics

    missing = {"orders": _BOUGHT_THEN_SOLD_PART, "totalPerformance": {"closedTrades": [], "tradeStatistics": {"totalNumberOfTrades": 0}}}
    out = get_run_trade_analytics(_stored_result(missing), "run-1")
    assert (out["trade_statistics"], out["excursions"], out["reason"]) == (None, [], NOT_RECORDED)
    out = get_run_attribution(_stored_result(missing), "run-1")
    assert (out["summary"]["total_trades"], out["summary"]["total_pnl"], out["summary"]["top_sector_pnl"]) == (None, None, None)
    assert out["reason"] == NOT_RECORDED

    none_closed = {"orders": _BOUGHT_THEN_SOLD_PART[:1], "totalPerformance": {"closedTrades": []}}
    out = get_run_trade_analytics(_stored_result(none_closed), "run-1")
    assert (out["trade_statistics"]["total_trades"], out["trade_statistics"]["winning_trades"]) == (0, 0)
    out = get_run_attribution(_stored_result(none_closed), "run-1")
    assert (out["summary"]["total_trades"], out["summary"]["total_pnl"], out["reason"]) == (0, 0.0, None)


def test_each_split_that_paid_a_part_share_is_served_with_what_it_took_in_its_own_shares() -> None:
    """#1499. 5 NNN at $30 through a 3-for-2 are 7.5, the run recorded 7: half a share paid out.
    A second 3-for-2 makes the 7 into 10.5, recorded 10: another half. Each is served with its
    split's session, in the shares as they were after that split; the first is not restated.
    The lot is 10 at 30 / 2.25 = $13.33; at the last close of $15: (15 - 13.333333) x 10 =
    $16.67, 1.666667 / 13.333333 = 0.125."""
    (lot,) = _open_lots([_order("n-1", "NNN", 5, 30.0, "2026-01-05")],
                        {"NNN": {"quantity": 10, "close": 15.0, "close_session": "2026-03-31"}},
                        [_split_of("NNN", "2026-01-20", 2 / 3, 7, 31.5), _split_of("NNN", "2026-02-20", 2 / 3, 10, 21.0)])
    assert (lot["quantity"], lot["entry_price"]) == (pytest.approx(10.0, abs=1e-9), pytest.approx(13.333333, abs=1e-6))
    assert (lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (16.67, 0.125, None)
    assert lot["restated_from"] == {"quantity": 5.0, "entry_price": 30.0, "splits": ["2026-01-20", "2026-02-20"],
                                    "paid_out": [{"session": "2026-01-20", "shares": pytest.approx(0.5, abs=1e-9)},
                                                 {"session": "2026-02-20", "shares": pytest.approx(0.5, abs=1e-9)}]}


@pytest.mark.parametrize("split_factor", [0.5, None])
def test_a_record_of_no_shares_after_a_split_of_shares_never_sold_keeps_the_lot_unknown(split_factor: float | None) -> None:
    """#1499. 100 PPP at $40, never sold; a 2-for-1 (or a split of no recorded size) recorded as
    holding 0. The fills make 200, which is not a part share: the record and the orders
    disagree, so the lot stays, as traded and not priced. It is not dropped."""
    (lot,) = _open_lots([_order("p-1", "PPP", 100, 40.0, "2026-01-05")],
                        {"PPP": {"quantity": 200, "close": 25.0, "close_session": "2026-03-31"}},
                        [_split_of("PPP", "2026-01-20", split_factor, 0)])
    assert (lot["id"], lot["quantity"], lot["entry_price"], lot["restated_from"]) == ("open_p-1", 100.0, 40.0, None)
    assert (lot["profit_loss"], lot["current_price_reason"]) == (None, _SHARES_NOT_MATCHED)


def test_a_whole_share_a_split_leaves_of_a_holding_recorded_as_none_leaves_no_lot() -> None:
    """#1499. 10 QQQ through a 1-for-10 are 1 share and the run recorded 0: a whole share paid
    out in cash, as a run stored before the engine fix did. No lot is left."""
    assert _open_lots([_order("q-1", "QQQ", 10, 1.0, "2026-01-05")], {}, [_split_of("QQQ", "2026-01-20", 10, 0, 1.2)]) == []


@pytest.mark.parametrize(("split_factor", "quantity_after"), [(None, None), (None, 0), (0.5, None), (0.5, 0)])
def test_a_lot_bought_after_a_split_of_no_recorded_size_while_flat_is_priced(
        split_factor: float | None, quantity_after: int | None) -> None:
    """#1499. 100 RRR bought at $40 and sold at $44; then a split while nothing was held, with
    no recorded size, no recorded count of shares, both or neither; then 50 bought at $21 and
    held. The lot was bought after the split, so it is the 50 the run holds:
    (25 - 21) x 50 = $200.00, 4 / 21 = 0.1905."""
    orders = [_order("r-1", "RRR", 100, 40.0, "2026-01-05"), _order("r-2", "RRR", -100, 44.0, "2026-01-12"),
              _order("r-3", "RRR", 50, 21.0, "2026-01-21")]
    (lot,) = _open_lots(orders, {"RRR": {"quantity": 50, "close": 25.0, "close_session": "2026-03-31"}},
                        [_split_of("RRR", "2026-01-20", split_factor, quantity_after)])
    assert (lot["id"], lot["quantity"], lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (
        "open_r-3", 50.0, 200.0, 0.1905, None)


def test_a_lot_partly_sold_after_its_splits_is_served_with_the_whole_purchase() -> None:
    """#1499. 100 SSS at $40 through a 2-for-1 and a 3-for-2 are 300 at 40 / 3 = $13.33; 100
    sold leaves 200. The lot is served as the 100 bought at $40, not the 66.67 the 200 once
    were. At the last close of $15: (15 - 13.333333) x 200 = $333.33, 1.666667 / 13.333333 = 0.125."""
    orders = [_order("s-1", "SSS", 100, 40.0, "2026-01-05"), _order("s-2", "SSS", -100, 14.0, "2026-03-02")]
    (lot,) = _open_lots(orders, {"SSS": {"quantity": 200, "close": 15.0, "close_session": "2026-03-31"}},
                        [_split_of("SSS", "2026-01-20", 0.5, 200), _split_of("SSS", "2026-02-20", 2 / 3, 300)])
    assert (lot["quantity"], lot["entry_price"]) == (pytest.approx(200.0, abs=1e-9), pytest.approx(13.333333, abs=1e-6))
    assert (lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (333.33, 0.125, None)
    assert lot["restated_from"] == {"quantity": 100.0, "entry_price": 40.0, "splits": ["2026-01-20", "2026-02-20"], "paid_out": []}


def test_a_part_share_with_no_recorded_price_leaves_the_lot_priced() -> None:
    """#1499. 7 TTT at $30 through a 3-for-2 are 10.5 and the run recorded 10, with no reference
    price for the half share paid out. The lot's gain is its own 10 shares at its own $20.00
    and doesn't use that payment: at the last close of $25, (25 - 20) x 10 = $50.00, 0.25."""
    from screens.run_artifacts import get_run_closed_trades

    run = _run_with_sessions({"orders": [_order("t-1", "TTT", 7, 30.0, "2026-01-05")]}, _session_record(
        {"TTT": {"quantity": 10, "close": 25.0, "close_session": "2026-03-31"}}, [_split_of("TTT", "2026-01-20", 2 / 3, 10)]))
    out = get_run_closed_trades(run, "run-1")
    (lot,) = out["open_trades"]
    assert (lot["quantity"], lot["entry_price"]) == (pytest.approx(10.0, abs=1e-9), pytest.approx(20.0, abs=1e-9))
    assert (lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (50.0, 0.25, None)
    assert lot["restated_from"]["paid_out"] == [{"session": "2026-01-20", "shares": pytest.approx(0.5, abs=1e-9)}]
    assert out["splits"]["TTT"][0]["part_share_price"] is None


@pytest.mark.parametrize(("split_factor", "quantity_after"), [(0.5, None), (None, None), (None, 5)])
def test_an_unknown_holding_stays_unknown_after_a_split_that_doesnt_record_none_held(
        split_factor: float | None, quantity_after: int | None) -> None:
    """#1499. 100 UUU held through a split with no recorded size, 200 sold, then 30 bought at $21
    and held. A later split while the replay holds no lot, whose record doesn't say 0 shares
    were held, tells nothing about the first lot: the 30 stay as traded and are not priced."""
    orders = [_order("u-1", "UUU", 100, 40.0, "2026-01-05"), _order("u-2", "UUU", -200, 21.0, "2026-02-02"),
              _order("u-3", "UUU", 30, 21.0, "2026-02-11")]
    (lot,) = _open_lots(orders, {"UUU": {"quantity": 30, "close": 25.0, "close_session": "2026-03-31"}},
                        [_split_of("UUU", "2026-01-20", None, 200), _split_of("UUU", "2026-02-10", split_factor, quantity_after)])
    assert (lot["id"], lot["quantity"], lot["entry_price"]) == ("open_u-3", 30.0, 21.0)
    assert (lot["profit_loss"], lot["return_pct"], lot["current_price_reason"]) == (None, None, _SHARES_NOT_MATCHED)
