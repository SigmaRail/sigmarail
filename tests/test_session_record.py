"""A run's session record is decoded once, then read a few sessions at a time (#1594)."""

from __future__ import annotations

import copy
import errno
import fcntl
import hashlib
import json
import multiprocessing
import os
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features import report_cache, session_record
from sigmarail.features.backtest_report import get_backtest_accounting, get_backtest_report
from sigmarail.features.run_facts import SLOT_VIEWS, get_run_facts
from sigmarail.features.session_record import read_session_record
from sigmarail_lab.v3.session_record_file import RecordFile
from tests.test_backtest_report_v3 import DIVIDEND_SESSIONS, RUN_ID as REPORT_RUN
from tests.test_report_cache import _CountingClient
from tests.test_run_facts import DAYS, RECORD
from tests.test_run_facts_trade import D1, STRATEGY, _record as trade_record

RUN = "00000000-0000-0000-0000-000000001594"


class _Rows:
    def __init__(self, names, rows):
        self.column_names, self.result_rows = names, rows


class _Client:
    """Runs' stored records."""

    def __init__(self, record=RECORD, runs=(RUN,)):
        self.stored = {run: encode(json.dumps(record), inline_bytes=1000) for run in runs}

    def query(self, sql, parameters=None):
        stored = self.stored.get(parameters["run_id"])
        if "cityHash64(artifact_json)" in sql:
            return _Rows(["type", "hash"], [("v3_sessions", str(hash_of(stored)))] if stored else [])
        if "FROM strategy_runs" in sql:
            return _Rows(["run_id"], [(parameters["run_id"],)] if stored else [])
        assert "artifact_type = 'v3_sessions'" in sql
        return _Rows(["artifact_json"], [(stored,)] if stored else [])


def hash_of(text):
    return hashlib.sha256(text.encode()).hexdigest()  # the same in every process, unlike hash()


class _Decodes:
    """Counts whole-record decodes, and how many ran at the same time."""

    def __init__(self, pause=0.0, log=None):
        self.count, self.most_at_once, self.pause, self.log = 0, 0, pause, log
        self._now, self._lock, self._decode = 0, threading.Lock(), session_record.decode_artifact

    def __call__(self, stored):
        with self._lock:
            self.count += 1
            self._now += 1
            self.most_at_once = max(self.most_at_once, self._now)
        if self.log:
            with open(self.log, "a") as file:
                file.write("decode\n")
        try:
            time.sleep(self.pause)
            return self._decode(stored)
        finally:
            with self._lock:
                self._now -= 1


@pytest.fixture
def decodes(monkeypatch):
    counted = _Decodes()
    monkeypatch.setattr(session_record, "decode_artifact", counted)
    return counted


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    directory = tmp_path / "reports"
    monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(directory))
    return directory


def _copies(directory):
    return sorted(directory.glob("*.record"))


def _views(client):
    """Every view, over ranges, tickers and pages."""
    answers = [get_run_facts(client, RUN, "overview"), get_run_facts(client, RUN, "overview", cursor=DAYS[260]),
               get_run_facts(client, RUN, "series"), get_run_facts(client, RUN, "alpha", from_session="2031-01-01")]
    for view in SLOT_VIEWS:
        answers.append(get_run_facts(client, RUN, view, from_session=DAYS[1], to_session=DAYS[4]))
        answers.append(get_run_facts(client, RUN, view, from_session=DAYS[3], to_session=DAYS[3], tickers=["bbb"]))
    return answers


def _odd_record():
    """A record with what the split could lose: order, repeats, and items without a session."""
    record = copy.deepcopy(RECORD)
    record["failure"] = {"message": "stopped"}
    record["slot_records"][7:9] = reversed(record["slot_records"][7:9])
    record["slot_records"].append(copy.deepcopy(record["slot_records"][3]) | {"data_through": "repeated"})
    record["decisions"][5] = {"data_through": "no session"}
    record["decisions"].insert(2, "not an object")
    record["orders"][4]["submitted_for"] = None
    record["orders"].insert(0, record["orders"].pop())
    return record


def test_every_view_of_a_run_together_decodes_its_record_once(cache_dir, decodes):
    client = _Client()

    _views(client)

    assert decodes.count == 1
    assert len(_copies(cache_dir)) == 1


@pytest.mark.parametrize("record", [RECORD, _odd_record()], ids=["plain", "odd"])
def test_every_view_answers_the_same_from_the_copy_as_from_the_record(tmp_path, monkeypatch, record, decodes):
    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    decoded = _views(_Client(record))
    monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(tmp_path / "reports"))
    client, decodes.count = _Client(record), 0

    building = _views(client)
    kept = _views(client)

    assert decodes.count == 1
    assert json.dumps(building) == json.dumps(kept) == json.dumps(decoded)  # key order too


def test_the_whole_record_comes_back_from_the_copy_exactly(cache_dir, decodes):
    record, client = _odd_record(), _Client(_odd_record())

    for _ in range(2):
        assert json.dumps(read_session_record(client, RUN, lambda kept: kept.whole())) == json.dumps(record)
    assert decodes.count == 1


def test_a_trade_explains_the_same_from_the_copy(tmp_path, monkeypatch, decodes):
    def explain(client):
        return get_run_facts(client, RUN, "trade", tickers=["AAA"], entry_session=D1, strategy=STRATEGY)

    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    decoded = explain(_Client(trade_record()))
    monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(tmp_path / "reports"))
    client, decodes.count = _Client(trade_record()), 0

    assert explain(client) == explain(client) == decoded
    assert decodes.count == 1
    assert decoded["trade"] is not None


def test_a_later_call_reads_only_its_own_sessions(cache_dir, monkeypatch):
    client = _Client()
    get_run_facts(client, RUN, "overview")
    loaded, load = [], RecordFile._load

    def counted(file, *place):
        found = [(name, run[0]) for name, runs in file._lists.items() for run in runs
                 if list(place) in (run[2:4], run[4:])]
        loaded.extend(found or ["head"])
        return load(file, *place)

    monkeypatch.setattr(RecordFile, "_load", counted)

    get_run_facts(client, RUN, "alpha", from_session=DAYS[10], to_session=DAYS[11])

    # A slot record is two parts: its traces, and the rest of it.
    assert loaded.pop(0) == "head"
    assert sorted(loaded) == sorted((name, day) for day in (DAYS[10], DAYS[11]) for name in (
        "decisions", "orders", "sessions", "slot_records", "slot_records"))


def test_the_report_and_its_accounting_share_the_copy(cache_dir, decodes):
    client = _CountingClient({"v3_sessions": json.dumps(DIVIDEND_SESSIONS)})

    get_run_facts(client, REPORT_RUN, "overview")
    report = get_backtest_report(client, REPORT_RUN)
    accounting = get_backtest_accounting(client, REPORT_RUN)

    assert decodes.count == 1
    assert report["accounting_evidence"]["cash_bridge"]["dividends"] == "50.0"
    assert accounting["accounting_evidence"]["cash_bridge"]["dividends"] == "50.0"


def test_calls_that_arrive_together_share_one_decode(cache_dir, decodes):
    client, start, decodes.pause = _Client(), threading.Barrier(5), 0.3

    def read(view):
        start.wait()
        return get_run_facts(client, RUN, view, from_session=DAYS[1], to_session=DAYS[1])["rows"][0]["session"]

    with ThreadPoolExecutor(5) as pool:
        assert list(pool.map(read, SLOT_VIEWS)) == [DAYS[1]] * 5
    assert decodes.count == 1


def _read_in_a_process(directory, log, start):
    os.environ["SIGMARAIL_REPORT_CACHE_DIR"] = directory
    session_record.decode_artifact = _Decodes(pause=0.5, log=log)
    start.wait()
    assert get_run_facts(_Client(), RUN, "alpha")["sessions_total"] == 300


def test_worker_processes_share_one_decode(cache_dir, tmp_path):
    spawn, log = multiprocessing.get_context("spawn"), tmp_path / "decodes"
    start = spawn.Barrier(3)
    workers = [spawn.Process(target=_read_in_a_process, args=(str(cache_dir), str(log), start)) for _ in range(3)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)

    assert [worker.exitcode for worker in workers] == [0, 0, 0]
    assert log.read_text() == "decode\n"


def test_different_runs_are_decoded_one_at_a_time(cache_dir, decodes):
    runs = [f"run-{i}" for i in range(4)]
    client, decodes.pause = _Client(runs=runs), 0.1

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda run: get_run_facts(client, run, "alpha"), runs))

    assert (decodes.count, decodes.most_at_once) == (4, 1)


@contextmanager
def _held(directory, *names):
    """Locks some other worker holds and doesn't let go."""
    directory.mkdir(mode=0o700, exist_ok=True)
    with ExitStack() as stack:
        for name in names:
            fcntl.flock(stack.enter_context((directory / name).open("w")), fcntl.LOCK_EX)
        yield


#: Every lock a decode has been taken under, so a test's holder is in the way of any of them.
LOCKS = ("building.lock", "decoding.lock")


@pytest.fixture
def short_wait(monkeypatch):
    """A call waits 0.2 s for a turn before it may take the late one."""
    monkeypatch.setattr(session_record, "TURN_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(report_cache, "BUILD_TURN_SECONDS", 0.2, raising=False)


def test_six_callers_past_the_wait_decode_one_at_a_time_and_once(cache_dir, decodes, short_wait):
    client, decodes.pause = _Client(), 0.1
    with _held(cache_dir, *LOCKS), ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda _: get_run_facts(client, RUN, "alpha")["sessions_total"], range(6)))

    assert answers == [300] * 6
    assert (decodes.count, decodes.most_at_once) == (1, 1)


def test_six_runs_past_the_wait_are_decoded_one_at_a_time(cache_dir, decodes, short_wait):
    runs = [f"run-{i}" for i in range(6)]
    client, decodes.pause = _Client(runs=runs), 0.02
    with _held(cache_dir, *LOCKS), ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda run: get_run_facts(client, run, "alpha")["sessions_total"], runs))

    assert answers == [300] * 6
    assert (decodes.count, decodes.most_at_once) == (6, 1)


def test_no_call_waits_for_ever_or_decodes_a_third_record(cache_dir, decodes, short_wait, monkeypatch):
    monkeypatch.setattr(session_record, "LATE_TURN_SECONDS", 0.2, raising=False)
    with _held(cache_dir, *LOCKS, "decoding-late.lock"):
        assert get_run_facts(_Client(), RUN, "alpha")["code"] == "query_failed"
    assert decodes.count == 0

    assert get_run_facts(_Client(), RUN, "alpha")["sessions_total"] == 300


def test_a_run_without_a_record_never_waits_for_a_turn(cache_dir, decodes):
    with _held(cache_dir, *LOCKS, "decoding-late.lock"), ThreadPoolExecutor(3) as pool:
        started = time.monotonic()
        waiting = [pool.submit(get_run_facts, _Client(runs=()), RUN, view) for view in ("overview", "alpha", "risk")]

        assert [call.result(5)["code"] for call in waiting] == ["not_found"] * 3
        assert time.monotonic() - started < 5
    assert decodes.count == 0


def test_a_report_being_built_does_not_hold_up_another_runs_first_view(cache_dir, decodes):
    building, finish = threading.Event(), threading.Event()

    def build(client, run_id):
        building.set()
        finish.wait(30)
        return {"run": run_id}

    with ThreadPoolExecutor(2) as pool:
        report = pool.submit(report_cache.cached, "backtest_report", _Client(runs=("other",)), "other", build, bool)
        assert building.wait(5)
        try:
            view = pool.submit(get_run_facts, _Client(), RUN, "alpha")
            assert view.result(5)["sessions_total"] == 300
        finally:
            finish.set()
        assert report.result(5) == {"run": "other"}


def test_a_call_reading_its_answer_does_not_hold_up_another(cache_dir):
    reading, finish = threading.Event(), threading.Event()
    client = _Client(runs=("slow", RUN))

    def slowly(record):
        reading.set()
        finish.wait(30)
        return record.count("sessions")

    with ThreadPoolExecutor(2) as pool:
        slow = pool.submit(read_session_record, client, "slow", slowly)
        assert reading.wait(5)
        try:
            assert pool.submit(get_run_facts, client, RUN, "alpha").result(5)["sessions_total"] == 300
        finally:
            finish.set()
        assert slow.result(5) == 300


def test_a_full_disk_frees_old_copies_and_the_write_is_tried_again(cache_dir, decodes, monkeypatch):
    client = _Client(runs=("a", "b", "c"))
    for age, run in ((300, "a"), (200, "b")):
        before = set(_copies(cache_dir))
        get_run_facts(client, run, "alpha")
        (path,) = set(_copies(cache_dir)) - before
        os.utime(path, (time.time() - age,) * 2)
    write = session_record._write

    def full(file, *rest):  # room for one more copy only once an old one has gone
        if len([p for p in _copies(cache_dir) if not p.name.startswith(".tmp-")]) == 2:
            file.write(b"part of a copy")
            raise OSError(errno.ENOSPC, "No space left on device")
        write(file, *rest)

    monkeypatch.setattr(session_record, "_write", full)

    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(lambda _: get_run_facts(client, "c", "alpha")["sessions_total"], range(3)))

    assert answers == [300] * 3
    assert decodes.count == 3  # a, b, then c once for its three callers
    assert list(cache_dir.glob(".tmp-*")) == []


def test_a_disk_that_stays_full_still_answers_from_the_decoded_record(cache_dir, decodes, monkeypatch):
    def full(*_):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(session_record, "_write", full)
    client = _Client()
    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(lambda _: get_run_facts(client, RUN, "alpha")["sessions_total"], range(3)))

    assert answers == [300] * 3
    assert decodes.most_at_once == 1
    assert _copies(cache_dir) == []


def test_a_copy_on_a_read_only_mount_is_still_used(cache_dir, decodes, monkeypatch):
    client = _Client()
    get_run_facts(client, RUN, "alpha")

    def read_only(*_, **__):
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(session_record.os, "utime", read_only)
    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(lambda _: get_run_facts(client, RUN, "alpha")["sessions_total"], range(3)))

    assert answers == [300] * 3
    assert decodes.count == 1


def _killed_while_writing(directory):
    os.environ["SIGMARAIL_REPORT_CACHE_DIR"] = directory

    def write(file, *_):
        file.write(b"half a copy")
        file.flush()
        os.kill(os.getpid(), signal.SIGKILL)

    session_record._write = write
    get_run_facts(_Client(), RUN, "alpha")


def test_a_worker_killed_while_writing_leaves_nothing_that_stays(cache_dir, decodes):
    worker = multiprocessing.get_context("spawn").Process(target=_killed_while_writing, args=(str(cache_dir),))
    worker.start()
    worker.join(60)
    assert worker.exitcode == -signal.SIGKILL
    (left,) = _copies(cache_dir)
    assert left.read_bytes() == b"half a copy"
    os.utime(left, (time.time() - 3600,) * 2)

    started = time.monotonic()
    assert get_run_facts(_Client(), RUN, "alpha")["sessions_total"] == 300

    assert time.monotonic() - started < 30  # its turn ended with it
    assert decodes.count == 1
    (kept,) = _copies(cache_dir)
    assert kept.name.startswith("v3_record-")


def test_a_replaced_run_is_read_again_and_a_removed_one_is_gone(cache_dir, decodes):
    client = _Client()
    assert get_run_facts(client, RUN, "alpha")["sessions_total"] == 300
    shorter = {k: v[:40] if k in ("decisions", "slot_records", "sessions") else v for k, v in RECORD.items()}
    client.stored[RUN] = encode(json.dumps(shorter), inline_bytes=1000)

    assert get_run_facts(client, RUN, "alpha")["sessions_total"] == 40
    assert decodes.count == 2
    assert len(_copies(cache_dir)) == 1  # the old copy was replaced

    del client.stored[RUN]
    assert get_run_facts(client, RUN, "alpha")["code"] == "not_found"


@pytest.mark.parametrize("damage", [lambda data: data[: len(data) // 2], lambda data: b"\0" * 5000 + data[5000:],
                                    lambda data: b""], ids=["cut short", "parts overwritten", "empty"])
def test_a_damaged_copy_is_built_again(cache_dir, damage, decodes):
    client = _Client()
    answer = get_run_facts(client, RUN, "alpha")
    (path,) = _copies(cache_dir)
    good = path.read_bytes()
    path.write_bytes(damage(good))

    assert get_run_facts(client, RUN, "alpha") == answer
    assert decodes.count == 2
    assert path.read_bytes() == good


def test_copies_past_the_bound_go_least_recently_read_first(cache_dir, monkeypatch, decodes):
    client = _Client(runs=("a", "b", "c"))
    for age, run in ((300, "a"), (200, "b")):
        before = set(_copies(cache_dir))
        get_run_facts(client, run, "alpha")
        (path,) = set(_copies(cache_dir)) - before
        os.utime(path, (time.time() - age,) * 2)
    size = path.stat().st_size
    get_run_facts(client, "a", "alpha")  # a is now read after b
    monkeypatch.setattr(session_record, "COPIES_MAX_BYTES", int(size * 2.5))

    get_run_facts(client, "c", "alpha")

    assert sum(p.stat().st_size for p in _copies(cache_dir)) <= size * 2.5
    assert decodes.count == 3
    get_run_facts(client, "a", "alpha")
    get_run_facts(client, "c", "alpha")
    assert decodes.count == 3  # both kept
    get_run_facts(client, "b", "alpha")
    assert decodes.count == 4  # b was the one deleted
