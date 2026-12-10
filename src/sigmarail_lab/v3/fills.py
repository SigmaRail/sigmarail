"""Daily-bar fills of resting session orders (ADR 0028 rule 4). Pure Python: the LEAN fill
model and the tests call it.

An order rests for one session D and is judged on D's bar alone. Prices are raw (0015).
A fill is ``assumed`` when the bar can't say whether it happened, and rule 4 decides it
pessimistically; the trace and the report flag every assumed fill. Stated costs and
slippage (0007, later 0046) apply on top of the price returned here.

Buy orders:

* ``stop``: fills when ``high >= stop``, at ``max(open, stop)``.
* ``stop_limit``: no fill when ``open > limit``; otherwise as a ``stop``. The fill is then at
  most the limit, because both the open and the stop are. ``stop_limit_miss`` says why one
  didn't fill: the high stayed below the stop, or the open was above the limit (#815).

A fill at the open (``Fill.at_open``: the open already met the order, a gap) says so in its
reason; a fill during the session says which of the high or low reached the price (#817).
* ``limit`` for the ``day``: fills when ``low <= limit``, at ``min(open, limit)``.

Sell orders:

* ``limit`` for the ``day``: fills when ``high >= limit``, at ``max(open, limit)``.
* a resting ``stop`` (an attached stop, rule 3): fills when ``low <= stop``, at
  ``min(open, stop)``.

Two orders whose order the bar can't tell:

* **An attached stop in its entry bar.** When the entry fills at the open, or the bar closes
  below the stop, the stop fills. Whether the entry filled at the open is the entry's own
  judgement (``Fill.at_open``), not a comparison of its cost-adjusted price with the open (#248).
  When a buy ``limit`` entry fills during the session, the price fell through the limit before
  it could reach a stop below it, so the stop fills as a known fill. When a buy ``stop`` or
  ``stop_limit`` entry fills during the session and the low reaches the stop but the close
  doesn't, the order is unknown and the stop is assumed to fill (amended 2026-12-09, #818).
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


def _reached(price: float, at_open: bool, *, gap: str, during: str) -> Fill:
    # #817: a gap fill is at the open, not at the price the high or low reached.
    return Fill(price, reason=gap if at_open else during, at_open=at_open)


def buy_stop(stop: float, bar: DailyBar) -> Fill | None:
    if bar.high >= stop:
        return _reached(max(bar.open, stop), bar.open >= stop,
                        gap="the open was at or above the stop, so it filled at the open",
                        during="the high reached the stop")
    return None


StopLimitMiss = Literal["never_triggered", "gapped_past_limit"]


def stop_limit_miss(stop: float, limit: float, bar: DailyBar) -> tuple[StopLimitMiss, str] | None:
    """Why a buy ``stop_limit`` didn't fill on ``bar``, read from the bar: ``never_triggered``
    (the high stayed below the stop) or ``gapped_past_limit`` (the open was above the limit, so the
    stop was passed at a price it may not pay), with the reason in words. ``None`` when it fills."""
    if limit < stop:
        raise ValueError(f"a stop-limit's limit {limit} is below its stop {stop}")
    if bar.open > limit:
        return "gapped_past_limit", f"the open {bar.open:g} was above the limit {limit:g}"
    if bar.high < stop:
        return "never_triggered", f"the high {bar.high:g} stayed below the stop {stop:g}"
    return None


def buy_stop_limit(stop: float, limit: float, bar: DailyBar) -> Fill | None:
    if stop_limit_miss(stop, limit, bar) is not None:
        return None
    return buy_stop(stop, bar)


def limit_day(side: Side, limit: float, bar: DailyBar) -> Fill | None:
    if side == "buy" and bar.low <= limit:
        return _reached(min(bar.open, limit), bar.open <= limit,
                        gap="the open was at or below the limit, so it filled at the open",
                        during="the low reached the limit")
    if side == "sell" and bar.high >= limit:
        return _reached(max(bar.open, limit), bar.open >= limit,
                        gap="the open was at or above the limit, so it filled at the open",
                        during="the high reached the limit")
    return None


def sell_stop(stop: float, bar: DailyBar) -> Fill | None:
    if bar.low <= stop:
        return _reached(min(bar.open, stop), bar.open <= stop,
                        gap="the open was at or below the stop, so it filled at the open",
                        during="the low reached the stop")
    return None


ENTRY_ORDER_TYPES = ("moo", "limit_day", "stop_day", "stop_limit_day")


def attached_stop_in_entry_bar(stop: float, entry_at_open: bool, bar: DailyBar,
                               entry_order_type: str | None) -> Fill | None:
    """The protective stop attached to an entry, judged on the bar the entry filled in.

    ``entry_at_open`` comes from the entry's fill judgement (``Fill.at_open``, or a market-on-open
    order): the recorded fill price includes slippage, so it can't be compared with the open.
    ``entry_order_type`` is the entry's order type (``ENTRY_ORDER_TYPES``). A buy ``limit``
    filled during the session came before a low through a stop below it, because the price
    reached the limit on its way down; an attached stop at or above the limit is marketable
    once the entry fills. So only a ``stop`` or ``stop_limit`` entry leaves the order unknown
    (ADR 0028 rule 4, amended #818). The price is the same either way; only ``assumed`` differs.
    ``None`` is an entry of unknown type (an order with no record, #224): like a ``stop``
    entry, it leaves the order unknown.
    """
    if entry_order_type is not None and entry_order_type not in ENTRY_ORDER_TYPES:
        raise ValueError(f"unknown entry order type {entry_order_type!r}; expected one of {ENTRY_ORDER_TYPES}")
    if bar.low > stop:
        return None
    if entry_at_open:
        # The entry filled first, at the open; the rest of the bar came after it.
        return Fill(min(bar.open, stop), reason="the entry filled at the open and the low reached the stop")
    if bar.close < stop:
        return Fill(stop, reason="the bar closed below the stop after the entry")
    if entry_order_type == "limit_day":
        return Fill(stop, reason="a limit entry filled during the session before the low reached the stop below it")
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


__all__ = ["DailyBar", "ENTRY_ORDER_TYPES", "Fill", "StopLimitMiss", "attached_stop_in_entry_bar", "buy_stop", "buy_stop_limit",
           "limit_day", "sell_stop", "sell_stop_and_limit", "stop_limit_miss"]
