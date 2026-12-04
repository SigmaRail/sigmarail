"""SQL lowering of the expression language, without a database (ADR 0010, 0018)."""

from __future__ import annotations

import pytest
import sqlglot
from sigmarail_spec.lang import NODE_TYPES, parse_expr
from sqlglot import exp

from sigmarail.lang import LOWERINGS, SqlLoweringError, to_sql


def column(ref):
    return exp.column(ref.field, table="px")


def sql(data: dict) -> tuple[str, dict]:
    return to_sql(parse_expr(data), column=column)


def test_every_node_type_has_a_lowering():
    assert set(LOWERINGS) == set(NODE_TYPES)


def test_literals_are_parameters_never_sql_text():
    text, params = sql({"type": "all", "items": [
        {"type": "eq", "left": {"type": "ref", "ns": "row", "field": "ticker"},
         "right": {"type": "lit", "value": "SPY'; DROP TABLE t; --"}},
        {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "closeunadj"},
         "right": {"type": "lit", "value": 10}},
    ]})
    assert "SPY" not in text and "10" not in text
    assert params == {"p0": "SPY'; DROP TABLE t; --", "p1": 10.0}
    assert "{p0: String}" in text and "{p1: Float64}" in text


def test_division_guards_against_zero():
    text, params = sql({"type": "div", "left": {"type": "ref", "ns": "row", "field": "a"},
                        "right": {"type": "ref", "ns": "row", "field": "b"}})
    assert text == "(px.a / nullIf(px.b, {p0: Float64}))"
    assert params == {"p0": 0.0}


def test_state_namespaces_cannot_lower():
    with pytest.raises(SqlLoweringError, match="runtime state"):
        sql({"type": "gt", "left": {"type": "ref", "ns": "pos", "field": "entry_price"},
             "right": {"type": "lit", "value": 1}})


@pytest.mark.parametrize("data", [
    {"type": "not", "item": {"type": "gt", "left": {"type": "ref", "ns": "row", "field": "a"},
                             "right": {"type": "ref", "ns": "row", "field": "b"}}},
    {"type": "if", "when": {"type": "is_known", "arg": {"type": "ref", "ns": "row", "field": "a"}},
     "then": {"type": "min", "args": [{"type": "ref", "ns": "row", "field": "a"}, {"type": "lit", "value": 1}]},
     "otherwise": {"type": "coalesce", "args": [{"type": "ref", "ns": "row", "field": "b"}, {"type": "lit", "value": 0}]}},
    {"type": "any", "items": [{"type": "in", "value": {"type": "ref", "ns": "row", "field": "s"}, "items": ["x", "y"]},
                              {"type": "lit", "value": False}]},
])
def test_output_parses_back_as_clickhouse(data):
    text, _ = sql(data)
    assert sqlglot.parse_one(f"SELECT {text}", read="clickhouse").sql(dialect="clickhouse") == f"SELECT {text}"


def test_an_in_list_is_one_array_parameter_however_long():
    """Issue #141: one parameter per item exceeds ClickHouse's ``http_max_fields`` (1000)."""
    items = [f"T{i:04d}" for i in range(1000)]
    text, params = sql({"type": "in", "value": {"type": "ref", "ns": "row", "field": "s"}, "items": items})
    assert params == {"p0": items}
    assert text == "CASE WHEN px.s IS NULL THEN NULL ELSE has({p0: Array(String)}, px.s) END"
    _, numbers = sql({"type": "in", "value": {"type": "ref", "ns": "row", "field": "a"}, "items": [0, 1, 2.5]})
    assert numbers == {"p0": [0.0, 1.0, 2.5]}


def test_pow_is_unknown_where_python_is():
    """ADR 0046 rule 3: NULL for a negative base with a non-integer exponent, zero to a negative
    power, or a result that isn't finite."""
    text, _ = sql({"type": "pow", "base": {"type": "ref", "ns": "row", "field": "a"}, "exponent": {"type": "lit", "value": 0.5}})
    assert text.startswith("CASE WHEN") and "THEN NULL ELSE pow(px.a" in text and "isFinite(" in text and "floor(" in text
    sqlglot.parse_one(f"SELECT {text}", read="clickhouse")
