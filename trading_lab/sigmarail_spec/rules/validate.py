"""Validate rules against a slot's contract and a field catalog before any run."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..lang import Diagnostic, FieldCatalog, Node, check_expr
from ..lang.schema import CheckContext
from .actions import InsightAction
from .rule import Rule
from .slots import SLOT_RULES, Slot

#: ADR 0011: version 1 is long only, so an insight's direction must be ``up``.
SHORT_INSIGHT_MESSAGE = "SigmaRail is long only: an insight's direction must be up."


def _rebase(diagnostics: Iterable[Diagnostic], prefix: str) -> list[Diagnostic]:
    # Keep every other field, the text span included (ADR 0107 rule 5).
    return [replace(d, path=prefix if d.path == "$" else f"{prefix}.{d.path}") for d in diagnostics]


def _check(expr: Node, catalog: FieldCatalog, namespaces: frozenset[str], prefix: str, expected) -> list[Diagnostic]:
    return _rebase(check_expr(expr, catalog, namespaces=namespaces, expected=expected, backend="python"), prefix)


def validate_rules(rules: Iterable[Rule], slot: Slot, catalog: FieldCatalog) -> list[Diagnostic]:
    """Return every problem with ``rules`` in ``slot``; an empty list means they are valid.

    Checks that rule ids are unique, each action is allowed in the slot, ``when`` is a
    true/false expression, numeric inputs are numbers with an allowed price basis, every
    field reference is in the slot's context namespaces and in ``catalog``, and every insight
    is ``up`` (ADR 0011: version 1 is long only).
    """
    spec = SLOT_RULES[slot]
    diagnostics: list[Diagnostic] = []
    seen: set[str] = set()
    for i, rule in enumerate(rules):
        base = f"rules[{i}]"
        if rule.id in seen:
            diagnostics.append(Diagnostic("duplicate_rule_id", f"{base}.id", f"rule id {rule.id!r} is used twice"))
        seen.add(rule.id)
        diagnostics += _check(rule.when, catalog, spec.namespaces, f"{base}.when", "bool")
        for j, action in enumerate(rule.then):
            apath = f"{base}.then[{j}]"
            if action.type not in spec.actions:
                allowed = ", ".join(sorted(spec.actions))
                diagnostics.append(Diagnostic(
                    "action_not_allowed", f"{apath}.type",
                    f"{action.type} is not allowed in the {slot} slot (allowed: {allowed})",
                ))
            if isinstance(action, InsightAction) and action.direction != "up":
                diagnostics.append(Diagnostic(
                    "unsupported_direction", f"{apath}.direction", SHORT_INSIGHT_MESSAGE, rule.id,
                ))
            for name, node, bases in action.inputs():
                ipath = f"{apath}.{name}"
                found = _check(node, catalog, spec.namespaces, ipath, "number")
                diagnostics += found
                if found:
                    continue
                typed = node.check(CheckContext(catalog, spec.namespaces, "python"), ipath)
                if typed is not None and typed.basis not in bases:
                    wanted = " or ".join(sorted(b for b in bases))
                    diagnostics.append(Diagnostic(
                        "basis_mismatch", ipath, f"{action.type}.{name} must have price basis {wanted}, got {typed.basis!r}",
                    ))
    return diagnostics


__all__ = ["SHORT_INSIGHT_MESSAGE", "validate_rules"]
