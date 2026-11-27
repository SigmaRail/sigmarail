"""Typed evaluation entry points for the canonical expression dialect.

Serialized documents are bound to Pydantic node instances before evaluation. The
evaluator contains no node-type switch and no process-global plugin registry;
trusted extensions are supplied through an explicit implementation catalog.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .entry_trigger_ast import DEFAULT_ENTRY_TRIGGER_CATALOG, EntryTriggerCatalog, compile_entry_trigger, trigger_eval_row
from .expr import Operand
from .expression_context import ExpressionContext
from .implementation_catalog import DEFAULT_IMPLEMENTATION_CATALOG, ImplementationCatalog

def _context(
    row: Mapping[str, Any] | None,
    *,
    position: Mapping[str, Any] | None = None,
    contexts: Mapping[str, Mapping[str, Any]] | None = None,
    site: str = "slot",
    allowed_namespaces: frozenset[str] | None = None,
    special_evaluators: Mapping[str, Callable[[Any, ExpressionContext], Any]] | None = None,
) -> ExpressionContext:
    context_map = dict(contexts or {})
    if position:
        context_map.setdefault("pos", position)
    return ExpressionContext(
        row=dict(row or {}),
        position=dict(position or {}),
        contexts=context_map,
        site=site,
        allowed_namespaces=allowed_namespaces or frozenset({"pos", "hold", "cand", "acct", "pyr", "regime"}),
        special_evaluators=dict(special_evaluators or {}),
    )


def evaluate_single_trigger(
    row: dict[str, Any],
    trigger: dict[str, Any],
    current_price: float | None = None,
    *,
    catalog: ImplementationCatalog = DEFAULT_IMPLEMENTATION_CATALOG,
    trigger_catalog: EntryTriggerCatalog = DEFAULT_ENTRY_TRIGGER_CATALOG,
) -> bool:
    """Evaluate a canonical expression or a known legacy trigger enum.

    Legacy enum forms are lowered at this boundary; persisted new strategies
    should store the resulting canonical expression tree.
    """
    if not isinstance(trigger, dict):
        raise TypeError("entry trigger must be an object")
    expression = trigger.get("expr")
    if expression is None:
        expression = compile_entry_trigger(trigger, catalog=trigger_catalog)
        if expression is None:
            raise ValueError(f"unsupported entry trigger type: {trigger.get('type')!r}")
    return evaluate_slot_bool(trigger_eval_row(row, current_price), expression, catalog=catalog)


def evaluate_slot_number(
    row: dict[str, Any],
    expr: Any,
    *,
    position: dict[str, Any] | None = None,
    contexts: dict[str, dict[str, Any]] | None = None,
    site: str = "slot",
    allowed_namespaces: frozenset[str] | None = None,
    special_evaluators: Mapping[str, Callable[[Any, ExpressionContext], Any]] | None = None,
    catalog: ImplementationCatalog = DEFAULT_IMPLEMENTATION_CATALOG,
    slot: str | None = None,
) -> float | None:
    """Evaluate a typed numeric expression; missing data resolves to ``None``."""
    context = _context(
        row, position=position, contexts=contexts, site=site,
        allowed_namespaces=allowed_namespaces, special_evaluators=special_evaluators,
    )
    if expr is None:
        return None
    if type(expr) in (int, float):
        return context.numeric(expr)
    node = _bind(expr, "number", site, slot, catalog, allowed_namespaces)
    value = node.evaluate(context)
    return context.numeric(value)


def evaluate_slot_bool(
    row: dict[str, Any],
    node: Any,
    *,
    position: dict[str, Any] | None = None,
    contexts: dict[str, dict[str, Any]] | None = None,
    site: str = "slot",
    allowed_namespaces: frozenset[str] | None = None,
    special_evaluators: Mapping[str, Callable[[Any, ExpressionContext], Any]] | None = None,
    catalog: ImplementationCatalog = DEFAULT_IMPLEMENTATION_CATALOG,
    slot: str | None = None,
) -> bool:
    """Evaluate a typed boolean expression with a fail-closed missing-data result.

    Unknown node IDs fail during Pydantic binding. Missing numeric operands
    resolve to false at comparison nodes; explicit special nodes require a
    handler in the site's context.
    """
    if node is None:
        return False
    expression = _bind(node, "boolean", site, slot, catalog, allowed_namespaces)
    context = _context(
        row, position=position, contexts=contexts, site=site,
        allowed_namespaces=allowed_namespaces, special_evaluators=special_evaluators,
    )
    return expression.evaluate(context) is True


def evaluate_where_ast(
    row: dict[str, Any], node: Any, *,
    catalog: ImplementationCatalog = DEFAULT_IMPLEMENTATION_CATALOG,
) -> bool:
    """Evaluate a validated universe row predicate.

    The historical unknown-node fail-open behavior is intentionally removed:
    unknown IDs must be rejected while binding instead of passing every row.
    """
    if node is None:
        return True
    expression = _bind(node, "boolean", "universe_query", "universe", catalog, frozenset())
    return expression.evaluate(_context(row, site="universe_query")) is True


def evaluate_entry_triggers(
    row: dict[str, Any],
    triggers: list[dict[str, Any]],
    current_price: float | None = None,
    *,
    catalog: ImplementationCatalog = DEFAULT_IMPLEMENTATION_CATALOG,
    trigger_catalog: EntryTriggerCatalog = DEFAULT_ENTRY_TRIGGER_CATALOG,
) -> bool:
    """Evaluate entry triggers using OR logic; an empty list means unrestricted."""
    if not triggers:
        return True
    return any(
        evaluate_single_trigger(
            row, trigger, current_price=current_price, catalog=catalog,
            trigger_catalog=trigger_catalog,
        )
        for trigger in triggers
    )


def _bind(
    data: Any,
    result_type: str,
    site: str,
    slot: str | None,
    catalog: ImplementationCatalog,
    allowed_namespaces: frozenset[str] | None = None,
) -> Any:
    """Bind through only the explicitly supplied catalog and check site metadata."""
    if allowed_namespaces is None:
        allowed_namespaces = {
            "risk": frozenset({"pos", "acct", "regime"}),
            "pcm": frozenset({"cand", "hold", "acct", "pyr", "regime"}),
            "alpha": frozenset({"cand", "hold", "acct", "regime"}),
            "execution": frozenset({"pos", "acct", "regime"}),
            "universe_query": frozenset(),
        }.get(site)
    return catalog.bind(
        data, result_type=result_type,
        site="slot" if site in {"risk", "pcm", "alpha", "execution"} else site,
        slot=slot.lower() if slot else None,
        allowed_namespaces=allowed_namespaces,
    )


__all__ = [
    "evaluate_entry_triggers",
    "evaluate_single_trigger",
    "evaluate_slot_bool",
    "evaluate_slot_number",
    "evaluate_where_ast",
]
