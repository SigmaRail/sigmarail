"""``broad_market_breadth`` per universe (ADR 0023 rule 2, ADR 0130 rule 1; #1106, #467).

The view's own SQL runs over synthetic ``daily_metrics``, ``broad_market_constituents``,
``sp500_membership_periods`` and ``daily_price_sequence`` rows, the way the populate runs it:

* the counts of rule 2 per universe and session, against values worked by hand below: a ticker
  that joins the S&P 500 mid-period and one that leaves it, a ticker with a missing session and
  one with an unknown close;
* a change to any source row after a date leaves that date's row as it was (point in time);
* chunks give the same rows as one load: the 5-session averages read the sessions before the
  chunk (#467), and the first session of a chunk counts its moves from the session before.

The SQL runs in ``clickhouse local`` (no server), as ``test_sp500_membership_periods.py`` does.
"""
from __future__ import annotations

import math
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
VIEW = "54-schema-broad_market_breadth.sql"

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


def _sessions(n: int, start: date = date(2024, 1, 1)) -> list[date]:
    days, d = [], start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


S = _sessions(7)

#: closeadj per session S0..S6; None is no price row, "null" a row whose close is unknown.
CLOSES = {
    "A": [10, 11, 11, 10.5, 10.92, 10, 10],
    "B": [20, 20.8, 20, 20, 19.2, 19.2, 20],
    "C": [5, 5, 5.25, 5.04, 5.04, 5.3, 5],
    "D": [8, 8.4, 8.2, None, 8.5, 8.0, 8.1],
    "E": [30, 30, 30, 30, 30, "null", 30],
    "F": [50, 51, 49, 52, 54, 55, 53],
}
VOLUME = {"A": 100, "B": 200, "C": 300, "D": 400, "E": 500, "F": 600}
#: The broad market holds A..E on every session (D also on S3, when it has no price).
BROAD = ("A", "B", "C", "D", "E")
#: A is a member throughout, B leaves after S5, F joins on S4; C, D and E are never members.
SP500 = [("PA", "A", "2023-01-03", None), ("PB", "B", "2023-01-03", str(S[5])), ("PF", "F", str(S[4]), None)]

COUNTS = ("advancers", "decliners", "unchanged", "up_volume", "down_volume",
          "new_highs_52w", "new_lows_52w", "up4", "down4", "net_advances")

#: Worked by hand from CLOSES: moves are closeadj against the session before; a high or low is
#: the close against its running extreme, the session included (high = low = close here).
WANT = {
    "broad_market": {
        S[0]: (0, 0, 0, 0, 0, 5, 5, 0, 0, 0),
        S[1]: (3, 0, 2, 700, 0, 5, 2, 3, 0, 3),
        S[2]: (1, 2, 2, 300, 600, 3, 2, 1, 0, -1),
        S[3]: (0, 2, 2, 0, 400, 1, 2, 0, 2, -2),
        S[4]: (1, 1, 2, 100, 200, 2, 2, 1, 1, 0),
        S[5]: (1, 2, 1, 300, 500, 1, 3, 1, 2, -1),
        S[6]: (2, 1, 1, 600, 300, 1, 3, 1, 1, 1),
    },
    "sp500": {
        S[0]: (0, 0, 0, 0, 0, 2, 2, 0, 0, 0),
        S[1]: (2, 0, 0, 300, 0, 2, 0, 2, 0, 2),
        S[2]: (0, 1, 1, 0, 200, 1, 1, 0, 0, -1),
        S[3]: (0, 1, 1, 0, 100, 0, 1, 0, 1, -1),
        S[4]: (2, 1, 0, 700, 200, 1, 1, 1, 1, 1),
        S[5]: (1, 1, 1, 600, 100, 1, 2, 0, 1, 0),
        S[6]: (0, 1, 1, 0, 600, 0, 1, 0, 0, -1),
    },
}


def _ddl(path: str, table: str) -> str:
    statements = split_sql_statements((SCHEMA / path).read_text())
    found = [s for s in statements if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {table}\s*$", s)]
    assert len(found) == 1, table
    return found[0] + ";\n"


def _tables() -> str:
    return (_ddl("02-schema-daily_metrics.sql", "daily_metrics")
            + _ddl("06-schema-daily_price-sequence.sql", "daily_price_sequence")
            + _ddl("20-schema-broad_market_constituents.sql", "broad_market_constituents")
            + _ddl("21-schema-sp500_membership_periods.sql", "sp500_membership_periods"))


def _metric_rows(rows) -> str:
    """``rows``: (ticker, day, close, sma20d, sma50d, sma200d, high_52w, low_52w, volume)."""
    def v(x):
        return "NULL" if x is None else repr(float(x))
    values = ",".join(
        f"('{t}','{d}',{v(c)},{v(c)},{v(c)},{v(c)},{v(c)},{v(vol)},{v(s20)},{v(s50)},{v(s200)},{v(h)},{v(lo)})"
        for t, d, c, s20, s50, s200, h, lo, vol in rows)
    return ("INSERT INTO daily_metrics (ticker,date,`close`,closeadj,high,low,`open`,volume,sma20d,sma50d,"
            f"sma200d,high_52w,low_52w) VALUES {values};\n")


def _counts_world(closes=CLOSES, unknown_volume=frozenset()) -> str:
    """``unknown_volume``: (ticker, session index) pairs whose volume is unknown."""
    sql = _tables()
    sql += "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(
        f"('{d}',{i + 1})" for i, d in enumerate(S)) + ";\n"
    rows = []
    for t, series in closes.items():
        known = []
        for i, c in enumerate(series):
            if c is None:
                continue
            c = None if c == "null" else c
            if c is not None:
                known.append(c)
            hi = max(known) if c is not None else None
            lo = min(known) if c is not None else None
            rows.append((t, S[i], c, c, c, c, hi, lo, None if (t, i) in unknown_volume else VOLUME[t]))
    sql += _metric_rows(rows)
    sql += "INSERT INTO broad_market_constituents (date, ticker) VALUES " + ",".join(
        f"('{d}','{t}')" for d in S for t in BROAD) + ";\n"
    sql += "INSERT INTO sp500_membership_periods (permaticker, ticker, member_start_date, member_end_date) VALUES " + ",".join(
        f"('{p}','{t}','{s}',{'NULL' if e is None else repr(e)})" for p, t, s, e in SP500) + ";\n"
    return sql


def _breadth_table(view_sql: str) -> str:
    """The view file's own table and view (``view_sql``: the file's text)."""
    return view_sql + "\n"


def _chunk(view_sql: str, start: date, end: date) -> str:
    spec = parse_transform(view_sql)
    return chunk_insert_sql(spec, {"chunk_start_date": str(start), "chunk_end_date": str(end)}) + ";\n"


def _chunks(view_sql: str, days: list[date], size_days: int) -> str:
    sql, start = "", days[0]
    while start <= days[-1]:
        stop = min(start + timedelta(days=size_days - 1), days[-1])
        sql += _chunk(view_sql, start, stop)
        start = stop + timedelta(days=1)
    return sql


def _run(script: str) -> list[list[str]]:
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script, capture_output=True,
                         text=True, timeout=300, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return [line.split("\t") for line in out.stdout.strip().splitlines()]


def _view_sql() -> str:
    return (SCHEMA / VIEW).read_text()


READ_COUNTS = ("SELECT universe, toString(date), " + ", ".join(f"toString({c})" for c in COUNTS)
               + " FROM broad_market_breadth FINAL ORDER BY universe, date FORMAT TSV;\n")


def _counts(rows) -> dict:
    got: dict = {}
    for universe, day, *values in rows:
        got.setdefault(universe, {})[date.fromisoformat(day)] = tuple(
            float(x) if c.endswith("volume") else int(x) for c, x in zip(COUNTS, values))
    return got


def test_counts_per_universe_match_the_hand_worked_values():
    view = _view_sql()
    got = _counts(_run(_counts_world() + _breadth_table(view) + _chunk(view, S[0], S[-1]) + READ_COUNTS))
    assert got == {u: {d: tuple(float(x) if c.endswith("volume") else x for c, x in zip(COUNTS, row))
                       for d, row in days.items()} for u, days in WANT.items()}


def test_an_unknown_volume_leaves_its_side_unknown_and_the_counts_known():
    # C advances on S2 (5 to 5.25) with no known volume; B and D decline with theirs (200 + 400).
    view = _view_sql()
    rows = _run(_counts_world(unknown_volume={("C", 2)}) + _breadth_table(view) + _chunk(view, S[2], S[2])
                + "SELECT universe, advancers, decliners, toString(up_volume), toString(down_volume) "
                  "FROM broad_market_breadth FINAL ORDER BY universe FORMAT TSV;\n")
    assert rows == [["broad_market", "1", "2", "\\N", "600"], ["sp500", "0", "1", "0", "200"]]


def test_a_session_counts_its_moves_from_the_session_before_the_chunk():
    view = _view_sql()
    script = _counts_world() + _breadth_table(view)
    for d in S:
        script += _chunk(view, d, d)
    assert _counts(_run(script + READ_COUNTS)) == _counts(_run(
        _counts_world() + _breadth_table(view) + _chunk(view, S[0], S[-1]) + READ_COUNTS))


def test_a_later_source_change_leaves_earlier_rows_as_they_were():
    view = _view_sql()
    changed = {t: list(series[:4]) + [99.0, 1.0, 50.0] for t, series in CLOSES.items()}
    later = _counts_world(changed)
    # F also leaves the S&P 500 at once and a new member joins after S3.
    later += ("INSERT INTO sp500_membership_periods (permaticker, ticker, member_start_date, member_end_date) "
              f"VALUES ('PC','C','{S[4]}',NULL);\n")
    got = _counts(_run(later + _breadth_table(view) + _chunk(view, S[0], S[-1]) + READ_COUNTS))
    base = _counts(_run(_counts_world() + _breadth_table(view) + _chunk(view, S[0], S[-1]) + READ_COUNTS))
    for universe in WANT:
        assert {d: got[universe][d] for d in S[:4]} == {d: base[universe][d] for d in S[:4]}
        assert got[universe][S[4]] != base[universe][S[4]]


# --- the percentages and #467 -------------------------------------------------------------------

LONG = _sessions(60)
PCT = ("pct_near_52w_high", "pct_near_52w_low", "pct_above_sma20d", "pct_above_sma50d", "pct_above_sma200d",
       "pct_above_sma20d_sma5", "pct_above_sma50d_sma5", "pct_above_sma200d_sma5")


def _long_world() -> str:
    """Eight tickers over 60 sessions whose closes cross their averages; all are broad-market
    members, and four are S&P 500 members."""
    sql = _tables()
    sql += "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(
        f"('{d}',{i + 1})" for i, d in enumerate(LONG)) + ";\n"
    rows = []
    tickers = [f"T{k}" for k in range(8)]
    for k, t in enumerate(tickers):
        for i, d in enumerate(LONG):
            c = round(40 + 5 * math.sin(i / (3 + k)) + k, 4)
            rows.append((t, d, c, c + math.cos(i / 2 + k), c - 1 + math.sin(i + k), 40 + k,
                         c + 2 + math.sin(i / 5), c - 2 - math.cos(i / 4), 1000 + k))
    sql += _metric_rows(rows)
    sql += "INSERT INTO broad_market_constituents (date, ticker) VALUES " + ",".join(
        f"('{d}','{t}')" for d in LONG for t in tickers) + ";\n"
    sql += "INSERT INTO sp500_membership_periods (permaticker, ticker, member_start_date, member_end_date) VALUES " + ",".join(
        f"('P{t}','{t}','2023-01-03',NULL)" for t in tickers[:4]) + ";\n"
    return sql


READ_ALL = ("SELECT universe, toString(date), " + ", ".join(f"toString({c})" for c in PCT + COUNTS)
            + " FROM broad_market_breadth FINAL ORDER BY universe, date FORMAT TSV;\n")


def test_chunks_give_the_same_rows_as_one_load():
    view = _view_sql()
    single = _run(_long_world() + _breadth_table(view) + _chunk(view, LONG[0], LONG[-1]) + READ_ALL)
    assert len(single) == 2 * len(LONG)
    for size in (7, 10, 31):
        chunked = _run(_long_world() + _breadth_table(view) + _chunks(view, LONG, size) + READ_ALL)
        assert chunked == single, f"{size}-day chunks"

