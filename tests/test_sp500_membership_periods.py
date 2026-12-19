"""``sp500_membership_periods`` and its weekly reader (ADR 0023 rule 1, ADR 0130).

The view turns the ``sp500`` add and remove events into one period per add:

* a removal ends the period the day before it (the last member day);
* a re-add without a removal ends the earlier period the day before the re-add;
* a current member's end is unknown (NULL), never a far-future date (principles 3-4).

The server runs with ``join_use_nulls = 0``, as ``clickhouse local`` does here, so an unmatched
join gives a default date and not NULL. The view must not depend on that.

``broad_market_breadth_weekly`` counts a member on each Monday from its start through its last
member day, and every current member. The SQL runs in ``clickhouse local`` (no server); the
expected values are worked by hand below.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

#: (date, action, ticker). CUR stays in; OUT leaves on Tuesday 2020-03-03; BACK leaves on
#: 2020-02-03 and is re-added on 2020-04-06; SWAP is re-added on 2020-03-02 with no removal
#: between. The 'current' row is a snapshot row, not an event, and is ignored.
EVENTS = [
    ("2020-01-06", "added", "CUR"),
    ("2020-01-06", "added", "OUT"),
    ("2020-01-06", "added", "BACK"),
    ("2020-01-06", "added", "SWAP"),
    ("2020-02-03", "removed", "BACK"),
    ("2020-03-02", "added", "SWAP"),
    ("2020-03-03", "removed", "OUT"),
    ("2020-04-06", "added", "BACK"),
    ("2020-06-01", "current", "OUT"),
]

PERIODS = [
    ("BACK", "2020-01-06", "2020-02-02"),
    ("BACK", "2020-04-06", None),
    ("CUR", "2020-01-06", None),
    ("OUT", "2020-01-06", "2020-03-02"),
    ("SWAP", "2020-01-06", "2020-03-01"),
    ("SWAP", "2020-03-02", None),
]


def _ddl(path: str, table: str) -> str:
    statements = split_sql_statements((SCHEMA / path).read_text())
    found = [s for s in statements if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {table}\s*$", s)]
    assert len(found) == 1, table
    return found[0] + ";\n"


def _membership_world() -> str:
    sql = _ddl("01-schema-data-tables.sql", "sp500")
    sql += (SCHEMA / "21-schema-sp500_membership_periods.sql").read_text() + "\n"
    sql += "INSERT INTO sp500 (date, action, ticker) VALUES " + ",".join(
        f"('{d}','{a}','{t}')" for d, a, t in EVENTS) + ";\n"
    spec = parse_transform((SCHEMA / "21-schema-sp500_membership_periods.sql").read_text())
    return sql + chunk_insert_sql(spec, {}) + ";\n"


def _run(script: str) -> list[list[str]]:
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script, capture_output=True,
                         text=True, timeout=300, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return [line.split("\t") for line in out.stdout.strip().splitlines()]


def test_periods_end_the_day_before_a_removal_or_readd_and_stay_open_while_current():
    rows = _run(_membership_world() + "SELECT ticker, toString(member_start_date), "
                "ifNull(toString(member_end_date), 'NULL'), toTypeName(member_end_date) "
                "FROM sp500_membership_periods FINAL ORDER BY ticker, member_start_date FORMAT TSV;\n")
    assert [(t, s, None if e == "NULL" else e) for t, s, e, _ in rows] == PERIODS
    assert {kind for *_, kind in rows} == {"Nullable(Date)"}


#: Weekly closes against the 40-week SMA: CUR and BACK above it, OUT and SWAP below.
ABOVE = {"CUR": True, "OUT": False, "BACK": True, "SWAP": False}
MONDAYS = ["2020-01-27", "2020-02-03", "2020-03-02", "2020-03-09", "2020-04-06"]
#: Members by Monday, worked from PERIODS:
#: 01-27 all four (2 above of 4); 02-03 BACK out since 02-02 (1 of 3); 03-02 OUT's last member
#: day, SWAP's second period starts (1 of 3); 03-09 OUT out (1 of 2); 04-06 BACK back (2 of 3).
WANT = {"2020-01-27": 50.0, "2020-02-03": 100 / 3, "2020-03-02": 100 / 3, "2020-03-09": 50.0,
        "2020-04-06": 200 / 3}


def _sessions(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def test_weekly_breadth_counts_the_last_member_day_and_current_members():
    sql = _membership_world()
    sql += _ddl("04-schema-weekly-metrics.sql", "weekly_metrics")
    sql += split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[0] + ";\n"
    sql += (SCHEMA / "56-schema-broad-market-breadth-weekly.sql").read_text() + "\n"
    sql += "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(
        f"('{d}',{i + 1})" for i, d in enumerate(_sessions(date(2020, 1, 1), date(2020, 6, 30)))) + ";\n"
    sql += "INSERT INTO weekly_metrics (ticker, date, close, sma40w) VALUES " + ",".join(
        f"('{t}','{m}',{110 if up else 90},100)" for m in MONDAYS for t, up in ABOVE.items()) + ";\n"
    spec = parse_transform((SCHEMA / "56-schema-broad-market-breadth-weekly.sql").read_text())
    sql += chunk_insert_sql(spec, {"chunk_start_date": "2020-01-01", "chunk_end_date": "2020-06-30"}) + ";\n"
    rows = _run(sql + "SELECT toString(date), pct_sp500_above_sma40w FROM broad_market_breadth_weekly FINAL "
                "ORDER BY date FORMAT TSV;\n")
    got = {d: float(v) for d, v in rows}
    assert sorted(got) == MONDAYS
    for monday in MONDAYS:
        assert got[monday] == pytest.approx(WANT[monday], rel=1e-12), monday
