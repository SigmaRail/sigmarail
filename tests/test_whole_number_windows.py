"""``mean`` and ``sum`` over sessions add whole numbers, so how the rows are read changes nothing
(ADR 0158 rule 2). Real statements on synthetic rows in ``clickhouse local``.
"""

from __future__ import annotations

import itertools
import math
import shutil
import subprocess
from datetime import date, timedelta

import pytest
from sigmarail_spec.lang import parse_query

from sigmarail.lang.query_range_sql import held_rows_range_to_sql, query_range_to_sql, why_range_can_differ
from sigmarail.lang.query_sql import held_rows_to_sql, query_to_sql
from tests.test_condition_counts import STOCK, _query, _set, _tsv, gt, lag, lit, ref, window

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

LONGEST = 504  # MAX_HISTORY_SESSIONS
DAYS = [d for d in (date(2024, 1, 1) + timedelta(days=i) for i in range(720)) if d.weekday() < 5][:LONGEST]
TABLES = f"""
CREATE TABLE screener_price_tech_daily (
  ticker String, date Date, close Nullable(Float64), volume Nullable(Float64), sector Nullable(String),
  security_type LowCardinality(String) DEFAULT 'common_stock', lastupdated DateTime DEFAULT 0
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32, build_id UInt64 DEFAULT 0)
  ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence (date, trade_day_num) VALUES
  {",".join(f"('{d}', {i})" for i, d in enumerate(DAYS, 1))};
"""


def _run(statements: str, **settings) -> str:
    done = subprocess.run(["clickhouse", "local", "--multiquery", *(f"--{k}={v}" for k, v in settings.items())],
                          input=statements, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


def _totals(values: dict[str, list], sessions: int) -> dict[str, tuple]:
    """Each ticker's (sum, mean) on the last day, its values ending there: the per-date and the
    range statement must both give it."""
    rows = [f"('{t}', '{d}', {'NULL' if v is None else repr(float(v))})"
            for t, of in values.items() for d, v in zip(DAYS[-len(of):], of, strict=True)]
    fields = {"ticker": ref("ticker"), "total": window("sum", ref("close"), sessions),
              "average": window("mean", ref("close"), sessions)}
    query, day = parse_query(_query(fields=fields)), DAYS[-1]
    per_date, per_values = query_to_sql(query, as_of=day)
    held = list(values)
    ranged, range_values = held_rows_range_to_sql(query, start=day, end=day, tickers=held)
    # Numbers after VALUES are read to the last digit on ClickHouse 26.9 but not on 26.5; in a SELECT they are on both.
    out = _run(TABLES + "INSERT INTO screener_price_tech_daily (ticker, date, close) "
               f"SELECT r.1, toDate(r.2), r.3 FROM (SELECT arrayJoin([{','.join(rows)}]) AS r);"
               f"{_set(per_values)} {per_date} FORMAT TSV; SELECT 'then';"
               f"{_set(range_values)} {ranged} FORMAT TSV;")
    first, second = (_tsv(part) for part in out.split("then\n"))
    assert sorted(first) == sorted(row[2:] for row in second)
    return {t: tuple(None if v == "\\N" else float(v) for v in rest) for t, *rest in first}


def test_totals_and_averages_of_three_sessions_hand_worked():
    big, least = 2.0 ** 139, 2.0 ** -69  # 7.0e41 and 1.7e-21: the last powers of two that are held
    got = _totals({
        "PLAIN": [1.5, 2.25, 5.25], "NEGATIVE": [-4, 1, -3], "ZEROS": [0, 0, 0],
        # As floats 1e16 + 1 is 1e16, and the 1 is lost.
        "FAR_APART": [1e16, 1, -1e16],
        "SHORT": [2, 3], "UNKNOWN": [1, None, 3],
        "LARGEST": [big, big, big], "TOO_LARGE": [1, 2 * big, 1], "NEG_TOO_LARGE": [1, -2 * big, 1],
        "INFINITE": [1, math.inf, 1], "NOT_A_NUMBER": [1, math.nan, 1],
        "SMALLEST": [least, -least, least], "TOO_SMALL": [least / 2, 0, least / 2], "DENORMAL": [5e-324, 0, 0],
        "AT_THE_LIMIT": [1, 1e42, 1], "AT_THE_LEAST": [1e-21, 0, 0],
        "SMALL_BESIDE": [6, least / 2 ** 40, 0],
    }, 3)
    assert got == {
        "PLAIN": (9.0, 3.0), "NEGATIVE": (-6.0, -2.0), "ZEROS": (0.0, 0.0), "FAR_APART": (1.0, 1 / 3),
        "SHORT": (None, None), "UNKNOWN": (None, None),
        "LARGEST": (3 * big, big), "TOO_LARGE": (None, None), "NEG_TOO_LARGE": (None, None),
        "INFINITE": (None, None), "NOT_A_NUMBER": (None, None),
        "SMALLEST": (least, least / 3), "TOO_SMALL": (None, None), "DENORMAL": (None, None),
        "AT_THE_LIMIT": (None, None), "AT_THE_LEAST": (None, None),
        "SMALL_BESIDE": (6.0, 2.0),
    }


def test_a_value_the_method_cannot_hold_matters_only_inside_the_window():
    assert _totals({"BEFORE": [math.inf, 2.0 ** 200, math.nan, None, 1, 2, 3]}, 3) == {"BEFORE": (6.0, 2.0)}


def test_the_longest_window_of_the_largest_values_does_not_overflow():
    """504 sessions of 2^139 (7.0e41), and of a dollar volume of 2.5e12 with a cent on it."""
    top = 2.0 ** 139
    got = _totals({"TOP": [top] * LONGEST, "BOTTOM": [-top] * LONGEST, "DOLLARS": [2.5e12 + 0.25] * LONGEST}, LONGEST)
    assert got == {"TOP": (504 * top, top), "BOTTOM": (-504 * top, -top),
                   "DOLLARS": (1_260_000_000_000_126.0, 2_500_000_000_000.25)}


def test_the_order_of_the_sessions_does_not_change_the_total():
    """0.1 + 0.2 + 0.3 is 0.6 or 0.6000000000000001 as floats, by the order."""
    orders = {f"T{i}": list(of) for i, of in enumerate(itertools.permutations([0.1, 0.2, 0.3]))}
    assert _totals(orders, 3) == dict.fromkeys(orders, (0.6, 0.6 / 3))


# --- the same bits however the rows are read ------------------------------------------------------

MONEY = {"type": "mul", "left": ref("close"), "right": ref("volume")}
NOISE = """INSERT INTO screener_price_tech_daily (ticker, date, close, volume, sector)
SELECT concat('T', toString(t)), date, if(t = 7 AND i % 31 = 0, NULL, 1 + (cityHash64(t, i) % 1000000) / 977),
  (cityHash64(t, i, 'v') % 1000000007) / 3, if(t % 2 = 0, 'Energy', 'Technology')
FROM (SELECT arrayJoin(range(24)) AS t) AS tt
CROSS JOIN (SELECT date, trade_day_num AS i FROM daily_price_sequence WHERE trade_day_num <= 90) AS dd
WHERE NOT (t = 5 AND i % 4 = 1) AND NOT (t = 6 AND i < 60);
"""
FIELDS = {
    "average": window("mean", MONEY, 20), "total": window("sum", MONEY, 20), "volume": window("mean", ref("volume"), 50),
    "ratio": window("mean", {"type": "div", "left": ref("close"), "right": ref("volume")}, 10),
    "lag_x": lag(window("mean", MONEY, 10), 3), "max_x": window("max", window("sum", MONEY, 5), 4),
    "mean_x": window("mean", window("mean", MONEY, 5), 5),
    "count_x": {"type": "count", "when": gt(MONEY, window("mean", MONEY, 10)), "sessions": lit(8)},
    "since_x": {"type": "since", "when": gt(MONEY, window("mean", MONEY, 10)), "sessions": lit(9)},
    "value_at_x": {"type": "value_at", "when": gt(MONEY, window("sum", ref("volume"), 5)),
                   "of": window("mean", ref("close"), 5), "sessions": lit(9)},
    "rank_x": {"type": "rank", "of": window("mean", MONEY, 20), "direction": "desc", "within": ref("sector")},
}
READS = [{"max_threads": 1}, {"max_threads": 2, "max_block_size": 17}, {"max_threads": 8, "max_block_size": 333},
         {"max_threads": 8, "compile_expressions": 1, "min_count_to_compile_expression": 0},
         {"max_threads": 1, "compile_expressions": 0}]


@pytest.mark.parametrize("form", ["members", "held"])
def test_every_way_of_reading_gives_the_same_bits(form):
    query = parse_query(_query(
        fields={"ticker": ref("ticker"), **FIELDS},
        **({} if form == "held" else {"where": {"type": "all", "items": [STOCK, gt(MONEY, window("mean", MONEY, 5))]},
                                      "order_by": [{"expr": window("mean", MONEY, 20), "direction": "desc"}],
                                      "limit": lit(9)})))
    assert why_range_can_differ(query) is None
    days, held = DAYS[60:90], [f"T{i}" for i in range(24)]
    if form == "held":
        ranged, values = held_rows_range_to_sql(query, start=days[0], end=days[-1], tickers=held)
        ranged = f"SELECT * FROM ({ranged}) ORDER BY 1, 2"
    else:
        # The range form returns who is a member and in which place.
        ranged, values = query_range_to_sql(query, start=days[0], end=days[-1])
        ranged = f"SELECT date, ticker, position FROM ({ranged}) ORDER BY date, position"
    batch = []
    for day in days:
        if form == "held":
            sql, per_values = held_rows_to_sql(query, as_of=day, tickers=held)
            batch.append(f"{_set(per_values)} SELECT '{day}', ticker, * FROM ({sql}) ORDER BY ticker FORMAT TSV;")
        else:
            sql, per_values = query_to_sql(query, as_of=day)
            batch.append(f"{_set(per_values)} SELECT '{day}', * FROM ({sql}) FORMAT TSV;")
    by_month = [_run(TABLES + NOISE + f"{_set(values)} {ranged} FORMAT TSV;", **read) for read in READS]
    per_date = [_run(TABLES + NOISE + " ".join(batch), **read) for read in READS]
    assert [out == by_month[0] for out in by_month] == [True] * len(READS)
    assert [out == per_date[0] for out in per_date] == [True] * len(READS)
    if form == "held":
        assert _tsv(by_month[0]) == _tsv(per_date[0])
        assert len(_tsv(by_month[0])) == 24 * 30 - 8  # T5 misses every fourth session
    else:
        places = [[day, row[1], str(i)] for day, rows in itertools.groupby(_tsv(per_date[0]), lambda r: r[0])
                  for i, row in enumerate(rows, 1)]
        assert _tsv(by_month[0]) == places
        assert len(places) == 254  # at most 9 on each of 30 days; on some days fewer are above their average
