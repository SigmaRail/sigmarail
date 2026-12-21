"""The daily_prices spine keeps every SEP and SFP row of an admitted ticker outside its shell
window (ADR 0024 rule 2, as ADR 0135 rule 1 amends it), on synthetic rows."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.support.ticker_gate import gate_sql, gate_write_sql

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
VIEW_FILE = SCHEMA / "007-schema-daily_prices.sql"
WORK_FILE = SCHEMA / "000-schema-lineage_work.sql"
ALL = ("AAA", "NOLB", "FUND", "DUAL", "ETFX", "OLDF", "WRNT", "SHEL", "MRGD")
# The view reads its tickers from the populate's work table (ADR 0127): one chunk, numbered 1.
WORK_ARGS = "work_build='t', work_target='daily_prices', work_round=1, work_chunk=1, work_parts=1, work_part=0"

_SYNTHETIC = """
CREATE TABLE tickers (ticker String, `table` String, category String, siccode String, lastupdated DateTime)
  ENGINE=ReplacingMergeTree(lastupdated) ORDER BY (`table`, ticker);
CREATE TABLE sep (ticker String, date Date, open Nullable(Float64), high Nullable(Float64), low Nullable(Float64),
  close Nullable(Float64), volume Nullable(Float64), closeadj Nullable(Float64), closeunadj Nullable(Float64),
  lastupdated DateTime) ENGINE=ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE sfp AS sep;
-- AAA: a listed stock. NOLB: SEP rows, no TICKERS row (a delisting the vendor
-- dropped from TICKERS). FUND: a fund in both tables on the same dates. DUAL:
-- a stock in both tables on the same dates. ETFX: SFP rows, no TICKERS row.
-- OLDF: a fund whose old SEP rows predate its SFP rows. WRNT: a warrant. SHEL: a
-- blank-check company (siccode stored as 6770.0). MRGD: listed on 2 March, merged on
-- 4 March, so its shell window is 2 and 3 March.
INSERT INTO tickers VALUES ('AAA','SEP','Domestic Common Stock','3571',now()),('FUND','SFP','ETF','',now()),
  ('DUAL','SEP','Domestic Common Stock','3571',now()),('OLDF','SFP','ETF','',now()),
  ('WRNT','SEP','Domestic Common Stock Warrant','',now()),('SHEL','SEP','Domestic Common Stock','6770.0',now()),
  ('MRGD','SEP','Domestic Common Stock','7372',now());
INSERT INTO actions (date, action, ticker) VALUES ('2024-03-02','listed','MRGD'),('2024-03-04','spacmerger','MRGD');
INSERT INTO sep SELECT t, toDate('2024-03-01') + n, 1, 1, 1, c, 100, c, c, now()
  FROM (SELECT arrayJoin([('AAA', 10.0), ('NOLB', 20.0), ('FUND', 30.0), ('DUAL', 40.0), ('WRNT', 70.0),
                          ('SHEL', 80.0), ('MRGD', 90.0)]) AS x, x.1 AS t, x.2 AS c) AS v
  CROSS JOIN (SELECT number AS n FROM numbers(5)) AS d;
INSERT INTO sfp SELECT t, toDate('2024-03-01') + n, 1, 1, 1, c, 100, c, c, now()
  FROM (SELECT arrayJoin([('FUND', 31.0), ('DUAL', 41.0), ('ETFX', 50.0)]) AS x, x.1 AS t, x.2 AS c) AS v
  CROSS JOIN (SELECT number AS n FROM numbers(5)) AS d;
INSERT INTO sep SELECT 'OLDF', toDate('2024-02-01') + number, 1, 1, 1, 60, 100, 60, 60, now() FROM numbers(3);
INSERT INTO sfp SELECT 'OLDF', toDate('2024-03-01') + number, 1, 1, 1, 61, 100, 61, 61, now() FROM numbers(3);
"""


def _world() -> str:
    """The synthetic tables, with the gate's mapping version 2 over them, stored as a run stores it."""
    head, rows = _SYNTHETIC.split("-- AAA:", 1)
    return head + gate_sql() + "-- AAA:" + rows + gate_write_sql()


def _view_sql() -> str:
    text = VIEW_FILE.read_text()
    return text[text.index("CREATE VIEW"):]


def _work(tickers) -> str:
    """The work table, and the chunk that names ``tickers``."""
    values = ", ".join(
        f"('t', 'daily_prices', 1, 1, '{t}', '2024-01-01', '2024-12-31', 'test', '2024-01-01', '2024-12-31')"
        for t in tickers
    )
    return (
        WORK_FILE.read_text() + "\nINSERT INTO lineage_work (build_id, target, round, chunk_no, ticker, "
        f"period_start, period_end, cause, chunk_start, chunk_end) VALUES {values};\n"
    )


def _spine(tickers=ALL) -> dict:
    query = (
        _world() + _work(tickers) + _view_sql() + "\n"
        "SELECT ticker, source_table, count(), min(close), max(close) FROM xform_daily_prices("
        "chunk_start_date='2024-01-01', chunk_end_date='2024-12-31', " + WORK_ARGS + ") "
        "GROUP BY ticker, source_table ORDER BY ticker, source_table FORMAT TSV;"
    )
    out = subprocess.run(
        ["clickhouse", "local", "--multiquery", "--query", query],
        capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, check=True,
    ).stdout
    return {(r.split("\t")[0], r.split("\t")[1]): r.split("\t")[2:] for r in out.strip().splitlines()}


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
def test_the_spine_keeps_every_row_of_an_admitted_ticker_outside_its_shell_window():
    rows = _spine()
    assert set(rows) == {("AAA", "SEP"), ("FUND", "SFP"), ("DUAL", "SEP"), ("OLDF", "SEP"),
                         ("OLDF", "SFP"), ("MRGD", "SEP")}
    assert rows[("AAA", "SEP")] == ["5", "10", "10"]
    # No ticker-list row (NOLB, ETFX), a warrant (WRNT), a blank-check company (SHEL): held out.
    # MRGD keeps 1, 4 and 5 March; 2 and 3 March are its shell window.
    assert rows[("MRGD", "SEP")] == ["3", "90", "90"]
    # A key in both tables: the funds label selects SFP, otherwise SEP wins.
    assert rows[("FUND", "SFP")] == ["5", "31", "31"] and ("FUND", "SEP") not in rows
    assert rows[("DUAL", "SEP")] == ["5", "40", "40"] and ("DUAL", "SFP") not in rows
    # Only keys in both tables are decided by label: a fund's older SEP-only rows stay.
    assert rows[("OLDF", "SEP")] == ["3", "60", "60"]
    assert rows[("OLDF", "SFP")] == ["3", "61", "61"]


@_needs_local
def test_a_chunk_of_some_tickers_keeps_the_same_routing():
    rows = _spine(("FUND", "NOLB", "MRGD"))
    assert rows == {("FUND", "SFP"): ["5", "31", "31"], ("MRGD", "SEP"): ["3", "90", "90"]}


@pytest.mark.integration
def test_the_spine_view_on_the_test_clickhouse(global_client):
    import os

    import clickhouse_connect
    from sigmarail.sql_script import split_sql_statements

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t75_daily_prices_spine"
    admin = clickhouse_connect.get_client(host=host, port=port, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(host=host, port=port, username="default", password="", database=database)
        for statement in split_sql_statements(_world() + _work(ALL) + _view_sql()):
            client.command(statement)
        rows = client.query(
            "SELECT ticker, source_table, count() FROM xform_daily_prices(chunk_start_date='2024-01-01', "
            "chunk_end_date='2024-12-31', " + WORK_ARGS + ") GROUP BY ticker, source_table"
        ).result_rows
        client.close()
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()
    assert {(t, s): n for t, s, n in rows} == {
        ("AAA", "SEP"): 5, ("FUND", "SFP"): 5, ("DUAL", "SEP"): 5, ("OLDF", "SEP"): 3,
        ("OLDF", "SFP"): 3, ("MRGD", "SEP"): 3,
    }
