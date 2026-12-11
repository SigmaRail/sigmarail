"""The ``screener`` source over its sibling tables (ADR 0071 rules 1, 3, 4 and 5)."""

from __future__ import annotations

import pytest
from sigmarail_spec.lang import FieldCatalog, check_query, parse_query, screener_catalog
from sigmarail_spec.lang.screener import (
    SCREENER_HELD_OUT,
    SCREENER_SIBLING_TABLES,
    SCREENER_TABLE,
    screener_columns,
    screener_field_tables,
    screener_sibling_columns,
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
    assert set(tables.values()) == {SCREENER_TABLE, *SCREENER_SIBLING_TABLES}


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
    ("insider_cluster_buy_flag", "bool"),
    ("days_in_stage", "number"),
    ("price_vs_sma30w", "number"),
])
def test_sibling_types(name, kind):
    spec = screener_catalog().get("row", name)
    assert spec is not None and (spec.type, spec.basis) == (kind, "none")


def test_storage_columns_of_siblings_are_not_queryable():
    for name in ("lastupdated", "build_id"):
        assert screener_catalog().get("row", name) is None


def test_held_out_tables_stay_out_with_a_stated_reason():
    assert set(SCREENER_HELD_OUT) == {"screener_ratings_daily", "screener_fundamentals_daily"}
    assert not set(SCREENER_HELD_OUT) & set(SCREENER_SIBLING_TABLES)
    assert all("point-in-time" in reason for reason in SCREENER_HELD_OUT.values())
    for name in ("technical_rating", "setup_quality_rating", "high_growth_momentum_rating", "arq_revenue"):
        assert screener_catalog().get("row", name) is None, name
        assert "unknown_field" in codes(universe({"type": "gt", "left": ref(name), "right": lit(0)}))
