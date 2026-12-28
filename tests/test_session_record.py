"""A run's session record is decoded once, then read a few sessions at a time (#1594)."""

from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import multiprocessing
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features import report_cache, session_record
from sigmarail.features.backtest_report import get_backtest_accounting, get_backtest_report
from sigmarail.features.run_facts import SLOT_VIEWS, get_run_facts
from sigmarail.features.session_record import read_session_record
from tests.test_backtest_report_v3 import DIVIDEND_SESSIONS, RUN_ID as REPORT_RUN
from tests.test_report_cache import _CountingClient
from tests.test_run_facts import DAYS, RECORD
from tests.test_run_facts_trade import D1, STRATEGY, _record as trade_record

RUN = "00000000-0000-0000-0000-000000001594"


class _Rows:
    def __init__(self, names, rows):
        self.column_names, self.result_rows = names, rows


class _Client:
    """Runs' stored records. Counts whole-record reads, and how many ran at the same time."""

    def __init__(self, record=RECORD, runs=(RUN,), pause=0.0, log=None):
        self.stored = {run: encode(json.dumps(record), inline_bytes=1000) for run in runs}
        self.reads, self.most_at_once, self._now = 0, 0, 0
        self.pause, self.log, self._lock = pause, log, threading.Lock()

    def query(self, sql, parameters=None):
        stored = self.stored.get(parameters["run_id"])
        if "cityHash64(artifact_json)" in sql:
            return _Rows(["type", "hash"], [("v3_sessions", str(hash_of(stored)))] if stored else [])
        if "FROM strategy_runs" in sql:
            return _Rows(["run_id"], [(parameters["run_id"],)] if stored else [])
        assert "artifact_type = 'v3_sessions'" in sql
        with self._lock:
            self.reads += 1
            self._now += 1
            self.most_at_once = max(self.most_at_once, self._now)
        if self.log:
            with open(self.log, "a") as file:
                file.write("read\n")
        time.sleep(self.pause)
        with self._lock:
            self._now -= 1
        return _Rows(["artifact_json"], [(stored,)] if stored else [])


def hash_of(text):
    return hashlib.sha256(text.encode()).hexdigest()  # the same in every process, unlike hash()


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


def test_every_view_of_a_run_together_decodes_its_record_once(cache_dir):
    client = _Client()

    _views(client)

    assert client.reads == 1
    assert len(_copies(cache_dir)) == 1


@pytest.mark.parametrize("record", [RECORD, _odd_record()], ids=["plain", "odd"])
def test_every_view_answers_the_same_from_the_copy_as_from_the_record(tmp_path, monkeypatch, record):
    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    decoded = _views(_Client(record))
    monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(tmp_path / "reports"))
    client = _Client(record)

    building = _views(client)
    kept = _views(client)

    assert client.reads == 1
    assert json.dumps(building) == json.dumps(kept) == json.dumps(decoded)  # key order too


def test_the_whole_record_comes_back_from_the_copy_exactly(cache_dir):
    record, client = _odd_record(), _Client(_odd_record())

    for _ in range(2):
        assert json.dumps(read_session_record(client, RUN, lambda kept: kept.whole())) == json.dumps(record)
    assert client.reads == 1


def test_a_trade_explains_the_same_from_the_copy(tmp_path, monkeypatch):
    def explain(client):
        return get_run_facts(client, RUN, "trade", tickers=["AAA"], entry_session=D1, strategy=STRATEGY)

    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    decoded = explain(_Client(trade_record()))
    monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(tmp_path / "reports"))
    client = _Client(trade_record())

    assert explain(client) == explain(client) == decoded
    assert client.reads == 1
    assert decoded["trade"] is not None


def test_a_later_call_reads_only_its_own_sessions(cache_dir, monkeypatch):
    client = _Client()
    get_run_facts(client, RUN, "overview")
    loaded, load = [], session_record._Copy._load
    monkeypatch.setattr(session_record._Copy, "_load", lambda self, *part: loaded.append(part) or load(self, *part))

    get_run_facts(client, RUN, "alpha", from_session=DAYS[10], to_session=DAYS[11])

    assert sorted(loaded) == [(name, day) for name in ("decisions", "orders", "sessions", "slot_records")
                              for day in (DAYS[10], DAYS[11])]


def test_the_report_and_its_accounting_share_the_copy(cache_dir):
    class Client(_CountingClient):
        reads = 0

        def query(self, sql, parameters=None):
            self.reads += sql.startswith("SELECT artifact_json ") and "artifact_type = 'v3_sessions'" in sql
            return super().query(sql, parameters)

    client = Client({"v3_sessions": json.dumps(DIVIDEND_SESSIONS)})

    get_run_facts(client, REPORT_RUN, "overview")
    report = get_backtest_report(client, REPORT_RUN)
    accounting = get_backtest_accounting(client, REPORT_RUN)

    assert client.reads == 1
    assert report["accounting_evidence"]["cash_bridge"]["dividends"] == "50.0"
    assert accounting["accounting_evidence"]["cash_bridge"]["dividends"] == "50.0"


def test_calls_that_arrive_together_share_one_decode(cache_dir):
    client, start = _Client(pause=0.3), threading.Barrier(5)

    def read(view):
        start.wait()
        return get_run_facts(client, RUN, view, from_session=DAYS[1], to_session=DAYS[1])["rows"][0]["session"]

    with ThreadPoolExecutor(5) as pool:
        assert list(pool.map(read, SLOT_VIEWS)) == [DAYS[1]] * 5
    assert client.reads == 1


def _read_in_a_process(directory, log, start):
    os.environ["SIGMARAIL_REPORT_CACHE_DIR"] = directory
    client = _Client(pause=0.5, log=log)
    start.wait()
    assert get_run_facts(client, RUN, "alpha")["sessions_total"] == 300


def test_worker_processes_share_one_decode(cache_dir, tmp_path):
    spawn, log = multiprocessing.get_context("spawn"), tmp_path / "reads"
    start = spawn.Barrier(3)
    workers = [spawn.Process(target=_read_in_a_process, args=(str(cache_dir), str(log), start)) for _ in range(3)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)

    assert [worker.exitcode for worker in workers] == [0, 0, 0]
    assert log.read_text() == "read\n"


def test_different_runs_are_decoded_one_at_a_time(cache_dir):
    runs = [f"run-{i}" for i in range(4)]
    client = _Client(runs=runs, pause=0.1)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda run: get_run_facts(client, run, "alpha"), runs))

    assert (client.reads, client.most_at_once) == (4, 1)


def test_a_stuck_build_does_not_stop_other_calls(cache_dir, monkeypatch):
    monkeypatch.setattr(report_cache, "BUILD_TURN_SECONDS", 0.1)
    cache_dir.mkdir(mode=0o700)
    with (cache_dir / "building.lock").open("w") as stuck:
        fcntl.flock(stuck, fcntl.LOCK_EX)

        assert get_run_facts(_Client(), RUN, "alpha")["sessions_total"] == 300


def test_a_replaced_run_is_read_again_and_a_removed_one_is_gone(cache_dir):
    client = _Client()
    assert get_run_facts(client, RUN, "alpha")["sessions_total"] == 300
    shorter = {k: v[:40] if k in ("decisions", "slot_records", "sessions") else v for k, v in RECORD.items()}
    client.stored[RUN] = encode(json.dumps(shorter), inline_bytes=1000)

    assert get_run_facts(client, RUN, "alpha")["sessions_total"] == 40
    assert client.reads == 2
    assert len(_copies(cache_dir)) == 1  # the old copy was replaced

    del client.stored[RUN]
    assert get_run_facts(client, RUN, "alpha")["code"] == "not_found"


@pytest.mark.parametrize("damage", [lambda data: data[: len(data) // 2], lambda data: b"\0" * 5000 + data[5000:],
                                    lambda data: b""], ids=["cut short", "parts overwritten", "empty"])
def test_a_damaged_copy_is_built_again(cache_dir, damage):
    client = _Client()
    answer = get_run_facts(client, RUN, "alpha")
    (path,) = _copies(cache_dir)
    good = path.read_bytes()
    path.write_bytes(damage(good))

    assert get_run_facts(client, RUN, "alpha") == answer
    assert client.reads == 2
    assert path.read_bytes() == good


def test_copies_past_the_bound_go_least_recently_read_first(cache_dir, monkeypatch):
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
    assert client.reads == 3
    get_run_facts(client, "a", "alpha")
    get_run_facts(client, "c", "alpha")
    assert client.reads == 3  # both kept
    get_run_facts(client, "b", "alpha")
    assert client.reads == 4  # b was the one deleted
