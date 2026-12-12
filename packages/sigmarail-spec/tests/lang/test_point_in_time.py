"""ADR 0071 rule 5, column by column: the lineage walk, and the catalog equals its passes."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sigmarail_spec.lang import POINT_IN_TIME, column_verdict, screener_catalog
from sigmarail_spec.lang.screener import (
    SCREENER_SIBLING_TABLES,
    SCREENER_TABLE,
    screener_field_tables,
    screener_held_out,
)

LISTED = {"sep.*": "session rows", "tickers.ticker": "the key"}


def t(target, inputs, reads=None, lookahead=0):
    return {"target": target, "inputs": inputs, "reads": reads or {}, "lookahead_sessions": lookahead}


def graph(*transforms):
    return {x["target"]: x for x in transforms}


def test_a_column_two_transforms_above_sf1_fails():
    g = graph(
        t("arq", ["sf1"], {"sf1": ["revenue"]}),
        t("daily_fundamentals", ["arq", "daily_metrics"], {"arq": ["revenue"]}),
        t("daily_metrics", ["sep"], {"sep": ["close"]}),
        t("sibling", ["daily_fundamentals"], {"daily_fundamentals": ["revenue"]}),
    )
    v = column_verdict("sibling", "revenue", g, LISTED)
    assert not v.passes and v.failed_on == "sf1.revenue"
    assert "sep.close" in v.reached and "sf1.revenue" in v.reached


def test_a_column_under_an_unlisted_lookahead_transform_fails_and_passes_once_listed():
    g = graph(
        t("weekly", ["sep"], {"sep": ["close"]}, lookahead=5),
        t("stage", ["weekly", "sep"], {"weekly": ["sma30w"], "sep": ["close"]}),
        t("sibling", ["stage"], {"stage": ["stage_quality"]}),
    )
    failing = column_verdict("sibling", "stage_quality", g, LISTED)
    assert not failing.passes and failing.failed_on == "weekly (lookahead_sessions 5), which reads sep"
    assert column_verdict("sibling", "stage_quality", g, {**LISTED, "weekly": "read from Friday"}).passes
    stopped = column_verdict("sibling", "stage_quality", g, {**LISTED, "stage": "reads weekly from Friday"})
    assert stopped.passes and stopped.reached == ("stage",)


def test_a_column_that_reads_only_the_tickers_key_passes():
    g = graph(t("sibling", ["tickers"], {"tickers": ["ticker"]}))
    v = column_verdict("sibling", "ticker", g, LISTED)
    assert v.passes and v.reached == ("tickers.ticker",)


def test_the_first_step_is_the_source_that_names_the_column_else_every_source():
    g = graph(
        t("clean", ["sep"], {"sep": ["close"]}),
        t("dirty", ["sf1"], {"sf1": ["revenue"]}),
        t("sibling", ["clean", "dirty"], {"clean": ["a"], "dirty": ["b"]}),
    )
    assert column_verdict("sibling", "a", g, LISTED).passes
    assert column_verdict("sibling", "b", g, LISTED).failed_on == "sf1.revenue"
    assert column_verdict("sibling", "neither", g, LISTED).failed_on == "sf1.revenue"


def test_own_earlier_rows_add_nothing_new():
    g = graph(t("sibling", ["sep", "sibling"], {"sep": ["close"], "sibling": ["lastupdated"]}))
    assert column_verdict("sibling", "x", g, LISTED).passes


def test_a_transform_listed_by_column_passes_only_its_listed_columns():
    g = graph(
        t("signals", ["sf2"], {"sf2": ["filingdate"]}),
        t("sibling", ["signals"], {"signals": ["buys_90d", "cluster_flag"]}),
        t("above", ["sibling"], {"sibling": ["buys_90d"]}),
    )
    listed = {**LISTED, "signals.*_90d": "filed on or before the session"}
    assert column_verdict("sibling", "buys_90d", g, listed).reached == ("signals.buys_90d",)
    held = column_verdict("sibling", "cluster_flag", g, listed)
    assert (held.passes, held.failed_on, held.failed_source, held.through) == (
        False, "signals.cluster_flag", "signals", ("signals",))
    # Above the first step the column is not known, so the whole transform counts.
    assert column_verdict("above", "buys_90d", g, listed).failed_on == "sf2.filingdate"


@pytest.mark.parametrize("declared", [None, "0", "5", True, 1, "all"])
def test_anything_but_a_declared_zero_lookahead_must_be_listed(declared):
    g = graph(t("mid", ["sep"], {"sep": ["close"]}, lookahead=declared), t("sibling", ["mid"], {"mid": ["x"]}))
    assert not column_verdict("sibling", "x", g, LISTED).passes
    assert column_verdict("sibling", "x", g, {**LISTED, "mid": "stated"}).passes


def test_the_delivery_views_own_lookahead_is_checked():
    g = graph(t("sibling", ["sep"], {"sep": ["close"]}, lookahead=3))
    v = column_verdict("sibling", "close", g, LISTED)
    assert not v.passes and v.failed_on.startswith("sibling (lookahead_sessions 3)")
    assert column_verdict("sibling", "close", g, {**LISTED, "sibling": "stated"}).passes


def test_a_lookahead_failure_names_the_provider_table_it_reads():
    g = graph(t("arq", ["sf1"], {"sf1": ["revenue"]}, lookahead="all"), t("sibling", ["arq"], {"arq": ["revenue"]}))
    v = column_verdict("sibling", "revenue", g, LISTED)
    assert (v.failed_on, v.failed_source) == ("arq (lookahead_sessions all), which reads sf1", "sf1")


def test_every_queryable_sibling_column_is_in_the_catalog_exactly_when_it_passes():
    """Both ways, from the tables' own columns: a passing column dropped from the catalog fails here."""
    from sigmarail_spec.lang.screener import _sibling_spec, _table_columns, screener_columns

    seen = {c for c, _, _ in screener_columns()}
    checked = 0
    for table in SCREENER_SIBLING_TABLES:
        for column, ch_type, description in _table_columns(table):
            if column in seen:
                continue
            seen.add(column)
            if _sibling_spec(column, ch_type, description) is None:
                continue
            checked += 1
            admitted = screener_field_tables().get(column) == table
            assert admitted == column_verdict(table, column).passes, (table, column)
            assert (screener_catalog().get("row", column) is not None) == admitted, column
            assert (column in screener_held_out()) != admitted, column
    assert checked == len(screener_held_out()) + sum(
        1 for table in screener_field_tables().values() if table != SCREENER_TABLE)


def test_the_catalog_equals_the_passes_of_the_shipped_views():
    tables = screener_field_tables()
    admitted = {name for name, table in tables.items() if table != SCREENER_TABLE}
    for name in admitted:
        assert column_verdict(tables[name], name).passes, name
    for name, verdict in screener_held_out().items():
        assert verdict == column_verdict(verdict.table, name) and not verdict.passes, name
        assert screener_catalog().get("row", name) is None


@pytest.mark.parametrize("name", [
    "technical_rating", "setup_quality_rating", "technical_composite", "accumulation_distribution_rating",
    "volume_score", "pocket_pivot_score", "volume_ratio_score", "obv_score",
])
def test_todays_expected_ratings_columns_pass(name):
    assert screener_field_tables()[name] == "screener_ratings_daily"


def test_todays_expected_failures_are_the_restated_columns_and_the_market_flag():
    """ADR 0105 rule 5 and ADR 0106 rule 4 (#983): SF1's as-reported columns join; the restated
    ones and ``is_bull_market`` stay out."""
    held = dict(screener_held_out())
    cluster = held.pop("insider_cluster_buy_flag")
    assert (cluster.table, cluster.failed_on) == (
        "screener_ownership_daily", "ownership_signals_daily.insider_cluster_buy_flag")
    flag = held.pop("is_bull_market")
    assert (flag.table, flag.failed_on) == ("screener_ratings_daily", "tickers.category")
    assert {v.table for v in held.values()} == {"screener_fundamentals_daily"}
    assert all(v.through == ("daily_fundamentals_restated",) for v in held.values())
    assert all(c.startswith(("mrq_", "mry_", "mrt_")) or c.endswith(("_industry_rank", "_sector_rank"))
               or c == "art_cash_posture_disagree" for c in held), sorted(held)
    assert len(SCREENER_SIBLING_TABLES) == 4


DATA_SOURCES = Path(__file__).resolve().parents[4] / "docs" / "architecture" / "data-sources.md"


@pytest.mark.skipif(not DATA_SOURCES.is_file(), reason="outside the SigmaRail repository")
def test_data_sources_lists_the_same_point_in_time_entries():
    text = DATA_SOURCES.read_text(encoding="utf-8")
    section = text.split("## Point in time", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| `([^`]+)` \| (.+?) \|$", section, re.M)
    assert dict(rows) == POINT_IN_TIME
