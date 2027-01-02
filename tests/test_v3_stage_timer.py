"""A backtest's log says where its Python time went, stage by stage (#1669)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sigmarail_lab.v3.stage_timer import LOG_PREFIX, StageTimer, timed
from tests.test_v3_lean_harness_sessions import harness  # noqa: F401


def _timer(ticks, walls=()):
    return StageTimer(clock=iter(ticks).__next__, wall=iter(walls).__next__)


def _read(line):
    assert line.startswith(LOG_PREFIX)
    return json.loads(line[len(LOG_PREFIX):])


def test_a_stage_inside_another_is_counted_once():
    timer = _timer([10.0, 11.0, 15.0, 15.5, 100.0, 102.0])
    with timer.stage("decide_step"):  # 10.0 to 15.5, less the 4.0 inside it
        with timer.stage("ingest"):
            pass
    with timer.stage("ingest"):  # the 84.5 seconds before it are LEAN's
        pass
    assert _read(timer.line()) == {"seconds": {"decide_step": 1.5, "ingest": 6.0},
                                   "calls": {"decide_step": 1, "ingest": 2}, "marks": {}}


def test_a_stage_that_raises_is_closed():
    timer = _timer([0.0, 2.0, 5.0, 6.0])

    class Harness:
        _timer = timer

        @timed("decide_step")
        def fail(self):
            raise ValueError("no bar")

        @timed("record")
        def record(self, value, *, more):
            return value + more

    with pytest.raises(ValueError, match="no bar"):
        Harness().fail()
    assert Harness().record(1, more=2) == 3
    assert _read(timer.line())["seconds"] == {"decide_step": 2.0, "record": 1.0}


def test_marks_keep_the_first_or_the_latest_time():
    timer = _timer([], [1.0, 2.0, 3.0])
    timer.mark("first_data", first=True)
    timer.mark("last_data")
    timer.mark("first_data", first=True)
    timer.mark("last_data")
    assert _read(timer.line())["marks"] == {"first_data": 1.0, "last_data": 3.0}


def test_the_run_ends_with_its_timing_in_the_log(harness, monkeypatch):  # noqa: F811
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.logged = []
    algorithm.Log = algorithm.logged.append
    monkeypatch.setattr(harness.SigmaRailV3Algorithm, "_write_sessions_artifact", lambda self: None)
    algorithm._timer = _timer([0.0, 3.0], [50.0, 50.0, 60.0])
    algorithm._ingested_slice_time = "t"  # taken at the close already, so there is nothing to record

    algorithm.OnData(SimpleNamespace(Time="t"))
    algorithm.OnEndOfAlgorithm()

    assert [_read(line) for line in algorithm.logged] == [
        {"seconds": {"ingest": 3.0}, "calls": {"ingest": 1},
         "marks": {"first_data": 50.0, "last_data": 50.0, "end": 60.0}}]


def test_a_live_deployment_logs_no_timing(harness, monkeypatch):  # noqa: F811
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.logged = []
    algorithm.Log = algorithm.logged.append
    monkeypatch.setattr(harness.SigmaRailV3Algorithm, "_write_sessions_artifact", lambda self: None)
    algorithm._ingested_slice_time = "t"
    algorithm.OnData(SimpleNamespace(Time="t"))
    algorithm.OnEndOfAlgorithm()
    assert algorithm.logged == []
