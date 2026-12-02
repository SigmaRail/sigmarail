"""``as_raw``: an adjusted price in the data date's traded share terms (ADR 0043)."""

from __future__ import annotations

import pytest
from sigmarail_spec.lang import EvalContext, EvaluationError, FieldCatalog, check_expr, check_query, parse_expr, parse_query
from sigmarail_spec.lang.screener import screener_catalog

CATALOG = screener_catalog()


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def as_raw(of: dict) -> dict:
    return {"type": "as_raw", "of": of}


def check(data, backend="sql", catalog=CATALOG):
    return check_expr(parse_expr(data), catalog, namespaces={"row", "param"}, backend=backend)


def typed(data):
    from sigmarail_spec.lang import CheckContext
    return parse_expr(data).check(CheckContext(CATALOG, frozenset({"row", "param"}), "sql"))


PIVOT = as_raw({"type": "value_at", "when": ref("breakout_signal"), "of": ref("high"), "sessions": lit(10)})


def test_an_adjusted_price_converts_to_the_raw_basis():
    for of in (ref("close"), ref("sma50d"), ref("closeadj"), ref("highadj"),
               {"type": "mul", "left": ref("close"), "right": lit(1.02)}):
        assert check(as_raw(of)) == [], of
        assert typed(as_raw(of)).basis == "raw"
    # A pivot from history converts with the data date's ratio (ADR 0043 §5).
    assert check(PIVOT) == [] and typed(PIVOT).basis == "raw"


def test_the_result_compares_with_raw_prices_only():
    assert check({"type": "gt", "left": ref("closeunadj"), "right": PIVOT}) == []
    assert [d.code for d in check({"type": "gt", "left": ref("close"), "right": PIVOT})] == ["basis_mismatch"]


def test_a_raw_or_scale_free_input_is_an_error():
    for of in (ref("closeunadj"), ref("rs_rating"), lit(10), {"type": "div", "left": ref("close"), "right": ref("sma50d")}):
        assert [(d.code, d.path) for d in check(as_raw(of))] == [("as_raw_basis", "of")], of
    assert [d.code for d in check(as_raw(ref("ticker")))] == ["as_raw_basis"]


def test_the_conversion_needs_its_ratio_fields():
    without_close = FieldCatalog([s for s in CATALOG if s.name != "close"])
    assert [d.code for d in check(as_raw(ref("sma50d")), catalog=without_close)] == ["unknown_field"]


def test_rules_read_the_result_as_a_row_field():
    assert [d.code for d in check(PIVOT, backend="python")] == ["as_raw_sql_only"]
    with pytest.raises(EvaluationError, match="computed in SQL"):
        parse_expr(PIVOT).evaluate(EvalContext({}))


def test_a_query_may_use_it_in_fields_where_and_order_by():
    q = parse_query({"type": "query", "version": 3, "from": "screener",
                     "fields": {"ticker": ref("ticker"), "pivot_raw": PIVOT},
                     "where": {"type": "gte", "left": as_raw(ref("sma50d")), "right": lit(5)},
                     "order_by": [{"expr": as_raw(ref("closeadj")), "direction": "desc"}]})
    assert check_query(q, CATALOG) == []


def test_it_describes_itself():
    assert parse_expr(as_raw(ref("close"))).describe().endswith("in the data date's traded share terms")


def test_history_of_an_as_raw_price_is_rejected():
    """ADR 0049: a raw price carried across sessions is rejected, as_raw's result included."""
    window = {"type": "window", "fn": "max", "of": as_raw(ref("high")), "sessions": lit(20)}
    lag = {"type": "lag", "of": as_raw(ref("close")), "sessions": lit(5)}
    for node in (window, lag):
        assert [(d.code, d.path) for d in check(node)] == [("raw_history_input", "of")], node
    # A comparison computed within each session carries no basis, so history may count it.
    count = {"type": "count", "when": {"type": "gt", "left": as_raw(ref("close")), "right": lit(5)}, "sessions": lit(20)}
    assert check(count) == []
