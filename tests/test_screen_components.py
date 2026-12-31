"""On-demand screen components (ADR 0052 rule 1) equal what per-date membership gives.

Synthetic screener rows in ``clickhouse local``. For each date, membership comes from
``query_to_sql`` for that ``as_of``; the components are recomputed from it in Python and
compared with the one statement of ``components_sql`` / ``sector_components_sql``.
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import date, timedelta

import pytest
from sigmarail_spec.lang import parse_query

from sigmarail.lang.query_sql import query_to_sql
from sigmarail.screen_components import components_sql, sector_components_sql
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

FIXTURE = """
CREATE TABLE screener_price_tech_daily (
  ticker String, date Date, closeadj Nullable(Float64), rs_rating Nullable(Float64), sector String,
  security_type LowCardinality(String), classification_pit Bool, lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32) ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence SELECT d, toUInt32(row_number() OVER (ORDER BY d)) FROM
  (SELECT toDate('2024-01-01') + number AS d FROM numbers(40) WHERE toDayOfWeek(toDate('2024-01-01') + number) <= 5);
INSERT INTO screener_price_tech_daily
SELECT t, d,
  if(t = 'NOPX' AND toDayOfMonth(d) % 3 = 0, NULL, 10 + (cityHash64(t, d) % 200) / 10),
  if(t = 'NORS' AND toDayOfMonth(d) % 2 = 0, NULL, (cityHash64(t, d, 'rs') % 99) + 1),
  if(t IN ('AAA', 'BBB', 'NOPX'), 'Technology', if(t = 'ETF1', '', 'Energy')),
  if(t = 'ETF1', 'etf', 'common_stock'),
  cityHash64(t, d, 'pit') % 2 = 0,
  now()
FROM (SELECT arrayJoin(['AAA','BBB','CCC','DDD','EEE','NOPX','NORS','ETF1','GAP']) AS t) AS tt
CROSS JOIN (SELECT date AS d FROM daily_price_sequence) AS dd
WHERE NOT (t = 'GAP' AND toDayOfMonth(d) % 4 = 1);
"""


def ref(field, ns="row"):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


QUERY = parse_query({
    "type": "query", "version": 3, "from": "screener", "fields": {"t": ref("ticker")},
    "where": {"type": "gte", "left": ref("rs_rating"), "right": ref("min_rs", "param")},
    "order_by": [{"expr": ref("rs_rating"), "direction": "desc"}], "limit": lit(4),
})
PARAMS = {"min_rs": 25}
START, END = date(2024, 1, 15), date(2024, 2, 9)

_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


def _ch(query: str, values: dict | None = None) -> list[list[str]]:
    args = ["clickhouse", "local", "--multiquery"]
    for name, value in (values or {}).items():
        args.append(f"--param_{name}={value}")
    out = subprocess.run(args + ["--query", FIXTURE + query + " FORMAT TSV;"], capture_output=True, text=True,
                         timeout=120, stdin=subprocess.DEVNULL, check=True).stdout
    return [line.split("\t") for line in out.strip().splitlines() if line]


def _num(v: str):
    return None if v == "\\N" else float(v)


def _expected():
    sessions = [date.fromisoformat(r[0]) for r in _ch("SELECT date FROM daily_price_sequence ORDER BY date")]
    rows = {(r[0], date.fromisoformat(r[1])): r for r in _ch(
        "SELECT ticker, date, closeadj, rs_rating, sector, security_type, classification_pit FROM screener_price_tech_daily FINAL")}
    members = {}
    for day in sessions:
        sql, values = query_to_sql(QUERY, as_of=day, params=PARAMS)
        members[day] = [r[0] for r in _ch(sql, values)]
    out, sectors = {}, {}
    for i, day in enumerate(sessions):
        if not START <= day <= END:
            continue
        prior = sessions[i - 1]
        cur, was = set(members[day]), set(members[prior])
        rets, unpriced = [], 0
        for t in was:
            a, b = rows.get((t, day)), rows.get((t, prior))
            pa, pb = (_num(a[2]) if a else None), (_num(b[2]) if b else None)
            if pa is not None and pb is not None and pb > 0:
                rets.append(pa / pb - 1)
            else:
                unpriced += 1
        rs = sorted(_num(rows[(t, day)][3]) for t in cur if _num(rows[(t, day)][3]) is not None)
        out[day] = {
            "members": len(cur), "entries": len(cur - was), "exits": len(was - cur),
            "ew_return": sum(rets) / len(rets) if rets else None, "ew_unpriced": unpriced,
            "rs_rating_known": len(rs), "rs_rating_p50": _median(rs),
            "classification_pit_members": sum(1 for t in cur if rows[(t, day)][6] == "true"),
        }
        for t in cur:
            key = (day, rows[(t, day)][4], rows[(t, day)][5])
            sectors.setdefault(key, [0, 0, 0])[0] += 1
            sectors[key][1] += t not in was
        for t in was - cur:
            key = (day, rows[(t, prior)][4], rows[(t, prior)][5])
            sectors.setdefault(key, [0, 0, 0])[2] += 1
    return out, sectors


def _median(values):
    if not values:
        return None
    n = len(values)
    return values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2


@_needs_local
def test_components_equal_what_per_date_membership_gives():
    expected, _ = _expected()
    sql, values = components_sql(QUERY, start=START, end=END, params=PARAMS)
    got = {}
    for r in _ch(sql, values):
        got[date.fromisoformat(r[0])] = {
            "members": int(r[1]), "entries": int(r[2]), "exits": int(r[3]), "ew_return": _num(r[4]),
            "ew_unpriced": int(r[5]), "rs_rating_p50": _num(r[8]), "rs_rating_known": int(r[11]),
            "classification_pit_members": int(r[12]),
        }
    assert sorted(got) == sorted(expected), "one row per session in the range"
    for day, want in expected.items():
        have = got[day]
        for key, value in want.items():
            if isinstance(value, float):
                assert have[key] == pytest.approx(value, abs=1e-9), (day, key)
            else:
                assert have[key] == value, (day, key)
    assert any(w["entries"] for w in expected.values()) and any(w["ew_unpriced"] for w in expected.values())


@_needs_local
def test_sector_components_use_each_rows_point_in_time_classification():
    _, expected = _expected()
    sql, values = sector_components_sql(QUERY, start=START, end=END, params=PARAMS)
    got = {(date.fromisoformat(r[0]), r[1], r[2]): [int(r[3]), int(r[4]), int(r[5])] for r in _ch(sql, values)}
    assert got == {k: v for k, v in expected.items()}


def test_every_value_is_bound_and_the_first_session_reads_its_prior_session():
    sql, values = components_sql(QUERY, start=START, end=END, params=PARAMS)
    assert "2024" not in sql
    assert values["components_start"] == "2024-01-15"
    assert values["range_start"] == (START - timedelta(days=14)).isoformat(), "membership read before the range"
