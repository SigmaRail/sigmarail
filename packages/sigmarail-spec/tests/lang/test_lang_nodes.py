"""Unit tests for the unified expression language (ADR 0003, 0004, 0015)."""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest
from pydantic import ValidationError
from sigmarail_spec.lang import (
    UNKNOWN,
    EvaluationError,
    FieldCatalog,
    FieldSpec,
    check_expr,
    dump_expr,
    evaluate,
    parse_expr,
)

PY_ONLY = frozenset({"python"})
CATALOG = FieldCatalog([
    FieldSpec("row", "close", "number", "split_adjusted"),
    FieldSpec("row", "sma50d", "number", "split_adjusted"),
    FieldSpec("row", "closeunadj", "number", "raw"),
    FieldSpec("row", "sector", "string"),
    FieldSpec("row", "listed", "bool"),
    FieldSpec("param", "min_price", "number", "raw"),
    FieldSpec("pos", "entry_price", "number", "raw", backends=PY_ONLY),
    FieldSpec("pos", "is_open", "bool", backends=PY_ONLY),
])
ROW = frozenset({"row", "param"})
ALL_NS = frozenset({"row", "param", "pos"})


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def cmp(op: str, left: dict, right: dict) -> dict:
    return {"type": op, "left": left, "right": right}


def run(data: dict, **values):
    return evaluate(parse_expr(data), {("row", k): v for k, v in values.items()})


T, F, U = lit(True), lit(False), cmp("gt", ref("close"), lit(0))  # U is unknown when close is None


# --- three-valued logic -------------------------------------------------------------

@pytest.mark.parametrize(
    "items, expected",
    [([T, T], True), ([T, F], False), ([F, U], False), ([T, U], UNKNOWN), ([U, U], UNKNOWN)],
)
def test_all_is_three_valued(items, expected):
    assert run({"type": "all", "items": items}, close=None) is expected


@pytest.mark.parametrize(
    "items, expected",
    [([F, F], False), ([T, F], True), ([T, U], True), ([F, U], UNKNOWN), ([U, U], UNKNOWN)],
)
def test_any_is_three_valued(items, expected):
    assert run({"type": "any", "items": items}, close=None) is expected


def test_not_unknown_stays_unknown():
    # The defect this language fixes: "not above the 50-day" must not be true on missing data.
    expr = {"type": "not", "item": cmp("gt", ref("close"), ref("sma50d"))}
    assert run(expr, close=10.0, sma50d=None) is UNKNOWN
    assert run(expr, close=10.0, sma50d=12.0) is True


def test_unknown_has_no_truth_value():
    with pytest.raises(TypeError):
        bool(UNKNOWN)


# --- values --------------------------------------------------------------------------

def test_arithmetic_propagates_unknown_and_division_by_zero_is_unknown():
    assert run({"type": "add", "left": ref("close"), "right": lit(1)}, close=None) is UNKNOWN
    assert run({"type": "div", "left": ref("close"), "right": lit(0)}, close=5.0) is UNKNOWN
    assert run({"type": "div", "left": ref("close"), "right": ref("sma50d")}, close=6.0, sma50d=4.0) == 1.5


def test_min_max_abs():
    assert run({"type": "min", "args": [ref("close"), lit(3)]}, close=5) == 3.0
    assert run({"type": "max", "args": [ref("close"), lit(3)]}, close=None) is UNKNOWN
    assert run({"type": "abs", "arg": {"type": "sub", "left": lit(2), "right": lit(5)}}) == 3.0


def test_is_known_and_coalesce():
    assert run({"type": "is_known", "arg": ref("close")}, close=None) is False
    assert run({"type": "coalesce", "args": [ref("close"), lit(7)]}, close=None) == 7
    assert run({"type": "coalesce", "args": [ref("close"), ref("sma50d")]}, close=None, sma50d=None) is UNKNOWN


def test_if_with_unknown_condition_is_unknown():
    expr = {"type": "if", "when": cmp("gt", ref("close"), lit(10)), "then": lit(1), "otherwise": lit(0)}
    assert run(expr, close=None) is UNKNOWN
    assert run(expr, close=11) == 1
    assert run(expr, close=9) == 0


def test_in_and_string_equality():
    assert run({"type": "in", "value": ref("sector"), "items": ["Tech", "Energy"]}, sector="Tech") is True
    assert run({"type": "in", "value": ref("sector"), "items": ["Tech"]}, sector=None) is UNKNOWN
    assert run(cmp("neq", ref("sector"), lit("Tech")), sector="Energy") is True


def test_missing_input_key_is_an_error_not_unknown():
    with pytest.raises(EvaluationError, match="row.close was not supplied"):
        run(cmp("gt", ref("close"), lit(1)))


# --- validation ----------------------------------------------------------------------

def codes(data: dict, **kw) -> list[str]:
    kw.setdefault("namespaces", ALL_NS)
    return [d.code for d in check_expr(parse_expr(data), CATALOG, **kw)]


def test_valid_expression_has_no_diagnostics():
    expr = {"type": "all", "items": [
        cmp("gte", ref("closeunadj"), ref("min_price", "param")),
        cmp("gt", {"type": "div", "left": ref("close"), "right": ref("sma50d")}, lit(1.05)),
    ]}
    assert codes(expr, expected="bool", backend="sql") == []


def test_unknown_field_is_a_validation_error():
    assert codes(cmp("gt", ref("sma_50d"), lit(1))) == ["unknown_field"]


def test_namespace_must_be_available():
    assert codes(cmp("gt", ref("entry_price", "pos"), lit(1)), namespaces=ROW) == ["namespace_not_allowed"]


def test_state_fields_are_rejected_in_sql():
    assert codes(cmp("gt", ref("closeunadj"), ref("entry_price", "pos")), backend="sql") == ["backend_unsupported"]
    assert codes(cmp("gt", ref("closeunadj"), ref("entry_price", "pos")), backend="python") == []


def test_price_bases_cannot_be_mixed():
    assert codes(cmp("gt", ref("close"), ref("closeunadj"))) == ["basis_mismatch"]
    assert codes({"type": "add", "left": ref("close"), "right": ref("closeunadj")}) == ["basis_mismatch"]
    assert codes({"type": "mul", "left": ref("close"), "right": ref("sma50d")}) == ["basis_mismatch"]


def test_ratio_of_same_basis_is_scale_free():
    ratio = {"type": "div", "left": ref("close"), "right": ref("sma50d")}
    assert codes(cmp("gt", ratio, ref("closeunadj"))) == []


def test_type_checks():
    assert codes(cmp("gt", ref("sector"), lit(1))) == ["type_mismatch"]
    assert codes({"type": "all", "items": [ref("close")]}) == ["type_mismatch"]
    assert codes({"type": "in", "value": ref("sector"), "items": ["Tech", 3]}) == ["type_mismatch"]
    assert codes(ref("close"), expected="bool") == ["type_mismatch"]


# --- shape ---------------------------------------------------------------------------

@pytest.mark.parametrize("data", [
    {"type": "all", "items": []},
    {"type": "lit", "value": float("inf")},
    {"type": "ref", "ns": "row", "field": "close", "offset": 1},
    {"type": "ref", "ns": "Row", "field": "close"},
    {"type": "add", "left": lit(1)},
    {"type": "col", "name": "close"},
])
def test_invalid_shapes_are_rejected(data):
    with pytest.raises(ValidationError):
        parse_expr(data)


def test_literals_keep_their_type():
    assert parse_expr(lit(True)).result_type == "bool"
    assert parse_expr(lit(1)).result_type == "number"
    assert parse_expr(lit("SPY")).result_type == "string"


def test_round_trip():
    data = {"type": "if", "when": {"type": "is_known", "arg": ref("close")},
            "then": {"type": "max", "args": [ref("close"), lit(0)]}, "otherwise": lit(-1)}
    assert dump_expr(parse_expr(data)) == data


def test_describe():
    expr = {"type": "all", "items": [
        cmp("gte", ref("closeunadj"), lit(10)),
        {"type": "not", "item": cmp("lt", ref("entry_price", "pos"), lit(1000))},
        {"type": "in", "value": ref("sector"), "items": ["Tech", "Energy"]},
    ]}
    assert parse_expr(expr).describe() == (
        'closeunadj is at least 10 and not (position entry_price is below 1,000) '
        'and sector is one of "Tech", "Energy"'
    )


def test_lang_imports_with_pydantic_only():
    src = pathlib.Path(__file__).resolve().parents[2] / "src"
    code = (
        "import sys, sigmarail_spec.lang\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'sqlglot','pandas','numpy','clickhouse_connect','yaml'})\n"
        "print(bad)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": str(src)})
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "[]"
