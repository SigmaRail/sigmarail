"""``screener_price_tech_daily`` (176) takes its stage from ``stage_analysis`` (ADR 0138 rule 7).

The transform's own SELECT runs over synthetic rows: two tickers with a ``daily_metrics`` row on
each of three sessions. ``stage_analysis`` holds a row per session for one of them, two rows for one
of those sessions (an older and a newer write), and no row for the other ticker.

The SQL runs in ``clickhouse local`` when the binary is installed; CI's integration job runs the
same checks on its managed ClickHouse.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from functools import lru_cache

import pytest

from sigmarail.sql_script import split_sql_statements
from tests.support.ticker_gate import gate_sql, gate_write_sql
from tests.test_weekly_ema_fold import SCHEMA, _chunk, _work

SCREENER = SCHEMA / "176-schema-screener_price_tech_daily.sql"
TABLES = {
    "tickers": "01-schema-data-tables.sql",
    "daily": "01-schema-data-tables.sql",
    "daily_prices": "007-schema-daily_prices.sql",
    "daily_metrics": "02-schema-daily_metrics.sql",
    "daily_metrics_derived": "03-schema-daily_metrics_derived.sql",
    "ema_daily": "212-schema-ema_daily.sql",
    "ticker_classification_daily": "205-schema-ticker_classification_daily.sql",
    "relative_strength": "50-schema-relative_strength.sql",
    "industry_group_strength": "55-schema-industry-group-strength.sql",
    "minervini_trend_template": "68-schema-minervini-trend-template.sql",
    "stage_analysis": "83-schema-stage_analysis.sql",
}
STAGED, BARE = "STAGED", "BARE"
DAYS = ("2024-03-13", "2024-03-14", "2024-03-15")  # Wednesday to Friday
#: (session, stage code, weeks in the stage, written at). Friday has an older write that a newer replaced.
STAGE_ROWS = (
    ("2024-03-13", "2A", 3, "2024-03-16 00:00:00"),
    ("2024-03-14", "2A", None, "2024-03-16 00:00:00"),
    ("2024-03-15", "1B", 7, "2024-03-16 00:00:00"),
    ("2024-03-15", "2B", 4, "2024-03-17 00:00:00"),
)
READ = ("SELECT ticker, toString(date), ifNull(stage_code, 'NULL'), ifNull(toString(stage_duration), 'NULL'), "
        "toString(close) FROM screener_price_tech_daily FINAL ORDER BY ticker, date")


def _table(name: str, file: str) -> str:
    found = [s for s in split_sql_statements((SCHEMA / file).read_text())
             if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {name}\s*$", s)]
    assert len(found) == 1, (name, file)
    return found[0]


def _script() -> str:
    sql = _work((STAGED, BARE)) + ";\n".join(_table(n, f) for n, f in TABLES.items()) + ";\n"
    sql += gate_sql(admit_all=True) + SCREENER.read_text() + "\n"  # its table, then its transform view
    sql += ("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
            f"('SEP','1','{STAGED}',now()),('SEP','2','{BARE}',now());\n")
    sql += gate_write_sql()
    sql += "INSERT INTO daily_metrics (ticker,date,close) VALUES " + ",".join(
        f"('{t}','{d}',{close})" for t, close in ((STAGED, 10), (BARE, 20)) for d in DAYS) + ";\n"
    sql += "INSERT INTO stage_analysis (ticker,date,stage_code,stage_duration,lastupdated) VALUES " + ",".join(
        f"('{STAGED}','{d}','{code}',{'NULL' if weeks is None else weeks},'{written}')"
        for d, code, weeks, written in STAGE_ROWS) + ";\n"
    return sql + _chunk(SCREENER, DAYS[0], DAYS[-1])


def _run_local(script: str):
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script + READ + " FORMAT TSV;\n",
                         capture_output=True, text=True, timeout=300, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return [tuple(line.split("\t")) for line in out.stdout.strip().splitlines()]


def _run_server(script: str):
    import clickhouse_connect

    connection = {"host": os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"], "username": "default", "password": "",
                  "port": int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])}
    database = "t1382_screener_stage"
    admin = clickhouse_connect.get_client(**connection)
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(**connection, database=database)
        for statement in split_sql_statements(script):
            client.command(statement)
        rows = [tuple(r) for r in client.query(READ).result_rows]
        client.close()
        return rows
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


@lru_cache(maxsize=None)
def _rows(run):
    return run(_script())


def check_one_row_for_each_session_with_the_stage_or_unknown(run):
    # BARE has no stage row: one row a session, stage and weeks unknown, its own close kept.
    # STAGED: Wednesday 2A in its 3rd week; Thursday 2A with unknown weeks; Friday the newer write,
    # 2B in its 4th week, and one row, not two.
    assert _rows(run) == [
        (BARE, "2024-03-13", "NULL", "NULL", "20"),
        (BARE, "2024-03-14", "NULL", "NULL", "20"),
        (BARE, "2024-03-15", "NULL", "NULL", "20"),
        (STAGED, "2024-03-13", "2A", "3", "10"),
        (STAGED, "2024-03-14", "2A", "NULL", "10"),
        (STAGED, "2024-03-15", "2B", "4", "10"),
    ]


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
def test_the_screener_stage_in_clickhouse_local():
    check_one_row_for_each_session_with_the_stage_or_unknown(_run_local)


@pytest.mark.integration
def test_the_screener_stage_on_the_test_clickhouse(global_client):
    check_one_row_for_each_session_with_the_stage_or_unknown(_run_server)
