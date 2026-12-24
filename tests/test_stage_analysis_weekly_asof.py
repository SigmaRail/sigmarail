"""``stage_analysis`` (83) holds the weekly market stage as of each session (ADR 0138 rules 3, 6, 7).

The transform's own SELECT runs over synthetic rows: daily sessions for every weekday from Monday
2024-02-26 to Friday 2024-03-29, and ``weekly_metrics_derived`` rows written by hand with the stage,
its age, the state and the 50-week average's weekly change each case needs. One chunk, 2024-03-11 to
2024-03-29, is populated. A weekly row is keyed by its Monday and is read from its Friday on, so:

* the week of 03-04 is read from Friday 03-08 to Thursday 03-14;
* the week of 03-11 from Friday 03-15 to Thursday 03-21;
* the week of 03-18 from Friday 03-22 to Thursday 03-28;
* the week of 03-25 on Friday 03-29 only.

``regime_signals_canonical`` (100) then runs over the rows 83 wrote, for ``s_stage_self``.

The SQL runs in ``clickhouse local`` when the binary is installed; CI's integration job runs the
same checks on its managed ClickHouse.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import date, timedelta
from functools import lru_cache

import pytest

from sigmarail.sql_script import split_sql_statements
from tests.test_weekly_ema_fold import SCHEMA, _chunk, _work

STAGE = SCHEMA / "83-schema-stage_analysis.sql"
REGIME = SCHEMA / "100-schema-regime_signals_canonical.sql"
TABLES = {
    "daily_metrics": "02-schema-daily_metrics.sql",
    "daily_metrics_derived": "03-schema-daily_metrics_derived.sql",
    "weekly_metrics": "04-schema-weekly-metrics.sql",
    "weekly_metrics_derived": "05-schema-weekly-metrics-derived.sql",
    "relative_strength": "50-schema-relative_strength.sql",
    "ticker_classification_daily": "205-schema-ticker_classification_daily.sql",
}
OTHER_DDL = {
    "daily_price_sequence": "CREATE TABLE daily_price_sequence (date Date, trade_day_num UInt32) "
                            "ENGINE = ReplacingMergeTree ORDER BY date",
    "broad_market_breadth": "CREATE TABLE broad_market_breadth (universe String, date Date, "
                            "pct_above_sma50d Nullable(Float64), pct_above_sma200d Nullable(Float64), "
                            "pct_above_sma50d_sma5 Nullable(Float64), pct_above_sma200d_sma5 Nullable(Float64)) "
                            "ENGINE = ReplacingMergeTree ORDER BY (universe, date)",
}

FIRST, LAST = date(2024, 2, 26), date(2024, 3, 29)
START = date(2024, 3, 11)
SESSIONS = [FIRST + timedelta(days=n) for n in range((LAST - FIRST).days + 1)
            if (FIRST + timedelta(days=n)).weekday() < 5]
CHUNK = [d for d in SESSIONS if d >= START]
D = date.fromisoformat

#: ticker -> weekly rows: (Monday, stage code, weeks in the stage, weeks in the code as the state
#: holds them (0 is unknown), weekly change of the 50-week average). None is unknown.
WEEKS: dict[str, list[tuple[str, str | None, int | None, int, float | None]]] = {
    # The walk: 2A, then 2B on the week of 03-11, a new Stage 3 on 03-18, and 3B on 03-25.
    "WALK": [("2024-02-26", "2A", 2, 2, 0.01), ("2024-03-04", "2A", 3, 3, 0.01), ("2024-03-11", "2B", 4, 1, 0.0),
             ("2024-03-18", "3A", 1, 1, -0.01), ("2024-03-25", "3B", 2, 1, 0.01)],
    # One code each, constant over the chunk, for the score and the allocation.
    "C1A": [("2024-03-04", "1A", 5, 5, None)],
    "C1B": [("2024-03-04", "1B", 9, 4, 0.01)],
    "C2AUP": [("2024-03-04", "2A", None, 0, 0.0021)],
    "C2AEDGE": [("2024-03-04", "2A", 6, 6, 0.002)],
    "C2BDOWN": [("2024-03-04", "2B", 30, 12, -0.0021)],
    "C2BEDGE": [("2024-03-04", "2B", 30, 12, -0.002)],
    "C2NOSLOPE": [("2024-03-04", "2A", 3, 3, None)],
    "C3AUP": [("2024-03-04", "3A", 2, 2, 0.01)],
    "C3BFLAT": [("2024-03-04", "3B", 8, 3, 0.0)],
    "C3ADOWN": [("2024-03-04", "3A", 2, 2, -0.01)],
    "C3NOSLOPE": [("2024-03-04", "3B", 8, 3, None)],
    "C4A": [("2024-03-04", "4A", 1, 1, 0.01)],
    # The only week is older than the 25 days the chunk reads before its start: the seed branch.
    "SEED4B": [("2024-01-08", "4B", 7, 2, None)],
    # An old week and one that completes inside the chunk: the seed is read until that Friday.
    "SEEDTHEN": [("2024-01-08", "1A", 3, 3, None), ("2024-03-18", "1B", 13, 1, None)],
    # A week whose stage is unknown, with a known 50-week change.
    "UNKNOWN": [("2024-03-04", None, None, 0, 0.01)],
    # A week of unknown stage between two known ones.
    "HOLE": [("2024-02-26", "2A", 9, 9, 0.01), ("2024-03-04", None, None, 0, 0.01), ("2024-03-11", "2A", None, 0, 0.01)],
    # Listed on the chunk's first session: no earlier sessions to average over.
    "LATE": [("2024-03-04", "2A", 2, 2, 0.01)],
    # No weekly row at all.
    "NOWEEK": [],
}
FIRST_SESSION = {"LATE": START}
#: (ticker, session) -> volume; the 20-session average volume is 1000 on every row.
VOLUME = {("WALK", D("2024-03-12")): 2000, ("WALK", D("2024-03-13")): 1500}

COLUMNS = ("stage_code", "stage_duration", "stage_primary", "allocation_fraction", "smoothed_allocation",
           "days_in_stage", "days_in_substage", "stage_transition", "stage_quality")
READ_STAGE = ("SELECT ticker, toString(date), " + ", ".join(f"ifNull(toString({c}), 'NULL')" for c in COLUMNS)
              + " FROM stage_analysis FINAL ORDER BY ticker, date")
READ_REGIME = ("SELECT ticker, toString(date), ifNull(toString(s_stage_self_raw), 'NULL'), "
               "ifNull(toString(s_stage_self), 'NULL') FROM regime_signals_canonical FINAL ORDER BY ticker, date")


def _table(name: str, file: str) -> str:
    found = [s for s in split_sql_statements((SCHEMA / file).read_text())
             if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {name}\s*$", s)]
    assert len(found) == 1, (name, file)
    return found[0]


def _sessions(ticker: str) -> list[date]:
    return [d for d in SESSIONS if d >= FIRST_SESSION.get(ticker, FIRST)]


def _script(stage_sql=STAGE, weeks=None, sessions=None, chunks=((START, LAST),)) -> str:
    """The tables, their rows, and one INSERT of 83 then 100 for each chunk. ``weeks`` and ``sessions``
    replace the tickers' weekly rows and each ticker's sessions."""
    weeks = WEEKS if weeks is None else weeks
    sessions = _sessions if sessions is None else sessions
    sql = _work(weeks) + ";\n".join([_table(n, f) for n, f in TABLES.items()] + list(OTHER_DDL.values())) + ";\n"
    sql += stage_sql.read_text() + "\n" + REGIME.read_text() + "\n"  # each: its table, then its transform view
    daily = ",".join(f"('{t}','{d}',10,10,10,10,10,{VOLUME.get((t, d), 1000)},1000,10,10,0.1)"
                     for t in weeks for d in sessions(t))
    sql += ("INSERT INTO daily_metrics (ticker,date,open,high,low,close,closeadj,volume,avg_vol_20d,sma50d,sma200d,"
            f"atr_14) VALUES {daily};\n")

    def value(v):
        return "NULL" if v is None else repr(v)

    weekly = ",".join(f"('{t}','{monday}',{value(code)},{value(age)},({int(code[0]) if code else 0},"
                      f"{' AB'.index(code[1]) if code else 0},{age or 0},{in_code},0,0,0,0),{value(slope)})"
                      for t, rows in weeks.items() for monday, code, age, in_code, slope in rows)
    sql += ("INSERT INTO weekly_metrics_derived (ticker,date,stage_code,stage_duration,stage_transition_state,"
            f"sma50w_slope) VALUES {weekly};\n")
    return sql + "".join(_chunk(stage_sql, a, b) for a, b in chunks) + "".join(_chunk(REGIME, a, b) for a, b in chunks)


def _parse(stage_rows, regime_rows):
    def cell(text):
        return None if text == "NULL" else text

    stage = {(r[0], D(r[1])): dict(zip(COLUMNS, map(cell, r[2:]))) for r in stage_rows}
    regime = {(r[0], D(r[1])): (cell(r[2]), cell(r[3])) for r in regime_rows}
    return stage, regime


def _run_local(script: str):
    def read(query):
        out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script + query + " FORMAT TSV;\n",
                             capture_output=True, text=True, timeout=300, check=False)
        assert out.returncode == 0, out.stderr[-4000:]
        return [line.split("\t") for line in out.stdout.strip().splitlines()]

    return _parse(read(READ_STAGE), read(READ_REGIME))


def _run_server(script: str):
    import clickhouse_connect

    connection = {"host": os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"], "username": "default", "password": "",
                  "port": int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])}
    database = "t1382_stage_analysis"
    admin = clickhouse_connect.get_client(**connection)
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(**connection, database=database)
        for statement in split_sql_statements(script):
            client.command(statement)
        result = _parse(client.query(READ_STAGE).result_rows, client.query(READ_REGIME).result_rows)
        client.close()
        return result
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


@lru_cache(maxsize=None)
def _result(run):
    return run(_script())


def _column(run, ticker: str, column: str) -> list[str | None]:
    stage, _ = _result(run)
    return [stage[(ticker, d)][column] for d in CHUNK if (ticker, d) in stage]


def _number(text: str | None) -> float | None:
    return None if text is None else float(text)


# --- checks ---------------------------------------------------------------------------------------

def check_only_the_chunks_sessions_are_written(run):
    # 15 weekdays from 03-11 to 03-29 for each of the 19 tickers; the 10 sessions read before the
    # chunk for the average are not written.
    stage, regime = _result(run)
    assert len(CHUNK) == 15 and len(WEEKS) == 19
    assert sorted(stage) == sorted((t, d) for t in WEEKS for d in CHUNK)
    assert sorted(regime) == sorted(stage)


def check_monday_to_thursday_read_last_week_and_friday_reads_the_new_one(run):
    # Monday 03-11 to Thursday 03-14 read the week of 03-04; Friday 03-15 reads the week of 03-11.
    codes = ["2A"] * 4 + ["2B"] * 5 + ["3A"] * 5 + ["3B"]
    assert _column(run, "WALK", "stage_code") == codes
    assert _column(run, "WALK", "stage_primary") == [c[0] for c in codes]
    stage, _ = _result(run)
    assert stage[("WALK", D("2024-03-14"))]["stage_code"] == "2A"  # Thursday of the week that turns 2B
    assert stage[("WALK", D("2024-03-15"))]["stage_code"] == "2B"  # its Friday
    assert stage[("WALK", D("2024-03-21"))]["stage_code"] == "2B"
    assert stage[("WALK", D("2024-03-22"))]["stage_code"] == "3A"
    assert stage[("WALK", D("2024-03-28"))]["stage_code"] == "3A"
    assert stage[("WALK", D("2024-03-29"))]["stage_code"] == "3B"


def check_the_weeks_in_the_stage_and_in_the_code(run):
    # The stage's weeks run across a change of letter (3 in 2A, then 4 in 2B); the code's restart.
    assert _column(run, "WALK", "stage_duration") == ["3"] * 4 + ["4"] * 5 + ["1"] * 5 + ["2"]
    assert _column(run, "WALK", "days_in_stage") == ["3"] * 4 + ["4"] * 5 + ["1"] * 5 + ["2"]
    assert _column(run, "WALK", "days_in_substage") == ["3"] * 4 + ["1"] * 5 + ["1"] * 5 + ["1"]
    # The state holds 0 weeks in the code when nobody saw the code begin: unknown, not 0.
    assert _column(run, "C2AUP", "days_in_substage") == [None] * 15
    assert _column(run, "C2AUP", "days_in_stage") == [None] * 15
    assert _column(run, "C2AUP", "stage_duration") == [None] * 15
    assert _column(run, "C2BDOWN", "days_in_stage") == ["30"] * 15
    assert _column(run, "C2BDOWN", "days_in_substage") == ["12"] * 15
    assert _column(run, "NOWEEK", "days_in_substage") == [None] * 15


def check_the_transition(run):
    # NEW in the stage's first week (read for 5 sessions), UNKNOWN while its age is, else CONTINUING.
    assert _column(run, "WALK", "stage_transition") == ["CONTINUING"] * 9 + ["NEW"] * 5 + ["CONTINUING"]
    assert _column(run, "C4A", "stage_transition") == ["NEW"] * 15
    assert _column(run, "C2AUP", "stage_transition") == ["UNKNOWN"] * 15  # a known stage of unknown age
    assert _column(run, "UNKNOWN", "stage_transition") == ["UNKNOWN"] * 15
    assert _column(run, "NOWEEK", "stage_transition") == ["UNKNOWN"] * 15
    assert _column(run, "C1B", "stage_transition") == ["CONTINUING"] * 15


def check_the_score_of_every_code(run):
    want = {"C1A": "50", "C1B": "70", "C2AUP": "80", "C2BDOWN": "60", "C3AUP": "40", "C3BFLAT": "40",
            "C4A": "20", "SEED4B": "20", "C2NOSLOPE": "80", "C3NOSLOPE": "40", "UNKNOWN": None, "NOWEEK": None}
    assert {t: set(_column(run, t, "stage_quality")) for t in want} == {t: {score} for t, score in want.items()}
    # 2A scores 90 on a session whose volume is above 1.5 times its 20-session average of 1000:
    # 2000 on Tuesday 03-12 is, 1500 on Wednesday 03-13 is not. 2B, 3A and 3B follow.
    assert _column(run, "WALK", "stage_quality") == ["80", "90", "80", "80"] + ["60"] * 5 + ["40"] * 5 + ["40"]
    assert _column(run, "HOLE", "stage_quality") == [None] * 4 + ["80"] * 11


def check_the_allocation(run):
    want = {
        "C1A": 0.0, "C1B": 0.0, "C4A": 0.0, "SEED4B": 0.0,       # Stages 1 and 4, whatever the change
        "C2AUP": 1.0, "C2AEDGE": 0.7, "C2BEDGE": 0.7, "C2BDOWN": 0.3,  # Stage 2: above +0.2%, inside, below -0.2%
        "C3AUP": 0.2, "C3BFLAT": 0.1, "C3ADOWN": 0.0,             # Stage 3
        "C2NOSLOPE": None, "C3NOSLOPE": None,                     # Stage 2 or 3 with an unknown change
        "UNKNOWN": None, "NOWEEK": None,                          # an unknown stage
    }
    got = {t: [_number(v) for v in _column(run, t, "allocation_fraction")] for t in want}
    assert got == {t: [share] * 15 for t, share in want.items()}
    # 2A rising 1.0, 2B flat 0.7, 3A falling 0.0, 3B rising 0.2.
    assert [_number(v) for v in _column(run, "WALK", "allocation_fraction")] == [1.0] * 4 + [0.7] * 5 + [0.0] * 5 + [0.2]


def check_the_five_session_average(run):
    # WALK reads 1.0 from Friday 03-01, so Monday 03-11 averages five sessions of 1.0 that start
    # before the chunk. Then 0.7 enters one session at a time from Friday 03-15, and 0.0 from 03-22.
    got = [_number(v) for v in _column(run, "WALK", "smoothed_allocation")]
    want = [1.0, 1.0, 1.0, 1.0, 0.94, 0.88, 0.82, 0.76, 0.7, 0.56, 0.42, 0.28, 0.14, 0.0, 0.04]
    assert got == pytest.approx(want, abs=1e-6)
    # LATE's first session is the chunk's first: unknown until its fifth, Friday 03-15.
    assert [_number(v) for v in _column(run, "LATE", "allocation_fraction")] == [1.0] * 15
    assert [_number(v) for v in _column(run, "LATE", "smoothed_allocation")] == [None] * 4 + [1.0] * 11
    # HOLE's stage is unknown from Friday 03-08 to Thursday 03-14: the average is unknown until five
    # known sessions in a row end on Thursday 03-21.
    assert [_number(v) for v in _column(run, "HOLE", "allocation_fraction")] == [None] * 4 + [1.0] * 11
    assert [_number(v) for v in _column(run, "HOLE", "smoothed_allocation")] == [None] * 8 + [1.0] * 7
    assert _column(run, "C2NOSLOPE", "smoothed_allocation") == [None] * 15
    assert _column(run, "NOWEEK", "smoothed_allocation") == [None] * 15
    # C1A's one week is read from Friday 03-08, its fifth session is Thursday 03-14.
    assert [_number(v) for v in _column(run, "C1A", "smoothed_allocation")] == [None] * 3 + [0.0] * 12


def check_a_week_older_than_the_chunks_window_is_still_read(run):
    # SEED4B's only week, 01-08, is 63 days before the chunk's start; the chunk reads 25.
    stage, _ = _result(run)
    row = dict(stage[("SEED4B", START)])
    assert row == {"stage_code": "4B", "stage_duration": "7", "stage_primary": "4", "allocation_fraction": "0",
                   "smoothed_allocation": "0", "days_in_stage": "7", "days_in_substage": "2",
                   "stage_transition": "CONTINUING", "stage_quality": "20"}
    assert _column(run, "SEED4B", "stage_code") == ["4B"] * 15
    # SEEDTHEN reads its old week until the week of 03-18 completes on Friday 03-22.
    assert _column(run, "SEEDTHEN", "stage_code") == ["1A"] * 9 + ["1B"] * 6
    assert _column(run, "SEEDTHEN", "stage_duration") == ["3"] * 9 + ["13"] * 6
    assert _column(run, "SEEDTHEN", "stage_quality") == ["50"] * 9 + ["70"] * 6


def check_an_unknown_stage_is_unknown_in_every_column(run):
    stage, _ = _result(run)
    unknown = {"stage_code": None, "stage_duration": None, "stage_primary": None, "allocation_fraction": None,
               "smoothed_allocation": None, "days_in_stage": None, "days_in_substage": None,
               "stage_transition": "UNKNOWN", "stage_quality": None}
    for ticker in ("UNKNOWN", "NOWEEK"):
        for day in CHUNK:
            assert stage[(ticker, day)] == unknown, (ticker, day)


def check_the_regime_signal_keeps_an_unknown_allocation_unknown(run):
    # s_stage_self passes the 5-session average through. greatest and least skip a NULL, so an
    # unknown average once read 1.0, a full position.
    stage, regime = _result(run)
    for key, row in stage.items():
        raw, signal = regime[key]
        if row["smoothed_allocation"] is None:
            assert (raw, signal) == (None, None), key
        else:  # stage_analysis stores the average as a 32-bit float
            assert _number(raw) == pytest.approx(_number(row["smoothed_allocation"]), abs=1e-6), key
            assert _number(signal) == pytest.approx(_number(raw), abs=1e-6), key
    assert regime[("NOWEEK", START)] == (None, None)
    assert regime[("LATE", D("2024-03-14"))] == (None, None) and regime[("LATE", D("2024-03-15"))] == ("1", "1")
    assert _number(regime[("WALK", D("2024-03-15"))][1]) == pytest.approx(0.94, abs=1e-6)
    assert regime[("C1A", D("2024-03-13"))] == (None, None) and regime[("C1A", D("2024-03-14"))] == ("0", "0")


#: Two tickers in Stage 2A, rising, since the week of 2024-01-01 (allocation 1.0 from Friday 01-05).
#: HALT trades every weekday to Wednesday 02-21, stops, and trades again from Monday 03-11.
#: MONDAYS trades on Mondays only.
GAP_WEEKS = {t: [("2024-01-01", "2A", 3, 3, 0.01)] for t in ("HALT", "MONDAYS")}
GAP_FIRST, GAP_LAST = date(2024, 1, 15), date(2024, 3, 22)
GAP_DAYS = [GAP_FIRST + timedelta(days=n) for n in range((GAP_LAST - GAP_FIRST).days + 1)]
GAP_SESSIONS = {
    "HALT": [d for d in GAP_DAYS if d.weekday() < 5 and not D("2024-02-21") < d < D("2024-03-11")],
    "MONDAYS": [d for d in GAP_DAYS if d.weekday() == 0],
}


@lru_cache(maxsize=None)
def _gap_result(run, chunks):
    return run(_script(weeks=GAP_WEEKS, sessions=GAP_SESSIONS.__getitem__, chunks=chunks))


def check_the_average_does_not_depend_on_where_the_chunk_starts(run):
    # One chunk over everything, against chunks that start inside HALT's gap (03-01), on its first
    # session back (03-11), and between two of MONDAYS' sessions.
    whole, whole_regime = _gap_result(run, ((GAP_FIRST, GAP_LAST),))
    pieces, pieces_regime = _gap_result(run, ((GAP_FIRST, D("2024-02-29")), (D("2024-03-01"), D("2024-03-10")),
                                              (D("2024-03-11"), D("2024-03-13")), (D("2024-03-14"), GAP_LAST)))
    assert sorted(whole) == sorted((t, d) for t, days in GAP_SESSIONS.items() for d in days)
    assert pieces == whole and pieces_regime == whole_regime
    # A chunk that starts on the first session back, alone: the same rows for its dates.
    late, late_regime = _gap_result(run, ((D("2024-03-11"), GAP_LAST),))
    assert late == {k: v for k, v in whole.items() if k[1] >= D("2024-03-11")}
    assert late_regime == {k: v for k, v in whole_regime.items() if k[1] >= D("2024-03-11")}

    def average(ticker):
        return [_number(whole[(ticker, d)]["smoothed_allocation"]) for d in GAP_SESSIONS[ticker]]

    # HALT: 28 sessions from 01-15 to 02-21. The first four have fewer than five behind them; the
    # next 24 have five within 7 days. Back on Monday 03-11, the five sessions ending 03-11 to
    # 03-14 start on 02-16 to 02-21, 19 days or more earlier: unknown. Friday 03-15 is the fifth
    # session back, and the five span 4 days.
    assert len(GAP_SESSIONS["HALT"]) == 38
    assert average("HALT") == [None] * 4 + [1.0] * 24 + [None] * 4 + [1.0] * 6
    assert [whole[("HALT", d)]["allocation_fraction"] for d in GAP_SESSIONS["HALT"]] == ["1"] * 38
    # MONDAYS: five sessions always span 28 days.
    assert len(GAP_SESSIONS["MONDAYS"]) == 10
    assert average("MONDAYS") == [None] * 10
    assert [whole_regime[("MONDAYS", d)] for d in GAP_SESSIONS["MONDAYS"]] == [(None, None)] * 10


CHECKS = [
    check_only_the_chunks_sessions_are_written,
    check_monday_to_thursday_read_last_week_and_friday_reads_the_new_one,
    check_the_weeks_in_the_stage_and_in_the_code,
    check_the_transition,
    check_the_score_of_every_code,
    check_the_allocation,
    check_the_five_session_average,
    check_a_week_older_than_the_chunks_window_is_still_read,
    check_an_unknown_stage_is_unknown_in_every_column,
    check_the_regime_signal_keeps_an_unknown_allocation_unknown,
    check_the_average_does_not_depend_on_where_the_chunk_starts,
]
_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_stage_analysis_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_stage_analysis_on_the_test_clickhouse(check, global_client):
    check(_run_server)
