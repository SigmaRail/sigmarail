"""Full-populate integration assertions for the Sharadar-only schema."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LINEAGE = json.loads((ROOT / "spec/lineage-manifest.json").read_text(encoding="utf-8"))
ON_HOLD = {"screener_vcp_pivot_daily", "screener_core_daily", "screener_split_prices_daily",
           "daily_total_return", "market_group_daily", "market_stock_daily", "market_leaders_daily"}
EMPTY_SOURCE_FIXTURES = {"metrics", "sf2"}


def _count(client, table: str) -> int:
    return int(client.query(f"SELECT count() FROM `{table}`").result_rows[0][0])


def test_all_active_derived_tables_have_populated_rows(global_client) -> None:
    derived = {row["name"] for row in LINEAGE["tables"] if row["kind"] == "derived"}
    assert ON_HOLD <= derived
    empty = sorted(table for table in derived - ON_HOLD if _count(global_client, table) == 0)
    assert not empty, f"Active derived tables are empty after sigmarail-populate: {empty}"


@pytest.mark.parametrize("table", ["screener_core_daily", "screener_split_prices_daily", "daily_total_return"])
def test_the_divided_price_tables_hold_every_stock_and_day_and_record_the_days_as_loaded(global_client, table) -> None:
    """Every ``screener`` query reads them, and a session's capture needs its day recorded (#1682)."""
    def pairs(name: str) -> set:
        """The admitted stocks' rows; other tests leave rows of invented tickers in the shared database."""
        return set(global_client.query(
            f"SELECT ticker, date FROM {name} FINAL WHERE ticker IN (SELECT ticker FROM admitted_tickers)").result_rows)

    held = pairs(table)
    assert held
    assert pairs("screener_price_tech_daily") <= held
    recorded = global_client.query(
        "SELECT period_start FROM build_state FINAL WHERE `table` = {t:String} AND kind = 'date'",
        parameters={"t": table}).result_rows
    assert {day for day, in recorded} == {day for _, day in held}


def test_only_documented_source_fixtures_are_empty(global_client) -> None:
    sources = {row["name"] for row in LINEAGE["tables"] if row["kind"] == "sharadar_source"}
    empty = {table for table in sources if _count(global_client, table) == 0}
    assert empty <= EMPTY_SOURCE_FIXTURES
    for table in sources - EMPTY_SOURCE_FIXTURES:
        assert _count(global_client, table) > 0, f"Sharadar fixture table {table} is unexpectedly empty"
    for table in EMPTY_SOURCE_FIXTURES & sources:
        assert _count(global_client, table) == 0


def test_vcp_empty_state_matches_on_hold_schedule(global_client) -> None:
    from sigmarail.transform_sql import discover_transform_specs

    spec = next(s for s in discover_transform_specs() if s.target == "screener_vcp_pivot_daily")
    assert spec.config.get("on_hold") is True
    assert _count(global_client, "screener_vcp_pivot_daily") == 0


def test_screener_price_tech_has_complete_latest_session(global_client) -> None:
    from sigmarail.populate import DataPopulator

    latest = global_client.query(
        "SELECT max(date) FROM daily_price_sequence FINAL"
    ).result_rows[0][0]
    populator = DataPopulator.__new__(DataPopulator)
    populator.client = global_client

    populator._verify_screener_price_tech_coverage(str(latest)[:10])


def test_a_ticker_scoped_coverage_check_runs_on_clickhouse(global_client) -> None:
    """The scoped form of the check is valid SQL and passes for a subset (#382)."""
    from sigmarail.populate import DataPopulator

    latest = global_client.query(
        "SELECT max(date) FROM daily_price_sequence FINAL"
    ).result_rows[0][0]
    tickers = [r[0] for r in global_client.query(
        "SELECT DISTINCT ticker FROM daily_metrics FINAL WHERE date = {d:Date} ORDER BY ticker LIMIT 3",
        parameters={"d": str(latest)[:10]},
    ).result_rows]
    populator = DataPopulator.__new__(DataPopulator)
    populator.client = global_client

    populator._verify_screener_price_tech_coverage(str(latest)[:10], tickers=tickers)
