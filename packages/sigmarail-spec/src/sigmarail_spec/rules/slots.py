"""What each of the five slots allows in its rules (ADR 0006).

This is data, so validators, the UI and MCP read one table. Each slot also carries the
question it answers (ADR 0054 rule 1) and its profile (ADR 0090), which states what the
runtime does in it on its own where a person needs it, each with its records (ADR 0081 rule 2
stays the record for those behaviours). ``param``, ``def``, ``mkt`` and ``regime`` are
available in every slot's context (ADR 0033).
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
class SlotRules:
    """The rule contract of one slot."""

    slot: Slot
    decision_unit: str
    namespaces: frozenset[str]
    actions: frozenset[str]
    no_match: str
    question: str = ""
    #: What the slot does, what its rules can use and do, and what comes out (ADR 0090 rule 1).
    profile: SlotProfile | None = None


SLOT_RULES: MappingProxyType[Slot, SlotRules] = MappingProxyType({
    "universe": SlotRules(
        "universe", "each query row",
        frozenset({"row"}) | COMMON_NAMESPACES,
        frozenset({"include", "exclude"}),
        "not included",
        "Which stocks are eligible today?",
        profile=PROFILES["universe"],
    ),
    "alpha": SlotRules(
        "alpha", "each member and each holding",
        frozenset({"row", "pos"}) | COMMON_NAMESPACES,
        frozenset({"insight"}),
        "no new insight",
        "Which stocks show a setup today?",
        profile=PROFILES["alpha"],
    ),
    "portfolio": SlotRules(
        "portfolio", "each symbol with an insight or holding",
        frozenset({"cand", "pos", "sym", "acct", "order", "row", "grp"}) | COMMON_NAMESPACES,
        frozenset({"target_weight", "target_quantity", "exit"}),
        "no change to the position or working orders",
        "How much of each stock should you hold?",
        profile=PROFILES["portfolio"],
    ),
    "risk": SlotRules(
        "risk", "each open position",
        frozenset({"pos", "sym", "acct", "order", "row", "grp"}) | COMMON_NAMESPACES,
        frozenset({"exit_fraction", "set_stop", "cooldown", "pause_entries"}),
        "no change",
        "Which positions should you cut or protect, and should new buying pause?",
        profile=PROFILES["risk"],
    ),
    "execution": SlotRules(
        "execution", "each target that differs from holdings",
        frozenset({"order", "row", "acct"}) | COMMON_NAMESPACES,
        frozenset({"order"}),
        "not runnable: every target must match a rule",
        "How does each change reach the market?",
        profile=PROFILES["execution"],
    ),
})
"""Slot to rule contract, with its question and profile (ADR 0090)."""

@dataclass(frozen=True)
class NamespaceText:
    """Plain text for one namespace a rule reads (ADR 0082 rule 3)."""

    ns: str
    title: str
    meaning: str


#: Every namespace a slot lists, with its title and meaning for a person (ADR 0082).
NAMESPACE_TEXT: MappingProxyType[str, NamespaceText] = MappingProxyType({t.ns: t for t in (
    NamespaceText("row", "Row",
                  "Everything the strategy knows about one stock at a decision: the values your screen "
                  "returned for it, as of the last close the decision reads. A decision before Tuesday's "
                  "open reads Monday's close; under Trade at the close, a decision at Tuesday's close reads "
                  "Tuesday's. In Universe it is the query's row; later slots also read whether the stock is "
                  "still in the universe (row.in_universe)."),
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

__all__ = ["COMMON_NAMESPACES", "NAMESPACE_TEXT", "NamespaceText", "SLOTS", "SLOT_ACTIONS", "SLOT_NAMESPACES", "SLOT_RULES", "Slot", "SlotRules"]
