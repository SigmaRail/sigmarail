"""What each of the five slots allows in its rules (design section 4.6, ADR 0006).

This is data, so validators, the UI and MCP read one table. ``param``, ``def``,
``mkt`` and ``regime`` are available in every slot's context (ADR 0033).
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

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


SLOT_RULES: MappingProxyType[Slot, SlotRules] = MappingProxyType({
    "universe": SlotRules(
        "universe", "each query row",
        frozenset({"row"}) | COMMON_NAMESPACES,
        frozenset({"include", "exclude"}),
        "not included",
    ),
    "alpha": SlotRules(
        "alpha", "each member and each holding",
        frozenset({"row", "pos"}) | COMMON_NAMESPACES,
        frozenset({"insight"}),
        "no new insight",
    ),
    "portfolio": SlotRules(
        "portfolio", "each symbol with an insight or holding",
        frozenset({"cand", "pos", "sym", "acct", "order", "row", "grp"}) | COMMON_NAMESPACES,
        frozenset({"target_weight", "target_quantity", "exit"}),
        "no change to the position or working orders",
    ),
    "risk": SlotRules(
        "risk", "each open position",
        frozenset({"pos", "sym", "acct", "order", "row", "grp"}) | COMMON_NAMESPACES,
        frozenset({"exit_fraction", "set_stop", "cooldown", "pause_entries"}),
        "no change",
    ),
    "execution": SlotRules(
        "execution", "each target that differs from holdings",
        frozenset({"order", "row", "acct"}) | COMMON_NAMESPACES,
        frozenset({"order"}),
        "not runnable: every target must match a rule",
    ),
})
"""Slot to rule contract, from the table in design section 4.6."""

SLOT_ACTIONS: MappingProxyType[Slot, frozenset[str]] = MappingProxyType(
    {slot: spec.actions for slot, spec in SLOT_RULES.items()}
)
SLOT_NAMESPACES: MappingProxyType[Slot, frozenset[str]] = MappingProxyType(
    {slot: spec.namespaces for slot, spec in SLOT_RULES.items()}
)

__all__ = ["COMMON_NAMESPACES", "SLOTS", "SLOT_ACTIONS", "SLOT_NAMESPACES", "SLOT_RULES", "Slot", "SlotRules"]
