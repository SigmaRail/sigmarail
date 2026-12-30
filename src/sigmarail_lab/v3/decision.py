"""Decision hook contract for the version 3 LEAN harness (no LEAN imports).

ADR 0015: decisions for session D run before D's open using data through D-1's
completed session. The algorithm builds a :class:`DecisionContext` from LEAN state
and calls a pluggable ``decide(context) -> list[OrderIntent]``. The hook is a pure
function of the context, so it can be tested without LEAN; later steps replace the
reference hook with the five-slot rule engine.

All prices, positions, orders and account values are on the ``raw`` basis.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from fractions import Fraction
from typing import Any, Callable, Literal, Mapping

#: Order lifecycle states the hook sees. LEAN's Invalid maps to ``rejected``.
OrderStatus = Literal["pending", "filled", "partially_filled", "canceled", "rejected"]
PENDING_STATUSES = frozenset({"pending", "partially_filled"})


@dataclass(frozen=True)
class Bar:
    """One completed session's raw daily bar."""

    session: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Position:
    symbol: str
    quantity: int
    average_price: float

    @property
    def is_open(self) -> bool:
        return self.quantity != 0


@dataclass(frozen=True)
class OrderState:
    order_id: int
    symbol: str
    quantity: int
    #: None for an order this process has no record of: its type is unknown (#824 review).
    order_type: str | None
    status: OrderStatus
    submitted_for: date
    #: LEAN's message for a rejection or cancellation, when it gave one.
    message: str = ""
    #: The session a rejected order was rejected in (ADR 0096 rule 3 amendment); None when
    #: not rejected or not known, and the runtime then dates the rejection at the data date.
    rejected_on: date | None = None

    @property
    def is_pending(self) -> bool:
        return self.status in PENDING_STATUSES


@dataclass(frozen=True)
class Fill:
    """One fill LEAN reported since the previous decision, at its raw price, with its fee.

    ADR 0091 rule 3: a closed trade's P&L is its sales minus its buys minus every fee on its
    fills, so the runtime needs each fill, not only the net position change.
    """

    order_id: int
    symbol: str
    quantity: int
    price: float
    fee: float
    #: The session the fill executed in.
    session: date


@dataclass(frozen=True)
class DecisionContext:
    """Everything a decision may read for session ``session``.

    ``data_through`` is the last completed session (D-1). ``equity`` values the
    portfolio at that session's raw close. ``last_orders`` holds the most recent
    order per symbol in any state, so a rejected order is visible and not pending.
    """

    session: date
    data_through: date
    strategy: Mapping[str, Any]
    params: Mapping[str, Any]
    cash: float
    equity: float
    bars: Mapping[str, Bar]
    positions: Mapping[str, Position]
    open_orders: tuple[OrderState, ...]
    last_orders: Mapping[str, OrderState]
    #: Splits LEAN applied since the previous decision: new shares per old share
    #: (2.0 for a 2-for-1 split). In a backtest, bars in ``bars`` are still on the pre-split
    #: basis under before_open, and already on the post-split basis under at_close (ADR 0096).
    splits: Mapping[str, float] = field(default_factory=dict)
    #: Each split in ``splits``, in order: how many of the symbol's fills (the runtime's held
    #: fills of skipped decisions first, then ``fills``) came before it, and its ratio; their
    #: product is the symbol's ratio in ``splits``. A symbol not here has all its fills before
    #: its splits.
    split_points: Mapping[str, tuple[tuple[int, float], ...]] = field(default_factory=dict)
    #: The fills since the previous decision, in the order LEAN reported them. A position
    #: change they don't explain is booked at the reconcile's own prices, with no fee.
    fills: tuple[Fill, ...] = ()

    def position(self, symbol: str) -> Position:
        return self.positions.get(symbol) or Position(symbol=symbol, quantity=0, average_price=0.0)

    def has_pending_order(self, symbol: str) -> bool:
        return any(o.symbol == symbol and o.is_pending for o in self.open_orders)


#: Order kinds the harness places: ``moo`` = market on open; the others rest for the
#: session's whole day and are judged on its daily bar (ADR 0028).
#: ``moc``: market on close, placed only under schedule.decide at_close (ADR 0096 rule 2).
IntentType = Literal["moo", "moc", "limit_day", "stop_day", "stop_limit_day"]


@dataclass(frozen=True)
class OrderIntent:
    """An order the hook wants placed for the session.

    ``limit`` and ``stop`` are the raw prices of a resting order; ``attach_stop`` is a buy's
    protective sell stop, which rests once the buy fills (ADR 0028 rule 3).
    """

    symbol: str
    quantity: int
    order_type: IntentType
    tag: str = ""
    reason: Mapping[str, Any] = field(default_factory=dict)
    limit: float | None = None
    stop: float | None = None
    attach_stop: float | None = None

    def to_dict(self) -> dict[str, Any]:
        # Prices are recorded only when the order has them.
        return {k: v for k, v in asdict(self).items() if v is not None or k not in ("limit", "stop", "attach_stop")}


Decide = Callable[[DecisionContext], list[OrderIntent]]


def whole_shares(weight: float, equity: float, price: float) -> int:
    """floor(weight * equity / price) in exact decimal arithmetic."""
    if price <= 0:
        raise ValueError("price must be positive")
    value = Decimal(str(weight)) * Decimal(str(equity)) / Decimal(str(price))
    return int(value.to_integral_value(rounding=ROUND_FLOOR))


def split_shares(shares: int, ratio: float) -> int:
    """``shares`` after a split of ``ratio`` new shares per old, as a broker holds them: the
    fraction left over is paid in cash (cash in lieu), so the size is rounded toward zero, in
    exact arithmetic (a 1-for-3 split of 3 shares is 1)."""
    return int(Fraction(shares) * Fraction(ratio).limit_denominator(10**6))


REFERENCE_SYMBOL = "SPY"


def spy_reference_decide(context: DecisionContext) -> list[OrderIntent]:
    """SPY buy-and-hold reference rule ``p1`` (docs/architecture/reference/spy-buy-and-hold.md).

    If SPY is not held and no SPY order is pending, buy
    floor(target * equity / last raw close) shares market on open.
    """
    if "target" not in context.params:
        raise KeyError("params.target is required by the SPY reference rule")
    target = float(context.params["target"])
    symbol = REFERENCE_SYMBOL
    position = context.position(symbol)
    pending = context.has_pending_order(symbol)
    if position.is_open or pending:
        return []
    bar = context.bars[symbol]
    quantity = whole_shares(target, context.equity, bar.close)
    if quantity <= 0:
        return []
    return [
        OrderIntent(
            symbol=symbol,
            quantity=quantity,
            order_type="moo",
            tag="p1",
            reason={
                "rule": "p1",
                "pos.is_open": position.is_open,
                "order.is_pending": pending,
                "target": target,
                "equity": context.equity,
                "price": bar.close,
                "price_session": bar.session.isoformat(),
            },
        )
    ]
