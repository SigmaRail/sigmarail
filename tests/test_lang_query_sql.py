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


# --- held rows ranked against the population (ADR 0041) -------------------------------------

RANK_FIELDS = {
    "ticker": ref("ticker"),
    "close": ref("closeunadj"),
    "adv_pct": {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc", "within": ref("security_type")},
}


def held(tickers, params=None, **overrides):
    from sigmarail.lang.query_sql import held_rows_to_sql

    data = {"type": "query", "version": 3, "from": "screener", "fields": RANK_FIELDS,
            "where": {"type": "gte", "left": ref("closeunadj"), "right": ref("min_price", "param")},
            "order_by": [{"expr": ref("adv20_dollar"), "direction": "desc"}], "limit": lit(2)}
    data.update(overrides)
    return held_rows_to_sql(parse_query(data), as_of=AS_OF, tickers=tickers, params=params or {"min_price": 12})


def test_held_rows_read_the_population_and_the_tickers_and_keep_only_the_tickers():
    text, params = held(["ZZZ", "AAA"])
    sqlglot.parse_one(text, read="clickhouse")
    # The outer statement returns exactly the declared fields, by ticker, with no limit.
    assert text.startswith('SELECT "ticker", "close", "adv_pct" FROM (SELECT ')
    assert text.endswith('WHERE "_sigmarail_held" ORDER BY "_sigmarail_ticker" ASC')
    assert "LIMIT" not in text and "row_limit" not in params
    # The inner statement reads the rows that pass where, plus the listed tickers.
    population = "COALESCE((s.closeunadj >= {p1: Float64}), FALSE)"
    assert f"WHERE s.date = {{as_of: DATE}} AND ({population} OR has({{p0: Array(String)}}, s.ticker))" in text
    # The tickers are one parameter, never spliced into the text.
    assert params == {"p0": ["ZZZ", "AAA"], "p1": 12.0, "as_of": "2024-12-31"}
    assert "ZZZ" not in text


def test_held_rank_counts_only_population_rows():
    text, _ = held(["AAA"])
    population = "COALESCE((s.closeunadj >= {p1: Float64}), FALSE)"
    # Every count in the rank is over population rows; a held row adds one to its own n only.
    assert "COUNT(*)" not in text and "rank()" not in text
    assert text.count(f"countIf({population}) OVER (PARTITION BY s.security_type, s.adv20_dollar IS NULL") == 4
    assert f"CASE WHEN {population} THEN 0 ELSE 1 END" in text
    assert "RANGE BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING" in text


def test_held_rows_without_where_rank_among_all_rows():
    text, params = held(["AAA"], where=None)
    assert "countIf" not in text and "rank() OVER" in text
    assert "WHERE s.date = {as_of: DATE}) WHERE" in text
    assert params == {"p0": ["AAA"], "as_of": "2024-12-31"}


def test_universe_query_sql_is_unchanged_by_held_ranking():
    """The members statement and its hash stay the plain lowering (ADR 0034)."""
    text, _ = compile_(fields=RANK_FIELDS, where={"type": "gte", "left": ref("closeunadj"), "right": lit(12)})
    assert "countIf" not in text and "rank() OVER (PARTITION BY s.security_type" in text


def test_held_rows_need_tickers():
    with pytest.raises(SqlLoweringError, match="at least one ticker"):
        held([])
