"""Weekly EMAs ``ema12w``, ``ema20w``, ``ema26w`` and the MACD signal are true EMAs (#1266).

``ema_weekly`` (213) stores the weekly EMAs (ADR 0126: ``weekly_metrics`` no longer has them),
and ``weekly_metrics_derived`` (05) reads them from it for the MACD. ``weekly_metrics`` (04),
``ema_weekly`` and ``weekly_metrics_derived`` run their own SQL over synthetic SEP/SFP rows,
chunk by chunk and oldest first as populate runs them, and every value is checked
against a plain Python fold and pandas ``ewm(alpha=2/(n+1), adjust=False)`` seeded with the
n-value SMA (ADR 0057's stored-EMA rule, which ADR 0022 applies to these columns):

* alpha = 2/(n+1), not ClickHouse's ``exponentialMovingAverage`` half-life;
* NULL before the ticker's n-th week (0003), and a short history keeps the longer EMAs NULL;
* the fold runs over the ticker's whole weekly history, not the 406-day window weekly_metrics
  reads, so a 2018 chunk alone matches the fold from 2016, and yearly chunks equal one chunk;
* tickers never mix: each folds only its own weeks.

The MACD signal is the 9-week EMA of ``macd_line`` (``ema12w - ema26w``) by the same rule. ADR
0057 states the seed of the stored EMAs, not of the signal line; this test fixes the choice made
on #1266: the signal is seeded with the simple average of the ticker's first 9 non-NULL
``macd_line`` values on the 9th of them (the ticker's 34th week), and is NULL before it.
``macd_histogram`` is ``macd_line - macd_signal``.

The SQL runs in ``clickhouse local`` when the binary is installed (no server, no Docker); CI's
integration job runs the same checks on its managed ClickHouse.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform
from tests.support.ticker_gate import gate_sql, gate_write_sql

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
WEEKLY = SCHEMA / "04-schema-weekly-metrics.sql"
EMA = SCHEMA / "213-schema-ema_weekly.sql"
DERIVED = SCHEMA / "05-schema-weekly-metrics-derived.sql"
LENGTHS = {"ema12w": 12, "ema20w": 20, "ema26w": 26}
SIGNAL = 9

FIRST_MONDAY = date(2016, 1, 4)
WEEKS = 156  # 2016-01-04 .. the week of 2018-12-24: three calendar-year chunks


def _sessions() -> list[date]:
    """Weekdays of WEEKS weeks; every ninth week has no Friday (a holiday), so its close is Thursday's."""
    days = []
    for w in range(WEEKS):
        for d in range(5):
            if d == 4 and w % 9 == 4:
                continue
            days.append(FIRST_MONDAY + timedelta(weeks=w, days=d))
    return days


SESSIONS = _sessions()


def _week(day: date) -> int:
    return (day - FIRST_MONDAY).days // 7


def _close(ticker: str, i: int, day: date) -> float:
    if ticker == "LIN":
        # The same close all week: week w closes at 10 + w + 1, a straight line.
        return float(11 + _week(day))
    base = {"AAA": 50.0, "FND": 120.0, "SHR": 30.0}[ticker]
    return round(base + 0.05 * i + 7 * math.sin(i / 11) + 2.5 * math.cos(i / 3.3), 4)


#: Sessions each ticker trades: AAA and LIN all three years, FND (SFP) from week 40, SHR only
#: its last 15 weeks (between ema12w's and ema20w's warm-up).
LISTED_FROM_WEEK = {"AAA": 0, "LIN": 0, "FND": 40, "SHR": WEEKS - 15}
TABLE = {"AAA": "sep", "LIN": "sep", "SHR": "sep", "FND": "sfp"}


def _rows(ticker: str) -> list[tuple[date, float]]:
    return [(d, _close(ticker, i, d)) for i, d in enumerate(SESSIONS) if _week(d) >= LISTED_FROM_WEEK[ticker]]


def _weekly(ticker: str) -> tuple[list[str], list[float]]:
    """(Monday, close of the week's last session) per week, as the transform aggregates them."""
    last: dict[date, tuple[date, float]] = {}
    for d, c in _rows(ticker):
        monday = d - timedelta(days=d.weekday())
        if monday not in last or d > last[monday][0]:
            last[monday] = (d, c)
    mondays = sorted(last)
    return [str(m) for m in mondays], [last[m][1] for m in mondays]


def reference(values: list[float], n: int) -> list[float | None]:
    """The plain fold: NULL before value n, the n-value SMA on it, then alpha = 2/(n+1)."""
    alpha = 2 / (n + 1)
    out: list[float | None] = []
    ema = None
    for k, x in enumerate(values, start=1):
        if k < n:
            out.append(None)
            continue
        ema = sum(values[:n]) / n if k == n else alpha * x + (1 - alpha) * ema
        out.append(ema)
    return out


def pandas_reference(values: list[float], n: int) -> list[float | None]:
    s = pd.Series(values, dtype=float)
    if len(s) < n:
        return [None] * len(s)
    seeded = pd.concat([pd.Series([s.iloc[:n].mean()]), s.iloc[n:]], ignore_index=True)
    ema = seeded.ewm(alpha=2 / (n + 1), adjust=False).mean().tolist()
    return [None] * (n - 1) + ema


def expected(ticker: str) -> dict[str, dict[str, float | None]]:
    """Every column per week for ``ticker``, from the Python fold (checked against pandas)."""
    weeks, closes = _weekly(ticker)
    out: dict[str, dict[str, float | None]] = {}
    for column, n in LENGTHS.items():
        want, want_pd = reference(closes, n), pandas_reference(closes, n)
        for a, b in zip(want, want_pd):
            assert (a is None and b is None) or a == pytest.approx(b, rel=1e-12)
        out[column] = dict(zip(weeks, want))
    macd = {w: (out["ema12w"][w] - out["ema26w"][w]) if out["ema26w"][w] is not None else None for w in weeks}
    present = [w for w in weeks if macd[w] is not None]
    signal = dict(zip(present, reference([macd[w] for w in present], SIGNAL)))
    signal_pd = pandas_reference([macd[w] for w in present], SIGNAL)
    for a, b in zip(signal.values(), signal_pd):
        assert (a is None and b is None) or a == pytest.approx(b, rel=1e-12)
    out["macd_line"] = macd
    out["macd_signal"] = {w: signal.get(w) for w in weeks}
    out["macd_histogram"] = {w: (macd[w] - signal[w]) if signal.get(w) is not None else None for w in weeks}
    return out


# --- the SQL -------------------------------------------------------------------------------------

def _tables_ddl() -> str:
    data = split_sql_statements((SCHEMA / "01-schema-data-tables.sql").read_text())
    wanted = [s for s in data if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (tickers|sep|sfp)\s*$", s)]
    assert len(wanted) == 3
    sequence = split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[0]
    return (";\n".join(wanted + [sequence]) + ";\n" + gate_sql(admit_all=True) + WEEKLY.read_text() + "\n" + EMA.read_text() + "\n"
            + DERIVED.read_text() + "\n")


#: The chunk the scoped views read their tickers from (ADR 0127): every ticker, numbered 1.
WORK = {"work_build": "t", "work_target": "test", "work_round": 1, "work_chunk": 1, "work_parts": 1, "work_part": 0}


def _work(tickers) -> str:
    """The populate's work table, with one chunk naming ``tickers`` over every date."""
    values = ",".join(f"('t','test',1,1,'{t}','1900-01-01','2299-12-31','test','1900-01-01','2299-12-31')"
                      for t in tickers)
    return ((SCHEMA / "000-schema-lineage_work.sql").read_text() + "\n"
            "INSERT INTO lineage_work (build_id,target,round,chunk_no,ticker,period_start,period_end,cause,"
            f"chunk_start,chunk_end) VALUES {values};\n")


def _prices(ticker: str) -> str:
    values = ",".join(f"('{ticker}','{d}',{c},{c},{c},{c},1000,{c},{c})" for d, c in _rows(ticker))
    return (f"INSERT INTO {TABLE[ticker]} (ticker,date,open,high,low,close,volume,closeadj,closeunadj) "
            f"VALUES {values};\n")


def _world() -> str:
    sql = _work(TABLE) + _tables_ddl()
    sql += ("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
            "('SEP','1','AAA',now()),('SEP','2','LIN',now()),('SEP','3','SHR',now()),('SFP','4','FND',now());\n")
    sql += gate_write_sql()  # the stored gate, as a run writes it before its first transform (ADR 0135 rule 12)
    sql += "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(
        f"('{d}',{i + 1})" for i, d in enumerate(SESSIONS)) + ";\n"
    for ticker in TABLE:
        sql += _prices(ticker)
    return sql


def _chunk(path: Path, start: date, end: date) -> str:
    params = {"chunk_start_date": str(start), "chunk_end_date": str(end), **WORK}
    return chunk_insert_sql(parse_transform(path.read_text()), params, build_id=1) + ";\n"


def _populate(weekly_chunks: list[tuple[date, date]], derived_chunks: list[tuple[date, date]]) -> str:
    """weekly_metrics and ema_weekly over the same chunks, then weekly_metrics_derived over its own
    (populate's order: 04, 213, 05)."""
    return (_world() + "".join(_chunk(WEEKLY, s, e) for s, e in weekly_chunks)
            + "".join(_chunk(EMA, s, e) for s, e in weekly_chunks)
            + "".join(_chunk(DERIVED, s, e) for s, e in derived_chunks))


#: Populate's chunk sizes: 12 months for weekly_metrics and ema_weekly, 6 months for
#: weekly_metrics_derived.
FULL = [(date(2016, 1, 1), date(2018, 12, 31))]
YEARS = [(date(y, 1, 1), date(y, 12, 31)) for y in (2016, 2017, 2018)]
HALVES = [(date(y, m, 1), date(y, m + 5, 30 if m == 1 else 31)) for y in (2016, 2017, 2018) for m in (1, 7)]

COLUMNS = [*LENGTHS, "macd_line", "macd_signal", "macd_histogram"]
READ = ("SELECT wm.ticker, toString(wm.date), "
        "ifNull(toString(e.ema12w), 'NULL'), ifNull(toString(e.ema20w), 'NULL'), ifNull(toString(e.ema26w), 'NULL'), "
        "ifNull(toString(d.macd_line), 'NULL'), ifNull(toString(d.macd_signal), 'NULL'), "
        "ifNull(toString(d.macd_histogram), 'NULL') "
        "FROM weekly_metrics AS wm FINAL "
        "LEFT JOIN (SELECT ticker, date, ema12w, ema20w, ema26w FROM ema_weekly FINAL) AS e "
        "ON e.ticker = wm.ticker AND e.date = wm.date "
        "LEFT JOIN (SELECT ticker, date, macd_line, macd_signal, macd_histogram FROM weekly_metrics_derived FINAL) AS d "
        "ON d.ticker = wm.ticker AND d.date = wm.date ORDER BY wm.ticker, wm.date")

#: ``got[column][ticker][monday]``.
Got = dict[str, dict[str, dict[str, float | None]]]


def _parse(rows) -> Got:
    out: Got = {column: {} for column in COLUMNS}
    for ticker, day, *values in rows:
        for column, value in zip(COLUMNS, values):
            out[column].setdefault(ticker, {})[str(day)] = None if value in ("NULL", None) else float(value)
    return out


def _run_local(script: str) -> Got:
    out = subprocess.run(
        ["clickhouse", "local", "--multiquery"], input=script + READ + " FORMAT TSV;\n",
        capture_output=True, text=True, timeout=300, check=False,
    )
    assert out.returncode == 0, out.stderr[-4000:]
    return _parse([line.split("\t") for line in out.stdout.strip().splitlines()])


def _run_server(script: str) -> Got:
    import clickhouse_connect

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t1266_weekly_ema"
    admin = clickhouse_connect.get_client(host=host, port=port, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(host=host, port=port, username="default", password="",
                                               database=database)
        for statement in split_sql_statements(script):
            client.command(statement)
        rows = client.query(READ).result_rows
        client.close()
        return _parse(rows)
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


def _assert_column(got: Got, column: str, ticker: str, want: dict[str, float | None]):
    values = got[column][ticker]
    assert sorted(values) == sorted(want), (column, ticker)
    for week, w in want.items():
        g = values[week]
        if w is None:
            assert g is None, f"{column} {ticker} {week}: {g}, want NULL"
        else:
            assert g == pytest.approx(w, rel=1e-9, abs=1e-9), f"{column} {ticker} {week}"


# --- the checks, shared by the local and server runs --------------------------------------------

def check_a_straight_line_gives_the_hand_worked_values(run):
    # LIN closes week w (counting from 1) at 10 + w. The SMA seed of a straight line sits (n-1)/2
    # below the n-th close, and with alpha = 2/(n+1) each step keeps that lag exactly:
    #   ema12w = close - 5.5 from week 12, ema20w = close - 9.5 from week 20,
    #   ema26w = close - 12.5 from week 26;
    # so macd_line = 7 from week 26, macd_signal = 7 from week 34 (its 9th MACD value), and
    # macd_histogram = 0. Every earlier week is NULL.
    got = run(_populate(FULL, HALVES))
    weeks, closes = _weekly("LIN")
    assert len(weeks) == WEEKS and closes[:3] == [11.0, 12.0, 13.0]
    lag = {"ema12w": 5.5, "ema20w": 9.5, "ema26w": 12.5}
    for k, (week, close) in enumerate(zip(weeks, closes), start=1):
        for column, n in LENGTHS.items():
            want = None if k < n else close - lag[column]
            assert got[column]["LIN"][week] == (None if want is None else pytest.approx(want, abs=1e-9)), (column, k)
        assert got["macd_line"]["LIN"][week] == (None if k < 26 else pytest.approx(7.0, abs=1e-9)), k
        assert got["macd_signal"]["LIN"][week] == (None if k < 34 else pytest.approx(7.0, abs=1e-9)), k
        assert got["macd_histogram"]["LIN"][week] == (None if k < 34 else pytest.approx(0.0, abs=1e-9)), k
    # The last stored week (the 156th, Monday 2018-12-24) closes at 166.
    assert got["ema12w"]["LIN"]["2018-12-24"] == pytest.approx(160.5, abs=1e-9)
    assert got["ema26w"]["LIN"]["2018-12-24"] == pytest.approx(153.5, abs=1e-9)


def check_every_ticker_matches_pandas(run):
    # FND (SFP) lists at week 40 and folds from its own first week; SHR has 15 weeks, so only
    # ema12w warms up and every MACD column stays NULL. weekly_metrics_derived runs in six-month
    # chunks, and its signal still folds every week of macd_line before each chunk.
    got = run(_populate(FULL, HALVES))
    for ticker in ("AAA", "FND", "SHR", "LIN"):
        want = expected(ticker)
        for column in COLUMNS:
            _assert_column(got, column, ticker, want[column])
    assert [got["ema12w"]["SHR"][w] is None for w in sorted(got["ema12w"]["SHR"])] == [True] * 11 + [False] * 4
    assert all(v is None for column in ("ema20w", "ema26w", "macd_line", "macd_signal", "macd_histogram")
               for v in got[column]["SHR"].values())
    assert sorted(got["ema12w"]["FND"])[0] == str(FIRST_MONDAY + timedelta(weeks=40))


def check_tickers_do_not_mix(run):
    # AAA alone gives the same values as AAA beside the other three tickers.
    alone = _world().replace(_prices("LIN"), "").replace(_prices("FND"), "").replace(_prices("SHR"), "")
    got_alone = run(alone + "".join(_chunk(WEEKLY, s, e) for s, e in FULL)
                    + "".join(_chunk(EMA, s, e) for s, e in FULL)
                    + "".join(_chunk(DERIVED, s, e) for s, e in HALVES))
    assert set(got_alone["ema12w"]) == {"AAA"}
    want = expected("AAA")
    for column in COLUMNS:
        _assert_column(got_alone, column, "AAA", want[column])


def check_the_emas_fold_before_the_weekly_metrics_window(run):
    # A 2018 chunk alone: weekly_metrics reads prices from 406 days before 2018, while ema_weekly,
    # with nothing stored, folds every week since 2016-01-04, so the EMAs equal the full-history
    # reference.
    got = run(_populate([(date(2018, 1, 1), date(2018, 12, 31))], []))
    for ticker in ("AAA", "FND", "LIN"):
        want = expected(ticker)
        for column in LENGTHS:
            in_2018 = {w: v for w, v in want[column].items() if w >= "2018-01-01"}
            assert len(in_2018) == 52
            _assert_column(got, column, ticker, in_2018)


def check_yearly_chunks_equal_one_chunk(run):
    # Three yearly chunks store the same EMAs as one chunk: the 2017 and 2018 chunks extend each
    # ticker from its stored previous week (ADR 0124).
    chunked = run(_populate(YEARS, []))
    whole = run(_populate(FULL, []))
    compared = 0
    for column in LENGTHS:
        assert whole[column].keys() == chunked[column].keys()
        for ticker, values in whole[column].items():
            assert values.keys() == chunked[column][ticker].keys()
            for week, value in values.items():
                other = chunked[column][ticker][week]
                assert (other is None) == (value is None), (column, ticker, week)
                if value is not None:
                    compared += 1
                    assert other == pytest.approx(value, rel=1e-9, abs=1e-9), (column, ticker, week)
    assert compared > 900


CHECKS = [check_a_straight_line_gives_the_hand_worked_values, check_every_ticker_matches_pandas,
          check_the_emas_fold_before_the_weekly_metrics_window, check_tickers_do_not_mix,
          check_yearly_chunks_equal_one_chunk]


def test_the_reference_is_the_seeded_ewm():
    # 12 weekly closes 1..12 seed at their mean 6.5; the 13th close (13) gives
    # 2/13 * 13 + 11/13 * 6.5 = 7.5, and the 14th (14) gives 2/13 * 14 + 11/13 * 7.5 = 8.5.
    closes = [float(x) for x in range(1, 15)]
    assert reference(closes, 12) == [None] * 11 + [6.5, pytest.approx(7.5), pytest.approx(8.5)]
    assert pandas_reference(closes, 12)[11:] == [6.5, pytest.approx(7.5), pytest.approx(8.5)]
    assert reference(closes[:11], 12) == [None] * 11


def test_the_transforms_do_not_use_the_half_life_function():
    for path in (WEEKLY, EMA, DERIVED):
        view = re.sub(r"--[^\n]*", "", path.read_text().split("CREATE VIEW", 1)[1])
        assert "exponentialMovingAverage" not in view, path.name


def test_weekly_metrics_has_no_emas_and_reads_a_plain_window():
    # ADR 0126: the EMAs live only in ema_weekly; weekly_metrics reads 406 calendar days.
    spec = parse_transform(WEEKLY.read_text())
    assert not set(LENGTHS) & set(spec.columns)
    assert spec.config["lookback"] == "406d"
    assert "weekly_metrics" not in spec.config["reads"]  # no freshness read of its own rows (ADR 0127)
    # The longest rolling window (52 weeks) fits inside 406 calendar days.
    longest = max(int(n) for n in re.findall(r"ROWS BETWEEN (\d+) PRECEDING", spec.body))
    assert (longest + 1) * 7 <= 406


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_weekly_emas_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_weekly_emas_on_the_test_clickhouse(check, global_client):
    check(_run_server)
