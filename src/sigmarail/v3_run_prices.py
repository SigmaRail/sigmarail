"""The bars and corporate actions of a backtest's capture files, many dates to a statement (ADR 0159).

They are LEAN's: the rows, the scaling and the rounding are those of the engine's ClickHouse
provider, so a decision reads the same prices from a run's files as from LEAN. That is where they
differ from a paper deployment's (``sigmarail.v3_capture.bar_rows`` and ``action_rows``), whose
shape they have:

* an unknown open, high or low is the close, and ``closeunadj`` is rounded to four decimals;
* an action without a value isn't an event, and a dividend is restated by every split listed
  after its own ex-date, however late.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from math import prod
from typing import Any

BAR_TABLE = "daily_prices"
BAR_FIELDS = ("open", "high", "low", "closeunadj", "volume")
#: LEAN stores a daily price as a whole number of ten-thousandths.
PRICE_SCALE = 10_000


def _days(values: Iterable[str]) -> list[date]:
    return [date.fromisoformat(day) for day in values]


def run_bar_rows(tickers_by_date: Mapping[str, Iterable[str]], *, client: Any) -> dict[str, dict[str, Any]]:
    """``{date: {ticker: bar}}``: the as-traded bar of each date's tickers, ``None`` for one
    without a bar that day. A bar is ``{open, high, low, closeunadj, volume}``."""
    bars: dict[str, dict[str, Any]] = {day: dict.fromkeys(tickers) for day, tickers in tickers_by_date.items()}
    wanted = sorted({ticker for tickers in bars.values() for ticker in tickers})
    if not wanted:
        return bars
    result = client.query(
        "SELECT toString(date), ticker, toInt64(round(ifNull(open, close) * k * 10000)), "
        "toInt64(round(ifNull(high, close) * k * 10000)), toInt64(round(ifNull(low, close) * k * 10000)), "
        "toInt64(round(closeunadj * 10000)), toUInt64(round(volume / k)) "
        "FROM (SELECT date, ticker, open, high, low, close, volume, closeunadj, closeunadj / close AS k "
        f"FROM {BAR_TABLE} FINAL WHERE date IN {{days:Array(Date)}} AND ticker IN {{tickers:Array(String)}} "
        "AND close > 0 AND closeunadj > 0 AND volume IS NOT NULL)",
        parameters={"days": _days(bars), "tickers": wanted},
    )
    for day, ticker, *prices, volume in result.result_rows:
        if ticker in bars[day]:
            bars[day][ticker] = dict(zip(BAR_FIELDS, (*(p / PRICE_SCALE for p in prices), float(volume)), strict=True))
    return bars


def run_action_rows(tickers_by_date: Mapping[str, Iterable[str]], sessions: list[str], *,
                    client: Any) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """``{date: {ticker: [{action, value}, ...]}}``: the dividends and splits of each date's tickers
    that take effect at the date's session. A ticker with none is absent.

    ``sessions`` are the ascending sessions the dates are from. An action takes effect at the first
    session on or after its own date, so one dated on a holiday is the next session's. A dividend's
    ``value`` is cash per share held on its ex-date; a split's is its ratio (2 for 2-for-1).
    """
    wanted = {day: set(tickers) for day, tickers in tickers_by_date.items()}
    actions: dict[str, dict[str, list[dict[str, Any]]]] = {day: {} for day in wanted}
    tickers = sorted(set().union(*wanted.values())) if wanted else []
    if not tickers:
        return actions
    first = min(wanted)
    place = bisect_left(sessions, first)
    # Without an earlier session only the first date's own rows count, as in a paper file.
    condition, after = ("date > {after:Date}", sessions[place - 1]) if place else ("date >= {after:Date}", first)
    result = client.query(
        "SELECT ticker, toString(date), toString(action), toString(value) FROM actions FINAL "
        "WHERE ticker IN {tickers:Array(String)} AND action IN ('dividend', 'split') "
        f"AND value IS NOT NULL AND value > 0 AND {condition} "
        "GROUP BY ticker, date, action, value",
        parameters={"tickers": tickers, "after": date.fromisoformat(after)},
    )
    events = sorted((ticker, day, action, Decimal(value)) for ticker, day, action, value in result.result_rows)
    splits: dict[str, list[tuple[str, Decimal]]] = {}
    for ticker, day, action, value in events:
        if action == "split":
            splits.setdefault(ticker, []).append((day, value))
    for ticker, day, action, value in events:
        place = bisect_left(sessions, day)
        session = sessions[place] if place < len(sessions) else None
        if ticker not in wanted.get(session, ()):
            continue
        if action == "dividend":
            value *= prod((ratio for split, ratio in splits.get(ticker, ()) if split > day), start=Decimal(1))
        actions[session].setdefault(ticker, []).append({"action": action, "value": float(value)})
    return actions


def next_session_splits(tickers_by_date: Mapping[str, Iterable[str]], sessions: list[str], *,
                        client: Any) -> dict[str, dict[str, float]]:
    """``{date: {ticker: ratio}}``: the splits of each date's tickers that take effect at the session
    after it, the one a decision before the open works in. A ticker with none is absent.

    ``sessions`` go one further than the last date. A split is known before the session it takes
    effect at, so a decision may read it.
    """
    shifted: dict[str, str] = {}
    for day in tickers_by_date:
        place = bisect_right(sessions, day)
        if place < len(sessions):
            shifted[sessions[place]] = day
    actions = run_action_rows({after: tickers_by_date[day] for after, day in shifted.items()}, sessions, client=client)
    splits: dict[str, dict[str, float]] = {day: {} for day in tickers_by_date}
    for after, by_ticker in actions.items():
        for ticker, events in by_ticker.items():
            ratios = [event["value"] for event in events if event["action"] == "split"]
            if ratios:
                splits[shifted[after]][ticker] = prod(ratios)
    return splits


__all__ = ["BAR_FIELDS", "BAR_TABLE", "next_session_splits", "run_action_rows", "run_bar_rows"]
