"""``daily_metrics.ema50d``: the stored 50-session EMA (ADR 0057, issue #269).

The transform's own SQL runs over synthetic SEP/SFP rows, chunk by chunk as populate runs it
(oldest first), and every value is checked against a plain Python fold and pandas
``ewm(alpha=2/51, adjust=False)`` seeded with the 50-row SMA:

* NULL before the ticker's 50th price row (0003);
* chunks seed from the stored row before them, and give the same values as one chunk over the
  whole range (0057 rule 3);
* a ticker with no usable seed (first populated mid-history, or never populated) folds its whole
  series;
* a split restatement makes the stored seed's close differ from the source, so the next chunk
  folds the restated whole series instead of seeding from the old basis.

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

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
ALPHA = 2 / 51
N = 50


def _sessions(n: int, start: date = date(2023, 1, 2)) -> list[date]:
    days, d = [], start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


SESSIONS = _sessions(320)


def _close(ticker: str, i: int) -> float:
    base = {"AAA": 50.0, "BBB": 20.0, "FND": 100.0}[ticker]
    return round(base + 0.04 * i + 6 * math.sin(i / 7) + 2 * math.cos(i / 3.1), 4)


def reference(closes: list[float]) -> list[float | None]:
    """The plain fold: NULL before row 50, the 50-row SMA on it, then the recursion."""
    out: list[float | None] = []
    ema = None
    for k, x in enumerate(closes, start=1):
        if k < N:
            out.append(None)
            continue
        ema = sum(closes[:N]) / N if k == N else ALPHA * x + (1 - ALPHA) * ema
        out.append(ema)
    return out


def pandas_reference(closes: list[float]) -> list[float | None]:
    s = pd.Series(closes, dtype=float)
    if len(s) < N:
        return [None] * len(s)
    seeded = pd.concat([pd.Series([s.iloc[:N].mean()]), s.iloc[N:]], ignore_index=True)
    ema = seeded.ewm(alpha=ALPHA, adjust=False).mean().tolist()
    return [None] * (N - 1) + ema


def _tables_ddl() -> str:
    data = split_sql_statements((SCHEMA / "01-schema-data-tables.sql").read_text())
    wanted = [s for s in data if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (tickers|sep|sfp)\s*$", s)]
    assert len(wanted) == 3
    sequence = split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[0]
    return ";\n".join(wanted + [sequence]) + ";\n" + (SCHEMA / "02-schema-daily_metrics.sql").read_text() + "\n"


def _prices(ticker: str, table: str, rows: list[tuple[date, float]]) -> str:
    values = ",".join(f"('{ticker}','{d}',{c},{c},{c},{c},1000,{c},{c})" for d, c in rows)
    return (f"INSERT INTO {table} (ticker,date,open,high,low,close,volume,closeadj,closeunadj) "
            f"VALUES {values};\n")


def _world(sessions: int = 300, aaa_from: int = 0) -> str:
    """AAA and BBB (SEP) and FND (SFP); AAA lists at ``aaa_from``."""
    sql = _tables_ddl()
    sql += ("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
            "('SEP','1','AAA',now()),('SEP','2','BBB',now()),('SFP','3','FND',now());\n")
    sql += "INSERT INTO daily_price_sequence VALUES " + ",".join(
        f"('{d}',{i + 1})" for i, d in enumerate(SESSIONS[:sessions])) + ";\n"
    sql += _prices("AAA", "sep", [(SESSIONS[i], _close("AAA", i)) for i in range(aaa_from, sessions)])
    sql += _prices("BBB", "sep", [(SESSIONS[i], _close("BBB", i)) for i in range(sessions)])
    sql += _prices("FND", "sfp", [(SESSIONS[i], _close("FND", i)) for i in range(sessions)])
    return sql


def _spec():
    return parse_transform((SCHEMA / "02-schema-daily_metrics.sql").read_text())


def _chunk(start: date, end: date) -> str:
    params = {"chunk_start_date": str(start), "chunk_end_date": str(end), "force_refresh": 1,
              "scope_all": 1, "scope_tickers": [""]}
    return chunk_insert_sql(_spec(), params) + ";\n"


def _chunks(first: int, last: int, size_days: int) -> str:
    """Calendar chunks from session ``first`` through session ``last``, oldest first."""
    sql, start, end = "", SESSIONS[first], SESSIONS[last]
    while start <= end:
        stop = min(start + timedelta(days=size_days - 1), end)
        sql += _chunk(start, stop)
        start = stop + timedelta(days=1)
    return sql


READ = "SELECT ticker, toString(date), ifNull(toString(ema50d), 'NULL') FROM daily_metrics FINAL ORDER BY ticker, date"


def _run_local(script: str) -> dict[str, dict[str, float | None]]:
    out = subprocess.run(
        ["clickhouse", "local", "--multiquery", "--query", script + READ + " FORMAT TSV;"],
        capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
    )
    assert out.returncode == 0, out.stderr[-4000:]
    return _parse([line.split("\t") for line in out.stdout.strip().splitlines()])


def _run_server(script: str) -> dict[str, dict[str, float | None]]:
    import clickhouse_connect

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t269_ema50d"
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


def _parse(rows) -> dict[str, dict[str, float | None]]:
    out: dict[str, dict[str, float | None]] = {}
    for ticker, day, value in rows:
        out.setdefault(ticker, {})[str(day)] = None if value in ("NULL", None) else float(value)
    return out


def _assert_matches(got: dict[str, float | None], closes: list[float], days: list[date], *, label: str):
    want, want_pd = reference(closes), pandas_reference(closes)
    assert [str(d) for d in days] == sorted(got), label
    for d, w, wp in zip(days, want, want_pd):
        g = got[str(d)]
        if w is None:
            assert g is None and wp is None, f"{label} {d}: {g} before the 50th row"
        else:
            assert wp == pytest.approx(w, rel=1e-12)
            assert g == pytest.approx(w, rel=1e-9), f"{label} {d}"


def _closes(ticker: str, first: int, last: int) -> list[float]:
    return [_close(ticker, i) for i in range(first, last + 1)]


# --- the checks, shared by the local and server runs --------------------------------------------

def check_chunked_parity(run):
    # 21-day chunks: the 50th row and many seeds fall on chunk boundaries.
    got = run(_world() + _chunks(0, 299, 21))
    for ticker in ("AAA", "BBB", "FND"):
        _assert_matches(got[ticker], _closes(ticker, 0, 299), SESSIONS[:300], label=ticker)


def check_seeded_resume_equals_whole_recompute(run):
    whole = run(_world() + _chunk(SESSIONS[0], SESSIONS[299]))
    chunked = run(_world() + _chunks(0, 299, 9))
    assert whole.keys() == chunked.keys()
    for ticker in whole:
        for day, value in whole[ticker].items():
            assert (chunked[ticker][day] is None) == (value is None), (ticker, day)
            if value is not None:
                assert chunked[ticker][day] == pytest.approx(value, rel=1e-9), (ticker, day)


def check_no_seed_folds_the_whole_series(run):
    # Populated from session 200 only: no stored row before it, so the first chunk folds each
    # ticker's whole history (the first nightly after the column exists does this). AAA listed at
    # session 180, so it is still warming up at 200 and first has a value at its 50th row.
    got = run(_world(aaa_from=180) + _chunks(200, 299, 30))
    days = SESSIONS[200:300]
    for ticker in ("BBB", "FND"):
        full = reference(_closes(ticker, 0, 299))[200:]
        for d, w in zip(days, full):
            assert got[ticker][str(d)] == pytest.approx(w, rel=1e-9), (ticker, d)
    aaa = reference(_closes("AAA", 180, 299))[20:]
    assert [got["AAA"][str(d)] for d in days[:29]] == [None] * 29
    for d, w in zip(days[29:], aaa[29:]):
        assert got["AAA"][str(d)] == pytest.approx(w, rel=1e-9), d


def check_split_restatement_refolds_from_the_restated_series(run):
    # Populate through session 249, then AAA splits 2:1 at session 250: SEP restates every earlier
    # close to half. The next chunk's seed (session 249) no longer matches its source close, so
    # the chunk folds AAA's restated whole series. BBB still seeds from its stored row.
    restated = [(SESSIONS[i], round(_close("AAA", i) / 2, 4)) for i in range(250)]
    after = [(SESSIONS[i], round(_close("AAA", i) / 2, 4)) for i in range(250, 300)]
    script = (_world(sessions=250) + _chunks(0, 249, 30)
              + "INSERT INTO daily_price_sequence VALUES " + ",".join(
                  f"('{SESSIONS[i]}',{i + 1})" for i in range(250, 300)) + ";\n"
              + _prices("AAA", "sep", restated + after)
              + _prices("BBB", "sep", [(SESSIONS[i], _close("BBB", i)) for i in range(250, 300)])
              + _prices("FND", "sfp", [(SESSIONS[i], _close("FND", i)) for i in range(250, 300)])
              + _chunks(250, 299, 30))
    got = run(script)
    want = reference([c for _, c in restated + after])
    for i in range(250, 300):
        assert got["AAA"][str(SESSIONS[i])] == pytest.approx(want[i], rel=1e-9), i
    # Rows before the split keep the old basis until the planned refresh rewrites them (0031).
    assert got["AAA"][str(SESSIONS[249])] == pytest.approx(reference(_closes("AAA", 0, 249))[249], rel=1e-9)
    bbb = reference(_closes("BBB", 0, 299))
    for i in range(250, 300):
        assert got["BBB"][str(SESSIONS[i])] == pytest.approx(bbb[i], rel=1e-9), i


def check_chunks_seed_from_the_stored_row(run):
    # The stored ema50d on BBB's last row before the chunk is replaced by 100 (same close), so a
    # chunk that seeds from it, rather than refolding the whole series, continues from 100.
    d, c = SESSIONS[249], _close("BBB", 249)
    tamper = (f"INSERT INTO daily_metrics (ticker,date,lastupdated,close,ema50d) "
              f"VALUES ('BBB','{d}',now() + 3600,{c},100);\n")
    got = run(_world() + _chunks(0, 249, 60) + tamper + _chunks(250, 299, 60))
    ema = 100.0
    for i in range(250, 300):
        ema = ALPHA * _close("BBB", i) + (1 - ALPHA) * ema
        assert got["BBB"][str(SESSIONS[i])] == pytest.approx(ema, rel=1e-9), i


CHECKS = [check_chunked_parity, check_seeded_resume_equals_whole_recompute, check_chunks_seed_from_the_stored_row,
          check_no_seed_folds_the_whole_series, check_split_restatement_refolds_from_the_restated_series]


def test_the_python_and_pandas_references_agree():
    closes = _closes("BBB", 0, 299)
    for a, b in zip(reference(closes), pandas_reference(closes)):
        assert (a is None and b is None) or a == pytest.approx(b, rel=1e-12)
    assert reference(closes[:49]) == [None] * 49
    assert reference(closes)[49] == pytest.approx(sum(closes[:50]) / 50)


def test_the_column_and_its_comment_are_declared():
    sql = (SCHEMA / "02-schema-daily_metrics.sql").read_text()
    assert re.search(r"`ema50d` Nullable\(Float64\) COMMENT '50-session EMA of split-adjusted close", sql)
    assert "ema50d" in _spec().columns
    screener = (SCHEMA / "176-schema-screener_price_tech_daily.sql").read_text()
    assert re.search(r"\bdm\.ema50d\b", screener)
    assert "exponentialMovingAverage" not in sql.split("CREATE VIEW", 1)[1]


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_ema50d_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_ema50d_on_the_test_clickhouse(check, global_client):
    check(_run_server)


# --- the compiler: a v3 query reads the stored column (ADR 0057 consequences: runtime unchanged) ---

def test_a_v3_query_screens_and_converts_ema50d():
    import sqlglot
    from sigmarail_spec.lang import parse_query

    from sigmarail.lang.query_sql import query_to_sql

    def ref(field):
        return {"type": "ref", "ns": "row", "field": field}

    query = parse_query({
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker"), "ema50d": ref("ema50d"),
                   "ema50d_raw": {"type": "as_raw", "of": ref("ema50d")},
                   "ema50d_5d_ago": {"type": "lag", "of": ref("ema50d"), "sessions": {"type": "lit", "value": 5}}},
        "where": {"type": "gt", "left": ref("close"), "right": ref("ema50d")},
    })
    text, _ = query_to_sql(query, as_of=date(2024, 12, 31), params={})
    sqlglot.parse_one(text, read="clickhouse")
    assert 's.ema50d AS "ema50d"' in text
    assert "FROM screener_price_tech_daily AS s FINAL" in text
    # split_adjusted: converted to the data date's traded price through close (0043).
    assert '((s.ema50d * s.closeunadj) / nullIf(s.close,' in text
    assert "(s.close > s.ema50d)" in text
