"""Coverage requirements: what a strategy document leaves out or leaves unused (ADR 0086).

Each item says what the document contains and what the runtime then does. An item is a fact,
not a diagnostic: it never blocks a save or a run. :func:`sigmarail_spec.edits.requirements`
reads a document into the parts below and runs every check on them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .document import AllocationKey, DocumentError, inline_defs
from .lang import parse_expr
from .rules import SLOT_RULES, parse_action
from .rules.actions import Action, OrderAction

ORDER_BY_PATH = "portfolio.allocation.order_by"
_TARGET_VALUE = {"target_weight": "weight", "target_quantity": "quantity"}


@dataclass(frozen=True)
class WrittenAction:
    """An action that parses, in a slot that allows it."""

    path: str
    raw: dict[str, Any]
    action: Action

    @property
    def is_target(self) -> bool:
        return self.action.type in _TARGET_VALUE

    @property
    def is_exit(self) -> bool:
        if self.is_target:
            return _is_written_zero(self.raw.get(_TARGET_VALUE[self.action.type]))
        return self.action.type in ("exit", "exit_fraction") or self.attaches_stop

    @property
    def attaches_stop(self) -> bool:
        return isinstance(self.action, OrderAction) and self.action.attach_stop is not None


@dataclass(frozen=True)
class WrittenRule:
    path: str
    actions: tuple[WrittenAction, ...]
    #: ``(namespace, field)`` of every field the rule reads, in namespaces its slot can read.
    reads: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class WrittenParts:
    rules: tuple[WrittenRule, ...]
    has_order_key: bool

    def actions(self, action_type: str) -> list[WrittenAction]:
        return [a for a in self.all_actions() if a.action.type == action_type]

    def all_actions(self) -> list[WrittenAction]:
        return [a for rule in self.rules for a in rule.actions]


def _is_written_zero(value: Any) -> bool:
    literal = value.get("value") if isinstance(value, dict) and value.get("type") == "lit" else None
    return isinstance(literal, (int, float)) and not isinstance(literal, bool) and literal == 0


def _field_reads(data: Any, defs: dict[str, Any]) -> frozenset[tuple[str, str]]:
    """Every field an expression as written reads, through the defs that resolve.

    Unlike :func:`inline_defs` it skips an unknown or circular def, so one broken reference
    doesn't hide the other fields a rule reads.
    """
    found: set[tuple[str, str]] = set()
    followed: set[str] = set()
    pending = [data]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending += node
        elif isinstance(node, dict) and node.get("type") == "ref":
            ns, name = node.get("ns"), node.get("field")
            if not isinstance(ns, str) or not isinstance(name, str):
                continue
            if ns != "def":
                found.add((ns, name))
            elif name in defs and name not in followed:
                followed.add(name)
                pending.append(defs[name])
        elif isinstance(node, dict) and node.get("type") != "lit":
            pending += node.values()
    return frozenset(found)


def _written_action(raw: Any, path: str, slot: str, defs: dict[str, Any]) -> WrittenAction | None:
    try:
        action = parse_action(inline_defs(raw, defs))
    except (DocumentError, ValueError, TypeError):
        return None
    return WrittenAction(path, raw, action) if action.type in SLOT_RULES[slot].actions else None


def written_rule(slot: str, rule: dict[str, Any], defs: dict[str, Any]) -> WrittenRule:
    path = f"{slot}.rules[id={rule['id']}]"
    then = rule.get("then")
    then = then if isinstance(then, list) else []
    actions = (_written_action(raw, f"{path}.then[{i}]", slot, defs) for i, raw in enumerate(then))
    reads = _field_reads([rule.get("when"), then], defs)
    return WrittenRule(path, tuple(a for a in actions if a is not None),
                       frozenset((ns, name) for ns, name in reads if ns in SLOT_RULES[slot].namespaces))


def has_order_key(order_by: Any, defs: dict[str, Any]) -> bool:
    for key in order_by if isinstance(order_by, list) else []:
        try:
            parse_expr(AllocationKey.model_validate(inline_defs(key, defs)).expr)
        except (DocumentError, ValueError, TypeError):
            continue
        return True
    return False


# ----- checks: each returns whether the item is met, and the paths it is about -------------------


def _paths(actions: list[WrittenAction]) -> list[str]:
    return [a.path for a in actions]


def _stop_acted_on(parts: WrittenParts) -> tuple[bool, list[str]]:
    stops = parts.actions("set_stop")
    acted_on = any(a.attaches_stop for a in parts.all_actions()) or any(
        ("pos", "stop") in rule.reads and any(a.is_exit for a in rule.actions) for rule in parts.rules)
    return not stops or acted_on, _paths(stops)


def _cooldown_read(parts: WrittenParts) -> tuple[bool, list[str]]:
    cooldowns = parts.actions("cooldown")
    read = any(("sym", "cooldown_active") in rule.reads for rule in parts.rules)
    return not cooldowns or read, _paths(cooldowns)


def _holdings_sizing_read(parts: WrittenParts) -> tuple[bool, list[str]]:
    sizing = [rule for rule in parts.rules if any(a.is_target for a in rule.actions)]
    unread = [rule for rule in sizing if not any(ns == "pos" for ns, _ in rule.reads)]
    return not unread, [rule.path for rule in unread or sizing]


def _exit_exists(parts: WrittenParts) -> tuple[bool, list[str]]:
    exits = [a for a in parts.all_actions() if a.is_exit]
    return bool(exits), _paths(exits) or ["risk"]


def _candidate_order_set(parts: WrittenParts) -> tuple[bool, list[str]]:
    return parts.has_order_key, [ORDER_BY_PATH]


@dataclass(frozen=True)
class Requirement:
    id: str
    slot: str
    #: Shown when the item isn't met: what the document contains and what the runtime then does.
    text: str
    records: tuple[str, ...]
    check: Callable[[WrittenParts], tuple[bool, list[str]]]


REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement(
        "stop_acted_on", "risk",
        "A Risk rule sets a stop, but no rule with an exit, a partial exit or a target written as the number 0 checks "
        "the current stop, and no buy has a stop attached. A stop set this way is a recorded price: it places no "
        "order, so when the price falls past it, nothing is sold unless a rule sells. To act on it, add a Risk rule "
        "that compares the last close with the current stop and sells, or set Attached stop on the buy order in "
        "Execution. Once a stop is attached, Set the stop moves it from the next session.",
        ("0015", "0028"), _stop_acted_on),
    Requirement(
        "cooldown_read", "risk",
        "A Risk rule starts a cooldown, but no rule checks whether one is running. A cooldown only counts sessions "
        "and blocks nothing by itself, so a Portfolio rule can buy the ticker again while it runs. To hold off new "
        "buys, add a condition to the Portfolio rule that buys: Cooldown running is false.",
        ("0012", "0082"), _cooldown_read),
    Requirement(
        "holdings_sizing_read", "portfolio",
        "A Portfolio rule sets a target without checking the position, so it applies to holdings as well as new "
        "candidates. At every decision where its target applies to a holding, the strategy trades back to it: a "
        "holding above the target is sold down, and one below is bought up, though the Allocation limits can hold a "
        "buy back. If that is what you want, nothing needs to change. To size new positions only, add a condition "
        "to that rule in Portfolio: Position open is false.",
        ("0013", "0081"), _holdings_sizing_read),
    Requirement(
        "exit_exists", "risk",
        "This strategy has no written exit: no rule has an exit, a partial exit, a target written as the number 0 "
        "or a stop attached to a buy. Any other Portfolio target can still trim a holding or close it. The strategy "
        "places no order for a holding that no rule changes. For buy and hold, nothing needs to change. To add an "
        "exit, use a Portfolio rule that exits, a Risk rule that sells, or an attached stop in Execution.",
        ("0006", "0028", "0072"), _exit_exists),
    Requirement(
        "candidate_order_set", "portfolio",
        "No candidate order is set. When the limits leave too little room for every buy, adds to holdings are "
        "considered first, then new candidates, each A to Z by ticker. To rank them by something else, set "
        "Candidate order under Allocation in Portfolio; adds to holdings still come first.",
        ("0013", "0044"), _candidate_order_set),
)


def requirements_json() -> list[dict[str, Any]]:
    return [{"id": r.id, "slot": r.slot, "text": r.text, "records": list(r.records)} for r in REQUIREMENTS]


__all__ = ["REQUIREMENTS", "Requirement", "WrittenAction", "WrittenParts", "WrittenRule", "has_order_key",
           "requirements_json", "written_rule"]
