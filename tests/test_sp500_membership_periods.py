"""``sp500_membership_periods`` and its weekly reader (ADR 0023 rule 1, ADR 0130).

Membership on a date D is the latest membership list on or before D (quarter-end
'historical' rows, then the daily 'current' rows) with the 'added' and 'removed' events
dated after that list, up to and including D, applied to it. Each run of member dates is
one period:

* a removal ends the period the day before it (the last member day);
* a ticker on a list with no add recorded starts on that list's date;
* a ticker dropped by a list with no removal recorded ends the day before that list;
* a ticker still a member on the latest date has an unknown end (NULL, principles 3-4);
* events before the first list open no period (membership there is unknown).

The server runs with ``join_use_nulls = 0``, as ``clickhouse local`` does here, so an
unmatched join gives a default date and not NULL. The view must not depend on that.

``broad_market_breadth_weekly`` counts a member on each Monday from its start through its
last member day, and every current member. The SQL runs in ``clickhouse local`` (no
server); the expected values are worked by hand below.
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

#: Quarter-end lists, then daily lists from 2020-07-08.
LISTS = {
    ("2020-03-31", "historical"): ["CUR", "OUT", "BACK", "GONE", "MISS"],
    ("2020-06-30", "historical"): ["CUR", "BACK", "NEW", "GONE"],
    # A quarter-end list on a date that also has a daily list: the daily list is used.
    ("2020-09-30", "historical"): ["CUR", "BACK", "NEW", "LATE", "STALE"],
    ("2020-07-08", "current"): ["CUR", "BACK", "NEW", "LATE"],
    ("2020-09-30", "current"): ["CUR", "BACK", "NEW", "LATE"],
}

#: (date, action, ticker). CUR has no events (a member from before the history).
#: OUT leaves on Monday 2020-05-04 (between lists). BACK leaves on 2020-04-06 and is re-added
#: on 2020-05-11. NEW is added between lists. MISS is dropped by the 06-30 list with no
#: removal recorded. LATE is added after the last quarter-end list and before the first
#: daily list; GONE is removed then. PRE's events are all before the first list.
EVENTS = [
    ("2019-01-02", "added", "PRE"),
    ("2019-06-03", "removed", "PRE"),
    ("2020-03-31", "added", "OUT"),  # on a list's date: already in that list
    ("2020-04-06", "removed", "BACK"),
    ("2020-04-14", "added", "NEW"),
    ("2020-05-04", "removed", "OUT"),
    ("2020-05-11", "added", "BACK"),
    ("2020-07-06", "added", "LATE"),
    ("2020-07-07", "removed", "GONE"),
]

PERIODS = [
    ("BACK", "2020-03-31", "2020-04-05"),
    ("BACK", "2020-05-11", None),
    ("CUR", "2020-03-31", None),
    ("GONE", "2020-03-31", "2020-07-06"),
    ("LATE", "2020-07-06", None),
    ("MISS", "2020-03-31", "2020-06-29"),
    ("NEW", "2020-04-14", None),
    ("OUT", "2020-03-31", "2020-05-03"),
]


def _ddl(path: str, table: str) -> str:
    statements = split_sql_statements((SCHEMA / path).read_text())
    found = [s for s in statements if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {table}\s*$", s)]
    assert len(found) == 1, table
    return found[0] + ";\n"


def _membership_world() -> str:
    sql = _ddl("01-schema-data-tables.sql", "sp500")
    sql += (SCHEMA / "21-schema-sp500_membership_periods.sql").read_text() + "\n"
    rows = EVENTS + [(d, a, t) for (d, a), tickers in LISTS.items() for t in tickers]
    sql += "INSERT INTO sp500 (date, action, ticker) VALUES " + ",".join(
        f"('{d}','{a}','{t}')" for d, a, t in rows) + ";\n"
    spec = parse_transform((SCHEMA / "21-schema-sp500_membership_periods.sql").read_text())
    return sql + chunk_insert_sql(spec, {}) + ";\n"


def _run(script: str) -> list[list[str]]:
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script, capture_output=True,
                         text=True, timeout=300, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return [line.split("\t") for line in out.stdout.strip().splitlines()]


def test_periods_follow_the_latest_list_and_the_events_after_it():
    rows = _run(_membership_world() + "SELECT ticker, toString(member_start_date), "
                "ifNull(toString(member_end_date), 'NULL'), toTypeName(member_end_date) "
                "FROM sp500_membership_periods FINAL ORDER BY ticker, member_start_date FORMAT TSV;\n")
    assert [(t, s, None if e == "NULL" else e) for t, s, e, _ in rows] == PERIODS
    assert {kind for *_, kind in rows} == {"Nullable(Date)"}


#: Periods written straight into the table for the weekly reader: OUT's last member day is
#: Monday 2020-03-02; BACK is out from 2020-02-03 to 2020-04-05; SWAP's first period ends the
#: day before its second starts; CUR and the second BACK and SWAP periods are current.
WEEKLY_PERIODS = [
    ("BACK", "2020-01-06", "2020-02-02"),
    ("BACK", "2020-04-06", None),
    ("CUR", "2020-01-06", None),
    ("OUT", "2020-01-06", "2020-03-02"),
    ("SWAP", "2020-01-06", "2020-03-01"),
    ("SWAP", "2020-03-02", None),
]
#: Weekly closes against the 40-week SMA: CUR and BACK above it, OUT and SWAP below.
ABOVE = {"CUR": True, "OUT": False, "BACK": True, "SWAP": False}
MONDAYS = ["2020-01-27", "2020-02-03", "2020-03-02", "2020-03-09", "2020-04-06"]
#: Members by Monday, worked from WEEKLY_PERIODS:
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
    sql = split_sql_statements((SCHEMA / "21-schema-sp500_membership_periods.sql").read_text())[0] + ";\n"
    sql += "INSERT INTO sp500_membership_periods (ticker, member_start_date, member_end_date) VALUES " + ",".join(
        f"('{t}','{s}',{'NULL' if e is None else repr(e)})" for t, s, e in WEEKLY_PERIODS) + ";\n"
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
