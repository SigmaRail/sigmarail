"""History nodes over a range and the condition counts reader (ADR 0114 rules 1-6).

Synthetic screener and calendar rows in ``clickhouse local``. On every date of the range:

* the range statement's members and positions, and its column values, equal what
  ``query_to_sql`` returns for that ``as_of``, for queries with history nodes (rule 3);
* the reader's ``left`` and ``alone`` equal the ``document`` funnel's ``after`` and
  ``removes_alone``, and its per-sector ``matched`` and ``members`` equal the per-date
  statement's rows by sector (rules 1 and 6; 0114's Consequences).

The fixture has a ticker halted for 40 sessions (its warm-up window holds too few sessions
after it resumes), one that lists mid-range, one with unknown closes, one that misses every
fourth session, and a calendar session with no screener rows at all.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta

import pytest
from sigmarail_spec.lang import NODE_TYPES, parse_query, unsupported_look_back_reads

from sigmarail.condition_counts import (
    Prepared,
    bucket_start,
    chunks,
    condition_counts,
    counts_sql,
    stats,
)
from sigmarail.lang.query_range_sql import (
    STRICT_TYPES,
    has_history,
    held_rows_range_to_sql,
    query_range_columns_sql,
    query_range_to_sql,
    why_range_can_differ,
)
from sigmarail.lang.query_sql import held_rows_to_sql, query_to_sql
from sigmarail.universe_funnel import count_funnel, funnel_sql
from sigmarail.universe_v3 import UniverseQueryError
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

SESSIONS = [d for d in (date(2024, 1, 1) + timedelta(days=i) for i in range(140)) if d.weekday() < 5][:96]
NO_ROWS = SESSIONS[70]
"""A calendar session the screener has no rows for: its counts are unknown, never zero."""
START, END = SESSIONS[40], SESSIONS[-1]

FIXTURE = f"""
CREATE TABLE screener_price_tech_daily (
  ticker String, date Date, close Nullable(Float64), closeunadj Nullable(Float64), highadj Nullable(Float64),
  sector Nullable(String), security_type LowCardinality(String), lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32, build_id UInt64 DEFAULT 0)
  ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence (date, trade_day_num)
SELECT d, toUInt32(i) FROM (SELECT arrayJoin(arrayEnumerate([{','.join(f"'{d}'" for d in SESSIONS)}])) AS i,
  [{','.join(f"toDate('{d}')" for d in SESSIONS)}][i] AS d);
INSERT INTO screener_price_tech_daily
SELECT t, d,
  if(t = 'NUL' AND i % 3 = 0, NULL, 10 + (cityHash64(t, i) % 400) / 10),
  if(t = 'NUL' AND i % 3 = 0, NULL, 2 * (10 + (cityHash64(t, i) % 400) / 10)),
  11 + (cityHash64(t, i, 'h') % 400) / 10,
  multiIf(t IN ('AAA', 'BBB', 'GAP'), 'Technology', t = 'NUL', '', t = 'ETF1', NULL, 'Energy'),
  if(t = 'ETF1', 'etf', 'common_stock'),
  now()
FROM (SELECT arrayJoin(['AAA','BBB','CCC','DDD','NUL','HALT','NEW','GAP','ETF1']) AS t) AS tt
CROSS JOIN (SELECT date AS d, trade_day_num AS i FROM daily_price_sequence) AS dd
WHERE d != toDate('{NO_ROWS}')
  AND NOT (t = 'HALT' AND i BETWEEN 20 AND 59)
  AND NOT (t = 'NEW' AND i < 50)
  AND NOT (t = 'GAP' AND i % 4 = 1);
"""


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def window(fn: str, of: dict, sessions) -> dict:
    return {"type": "window", "fn": fn, "of": of, "sessions": sessions if isinstance(sessions, dict) else lit(sessions)}


def lag(of: dict, sessions: int) -> dict:
    return {"type": "lag", "of": of, "sessions": lit(sessions)}


def gt(left: dict, right: dict) -> dict:
    return {"type": "gt", "left": left, "right": right}


def _query(**parts) -> dict:
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker")}, **parts}


STOCK = {"type": "eq", "left": ref("security_type"), "right": lit("common_stock")}
ABOVE_MEAN = gt(ref("close"), window("mean", ref("close"), 5))
RISING = gt(ref("close"), lag(ref("close"), 3))
UP_DAYS = {"type": "gte", "left": {"type": "count", "when": gt(ref("close"), lag(ref("close"), 1)), "sessions": lit(10)},
           "right": lit(5)}

HISTORY_QUERIES = {
    "window_filter_order_limit": (_query(
        where={"type": "all", "items": [ABOVE_MEAN, STOCK]},
        order_by=[{"expr": ref("close"), "direction": "desc"}], limit=lit(3)), {}),
    "nested_lag_in_count_and_since_key": (_query(
        where={"type": "all", "items": [RISING, UP_DAYS]},
        order_by=[{"expr": {"type": "since", "when": gt(ref("close"), lit(30)), "sessions": lit(20)},
                   "direction": "asc"}], limit=ref("n", "param")), {"n": 4}),
    "rank_of_a_window_with_param_sessions": (_query(
        where=STOCK,
        order_by=[{"expr": {"type": "rank", "of": window("mean", ref("close"), ref("k", "param")), "direction": "desc"},
                   "direction": "desc"}], limit=lit(5)), {"k": 6}),
}

HISTORY_FIELDS = {
    "max_of_lag": window("max", lag(ref("close"), 2), 4),
    "std": window("std", ref("close"), 6),
    "value_at": {"type": "value_at", "when": gt(ref("close"), lit(25)), "of": ref("highadj"), "sessions": lit(15)},
    "since": {"type": "since", "when": gt(ref("close"), lit(40)), "sessions": lit(12)},
    "raw_mean": {"type": "as_raw", "of": window("mean", ref("close"), 3)},
    "plain": ref("close"),
}


def _ch(statements: str) -> str:
    # The SQL goes on stdin: Linux caps one command-line argument at 128 KiB.
    return subprocess.run(["clickhouse", "local", "--multiquery"], input=FIXTURE + statements,
                          capture_output=True, text=True, timeout=300, check=True).stdout


def _set(values: dict) -> str:
    out = []
    for name, value in values.items():
        if isinstance(value, list):
            value = "[" + ",".join(
                str(v) if isinstance(v, int | float) else "'" + str(v).replace("'", "\\'") + "'" for v in value) + "]"
        value = str(value).replace("\\", "\\\\").replace("'", "\\'")
        out.append(f"SET param_{name} = '{value}';")
    return " ".join(out)


def _tsv(text: str) -> list[list[str]]:
    return [line.split("\t") for line in text.strip().splitlines() if line]


def _per_date(build) -> dict[str, list[list[str]]]:
    """Run ``build(day) -> (sql, values)`` for every session of the range in one process, by date."""
    batch = []
    for day in SESSIONS[SESSIONS.index(START):]:
        sql, values = build(day)
        batch.append(f"{_set(values)} SELECT '{day}', * FROM ({sql}) FORMAT TSV;")
    out: dict[str, list[list[str]]] = {}
    for row in _tsv(_ch(" ".join(batch))):
        out.setdefault(row[0], []).append(row[1:])
    return out


def _close(a: str, b: str) -> bool:
    if a == b:
        return True
    try:
        return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(b)))
    except ValueError:
        return False


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


# --- history nodes over a range (rule 3) -----------------------------------------------------------

@_needs_local
@pytest.mark.parametrize("name", sorted(HISTORY_QUERIES))
def test_a_history_query_over_a_range_equals_the_per_date_statement_on_every_date(name):
    data, params = HISTORY_QUERIES[name]
    query = parse_query(data)
    assert has_history(query)
    sql, values = query_range_to_sql(query, start=START, end=END, params=params)
    by_date: dict[str, list[tuple[str, int]]] = {}
    for day, ticker, position in _tsv(_ch(f"{_set(values)} {sql} FORMAT TSV;")):
        by_date.setdefault(day, []).append((ticker, int(position)))
    expected = _per_date(lambda day: query_to_sql(query, as_of=day, params=params))
    for day in SESSIONS[SESSIONS.index(START):]:
        want = [row[0] for row in expected.get(day.isoformat(), [])]
        got = by_date.get(day.isoformat(), [])
        assert [t for t, _ in got] == want, f"{name} on {day}"
        assert [p for _, p in got] == list(range(1, len(want) + 1)), f"{name} positions on {day}"
    assert sum(len(v) for v in by_date.values()) > 40, "the fixture selects rows"


@_needs_local
def test_history_values_over_a_range_equal_the_per_date_values_on_every_date():
    query = parse_query(_query(fields={"ticker": ref("ticker"), **HISTORY_FIELDS}))
    names = list(HISTORY_FIELDS)
    sql, values = query_range_columns_sql(query, {n: query.fields[n] for n in names}, start=START, end=END)
    got = {(row[0], row[1]): row[2:] for row in _tsv(_ch(f"{_set(values)} {sql} FORMAT TSV;"))}
    expected = _per_date(lambda day: query_to_sql(query, as_of=day))
    compared = 0
    for day, rows in expected.items():
        for row in rows:
            mine = got.pop((day, row[0]))
            for name, a, b in zip(names, mine, row[1:], strict=True):
                assert _close(a, b), f"{name} of {row[0]} on {day}: range {a}, per date {b}"
            compared += 1
    assert not got, "the range returns no row the per-date statement doesn't"
    assert compared > 300


@_needs_local
def test_a_ticker_back_from_a_halt_is_unknown_until_its_warm_up_window_holds_the_sessions():
    """HALT resumes on SESSIONS[59] after 40 missing sessions: its 5-session mean needs 5 sessions
    inside the per-date warm-up window (38 days), so it is unknown on its first 4 sessions back and
    known from the fifth, though the rows before the halt would fill a sliding frame at once."""
    query = parse_query(_query(fields={"ticker": ref("ticker"), "m": window("mean", ref("close"), 5)},
                               where={"type": "in", "value": ref("ticker"), "items": ["HALT"]}))
    sql, values = query_range_columns_sql(query, {"m": query.fields["m"]}, start=SESSIONS[19], end=SESSIONS[65])
    rows = {row[0]: row[2] for row in _tsv(_ch(f"{_set(values)} {sql} FORMAT TSV;"))}
    assert sorted(rows) == [d.isoformat() for d in SESSIONS[59:66]]
    assert [rows[d.isoformat()] for d in SESSIONS[59:63]] == ["\\N"] * 4
    assert all(rows[d.isoformat()] != "\\N" for d in SESSIONS[63:66])


#: History fields whose values over a range are the per-date ones to the last digit (ADR 0158).
EXACT_FIELDS = {
    **{name: node for name, node in HISTORY_FIELDS.items() if name not in ("raw_mean", "std")},
    "lowest": window("min", ref("close"), 8), "before": lag(ref("close"), 1), "up_days": UP_DAYS["left"],
    "high_pct": {"type": "rank", "of": window("max", ref("close"), 6), "direction": "desc", "within": ref("sector")},
}
BACK = lag(ref("close"), 20)


def _two(kind: str) -> dict:
    return {"type": kind, "left": BACK, "right": ref("highadj")}


#: Each node that may sit between two history nodes, around a look-back of 20 sessions (ADR 0158).
STRICT_NODES = {
    **{kind: {"type": "count", "when": _two(kind), "sessions": lit(3)}
       for kind in ("gt", "gte", "lt", "lte", "eq", "neq")},
    **{kind: window("max", _two(kind), 3) for kind in ("add", "sub", "mul", "div")},
    **{kind: window("min", {"type": kind, "args": [BACK, ref("highadj")]}, 3) for kind in ("min", "max")},
    "in": {"type": "count", "when": {"type": "in", "value": BACK, "items": [30, 31.5]}, "sessions": lit(3)},
    "not": {"type": "count", "when": {"type": "not", "item": _two("gt")}, "sessions": lit(3)},
    "abs": window("max", {"type": "abs", "arg": BACK}, 3),
    "pow": window("max", {"type": "pow", "base": BACK, "exponent": lit(2)}, 3),
    "as_raw": {"type": "count", "when": gt({"type": "as_raw", "of": BACK}, ref("closeunadj")), "sessions": lit(3)},
}
#: A look-back inside each other history node: like the nodes above, unknown until it has every session.
NESTED_HISTORY = {
    "lag_x": lag(window("max", ref("close"), 20), 3),
    "since_x": {"type": "since", "when": gt(ref("close"), BACK), "sessions": lit(3)},
    "value_at_x": {"type": "value_at", "when": gt(ref("close"), BACK),
                   "of": lag(ref("highadj"), 4), "sessions": lit(3)},
}
#: Nodes that can be known when an input isn't, in a count that is then known in fewer sessions.
HIDING_NODES = {
    "any": {"type": "any", "items": [gt(ref("close"), lit(5)), gt(ref("close"), BACK)]},
    "all": {"type": "all", "items": [gt(ref("close"), lit(500)), gt(ref("close"), BACK)]},
    "if": {"type": "if", "when": gt(ref("close"), lit(5)), "then": STOCK, "otherwise": gt(ref("close"), BACK)},
    "coalesce": gt(ref("close"), {"type": "coalesce", "args": [BACK, lit(5)]}),
    "is_known": {"type": "is_known", "arg": BACK},
}
#: DDD and ETF1 are left out and have rows; ETF1 fails the filter. NEW and HALT have short histories.
LISTED = ["AAA", "BBB", "CCC", "GAP", "HALT", "NEW", "NUL"]


@_needs_local
@pytest.mark.parametrize("start", [START, SESSIONS[0]], ids=["mid_history", "from_the_first_session"])
def test_listed_tickers_history_rows_over_a_range_equal_the_per_date_rows_on_every_date(start):
    query = parse_query(_query(fields={"ticker": ref("ticker"), **EXACT_FIELDS},
                               where={"type": "all", "items": [RISING, STOCK]}))
    assert why_range_can_differ(query) is None
    sql, values = held_rows_range_to_sql(query, start=start, end=END, tickers=LISTED)
    got = _tsv(_ch(f"{_set(values)} {sql} FORMAT TSV;"))
    batch = []
    for day in SESSIONS[SESSIONS.index(start):]:
        per_sql, per_values = held_rows_to_sql(query, as_of=day, tickers=LISTED)
        batch.append(f"{_set(per_values)} SELECT '{day}', ticker, * FROM ({per_sql}) FORMAT TSV;")
    assert got == _tsv(_ch(" ".join(batch)))
    # Seven tickers on each session but NO_ROWS, less the sessions HALT, NEW and GAP miss.
    assert len(got) == {START: 343, SESSIONS[0]: 552}[start]


@_needs_local
def test_a_look_back_inside_each_strict_node_over_a_range_equals_the_per_date_rows():
    """HALT and NEW have too few sessions for part of the range, and NUL has unknown closes."""
    query = parse_query(_query(fields={"ticker": ref("ticker"), **STRICT_NODES, **NESTED_HISTORY}))
    assert why_range_can_differ(query) is None
    sql, values = held_rows_range_to_sql(query, start=START, end=END, tickers=LISTED)
    got = _tsv(_ch(f"{_set(values)} {sql} FORMAT TSV;"))
    batch = []
    for day in SESSIONS[SESSIONS.index(START):]:
        per_sql, per_values = held_rows_to_sql(query, as_of=day, tickers=LISTED)
        batch.append(f"{_set(per_values)} SELECT '{day}', ticker, * FROM ({per_sql}) FORMAT TSV;")
    assert got == _tsv(_ch(" ".join(batch)))
    # A count over 3 sessions that each look back 20 needs 23 sessions, and NEW lists at SESSIONS[49].
    new = {row[0]: row[3] for row in got if row[1] == "NEW"}
    assert [new[d.isoformat()] == "\\N" for d in (SESSIONS[69], SESSIONS[71], SESSIONS[72])] == [True, True, False]


def test_every_node_of_the_language_is_proven_or_read_per_date():
    inner = {"lit", "ref"}  # leaves: nothing can sit inside them
    history = {"lag", "window", "count", "since", "value_at"}  # EXACT_FIELDS
    assert {cls.model_fields["type"].default for cls in STRICT_TYPES} == set(STRICT_NODES) | inner
    # A rank can't sit inside a history node: Check refuses it.
    assert {cls.model_fields["type"].default for cls in NODE_TYPES} == (
        set(STRICT_NODES) | set(HIDING_NODES) | inner | history | {"rank"})


@pytest.mark.parametrize("node, reason", [
    *((window(fn, ref("close"), 5),
        f"it reads the {word} of close over the last 5 sessions, which can differ in the last digit")
      for fn, word in (("mean", "average"), ("sum", "total"), ("std", "standard deviation"))),
    (lag(window("mean", ref("close"), 5), 2),
     "it reads the average of close over the last 5 sessions, which can differ in the last digit"),
    ({"type": "rank", "of": window("sum", ref("close"), 5), "direction": "desc"},
     "it reads the total of close over the last 5 sessions, which can differ in the last digit"),
    *(({"type": "count", "when": HIDING_NODES[kind], "sessions": lit(3)},
       f"it looks back over sessions at “{title}”, which can be known before the stock has every session "
       "looked back at inside it")
      for kind, title in (("any", "Any of"), ("all", "All of"), ("if", "If, then, otherwise"),
                          ("coalesce", "First known"), ("is_known", "Is known"))),
    (window("max", ref("close"), 5), None),
    (UP_DAYS["left"], None),
    # Without history inside it, or with none around it, such a node changes nothing.
    (window("max", {"type": "coalesce", "args": [ref("close"), lit(0)]}, 5), None),
    ({"type": "coalesce", "args": [BACK, lit(0)]}, None),
])
def test_only_history_proven_identical_is_read_over_a_range(node, reason):
    for query in (_query(fields={"ticker": ref("ticker"), "x": node}), _query(where=gt(node, lit(1))),
                  _query(order_by=[{"expr": node, "direction": "asc"}])):
        assert why_range_can_differ(parse_query(query)) == reason


def test_a_history_query_reading_a_sibling_field_is_refused_over_a_range():
    from sigmarail.lang import SqlLoweringError

    query = parse_query(_query(where=gt(ref("price_vs_sma30w"), lag(ref("closeunadj"), 5))))
    with pytest.raises(SqlLoweringError, match="sibling-table fields"):
        query_range_to_sql(query, start=START, end=END)


# --- the reader (rules 1, 2, 5, 6) --------------------------------------------------------------

class _Result:
    def __init__(self, data: dict):
        self.column_names = [c["name"] for c in data["meta"]]
        self.result_rows = [tuple(r) for r in data["data"]]


class LocalClient:
    """Runs each statement in ``clickhouse local`` on the fixture: real ClickHouse, no server."""

    def __init__(self, fixture: str = FIXTURE):
        self.fixture = fixture
        self.statements: list[tuple[str, dict]] = []

    def query(self, sql, parameters=None, settings=None):
        self.statements.append((sql, dict(settings or {})))
        flags = [f"--{k}={v}" for k, v in (settings or {}).items()]
        out = subprocess.run(
            ["clickhouse", "local", "--multiquery", *flags],
            input=self.fixture + f"{_set(parameters or {})} {sql} FORMAT JSONCompact "
            "SETTINGS output_format_json_quote_64bit_integers = 0;",
            capture_output=True, text=True, timeout=300, check=True).stdout
        return _Result(json.loads(out))


LINES = [ABOVE_MEAN, STOCK, {"type": "lt", "left": ref("close"), "right": lit(45)}]
COUNTED = _query(fields={"ticker": ref("ticker"), "sector": ref("sector")},
                 where={"type": "all", "items": LINES},
                 order_by=[{"expr": ref("close"), "direction": "desc"}], limit=lit(2))


@_needs_local
def test_left_and_alone_equal_the_funnel_on_every_date_and_members_by_sector_equal_the_rows():
    client = LocalClient()
    answer = condition_counts(COUNTED, start=START, end=END, client=client, bucket="session", group_by="sector",
                              chunk_sessions=20)
    series = answer["series"]
    document = {"kind": "sigmarail.strategy", "version": 3, "name": "t", "params": {}, "defs": {},
                "universe": {"query": COUNTED, "rules": []}}

    def funnel_on(day):
        _, sql, values, _ = funnel_sql(document, day)
        return sql, values
    rows = _per_date(funnel_on)
    query = parse_query(COUNTED)
    members = _per_date(lambda day: query_to_sql(query, as_of=day))
    unlimited = parse_query({k: v for k, v in COUNTED.items() if k != "limit"})
    matched = _per_date(lambda day: query_to_sql(unlimited, as_of=day))
    lines = [{"path": f"where.items[{i}]"} for i in range(len(LINES))]
    days = [d.isoformat() for d in SESSIONS[SESSIONS.index(START):]]
    assert series["start"] == days and series["sessions"] == [1] * len(days)
    sectors = {s["sector"]: s for s in series["sectors"]}
    for k, day in enumerate(days):
        if day == NO_ROWS.isoformat():
            assert series["counted"][k] == 0
            assert series["query"]["scanned"]["mean"][k] is None
            assert all(line[c]["least"][k] is None for line in series["lines"] for c in ("left", "alone", "unknown"))
            assert all(s["members"]["most"][k] is None for s in series["sectors"])
            continue
        truth = [tuple(None if v == "\\N" else v in ("1", "true") for v in row[1:]) for row in rows[day]]
        want = count_funnel(lines, truth, 2)
        assert series["query"]["scanned"]["mean"][k] == want["rows_scanned"], day
        assert series["query"]["matched"]["mean"][k] == want["matched"], day
        assert series["query"]["members"]["mean"][k] == want["members"], day
        assert series["query"]["cut"]["mean"][k] == want["matched"] - want["members"], day
        for mine, theirs in zip(series["lines"], want["lines"], strict=True):
            assert mine["left"]["mean"][k] == theirs["after"], (day, mine["path"])
            assert mine["alone"]["mean"][k] == theirs["removes_alone"], (day, mine["path"])
            assert mine["unknown"]["mean"][k] == theirs["unknown"], (day, mine["path"])
        for name, entry in sectors.items():
            key = "" if name is None else name
            by_sector = [r for r in matched.get(day, []) if (r[1] if r[1] != "\\N" else "") == key]
            in_members = [r for r in members.get(day, []) if (r[1] if r[1] != "\\N" else "") == key]
            assert entry["matched"]["mean"][k] == len(by_sector), (day, name)
            assert entry["members"]["mean"][k] == len(in_members), (day, name)
    assert answer["summary"]["not_counted_sessions"] == [NO_ROWS.isoformat()]
    assert len([s for s, _ in client.statements if "countIf" in s]) == 3, "56 sessions in chunks of 20"


TINY = [date(2031, 1, 6), date(2031, 1, 7), date(2031, 1, 8), date(2031, 1, 13)]


@_needs_local
def test_counts_hand_worked_from_three_tickers_on_four_sessions():
    """Hand-worked: lines A (close > 10) and B (close < 30), limit 1, in week buckets.

    8 Jan is a calendar session with no screener rows, so it is not counted.
    """
    query = _query(where={"type": "all", "items": [gt(ref("close"), lit(10)),
                                                    {"type": "lt", "left": ref("close"), "right": lit(30)}]},
                   order_by=[{"expr": ref("close"), "direction": "desc"}], limit=lit(1))
    client = LocalClient(TINY_FIXTURE)
    out = condition_counts(query, start="2031-01-06", end="2031-01-13", client=client, bucket="week",
                           settings={"max_memory_usage": 3_000_000_000}, chunk_sessions=2)
    # Per session (X, Y, Z):           A: close>10   B: close<30   left A, left B   alone A, alone B  unknown A, B
    # 6 Jan  X 5,  Y 20, Z NULL  ->  f t u / t t u      1, 1            1 (X), 0        1, 1
    # 7 Jan  X 15, Y 25, Z 40    ->  t t t / t t f      3, 2            0, 1 (Z)        0, 0
    # 8 Jan  no rows             ->  not counted
    # 13 Jan X 12, Y 50          ->  t t / t f          2, 1            0, 1 (Y)        0, 0
    # members = min(matched, 1): 1, 1, -, 1; cut: 0, 1, -, 0.
    s = out["series"]
    assert s["bucket"] == "week" and s["start"] == ["2031-01-06", "2031-01-13"] and s["end"] == ["2031-01-08", "2031-01-13"]
    assert s["sessions"] == [3, 1] and s["counted"] == [2, 1]
    a, b = s["lines"]
    assert a["path"] == "where.items[0]" and a["text"] == "close is above 10"
    assert a["left"] == {"mean": [2.0, 2.0], "least": [1, 2], "most": [3, 2]}
    assert b["left"] == {"mean": [1.5, 1.0], "least": [1, 1], "most": [2, 1]}
    assert a["alone"] == {"mean": [0.5, 0.0], "least": [0, 0], "most": [1, 0]}
    assert b["alone"] == {"mean": [0.5, 1.0], "least": [0, 1], "most": [1, 1]}
    assert a["unknown"]["most"] == [1, 0] and b["unknown"]["mean"] == [0.5, 0.0]
    assert s["query"]["scanned"] == {"mean": [3.0, 2.0], "least": [3, 2], "most": [3, 2]}
    assert s["query"]["cut"] == {"mean": [0.5, 0.0], "least": [0, 0], "most": [1, 0]}
    summary = out["summary"]
    assert summary["sessions"] == 4 and summary["counted"] == 3 and summary["not_counted_sessions"] == ["2031-01-08"]
    assert summary["cut_sessions"] == 1
    assert summary["query"]["members"] == {"mean": 1.0, "least": 1, "most": 1}
    assert summary["lines"][0]["left"] == {"mean": 2.0, "least": 1, "most": 3}
    assert summary["lines"][1]["alone"] == {"mean": 0.67, "least": 0, "most": 1}
    assert out["limit"] == 1
    # The calendar read and two count statements (chunks of two sessions), each with the caller's cap.
    assert [settings for _, settings in client.statements] == [{"max_memory_usage": 3_000_000_000}] * 3


RISING = gt(ref("close"), lag(ref("close"), 1))
RATED = gt(ref("technical_rating"), lit(80))


@_needs_local
def test_a_condition_that_looks_back_is_counted_beside_a_returned_rating():
    """ADR 0080 rule 5: Check refuses this query, but its conditions compile on their own.

    7 Jan, close above the close one session before: X 15 > 5 and Y 25 > 20 pass, Z 40 > NULL is unknown.
    """
    query = _query(fields={"ticker": ref("ticker"), "rating": ref("technical_rating")}, where=RISING)
    assert unsupported_look_back_reads(parse_query(query)) == [("fields.rating", "technical_rating")]
    out = condition_counts(query, start="2031-01-07", end="2031-01-07", client=LocalClient(TINY_FIXTURE),
                           bucket="session")
    s = out["series"]
    assert s["query"]["scanned"]["mean"] == [3] and s["query"]["matched"]["mean"] == [2]
    assert s["lines"][0]["left"]["mean"] == [2] and s["lines"][0]["unknown"]["mean"] == [1]


@pytest.mark.parametrize("read", ["counts", "funnel"])
def test_a_look_back_and_a_rating_both_in_the_conditions_are_refused_before_any_count(read):
    query = _query(where={"type": "all", "items": [RISING, RATED]})
    assert unsupported_look_back_reads(parse_query(query)) == [("where", "technical_rating")]
    document = {"kind": "sigmarail.strategy", "version": 3, "name": "t", "params": {}, "defs": {},
                "universe": {"query": query, "rules": []}}
    with pytest.raises(UniverseQueryError) as raised:
        if read == "counts":
            counts_sql(Prepared(query, {}), START, END)
        else:
            funnel_sql(document, START)
    [problem] = raised.value.diagnostics
    assert problem["code"] == "not_compilable"
    assert "sibling-table fields" in problem["message"] and "technical_rating" in problem["message"]


TINY_FIXTURE = """
CREATE TABLE screener_price_tech_daily (ticker String, date Date, close Nullable(Float64), sector Nullable(String),
  security_type String, lastupdated DateTime) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32, build_id UInt64 DEFAULT 0)
  ENGINE = ReplacingMergeTree ORDER BY date;
INSERT INTO daily_price_sequence (date, trade_day_num) VALUES ('2031-01-06', 1), ('2031-01-07', 2), ('2031-01-08', 3),
  ('2031-01-13', 4);
INSERT INTO screener_price_tech_daily VALUES
  ('X', '2031-01-06', 5, 'Tech', 'common_stock', now()), ('Y', '2031-01-06', 20, 'Tech', 'common_stock', now()),
  ('Z', '2031-01-06', NULL, 'Energy', 'common_stock', now()),
  ('X', '2031-01-07', 15, 'Tech', 'common_stock', now()), ('Y', '2031-01-07', 25, 'Tech', 'common_stock', now()),
  ('Z', '2031-01-07', 40, 'Energy', 'common_stock', now()),
  ('X', '2031-01-13', 12, 'Tech', 'common_stock', now()), ('Y', '2031-01-13', 50, 'Tech', 'common_stock', now());
"""


def test_a_base_query_is_counted_on_the_same_sessions_and_invalid_input_is_refused_before_reading():
    class Never:
        def query(self, *a, **k):
            raise AssertionError("nothing reads ClickHouse before the input checks")

    with pytest.raises(UniverseQueryError) as raised:
        condition_counts(COUNTED, start="2024-03-01", end="2024-02-01", client=Never(), bucket="day",
                         group_by="industry")
    assert [d["code"] for d in raised.value.diagnostics] == ["invalid_range", "invalid_bucket", "invalid_group_by"]
    with pytest.raises(UniverseQueryError) as raised:
        condition_counts(COUNTED, start=START, end=END, client=Never(),
                         base=_query(where=gt(ref("no_such_field"), lit(1))))
    assert raised.value.diagnostics[0]["path"].startswith("base.")


def test_buckets_and_stats():
    assert bucket_start(date(2031, 1, 9), "week") == date(2031, 1, 6)
    assert bucket_start(date(2031, 5, 9), "quarter") == date(2031, 4, 1)
    assert bucket_start(date(2031, 5, 9), "year") == date(2031, 1, 1)
    assert stats([3, None, 4, 8]) == {"mean": 5.0, "least": 3, "most": 8}
    assert stats([None]) == {"mean": None, "least": None, "most": None}
    assert chunks(TINY, 3) == [(TINY[0], TINY[2]), (TINY[3], TINY[3])]


def test_the_count_statement_counts_each_line_in_clickhouse():
    sql, values = counts_sql(Prepared(COUNTED, {}), START, END, sector=True)
    assert "countIf(first_out = 0 OR first_out > 3) AS left_2" in sql and "countIf(NOT t1 AND passed = 2) AS alone_1" in sql
    assert 'GROUP BY "date", sector_key' in sql and values["range_start"] == START.isoformat()


@_needs_local
def test_matched_and_members_use_the_whole_querys_warm_up_as_the_preview_does():
    """The lines need 5 sessions, the sort key 60: the run and the preview read the warm-up the 60
    sessions need (history_from), so HALT, back from its halt, is judged on its first sessions back
    from the rows before it. Counts that warmed up for the lines alone left HALT unknown on those
    sessions, out of matched but in members (whose statement lowers the sort key too)."""
    query = _query(fields={"ticker": ref("ticker"), "sector": ref("sector")}, where=ABOVE_MEAN,
                   order_by=[{"expr": window("mean", ref("close"), 60), "direction": "desc"}], limit=lit(100))
    first, last = SESSIONS[57], SESSIONS[66]
    out = condition_counts(query, start=first, end=last, client=LocalClient(), bucket="session", group_by="sector")
    unlimited = parse_query({k: v for k, v in query.items() if k != "limit"})
    preview: dict[str, list[list[str]]] = {}
    batch = []
    for day in SESSIONS[57:67]:
        sql, values = query_to_sql(unlimited, as_of=day)
        batch.append(f"{_set(values)} SELECT '{day}', * FROM ({sql}) FORMAT TSV;")
    for row in _tsv(_ch(" ".join(batch))):
        preview.setdefault(row[0], []).append(row[1:])
    s = out["series"]
    halt_days = 0
    for k, day in enumerate(s["start"]):
        rows = preview.get(day, [])
        halt_days += any(r[0] == "HALT" for r in rows)
        assert s["query"]["matched"]["mean"][k] == len(rows), day
        assert s["lines"][0]["left"]["mean"][k] == len(rows), day
        for entry in s["sectors"]:
            assert entry["members"]["mean"][k] <= entry["matched"]["mean"][k], (day, entry["sector"])
    assert halt_days > 0, "HALT passes on a session it is back from its halt, so the case is tested"


@_needs_local
def test_a_universe_query_with_the_strategys_params_and_defs_is_counted():
    """A strategy's Universe query reads its params (values) and defs: the defs are inlined as the
    funnel inlines them, the params bound as the preview binds them. Same tiny fixture and counts as
    the hand-worked test: A is a def (close > param floor = 10), B is close < 30."""
    defs = {"above_floor": gt(ref("close"), ref("floor", "param"))}
    query = _query(where={"type": "all", "items": [{"type": "ref", "ns": "def", "field": "above_floor"},
                                                    {"type": "lt", "left": ref("close"), "right": lit(30)}]},
                   order_by=[{"expr": ref("close"), "direction": "desc"}], limit=lit(1))
    out = condition_counts(query, start="2031-01-06", end="2031-01-13", client=LocalClient(TINY_FIXTURE),
                           bucket="session", params={"floor": 10}, defs=defs, base=query)
    a, b = out["series"]["lines"]
    assert a["text"] == "close is above parameter floor"
    assert a["left"]["most"] == [1, 3, None, 2] and b["alone"]["most"] == [0, 1, None, 1]
    assert out["base"]["series"]["lines"][0]["left"]["most"] == [1, 3, None, 2]
    with pytest.raises(UniverseQueryError) as raised:
        condition_counts(query, start="2031-01-06", end="2031-01-13", client=LocalClient(TINY_FIXTURE),
                         params={"floor": 10}, defs={})
    assert raised.value.diagnostics[0]["code"] == "unknown_def"


def test_the_count_statement_grows_with_each_condition_not_with_its_square_or_the_range():
    """The statement goes to ClickHouse whole, under its max_query_size (256 KiB by default): the
    dates are parameters, and each condition adds a fixed amount. 100 conditions, each a 20-session
    mean of a lag, over 29 years, are under half the limit."""
    def cond(i):
        return gt(ref("close"), window("mean", lag(ref("close"), i + 1), 20 + i))

    def size(n, start):
        query = _query(where={"type": "all", "items": [cond(i) for i in range(n)]})
        return len(counts_sql(Prepared(query, {}), start, date(2026, 12, 10), sector=True)[0].encode())

    assert size(100, date(1998, 1, 2)) == size(100, date(2026, 1, 2)) < 128 * 1024
    assert size(100, START) - size(50, START) < 1.05 * (size(50, START) - size(1, START)) * 50 / 49
