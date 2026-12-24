"""The 2026-12-01 migration copies legacy analyst estimate tables into the module tables."""

import time
from datetime import date
from pathlib import Path

import clickhouse_connect
from clickhouse_connect.driver.exceptions import OperationalError
import pytest

from sigmarail.sql_script import split_sql_statements
from tests.support.ticker_gate import install_gate, raw_table_ddl

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "deploy/migrations/2026-12-01-analyst-estimates-module-tables.sql"
MODULE = ROOT / "src/sigmarail/sql/extensions/analyst_estimates"
DATABASE = "sigmarail_test_estimates_migration"

# Column layout of the Vera-era production tables (SHOW CREATE, 2026-12-01).
LEGACY_TABLES = [
    """
    CREATE TABLE analyst_consensus_asof
    (
        ticker LowCardinality(String), asof_date Date, vendor LowCardinality(String),
        metric LowCardinality(String), periodicity LowCardinality(String), relative_period UInt8,
        period_end_date Date, mean Float64, median Float64, high Float64, low Float64,
        stdev Float64, n_estimates UInt16, recent Float64, eps_basis LowCardinality(String),
        currency LowCardinality(String), n_up UInt16, n_down UInt16, rev_window_days UInt16,
        lastupdated DateTime('America/New_York')
    )
    ENGINE = ReplacingMergeTree(lastupdated)
    ORDER BY (ticker, asof_date, metric, periodicity, relative_period, vendor)
    """,
    """
    CREATE TABLE analyst_actuals
    (
        ticker LowCardinality(String), period_end_date Date, metric LowCardinality(String),
        vendor LowCardinality(String), reported Float64, estimate_at_print Float64,
        surprise_pct Float64, eps_basis LowCardinality(String),
        lastupdated DateTime('America/New_York')
    )
    ENGINE = ReplacingMergeTree(lastupdated)
    ORDER BY (ticker, period_end_date, metric, vendor)
    """,
    """
    CREATE TABLE sf1
    (
        ticker String, dimension String, calendardate Date, date Date, reportperiod Date,
        lastupdated DateTime
    )
    ENGINE = ReplacingMergeTree(lastupdated)
    ORDER BY (ticker, date, dimension, reportperiod)
    """,
    """
    CREATE TABLE screener_price_tech_daily
    (ticker String, date Date, lastupdated DateTime DEFAULT now())
    ENGINE = ReplacingMergeTree(lastupdated)
    ORDER BY (ticker, date)
    """,
]
SESSIONS = [date(2024, 1, d) for d in range(2, 32) if date(2024, 1, d).weekday() < 5]

CONSENSUS_COLUMNS = ["ticker", "asof_date", "vendor", "metric", "periodicity", "relative_period", "period_end_date", "mean"]
CONSENSUS_ROWS = [
    # AAA: Q4 2023 is the current quarter in two weekly snapshots, then rolls off on 2024-01-21.
    ("AAA", date(2024, 1, 7), "zacks_dolt", "eps", "Q", 0, date(2023, 12, 31), 1.0),
    ("AAA", date(2024, 1, 14), "zacks_dolt", "eps", "Q", 0, date(2023, 12, 31), 1.1),
    ("AAA", date(2024, 1, 21), "zacks_dolt", "eps", "Q", 0, date(2024, 3, 31), 1.2),
    # BBB: Q4 2023 is current in the only snapshot it has.
    ("BBB", date(2024, 1, 7), "zacks_dolt", "eps", "Q", 0, date(2023, 12, 31), 2.0),
]
ACTUAL_COLUMNS = ["ticker", "period_end_date", "metric", "vendor", "reported", "estimate_at_print"]
ACTUAL_ROWS = [
    ("AAA", date(2023, 12, 31), "eps", "zacks_dolt", 1.2, 1.1),
    ("AAA", date(2023, 12, 31), "sales", "zacks_dolt", 100.0, 95.0),
    ("BBB", date(2023, 12, 31), "eps", "zacks_dolt", 2.1, 2.0),
    ("CCC", date(2015, 12, 31), "eps", "zacks_dolt", 0.5, 0.4),
    ("DDD", date(2023, 12, 31), "eps", "zacks_dolt", 3.0, 2.9),
]
SF1_COLUMNS = ["ticker", "dimension", "calendardate", "date", "reportperiod"]
SF1_ROWS = [
    ("AAA", "ARQ", date(2023, 12, 31), date(2024, 2, 1), date(2023, 12, 31)),
    # MR dimensions carry reportperiod as date and must not count as a filing.
    ("AAA", "MRQ", date(2023, 12, 31), date(2023, 12, 31), date(2023, 12, 31)),
    ("BBB", "ARQ", date(2023, 12, 31), date(2024, 1, 10), date(2023, 12, 31)),
    ("DDD", "ARQ", date(2023, 12, 31), date(2024, 2, 15), date(2023, 12, 31)),
]


def _end_of(day: date):
    return (day.isoformat(), "23:59:59.999")


@pytest.fixture(scope="module")
def migrated(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("Use --sigmarail-clickhouse to run ClickHouse migration tests")
    # The service fixture can hand over the port a moment before ClickHouse accepts queries.
    deadline = time.monotonic() + 60
    while True:
        try:
            admin = clickhouse_connect.get_client(
                host=sigmarail_clickhouse_service["host"],
                port=int(sigmarail_clickhouse_service["http_port"]),
                username="default",
                password="",
            )
            break
        except OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
    admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")
    admin.command(f"CREATE DATABASE {DATABASE}")
    client = clickhouse_connect.get_client(
        host=sigmarail_clickhouse_service["host"],
        port=int(sigmarail_clickhouse_service["http_port"]),
        username="default",
        password="",
        database=DATABASE,
    )
    try:
        for ddl in LEGACY_TABLES:
            client.command(ddl)
        # The ticker gate the module's transform reads (ADR 0135): AAA and BBB are common stock.
        client.command(raw_table_ddl("tickers"))
        client.insert("tickers", [("stocks", "P_" + t, t, "Domestic Common Stock") for t in ("AAA", "BBB")],
                      column_names=["table", "permaticker", "ticker", "category"])
        install_gate(client)
        # Module tables and the module's transform view, as sigmarail-schema installs them.
        for name in sorted(p.name for p in MODULE.glob("*.sql")):
            for statement in split_sql_statements((MODULE / name).read_text(encoding="utf-8")):
                client.command(statement)
        client.insert("screener_price_tech_daily", [(t, d) for t in ("AAA", "BBB") for d in SESSIONS], column_names=["ticker", "date"])
        client.insert("analyst_consensus_asof", CONSENSUS_ROWS, column_names=CONSENSUS_COLUMNS)
        client.insert("analyst_actuals", ACTUAL_ROWS, column_names=ACTUAL_COLUMNS)
        client.insert("sf1", SF1_ROWS, column_names=SF1_COLUMNS)
        for statement in split_sql_statements(MIGRATION.read_text(encoding="utf-8")):
            client.command(statement)
        yield client
    finally:
        client.close()
        admin.command(f"DROP DATABASE IF EXISTS {DATABASE}")
        admin.close()


def _available(client, table, key_sql):
    rows = client.query(
        f"SELECT {key_sql}, toString(toDate(available_at)), formatDateTime(available_at, '%H:%i:%s.%f')"
        f" FROM {table} FINAL ORDER BY ALL"
    ).result_rows
    return {tuple(r[:-2]): (r[-2], r[-1][:12]) for r in rows}


def test_every_legacy_row_is_copied(migrated):
    assert migrated.query("SELECT count() FROM ext_analyst_estimates_analyst_consensus_asof FINAL").result_rows[0][0] == len(CONSENSUS_ROWS)
    assert migrated.query("SELECT count() FROM ext_analyst_estimates_analyst_actuals FINAL").result_rows[0][0] == len(ACTUAL_ROWS)


def test_consensus_is_available_at_the_end_of_its_snapshot_date(migrated):
    got = _available(migrated, "ext_analyst_estimates_analyst_consensus_asof", "ticker, toString(asof_date)")
    assert got == {(t, d.isoformat()): _end_of(d) for t, d, *_ in CONSENSUS_ROWS}


def test_actuals_use_the_earlier_of_consensus_roll_and_filing(migrated):
    got = _available(migrated, "ext_analyst_estimates_analyst_actuals", "ticker, metric")
    got.pop(("CCC", "eps"))
    assert got == {
        # Rolled off on 2024-01-21, before the 2024-02-01 filing; both metrics share the quarter.
        ("AAA", "eps"): _end_of(date(2024, 1, 21)),
        ("AAA", "sales"): _end_of(date(2024, 1, 21)),
        # No later snapshot (2024-01-14 fallback), filed earlier on 2024-01-10.
        ("BBB", "eps"): _end_of(date(2024, 1, 10)),
        # Filing only.
        ("DDD", "eps"): _end_of(date(2024, 2, 15)),
    }
    # Neither source: keeps the zero default that projections treat as unavailable.
    assert migrated.query(
        "SELECT toUnixTimestamp64Milli(available_at) FROM ext_analyst_estimates_analyst_actuals FINAL WHERE ticker = 'CCC'"
    ).result_rows == [(0,)]


def test_running_again_adds_no_rows(migrated):
    for statement in split_sql_statements(MIGRATION.read_text(encoding="utf-8")):
        migrated.command(statement)
    assert migrated.query("SELECT count() FROM ext_analyst_estimates_analyst_actuals FINAL").result_rows[0][0] == len(ACTUAL_ROWS)
    assert migrated.query("SELECT count() FROM ext_analyst_estimates_analyst_consensus_asof FINAL").result_rows[0][0] == len(CONSENSUS_ROWS)


def test_transform_projects_estimates_by_release_time(migrated):
    columns = ", ".join(
        r[0] for r in migrated.query(
            "SELECT name FROM system.columns WHERE database = currentDatabase()"
            " AND table = 'ext_analyst_estimates_screener_estimates_daily' AND name != 'build_id' ORDER BY position"
        ).result_rows
    )  # build_id is written by the populate, not the view (ADR 0068 rule 10)
    migrated.command(
        f"INSERT INTO ext_analyst_estimates_screener_estimates_daily ({columns}) SELECT {columns}"
        " FROM xform_screener_estimates_daily(chunk_start_date = '2024-01-01', chunk_end_date = '2024-01-31')"
    )
    rows = migrated.query(
        "SELECT ticker, toString(date), eps_cq_mean, eps_last_reported"
        " FROM ext_analyst_estimates_screener_estimates_daily FINAL"
    ).result_rows
    got = {(t, d): (mean, reported) for t, d, mean, reported in rows}
    assert len(got) == 2 * len(SESSIONS)
    # Before the first snapshot, nothing is known.
    assert got[("AAA", "2024-01-05")] == (0.0, 0.0)
    # The Sunday 2024-01-07 snapshot counts from Monday's close.
    assert got[("AAA", "2024-01-08")] == (1.0, 0.0)
    # The Q4 actual is known once the quarter rolls off on Sunday 2024-01-21.
    assert got[("AAA", "2024-01-19")] == (1.1, 0.0)
    assert got[("AAA", "2024-01-22")] == (1.2, 1.2)
    # BBB's actual is known from its 2024-01-10 filing.
    assert got[("BBB", "2024-01-10")] == (2.0, 0.0)
    assert got[("BBB", "2024-01-11")] == (2.0, 2.1)
