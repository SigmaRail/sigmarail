"""Whether Execution's rules place every order the other slots can ask for (ADR 0072).

:func:`uncovered_sides` finds each order side, buy or sell, that Portfolio or Risk can produce
and no Execution rule is sure to match. :func:`multiple_orders` finds an Execution rule with
more than one order. Both return the message a person reads, agreed word for word in #635.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from ..lang import UNKNOWN, EvalContext, Node, Ref
from ..lang.nodes import All, Any_, Coalesce, If, Lit
from .actions import Action, ExitAction, ExitFractionAction, TargetQuantityAction, TargetWeightAction
from .rule import Rule

Side = Literal["buy", "sell"]
SIDES: tuple[Side, ...] = ("buy", "sell")
_SIDE_FIELD = ("order", "side")


# --- what a condition gives when only the order's side is known ----------------------------


class _Undecided:
    """The value depends on something Check can't know before a run."""


UNDECIDED: Final = _Undecided()


@dataclass(frozen=True)
class SideResult:
    """A condition's value for one side: true, false, ``UNKNOWN`` or ``UNDECIDED``.

    ``reads`` are the references an undecided value waits on, in the order written. A reference
    in a part the side already settles is left out.
    """

    value: Any
    reads: tuple[Ref, ...] = ()


def _undecided(parts: Iterable[SideResult]) -> SideResult:
    reads = dict.fromkeys(ref for part in parts for ref in part.reads)
    return SideResult(UNDECIDED, tuple(reads))


def result_for_side(node: Node, side: Side) -> SideResult:
    """``node`` with ``order.side`` set to ``side`` and every other field, param and def undecided.

    An undecided value may turn out known or unknown, so ``is known`` of one is undecided too:
    evaluating it as unknown would let ``not (x is known)`` pass as always true.
    """
    if isinstance(node, Ref):
        return SideResult(side) if (node.ns, node.field) == _SIDE_FIELD else SideResult(UNDECIDED, (node,))
    if isinstance(node, If):
        when = result_for_side(node.when, side)
        if when.value is UNDECIDED:
            return _undecided([when, result_for_side(node.then, side), result_for_side(node.otherwise, side)])
        if when.value is UNKNOWN:
            return when
        return result_for_side(node.then if when.value else node.otherwise, side)
    parts = [result_for_side(child, side) for _, child in node.children()]
    if isinstance(node, Coalesce):
        known = next((i for i, p in enumerate(parts) if p.value is not UNKNOWN and p.value is not UNDECIDED), None)
        parts = parts if known is None else parts[:known + 1]
    elif isinstance(node, (All, Any_)):
        settles = isinstance(node, Any_)  # one true item settles "any", one false item settles "all"
        if any(p.value is settles for p in parts):
            return SideResult(settles)
    elif node.type != "is_known" and any(p.value is UNKNOWN for p in parts):
        return SideResult(UNKNOWN)
    if any(p.value is UNDECIDED for p in parts):
        return _undecided(parts)
    return SideResult(node.evaluate(EvalContext({_SIDE_FIELD: side})))


# --- the sides Portfolio and Risk can produce ---------------------------------------------


def _is_zero(node: Node) -> bool:
    return isinstance(node, Lit) and node.result_type == "number" and node.value == 0


def _sources(actions: Sequence[Action], side: Side) -> list[str]:
    """One sentence for each kind of action that can produce ``side``; none when nothing can."""
    out: list[str] = []
    zero: list[str] = []  # named after both target types
    for cls, name in ((TargetWeightAction, "weight"), (TargetQuantityAction, "quantity")):
        zeros = [_is_zero(getattr(a, name)) for a in actions if isinstance(a, cls)]
        if not zeros:
            continue
        if not all(zeros):
            limit = "less" if side == "buy" else "more"
            out.append(f"Portfolio's “{cls.title}” can {side} when you hold {limit} than its target.")
        elif side == "sell":
            zero.append(f"Portfolio's “{cls.title}” is set to 0, which sells the whole holding.")
    out += zero
    if side == "sell":
        if any(isinstance(a, ExitAction) for a in actions):
            out.append(f"Portfolio's “{ExitAction.title}” sells the whole holding.")
        if any(isinstance(a, ExitFractionAction) for a in actions):
            out.append(f"Risk's “{ExitFractionAction.title}” can sell some or all of a holding.")
    return out


# --- messages -----------------------------------------------------------------------------


def _joined(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _tests(reads: Sequence[Ref], titles: Mapping[tuple[str, str], str]) -> str:
    fields = [titles.get((r.ns, r.field)) or r.field for r in reads if r.ns not in ("param", "def")]
    params = [f"the parameter “{r.field}”" for r in reads if r.ns == "param"]
    defs = [f"“{r.field}”" for r in reads if r.ns == "def"]
    if defs:
        noun = "definition" if len(defs) == 1 else "definitions"
        defs = [f"the {noun} {_joined(defs)}, which Check doesn't look inside"]
    return _joined([*dict.fromkeys(fields), *params, *defs])


def _names(rules: Sequence[Rule]) -> list[str]:
    """Each rule's quoted label, with its id when two rules share the label."""
    labels = Counter(r.label for r in rules)
    return [f"“{r.label}”" + (f" ({r.id})" if labels[r.label] > 1 else "") for r in rules]


def _reason(name: str, rule: Rule, side: Side, reads: Sequence[Ref],
            titles: Mapping[tuple[str, str], str]) -> str:
    once = f"it acts only once per {rule.once}" if rule.once else ""
    if not reads:
        return f"{name} can miss later {side} orders, because {once}."
    text = f"{name} may not match every {side} order, because it depends on {_tests(reads, titles)}"
    return f"{text}, and {once}." if once else f"{text}."


def _uncovered(side: Side, sources: str, rules: Sequence[Rule], whens: Sequence[Node],
               titles: Mapping[tuple[str, str], str]) -> str | None:
    if not rules:
        return (f"The Execution rules you add must handle {side} orders. {sources} "
                "A rule that matches every order covers them.")
    names = _names(rules)
    reasons: list[str] = []
    waits: list[tuple[Ref, ...]] = []
    for i in sorted(range(len(rules)), key=lambda i: -rules[i].priority):
        result = result_for_side(whens[i], side)
        if result.value is True and rules[i].once is None:
            return None
        if result.value is True or result.value is UNDECIDED:
            reasons.append(_reason(names[i], rules[i], side, result.reads, titles))
            waits.append(result.reads)
    if not reasons:
        return (f"No Execution rule handles {side} orders. {sources} A run stops at the first order that no rule "
                f"matches. Add an Execution rule with the condition “Order side equals {side}”, then choose the "
                "order it places.")
    if sum(bool(reads) for reads in waits) > 1:
        reasons.append("Rules that split the orders between them can still miss one when a value is unknown.")
    message = (f"Execution can miss some {side} orders. {sources} {' '.join(reasons)} A run stops at the first order "
               f"that no rule matches. Add an Execution rule with the condition “Order side equals {side}” and the "
               "lowest priority, so it places the orders the other rules don't match.")
    namespaces = {ref.ns for reads in waits for ref in reads}
    if side == "buy" and namespaces and "def" not in namespaces:
        message += (" If you would rather skip those buys, move the extra tests to the Portfolio rule and keep only "
                    "the order side in Execution.")
    return message


def uncovered_sides(actions: Sequence[Action], rules: Sequence[Rule], whens: Sequence[Node],
                    titles: Mapping[tuple[str, str], str]) -> list[str]:
    """A message for each side ``actions`` can produce that no Execution rule covers (ADR 0072 rules 1-3).

    ``actions`` are every Portfolio and Risk action, ``whens`` each Execution rule's condition as
    the author wrote it, and ``titles`` the fields' served titles by namespace and name.
    """
    out: list[str] = []
    for side in SIDES:
        sources = _sources(actions, side)
        message = _uncovered(side, " ".join(sources), rules, whens, titles) if sources else None
        if message:
            out.append(message)
    return out


def multiple_orders(rules: Sequence[Rule]) -> list[tuple[int, str]]:
    """``(index, message)`` for each Execution rule with more than one order (ADR 0072 rule 4)."""
    out: list[tuple[int, str]] = []
    for i, (rule, name) in enumerate(zip(rules, _names(rules))):
        n = sum(action.type == "order" for action in rule.then)
        if n > 1:
            out.append((i, f"{name} has {n} orders, but only one can be placed. A run uses the first one whose prices "
                           "are known and ignores the rest. Keep one order in this rule. To have a fallback, put it "
                           "in another Execution rule with a lower priority."))
    return out


__all__ = ["SIDES", "UNDECIDED", "Side", "SideResult", "multiple_orders", "result_for_side", "uncovered_sides"]
