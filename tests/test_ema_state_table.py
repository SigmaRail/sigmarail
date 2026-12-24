"""The EMA state tables ``ema_daily`` and ``ema_weekly`` extend from stored state (#1265).

``xform_ema_daily`` (212) and ``xform_ema_weekly`` (213) run their own SQL over synthetic
SEP/SFP rows and every value is checked against a plain Python fold and pandas
``ewm(alpha=2/(n+1), adjust=False)`` seeded with the n-value SMA on the n-th value (ADR 0057):

* hand-worked straight lines: a daily close rising by 1 per session keeps ema21d 10 and ema50d
  24.5 below the close; a weekly close rising by 1 per week keeps ema12w, ema20w and ema26w 5.5,
  9.5 and 12.5 below it; NULL before the n-th value;
* a build of the first part of the history, then one-session and weekly extensions as the nightly
  runs them, stores the same values as one full build of the whole history (ADR 0060 rule 6);
* an extension folds only the new rows from the stored previous row: every older row keeps the
  build that wrote it;
* a ticker whose history was restated by a split after the first build fails the stored-close
  check, recomputes from its first bar, and has every stored row rewritten with the new closes;
* a week is stored only once closed, and with its last session's close;
* a rerun of a stored chunk returns the chunk's rows again: the populate's work table, not the
  view, decides what is rebuilt (ADR 0127).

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
from tests.support.ticker_gate import gate_statements, gate_write_statements

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
DAILY = SCHEMA / "212-schema-ema_daily.sql"
WEEKLY = SCHEMA / "213-schema-ema_weekly.sql"
DAILY_LENGTHS = {"ema21d": 21, "ema50d": 50}
WEEKLY_LENGTHS = {"ema12w": 12, "ema20w": 20, "ema26w": 26}

FIRST_MONDAY = date(2016, 1, 4)
WEEKS = 105  # the last week has its Friday, so every week is closed


def _sessions() -> list[date]:
    """Weekdays of WEEKS weeks; every ninth week has no Friday (a holiday)."""
    days = []
    for w in range(WEEKS):
        for d in range(5):
            if d == 4 and w % 9 == 4:
                continue
            days.append(FIRST_MONDAY + timedelta(weeks=w, days=d))
    return days


SESSIONS = _sessions()
#: The first build sees sessions up to CUT, a Wednesday: its week is not closed yet.
CUT = SESSIONS.index(FIRST_MONDAY + timedelta(weeks=80, days=2))
#: SPL splits 2:1 on its first session after the first build; SEP then restates every earlier close.
SPLIT = CUT + 3
#: SHR lists after the first build, with 30 sessions: ema21d warms up, ema50d and the weekly EMAs do not.
SHR_FROM = len(SESSIONS) - 30
#: FND (SFP) lists in week 30.
FND_FROM = SESSIONS.index(FIRST_MONDAY + timedelta(weeks=30))
TABLE = {"AAA": "sep", "LIN": "sep", "WLN": "sep", "SPL": "sep", "SHR": "sep", "FND": "sfp", "ODD": "sep"}
FIRST_SESSION = {"AAA": 0, "LIN": 0, "WLN": 0, "SPL": 0, "SHR": SHR_FROM, "FND": FND_FROM, "ODD": 0}


def _week(day: date) -> int:
    return (day - FIRST_MONDAY).days // 7


def _close(ticker: str, i: int, day: date, restated: bool) -> float:
    if ticker == "LIN":
        return float(10 + i + 1)  # the ticker's k-th session closes at 10 + k
    if ticker == "WLN":
        return float(11 + _week(day))  # the same close all week: week w (from 1) closes at 10 + w
    base = {"AAA": 50.0, "FND": 120.0, "SHR": 30.0, "ODD": 5.0, "SPL": 100.0}[ticker]
    value = round(base + 0.05 * i + 7 * math.sin(i / 11) + 2.5 * math.cos(i / 3.3), 4)
    if ticker == "SPL" and (i >= SPLIT or restated):
        value = value / 2
    return value


def _rows(ticker: str, upto: int, restated: bool) -> list[tuple[date, float]]:
    """(session, close) of ``ticker`` for session indexes below ``upto``."""
    start = FIRST_SESSION[ticker]
    return [(d, _close(ticker, i, d, restated)) for i, d in enumerate(SESSIONS[:upto]) if i >= start]


def _weekly(rows: list[tuple[date, float]]) -> list[tuple[date, float]]:
    last: dict[date, tuple[date, float]] = {}
    for d, c in rows:
        monday = d - timedelta(days=d.weekday())
        if monday not in last or d > last[monday][0]:
            last[monday] = (d, c)
    return [(m, last[m][1]) for m in sorted(last)]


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
    return [None] * (n - 1) + seeded.ewm(alpha=2 / (n + 1), adjust=False).mean().tolist()


def _expected(series: list[tuple[date, float]], lengths: dict[str, int]) -> dict[str, dict[str, float | None]]:
    """{date: {"close": c, column: value}} from the Python fold, checked against pandas."""
    closes = [c for _, c in series]
    out = {str(d): {"close": c} for d, c in series}
    for column, n in lengths.items():
        want, want_pd = reference(closes, n), pandas_reference(closes, n)
        for a, b in zip(want, want_pd):
            assert (a is None and b is None) or a == pytest.approx(b, rel=1e-12)
        for (d, _), v in zip(series, want):
            out[str(d)][column] = v
    return out


def expected_daily(ticker: str) -> dict[str, dict[str, float | None]]:
    return _expected(_rows(ticker, len(SESSIONS), restated=True), DAILY_LENGTHS)


def expected_weekly(ticker: str) -> dict[str, dict[str, float | None]]:
    return _expected(_weekly(_rows(ticker, len(SESSIONS), restated=True)), WEEKLY_LENGTHS)


# --- the SQL -------------------------------------------------------------------------------------

def _tables_ddl() -> list[str]:
    data = split_sql_statements((SCHEMA / "01-schema-data-tables.sql").read_text())
    wanted = [s for s in data if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (tickers|sep|sfp)\s*$", s)]
    assert len(wanted) == 3
    sequence = split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[0]
    return [*_work(), *wanted, *gate_statements(admit_all=True), sequence, *split_sql_statements(DAILY.read_text()),
            *split_sql_statements(WEEKLY.read_text())]


#: The chunks the views read their tickers from (ADR 0127): chunk 1 holds every ticker, and
#: each ticker batch of a full build is a chunk of its own.
ALL_TICKERS = ("AAA", "LIN", "WLN", "SPL", "SHR", "FND", "ODD")
BATCHES = (("AAA", "FND"), ("SPL", "ODD"))


def _work() -> list[str]:
    chunks = [ALL_TICKERS, *BATCHES]
    values = ",".join(f"('t','test',1,{n},'{t}','1900-01-01','2299-12-31','test','1900-01-01','2299-12-31')"
                      for n, tickers in enumerate(chunks, start=1) for t in tickers)
    return [*split_sql_statements((SCHEMA / "000-schema-lineage_work.sql").read_text()),
            "INSERT INTO lineage_work (build_id,target,round,chunk_no,ticker,period_start,period_end,cause,"
            f"chunk_start,chunk_end) VALUES {values}"]


def _work_params(chunk: int) -> dict:
    return {"work_build": "t", "work_target": "test", "work_round": 1, "work_chunk": chunk,
            "work_parts": 1, "work_part": 0}


def _load(start: int, upto: int, restated: bool, stamp: str) -> list[str]:
    """Sessions [start, upto) into daily_price_sequence and each ticker's prices on them.

    A restatement reloads every SPL row before ``start`` too, with the newer ``stamp``.
    """
    out = ["INSERT INTO daily_price_sequence (date, trade_day_num) VALUES "
           + ",".join(f"('{d}',{i + 1})" for i, d in enumerate(SESSIONS) if start <= i < upto)]
    for ticker, table in TABLE.items():
        rows = [(d, c) for d, c in _rows(ticker, upto, restated)
                if SESSIONS.index(d) >= start or (restated and ticker == "SPL")]
        if rows:
            out.append(f"INSERT INTO {table} (ticker,date,open,high,low,close,volume,closeadj,closeunadj,lastupdated) "
                       "VALUES " + ",".join(f"('{ticker}','{d}',{c},{c},{c},{c},1000,{c},{c},'{stamp}')"
                                            for d, c in rows))
    return out


def _world_tickers() -> list[str]:
    """The world's ``tickers`` rows, then the stored gate as a run writes it (ADR 0135 rule 12)."""
    return [_tickers_rows(), *gate_write_statements()]


def _tickers_rows() -> str:
    # ODD trades in SEP but TICKERS labels it a fund, so neither table routes it (02's rule).
    return ("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
            "('SEP','1','AAA',now()),('SEP','2','LIN',now()),('SEP','3','WLN',now()),"
            "('SEP','4','SPL',now()),('SEP','5','SHR',now()),('SFP','6','FND',now()),('SFP','7','ODD',now())")


def _insert(path: Path, start: date, end: date, build_id: int, chunk: int = 1) -> str:
    params = {"chunk_start_date": str(start), "chunk_end_date": str(end), **_work_params(chunk)}
    return chunk_insert_sql(parse_transform(path.read_text()), params, build_id=build_id)


def _view_count(view: str, start: date, end: date) -> str:
    args = ", ".join(f"{k}={v!r}" for k, v in _work_params(1).items())
    return (f"SELECT 'count', toString(count()) FROM {view}(chunk_start_date='{start}', chunk_end_date='{end}', "
            f"{args})")


def _read(label: str) -> list[str]:
    return [f"SELECT '{label}', 'd', ticker, toString(date), toString(`close`), ifNull(toString(ema21d), 'NULL'), "
            f"ifNull(toString(ema50d), 'NULL'), 'x', toString(build_id) FROM ema_daily FINAL ORDER BY ticker, date",
            f"SELECT '{label}', 'w', ticker, toString(date), toString(`close`), ifNull(toString(ema12w), 'NULL'), "
            f"ifNull(toString(ema20w), 'NULL'), ifNull(toString(ema26w), 'NULL'), toString(build_id) "
            f"FROM ema_weekly FINAL ORDER BY ticker, date"]


START = date(2016, 1, 1)
END = SESSIONS[-1]


def full_build() -> list[str]:
    """The whole history (restated) in one chunk per table: the parity baseline."""
    return [*_tables_ddl(), *_world_tickers(), *_load(0, len(SESSIONS), True, "2021-01-01 00:00:00"),
            _insert(DAILY, START, END, 1), _insert(WEEKLY, START, END, 1), *_read("full")]


def scoped_build() -> list[str]:
    """The whole history in ticker batches, as a full build runs: two batches, one per table each."""
    script = [*_tables_ddl(), *_world_tickers(), *_load(0, len(SESSIONS), True, "2021-01-01 00:00:00")]
    for chunk, _batch in enumerate(BATCHES, start=2):
        script += [_insert(DAILY, START, END, 1, chunk), _insert(WEEKLY, START, END, 1, chunk)]
    return script + _read("scoped")


def extended_build() -> list[str]:
    """A build up to CUT, then the rest of the sessions arrive (SPL restated) and the nightly extends."""
    cut_day = SESSIONS[CUT - 1]
    script = [*_tables_ddl(), *_world_tickers(), *_load(0, CUT, False, "2020-01-01 00:00:00"),
              _insert(DAILY, START, cut_day, 1), _insert(WEEKLY, START, cut_day, 1), *_read("first"),
              *_load(CUT, len(SESSIONS), True, "2021-01-01 00:00:00")]
    # The nightly: one session, then weekly chunks to the end.
    first_new = SESSIONS[CUT]
    script.append(_insert(DAILY, first_new, first_new, 2))
    day = first_new + timedelta(days=1)
    while day <= END:
        script.append(_insert(DAILY, day, min(day + timedelta(days=6), END), 2))
        day += timedelta(days=7)
    script.append(_insert(WEEKLY, first_new, END, 2))
    script.append(_view_count("xform_ema_daily", day - timedelta(days=7), END))
    return script + _read("extended")


#: ``got[label][kind][ticker][date] = {"close", columns..., "build_id"}``; ``got["count"]`` lists counts.
Got = dict


def _parse(rows) -> Got:
    out: Got = {"count": []}
    for row in rows:
        if row[0] == "count":
            out["count"].append(int(row[1]))
            continue
        label, kind, ticker, day, close, a, b, c, build_id = row
        columns = list(DAILY_LENGTHS) if kind == "d" else list(WEEKLY_LENGTHS)
        values = {"close": float(close), "build_id": int(build_id)}
        for column, value in zip(columns, (a, b, c)):
            values[column] = None if value in ("NULL", None) else float(value)
        out.setdefault(label, {}).setdefault(kind, {}).setdefault(ticker, {})[day] = values
    return out


def _run_local(statements: list[str]) -> Got:
    script = "".join(s.rstrip().rstrip(";") + (" FORMAT TSV" if s.lstrip().startswith("SELECT") else "") + ";\n"
                     for s in statements)
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script,
                         capture_output=True, text=True, timeout=600, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return _parse([line.split("\t") for line in out.stdout.strip().splitlines()])


def _run_server(statements: list[str]) -> Got:
    import clickhouse_connect

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t1265_ema_state"
    admin = clickhouse_connect.get_client(host=host, port=port, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(host=host, port=port, username="default", password="",
                                               database=database)
        rows = []
        for statement in statements:
            if statement.lstrip().startswith("SELECT"):
                rows += [[str(v) for v in r] for r in client.query(statement).result_rows]
            else:
                client.command(statement)
        client.close()
        return _parse(rows)
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


def _assert_rows(got: dict, want: dict, columns: list[str], where: str):
    assert sorted(got) == sorted(want), where
    for day, w in want.items():
        g = got[day]
        assert g["close"] == pytest.approx(w["close"], rel=1e-12), f"{where} {day} close"
        for column in columns:
            if w[column] is None:
                assert g[column] is None, f"{where} {day} {column}: {g[column]}, want NULL"
            else:
                assert g[column] == pytest.approx(w[column], rel=1e-9, abs=1e-9), f"{where} {day} {column}"


# --- the checks, shared by the local and server runs --------------------------------------------

def check_straight_lines_give_the_hand_worked_values(run):
    # LIN closes its k-th session at 10 + k. The SMA of its first 21 closes is 10 + 11 = 21, ten
    # below the 21st close (31), and with alpha = 2/22 each step keeps the lag: ema21d = close - 10
    # from session 21, and ema50d = close - 24.5 from session 50. WLN closes week w at 10 + w, so
    # ema12w = close - 5.5 from week 12, ema20w = close - 9.5 from week 20, ema26w = close - 12.5
    # from week 26. Both runs, the full build and the extended one, store these values.
    for label, got in (("full", run(full_build())), ("extended", run(extended_build()))):
        daily = got[label]["d"]["LIN"]
        assert len(daily) == len(SESSIONS)
        for k, day in enumerate(sorted(daily), start=1):
            row = daily[day]
            assert row["close"] == 10 + k
            assert row["ema21d"] == (None if k < 21 else pytest.approx(row["close"] - 10, abs=1e-9)), (label, k)
            assert row["ema50d"] == (None if k < 50 else pytest.approx(row["close"] - 24.5, abs=1e-9)), (label, k)
        assert daily[str(END)]["ema21d"] == pytest.approx(10 + len(SESSIONS) - 10, abs=1e-9)
        weekly = got[label]["w"]["WLN"]
        assert len(weekly) == WEEKS
        lag = {"ema12w": 5.5, "ema20w": 9.5, "ema26w": 12.5}
        for w, week in enumerate(sorted(weekly), start=1):
            row = weekly[week]
            assert row["close"] == 10 + w
            for column, n in WEEKLY_LENGTHS.items():
                assert row[column] == (None if w < n else pytest.approx(10 + w - lag[column], abs=1e-9)), (label, w)


def check_every_ticker_matches_pandas(run):
    # The full build: AAA, FND (SFP, from week 30), SHR (30 sessions: ema21d only, no weekly EMA),
    # SPL on its restated closes. ODD is not routed to either table and has no rows.
    got = run(full_build())["full"]
    for ticker in ("AAA", "FND", "SHR", "SPL", "LIN", "WLN"):
        _assert_rows(got["d"][ticker], expected_daily(ticker), list(DAILY_LENGTHS), f"daily {ticker}")
        _assert_rows(got["w"][ticker], expected_weekly(ticker), list(WEEKLY_LENGTHS), f"weekly {ticker}")
    assert "ODD" not in got["d"] and "ODD" not in got["w"]
    shr = [got["d"]["SHR"][d] for d in sorted(got["d"]["SHR"])]
    assert [r["ema21d"] is None for r in shr] == [True] * 20 + [False] * 10
    assert all(r["ema50d"] is None for r in shr)
    assert all(r[c] is None for r in got["w"]["SHR"].values() for c in WEEKLY_LENGTHS)


def check_the_extension_equals_the_full_build(run):
    # Seeded extensions across the CUT boundary (one session, then weekly chunks) store exactly the
    # full build's rows, for every ticker, the restated SPL included (ADR 0060 rule 6).
    full = run(full_build())["full"]
    extended = run(extended_build())["extended"]
    compared = 0
    for kind, columns in (("d", list(DAILY_LENGTHS)), ("w", list(WEEKLY_LENGTHS))):
        assert sorted(extended[kind]) == sorted(full[kind])
        for ticker, rows in full[kind].items():
            _assert_rows(extended[kind][ticker], rows, columns, f"{kind} {ticker}")
            compared += sum(1 for r in rows.values() for c in columns if r[c] is not None)
    assert compared > 3000


def check_seeded_tickers_fold_only_new_rows_and_a_restated_ticker_rewrites_its_history(run):
    got = run(extended_build())
    cut_day = str(SESSIONS[CUT - 1])
    cut_week = str(SESSIONS[CUT - 1] - timedelta(days=SESSIONS[CUT - 1].weekday()))
    first, extended = got["first"], got["extended"]
    # The first build wrote rows up to CUT; the week of CUT (a Wednesday) was not closed yet.
    assert max(first["d"]["AAA"]) == cut_day
    assert max(first["w"]["AAA"]) < cut_week
    # Seeded tickers: rows up to CUT keep the first build (build 1); only later rows are build 2.
    for ticker in ("AAA", "LIN", "WLN", "FND"):
        for kind, last in (("d", cut_day), ("w", max(first["w"][ticker]))):
            rows = extended[kind][ticker]
            assert {r["build_id"] for d, r in rows.items() if d <= last} == {1}, (kind, ticker)
            assert {r["build_id"] for d, r in rows.items() if d > last} == {2}, (kind, ticker)
    # SPL was restated after the first build: its stored close on CUT no longer matches SEP, so it
    # recomputes from its first bar and every row is rewritten (build 2) with the halved closes.
    spl = extended["d"]["SPL"]
    assert {r["build_id"] for r in spl.values()} == {2}
    assert spl[str(SESSIONS[0])]["close"] == pytest.approx(first["d"]["SPL"][str(SESSIONS[0])]["close"] / 2)
    assert {r["build_id"] for r in extended["w"]["SPL"].values()} == {2}
    # SHR is new: whole series, build 2.
    assert {r["build_id"] for r in extended["d"]["SHR"].values()} == {2}


def check_weeks_are_stored_closed_and_whole(run):
    # The week holding CUT is stored by the extension with its Friday close, not CUT's (Wednesday).
    got = run(extended_build())
    cut = SESSIONS[CUT - 1]
    monday = cut - timedelta(days=cut.weekday())
    friday = monday + timedelta(days=4)
    aaa = got["extended"]["w"]["AAA"][str(monday)]
    assert aaa["close"] == _close("AAA", SESSIONS.index(friday), friday, True)
    assert aaa["close"] != _close("AAA", CUT - 1, cut, True)


def check_a_rerun_returns_the_chunks_rows(run):
    # After the extension the last weekly chunk is stored and no source row is newer. The view
    # has no freshness gate (ADR 0127): run again, it returns the chunk's rows of the five seeded
    # tickers (AAA, LIN, WLN, SPL, FND) and all 30 rows of SHR: with fewer than 50 rows its
    # ema50d is still NULL, so it has no seed and folds its whole (short) series every run.
    got = run(extended_build())
    [rerun] = got["count"]
    last_chunk_start = SESSIONS[CUT] + timedelta(days=1)
    while last_chunk_start + timedelta(days=7) <= END:
        last_chunk_start += timedelta(days=7)
    sessions = sum(1 for d in SESSIONS if last_chunk_start <= d <= END)
    assert sessions == 2
    assert rerun == 5 * 2 + 30


def check_a_ticker_batch_writes_only_its_tickers(run):
    # A full build in batches: each batch writes only its listed tickers (ODD is listed but not
    # routed), with the same values as the one-pass build. LIN, WLN and SHR are in no batch.
    full = run(full_build())["full"]
    scoped = run(scoped_build())["scoped"]
    for kind, columns in (("d", list(DAILY_LENGTHS)), ("w", list(WEEKLY_LENGTHS))):
        assert sorted(scoped[kind]) == ["AAA", "FND", "SPL"]
        for ticker, rows in scoped[kind].items():
            _assert_rows(rows, full[kind][ticker], columns, f"{kind} {ticker}")


CHECKS = [check_straight_lines_give_the_hand_worked_values, check_every_ticker_matches_pandas,
          check_a_ticker_batch_writes_only_its_tickers,
          check_the_extension_equals_the_full_build,
          check_seeded_tickers_fold_only_new_rows_and_a_restated_ticker_rewrites_its_history,
          check_weeks_are_stored_closed_and_whole, check_a_rerun_returns_the_chunks_rows]


def test_the_reference_is_the_seeded_ewm():
    # 21 closes 1..21 seed at their mean 11; the 22nd close (22) gives 2/22 * 22 + 20/22 * 11 = 12.
    closes = [float(x) for x in range(1, 23)]
    assert reference(closes, 21) == [None] * 20 + [11.0, pytest.approx(12.0)]
    assert pandas_reference(closes, 21)[20:] == [11.0, pytest.approx(12.0)]
    assert reference(closes[:20], 21) == [None] * 20


def test_the_tables_are_in_the_schema_manifest():
    # build.py checks every xform view's target against the lineage manifest, which the
    # generator builds only from the files in schema-manifest.json (#1265).
    manifest = (ROOT / "src" / "sigmarail" / "sql" / "schema-manifest.json").read_text()
    assert DAILY.name in manifest and WEEKLY.name in manifest


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_ema_state_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_ema_state_on_the_test_clickhouse(check, global_client):
    check(_run_server)

