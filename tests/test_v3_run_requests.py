"""What a backtest asks the worker for while it runs, and what it does with the answer (ADR 0159 rule 8).

The worker's own thread answers here, from the in-memory warehouse. B is listed on 03-01 only, so a
run that follows it needs its rows of 03-02 and 03-03 from an answer.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail.v3_run_answers import DataLoadedDuringRun, RunAnswers
from sigmarail.v3_session_capture import index_hash, run_marker, without_dates, write_run_files
from sigmarail_lab.v3.decision import Bar
from sigmarail_lab.v3.run_requests import CaptureFileError, RunRequests
from sigmarail_lab.v3.runtime import Capture
from sigmarail_spec.lang.screener import use_screener_components
from tests.test_v3_capture import FAKE_ROWS
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_run_files import _Symbol, _capture, _started
from tests.test_v3_session_capture import DATES, _Warehouse, market_document

PARAMS = {"target": 0.5, "min_adv": 20e6}


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield


class _Run:
    """A run's folder, and the worker that answers in it from ``client``."""

    def __init__(self, project: Path, client=None) -> None:
        project.mkdir(exist_ok=True)
        self.project, self.folder = project, project / "capture"
        captured = _capture()
        self.staged = write_run_files(project, captured)
        self.capture = without_dates(captured)
        self.client = client or _Warehouse(FAKE_ROWS)
        self.client.close = lambda: None
        self.worker = RunAnswers(project, strategy=market_document(), params=PARAMS, capture=self.capture,
                                 index_hash=self.staged, connect=lambda: self.client, end=DATES[-1],
                                 marker=run_marker(_Warehouse(FAKE_ROWS), market_document(), (), DATES[-1]))

    def engine(self, **options) -> RunRequests:
        return RunRequests(self.folder, (self.folder / "index.jsonl").read_bytes(), **options)


@pytest.fixture
def run(tmp_path):
    made = _Run(tmp_path)
    yield made
    made.worker.stop()


# ----- the files -----------------------------------------------------------------------------------


def test_one_request_gets_the_stock_on_that_date_and_the_sessions_after_it(run):
    run.worker.start()
    engine = run.engine()

    (first,) = engine.files("2032-03-02", {"B"})
    (second,) = engine.files("2032-03-03", {"B"})

    assert json.loads((run.folder / "request-0001.json").read_bytes()) == {
        "request": 1, "date": "2032-03-02", "tickers": ["B"]}
    assert sorted(p.name for p in run.folder.glob("request-*")) == [
        "request-0001", "request-0001.answer.json", "request-0001.json"]
    name, raw, sha256, tickers = first
    assert (name, tickers) == ("capture/request-0001/2032-03-02.json", {"B"})
    assert sha256 == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert json.loads(raw) == {
        "kind": "sigmarail.universe_capture", "version": 2, "fields": run.capture["fields"],
        "cost_fields": ["adv20_dollar", "closeunadj"], "query_sql_hash": run.capture["query_sql_hash"],
        "members": {"2032-03-02": []}, "classification": {},
        "others": {"2032-03-02": {"B": {"ticker": "B", "closeunadj": 21.0, "adv20_dollar": 10e6}}},
        "bars": {"2032-03-02": {"B": {"open": 20.0, "high": 21.5, "low": 19.5, "closeunadj": 21.0, "volume": 5e5}}},
        "actions": {"2032-03-02": {"B": [{"action": "dividend", "value": 0.25}, {"action": "split", "value": 2.0}]}},
        "cost_rows": {"2032-03-02": {"B": {"adv20_dollar": 10e6, "closeunadj": 21.0}}},
        "next_splits": {"2032-03-02": {}}}
    assert json.loads(second[1])["others"] == {
        "2032-03-03": {"B": {"ticker": "B", "closeunadj": 22.0, "adv20_dollar": 5e6}}}


def test_an_answer_covers_21_sessions(run, monkeypatch):
    dates = [f"2032-04-{d:02d}" for d in range(1, 31)]
    run.worker._dates = dates
    read = []
    monkeypatch.setattr(run.worker, "_read", lambda days, tickers: read.append((days, tickers)) or {"others": {}})
    run.worker._marker, run.worker._read_marker = "1", lambda client: "1"

    run.worker._answer(1, {"request": 1, "date": "2032-04-03", "tickers": ["B"]})
    run.worker._answer(2, {"request": 2, "date": "2032-04-24", "tickers": ["B"]})

    assert read == [(dates[2:23], ["B"]), (dates[23:], ["B"])]
    assert len(read[0][0]) == 21


def test_a_second_stock_is_asked_for_alone_and_a_stock_without_a_row_is_answered(run):
    run.worker.start()
    engine = run.engine()
    engine.files("2032-03-02", {"B"})

    found = engine.files("2032-03-03", {"B", "H"})  # H has no screener row and no bar on 03-03

    assert json.loads((run.folder / "request-0002.json").read_bytes()) == {
        "request": 2, "date": "2032-03-03", "tickers": ["H"]}
    assert [(name, set(tickers)) for name, _, _, tickers in found] == [
        ("capture/request-0001/2032-03-03.json", {"B"}), ("capture/request-0002/2032-03-03.json", {"H"})]
    answer = json.loads(found[1][1])
    assert (answer["others"], answer["bars"]) == ({"2032-03-03": {}}, {"2032-03-03": {"H": None}})


def test_the_hash_covers_the_answers_and_is_the_same_on_a_rerun(tmp_path):
    hashes, indexes = [], []
    for name in ("first", "again"):
        run = _Run(tmp_path / name)
        run.worker.start()
        run.engine().files("2032-03-02", {"B"})
        run.worker.stop()
        assert run.worker.index_hash == index_hash(tmp_path / name) != run.staged
        hashes.append(run.worker.index_hash)
        indexes.append((run.folder / "index.jsonl").read_bytes())

    assert hashes[0] == hashes[1] and indexes[0] == indexes[1]
    lines = [json.loads(line) for line in indexes[0].splitlines()]
    assert [(line["date"], line.get("request")) for line in lines] == [
        ("2032-03-01", None), ("2032-03-02", None), ("2032-03-03", None), ("2032-03-02", 1), ("2032-03-03", 1)]
    for line in lines[3:]:
        raw = (tmp_path / "first/capture/request-0001" / f"{line['date']}.json").read_bytes()
        assert line["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()


# ----- an answer that doesn't come, or isn't what the index says -------------------------------------


def test_an_answer_that_does_not_come_stops_the_run(run):
    now = [0.0]
    engine = run.engine(clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + 40))  # nobody answers

    with pytest.raises(CaptureFileError, match=r"^capture/request-0001\.answer\.json did not come within 120 seconds$"):
        engine.files("2032-03-02", {"B"})
    assert now[0] == 120


def test_a_failed_read_stops_the_run_with_its_kind_and_no_more(tmp_path):
    client = _Warehouse(FAKE_ROWS)

    def refused(sql, parameters=None):
        raise ConnectionRefusedError("warehouse.internal:8123")

    client.query = refused
    run = _Run(tmp_path, client)
    run.worker.start()

    with pytest.raises(CaptureFileError) as stopped:
        run.engine().files("2032-03-02", {"B"})
    run.worker.stop()
    assert str(stopped.value) == ("capture/failed.json says request 1 could not be answered: "
                                  "builtins.ConnectionRefusedError")


def test_a_load_during_a_run_that_asks_nothing_is_seen_when_it_ends(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    run = _Run(tmp_path, client)
    run.worker.check_data_unchanged()
    client.pieces[("actions", "2032-03-01")] = 7
    with pytest.raises(DataLoadedDuringRun):
        run.worker.check_data_unchanged()


@pytest.mark.parametrize("loaded, stops", [("2032-03-01", True), ("2032-03-04", False)])
def test_a_load_of_the_runs_dates_after_its_capture_stops_it_and_a_later_dates_does_not(tmp_path, loaded, stops):
    client = _Warehouse(FAKE_ROWS)
    client.pieces[("daily_prices", loaded)] = 7
    run = _Run(tmp_path, client)
    run.worker.start()
    try:
        if stops:
            with pytest.raises(CaptureFileError, match="could not be answered: .*DataLoadedDuringRun"):
                run.engine().files("2032-03-02", {"B"})
        else:
            assert run.engine().files("2032-03-02", {"B"})
    finally:
        run.worker.stop()


@pytest.mark.parametrize("index, reason", [
    (lambda raw: raw[:-1], "is not the index request 2 was answered with"),
    (lambda raw: raw.replace(b"2032-03-01", b"2032-02-27"), "no longer starts with the lines it had before request 2"),
    (lambda raw: raw + b'{"date":"2032-03-03","request":1,"sha256":"x"}\n', "has a line that isn't of request 2"),
    (lambda raw: raw, "has no line for 2032-03-03 from request 2"),
])
def test_an_index_that_is_not_the_answers_stops_the_run(run, index, reason):
    run.worker.start()
    engine = run.engine()
    engine.files("2032-03-02", {"B"})
    run.worker.stop()
    path = run.folder / "index.jsonl"
    raw = index(path.read_bytes())
    path.write_bytes(raw)
    stated = raw if "answered with" not in reason else raw + b"\n"
    (run.folder / "request-0002.answer.json").write_text(
        json.dumps({"request": 2, "sha256": "sha256:" + hashlib.sha256(stated).hexdigest()}))

    with pytest.raises(CaptureFileError, match=reason):
        engine.files("2032-03-03", {"D"})


def test_an_answers_file_that_changed_or_went_stops_the_run(run):
    run.worker.start()
    engine = run.engine()
    (found,) = engine.files("2032-03-02", {"B"})
    capture = Capture.from_json(run.capture)
    capture.members["2032-03-02"] = []

    with pytest.raises(CaptureFileError, match=r"^capture/request-0001/2032-03-02\.json hashes to sha256:"):
        capture.add_answer(found[1] + b" ", data_date=date(2032, 3, 2), name=found[0], sha256=found[2], tickers={"B"})
    (run.folder / "request-0001/2032-03-03.json").unlink()
    with pytest.raises(CaptureFileError, match=r"^capture/request-0001/2032-03-03\.json can't be read: "):
        engine.files("2032-03-03", {"B"})


def test_a_stopped_worker_answers_nothing_more(run):
    run.worker.start()
    run.worker.stop()
    assert not run.worker._thread.is_alive()
    (run.folder / "request-0001.json").write_text('{"request":1,"date":"2032-03-02","tickers":["B"]}')

    assert sorted(p.name for p in run.folder.iterdir()) == [
        "2032-03-01.json", "2032-03-02.json", "2032-03-03.json", "index.jsonl", "request-0001.json"]
    assert run.worker.index_hash == run.staged


def test_a_worker_stopped_while_it_reads_writes_no_answer(run, monkeypatch):
    read = run.worker._read
    monkeypatch.setattr(run.worker, "_read",
                        lambda *args: (read(*args), run.worker._stopping.set())[0])  # the run is cancelled meanwhile

    run.worker._answer(1, {"request": 1, "date": "2032-03-02", "tickers": ["B"]})

    assert not list(run.folder.glob("request-*")) and run.worker.index_hash == run.staged


# ----- what the algorithm asks for -------------------------------------------------------------------


def _follow(algorithm, why):
    """Make the run follow B, for one of the three reasons it can."""
    if why == "ordered":
        algorithm._orders = {7: {"order_id": 7, "symbol": "B", "quantity": 5, "order_type": "market",
                                 "status": "pending", "submitted_for": "2032-03-02", "events": []}}
        return
    held, live = ({"B"}, set()) if why == "held" else (set(), {"B"})
    algorithm._runtime.tickers_followed = lambda: (set(held), set(live))
    if why == "held":
        algorithm._symbols["B"] = _Symbol("sym-B")  # a stock with a position is subscribed
        algorithm._holdings.add("B")
        holding = SimpleNamespace(Quantity=5, AveragePrice=20.0, HoldingsValue=100.0)
        other = algorithm.Portfolio["sym-A"]
        type(algorithm.Portfolio).__getitem__ = lambda self, symbol: holding if symbol == "sym-B" else other


@pytest.mark.parametrize("why", ["held", "ordered", "live signal"])
def test_a_run_asks_for_a_stock_it_follows_once_it_leaves_the_list(harness, run, monkeypatch, why):  # noqa: F811
    algorithm = _started(harness, monkeypatch, run.project, run.capture, run.staged)
    _follow(algorithm, why)
    run.worker.start()
    capture, seen, opened = algorithm._runtime.capture, {}, []
    read_bytes = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: opened.append(path.stem) or read_bytes(path))

    for day in DATES:
        data_date = date.fromisoformat(day)
        opened.clear()
        algorithm._take_run_file(data_date)
        algorithm._take_answers(data_date)
        seen[day] = (capture.other(data_date, "B"), capture.bar(data_date, "B"))
        # No file of a date after the one being decided is opened. (The worker never opens one.)
        assert max(name for name in opened if name.startswith("2032")) == day

    assert seen == {
        "2032-03-01": (None, Bar(date(2032, 3, 1), 19.0, 20.5, 18.5, 20.0, 2e6)),  # listed: no request
        "2032-03-02": ({"ticker": "B", "closeunadj": 21.0, "adv20_dollar": 10e6},
                       Bar(date(2032, 3, 2), 20.0, 21.5, 19.5, 21.0, 5e5)),
        "2032-03-03": ({"ticker": "B", "closeunadj": 22.0, "adv20_dollar": 5e6},
                       Bar(date(2032, 3, 3), 21.0, 22.5, 20.5, 22.0, 2e5))}
    assert capture.cost_row("2032-03-03", "B") == {"adv20_dollar": 5e6, "closeunadj": 22.0}
    assert [json.loads(p.read_bytes()) for p in sorted(run.folder.glob("request-????.json"))] == [
        {"request": 1, "date": "2032-03-02", "tickers": ["B"]}]
    assert list(capture.bars) == list(capture.others) == ["2032-03-03"]  # one date in memory


def test_a_skipped_session_still_has_the_rows_of_a_stock_with_a_working_order(harness, run, monkeypatch):  # noqa: F811
    """Its order can fill in the skipped session, and the fill's cost reads its row."""
    algorithm = _started(harness, monkeypatch, run.project, run.capture, run.staged)
    _follow(algorithm, "ordered")
    algorithm._last_bars = {}
    algorithm._benchmark["closes"] = []
    algorithm.Time = datetime(2032, 3, 3, 9, 0)
    run.worker.start()

    algorithm._decide_session()

    assert algorithm._decisions[-1]["reason"] == "no completed 2032-03-02 bar for any symbol: data not loaded"
    assert algorithm._runtime.capture.cost_row("2032-03-02", "B") == {"adv20_dollar": 10e6, "closeunadj": 21.0}


def test_a_row_the_run_did_not_ask_for_stops_it_and_is_never_unknown(harness, run, monkeypatch):  # noqa: F811
    algorithm = _started(harness, monkeypatch, run.project, run.capture, run.staged)
    algorithm._take_run_file(date(2032, 3, 2))
    algorithm._take_answers(date(2032, 3, 2))  # follows nothing, so it asks for nothing

    for read in (lambda: algorithm._runtime.capture.other(date(2032, 3, 2), "B"),
                 lambda: algorithm._runtime.capture.cost_row("2032-03-02", "B")):
        with pytest.raises(CaptureFileError,
                           match=r"^capture/2032-03-02\.json does not list B, and the run did not ask for it$"):
            read()
    assert not list(run.folder.glob("request-*"))


def test_a_run_that_gets_no_answer_records_why_it_stopped(harness, run, monkeypatch):  # noqa: F811
    from sigmarail_lab.v3 import run_requests

    algorithm = _started(harness, monkeypatch, run.project, run.capture, run.staged)
    _follow(algorithm, "ordered")
    algorithm._requests = run.engine(wait_seconds=0)
    algorithm._last_bars = {t: Bar(date(2032, 3, 2), 10.0, 10.0, 10.0, 10.0, 1e6) for t in "ABCD"}
    algorithm.Time = datetime(2032, 3, 3, 9, 0)
    failures = []
    algorithm._write_sessions_artifact = lambda failure=None: failures.append(failure)

    with pytest.raises(run_requests.CaptureFileError):
        algorithm._decide_session_or_record_failure()
    assert failures == [{"session": "2032-03-03", "error": "CaptureFileError: capture/request-0001.answer.json "
                                                           "did not come within 0 seconds"}]


@pytest.mark.parametrize(("order_type", "requests"), [
    ("stop_limit_day", []),  # ended at the last close: nothing reads its row
    ("moo", [{"request": 1, "date": "2032-03-02", "tickers": ["B"]}]),  # no bar yet: it can still fill
])
def test_a_run_asks_for_an_ordered_stock_only_while_its_order_works(harness, run, monkeypatch, order_type, requests):  # noqa: F811
    algorithm = _started(harness, monkeypatch, run.project, run.capture, run.staged)
    _follow(algorithm, "ordered")
    algorithm._orders[7]["order_type"] = order_type
    algorithm.Transactions = SimpleNamespace(CancelOrder=lambda *args: None)
    algorithm._last_bars = {t: Bar(date(2032, 3, 2), 10.0, 10.0, 10.0, 10.0, 1e6) for t in "ABCD"}
    algorithm.Time = datetime(2032, 3, 3, 9, 0)
    run.worker.start()

    algorithm._decide_session_or_record_failure()

    assert algorithm._runtime.records[-1]["data_through"] == "2032-03-02"
    assert [json.loads(p.read_bytes()) for p in sorted(run.folder.glob("request-????.json"))] == requests


def test_what_the_runtime_follows_is_its_positions_new_fills_and_live_signals(harness, run, monkeypatch):  # noqa: F811
    runtime = _started(harness, monkeypatch, run.project, run.capture, run.staged)._runtime
    runtime.book.positions = {"A": None}
    runtime._held_fills = [SimpleNamespace(symbol="C")]
    runtime.book.session = 4
    runtime.insights = {"B": SimpleNamespace(expires_after_session=5), "D": SimpleNamespace(expires_after_session=4)}

    assert runtime.tickers_followed() == ({"A", "C"}, {"B"})  # D's signal ends before the next decision
