"""The weekly market stage of ``weekly_metrics_derived`` (05) follows ADR 0138 (#1382).

The transform's own SQL runs over synthetic ``weekly_metrics`` rows, chunk by chunk as the populate
runs it, and every week is checked against ``reference``: rules 1, 2, 4 and 5 written plainly in
Python with exact fractions, so an edge (a slope of exactly 1%, a close exactly on the average or on
the edge of a third) can't be decided by rounding. The hand-worked cases state the week and the code
the record's rules give, so the reference itself is held to the record.
"""
from __future__ import annotations

import os
import random
import shutil
import subprocess
from datetime import date, timedelta
from fractions import Fraction

import pytest

from sigmarail.sql_script import split_sql_statements
from tests.test_weekly_ema_fold import DERIVED, _chunk, _tables_ddl, _work

FIRST = date(2010, 1, 4)
Row = tuple[str | None, int | None, int | None]  # stage code, weeks in the stage, weeks in the code


def reference(closes: list[float | None]) -> list[Row]:
    """ADR 0138 rules 1, 2, 4 and 5, one stored weekly row at a time."""
    exact = [None if c is None else Fraction(c) for c in closes]
    averages: list[Fraction | None] = []
    for i in range(len(exact)):
        last = exact[max(0, i - 29): i + 1]
        averages.append(sum(last) / 30 if len(last) == 30 and None not in last else None)

    out: list[Row] = []
    stage, letter, in_stage, in_code = 0, "", None, None
    steepest, stage_closes = Fraction(0), []
    week_before_was_known = False
    for i, close in enumerate(exact):
        average, earlier = averages[i], averages[i - 8] if i >= 8 else None
        if average is None or not earlier:
            stage, week_before_was_known = 0, False
            out.append((None, None, None))
            continue
        slope = average / earlier - 1
        rising, falling = slope > Fraction(1, 100), slope < Fraction(-1, 100)
        if rising and close > average:
            now = 2
        elif falling and close <= average:
            now = 4
        elif stage == 2 and not rising:
            now = 3
        elif stage == 4 and not falling:
            now = 1
        else:
            now = stage
        if now == 0:
            out.append((None, None, None))
            week_before_was_known = True
            continue
        if now != stage:
            stage, letter, stage_closes, steepest = now, "A", [close], slope
            in_stage = in_code = 1 if week_before_was_known else None
        else:
            stage_closes.append(close)
            in_stage = None if in_stage is None else in_stage + 1
            low, high = min(stage_closes), max(stage_closes)
            third = (high - low) / 3
            before = letter
            if stage == 2:
                letter = "A" if slope > steepest else "B" if slope < steepest / 2 else letter
                steepest = max(steepest, slope)
            elif stage == 4:
                letter = "A" if slope < steepest else "B" if slope > steepest / 2 else letter
                steepest = min(steepest, slope)
            elif high > low and in_stage >= 5:
                if stage == 1 and close > average and close >= high - third:
                    letter = "B"
                if stage == 3 and close <= average and close <= low + third:
                    letter = "B"
            in_code = 1 if letter != before else None if in_code is None else in_code + 1
        week_before_was_known = True
        out.append((f"{stage}{letter}", in_stage, in_code))
    return out


# --- the synthetic tickers ------------------------------------------------------------------------

def _path(*legs: tuple[int, float], start: float = 100.0) -> list[float]:
    """Closes on a grid of 1/64, so every sum and third is exact in the SQL's floats too."""
    closes, value = [], start
    for weeks, step in legs:
        for _ in range(weeks):
            value = round(value * (1 + step) * 64) / 64
            closes.append(value)
    return closes


def _walk(seed: int, weeks: int, swing: float) -> list[float]:
    rng, closes, value, drift = random.Random(seed), [], 80.0, 0.0
    for week in range(weeks):
        if week % 26 == 0:
            drift = rng.uniform(-0.02, 0.02)
        value = max(1.0, round(value * (1 + drift + rng.gauss(0, swing)) * 64) / 64)
        closes.append(value)
    return closes


def _with_gap(closes: list[float], *weeks: int) -> list[float | None]:
    return [None if i in weeks else c for i, c in enumerate(closes)]


CYCLE = _path((45, 0.0), (60, 0.012), (40, 0.0), (60, -0.012), (45, 0.0), (50, 0.012))
SERIES: dict[str, list[float | None]] = {
    "CYCLE": CYCLE,
    "FLAT": [50.0] * 60,
    "SHORT": _path((37, 0.02)),
    "OLD": _path((80, 0.01), (30, 0.0)),
    # The close goes missing in Stage 2, so no average for 30 weeks and no slope for 38.
    "GAP": _with_gap(CYCLE, 80),
    **{f"WALK{n}": _walk(n, 300, swing) for n, swing in enumerate((0.01, 0.02, 0.03, 0.04, 0.05, 0.06))},
    # A walk in which both Stage 2 and Stage 4 fall back to B and return to A on a new steepest slope.
    "RETURN": _walk(74, 300, 0.03),
}
LAST = max(len(c) for c in SERIES.values())


def _monday(week: int) -> date:
    return FIRST + timedelta(weeks=week)


def _insert(ticker: str, closes: list[float | None]) -> str:
    values = ",".join(f"('{ticker}','{_monday(i)}',{'NULL' if c is None else repr(c)})" for i, c in enumerate(closes))
    return f"INSERT INTO weekly_metrics (ticker, date, close) VALUES {values};\n"


def _script(chunks: list[tuple[int, int]], series=None, before: str = "") -> str:
    """weekly_metrics rows, then the transform over ``chunks`` of weeks (both ends included)."""
    series = SERIES if series is None else series
    return (_work(series) + _tables_ddl() + "".join(_insert(t, c) for t, c in series.items()) + before
            + "".join(_chunk(DERIVED, _monday(a), _monday(b)) for a, b in chunks))


ONE = [(0, LAST)]
PIECES = [(a, min(a + 25, LAST)) for a in range(0, LAST + 1, 26)]
READ = ("SELECT ticker, toString(date), ifNull(stage_code, 'NULL'), ifNull(toString(stage_duration), 'NULL'), "
        "toString(stage_transition_state.4) FROM weekly_metrics_derived FINAL ORDER BY ticker, date")


def _parse(rows) -> dict[str, dict[int, Row]]:
    out: dict[str, dict[int, Row]] = {}
    for ticker, day, code, in_stage, in_code in rows:
        week = (date.fromisoformat(day) - FIRST).days // 7
        out.setdefault(ticker, {})[week] = (
            None if code == "NULL" else code,
            None if in_stage == "NULL" else int(in_stage),
            int(in_code) or None,
        )
    return out


def _run_local(script: str):
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script + READ + " FORMAT TSV;\n",
                         capture_output=True, text=True, timeout=300, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return _parse(line.split("\t") for line in out.stdout.strip().splitlines())


def _run_server(script: str):
    import clickhouse_connect

    connection = {"host": os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"], "username": "default", "password": "",
                  "port": int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])}
    database = "t1382_weekly_stage"
    admin = clickhouse_connect.get_client(**connection)
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(**connection, database=database)
        for statement in split_sql_statements(script):
            client.command(statement)
        rows = client.query(READ).result_rows
        client.close()
        return _parse(rows)
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


def _assert_reference(got, series=None, weeks=None):
    for ticker, closes in (SERIES if series is None else series).items():
        want = reference(closes)
        for week in range(len(closes)) if weeks is None else weeks:
            if week < len(closes):
                assert got[ticker][week] == want[week], (ticker, week, closes[max(0, week - 2): week + 1])


# --- the reference against the record -------------------------------------------------------------

def _codes(closes) -> list[str | None]:
    return [row[0] for row in reference(closes)]


def test_the_synthetic_tickers_reach_every_code_and_every_change():
    seen, changes = set(), set()
    for closes in SERIES.values():
        rows = reference(closes)
        seen |= {row[0] for row in rows}
        changes |= {(a[0], b[0]) for a, b in zip(rows, rows[1:]) if a[0] != b[0]}
    assert seen == {None, "1A", "1B", "2A", "2B", "3A", "3B", "4A", "4B"}
    assert {("2B", "2A"), ("4B", "4A"), ("1A", "2A"), ("3A", "4A")} <= changes
    # 1B and 3B have no way back within the stage.
    assert not {("1B", "1A"), ("3B", "3A")} & changes


def test_a_straight_advance_from_the_first_known_week():
    # Week k closes at 10 + k, so the average is k - 4.5 and the slope 8 / (k - 12.5): first known
    # on week 38 (30 rows for the average, 8 more for the earlier one), 8/25.5 there and the
    # steepest. It falls below half of that once k - 12.5 > 51, on week 64. Nobody saw the stage
    # begin, so its age stays unknown; the change of letter is seen, so the code's isn't.
    rows = reference([10.0 + k for k in range(1, 101)])
    assert rows[36] == (None, None, None)
    assert rows[37] == ("2A", None, None) and rows[62] == ("2A", None, None)
    assert rows[63] == ("2B", None, 1) and rows[99] == ("2B", None, 37)


def test_a_slope_of_exactly_one_percent_is_flat_and_a_close_on_the_average_is_not_above_it():
    # 30 weeks at 100, then closes that put the average at exactly 101 on the 8th week after.
    flat_edge = [100.0] * 30 + [100.0] * 7 + [130.0]
    assert _codes(flat_edge)[-1] is None
    assert _codes(flat_edge[:-1] + [130.5])[-1] == "2A"
    down_edge = [100.0] * 37 + [70.0]
    assert _codes(down_edge)[-1] is None
    assert _codes(down_edge[:-1] + [69.5])[-1] == "4A"


# --- the checks, shared by the local and server runs ------------------------------------------------

def check_every_week_matches_the_reference_in_one_chunk(run):
    _assert_reference(run(_script(ONE)))


def check_a_chunk_resumes_from_the_state_the_chunk_before_stored(run):
    # Half-year chunks cut every stage, letter and gap somewhere.
    _assert_reference(run(_script(PIECES)))


def check_the_exact_edges(run):
    # A slope of exactly 1% either way, a close exactly on a rising average, and one row either side.
    series = {
        "UPEDGE": [100.0] * 37 + [130.0, 131.0, 100.0],
        "UPOVER": [100.0] * 37 + [130.5, 100.0, 101.0],
        "DNEDGE": [100.0] * 37 + [70.0, 70.0, 100.0],
        "DNOVER": [100.0] * 37 + [69.5, 100.0, 90.0],
        "ROWS29": [10.0 + k for k in range(37)],
        "ROWS38": [10.0 + k for k in range(38)],
    }
    _assert_reference(run(_script([(0, 45)], series)), series)


def check_a_split_restatement_refolds_from_the_first_week(run):
    # A 2-for-1 split halves every close, and the populate rebuilds the ticker from its first week:
    # the stages are ratios, so nothing may change, and no price of the old basis may survive.
    halved = {t: [None if c is None else c / 2 for c in closes] for t, closes in SERIES.items()}
    restated = "".join(_insert(t, c) for t, c in halved.items())
    first = "".join(_chunk(DERIVED, _monday(a), _monday(b)) for a, b in PIECES)
    # lastupdated has whole seconds, so the restated rows must be written in a later one.
    wait = "SELECT sleep(1.1) FORMAT Null;\n"
    _assert_reference(run(_script(PIECES, before=first + wait + restated + wait)), halved)


def check_a_ticker_with_no_stored_state_is_folded_from_its_first_week(run):
    # Only the last chunk runs, over nothing stored: the same rows as a build from the first week.
    first, last = PIECES[-3][0], LAST
    got = run(_script([(first, last)]))
    assert min(got["CYCLE"]) == first
    _assert_reference(got, weeks=range(first, last + 1))


def check_a_rerun_of_one_chunk_changes_nothing(run):
    # The nightly run writes a chunk again over rows that are already stored.
    _assert_reference(run(_script(PIECES + PIECES[4:6])))


CHECKS = [
    check_every_week_matches_the_reference_in_one_chunk,
    check_a_chunk_resumes_from_the_state_the_chunk_before_stored,
    check_the_exact_edges,
    check_a_split_restatement_refolds_from_the_first_week,
    check_a_ticker_with_no_stored_state_is_folded_from_its_first_week,
    check_a_rerun_of_one_chunk_changes_nothing,
]
_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_weekly_stage_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_weekly_stage_on_the_test_clickhouse(check, global_client):
    check(_run_server)
