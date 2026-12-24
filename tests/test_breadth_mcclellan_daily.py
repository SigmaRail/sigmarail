"""ADR 0130 rules 1-2: the McClellan series per universe, folded from the stored breadth counts.

Runs the 58 view on ``clickhouse local`` over synthetic ``broad_market_breadth`` rows: a
hand-worked step, warm-ups, a flat universe, pandas parity over about 2,700 sessions with a
session of no movers and a session with no counts row, and chunked loads equal to one load.
"""

from __future__ import annotations

import math
import random
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs clickhouse local")

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
VIEW = "58-schema-breadth_mcclellan_daily.sql"
SERIES = ("mco", "mco_net", "mcsi", "mcsi_sma10", "mco_z", "mcsi_z")


def _sessions(n: int, start: date = date(2014, 1, 1)) -> list[date]:
    days, d = [], start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _counts_ddl() -> str:
    statements = split_sql_statements((SCHEMA / "54-schema-broad_market_breadth.sql").read_text())
    found = [s for s in statements if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS broad_market_breadth\s*$", s)]
    assert len(found) == 1
    return found[0] + ";\n"


def _world(rows) -> str:
    """``rows``: (universe, date, advancers, decliners)."""
    values = ",".join(f"('{u}','{d}',{a},{b},{a - b})" for u, d, a, b in rows)
    return (_counts_ddl() + "INSERT INTO broad_market_breadth (universe, date, advancers, decliners, net_advances) "
            f"SETTINGS max_partitions_per_insert_block = 0 VALUES {values};\n")


def _view() -> str:
    return (SCHEMA / VIEW).read_text()


def _chunk(view: str, start: date, end: date) -> str:
    return chunk_insert_sql(parse_transform(view), {"chunk_start_date": str(start), "chunk_end_date": str(end)}) + ";\n"


def _chunks(view: str, first: date, last: date, size_days: int) -> str:
    sql, start = "", first
    while start <= last:
        stop = min(start + timedelta(days=size_days - 1), last)
        sql += _chunk(view, start, stop)
        start = stop + timedelta(days=1)
    return sql


READ = ("SELECT universe, toString(date), " + ", ".join(f"toString({c})" for c in SERIES)
        + " FROM breadth_mcclellan_daily FINAL ORDER BY universe, date FORMAT TSV;\n")


def _run(script: str) -> list[list[str]]:
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script, capture_output=True, text=True,
                         timeout=600, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return [line.split("\t") for line in out.stdout.strip().splitlines()]


def _load(rows, first: date, last: date) -> dict:
    view = _view()
    got: dict = {}
    for universe, day, *values in _run(_world(rows) + view + "\n" + _chunk(view, first, last) + READ):
        got.setdefault(universe, {})[date.fromisoformat(day)] = tuple(
            None if v == "\\N" else float(v) for v in values)
    return got


# --- a hand-worked step ---------------------------------------------------------------------------

def test_the_first_step_after_the_seed_matches_the_hand_worked_values():
    # 39 sessions of 60 up and 50 down (net 10, ratio 1/11), then 100 up and 50 down (net 50, ratio 1/3).
    days = _sessions(40)
    rows = [("sp500", d, 60, 50) for d in days[:39]] + [("sp500", days[39], 100, 50)]
    got = _load(rows, days[0], days[-1])["sp500"]
    for d in days[:38]:
        assert got[d] == (None,) * 6, "nothing is known before the 39th session"
    mco, mco_net, mcsi, sma10, mco_z, mcsi_z = got[days[38]]
    # Both EMAs are seeded with the mean of a constant input, so the 39th session's difference is 0.
    assert mco == pytest.approx(0.0, abs=1e-15) and mco_net == pytest.approx(0.0, abs=1e-12)
    assert mcsi == pytest.approx(0.0, abs=1e-15) and sma10 is None and mco_z is None and mcsi_z is None
    mco, mco_net, mcsi, sma10, mco_z, mcsi_z = got[days[39]]
    # EMA19 steps by 2/20 of the jump, EMA39 by 2/40: net 10 + 4 - (10 + 2) = 2;
    # ratio (0.1 - 0.05) * (1/3 - 1/11) = 0.4/33.
    assert mco_net == pytest.approx(2.0, rel=1e-12)
    assert mco == pytest.approx(0.4 / 33, rel=1e-12)
    assert mcsi == pytest.approx(0.4 / 33, rel=1e-12)
    assert (sma10, mco_z, mcsi_z) == (None, None, None)


def test_a_session_with_no_movers_leaves_the_ratio_series_unknown_and_steps_net():
    # 39 sessions of net 10; the 40th has no advancer or decliner; the 41st jumps to net 50.
    days = _sessions(41)
    rows = ([("sp500", d, 60, 50) for d in days[:39]] + [("sp500", days[39], 0, 0)]
            + [("sp500", days[40], 100, 50)])
    got = _load(rows, days[0], days[-1])["sp500"]
    mco, mco_net, mcsi, *_ = got[days[39]]
    assert (mco, mcsi) == (None, None)
    # Net steps on the zero: 10 - 1 - (10 - 0.5) = -0.5.
    assert mco_net == pytest.approx(-0.5, rel=1e-12)
    mco, mco_net, mcsi, *_ = got[days[40]]
    # The ratio series skip the empty session: the same step as the hand-worked test.
    assert mco == pytest.approx(0.4 / 33, rel=1e-12)
    assert mcsi == pytest.approx(0.4 / 33, rel=1e-12)


# --- pandas parity over a long history ------------------------------------------------------------

LONG = _sessions(2700)
NO_MOVERS = LONG[1500]     # sp500: no advancer or decliner
NO_ROW = LONG[2000]        # sp500: no counts row at all


def _long_rows():
    rng = random.Random(1106)
    rows = []
    for i, d in enumerate(LONG):
        size = 3000 + i  # the broad market grows
        a = rng.randint(0, size)
        rows.append(("broad_market", d, a, rng.randint(0, size - a)))
        if d == NO_ROW:
            continue
        members = 500 + (i % 7) - 3  # the S&P 500 holds 497 to 503
        a = 0 if d == NO_MOVERS else rng.randint(0, members)
        b = 0 if d == NO_MOVERS else rng.randint(0, members - a)
        rows.append(("sp500", d, a, b))
    # A flat universe: as many up as down on every session.
    rows += [("flat", d, 100, 100) for d in LONG[:700]]
    return rows


def _seeded_ema(values: pd.Series, n: int) -> pd.Series:
    """0126 rule 1: the first value is the mean of the first n inputs, then pandas' adjust=False EMA."""
    seed = values.iloc[:n].sum() / n
    stepped = pd.concat([pd.Series([seed], index=[values.index[n - 1]]), values.iloc[n:]])
    ema = stepped.ewm(span=n, adjust=False).mean()
    return ema.reindex(values.index)


def _expected(rows, universe: str) -> pd.DataFrame:
    frame = pd.DataFrame([(d, a, b) for u, d, a, b in rows if u == universe], columns=["date", "a", "b"])
    frame = frame.set_index("date").sort_index()
    net = (frame.a - frame.b).astype(float)
    frame["mco_net"] = _seeded_ema(net, 19) - _seeded_ema(net, 39)
    known = frame[(frame.a + frame.b) > 0]
    ratio = (known.a - known.b) / (known.a + known.b)
    mco = (_seeded_ema(ratio, 19) - _seeded_ema(ratio, 39)).dropna()
    mcsi = mco.cumsum()
    out = pd.DataFrame({"mco": mco, "mcsi": mcsi})
    out["mcsi_sma10"] = mcsi.rolling(10, min_periods=10).mean()
    for name, s in (("mco_z", mco), ("mcsi_z", mcsi)):
        mean = s.rolling(2520, min_periods=504).mean()
        std = s.rolling(2520, min_periods=504).std(ddof=0)
        out[name] = ((s - mean) / std).where(std > 0)
    return frame[["mco_net"]].join(out)


@pytest.fixture(scope="module")
def long_load():
    rows = _long_rows()
    return rows, _load(rows, LONG[0], LONG[-1])


def _close(got, want, rel):
    if want is None or (isinstance(want, float) and math.isnan(want)):
        return got is None
    return got is not None and got == pytest.approx(want, rel=rel, abs=1e-9)


@pytest.mark.parametrize("universe", ["broad_market", "sp500"])
def test_series_match_pandas_over_a_long_history(long_load, universe):
    rows, got = long_load
    want = _expected(rows, universe)
    assert sorted(got[universe]) == list(want.index), "one row per counts row"
    tolerance = {"mco": 1e-9, "mco_net": 1e-9, "mcsi": 1e-9, "mcsi_sma10": 1e-9, "mco_z": 1e-6, "mcsi_z": 1e-6}
    for d, row in want.iterrows():
        for c, value in zip(SERIES, got[universe][d]):
            assert _close(value, row[c], tolerance[c]), (universe, d, c, value, row[c])


def test_warm_ups_end_on_the_counted_values(long_load):
    rows, got = long_load
    sp = got["sp500"]
    days = sorted(sp)
    assert NO_ROW not in sp and len(days) == len(LONG) - 1

    def first(c):
        return next(i for i, d in enumerate(days) if sp[d][SERIES.index(c)] is not None)

    assert first("mco_net") == 38 and first("mco") == 38, "the 39th counts row; no empty session before it"
    assert first("mcsi_sma10") == 38 + 9, "the 10th summation value"
    assert first("mco_z") == 38 + 503 and first("mcsi_z") == 38 + 503, "the 504th value"
    assert sp[NO_MOVERS][SERIES.index("mco")] is None and sp[NO_MOVERS][SERIES.index("mco_net")] is not None


def test_a_flat_universe_has_no_z_score(long_load):
    _, got = long_load
    flat = got["flat"]
    days = sorted(flat)
    for d in days[38:]:
        mco, mco_net, mcsi, sma10, mco_z, mcsi_z = flat[d]
        assert (mco, mco_net, mcsi) == (0.0, 0.0, 0.0)
        assert mco_z is None and mcsi_z is None, "the deviation is 0"
    assert flat[days[-1]][SERIES.index("mcsi_sma10")] == 0.0


def test_chunked_loads_equal_one_load():
    rows = _long_rows()
    view = _view()
    one = _run(_world(rows) + view + "\n" + _chunk(view, LONG[0], LONG[-1]) + READ)
    assert len(one) == 2 * len(LONG) - 1 + 700
    for size in (365, 150, 31):
        chunked = _run(_world(rows) + view + "\n" + _chunks(view, LONG[0], LONG[-1], size) + READ)
        assert chunked == one, size
