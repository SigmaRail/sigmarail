"""Rule actions, version 1 (ADR 0005, design section 4.5).

Each action is a frozen Pydantic model discriminated by ``type``. Numeric inputs are
expression nodes, evaluated against the rule context when the rule matches. ``effects``
is pure: it returns typed effects and never changes state. When a numeric input is
``UNKNOWN`` (ADR 0003) the action returns no effect; :meth:`Action.unknown_inputs`
names the inputs that were unknown so the rule trace can say why.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Annotated, Any, ClassVar, Literal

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


def text(title: str, unit: str, meaning: str, *, summary: str | None = None, unit_text: str | None = None,
         display: str | None = None, values: dict[str, dict[str, str]] | None = None) -> Any:
    """A field's plain text for a person (ADR 0082 rule 3): its title, unit and meaning.

    For an editor's field row (#864): ``summary`` is the meaning in one line (the full meaning
    stays on hover and in Learn), ``unit_text`` the words shown beside the value, ``display`` how a
    number reads beside the box (``percent_of_equity``: 0.25 reads "25% of equity"; the stored
    value is unchanged), and ``values`` each choice's own title.
    """
    extra: dict[str, Any] = {"unit": unit}
    for key, value in (("summary", summary), ("unit_text", unit_text), ("display", display), ("values", values)):
        if value:
            extra[key] = value
    return {"title": title, "description": meaning, "json_schema_extra": extra}


SCALE_FREE: frozenset[Basis] = frozenset({"none"})
RAW_PRICE: frozenset[Basis] = frozenset({"raw", "none"})


class Action(BaseModel):
    """Base class of every action."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = ()
    #: Plain text for a person (ADR 0082 rule 3): a short name and what the action does when
    #: its rule matches, as the runtime does it.
    title: ClassVar[str] = ""
    meaning: ClassVar[str] = ""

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
    title: ClassVar[str] = "Include"
    meaning: ClassVar[str] = (
        "Makes the query row a member of the universe for this decision. A row that any matching rule "
        "excludes stays out, even if another includes it.")

    def _effect(self, symbol, numbers):
        return fx.Include(symbol)

    def describe(self) -> str:
        return "include the symbol"


class ExcludeAction(Action):
    type: Literal["exclude"] = "exclude"
    title: ClassVar[str] = "Exclude"
    meaning: ClassVar[str] = (
        "Leaves the query row out of the universe for this decision, even if another rule includes it. "
        "A holding left out still runs through the later slots, reading row.in_universe as false.")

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
    title: ClassVar[str] = "Emit an insight"
    meaning: ClassVar[str] = (
        "Flags the stock as a candidate for the sessions its life sets, so Portfolio rules can size it. A flag "
        "buys nothing by itself. Later Alpha rules don't run for the stock. The flag lasts its whole life "
        "even if the stock leaves the universe, and when it ends nothing is sold.")
    direction: fx.Direction = Field(**text(
        "Direction", "text", "Only up is accepted: SigmaRail is long only, and Check refuses down or flat."))
    period_days: Expr = Field(**text(
        "Life in sessions", "sessions",
        "How many decisions the insight lives, counting the one that made it; rounded half to even (2.5 "
        "gives 2), at least 1. Sessions, not calendar days. 1 allows a buy only at the decision that made it; "
        "3 to 5 also allows an entry on the next few sessions."))
    confidence: Expr | None = Field(default=None, **text(
        "Confidence", "ratio",
        "Optional number you define, such as row.rs_rating / 100. Portfolio rules can read it as "
        "cand.confidence, for example to prefer stronger setups. Nothing else uses it."))
    weight: Expr | None = Field(default=None, **text(
        "Suggested weight", "fraction",
        "Optional number that Portfolio rules can read as cand.weight; allocation ignores it."))
    setup: str | None = Field(default=None, pattern=ID_PATTERN, **text(
        "Setup name", "text",
        "Optional name of the setup; without it the setup is the rule's id. A position the insight opens "
        "keeps it as pos.entry_setup. SigmaRail doesn't detect chart patterns: the rule's conditions define "
        "the setup."))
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
        article = "an" if self.direction == "up" else "a"
        text = f"emit {article} {self.direction} insight for {self.period_days.describe()} sessions"
        if self.setup is not None:
            text = f"emit {article} {self.direction} {self.setup} insight for {self.period_days.describe()} sessions"
        if self.confidence is not None:
            text += f" with confidence {self.confidence.describe()}"
        if self.weight is not None:
            text += f" and weight {self.weight.describe()}"
        return text


# --- Portfolio --------------------------------------------------------------------------


class TargetWeightAction(Action):
    type: Literal["target_weight"] = "target_weight"
    title: ClassVar[str] = "Target a weight"
    meaning: ClassVar[str] = (
        "Sets how much of equity the symbol should be, before the allocation's limits. Execution turns it "
        "into whole shares, rounded down: at the data date's close for a market order, at the limit price "
        "for a limit order, and at the stop price for a stop or stop_limit order. The target applies again "
        "at every decision the rule matches: a holding that grew past it is trimmed back, one that shrank or "
        "was partly sold is bought back up to it. To buy once and let the position run, make "
        "the rule match only when no position is open. A weight fixes the dollars in a position, not the loss at "
        "its stop; to fix the risk, use target_quantity. Later Portfolio rules don't run for the symbol.")
    weight: Expr = Field(**text("Weight", "fraction", "Share of equity to hold: 0.05 is 5%."))
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("weight", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.TargetWeight(symbol, numbers["weight"])

    def describe(self) -> str:
        return f"target a weight of {self.weight.describe()}"


class TargetQuantityAction(Action):
    type: Literal["target_quantity"] = "target_quantity"
    title: ClassVar[str] = "Target a share count"
    meaning: ClassVar[str] = (
        "Sets how many whole shares of the symbol to hold; a fraction is cut (270.27 holds 270). The "
        "allocation counts it against its limits, and may leave the symbol out or cut it to fewer whole "
        "shares. The cut is sized at the data date's close, even for a stop or limit order. A stock with no "
        "close on the data date isn't cut."
        " Like target_weight, it applies again at every decision the rule matches, so a partial sale "
        "is bought back unless the rule matches only when no position is open, as the example's p1 does. "
        "Later Portfolio rules don't run for the symbol.")
    quantity: Expr = Field(**text(
        "Shares", "shares", "Number of shares to hold; a fraction is cut to a whole number (12.9 holds 12)."))
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("quantity", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.TargetQuantity(symbol, numbers["quantity"])

    def describe(self) -> str:
        return f"target a quantity of {self.quantity.describe()}"


class ExitAction(Action):
    """Exit the whole position. Terminal."""

    type: Literal["exit"] = "exit"
    title: ClassVar[str] = "Exit the position"
    meaning: ClassVar[str] = (
        "Sells the whole position. The sale fills as its Execution order does: a market order fills at the "
        "next open. Later Portfolio rules don't run for the symbol. Use it when the setup is over; Risk sells "
        "for protection with exit_fraction 1.")

    def _effect(self, symbol, numbers):
        return fx.Exit(symbol)

    def describe(self) -> str:
        return "exit the whole position"


# --- Risk -------------------------------------------------------------------------------


class ExitFractionAction(Action):
    """Exit a fraction of the position. A fraction of 1 is terminal."""

    type: Literal["exit_fraction"] = "exit_fraction"
    title: ClassVar[str] = "Sell part of the position"
    meaning: ClassVar[str] = (
        "Multiplies the symbol's new target weight, after the allocation, by 1 − fraction. With no new "
        "weight, with a share target or without a price, it sells that fraction of the share target or of "
        "the position, rounded down to whole shares, so half of one share sells nothing. A full Portfolio "
        "exit stays full, and several fractions apply in rule order. A fraction of 1 sells everything, and "
        "later Risk rules don't run for the symbol.")
    fraction: Expr = Field(**text("Fraction", "fraction", "Share of the position to sell: 0.5 is half, 1 is all."))
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("fraction", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.ExitFraction(symbol, numbers["fraction"])

    def describe(self) -> str:
        value = getattr(self.fraction, "value", None) if self.fraction.type == "lit" else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if value >= 1:
                return "sell all of the position"
            return f"sell {round(value * 100, 4):g}% of the position"
        return f"sell {self.fraction.describe()} of the position"


class SetStopAction(Action):
    """Set the protective stop. The price is a raw traded price (ADR 0015)."""

    type: Literal["set_stop"] = "set_stop"
    title: ClassVar[str] = "Set the stop"
    meaning: ClassVar[str] = (
        "Records the price below which you mean to sell. It sends no order by itself: your Risk rule that "
        "compares the price with the stop does the selling. That sale is ordered at the decision and fills "
        "as its Execution order does: a market order at the open fills at the next open; one at the close, "
        "under Trade at the close, at that close. If the entry attached a stop (Execution), that resting order moves to the new "
        "price from the next session. In one pass every rule reads the stop as it stood when the pass "
        "started, the last stop set wins, and Risk rules not yet matched run again on the new stop.")
    price: Expr = Field(**text("Stop price", "price", "The stop price, as traded (not adjusted)."))
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("price", RAW_PRICE),)

    def _effect(self, symbol, numbers):
        return fx.SetStop(symbol, numbers["price"])

    def describe(self) -> str:
        return f"set the stop at {self.price.describe()}"


class CooldownAction(Action):
    type: Literal["cooldown"] = "cooldown"
    title: ClassVar[str] = "Start a cooldown"
    meaning: ClassVar[str] = (
        "Makes sym.cooldown_active true for the given number of sessions, counting this decision. Portfolio "
        "has already run this decision, so its rules see it on the next sessions − 1 decisions. It is only a "
        "fact: nothing stops an entry unless a rule reads it.")
    sessions: Expr = Field(**text(
        "Sessions", "sessions",
        "How many sessions the cooldown runs, counting this one; a fraction is cut to a whole number (2.9 "
        "gives 2)."))
    numeric_inputs: ClassVar[tuple[NumericInput, ...]] = (NumericInput("sessions", SCALE_FREE),)

    def _effect(self, symbol, numbers):
        return fx.Cooldown(symbol, numbers["sessions"])

    def describe(self) -> str:
        return f"start a cooldown of {self.sessions.describe()} sessions"


class PauseEntriesAction(Action):
    """Pause new entries for a number of calendar days (ADR 0033). Exits still run."""

    type: Literal["pause_entries"] = "pause_entries"
    title: ClassVar[str] = "Pause new entries"
    meaning: ClassVar[str] = (
        "From this decision until the given number of calendar days after it, drops Portfolio targets that "
        "open a position and holds a raise at the current weight; sales still run. A pause already in force "
        "is not extended.")
    days: Expr = Field(**text(
        "Calendar days", "calendar_days",
        "How many calendar days after this decision's date the pause lasts, including that last day; a "
        "fraction is cut to whole days."))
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
    ``stop_limit`` are buy orders. ``attach_stop`` is the only sell stop that rests at the
    broker, once the entry fills; Risk's ``set_stop`` moves it, and without it a stop is a value
    Risk rules compare with the price.
    """

    type: Literal["order"] = "order"
    title: ClassVar[str] = "Place an order"
    meaning: ClassVar[str] = (
        "How Execution carries out a target: the order type, when it works and its prices. A run carries out "
        "a market order at the open, or at the close under Trade at the close, and a limit, stop or stop_limit "
        "order for the day; Check refuses any other combination. A day order not filled by the close is "
        "canceled, so every order ends before the next decision, except an attached stop, which keeps working and doesn't block new orders. A symbol "
        "with an order still open at the broker gets no new order, which only happens live. Every fill pays "
        "the run's stated slippage and commission.")
    order_type: fx.OrderType = Field(**text(
        "Order type", "text",
        "market, limit, stop or stop_limit. market fills when its session says, at the open, or at the close under Trade at the close, "
        "whatever the price; limit fills only "
        "when the price reaches its limit; stop is a buy stop that buys once the price rises to it, the usual "
        "breakout entry; stop_limit is a buy stop that won't pay more than its limit. stop and stop_limit "
        "only buy: Check requires order.side = \"buy\" in the rule's condition.",
        summary="Market fills whatever the price; limit only at its price or better; a buy stop buys once the price rises to it (the usual breakout entry); a buy stop-limit won't pay more than its limit.",
        unit_text="choice",
        values={"market": {"title": "Market"}, "limit": {"title": "Limit"}, "stop": {"title": "Buy stop"}, "stop_limit": {"title": "Buy stop-limit"}}))
    session: fx.OrderSession = Field(**text(
        "When it works", "text",
        "open: a market order fills at the next open: the same session's under Trade at the open, the next "
        "session's under Trade at the close. close: a market order fills at the decision session's close, "
        "only under Trade at the close. day: a limit, stop or stop_limit order works one whole session, the "
        "next one under Trade at the close, and is judged on that session's daily bar (open, high, low, "
        "close). The schema also accepts limit at the open or close, and market at the close under Trade at "
        "the open, but Check refuses them: the runtime doesn't place them yet.",
        summary="Open and close are for market orders (close only under Trade at the close); day is for limit, stop and stop-limit orders, judged on the whole session's bar.",
        unit_text="choice",
        values={"open": {"title": "At the open"}, "close": {"title": "At the close"}, "day": {"title": "For the day"}}))
    limit: Expr | None = Field(default=None, **text(
        "Limit price", "price",
        "The worst price the order should get, as traded. A buy limit fills if the day's low reaches it, at "
        "the open or the limit, whichever is lower; a sell limit fills if the high reaches it, at the open or "
        "the limit, whichever is higher. A stop_limit's limit is at or above its stop, and it doesn't fill "
        "if the open is already above the limit. The run's slippage moves the fill against you, but never past "
        "the limit: a buy never records more than its limit, and a sell never less.",
        summary="The worst price the order should get. Slippage never takes the fill past it.",
        unit_text="$ a share, as traded"))
    tif: fx.TimeInForce = Field(default="day", **text(
        "Time in force", "text",
        "Only day: an order not filled by the close of the session it works in is canceled. The next decision "
        "may place it again.",
        summary="An order not filled by the close of its session is canceled; the next decision may place it again.",
        unit_text="fixed: Day",
        values={"day": {"title": "Day"}}))
    stop: Expr | None = Field(default=None, **text(
        "Buy stop price", "price",
        "The price that triggers a stop or stop_limit buy, as traded. It triggers if the day's high reaches "
        "the stop, and fills at the stop, or at the open if the open is already above it (a gap fills "
        "worse). The run's slippage is added on top.",
        summary="The price that triggers a buy stop or stop-limit. A gap above it fills at the open, which is worse.",
        unit_text="$ a share, as traded"))
    attach_stop: Expr | None = Field(default=None, **text(
        "Attached stop", "price",
        "A protective sell stop, as traded, placed once the entry fills. It keeps working until it fills, "
        "the position is sold, or a Risk set_stop moves it from the next session. It sells when the day's "
        "low reaches it, at the stop, or at the open if the open is already below it; the run's slippage is "
        "added on top. It can fill in the entry's own session: when the daily bar can't tell which came "
        "first, it is assumed to fill and the report marks it. Under Trade at the close, an entry filled at "
        "the close starts its stop on the next session, so it can't fill in the entry's own session. Use it "
        "only on buys.",
        summary="A protective sell stop placed once the entry fills. It is the only stop that rests with the broker and works inside the day.",
        unit_text="$ a share, as traded"))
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
        if (self.order_type, self.session) == ("market", "close"):
            return text  # it fills at the close, so a time in force adds nothing (#839)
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
