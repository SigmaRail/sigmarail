"""Catalog-driven coverage checks for the expression dialect."""

from __future__ import annotations

import pytest

from sigmarail_spec import DEFAULT_IMPLEMENTATION_CATALOG, evaluate, expr
from sigmarail_spec.expression_context import ExpressionEvaluationError

CONTEXT_REQUIRING = {
    "signal", "signal_compare", "regime", "regime_allows_entries",
    "regime_mart_allows_entries",
}


def _dialect_nodes() -> set[str]:
    return {
        fields["type"].default
        for obj in vars(expr).values()
        if (fields := getattr(obj, "model_fields", None)) and "type" in fields
        and isinstance(fields["type"].default, str)
    }


def test_every_expression_node_has_catalog_metadata() -> None:
    listed = {item["type_id"] for item in DEFAULT_IMPLEMENTATION_CATALOG.capabilities()}
    assert _dialect_nodes() <= listed
    for item in DEFAULT_IMPLEMENTATION_CATALOG.capabilities():
        assert item["result_type"] in {"boolean", "number", "action"}
        assert item["sites"]
        assert item["backends"]


def test_context_requiring_nodes_require_an_explicit_handler() -> None:
    nodes = {
        "signal": {"type": "signal", "ticker": "SPY", "column": "score", "gt": 1},
        "signal_compare": {"type": "signal_compare", "ticker": "SPY", "left": "x", "op": "gt", "right": "y"},
        "regime": {"type": "regime", "field": "risk_on", "eq": 1},
        "regime_allows_entries": {"type": "regime_allows_entries", "eq": 1},
        "regime_mart_allows_entries": {"type": "regime_mart_allows_entries", "eq": 1},
    }
    assert set(nodes) == CONTEXT_REQUIRING
    for node in nodes.values():
        with pytest.raises(ExpressionEvaluationError, match="injected evaluator"):
            evaluate.evaluate_slot_bool({}, node, site="graph_policy")
        with pytest.raises(ValueError, match="unsupported at site 'slot'"):
            evaluate.evaluate_slot_bool({}, node)


def test_unknown_node_ids_fail_before_evaluation() -> None:
    with pytest.raises(ValueError, match="unknown implementation ID"):
        evaluate.evaluate_slot_bool({}, {"type": "unknown_extension"})
    with pytest.raises(ValueError, match="unknown implementation ID"):
        evaluate.evaluate_where_ast({}, {"type": "unknown_extension"})


def test_expression_registry_has_no_mutable_global_plugin_hook() -> None:
    assert not hasattr(evaluate, "register_expression_plugin")
