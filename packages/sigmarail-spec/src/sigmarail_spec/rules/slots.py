"""What each of the five slots allows in its rules (ADR 0006, ADR 0081).

This is data, so validators, the UI and MCP read one table. Each slot also carries the
question it answers (ADR 0054 rule 1) and what the runtime does in it on its own, each item
with the accepted records that decide it (ADR 0081). ``param``, ``def``,
``mkt`` and ``regime`` are available in every slot's context (ADR 0033).
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from .slot_profiles import PROFILES, SlotProfile

Slot = Literal["universe", "alpha", "portfolio", "risk", "execution"]

SLOTS: tuple[Slot, ...] = ("universe", "alpha", "portfolio", "risk", "execution")

COMMON_NAMESPACES = frozenset({"param", "def", "mkt", "regime"})


@dataclass(frozen=True)
class FixedBehaviour:
    """One thing the runtime does in a slot by itself, which no rule chooses (ADR 0081 rule 1).

    ``records`` are the accepted design records that decide it, as four-digit ids. Stating a
    behaviour records what runs; it does not endorse it (ADR 0081 rule 3).
    """

    id: str
    text: str
    records: tuple[str, ...]


@dataclass(frozen=True)
class SlotRules:
    """The rule contract of one slot."""

    slot: Slot
    decision_unit: str
    namespaces: frozenset[str]
    actions: frozenset[str]
    no_match: str
    question: str = ""
    fixed: tuple[FixedBehaviour, ...] = ()
    #: What the slot does, what its rules can use and do, and what comes out (ADR 0090 rule 1).
    profile: SlotProfile | None = None


SLOT_RULES: MappingProxyType[Slot, SlotRules] = MappingProxyType({
    "universe": SlotRules(
        "universe", "each query row",
        frozenset({"row"}) | COMMON_NAMESPACES,
        frozenset({"include", "exclude"}),
        "not included",
        "Which stocks are eligible today?",
        (
            FixedBehaviour(
                "exclude_wins",
                "A row any matching rule excludes is left out, even if another includes it. A query row left "
                "out reads row.in_universe false in later slots.",
                ("0081",),
            ),
            FixedBehaviour(
                "holding_keeps_row",
                "A holding the query no longer returns keeps its row, with row.in_universe false, so later "
                "slots can still read it.",
                ("0013",),
            ),
            FixedBehaviour(
                "leaving_sells_nothing",
                "A stock leaving the universe sells nothing: a holding stays until a Portfolio or Risk rule "
                "sells it, or its attached stop fills.",
                ("0013", "0081"),
            ),
        ),
        PROFILES["universe"],
    ),
    "alpha": SlotRules(
        "alpha", "each member and each holding",
        frozenset({"row", "pos"}) | COMMON_NAMESPACES,
        frozenset({"insight"}),
        "no new insight",
        "Which eligible stocks and holdings show a setup today, and which setup?",
        (
            FixedBehaviour(
                "insight_lifetime",
                "An insight lives period_days decisions, rounded half to even (2.5 gives 2), at least one, "
                "counting the one that made it; it carries over until then, even if the symbol leaves the "
                "universe, and when it ends nothing is sold. While it lives, the stock stays a Portfolio "
                "candidate even on sessions the setup no longer holds.",
                ("0081",),
            ),
            FixedBehaviour(
                "insight_replaced",
                "A new insight for the same symbol replaces the live one.",
                ("0040",),
            ),
        ),
        PROFILES["alpha"],
    ),
    "portfolio": SlotRules(
        "portfolio", "each symbol with an insight or holding",
        frozenset({"cand", "pos", "sym", "acct", "order", "row", "grp"}) | COMMON_NAMESPACES,
        frozenset({"target_weight", "target_quantity", "exit"}),
        "no change to the position or working orders",
        "How much of each stock should the strategy hold?",
        (
            FixedBehaviour(
                "allocation_order",
                "Allocation keeps holdings first, then adds new candidates in Candidate order. Ties go to "
                "the ticker that comes first A–Z. Limits only restrain new buying: allocation never sells a "
                "holding down to a limit.",
                ("0013",),
            ),
            FixedBehaviour(
                "raise_order",
                "A raise to a holding comes after the other holdings and before new candidates. It doesn't "
                "count against max_positions.",
                ("0044",),
            ),
            FixedBehaviour(
                "unknown_sort_last",
                "A candidate whose sort value is unknown goes after every known one.",
                ("0081",),
            ),
            FixedBehaviour(
                "max_weight_clip",
                "A target above max_weight is cut to max_weight (clip), not skipped.",
                ("0073",),
            ),
            FixedBehaviour(
                "overflow_skip_rest",
                "With overflow skip, the first new candidate that doesn't fit the room left is skipped, and "
                "so is every candidate after it, even smaller ones.",
                ("0013",),
            ),
        ),
        PROFILES["portfolio"],
    ),
    "risk": SlotRules(
        "risk", "each open position",
        frozenset({"pos", "sym", "acct", "order", "row", "grp"}) | COMMON_NAMESPACES,
        frozenset({"exit_fraction", "set_stop", "cooldown", "pause_entries"}),
        "no change",
        "Which open positions should be cut or protected, and should new entries pause?",
        (
            FixedBehaviour(
                "exit_fraction_scales",
                "exit_fraction f multiplies the Portfolio's new target weight by 1 − f. With no new weight, "
                "with a share target or without a price, it sells floor(shares × f) of the share target or "
                "the position. A full Portfolio exit stays full. Several fractions apply in rule order.",
                ("0081",),
            ),
            FixedBehaviour(
                "set_stop_reruns",
                "Rules in one pass all read the stop as it stood when the pass started; when several set a "
                "stop, the last one applied wins. When set_stop changes a stop, the Risk rules not yet "
                "matched run again on it; a rule matches at most once per decision.",
                ("0081",),
            ),
            FixedBehaviour(
                "paused_entries_dropped",
                "While entries are paused, targets that open a position are dropped. Exits still run.",
                ("0033",),
            ),
            FixedBehaviour(
                "pause_from_setting_decision",
                "A pause applies from the decision that sets it: new entries are dropped and a raise is held "
                "at the current weight.",
                ("0081",),
            ),
        ),
        PROFILES["risk"],
    ),
    "execution": SlotRules(
        "execution", "each target that differs from holdings",
        frozenset({"order", "row", "acct"}) | COMMON_NAMESPACES,
        frozenset({"order"}),
        "not runnable: every target must match a rule",
        "How does each change reach the market: which order, when, and at what price?",
        (
            FixedBehaviour(
                "whole_shares",
                "A weight target becomes whole shares, rounded down: weight × equity ÷ the data date's close. "
                "The order fills at a later price, so a gap at the open changes its cost. Buying power is "
                "checked only at submission, at that close, so a gap-up buy still fills in full and cash can "
                "dip below zero.",
                ("0081",),
            ),
            FixedBehaviour(
                "resting_order_sizing",
                "A weight target placed as a stop or limit order is sized at its stop or limit price instead.",
                ("0028",),
            ),
            FixedBehaviour(
                "side_changed",
                "If that sizing gives zero shares or the other side, no order is placed; the decision record "
                "marks it side_changed.",
                ("0050",),
            ),
            FixedBehaviour(
                "unsized",
                "A weight target other than 0 for a symbol with no close for the data date isn't placed; the "
                "decision record marks it unsized. Exits and share targets are placed without a price.",
                ("0042",),
            ),
            FixedBehaviour(
                "first_order_wins",
                "When several rules match a target, only the first order, in priority order, is placed.",
                ("0072",),
            ),
            FixedBehaviour(
                "pending_order_skipped",
                "A symbol with an order still open at the broker gets no new order. In a backtest every "
                "order ends before the next decision, so this happens only live; an attached stop doesn't "
                "count.",
                ("0081",),
            ),
        ),
        PROFILES["execution"],
    ),
})
"""Slot to rule contract, with its question and fixed behaviours (ADR 0081)."""

@dataclass(frozen=True)
class NamespaceText:
    """Plain text for one namespace a rule reads (ADR 0082 rule 3)."""

    ns: str
    title: str
    meaning: str


#: Every namespace a slot lists, with its title and meaning for a person (ADR 0082).
NAMESPACE_TEXT: MappingProxyType[str, NamespaceText] = MappingProxyType({t.ns: t for t in (
    NamespaceText("row", "Row",
                  "The symbol's screener values as of the last close before the decision: a decision before "
                  "session D's open reads D−1's close. In Universe, the query row; in later slots, the fields the query returns, plus row.in_universe."),
    NamespaceText("param", "Parameter", "The document's own named values, which an optimization may vary."),
    NamespaceText("def", "Definition",
                  "The document's own named expressions, written once and read wherever they are used."),
    NamespaceText("pos", "Position", "The strategy's open holding of this symbol."),
    NamespaceText("sym", "Symbol history",
                  "What happened to this symbol earlier in the run: exits, its last trade's result, cooldowns and its last close."),
    NamespaceText("order", "Order", "The symbol's latest order and whether it is still working."),
    NamespaceText("acct", "Account", "The whole account: equity, cash, open positions and their risk, recent returns, drawdown, the losing streak and pauses."),
    NamespaceText("cand", "Candidate",
                  "The symbol's live Alpha insight, as Portfolio rules see it. For a holding whose insight has "
                  "ended, every cand field is unknown: that is how a rule can tell the setup is over."),
    NamespaceText("grp", "Group",
                  "The holdings in the symbol's group, such as its sector, for each group limit of the "
                  "allocation."),
    NamespaceText("mkt", "Market", "The market as a whole as of the last close before the decision: SPY's trend, breadth, "
                  "volatility and risk-off signals."),
    NamespaceText("regime", "Regime",
                  "Whether the market regime the document declares is on, and its score."),
)})

SLOT_ACTIONS: MappingProxyType[Slot, frozenset[str]] = MappingProxyType(
    {slot: spec.actions for slot, spec in SLOT_RULES.items()}
)
SLOT_NAMESPACES: MappingProxyType[Slot, frozenset[str]] = MappingProxyType(
    {slot: spec.namespaces for slot, spec in SLOT_RULES.items()}
)

__all__ = ["COMMON_NAMESPACES", "FixedBehaviour", "NAMESPACE_TEXT", "NamespaceText", "SLOTS", "SLOT_ACTIONS", "SLOT_NAMESPACES", "SLOT_RULES", "Slot", "SlotRules"]
