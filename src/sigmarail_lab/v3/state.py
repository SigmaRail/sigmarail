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
from fractions import Fraction
from typing import Any

from .decision import split_shares

ORDER_STATUSES = ("none", "submitted", "partial", "filled", "rejected", "canceled")

#: Version-1 fields per namespace (ADR 0012). Adding a field needs a new record.
POS_FIELDS = (
    "is_open", "quantity", "entry_price", "entry_date", "days_held", "last_price",
    "highest_price", "lowest_price", "return", "weight", "initial_stop", "stop", "r",
    # ADR 0040.
    "entry_setup",
    # ADR 0044.
    "entry_count", "first_entry_price", "last_entry_price", "sessions_since_entry", "last_entry_setup",
    # ADR 0091.
    "open_risk",
    # ADR 0092.
    "trim_count", "first_entry_quantity", "last_entry_quantity", "peak_quantity",
)
SYM_FIELDS = ("cooldown_active", "days_since_exit", "exit_count",
              # ADR 0042.
              "price_known", "sessions_since_price",
              # ADR 0091.
              "last_trade_return")
ORDER_FIELDS = ("is_pending", "pending_quantity", "last_status", "days_since_reject")
ACCT_FIELDS = (
    "equity", "cash", "cash_pct", "buying_power", "invested_weight", "positions_count", "slots_free",
    # ADR 0033.
    "peak_equity", "drawdown", "paused",
    # ADR 0042.
    "stale_positions", "stale_weight",
    # ADR 0091.
    "open_risk", "last_session_return", "week_return", "loss_streak",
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
    #: ADR 0061 rule 1: the rule whose effect set ``stop``: a Risk ``set_stop`` rule, or the
    #: Execution rule whose order attached the stop. ``None`` when no rule is known (a stop
    #: restored from state written before this field).
    stop_rule: str | None = None
    #: #919: whether an entry of the position attached its stop (``attach_stop``), so that a
    #: protective stop rests at the broker, as in a backtest; ``set_stop`` then moves it. A stop
    #: set only by ``set_stop`` is a price the Risk rules check at the decision (ADR 0015, ADR 0028
    #: rule 3) and rests nowhere. ``None`` in state written before this field: treated as
    #: attached, as the process that wrote it rested a stop for every rules stop.
    stop_attached: bool | None = None
    #: ADR 0040: the setup of the candidate whose entry opened the position. Adds keep it;
    #: a full close removes the position and with it the setup.
    entry_setup: str | None = None
    #: ADR 0044: the position's entries, each one order that increased it, at that order's
    #: average fill price. ``None`` when no entries were recorded (a position opened before
    #: these fields or adopted from the broker): reads then fall back to ``entry_price``,
    #: ``days_held`` and ``entry_setup``.
    entry_count: int | None = None
    first_entry_price: float | None = None
    last_entry_price: float | None = None
    last_entry_session: int | None = None
    last_entry_setup: str | None = None
    #: ADR 0092: decisions whose net change sold shares and left the position open.
    trim_count: int = 0
    #: ADR 0092: the shares of the first and the latest entry, all of each order's fills, and
    #: the most shares held. ``None`` when not recorded (a position opened before these
    #: fields or adopted from the broker): reads then fall back to ``quantity`` (rule 4).
    first_entry_quantity: int | None = None
    last_entry_quantity: int | None = None
    peak_quantity: int | None = None


@dataclass
class OrderState:
    pending_quantity: int = 0
    last_status: str = "none"
    last_reject_session: int | None = None
    #: The setup of a pending buy order (ADR 0040): the position its fill opens takes it, and
    #: an add records it as the latest entry's setup (ADR 0044).
    entry_setup: str | None = None
    #: ADR 0044: the entry this order's fills belong to, and their shares and cost so far, so
    #: partial fills count as one entry at the order's average price.
    entry_number: int | None = None
    entry_quantity: int = 0
    entry_cost: float = 0.0
    #: ADR 0028 rule 3: the protective sell stop (raw) a buy carries; it becomes the
    #: position's stop when the buy fills.
    attach_stop: float | None = None
    #: The Execution rule whose order carries ``attach_stop`` (ADR 0061 rule 1).
    attach_stop_rule: str | None = None
    #: Shares this order has filled, so an order that expires after a partial fill is
    #: recorded ``partial`` (ADR 0028 rule 6).
    filled: int = 0

    def end_entry(self) -> None:
        self.entry_setup, self.entry_number, self.entry_quantity, self.entry_cost = None, None, 0, 0.0


@dataclass
class SymbolState:
    exit_count: int = 0
    last_exit_session: int | None = None
    cooldown_until_session: int | None = None
    #: ADR 0091 rule 3: the open trade, flat to flat, from its fills: shares, the dollars of
    #: its buys and sales, and its fees.
    trade_quantity: int = 0
    trade_buys: float = 0.0
    trade_sales: float = 0.0
    trade_fees: float = 0.0
    #: Why the open trade's result can't be known: shares no reported fill explains. ``None``
    #: while every share of the trade came from a fill (facts, not defaults: no stand-in price).
    trade_unknown: str | None = None
    #: The last closed trade's P&L over its buys; ``None`` before the symbol's first close,
    #: or when that trade's fills weren't all known.
    last_trade_return: float | None = None


@dataclass(frozen=True)
class ClosedTrade:
    """ADR 0091 rule 3: a position from the fill that opens it to the fill that leaves it flat."""

    session: date
    symbol: str
    #: Sales minus buys minus fees; ``None`` when the trade's fills weren't all known.
    pnl: float | None
    #: P&L over the trade's buys; ``None`` when the P&L is unknown or it recorded no buys.
    return_: float | None
    #: Why the result is unknown, when it is.
    unknown: str | None = None

    def to_json(self) -> dict[str, Any]:
        out = {"symbol": self.symbol, "session": self.session.isoformat(), "pnl": self.pnl,
               "return": self.return_}
        if self.unknown is not None:
            out["unknown"] = self.unknown
        return out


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
    #: ADR 0091 rule 2: the equity at this decision and at the one before it, and the
    #: week's anchor: the equity at the last data date before the calendar week (Monday to
    #: Sunday) of ``week_start``'s decisions. ``None`` throughout the run's first week.
    decision_equity: float | None = None
    prior_decision_equity: float | None = None
    week_start: date | None = None
    week_anchor_equity: float | None = None
    #: ADR 0091 rule 3: losses in a row among the most recent closed trades. ``None`` after a
    #: trade with an unknown result, until a known trade that breaks even or gains resets it:
    #: a rule on it then fails closed rather than reading a count that may be too low.
    loss_streak: int | None = 0

    # ----- session and market events -------------------------------------------------

    def begin_session(self, session_date: date, *, sessions: int = 1) -> None:
        """Advance to ``session_date``, ``sessions`` sessions after the last one begun: the
        run's data dates in between, so a decision skipped there still counts its session and
        every stored session number shares one base with the fills' (ADR 0096 rule 3)."""
        if self.session_date is not None and session_date <= self.session_date:
            raise StateError(f"session {session_date} is not after {self.session_date}")
        self.session += max(int(sessions), 1)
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
        # ADR 0091 rule 2.
        self.prior_decision_equity, self.decision_equity = self.decision_equity, equity
        monday = decision_date - timedelta(days=decision_date.weekday())
        if self.week_start != monday:
            if self.week_start is not None:
                # The week's first decision. Its data date is normally the last before the
                # week; if an earlier decision this week was skipped, the decision before
                # this one had it.
                before_week = self.session_date is None or self.session_date < monday
                self.week_anchor_equity = equity if before_week else self.prior_decision_equity
            self.week_start = monday

    def _return_against(self, earlier: float | None) -> float | None:
        if earlier is None or earlier <= 0:
            return None
        return self.equity() / earlier - 1.0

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

    def split(self, symbol: str, ratio: float, price: float | None = None) -> float:
        """Apply a split of ``ratio`` new shares per old share to quantity and prices. Shares
        are rounded down, as the broker and LEAN's portfolio hold them: the fraction left over is
        paid in cash at ``price``, the price after the split (by default the last price over
        ``ratio``), and counts among the open trade's sales (ADR 0091 rule 3). Returns that
        credit (cash in lieu)."""
        if not ratio > 0:
            raise StateError(f"{symbol}: split ratio must be positive")
        credit = 0.0
        pos = self.positions.get(symbol)
        if pos is not None:
            whole = split_shares(pos.quantity, ratio)
            fraction = float(Fraction(pos.quantity) * Fraction(ratio).limit_denominator(10**6) - whole)
            if fraction:
                if price is None:
                    price = self.last_prices.get(symbol, pos.last_price) / ratio
                credit = fraction * price
                self.cash += credit
                trade = self.symbols.get(symbol)
                if trade is not None and trade.trade_quantity:
                    trade.trade_sales += credit  # a sale of the fraction: no false loss
            pos.quantity = whole
            for name in ("entry_price", "last_price", "highest_price", "lowest_price"):
                setattr(pos, name, getattr(pos, name) / ratio)
            for name in ("initial_stop", "stop", "first_entry_price", "last_entry_price"):
                value = getattr(pos, name)
                if value is not None:
                    setattr(pos, name, value / ratio)
            for name in ("first_entry_quantity", "last_entry_quantity", "peak_quantity"):  # ADR 0092 rule 3
                value = getattr(pos, name)
                if value is not None:
                    setattr(pos, name, split_shares(value, ratio))
        sym = self.symbols.get(symbol)
        if sym is not None and sym.trade_quantity:
            sym.trade_quantity = split_shares(sym.trade_quantity, ratio)  # the dollars are unchanged
        if symbol in self.last_prices:
            self.last_prices[symbol] /= ratio
        order = self.orders.get(symbol)
        if order is not None and order.pending_quantity:
            order.pending_quantity = split_shares(order.pending_quantity, ratio)
            if order.attach_stop is not None:
                order.attach_stop /= ratio
        if order is not None and order.entry_quantity:
            order.entry_quantity = split_shares(order.entry_quantity, ratio)  # the cost is unchanged
        return credit

    # ----- order events ---------------------------------------------------------------

    def _order(self, symbol: str) -> OrderState:
        return self.orders.setdefault(symbol, OrderState())

    def order_submitted(self, symbol: str, quantity: int, entry_setup: str | None = None,
                        attach_stop: float | None = None, attach_stop_rule: str | None = None) -> None:
        """Record a submitted order. ``entry_setup`` names the setup of a buy order: the fill
        that opens a position takes it (ADR 0040), and an add records it (ADR 0044).
        ``attach_stop`` is a buy's protective stop (ADR 0028 rule 3)."""
        if quantity == 0:
            raise StateError(f"{symbol}: an order needs a non-zero quantity")
        if attach_stop is not None and quantity < 0:
            raise StateError(f"{symbol}: attach_stop protects an entry; a sell has none")
        order = self._order(symbol)
        order.end_entry()
        order.pending_quantity = int(quantity)
        order.last_status = "submitted"
        order.entry_setup = entry_setup if quantity > 0 else None
        order.attach_stop = attach_stop
        order.attach_stop_rule = attach_stop_rule if attach_stop is not None else None
        order.filled = 0

    def order_rejected(self, symbol: str, *, sessions_ago: int = 0) -> None:
        order = self._order(symbol)
        order.pending_quantity = 0
        order.last_status = "rejected"
        # ADR 0096 rule 3 amendment: dated by the session it was rejected in.
        order.last_reject_session = self.session - max(sessions_ago, 0)
        order.end_entry()

    def order_canceled(self, symbol: str) -> None:
        """A canceled order, or a day order that expired (ADR 0028 rule 1). One that filled in
        part keeps its fills and is recorded ``partial`` (rule 6)."""
        order = self._order(symbol)
        order.pending_quantity = 0
        order.last_status = "partial" if order.filled else "canceled"
        order.end_entry()
        order.attach_stop = None
        order.attach_stop_rule = None

    def fill(self, symbol: str, quantity: int, price: float, fee: float = 0.0, *,
             sessions_ago: int = 0, fill_date: date | None = None) -> None:
        """Apply a fill of ``quantity`` shares (negative sells) at a raw ``price``.

        ``sessions_ago`` and ``fill_date`` date the fill by its own session, ``sessions_ago``
        sessions before this decision's data date (ADR 0096 rule 3 amendment): the entry, add
        or exit it makes is dated there, so ``pos.days_held``, ``pos.sessions_since_entry`` and
        ``sym.days_since_exit`` count from it. Left out, the fill is in the data date's session."""
        if quantity == 0:
            return
        if sessions_ago < 0:
            raise StateError(f"{symbol}: a fill can't be after the data date ({sessions_ago} sessions ago)")
        fill_session = self.session - sessions_ago
        order = self._order(symbol)
        remaining = order.pending_quantity - quantity
        if order.pending_quantity and (remaining * order.pending_quantity) < 0:
            raise StateError(f"{symbol}: fill {quantity} exceeds pending {order.pending_quantity}")
        order.pending_quantity = remaining if order.pending_quantity else 0
        order.last_status = "partial" if order.pending_quantity else "filled"
        order.filled += quantity
        self.cash -= quantity * price + fee
        pos = self.positions.get(symbol)
        if pos is None:
            if quantity < 0:
                raise StateError(f"{symbol}: sell of {-quantity} with no position (long only)")
            pos = self.positions[symbol] = Position(
                quantity=quantity, entry_price=price, entry_date=fill_date or self.session_date,
                entry_session=fill_session, last_price=price, highest_price=price, lowest_price=price,
                entry_setup=order.entry_setup, entry_count=0, peak_quantity=quantity, stop_attached=False,
            )
            order.entry_number = None  # this order's fills open the position: its first entry
            self._record_entry(pos, order, quantity, price, fill_session)
        else:
            new_qty = pos.quantity + quantity
            if new_qty < 0:
                raise StateError(f"{symbol}: sell of {-quantity} exceeds held {pos.quantity}")
            if quantity > 0:
                self._record_entry(pos, order, quantity, price, fill_session)
                pos.entry_price = (pos.entry_price * pos.quantity + price * quantity) / new_qty
            # ADR 0092 rule 4: a position with no recorded peak starts from what it held.
            pos.peak_quantity = max(pos.quantity if pos.peak_quantity is None else pos.peak_quantity, new_qty)
            pos.quantity = new_qty
            if new_qty == 0:
                self._close(symbol, fill_session)
        if quantity > 0 and order.attach_stop is not None and symbol in self.positions:
            # ADR 0028 rule 3: the attached stop becomes the position's stop, and its
            # initial_stop when it has none (ADR 0044 rule 3). It rests at the broker (#919).
            self.set_stop(symbol, order.attach_stop, rule=order.attach_stop_rule)
            self.positions[symbol].stop_attached = True
        if not order.pending_quantity:
            order.end_entry()  # the order is done; the next buy is a new entry
            order.attach_stop = None
            order.attach_stop_rule = None

    def _record_entry(self, pos: Position, order: OrderState, quantity: int, price: float, session: int) -> None:
        """ADR 0044: count the order once as an entry; its fills set the entry's average price.

        An entry is one order. A buy order canceled or rejected after a partial fill ends its
        entry; a replacement order is another order, so its fills are a second entry. An order
        canceled before any fill counts as no entry.
        """
        if order.entry_number is None:
            if pos.entry_count is None:
                # No entries were recorded: start from the defaults the reads show (rule 1).
                pos.entry_count, pos.first_entry_price, pos.last_entry_price = 1, pos.entry_price, pos.entry_price
                pos.last_entry_session, pos.last_entry_setup = pos.entry_session, pos.entry_setup
            if pos.first_entry_quantity is None and pos.entry_count >= 1:
                # ADR 0092 rule 4: an add to a position with no recorded entry sizes: the first
                # entry takes the shares held just before it.
                pos.first_entry_quantity = pos.last_entry_quantity = pos.quantity
            pos.entry_count += 1
            order.entry_number = pos.entry_count
            order.entry_quantity, order.entry_cost = 0, 0.0
            pos.last_entry_session = session
            pos.last_entry_setup = order.entry_setup
        order.entry_quantity += quantity
        order.entry_cost += quantity * price
        average = order.entry_cost / order.entry_quantity
        if order.entry_number == pos.entry_count:
            pos.last_entry_price = average
            pos.last_entry_quantity = order.entry_quantity  # ADR 0092
        if order.entry_number == 1:
            pos.first_entry_price = average
            pos.first_entry_quantity = order.entry_quantity

    def trim(self, symbol: str) -> None:
        """ADR 0092 rule 1: the decision's net change sold shares and left the position open."""
        self.positions[symbol].trim_count += 1

    # ----- closed trades (ADR 0091 rule 3) ----------------------------------------------

    def trade_sync(self, symbol: str, quantity: int) -> None:
        """Match the open trade to the book's ``quantity`` shares. A mismatch is a position
        whose fills weren't recorded (restored from state written before trades were, or
        adopted from the broker): its result is unknown."""
        sym = self.symbols.setdefault(symbol, SymbolState())
        if sym.trade_quantity == quantity:
            return
        sym.trade_quantity = quantity
        sym.trade_buys = sym.trade_sales = sym.trade_fees = 0.0
        sym.trade_unknown = (None if quantity == 0 else
                             "the position was open before its fills were recorded, so the trade's P&L is unknown")

    def trade_fill(self, symbol: str, quantity: int, price: float, fee: float,
                   session: date) -> ClosedTrade | None:
        """Add one fill to the symbol's open trade; returns the trade when the fill leaves it flat."""
        sym = self.symbols.setdefault(symbol, SymbolState())
        if quantity > 0 and sym.trade_quantity == 0:
            self._open_trade(sym)  # the fill opens a trade
        if quantity > 0:
            sym.trade_buys += quantity * price
        elif -quantity > sym.trade_quantity:
            # The record of the trade missed shares it sold: its result is unknown. The
            # broker's position decides what is held (the reconcile's check).
            sym.trade_unknown = (f"a fill sold {-quantity} shares, more than the {sym.trade_quantity} the trade's "
                                 "fills explain, so the trade's P&L is unknown")
            sym.trade_quantity = 0
            return self._closed_trade(symbol, sym, session)
        else:
            sym.trade_sales -= quantity * price
        sym.trade_fees += fee
        sym.trade_quantity += quantity
        return self._closed_trade(symbol, sym, session) if quantity < 0 else None

    def trade_unexplained(self, symbol: str, quantity: int, session: date) -> ClosedTrade | None:
        """Shares the book holds that no reported fill explains (a fill the broker didn't
        report, or one made while a deployment was down). The trade's result is then unknown;
        no price stands in for the missing fill."""
        sym = self.symbols.setdefault(symbol, SymbolState())
        if quantity > 0 and sym.trade_quantity == 0:
            self._open_trade(sym)
        sym.trade_quantity += quantity
        side = "bought" if quantity > 0 else "sold"
        sym.trade_unknown = f"{abs(quantity)} shares were {side} with no fill reported, so the trade's P&L is unknown"
        return self._closed_trade(symbol, sym, session) if quantity < 0 else None

    @staticmethod
    def _open_trade(sym: SymbolState) -> None:
        sym.trade_buys = sym.trade_sales = sym.trade_fees = 0.0
        sym.trade_unknown = None

    @staticmethod
    def _closed_trade(symbol: str, sym: SymbolState, session: date) -> ClosedTrade | None:
        if sym.trade_quantity:
            return None
        if sym.trade_unknown is not None:
            closed = ClosedTrade(session, symbol, None, None, sym.trade_unknown)
        else:
            pnl = sym.trade_sales - sym.trade_buys - sym.trade_fees
            closed = ClosedTrade(session, symbol, pnl, pnl / sym.trade_buys if sym.trade_buys > 0 else None)
        StateBook._open_trade(sym)
        return closed

    def trades_closed(self, trades: list[ClosedTrade]) -> list[ClosedTrade]:
        """Count closed trades in the order they closed, by session then by symbol; returns
        them in that order. A trade with an unknown result makes the streak unknown; a known
        loss can't count from an unknown, so only a known trade that breaks even or gains
        makes it known again, at 0."""
        ordered = sorted(trades, key=lambda t: (t.session, t.symbol))
        for trade in ordered:
            self.symbols.setdefault(trade.symbol, SymbolState()).last_trade_return = trade.return_
            if trade.pnl is None:
                self.loss_streak = None
            elif trade.pnl >= 0:
                self.loss_streak = 0
            elif self.loss_streak is not None:
                self.loss_streak += 1
        return ordered

    def _close(self, symbol: str, session: int) -> None:
        del self.positions[symbol]
        sym = self.symbols.setdefault(symbol, SymbolState())
        sym.exit_count += 1
        sym.last_exit_session = session

    # ----- slot effects ---------------------------------------------------------------

    def set_stop(self, symbol: str, price: float, rule: str | None = None) -> None:
        """Set the position's stop; ``rule`` names the rule that set it (ADR 0061 rule 1)."""
        pos = self.positions.get(symbol)
        if pos is None:
            raise StateError(f"{symbol}: set_stop needs an open position")
        if pos.initial_stop is None:
            pos.initial_stop = price
        pos.stop = price
        pos.stop_rule = rule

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

    def _open_risk(self, pos: Position, equity: float) -> float | None:
        """ADR 0091 rule 1: the capital at risk to the stop, as a share of equity."""
        if pos.stop is None or not equity > 0:
            return None
        return max(pos.entry_price - pos.stop, 0.0) * pos.quantity / equity

    def _acct_open_risk(self, equity: float) -> float | None:
        total = 0.0
        for pos in self.positions.values():
            risk = self._open_risk(pos, equity)
            if risk is None:
                return None  # fails closed
            total += risk
        return total

    def _entry_values(self, pos: Position) -> dict[tuple[str, str], Any]:
        if pos.entry_count is None:
            return {("pos", "entry_count"): 1, ("pos", "first_entry_price"): pos.entry_price,
                    ("pos", "last_entry_price"): pos.entry_price,
                    ("pos", "sessions_since_entry"): self.session - pos.entry_session,
                    ("pos", "last_entry_setup"): pos.entry_setup}
        return {("pos", "entry_count"): pos.entry_count, ("pos", "first_entry_price"): pos.first_entry_price,
                ("pos", "last_entry_price"): pos.last_entry_price,
                ("pos", "sessions_since_entry"): self.session - pos.last_entry_session,
                ("pos", "last_entry_setup"): pos.last_entry_setup}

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
                # ADR 0044: a position without recorded entries reads as one entry at entry_price.
                **self._entry_values(pos),
                ("pos", "open_risk"): self._open_risk(pos, equity),
                # ADR 0092 rule 4: without recorded sizes they read the shares held.
                ("pos", "trim_count"): pos.trim_count,
                ("pos", "first_entry_quantity"): (
                    pos.quantity if pos.first_entry_quantity is None else pos.first_entry_quantity),
                ("pos", "last_entry_quantity"): (
                    pos.quantity if pos.last_entry_quantity is None else pos.last_entry_quantity),
                ("pos", "peak_quantity"): pos.quantity if pos.peak_quantity is None else pos.peak_quantity,
            })
        sym = self.symbols.get(symbol, SymbolState())
        values[("sym", "cooldown_active")] = (
            sym.cooldown_until_session is not None and self.session < sym.cooldown_until_session
        )
        values[("sym", "days_since_exit")] = (
            None if sym.last_exit_session is None else self.session - sym.last_exit_session
        )
        values[("sym", "exit_count")] = sym.exit_count
        values[("sym", "last_trade_return")] = sym.last_trade_return
        last_priced = self.last_price_session.get(symbol)
        values[("sym", "price_known")] = symbol in self.priced
        values[("sym", "sessions_since_price")] = (
            0 if symbol in self.priced else None if last_priced is None else self.session - last_priced
        )
        order = self.orders.get(symbol, OrderState())
        values[("order", "is_pending")] = order.pending_quantity != 0
        values[("order", "pending_quantity")] = order.pending_quantity
        values[("order", "last_status")] = order.last_status
        values[("order", "side")] = None  # ADR 0050: known only in Execution, for its target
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
            # ADR 0091.
            ("acct", "open_risk"): self._acct_open_risk(equity),
            ("acct", "last_session_return"): self._return_against(self.prior_decision_equity),
            ("acct", "week_return"): self._return_against(self.week_anchor_equity),
            ("acct", "loss_streak"): self.loss_streak,
        })
        return values
