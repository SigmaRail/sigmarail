"""SQL text of version 3 queries, without a database (ADR 0004, 0010, 0018)."""

from __future__ import annotations

from datetime import date

import pytest
import sqlglot
from sigmarail_spec.lang import parse_query

from sigmarail.lang import SqlLoweringError
from sigmarail.lang.query_sql import query_to_sql

AS_OF = date(2024, 12, 31)


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def compile_(params: dict | None = None, **overrides) -> tuple[str, dict]:
    data = {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker")}}
    data.update(overrides)
    return query_to_sql(parse_query(data), as_of=AS_OF, params=params or {})


def test_reference_universe_query_sql():
    text, params = compile_(
        where={"type": "eq", "left": ref("ticker"), "right": lit("SPY")},
        order_by=[{"expr": ref("ticker"), "direction": "asc"}],
        limit=lit(1),
    )
    assert text == (
        'SELECT s.ticker AS "ticker" FROM screener_price_tech_daily AS s FINAL '
        "WHERE s.date = {as_of: DATE} AND (s.ticker = {p0: String}) "
        "ORDER BY s.ticker ASC LIMIT {row_limit: UInt64}"
    )
    assert params == {"p0": "SPY", "as_of": "2024-12-31", "row_limit": 1}


def test_select_list_is_the_declared_fields_and_ticker_breaks_ties():
    text, _ = compile_(
        fields={"symbol": ref("ticker"), "px": ref("closeunadj"), "liq": ref("adv20_dollar")},
        order_by=[{"expr": ref("adv20_dollar"), "direction": "desc"}],
    )
    assert text.startswith('SELECT s.ticker AS "symbol", s.closeunadj AS "px", s.adv20_dollar AS "liq" FROM')
    assert text.endswith("ORDER BY s.adv20_dollar DESC, s.ticker ASC")
    assert "LIMIT" not in text


def test_no_value_is_spliced_into_sql_text():
    text, params = compile_(
        {"min_price": 10, "kind": "adr'; DROP TABLE x; --"},
        where={"type": "all", "items": [
            {"type": "eq", "left": ref("security_type"), "right": ref("kind", "param")},
            {"type": "gte", "left": ref("closeunadj"), "right": ref("min_price", "param")},
        ]},
        limit=ref("min_price", "param"),
    )
    assert "DROP" not in text and "10" not in text and "2024" not in text
    assert params["p0"] == "adr'; DROP TABLE x; --"
    assert params["p1"] == 10.0 and params["row_limit"] == 10
    assert "%(" not in text, "never mix client-side placeholders into server-side binding"


def test_output_name_cannot_shadow_a_stored_column():
    text, _ = compile_(fields={"close": ref("closeunadj")},
                       where={"type": "gt", "left": ref("close"), "right": lit(1)})
    assert 's.closeunadj AS "close"' in text and "(s.close > {p0: Float64})" in text


def test_output_parses_back_as_clickhouse():
    text, _ = compile_(where={"type": "in", "value": ref("security_type"), "items": ["common_stock", "adr"]},
                       limit=lit(5))
    sqlglot.parse_one(text, read="clickhouse")


@pytest.mark.parametrize(("limit", "params", "message"), [
    (lit(2.5), {}, "whole number"),
    (lit(-1), {}, "non-negative"),
    (ref("n", "param"), {}, "was not supplied"),
])
def test_bad_limits_are_rejected(limit, params, message):
    with pytest.raises(SqlLoweringError, match=message):
        compile_(params, limit=limit)


def test_missing_parameter_and_def_reference_cannot_compile():
    with pytest.raises(SqlLoweringError, match="was not supplied"):
        compile_(where={"type": "gt", "left": ref("closeunadj"), "right": ref("x", "param")})
    with pytest.raises(SqlLoweringError, match="cannot be used in SQL"):
        compile_(where=ref("trend_ok", "def"))
