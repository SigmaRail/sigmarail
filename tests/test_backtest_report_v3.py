"""Version 3 run reports state the run's costs and final accounting from ``v3_sessions`` (#126).

Synthetic run shaped like run 4e0c5bef: stated costs, two fills, a 38-for-1 split with cash in
lieu, and open positions at the end. Version 3 runs record no ``accounting_ledger``.
"""

from __future__ import annotations

import json
import re

import pytest

from sigmarail.features.backtest_report import get_backtest_accounting, get_backtest_report

RUN_ID = "00000000-0000-0000-0000-000000000126"
COSTS = {"commission_minimum": 1.0, "commission_per_share": 0.005, "slippage_bps": 5.0}


def _order(order_id, symbol, quantity, session, price, fee):
    return {
        "order_id": order_id, "symbol": symbol, "quantity": quantity, "order_type": "moo",
        "tag": "v3:e1", "submitted_for": session, "status": "filled", "fill_price": price,
        "fill_quantity": quantity, "fees": fee,
        "events": [
            {"time": f"{session}T09:00:00", "status": "pending", "fill_price": 0.0,
             "fill_quantity": 0, "fee": 0.0, "message": ""},
            {"time": f"{session}T09:30:00", "processed_at": f"{session}T16:00:00", "status": "filled",
             "fill_price": price, "fill_quantity": quantity, "fee": fee, "message": ""},
        ],
    }


def _position(quantity, close, average_price=0.0):
    return {"quantity": quantity, "average_price": average_price, "close": close, "volume": 1000.0,
            "close_session": None, "value": quantity * close}


# AAA: buy 100 at 50.025 (open 50 + 5 bps), fee 1. BBB: buy 3 at 748.374 (open 748), fee 1;
# 38-for-1 split leaves 113 shares and 15.66 cash in lieu.
CASH_AFTER_BUYS = 100000.0 - 100 * 50.025 - 3 * 748.374 - 2.0
SESSIONS = [
    {"session": "2025-06-02", "cash": 100000.0, "equity": 100000.0, "total_fees": 0.0,
     "positions": {"AAA": _position(0, 49.0), "BBB": _position(0, 740.0)}, "orders": []},
    {"session": "2025-06-03", "cash": CASH_AFTER_BUYS, "equity": CASH_AFTER_BUYS + 100 * 51.0 + 3 * 750.0,
     "total_fees": 2.0, "positions": {"AAA": _position(100, 51.0), "BBB": _position(3, 750.0)}, "orders": []},
    {"session": "2025-06-16", "cash": CASH_AFTER_BUYS + 15.66, "equity": CASH_AFTER_BUYS + 15.66 + 100 * 52.0 + 113 * 20.0,
     "total_fees": 2.0, "positions": {"AAA": _position(100, 52.0), "BBB": _position(113, 20.0)}, "orders": []},
]
V3_SESSIONS = {
    "kind": "sigmarail.v3.sessions",
    "version": 0,
    "run_spec": {"benchmark": "SPY", "brokerage": {"account_type": "cash", "model": "default"},
                 "cash": 100000.0, "costs": COSTS, "data_snapshot": "synthetic",
                 "start": "2025-06-02", "end": "2025-06-16"},
    "decision_minutes_before_open": 30,
    "decisions": [],
    "slot_records": [],
    "sessions": SESSIONS,
    "corporate_actions": [
        {"session": "2025-06-16", "symbol": "BBB", "type": "split", "split_factor": 1 / 38,
         "reference_price": 760.0, "quantity_after": 113, "cash_after": CASH_AFTER_BUYS + 15.66},
    ],
    "orders": [
        _order(1, "AAA", 100, "2025-06-03", 50.025, 1.0),
        _order(2, "BBB", 3, "2025-06-03", 748.374, 1.0),
    ],
}


# SPY closeadj: 2025-05-30 is the close before the first run session.
BENCHMARK_CLOSES = {"2025-05-29": 99.0, "2025-05-30": 100.0, "2025-06-02": 101.0,
                    "2025-06-03": 102.0, "2025-06-16": 104.0, "2025-06-17": 105.0}
TOTAL_RETURN = 0.031


def _equity_chart(days, equity):
    """LEAN's Strategy Equity series as stored: candles of [time, open, high, low, close], one at
    each session's close (21:00 UTC) and one at the next midnight in New York (05:00 UTC, the
    next date). A candle opens at the close before it."""
    from datetime import datetime, timedelta, timezone

    values, before = [], equity[0]
    for day, value in zip(days, equity):
        close = datetime.fromisoformat(f"{day}T21:00:00").replace(tzinfo=timezone.utc)
        values.append([int(close.timestamp()), before, max(before, value), min(before, value), value])
        values.append([int((close + timedelta(hours=8)).timestamp()), value, value, value, value])
        before = value
    return {"charts": {"Strategy Equity": {"series": {"Equity": {"values": values}}}}}


def _benchmark_statistics_client(days, equity, closes, *, session_equity=True, chart_in="backtest_results",
                                 total_return=TOTAL_RETURN):
    """A run with the stored Strategy Equity chart, its sessions' equity and a captured SPY with
    no actions. ``session_equity=False`` is a run whose sessions recorded no equity."""
    captured = {"symbol": "SPY", "price_basis": "raw", "corporate_actions": [],
                "closes": [{"session": day, "close": close} for day, close in zip(days, closes)]}
    sessions = [{**SESSIONS[0], "session": day, "equity": value} for day, value in zip(days, equity)]
    if not session_equity:
        sessions = [{key: value for key, value in session.items() if key != "equity"} for session in sessions]
    return _Client({"v3_sessions": json.dumps({**V3_SESSIONS, "sessions": sessions, "benchmark": captured}),
                    chart_in: json.dumps(_equity_chart(days, equity))}, benchmark_closes={},
                   total_return=total_return)


def test_report_alpha_beta_and_information_ratio_come_from_the_run_and_its_benchmark():
    """#1379: the report returned null for all three on every run. Daily returns here are
    +10%, -10%, +10% for the portfolio and +5%, -5%, +5% for the benchmark."""
    import math

    client = _benchmark_statistics_client(
        ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05"],
        [100000.0, 110000.0, 99000.0, 108900.0], [100.0, 105.0, 99.75, 104.7375])

    report = get_backtest_report(client, RUN_ID)

    metrics, statistics = report["metrics"], report["metric_metadata"]["benchmark_statistics"]
    assert metrics["beta"] == pytest.approx(2.0)
    # Mean daily difference 0.05 / 3 times 252 is 4.2; its sample deviation times sqrt(252) is sqrt(0.84).
    assert metrics["information_ratio"] == pytest.approx(math.sqrt(21))
    assert statistics["annualized_excess_return"] == pytest.approx(4.2)
    assert statistics["tracking_error"] == pytest.approx(math.sqrt(0.84))
    assert statistics["sessions"] == 4
    # No risk-free rate series is held: alpha is unknown and says so; it is not the 4.2 above.
    assert metrics["alpha"] is None
    assert statistics["reasons"] == {"alpha": "no_risk_free_rate"}
    assert statistics["unknown"] == {
        "alpha": "SigmaRail holds no risk-free rate, so alpha can't be calculated."}
    assert report["rate_definitions"]["metrics.beta"].startswith("How much the portfolio's daily return moved")
    assert report["rate_definitions"]["metrics.alpha"] == statistics["definitions"]["alpha"]


def test_report_statistics_are_unknown_with_a_reason_when_they_cannot_be_calculated(client):
    # Two matching sessions: one daily return, too few for a variance.
    short = _benchmark_statistics_client(["2025-06-02", "2025-06-03"], [100000.0, 110000.0], [100.0, 105.0])
    report = get_backtest_report(short, RUN_ID)
    assert report["metrics"]["benchmark_return"] == pytest.approx(0.05)
    for name in ("alpha", "beta", "information_ratio"):
        assert report["metrics"][name] is None
        assert report["metric_metadata"]["benchmark_statistics"]["reasons"][name] == "too_few_sessions"

    # The standing fixture: no captured benchmark and no daily equity chart.
    report = get_backtest_report(client, RUN_ID)
    statistics = report["metric_metadata"]["benchmark_statistics"]
    assert report["metrics"]["benchmark_return"] is not None
    assert (report["metrics"]["alpha"], report["metrics"]["beta"], report["metrics"]["information_ratio"]) == (
        None, None, None)
    assert statistics["reasons"]["beta"] == "no_benchmark_series"
    assert statistics["unknown"]["beta"] == (
        "The run did not capture its benchmark's daily values, so there are no daily returns to compare.")


def test_the_benchmark_panel_and_the_report_show_one_value_for_each_name():
    """#1379: the panel called the yearly return above the benchmark "alpha" while the report's
    alpha meant another measure. Both now read one calculation, and that figure has its own name."""
    import math

    from screens.run_artifacts import get_run_benchmark_comparison

    client = _benchmark_statistics_client(
        ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05"],
        [100000.0, 110000.0, 99000.0, 108900.0], [100.0, 105.0, 99.75, 104.7375])

    report = get_backtest_report(client, RUN_ID)
    panel = get_run_benchmark_comparison(client, RUN_ID, benchmark="SPY")["metrics"]

    statistics = report["metric_metadata"]["benchmark_statistics"]
    assert panel["beta"] == report["metrics"]["beta"] == pytest.approx(2.0)
    assert panel["information_ratio"] == report["metrics"]["information_ratio"] == pytest.approx(math.sqrt(21))
    assert panel["alpha"] is None and report["metrics"]["alpha"] is None
    assert panel["unknown"] == statistics["unknown"] == {
        "alpha": "SigmaRail holds no risk-free rate, so alpha can't be calculated."}
    assert panel["annualized_excess_return"] == statistics["annualized_excess_return"] == pytest.approx(4.2)
    assert panel["tracking_error"] == statistics["tracking_error"] == pytest.approx(math.sqrt(0.84))
    assert panel["correlation"] == pytest.approx(1.0)
    assert "alpha_annualized" not in panel
    # Up days: mean +10% over mean +5%. The one down day: -10% over -5%.
    assert (panel["up_market_capture"], panel["down_market_capture"]) == (200.0, 200.0)


def test_the_benchmark_panel_shows_unknown_not_a_stand_in_on_fewer_than_three_sessions():
    from screens.run_artifacts import get_run_benchmark_comparison

    client = _benchmark_statistics_client(["2025-06-02", "2025-06-03"], [100000.0, 110000.0], [100.0, 105.0])

    panel = get_run_benchmark_comparison(client, RUN_ID, benchmark="SPY")["metrics"]

    reason = "The run and the benchmark share fewer than 3 sessions, which is too few to compare their daily returns."
    for name in ("alpha", "beta", "correlation", "annualized_excess_return", "tracking_error",
                 "information_ratio", "up_market_capture", "down_market_capture", "var_95", "cvar_95"):
        assert panel[name] is None, name
        assert panel["unknown"][name] == reason
    assert (panel["strategy_total_return"], panel["benchmark_total_return"]) == (TOTAL_RETURN, 0.05)


# A run that decides at the close bought $100,000 of stock in its first session at 25 bps of
# slippage: $100,000 starting cash, $99,750 at the first close, $103,100 at the last.
FIRST_SESSION_TRADED = (["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05"],
                        [99750.0, 109725.0, 98752.5, 103100.0], [100.0, 105.0, 99.75, 104.7375])


def test_the_benchmark_panel_and_the_report_show_one_total_return_when_the_first_session_traded():
    """#1546: the panel divided by the first recorded equity (103,100 / 99,750 - 1 = 3.36%); the
    report's 3.1% is over the starting cash."""
    from screens.run_artifacts import get_run_benchmark_comparison

    client = _benchmark_statistics_client(*FIRST_SESSION_TRADED, total_return=0.031)

    report = get_backtest_report(client, RUN_ID)["metrics"]
    panel = get_run_benchmark_comparison(client, RUN_ID, benchmark="SPY")

    assert panel["metrics"]["strategy_total_return"] == report["total_return"] == 0.031
    assert "strategy_total_return" not in panel["metrics"]["unknown"]
    # The chart still starts both lines at 100 on the first close.
    assert (panel["series"][0]["strategy_normalized"], panel["series"][0]["benchmark_normalized"]) == (100.0, 100.0)


def test_the_run_facts_lines_end_at_the_reports_returns_when_the_first_session_traded():
    """ADR 0147 rule 4: the strategy's line starts at 100 from the starting cash, so its first
    point is below 100 by the first session's costs ($250 of $100,000) and its last is the return."""
    from sigmarail.features.run_facts import get_run_facts

    client = _benchmark_statistics_client(*FIRST_SESSION_TRADED, total_return=0.031)

    report = get_backtest_report(client, RUN_ID)["metrics"]
    rows = get_run_facts(client, RUN_ID, "series")["rows"]

    assert [row["strategy_line"] for row in rows] == pytest.approx([99.75, 109.725, 98.7525, 103.1])
    assert rows[0]["strategy_drawdown"] == pytest.approx(0.0025)
    assert rows[-1]["strategy_line"] / 100 - 1 == pytest.approx(report["total_return"])
    assert [row["benchmark_line"] for row in rows] == pytest.approx([100.0, 105.0, 99.75, 104.7375])
    assert rows[-1]["benchmark_line"] / 100 - 1 == pytest.approx(report["benchmark_return"])


def test_the_benchmark_returns_are_described_as_the_fractions_they_hold(client):
    definitions = get_backtest_report(client, RUN_ID)["rate_definitions"]

    assert definitions["metrics.benchmark_return"] == (
        "The benchmark's total return over the run's sessions, with dividends reinvested, as a fraction "
        "(0.12 = 12%).")
    assert definitions["metrics.relative_return"] == (
        "The portfolio's total return minus the benchmark's over the same sessions, as a fraction "
        "(0.02 = 2 percentage points).")
    assert definitions["metrics.spy_return"] == (
        "The benchmark's total return when the benchmark is SPY, as a fraction (0.12 = 12%); empty for any "
        "other benchmark.")


@pytest.mark.parametrize("stored", [None, float("nan")])
def test_a_run_without_a_total_return_has_none_in_the_benchmark_panel_and_says_why(stored):
    from screens.run_artifacts import get_run_benchmark_comparison

    client = _benchmark_statistics_client(*FIRST_SESSION_TRADED, total_return=stored)

    panel = get_run_benchmark_comparison(client, RUN_ID, benchmark="SPY")["metrics"]

    assert panel["strategy_total_return"] is None
    assert panel["unknown"]["strategy_total_return"] == "The run recorded no total return."
    # The other figures don't depend on it.
    assert panel["benchmark_total_return"] == 0.0474
    assert panel["up_market_capture"] is not None and "up_market_capture" not in panel["unknown"]


def test_without_recorded_session_equity_the_panel_and_the_report_are_both_unknown():
    """The panel fell back to the resampled chart in the ``summary`` artifact and scaled its
    several-day returns by 252, while the report read another series. Neither guesses now."""
    from screens.run_artifacts import get_run_benchmark_comparison

    client = _benchmark_statistics_client(
        ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05"],
        [100000.0, 110000.0, 99000.0, 108900.0], [100.0, 105.0, 99.75, 104.7375],
        session_equity=False, chart_in="summary")

    statistics = get_backtest_report(client, RUN_ID)["metric_metadata"]["benchmark_statistics"]
    result = get_run_benchmark_comparison(client, RUN_ID, benchmark="SPY")
    panel = result["metrics"]

    reason = "The run recorded no daily portfolio values, so there are no daily returns to compare."
    for name in ("alpha", "beta", "correlation", "annualized_excess_return", "tracking_error", "information_ratio"):
        assert panel[name] is None and statistics[name] is None, name
        assert panel["unknown"][name] == statistics["unknown"][name] == reason
    for name in ("up_market_capture", "down_market_capture", "var_95", "cvar_95"):
        assert panel[name] is None and panel["unknown"][name] == reason
    # The chart is still drawn from the stored points.
    assert [row["date"] for row in result["series"]] == ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05"]


def test_the_benchmark_panel_shows_no_capture_when_the_benchmark_never_fell_or_never_rose():
    from screens.run_artifacts import get_run_benchmark_comparison

    days = ["2025-06-02", "2025-06-03", "2025-06-04", "2025-06-05"]
    rising = _benchmark_statistics_client(days, [100000.0, 110000.0, 99000.0, 108900.0], [100.0, 105.0, 110.25, 121.275])
    panel = get_run_benchmark_comparison(rising, RUN_ID, benchmark="SPY")["metrics"]
    # Portfolio +10%, -10%, +10% against benchmark +5%, +5%, +10%: 0.10 / 0.20.
    assert (panel["up_market_capture"], panel["down_market_capture"]) == (50.0, None)
    assert panel["unknown"]["down_market_capture"] == (
        "The benchmark had no falling sessions in the run, so down-market capture can't be calculated.")
    assert "up_market_capture" not in panel["unknown"]

    falling = _benchmark_statistics_client(days, [100000.0, 110000.0, 99000.0, 108900.0], [100.0, 95.0, 85.5, 81.225])
    panel = get_run_benchmark_comparison(falling, RUN_ID, benchmark="SPY")["metrics"]
    # Benchmark -5%, -10%, -5%: 0.10 / -0.20.
    assert (panel["up_market_capture"], panel["down_market_capture"]) == (None, -50.0)
    assert panel["unknown"]["up_market_capture"] == (
        "The benchmark had no rising sessions in the run, so up-market capture can't be calculated.")


class _Rows:
    def __init__(self, columns, rows):
        self.column_names = columns
        self.result_rows = rows


class _Client:
    """Answers the report's ClickHouse queries from one synthetic v3 run."""

    def __init__(self, artifacts, benchmark_closes=None, total_return=TOTAL_RETURN, run=None):
        self.total_return = total_return
        self.run = run or {}
        self.artifacts = artifacts
        self.benchmark_closes = BENCHMARK_CLOSES if benchmark_closes is None else benchmark_closes
        self.benchmark_queries = []

    def query(self, sql, parameters=None):
        artifact_type = (parameters or {}).get("artifact_type") or (parameters or {}).get("atype")
        if "FROM daily_prices" in sql:
            self.benchmark_queries.append(parameters)
            rows = [(day, close) for day, close in sorted(self.benchmark_closes.items())
                    if parameters["start"] <= day <= parameters["end"]]
            return _Rows(["date", "closeadj"], rows if parameters["ticker"] == "SPY" else [])
        if "FROM strategy_runs" in sql:
            columns = ["run_id", "strategy_id", "run_timestamp", "period_start", "period_end", "ir_id",
                       "ir_schema_version", "ir_content_hash", "run_type", "trigger", "total_return",
                       "annual_return", "sharpe_ratio", "sortino_ratio", "max_drawdown", "win_rate",
                       "profit_factor", "total_orders", "total_fees", "start_equity", "end_equity",
                       "git_commit", "git_branch", "image"]
            row = {name: None for name in columns}
            row.update(run_id=RUN_ID, period_start="2025-06-02", period_end="2025-06-16",
                       total_return=self.total_return, total_orders=2, total_fees=2.0, start_equity=100000.0)
            row.update(self.run)
            return _Rows(columns, [tuple(row[name] for name in columns)])
        if "length(artifact_json)" in sql:
            return _Rows(["artifact_type", "json_bytes"], [(t, len(j)) for t, j in self.artifacts.items()])
        if "SELECT artifact_type FROM" in sql:
            return _Rows(["artifact_type"], [(t,) for t in self.artifacts])
        if "'strategy_lineage'" in sql:
            return _Rows(["artifact_json"], [])
        for name in ("summary", "backtest_results", "v3_sessions"):
            if f"artifact_type = '{name}'" in sql:
                artifact_type = name
        payload = self.artifacts.get(artifact_type)
        return _Rows(["artifact_json"], [(payload,)] if payload is not None else [])


@pytest.fixture
def client():
    return _Client({"v3_sessions": json.dumps(V3_SESSIONS)})


def test_v3_report_states_the_run_spec_costs(client):
    report = get_backtest_report(client, RUN_ID)

    assert report["costs"]["stated"] is True
    assert {k: report["costs"][k] for k in COSTS} == COSTS
    assert "costs_unstated" not in {w["code"] for w in report["validity_warnings"]}


def test_v3_report_states_the_final_accounting(client):
    evidence = get_backtest_report(client, RUN_ID)["accounting_evidence"]

    final = SESSIONS[-1]
    assert evidence["evidence_source"] == "v3_sessions"
    assert evidence["missing_evidence"] == []
    assert float(evidence["initial_cash"]) == 100000.0
    assert float(evidence["final_cash"]) == pytest.approx(final["cash"])
    assert float(evidence["final_equity"]) == pytest.approx(final["equity"])
    assert evidence["final_holdings_count"] == 2
    assert evidence["final_holdings_mark_count"] == 2
    assert float(evidence["final_equity_residual"]) == pytest.approx(0.0, abs=1e-6)
    assert (evidence["fill_count"], evidence["fills_with_fee"], evidence["order_count"]) == (2, 2, 2)
    assert evidence["fees_by_currency"] == {"USD": "2.0"}
    assert evidence["corporate_actions_by_kind"] == {"split": 1}
    # Fills and fees explain cash except the split's cash in lieu, which the bridge shows.
    assert float(evidence["cash_bridge"]["residual"]) == pytest.approx(15.66)


def test_v3_accounting_query_reads_v3_sessions(client):
    result = get_backtest_accounting(client, RUN_ID)

    assert result["artifact_refs"] == ["v3_sessions"]
    assert float(result["accounting_evidence"]["final_equity"]) == pytest.approx(SESSIONS[-1]["equity"])


def test_a_recorded_ledger_still_wins_over_v3_sessions():
    ledger = {"account_currency": "USD", "initial": {"cash": "1"}, "final": {"cash": "2", "equity": "2"}}
    client = _Client({"v3_sessions": json.dumps(V3_SESSIONS), "accounting_ledger": json.dumps(ledger)})

    evidence = get_backtest_report(client, RUN_ID)["accounting_evidence"]

    assert evidence["evidence_source"] == "accounting_ledger"
    assert evidence["final_cash"] == "2"


def test_v3_report_reads_an_uncaptured_benchmark_at_report_time_and_says_so(client):
    report = get_backtest_report(client, RUN_ID)

    benchmark = report["metric_metadata"]["benchmark"]
    assert benchmark["status"] == "available", benchmark
    assert (benchmark["ticker"], benchmark["base_session"], benchmark["end_session"]) == ("SPY", "2025-06-02", "2025-06-16")
    assert (benchmark["source"], benchmark["captured_with_run"]) == ("daily_prices.closeadj", False)
    assert benchmark["note"] == "benchmark read at report time, not captured with the run"
    assert benchmark["read_on"]
    assert report["metrics"]["benchmark_return"] == pytest.approx(104.0 / 101.0 - 1)
    assert report["metrics"]["spy_return"] == pytest.approx(104.0 / 101.0 - 1)
    assert report["metrics"]["relative_return"] == pytest.approx(TOTAL_RETURN - (104.0 / 101.0 - 1))
    codes = {w["code"]: w["message"] for w in report["validity_warnings"]}
    assert "benchmark_invalid_or_unavailable" not in codes
    assert codes["benchmark_read_at_report_time"] == (
        "The benchmark (SPY) wasn't saved with this run. Its total return uses prices read on "
        f"{benchmark['read_on']}, so it can differ from what the run saw.")


def test_v3_benchmark_is_unavailable_when_a_session_has_no_close():
    closes = {day: close for day, close in BENCHMARK_CLOSES.items() if day != "2025-06-03"}
    client = _Client({"v3_sessions": json.dumps(V3_SESSIONS)}, benchmark_closes=closes)

    report = get_backtest_report(client, RUN_ID)

    benchmark = report["metric_metadata"]["benchmark"]
    assert (benchmark["status"], benchmark["reason"]) == ("unavailable", "missing_market_observation")
    assert benchmark["missing_sessions"] == ["2025-06-03"]
    assert report["metrics"]["benchmark_return"] is None
    assert "benchmark_invalid_or_unavailable" in {w["code"] for w in report["validity_warnings"]}


def test_v3_report_uses_the_benchmark_captured_with_the_run():
    # Raw closes 200 -> 202 -> 101 after a 2-for-1 split -> 103 with a 1.00 dividend on its ex-date.
    sessions = [{**s, "session": day} for s, day in zip(SESSIONS + [SESSIONS[-1]],
                                                        ["2025-06-02", "2025-06-03", "2025-06-16", "2025-06-17"])]
    captured = {
        "symbol": "SPY", "price_basis": "raw",
        "closes": [{"session": "2025-06-02", "close": 200.0}, {"session": "2025-06-03", "close": 202.0},
                   {"session": "2025-06-16", "close": 101.0}, {"session": "2025-06-17", "close": 103.0}],
        "corporate_actions": [
            {"session": "2025-06-16", "type": "split", "split_factor": 0.5, "reference_price": 202.0},
            {"session": "2025-06-17", "type": "dividend", "distribution": 1.0, "reference_price": 101.0},
        ],
    }
    client = _Client({"v3_sessions": json.dumps({**V3_SESSIONS, "sessions": sessions, "benchmark": captured})},
                     benchmark_closes={})

    report = get_backtest_report(client, RUN_ID)

    benchmark = report["metric_metadata"]["benchmark"]
    assert (benchmark["status"], benchmark["source"], benchmark["captured_with_run"]) == (
        "available", "v3_sessions.benchmark", True)
    assert "note" not in benchmark and client.benchmark_queries == []
    expected = (202.0 / 200.0) * (101.0 / (202.0 * 0.5)) * ((103.0 + 1.0) / 101.0) - 1
    assert report["metrics"]["benchmark_return"] == pytest.approx(expected)
    assert benchmark["dividends_applied"] == 1
    assert "benchmark_read_at_report_time" not in {w["code"] for w in report["validity_warnings"]}


def test_a_captured_benchmark_missing_a_session_close_is_unavailable():
    captured = {"symbol": "SPY", "price_basis": "raw", "corporate_actions": [],
                "closes": [{"session": "2025-06-02", "close": 200.0}, {"session": "2025-06-16", "close": 210.0}]}
    client = _Client({"v3_sessions": json.dumps({**V3_SESSIONS, "benchmark": captured})})

    benchmark = get_backtest_report(client, RUN_ID)["metric_metadata"]["benchmark"]

    assert (benchmark["status"], benchmark["reason"], benchmark["missing_sessions"]) == (
        "unavailable", "missing_market_observation", ["2025-06-03"])
    # A captured series is never silently replaced by the warehouse.
    assert client.benchmark_queries == []


def _captured_run(closes, actions):
    captured = {"symbol": "SPY", "price_basis": "raw", "corporate_actions": actions,
                "closes": [{"session": day, "close": close} for day, close in closes]}
    return _Client({"v3_sessions": json.dumps({**V3_SESSIONS, "benchmark": captured})}, benchmark_closes={})


def test_an_unusable_captured_benchmark_is_served_as_no_benchmark_prices():
    """#1450: Studio reads ``reason``; it no longer prints the server's own message."""
    from screens.run_artifacts import get_run_benchmark_comparison, get_run_rolling_statistics

    client = _benchmark_statistics_client(
        ["2025-06-02", "2025-06-03", "2025-06-04"], [100000.0, 110000.0, 99000.0], [100.0, None, 99.75])

    panel = get_run_benchmark_comparison(client, RUN_ID, benchmark="SPY")
    assert (panel["reason"], panel["series"], panel["metrics"]) == ("no_benchmark_prices", [], None)
    assert get_run_rolling_statistics(client, RUN_ID)["reason"] == "no_benchmark_prices"


def test_a_captured_benchmark_action_on_a_day_without_a_session_record_is_applied():
    # SPY traded on 2025-06-13, but no strategy symbol had a bar, so there is no session record.
    # Its split and dividend that day still count.
    client = _captured_run(
        [("2025-06-02", 200.0), ("2025-06-03", 202.0), ("2025-06-13", 100.0), ("2025-06-16", 103.0)],
        [{"session": "2025-06-13", "type": "split", "split_factor": 0.5, "reference_price": 202.0},
         {"session": "2025-06-13", "type": "dividend", "distribution": 1.0, "reference_price": 202.0}],
    )

    benchmark = get_backtest_report(client, RUN_ID)["metric_metadata"]["benchmark"]

    assert benchmark["status"] == "available", benchmark
    assert (benchmark["dividends_applied"], benchmark["splits_applied"]) == (1, 1)
    expected = (202.0 / 200.0) * ((100.0 + 1.0) / (202.0 * 0.5)) * (103.0 / 100.0) - 1
    assert benchmark["benchmark_return"] == pytest.approx(expected)


def test_a_captured_benchmark_action_without_a_close_is_unavailable():
    client = _captured_run(
        [("2025-06-02", 200.0), ("2025-06-03", 202.0), ("2025-06-16", 103.0)],
        [{"session": "2025-06-13", "type": "dividend", "distribution": 1.0, "reference_price": 202.0}],
    )

    benchmark = get_backtest_report(client, RUN_ID)["metric_metadata"]["benchmark"]

    assert (benchmark["status"], benchmark["reason"], benchmark["unmatched_actions"]) == (
        "unavailable", "corporate_action_without_close", ["2025-06-13"])


def test_a_failed_report_time_read_leaves_the_benchmark_unavailable():
    class FailingClient(_Client):
        def query(self, sql, parameters=None):
            if "FROM daily_prices" in sql:
                raise RuntimeError("ClickHouse is unavailable")
            return super().query(sql, parameters)

    report = get_backtest_report(FailingClient({"v3_sessions": json.dumps(V3_SESSIONS)}), RUN_ID)

    benchmark = report["metric_metadata"]["benchmark"]
    assert (benchmark["status"], benchmark["reason"]) == ("unavailable", "benchmark_read_failed")
    assert report["costs"]["stated"] is True  # the rest of the report is still built


def test_v3_report_counts_unsized_orders_and_sessions_without_a_price():
    # ADR 0042: the runtime records orders it could not size and symbols without a price.
    records = [
        {"session": "2025-06-03", "no_price": {"holdings": [], "candidates": ["SATS"]},
         "unsized": [{"symbol": "SATS", "target_weight": 0.1, "reason": "no price"}]},
        {"session": "2025-06-16", "no_price": {"holdings": ["AAA"], "candidates": ["SATS"]}},
        {"session": "2025-06-17"},
    ]
    client = _Client({"v3_sessions": json.dumps({**V3_SESSIONS, "slot_records": records})})

    report = get_backtest_report(client, RUN_ID)

    gaps = report["data_quality"]["price_gaps"]
    assert (gaps["unsized_orders"], gaps["holding_sessions_without_price"], gaps["candidate_sessions_without_price"]) == (1, 1, 2)
    assert gaps["symbols_without_price"] == ["AAA", "SATS"]
    assert gaps["unsized"][0]["session"] == "2025-06-03"
    assert "price_gaps" in {w["code"] for w in report["validity_warnings"]}


def test_v3_report_shows_orders_lean_rejected():
    # ADR 0042 §3: a share target for a never-priced symbol is placed; LEAN's refusal is a fact.
    rejected = {"order_id": -1, "symbol": "SATS", "quantity": 10, "status": "rejected", "submitted_for": "2025-06-03",
                "events": [{"status": "rejected", "fill_quantity": 0,
                            "message": "SecurityPriceZero: SATS: The security does not have an accurate price"}]}
    sessions = {**V3_SESSIONS, "orders": [*(V3_SESSIONS.get("orders") or []), rejected]}
    client = _Client({"v3_sessions": json.dumps(sessions)})

    gaps = get_backtest_report(client, RUN_ID)["data_quality"]["price_gaps"]

    assert gaps["rejected_orders"] == 1
    assert gaps["rejected"] == [{"session": "2025-06-03", "symbol": "SATS", "quantity": 10,
                                 "message": "SecurityPriceZero: SATS: The security does not have an accurate price"}]


def test_a_v3_run_without_price_gaps_has_no_price_gap_warning(client):
    report = get_backtest_report(client, RUN_ID)

    assert report["data_quality"]["price_gaps"]["unsized_orders"] == 0
    assert "price_gaps" not in {w["code"] for w in report["validity_warnings"]}


def test_v3_report_groups_trades_by_entry_setup():
    """ADR 0040: trades group by the opening order's setup (``pos.entry_setup``)."""
    from sigmarail.features.backtest_report import v3_trades_by_setup

    def order(order_id, symbol, quantity, session, price, setup, fee=1.0):
        return {**_order(order_id, symbol, quantity, session, price, fee), "setup": setup}

    sessions = {**V3_SESSIONS, "orders": [
        order(1, "AAA", 100, "2025-06-03", 50.0, "breakout"),
        order(2, "AAA", 50, "2025-06-04", 53.0, "breakout"),       # an add
        order(3, "AAA", -150, "2025-06-05", 55.0, "breakout"),     # close: 8250 - 7650 = +600 gross
        order(4, "BBB", 3, "2025-06-03", 748.0, "pullback"),       # 38-for-1 split on 06-16
        order(5, "BBB", -113, "2025-06-17", 19.0, "pullback"),     # close: 2147 - 2244 = -97
        order(6, "CCC", 10, "2025-06-17", 10.0, None),             # recorded before setups; still open
    ]}
    result = v3_trades_by_setup(sessions)

    assert [(t["symbol"], t["setup"], t["gross_pnl"], t["fees"]) for t in result["closed_trades"]] == [
        ("AAA", "breakout", 600.0, 3.0), ("BBB", "pullback", -97.0, 2.0)]
    assert result["by_setup"] == [
        {"setup": "breakout", "closed": 1, "open": 0, "wins": 1, "losses": 0, "gross_pnl": 600.0, "fees": 3.0,
         "win_rate": 1.0},
        {"setup": "pullback", "closed": 1, "open": 0, "wins": 0, "losses": 1, "gross_pnl": -97.0, "fees": 2.0,
         "win_rate": 0.0},
        {"setup": None, "closed": 0, "open": 1, "wins": 0, "losses": 0, "gross_pnl": 0.0, "fees": 0.0,
         "win_rate": None},
    ]
    client = _Client({"v3_sessions": json.dumps(sessions)})
    assert get_backtest_report(client, RUN_ID)["trades_by_setup"]["by_setup"] == result["by_setup"]


def test_v3_report_counts_assumed_fills_and_their_pnl():
    # ADR 0028 rule 4: an entry at 100, then a protective stop at 96 the bar couldn't decide.
    def order(order_id, quantity, price, time, **extra):
        message = "SigmaRail assumed fill: unknown" if extra.get("assumed_fill") else "SigmaRail fill: ok"
        return {"order_id": order_id, "symbol": "AAA", "quantity": quantity, "status": "filled", "submitted_for": time[:10],
                "events": [{"time": time, "status": "filled", "fill_price": price, "fill_quantity": quantity,
                            "fee": 0.0, "message": message}], **extra}

    orders = [order(1, 100, 100.0, "2025-06-03T16:00:00"),
              order(2, -100, 96.0, "2025-06-03T16:00:01", order_type="protective_stop", assumed_fill=True)]
    sessions = {**V3_SESSIONS, "orders": orders}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(sessions)}), RUN_ID)

    assert report["data_quality"]["assumed_fills"] == {"assumed_fills": 1, "assumed_fill_pnl": -400.0, "symbols": ["AAA"]}


def _fill(order_id, quantity, price, time, assumed=False):
    return {"order_id": order_id, "symbol": "AAA", "quantity": quantity, "status": "filled", "submitted_for": time[:10],
            "assumed_fill": assumed, "events": [{
                "time": time, "status": "filled", "fill_price": price, "fill_quantity": quantity, "fee": 0.0,
                "message": "SigmaRail assumed fill: unknown" if assumed else "SigmaRail fill: ok"}]}


def _split(quantity_after):
    return {"session": "2025-06-10", "symbol": "AAA", "type": "split", "split_factor": 0.2,
            "reference_price": 500.0, "quantity_after": quantity_after}


def test_v3_report_follows_a_split_through_a_sale_and_a_new_purchase():
    # 2 shares at 500 are 10 at 100 after the 5-for-1. Counting the sale of 10 against 2 left -8,
    # and buying 8 again then divided by zero shares (#1697).
    orders = [_fill(1, 2, 500.0, "2025-06-03T16:00:00"),
              _fill(2, -10, 110.0, "2025-06-17T16:00:00", assumed=True),
              _fill(3, 8, 120.0, "2025-06-18T16:00:00"),
              _fill(4, -8, 115.0, "2025-06-19T16:00:00", assumed=True)]
    sessions = {**V3_SESSIONS, "orders": orders, "corporate_actions": [_split(10)]}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(sessions)}), RUN_ID)

    # (110 - 100) * 10 = +100, then (115 - 120) * 8 = -40.
    assert report["data_quality"]["assumed_fills"] == {"assumed_fills": 2, "assumed_fill_pnl": 60.0, "symbols": ["AAA"]}
    assert [t["gross_pnl"] for t in report["trades_by_setup"]["closed_trades"]] == [100.0, -40.0]


def test_v3_report_puts_a_buy_before_the_same_minutes_sale_of_its_shares():
    # The stop (order 2) was resized to 150 once the later order 3 bought 50, in the same minute.
    orders = [_fill(1, 100, 40.0, "2025-06-03T16:00:00"),
              _fill(3, 50, 46.0, "2025-06-04T16:00:00"),
              _fill(2, -150, 41.0, "2025-06-04T16:00:00", assumed=True)]
    sessions = {**V3_SESSIONS, "orders": orders}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(sessions)}), RUN_ID)

    # The average cost is (4000 + 2300) / 150 = 42, so 150 * (41 - 42).
    assert report["data_quality"]["assumed_fills"]["assumed_fill_pnl"] == -150.0
    trades = report["trades_by_setup"]
    assert [t["gross_pnl"] for t in trades["closed_trades"]] == [-150.0]
    assert [row["open"] for row in trades["by_setup"]] == [0]


@pytest.mark.parametrize("actions", [[], [_split(None)]],
                         ids=["sells more than it held", "split with no share count"])
def test_v3_report_says_the_assumed_profit_is_unknown_when_the_cost_is(actions):
    orders = [_fill(1, 2, 500.0, "2025-06-03T16:00:00"),
              _fill(2, -10, 110.0, "2025-06-17T16:00:00", assumed=True),
              _fill(3, 8, 120.0, "2025-06-18T16:00:00")]
    sessions = {**V3_SESSIONS, "orders": orders, "corporate_actions": actions}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(sessions)}), RUN_ID)

    assert report["data_quality"]["assumed_fills"] == {"assumed_fills": 1, "assumed_fill_pnl": None, "symbols": ["AAA"]}


def test_v3_report_counts_orders_whose_side_changed_apart_from_unsized():
    records = [{"session": "2025-06-03", "side_changed": [{"symbol": "AAA", "rule": "e_buy", "side": "buy", "shares": 0}]}]
    sessions = {**V3_SESSIONS, "slot_records": records}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(sessions)}), RUN_ID)

    assert report["orders_not_placed"]["orders"] == 1
    assert report["orders_not_placed"]["side_changed"][0]["session"] == "2025-06-03"
    assert report["data_quality"]["price_gaps"]["unsized_orders"] == 0


def test_v3_report_states_the_share_of_universe_rows_without_a_point_in_time_classification():
    # ADR 0047 rule 4: the capture counts them and the session record carries the totals.
    sessions = {**V3_SESSIONS, "universe_classification": {"rows": 40, "not_pit": 10}}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(sessions)}), RUN_ID)

    assert report["data_quality"]["classification"] == {
        "universe_rows": 40, "rows_not_point_in_time": 10, "share_not_point_in_time": 0.25}


def test_a_v3_run_captured_before_the_counts_has_no_classification_section(client):
    assert "classification" not in get_backtest_report(client, RUN_ID)["data_quality"]


def _alpha(session, symbol, rule, setup=None, status="matched"):
    effect = {"kind": "insight", "symbol": symbol, "direction": "up", "period_days": 5.0}
    if setup is not None:
        effect["setup"] = setup
    return {"session": session, "alpha": [{"symbol": symbol, "stopped_by": None, "rules": [
        {"id": rule, "status": status, "skipped": None, "unknown": [], "effects": [effect]}]}]}


def test_a_trade_without_a_recorded_setup_takes_the_alpha_rule_from_the_trace():
    """#452, ADR 0040 rule 1: a run that recorded no setups (shaped like run 118d6c10) reports
    each trade's entry_setup as the id of the Alpha rule whose insight opened it, and says so."""
    from sigmarail.features.backtest_report import v3_trades_by_setup

    sessions = {**V3_SESSIONS, "slot_records": [
        _alpha("2025-06-02", "AAA", "a_old"),
        _alpha("2025-06-03", "AAA", "a1"),
        _alpha("2025-06-03", "BBB", "a2", status="not_matched"),  # a rule that didn't match
        _alpha("2025-06-09", "AAA", "a_later"),                   # after the entry; not used
    ], "orders": [
        _order(1, "AAA", 100, "2025-06-03", 50.0, 1.0),
        _order(2, "AAA", -100, "2025-06-05", 55.0, 1.0),
        _order(3, "BBB", 3, "2025-06-03", 748.0, 1.0),
        _order(4, "BBB", -113, "2025-06-17", 19.0, 1.0),
    ]}
    result = v3_trades_by_setup(sessions)

    assert [(t["symbol"], t["setup"], t["entry_setup"], t["setup_source"]) for t in result["closed_trades"]] == [
        ("AAA", None, "a1", "alpha_rule"), ("BBB", None, None, "not_recorded")]
    # The existing grouping is unchanged: both trades still group under null.
    assert [(g["setup"], g["closed"]) for g in result["by_setup"]] == [(None, 2)]
    assert [(g["entry_setup"], g["closed"], g["wins"], g["setup_sources"]) for g in result["by_entry_setup"]] == [
        ("a1", 1, 1, ["alpha_rule"]), (None, 1, 0, ["not_recorded"])]
    assert set(result["setup_sources"]) == {"alpha_rule", "not_recorded"}
    assert result["setup_sources"]["alpha_rule"]["trades"] == 1
    assert "ADR 0040" in result["setup_sources"]["alpha_rule"]["meaning"]


def test_a_recorded_setup_wins_over_the_trace():
    from sigmarail.features.backtest_report import v3_trades_by_setup

    sessions = {**V3_SESSIONS, "slot_records": [
        _alpha("2025-06-03", "AAA", "a1"), _alpha("2025-06-03", "BBB", "a2", setup="pullback")],
        "orders": [
            {**_order(1, "AAA", 100, "2025-06-03", 50.0, 1.0), "setup": "breakout"},
            _order(2, "BBB", 3, "2025-06-03", 748.0, 1.0),
        ]}
    result = v3_trades_by_setup(sessions)

    assert {g["entry_setup"]: (g["open"], g["setup_sources"]) for g in result["by_entry_setup"]} == {
        "breakout": (1, ["order"]), "pullback": (1, ["insight"])}


def test_every_warning_says_what_it_means_and_what_to_change():
    """#452: each warning carries a meaning and the author rule or setting to change; the
    existing warnings list is unchanged."""
    from sigmarail.features.backtest_report import WARNING_GUIDE

    unstated = {**V3_SESSIONS, "run_spec": {**V3_SESSIONS["run_spec"], "costs": None},
                "slot_records": [{"session": "2025-06-03", "unsized": [{"symbol": "AAA"}]}]}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(unstated)}, benchmark_closes={}), RUN_ID)

    details = report["warning_details"]
    assert [d["message"] for d in details] == report["warnings"]
    assert len(details) >= 5
    for detail in details:
        assert detail["meaning"] and detail["change"], detail["code"]
        assert "default" not in detail["change"].lower()
    for meaning, change in WARNING_GUIDE.values():
        assert meaning and change and "default" not in change.lower()


def test_every_rate_in_the_report_has_a_definition(client):
    report = get_backtest_report(client, RUN_ID)

    rates = {f"metrics.{k}" for k in report["metrics"] if k.endswith(("_rate", "_return")) or k == "max_drawdown"}
    assert rates <= set(report["rate_definitions"])
    assert "trades_by_setup.by_setup[].win_rate" in report["rate_definitions"]
    # The two win rates are told apart: one by closing fill, one by closed trade.
    assert "closing fill" in report["rate_definitions"]["metrics.win_rate"]
    assert "closed trade" in report["rate_definitions"]["metrics.closed_record_win_rate"]
    # #577: definitions are in plain words, with no field names (snake_case or camelCase).
    for key, text in report["rate_definitions"].items():
        assert not re.search(r"\b[a-z]+_[a-z_]+\b|\b[a-z]+[A-Z]\w*", text), (key, text)


def test_validity_actions_match_the_warning_details_and_name_v3_cost_settings():
    """#540: each validity warning's action is its warning_details change, and the cost action
    names the version 3 cost settings rather than the old per-share commission keys."""
    unstated = {**V3_SESSIONS, "run_spec": {**V3_SESSIONS["run_spec"], "costs": None}}
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(unstated)}, benchmark_closes={}), RUN_ID)

    changes = {d["code"]: d["change"] for d in report["warning_details"]}
    assert len(report["validity_warnings"]) >= 3
    for warning in report["validity_warnings"]:
        assert warning["action"] == changes[warning["code"]]
    costs = next(w["action"] for w in report["validity_warnings"] if w["code"] == "costs_unstated")
    assert "commission_per_share" not in costs and "commission_minimum" not in costs
    assert all(name in costs for name in ("slippage_bps", "commission", "fees", "max_fill_quantity"))


def test_win_rate_metadata_says_lean_subtracts_twice_the_closing_fee(client):
    basis = get_backtest_report(client, RUN_ID)["metric_metadata"]["win_rate"]["pnl_basis"]
    assert "twice" in basis and "closing fill" in basis and "fees separate" not in basis


# #859: a held dividend. AAA: buy 100 at 50.025 (fee 1), a 0.50 dividend on the 100 held,
# sell 40 at 52.0 (fee 1). BBB pays a dividend while not held, which pays nothing.
DIV_CASH_BUY = 100000.0 - 100 * 50.025 - 1.0
DIV_CASH_PAID = DIV_CASH_BUY + 100 * 0.5
DIV_CASH_END = DIV_CASH_PAID + 40 * 52.0 - 1.0
DIVIDEND_SESSIONS = {
    **V3_SESSIONS,
    "sessions": [
        {"session": "2025-06-02", "cash": 100000.0, "equity": 100000.0, "total_fees": 0.0,
         "positions": {"AAA": _position(0, 49.0), "BBB": _position(0, 740.0)}, "orders": []},
        {"session": "2025-06-03", "cash": DIV_CASH_BUY, "equity": DIV_CASH_BUY + 100 * 51.0, "total_fees": 1.0,
         "positions": {"AAA": _position(100, 51.0), "BBB": _position(0, 740.0)}, "orders": []},
        {"session": "2025-06-10", "cash": DIV_CASH_PAID, "equity": DIV_CASH_PAID + 100 * 51.5, "total_fees": 1.0,
         "positions": {"AAA": _position(100, 51.5), "BBB": _position(0, 745.0)}, "orders": []},
        {"session": "2025-06-16", "cash": DIV_CASH_END, "equity": DIV_CASH_END + 60 * 52.5, "total_fees": 2.0,
         "positions": {"AAA": _position(60, 52.5), "BBB": _position(0, 750.0)}, "orders": []},
    ],
    "corporate_actions": [
        {"session": "2025-06-10", "symbol": "AAA", "type": "dividend", "distribution": 0.5,
         "reference_price": 51.0, "quantity_after": 100, "cash_after": DIV_CASH_PAID},
        {"session": "2025-06-10", "symbol": "BBB", "type": "dividend", "distribution": 2.0,
         "reference_price": 740.0, "quantity_after": 0, "cash_after": DIV_CASH_PAID},
    ],
    "orders": [
        _order(1, "AAA", 100, "2025-06-03", 50.025, 1.0),
        _order(2, "AAA", -40, "2025-06-12", 52.0, 1.0),
    ],
}


def test_v3_cash_bridge_credits_dividends_on_held_positions():
    client = _Client({"v3_sessions": json.dumps(DIVIDEND_SESSIONS)})

    report = get_backtest_report(client, RUN_ID)

    bridge = report["accounting_evidence"]["cash_bridge"]
    assert float(bridge["dividends"]) == pytest.approx(50.0)
    assert float(bridge["residual"]) == pytest.approx(0.0, abs=1e-6)
    assert report["accounting_evidence"]["missing_evidence"] == []


def test_v3_accounting_reconciliation_reads_the_session_record():
    client = _Client({"v3_sessions": json.dumps(DIVIDEND_SESSIONS)})

    report = get_backtest_report(client, RUN_ID)

    reconciliation = report["accounting_reconciliation"]
    assert reconciliation["missing_artifacts"] == []
    assert reconciliation["unresolved_reasons"] == []
    assert reconciliation["status"] == "reconciled"
    assert float(reconciliation["adjustments"]) == pytest.approx(50.0)
    assert float(reconciliation["cash_residual"]) == pytest.approx(0.0, abs=1e-6)
    assert float(reconciliation["equity_residual"]) == pytest.approx(0.0, abs=1e-6)
    assert float(reconciliation["pnl_residual"]) == pytest.approx(0.0, abs=1e-6)
    assert "accounting_unreconciled" not in {w["code"] for w in report["validity_warnings"]}


def test_a_held_split_without_cash_in_lieu_balances_but_is_named_unsupported():
    # BBB: 3 shares become 6 in a 2-for-1 split; no cash moves.
    cash = 100000.0 - 3 * 748.374 - 1.0
    record = {
        **V3_SESSIONS,
        "sessions": [
            {"session": "2025-06-03", "cash": cash, "equity": cash + 3 * 750.0, "total_fees": 1.0,
             "positions": {"BBB": _position(3, 750.0)}, "orders": []},
            {"session": "2025-06-16", "cash": cash, "equity": cash + 6 * 380.0, "total_fees": 1.0,
             "positions": {"BBB": _position(6, 380.0)}, "orders": []},
        ],
        "corporate_actions": [
            {"session": "2025-06-16", "symbol": "BBB", "type": "split", "split_factor": 0.5,
             "reference_price": 760.0, "quantity_after": 6, "cash_after": cash},
            {"session": "2025-06-16", "symbol": "CCC", "type": "split", "split_factor": 0.25,
             "reference_price": 100.0, "quantity_after": 0, "cash_after": cash},
        ],
        "orders": [_order(2, "BBB", 3, "2025-06-03", 748.374, 1.0)],
    }

    report = get_backtest_report(_Client({"v3_sessions": json.dumps(record)}), RUN_ID)

    reconciliation = report["accounting_reconciliation"]
    assert reconciliation["status"] == "unreconciled"
    # Only the held split is evidence; C-ACCOUNTING-V1 names it rather than reconciling around it.
    assert [r["code"] for r in reconciliation["unresolved_reasons"]] == ["unsupported_corporate_actions_entry"]
    assert reconciliation["unresolved_reasons"][0]["source_entry"] == "accountingEvidence.corporate_actions[0]"
    assert float(report["accounting_evidence"]["cash_bridge"]["residual"]) == pytest.approx(0.0, abs=1e-6)
    assert "accounting_unreconciled" not in {w["code"] for w in report["validity_warnings"]}


def test_a_v3_cash_residual_still_flags_the_run(client):
    # The split's 15.66 cash in lieu is not in the record's terms, so the bridge doesn't balance.
    report = get_backtest_report(client, RUN_ID)

    assert "accounting_unreconciled" in {w["code"] for w in report["validity_warnings"]}


# #860: the report reads the session record without walking it when redaction would change
# nothing, and its output is the same as with the full walk, inline or as an index.
@pytest.mark.parametrize("inline_bytes", [None, 100])
@pytest.mark.parametrize("record", [
    DIVIDEND_SESSIONS,
    {**DIVIDEND_SESSIONS, "run_spec": {**DIVIDEND_SESSIONS["run_spec"], "data_snapshot": "ch:8123/db;capture=sha256:ab"},
     "slot_records": [{"session": "2025-06-03", "token": "abc", "note": "DB_PASSWORD=x",
                       "alpha": [{"symbol": "KEY", "rules": [{"id": "r1", "status": "matched",
                                                               "effects": [{"kind": "insight", "setup": "a=1"}]}]}]}]},
], ids=["plain", "redacted"])
def test_v3_report_output_is_unchanged_by_the_faster_read(monkeypatch, record, inline_bytes):
    from sigmarail.features import backtest_report, session_record
    from sigmarail.features.artifact_redaction import sanitize_artifact

    if inline_bytes is not None:
        monkeypatch.setattr(backtest_report, "REPORT_INLINE_SESSION_BYTES", inline_bytes)
    client = _Client({"v3_sessions": json.dumps(record, separators=(",", ":"))})

    faster = get_backtest_report(client, RUN_ID)
    monkeypatch.setattr(session_record, "sanitize_json_text", lambda text: sanitize_artifact(json.loads(text)))
    walked = get_backtest_report(client, RUN_ID)

    assert faster == walked
    assert ("inline" in faster["v3_sessions"]) is (inline_bytes is not None)


# #862: each validity warning says in plain words what it means for trusting the numbers, and
# accounting_unreconciled tells missing evidence apart from numbers that don't add up.
def _warning(report, code):
    return next((w for w in report["validity_warnings"] if w["code"] == code), None)


def test_quality_and_snapshot_warnings_use_plain_words(client):
    report = get_backtest_report(client, RUN_ID)

    assert _warning(report, "quality_unverified")["message"] == (
        "The data behind this run hasn't been certified yet, which is true of every run today. "
        "Treat its results as provisional.")
    meaning = next(d["meaning"] for d in report["warning_details"] if d["code"] == "quality_unverified")
    assert meaning == (
        "No data has been certified yet, so every run carries this warning. It is about the data, "
        "not about this run in particular or Risk's sign-off.")
    assert _warning(report, "historical_snapshot_incomplete")["message"] == (
        "This run can't be re-run exactly: some of the data versions it used weren't saved with "
        "it. Its results are as computed; a later re-run may differ if the data has changed.")


@pytest.mark.parametrize("run, code, message", [
    ({"git_commit": "local"}, "commit_not_recorded",
     "The code version this run used wasn't recorded, so the run can't be tied to an exact build."),
    ({"git_commit": "abc123", "total_orders": 0}, "no_orders",
     "This run placed no orders, so it has no trades to judge."),
])
def test_the_run_row_warnings_are_plain_sentences(run, code, message):
    """#1562: neither names a column, a setting or a service."""
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(V3_SESSIONS)}, run=run), RUN_ID)

    row_codes = {"commit_not_recorded", "no_orders"}
    assert {d["code"]: d["message"] for d in report["warning_details"] if d["code"] in row_codes} == {code: message}
    assert report["warnings"].count(message) == 1


def test_accounting_that_does_not_add_up_names_the_cash_and_position_differences(client):
    # The split's 15.66 cash in lieu is not in the record's terms; positions balance.
    warning = _warning(get_backtest_report(client, RUN_ID), "accounting_unreconciled")

    assert warning["message"] == (
        "The run's cash and positions don't add up: they differ by $15.66 (cash) and $0.00 "
        "(positions). Treat this run's returns as suspect.")
    assert float(warning["cash_residual"]) == pytest.approx(15.66)
    assert float(warning["equity_residual"]) == pytest.approx(0.0, abs=1e-6)


def test_accounting_that_cannot_be_checked_names_what_is_missing():
    record = {**DIVIDEND_SESSIONS, "orders": [_order(1, "AAA", 100, "2025-06-03", 50.025, None),
                                              _order(2, "AAA", -40, "2025-06-12", 52.0, 1.0)]}

    warning = _warning(get_backtest_report(_Client({"v3_sessions": json.dumps(record)}), RUN_ID),
                       "accounting_unreconciled")

    assert warning["message"] == (
        "The run's cash and positions couldn't be checked against its trades: the run's record "
        "is missing the fee on one or more fills. The returns come from the account value the "
        "backtest engine recorded and are unaffected.")
    assert "cash_residual" not in warning


# #1564: $25 of the final cash is unexplained, and no split or dividend is recorded. Positions balance.
_NO_ACTIONS_END = DIV_CASH_BUY + 40 * 52.0 - 1.0 + 25.0
UNBALANCED_WITHOUT_ACTIONS = {
    **DIVIDEND_SESSIONS,
    "sessions": [
        *DIVIDEND_SESSIONS["sessions"][:2],
        {"session": "2025-06-16", "cash": _NO_ACTIONS_END, "equity": _NO_ACTIONS_END + 60 * 52.5,
         "total_fees": 2.0, "positions": {"AAA": _position(60, 52.5)}, "orders": []},
    ],
    "corporate_actions": [],
}


def test_a_run_that_met_no_splits_or_dividends_reports_an_imbalance_with_its_amounts():
    report = get_backtest_report(_Client({"v3_sessions": json.dumps(UNBALANCED_WITHOUT_ACTIONS)}), RUN_ID)

    assert report["accounting_evidence"]["missing_evidence"] == []
    assert _warning(report, "accounting_unreconciled")["message"] == (
        "The run's cash and positions don't add up: they differ by $25.00 (cash) and $0.00 "
        "(positions). Treat this run's returns as suspect.")


def test_a_run_whose_record_has_no_list_of_splits_and_dividends_could_not_be_checked():
    record = {k: v for k, v in UNBALANCED_WITHOUT_ACTIONS.items() if k != "corporate_actions"}

    report = get_backtest_report(_Client({"v3_sessions": json.dumps(record)}), RUN_ID)

    assert report["accounting_evidence"]["missing_evidence"] == ["evidence that corporate-action slices were observed"]
    assert _warning(report, "accounting_unreconciled")["message"] == (
        "The run's cash and positions couldn't be checked against its trades: the run's record is missing "
        "a record of whether splits or dividends occurred. The returns come from the account value the "
        "backtest engine recorded and are unaffected.")


@pytest.mark.parametrize("seen, missing", [(0, ["evidence that corporate-action slices were observed"]), (1, [])])
def test_a_run_that_is_not_version_3_still_needs_an_observed_corporate_action_slice(seen, missing):
    ledger = {"account_currency": "USD", "initial": {"cash": "100"}, "final": {"cash": "100", "equity": "100"},
              "daily_snapshots": [{"cash": "100"}], "orders": [{"id": "1"}], "corporate_actions": [],
              "corporate_action_slices_seen": seen}

    report = get_backtest_report(_Client({"accounting_ledger": json.dumps(ledger)}), RUN_ID)

    assert report["accounting_evidence"]["missing_evidence"] == missing


def _last_session(**fields):
    return {"sessions": [*DIVIDEND_SESSIONS["sessions"][:-1], {**DIVIDEND_SESSIONS["sessions"][-1], **fields}]}


def _order_event(order_id, quantity):
    return {"orderId": order_id, "symbolValue": "AAA", "quantity": quantity}


# Order 16 is told the same way twice; 12 and 15 are not.
CONFLICTING_EVENTS = [_order_event(12, 1), _order_event(12, 2), _order_event(15, 1), _order_event(15, 2),
                      _order_event(16, 1), _order_event(16, 1)]


@pytest.mark.parametrize("changes, order_events, entries, parts", [
    ({"run_spec": {**V3_SESSIONS["run_spec"], "cash": None}}, None, ["initial cash balance"], "its starting cash"),
    (_last_session(cash=None), None, ["final cash balance"], "its final cash"),
    ({"sessions": []}, None, ["final cash balance", "daily cash and position-mark snapshots"],
     "its final cash; its daily cash and position values"),
    ({"orders": []}, None, ["complete submitted-order records"], "its order records"),
    ({"orders": []}, CONFLICTING_EVENTS, ["consistent submitted-order identity for order IDs 12,15"],
     "matching details for these orders: 12, 15"),
    (_last_session(positions={"AAA": {**_position(60, 52.5), "close": None}}), None,
     ["terminal mark for one or more open holdings"], "the final price of one or more open positions"),
    ({"corporate_actions": None}, None, ["evidence that corporate-action slices were observed"],
     "a record of whether splits or dividends occurred"),
    (_last_session(cash="unreadable"), None, [], "a fee or price on one or more fills"),
    (_last_session(positions={"AAA": {**_position(60, 52.5), "value": None}}, cash=0.0), None, [],
     "the final value of one or more open positions"),
], ids=["start-cash", "final-cash", "sessions", "orders", "order-details", "final-price", "actions", "bridge", "final-value"])
def test_missing_accounting_evidence_is_named_in_plain_words(changes, order_events, entries, parts):
    """#1562: the sentence uses plain words; missing_evidence keeps its entries."""
    artifacts = {"v3_sessions": json.dumps({**DIVIDEND_SESSIONS, **changes})}
    if order_events is not None:
        artifacts["order_events"] = json.dumps(order_events)

    report = get_backtest_report(_Client(artifacts), RUN_ID)

    assert report["accounting_evidence"]["missing_evidence"] == entries
    assert _warning(report, "accounting_unreconciled")["message"] == (
        f"The run's cash and positions couldn't be checked against its trades: the run's record is missing {parts}. "
        "The returns come from the account value the backtest engine recorded and are unaffected.")


def test_a_run_with_no_accounting_evidence_says_so():
    from sigmarail.features.accounting import reconcile_accounting
    from sigmarail.features.backtest_report import _validity_warnings

    warnings = _validity_warnings({}, [], {"status": "available"}, reconcile_accounting(None),
                                  {"exact_reproduction_available": True})

    message = next(w["message"] for w in warnings if w["code"] == "accounting_unreconciled")
    assert message.startswith("The run's cash and positions couldn't be checked against its trades: "
                              "the run recorded none of start_cash, end_cash,")
