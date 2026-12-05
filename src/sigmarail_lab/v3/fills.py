"""Daily-bar fills of resting session orders (ADR 0028 rule 4). Pure Python: the LEAN fill
model and the tests call it.

An order rests for one session D and is judged on D's bar alone. Prices are raw (0015).
A fill is ``assumed`` when the bar can't say whether it happened, and rule 4 decides it
pessimistically; the trace and the report flag every assumed fill. Stated costs and
slippage (0007, later 0046) apply on top of the price returned here.

Buy orders:

* ``stop``: fills when ``high >= stop``, at ``max(open, stop)``.
* ``stop_limit``: no fill when ``open > limit``; otherwise as a ``stop``. The fill is then at
  most the limit, because both the open and the stop are.
* ``limit`` for the ``day``: fills when ``low <= limit``, at ``min(open, limit)``.

Sell orders:

* ``limit`` for the ``day``: fills when ``high >= limit``, at ``max(open, limit)``.
* a resting ``stop`` (an attached stop, rule 3): fills when ``low <= stop``, at
  ``min(open, stop)``.

Two orders whose order the bar can't tell:

* **An attached stop in its entry bar.** When the entry fills at the open, or the bar closes
  below the stop, the stop fills. Whether the entry filled at the open is the entry's own
  judgement (``Fill.at_open``), not a comparison of its cost-adjusted price with the open (#248). When the entry fills during the session and the low reaches
  the stop but the close doesn't, the order is unknown and the stop is assumed to fill.
* **A sell stop and a sell limit in one bar.** When both are reached, the stop is assumed to
  fill first, unless the open already decides it: an open at or below the stop fills the stop,
  an open at or above the limit fills the limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class DailyBar:
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Fill:
    price: float
    #: The bar can't say whether this fill happened; rule 4 assumes it did.
    assumed: bool = False
    #: Why, for the trace.
    reason: str = ""
    #: The fill is at the bar's open: the open already met the order (before any slippage or costs).
    at_open: bool = False


Side = Literal["buy", "sell"]


def buy_stop(stop: float, bar: DailyBar) -> Fill | None:
    if bar.high >= stop:
        return Fill(max(bar.open, stop), reason="the high reached the stop", at_open=bar.open >= stop)
    return None


def buy_stop_limit(stop: float, limit: float, bar: DailyBar) -> Fill | None:
    if limit < stop:
        raise ValueError(f"a stop-limit's limit {limit} is below its stop {stop}")
    if bar.open > limit:
        return None  # it gapped through the limit
    return buy_stop(stop, bar)


def limit_day(side: Side, limit: float, bar: DailyBar) -> Fill | None:
    if side == "buy" and bar.low <= limit:
        return Fill(min(bar.open, limit), reason="the low reached the limit", at_open=bar.open <= limit)
    if side == "sell" and bar.high >= limit:
        return Fill(max(bar.open, limit), reason="the high reached the limit", at_open=bar.open >= limit)
    return None


def sell_stop(stop: float, bar: DailyBar) -> Fill | None:
    if bar.low <= stop:
        return Fill(min(bar.open, stop), reason="the low reached the stop", at_open=bar.open <= stop)
    return None


def attached_stop_in_entry_bar(stop: float, entry_at_open: bool, bar: DailyBar) -> Fill | None:
    """The protective stop attached to an entry, judged on the bar the entry filled in.

    ``entry_at_open`` comes from the entry's fill judgement (``Fill.at_open``, or a market-on-open
    order): the recorded fill price includes slippage, so it can't be compared with the open.
    """
    if bar.low > stop:
        return None
    if entry_at_open:
        # The entry filled first, at the open; the rest of the bar came after it.
        return Fill(min(bar.open, stop), reason="the entry filled at the open and the low reached the stop")
    if bar.close < stop:
        return Fill(stop, reason="the bar closed below the stop after the entry")
    return Fill(stop, assumed=True,
                reason="the entry filled during the session and the low reached the stop; which came first is "
                       "unknown, so the stop is assumed to fill")


def sell_stop_and_limit(stop: float, limit: float, bar: DailyBar) -> tuple[Literal["stop", "limit"], Fill] | None:
    """A position's resting sell stop and sell limit on one bar: which fills, and at what price."""
    stop_fill, limit_fill = sell_stop(stop, bar), limit_day("sell", limit, bar)
    if stop_fill is None and limit_fill is None:
        return None
    if limit_fill is None:
        return "stop", stop_fill
    if stop_fill is None:
        return "limit", limit_fill
    if bar.open <= stop:
        return "stop", Fill(bar.open, reason="the open was at or below the stop")
    if bar.open >= limit:
        return "limit", Fill(bar.open, reason="the open was at or above the limit")
    return "stop", Fill(stop, assumed=True,
                        reason="the bar reached both the stop and the limit; which came first is unknown, so the "
                               "stop is assumed to fill first")


__all__ = ["DailyBar", "Fill", "attached_stop_in_entry_bar", "buy_stop", "buy_stop_limit", "limit_day", "sell_stop",
           "sell_stop_and_limit"]
