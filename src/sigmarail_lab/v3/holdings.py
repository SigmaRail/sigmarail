"""The shares LEAN holds of each subscribed ticker, without asking it for each one every session.

A run subscribes every ticker it could hold, often thousands, and holds a few; each answer from
LEAN's portfolio costs a call into .NET (#1669). In a backtest shares start only with an order's
fill, and LEAN reports each fill's event, so a ticker neither held nor with an event since the last
reading still has the position read then. Live the broker's account can change by itself, so this
is for backtests only.

This module imports nothing from LEAN.
"""

from __future__ import annotations

from bisect import insort
from collections.abc import Callable, Iterable

from sigmarail_lab.v3.decision import Position


class Holdings:
    """Every ticker's position, read again only where it can have changed."""

    def __init__(self, tickers: Iterable[str], read: Callable[[str], Position]):
        self._read = read
        self._positions: dict[str, Position] = {}
        self._held: set[str] = set()
        self._order = list(tickers)
        self._changed = set(self._order)

    def changed(self, ticker: str) -> None:
        """An order of ``ticker`` had an event."""
        if ticker in self._positions:
            self._changed.add(ticker)

    def add(self, ticker: str) -> None:
        """A ticker subscribed during the run, in its place among the sorted others."""
        insort(self._order, ticker)
        self._positions = {t: self._positions.get(t) for t in self._order}
        self._changed.add(ticker)

    def remove(self, ticker: str) -> None:
        """A ticker no longer subscribed."""
        self._order.remove(ticker)
        self._positions.pop(ticker, None)
        self._held.discard(ticker)
        self._changed.discard(ticker)

    def positions(self) -> dict[str, Position]:
        """Every ticker's position now, in the tickers' order."""
        if not self._positions:
            self._positions = dict.fromkeys(self._order)
        for ticker in self._held | self._changed:
            self._positions[ticker] = position = self._read(ticker)
            (self._held.add if position.quantity else self._held.discard)(ticker)
        self._changed = set()
        return dict(self._positions)

    def held(self) -> list[str]:
        """The tickers held now, in the tickers' order."""
        self.positions()
        return [ticker for ticker in self._order if ticker in self._held]


__all__ = ["Holdings"]
