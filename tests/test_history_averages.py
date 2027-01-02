"""An average, total or standard deviation over sessions is the same number however it is read (ADR 0158).

A backtest's per-date and range statements add a window's values one at a time, oldest session first, so
the blocks ClickHouse reads the rows in can't change the last digit. The close of most tickers is
the session's number, 1 to 60, so their values are worked out by hand.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import date, timedelta

import pytest
from clickhouse_connect.driver.binding import finalize_query
from sigmarail_spec.lang import parse_query
from sigmarail_spec.lang.screener import use_screener_components

from sigmarail.lang.query_range_sql import held_rows_range_to_sql, why_range_can_differ
from sigmarail.lang.query_sql import held_rows_to_sql
from sigmarail.universe_v3 import compile_universe_query, why_not_by_range
from sigmarail.v3_capture import initial_capture
from tests.test_v3_capture import liquidity_document

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield


DAYS = [d for d in (date(2024, 1, 1) + timedelta(days=i) for i in range(84)) if d.weekday() < 5]
assert len(DAYS) == 60


def day(number: int) -> str:
    """The date of session ``number``, counted from 1."""
    return DAYS[number - 1].isoformat()


#: SPLIT has a 2-for-1 split at session 45. GAP misses sessions 20 to 29 and AWAY misses 10 to 49: a
#: look-back is over a stock's own sessions, so it spans what is missing.
#: NEW lists at session 50, and NUL has no close on session 40. HUGE is 1, except two closes that
#: cancel: added oldest first, each 1 between them is lost to rounding, and added in another order it
#: isn't. The F tickers have uneven prices, and enough rows that a small block ends inside a window.
FIXTURE = f"""
CREATE TABLE screener_price_tech_daily (
  ticker String, date Date, close Nullable(Float64), closeunadj Nullable(Float64), volume Nullable(Float64),
  adv20_dollar Nullable(Float64), classification_pit UInt8, lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32, build_id UInt64 DEFAULT 0)
  ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence (date, trade_day_num)
SELECT z.1, z.2 FROM (SELECT arrayJoin(arrayZip([{','.join(f"toDate('{d}')" for d in DAYS)}], range(1, 61))) AS z);
INSERT INTO screener_price_tech_daily
SELECT t, d, c, if(t = 'SPLIT' AND i < 45, 2 * c, c), 1000 + cityHash64(t, i, 'v') % 1000000 / 7, 30e6 + cityHash64(t, i, 'a') % 40000000, 1, now()
FROM (
  SELECT t, d, i, multiIf(
    t = 'NUL' AND i = 40, NULL,
    t = 'HUGE', multiIf(i = 1, 1e16, i = 17, -1e16, 1),
    startsWith(t, 'F'), 5 + cityHash64(t, i) % 1000000 / 997,
    toFloat64(i)) AS c
  FROM (SELECT arrayJoin(arrayConcat(['SPLIT', 'GAP', 'AWAY', 'NEW', 'NUL', 'HUGE'],
                                     arrayMap(n -> concat('F', toString(n)), range(10, 30)))) AS t) AS tt
  CROSS JOIN (SELECT date AS d, trade_day_num AS i FROM daily_price_sequence) AS dd
  WHERE NOT (t = 'GAP' AND i BETWEEN 20 AND 29) AND NOT (t = 'AWAY' AND i BETWEEN 10 AND 49)
    AND NOT (t = 'NEW' AND i < 50)
);
CREATE TABLE daily_prices (ticker String, date Date, open Nullable(Float64), high Nullable(Float64), low Nullable(Float64),
  close Nullable(Float64), volume Nullable(Float64), closeunadj Nullable(Float64), lastupdated DateTime)
  ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE actions (date Date, action LowCardinality(String), ticker String, value Nullable(Float64), lastupdated DateTime)
  ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date, action);
"""
LISTED = ["AWAY", "F10", "F17", "F29", "GAP", "HUGE", "NEW", "NUL", "SPLIT"]


def ref(field: str) -> dict:
    return {"type": "ref", "ns": "row", "field": field}


def window(fn: str, of: dict, sessions: int) -> dict:
    return {"type": "window", "fn": fn, "of": of, "sessions": {"type": "lit", "value": sessions}}


TRADED = {"type": "mul", "left": ref("close"), "right": ref("volume")}
FIELDS = {
    "mean4": window("mean", ref("close"), 4), "sum4": window("sum", ref("close"), 4),
    "std4": window("std", ref("close"), 4), "raw4": {"type": "as_raw", "of": window("mean", ref("close"), 4)},
    "mean32": window("mean", ref("close"), 32), "sum32": window("sum", ref("close"), 32),
    "traded": window("mean", TRADED, 21), "traded_sum": window("sum", TRADED, 21), "traded_std": window("std", TRADED, 21),
    "before": {"type": "lag", "of": window("mean", TRADED, 10), "sessions": {"type": "lit", "value": 1}},
    "below": window("mean", {"type": "sub", "left": ref("close"), "right": {"type": "lit", "value": 30}}, 4),
    "peak": window("max", window("sum", TRADED, 10), 3),
}


def query(**parts) -> dict:
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker"), **FIELDS}, **parts}


class _Result:
    def __init__(self, data: dict):
        self.column_names = [c["name"] for c in data["meta"]]
        types = [c["type"] for c in data["meta"]]
        self.result_rows = [tuple(date.fromisoformat(v) if t == "Date" else v for t, v in zip(types, row, strict=True))
                            for row in data["data"]]


def _literal(value) -> str:
    if isinstance(value, list | tuple):
        return "[" + ",".join(str(v) if isinstance(v, int | float) else f"'{v}'" for v in value) + "]"
    return str(value)


class Local:
    """Real ClickHouse on a directory of its own, reading ``block`` rows at a time."""

    def __init__(self, path, block: int = 65409):
        self.path, self.block, self.statements = str(path), block, []

    def run(self, sql: str) -> str:
        return subprocess.run(["clickhouse", "local", "--path", self.path, "--multiquery", "--max_threads", "2",
                               "--max_block_size", str(self.block), "--output_format_json_quote_64bit_integers", "0"],
                              input=sql, capture_output=True, text=True, timeout=120, check=True).stdout

    def query(self, sql, parameters=None):
        self.statements.append(dict(parameters or {}))
        if "%(" in sql:
            sql, parameters = finalize_query(sql, parameters), {}
        bound = "".join("SET param_{} = '{}';".format(name, _literal(value).replace("'", "\\'"))
                        for name, value in (parameters or {}).items())
        return _Result(json.loads(self.run(f"{bound} {sql} FORMAT JSONCompact")))


@pytest.fixture(scope="module")
def stored(tmp_path_factory):
    path = tmp_path_factory.mktemp("clickhouse")
    Local(path).run(FIXTURE)
    return path


def _over_a_range(stored, block: int) -> dict[tuple[str, str], tuple]:
    sql, values = held_rows_range_to_sql(parse_query(query()), start=DAYS[0], end=DAYS[-1], tickers=LISTED)
    return {(row[0].isoformat(), row[1]): row[3:] for row in Local(stored, block).query(sql, values).result_rows}


def _on_dates(stored, block: int, numbers) -> dict[tuple[str, str], tuple]:
    found = {}
    for number in numbers:
        sql, values = held_rows_to_sql(parse_query(query()), as_of=DAYS[number - 1], tickers=LISTED, in_order=True)
        found.update({(day(number), row[0]): row[1:] for row in Local(stored, block).query(sql, values).result_rows})
    return found


#: Sessions at each edge: the first full windows, the gap's ends, the unknown close, the split, the listing.
CHECKED = (3, 4, 19, 30, 32, 33, 39, 40, 43, 44, 45, 46, 50, 52, 53, 60)


def test_every_way_of_reading_gives_the_same_number_to_the_last_digit(stored):
    whole = _over_a_range(stored, 65409)
    assert _over_a_range(stored, 7) == whole
    wanted = {key: row for key, row in whole.items() if key[0] in {day(n) for n in CHECKED}}
    for block in (65409, 7):
        assert _on_dates(stored, block, CHECKED) == wanted
    # Nine tickers on 16 dates, less AWAY's 8 from 19 to 46, NEW's 12 before 50, and none of GAP's.
    assert len(wanted) == 9 * 16 - 10 - 12


@pytest.mark.parametrize("read", ["range", "per date"])
def test_the_values_are_the_ones_worked_out_by_hand(stored, read):
    numbers = (30, 32, 40, 43, 44, 45, 52, 53)
    rows = _over_a_range(stored, 65409) if read == "range" else _on_dates(stored, 65409, numbers)
    got = {key: dict(zip(FIELDS, row, strict=True)) for key, row in rows.items()}

    def value(ticker: str, number: int, *names: str):
        return tuple(got[day(number), ticker][name] for name in names)

    # Closes 41 to 44, then 42 to 45: the same average on the split's date, traded at half the price.
    assert value("SPLIT", 44, "mean4", "sum4", "raw4") == (42.5, 170, 85)
    assert value("SPLIT", 45, "mean4", "sum4", "raw4") == (43.5, 174, 43.5)
    assert value("SPLIT", 45, "std4") == (1.118033988749895,)  # the root of 1.25
    # GAP's last four sessions are 17, 18, 19 and 30.
    assert value("GAP", 30, "mean4", "sum4", "below") == (21, 84, -9)
    # AWAY's are 9, 50, 51 and 52, and it never has 32. NEW has its fourth on session 53.
    assert value("AWAY", 52, "mean4", "sum4", "mean32") == (40.5, 162, None)
    assert value("NEW", 52, "mean4", "sum4", "std4", "raw4") == (None, None, None, None)
    assert value("NEW", 53, "mean4", "sum4") == (51.5, 206)
    assert value("NUL", 43, "mean4", "sum4", "std4") == (None, None, None)
    assert value("NUL", 44, "mean4", "sum4") == (42.5, 170)
    # Oldest first: 1e16 takes in 15 ones without changing, -1e16 cancels it, and 15 ones are left.
    assert value("HUGE", 32, "sum32", "mean32") == (15, 15 / 32)


def test_a_run_that_averages_sessions_is_the_same_read_by_month_or_per_date(stored, monkeypatch):
    """Whole captures: the members in order and every value."""
    from sigmarail import v3_capture
    from sigmarail_lab.v3.run_package import canonical_json, content_hash

    document = liquidity_document()
    document["universe"]["query"] = query(
        where={"type": "gt", "left": ref("close"), "right": FIELDS["mean4"]},
        order_by=[{"expr": FIELDS["traded"], "direction": "desc"}], limit={"type": "lit", "value": 6})
    assert why_not_by_range(document["universe"]["query"], {}) is None
    run = {"start": day(41), "end": day(56)}

    by_month = Local(stored)
    month = v3_capture.build_capture(document, {}, **run, client=by_month)
    assert not [p for p in by_month.statements if "as_of" in p]
    assert [(p["range_start"], p["range_end"]) for p in by_month.statements if "range_start" in p] == [
        (day(40), day(44)), (day(45), day(55))]

    monkeypatch.setattr(v3_capture, "why_not_by_range", lambda *_: "the test asks for it")
    per_date = Local(stored, 7)
    dates = v3_capture.build_capture(document, {}, **run, client=per_date)
    assert len([p for p in per_date.statements if "as_of" in p]) == 16
    assert canonical_json(month) == canonical_json(dates)
    assert content_hash(month) == content_hash(dates)
    # Six of the 20 F tickers each day.
    assert {d: len(rows) for d, rows in month["members"].items()} == {day(n): 6 for n in range(40, 56)}


@pytest.mark.parametrize("fn", ["mean", "sum", "std"])
def test_an_average_total_or_deviation_is_read_over_a_range(fn):
    assert why_range_can_differ(parse_query(query(where={
        "type": "gt", "left": ref("close"), "right": window(fn, ref("close"), 50)}))) is None


@pytest.mark.parametrize("fn, plain", [("mean", "avgIf(s.close,"), ("sum", "sumIf(s.close,"), ("std", "stddevPopStableIf(s.close,")])
def test_only_a_statement_asked_for_in_order_adds_in_order(fn, plain):
    """A paper deployment refuses a capture whose statement changed, so the plain text stays."""
    data = {"type": "query", "version": 3, "from": "screener",
            "fields": {"ticker": ref("ticker"), "a": window(fn, ref("close"), 20)}}
    in_order = 'ORDER BY "s"."date" ASC ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING'
    default = compile_universe_query(data, DAYS[30])[1]
    assert plain in default and in_order not in default
    assert in_order in compile_universe_query(data, DAYS[30], in_order=True)[1]


def test_a_paper_package_keeps_the_plain_statement():
    document = liquidity_document()
    document["universe"]["query"]["fields"]["a"] = window("mean", ref("close"), 20)
    plain = compile_universe_query(document["universe"]["query"], DAYS[30], {"min_adv": 20e6})[1]
    assert initial_capture(document, {})["query_sql_hash"] == "sha256:" + hashlib.sha256(plain.encode()).hexdigest()
