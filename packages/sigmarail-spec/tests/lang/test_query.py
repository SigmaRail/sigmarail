"""The version 3 query object and the screener field catalog (ADR 0004, 0015, 0020, 0021)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sigmarail_spec.lang import (
    FieldCatalog,
    Query,
    check_query,
    dump_query,
    param_specs,
    parse_query,
    screener_catalog,
)
from sigmarail_spec.lang.screener import (
    PRICED_NAME,
    SCREENER_BASIS,
    SCREENER_FLAGS,
    SCREENER_SCALE_FREE,
    clickhouse_result_type,
    screener_columns,
    screener_held_out,
    screener_sibling_columns,
)


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def query(**overrides) -> dict:
    data = {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker")},
        "where": {"type": "eq", "left": ref("ticker"), "right": lit("SPY")},
        "order_by": [{"expr": ref("ticker"), "direction": "asc"}],
        "limit": lit(1),
    }
    data.update(overrides)
    return data


def codes(data: dict, params: dict | None = None) -> list[str]:
    catalog = FieldCatalog([*screener_catalog(), *param_specs(params or {})])
    return [d.code for d in check_query(parse_query(data), catalog)]


# --- shape ------------------------------------------------------------------------------

def test_reference_universe_query_parses_validates_and_round_trips():
    data = query()
    q = parse_query(data)
    assert isinstance(q, Query) and q.from_ == "screener"
    assert codes(data) == []
    assert dump_query(q) == data


@pytest.mark.parametrize("mutate", [
    lambda d: d.update({"from": "daily_prices"}),
    lambda d: d.update(version=2),
    lambda d: d.update(fields={}),
    lambda d: d.update(fields={"Bad Name": ref("ticker")}),
    lambda d: d.update(order_by=[{"expr": ref("ticker"), "direction": "up"}]),
    lambda d: d.update(select=["ticker"]),
])
def test_malformed_queries_are_rejected(mutate):
    data = query()
    mutate(data)
    with pytest.raises(ValidationError):
        parse_query(data)


def test_output_fields_are_exactly_the_declared_names_in_order():
    q = parse_query(query(fields={"t": ref("ticker"), "px": ref("closeunadj"), "liq": ref("adv20_dollar")}))
    assert list(q.fields) == ["t", "px", "liq"]


# --- validation ---------------------------------------------------------------------------

def test_unknown_field_is_an_error():
    assert codes(query(where={"type": "gt", "left": ref("not_a_column"), "right": lit(1)})) == ["unknown_field"]


def test_membership_floor_on_closeunadj_cannot_compare_with_split_adjusted_close():
    where = {"type": "gte", "left": ref("closeunadj"), "right": ref("close")}
    assert codes(query(where=where)) == ["basis_mismatch"]


def test_closeunadj_against_a_plain_number_is_valid():
    where = {"type": "all", "items": [
        {"type": "in", "value": ref("security_type"), "items": ["common_stock", "adr"]},
        {"type": "gte", "left": ref("closeunadj"), "right": lit(10)},
        {"type": "gte", "left": ref("adv20_dollar"), "right": lit(20e6)},
    ]}
    assert codes(query(where=where)) == []


def test_string_field_cannot_compare_with_a_number():
    assert codes(query(where={"type": "eq", "left": ref("security_type"), "right": lit(1)})) == ["type_mismatch"]
    assert codes(query(where={"type": "in", "value": ref("ticker"), "items": [1, 2]})) == ["type_mismatch"]


def test_where_must_be_true_or_false():
    assert codes(query(where=ref("closeunadj"))) == ["type_mismatch"]


def test_limit_must_be_a_number_from_literals_or_parameters():
    assert codes(query(limit=lit("ten"))) == ["type_mismatch"]
    assert codes(query(limit=ref("closeunadj"))) == ["limit_not_constant"]
    assert codes(query(limit=ref("max_names", "param")), {"max_names": 50}) == []
    # #182: a history node of literals still reads each ticker's sessions, which SQL can't do
    # before it knows the row limit.
    assert codes(query(limit={"type": "lag", "of": lit(3), "sessions": lit(2)})) == ["limit_not_constant"]
    assert codes(query(limit={"type": "add", "left": lit(1), "right": {
        "type": "window", "fn": "max", "of": ref("max_names", "param"), "sessions": lit(2)}}),
        {"max_names": 50}) == ["limit_not_constant"]


def test_parameters_must_be_supplied_and_typed():
    where = {"type": "gte", "left": ref("closeunadj"), "right": ref("min_price", "param")}
    assert codes(query(where=where)) == ["unknown_field"]
    assert codes(query(where=where), {"min_price": 10}) == []
    assert codes(query(where=where), {"min_price": "10"}) == ["type_mismatch"]
    with pytest.raises(TypeError, match="number, string or boolean"):
        param_specs({"bad": [1]})


def test_state_namespaces_are_rejected_in_queries():
    where = {"type": "gt", "left": ref("entry_price", "pos"), "right": lit(1)}
    assert codes(query(where=where)) == ["namespace_not_allowed"]


def test_def_namespace_is_allowed_but_needs_a_definition():
    assert codes(query(where=ref("trend_ok", "def"))) == ["unknown_field"]


def test_order_keys_and_fields_are_checked():
    bad = {"type": "add", "left": ref("closeunadj"), "right": ref("closeadj")}
    assert codes(query(fields={"x": bad})) == ["basis_mismatch"]
    assert codes(query(order_by=[{"expr": bad, "direction": "desc"}])) == ["basis_mismatch"]


# --- screener catalog ---------------------------------------------------------------------

def test_screener_catalog_declares_membership_measures_and_identity_fields():
    cat = screener_catalog()
    expect = {
        "closeunadj": ("number", "raw"),
        "close": ("number", "split_adjusted"),
        "sma50d": ("number", "split_adjusted"),
        "high_52w": ("number", "split_adjusted"),
        "closeadj": ("number", "total_return"),
        "marketcap": ("number", "none"),
        "adv20_dollar": ("number", "none"),
        "volume": ("number", "none"),
        "rs_rating": ("number", "none"),
        "ticker": ("string", "none"),
        "date": ("string", "none"),
        "security_type": ("string", "none"),
        "price_above_sma50d": ("bool", "none"),
    }
    for name, (kind, basis) in expect.items():
        spec = cat.get("row", name)
        assert spec is not None, name
        assert (spec.type, spec.basis) == (kind, basis), name
    assert cat.get("row", "lastupdated") is None


def test_every_priced_looking_number_has_an_explicit_basis_decision():
    """A new price-like screener column must be classified, not silently left basis-free."""
    undecided = [
        s.name for s in screener_catalog()
        if s.type == "number" and PRICED_NAME.search(s.name)
        and s.name not in SCREENER_BASIS and s.name not in SCREENER_SCALE_FREE
    ]
    assert undecided == []


def test_basis_map_and_flags_name_real_screener_columns():
    # A flag the point-in-time check holds out is still a real column (ADR 0071 rule 5).
    columns = ({c for c, _, _ in screener_columns()} | {c for _, c, _, _ in screener_sibling_columns()}
               | set(screener_held_out()))
    assert set(SCREENER_BASIS) <= columns
    assert SCREENER_FLAGS <= columns
    assert SCREENER_SCALE_FREE <= columns
    assert not set(SCREENER_BASIS) & SCREENER_SCALE_FREE


@pytest.mark.parametrize(("ch", "kind"), [
    ("Nullable(Float64)", "number"), ("UInt8", "number"), ("Nullable(UInt32)", "number"),
    ("String", "string"), ("LowCardinality(String)", "string"), ("Nullable(String)", "string"),
    ("DateTime('America/New_York')", None), ("Array(String)", None),
])
def test_clickhouse_types_map_to_language_types(ch, kind):
    assert clickhouse_result_type(ch) == kind
