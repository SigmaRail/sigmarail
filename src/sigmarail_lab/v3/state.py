"""Strategy state services for the v3 runtime (ADR 0012).

State that depends on the strategy's own actions lives here, not in slot code. Rules read
it through the ``pos``, ``sym``, ``order`` and ``acct`` namespaces and never write it. It
changes only through session events, fills, order events, corporate actions and slot
effects. All prices are raw traded prices (ADR 0015). Backtests keep the book in memory;
LEAN events feed it.

Unknown values are ``None`` (ADR 0003), for example ``pos.r`` without an initial stop or
``sym.days_since_exit`` for a symbol never exited.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

ORDER_STATUSES = ("none", "submitted", "partial", "filled", "rejected", "canceled")

#: Version-1 fields per namespace (ADR 0012). Adding a field needs a new record.
POS_FIELDS = (
    "is_open", "quantity", "entry_price", "entry_date", "days_held", "last_price",
    "highest_price", "lowest_price", "return", "weight", "initial_stop", "stop", "r",
    # ADR 0040.
    "entry_setup",
)
SYM_FIELDS = ("cooldown_active", "days_since_exit", "exit_count",
              # ADR 0042.
              "price_known", "sessions_since_price")
ORDER_FIELDS = ("is_pending", "pending_quantity", "last_status", "days_since_reject")
ACCT_FIELDS = (
    "equity", "cash", "cash_pct", "buying_power", "invested_weight", "positions_count", "slots_free",
    # ADR 0033.
    "peak_equity", "drawdown", "paused",
    # ADR 0042.
    "stale_positions", "stale_weight",
)


class StateError(ValueError):
    """An event is inconsistent with the book, for example selling more than is held."""


@dataclass
class Position:
    quantity: int
    entry_price: float
    entry_date: date
    entry_session: int
    last_price: float
    highest_price: float
    lowest_price: float
    initial_stop: float | None = None
    stop: float | None = None
    #: ADR 0040: the setup of the candidate whose entry opened the position. Adds keep it;
    #: a full close removes the position and with it the setup.
    entry_setup: str | None = None


@dataclass
class OrderState:
    pending_quantity: int = 0
    last_status: str = "none"
    last_reject_session: int | None = None
    #: The setup of a pending entry order, given to the position its fill opens (ADR 0040).
    entry_setup: str | None = None


@dataclass
class SymbolState:
    exit_count: int = 0
    last_exit_session: int | None = None
    cooldown_until_session: int | None = None


@dataclass
class StateBook:
    """In-memory state for one strategy run.

    ``session`` counts completed sessions: ``begin_session`` advances it before the
    session's decisions. ``days_held`` is the number of sessions since the entry fill's
    session (0 on the fill session).
    """

    cash: float
    session: int = 0
    session_date: date | None = None
    positions: dict[str, Position] = field(default_factory=dict)
    orders: dict[str, OrderState] = field(default_factory=dict)
    symbols: dict[str, SymbolState] = field(default_factory=dict)
    last_prices: dict[str, float] = field(default_factory=dict)
    #: ADR 0042: the session of each symbol's last close, and the symbols with a close for
    #: the current data date.
    last_price_session: dict[str, int] = field(default_factory=dict)
    priced: set[str] = field(default_factory=set)
    #: ADR 0033: the decision's calendar date, the equity peak and the last paused day.
    decision_date: date | None = None
    peak_equity: float | None = None
    paused_until: date | None = None

    # ----- session and market events -------------------------------------------------

    def begin_session(self, session_date: date) -> None:
        if self.session_date is not None and session_date <= self.session_date:
            raise StateError(f"session {session_date} is not after {self.session_date}")
        self.session += 1
        self.session_date = session_date
        self.priced = set()

    def begin_decision(self, decision_date: date) -> None:
        """Update the equity peak for the decision on ``decision_date`` (ADR 0033).

        Call after the session's marks and fills. When a pause has ended, the peak restarts
        at current equity; otherwise it rises to any new high.
        """
        self.decision_date = decision_date
        equity = self.equity()
        if self.paused_until is not None and decision_date > self.paused_until:
            self.paused_until = None
            self.peak_equity = equity
        if self.peak_equity is None or equity > self.peak_equity:
            self.peak_equity = equity

    @property
    def paused(self) -> bool:
        return (self.paused_until is not None and self.decision_date is not None
                and self.decision_date <= self.paused_until)

    def pause_entries(self, days: int) -> None:
        """Pause entries for ``days`` calendar days from the decision date; no change while paused."""
        if self.decision_date is None:
            raise StateError("pause_entries needs a decision date")
        if not self.paused:
            self.paused_until = self.decision_date + timedelta(days=int(days))

    def drawdown(self) -> float | None:
        if not self.peak_equity or self.peak_equity <= 0:
            return None
        return (self.peak_equity - self.equity()) / self.peak_equity

    def mark(self, symbol: str, close: float) -> None:
        """Record a completed session's raw close."""
        if not (close > 0 and math.isfinite(close)):
            raise StateError(f"{symbol}: close must be a positive number, got {close!r}")
        self.last_prices[symbol] = close
        self.last_price_session[symbol] = self.session
        self.priced.add(symbol)
        pos = self.positions.get(symbol)
        if pos is not None:
            pos.last_price = close
            pos.highest_price = max(pos.highest_price, close)
            pos.lowest_price = min(pos.lowest_price, close)

    def dividend(self, symbol: str, amount_per_share: float) -> float:
        """Credit cash for a cash dividend on the held quantity; returns the credit."""
        pos = self.positions.get(symbol)
        credit = (pos.quantity * amount_per_share) if pos else 0.0
        self.cash += credit
        return credit

    def split(self, symbol: str, ratio: float) -> None:
        """Apply a split of ``ratio`` new shares per old share to quantity and prices."""
        if not ratio > 0:
            raise StateError(f"{symbol}: split ratio must be positive")
        pos = self.positions.get(symbol)
        if pos is not None:
            new_qty = pos.quantity * ratio
            if abs(new_qty - round(new_qty)) > 1e-9:
                raise StateError(f"{symbol}: split leaves a fractional quantity {new_qty}")
            pos.quantity = int(round(new_qty))
            for name in ("entry_price", "last_price", "highest_price", "lowest_price"):
                setattr(pos, name, getattr(pos, name) / ratio)
            for name in ("initial_stop", "stop"):
                value = getattr(pos, name)
                if value is not None:
                    setattr(pos, name, value / ratio)
        if symbol in self.last_prices:
            self.last_prices[symbol] /= ratio
        order = self.orders.get(symbol)
        if order is not None and order.pending_quantity:
            order.pending_quantity = int(round(order.pending_quantity * ratio))

    # ----- order events ---------------------------------------------------------------

    def _order(self, symbol: str) -> OrderState:
        return self.orders.setdefault(symbol, OrderState())

    def order_submitted(self, symbol: str, quantity: int, entry_setup: str | None = None) -> None:
        """Record a submitted order. ``entry_setup`` names the setup of an order that opens a
        position (ADR 0040); the fill that opens the position takes it."""
        if quantity == 0:
            raise StateError(f"{symbol}: an order needs a non-zero quantity")
        order = self._order(symbol)
        order.pending_quantity = int(quantity)
        order.last_status = "submitted"
        order.entry_setup = entry_setup if symbol not in self.positions else None

    def order_rejected(self, symbol: str) -> None:
        order = self._order(symbol)
        order.pending_quantity = 0
        order.last_status = "rejected"
        order.last_reject_session = self.session
        order.entry_setup = None

    def order_canceled(self, symbol: str) -> None:
        order = self._order(symbol)
        order.pending_quantity = 0
        order.last_status = "canceled"
        order.entry_setup = None

    def fill(self, symbol: str, quantity: int, price: float, fee: float = 0.0) -> None:
        """Apply a fill of ``quantity`` shares (negative sells) at a raw ``price``."""
        if quantity == 0:
            return
        order = self._order(symbol)
        remaining = order.pending_quantity - quantity
        if order.pending_quantity and (remaining * order.pending_quantity) < 0:
            raise StateError(f"{symbol}: fill {quantity} exceeds pending {order.pending_quantity}")
        order.pending_quantity = remaining if order.pending_quantity else 0
        order.last_status = "partial" if order.pending_quantity else "filled"
        self.cash -= quantity * price + fee
        pos = self.positions.get(symbol)
        if pos is None:
            if quantity < 0:
                raise StateError(f"{symbol}: sell of {-quantity} with no position (long only)")
            self.positions[symbol] = Position(
                quantity=quantity, entry_price=price, entry_date=self.session_date,
                entry_session=self.session, last_price=price, highest_price=price, lowest_price=price,
                entry_setup=order.entry_setup,
            )
            order.entry_setup = None
            return
        new_qty = pos.quantity + quantity
        if new_qty < 0:
            raise StateError(f"{symbol}: sell of {-quantity} exceeds held {pos.quantity}")
        if quantity > 0:
            pos.entry_price = (pos.entry_price * pos.quantity + price * quantity) / new_qty
        pos.quantity = new_qty
        if new_qty == 0:
            self._close(symbol)

    def _close(self, symbol: str) -> None:
        del self.positions[symbol]
        sym = self.symbols.setdefault(symbol, SymbolState())
        sym.exit_count += 1
        sym.last_exit_session = self.session

    # ----- slot effects ---------------------------------------------------------------

    def set_stop(self, symbol: str, price: float) -> None:
        pos = self.positions.get(symbol)
        if pos is None:
            raise StateError(f"{symbol}: set_stop needs an open position")
        if pos.initial_stop is None:
            pos.initial_stop = price
        pos.stop = price

    def cooldown(self, symbol: str, sessions: int) -> None:
        sym = self.symbols.setdefault(symbol, SymbolState())
        sym.cooldown_until_session = self.session + int(sessions)

    # ----- reads ----------------------------------------------------------------------

    def price_known(self, symbol: str) -> bool:
        """ADR 0042: the symbol has a close for the current data date."""
        return symbol in self.priced

    def stale_holdings(self) -> list[str]:
        """Held symbols without a close for the current data date (ADR 0042)."""
        return sorted(s for s in self.positions if s not in self.priced)

    def position_value(self) -> float:
        return sum(p.quantity * p.last_price for p in self.positions.values())

    def equity(self) -> float:
        return self.cash + self.position_value()

    def namespaces(self, symbol: str, *, max_positions: int | None) -> dict[tuple[str, str], Any]:
        """Values for the ``pos``, ``sym``, ``order`` and ``acct`` namespaces of one symbol."""
        equity = self.equity()
        values: dict[tuple[str, str], Any] = {}
        pos = self.positions.get(symbol)
        if pos is None:
            values.update({("pos", f): None for f in POS_FIELDS})
            values[("pos", "is_open")] = False
            values[("pos", "quantity")] = 0
            values[("pos", "weight")] = 0.0
        else:
            risk = pos.entry_price - pos.initial_stop if pos.initial_stop is not None else None
            values.update({
                ("pos", "is_open"): True,
                ("pos", "quantity"): pos.quantity,
                ("pos", "entry_price"): pos.entry_price,
                ("pos", "entry_date"): pos.entry_date.isoformat() if pos.entry_date else None,
                ("pos", "days_held"): self.session - pos.entry_session,
                ("pos", "last_price"): pos.last_price,
                ("pos", "highest_price"): pos.highest_price,
                ("pos", "lowest_price"): pos.lowest_price,
                ("pos", "return"): pos.last_price / pos.entry_price - 1.0,
                ("pos", "weight"): (pos.quantity * pos.last_price / equity) if equity > 0 else None,
                ("pos", "initial_stop"): pos.initial_stop,
                ("pos", "stop"): pos.stop,
                ("pos", "r"): ((pos.last_price - pos.entry_price) / risk) if risk else None,
                ("pos", "entry_setup"): pos.entry_setup,
            })
        sym = self.symbols.get(symbol, SymbolState())
        values[("sym", "cooldown_active")] = (
            sym.cooldown_until_session is not None and self.session < sym.cooldown_until_session
        )
        values[("sym", "days_since_exit")] = (
            None if sym.last_exit_session is None else self.session - sym.last_exit_session
        )
        values[("sym", "exit_count")] = sym.exit_count
        last_priced = self.last_price_session.get(symbol)
        values[("sym", "price_known")] = symbol in self.priced
        values[("sym", "sessions_since_price")] = (
            0 if symbol in self.priced else None if last_priced is None else self.session - last_priced
        )
        order = self.orders.get(symbol, OrderState())
        values[("order", "is_pending")] = order.pending_quantity != 0
        values[("order", "pending_quantity")] = order.pending_quantity
        values[("order", "last_status")] = order.last_status
        values[("order", "days_since_reject")] = (
            None if order.last_reject_session is None else self.session - order.last_reject_session
        )
        count = len(self.positions)
        values.update({
            ("acct", "equity"): equity,
            ("acct", "cash"): self.cash,
            ("acct", "cash_pct"): (self.cash / equity) if equity > 0 else None,
            # Version 1 is long only in one cash account (ADR 0011).
            ("acct", "buying_power"): self.cash,
            ("acct", "invested_weight"): (self.position_value() / equity) if equity > 0 else None,
            ("acct", "positions_count"): count,
            ("acct", "slots_free"): None if max_positions is None else max(max_positions - count, 0),
            ("acct", "peak_equity"): self.peak_equity,
            ("acct", "drawdown"): self.drawdown(),
            ("acct", "paused"): self.paused,
            # ADR 0042: holdings without a close are valued at their last known close.
            ("acct", "stale_positions"): len(self.stale_holdings()),
            ("acct", "stale_weight"): (
                sum(self.positions[s].quantity * self.positions[s].last_price for s in self.stale_holdings()) / equity
                if equity > 0 else None
            ),
        })
        return values
