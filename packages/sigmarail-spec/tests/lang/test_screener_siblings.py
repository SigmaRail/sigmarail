"""The ``screener`` source over its sibling tables (ADR 0071 rules 1, 3, 4 and 5)."""

from __future__ import annotations

import pytest
from sigmarail_spec.lang import FieldCatalog, check_query, parse_query, screener, screener_catalog
from sigmarail_spec.lang.point_in_time import shipped_transforms
from sigmarail_spec.lang.screener import (
    SCREENER_SIBLING_TABLES,
    SCREENER_TABLE,
    screener_columns,
    screener_field_tables,
    screener_held_out,
    screener_sibling_columns,
    screener_text_columns,
    stock_key,
)


def ref(field: str) -> dict:
    return {"type": "ref", "ns": "row", "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def universe(where: dict, fields: dict | None = None) -> dict:
    return {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker"), **(fields or {})},
        "where": where,
        "order_by": [{"expr": ref("ticker"), "direction": "asc"}],
        "limit": lit(50),
    }


def codes(data: dict) -> list[str]:
    return [d.code for d in check_query(parse_query(data), FieldCatalog(screener_catalog()))]


def test_a_universe_query_reads_spine_and_sibling_fields_together():
    where = {"type": "all", "items": [
        {"type": "eq", "left": ref("stage_primary"), "right": lit("2")},
        {"type": "gte", "left": ref("inst_shrholders"), "right": lit(100)},
        {"type": "eq", "left": ref("inst_sponsor_trend"), "right": lit("rising")},
        {"type": "gt", "left": ref("closeunadj"), "right": lit(10)},
    ]}
    data = universe(where, {"stage": ref("stage_primary"), "holders_asof": ref("inst_public_asof_date")})
    assert codes(data) == []


def test_every_field_names_its_table_and_siblings_name_an_admitted_one():
    tables = screener_field_tables()
    assert set(tables) == {s.name for s in screener_catalog()}
    assert tables["closeunadj"] == SCREENER_TABLE
    assert tables["stage_primary"] == "screener_stage_weekly_daily"
    assert tables["inst_shrholders"] == "screener_ownership_daily"
    assert set(tables.values()) <= {SCREENER_TABLE, *SCREENER_SIBLING_TABLES}


def test_a_name_on_the_spine_wins_over_a_sibling():
    tables = screener_field_tables()
    for name in ("ticker", "date", "sma200d_trend", "sma50d_slope_20d"):
        assert tables[name] == SCREENER_TABLE, name
    sibling_names = [c for _, c, _, _ in screener_sibling_columns()]
    assert len(sibling_names) == len(set(sibling_names))
    assert not set(sibling_names) & {c for c, _, _ in screener_columns()}


@pytest.mark.parametrize(("name", "kind"), [
    ("stage_primary", "string"),          # Nullable(Enum8): its labels as text
    ("risk_level", "string"),             # Enum8
    ("inst_public_asof_date", "string"),  # Nullable(Date): ISO text
    ("inst_calendardate_complete", "bool"),
    ("days_in_stage", "number"),
    ("price_vs_sma30w", "number"),
])
def test_sibling_types(name, kind):
    spec = screener_catalog().get("row", name)
    assert spec is not None and (spec.type, spec.basis) == (kind, "none")


def test_storage_columns_of_siblings_are_not_queryable():
    for name in ("lastupdated", "build_id"):
        assert screener_catalog().get("row", name) is None


def test_the_ratings_done_when_technical_and_setup_quality_ratings_validate():
    """#622: the clean ratings columns validate in a v3 Universe query; the SF1-derived one is held out."""
    where = {"type": "all", "items": [
        {"type": "gte", "left": ref("technical_rating"), "right": lit(80)},
        {"type": "gte", "left": ref("setup_quality_rating"), "right": lit(70)},
    ]}
    assert codes(universe(where, {"tr": ref("technical_rating")})) == []
    assert screener_field_tables()["technical_rating"] == "screener_ratings_daily"


def test_columns_that_fail_the_point_in_time_check_stay_out_with_their_verdict():
    held = screener_held_out()
    for name in ("is_bull_market", "mrt_roe", "mrq_currentratio", "ary_ebitdamargin_industry_rank"):
        assert screener_catalog().get("row", name) is None, name
        assert held[name].failed_on is not None and not held[name].passes
        assert "unknown_field" in codes(universe({"type": "gt", "left": ref(name), "right": lit(0)}))
    assert not set(held) & set(screener_field_tables())


def test_the_as_reported_fundamentals_and_the_ratings_join_the_catalog():
    """ADR 0105 rule 6 and ADR 0106 (#983): their inputs are known by the session's close."""
    for name in ("arq_revenue", "arq_datekey", "art_filings", "high_growth_momentum_rating",
                 "valuation_rating", "overall_score", "is_leading_industry"):
        assert screener_catalog().get("row", name) is not None, name


def test_text_columns_are_the_admitted_enum_and_date_columns():
    kinds = screener_text_columns()
    assert kinds["stage_primary"] == "enum" and kinds["inst_public_asof_date"] == "date"
    assert set(kinds) <= set(screener_field_tables())
    assert all(screener_catalog().get("row", name).type == "string" for name in kinds)


def test_each_table_declares_its_key():
    keys = {name: transform["key"] for name, transform in shipped_transforms().items()}
    assert keys["screener_price_tech_daily"] == ["ticker", "date"]
    assert keys["screener_core_daily"] == keys["screener_split_prices_daily"] == ["permaticker", "date"]
    assert keys["screener_forecast_models_daily"] == ["permaticker", "date", "model_type"]
    assert keys["screener_vcp_pivot_daily"] == ["date", "ticker"]
    assert (stock_key("screener_core_daily"), stock_key("screener_vcp_pivot_daily")) == ("permaticker", "ticker")


def test_a_table_keyed_by_the_stock_id_offers_no_field_for_it(monkeypatch):
    """ADR 0071 rule 5: ``permaticker`` joins tables and is not a value to read."""
    columns = screener._table_columns
    monkeypatch.setattr(screener, "_table_columns", lambda table: (
        *columns(table), ("permaticker", "String", "The stock's ID")))
    offered = {spec.name for _, spec, _ in screener._sibling_candidates.__wrapped__()}
    assert "permaticker" not in offered and "technical_rating" in offered
    assert screener._catalog_specs((("permaticker", "String", "The stock's ID"),)) == []
