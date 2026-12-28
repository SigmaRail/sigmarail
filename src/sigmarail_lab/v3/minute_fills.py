"""Paper fills on one-minute bars (ADR 0150 rule 3, #1579). Pure Python: the LEAN fill model and
the tests call it.

:class:`SessionMinutes` keeps the session's minutes, and :func:`judge` says which of them fills a
waiting order. The prices are those of :mod:`sigmarail_lab.v3.fills`, applied to each minute in
turn, so an earlier minute wins. A minute counts for an order only when it starts at or after the
order was placed; an order whose placed time isn't known fills nothing.

* **Market at the open**, and a plain market order: the open of the first minute that counts.
* **Market at the close:** the close of the session's last minute, else, once the session is
  over, of the last minute that counts.
* **Stop, limit, stop-limit:** the daily rules, minute by minute. A stop-limit whose first minute
  opens above its limit is done for the day, as in a backtest.
* **A sell stop and a sell limit of one position:** ``fills.sell_stop_and_limit`` decides a minute
  that reaches both. The one that loses waits for a later minute.

A bar is anything with ``ticker``, ``start`` and ``end`` (with time zones), ``open``, ``high``,
``low`` and ``close``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sigmarail_lab.v3 import fills

MINUTE = timedelta(minutes=1)
PROTECTIVE_STOP = "protective_stop"
#: Orders that take the first minute's open.
OPEN_TYPES = ("moo", "market")
#: Orders with one try: whatever that minute gives, they aren't offered another.
ONE_TRY_TYPES = (*OPEN_TYPES, "moc")


class SessionMinutes:
    """One session's one-minute bars by ticker, oldest first.

    One thread adds and another reads, so what a reader gets is never changed, only replaced."""

    def __init__(self) -> None:
        self._open: datetime | None = None
        self.close: datetime | None = None
        #: The session's last bar has been waited for, and no other comes.
        self.over = False
        self._bars: dict[str, tuple[Any, ...]] = {}

    def add(self, bars: Iterable[Any], *, session_open: datetime, session_close: datetime) -> None:
        """Keep the bars that are one minute of this session; a new session drops the last one's.
        A minute already here stays as it was, since orders may have filled on it."""
        if session_open != self._open:
            self._bars, self.over = {}, False
            self._open, self.close = session_open, session_close
        for bar in bars:
            known = self._bars.get(bar.ticker, ())
            if (bar.end - bar.start == MINUTE and session_open <= bar.start and bar.end <= session_close
                    and all(bar.start != other.start for other in known)):
                self._bars[bar.ticker] = tuple(sorted((*known, bar), key=lambda each: each.start))

    def end(self) -> None:
        self.over = True

    def of(self, ticker: str) -> tuple[Any, ...]:
        return self._bars.get(ticker, ())


@dataclass(frozen=True)
class Waiting:
    """An order as the minute rules see it."""

    kind: str
    side: fills.Side
    placed_at: datetime | None
    stop: float | None = None
    limit: float | None = None
    #: The start of the last minute it was offered, whether or not it got shares there.
    tried: datetime | None = None
    #: The start of the last minute it filled in.
    filled: datetime | None = None
    #: Whether it still waits at the broker.
    open: bool = True

    def counts(self, minute) -> bool:
        return self.placed_at is not None and minute.start >= self.placed_at

    def may_fill(self, minute) -> bool:
        if not self.open or not self.counts(minute):
            return False
        if self.tried is None:
            return True
        # A filled order's rest expires, except a stop's, which goes on guarding what is held.
        done = self.kind in ONE_TRY_TYPES or (self.filled is not None and self.kind != PROTECTIVE_STOP)
        return not done and minute.start > self.tried


def _day(minutes: Sequence[Any]) -> fills.DailyBar:
    return fills.DailyBar(float(minutes[0].open), max(float(m.high) for m in minutes),
                          min(float(m.low) for m in minutes), float(minutes[-1].close))


def _sell_beside(order: Waiting, others: Sequence[Waiting], minute) -> tuple[fills.Fill | None, bool]:
    """A position's sell stop or sell limit in one minute, beside its ``others`` of the other
    kind: its fill, and whether it must wait for one of them to fill in that minute first."""
    bar, is_stop = _day([minute]), order.kind == PROTECTIVE_STOP
    fill = fills.sell_stop(order.stop, bar) if is_stop else fills.limit_day("sell", order.limit, bar)
    for other in others:
        if other.filled == minute.start:
            return None, False  # the other took this minute
        if not other.may_fill(minute):
            continue
        stop, limit = (order.stop, other.limit) if is_stop else (other.stop, order.limit)
        decided = fills.sell_stop_and_limit(stop, limit, bar)
        if decided is None:
            continue
        if (decided[0] == "stop") != is_stop:
            return None, True
        fill = decided[1]
    return fill, False


def judge(order: Waiting, minutes: Sequence[Any], *, others: Sequence[Waiting] = (),
          session_close: datetime | None = None, over: bool = False) -> tuple[fills.Fill, Any] | None:
    """The order's next fill and the minute it comes from, or ``None``. ``others`` are the same
    position's sell limits when the order is its stop, and its stop when it is a sell limit."""
    ahead = [minute for minute in minutes if order.may_fill(minute)]
    if not ahead:
        return None
    if order.kind in OPEN_TYPES:
        return fills.Fill(float(ahead[0].open), at_open=True), ahead[0]
    if order.kind == "moc":
        last = ahead[-1]
        return (fills.Fill(float(last.close)), last) if over or last.end == session_close else None
    if order.kind == "stop_limit_day":
        first = next(minute for minute in minutes if order.counts(minute))
        if first.open > order.limit:
            return None
    for minute in ahead:
        bar, wait, fill = _day([minute]), False, None
        if order.kind == "stop_day":
            fill = fills.buy_stop(order.stop, bar)
        elif order.kind == "stop_limit_day":
            fill = fills.buy_stop_limit(order.stop, order.limit, bar)
        elif order.kind == "limit_day" and order.side == "buy":
            fill = fills.limit_day("buy", order.limit, bar)
        elif order.kind in ("limit_day", PROTECTIVE_STOP):
            fill, wait = _sell_beside(order, others, minute)
        if wait:
            return None  # a later minute may not fill before the other order has filled in this one
        if fill is not None:
            return fill, minute
    return None


def stop_limit_miss(order: Waiting, minutes: Sequence[Any]) -> dict[str, Any] | None:
    """Why a stop-limit didn't fill on the minutes that count, as a backtest records it from the
    day's bar (#815). ``None`` when no minute counts, or one could have filled it."""
    counted = [minute for minute in minutes if order.counts(minute)]
    if not counted:
        return None
    day = _day(counted)
    opened, miss = day.open, fills.stop_limit_miss(order.stop, order.limit, day)
    if miss is None:
        # The day's bar would have filled it, but each minute that reached the stop opened above the limit.
        for minute in counted:
            bar = _day([minute])
            found = fills.stop_limit_miss(order.stop, order.limit, bar)
            if found is None:
                return None
            if miss is None and found[0] == "gapped_past_limit":
                opened, miss = bar.open, found
    if miss is None:
        return None
    return {"outcome": miss[0], "reason": miss[1], "open": opened, "high": day.high,
            "stop": order.stop, "limit": order.limit}


__all__ = ["MINUTE", "SessionMinutes", "Waiting", "judge", "stop_limit_miss"]
