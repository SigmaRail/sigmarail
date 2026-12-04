"""``pow`` (ADR 0046 rule 3): a scale-free power, unknown where it is undefined."""

from __future__ import annotations

import pytest
from sigmarail_spec.lang import UNKNOWN, FieldCatalog, FieldSpec, check_expr, evaluate, parse_expr

CATALOG = FieldCatalog([FieldSpec("row", "participation", "number"), FieldSpec("row", "closeunadj", "number", "raw")])


def pow_(base, exponent):
    return {"type": "pow", "base": base, "exponent": exponent}


def lit(value):
    return {"type": "lit", "value": value}


@pytest.mark.parametrize("base, exponent, expected", [
    (4, 0.5, 2.0), (2, 3, 8.0), (-2, 3, -8.0), (-2, 2, 4.0), (9, -0.5, 1 / 3), (0, 0, 1.0),
    (-4, 0.5, UNKNOWN), (0, -1, UNKNOWN), (1e300, 10, UNKNOWN),
])
def test_pow_evaluates_or_is_unknown(base, exponent, expected):
    value = evaluate(parse_expr(pow_(lit(base), lit(exponent))), {})
    assert value is UNKNOWN if expected is UNKNOWN else value == pytest.approx(expected)


def test_an_unknown_input_is_unknown():
    node = parse_expr(pow_({"type": "ref", "ns": "row", "field": "participation"}, lit(0.5)))
    assert evaluate(node, {("row", "participation"): UNKNOWN}) is UNKNOWN


def test_pow_needs_numbers_and_gives_no_price_basis():
    from sigmarail_spec.lang import CheckContext

    ok = pow_({"type": "ref", "ns": "row", "field": "participation"}, lit(0.5))
    assert check_expr(parse_expr(ok), CATALOG, namespaces={"row"}) == []
    # ADR 0046's impact model reads a raw price; its power is no price.
    priced = pow_({"type": "ref", "ns": "row", "field": "closeunadj"}, lit(0.5))
    typed = parse_expr(priced).check(CheckContext(CATALOG, frozenset({"row"}), "python"))
    assert (typed.type, typed.basis) == ("number", "none")
    text = pow_(lit("x"), lit(2))
    assert [d.code for d in check_expr(parse_expr(text), CATALOG, namespaces={"row"})] == ["type_mismatch"]
    assert "to the power" in parse_expr(ok).describe()
