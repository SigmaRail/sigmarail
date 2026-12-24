"""``weekly_metrics_derived`` (05) builds a ticker at a time when the populate splits it (#1313).

The view reads its tickers from ``lineage_work`` (ADR 0127 rule 3), as its sources
``weekly_metrics`` (04) and ``ema_weekly`` (213) do, so a rebuild that runs out of memory can
split a piece into hash parts of its tickers (``_execute_transform_in_hash_parts``), and a normal
populate can run it in ticker chunks. Every read is scoped: the weekly bars, the EMAs, the MACD
signal's whole-history fold and the view's own stored stage state.

The world is ``test_weekly_ema_fold``'s: four tickers, three years of weekly bars, and
weekly_metrics_derived in six-month chunks, oldest first. Split the way the populate splits a
chunk that runs out of memory (``parts = 2``: ``cityHash64(ticker) % 2`` puts FND and LIN in
part 0, AAA and SHR in part 1), each part writes only its own tickers, and the two parts together
store the same rows as the unsplit build, column for column: the MACD signal folds each ticker's
whole history, and the stage state each half seeds from the half before carries across pieces.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import date

import pytest

from sigmarail.populate import DataPopulator
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform
from tests.test_weekly_ema_fold import DERIVED, EMA, FULL, HALVES, WEEKLY, WORK, _chunk, _weekly, _world

#: The populate's hash split of chunk 1 (``_execute_transform_in_hash_parts``): parts p of 2.
PART = {0: {**WORK, "work_parts": 2, "work_part": 0}, 1: {**WORK, "work_parts": 2, "work_part": 1}}
TICKERS_IN_PART = {0: {"FND", "LIN"}, 1: {"AAA", "SHR"}}

#: Every stored column but the write's own stamps.
COLUMNS = [c for c in parse_transform(DERIVED.read_text()).columns if c != "lastupdated"]
READ = ("SELECT " + ", ".join(f"ifNull(toString({c}), 'NULL')" for c in COLUMNS)
        + " FROM weekly_metrics_derived FINAL ORDER BY ticker, date")


def _derived(start: date, end: date, work: dict) -> str:
    params = {"chunk_start_date": str(start), "chunk_end_date": str(end), **work}
    return chunk_insert_sql(parse_transform(DERIVED.read_text()), params, build_id=1) + ";\n"


def _sources() -> str:
    """The world, with weekly_metrics and ema_weekly built for every ticker (chunk 1, one part)."""
    return (_world() + "".join(_chunk(WEEKLY, s, e) for s, e in FULL)
            + "".join(_chunk(EMA, s, e) for s, e in FULL))


def _unsplit() -> str:
    return _sources() + "".join(_derived(s, e, WORK) for s, e in HALVES)


def _split(parts=(0, 1)) -> str:
    # As the populate runs a split chunk: each six-month chunk, part 0 then part 1.
    return _sources() + "".join(_derived(s, e, PART[p]) for s, e in HALVES for p in parts)


Rows = dict[tuple[str, str], dict[str, str]]


def _rows(raw) -> Rows:
    out: Rows = {}
    for values in raw:
        row = dict(zip(COLUMNS, values))
        out[(row["ticker"], row["date"])] = row
    return out


def _run_local(script: str) -> Rows:
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script + READ + " FORMAT TSV;\n",
                         capture_output=True, text=True, timeout=300, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return _rows(line.split("\t") for line in out.stdout.strip().splitlines())


def _run_server(script: str) -> Rows:
    import clickhouse_connect

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t1313_weekly_scope"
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
        return _rows(rows)
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


def _same(a: str, b: str) -> bool:
    """Equal stored values; floats to 1e-9, as a sum's last bit may differ by evaluation order."""
    if a == b:
        return True
    try:
        x, y = float(a), float(b)
    except ValueError:
        return False
    return abs(x - y) <= 1e-9 * max(1.0, abs(x), abs(y))


# --- the checks, shared by the local and server runs --------------------------------------------

def check_each_part_writes_only_its_tickers(run):
    # Part 0 alone, every half: FND and LIN only, every one of their weeks, and the same values
    # as the unsplit build (a part reads nothing of the other part's tickers).
    whole = run(_unsplit())
    part0 = run(_split(parts=(0,)))
    assert {t for t, _ in part0} == TICKERS_IN_PART[0]
    assert set(part0) == {key for key in whole if key[0] in TICKERS_IN_PART[0]}
    for key, row in part0.items():
        for column in COLUMNS:
            assert _same(row[column], whole[key][column]), (key, column, row[column], whole[key][column])


def check_the_split_build_equals_the_unsplit_build(run):
    whole = run(_unsplit())
    split = run(_split())
    assert {t for t, _ in whole} == {"AAA", "FND", "LIN", "SHR"}
    assert set(split) == set(whole)
    for key, row in whole.items():
        for column in COLUMNS:
            assert _same(split[key][column], row[column]), (key, column, split[key][column], row[column])

    # LIN closes week w at 10 + w (test_weekly_ema_fold): macd_line = 7 from week 26 and
    # macd_signal = 7 from week 34, its 9th MACD value, NULL before; the split build folds the
    # signal over LIN's whole history although each half reads only its own part's tickers.
    weeks, _ = _weekly("LIN")
    for k, week in enumerate(weeks, start=1):
        signal = split[("LIN", week)]["macd_signal"]
        assert (signal == "NULL") if k < 34 else (float(signal) == pytest.approx(7.0, abs=1e-9)), (k, signal)

    # The stage state carries across pieces (ADR 0138 rule 5). LIN's straight line has no 30-week
    # average with a slope before its 38th week, where it is 2A; the slope falls under half its
    # steepest on week 64, where it turns 2B (test_weekly_stage_fold works these weeks by hand, and
    # its plain reference is run here on LIN's own closes). Nobody saw the advance begin, so the
    # weeks in the stage stay unknown to the last week. The change of letter was seen, so the state
    # counts the weeks in 2B from 1 on week 64. Halves start on weeks 27, 53, 79, 105 and 131: week
    # 53 is 2A although its half holds no 30 earlier weeks, and weeks 79, 105 and 131 store 16, 42
    # and 68 weeks in 2B on a half's first week, so each half seeded the count from the state the
    # half before stored for LIN, read within LIN's part.
    from tests.test_weekly_stage_fold import reference as stage_reference

    _, closes = _weekly("LIN")
    want = stage_reference(closes)
    assert want[36] == (None, None, None) and want[37] == ("2A", None, None)
    assert want[62] == ("2A", None, None) and want[63] == ("2B", None, 1)

    def in_code(row) -> int:
        return int(row["stage_transition_state"].strip("()").split(",")[3])

    for k, week in enumerate(weeks, start=1):
        row = split[("LIN", week)]
        code = "NULL" if k < 38 else "2A" if k < 64 else "2B"
        assert (row["stage_code"], row["stage_duration"]) == (code, "NULL"), (k, row["stage_code"])
        assert in_code(row) == (k - 63 if k >= 64 else 0), (k, row["stage_transition_state"])
        assert (row["stage_code"], in_code(row) or None) == (want[k - 1][0] or "NULL", want[k - 1][2]), k
    firsts = [weeks.index(min(w for w in weeks if w >= str(start))) + 1 for start, _ in HALVES[1:]]
    assert firsts == [27, 53, 79, 105, 131]
    assert [in_code(split[("LIN", weeks[k - 1])]) for k in firsts] == [0, 0, 16, 42, 68]


CHECKS = [check_each_part_writes_only_its_tickers, check_the_split_build_equals_the_unsplit_build]


def test_every_read_is_limited_to_the_tickers_in_scope():
    # weekly_metrics (twice: the bars and the stage inputs), ema_weekly (twice: the window and
    # the signal's whole-history fold) and the view's own stored stage state.
    spec = parse_transform(DERIVED.read_text())
    assert spec.config["grain"] == "ticker"
    assert "work_chunk" in spec.param_names
    # The populate splits it by ticker part when it runs out of memory (the check reads no state).
    assert DataPopulator._ticker_separable(object.__new__(DataPopulator), spec) is True
    scope = ("ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, "
             "target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, "
             "parts = {work_parts:UInt32}, part = {work_part:UInt32}))")
    body = re.sub(r"--[^\n]*", "", spec.body)
    reads = re.findall(r"\bFROM\s+(weekly_metrics_derived|weekly_metrics|ema_weekly)\b", body)
    assert sorted(reads) == ["ema_weekly", "ema_weekly", "weekly_metrics", "weekly_metrics",
                             "weekly_metrics_derived"]
    assert body.count(scope) == 5


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_ticker_scope_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_ticker_scope_on_the_test_clickhouse(check, global_client):
    check(_run_server)
