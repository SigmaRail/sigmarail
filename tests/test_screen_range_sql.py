"""The range statement equals the per-date statement on every date (ADR 0051 rule 4).

Synthetic screener rows in ``clickhouse local``: ties, unknown values, a ticker missing on
some dates and a sector filter. For each query, the range statement's rows and positions on
each date must equal what ``query_to_sql`` returns for that ``as_of``.
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import date, timedelta

import pytest
from sigmarail_spec.lang import parse_query

from sigmarail.lang import SqlLoweringError
from sigmarail.lang.query_range_sql import query_range_to_sql, range_supported
from sigmarail.lang.query_sql import query_to_sql

DATES = [date(2024, 1, 1) + timedelta(days=i) for i in range(14) if (date(2024, 1, 1) + timedelta(days=i)).weekday() < 5]

SCREENER = """
CREATE TABLE screener_price_tech_daily (
  ticker String, date Date, closeunadj Nullable(Float64), adv20_dollar Nullable(Float64),
  rs_rating Nullable(Float64), sector String, security_type LowCardinality(String), lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
INSERT INTO screener_price_tech_daily
SELECT t, d,
  if(t = 'NUL' AND i % 3 = 0, NULL, 5 + (cityHash64(t, i) % 400) / 10),
  if(t = 'NUL', NULL, if(t IN ('TIE1', 'TIE2'), 1e6, (cityHash64(t, i, 'adv') % 50) * 1e5)),
  if(t = 'NUL' AND i % 2 = 0, NULL, (cityHash64(t, i, 'rs') % 99) + 1),
  if(t IN ('AAA', 'BBB', 'TIE1', 'GAP'), 'Technology', 'Energy'),
  if(t = 'ETF1', 'etf', 'common_stock'),
  now()
FROM (SELECT arrayJoin(['AAA','BBB','CCC','DDD','TIE1','TIE2','NUL','ETF1','GAP']) AS t) AS tt
CROSS JOIN (SELECT toDate('2024-01-01') + number AS d, toUInt32(number) AS i FROM numbers(14)
            WHERE toDayOfWeek(toDate('2024-01-01') + number) <= 5) AS dd
WHERE NOT (t = 'GAP' AND i % 4 = 1);
"""


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def _query(**parts) -> dict:
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker")}, **parts}


QUERIES = {
    "filter_order_limit": (_query(
        where={"type": "gte", "left": ref("rs_rating"), "right": lit(30)},
        order_by=[{"expr": ref("rs_rating"), "direction": "desc"}], limit=lit(3)), {}),
    "rank_order_key_with_param_limit": (_query(
        where={"type": "eq", "left": ref("security_type"), "right": lit("common_stock")},
        order_by=[{"expr": {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc"}, "direction": "desc"}],
        limit=ref("n", "param")), {"n": 4}),
    "ties_break_on_ticker": (_query(
        order_by=[{"expr": ref("adv20_dollar"), "direction": "desc"}], limit=lit(5)), {}),
    "unknown_keys_sort_last_ascending": (_query(
        order_by=[{"expr": ref("closeunadj"), "direction": "asc"}]), {}),
    "no_order_no_limit_param_filter": (_query(
        where={"type": "gt", "left": ref("closeunadj"), "right": ref("min_px", "param")}), {"min_px": 20}),
    "rank_within_sector": (_query(
        where={"type": "gte", "left": ref("closeunadj"), "right": lit(10)},
        order_by=[{"expr": {"type": "rank", "of": ref("rs_rating"), "direction": "desc", "within": ref("sector")},
                   "direction": "desc"}, {"expr": ref("ticker"), "direction": "desc"}],
        limit=lit(2)), {}),
}


def _ch(query: str, values: dict) -> list[list[str]]:
    args = ["clickhouse", "local", "--multiquery"]
    for name, value in values.items():
        if isinstance(value, list):
            value = "[" + ",".join("'" + str(v).replace("'", "\\'") + "'" for v in value) + "]"
        args.append(f"--param_{name}={value}")
    out = subprocess.run(args + ["--query", SCREENER + query + " FORMAT TSV;"], capture_output=True, text=True,
                         timeout=120, stdin=subprocess.DEVNULL, check=True).stdout
    return [line.split("\t") for line in out.strip().splitlines() if line]


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("name", sorted(QUERIES))
def test_the_range_statement_equals_the_per_date_statement_on_every_date(name):
    data, params = QUERIES[name]
    query = parse_query(data)
    sql, values = query_range_to_sql(query, start=DATES[0], end=DATES[-1], params=params)
    by_date: dict[str, list[tuple[str, int]]] = {}
    for day, ticker, position in _ch(sql, values):
        by_date.setdefault(day, []).append((ticker, int(position)))
    for day in DATES:
        per_sql, per_values = query_to_sql(query, as_of=day, params=params)
        expected = [row[0] for row in _ch(per_sql, per_values)]
        got = by_date.get(day.isoformat(), [])
        assert [t for t, _ in got] == expected, f"{name} on {day}"
        assert [p for _, p in got] == list(range(1, len(expected) + 1)), f"{name} positions on {day}"
    assert any(by_date.values()), "the fixture selects rows"


def test_queries_with_history_nodes_are_not_lowered_yet():
    query = parse_query(_query(where={"type": "gt", "left": ref("closeunadj"),
                                      "right": {"type": "lag", "of": ref("closeunadj"), "sessions": lit(5)}}))
    assert not range_supported(query)
    with pytest.raises(SqlLoweringError, match="history nodes"):
        query_range_to_sql(query, start=DATES[0], end=DATES[-1])


def test_the_range_statement_binds_every_value():
    data, params = QUERIES["rank_order_key_with_param_limit"]
    sql, values = query_range_to_sql(parse_query(data), start=DATES[0], end=DATES[-1], params=params)
    assert "2024" not in sql and "common_stock" not in sql
    assert values["range_start"] == "2024-01-01" and values["row_limit"] == 4
    assert "PARTITION BY s.date" in sql, "rank is partitioned by date"
