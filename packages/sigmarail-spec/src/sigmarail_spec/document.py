"""SigmaRail strategy document, version 3 (ADR 0009, design section 4.7).

A document has ``params``, ``defs``, a ``schedule`` and the five fixed slots. Every slot is
a rule list (ADR 0005); Universe adds its SQL query and Portfolio its allocation block
(ADR 0013). Every field is required: there are no defaults (ADR 0007), and ``risk`` states
``{"mode": "none"}`` explicitly when the strategy has no risk rules.

``defs`` are named expressions referenced as ``{"type": "ref", "ns": "def", "field": ...}``.
They are inlined before validation and execution, so SQL and Python see one tree.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from .lang import (
    HISTORY_TYPES,
    MAX_HISTORY_SESSIONS,
    CheckContext,
    Diagnostic,
    FieldCatalog,
    FieldSpec,
    Node,
    Ref,
    ResultType,
    check_expr,
    history_lookback,
    parse_expr,
)
from .lang.query import Query, check_query, unsupported_look_back_reads
from .lang.schema import Unit
from .lang.values import Basis
from .lang.screener import screener_catalog
from .lang.nodes import All, In, Lit, Ref
from .rules import InsightAction, Rule, validate_rules
from .rules.actions import text as _text
from .rules.order_sides import multiple_orders, uncovered_sides

DOCUMENT_KIND = "sigmarail.strategy"
DOCUMENT_VERSION = 3

#: State fields rules may read (ADR 0012). Prices are raw (ADR 0015). Python backend only:
#: state never reaches SQL. Each field's title, unit and meaning state what the v3 runtime
#: computes (``sigmarail_lab/v3/state.py``), in words for a person (ADR 0082).
_PY = frozenset({"python"})


def _state(ns: str, name: str, type_: ResultType, unit: Unit, title: str, meaning: str,
           basis: Basis = "none") -> FieldSpec:
    return FieldSpec(ns, name, type_, basis, _PY, title=title, unit=unit, meaning=meaning)


STATE_FIELDS: tuple[FieldSpec, ...] = (
    _state("pos", "is_open", "bool", "bool", "Position open",
           "True when the strategy holds shares of this symbol at this decision."),
    _state("pos", "quantity", "number", "shares", "Shares held",
           "Shares of this symbol held at this decision; 0 when there is no position."),
    _state("pos", "entry_price", "number", "price", "Average entry price",
           "The average price paid for the shares held, as traded, divided by the split ratio when the "
           "stock splits. Buying more re-averages it; selling part leaves it unchanged.", "raw"),
    _state("pos", "entry_date", "string", "date", "Entry date",
           "The date of the session whose fill opened the position. Buying more does not change it."),
    _state("pos", "days_held", "number", "sessions", "Sessions held",
           "Trading sessions from the session the position opened in to the decision's data date, one more "
           "each session. Under Trade at the open it is 0 at the first decision after the fill. Under Trade "
           "at the close, a fill at the close reads 1 at the next decision, and a fill during a session reads "
           "0 at that session's closing decision. It counts sessions, not calendar days, and buying more does "
           "not reset it."),
    _state("pos", "last_price", "number", "price", "Last close",
           "The symbol's close on the decision's data date (the session before the decision), as traded, "
           "divided by the ratio when a split takes effect at this decision. With no close for that "
           "session, the last close known, or the fill price if there is none since the fill.", "raw"),
    _state("pos", "highest_price", "number", "price", "Highest close since entry",
           "The highest of the entry fill price and every close since the position opened, as traded. "
           "Divided by the ratio on a split. An add's fill price is not included.", "raw"),
    _state("pos", "lowest_price", "number", "price", "Lowest close since entry",
           "The lowest of the entry fill price and every close since the position opened, as traded. "
           "Divided by the ratio on a split. An add's fill price is not included.", "raw"),
    _state("pos", "return", "number", "fraction", "Return since entry",
           "The last close divided by the average entry price, minus 1: 0.10 is a 10% gain. Dividends "
           "go to cash and are not counted here."),
    _state("pos", "weight", "number", "fraction", "Position weight",
           "The position's value at the last close as a share of account equity: 0.05 is 5%. 0 when "
           "there is no position; unknown when equity is not above 0."),
    _state("pos", "initial_stop", "number", "price", "First stop",
           "The first stop price set on the position, by a Risk set_stop or an order's attached stop, as "
           "traded. Later stops do not change it. Unknown until a stop is set. Divided by the ratio on a "
           "split.", "raw"),
    _state("pos", "stop", "number", "price", "Current stop",
           "The latest stop price set on the position, as traded. A stop set only by a Risk rule places no "
           "order: a Risk rule must compare the price with it and exit, and that sale fills as its "
           "Execution order does. If the entry attached a stop, the resting broker order moves to each later "
           "stop from the next session. Unknown until a stop is set. Divided by the ratio on a split.", "raw"),
    _state("pos", "r", "number", "ratio", "Gain in R",
           "The gain per share divided by the risk per share at the first stop: (last close − average entry "
           "price) ÷ (average entry price − first stop). 1 means the gain equals that risk. Unknown until a "
           "stop is set, or when the first stop equals the average entry price. Measured against the first "
           "stop, it only means something when that stop is below the entry price."),
    # ADR 0040: the setup of the candidate whose entry opened the position.
    _state("pos", "entry_setup", "string", "text", "Entry setup",
           "The setup of the insight behind the order that opened the position: the setup the insight "
           "names, or the id of the Alpha rule that made it. Buying more does not change it."),
    # ADR 0044: the position's entries, each one order that increased it. Prices are raw and
    # rescale with splits; a position without recorded entries reads as one entry.
    _state("pos", "entry_count", "number", "count", "Number of entries",
           "Orders that bought shares into the position, counting the one that opened it. The fills of "
           "one order count once."),
    _state("pos", "first_entry_price", "number", "price", "First entry price",
           "The average fill price of the order that opened the position, as traded. Divided by the ratio "
           "on a split.", "raw"),
    _state("pos", "last_entry_price", "number", "price", "Latest entry price",
           "The average fill price of the latest order that bought shares into the position, as traded. "
           "Divided by the ratio on a split.", "raw"),
    _state("pos", "sessions_since_entry", "number", "sessions", "Sessions since latest entry",
           "Trading sessions from the session of the latest order that bought shares to the decision's data "
           "date. Under Trade at the open it is 0 at the first decision after its fill. Under Trade at the "
           "close, a fill at the close reads 1 at the next decision, and a fill during a session reads 0 at "
           "that session's closing decision."),
    _state("pos", "last_entry_setup", "string", "text", "Latest entry setup",
           "The setup of the latest order that bought shares into the position."),
    # ADR 0091 rule 1: open risk to the stop, as a share of equity.
    _state("pos", "open_risk", "number", "fraction", "Open risk",
           "What the position would lose if it sold at its stop, as a share of equity: (average entry − "
           "stop) × shares ÷ equity, so 0.01 is 1%. A stop at or above the average entry counts as 0, so a "
           "stop moved to breakeven frees its risk. A gap through the stop isn't counted. Unknown with no "
           "stop, or when equity is not above 0."),
    # ADR 0092: the position's trims and the size of its entries. A full close clears them.
    _state("pos", "trim_count", "number", "count", "Number of trims",
           "Sales that made the position smaller without closing it, since it opened: a sale by any rule or "
           "a partial fill of its attached stop. Several sales between two decisions count once, and buying "
           "more doesn't change it. Unknown with no position."),
    _state("pos", "first_entry_quantity", "number", "shares", "Shares in the first entry",
           "Shares bought by the order that opened the position, all its fills. Trims don't change it. "
           "Multiplied by the ratio on a split."),
    _state("pos", "last_entry_quantity", "number", "shares", "Shares in the latest entry",
           "Shares bought by the latest order that bought into the position, all its fills; the same as "
           "the first entry's until the first add. Trims don't change it. Multiplied by the ratio on a "
           "split."),
    _state("pos", "peak_quantity", "number", "shares", "Most shares held",
           "The most shares the position has held since it opened. Compared with the shares held now, it "
           "shows how much has been sold. Multiplied by the ratio on a split."),
    _state("sym", "cooldown_active", "bool", "bool", "Cooldown running",
           "True while a cooldown a Risk rule started on this symbol is still running. It only reports: "
           "nothing stops a new entry unless a rule reads it."),
    _state("sym", "days_since_exit", "number", "sessions", "Sessions since exit",
           "Trading sessions from the session in which a position in this symbol was last fully sold to the "
           "decision's data date. Under Trade at the open it is 0 at the first decision after that sale. "
           "Under Trade at the close, a sale at the close reads 1 at the next decision, and a sale during a "
           "session reads 0 at that session's closing decision. It counts sessions, not calendar days. "
           "Unknown if no position in it was closed in this run."),
    _state("sym", "exit_count", "number", "count", "Number of exits",
           "Times a position in this symbol was fully sold in this run."),
    # ADR 0091 rule 3: the symbol's last closed trade, first buy to flat, net of fees.
    _state("sym", "last_trade_return", "number", "fraction", "Last trade's return",
           "The return of this symbol's most recent closed trade, which runs from the buy that opens a "
           "position to the sale that leaves it flat: its sales minus its buys and every fee, divided by "
           "its buys, so 0.05 is a 5% gain. Unlike the position's return, it is a finished result. Unknown "
           "before the symbol's first close in the run, and unknown when the trade's fills don't all explain "
           "it: shares bought or sold with no fill reported, a sale larger than the trade's fills, or a "
           "position open before its fills were recorded."),
    # ADR 0042: whether the symbol has a close for the decision's data date, and sessions
    # since its last close (0 when known, unknown if it never had one in the run).
    _state("sym", "price_known", "bool", "bool", "Price known",
           "True when the symbol has a close for the decision's data date. Without one, a weight target "
           "can't be turned into shares."),
    _state("sym", "sessions_since_price", "number", "sessions", "Sessions since last close",
           "Trading sessions since the symbol's last close: 0 when it has one for the data date, unknown "
           "if it never had one in this run."),
    _state("order", "is_pending", "bool", "bool", "Order working",
           "True when an order for this symbol is still open at the broker; Execution places no new order "
           "for it. In a backtest it is false at every decision, because each order ends before the next "
           "one. A resting attached stop does not count."),
    _state("order", "pending_quantity", "number", "shares", "Shares still to fill",
           "Shares the working order still has to fill: positive to buy, negative to sell, 0 with no "
           "working order. A resting attached stop does not count."),
    _state("order", "last_status", "string", "text", "Latest order status",
           "What happened to the symbol's latest order, as known at this decision: none, submitted, "
           "partial, filled, rejected or canceled. A day order that ends unfilled reads canceled; one "
           "that filled in part reads partial. With daily bars an order fills whole unless the run's costs "
           "cap how many shares a fill may take; then it reads partial and the rest is canceled at the "
           "close."),
    _state("order", "days_since_reject", "number", "sessions", "Sessions since rejection",
           "Trading sessions since the symbol's last rejected order. It counts sessions, not calendar "
           "days. Unknown if no order was rejected. An order is rejected when it needs more buying power "
           "than the account has at submission, priced at the data date's close; a gap at the open doesn't "
           "reject an order."),
    # ADR 0050: buy or sell, the side of the order an Execution rule decides; unknown before
    # targets exist (Portfolio, Risk).
    _state("order", "side", "string", "text", "Order side",
           "buy or sell: the side of the order that carries out the target being decided. Known only in "
           "Execution; unknown in the other slots."),
    # Account money is in dollars at traded prices, the same basis as position prices (ADR 0015).
    _state("acct", "equity", "number", "dollars", "Account equity",
           "Cash plus every holding valued at its last close, in dollars.", "raw"),
    _state("acct", "cash", "number", "dollars", "Cash",
           "Cash in the account after the fills since the last decision, in dollars.", "raw"),
    _state("acct", "cash_pct", "number", "fraction", "Cash share",
           "Cash as a share of equity: 0.2 is 20%. Unknown when equity is not above 0."),
    _state("acct", "buying_power", "number", "dollars", "Buying power",
           "Dollars available to buy with. The account holds cash and long positions only, so this "
           "equals cash.", "raw"),
    _state("acct", "invested_weight", "number", "fraction", "Invested share",
           "All holdings at their last close as a share of equity: 0.9 is 90% invested. Unknown when "
           "equity is not above 0."),
    _state("acct", "positions_count", "number", "count", "Open positions",
           "How many symbols the strategy holds at this decision."),
    _state("acct", "slots_free", "number", "count", "Free position slots",
           "The allocation's max_positions minus the open positions, never below 0."),
    # ADR 0033: peak and drawdown on settled equity at each decision; paused while
    # a pause_entries effect is in force.
    _state("acct", "peak_equity", "number", "dollars", "Peak equity",
           "The highest equity at any decision so far, in dollars. When a pause on entries ends, it "
           "starts again from that decision's equity.", "raw"),
    _state("acct", "drawdown", "number", "fraction", "Drawdown",
           "How far equity is below its peak: (peak − equity) ÷ peak, so 0.1 is 10% below and 0 is at "
           "the peak. Unknown when the peak is not above 0."),
    _state("acct", "paused", "bool", "bool", "Entries paused",
           "True while a pause a Risk rule started is in force. Portfolio targets that open a position are "
           "then dropped and a raise is held at the current weight; sales still run."),
    # ADR 0042: holdings without a close for the data date, by count and by weight at their
    # last known close.
    _state("acct", "stale_positions", "number", "count", "Holdings without a price",
           "How many holdings have no close for the decision's data date. They are valued at their last "
           "known close."),
    _state("acct", "stale_weight", "number", "fraction", "Weight without a price",
           "The holdings with no close for the data date, at their last known close, as a share of "
           "equity. Unknown when equity is not above 0."),
    # ADR 0091: open risk across positions, the account's recent return and its losing streak.
    _state("acct", "open_risk", "number", "fraction", "Open risk, all positions",
           "Every open position's open risk added up: what the account would lose if every stop were hit "
           "at its price, as a share of equity. 0 with no positions. Unknown if any open position's is "
           "unknown, such as one with no stop, so a cap on it holds entries back rather than letting them "
           "through."),
    _state("acct", "last_session_return", "number", "fraction", "Return over the last session",
           "Equity divided by the equity at the previous decision, minus 1: −0.01 is a 1% loss. It counts "
           "open and closed gains and losses and fees. Unknown at the run's first decision."),
    _state("acct", "week_return", "number", "fraction", "Return this week",
           "Equity divided by the equity at the last data date before this decision session's calendar "
           "week (Monday to Sunday), minus 1. It is 0 at a week's first decision, so a weekly loss limit "
           "clears when a new week starts; after a holiday Monday, Tuesday's decision still reads 0. "
           "Unknown in the run's first week."),
    _state("acct", "loss_streak", "number", "count", "Losing trades in a row",
           "Closed trades in a row, across all symbols and counting back from the latest, that lost money "
           "after fees. A trade runs from the buy that opens a position to the sale that leaves it flat. "
           "One that breaks even or gains resets it to 0. After a trade whose result is unknown, because its "
           "fills don't all explain it, the streak is unknown, so a rule on it holds back, until a later "
           "trade breaks even or gains and resets it to 0; a loss in between doesn't make it known. 0 before "
           "any trade closes. Not the trades table's count, which closes a trade at every sale."),
    # The candidate's latest Alpha insight, for Portfolio rules. Not named in ADR 0012;
    # these are the Insight effect's fields (ADR 0005), with its setup (ADR 0040).
    _state("cand", "direction", "string", "text", "Insight direction",
           "up, from the symbol's live Alpha insight: SigmaRail is long only, and Check refuses any other "
           "direction. It is only an input: it buys or sells nothing unless a Portfolio rule reads it. "
           "Unknown when the symbol has no live insight."),
    _state("cand", "period_days", "number", "sessions", "Insight life",
           "How many decisions the insight lives, as its Alpha rule gave it, counting the decision that "
           "made it. It counts sessions, not calendar days: 1 means only that decision."),
    _state("cand", "confidence", "number", "ratio", "Insight confidence",
           "The confidence number the Alpha rule gave the insight. Only rules that read it use it. "
           "Unknown when the insight gave none."),
    _state("cand", "weight", "number", "fraction", "Insight weight",
           "The weight the Alpha rule gave the insight. Allocation ignores it: only Portfolio rules that "
           "read it use it. Unknown when the insight gave none."),
    _state("cand", "setup", "string", "text", "Insight setup",
           "The setup the insight names, or the id of the Alpha rule that made it."),
)

#: Fields that hold a setup name (ADR 0040).
SETUP_FIELDS = frozenset({("cand", "setup"), ("pos", "entry_setup"), ("pos", "last_entry_setup")})

#: Market fields (ADR 0033): one row per decision from ``regime_signals_canonical``, the
#: macro columns of its SPY row, read as of the screener's data date (ADR 0015). Names
#: are the source columns (ADR 0021). The per-ticker ``*_self`` columns are not market data.
#: The text states what the table's SQL computes (``100-schema-regime_signals_canonical.sql``).
MARKET_TABLE = "regime_signals_canonical"
MARKET_TICKER = "SPY"
_MARKET_WHEN = (" Read for the decision's data date; unknown when there is no market row for it or the row "
                "has no value.")
#: Scores whose SQL turns a missing input into 0.5 (``ifNull(z, 0)`` before the squeeze): never
#: unknown while the market row exists.
_MARKET_WHEN_FILLED = {
    "s_ma200_macro": " Read for the decision's data date; unknown when there is no market row for it. A "
                     "missing SPY distance reads 0.5, not unknown.",
    "s_vix": " Read for the decision's data date; unknown when there is no market row for it. A missing VIX "
             "close reads 0.5, not unknown.",
}
_MARKET_TEXT: tuple[tuple[str, Unit, str, str], ...] = (
    ("s_ma200_macro", "ratio", "Market trend score",
     "How far SPY's close is above its 200-day average, compared with the last 504 sessions and squeezed "
     "to 0–1: 0.5 is a usual distance, higher is a stronger uptrend."),
    ("s_ma200_macro_raw", "fraction", "SPY distance from its 200-day average",
     "(SPY close − its 200-day average) ÷ that average: 0.05 is 5% above."),
    ("s_breadth200", "ratio", "Breadth above 200-day score",
     "The share of stocks closing above their 200-day average, held to 0–1."),
    ("s_breadth200_raw", "fraction", "Breadth above 200-day average",
     "The share of stocks closing above their 200-day average: 0.6 is 60%."),
    ("s_breadth50", "ratio", "Breadth above 50-day score",
     "The share of stocks closing above their 50-day average, held to 0–1."),
    ("s_breadth50_raw", "fraction", "Breadth above 50-day average",
     "The share of stocks closing above their 50-day average: 0.6 is 60%."),
    ("s_vix", "ratio", "Volatility stress score",
     "The VIX close compared with the last 63 sessions and squeezed to 0–1: 0.5 is usual, higher is more "
     "stress."),
    ("s_vix_raw", "ratio", "VIX close",
     "The VIX index's close, in index points (20 is a VIX of 20)."),
    ("s_thrust", "ratio", "Breadth thrust in the last 20 sessions",
     "1 when a breadth thrust happened in the last 20 sessions, otherwise 0."),
    ("s_thrust_raw", "count", "Breadth thrust today",
     "1 on a session with a breadth thrust, otherwise 0. A thrust is the 5-session average of breadth "
     "above the 50-day average rising by 0.18 in 10 sessions, or at 0.60 or more while it was below 0.45 "
     "five sessions earlier."),
    ("s_risk_off", "ratio", "Risk-off score",
     "The risk-off count below divided by 3: 0, 1/3, 2/3 or 1."),
    ("s_risk_off_raw", "count", "Risk-off signals",
     "How many of three risk-off signals are on, 0 to 3: breadth above the 200-day average (5-session "
     "average) below 45%, SPY closing below its 200-day average, and the VIX more than one standard "
     "deviation above its 63-session average."),
)
MARKET_FIELDS: tuple[FieldSpec, ...] = tuple(
    FieldSpec("mkt", name, "number", backends=_PY, title=title, unit=unit,
              meaning=meaning + _MARKET_WHEN_FILLED.get(name, _MARKET_WHEN))
    for base in ("s_ma200_macro", "s_breadth200", "s_breadth50", "s_vix", "s_thrust", "s_risk_off")
    for name, unit, title, meaning in _MARKET_TEXT
    if name in (base, f"{base}_raw")
)

#: Suffixes of the ``grp`` fields each group limit adds (ADR 0045): ``grp.<by>_positions``
#: and ``grp.<by>_weight``, the holdings and their current weights in the symbol's group.
GROUP_FIELD_SUFFIXES = ("positions", "weight")

#: Title, unit and meaning of each ``grp`` suffix (ADR 0082); ``{by}`` is the group limit's field.
GROUP_FIELD_TEXT: dict[str, tuple[str, Unit, str]] = {
    "positions": ("Holdings in the group", "count",
                  "How many symbols the strategy holds in this symbol's {by} group, before this decision's "
                  "targets. Unknown when the symbol's {by} is unknown."),
    "weight": ("Group weight", "fraction",
               "The holdings in this symbol's {by} group at their last close, as a share of equity, before "
               "this decision's targets. Unknown when the symbol's {by} is unknown."),
}

#: ``row.in_universe``: whether the symbol is a Universe member this decision (ADR 0042).
IN_UNIVERSE = FieldSpec(
    "row", "in_universe", "bool", backends=_PY, title="In the universe", unit="bool",
    meaning="True when the Universe rules included the symbol's query row this decision. A holding outside "
            "the universe still runs through the later slots with this false.",
)

#: The confirmed regime state a document's ``regime`` block declares (ADR 0033), as
#: ``sigmarail_lab/v3/regime.py`` computes it.
REGIME_FIELDS: tuple[FieldSpec, ...] = (
    _state("regime", "score", "number", "ratio", "Regime score",
           "This decision's weighted average of the market fields the regime block weights; a field with "
           "no value adds 0 but its weight still counts. Unknown when there is no market row. Readable only "
           "when the document declares a regime block."),
    _state("regime", "on", "bool", "bool", "Regime on",
           "The confirmed regime. It turns on after confirm_on decisions in a row with the score at or above "
           "the threshold, and off after confirm_off decisions in a row below it. With no market row, "
           "missing: block counts an off day and reads off; allow reads on. Readable only when the document "
           "declares a regime block."),
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class ParamSpec(_Model):
    """A declared, tunable value (design section 4.10). Optimization varies only these."""

    type: Literal["number", "bool", "string"] = Field(**_text(
        "Type", "text", "number, bool or string: what kind of value the parameter holds.",
        summary="What kind of value the parameter holds.",
        unit_text="choice",
        values={"number": {"title": "Number"}, "bool": {"title": "True/false"}, "string": {"title": "Text"}}))
    value: float | bool | str = Field(**_text(
        "Value", "text",
        "The value every rule reads as param.name: a number, true or false, or text, as the type says. It is "
        "never unknown."))
    min: float | None = Field(default=None, **_text(
        "Lowest value to try", "ratio",
        "For number parameters only: the lowest value an optimization may try. The value must not be below it."))
    max: float | None = Field(default=None, **_text(
        "Highest value to try", "ratio",
        "For number parameters only: the highest value an optimization may try. The value must not be above it."))

    @model_validator(mode="after")
    def _consistent(self) -> ParamSpec:
        check_param_value(self, self.value, "value")
        if self.type != "number" and (self.min is not None or self.max is not None):
            raise ValueError("min and max apply only to number parameters")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min is above max")
        return self


def check_param_value(spec: ParamSpec, value: Any, what: str) -> None:
    if spec.type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{what} must be a finite number")
        if spec.min is not None and value < spec.min:
            raise ValueError(f"{what} {value} is below min {spec.min}")
        if spec.max is not None and value > spec.max:
            raise ValueError(f"{what} {value} is above max {spec.max}")
    elif spec.type == "bool" and not isinstance(value, bool):
        raise ValueError(f"{what} must be true or false")
    elif spec.type == "string" and not isinstance(value, str):
        raise ValueError(f"{what} must be a string")


#: Each ``schedule.decide`` value's title and meaning (ADR 0096). A new decision mode is a new
#: value here with its own record; nothing may treat the schedule as two-valued.
DECIDE_VALUES: dict[str, dict[str, str]] = {
    "before_open": {
        "title": "Trade at the open",
        "meaning": (
            "Decides before the session opens, on data through the previous session's close, so a rule "
            "can't react to today's open. A market order at the open fills at that open; a limit, stop or "
            "stop_limit day order works through that session."),
    },
    "at_close": {
        "title": "Trade at the close",
        "meaning": (
            "Decides at the session's close, on data through that close. A market order at the close fills "
            "at that close, with the run's costs and slippage on top. A market order at the open fills at the "
            "next session's open, and a limit, stop or stop_limit day order works through the next session "
            "and is canceled at its close. A stop the day's low reached has already sold before the "
            "decision. A backtest decides on the close itself, as its stand-in for the price live trading "
            "will read: live decides at 15:47 ET on prices cut at 15:45 from the broker's IEX feed, because "
            "closing orders are due by 15:50 (ADR 0098). A live deployment is refused until live trading at "
            "the close is built; backtests run now."),
    },
}


class Schedule(_Model):
    """When a strategy decides and trades (ADR 0015, 0096): one value of ``DECIDE_VALUES``."""

    decide: Literal["before_open", "at_close"] = Field(
        title="When it trades", description=(
            "When the strategy decides and when its orders work: Trade at the open (before_open) or Trade at "
            "the close (at_close). Each value's own text says what it does."),
        json_schema_extra={"unit": "text", "values": DECIDE_VALUES, "unit_text": "choice",
                           "summary": "When the strategy decides and when its orders work."})
    minutes: int | None = Field(default=None, ge=1, le=360, **_text(
        "Minutes before the open", "count",
        "Only under Trade at the open, where it is required: how many minutes before the open the strategy "
        "decides. Only 30 is accepted today. It changes no price or fill. Leave it out under Trade at the "
        "close: a backtest decides on the stored close.",
        summary="Only under Trade at the open, where it is required. Only 30 is accepted today. It changes no price or fill.",
        unit_text="minutes"))

    @model_validator(mode="after")
    def _minutes_for_before_open(self) -> "Schedule":
        if self.decide == "before_open" and self.minutes is None:
            raise ValueError("schedule.minutes is required when decide is before_open")
        return self


class UniverseSlot(_Model):
    query: Query
    rules: list[Rule]


class RuleSlot(_Model):
    rules: list[Rule]


class AllocationKey(_Model):
    expr: Any
    direction: Literal["asc", "desc"]


class GroupLimit(_Model):
    """A cap on positions and weight per group of symbols, such as a sector (ADR 0045).

    ``by`` names a string field of the Universe query. The limits are expressions over
    literals and ``param``. ``overflow`` decides what happens to a candidate that would take
    the group past ``max_weight``: ``skip`` it, or ``clip`` it to the room left.
    """

    by: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$", **_text(
        "Group by", "text",
        "A text field the Universe query returns that names each stock's group, such as sector. A stock whose "
        "group is unknown belongs to no group, so this limit doesn't apply to it."))
    max_positions: Any = Field(**_text(
        "Most positions in a group", "count",
        "The most holdings in one group. Holdings count first; a new candidate whose group is full is skipped, "
        "and later candidates are still considered."))
    max_weight: Any = Field(**_text(
        "Largest group weight", "fraction",
        "The most of equity one group may hold after this decision's buys: 0.3 is 30%. Holdings that grow past "
        "it are not sold."))
    overflow: Literal["skip", "clip"] = Field(**_text(
        "When the group's weight is full", "text",
        "What happens to a candidate that would take its group past max_weight: skip leaves it out; clip cuts it "
        "to the room left, which makes that position smaller than planned."))


class Allocation(_Model):
    """The Portfolio allocation step (ADR 0013). Every field is required except ``groups``.

    ``groups`` (ADR 0045) is the one optional field: absent means no group limits, and an
    empty list is invalid, so a document has one canonical form.
    """

    order_by: list[AllocationKey] = Field(**_text(
        "Candidate order", "text",
        "Which candidates get the money first when there are more setups than room: expressions, each ascending "
        "or descending, such as rs_rating descending. Holdings keep their weight first; adds to holdings, then "
        "new candidates, are taken in this order while the limits allow. An unknown value sorts last, and ties "
        "go by ticker, A to Z.",
        summary="Who gets the money first when there are more candidates than room, such as RS rating, highest first.",
        unit_text="choose a value, then ascending or descending"))
    max_positions: Any = Field(**_text(
        "Most positions", "count",
        "The most stocks held at once. A new candidate that would go past it is skipped, and later ones are "
        "still checked; an add to a holding takes no slot. With a fixed risk per trade, max_positions × risk "
        "per trade is about the most the account loses if every stop is hit at once, before gaps.",
        summary="The most stocks held at once. A new one past it is skipped; an add to a holding takes no slot.",
        unit_text="stocks"))
    max_weight: Any = Field(**_text(
        "Largest position", "fraction",
        "The largest share of equity a new target or an add may take: 0.25 is 25%. A bigger target is "
        "cut to it. A share target is cut to whole shares, rounded down, unless the stock has no close on "
        "the data date. It limits buying only: a holding that grows past it isn't sold down.",
        summary="The most equity one new target or add may take. It limits buying only: a holding that grows past it isn't sold down.",
        unit_text="share of equity: 0.25 = 25%",
        display="percent_of_equity"))
    max_exposure: Any = Field(**_text(
        "Most invested", "fraction",
        "The most of equity that entries and adds may bring the invested total to: 1.0 is fully invested. The "
        "room for new buying is the smaller of max_exposure and 1 − cash_buffer. Holdings that grow past it are "
        "not cut.",
        summary="The most equity entries and adds may bring the invested total to. Holdings that grow past it aren't cut.",
        unit_text="share of equity: 1.0 = fully invested",
        display="percent_of_equity"))
    cash_buffer: Any = Field(**_text(
        "Cash kept back", "fraction",
        "The share of equity that entries and adds leave in cash: with max_exposure 1.0 and cash_buffer 0.02, "
        "new buys stop at 98% invested. Holdings that grow into it are not sold.",
        summary="The share of equity buys leave in cash. With Most invested 1.0 and 0.02 here, new buys stop at 98% invested.",
        unit_text="share of equity: 0.02 = 2%",
        display="percent_of_equity"))
    overflow: Literal["skip", "scale"] = Field(**_text(
        "When buys don't fit", "text",
        "What happens when this decision's new buys need more room than is left. skip keeps each position at "
        "its planned size: candidates are bought in order, and the first that doesn't fit is skipped with every "
        "candidate after it. scale buys them all, each shrunk by the same factor, so each risks less than "
        "planned. Holdings are never scaled. With 30% room and new targets of 20%, 15% and 5%, scale buys 15%, "
        "11.25% and 3.75%; skip buys the 20%, then skips the 15% and the 5%, though the 5% would fit.",
        summary="What happens when this decision's new buys need more room than is left.",
        unit_text="choice",
        values={"skip": {"title": "Skip", "meaning": "Buy in order; the first that doesn't fit and every later one are skipped."}, "scale": {"title": "Scale down", "meaning": "Buy them all, each shrunk by the same factor."}}))
    groups: list[GroupLimit] | None = Field(default=None, min_length=1, **_text(
        "Group limits", "text",
        "Optional limits per group of stocks, such as at most 2 positions or 30% of equity in one sector. "
        "Holdings count toward their group first.",
        summary="Limits per group of stocks, such as at most 2 positions in one sector.",
        unit_text="optional"))

    def limits_json(self) -> dict[str, Any]:
        """The allocation as JSON, without ``groups`` when it is absent."""
        data = self.model_dump(mode="json")
        if data["groups"] is None:
            del data["groups"]
        return data


#: What an empty slot needs, in plain words: an action, then what to do (#863). A slot has no rule
#: until its author writes one; nothing is filled in.
EMPTY_SLOT_TEXT = {
    "universe": "Add a rule: Universe needs at least one rule that says which of the screen's stocks to keep. "
                "A rule that includes every row keeps all of them.",
    "alpha": "Add a rule: Alpha needs at least one rule that says when a stock has a setup worth buying.",
    "portfolio": "Add a rule: Portfolio needs at least one rule that says how much to hold of each candidate.",
    "execution": "Add a rule: Execution needs at least one rule that says how to place the order: its type, "
                 "when it works, and any stop.",
}
MISSING_QUERY_TEXT = ("Pick a screen: Universe needs a screen that says which stocks to look at. Start from a "
                      "saved screen, or add conditions.")
#: The allocation's required limits as one step a person takes (#863): the editor shows their
#: missing_value problems as one group under this title, in the fields' order.
ALLOCATION_STEP = {
    "path": "portfolio.allocation", "code": "missing_value", "title": "Set the five limits (none is filled in for you)",
    "meaning": "The allocation needs a value for each limit.",
}


def missing_limit_text(name: str) -> str:
    """A missing allocation limit, named by its title and what it is measured in (#863)."""
    info = Allocation.model_fields[name]
    extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
    if extra.get("values"):
        return f"Set {info.title} ({' or '.join(v['title'] for v in extra['values'].values())})."
    # The box stores the value itself (0.25, not 25), so the unit is the field's own words (#864 check).
    # The group heading (ALLOCATION_STEP) says none is filled in, so each line only names its limit.
    return f"Set {info.title} ({extra.get('unit_text', '')})."


class PortfolioSlot(_Model):
    rules: list[Rule]
    allocation: Allocation


class NoRisk(_Model):
    mode: Literal["none"]


class RegimeBlock(_Model):
    """A confirmed market regime state (ADR 0033), read by rules as ``regime.score`` and ``regime.on``.

    The score is the weighted mean of ``mkt`` fields; a missing field counts as 0. A day is
    on when the score is at or above ``threshold``; the state switches on after
    ``confirm_on`` consecutive on days and off after ``confirm_off`` consecutive off days.
    With no market row, ``block`` counts the day as off and ``allow`` leaves the state
    unchanged and reads ``on`` as true for that day.
    """

    weights: dict[str, float] = Field(min_length=1)
    threshold: float
    confirm_on: int = Field(ge=1)
    confirm_off: int = Field(ge=1)
    missing: Literal["block", "allow"]

    @model_validator(mode="after")
    def _weights(self) -> RegimeBlock:
        known = {f.name for f in MARKET_FIELDS}
        unknown = sorted(set(self.weights) - known)
        if unknown:
            raise ValueError(f"regime weights name unknown mkt fields: {', '.join(unknown)}")
        if any(not math.isfinite(w) or w < 0 for w in self.weights.values()) or sum(self.weights.values()) <= 0:
            raise ValueError("regime weights must be non-negative and sum to more than 0")
        return self


class StrategyDocument(_Model):
    kind: Literal["sigmarail.strategy"]
    version: Literal[3]
    name: str = Field(min_length=1, max_length=200)
    params: dict[str, ParamSpec]
    defs: dict[str, Any]
    schedule: Schedule
    universe: UniverseSlot
    alpha: RuleSlot
    portfolio: PortfolioSlot
    risk: RuleSlot | NoRisk
    execution: RuleSlot
    #: Optional (ADR 0033). Rules may read ``regime`` only when it is declared.
    regime: RegimeBlock | None = None
    #: Each Execution rule's condition as the author wrote it, before ``defs`` are inlined (ADR 0072
    #: rule 2 counts a definition as unknown). Read only by :func:`execution_diagnostics`; private, so
    #: it is never served, saved or hashed. ``parse_document`` sets it.
    _written_execution: tuple[Node, ...] | None = PrivateAttr(default=None)


class DocumentError(ValueError):
    def __init__(self, message: str, diagnostics: list[Diagnostic] | None = None) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics or []


# ----- defs -----------------------------------------------------------------------------

MAX_DEF_DEPTH = 16


def inline_defs(data: Any, defs: dict[str, Any]) -> Any:
    """Return ``data`` with every ``def`` reference replaced by its expression."""

    def walk(node: Any, stack: tuple[str, ...]) -> Any:
        if isinstance(node, dict):
            if node.get("type") == "ref" and node.get("ns") == "def":
                name = node.get("field")
                if name not in defs:
                    raise DocumentError(f"unknown def {name!r}",
                                        [Diagnostic("unknown_def", "$", f"def {name!r} is not declared")])
                if name in stack or len(stack) >= MAX_DEF_DEPTH:
                    raise DocumentError(f"def cycle through {' -> '.join(stack + (name,))}",
                                        [Diagnostic("def_cycle", f"defs.{name}", "defs refer to each other in a cycle")])
                return walk(copy.deepcopy(defs[name]), stack + (name,))
            return {k: walk(v, stack) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, stack) for v in node]
        return node

    return walk(data, ())


# ----- parsing and validation -------------------------------------------------------------

def _is_def(node: Any) -> bool:
    return isinstance(node, dict) and node.get("type") == "ref" and node.get("ns") == "def"


def _written_execution(body: dict[str, Any], defs: dict[str, Any]) -> tuple[Node, ...]:
    """Each Execution rule's condition as the author wrote it, definitions left as references.

    ``inline_defs`` has accepted ``body``, so every definition exists and none refers to itself.
    """

    def follow(node: Any) -> Any:  # a definition can also hold a rule, or the whole slot
        while _is_def(node):
            node = defs[node["field"]]
        return node

    return tuple(_written_condition(follow(rule)["when"]) for rule in follow(follow(body["execution"])["rules"]))


def _written_condition(when: Any) -> Node:
    refs: list[Ref] = []

    def keep(node: Any) -> Any:
        if _is_def(node):
            # Built unvalidated: a definition's name may hold a space or a capital, a field's can't.
            refs.append(Ref.model_construct(ns="def", field=node["field"]))
            return refs[-1]
        if isinstance(node, dict):
            return {k: keep(v) for k, v in node.items()}
        return [keep(v) for v in node] if isinstance(node, list) else node

    kept = keep(when)
    try:
        return parse_expr(kept)
    except ValueError:
        if not refs:
            raise
        # A definition stands where only a constant can, such as a list of values, so the condition
        # has no form that keeps it. It is undecided, and waits on its definitions.
        return All.model_construct(items=refs)


def parse_document(data: dict[str, Any]) -> StrategyDocument:
    """Validate a raw document, inlining ``defs`` first. Raises DocumentError."""
    if not isinstance(data, dict):
        raise DocumentError("a strategy document must be a JSON object")
    defs = data.get("defs")
    if not isinstance(defs, dict):
        raise DocumentError("defs is required and must be an object (use {} for none)")
    body = {k: v for k, v in data.items() if k != "defs"}
    try:
        resolved = inline_defs(body, defs)
        doc = StrategyDocument.model_validate({**resolved, "defs": defs})
        doc._written_execution = _written_execution(body, defs)
        return doc
    except DocumentError:
        raise
    except ValueError as exc:
        raise DocumentError(f"invalid strategy document: {exc}") from exc


def param_values(doc: StrategyDocument, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """The run's parameter values: declared values, replaced by valid overrides only."""
    overrides = dict(overrides or {})
    unknown = sorted(set(overrides) - set(doc.params))
    if unknown:
        raise DocumentError(f"undeclared parameters: {', '.join(unknown)}")
    values: dict[str, Any] = {}
    limit = limit_param(doc.universe.query)
    for name, spec in doc.params.items():
        value = overrides.get(name, spec.value)
        try:
            check_param_value(spec, value, f"param.{name}")
        except ValueError as exc:
            raise DocumentError(str(exc)) from exc
        if name == limit and not _whole_count(value):
            # The Universe limit is a row count: refuse a fractional or negative override here,
            # before any capture compiles the query (#273).
            raise DocumentError(f"param.{name} sets the Universe limit, so it must be a whole number of at least 0, "
                                f"got {value!r}")
        values[name] = value
    return values


def _param_specs(doc: StrategyDocument) -> list[FieldSpec]:
    return [FieldSpec("param", n, p.type) for n, p in doc.params.items()]


def row_catalog(doc: StrategyDocument, screener: FieldCatalog | None = None) -> list[FieldSpec]:
    """``row`` fields rules can read: the query's declared fields plus ``in_universe``."""
    screener = screener or screener_catalog()
    catalog = FieldCatalog(list(screener) + _param_specs(doc))
    specs = []
    for name, expr in doc.universe.query.fields.items():
        typed = expr.check(CheckContext(catalog, frozenset({"row", "param"}), "sql"), f"fields.{name}")
        if typed is not None:
            specs.append(FieldSpec("row", name, typed.type, typed.basis, frozenset({"python"})))
    specs.append(IN_UNIVERSE)
    return specs


def group_fields(doc: StrategyDocument, screener: FieldCatalog | None = None) -> list[FieldSpec]:
    """``grp`` fields Portfolio and Risk rules can read (ADR 0045).

    Each group limit whose ``by`` is a string field of the query adds ``grp.<by>_positions``
    and ``grp.<by>_weight``: the holdings in the symbol's group and their current weights,
    before this decision's targets. Both are unknown when the symbol's ``by`` is unknown.
    """
    groups = doc.portfolio.allocation.groups or []
    strings = {f.name for f in row_catalog(doc, screener) if f.type == "string"}
    names = dict.fromkeys(g.by for g in groups if g.by in strings)
    return [
        FieldSpec("grp", f"{by}_{suffix}", "number", backends=_PY, title=f"{GROUP_FIELD_TEXT[suffix][0]} ({by})",
                  unit=GROUP_FIELD_TEXT[suffix][1], meaning=GROUP_FIELD_TEXT[suffix][2].format(by=by))
        for by in names for suffix in GROUP_FIELD_SUFFIXES
    ]


def check_groups(doc: StrategyDocument, screener: FieldCatalog | None = None) -> list[Diagnostic]:
    """Each group limit's ``by`` is a string field of the query and appears once; its limits are
    numbers over literals and ``param`` (ADR 0045)."""
    groups = doc.portfolio.allocation.groups or []
    rows = {f.name: f for f in row_catalog(doc, screener) if f.name != "in_universe"}
    limit_catalog = FieldCatalog(_param_specs(doc))
    out: list[Diagnostic] = []
    seen: set[str] = set()
    for i, group in enumerate(groups):
        path = f"portfolio.allocation.groups[{i}]"
        field = rows.get(group.by)
        if field is None:
            out.append(Diagnostic("group_by_unknown", f"{path}.by",
                                  f"{group.by!r} is not one of the query's fields; add it to universe.query.fields"))
        elif field.type != "string":
            out.append(Diagnostic("group_by_type", f"{path}.by",
                                  f"row.{group.by} is a {field.type}; a group is named by a string field, such as sector"))
        if group.by in seen:
            out.append(Diagnostic("group_by_duplicate", f"{path}.by",
                                  f"{group.by!r} already has a group limit; each by appears once"))
        seen.add(group.by)
        for name in ("max_positions", "max_weight"):
            try:
                node = parse_expr(getattr(group, name))
            except ValueError as exc:
                out.append(Diagnostic("invalid_expression", f"{path}.{name}", str(exc)))
                continue
            out += [Diagnostic(d.code, f"{path}.{name}" if d.path in ("", "$") else f"{path}.{name}.{d.path}", d.message)
                    for d in check_expr(node, limit_catalog, namespaces={"param"}, expected="number", backend="python")]
    return out


def _query_roots(query: Query) -> list[Node]:
    return [*query.fields.values(), *([query.where] if query.where is not None else []),
            *(k.expr for k in query.order_by)]


def _query_nodes(query: Query):
    stack = _query_roots(query)
    while stack:
        node = stack.pop()
        yield node
        stack.extend(child for _, child in node.children())


def check_history_params(query: Query, params: dict[str, ParamSpec]) -> list[Diagnostic]:
    """A parameter used as ``sessions`` keeps the lookback bounded (ADR 0039).

    It must be a number with a whole-number value and declared ``min`` and ``max`` from 1 to
    504, and each nesting path, at the parameters' ``max``, looks back at most 504 sessions.
    """
    out: list[Diagnostic] = []
    used = sorted({n.sessions.field for n in _query_nodes(query)
                   if isinstance(n, HISTORY_TYPES) and isinstance(n.sessions, Ref) and n.sessions.ns == "param"})
    bounded = True
    for name in used:
        spec = params.get(name)
        if spec is None or spec.type != "number":
            continue  # check_query reports an unknown or non-number parameter
        whole = isinstance(spec.value, (int, float)) and float(spec.value).is_integer()
        if not (whole and spec.min is not None and spec.max is not None
                and spec.min >= 1 and spec.max <= MAX_HISTORY_SESSIONS):
            out.append(Diagnostic("history_param_unbounded", f"params.{name}",
                                  f"param.{name} sets history sessions, so it needs a whole-number value and "
                                  f"min and max from 1 to {MAX_HISTORY_SESSIONS}"))
            bounded = False
    if bounded and used:
        def at_max(ref: Ref) -> int:
            spec = params.get(ref.field)
            return int(spec.max) if spec is not None and spec.max is not None else 1

        longest = max(history_lookback(r, at_max) for r in _query_roots(query))
        if longest > MAX_HISTORY_SESSIONS:
            out.append(Diagnostic("history_too_long", "universe.query",
                                  f"at their max, the parameters make history look back {longest} sessions; "
                                  f"the most is {MAX_HISTORY_SESSIONS}"))
    return out


def limit_param(query: Query) -> str | None:
    """The parameter that sets the Universe ``limit``, when it is one: a bare ``param`` reference."""
    limit = query.limit
    return limit.field if isinstance(limit, Ref) and limit.ns == "param" else None


def _whole_count(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and float(value).is_integer() and value >= 0)


def check_limit_params(query: Query, params: dict[str, ParamSpec]) -> list[Diagnostic]:
    """The Universe ``limit`` is a row count the compiler binds before reading rows
    (``resolve_limit``; ADR 0051 rule 4 ranks rows up to it on each date). A parameter may set
    it only as the whole ``limit``, a bare ``param`` reference, so every value the parameter can
    take is a valid count: it is a number with declared ``min`` and ``max``, its value, ``min``
    and ``max`` are whole, and ``min`` is at least 0. A run's override is checked whole too
    (``param_values``)."""
    if query.limit is None:
        return []
    used = sorted({n.field for n in _walk(query.limit) if isinstance(n, Ref) and n.ns == "param"})
    if not used:
        return []
    name = limit_param(query)
    if name is None:
        return [Diagnostic("limit_param_expression", "universe.query.limit",
                           "a parameter may set the Universe limit only as the whole limit "
                           "({type: ref, ns: param}); an expression of it can give a fraction or a negative count")]
    spec = params.get(name)
    if spec is None or spec.type != "number":
        return []  # check_query reports an unknown or non-number parameter
    if not (spec.min is not None and spec.max is not None
            and all(_whole_count(b) for b in (spec.value, spec.min, spec.max))):
        return [Diagnostic("limit_param_not_whole", f"params.{name}",
                           f"param.{name} sets the Universe limit, a row count, so it needs a whole-number value "
                           "and whole-number min and max, with min at least 0")]
    return []


def _walk(node: Node):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(child for _, child in current.children())


def prefixed(prefix: str, diags: list[Diagnostic]) -> list[Diagnostic]:
    """``diags`` with each path under ``prefix``; every other field, the rule id and the text span
    included, is kept (ADR 0107 rule 5)."""
    return [replace(d, path=prefix if d.path in ("", "$") else f"{prefix}.{d.path}") for d in diags]


def rules_catalog(doc: StrategyDocument, screener: FieldCatalog | None = None) -> FieldCatalog:
    """Every field a rule of ``doc`` may read; each slot's namespaces narrow it (``validate_rules``)."""
    screener = screener or screener_catalog()
    regime = list(REGIME_FIELDS) if doc.regime is not None else []
    return FieldCatalog(row_catalog(doc, screener) + list(STATE_FIELDS) + list(MARKET_FIELDS)
                        + regime + group_fields(doc, screener) + _param_specs(doc))


def validate_document(doc: StrategyDocument, *, screener: FieldCatalog | None = None) -> list[Diagnostic]:
    """Every problem with a parsed document; an empty list means it can run."""
    screener = screener or screener_catalog()
    params = _param_specs(doc)
    out: list[Diagnostic] = []

    query = doc.universe.query
    out += prefixed("universe.query", check_query(query, FieldCatalog(list(screener) + params)))
    out += check_history_params(query, doc.params)
    out += check_limit_params(query, doc.params)
    ticker = query.fields.get("ticker")
    if ticker is None or not (getattr(ticker, "type", None) == "ref" and ticker.ns == "row" and ticker.field == "ticker"):
        out.append(Diagnostic("missing_ticker", "universe.query.fields",
                              "the query must return ticker as {type: ref, ns: row, field: ticker}"))

    catalog = rules_catalog(doc, screener)
    slots = {"universe": doc.universe.rules, "alpha": doc.alpha.rules, "portfolio": doc.portfolio.rules,
             "execution": doc.execution.rules}
    if isinstance(doc.risk, RuleSlot):
        slots["risk"] = doc.risk.rules
    execution_problems: list[Diagnostic] = []
    for slot, rules in slots.items():
        found = prefixed(slot, validate_rules(rules, slot, catalog))
        out += found
        if slot == "execution":
            execution_problems = found
    for slot in ("universe", "alpha", "portfolio", "execution"):
        if not slots[slot]:
            out.append(Diagnostic("empty_slot", f"{slot}.rules", EMPTY_SLOT_TEXT[slot]))

    out += setup_diagnostics(slots)
    out += side_diagnostics(slots.get("execution", []))
    # A condition with a problem of its own can't be evaluated, so it is reported first, alone.
    unreadable = any(d.path.startswith("execution.rules[") and "].when" in d.path for d in execution_problems)
    out += execution_diagnostics(doc, catalog, screener, conditions=not unreadable)
    out += runtime_diagnostics(doc)

    alloc = doc.portfolio.allocation
    limit_catalog = FieldCatalog(params)
    for name in ("max_positions", "max_weight", "max_exposure", "cash_buffer"):
        try:
            node = parse_expr(getattr(alloc, name))
        except ValueError as exc:
            out.append(Diagnostic("invalid_expression", f"portfolio.allocation.{name}", str(exc)))
            continue
        out += prefixed(f"portfolio.allocation.{name}",
                        check_expr(node, limit_catalog, namespaces={"param"}, expected="number", backend="python"))
    order_catalog = FieldCatalog(row_catalog(doc, screener) + params)
    for i, key in enumerate(alloc.order_by):
        try:
            node = parse_expr(key.expr)
        except ValueError as exc:
            out.append(Diagnostic("invalid_expression", f"portfolio.allocation.order_by[{i}].expr", str(exc)))
            continue
        out += prefixed(f"portfolio.allocation.order_by[{i}].expr",
                        check_expr(node, order_catalog, namespaces={"row", "param"}, backend="python"))
    out += check_groups(doc, screener)
    return out


#: Order types that only buy (ADR 0028 rule 1).
BUY_ONLY_ORDER_TYPES = frozenset({"stop", "stop_limit"})


def _requires_buy(when: Node) -> bool:
    """True when ``when`` is ``order.side = "buy"`` or has it as a term of its top-level ``all``."""
    def is_buy(node: Node) -> bool:
        if node.type != "eq":
            return False
        for a, b in ((node.left, node.right), (node.right, node.left)):
            if isinstance(a, Ref) and (a.ns, a.field) == ("order", "side") and isinstance(b, Lit) and b.value == "buy":
                return True
        return False

    if is_buy(when):
        return True
    return when.type == "all" and any(is_buy(item) for item in when.items)


def side_diagnostics(execution_rules: list[Rule]) -> list[Diagnostic]:
    """``buy_only_order`` where an Execution rule places a ``stop`` or ``stop_limit`` order without
    requiring ``order.side = "buy"`` (ADR 0050 rule 4): a sell reaching it would fail the run."""
    out: list[Diagnostic] = []
    for i, rule in enumerate(execution_rules):
        buy_only = sorted({a.order_type for a in rule.then if getattr(a, "type", None) == "order"
                           and a.order_type in BUY_ONLY_ORDER_TYPES})
        if buy_only and not _requires_buy(rule.when):
            out.append(Diagnostic(
                "buy_only_order", f"execution.rules[{i}].when",
                f"rule {rule.id} places a {buy_only[0]} order, which only buys; require order.side = \"buy\" in its "
                "condition and add a rule for sells", rule.id))
    return out


def _field_titles(doc: StrategyDocument, catalog: FieldCatalog, screener: FieldCatalog) -> dict[tuple[str, str], str]:
    """Served titles of the fields a rule can read. A query column that returns the screener's field
    of the same name has that field's title; a column the author computed has none."""
    titles = {(f.ns, f.name): f.title for f in catalog if f.title}
    for name, expr in doc.universe.query.fields.items():
        if isinstance(expr, Ref) and (expr.ns, expr.field) == ("row", name):
            spec = screener.get("row", name)
            if spec is not None and spec.title:
                titles["row", name] = spec.title
    return titles


def execution_diagnostics(doc: StrategyDocument, catalog: FieldCatalog, screener: FieldCatalog, *,
                          conditions: bool = True) -> list[Diagnostic]:
    """``uncovered_side`` for each side Portfolio or Risk can order that no Execution rule is sure to
    match, and ``multiple_orders`` for each Execution rule with more than one order (ADR 0072).
    ``conditions`` False leaves out ``uncovered_side``, which has to evaluate the conditions."""
    rules = doc.execution.rules
    out: list[Diagnostic] = []
    if conditions:
        risk = doc.risk.rules if isinstance(doc.risk, RuleSlot) else []
        actions = [action for rule in [*doc.portfolio.rules, *risk] for action in rule.then]
        whens = doc._written_execution
        if whens is None:  # built without parse_document, so nothing was inlined
            whens = tuple(rule.when for rule in rules)
        out += [Diagnostic("uncovered_side", "execution.rules", message)
                for message in uncovered_sides(actions, rules, whens, _field_titles(doc, catalog, screener))]
    out += [Diagnostic("multiple_orders", f"execution.rules[{i}].then", message, rules[i].id)
            for i, message in multiple_orders(rules)]
    return out


#: The (order type, session) pairs the v3 runtime places under each ``schedule.decide`` (ADR
#: 0028 rule 4, ADR 0096 rule 2). The order schema accepts more; Validate refuses the rest so a
#: run never fails on them (#665). A decide value missing here runs no order at all.
_DAY_ORDERS = frozenset({("market", "open"), ("limit", "day"), ("stop", "day"), ("stop_limit", "day")})
RUNTIME_ORDERS: dict[str, frozenset[tuple[str, str]]] = {
    "before_open": _DAY_ORDERS,
    "at_close": _DAY_ORDERS | {("market", "close")},
}
RUNTIME_ORDERS_TEXT = {
    "before_open": "a market order at the open, or a limit, stop or stop_limit order for the day",
    "at_close": "a market order at the close or the open, or a limit, stop or stop_limit order for the day",
}

#: Under before_open the v3 runtime decides this many minutes before the open (ADR 0015); the
#: schedule must say so (#666). Under at_close ``minutes`` is left out (ADR 0096 rule 1).
RUNTIME_DECISION_MINUTES = 30


def runtime_diagnostics(doc: StrategyDocument) -> list[Diagnostic]:
    """What the document asks for that the v3 runtime can't run (#665, #666, #1360, ADR 0080, ADR 0096).

    ``unsupported_order`` at an Execution ``order`` action whose type and session the runtime
    doesn't place under the document's ``schedule.decide``, and ``unsupported_schedule`` at
    ``schedule.minutes`` when it isn't the runtime's fixed time under before_open or is given
    under at_close. Each names what is supported. ``unsupported_look_back`` at each Universe
    query expression that reads a field the compiler can't read in a query that looks back over
    past sessions, once per field (ADR 0080 rule 5).
    """
    out: list[Diagnostic] = []
    decide = doc.schedule.decide
    placed = RUNTIME_ORDERS.get(decide, frozenset())
    for i, rule in enumerate(doc.execution.rules):
        for j, action in enumerate(rule.then):
            if getattr(action, "type", None) != "order":
                continue
            pair = (action.order_type, action.session)
            if pair not in placed:
                path = f"execution.rules[{i}].then[{j}].session"
                other = next((v for v, pairs in RUNTIME_ORDERS.items() if v != decide and pair in pairs), None)
                if other is not None:  # built under another mode: say which, for a person (#839)
                    instead = "the open" if action.order_type == "market" else "another session"
                    message = (f"A {action.order_type} order at the {action.session} needs "
                               f"{DECIDE_VALUES[other]['title']}. Choose it in Settings, or pick {instead}.")
                else:
                    supported = RUNTIME_ORDERS_TEXT.get(decide, "no order")
                    message = (f"rule {rule.id} places a {action.order_type} order at the {action.session}; under "
                               f"{DECIDE_VALUES[decide]['title']} the runtime places {supported}, and this one is "
                               "not built yet (ADR 0028 rule 4, ADR 0096 rule 2)")
                out.append(Diagnostic("unsupported_order", path, message, rule.id))
    if decide == "before_open" and doc.schedule.minutes != RUNTIME_DECISION_MINUTES:
        out.append(Diagnostic(
            "unsupported_schedule", "schedule.minutes",
            f"the runtime decides {RUNTIME_DECISION_MINUTES} minutes before the open; other decision times are "
            f"not built yet, so set minutes to {RUNTIME_DECISION_MINUTES} (ADR 0015)"))
    elif decide == "at_close" and doc.schedule.minutes is not None:
        out.append(Diagnostic(
            "unsupported_schedule", "schedule.minutes",
            "Trade at the close decides on the session's close, so it takes no minutes; remove minutes "
            "(ADR 0096 rule 1)"))
    fields = screener_catalog()
    for path, name in unsupported_look_back_reads(doc.universe.query):
        out.append(Diagnostic(
            "unsupported_look_back", f"universe.query.{path}",
            f"Universe can't use {fields.get('row', name).title} while it also looks back over past sessions. "
            "Remove the field, or remove what looks back: a condition, a computed column or the sort order."))
    return out


def document_setups(alpha_rules: list[Rule]) -> set[str]:
    """Setup names the Alpha rules' insights produce: each ``setup``, else the rule's id (ADR 0040)."""
    return {action.setup or rule.id for rule in alpha_rules for action in rule.then
            if isinstance(action, InsightAction)}


def setup_diagnostics(slots: dict[str, list[Rule]]) -> list[Diagnostic]:
    """``unknown_setup`` where a rule compares ``cand.setup`` or ``pos.entry_setup`` with a name
    that no insight in the document produces (ADR 0040)."""
    known = document_setups(slots.get("alpha", []))
    out: list[Diagnostic] = []

    def setup_ref(node: Node) -> str | None:
        if isinstance(node, Ref) and (node.ns, node.field) in SETUP_FIELDS:
            return f"{node.ns}.{node.field}"
        return None

    def report(path: str, ref: str, name: Any) -> None:
        if isinstance(name, str) and name not in known:
            produced = ", ".join(sorted(known)) or "none"
            out.append(Diagnostic("unknown_setup", path,
                                  f"{ref} is compared with {name!r}, which no insight produces (setups: {produced})"))

    def walk(node: Node, path: str) -> None:
        if node.type in ("eq", "neq"):
            for ref_side, lit_side in (("left", "right"), ("right", "left")):
                ref, lit = setup_ref(getattr(node, ref_side)), getattr(node, lit_side)
                if ref is not None and isinstance(lit, Lit):
                    report(f"{path}.{lit_side}", ref, lit.value)
        elif isinstance(node, In):
            ref = setup_ref(node.value)
            if ref is not None:
                for i, item in enumerate(node.items):
                    report(f"{path}.items[{i}]", ref, item)
        for part, child in node.children():
            walk(child, f"{path}.{part}")

    for slot, rules in slots.items():
        for i, rule in enumerate(rules):
            walk(rule.when, f"{slot}.rules[{i}].when")
            for j, action in enumerate(rule.then):
                for name, node, _ in action.inputs():
                    walk(node, f"{slot}.rules[{i}].then[{j}].{name}")
    return out


def load_document(data: dict[str, Any], *, screener: FieldCatalog | None = None) -> StrategyDocument:
    """Parse and validate; raise DocumentError listing every problem."""
    doc = parse_document(data)
    diags = validate_document(doc, screener=screener)
    if diags:
        raise DocumentError("; ".join(f"{d.path}: {d.message}" for d in diags[:20]), diags)
    return doc


def reads_market(data: Any) -> bool:
    """True when a raw document declares ``regime`` or references the ``mkt`` namespace (ADR 0033)."""
    def walk(node: Any) -> bool:
        if isinstance(node, dict):
            if node.get("type") == "ref" and node.get("ns") == "mkt":
                return True
            return any(walk(v) for v in node.values())
        if isinstance(node, list):
            return any(walk(v) for v in node)
        return False

    return isinstance(data, dict) and (data.get("regime") is not None or walk(data))


def document_hash(data: dict[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


__all__ = [
    "DOCUMENT_KIND", "DOCUMENT_VERSION", "MARKET_FIELDS", "MARKET_TABLE", "MARKET_TICKER", "REGIME_FIELDS",
    "SETUP_FIELDS", "STATE_FIELDS", "GROUP_FIELD_SUFFIXES", "GROUP_FIELD_TEXT", "IN_UNIVERSE", "Allocation", "DocumentError", "GroupLimit", "NoRisk",
    "ParamSpec", "PortfolioSlot", "RegimeBlock", "RuleSlot", "Schedule", "DECIDE_VALUES", "StrategyDocument", "UniverseSlot",
    "EMPTY_SLOT_TEXT", "MISSING_QUERY_TEXT", "ALLOCATION_STEP", "missing_limit_text", "check_groups", "check_history_params", "check_limit_params", "limit_param", "document_hash", "document_setups", "group_fields", "inline_defs",
    "load_document", "param_values", "side_diagnostics",
    "parse_document", "reads_market", "row_catalog", "setup_diagnostics",
    "validate_document",
]
