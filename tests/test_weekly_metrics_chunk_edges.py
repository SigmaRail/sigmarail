"""weekly_metrics writes whole weeks when a chunk ends mid-week (#487).

Runs the real ``xform_weekly_metrics`` view in ``clickhouse local`` on synthetic
prices. A chunk ending on Wednesday 31 July 2024 writes the week of Monday 29
July; that row must come from the whole week, not from the sessions up to the
chunk's end.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCHEMA = ROOT / "src/sigmarail/sql/schema/04-schema-weekly-metrics.sql"
CLICKHOUSE = shutil.which("clickhouse")

PRICE_COLUMNS = """
    ticker String,
    date Date,
    open Nullable(Float64),
    high Nullable(Float64),
    low Nullable(Float64),
    close Nullable(Float64),
    volume Nullable(Float64),
    closeadj Nullable(Float64),
    lastupdated DateTime
"""

SOURCES = f"""
CREATE TABLE sep ({PRICE_COLUMNS}) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE sfp ({PRICE_COLUMNS}) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE tickers (ticker String, `table` String, lastupdated DateTime)
    ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (`table`, ticker);
CREATE TABLE daily_price_sequence (date Date, lastupdated DateTime)
    ENGINE = ReplacingMergeTree(lastupdated) ORDER BY date;
"""

# Weekdays 1 July - 9 August 2024 (no holidays matter here). Each session's
# close is its day of the month, its high the close + 1, its low the close - 1
# and its volume 100, so a week's aggregate shows which sessions it read.
DATA = """
INSERT INTO tickers VALUES ('AAA', 'SEP', '2024-01-01 00:00:00');
INSERT INTO daily_price_sequence
SELECT d, '2024-01-01 00:00:00'
FROM (SELECT toDate('2024-07-01') + number AS d FROM numbers(40))
WHERE toDayOfWeek(d) <= 5;
INSERT INTO sep
SELECT 'AAA', d, toDayOfMonth(d), toDayOfMonth(d) + 1, toDayOfMonth(d) - 1,
       toDayOfMonth(d), 100, toDayOfMonth(d), '2024-01-01 00:00:00'
FROM (SELECT toDate('2024-07-01') + number AS d FROM numbers(40))
WHERE toDayOfWeek(d) <= 5;
"""


def _week_of_29_july(chunk_start: str, chunk_end: str) -> list[str]:
    query = f"""
{SOURCES}
{SCHEMA.read_text(encoding="utf-8")}
{DATA}
SELECT toString(date), open, high, low, close, volume
FROM xform_weekly_metrics(
    chunk_start_date = '{chunk_start}', chunk_end_date = '{chunk_end}',
    scope_all = 1, scope_tickers = [''])
WHERE ticker = 'AAA' AND date = toDate('2024-07-29')
FORMAT TSV;
"""
    completed = subprocess.run(
        [
            CLICKHOUSE,
            "local",
            "--multiquery",
        ],
        input=query,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip().splitlines()


@pytest.mark.skipif(CLICKHOUSE is None, reason="clickhouse local is required to execute transform SQL")
def test_chunk_ending_mid_week_writes_the_whole_week():
    # The week of 29 July: Monday 29 to Friday 2 August.
    whole_week = ["2024-07-29\t29\t32\t0\t2\t500"]

    assert _week_of_29_july("2024-07-01", "2024-07-31") == whole_week
    # The next chunk, starting inside the same week, writes the same row.
    assert _week_of_29_july("2024-08-01", "2024-08-09") == whole_week
