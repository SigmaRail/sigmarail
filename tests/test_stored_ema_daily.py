"""``ema_daily.ema21d`` and ``ema50d``: the stored EMAs (ADR 0022, ADR 0057, ADR 0126; #269, #77).

One transform folds both (0057 rule 2), in ``ema_daily``: since ADR 0126 ``daily_metrics`` has no EMAs. Its own SQL runs over synthetic SEP/SFP rows, chunk by
chunk as populate runs it (oldest first), and every value is checked against a plain Python fold
and pandas ``ewm(alpha=2/(n+1), adjust=False)`` seeded with the n-row SMA, for n = 21 and 50:

* NULL before the ticker's n-th price row (0003);
* chunks seed from the stored row before them, and give the same values as one chunk over the
  whole range (0057 rule 3);
* a ticker with no usable seed (first populated mid-history, or never populated) folds its whole
  series;
* a split restatement makes the stored seed's close differ from the source, so the next chunk
  folds the restated whole series instead of seeding from the old basis;
* a 12,000-row history of a high-priced name stays finite and exact (the fold's powers are
  centred on the series).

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
LENGTHS = {"ema21d": 21, "ema50d": 50}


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


def reference(closes: list[float], n: int) -> list[float | None]:
    """The plain fold: NULL before row n, the n-row SMA on it, then the recursion."""
    alpha = 2 / (n + 1)
    out: list[float | None] = []
    ema = None
    for k, x in enumerate(closes, start=1):
        if k < n:
            out.append(None)
            continue
        ema = sum(closes[:n]) / n if k == n else alpha * x + (1 - alpha) * ema
        out.append(ema)
    return out


def pandas_reference(closes: list[float], n: int) -> list[float | None]:
    s = pd.Series(closes, dtype=float)
    if len(s) < n:
        return [None] * len(s)
    seeded = pd.concat([pd.Series([s.iloc[:n].mean()]), s.iloc[n:]], ignore_index=True)
    ema = seeded.ewm(alpha=2 / (n + 1), adjust=False).mean().tolist()
    return [None] * (n - 1) + ema


def _tables_ddl() -> str:
    data = split_sql_statements((SCHEMA / "01-schema-data-tables.sql").read_text())
    wanted = [s for s in data if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (tickers|sep|sfp)\s*$", s)]
    assert len(wanted) == 3
    sequence = split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[0]
    return (";\n".join(wanted + [sequence]) + ";\n" + gate_sql(admit_all=True)
            + (SCHEMA / "212-schema-ema_daily.sql").read_text() + "\n")


#: The chunk the scoped views read their tickers from (ADR 0127): every ticker, numbered 1.
WORK = {"work_build": "t", "work_target": "test", "work_round": 1, "work_chunk": 1, "work_parts": 1, "work_part": 0}


def _work(tickers) -> str:
    """The populate's work table, with one chunk naming ``tickers`` over every date."""
    values = ",".join(f"('t','test',1,1,'{t}','1900-01-01','2299-12-31','test','1900-01-01','2299-12-31')"
                      for t in tickers)
    return ((SCHEMA / "000-schema-lineage_work.sql").read_text() + "\n"
            "INSERT INTO lineage_work (build_id,target,round,chunk_no,ticker,period_start,period_end,cause,"
            f"chunk_start,chunk_end) VALUES {values};\n")


def _prices(ticker: str, table: str, rows: list[tuple[date, float]]) -> str:
    values = ",".join(f"('{ticker}','{d}',{c},{c},{c},{c},1000,{c},{c})" for d, c in rows)
    return (f"INSERT INTO {table} (ticker,date,open,high,low,close,volume,closeadj,closeunadj) "
            f"VALUES {values};\n")


def _world(sessions: int = 300, aaa_from: int = 0) -> str:
    """AAA and BBB (SEP) and FND (SFP); AAA lists at ``aaa_from``."""
    sql = _work(("AAA", "BBB", "FND")) + _tables_ddl()
    sql += ("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
            "('SEP','1','AAA',now()),('SEP','2','BBB',now()),('SFP','3','FND',now());\n")
    sql += gate_write_sql()  # the stored gate, as a run writes it before its first transform (ADR 0135 rule 12)
    sql += "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(
        f"('{d}',{i + 1})" for i, d in enumerate(SESSIONS[:sessions])) + ";\n"
    sql += _prices("AAA", "sep", [(SESSIONS[i], _close("AAA", i)) for i in range(aaa_from, sessions)])
    sql += _prices("BBB", "sep", [(SESSIONS[i], _close("BBB", i)) for i in range(sessions)])
    sql += _prices("FND", "sfp", [(SESSIONS[i], _close("FND", i)) for i in range(sessions)])
    return sql


def _spec():
    return parse_transform((SCHEMA / "212-schema-ema_daily.sql").read_text())


def _chunk(start: date, end: date) -> str:
    params = {"chunk_start_date": str(start), "chunk_end_date": str(end), **WORK}
    return chunk_insert_sql(_spec(), params) + ";\n"


def _chunks(first: int, last: int, size_days: int) -> str:
    """Calendar chunks from session ``first`` through session ``last``, oldest first."""
    sql, start, end = "", SESSIONS[first], SESSIONS[last]
    while start <= end:
        stop = min(start + timedelta(days=size_days - 1), end)
        sql += _chunk(start, stop)
        start = stop + timedelta(days=1)
    return sql


READ = ("SELECT ticker, toString(date), ifNull(toString(ema21d), 'NULL'), ifNull(toString(ema50d), 'NULL') "
        "FROM ema_daily FINAL ORDER BY ticker, date")

#: ``got[column][ticker][day]``.
Got = dict[str, dict[str, dict[str, float | None]]]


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
    database = "t269_stored_ema"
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


def _parse(rows) -> Got:
    out: Got = {column: {} for column in LENGTHS}
    for ticker, day, *values in rows:
        for column, value in zip(LENGTHS, values):
            out[column].setdefault(ticker, {})[str(day)] = None if value in ("NULL", None) else float(value)
    return out


def _assert_matches(got: dict[str, float | None], closes: list[float], days: list[date], n: int, *, label: str):
    want, want_pd = reference(closes, n), pandas_reference(closes, n)
    assert [str(d) for d in days] == sorted(got), label
    for d, w, wp in zip(days, want, want_pd):
        g = got[str(d)]
        if w is None:
            assert g is None and wp is None, f"{label} {d}: {g} before row {n}"
        else:
            assert wp == pytest.approx(w, rel=1e-12)
            assert g == pytest.approx(w, rel=1e-9), f"{label} {d}"


def _closes(ticker: str, first: int, last: int) -> list[float]:
    return [_close(ticker, i) for i in range(first, last + 1)]


# --- the checks, shared by the local and server runs --------------------------------------------

def check_chunked_parity(run):
    # 21-day chunks: the 50th row and many seeds fall on chunk boundaries.
    got = run(_world() + _chunks(0, 299, 21))
    for column, n in LENGTHS.items():
        for ticker in ("AAA", "BBB", "FND"):
            _assert_matches(got[column][ticker], _closes(ticker, 0, 299), SESSIONS[:300], n, label=f"{column} {ticker}")


def check_seeded_resume_equals_whole_recompute(run):
    whole = run(_world() + _chunk(SESSIONS[0], SESSIONS[299]))
    chunked = run(_world() + _chunks(0, 299, 9))
    for column in LENGTHS:
        assert whole[column].keys() == chunked[column].keys()
        for ticker in whole[column]:
            for day, value in whole[column][ticker].items():
                other = chunked[column][ticker][day]
                assert (other is None) == (value is None), (column, ticker, day)
                if value is not None:
                    assert other == pytest.approx(value, rel=1e-9), (column, ticker, day)


def check_no_seed_folds_the_whole_series(run):
    # Populated from session 200 only: no stored row before it, so the first chunk folds each
    # ticker's whole history (the first nightly after the columns are populated does this). AAA
    # listed at session 180, so at 200 it is warming up: ema21d starts on its 21st row (session
    # 200 itself) and ema50d on its 50th. Until then each chunk folds AAA's whole series again.
    got = run(_world(aaa_from=180) + _chunks(200, 299, 30))
    days = SESSIONS[200:300]
    for column, n in LENGTHS.items():
        for ticker in ("BBB", "FND"):
            full = reference(_closes(ticker, 0, 299), n)[200:]
            for d, w in zip(days, full):
                assert got[column][ticker][str(d)] == pytest.approx(w, rel=1e-9), (column, ticker, d)
        aaa = reference(_closes("AAA", 180, 299), n)[20:]
        for d, w in zip(days, aaa):
            g = got[column]["AAA"][str(d)]
            assert (g is None and w is None) or g == pytest.approx(w, rel=1e-9), (column, d)
    assert got["ema50d"]["AAA"][str(days[28])] is None and got["ema50d"]["AAA"][str(days[29])] is not None
    assert got["ema21d"]["AAA"][str(days[0])] is not None


def check_split_restatement_refolds_from_the_restated_series(run):
    # Populate through session 249, then AAA splits 2:1 at session 250: SEP restates every earlier
    # close to half. The next chunk's seed (session 249) no longer matches its source close, so
    # the chunk folds AAA's restated whole series. BBB still seeds from its stored row.
    restated = [(SESSIONS[i], round(_close("AAA", i) / 2, 4)) for i in range(250)]
    after = [(SESSIONS[i], round(_close("AAA", i) / 2, 4)) for i in range(250, 300)]
    script = (_world(sessions=250) + _chunks(0, 249, 30)
              + "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(
                  f"('{SESSIONS[i]}',{i + 1})" for i in range(250, 300)) + ";\n"
              + _prices("AAA", "sep", restated + after)
              + _prices("BBB", "sep", [(SESSIONS[i], _close("BBB", i)) for i in range(250, 300)])
              + _prices("FND", "sfp", [(SESSIONS[i], _close("FND", i)) for i in range(250, 300)])
              + _chunks(250, 299, 30))
    got = run(script)
    for column, n in LENGTHS.items():
        want = reference([c for _, c in restated + after], n)
        for i in range(250, 300):
            assert got[column]["AAA"][str(SESSIONS[i])] == pytest.approx(want[i], rel=1e-9), (column, i)
        # The whole-series pass writes every row up to the chunk end, so the stored rows before the
        # split are rewritten on the restated basis in the same run.
        for i in range(0, 250):
            g = got[column]["AAA"][str(SESSIONS[i])]
            assert (g is None and want[i] is None) or g == pytest.approx(want[i], rel=1e-9), (column, i)
        bbb = reference(_closes("BBB", 0, 299), n)
        for i in range(250, 300):
            assert got[column]["BBB"][str(SESSIONS[i])] == pytest.approx(bbb[i], rel=1e-9), (column, i)


def check_chunks_seed_from_the_stored_row(run):
    # The stored EMAs on BBB's last row before the chunk are replaced by 100 and 200 (same close),
    # so a chunk that seeds from them, rather than refolding the whole series, continues from them.
    d, c = SESSIONS[249], _close("BBB", 249)
    tamper = (f"INSERT INTO ema_daily (ticker,date,lastupdated,close,ema21d,ema50d) "
              f"VALUES ('BBB','{d}',now() + 3600,{c},100,200);\n")
    got = run(_world() + _chunks(0, 249, 60) + tamper + _chunks(250, 299, 60))
    for column, seed in (("ema21d", 100.0), ("ema50d", 200.0)):
        alpha, ema = 2 / (LENGTHS[column] + 1), seed
        for i in range(250, 300):
            ema = alpha * _close("BBB", i) + (1 - alpha) * ema
            assert got[column]["BBB"][str(SESSIONS[i])] == pytest.approx(ema, rel=1e-9), (column, i)


def check_a_seed_needs_both_emas(run):
    # A stored row with ema21d but no ema50d (a ticker between its 21st and 50th row, or a row
    # written before ema50d existed) is no seed: the chunk folds the whole series for both.
    d, c = SESSIONS[249], _close("BBB", 249)
    tamper = (f"INSERT INTO ema_daily (ticker,date,lastupdated,close,ema21d,ema50d) "
              f"VALUES ('BBB','{d}',now() + 3600,{c},100,NULL);\n")
    got = run(_world() + _chunks(0, 249, 60) + tamper + _chunks(250, 299, 60))
    for column, n in LENGTHS.items():
        want = reference(_closes("BBB", 0, 299), n)
        for i in range(250, 300):
            assert got[column]["BBB"][str(SESSIONS[i])] == pytest.approx(want[i], rel=1e-9), (column, i)


LONG = 12_000


def check_a_long_high_priced_history_stays_finite(run):
    # 12,000 rows (about 46 years of sessions) of a name trading near 600,000: without centring,
    # (20/22)^-m overflows a double after about 7,300 rows at this price. Nothing is stored before
    # the first chunk, so it folds the whole series; the second chunk seeds from it.
    days = _sessions(LONG + 60, start=date(1980, 1, 1))
    closes = [round(600_000 + 40_000 * math.sin(i / 37) + 9 * i, 2) for i in range(LONG + 60)]
    sql = _work(("BIG",)) + _tables_ddl() + "SET max_partitions_per_insert_block = 0;\n"  # 46 years of monthly partitions
    sql += "INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES ('SEP','9','BIG',now());\n"
    sql += gate_write_sql()  # the stored gate, as a run writes it before its first transform (ADR 0135 rule 12)
    sql += "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(f"('{d}',{i + 1})" for i, d in enumerate(days)) + ";\n"
    sql += _prices("BIG", "sep", list(zip(days, closes)))
    got = run(sql + _chunk(days[LONG - 30], days[LONG - 1]) + _chunk(days[LONG], days[-1]))
    for column, n in LENGTHS.items():
        want = reference(closes, n)
        values = got[column]["BIG"]
        # The whole-series pass writes every row up to the chunk end, from the ticker's first.
        assert sorted(values) == [str(d) for d in days], column
        for i in range(n - 1, LONG + 60):
            assert values[str(days[i])] == pytest.approx(want[i], rel=1e-9), (column, i)


CHECKS = [check_chunked_parity, check_seeded_resume_equals_whole_recompute, check_chunks_seed_from_the_stored_row,
          check_a_seed_needs_both_emas, check_no_seed_folds_the_whole_series,
          check_split_restatement_refolds_from_the_restated_series, check_a_long_high_priced_history_stays_finite]


@pytest.mark.parametrize("n", LENGTHS.values())
def test_the_python_and_pandas_references_agree(n):
    closes = _closes("BBB", 0, 299)
    for a, b in zip(reference(closes, n), pandas_reference(closes, n)):
        assert (a is None and b is None) or a == pytest.approx(b, rel=1e-12)
    assert reference(closes[:n - 1], n) == [None] * (n - 1)
    assert reference(closes, n)[n - 1] == pytest.approx(sum(closes[:n]) / n)


def test_the_columns_and_their_comments_are_declared():
    sql = (SCHEMA / "212-schema-ema_daily.sql").read_text()
    assert re.search(r"`ema21d` Nullable\(Float64\) COMMENT '21-session EMA of split-adjusted close", sql)
    assert re.search(r"`ema50d` Nullable\(Float64\) COMMENT '50-session EMA of split-adjusted close", sql)
    assert {"ema21d", "ema50d"} <= set(_spec().columns)
    view = sql.split("CREATE VIEW", 1)[1]
    assert "exponentialMovingAverage" not in view
    # ADR 0126: the screener reads them from ema_daily, and daily_metrics no longer has them.
    screener = (SCHEMA / "176-schema-screener_price_tech_daily.sql").read_text()
    assert re.search(r"\bed\.ema21d\b", screener) and re.search(r"\bed\.ema50d\b", screener)
    assert "LEFT JOIN ema_daily AS ed FINAL" in screener
    daily = parse_transform((SCHEMA / "02-schema-daily_metrics.sql").read_text())
    assert not {"ema21d", "ema50d", "ema30d", "ema130d"} & set(daily.columns)


def test_daily_metrics_reads_a_plain_350_session_window():
    # ADR 0126 rule 2: without the EMAs, daily_metrics needs no whole history. Its lookback is a
    # session count, it does not read itself, and its longest rolling window fits inside it.
    text = (SCHEMA / "02-schema-daily_metrics.sql").read_text()
    daily = parse_transform(text)
    assert daily.config["lookback"] == 350
    assert "daily_metrics" not in daily.config["reads"]  # no freshness read of its own rows (ADR 0127)
    assert "self_reach" not in daily.config
    longest = max(int(n) for n in re.findall(r"ROWS BETWEEN (\d+) PRECEDING", daily.body))
    assert longest + 1 <= 350


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_stored_emas_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_stored_emas_on_the_test_clickhouse(check, global_client):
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
    assert "FROM screener_core_daily AS s FINAL LEFT ANY JOIN" in text
    # ema50d and close come from the table of prices adjusted for splits (#1682).
    assert "(SELECT permaticker, date, ema50d, close FROM screener_split_prices_daily FINAL WHERE" in text
    # split_adjusted: converted to the data date's traded price through close (0043).
    assert '((s.ema50d * s.closeunadj) / nullIf(s.close,' in text
    assert "(s.close > s.ema50d)" in text
