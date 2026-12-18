"""The RS rating averages in transform 50 read the full window, however the populate is chunked (#726).

``sma10d/21d/50d/200d_rs_rating`` once averaged only the rows of the chunk being written, so
every average restarted at each populate chunk and an incremental run averaged only the
dates it updated. This seeds ``relative_strength_base`` and ``relative_strength_ranks`` on
unused 1991 dates for five tickers (a full year; one with missing sessions; one that starts
late; one with NULL ratings, some runs longer than a window; one whose ranks rows on some
dates have no base row), runs the real transform body three ways, and checks each against a
rolling mean of the ticker's ``rs_rating`` rows, NULLs skipped as ``avg`` skips them:

- one chunk for the whole year;
- monthly chunks, as the populate runs it (``chunk_size: 1m``);
- monthly chunks, then an incremental run over the last three dates, whose ranks changed;
  the chunk names only those dates (the populate's work table plans it, ADR 0127), so the
  other rows are not rewritten, and the averages still read the rows before them.

The window counts every ranked session (``relative_strength_ranks``, where ``rs_rating``
lives), including one with no base row; such a date gets no ``relative_strength`` row itself.
Stamps come from the server's clock, so the test does not depend on the host's time zone.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from pathlib import Path

import clickhouse_connect
import pandas as pd
import pytest

from sigmarail.config import get_project_root
from sigmarail.database import execute_sql_file

SCHEMA = Path(get_project_root()) / "src" / "sigmarail" / "sql" / "schema"
TRANSFORM = SCHEMA / "50-schema-relative_strength.sql"
YEAR = (date(1991, 1, 1), date(1991, 12, 31))
TICKERS = ("RSMA_FULL", "RSMA_GAP", "RSMA_LATE", "RSMA_NULLS", "RSMA_NOBASE")
WINDOWS = {"sma10d_rs_rating": 10, "sma21d_rs_rating": 21, "sma50d_rs_rating": 50, "sma200d_rs_rating": 200}
SESSIONS = [d.date() for d in pd.bdate_range(*YEAR)]
GAP = set(SESSIONS[100:140:3])  # RSMA_GAP misses some sessions inside the 200-row window
LATE_START = SESSIONS[180]  # RSMA_LATE has fewer than 200 rows all year
# RSMA_NULLS: a NULL run longer than the 10- and 21-row windows, then scattered NULLs.
NULLS = set(SESSIONS[30:55]) | set(SESSIONS[60:250:7])
# RSMA_NOBASE: ranked sessions with no relative_strength_base row.
NO_BASE = {("RSMA_NOBASE", d) for d in SESSIONS[60:70]}


def _rating(ticker: str, i: int, d: date) -> float | None:
    if ticker == "RSMA_NULLS" and d in NULLS:
        return None
    return float((i * 37 + len(ticker) * 11) % 101)


def _rows() -> dict[str, list[tuple[date, float]]]:
    rows = {}
    for t in TICKERS:
        dates = [
            d for d in SESSIONS
            if not (t == "RSMA_GAP" and d in GAP) and not (t == "RSMA_LATE" and d < LATE_START)
        ]
        rows[t] = [(d, _rating(t, i, d)) for i, d in enumerate(dates)]
    return rows


def _months() -> list[tuple[str, str]]:
    starts = pd.date_range(YEAR[0], YEAR[1], freq="MS")
    return [(s.date().isoformat(), (s + pd.offsets.MonthEnd(0)).date().isoformat()) for s in starts]


def _expected(rows) -> dict[tuple[str, date], dict[str, float | None]]:
    """A rolling mean over the ticker's ranked rows; a window of only NULLs averages to NULL."""
    out = {}
    for t, series in rows.items():
        s = pd.Series([math.nan if v is None else v for _, v in series], index=[d for d, _ in series], dtype=float)
        means = {col: s.rolling(n, min_periods=1).mean() for col, n in WINDOWS.items()}
        for d in s.index:
            if (t, d) in NO_BASE:
                continue
            out[(t, d)] = {col: None if math.isnan(m[d]) else float(m[d]) for col, m in means.items()}
    return out


def _server_now(client) -> datetime:
    """The server's clock, time-zone aware: lastupdated stamps compare on the server."""
    return client.query("SELECT now()").first_row[0]


def _seed(client, rows, stamp: datetime) -> None:
    base, ranks = [], []
    for t, series in rows.items():
        for d, rating in series:
            if (t, d) not in NO_BASE:
                base.append((t, d, 0.1, 0.1, 0.1, 0.1, 1.0, "stocks", stamp))
            ranks.append((t, d, 0.5, 0.5, 0.5, 0.5, 0.5, rating, 1, stamp))
    client.insert(
        "relative_strength_base", base,
        column_names=["ticker", "date", "yearly_performance", "performance_6m", "performance_3m",
                      "performance_1m", "price_relative_ratio", "pool", "lastupdated"],
    )
    client.insert(
        "relative_strength_ranks", ranks,
        column_names=["ticker", "date", "yearly_pct", "performance_6m_pct", "performance_3m_pct",
                      "performance_1m_pct", "blended_pct", "rs_rating", "momentum_rank", "lastupdated"],
    )


def _delete(client, table: str) -> None:
    client.command(
        f"ALTER TABLE {table} DELETE WHERE ticker IN %(t)s SETTINGS mutations_sync=2",
        parameters={"t": TICKERS},
    )


def _run(client, start: str, end: str) -> None:
    from sigmarail.transform_sql import run_transform_file

    run_transform_file(client, TRANSFORM, {"chunk_start_date": start, "chunk_end_date": end})


def _stored(client) -> dict[tuple[str, date], dict[str, float]]:
    cols = list(WINDOWS)
    res = client.query(
        f"SELECT ticker, date, {', '.join(cols)} FROM relative_strength FINAL "
        "WHERE ticker IN %(t)s AND date BETWEEN %(s)s AND %(e)s",
        parameters={"t": TICKERS, "s": YEAR[0], "e": YEAR[1]},
    )
    return {(r[0], r[1]): dict(zip(cols, r[2:])) for r in res.result_rows}


def _mismatches(got, want) -> list[str]:
    problems = [f"missing {k}" for k in want if k not in got]
    problems += [f"unexpected row {k}" for k in got if k not in want]
    for key, expected in want.items():
        for col, value in expected.items():
            actual = got.get(key, {}).get(col)
            same = (actual is None and value is None) or (
                actual is not None and value is not None
                and math.isclose(actual, value, rel_tol=1e-9, abs_tol=1e-9)
            )
            if not same:
                problems.append(f"{key[0]} {key[1]} {col}: got {actual}, want {value}")
    return problems


def _lastupdated(client) -> dict[tuple[str, date], datetime]:
    res = client.query(
        "SELECT ticker, date, lastupdated FROM relative_strength FINAL WHERE ticker IN %(t)s",
        parameters={"t": TICKERS},
    )
    return {(r[0], r[1]): r[2] for r in res.result_rows}


@pytest.fixture(scope="module")
def client(global_client: clickhouse_connect.driver.Client):
    for name in (
        "48-schema-relative_strength_base.sql",
        "49-schema-relative_strength_ranks.sql",
        "50-schema-relative_strength.sql",
    ):
        assert execute_sql_file(SCHEMA / name, description=name), f"failed to load {name}"
    for table in ("relative_strength", "relative_strength_ranks", "relative_strength_base"):
        _delete(global_client, table)
    rows = _rows()
    _seed(global_client, rows, _server_now(global_client))
    yield global_client, rows
    for table in ("relative_strength", "relative_strength_ranks", "relative_strength_base"):
        _delete(global_client, table)


def test_the_window_rows_are_what_the_test_means(client) -> None:
    _, rows = client
    assert len(rows["RSMA_FULL"]) > 200
    assert len(rows["RSMA_LATE"]) < 200
    assert len(rows["RSMA_GAP"]) == len(rows["RSMA_FULL"]) - len(GAP)
    want = _expected(rows)
    assert any(v["sma10d_rs_rating"] is None for k, v in want.items() if k[0] == "RSMA_NULLS")
    assert any(v["sma10d_rs_rating"] is not None for k, v in want.items() if k[0] == "RSMA_NULLS")


def test_one_chunk_matches_a_rolling_mean(client) -> None:
    ch, rows = client
    _delete(ch, "relative_strength")
    _run(ch, YEAR[0].isoformat(), YEAR[1].isoformat())
    assert _mismatches(_stored(ch), _expected(rows)) == []


def test_monthly_chunks_match_a_full_run(client) -> None:
    ch, rows = client
    _delete(ch, "relative_strength")
    for start, end in _months():
        _run(ch, start, end)
    assert _mismatches(_stored(ch), _expected(rows)) == []


def test_an_incremental_run_reads_the_rows_before_the_dates_it_updates(client) -> None:
    ch, rows = client
    _delete(ch, "relative_strength")
    for start, end in _months():
        _run(ch, start, end)

    before = _lastupdated(ch)

    # New ranks for the last three sessions only, stamped after the rows just written.
    changed = {
        t: series[:-3] + [(d, None if v is None else 100.0 - v) for d, v in series[-3:]]
        for t, series in rows.items()
    }
    later = {t: series[-3:] for t, series in changed.items()}
    _seed(ch, later, _server_now(ch) + timedelta(hours=1))
    _run(ch, SESSIONS[-3].isoformat(), YEAR[1].isoformat())

    got = _stored(ch)
    assert _mismatches(got, _expected(changed)) == []
    # Only the three updated dates were rewritten; every other row kept its stamp.
    updated = set(SESSIONS[-3:])
    after = _lastupdated(ch)
    assert [k for k in before if k[1] not in updated and after[k] != before[k]] == []
    # The averages on the updated dates span far more than the three updated rows.
    last = rows["RSMA_FULL"][-1][0]
    assert got[("RSMA_FULL", last)]["sma200d_rs_rating"] != pytest.approx(
        sum(100.0 - v for _, v in rows["RSMA_FULL"][-3:]) / 3
    )
