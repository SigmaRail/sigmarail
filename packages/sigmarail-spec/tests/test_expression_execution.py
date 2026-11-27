from __future__ import annotations

import pytest
from pydantic import ValidationError

from sigmarail_spec import evaluate_slot_bool, evaluate_slot_number, parse_bool_expr
from sigmarail_spec.expression_context import ExpressionEvaluationError


def test_empty_boolean_combinators_are_invalid() -> None:
    for node_type in ("all", "any"):
        with pytest.raises(ValidationError):
            parse_bool_expr({"type": node_type, "items": []})


@pytest.mark.parametrize("value", [True, "12", None])
def test_numeric_literals_reject_boolean_and_text_coercion(value) -> None:
    with pytest.raises(ValidationError):
        evaluate_slot_number({}, {"type": "lit", "value": value})


def test_missing_values_resolve_explicitly() -> None:
    assert evaluate_slot_number({}, {"type": "col", "name": "close"}) is None
    assert evaluate_slot_bool(
        {}, {"type": "gt", "left": {"type": "col", "name": "close"}, "right": {"type": "lit", "value": 1}}
    ) is False
    assert evaluate_slot_bool(
        {}, {"type": "not", "item": {"type": "gt", "left": {"type": "col", "name": "close"}, "right": {"type": "lit", "value": 1}}}
    ) is True


def test_positive_offsets_are_bars_ago_and_runtime_rejects_without_history() -> None:
    assert evaluate_slot_number({"close": 10}, {"type": "col", "name": "close"}) == 10
    with pytest.raises(ExpressionEvaluationError, match="offset 1 is unsupported"):
        evaluate_slot_number({"close": 10}, {"type": "col", "name": "close", "offset": 1})
    with pytest.raises(ValidationError):
        evaluate_slot_number({"close": 10}, {"type": "col", "name": "close", "offset": -1})


def test_boolean_and_text_row_values_are_not_coerced_to_numbers() -> None:
    assert evaluate_slot_number({"close": "10"}, {"type": "col", "name": "close"}) is None
    assert evaluate_slot_number({"close": True}, {"type": "col", "name": "close"}) is None
