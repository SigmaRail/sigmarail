"""Rule actions, version 1 (ADR 0005, design section 4.5).

Each action is a frozen Pydantic model discriminated by ``type``. Numeric inputs are
expression nodes, evaluated against the rule context when the rule matches. ``effects``
is pure: it returns typed effects and never changes state. When a numeric input is
``UNKNOWN`` (ADR 0003) the action returns no effect; :meth:`Action.unknown_inputs`
names the inputs that were unknown so the rule trace can say why.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..lang import UNKNOWN, EvalContext, Expr, Node
from ..lang.values import Basis
from . import effects as fx


#: Rule ids and setup names (ADR 0027, ADR 0040).
ID_PATTERN = r"^[a-z][a-z0-9_]{0,62}$"


@dataclass(frozen=True)
class RuleContext(EvalContext):
    """An :class:`EvalContext` for one decision unit, with the ``symbol`` it is about.

    ``rule_id`` is the rule being run; an insight without a ``setup`` is named after it
    (ADR 0040).
    """

    symbol: str
    rule_id: str | None = None

    def for_rule(self, rule_id: str) -> RuleContext:
        return replace(self, rule_id=rule_id)


@dataclass(frozen=True)
class NumericInput:
    """Declares one numeric input of an action and the price bases it accepts."""

    name: str
    bases: frozenset[Basis]


SCALE_FREE: frozenset[Basis] = frozenset({"none"})
RAW_PRICE: frozenset[Basis] = frozenset({"raw", "none"})


class Action(BaseModel):
    """Base class of every action."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = ()

    def inputs(self) -> tuple[tuple[str, Node, frozenset[Basis]], ...]:
        """The numeric inputs that are present on this action."""
        out = []
        for spec in self.numeric_inputs:
            node = getattr(self, spec.name)
            if node is not None:
                out.append((spec.name, node, spec.bases))
        return tuple(out)

    def _numbers(self, ctx: RuleContext) -> dict[str, float] | None:
        numbers: dict[str, float] = {}
        for name, node, _ in self.inputs():
            value = node.evaluate(ctx)
            if value is UNKNOWN:
                return None
            numbers[name] = float(value)
        return numbers

    def unknown_inputs(self, ctx: RuleContext) -> tuple[str, ...]:
        """Names of numeric inputs that evaluate to ``UNKNOWN`` in ``ctx``."""
        return tuple(name for name, node, _ in self.inputs() if node.evaluate(ctx) is UNKNOWN)

    def effects(self, ctx: RuleContext) -> list[fx.Effect]:
        numbers = self._numbers(ctx)
        return [] if numbers is None else [self._effect(ctx.symbol, numbers)]

    def _effect(self, symbol: str, numbers: dict[str, float]) -> fx.Effect:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError


# --- Universe ---------------------------------------------------------------------------


class IncludeAction(Action):
    type: Literal["include"] = "include"

    def _effect(self, symbol, numbers):
        return fx.Include(symbol)

    def describe(self) -> str:
        return "include the symbol"


class ExcludeAction(Action):
    type: Literal["exclude"] = "exclude"

    def _effect(self, symbol, numbers):
        return fx.Exclude(symbol)

    def describe(self) -> str:
        return "exclude the symbol"


# --- Alpha ------------------------------------------------------------------------------


class InsightAction(Action):
    """Set the symbol's insight. Terminal: later Alpha rules do not run for the symbol (ADR 0040).

    ``setup`` names the setup the insight comes from; without it, the setup is the rule's id.
    """

    type: Literal["insight"] = "insight"
    direction: fx.Direction
    period_days: Expr
    confidence: Expr | None = None
    weight: Expr | None = None
    setup: str | None = Field(default=None, pattern=ID_PATTERN)
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (
        NumericInput("period_days", SCALE_FREE),
        NumericInput("confidence", SCALE_FREE),
        NumericInput("weight", SCALE_FREE),
    )

    def effects(self, ctx: RuleContext) -> list[fx.Effect]:
        numbers = self._numbers(ctx)
        if numbers is None:
            return []
        return [fx.Insight(
            ctx.symbol, self.direction, numbers["period_days"], numbers.get("confidence"), numbers.get("weight"),
            self.setup or ctx.rule_id,
        )]

    def describe(self) -> str:
        text = f"emit a {self.direction} insight for {self.period_days.describe()} days"
        if self.setup is not None:
            text = f"emit a {self.direction} {self.setup} insight for {self.period_days.describe()} days"
        if self.confidence is not None:
            text += f" with confidence {self.confidence.describe()}"
        if self.weight is not None:
            text += f" and weight {self.weight.describe()}"
        return text


# --- Portfolio --------------------------------------------------------------------------


class TargetWeightAction(Action):
    type: Literal["target_weight"] = "target_weight"
    weight: Expr
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("weight", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.TargetWeight(symbol, numbers["weight"])

    def describe(self) -> str:
        return f"target a weight of {self.weight.describe()}"


class TargetQuantityAction(Action):
    type: Literal["target_quantity"] = "target_quantity"
    quantity: Expr
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("quantity", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.TargetQuantity(symbol, numbers["quantity"])

    def describe(self) -> str:
        return f"target a quantity of {self.quantity.describe()}"


class ExitAction(Action):
    """Exit the whole position. Terminal."""

    type: Literal["exit"] = "exit"

    def _effect(self, symbol, numbers):
        return fx.Exit(symbol)

    def describe(self) -> str:
        return "exit the whole position"


# --- Risk -------------------------------------------------------------------------------


class ExitFractionAction(Action):
    """Exit a fraction of the position. A fraction of 1 is terminal."""

    type: Literal["exit_fraction"] = "exit_fraction"
    fraction: Expr
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("fraction", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.ExitFraction(symbol, numbers["fraction"])

    def describe(self) -> str:
        return f"exit {self.fraction.describe()} of the position"


class SetStopAction(Action):
    """Set the protective stop. The price is a raw traded price (ADR 0015)."""

    type: Literal["set_stop"] = "set_stop"
    price: Expr
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("price", RAW_PRICE),)

    def _effect(self, symbol, numbers):
        return fx.SetStop(symbol, numbers["price"])

    def describe(self) -> str:
        return f"set the stop at {self.price.describe()}"


class CooldownAction(Action):
    type: Literal["cooldown"] = "cooldown"
    sessions: Expr
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("sessions", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.Cooldown(symbol, numbers["sessions"])

    def describe(self) -> str:
        return f"start a cooldown of {self.sessions.describe()} sessions"


class PauseEntriesAction(Action):
    """Pause new entries for a number of calendar days (ADR 0033). Exits still run."""

    type: Literal["pause_entries"] = "pause_entries"
    days: Expr
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("days", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.PauseEntries(symbol, numbers["days"])

    def describe(self) -> str:
        return f"pause new entries for {self.days.describe()} days"


# --- Execution --------------------------------------------------------------------------


#: ADR 0028 rule 1: the sessions each order type may rest for, and the prices it needs.
ORDER_TABLE: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "market": (frozenset({"open", "close"}), frozenset()),
    "limit": (frozenset({"open", "close", "day"}), frozenset({"limit"})),
    "stop": (frozenset({"day"}), frozenset({"stop"})),
    "stop_limit": (frozenset({"day"}), frozenset({"stop", "limit"})),
}


class OrderAction(Action):
    """Order instructions for a target (ADR 0028 rule 1).

    Each order type rests for the sessions and needs exactly the prices of ``ORDER_TABLE``:
    ``market`` at the open or close; ``limit`` at the open, close or for the whole ``day``;
    ``stop`` and ``stop_limit`` for the ``day``. Prices are raw (ADR 0015). ``stop`` and
    ``stop_limit`` are buy orders: a sell stop is Risk's ``set_stop``. ``attach_stop`` is a
    protective sell stop that rests once the entry fills.
    """

    type: Literal["order"] = "order"
    order_type: fx.OrderType
    session: fx.OrderSession
    limit: Expr | None = None
    tif: fx.TimeInForce = "day"
    stop: Expr | None = None
    attach_stop: Expr | None = None
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (
        NumericInput("limit", RAW_PRICE), NumericInput("stop", RAW_PRICE), NumericInput("attach_stop", RAW_PRICE),
    )

    @model_validator(mode="after")
    def _matches_the_order_table(self) -> OrderAction:
        sessions, prices = ORDER_TABLE[self.order_type]
        if self.session not in sessions:
            raise ValueError(f"a {self.order_type} order rests at the {' or '.join(sorted(sessions))}, "
                             f"not at the {self.session}")
        for price in ("limit", "stop"):
            given = getattr(self, price) is not None
            if price in prices and not given:
                raise ValueError(f"a {self.order_type} order needs a {price} price")
            if price not in prices and given:
                raise ValueError(f"a {self.order_type} order has no {price} price")
        return self

    def _effect(self, symbol, numbers):
        return fx.Order(symbol, self.order_type, self.session, numbers.get("limit"), self.tif,
                        numbers.get("stop"), numbers.get("attach_stop"))

    def describe(self) -> str:
        if self.order_type in ("stop", "stop_limit"):
            text = f"place a buy {self.order_type.replace('_', '-')} order for the day, triggered at {self.stop.describe()}"
        else:
            session = "for the day" if self.session == "day" else f"at the {self.session}"
            text = f"place a {self.order_type} order {session}"
        if self.limit is not None:
            text += f" limited to {self.limit.describe()}"
        if self.attach_stop is not None:
            text += f", with a protective stop at {self.attach_stop.describe()} once filled"
        return text + f", good for the {self.tif}"


ActionModel = Annotated[
    IncludeAction | ExcludeAction | InsightAction | TargetWeightAction | TargetQuantityAction | ExitAction
    | ExitFractionAction | SetStopAction | CooldownAction | PauseEntriesAction | OrderAction,
    Field(discriminator="type"),
]
"""Any version 1 action."""

ACTION_TYPES: tuple[type[Action], ...] = (
    IncludeAction, ExcludeAction, InsightAction, TargetWeightAction, TargetQuantityAction, ExitAction,
    ExitFractionAction, SetStopAction, CooldownAction, PauseEntriesAction, OrderAction,
)

__all__ = [
    "ACTION_TYPES",
    "ORDER_TABLE",
    "Action",
    "ActionModel",
    "CooldownAction",
    "ExcludeAction",
    "ExitAction",
    "ExitFractionAction",
    "ID_PATTERN",
    "IncludeAction",
    "InsightAction",
    "NumericInput",
    "OrderAction",
    "PauseEntriesAction",
    "RuleContext",
    "SetStopAction",
    "TargetQuantityAction",
    "TargetWeightAction",
]
