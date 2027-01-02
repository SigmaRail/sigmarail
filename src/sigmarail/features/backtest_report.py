"""Agent-oriented backtest run digests (strategy_runs + artifacts)."""

from __future__ import annotations

from .accounting import reconcile_accounting
from ..artifact_codec import ArtifactCodecError, loads as load_artifact
from sigmarail_lab.v3.limits import RUN_FACTS_PAGE, SESSION_RECORD_MAX_JSON_BYTES, SESSION_RECORD_MAX_STORED_BYTES
from .benchmark_statistics import (
    DEFINITIONS as BENCHMARK_STATISTIC_DEFINITIONS, reason_text, run_benchmark_statistics, session_equity,
)
from .artifact_redaction import safe_artifact_output, sanitize_artifact
from .report_cache import cached
from .session_record import AnyRecord, alpha_insight_rules, read_session_record

import json
import hashlib
import time
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation
from typing import Any


def benchmark_metrics(
    artifact: Any,
    period_start: Any = None,
    period_end: Any = None,
    portfolio_return: Any = None,
) -> dict[str, Any]:
    """Validate benchmark evidence against the actual LEAN session dates.

    The sidecar is generated from ``daily_metrics.closeadj`` and merged into the
    immutable ``backtest_results`` artifact by the run recorder. Relative return
    is arithmetic excess return over the same run interval, and is only emitted
    when the adjusted series and LEAN benchmark chart both align to the portfolio
    equity chart.
    """
    import math
    from datetime import date, datetime, timezone

    result = {"status": "unavailable", "reason": "missing_series", "ticker": None,
              "price_basis": None, "source": None, "observation_count": 0,
              "relative_return": None, "benchmark_return": None}

    def chart_points(chart_name: str, series_name: str) -> list[tuple[date, float]]:
        try:
            raw = artifact["charts"][chart_name]["series"][series_name]["values"]
        except (KeyError, TypeError):
            return []
        points: list[tuple[date, float]] = []
        for row in raw if isinstance(raw, list) else []:
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                continue
            try:
                day = datetime.fromtimestamp(float(row[0]), tz=timezone.utc).date()
                value = float(row[1])
            except (TypeError, ValueError, OverflowError, OSError):
                continue
            if math.isfinite(value):
                points.append((day, value))
        return points

    try:
        series = artifact.get("benchmarkSeries")
        if not isinstance(series, dict):
            old_chart = chart_points("Benchmark", "Benchmark")
            if old_chart and all(value <= 0 for _, value in old_chart):
                result["reason"] = "invalid_price"
            return result
        ticker = series.get("ticker")
        basis = series.get("price_basis")
        source = series.get("source")
        observations = series.get("observations")
        result.update(ticker=ticker if isinstance(ticker, str) else None,
                      price_basis=basis if isinstance(basis, str) else None,
                      source=source if isinstance(source, str) else None)
        if not isinstance(ticker, str) or not ticker.strip():
            result["reason"] = "invalid_series"
            return result
        # Cash is an explicit constant benchmark, not a missing market-data
        # series. Its zero return is valid only when LEAN emitted aligned
        # portfolio and benchmark chart sessions.
        if ticker.upper() == "CASH":
            if basis != "cash_zero_return" or source != "constant_cash":
                result["reason"] = "invalid_price_basis"
                return result
            portfolio_points = chart_points("Strategy Equity", "Return")
            benchmark_points = chart_points("Benchmark", "Benchmark")
            start = date.fromisoformat(str(period_start)[:10]) if period_start else None
            end = date.fromisoformat(str(period_end)[:10]) if period_end else None
            if start is None or end is None or end < start:
                result["reason"] = "missing_period"
                return result
            expected_days = {day for day, _ in portfolio_points if start <= day <= end}
            chart_days = {day for day, _ in benchmark_points if start <= day <= end}
            if not expected_days or chart_days != expected_days:
                result["reason"] = "unaligned_or_duplicate_dates"
                return result
            try:
                strategy_return = float(portfolio_return)
                if not math.isfinite(strategy_return):
                    strategy_return = None
            except (TypeError, ValueError, OverflowError):
                strategy_return = None
            result.update(status="available", reason=None, observation_count=len(expected_days),
                          benchmark_return=0.0,
                          relative_return=strategy_return)
            return result
        if basis != "adjusted_total_return" or source != "daily_metrics.closeadj":
            result["reason"] = "invalid_price_basis"
            return result
        if not isinstance(observations, list) or len(observations) < 2:
            result["reason"] = "short_series"
            return result
        parsed = []
        for item in observations:
            if not isinstance(item, dict):
                result["reason"] = "invalid_observation"
                return result
            day = date.fromisoformat(str(item["date"])[:10])
            close = float(item["close"])
            if not math.isfinite(close) or close <= 0:
                result["reason"] = "invalid_price"
                return result
            parsed.append((day, close))
        if any(a[0] >= b[0] for a, b in zip(parsed, parsed[1:])):
            result["reason"] = "unaligned_or_duplicate_dates"
            return result
        if not period_start or not period_end:
            result["reason"] = "missing_period"
            return result
        start = date.fromisoformat(str(period_start)[:10])
        end = date.fromisoformat(str(period_end)[:10])
        if end < start:
            result["reason"] = "invalid_period"
            return result
        market_sessions = series.get("market_session_dates")
        if not isinstance(market_sessions, list) or not market_sessions:
            result["reason"] = "missing_market_observations"
            return result
        try:
            parsed_sessions = [date.fromisoformat(str(day)[:10]) for day in market_sessions]
        except (TypeError, ValueError):
            result["reason"] = "invalid_market_observations"
            return result
        if len(set(parsed_sessions)) != len(parsed_sessions):
            result["reason"] = "invalid_market_observations"
            return result
        source_days = {day for day, _ in parsed}
        in_period_sessions = {day for day in parsed_sessions if start <= day <= end}
        if not in_period_sessions:
            result["reason"] = "missing_market_observations"
            return result
        if not in_period_sessions.issubset(source_days):
            result["reason"] = "missing_market_observation"
            return result
        in_period = [(day, close) for day, close in parsed if start <= day <= end]
        if len(in_period) < 2:
            result["reason"] = "short_series"
            return result
        portfolio_points = chart_points("Strategy Equity", "Return")
        benchmark_points = chart_points("Benchmark", "Benchmark")
        expected_days = {day for day, _ in portfolio_points if start <= day <= end}
        actual_days = {day for day, _ in in_period}
        if not expected_days or actual_days != expected_days:
            result["reason"] = "stale_series" if expected_days and max(actual_days) < max(expected_days) else "short_series"
            return result
        chart_days = {day for day, _ in benchmark_points if start <= day <= end}
        if chart_days != expected_days:
            result["reason"] = "stale_series" if expected_days and chart_days < expected_days else "short_series"
            return result
        prices_by_day = dict(in_period)
        if any(
            not math.isclose(chart_price, prices_by_day[day], rel_tol=1e-9, abs_tol=1e-8)
            for day, chart_price in benchmark_points
            if start <= day <= end and day in prices_by_day
        ):
            result["reason"] = "benchmark_chart_mismatch"
            return result
        if any(value <= 0 for day, value in benchmark_points if day in expected_days):
            result["reason"] = "invalid_price"
            return result
        benchmark_return = in_period[-1][1] / in_period[0][1] - 1.0
        try:
            strategy_return = float(portfolio_return)
            if not math.isfinite(strategy_return):
                strategy_return = None
        except (TypeError, ValueError, OverflowError):
            strategy_return = None
        result.update(status="available", reason=None, observation_count=len(in_period),
                      benchmark_return=benchmark_return,
                      relative_return=(strategy_return - benchmark_return
                                       if strategy_return is not None else None))
        return result
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        result["reason"] = "invalid_series"
        return result

#: Label for a benchmark the report reads from the warehouse instead of the run's own evidence.
BENCHMARK_READ_AT_REPORT_TIME = "benchmark read at report time, not captured with the run"


def v3_benchmark_metrics(
    client: Any, v3_sessions: Any, portfolio_return: Any = None, *, read_on: Any = None,
) -> dict[str, Any]:
    """Benchmark evidence for a version 3 run; see ``_v3_benchmark``."""
    return _v3_benchmark(client, v3_sessions, portfolio_return, read_on=read_on)[0]


def account_exposure(equity: Any, cash: Any) -> float | None:
    """The share of equity in positions after a session's close; None without cash or an equity above 0.

    The one calculation behind the run facts view and the portfolio exposure panel. Not capped:
    borrowed cash puts it above 1.
    """
    if isinstance(equity, (int, float)) and isinstance(cash, (int, float)) and equity > 0:
        return (equity - cash) / equity
    return None


def _session_accounts(v3_sessions: Any) -> list[dict[str, Any]]:
    """Each recorded session's account at the close: its equity, cash and number of positions, as
    recorded. A value the session doesn't carry is None."""
    sessions = v3_sessions.get("sessions") if isinstance(v3_sessions, dict) else None
    accounts = []
    for session in sessions if isinstance(sessions, list) else []:
        if not isinstance(session, dict) or not isinstance(session.get("session"), str):
            continue
        positions = session.get("positions")
        accounts.append({
            "session": session["session"][:10], "equity": session.get("equity"), "cash": session.get("cash"),
            "positions": len(positions) if isinstance(positions, dict) else None,
        })
    return accounts


def _v3_run_daily(client: Any, run_id: str) -> dict[str, Any]:
    """What one read of a run's ``v3_sessions`` gives the readers that chart it by session.

    ``record`` is what it says of the whole run: every session it names, the starting equity (the
    run spec's cash), the failure it ended with, the run spec and the risk switch by session, for
    the sessions that recorded it. None without a session record.
    """
    def read(kept: AnyRecord | None) -> dict[str, Any]:
        v3_sessions = kept.part(("sessions",)) if kept is not None else None
        record = None
        if isinstance(v3_sessions, dict):
            run_spec = v3_sessions.get("run_spec") if isinstance(v3_sessions.get("run_spec"), dict) else {}
            record = {"sessions": kept.days(), "starting_equity": run_spec.get("cash"),
                      "failure": v3_sessions.get("failure"), "run_spec": run_spec, "regimes": kept.regimes()}
        return {"benchmark": _v3_captured_benchmark(client, v3_sessions), "equity": session_equity(v3_sessions),
                "accounts": _session_accounts(v3_sessions), "record": record}

    return read_session_record(client, run_id, read)


def v3_run_daily(client: Any, run_id: str) -> dict[str, Any]:
    """``_v3_run_daily``, built once per run and kept until its inputs change (#882)."""
    return cached("v3_run_daily", client, run_id, _v3_run_daily, lambda value: True)


def v3_captured_benchmark(client: Any, run_id: str) -> dict[str, Any] | None:
    """A version 3 run's captured benchmark; see ``_v3_captured_benchmark``."""
    return v3_run_daily(client, run_id)["benchmark"]


def v3_session_equity(client: Any, run_id: str) -> dict[str, float]:
    """The equity a run recorded at each session, by ISO date; empty when it recorded none."""
    return v3_run_daily(client, run_id)["equity"]


def v3_session_accounts(client: Any, run_id: str) -> list[dict[str, Any]]:
    """Each recorded session's account at the close; see ``_session_accounts``."""
    return v3_run_daily(client, run_id)["accounts"]


def _v3_captured_benchmark(client: Any, v3_sessions: Any) -> dict[str, Any] | None:
    """A version 3 run's captured benchmark, for readers that chart it beside the equity curve.

    ``None`` when the run has no captured benchmark (no ``v3_sessions``, or one recorded before
    the capture). Otherwise ``metrics`` is exactly what the run report shows
    (``v3_benchmark_metrics``) and ``index`` is the same chained total return per captured close
    (``value``, 1.0 on the run's first session) with that session's raw ``close``; it is empty
    when the metrics are unavailable.
    """
    if not isinstance(v3_sessions, dict) or not isinstance(v3_sessions.get("benchmark"), dict):
        return None
    metrics, index = _v3_benchmark(client, v3_sessions)
    closes = {str(row.get("session"))[:10]: row.get("close")
              for row in v3_sessions["benchmark"].get("closes") or [] if isinstance(row, dict)}
    return {"ticker": metrics.get("ticker"), "metrics": metrics,
            "index": [{"date": day.isoformat(), "close": closes.get(day.isoformat()), "value": value}
                      for day, value in index]}


def _v3_benchmark(
    client: Any, v3_sessions: Any, portfolio_return: Any = None, *, read_on: Any = None,
) -> tuple[dict[str, Any], list[tuple[Any, float]]]:
    """Benchmark evidence for a version 3 run, for the run spec's benchmark ticker.

    The interval is the run's own sessions (``v3_sessions``), from the first run session's close
    to the last run session's close. The portfolio's total return starts from the starting cash.
    The two cover the same interval when the run decides before the open, because the first
    session then has no completed prior session to decide on and isn't traded. A run that decides
    at the close (ADR 0096) can fill at its first session's close: equity there is the starting
    cash less those fills' costs (#1546), which the total return counts and this interval doesn't.

    Runs capture the benchmark's raw closes and the splits and dividends LEAN applied in
    ``v3_sessions.benchmark`` (ADR 0014); the total return chains
    ``(close + dividend) / (previous close * split factor)`` over those sessions. Runs recorded
    before that capture fall back to ``daily_prices.closeadj`` read when the report is built,
    labelled as such with the read date, because the warehouse can be restated later. LEAN's own
    Benchmark chart is not used: it is empty on the ClickHouse image.
    """
    import math
    from datetime import date, datetime, timezone

    result: dict[str, Any] = {
        "status": "unavailable", "reason": "missing_series", "ticker": None,
        "price_basis": "total_return", "source": None, "captured_with_run": None,
        "observation_count": 0, "base_session": None, "end_session": None,
        "relative_return": None, "benchmark_return": None,
    }
    run_spec = v3_sessions.get("run_spec") if isinstance(v3_sessions, dict) else None
    ticker = run_spec.get("benchmark") if isinstance(run_spec, dict) else None
    if not isinstance(ticker, str) or not ticker.strip():
        result["reason"] = "invalid_series"
        return result, []
    ticker = ticker.strip()
    result["ticker"] = ticker
    try:
        sessions = sorted({date.fromisoformat(str(s["session"])[:10])
                           for s in v3_sessions.get("sessions") or [] if isinstance(s, dict)})
    except (KeyError, TypeError, ValueError):
        result["reason"] = "invalid_market_observations"
        return result, []
    if len(sessions) < 2:
        result["reason"] = "short_series"
        return result, []

    def finish(growth: float) -> dict[str, Any]:
        benchmark_return = growth - 1.0
        try:
            strategy_return = float(portfolio_return)
            if not math.isfinite(strategy_return):
                strategy_return = None
        except (TypeError, ValueError, OverflowError):
            strategy_return = None
        result.update(status="available", reason=None, observation_count=len(sessions),
                      base_session=sessions[0].isoformat(), end_session=sessions[-1].isoformat(),
                      benchmark_return=benchmark_return,
                      relative_return=(strategy_return - benchmark_return
                                       if strategy_return is not None else None))
        return result

    def check(closes: dict[date, float]) -> str | None:
        missing = [day for day in sessions if day not in closes]
        if missing:
            result["missing_sessions"] = [day.isoformat() for day in missing]
            return "missing_market_observation"
        if any(not math.isfinite(closes[day]) or closes[day] <= 0 for day in sessions):
            return "invalid_price"
        return None

    captured = v3_sessions.get("benchmark")
    if isinstance(captured, dict):
        result.update(source="v3_sessions.benchmark", captured_with_run=True)
        if captured.get("symbol") != ticker or captured.get("price_basis") != "raw":
            result["reason"] = "invalid_series"
            return result, []
        try:
            closes = {date.fromisoformat(str(row["session"])[:10]): float(row["close"])
                      for row in captured.get("closes") or []}
            dividends: dict[date, float] = {}
            split_factors: dict[date, float] = {}
            for action in captured.get("corporate_actions") or []:
                day = date.fromisoformat(str(action["session"])[:10])
                if action.get("type") == "dividend":
                    dividends[day] = dividends.get(day, 0.0) + float(action["distribution"])
                elif action.get("type") == "split":
                    split_factors[day] = split_factors.get(day, 1.0) * float(action["split_factor"])
        except (KeyError, TypeError, ValueError):
            result["reason"] = "invalid_observation"
            return result, []
        reason = check(closes)
        if reason is None and any(not math.isfinite(f) or f <= 0 for f in split_factors.values()):
            reason = "invalid_observation"
        if reason:
            result["reason"] = reason
            return result, []
        # Chain over every captured benchmark close in the interval, not only run sessions: a
        # session record needs a bar for a strategy symbol, the benchmark close does not.
        days = sorted(day for day in closes if sessions[0] <= day <= sessions[-1])
        unmatched = sorted(day for day in set(dividends) | set(split_factors)
                           if sessions[0] < day <= sessions[-1] and day not in closes)
        if unmatched:
            # An action with no close that day cannot be placed in the chain.
            result["reason"] = "corporate_action_without_close"
            result["unmatched_actions"] = [day.isoformat() for day in unmatched]
            return result, []
        if any(not math.isfinite(closes[day]) or closes[day] <= 0 for day in days):
            result["reason"] = "invalid_price"
            return result, []
        growth = 1.0
        index = [(days[0], growth)]
        for previous, day in zip(days, days[1:]):
            # A split's factor (old/new shares) restates the previous close to the new basis.
            growth *= (closes[day] + dividends.get(day, 0.0)) / (closes[previous] * split_factors.get(day, 1.0))
            index.append((day, growth))
        result["dividends_applied"] = sum(1 for day in dividends if sessions[0] < day <= sessions[-1])
        result["splits_applied"] = sum(1 for day in split_factors if sessions[0] < day <= sessions[-1])
        return finish(growth), index

    read_on = read_on or datetime.now(timezone.utc).date()
    result.update(source="daily_prices.closeadj", captured_with_run=False,
                  note=BENCHMARK_READ_AT_REPORT_TIME, read_on=str(read_on))
    try:
        rows = client.query(
            "SELECT toString(date), closeadj FROM daily_prices FINAL"
            " WHERE ticker = %(ticker)s AND date >= %(start)s AND date <= %(end)s ORDER BY date",
            parameters={"ticker": ticker, "start": sessions[0].isoformat(), "end": sessions[-1].isoformat()},
        )
    except Exception:  # noqa: BLE001 - a failed read leaves the benchmark unavailable, not the report
        result["reason"] = "benchmark_read_failed"
        return result, []
    closes = {}
    for day, close in rows.result_rows:
        try:
            closes[date.fromisoformat(str(day)[:10])] = float(close)
        except (TypeError, ValueError):
            continue
    reason = check(closes)
    if reason:
        result["reason"] = reason
        return result, []
    return finish(closes[sessions[-1]] / closes[sessions[0]]), []


def closed_trade_metrics(artifact: Any) -> dict[str, Any]:
    """Derive gross metrics only from complete LEAN totalPerformance evidence.

    profitLoss is gross realized P&L; fees are reported separately, never deducted.
    No raw evidence or evidence-controlled text is returned.
    """
    import math

    result = {"profit_factor": None, "status": "unavailable",
              "source": "unavailable", "closed_record_win_rate": None,
              "closed_record_count": None, "gross_profit": None, "gross_loss": None,
              "pnl_basis": "gross_before_fees"}

    def number(value):
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError
        value = float(value)
        if not math.isfinite(value):
            raise ValueError
        return value

    try:
        performance = artifact["totalPerformance"]
        stats = performance["tradeStatistics"]
        count = number(stats["totalNumberOfTrades"])
        if count <= 0 or not count.is_integer():
            return result
        trades = performance.get("closedTrades")
        if "closedTrades" in performance:
            if not isinstance(trades, list) or len(trades) != count:
                return result
            outcomes = [number(trade["profitLoss"]) for trade in trades]
            profit = math.fsum(v for v in outcomes if v > 0)
            loss = -math.fsum(v for v in outcomes if v < 0)
            result["closed_record_win_rate"] = sum(v > 0 for v in outcomes) / count
            source = "totalPerformance.closedTrades"
        else:
            profit = number(stats["totalProfit"])
            loss = -number(stats["totalLoss"])
            source = "totalPerformance.tradeStatistics"
        if profit < 0 or loss < 0:
            return result
        result.update(source=source, closed_record_count=int(count),
                      gross_profit=profit, gross_loss=loss)
        if profit == loss == 0:
            return result
        if loss == 0:
            result["status"] = "infinite"
        else:
            ratio = profit / loss
            if math.isfinite(ratio):
                result.update(profit_factor=ratio, status="available")
        return result
    except (KeyError, TypeError, ValueError, OverflowError):
        return result


def _row_dict(columns: list[str], row: tuple) -> dict[str, Any]:
    return dict(zip(columns, row))


def _fixed_string(value: Any) -> str | None:
    """Normalize ClickHouse FixedString values for JSON APIs."""
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").rstrip("\x00")
    return str(value).strip()


def _parse_summary_stats(summary_json: str) -> dict[str, Any]:
    try:
        summary = sanitize_artifact(load_artifact(summary_json))
        if not isinstance(summary, dict):
            return {}
    except (json.JSONDecodeError, TypeError, ArtifactCodecError):
        return {}
    stats = summary.get("statistics") or {}
    if not isinstance(stats, dict):
        return {}
    return stats


def _metric_highlights(run: dict[str, Any], stats: dict[str, Any]) -> list[str]:
    highlights: list[str] = []
    tr = run.get("total_return")
    if tr is not None:
        highlights.append(f"Total return: {float(tr):.2%}")
    sharpe = run.get("sharpe_ratio")
    if sharpe is not None:
        highlights.append(f"Sharpe: {float(sharpe):.2f}")
    dd = run.get("max_drawdown")
    if dd is not None:
        highlights.append(f"Max drawdown: {float(dd):.2%}")
    if stats.get("Total Orders"):
        highlights.append(f"Orders: {stats.get('Total Orders')}")
    if run.get("ir_id"):
        highlights.append(f"Model ir_id: {run['ir_id']}")
    return highlights


#: The message LEAN puts on the sale it makes itself when a held symbol delists
#: (``BrokerageTransactionHandler.LiquidateFromDelistingTag``).
DELISTING_SALE_MESSAGE = "Liquidate from delisting"


def _is_delisting_sale(order: dict[str, Any], event: dict[str, Any]) -> bool:
    """ADR 0046 rule 5, amended: the engine's own sale of a delisted symbol. It is made outside
    the fill model, so no cost term is evaluated, and the engine recorded a fee of 0 on it."""
    fee = event.get("fee")
    return (
        event.get("message") == DELISTING_SALE_MESSAGE
        and isinstance(fee, (int, float)) and not isinstance(fee, bool) and fee == 0
        and order.get("order_type") is None
    )


def v3_cost_totals(v3_sessions: Any) -> dict[str, Any] | None:
    """ADR 0046 rule 5: the dollars each cost term charged over the run, from the per-fill costs
    the harness recorded with expression costs. ``fills`` counts the fills whose charge is known.

    A sale the engine makes when a symbol delists is outside the fill model: it is charged 0, and
    counts as a fill with 0 for every term. Any other fill without recorded costs makes every
    term ``None``, and a fill that left one term out makes that term ``None``: the total isn't
    known, and a missing term is never added as 0 (#1486). A recorded 0 is a number and stays one.

    ``None`` when no fill's charge is known, and for a run that recorded no per-fill costs at
    all: its delisting sales alone don't make the other fills' costs 0."""
    orders = v3_sessions.get("orders") if isinstance(v3_sessions, dict) else None
    totals: dict[str, float | None] = {"slippage": 0.0, "commission": 0.0, "fees": 0.0}
    recorded = delisting_sales = unrecorded = capped = 0
    for order in orders if isinstance(orders, list) else []:
        if not isinstance(order, dict):
            continue
        filled = 0
        for event in order.get("events") or []:
            if not isinstance(event, dict):
                continue
            quantity = abs(int(event.get("fill_quantity") or 0))
            filled += quantity
            costs = event.get("costs")
            if isinstance(costs, dict):
                recorded += 1
            elif not quantity:
                continue  # not a fill: nothing to charge
            elif _is_delisting_sale(order, event):
                delisting_sales += 1
                continue  # charged a known 0: the totals stand
            else:
                unrecorded += 1
            for term, total in totals.items():
                value = costs.get(term) if isinstance(costs, dict) else None
                known = isinstance(value, (int, float)) and not isinstance(value, bool)
                totals[term] = total + float(value) if known and total is not None else None
        if order.get("status") in ("canceled", "partially_filled") and 0 < filled < abs(int(order.get("quantity") or 0)):
            capped += 1
    if not recorded and (unrecorded or not delisting_sales):
        return None
    return {"fills": recorded + delisting_sales, **totals, "partial_orders": capped}


def _run_costs(ledger: Any) -> dict[str, Any]:
    """Effective cost model recorded by the runtime, or an explicit 'not stated'."""
    costs = ledger.get("costs") if isinstance(ledger, dict) else None
    if isinstance(costs, dict) and costs.get("stated") is True:
        return costs
    return {
        "stated": False,
        "reason": "The run recorded no cost model; fees and slippage are unknown and results are not cost-adjusted.",
    }


#: The version 3 harness never sets an account currency, and its fee model states fees in
#: USD (``sigmarail_lab.v3.lean_algorithm.SigmaRailV3StatedFeeModel``).
V3_ACCOUNT_CURRENCY = "USD"


def _v3_holdings(positions: Any) -> list[dict[str, str]]:
    """Open positions of a v3 session record, marked at that session's close."""
    holdings = []
    for ticker, position in sorted((positions or {}).items()) if isinstance(positions, dict) else ():
        if not isinstance(position, dict) or not position.get("quantity"):
            continue
        close = position.get("close")
        holdings.append({
            "ticker": str(ticker),
            "quantity": str(position["quantity"]),
            "price": str(close) if close is not None else None,
            "value": str(position["value"]) if position.get("value") is not None else None,
        })
    return holdings


def _v3_accounting_ledger(v3_sessions: Any) -> dict[str, Any] | None:
    """A version 3 sessions artifact in the accounting-ledger shape the report reads.

    Version 3 runs write no ``accounting_ledger``; their ``v3_sessions`` artifact records the
    stated run spec (cash, costs), every order with its fill events and fees, the corporate
    actions LEAN applied, and the account after each session. The last session is the final
    account state.
    """
    if not isinstance(v3_sessions, dict) or v3_sessions.get("kind") != "sigmarail.v3.sessions":
        return None
    run_spec = v3_sessions.get("run_spec") if isinstance(v3_sessions.get("run_spec"), dict) else {}
    costs = None
    if run_spec.get("costs") is not None:
        from sigmarail_spec.run_costs import RunCostsError, parse_run_costs

        try:
            costs = parse_run_costs(run_spec["costs"]).describe()
        except RunCostsError:
            costs = None
    cash = run_spec.get("cash")
    orders, fills = [], []
    for order in v3_sessions.get("orders") or []:
        if not isinstance(order, dict) or order.get("order_id") is None:
            continue
        orders.append({"id": str(order["order_id"]), "symbol": str(order.get("symbol") or ""),
                       "quantity": str(order.get("quantity") or 0)})
        for event in order.get("events") or []:
            if isinstance(event, dict) and event.get("fill_quantity"):
                fills.append({
                    "order_id": str(order["order_id"]),
                    "symbol": str(order.get("symbol") or ""),
                    "time": event.get("time"),
                    "fill_quantity": str(event["fill_quantity"]),
                    "fill_price": str(event.get("fill_price")),
                    "fee_amount": str(event.get("fee")) if event.get("fee") is not None else None,
                    "fee_currency": V3_ACCOUNT_CURRENCY,
                })
    snapshots = []
    for session in v3_sessions.get("sessions") or []:
        if not isinstance(session, dict):
            continue
        snapshots.append({
            "date": session.get("session"),
            "observed_at": session.get("session"),
            "cash": str(session["cash"]) if session.get("cash") is not None else None,
            "equity": str(session["equity"]) if session.get("equity") is not None else None,
            "holdings": _v3_holdings(session.get("positions")),
        })
    actions = [
        {**action, "kind": action.get("type")}
        for action in v3_sessions.get("corporate_actions") or [] if isinstance(action, dict)
    ]
    initial = {"cash": str(cash), "equity": str(cash)} if cash is not None else {}
    final = {key: value for key, value in snapshots[-1].items() if key != "date"} if snapshots else {}
    return {
        "source": "v3_sessions",
        "account_currency": V3_ACCOUNT_CURRENCY,
        "costs": costs,
        "initial": initial,
        "orders": orders,
        "fills": fills,
        "corporate_actions": actions,
        # The harness records every split and dividend slice it sees, held or not.
        "corporate_action_slices_seen": len({a.get("session") for a in actions}),
        # An empty list records that the run met none; a record without the list says nothing (#1564).
        "corporate_actions_recorded": isinstance(v3_sessions.get("corporate_actions"), list),
        "daily_snapshots": snapshots,
        "final": final,
    }


#: Version 3 records write LEAN's decimal amounts as binary64 floats: each carries a relative
#: error under 2**-53, far below a millionth of a dollar for any account this size.
V3_ROUNDING_BOUND = "0.000001"


def _v3_accounting_evidence(v3_sessions: Any) -> dict[str, Any] | None:
    """A version 3 sessions record as the ``accountingEvidence`` envelope C-ACCOUNTING-V1 reads (#859).

    Version 3 runs start in cash, so there are no opening lots. Every order and fill event is
    listed with its fee; terminal marks are the last session's closes. A dividend on a held
    position is a typed cash adjustment of quantity x distribution. A split on a held position is
    a corporate action, which C-ACCOUNTING-V1 does not apply, so it reports that entry as
    unsupported rather than reconciling around it. Actions on symbols not held move no cash or
    quantity and are left out. A failed run's partial record is not attested complete.
    """
    if not isinstance(v3_sessions, dict) or v3_sessions.get("kind") != "sigmarail.v3.sessions":
        return None
    run_spec = v3_sessions.get("run_spec") if isinstance(v3_sessions.get("run_spec"), dict) else {}
    sessions = [s for s in v3_sessions.get("sessions") or [] if isinstance(s, dict)]
    if run_spec.get("cash") is None or not sessions:
        return None
    currency = V3_ACCOUNT_CURRENCY

    def number(value: Any) -> Any:
        # C-ACCOUNTING-V1 rejects a missing or non-string amount; pass a missing one through as is.
        return str(value) if value is not None else None

    orders, fills = [], []
    for order in v3_sessions.get("orders") or []:
        if not isinstance(order, dict) or order.get("order_id") is None:
            continue
        symbol = str(order.get("symbol") or "")
        orders.append({"id": str(order["order_id"]), "symbol": symbol, "quantity": number(order.get("quantity"))})
        for event in order.get("events") or []:
            if isinstance(event, dict) and event.get("fill_quantity"):
                fills.append({
                    "symbol": symbol, "quantity": number(event["fill_quantity"]),
                    "price": number(event.get("fill_price")), "fee": number(event.get("fee")),
                    "currency": currency, "fee_currency": currency, "order_index": len(orders) - 1,
                })
    adjustments, actions = [], []
    for index, action in enumerate(v3_sessions.get("corporate_actions") or []):
        if not isinstance(action, dict) or not action.get("quantity_after"):
            continue
        source = f"v3_sessions.corporate_actions[{index}]"
        if action.get("type") == "dividend":
            adjustments.append({"kind": "dividend", "currency": currency, "source_reference": source,
                                "amount": str(_held_dividend({**action, "kind": "dividend"}))})
        else:
            actions.append({"symbol": str(action.get("symbol") or ""), "action": action.get("type"),
                            "quantity_after": number(action.get("quantity_after")), "price_basis": "raw",
                            "effective_date": action.get("session"), "source_reference": source})
    last = sessions[-1]
    positions = last.get("positions") if isinstance(last.get("positions"), dict) else {}
    marks = [
        {"symbol": str(ticker), "price": number(position.get("close")), "currency": currency}
        for ticker, position in sorted(positions.items())
        if isinstance(position, dict) and position.get("quantity")
    ]
    return {"accountingEvidence": {
        "start_cash": number(run_spec["cash"]), "start_equity": number(run_spec["cash"]),
        "end_cash": number(last.get("cash")), "end_equity": number(last.get("equity")),
        "opening_lots": [], "orders": orders, "fills": fills, "marks": marks,
        "adjustments": adjustments, "corporate_actions": actions, "fx": [],
        "rounding_bound": V3_ROUNDING_BOUND, "currency": currency,
        "complete": not v3_sessions.get("failure"),
    }}


def v3_price_gaps(v3_sessions: Any) -> dict[str, Any] | None:
    """ADR 0042 data-quality findings of a version 3 run: orders it could not size, orders
    LEAN refused, and symbol-sessions without a price. Gaps the pre-run coverage check
    (ADR 0003) missed."""
    if not isinstance(v3_sessions, dict) or not isinstance(v3_sessions.get("slot_records"), list):
        return None
    unsized: list[dict[str, Any]] = []
    holdings = candidates = 0
    symbols: set[str] = set()
    for record in v3_sessions["slot_records"]:
        if not isinstance(record, dict):
            continue
        for item in record.get("unsized") or []:
            if isinstance(item, dict):
                unsized.append({"session": record.get("session"), **item})
        no_price = record.get("no_price") if isinstance(record.get("no_price"), dict) else {}
        holdings += len(no_price.get("holdings") or [])
        candidates += len(no_price.get("candidates") or [])
        symbols.update(no_price.get("holdings") or [])
        symbols.update(no_price.get("candidates") or [])
    rejected = []
    for order in v3_sessions.get("orders") or []:
        if isinstance(order, dict) and order.get("status") == "rejected":
            message = next((e.get("message") for e in reversed(order.get("events") or [])
                            if isinstance(e, dict) and e.get("message")), None)
            rejected.append({"session": order.get("submitted_for"), "symbol": order.get("symbol"),
                             "quantity": order.get("quantity"), "message": message})
    return {
        "unsized_orders": len(unsized),
        "unsized": unsized[:50],
        "rejected_orders": len(rejected),
        "rejected": rejected[:50],
        "holding_sessions_without_price": holdings,
        "candidate_sessions_without_price": candidates,
        "symbols_without_price": sorted(symbols),
    }


def v3_side_changed(v3_sessions: Any) -> dict[str, Any] | None:
    """ADR 0050 rule 3: orders not placed because sizing at their stop or limit price gave zero
    shares or the other side. Counted apart from 0042's unsized orders: no data is missing."""
    records = v3_sessions.get("slot_records") if isinstance(v3_sessions, dict) else None
    if not isinstance(records, list):
        return None
    found = [{"session": r.get("session"), **item} for r in records if isinstance(r, dict)
             for item in r.get("side_changed") or [] if isinstance(item, dict)]
    return {"orders": len(found), "side_changed": found[:50]}


def _position_events(v3_sessions: Mapping[str, Any]) -> list[tuple[str, int, int, dict[str, Any]]]:
    """Every fill and recorded split of a version 3 run, in the order the positions changed.

    Each is ``(time, kind, order_id, event)``: kind 0 is a split, which LEAN applies before its
    session's fills, and kind 1 a fill. The record gives fills of one minute the same time, and
    order ids don't give their sequence: a protective stop placed days ago can sell shares an
    order placed today bought. So a sale of more shares than the run held then comes after the
    buys of that symbol at that time.
    """
    events: list[tuple[str, int, int, dict[str, Any]]] = []
    for order in v3_sessions.get("orders") or []:
        if not isinstance(order, dict):
            continue
        for event in order.get("events") or []:
            if isinstance(event, dict) and event.get("fill_quantity") and event.get("time"):
                events.append((str(event["time"]), 1, int(order.get("order_id") or 0), {
                    "symbol": str(order.get("symbol") or ""), "setup": order.get("setup"),
                    "order": order, "event": event,
                    "session": str(order.get("submitted_for") or str(event["time"])[:10]),
                    "quantity": int(event["fill_quantity"]), "price": float(event.get("fill_price") or 0.0),
                    "fee": float(event.get("fee") or 0.0)}))
    for action in v3_sessions.get("corporate_actions") or []:
        if isinstance(action, dict) and action.get("type") == "split":
            after = action.get("quantity_after")
            events.append((f"{action.get('session')}T00:00:00", 0, 0, {
                "symbol": str(action.get("symbol") or ""),
                "quantity_after": None if after is None else int(after)}))
    events.sort(key=lambda e: e[:3])

    held: dict[str, int] = {}
    for index in range(len(events)):
        time, kind, _, event = events[index]
        symbol = event["symbol"]
        if kind == 0:
            if event["quantity_after"] is not None:
                held[symbol] = event["quantity_after"]
            continue
        if held.get(symbol, 0) + event["quantity"] < 0:
            later = index + 1
            while later < len(events) and events[later][0] == time:
                if events[later][3]["symbol"] == symbol and events[later][3]["quantity"] > 0:
                    events.insert(index, events.pop(later))
                    break
                later += 1
            event = events[index][3]
        held[symbol] = max(0, held.get(symbol, 0) + event["quantity"])
    return events


def v3_assumed_fills(v3_sessions: Any) -> dict[str, Any] | None:
    """ADR 0028 rule 4: how many fills the daily bar couldn't decide, and the P&L they account
    for: each assumed sell's shares times its price less the position's average cost then, in
    the shares held after any split. ``None`` for a run whose orders carry no flag.

    ``assumed_fill_pnl`` is ``None`` when an assumed sell's cost isn't known from the record: it
    sells more shares than the fills and splits leave, or a split's share count wasn't recorded."""
    if not isinstance(v3_sessions, dict) or not isinstance(v3_sessions.get("orders"), list):
        return None
    held: dict[str, tuple[int, float] | None] = {}  # shares and their total cost; None when not known
    count, symbols = 0, set()
    pnl: float | None = 0.0
    for _, kind, _, event in _position_events(v3_sessions):
        symbol, position = event["symbol"], held.get(event["symbol"], (0, 0.0))
        if kind == 0:
            after = event["quantity_after"]
            if after is not None and position is not None:
                held[symbol] = (after, position[1] if after else 0.0)
            elif after == 0 or position == (0, 0.0):
                held[symbol] = (0, 0.0)
            else:
                held[symbol] = None
            continue
        quantity, price = event["quantity"], event["price"]
        if quantity > 0:
            held[symbol] = None if position is None else (position[0] + quantity, position[1] + price * quantity)
            continue
        sold = -quantity
        known = position is not None and position[0] >= sold
        average = position[1] / position[0] if known else 0.0
        if event["order"].get("assumed_fill") and str(event["event"].get("message") or "").startswith("SigmaRail assumed fill"):
            count += 1
            symbols.add(symbol)
            pnl = pnl + sold * (price - average) if known and pnl is not None else None
        if position is not None:
            left = position[0] - sold
            held[symbol] = (left, left * average) if left > 0 else (0, 0.0)
    return {"assumed_fills": count, "assumed_fill_pnl": pnl, "symbols": sorted(symbols)}


def v3_classification(v3_sessions: Any) -> dict[str, Any] | None:
    """ADR 0047 rule 4: the Universe rows a version 3 run read, and the share of them whose
    classification wasn't point-in-time (``classification_pit`` false). ``None`` for a run
    whose capture didn't count them."""
    counts = v3_sessions.get("universe_classification") if isinstance(v3_sessions, dict) else None
    if not isinstance(counts, dict):
        return None
    rows, not_pit = int(counts.get("rows") or 0), int(counts.get("not_pit") or 0)
    return {"universe_rows": rows, "rows_not_point_in_time": not_pit,
            "share_not_point_in_time": (not_pit / rows) if rows else None}


def v3_trades(v3_sessions: Mapping[str, Any],
              alpha_rules: Mapping[str, list[Any]] | None = None) -> list[dict[str, Any]]:
    """Every trade a version 3 run opened, closed ones first, each with its ``fills`` (order and event).

    A trade runs from the fill that opens a position to the fill that closes it; ``exit_time`` is
    None while it is open. The report's trades and the trade explainer both read this one walk.
    ``alpha_rules`` is ``alpha_insight_rules(v3_sessions)`` when the caller already has it.
    """
    if alpha_rules is None:
        alpha_rules = alpha_insight_rules(v3_sessions)
    open_trades: dict[str, dict[str, Any]] = {}
    closed: list[dict[str, Any]] = []
    for time, kind, _, event in _position_events(v3_sessions):
        symbol = event["symbol"]
        trade = open_trades.get(symbol)
        if kind == 0:
            if trade is not None and event["quantity_after"] is not None:
                trade["quantity"] = event["quantity_after"]
            continue
        quantity, price = event["quantity"], event["price"]
        if trade is None:
            if quantity < 0:
                continue  # a sell with no recorded opening fill; nothing to attribute
            entry_setup, source = _entry_setup(event["setup"], alpha_rules.get(symbol), event["session"])
            trade = open_trades[symbol] = {"symbol": symbol, "setup": event["setup"], "entry_time": time,
                                           "entry_setup": entry_setup, "setup_source": source,
                                           "quantity": 0, "cost": 0.0, "pnl": 0.0, "fees": 0.0, "fills": []}
        trade["fills"].append({"order": event["order"], "event": event["event"]})
        trade["fees"] += event["fee"]
        if quantity > 0:
            trade["cost"] += quantity * price
            trade["quantity"] += quantity
            continue
        sold = min(-quantity, trade["quantity"])
        average = trade["cost"] / trade["quantity"] if trade["quantity"] else 0.0
        trade["pnl"] += sold * (price - average)
        trade["cost"] -= sold * average
        trade["quantity"] -= sold
        if trade["quantity"] == 0:
            closed.append({"symbol": symbol, "setup": trade["setup"], "entry_time": trade["entry_time"],
                           "exit_time": time, "gross_pnl": round(trade["pnl"], 2), "fees": round(trade["fees"], 2),
                           "entry_setup": trade["entry_setup"], "setup_source": trade["setup_source"],
                           "fills": trade["fills"]})
            del open_trades[symbol]
    return closed + [{"symbol": t["symbol"], "setup": t["setup"], "entry_time": t["entry_time"], "exit_time": None,
                      "entry_setup": t["entry_setup"], "setup_source": t["setup_source"], "fills": t["fills"]}
                     for t in open_trades.values()]


def v3_trades_by_setup(v3_sessions: Any,
                       alpha_rules: Mapping[str, list[Any]] | None = None) -> dict[str, Any] | None:
    """A version 3 run's trades grouped by the setup that opened them (ADR 0040).

    A trade runs from the fill that opens a position to the fill that closes it. Its setup
    is the opening order's ``setup``, which is the position's ``pos.entry_setup``. Each
    group sums its closed trades' gross realized P&L at average cost, before fees, and their
    fees separately; open trades are only counted.
    Splits rescale the held quantity, so cash in lieu of fractional shares is not counted.
    Runs recorded before ADR 0040 have no setups and group under ``null``.

    Each trade also carries ``entry_setup`` and ``setup_source``, and ``by_entry_setup`` groups
    on it: the recorded setup where there is one, else the id of the Alpha rule whose insight
    the trace shows for the symbol at entry, which is what ADR 0040 rule 1 makes the setup when
    a rule names none (#452). ``alpha_rules`` is as :func:`v3_trades` takes it.
    """
    if not isinstance(v3_sessions, dict) or v3_sessions.get("kind") != "sigmarail.v3.sessions":
        return None
    trades = [{k: v for k, v in trade.items() if k != "fills"}
              for trade in v3_trades(v3_sessions, alpha_rules)]
    closed = [t for t in trades if t["exit_time"] is not None]
    still_open = [t for t in trades if t["exit_time"] is None]

    by_entry_setup = _group_trades(closed, still_open, "entry_setup")
    sources: dict[str, int] = {}
    for trade in [*closed, *still_open]:
        sources[trade["setup_source"]] = sources.get(trade["setup_source"], 0) + 1
    for row in by_entry_setup:
        row["setup_sources"] = sorted({t["setup_source"] for t in [*closed, *still_open]
                                       if t["entry_setup"] == row["entry_setup"]})
    return {
        "definition": "trades grouped by pos.entry_setup (ADR 0040); closed trades' gross realized P&L "
                      "at average cost, fees separate; open trades counted only",
        "by_setup": _group_trades(closed, still_open, "setup"),
        "closed_trades": closed,
        "by_entry_setup": by_entry_setup,
        "setup_sources": {source: {"trades": count, "meaning": SETUP_SOURCES[source]}
                          for source, count in sorted(sources.items())},
        "entry_setup_definition": (
            "entry_setup is the setup that opened the trade: the order's recorded setup "
            "(setup_source order), else the setup the trace's Alpha insight for the symbol at entry named "
            "(insight), else the id of the Alpha rule whose insight the trace shows for "
            "the symbol at entry (alpha_rule; ADR 0040 rule 1 makes the rule id the setup when a "
            "rule names none), else null (not_recorded)."),
    }


SETUP_SOURCES = {
    "order": "the opening order recorded the setup (ADR 0040)",
    "alpha_rule": "the run recorded no setup on the order (runs before ADR 0040 recorded none); "
                  "this is the id of the Alpha rule whose insight the trace shows for the symbol "
                  "at entry, which ADR 0040 makes the setup when a rule names none",
    "insight": "the opening order recorded no setup; this is the setup the trace's Alpha insight "
               "for the symbol at entry named",
    "not_recorded": "the run recorded no setup and its trace names no Alpha insight for the "
                    "symbol at entry, so the setup is unknown",
}


def _group_trades(closed: list[dict[str, Any]], open_trades: Any, key: str) -> list[dict[str, Any]]:
    """Closed and open trades grouped on ``key``: counts, wins, losses, gross P&L and fees."""
    groups: dict[Any, dict[str, Any]] = {}

    def group(value: Any) -> dict[str, Any]:
        return groups.setdefault(value, {key: value, "closed": 0, "open": 0, "wins": 0, "losses": 0,
                                         "gross_pnl": 0.0, "fees": 0.0})

    for trade in closed:
        g = group(trade[key])
        g["closed"] += 1
        g["wins"] += trade["gross_pnl"] > 0
        g["losses"] += trade["gross_pnl"] < 0
        g["gross_pnl"] += trade["gross_pnl"]
        g["fees"] += trade["fees"]
    for trade in open_trades:
        group(trade[key])["open"] += 1
    rows = []
    for g in sorted(groups.values(), key=lambda g: (g[key] is None, str(g[key]))):
        g["gross_pnl"] = round(g["gross_pnl"], 2)
        g["fees"] = round(g["fees"], 2)
        g["win_rate"] = (g["wins"] / g["closed"]) if g["closed"] else None
        rows.append(g)
    return rows


def _entry_setup(recorded: Any, insights: list[tuple[str, str, Any]] | None, session: str) -> tuple[Any, str]:
    """The setup that opened a trade and where it came from (see ``SETUP_SOURCES``)."""
    if recorded is not None:
        return recorded, "order"
    latest = None
    for row in insights or []:
        if row[0] <= session:
            latest = row
    if latest is None:
        return None, "not_recorded"
    if latest[2] is not None:
        return latest[2], "insight"
    return latest[1], "alpha_rule"


def _validity_warnings(
    run: dict[str, Any], artifact_types: list[str], benchmark: dict[str, Any],
    accounting: dict[str, Any], lineage: dict[str, Any], costs: dict[str, Any] | None = None,
    price_gaps: dict[str, Any] | None = None, accounting_summary: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return fixed, actionable warnings for unresolved validity dimensions."""
    warnings: list[dict[str, Any]] = []

    def add(code: str, message: str, **fields: Any) -> None:
        # #540: the action is the warning's "change" text, the same one warning_details carries.
        warnings.append({"code": code, "message": message, "action": WARNING_GUIDE[code][1], **fields})

    # #1562: about the data only; "evidence" and "exploratory" are Risk's sign-off's words (ADR 0036).
    add("quality_unverified",
        "The data behind this run hasn't been certified yet, which is true of every run today. "
        "Treat its results as provisional.")
    finding = _accounting_finding(accounting, accounting_summary)
    if finding is not None and finding[0] == "missing":
        add("accounting_unreconciled",
            f"The run's cash and positions couldn't be checked against its trades: {finding[1]}. "
            "The returns come from the account value the backtest engine recorded and are unaffected.")
    elif finding is not None:
        _, cash_residual, equity_residual = finding
        add("accounting_unreconciled",
            f"The run's cash and positions don't add up: they differ by {_dollars(cash_residual)} (cash) "
            f"and {_dollars(equity_residual)} (positions). Treat this run's returns as suspect.",
            cash_residual=str(cash_residual), equity_residual=str(equity_residual))
    if benchmark.get("status") != "available":
        add("benchmark_invalid_or_unavailable", "Benchmark-relative metrics are unavailable.")
    if benchmark.get("status") == "available" and benchmark.get("captured_with_run") is False:
        add("benchmark_read_at_report_time",
            f"The benchmark ({benchmark.get('ticker')}) wasn't saved with this run. Its total return uses "
            f"prices read on {benchmark.get('read_on')}, so it can differ from what the run saw.")
    if costs is not None and costs.get("stated") is not True:
        add("costs_unstated", "The run did not state fees and slippage; results are not cost-adjusted.")
    if price_gaps and (price_gaps.get("unsized_orders") or price_gaps.get("rejected_orders")
                       or price_gaps.get("symbols_without_price")):
        add("price_gaps",
            f"{price_gaps['unsized_orders']} order(s) could not be sized, "
            f"{price_gaps['rejected_orders']} order(s) were rejected by LEAN and "
            f"{len(price_gaps['symbols_without_price'])} symbol(s) had sessions without a price.")
    if lineage.get("exact_reproduction_available") is not True:
        add("historical_snapshot_incomplete",
            "This run can't be re-run exactly: some of the data versions it used weren't saved with "
            "it. Its results are as computed; a later re-run may differ if the data has changed.")
    return warnings


#: C-ACCOUNTING-V1's acceptance target, in dollars.
ACCOUNTING_TOLERANCE = Decimal("0.01")


def _dollars(amount: Decimal) -> str:
    return f"${abs(amount):,.2f}"


#: ``missing_evidence`` entries as the accounting warning says them (#1562); the entries stay as they are.
MISSING_EVIDENCE_WORDS = {
    "initial cash balance": "its starting cash",
    "final cash balance": "its final cash",
    "daily cash and position-mark snapshots": "its daily cash and position values",
    "complete submitted-order records": "its order records",
    "terminal mark for one or more open holdings": "the final price of one or more open positions",
    "fee amount or currency on one or more fills": "the fee on one or more fills",
    "evidence that corporate-action slices were observed": "a record of whether splits or dividends occurred",
}
#: The one entry that carries values: the order IDs follow it, joined with ",".
CONFLICTING_ORDERS_ENTRY = "consistent submitted-order identity for order IDs "


def _missing_evidence_words(entry: str) -> str:
    if entry.startswith(CONFLICTING_ORDERS_ENTRY):
        order_ids = entry.removeprefix(CONFLICTING_ORDERS_ENTRY).split(",")
        return "matching details for these orders: " + ", ".join(order_ids)
    return MISSING_EVIDENCE_WORDS.get(entry, entry)


def _accounting_finding(reconciliation: dict[str, Any], summary: dict[str, Any] | None) -> tuple | None:
    """Why a run's accounting isn't reconciled (#862), or ``None`` when it is.

    ``("missing", what)`` when evidence to check it is missing; ``("imbalance", cash, equity)``
    with the cash and position residuals when the evidence is there and doesn't balance. A
    version 3 run is judged by its own record's cash bridge and terminal marks, since
    C-ACCOUNTING-V1 doesn't apply the splits it holds through (#859); another run by
    C-ACCOUNTING-V1.
    """
    if reconciliation.get("status") == "reconciled":
        return None
    summary = summary if isinstance(summary, dict) else {}
    if summary.get("evidence_source") == "v3_sessions":
        missing = list(summary.get("missing_evidence") or [])
        bridge = summary.get("cash_bridge")
        if not missing and not isinstance(bridge, dict):
            missing.append("a fee or price on one or more fills")
        if missing:
            return "missing", "the run's record is missing " + "; ".join(map(_missing_evidence_words, missing))
        try:
            cash = Decimal(str(bridge["residual"]))
            if summary.get("final_holdings_count"):
                equity = Decimal(str(summary["final_equity_residual"]))
            else:
                equity = Decimal(str(summary["final_equity"])) - Decimal(str(summary["final_cash"]))
        except (InvalidOperation, ValueError, TypeError, KeyError):
            return "missing", "the run's record is missing the final value of one or more open positions"
        if abs(cash) <= ACCOUNTING_TOLERANCE and abs(equity) <= ACCOUNTING_TOLERANCE:
            return None
        return "imbalance", cash, equity
    reasons = [r for r in reconciliation.get("unresolved_reasons") or [] if isinstance(r, dict)]
    residuals = [r for r in reasons if r.get("code") == "equation_residual_exceeds_tolerance"]
    if residuals and len(residuals) == len(reasons) and not reconciliation.get("missing_artifacts"):
        try:
            return ("imbalance", Decimal(str(reconciliation["cash_residual"])),
                    Decimal(str(reconciliation["equity_residual"])))
        except (InvalidOperation, ValueError, TypeError, KeyError):
            pass
    missing = [str(m) for m in reconciliation.get("missing_artifacts") or []]
    if len(missing) > 1 and all(m.startswith("accountingEvidence.") and "[" not in m for m in missing):
        return "missing", "the run recorded none of " + ", ".join(m.split(".", 1)[1] for m in missing)
    missing += [str(r.get("source_entry") or r.get("code")) for r in reasons if r not in residuals]
    return "missing", "; ".join(missing) or "the run's accounting evidence"


def _warning_items(run: dict[str, Any], artifact_types: list[str]) -> list[tuple[str, str]]:
    """The run-row warnings as (code, message); ``_warnings`` returns their messages."""
    items: list[tuple[str, str]] = []
    if run.get("git_commit") in ("local", "", None):
        items.append(("commit_not_recorded",
                      "The code version this run used wasn't recorded, so the run can't be tied to an exact build."))
    total_orders = run.get("total_orders")
    if total_orders == 0:
        items.append(("no_orders", "This run placed no orders, so it has no trades to judge."))
    if not run.get("ir_content_hash"):
        items.append(("strategy_hash_missing", "ir_content_hash missing — lineage weaker than CI runs"))
    if "summary" not in artifact_types:
        items.append(("summary_missing", "No summary artifact — metrics may be incomplete"))
    if run.get("trigger") == "mcp" and not run.get("ir_schema_version"):
        items.append(("schema_version_missing", "ir_schema_version not set on MCP insert path"))
    return items


def _warnings(run: dict[str, Any], artifact_types: list[str], benchmark: dict[str, Any] | None = None) -> list[str]:
    return [message for _, message in _warning_items(run, artifact_types)]


# #452: what each warning means and what the author can change for it. "change" names an author
# rule or run setting, or says that nothing in the strategy or run settings changes it; it never
# points at a runtime default (principle 3).
WARNING_GUIDE: dict[str, tuple[str, str]] = {
    "commit_not_recorded": (
        ("The run row records no repository commit, so the SigmaRail code that ran is identified "
        "only by provenance.image. The results are unaffected; only lineage is weaker."),
        "Nothing in the strategy or run settings changes it."),
    "no_orders": (
        "The run placed no orders, so it has no trades, win rates or setups to read.",
        ("Run PreviewSigmaRailScreen with the strategy as document on a session in the period. If "
        "members is 0, loosen the Universe where line that removes the most rows. If members is "
        "above 0, check the Alpha rules' conditions, then the Portfolio rules that size entries.")),
    "strategy_hash_missing": (
        ("The run row records no strategy content hash, so the report can't prove which saved "
        "version ran. The results are unaffected; only lineage is weaker."),
        "Nothing in the strategy or run settings changes it."),
    "summary_missing": (
        'LEAN wrote no summary for the run, so the metrics read from it (average_win_loss_ratio and highlights) are null. The other metrics, trades and setups are unaffected.',
        'Nothing in the strategy or run settings changes it; re-running the backtest may write the summary.'),
    "schema_version_missing": (
        "The run row records no strategy schema version. The results are unaffected.",
        "Nothing in the strategy or run settings changes it."),
    "quality_unverified": (
        ("No data has been certified yet, so every run carries this warning. It is about the data, "
        "not about this run in particular or Risk's sign-off."),
        "Nothing in the strategy or run settings changes it."),
    "accounting_unreconciled": (
        ("The report checks the run's cash and positions against its own trades. Either evidence "
        "to check them is missing, and the warning names it (the returns, from LEAN's equity, are "
        "unaffected), or they don't add up, and the warning gives the cash and position "
        "differences (cash_residual, equity_residual): then the returns are suspect."),
        "Nothing in the strategy or run settings changes it."),
    "benchmark_invalid_or_unavailable": (
        ("No benchmark return could be computed for the period, so benchmark_return, "
        "relative_return, alpha, beta and information_ratio are null; metric_metadata.benchmark."
        "reason says why."),
        ("Submit the run with a benchmark ticker that has prices over the whole period "
        "(SubmitSigmaRailBacktest benchmark).")),
    "benchmark_read_at_report_time": (
        ("The benchmark was not captured with the run; it was read when the report was built, so "
        "it can differ from what the run saw."),
        "Re-run the backtest; the run then captures its benchmark."),
    "costs_unstated": (
        'The run stated no fees or slippage, so its returns are before trading costs.',
        'Submit the run with costAssumptions stating commission and slippage; for a version 3 strategy, the shape SubmitSigmaRailBacktest describes ({schema_version: 2, max_fill_quantity, slippage_bps, commission, fees}).'),
    "price_gaps": (
        'Some orders could not be sized or were rejected, or a held symbol had sessions without a price, so those trades did not happen as decided; data_quality.price_gaps lists them.',
        'For entries, add a Universe where line that keeps only priced, traded names, for example minimums on closeunadj and adv20_dollar. For positions that lose their price, add Portfolio or Risk rules that read sym.price_known and acct.stale_positions (ADR 0042).'),
    "historical_snapshot_incomplete": (
        ("The strategy version or some data versions the run used weren't saved with it, so it "
        "can't be re-run exactly; provenance.strategy_lineage.missing_evidence lists them. The "
        "results shown are what the run computed."),
        "Nothing in the strategy or run settings changes it."),
    "run_failed": (
        "LEAN stopped the run before it finished, so it has no metrics.",
        "Fix what failure.cause names (often a document or data error), then submit the run again."),
}


def _warning_details(items: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Each warning with its code, message, what it means and what to change (#452)."""
    details = []
    for code, message in items:
        meaning, change = WARNING_GUIDE.get(code, (None, None))
        details.append({"code": code, "message": message, "meaning": meaning, "change": change})
    return details


# #452: one definition per rate the report returns, keyed by its path in the report.
RATE_DEFINITIONS: dict[str, str] = {
    # #577: plain words with units, no field names; the keys stay as they are.
    "metrics.win_rate": (
        "Win rate by closing fill, after fees, as LEAN counts it: the share of closing fills whose "
        "profit in dollars, less twice that fill's fee, is above $0, as a fraction (0.45 = 45%). A "
        "position sold in several fills counts once per fill. Recorded to the nearest whole percent "
        "(ADR 0089)."),
    "metrics.closed_record_win_rate": (
        "Win rate by closed trade, before fees: the percentage of LEAN's closed trades whose "
        "profit in dollars, before fees, is above $0. LEAN closes a trade each time a fill "
        "reduces a position, matched to the shares bought oldest first, so a trim closes one "
        "too. A trade that broke even counts in the total but not as a win. It differs from the win rate by closing fill, which counts "
        "each closing fill and takes fees off."),
    "trades_by_setup.by_setup[].win_rate": (
        "Win rate by setup trade, before fees: winning trades as a percentage of closed trades "
        "within one setup. These are SigmaRail's own trades, each running from its opening fill "
        "until the position is flat, at average cost, so a trim does not close one; they can be "
        "fewer than LEAN's closed trades. A trade that broke even counts in the total but is neither a win nor a "
        "loss. Open trades are not counted."),
    "trades_by_setup.by_entry_setup[].win_rate": (
        "As the win rate by setup, grouped by the setup that opened the trade."),
    "metrics.alpha": BENCHMARK_STATISTIC_DEFINITIONS["alpha"],
    "metrics.beta": BENCHMARK_STATISTIC_DEFINITIONS["beta"],
    "metrics.information_ratio": BENCHMARK_STATISTIC_DEFINITIONS["information_ratio"],
    "metrics.total_return": (
        "The portfolio's return over the run, after fees, as a fraction (0.12 = 12%): ending equity "
        "in dollars over starting equity, minus 1 (ADR 0089)."),
    "metrics.annual_return": (
        "The total return compounded to a yearly rate, as a fraction (0.12 = 12%), as LEAN computes it."),
    "metrics.max_drawdown": (
        "The largest fall in equity from a previous high, as a share of that high, stored positive "
        "(0.083 = an 8.3% fall), over the whole run; it never resets (ADR 0089)."),
    "metrics.benchmark_return": (
        "The benchmark's total return over the run's sessions, with dividends reinvested, as a "
        "fraction (0.12 = 12%)."),
    "metrics.relative_return": (
        "The portfolio's total return minus the benchmark's over the same sessions, as a fraction "
        "(0.02 = 2 percentage points)."),
    "metrics.spy_return": (
        "The benchmark's total return when the benchmark is SPY, as a fraction (0.12 = 12%); empty "
        "for any other benchmark."),
}


def _held_dividend(action: dict[str, Any]) -> Decimal:
    """Cash a version 3 dividend paid: the held quantity times the distribution per share.

    The harness records every dividend it sees, held or not; ``quantity_after`` is the holding
    on the ex-date (a dividend doesn't change it), so an unheld one pays nothing and a short
    holding pays the dividend out. Other actions, and ledgers in another shape, pay nothing here.
    """
    if action.get("kind") != "dividend" or "quantity_after" not in action or "distribution" not in action:
        return Decimal(0)
    return Decimal(str(action["quantity_after"] or 0)) * Decimal(str(action["distribution"] or 0))


def _accounting_summary(ledger: Any = None, order_events: Any = None) -> dict[str, Any]:
    """Summarize captured LEAN accounting evidence without claiming reconciliation."""
    from collections import defaultdict
    from decimal import Decimal, InvalidOperation

    ledger = ledger if isinstance(ledger, dict) else {}
    fills = ledger.get("fills") if isinstance(ledger.get("fills"), list) else []
    if not fills and isinstance(order_events, list):
        for event in order_events:
            if not isinstance(event, dict):
                continue
            try:
                if Decimal(str(event.get("fillQuantity") or 0)) == 0:
                    continue
            except (InvalidOperation, ValueError):
                continue
            fills.append(
                {
                    "fee_amount": event.get("orderFeeAmount"),
                    "fee_currency": event.get("orderFeeCurrency"),
                    "fill_quantity": event.get("fillQuantity"),
                }
            )

    fee_totals: dict[str, Decimal] = defaultdict(Decimal)
    signed_fill_cashflows = Decimal(0)
    fills_with_fee = 0
    for fill in fills:
        if not isinstance(fill, dict):
            continue
        try:
            quantity = Decimal(str(fill.get("fill_quantity") or 0))
            price = Decimal(str(fill.get("fill_price") or 0))
        except (InvalidOperation, ValueError):
            quantity = price = Decimal(0)
        signed_fill_cashflows -= quantity * price
        if fill.get("fee_amount") is not None:
            try:
                amount = Decimal(str(fill["fee_amount"]))
            except (InvalidOperation, ValueError):
                continue
            currency = str(fill.get("fee_currency") or "unknown")
            fee_totals[currency] += amount
            fills_with_fee += 1

    snapshots = ledger.get("daily_snapshots") if isinstance(ledger.get("daily_snapshots"), list) else []
    initial = ledger.get("initial") if isinstance(ledger.get("initial"), dict) else {}
    final = ledger.get("final") if isinstance(ledger.get("final"), dict) else {}
    holdings_marks = sum(
        1
        for snapshot in snapshots
        if isinstance(snapshot, dict)
        for holding in (snapshot.get("holdings") or [])
        if isinstance(holding, dict) and holding.get("price") is not None
    )
    final_holdings = final.get("holdings") if isinstance(final.get("holdings"), list) else []
    final_holdings_mark_count = sum(
        1 for holding in final_holdings
        if isinstance(holding, dict) and holding.get("price") is not None
    )
    actions = ledger.get("corporate_actions") if isinstance(ledger.get("corporate_actions"), list) else []
    orders = ledger.get("orders") if isinstance(ledger.get("orders"), list) else []
    missing = []
    if not orders and isinstance(order_events, list):
        # LEAN's order-event artifact includes submitted/canceled as well as
        # filled events. Reconstruct only stable order identity fields, and
        # reject conflicting duplicates instead of guessing.
        by_id: dict[str, dict[str, str]] = {}
        conflicting_order_ids: set[str] = set()
        for event in order_events:
            if not isinstance(event, dict) or event.get("orderId") is None:
                continue
            order_id = str(event["orderId"])
            row = {
                "id": order_id,
                "symbol": str(event.get("symbolValue") or event.get("symbol") or ""),
                "quantity": str(event.get("quantity") or "0"),
            }
            if order_id in by_id and by_id[order_id] != row:
                conflicting_order_ids.add(order_id)
            by_id[order_id] = row
        orders = [row for key, row in sorted(by_id.items()) if key not in conflicting_order_ids]
        if conflicting_order_ids:
            missing.append(CONFLICTING_ORDERS_ENTRY + ",".join(sorted(conflicting_order_ids)))
    action_counts: dict[str, int] = defaultdict(int)
    for action in actions:
        if isinstance(action, dict):
            action_counts[str(action.get("kind") or "unknown")] += 1

    if not ledger:
        missing.append("accounting_ledger artifact is absent")
    if initial.get("cash") is None:
        missing.append("initial cash balance")
    if final.get("cash") is None:
        missing.append("final cash balance")
    if not snapshots:
        missing.append("daily cash and position-mark snapshots")
    if not orders:
        missing.append("complete submitted-order records")
    if final_holdings and final_holdings_mark_count != len(final_holdings):
        missing.append("terminal mark for one or more open holdings")
    if fills and fills_with_fee != len(fills):
        missing.append("fee amount or currency on one or more fills")
    if (ledger and not ledger.get("corporate_actions_recorded")
            and ledger.get("corporate_action_slices_seen", 0) <= 0):
        missing.append("evidence that corporate-action slices were observed")

    initial_cash = initial.get("cash")
    final_cash = final.get("cash")
    cash_bridge = None
    if initial_cash is not None and final_cash is not None and len(fills) == fills_with_fee:
        try:
            fees = sum(fee_totals.values(), Decimal(0))
            # #859: cash paid on held positions (quantity_after x distribution), as LEAN credits it.
            dividends = sum((_held_dividend(action) for action in actions if isinstance(action, dict)), Decimal(0))
            expected = Decimal(str(initial_cash)) + signed_fill_cashflows - fees + dividends
            cash_bridge = {
                "signed_fill_cashflows": str(signed_fill_cashflows),
                "fees": str(fees),
                "dividends": str(dividends),
                "expected_final_cash": str(expected),
                "observed_final_cash": str(Decimal(str(final_cash))),
                "residual": str(Decimal(str(final_cash)) - expected),
            }
        except (InvalidOperation, ValueError, TypeError):
            cash_bridge = None

    final_marked_value = None
    final_equity_residual = None
    try:
        if final_holdings and final_holdings_mark_count == len(final_holdings):
            final_marked_value = sum(Decimal(str(h["value"])) for h in final_holdings)
            final_equity_residual = Decimal(str(final.get("equity"))) - (Decimal(str(final_cash)) + final_marked_value)
    except (InvalidOperation, ValueError, KeyError, TypeError):
        final_marked_value = final_equity_residual = None

    unsupported_positions = []
    for holding in final_holdings:
        try:
            if Decimal(str(holding.get("quantity") or 0)) < 0:
                unsupported_positions.append(str(holding.get("ticker") or "unknown"))
        except (InvalidOperation, ValueError):
            unsupported_positions.append(str(holding.get("ticker") or "unknown"))

    return {
        "evidence_status": "evidence_available" if ledger else ("partial" if fills else "unavailable"),
        "evidence_source": ledger.get("source", "accounting_ledger") if ledger else None,
        "reconciliation_status": "not_evaluated",
        "account_currency": ledger.get("account_currency"),
        "initial_cash": initial.get("cash"),
        "initial_equity": initial.get("equity"),
        "final_cash": final.get("cash"),
        "final_equity": final.get("equity"),
        "fill_count": len(fills),
        "fills_with_fee": fills_with_fee,
        "fees_by_currency": {currency: str(total) for currency, total in sorted(fee_totals.items())},
        "daily_snapshot_count": len(snapshots),
        "holdings_mark_count": holdings_marks,
        "final_holdings_count": len(final_holdings),
        "final_holdings_mark_count": final_holdings_mark_count,
        "order_count": len(orders),
        "orders_with_fill_events": len({str(fill.get("order_id")) for fill in fills if isinstance(fill, dict) and fill.get("order_id") is not None}),
        "cash_bridge": cash_bridge,
        "final_marked_holdings_value": str(final_marked_value) if final_marked_value is not None else None,
        "final_equity_residual": str(final_equity_residual) if final_equity_residual is not None else None,
        "unsupported_short_positions": unsupported_positions,
        "corporate_action_count": len(actions),
        "corporate_actions_by_kind": dict(sorted(action_counts.items())),
        "missing_evidence": missing,
        "interpretation": "Cash bridge and terminal marks are direct arithmetic checks on captured artifacts. Full C-ACCOUNTING-V1 reconciliation remains separate and may be unsupported (for example, short positions).",
    }


def _read_accounting_artifacts(client: Any, run_id: str, artifact_types: list[str]) -> tuple[Any, Any]:
    payloads: dict[str, Any] = {}
    for artifact_type in ("accounting_ledger", "order_events"):
        if artifact_type not in artifact_types:
            continue
        rows = client.query(
            "SELECT artifact_json FROM strategy_run_artifacts FINAL"
            " WHERE run_id = %(run_id)s AND artifact_type = %(artifact_type)s LIMIT 1",
            parameters={"run_id": run_id, "artifact_type": artifact_type},
        )
        if not rows.result_rows:
            continue
        try:
            payloads[artifact_type] = load_artifact(rows.result_rows[0][0])
        except (ValueError, TypeError, RecursionError, ArtifactCodecError):
            payloads[artifact_type] = None
    return payloads.get("accounting_ledger"), payloads.get("order_events")


#: A report inlines a run's session record up to this many bytes of JSON, small enough to read
#: in one MCP tool result (#873); past it, the report gives an index, which states the largest
#: supported record (#206), and the record is read in slices with runFacts (ADR 0061 rule 4).
REPORT_INLINE_SESSION_BYTES = 100_000
#: Largest number of LEAN order events one read returns.
ORDER_EVENTS_LIMIT = 10_000


#: What a report reads of the record: all but the decisions, which only runFacts shows, and of each
#: slot record the keys its findings count. The Alpha insights come from the record's own index.
_REPORT_LISTS = ("slot_records", "sessions", "orders", "corporate_actions")
_REPORT_SLOT_KEYS = ("session", "unsized", "no_price", "side_changed")


def _report_sessions(record: AnyRecord) -> tuple[dict[str, Any], dict[str, list[Any]], dict[str, Any]]:
    """What a report needs of the session record, without holding a long one (#1669).

    Returns the record to work its figures out from, its Alpha insights, and what the report shows of
    it: the record itself when small, or an index of it with how to read it.
    """
    size, rules = record.json_bytes(), record.insight_rules()
    if size <= REPORT_INLINE_SESSION_BYTES:
        v3_sessions = record.whole()
        return v3_sessions, rules, v3_sessions
    v3_sessions, days = record.part(_REPORT_LISTS, slot_keys=_REPORT_SLOT_KEYS), record.days()
    return v3_sessions, rules, {
        "kind": v3_sessions.get("kind"),
        "inline": False,
        "json_bytes": size,
        "decision_sessions": len(days),
        "first_session": days[0] if days else None,
        "last_session": days[-1] if days else None,
        # A record written as the run went is limited by its stored size, any other by its JSON.
        "limit_json_bytes": SESSION_RECORD_MAX_JSON_BYTES,
        "limit_stored_bytes": SESSION_RECORD_MAX_STORED_BYTES,
        "orders": len(v3_sessions.get("orders") or []),
        "run_spec": v3_sessions.get("run_spec"),
        **({"failure": v3_sessions["failure"]} if v3_sessions.get("failure") else {}),
        "read_with": f"GetSigmaRailRunFacts, up to {RUN_FACTS_PAGE} sessions per read",
    }


def _read_report_sessions(client: Any, run_id: str, artifact_types: list[str]) -> tuple[Any, Any, Any]:
    """:func:`_report_sessions` of a run, or three Nones when it has no session record that can be read."""
    if "v3_sessions" not in artifact_types:
        return None, None, None
    return read_session_record(client, run_id, lambda record: (
        _report_sessions(record) if record is not None and isinstance(record.part(()), dict) else (None, None, None)))


@safe_artifact_output
def get_backtest_order_events(client: Any, run_id: str, limit: int | None = None) -> dict[str, Any]:
    """The LEAN order events of a run (#187): every submission, fill and cancellation, with
    fill price, quantity, fee and time, for cost and liquidity checks."""
    run_id = (run_id or "").strip()
    if not run_id:
        return {"error": "run_id is required", "code": "invalid_argument"}
    _, events = _read_accounting_artifacts(client, run_id, ["order_events"])
    if not isinstance(events, list):
        return {"error": f"no order events for run {run_id}", "code": "not_found"}
    cap = max(1, min(int(limit or ORDER_EVENTS_LIMIT), ORDER_EVENTS_LIMIT))
    return {"run_id": run_id, "count": len(events), "truncated": len(events) > cap, "order_events": events[:cap]}


def _read_v3_sessions(client: Any, run_id: str, artifact_types: list[str],
                      names: Iterable[str] | None = None) -> Any:
    """A version 3 run's session record: whole, or with only the lists in ``names`` filled."""
    if "v3_sessions" not in artifact_types:
        return None
    return read_session_record(client, run_id, lambda record: (
        None if record is None else record.whole() if names is None else record.part(names)))


def _strategy_lineage(client: Any, run_id: str, ir_content_hash: Any) -> dict[str, Any]:
    """Resolve only a run-bound snapshot; never substitute today's mutable spec."""
    # As text: no run stores this type today, so the column's enum has no such name, and comparing the
    # enum itself with one it doesn't have is an error in ClickHouse, not an empty answer.
    rows = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND CAST(artifact_type AS String) = 'strategy_lineage' LIMIT 1",
        parameters={"run_id": run_id},
    )
    lineage_payload = rows.result_rows[0][0] if rows.result_rows else None
    if lineage_payload is None:
        return {
            "snapshot_status": "unavailable",
            "content_hash": str(ir_content_hash or "").strip() or None,
            "missing_evidence": [
                "strategy_lineage_artifact_missing",
                "run_bound_snapshot_bytes_missing",
                "authored_evaluation_window_missing",
                "effective_runtime_override_sources_missing",
                "data_provider_window_missing",
                "frozen_data_versions",
            ],
            "exact_reproduction_available": False,
        }
    try:
        record = load_artifact(lineage_payload)
    except (ValueError, TypeError, RecursionError, ArtifactCodecError):
        return {
            "snapshot_status": "unavailable",
            "missing_evidence": ["strategy_lineage_artifact_invalid_json"],
            "exact_reproduction_available": False,
        }
    if not isinstance(record, dict):
        return {
            "snapshot_status": "unavailable",
            "missing_evidence": ["strategy_lineage_artifact_invalid_shape"],
            "exact_reproduction_available": False,
        }
    snapshot = record.get("snapshot_json")
    expected = _fixed_string(ir_content_hash) or ""
    record_missing = record.get("missing_evidence", [])
    if not isinstance(record_missing, list) or not all(isinstance(item, str) for item in record_missing):
        return {
            "snapshot_status": "unavailable",
            "missing_evidence": ["strategy_lineage_artifact_invalid_shape"],
            "exact_reproduction_available": False,
        }
    if snapshot is not None:
        actual = hashlib.sha256(str(snapshot).encode("utf-8")).hexdigest()
        if record.get("hash_algorithm") != "sha256" or record.get("hash_input") != "exact_utf8_json_bytes":
            status = "unavailable"
            missing = ["unsupported_snapshot_hash_contract"]
        elif not expected:
            status = "unavailable"
            missing = ["run_ir_content_hash_missing"]
        elif actual != expected or record.get("expected_content_hash") != expected:
            status = "hash_mismatch"
            missing = ["snapshot_hash_does_not_match_run"]
        else:
            status = "verified"
            missing = list(record_missing)
    else:
        status = str(record.get("snapshot_status") or "unavailable")
        missing = list(record_missing) or ["run_bound_ir_snapshot_missing"]
        # A producer cannot assert verification without supplying bytes that we
        # independently hash against strategy_runs.ir_content_hash.
        if status == "verified":
            status = "unavailable"
            missing = ["run_bound_ir_snapshot_missing"]
    if status != "verified":
        missing = missing if isinstance(missing, list) and all(isinstance(item, str) for item in missing) else ["strategy_lineage_artifact_invalid_shape"]
    data_versions = record.get("data_versions", {"status": "unavailable", "missing": ["frozen_data_versions"]})
    if not isinstance(data_versions, dict):
        data_versions = {"status": "unavailable", "missing": ["data_versions_evidence_invalid"]}
    data_missing = data_versions.get("missing", [])
    if not isinstance(data_missing, list) or not all(isinstance(item, str) for item in data_missing):
        data_missing = ["data_versions_evidence_invalid"]
    missing = list(dict.fromkeys(missing + data_missing))
    if data_versions.get("status") != "available" and not data_missing:
        missing.append("frozen_data_versions_unavailable")
    return {
        "snapshot_status": status,
        "ir_id": record.get("ir_id"),
        "content_hash": expected or None,
        "snapshot": snapshot if status == "verified" else None,
        "hash_algorithm": record.get("hash_algorithm"),
        "hash_input": record.get("hash_input"),
        "authored_window": record.get("authored_window") if status == "verified" else None,
        "effective_window": record.get("effective_window") if status == "verified" else None,
        "data_provider_window": record.get("data_provider_window") if status == "verified" else None,
        "missing_evidence": missing,
        "data_versions": data_versions,
        "exact_reproduction_available": status == "verified" and not missing and data_versions.get("status") == "available",
    }


def _failed_run_report(client: Any, run_id: str) -> dict[str, Any] | None:
    """The report of a run whose LEAN backtest failed (#148), or ``None`` if none was recorded.

    The worker records a failed run as artifacts only (``sigmarail_lab.run_failure``): the
    failure record as ``algorithm_log``, plus the order events and any partial version 3
    sessions. The report shows them and never any metrics.
    """
    types = client.query(
        "SELECT CAST(artifact_type AS String) FROM strategy_run_artifacts FINAL WHERE run_id = %(run_id)s",
        parameters={"run_id": run_id},
    )
    artifact_types = [str(row[0]) for row in types.result_rows]
    # The session record is the large one: it is read below, in parts.
    rows = client.query(
        "SELECT CAST(artifact_type AS String), artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND artifact_type != 'v3_sessions'",
        parameters={"run_id": run_id},
    )
    payloads: dict[str, Any] = {}
    for artifact_type, payload in rows.result_rows:
        try:
            payloads[str(artifact_type)] = load_artifact(payload)
        except (ValueError, TypeError, RecursionError, ArtifactCodecError):
            payloads[str(artifact_type)] = None
    failure = payloads.get("algorithm_log")
    if not isinstance(failure, dict) or failure.get("kind") != "sigmarail.run_failure":
        return None
    v3_sessions, _, shown = _read_report_sessions(client, run_id, artifact_types)
    order_events = payloads.get("order_events") if isinstance(payloads.get("order_events"), list) else None
    cause = failure.get("cause") or failure.get("error_message") or "unknown error"
    report: dict[str, Any] = {
        "run_id": run_id,
        "status": "failed",
        "failure": sanitize_artifact(failure),
        "metrics": None,
        "warnings": [f"The run failed and has no metrics: {cause}"],
        "warning_details": _warning_details([("run_failed", f"The run failed and has no metrics: {cause}")]),
        "artifact_refs": [{"artifact_type": t} for t in sorted(artifact_types)],
        "accounting_evidence": _accounting_summary(_v3_accounting_ledger(v3_sessions), order_events),
    }
    if v3_sessions is not None:
        report["v3_sessions"] = shown
    return report


def get_backtest_report(client: Any, run_id: str) -> dict[str, Any]:
    """LLM-friendly digest for one backtest run, built once and kept until its inputs change (#882)."""
    return cached("backtest_report", client, (run_id or "").strip(), _build_backtest_report, _keep_report)


def _keep_report(report: Any) -> bool:
    """A finished run's report is kept; an error, or a benchmark whose read failed, is not."""
    if not isinstance(report, dict) or report.get("status") not in ("completed", "failed"):
        return False
    benchmark = (report.get("metric_metadata") or {}).get("benchmark") or {}
    return benchmark.get("reason") != "benchmark_read_failed"


@safe_artifact_output
def _build_backtest_report(client: Any, run_id: str) -> dict[str, Any]:
    """Build LLM-friendly digest for one backtest run."""
    run_id = (run_id or "").strip()
    if not run_id:
        return {"error": "run_id is required", "code": "invalid_argument"}

    run_rows = client.query(
        "SELECT run_id, strategy_id, run_timestamp, period_start, period_end,"
        "       ir_id, ir_schema_version, ir_content_hash, run_type, trigger,"
        "       total_return, annual_return, sharpe_ratio, sortino_ratio, max_drawdown,"
        "       win_rate, profit_factor, total_orders, total_fees, start_equity, end_equity,"
        "       trimRight(CAST(git_commit AS Nullable(String)), '\\0') AS git_commit, git_branch, image"
        " FROM strategy_runs FINAL WHERE run_id = %(run_id)s LIMIT 1",
        parameters={"run_id": run_id},
    )
    if not run_rows.result_rows:
        failed = _failed_run_report(client, run_id)
        return failed if failed is not None else {"error": f"run not found: {run_id}", "code": "not_found"}

    run = _row_dict(run_rows.column_names, run_rows.result_rows[0])
    run["ir_content_hash"] = _fixed_string(run.get("ir_content_hash"))
    lineage = _strategy_lineage(client, run_id, run.get("ir_content_hash"))

    artifact_rows = client.query(
        "SELECT artifact_type, length(artifact_json) AS json_bytes"
        " FROM strategy_run_artifacts FINAL WHERE run_id = %(run_id)s",
        parameters={"run_id": run_id},
    )
    artifact_types = [r[0] for r in artifact_rows.result_rows]
    artifact_refs = [
        {"artifact_type": _row_dict(artifact_rows.column_names, r)["artifact_type"],
         "json_bytes": _row_dict(artifact_rows.column_names, r).get("json_bytes")}
        for r in artifact_rows.result_rows
    ]

    summary_stats: dict[str, Any] = {}
    if "summary" in artifact_types:
        sum_rows = client.query(
            "SELECT artifact_json FROM strategy_run_artifacts FINAL"
            " WHERE run_id = %(run_id)s AND artifact_type = 'summary' LIMIT 1",
            parameters={"run_id": run_id},
        )
        if sum_rows.result_rows:
            summary_stats = _parse_summary_stats(sum_rows.result_rows[0][0])

    evidence = None
    if "backtest_results" in artifact_types:
        evidence_rows = client.query(
            "SELECT artifact_json FROM strategy_run_artifacts FINAL"
            " WHERE run_id = %(run_id)s AND artifact_type = 'backtest_results' LIMIT 1",
            parameters={"run_id": run_id},
        )
        if evidence_rows.result_rows:
            try:
                evidence = sanitize_artifact(load_artifact(evidence_rows.result_rows[0][0], parse_float=str))
            except (ValueError, TypeError, RecursionError, ArtifactCodecError):
                pass
    derived = closed_trade_metrics(evidence)
    accounting_ledger, order_events = _read_accounting_artifacts(client, run_id, artifact_types)
    v3_sessions, alpha_rules, shown_sessions = _read_report_sessions(client, run_id, artifact_types)
    benchmark_index: list[tuple[Any, float]] = []
    if v3_sessions is not None:
        benchmark, benchmark_index = _v3_benchmark(client, v3_sessions, run.get("total_return"))
    else:
        benchmark = benchmark_metrics(
            evidence,
            run.get("period_start"),
            run.get("period_end"),
            run.get("total_return"),
        )
    # #1379: alpha, beta and information ratio come from the equity the run recorded at each
    # session and the benchmark captured with it, by the calculation Studio's benchmark panel
    # reads. LEAN's own statistics and its Strategy Equity chart are not used.
    statistics = run_benchmark_statistics(
        session_equity(v3_sessions),
        {day.isoformat(): level for day, level in benchmark_index},
        benchmark_return_known=benchmark["status"] == "available",
    )
    if accounting_ledger is None:
        accounting_ledger = _v3_accounting_ledger(v3_sessions)
    try:
        average_ratio = float(summary_stats.get("Profit-Loss Ratio"))
        import math
        if not math.isfinite(average_ratio):
            average_ratio = None
    except (ValueError, TypeError, OverflowError):
        average_ratio = None

    metrics = {
        "total_return": run.get("total_return"),
        "annual_return": run.get("annual_return"),
        "sharpe_ratio": run.get("sharpe_ratio"),
        "sortino_ratio": run.get("sortino_ratio"),
        "max_drawdown": run.get("max_drawdown"),
        "win_rate": run.get("win_rate"),
        "profit_factor": derived["profit_factor"],
        "average_win_loss_ratio": average_ratio,
        "closed_record_win_rate": derived["closed_record_win_rate"],
        "total_orders": run.get("total_orders"),
        "total_fees": run.get("total_fees"),
        "start_equity": run.get("start_equity"),
        "end_equity": run.get("end_equity"),
        "benchmark_return": benchmark["benchmark_return"],
        "relative_return": benchmark["relative_return"],
        "spy_return": (benchmark["benchmark_return"] if benchmark["ticker"] == "SPY" else None),
        "alpha": statistics["alpha"],
        "beta": statistics["beta"],
        "information_ratio": statistics["information_ratio"],
    }
    costs = _run_costs(accounting_ledger)
    totals = v3_cost_totals(v3_sessions)
    if totals is not None and costs.get("stated") is True:
        costs = {**costs, "totals": totals}  # ADR 0046 rule 5: each term echoed, with its totals
    price_gaps = v3_price_gaps(v3_sessions)
    assumed = v3_assumed_fills(v3_sessions)
    side_changed = v3_side_changed(v3_sessions)
    classification = v3_classification(v3_sessions)
    # #859: version 3 runs carry no accountingEvidence envelope; their session record is the evidence.
    reconciliation_input = evidence
    if not (isinstance(evidence, dict) and "accountingEvidence" in evidence) and v3_sessions is not None:
        reconciliation_input = _v3_accounting_evidence(v3_sessions) or evidence
    reconciliation = reconcile_accounting(reconciliation_input)
    accounting_summary = _accounting_summary(accounting_ledger, order_events)
    validity_warnings = _validity_warnings(
        run, artifact_types, benchmark, reconciliation, lineage, costs, price_gaps,
        # C-ACCOUNTING-V1 does not apply held splits; a version 3 run whose own record balances
        # (cash bridge and terminal marks) is not flagged for them (#859).
        accounting_summary=accounting_summary,
    )

    return {
        "run_id": run_id,
        "status": "completed",
        "quality_status": "pending_unverified",
        "data_quality_run_id": None,
        "ir_id": run.get("ir_id"),
        "period": {
            "start": str(run.get("period_start") or ""),
            "end": str(run.get("period_end") or ""),
        },
        "run_type": run.get("run_type"),
        "trigger": run.get("trigger"),
        "run_timestamp": str(run.get("run_timestamp") or ""),
        "metrics": metrics,
        "costs": costs,
        "accounting_reconciliation": reconciliation,
        "metric_metadata": {
            "profit_factor": derived,
            "win_rate": {"population": "LEAN portfolio statistics", "source": "strategy_runs.win_rate",
                         "pnl_basis": "per closing fill: realized P&L less twice that fill's fee (LEAN SecurityPortfolioModel)"},
            "closed_record_win_rate": {"population": "all closed records including zero P&L",
                                       "pnl_basis": "gross_before_fees", "source": derived["source"]},
            "average_win_loss_ratio": {"source": "summary.statistics.Profit-Loss Ratio",
                                       "definition": "LEAN average win / absolute average loss; not profit factor"},
            "total_fees": {"definition": "separate fee amount; not deducted from gross trade P&L"},
            "total_return": {"definition": "LEAN portfolio net return"},
            "benchmark": benchmark,
            "relative_return": {"definition": "same-period arithmetic excess return: portfolio total return minus benchmark total return",
                                "status": benchmark["status"]},
            # Every value of the one calculation; "unknown" says why a value is null.
            "benchmark_statistics": {**statistics, "unknown": reason_text(statistics),
                                     "definitions": BENCHMARK_STATISTIC_DEFINITIONS},
        },
        "summary_statistics_keys": sorted(summary_stats.keys()) if summary_stats else [],
        "highlights": _metric_highlights(run, summary_stats),
        "warnings": _warnings(run, artifact_types, benchmark)
                    + [warning["message"] for warning in validity_warnings],
        "validity_warnings": validity_warnings,
        "warning_details": _warning_details(
            _warning_items(run, artifact_types)
            + [(warning["code"], warning["message"]) for warning in validity_warnings]),
        "rate_definitions": RATE_DEFINITIONS,
        "artifact_refs": artifact_refs,
        "accounting_evidence": accounting_summary,
        **({"v3_sessions": shown_sessions, "trades_by_setup": v3_trades_by_setup(v3_sessions, alpha_rules)}
           if v3_sessions is not None else {}),
        **({"data_quality": {
            **({"price_gaps": price_gaps} if price_gaps is not None else {}),
            # ADR 0028 rule 4: fills the daily bar couldn't decide, assumed pessimistically.
            **({"assumed_fills": assumed} if assumed is not None else {}),
            **({"classification": classification} if classification is not None else {}),
        }} if price_gaps is not None or assumed is not None or classification is not None else {}),
        # ADR 0050 rule 3: orders the decision didn't place because their side changed.
        **({"orders_not_placed": side_changed} if side_changed and side_changed["orders"] else {}),
        "provenance": {
            "git_commit": run.get("git_commit"),
            "git_branch": run.get("git_branch"),
            "image": run.get("image"),
            "ir_schema_version": run.get("ir_schema_version"),
            "ir_content_hash": run.get("ir_content_hash"),
            "strategy_lineage": lineage,
        },
    }


@safe_artifact_output
def get_backtest_accounting(client: Any, run_id: str) -> dict[str, Any]:
    """Return compact accounting-evidence coverage for one run; never plug residuals."""
    run_id = (run_id or "").strip()
    if not run_id:
        return {"error": "run_id is required", "code": "invalid_argument"}
    rows = client.query(
        "SELECT artifact_type FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s",
        parameters={"run_id": run_id},
    )
    artifact_types = [str(row[0]) for row in rows.result_rows]
    ledger, events = _read_accounting_artifacts(client, run_id, artifact_types)
    if ledger is None and "v3_sessions" in artifact_types:
        ledger = read_session_record(client, run_id, lambda record: _v3_accounting_ledger(
            None if record is None else record.part(("orders", "sessions", "corporate_actions"))))
    return {
        "run_id": run_id,
        "accounting_evidence": _accounting_summary(ledger, events),
        "artifact_refs": [
            artifact_type for artifact_type in ("accounting_ledger", "order_events", "v3_sessions")
            if artifact_type in artifact_types
        ],
    }


@safe_artifact_output
def list_runs_by_ir_id(client: Any, ir_id: str, limit: int = 20) -> dict[str, Any]:
    ir_id = (ir_id or "").strip()
    if not ir_id:
        return {"error": "ir_id is required", "code": "invalid_argument"}
    limit = max(1, min(int(limit), 200))
    rows = client.query(
        "SELECT run_id, strategy_id, run_timestamp, period_start, period_end,"
        "       ir_id, run_type, trigger, total_return, annual_return, sharpe_ratio,"
        "       max_drawdown, trimRight(CAST(git_commit AS Nullable(String)), '\\0') AS git_commit"
        " FROM strategy_runs FINAL"
        " WHERE ir_id = %(ir_id)s"
        " ORDER BY run_timestamp DESC"
        f" LIMIT {limit}",
        parameters={"ir_id": ir_id},
    )
    return {
        "ir_id": ir_id,
        "runs": [_row_dict(rows.column_names, r) for r in rows.result_rows],
    }


@safe_artifact_output
def wait_for_backtest(
    client: Any,
    job_id: str,
    timeout_sec: int = 3600,
    poll_interval_sec: float = 5.0,
) -> dict[str, Any]:
    """Poll backtest_jobs until done/failed or timeout; return job row + report on success."""
    job_id = (job_id or "").strip()
    if not job_id:
        return {"error": "job_id is required", "code": "invalid_argument"}
    timeout_sec = max(10, min(int(timeout_sec), 86400))
    poll_interval_sec = max(1.0, min(float(poll_interval_sec), 60.0))

    deadline = time.monotonic() + timeout_sec
    last_status = None

    while time.monotonic() < deadline:
        rows = client.query(
            "SELECT job_id, ir_id, start_date, end_date, status, runner_id,"
            "       submitted_at, started_at, completed_at, error_message, lean_output_path"
            " FROM backtest_jobs FINAL WHERE job_id = %(job_id)s LIMIT 1",
            parameters={"job_id": job_id},
        )
        if not rows.result_rows:
            return {"error": f"job not found: {job_id}", "code": "not_found"}

        job = sanitize_artifact(_row_dict(rows.column_names, rows.result_rows[0]))
        status = job.get("status")
        last_status = status

        if status == "done":
            report = get_backtest_report(client, job_id)
            return {
                "job": job,
                "status": "done",
                "report": report,
            }
        if status == "failed":
            return {
                "job": job,
                "status": "failed",
                "error": job.get("error_message") or "backtest failed",
            }
        if status not in ("pending", "running"):
            return {"job": job, "status": status, "error": f"unexpected status: {status}"}

        time.sleep(poll_interval_sec)

    return {
        "error": f"timeout after {timeout_sec}s",
        "code": "timeout",
        "job_id": job_id,
        "last_status": last_status,
    }
