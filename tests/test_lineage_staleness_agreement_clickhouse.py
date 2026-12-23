"""The stale-piece query by running sums agrees with the query it replaced (ADR 0141 rule 6).

``staleness_sql`` finds each piece's input fingerprints from running totals; ``staleness_sql_by_join``
is the query as it was, which joins each piece to every source piece of its ticker. On synthetic
``build_state`` rows the two must give the same cause and the same full input map for every piece,
and a wrong running-sums query must not pass the comparison.

A second set of tests works the fingerprints out by hand: the pieces in a window are listed in the
test, their hashes read one piece at a time, and the sum taken in Python.
"""

from __future__ import annotations

import hashlib
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import lineage
from sigmarail import ticker_gate
from sigmarail.lineage import Node, SourceInput
from sigmarail.populate_retry import RetryFailed, RetryingClient, is_memory_error
from sigmarail.refresh_scope import Lookback, SourceRead, TransformLineage

pytestmark = pytest.mark.integration

DB = "t1326_staleness_agreement"
NO = fpm.NO_PERIOD
GATE = ticker_gate.GATE_VIEW
CODE = 12345
SETTINGS = dict(lineage.QUERY_SETTINGS)
COLUMNS = ["table", "kind", "ticker", "period_start", "period_end", "fp", "fp_cols", "code_fp",
           "input_fp", "build_id", "built_at"]
#: ``sep`` is read on the column set 7, which its pieces carry in ``fp_cols``; every other
#: source on a set its pieces lack, so the piece's whole fingerprint is read.
SEP_SET = 7
_clock = [datetime(2026, 1, 1, tzinfo=timezone.utc)]


def _fp(*parts) -> int:
    text = "|".join(str(p) for p in parts).encode()
    return int.from_bytes(hashlib.blake2b(text, digest_size=8).digest(), "big")


def _month(year, month):
    end = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return date(year, month, 1), end


def _year(year):
    return date(year, 1, 1), date(year, 12, 31)


def _row(table, kind, ticker, start, end, *, fp=None, code_fp=0, input_fp=None):
    _clock[0] += timedelta(seconds=1)
    fp = _fp(table, kind, ticker, start) if fp is None else fp
    fp_cols = {SEP_SET: _fp("cols", table, ticker, start)} if table == "sep" else {}
    return [table, kind, ticker, start, end, fp, fp_cols, code_fp, input_fp or {}, "", _clock[0]]


def _source_rows():
    rows = []
    months = [_month(2026, m) for m in range(1, 7)]
    sep = {
        # Year pieces, this year's months, and a month still stored beside the year that holds it.
        "AAA": [_year(2023), _year(2024), _year(2025), _month(2025, 6), *months],
        "BBB": [_year(2025), *months],
        # Gaps: nothing in 2024 or 2025, and only two months of 2026.
        "GAP": [_year(2023), _month(2026, 2), _month(2026, 5)],
        "SPY": [_year(2023), _year(2024), _year(2025), *months],
        "QQQ": [_year(2025), *months[2:]],
    }
    for ticker, periods in sep.items():
        rows += [_row("sep", "ticker_period", ticker, s, e) for s, e in periods]
    # ``sfp`` has pieces for two tickers only: BBB, GAP and QQQ have no source piece in it.
    for ticker in ("AAA", "SPY"):
        rows += [_row("sfp", "ticker_period", ticker, s, e) for s, e in (_year(2025), *months[:3])]
    # One piece per ticker and no period. GAP has none.
    rows += [_row("tickers", "ticker", t, NO, NO) for t in ("AAA", "BBB", "SPY", "QQQ")]
    # Shell days (ADR 0135 rule 11), cut by ticker and period and by date.
    rows += [_row(GATE, "ticker_period", "AAA", *_month(2026, 2)),
             _row(GATE, "ticker_period", "BBB", *_year(2025)),
             _row(GATE, "ticker_period", "SPY", *_month(2026, 4))]
    rows += [_row(GATE, "date", "", d, d) for d in (date(2026, 2, 10), date(2026, 4, 21))]
    # A date source with gaps: every third day.
    day = date(2025, 11, 1)
    while day <= date(2026, 6, 30):
        rows.append(_row("calendar", "date", "", day, day))
        day += timedelta(days=3)
    # A source that is one piece.
    rows.append(_row("spans", "table", "", NO, NO))
    return rows


def _node(target, kind="ticker_period", *, lookback=Lookback("all"), lookahead=0, benchmarks=(),
          sources=("sep",), self_reach=0):
    grain = "ticker" if kind == "ticker_period" else "date"
    reads = {s: SourceRead(("close",)) for s in (*sources, target)}
    return Node(
        spec=None,
        lineage=TransformLineage(target, tuple(sources), grain, lookback, lookahead, tuple(benchmarks),
                                 reads, self_reach),
        target=target, kind=kind, date_column="date", keys=["ticker", "date"], columns=[], final=True,
        scoped=True, ranged=True, code_fp=CODE,
    )


SEP = SourceInput("sep", "ticker", "ticker_period", SEP_SET, True)
SFP = SourceInput("sfp", "ticker", "ticker_period", 9, True)
TICKERS = SourceInput("tickers", "ticker", "ticker", 9)
SHELL = SourceInput(GATE, "ticker", "ticker_period", input_only=True)
CALENDAR = SourceInput("calendar", "date", "date", 9)
SPANS = SourceInput("spans", "all", "table", 9)
MISSING = SourceInput("nowhere", "none", "")
PER_TICKER = [SEP, SFP, TICKERS, SHELL, CALENDAR, SPANS, MISSING]


def _self(target):
    return SourceInput(target, "self", "ticker_period", 9)


#: name -> (node, inputs). The per-ticker cases differ in window and benchmarks; each reads every
#: kind of source.
CASES = {
    "unbounded": (_node("t_unbounded"), PER_TICKER),
    "zero": (_node("t_zero", lookback=Lookback("days", 0)), PER_TICKER),
    # One day back reaches the last day of the month before; 16 sessions ahead are 31 days, which
    # from the end of March reach 1 May: a source piece on each edge of the window.
    "edges": (_node("t_edges", lookback=Lookback("days", 1), lookahead=16), PER_TICKER),
    "days": (_node("t_days", lookback=Lookback("days", 45), benchmarks=("SPY",)), PER_TICKER),
    "sessions_ahead": (
        _node("t_ahead", lookback=Lookback("sessions", 20), lookahead=5, benchmarks=("SPY", "QQQ")),
        PER_TICKER,
    ),
    "all_ahead": (_node("t_all_ahead", lookback=Lookback("days", 400), lookahead=None, benchmarks=("SPY",)),
                  PER_TICKER),
    "everything": (_node("t_everything", lookahead=None, benchmarks=("QQQ", "SPY", "QQQ")), PER_TICKER),
    "self": (_node("t_self", lookback=Lookback("days", 45), benchmarks=("SPY",), self_reach=1),
             [SEP, SHELL, _self("t_self")]),
    "by_date": (
        _node("d_days", "date", lookback=Lookback("days", 10), lookahead=2, sources=("calendar",)),
        [CALENDAR, SPANS, SourceInput(GATE, "date", "date", input_only=True)],
    ),
    "by_date_unbounded": (_node("d_all", "date", sources=("calendar",)), [CALENDAR, SPANS]),
    "table": (_node("one", "table", sources=("spans",)), [SPANS, SourceInput("calendar", "all", "date", 9)]),
}


def _database(request, name):
    """A database with ``build_state`` and ``lineage_work``, seeded; dropped after the tests."""
    import clickhouse_connect
    from sigmarail.config import get_schema_files
    from sigmarail.sql_script import split_sql_statements

    if "SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT" not in os.environ:
        request.getfixturevalue("global_client")

    def connect(database):
        return clickhouse_connect.get_client(
            host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
            port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
            username="default", password="", database=database,
        )

    admin = connect("default")
    admin.command(f"DROP DATABASE IF EXISTS {name}")
    admin.command(f"CREATE DATABASE {name}")
    request.addfinalizer(lambda: admin.command(f"DROP DATABASE IF EXISTS {name}"))
    client = connect(name)
    for schema in get_schema_files():
        if schema.name.endswith(("build_state.sql", "lineage_work.sql")):
            for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
                client.command(statement)
    _seed(client)
    return client


@pytest.fixture(scope="module")
def client(request):
    """Read by every test; none of them writes to it."""
    return _database(request, DB)


@pytest.fixture
def scratch(request):
    """A copy of the same rows for a test that writes."""
    return _database(request, DB + "_scratch")


def _rows(client, sql):
    return sorted(tuple(r) for r in client.query(sql, settings=SETTINGS).result_rows)


def _delete(client, table, ticker, start):
    client.command(
        f"ALTER TABLE build_state DELETE WHERE `table` = '{table}' AND ticker = '{ticker}' "
        f"AND period_start = '{start}'", settings={"mutations_sync": 2},
    )


def _seed(client):
    """Sources, then every target recorded as current, then the changes that make pieces stale."""
    client.insert("build_state", _source_rows(), column_names=COLUMNS)
    for node, inputs in CASES.values():
        expected = _rows(client, lineage.expected_sql(node, inputs))
        # The pieces first, so a view that reads its own previous piece has one to read.
        client.insert("build_state", [_row(node.target, node.kind, *key, code_fp=CODE) for key in expected],
                      column_names=COLUMNS)
        current = _rows(client, lineage.staleness_sql_by_join(node, inputs, all_rows=True, orphans=False))
        recorded = []
        for ticker, start, end, _cause, input_fp in current:
            if ticker == "BBB" and start == date(2026, 6, 1):
                continue  # left unrecorded below: a new piece
            if ticker == "BBB" and start == date(2026, 2, 1):
                input_fp = {k: v for k, v in input_fp.items() if k != GATE}  # recorded before shell days
            if ticker == "AAA" and start == date(2026, 2, 1):
                input_fp = {k: v for k, v in input_fp.items() if k != GATE}
            if ticker == "QQQ" and start == date(2026, 4, 1):
                input_fp = {k: v for k, v in input_fp.items() if k != "sfp"}  # a required entry missing
            code = 999 if ticker == "GAP" and start == date(2023, 1, 1) else CODE
            recorded.append(_row(node.target, node.kind, ticker, start, end, code_fp=code, input_fp=input_fp))
        client.insert("build_state", recorded, column_names=COLUMNS)
        if node.kind == "ticker_period":
            _delete(client, node.target, "BBB", date(2026, 6, 1))
            # A recorded piece of a ticker no source has: an orphan.
            client.insert("build_state", [_row(node.target, node.kind, "ZZZ", *_month(2026, 1), code_fp=CODE)],
                          column_names=COLUMNS)
        if node.kind == "date":
            # A recorded date outside the sources' span: an orphan.
            client.insert("build_state", [_row(node.target, "date", "", date(2031, 1, 1), date(2031, 1, 1),
                                               code_fp=CODE)], column_names=COLUMNS)
    # Source pieces are written again. The two of sep change outside the columns its readers
    # read (fp_cols stays), so no reader is stale on them; the others change for their readers.
    client.insert("build_state", [
        _row("sep", "ticker_period", "AAA", *_month(2026, 3), fp=1),
        _row("sep", "ticker_period", "SPY", *_year(2024), fp=2),
        _row("sfp", "ticker_period", "AAA", *_month(2026, 1), fp=3),
        _row("tickers", "ticker", "QQQ", NO, NO, fp=4),
        _row("calendar", "date", "", date(2026, 1, 3), date(2026, 1, 3), fp=5),
        _row("t_self", "ticker_period", "QQQ", *_month(2026, 4), fp=6, code_fp=CODE,
             input_fp=dict(client.query(
                 "SELECT input_fp FROM build_state FINAL WHERE `table` = 't_self' AND ticker = 'QQQ' "
                 "AND period_start = '2026-04-01'").result_rows[0][0])),
    ], column_names=COLUMNS)
    # sep changes on the columns its readers read, for one piece.
    client.command(
        "ALTER TABLE build_state UPDATE fp_cols = map(7, 77) WHERE `table` = 'sep' AND ticker = 'BBB' "
        "AND period_start = '2026-04-01'", settings={"mutations_sync": 2},
    )
    # A source piece is removed. Its target piece stays expected, as recorded inside the span.
    _delete(client, "sep", "AAA", date(2026, 5, 1))
    _delete(client, "sep", "SPY", date(2026, 2, 1))
    _delete(client, "calendar", "", date(2026, 3, 13))


def _both(client, node, inputs, **options):
    old = _rows(client, lineage.staleness_sql_by_join(node, inputs, **options))
    new = _rows(client, lineage.staleness_sql(node, inputs, **options))
    return old, new


# --- agreement ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_piece_has_the_same_cause_and_input_map(client, name):
    node, inputs = CASES[name]
    old, new = _both(client, node, inputs, all_rows=True)
    assert new == old
    assert len(old) >= 1
    stale_old, stale_new = _both(client, node, inputs)
    assert stale_new == stale_old == [r for r in old if r[3]]
    chunk_old, chunk_new = _both(client, node, inputs, all_rows=True, orphans=False)
    assert chunk_new == chunk_old == [r for r in old if r[3] != "orphan"]


def test_the_cases_hold_every_cause(client):
    causes = set()
    for node, inputs in CASES.values():
        causes |= {r[3] for r in _rows(client, lineage.staleness_sql_by_join(node, inputs, all_rows=True))}
    assert causes == {
        "", "new", "code", "orphan", "input:sep", "input:sfp", "input:tickers", "input:calendar",
        "input:t_self", f"input:{GATE}",
    }


@pytest.mark.parametrize("name", ["days", "sessions_ahead", "self", "everything"])
def test_a_restriction_and_a_list_of_pieces_agree(client, name):
    node, inputs = CASES[name]
    restrict = "ticker IN ('AAA', 'SPY') AND period_end >= '2026-02-01'"
    old, new = _both(client, node, inputs, restrict=restrict, all_rows=True)
    assert new == old and len(old) >= 5
    pieces = ("SELECT 'AAA' AS ticker, toDate('2026-03-01') AS period_start, toDate('2026-03-31') AS period_end "
              "UNION ALL SELECT 'GAP', toDate('2026-05-01'), toDate('2026-05-31') "
              "UNION ALL SELECT 'NEW', toDate('2026-05-01'), toDate('2026-05-31')")
    old, new = _both(client, node, inputs, pieces=pieces, all_rows=True)
    assert new == old and len(old) == 3


# --- the comparison can fail -------------------------------------------------------------------


def _drop_lower_total(sql):
    """The pieces that end before the window are no longer taken away."""
    assert "toUInt64(a0_v - b0_v)" in sql
    return sql.replace("toUInt64(a0_v - b0_v)", "a0_v")


def _window_start_a_day_late(sql):
    """A sep piece that ends on the window's first day is left out."""
    assert "b0.b0_k < e.lo" in sql
    return sql.replace("b0.b0_k < e.lo", "b0.b0_k <= e.lo")


def _window_end_a_day_early(sql):
    """A sep piece that starts on the window's last day is left out."""
    assert "a0.a0_k <= e.hi" in sql
    return sql.replace("a0.a0_k <= e.hi", "a0.a0_k < e.hi")


def _drop_benchmark(sql):
    """The benchmark's pieces are not added."""
    assert "ma0_0_v" in sql
    return sql.replace("if(e.ticker = 'SPY', toUInt64(0), toUInt64(ma0_0_v - mb0_0_v))", "toUInt64(0)")


def _skip_removed_pieces(sql):
    """A recorded piece whose source piece was removed is not checked."""
    assert "UNION ALL SELECT r.ticker" in sql
    head, rest = sql.split("UNION ALL SELECT r.ticker", 1)
    tail = rest.split("r.period_start <= s.hi)", 1)[1]
    return head + ")" + tail


@pytest.mark.parametrize("mutate", [
    _drop_lower_total, _window_start_a_day_late, _window_end_a_day_early, _drop_benchmark, _skip_removed_pieces,
])
def test_a_wrong_running_sums_query_does_not_agree(client, mutate):
    node, inputs = CASES["edges" if mutate in (_window_start_a_day_late, _window_end_a_day_early) else "days"]
    sql = lineage.staleness_sql(node, inputs, all_rows=True)
    old = _rows(client, lineage.staleness_sql_by_join(node, inputs, all_rows=True))
    assert _rows(client, sql) == old
    mutated = mutate(sql)
    assert mutated != sql
    assert _rows(client, mutated) != old


# --- slices and a chunk's tickers --------------------------------------------------------------


@pytest.mark.parametrize("name", ["days", "sessions_ahead", "self", "everything", "unbounded"])
@pytest.mark.parametrize("parts", [2, 3, 8])
def test_the_slices_together_are_the_whole_check(client, name, parts):
    node, inputs = CASES[name]
    whole = _rows(client, lineage.staleness_sql_by_join(node, inputs, all_rows=True))
    sliced = []
    for part in range(parts):
        sliced += _rows(client, lineage.staleness_sql(node, inputs, all_rows=True, part=(parts, part)))
    assert sorted(sliced) == whole


def test_a_slice_reads_only_its_own_tickers_and_the_benchmarks(client):
    node, inputs = CASES["days"]
    slices = {
        part: {r[0] for r in _rows(client, lineage.staleness_sql(node, inputs, all_rows=True, part=(8, part)))}
        for part in range(8)
    }
    where = dict(client.query(
        "SELECT arrayJoin(['AAA', 'BBB', 'GAP', 'SPY', 'QQQ', 'ZZZ']) AS t, cityHash64(t) % 8").result_rows)
    assert {t: p for p, tickers in slices.items() for t in tickers} == where
    assert sum(len(t) for t in slices.values()) == 6
    sql = lineage.staleness_sql(node, inputs, part=(8, 3))
    assert sql.count("cityHash64(ticker) % 8 = 3") >= 5
    # The benchmark's pieces are read by its key, not from the slice.
    assert "`table` = 'sep' AND kind = 'ticker_period' AND ticker = 'SPY'" in sql


@pytest.mark.parametrize("name", ["days", "sessions_ahead", "self", "everything"])
def test_a_chunks_tickers_agree_with_the_same_restriction(client, name):
    node, inputs = CASES[name]
    old = _rows(client, lineage.staleness_sql_by_join(
        node, inputs, restrict="ticker IN ('AAA', 'GAP', 'QQQ')", all_rows=True))
    new = _rows(client, lineage.staleness_sql(
        node, inputs, tickers="SELECT arrayJoin(['AAA', 'GAP', 'QQQ'])", all_rows=True, orphans=False))
    assert new == old
    assert {r[0] for r in new} == {"AAA", "GAP", "QQQ"}


def test_a_date_grain_check_ignores_slices(client):
    node, inputs = CASES["by_date"]
    assert lineage.ticker_condition(node, (4, 1), "SELECT 'AAA'") == ""
    assert lineage.staleness_sql(node, inputs, part=(4, 1)) == lineage.staleness_sql(node, inputs)


# --- worked by hand ----------------------------------------------------------------------------


def _hashes(client, table, set_key, keys):
    """The hash of each named piece, read one piece at a time."""
    total = []
    for ticker, start in keys:
        value = client.query(
            "SELECT cityHash64(ticker, period_start, period_end, "
            f"if(mapContains(fp_cols, {set_key}), fp_cols[{set_key}], fp)) FROM build_state FINAL "
            f"WHERE `table` = '{table}' AND ticker = '{ticker}' AND period_start = '{start}'"
        ).result_rows
        assert len(value) == 1, (table, ticker, start)
        total.append(value[0][0])
    return total


def _piece(client, name, ticker, start):
    node, inputs = CASES[name]
    rows = [r for r in _rows(client, lineage.staleness_sql(node, inputs, all_rows=True))
            if r[0] == ticker and r[1] == start]
    assert len(rows) == 1
    return rows[0][3], rows[0][4]


def test_a_bounded_window_sums_the_pieces_that_overlap_it(client):
    """AAA's March 2026 piece, 45 days back: the window is 15 January to 31 March.

    ``sep``: AAA's January, February and March pieces (2025's ends before the window, April
    starts after it and May was removed), and the benchmark SPY's January and March (its
    February was removed). ``sfp``: the same three months for AAA and for SPY.
    """
    cause, inputs = _piece(client, "days", "AAA", date(2026, 3, 1))
    sep = _hashes(client, "sep", SEP_SET, [("AAA", "2026-01-01"), ("AAA", "2026-02-01"), ("AAA", "2026-03-01"),
                                           ("SPY", "2026-01-01"), ("SPY", "2026-03-01")])
    sfp = _hashes(client, "sfp", 9, [(t, f"2026-0{m}-01") for t in ("AAA", "SPY") for m in (1, 2, 3)])
    assert sum(sep) > 2**64 and sum(sfp) > 2**64  # the sums wrap
    assert inputs["sep"] == sum(sep) % 2**64
    assert inputs["sfp"] == sum(sfp) % 2**64
    # No period: AAA's piece and SPY's, whatever the window.
    assert inputs["tickers"] == sum(_hashes(client, "tickers", 9, [("AAA", NO), ("SPY", NO)])) % 2**64
    # Shell days: AAA's February piece. SPY's is in April, after the window.
    assert inputs[GATE] == _hashes(client, GATE, 0, [("AAA", "2026-02-01")])[0]
    # Every third day from 1 November: 15 January is one, 13 March was removed.
    days = [date(2026, 1, 15) + timedelta(days=3 * n) for n in range(26)]
    assert days[-1] == date(2026, 3, 31)
    days.remove(date(2026, 3, 13))
    assert inputs["calendar"] == sum(_hashes(client, "calendar", 9, [("", d) for d in days])) % 2**64
    assert inputs["spans"] == _hashes(client, "spans", 9, [("", NO)])[0]
    assert inputs["nowhere"] == 0
    assert sorted(inputs) == sorted(["sep", "sfp", "tickers", GATE, "calendar", "spans", "nowhere"])
    # Since the piece was recorded, 13 March left the calendar and SPY's February left sep. The
    # first changed source in name order is the one reported.
    assert cause == "input:calendar"


def test_a_piece_on_the_window_edge_counts_and_one_a_day_outside_does_not(client):
    """A zero window is the piece's own period, so a year and the month inside it both count."""
    _, june = _piece(client, "zero", "AAA", date(2025, 6, 1))
    assert june["sep"] == sum(_hashes(client, "sep", SEP_SET, [("AAA", "2025-01-01"), ("AAA", "2025-06-01")])) % 2**64
    # January 2026: the year 2025 ends the day before, February starts the day after.
    _, january = _piece(client, "zero", "AAA", date(2026, 1, 1))
    assert january["sep"] == _hashes(client, "sep", SEP_SET, [("AAA", "2026-01-01")])[0]
    # One day back and 31 ahead, from BBB's March: 28 February to 1 May. February ends on the
    # first day and May starts on the last; both count.
    months = lambda *m: [("BBB", f"2026-0{n}-01") for n in m]  # noqa: E731
    _, march = _piece(client, "edges", "BBB", date(2026, 3, 1))
    assert march["sep"] == sum(_hashes(client, "sep", SEP_SET, months(2, 3, 4, 5))) % 2**64
    # From April: 31 March to 31 May. February ends a month before, June starts the day after.
    _, april = _piece(client, "edges", "BBB", date(2026, 4, 1))
    assert april["sep"] == sum(_hashes(client, "sep", SEP_SET, months(3, 4, 5))) % 2**64
    # 45 days back from 1 February reaches 18 December: the year 2025 counts again.
    _, february = _piece(client, "days", "BBB", date(2026, 2, 1))
    assert february["sep"] == sum(_hashes(client, "sep", SEP_SET, [
        ("BBB", "2025-01-01"), ("BBB", "2026-01-01"), ("BBB", "2026-02-01"),
        ("SPY", "2025-01-01"), ("SPY", "2026-01-01"),
    ])) % 2**64


def test_an_unbounded_window_and_two_benchmarks(client):
    """Everything: all of the ticker's pieces and all of each benchmark's, once each."""
    _, gap = _piece(client, "everything", "GAP", date(2026, 2, 1))
    spy = [("SPY", s) for s in ("2023-01-01", "2024-01-01", "2025-01-01", "2026-01-01", "2026-03-01",
                                "2026-04-01", "2026-05-01", "2026-06-01")]
    qqq = [("QQQ", s) for s in ("2025-01-01", "2026-03-01", "2026-04-01", "2026-05-01", "2026-06-01")]
    own = [("GAP", "2023-01-01"), ("GAP", "2026-02-01"), ("GAP", "2026-05-01")]
    assert gap["sep"] == sum(_hashes(client, "sep", SEP_SET, own + spy + qqq)) % 2**64
    # GAP has no piece in sfp or tickers: only the benchmarks' count.
    assert gap["tickers"] == sum(_hashes(client, "tickers", 9, [("SPY", NO), ("QQQ", NO)])) % 2**64
    # A benchmark's own piece does not count its pieces twice.
    _, own_spy = _piece(client, "everything", "SPY", date(2026, 3, 1))
    assert own_spy["sep"] == sum(_hashes(client, "sep", SEP_SET, spy + qqq)) % 2**64
    assert own_spy["tickers"] == sum(_hashes(client, "tickers", 9, [("SPY", NO), ("QQQ", NO)])) % 2**64


def test_causes_of_the_pieces_changed_by_hand(client):
    assert _piece(client, "zero", "BBB", date(2026, 6, 1))[0] == "new"
    assert _piece(client, "zero", "GAP", date(2023, 1, 1))[0] == "code"
    # The source piece of AAA's May was removed; its recorded piece is still checked.
    cause, inputs = _piece(client, "zero", "AAA", date(2026, 5, 1))
    assert (cause, inputs["sep"]) == ("input:sep", 0)
    # BBB's April piece of sep changed on the columns read; March did not.
    assert _piece(client, "zero", "BBB", date(2026, 4, 1))[0] == "input:sep"
    # Recorded without a shell-day entry. BBB's February has no shell day in its own month: current.
    assert _piece(client, "zero", "BBB", date(2026, 2, 1))[0] == ""
    # SPY's 2024 piece of sep was written again with the columns read unchanged: current.
    assert _piece(client, "zero", "SPY", date(2024, 1, 1))[0] == ""
    # AAA's February has one: stale on it.
    assert _piece(client, "zero", "AAA", date(2026, 2, 1))[0] == f"input:{GATE}"
    # A source that is not optional and has no entry is stale even when its value is 0.
    cause, inputs = _piece(client, "zero", "QQQ", date(2026, 4, 1))
    assert (cause, inputs["sfp"]) == ("input:sfp", 0)
    assert _piece(client, "zero", "ZZZ", date(2026, 1, 1))[0] == "orphan"


def test_a_view_that_reads_its_own_previous_piece(client):
    """QQQ's April piece of the target was rewritten: May reads it, June reads May's."""
    cause, may = _piece(client, "self", "QQQ", date(2026, 5, 1))
    assert cause == "input:t_self"
    assert may["t_self"] == _hashes(client, "t_self", 9, [("QQQ", "2026-04-01")])[0]
    cause, june = _piece(client, "self", "QQQ", date(2026, 6, 1))
    assert cause == ""
    assert june["t_self"] == _hashes(client, "t_self", 9, [("QQQ", "2026-05-01")])[0]
    # A ticker's first piece has no previous piece.
    assert _piece(client, "self", "QQQ", date(2025, 1, 1))[1]["t_self"] == 0


def test_date_pieces_read_the_dates_in_their_window(client):
    """A date piece on 10 February, 10 days back and 2 sessions (10 days) ahead: 31 January to 20 February."""
    assert lineage.sessions_to_days(2) == 10
    cause, inputs = _piece(client, "by_date", "", date(2026, 2, 8))
    days = [date(2026, 1, 30) + timedelta(days=3 * n) for n in range(7)]
    assert (days[0], days[-1]) == (date(2026, 1, 30), date(2026, 2, 17))
    assert inputs["calendar"] == sum(_hashes(client, "calendar", 9, [("", d) for d in days])) % 2**64
    assert inputs[GATE] == _hashes(client, GATE, 0, [("", date(2026, 2, 10))])[0]
    assert cause == ""
    # 3 January's piece changed: the dates whose window holds it are stale.
    assert _piece(client, "by_date", "", date(2026, 1, 6))[0] == "input:calendar"
    assert _piece(client, "by_date", "", date(2031, 1, 1))[0] == "orphan"


# --- the callers: slices, a chunk's tickers, the rewrite after a year merge ---------------------


def _driver(client):
    driver = object.__new__(lineage.Driver)
    driver.client, driver.settings, driver.build_text = client, {}, "b1"
    return driver


def _stale(client, name, **options):
    node, inputs = CASES[name]
    return _rows(client, lineage.staleness_sql_by_join(node, inputs, **options))


def test_the_slice_count_is_the_pieces_over_the_slice_size(client, monkeypatch):
    """34 expected pieces: AAA 10, BBB 7, GAP 3, SPY 9 and QQQ 5."""
    node, inputs = CASES["days"]
    assert len(_rows(client, lineage.expected_sql(node, inputs))) == 34
    assert lineage.slice_parts(client, node, inputs) == 1
    monkeypatch.setattr(lineage, "SLICE_PIECES", 5)
    assert lineage.slice_parts(client, node, inputs) == 7
    monkeypatch.setattr(lineage, "SLICE_PIECES", 34)
    assert lineage.slice_parts(client, node, inputs) == 1
    monkeypatch.setattr(lineage, "SLICE_PIECES", 33)
    assert lineage.slice_parts(client, node, inputs) == 2
    # Only the tickers asked for are counted: AAA's 10 and GAP's 3.
    monkeypatch.setattr(lineage, "SLICE_PIECES", 4)
    assert lineage.slice_parts(client, node, inputs, tickers="SELECT arrayJoin(['AAA', 'GAP'])") == 4
    # A date-grain check is never sliced.
    assert lineage.slice_parts(client, *CASES["by_date"]) == 1


@pytest.mark.parametrize("name", ["days", "self", "everything", "by_date", "table"])
def test_rows_and_counts_read_in_slices_are_the_whole_check(client, monkeypatch, name):
    node, inputs = CASES[name]
    monkeypatch.setattr(lineage, "SLICE_PIECES", 5)
    whole = _stale(client, name, all_rows=True)
    assert sorted(tuple(r) for r in lineage.query_staleness(client, node, inputs, all_rows=True)) == whole
    counts = {}
    for row in whole:
        if row[3]:
            counts[row[3]] = counts.get(row[3], 0) + 1
    assert lineage.stale_counts(client, node, inputs) == counts
    assert counts


def test_the_counts_by_cause_worked_by_hand(client, monkeypatch):
    """The zero window: a piece reads its own period only. The first changed source by name counts.

    calendar, 7: 3 January changed, in the January pieces of AAA, BBB and SPY; 13 March was
    removed, in the March pieces of AAA, BBB, SPY and QQQ. sep, 3: BBB's April (its columns
    changed), AAA's May and SPY's February (removed). sfp, 1: QQQ's April, recorded without the
    entry. tickers, 3: QQQ's piece changed, which leaves its 2025, May and June pieces (March
    and April are counted above). Shell days, 1: AAA's February, recorded without them. BBB's
    June was never recorded, GAP's 2023 has another code, and ZZZ has no source.
    """
    node, inputs = CASES["zero"]
    monkeypatch.setattr(lineage, "SLICE_PIECES", 5)
    assert lineage.stale_counts(client, node, inputs) == {
        "new": 1, "code": 1, "orphan": 1, f"input:{GATE}": 1, "input:sep": 3, "input:sfp": 1,
        "input:calendar": 7, "input:tickers": 3,
    }


#: What ClickHouse 26.5 and 26.6 answer when a query passes its own ``max_memory_usage``, and what
#: 26.5 answers when the server's limit is reached (read from servers, 2026-12-23).
OWN_LIMIT = ("Code: 241. DB::Exception: Query memory limit exceeded: would use 6.63 MiB (attempt to allocate "
             "chunk of 5.00 MiB), maximum: 4.77 MiB: While executing AggregatingTransform. (MEMORY_LIMIT_EXCEEDED)")
SERVER_LIMIT = ("Code: 241. DB::Exception: (total) memory limit exceeded: would use 988.97 MiB (attempt to "
                "allocate chunk of 512.00 MiB), current RSS: 495.48 MiB, maximum: 667.57 MiB. OvercommitTracker "
                "decision: Query was selected to stop by OvercommitTracker: While executing AggregatingTransform. "
                "(MEMORY_LIMIT_EXCEEDED)")
#: A query that asks for more than 5 MB at once.
HEAVY = "SELECT count() FROM (SELECT number FROM numbers(2000000) GROUP BY number)"


def test_a_slice_that_fails_on_memory_is_cut_in_two_and_repeated(client):
    node, inputs = CASES["days"]
    asked = []

    def run(client, part):
        asked.append(part)
        if part[0] < 8 and part != (4, 3):
            raise RuntimeError(OWN_LIMIT)
        return _rows(client, lineage.staleness_sql(node, inputs, all_rows=True, part=part))

    slices = lineage.each_slice(client, node, inputs, run, parts=2)
    # Slice (2, 0) fails and becomes (4, 0) and (4, 2); those fail and become eighths. (4, 3) fits.
    assert asked == [(2, 0), (4, 0), (8, 0), (8, 4), (4, 2), (8, 2), (8, 6),
                     (2, 1), (4, 1), (8, 1), (8, 5), (4, 3)]
    assert sorted(row for rows in slices for row in rows) == _stale(client, "days", all_rows=True)


def test_another_error_is_not_retried_and_a_slice_is_cut_only_so_often(client):
    node, inputs = CASES["days"]

    def broken(client, part):
        raise RuntimeError("Code: 62. DB::Exception: Syntax error")

    with pytest.raises(RuntimeError, match="Code: 62"):
        lineage.each_slice(client, node, inputs, broken, parts=1)
    asked = []

    def never_fits(client, part):
        asked.append(part)
        raise RuntimeError(OWN_LIMIT)

    with pytest.raises(RuntimeError, match="Code: 241"):
        lineage.each_slice(client, node, inputs, never_fits, parts=1)
    assert asked == [(1, 0), (2, 0), (4, 0), (8, 0), (16, 0), (32, 0), (64, 0)]


def test_a_survey_round_stores_the_stale_pieces_of_every_slice(scratch, monkeypatch):
    node, inputs = CASES["days"]
    monkeypatch.setattr(lineage, "SLICE_PIECES", 5)
    driver = _driver(scratch)
    driver._survey_stale(node, inputs, 0)
    stored = "SELECT ticker, period_start, period_end, cause FROM lineage_work FINAL WHERE target = 't_days' AND round = {}"
    stale = [r[:4] for r in _stale(scratch, "days")]
    assert _rows(scratch, stored.format(0)) == stale
    assert ("ZZZ", date(2026, 1, 1), date(2026, 1, 31), "orphan") in stale
    # A self-reach round: only the tickers the round before rebuilt, and no orphans.
    scratch.command(
        "INSERT INTO lineage_work (build_id, target, round, chunk_no, ticker, period_start, period_end, cause, "
        "chunk_start, chunk_end) SELECT 'b1', 't_days', 1, 1, arrayJoin(['BBB', 'ZZZ']), '2026-01-01', "
        "'2026-01-31', 'new', '2026-01-01', '2026-01-31'")
    rebuilt = "SELECT ticker FROM lineage_work WHERE build_id = 'b1' AND target = 't_days' AND round = 1 AND chunk_no > 0"
    driver._survey_stale(node, inputs, 2, orphans=False, tickers=rebuilt)
    assert _rows(scratch, stored.format(2)) == [r for r in stale if r[0] == "BBB"]
    assert len([r for r in stale if r[0] == "BBB"]) == 6


@pytest.mark.parametrize("name", ["days", "self"])
def test_a_chunk_is_checked_by_its_tickers_or_in_slices(scratch, monkeypatch, name):
    """A reader of the benchmark SPY: a scoped chunk of two tickers, then the whole period."""
    node, inputs = CASES[name]
    monkeypatch.setattr(lineage, "SLICE_PIECES", 5)
    driver = _driver(scratch)
    work = lineage.Work("b1", node.target, 1, 1)
    scratch.command(
        "INSERT INTO lineage_work (build_id, target, round, chunk_no, ticker, period_start, period_end, cause, "
        f"chunk_start, chunk_end) SELECT 'b1', '{node.target}', 1, 1, arrayJoin(['AAA', 'GAP']), '2026-02-01', "
        "'2026-02-28', 'new', '2026-02-01', '2026-05-31'")
    scoped = lineage.Chunk(date(2026, 2, 1), date(2026, 5, 31), work, True)
    restrict = lineage.chunk_restrict(scoped)
    rows = driver._chunk_check(node, inputs, scoped, restrict=restrict, all_rows=True, orphans=False)
    assert sorted(tuple(r) for r in rows) == _stale(scratch, name, restrict=restrict, all_rows=True)
    assert [(r[0], r[1]) for r in sorted(tuple(r) for r in rows)] == [
        ("AAA", date(2026, 2, 1)), ("AAA", date(2026, 3, 1)), ("AAA", date(2026, 4, 1)), ("AAA", date(2026, 5, 1)),
        ("GAP", date(2026, 2, 1)), ("GAP", date(2026, 5, 1)),
    ]
    unscoped = lineage.Chunk(date(2026, 2, 1), date(2026, 5, 31), work, False)
    restrict = lineage.chunk_restrict(unscoped)
    assert "lineage_work" not in restrict
    rows = driver._chunk_check(node, inputs, unscoped, restrict=restrict, all_rows=True, orphans=False)
    assert sorted(tuple(r) for r in rows) == _stale(scratch, name, restrict=restrict, all_rows=True)
    # February to May: four pieces each of AAA, BBB and SPY, three of QQQ and two of GAP.
    assert len(rows) == 17
    assert driver._parts == {node.target: 7}  # 34 pieces in slices of 5, counted once
    # The pieces a chunk wrote, given as a list.
    pieces = ("SELECT 'AAA' AS ticker, toDate('2026-01-01') AS period_start, toDate('2026-01-31') AS period_end "
              "UNION ALL SELECT 'BBB', toDate('2026-01-01'), toDate('2026-01-31')")
    for chunk, tickers in ((scoped, ["AAA"]), (unscoped, ["AAA", "BBB"])):
        rows = driver._chunk_check(node, inputs, chunk, pieces=pieces, all_rows=True)
        assert sorted(tuple(r) for r in rows) == [
            r for r in _stale(scratch, name, pieces=pieces, all_rows=True) if r[0] in tickers]
        assert [r[0] for r in sorted(tuple(r) for r in rows)] == tickers


@pytest.mark.parametrize("name", ["zero", "by_date"])
def test_the_inputs_are_rewritten_slice_by_slice(scratch, monkeypatch, name):
    """After a year merge the recorded inputs are written again where they differ, and only there."""
    node, inputs = CASES[name]
    monkeypatch.setattr(lineage, "SLICE_PIECES", 5)
    before = _stale(scratch, name, all_rows=True)
    recorded = {(t, s): dict(m) for t, s, m in scratch.query(
        "SELECT ticker, period_start, input_fp FROM build_state FINAL WHERE `table` = %(t)s",
        parameters={"t": node.target}).result_rows}
    differ = sorted((r[0], r[1]) for r in before if (r[0], r[1]) in recorded and recorded[r[0], r[1]] != r[4])
    scratch.command("ALTER TABLE build_state UPDATE build_id = 'kept' WHERE `table` = %(t)s",
                    parameters={"t": node.target}, settings={"mutations_sync": 2})
    marker = scratch.query("SELECT max(built_at) FROM build_state").result_rows[0][0]
    driver = _driver(scratch)
    driver._inputs = lambda node: inputs
    driver._rewrite_inputs(node)
    written = scratch.query(
        "SELECT ticker, period_start, code_fp, build_id FROM build_state WHERE `table` = %(t)s AND built_at > %(m)s",
        parameters={"t": node.target, "m": marker}).result_rows
    assert sorted((r[0], r[1]) for r in written) == differ
    cause = {(r[0], r[1]): r[3] for r in before}
    if name == "zero":
        # The 15 pieces stale on an input (calendar 7, sep 3, sfp 1, tickers 3, shell days 1), and
        # BBB's February: current, but its record lacks the shell-day entry the map now holds as 0.
        assert len(differ) == 16
        assert sorted(k for k, c in cause.items() if c.startswith("input:")) == [k for k in differ if k != ("BBB", date(2026, 2, 1))]
        assert cause["BBB", date(2026, 2, 1)] == "" and ("BBB", date(2026, 2, 1)) in differ
        assert ("GAP", date(2023, 1, 1)) not in differ  # another code, the same inputs
        assert ("BBB", date(2026, 6, 1)) not in differ  # never recorded: nothing to write again
    else:
        # Ten days back and ten ahead of the changed 3 January and the removed 13 March.
        assert differ == [("", d) for d in sorted(
            [date(2025, 12, 24) + timedelta(days=n) for n in range(21)]
            + [date(2026, 3, 3) + timedelta(days=n) for n in range(21)]) if ("", d) in recorded]
        assert ("", date(2026, 1, 6)) in differ and ("", date(2026, 3, 13)) in differ
    assert {r[3] for r in written} == {"kept"}
    assert {r[2] for r in written} == {CODE}
    after = _stale(scratch, name, all_rows=True)
    assert [r[:3] + (r[4],) for r in after] == [r[:3] + (r[4],) for r in before]
    kept = ("new", "code", "orphan")
    assert {r[3] for r in after} <= {"", *kept}
    assert [r for r in after if r[3] in kept] == [r for r in before if r[3] in kept]


# --- ties, and benchmarks with nothing to add --------------------------------------------------


def _hash(client, table, set_key, ticker, start, end):
    """The hash of one piece, named by its whole key."""
    value = client.query(
        "SELECT cityHash64(ticker, period_start, period_end, "
        f"if(mapContains(fp_cols, {set_key}), fp_cols[{set_key}], fp)) FROM build_state FINAL "
        f"WHERE `table` = '{table}' AND ticker = '{ticker}' AND period_start = '{start}' AND period_end = '{end}'"
    ).result_rows
    assert len(value) == 1, (table, ticker, start, end)
    return value[0][0]


def _inputs_of(client, node, inputs, ticker, start, end):
    rows = [r for r in _rows(client, lineage.staleness_sql(node, inputs, all_rows=True))
            if r[:3] == (ticker, start, end)]
    assert len(rows) == 1
    return rows[0][4]


def test_source_pieces_with_the_same_start_or_the_same_end_all_count(scratch):
    """BBB gets a piece of sep that starts with its March piece and one that ends with its April piece.

    With a zero window, March's last total by start and May's last total by end are each the
    total at a day two pieces share.
    """
    scratch.insert("build_state", [
        _row("sep", "ticker_period", "BBB", date(2026, 3, 1), date(2026, 3, 15)),
        _row("sep", "ticker_period", "BBB", date(2026, 4, 16), date(2026, 4, 30)),
    ], column_names=COLUMNS)
    for name in ("zero", "edges", "days", "sessions_ahead", "unbounded", "self"):
        node, inputs = CASES[name]
        old, new = _both(scratch, node, inputs, all_rows=True)
        assert new == old, name
        halves = [r for part in range(2)
                  for r in _rows(scratch, lineage.staleness_sql(node, inputs, all_rows=True, part=(2, part)))]
        assert sorted(halves) == old, name
    node, inputs = CASES["zero"]
    sep = lambda start, end: _hash(scratch, "sep", SEP_SET, "BBB", start, end)  # noqa: E731
    march = _inputs_of(scratch, node, inputs, "BBB", *_month(2026, 3))
    assert march["sep"] == (sep("2026-03-01", "2026-03-31") + sep("2026-03-01", "2026-03-15")) % 2**64
    april = _inputs_of(scratch, node, inputs, "BBB", *_month(2026, 4))
    assert april["sep"] == (sep("2026-04-01", "2026-04-30") + sep("2026-04-16", "2026-04-30")) % 2**64
    # May starts the day after both April pieces end: neither counts.
    may = _inputs_of(scratch, node, inputs, "BBB", *_month(2026, 5))
    assert may["sep"] == sep("2026-05-01", "2026-05-31")


def test_a_benchmark_with_no_pieces_and_one_missing_from_a_source_add_nothing(client):
    """NOPE has no piece anywhere; GAP has pieces of sep and none of sfp or tickers."""
    node = _node("t_absent", lookback=Lookback("days", 0), benchmarks=("NOPE", "GAP"))
    old, new = _both(client, node, PER_TICKER, all_rows=True)
    assert new == old
    # Nothing is recorded for this target, so its pieces are the sources' alone: AAA 9 (its May
    # piece of sep was removed), BBB 7, GAP 3, SPY 9 (February from sfp) and QQQ 5.
    assert len(old) == 33 and {r[3] for r in old} == {"new"}
    scoped = "SELECT arrayJoin(['AAA', 'GAP', 'NOPE'])"
    assert _rows(client, lineage.staleness_sql(node, PER_TICKER, all_rows=True, orphans=False, tickers=scoped)) == [
        r for r in old if r[0] in ("AAA", "GAP")]
    sliced = []
    for part in range(3):
        sliced += _rows(client, lineage.staleness_sql(node, PER_TICKER, all_rows=True, part=(3, part)))
    assert sorted(sliced) == old
    # AAA's February: its own piece and GAP's February piece of sep; of tickers, its own alone.
    february = _inputs_of(client, node, PER_TICKER, "AAA", *_month(2026, 2))
    assert february["sep"] == sum(_hashes(client, "sep", SEP_SET, [("AAA", "2026-02-01"), ("GAP", "2026-02-01")])) % 2**64
    assert february["tickers"] == _hashes(client, "tickers", 9, [("AAA", NO)])[0]
    assert february["sfp"] == _hashes(client, "sfp", 9, [("AAA", "2026-02-01")])[0]
    # GAP's own February piece does not count its pieces twice, and it has no piece of tickers.
    own = _inputs_of(client, node, PER_TICKER, "GAP", *_month(2026, 2))
    assert (own["sep"], own["tickers"], own["sfp"]) == (_hashes(client, "sep", SEP_SET, [("GAP", "2026-02-01")])[0], 0, 0)


# --- which memory failure cuts a slice ---------------------------------------------------------


def _short_of_memory(client):
    """A second connection to the same server on which every large allocation fails.

    ClickHouse's own fault injection: a real Code 241 that is not the query's own limit, as a
    server at its limit sends. The server's limit itself cannot be reached in a test.
    """
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=client.database,
        settings={"memory_tracker_fault_probability": 1},
    )


def _retrying(get_client):
    waits, retries = [], []
    retrying = RetryingClient(get_client, sleep=waits.append, say=lambda line: None,
                              on_retry=lambda: retries.append(1))
    return retrying, waits, retries


def test_the_server_says_which_limit_was_passed(client):
    with pytest.raises(Exception) as own:
        client.query(HEAVY, settings={"max_memory_usage": 5_000_000})
    assert "Query memory limit exceeded" in str(own.value)
    assert is_memory_error(own.value) and lineage.is_query_memory_limit(own.value)
    with pytest.raises(Exception) as injected:
        _short_of_memory(client).query(HEAVY)
    assert "Query memory tracker: fault injected" in str(injected.value)
    assert is_memory_error(injected.value) and not lineage.is_query_memory_limit(injected.value)


def test_a_query_past_its_own_limit_is_cut_at_once_through_the_retrying_client(client):
    node, inputs = CASES["days"]
    asked = []

    def run(c, part):
        asked.append(part)
        if part[0] < 4:
            c.query(HEAVY, settings={"max_memory_usage": 5_000_000})
        return _rows(c, lineage.staleness_sql(node, inputs, all_rows=True, part=part))

    retrying, waits, retries = _retrying(lambda: client)
    slices = lineage.each_slice(retrying, node, inputs, run, parts=1)
    assert asked == [(1, 0), (2, 0), (4, 0), (4, 2), (2, 1), (4, 1), (4, 3)]
    assert waits == []
    assert len(retries) == 3  # one for each cut: of (1, 0), (2, 0) and (2, 1)
    assert sorted(row for rows in slices for row in rows) == _stale(client, "days", all_rows=True)


def test_a_server_short_of_memory_is_waited_for_and_the_slice_is_not_cut(client):
    node, inputs = CASES["days"]
    short = _short_of_memory(client)
    asked = []

    def run(c, part):
        asked.append(part)
        c.query(HEAVY)
        return _rows(c, lineage.staleness_sql(node, inputs, all_rows=True, part=part))

    # The server is short of memory until the first wait is over.
    retrying, waits, retries = _retrying(lambda: client if waits else short)
    slices = lineage.each_slice(retrying, node, inputs, run, parts=1)
    assert asked == [(1, 0), (1, 0)]  # the try without the waits, then the one with them
    assert waits == [30]
    assert len(retries) == 1
    assert sorted(row for rows in slices for row in rows) == _stale(client, "days", all_rows=True)
    # A server that stays short: the failure stands after every wait, and nothing was cut.
    del asked[:]
    retrying, waits, retries = _retrying(lambda: short)
    with pytest.raises(RetryFailed, match="still failed on memory after 3 waits"):
        lineage.each_slice(retrying, node, inputs, run, parts=1)
    assert asked == [(1, 0), (1, 0)]
    assert waits == [30, 60, 120]


def test_a_slice_past_its_own_limit_after_the_waits_is_then_cut(client):
    """The server is short on the first try; on every later one the query passes its own limit."""
    node, inputs = CASES["days"]
    short = _short_of_memory(client)
    asked = []

    def run(c, part):
        asked.append(part)
        if part == (1, 0):
            c.query(HEAVY, settings={} if c is short else {"max_memory_usage": 5_000_000})
        return _rows(c, lineage.staleness_sql(node, inputs, all_rows=True, part=part))

    retrying, waits, retries = _retrying(lambda: client if asked else short)
    slices = lineage.each_slice(retrying, node, inputs, run, parts=1)
    assert asked == [(1, 0), (1, 0), (2, 0), (2, 1)]
    assert waits == [30, 60, 120]
    assert len(retries) == 4  # three waits and one cut
    assert sorted(row for rows in slices for row in rows) == _stale(client, "days", all_rows=True)


def test_the_servers_limit_on_a_client_without_waits_stands(client):
    node, inputs = CASES["days"]
    asked = []

    def run(c, part):
        asked.append(part)
        raise RuntimeError(SERVER_LIMIT)

    with pytest.raises(RuntimeError, match="total"):
        lineage.each_slice(client, node, inputs, run, parts=1)
    assert asked == [(1, 0)]
