"""Typed effects returned by rule actions (ADR 0005).

An effect is a plain, immutable value: the action's authored intent with every number
already evaluated and the decision ``symbol`` attached. The slot that ran the rules
applies effects; rules never change state themselves.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Literal

Direction = Literal["up", "down", "flat"]
OrderType = Literal["market", "limit", "stop", "stop_limit"]
OrderSession = Literal["open", "close", "day"]
TimeInForce = Literal["day"]


@dataclass(frozen=True)
class Effect:
    """Base class. ``kind`` matches the ``type`` of the action that produced it."""

    kind: ClassVar[str]
    terminal: ClassVar[bool] = False
    symbol: str


@dataclass(frozen=True)
class Include(Effect):
    kind: ClassVar[str] = "include"


@dataclass(frozen=True)
class Exclude(Effect):
    kind: ClassVar[str] = "exclude"


@dataclass(frozen=True)
class Insight(Effect):
    """The symbol's insight from the setup ``setup`` (ADR 0040). Terminal: one insight per
    symbol per decision, from the first matching Alpha rule."""

    kind: ClassVar[str] = "insight"
    terminal: ClassVar[bool] = True
    direction: Direction
    period_days: float
    confidence: float | None = None
    weight: float | None = None
    setup: str | None = None


@dataclass(frozen=True)
class TargetWeight(Effect):
    """Hold ``weight`` of equity, 0 included. Terminal: the first target wins (ADR 0094)."""

    kind: ClassVar[str] = "target_weight"
    terminal: ClassVar[bool] = True
    weight: float


@dataclass(frozen=True)
class TargetQuantity(Effect):
    """Hold ``quantity`` shares. Terminal: the first target wins (ADR 0094)."""

    kind: ClassVar[str] = "target_quantity"
    terminal: ClassVar[bool] = True
    quantity: float


@dataclass(frozen=True)
class Exit(Effect):
    """Close the whole position. Terminal: later rules for the symbol do not run."""

    kind: ClassVar[str] = "exit"
    terminal: ClassVar[bool] = True


@dataclass(frozen=True)
class ExitFraction(Effect):
    """Sell ``fraction`` of the position. A fraction of 1 is a full exit and is terminal."""

    kind: ClassVar[str] = "exit_fraction"
    fraction: float

    @property
    def is_terminal(self) -> bool:
        return self.fraction == 1


@dataclass(frozen=True)
class SetStop(Effect):
    """Set the protective stop at ``price`` on the raw traded basis (ADR 0015)."""

    kind: ClassVar[str] = "set_stop"
    price: float
    basis: Literal["raw"] = "raw"


@dataclass(frozen=True)
class Cooldown(Effect):
    kind: ClassVar[str] = "cooldown"
    sessions: float


@dataclass(frozen=True)
class PauseEntries(Effect):
    """Pause new entries for ``days`` calendar days (ADR 0033). No change while already paused."""

    kind: ClassVar[str] = "pause_entries"
    days: float


@dataclass(frozen=True)
class Order(Effect):
    kind: ClassVar[str] = "order"
    order_type: OrderType
    session: OrderSession
    limit: float | None = None
    tif: TimeInForce = "day"
    #: ADR 0028: the trigger of a buy stop or stop-limit, a raw price.
    stop: float | None = None
    #: ADR 0028 rule 3: a protective sell stop (raw) that rests once the entry fills.
    attach_stop: float | None = None


def is_terminal(effect: Effect) -> bool:
    """True when the effect ends rule evaluation for its symbol."""
    return effect.terminal or bool(getattr(effect, "is_terminal", False))


EFFECT_TYPES: tuple[type[Effect], ...] = (
    Include, Exclude, Insight, TargetWeight, TargetQuantity, Exit, ExitFraction, SetStop, Cooldown, PauseEntries,
    Order,
)

__all__ = [
    "EFFECT_TYPES",
    "Cooldown",
    "Direction",
    "Effect",
    "Exclude",
    "Exit",
    "ExitFraction",
    "Include",
    "Insight",
    "Order",
    "OrderSession",
    "OrderType",
    "PauseEntries",
    "SetStop",
    "TargetQuantity",
    "TargetWeight",
    "TimeInForce",
    "is_terminal",
]
