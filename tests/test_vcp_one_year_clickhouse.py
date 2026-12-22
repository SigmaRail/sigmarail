"""The VCP transform equals its Python reference on long synthetic histories (#1240).

A base is at most 260 sessions, and each row folds its own newest 520 sessions. On a real
ClickHouse (``pytest --sigmarail-clickhouse``), under the settings the transform declares:

* every row of three 900-session histories equals the reference, written in chunks of different
  lengths;
* a base qualifies on its 260th session and not on its 261st;
* after a 2:1 split restates earlier prices, a rewrite replaces the stored rows, and no breakout
  row closes below its pivot line.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import parse_transform
from tests.support import vcp_zigzag_reference as vcp

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
VCP = SCHEMA / "201-schema-screener_vcp_pivot_daily.sql"
PRICES = SCHEMA / "176-schema-screener_price_tech_daily.sql"
DB = "t1240_vcp_one_year"
SESSIONS = [d for d in (date(2020, 1, 1) + timedelta(days=i) for i in range(1300)) if d.weekday() < 5][:900]
SPLIT_AT = 700
#: The bar that opens the crafted base of ticker EDGE.
BASE_OPEN = 100
FACTS = ["contraction_count", "days_in_base", "ignored_legs", "pivot_proximity_band", "execution_state",
         "days_since_pivot"]
FLOATS = ["pivot_line", "dist_to_pivot_pct", "contraction_ratio", "first_leg_depth", "base_high", "base_depth",
          "last_pivot_low", "volume_dryup_ratio", "breakout_volume_ratio"]
FLAGS = ["depths_descending", "depths_descending_tol", "highs_descending", "highs_descending_tol",
         "lows_ascending", "lows_ascending_tol", "halving", "max_contraction_ratio_ok", "first_leg_deep_enough",
         "legs_long_enough", "base_long_enough", "base_qualified", "wide_and_loose", "has_shakeout",
         "volume_dryup_compressing", "atr_contracting", "breakout", "breakout_clear", "breakout_event",
         "breakout_on_volume"]
ARRAYS = {"contraction_depths": "depths", "leg_depths": "leg_depths_all", "leg_days": "leg_days",
          "leg_highs": "leg_highs", "leg_volume_ratios": "leg_volume_ratios", "leg_atr_ratios": "leg_atr_ratios"}


def _spec():
    statement = next(s for s in split_sql_statements(VCP.read_text()) if "CREATE VIEW" in s)
    return parse_transform(statement, path=VCP)


def _walk(seed: int, daily: float) -> list[tuple]:
    """(high, low, close, volume, avg_vol_50d, atr_14, sma200d) per session of a random walk."""
    rng = np.random.default_rng(seed)
    close = 80 * np.exp(np.cumsum(rng.normal(0.0004, daily, len(SESSIONS))))
    spread = np.abs(rng.normal(0, daily / 2, (2, len(SESSIONS))))
    volume = rng.integers(200_000, 3_000_000, len(SESSIONS))
    return [(round(c * (1 + u), 4), round(c * (1 - d), 4), round(c, 4), int(v), 1_000_000, round(c * daily, 4), 80.0)
            for c, u, d, v in zip(close, *spread, volume)]


def _edge() -> list[tuple]:
    """A climb to bar 100, two pullbacks (20% then 10%), then a flat line for the rest."""
    knots = [(0, 60.0), (BASE_OPEN, 100.0), (120, 80.0), (140, 98.0), (160, 88.2), (180, 95.0), (899, 95.0)]
    closes = np.interp(range(len(SESSIONS)), [k for k, _ in knots], [p for _, p in knots])
    return [(round(c * 1.002, 4), round(c * 0.998, 4), round(c, 4), 1_000_000, 1_000_000, 1.0, 80.0) for c in closes]


def _unsplit(bars: list[tuple]) -> list[tuple]:
    """What was stored before the split was known: earlier prices still at twice the new basis."""
    return [(h * 2, lo * 2, c * 2, v // 2, a // 2, atr * 2, s * 2) if i < SPLIT_AT else (h, lo, c, v, a, atr, s)
            for i, (h, lo, c, v, a, atr, s) in enumerate(bars)]


CALM, WILD, SPLIT = _walk(1, 0.02), _walk(2, 0.035), _walk(3, 0.025)


def _connect(database: str = "default"):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database,
    )


@pytest.fixture(scope="module")
def db(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = _connect(DB)
    prices = next(s for s in split_sql_statements(PRICES.read_text())
                  if "CREATE TABLE IF NOT EXISTS screener_price_tech_daily" in s)
    for statement in [prices, *split_sql_statements(VCP.read_text())]:
        client.command(statement)
    for ticker, bars in (("CALM", CALM), ("WILD", WILD), ("EDGE", _edge()), ("SPLIT", _unsplit(SPLIT))):
        _load(client, ticker, bars)
    yield client
    admin.command(f"DROP DATABASE IF EXISTS {DB}")


def _load(client, ticker: str, bars: list[tuple]) -> None:
    client.insert("screener_price_tech_daily", [(ticker, d, *bar) for d, bar in zip(SESSIONS, bars)],
                  column_names=["ticker", "date", "high", "low", "close", "volume", "avg_vol_50d", "atr_14", "sma200d"])


def _write(client, sessions_per_chunk: int) -> None:
    """Write the whole history in chunks, under the memory limits the transform declares."""
    spec = _spec()
    settings = {k: spec.config[k] for k in ("max_memory_usage", "max_memory_usage_for_user")}
    columns = [r[0] for r in client.query(f"DESCRIBE ({spec.body.strip().rstrip(';')})", parameters={
        "chunk_start_date": str(SESSIONS[0]), "chunk_end_date": str(SESSIONS[0])}).result_rows]
    for i in range(0, len(SESSIONS), sessions_per_chunk):
        chunk = SESSIONS[i:i + sessions_per_chunk]
        client.command(f"INSERT INTO screener_vcp_pivot_daily ({', '.join(columns)}) {spec.body.strip().rstrip(';')}",
                       parameters={"chunk_start_date": str(chunk[0]), "chunk_end_date": str(chunk[-1])},
                       settings=settings)


def _stored(client, ticker: str) -> list[dict]:
    result = client.query("SELECT * FROM screener_vcp_pivot_daily FINAL WHERE ticker = {t:String} ORDER BY date",
                          parameters={"t": ticker})
    return [dict(zip(result.column_names, row)) for row in result.result_rows]


def _assert_equals_reference(rows: list[dict], bars: list[tuple]) -> None:
    highs, lows, closes, volumes, avg_volumes, atrs, sma200s = (list(column) for column in zip(*bars))
    assert [row["date"] for row in rows] == SESSIONS
    for i, row in enumerate(rows):
        ref = vcp.state_at(SESSIONS, highs, lows, i, closes=closes, volumes=volumes, avg_vol_50d=avg_volumes,
                           atr_14=atrs, sma200=sma200s[i])
        at = (row["ticker"], str(row["date"]))
        for name in FACTS:
            assert row[name] == getattr(ref, name), (at, name)
        for name in FLAGS:
            assert bool(row[name]) is bool(getattr(ref, name)), (at, name)
        for name in FLOATS:
            want = getattr(ref, name)
            assert row[name] == (None if want is None else pytest.approx(want, rel=1e-4, abs=1e-5)), (at, name)
        for name, source in ARRAYS.items():
            assert list(row[name]) == pytest.approx(getattr(ref, source), rel=1e-4, abs=1e-5), (at, name)
        for name, index in (("pivot_line_date", ref.pivot_line_idx), ("pivot_confirm_date", ref.pivot_confirm_idx)):
            assert row[name] == (None if index is None else SESSIONS[index]), (at, name)


@pytest.mark.integration
@pytest.mark.parametrize("sessions_per_chunk", [900, 130])
def test_every_row_equals_the_reference_however_the_dates_are_chunked(db, sessions_per_chunk):
    db.command("TRUNCATE TABLE screener_vcp_pivot_daily")
    _write(db, sessions_per_chunk)
    for ticker, bars in (("CALM", CALM), ("WILD", WILD), ("EDGE", _edge())):
        _assert_equals_reference(_stored(db, ticker), bars)


@pytest.mark.integration
def test_a_base_qualifies_for_one_year_and_no_longer(db):
    db.command("TRUNCATE TABLE screener_vcp_pivot_daily")
    _write(db, 900)
    rows = _stored(db, "EDGE")
    last, over = rows[BASE_OPEN + 260], rows[BASE_OPEN + 261]
    assert (last["days_in_base"], last["contraction_count"], last["base_qualified"]) == (260, 2, 1)
    assert (over["days_in_base"], over["contraction_count"], over["base_qualified"]) == (261, 2, 0)
    assert not any(row["base_qualified"] for row in rows[BASE_OPEN + 261:])


@pytest.mark.integration
def test_a_split_restatement_replaces_the_stored_rows(db):
    db.command("TRUNCATE TABLE screener_vcp_pivot_daily")
    _write(db, 900)
    _assert_equals_reference(_stored(db, "SPLIT"), _unsplit(SPLIT))
    _load(db, "SPLIT", SPLIT)
    _write(db, 130)
    rows = _stored(db, "SPLIT")
    _assert_equals_reference(rows, SPLIT)
    breakouts = [(row, bar) for row, bar in zip(rows, SPLIT) if row["breakout"]]
    assert breakouts and all(bar[2] > row["pivot_line"] for row, bar in breakouts)
