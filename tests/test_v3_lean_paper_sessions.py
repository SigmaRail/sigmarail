"""A paper deployment reads each session's capture file and writes its record as it goes (ADR 0099).

Rule 3: no file, no decision. Rule 4: a ticker new in a file is subscribed, with its data date's
bar from LEAN's history. Rule 6: each decision writes ``sessions/<session>.json`` and an index
line, and each fill an index line; no file is rewritten. ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from sigmarail_lab.v3.decision import Bar
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from tests.test_v3_lean_harness_unpriced import _algorithm, harness  # noqa: F401
from tests.test_v3_pyramiding import _pyramid_doc

DATA_DATE = "2025-06-03"


@pytest.fixture
def paper(harness, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path / "project")
    monkeypatch.setattr(harness, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(harness, "MONITOR_DIR", tmp_path / "monitor")
    (tmp_path / "results").mkdir()
    (tmp_path / "monitor").mkdir()
    (tmp_path / "project" / "capture").mkdir(parents=True)
    return harness, tmp_path


def _write_file(root, *, as_of=DATA_DATE, tickers=("AAA", "NEW"), index_sha=None, lines=1):
    raw = json.dumps({"kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker", "closeunadj"],
                      "members": {as_of: [{"ticker": t, "closeunadj": 50.0} for t in tickers]},
                      "classification": {as_of: {"rows": len(tickers), "not_pit": 0}}}).encode()
    capture = root / "project" / "capture"
    (capture / f"{as_of}.json").write_bytes(raw)
    sha = index_sha or "sha256:" + hashlib.sha256(raw).hexdigest()
    with (capture / "index.jsonl").open("a") as handle:
        for _ in range(lines):
            handle.write(json.dumps({"date": as_of, "sha256": sha}) + "\n")
    return sha


def _paper_algorithm(harness, *, history=None):
    bars = {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars)
    algorithm._paper = True
    algorithm._package = SimpleNamespace(strategy={}, params={}, hashes={"package": "sha256:pkg"})
    capture = Capture.from_json({"kind": "sigmarail.universe_capture", "version": 2,
                                 "fields": ["ticker", "closeunadj"], "members": {}})
    algorithm._runtime = StrategyRuntime(_pyramid_doc(max_entries=1, max_exposure=0.95), {}, capture,
                                         initial_cash=1000.0)
    algorithm.subscribed = []
    algorithm._subscribe = lambda ticker: algorithm.subscribed.append(ticker) or f"sym-{ticker}"
    bars_by_symbol = history or {}
    algorithm.History = {harness.TradeBar: lambda symbol, count, resolution: bars_by_symbol.get(symbol, [])}
    algorithm.Portfolio = type("P", (), {"Cash": 500.0, "TotalPortfolioValue": 1000.0,
                                         "__getitem__": lambda self, s: SimpleNamespace(
                                             Quantity=10 if s == "sym-AAA" else 0, AveragePrice=50.0),
                                         "Values": [SimpleNamespace(Quantity=10), SimpleNamespace(Quantity=0)]})()
    algorithm.Securities["SPY"].Exchange.Hours.GetNextMarketOpen = _next_open
    return algorithm


def _next_open(at, extended):
    """The next weekday's 9:30 strictly after ``at`` (no holidays in these tests)."""
    day = at.date() if at.time() < datetime(2000, 1, 1, 9, 30).time() else at.date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime(day.year, day.month, day.day, 9, 30)


def _index(root):
    return [json.loads(line) for line in (root / "results" / "sessions" / "index.json").read_text().splitlines()]


@pytest.fixture
def trade_bar(monkeypatch, harness):  # noqa: F811
    monkeypatch.setattr(harness, "TradeBar", object(), raising=False)
    monkeypatch.setattr(harness, "Resolution", SimpleNamespace(Daily="daily"), raising=False)


def test_a_session_decides_on_its_file_and_records_its_hash(paper, trade_bar):
    harness, root = paper
    sha = _write_file(root)
    new_bar = SimpleNamespace(Time=datetime(2025, 6, 3), Open=9.0, High=10.0, Low=8.5, Close=9.5, Volume=2e5)
    algorithm = _paper_algorithm(harness, history={"sym-NEW": [new_bar]})

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert record["skipped"] is False and record["capture_sha256"] == sha
    (context,) = algorithm.contexts
    assert set(context.bars) == {"AAA", "NEW"}  # NEW's bar came from LEAN's history
    assert record["subscribed"] == {"NEW": True} and algorithm.subscribed == ["NEW"]
    assert [r["ticker"] for r in algorithm._runtime.capture.rows(date(2025, 6, 3))] == ["AAA", "NEW"]
    # Rule 6: the decision's own file and its index line.
    (line,) = _index(root)
    written = (root / "results" / "sessions" / "2025-06-04.json").read_text()
    assert line == {"kind": "decision", "session": "2025-06-04", "file": "2025-06-04.json", "skipped": False,
                    "sha256": "sha256:" + hashlib.sha256(written.encode()).hexdigest()}
    document = json.loads(written)
    assert document["decision"]["capture_sha256"] == sha
    assert document["universe_classification"] == {"rows": 2, "not_pit": 0}


def test_a_new_ticker_without_a_history_bar_reads_as_unpriced(paper, trade_bar):
    harness, root = paper
    _write_file(root)
    algorithm = _paper_algorithm(harness)

    algorithm._decide_session()

    assert algorithm._decisions[0]["subscribed"] == {"NEW": False}
    assert set(algorithm.contexts[0].bars) == {"AAA"}


@pytest.mark.parametrize("setup, reason", [
    (lambda root: None, "no capture/index.jsonl: the capture for 2025-06-03 is missing"),
    (lambda root: _write_file(root, as_of="2025-06-02"), "capture/index.jsonl has no line for 2025-06-03"),
    (lambda root: _write_file(root, lines=2), "capture/index.jsonl has 2 lines for 2025-06-03"),
    (lambda root: _write_file(root, index_sha="sha256:" + "0" * 64), "but the index says sha256:000"),
])
def test_no_file_no_decision(paper, trade_bar, setup, reason):
    harness, root = paper
    setup(root)
    algorithm = _paper_algorithm(harness)

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert record["skipped"] is True and reason in record["reason"]
    assert algorithm.contexts == [] and algorithm.alerts[0].startswith("SigmaRail v3 alert: session 2025-06-04 skipped")
    assert algorithm._runtime._data_dates == ["2025-06-03"]  # still a session, for counting
    assert _index(root) == [{"kind": "decision", "session": "2025-06-04", "file": "2025-06-04.json",
                             "skipped": True, "reason": record["reason"], "sha256": _index(root)[0]["sha256"]}]


def test_a_session_decided_before_a_restart_is_not_decided_again(paper, trade_bar):
    harness, root = paper
    _write_file(root)
    _paper_algorithm(harness)._decide_session()
    first = (root / "results" / "sessions" / "2025-06-04.json").read_text()

    restarted = _paper_algorithm(harness)
    restarted._decide_session()

    assert restarted.contexts == [] and restarted._decisions == []
    assert (root / "results" / "sessions" / "2025-06-04.json").read_text() == first
    assert len(_index(root)) == 1


def test_a_backtest_reads_no_capture_files_and_writes_no_session_files(paper, trade_bar):
    harness, root = paper
    algorithm = _algorithm(harness, {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)})

    algorithm._decide_session()

    assert algorithm._decisions[0]["skipped"] is False and "capture_sha256" not in algorithm._decisions[0]
    assert not (root / "results" / "sessions").exists()


@pytest.mark.parametrize("paper_spec, live, problem", [
    (True, False, "runs only as a live deployment"),
    (False, True, "needs a paper run spec"),
])
def test_a_paper_spec_and_live_mode_go_together(harness, paper_spec, live, problem):  # noqa: F811
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.LiveMode = live
    algorithm.GetParameter = lambda name: "x"
    spec = SimpleNamespace(is_paper=paper_spec, costs=SimpleNamespace(to_json=lambda: {}))
    package = SimpleNamespace(run_spec=spec, package_hash="sha256:p")
    harness.load_run_package, harness.resolve_package_path = (lambda *a, **k: package), (lambda *a: "x")
    algorithm.Log = lambda message: None
    with pytest.raises(RuntimeError, match=problem):
        algorithm.Initialize()


def test_each_fill_appends_an_index_line(paper):
    harness, root = paper
    algorithm = _algorithm(harness, {})
    algorithm._paper = True
    algorithm._fills_since_decision = []
    algorithm._count_record_bytes = lambda *items: None
    algorithm._orders = {7: {"order_id": 7, "symbol": "AAA", "quantity": 10, "order_type": "market",
                             "status": "submitted", "submitted_for": "2025-06-04", "tag": "p_entry",
                             "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": []}}
    event = SimpleNamespace(OrderId=7, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=10,
                            FillPrice=50.5, Message="", OrderFee=SimpleNamespace(Value=SimpleNamespace(Amount=1.0)))

    algorithm.OnOrderEvent(event)

    (line,) = _index(root)
    assert (line["kind"], line["session"], line["order_id"], line["fill_quantity"], line["fill_price"]) == (
        "fill", "2025-06-04", 7, 10, 50.5)


# ----- alerts the backend reads (#883, step 10's monitor) -----------------------------------------


def _alerts(root):
    """The monitor tree's alerts (#883): never in the output folder, beside the engine's config."""
    assert not (root / "results" / "alerts.jsonl").exists()
    return [json.loads(line) for line in (root / "monitor" / "alerts.jsonl").read_text().splitlines()]


def _monitor_index(root):
    return [json.loads(line) for line in (root / "monitor" / "sessions" / "index.json").read_text().splitlines()]


def test_a_skipped_session_is_an_alert_line_and_its_index_line_says_why(paper, trade_bar):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 20)

    algorithm._decide_session()  # no capture file: skipped

    (line,) = _alerts(root)
    assert line["kind"] == "session_skipped" and line["session"] == "2025-06-04" and line["source"] == "engine"
    assert line["at"] == "2025-06-04T13:20:00Z" and "the capture for 2025-06-03 is missing" in line["message"]
    assert "ticker" not in line
    assert "the capture for 2025-06-03 is missing" in _index(root)[0]["reason"]
    assert _monitor_index(root) == _index(root)  # the monitor's copy of the index


def test_a_protection_alert_names_its_ticker(paper, trade_bar):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 31)
    algorithm._symbols = {"AAA": "sym-AAA"}

    algorithm._live_protection().desk.alert("AAA: the broker refused the stop's change (refused)")

    assert _alerts(root) == [{"at": "2025-06-04T13:31:00Z", "source": "engine", "kind": "protection",
                              "ticker": "AAA", "message": "AAA: the broker refused the stop's change (refused)"}]
    assert algorithm.alerts == ["SigmaRail v3 alert: AAA: the broker refused the stop's change (refused)"]


def test_an_alert_after_a_line_a_crash_cut_short_starts_a_line_of_its_own(paper, trade_bar):
    harness, root = paper
    (root / "monitor" / "alerts.jsonl").write_text('{"at": "2025-06-04T13:00:00Z", "kind": "prot')
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 31)

    algorithm._alert("split_history", "AAA: LEAN's split history couldn't be read (timeout)", ticker="AAA")

    assert [line["kind"] for line in _alerts(root)] == ["split_history"]


def test_a_backtest_writes_no_alerts_file(paper, trade_bar):
    harness, root = paper
    algorithm = _algorithm(harness, {"AAA": Bar(date(2025, 6, 3), 50.0, 51.0, 49.0, 50.0, 1e5)})

    algorithm._alert("protection", "AAA: something")

    assert not (root / "monitor" / "alerts.jsonl").exists() and algorithm.alerts == ["SigmaRail v3 alert: AAA: something"]


def test_the_monitors_index_copy_catches_up_a_line_a_crash_left_out(paper, trade_bar):
    """Stopped between the index's line and its copy's: the next line brings the copy up to date."""
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 20)
    algorithm._decide_session()  # skipped: one index line, copied
    (root / "monitor" / "sessions" / "index.json").write_text("")  # the copy lost it
    algorithm._append_paper_index({"kind": "fill", "order_id": 7})

    assert _monitor_index(root) == _index(root) and len(_index(root)) == 2


def test_without_a_monitor_folder_nothing_is_written_there(paper, trade_bar):
    harness, root = paper
    (root / "monitor").rmdir()
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 20)

    algorithm._decide_session()

    assert not (root / "monitor").exists() and len(_index(root)) == 1



# ----- the monitor's status and session copies (#883) ---------------------------------------------

MONITOR_FILES = {"alerts.jsonl", "engine-status.json", "sessions/index.json"}


def _status(root):
    return json.loads((root / "monitor" / "engine-status.json").read_text())


def test_a_decided_session_is_copied_to_the_monitor_before_its_index_line(paper, trade_bar, monkeypatch):
    harness, root = paper
    _write_file(root)
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    real = harness._append_line
    seen = []

    def append(path, line):
        if path == root / "monitor" / "sessions" / "index.json" and line.get("file"):
            seen.append((root / "monitor" / "sessions" / line["file"]).exists())
        real(path, line)

    monkeypatch.setattr(harness, "_append_line", append)
    algorithm._decide_session()

    copy = root / "monitor" / "sessions" / "2025-06-04.json"
    assert seen == [True]  # the copy was there before its line
    assert copy.read_bytes() == (root / "results" / "sessions" / "2025-06-04.json").read_bytes()
    assert _monitor_index(root) == _index(root)


def test_a_session_copy_a_crash_left_out_is_made_with_the_next_line(paper, trade_bar):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    algorithm._decide_session()  # skipped: its file, copied
    (root / "monitor" / "sessions" / "2025-06-04.json").unlink()
    (root / "monitor" / "sessions" / "index.json").write_text("")

    algorithm._append_paper_index({"kind": "fill", "order_id": 7})

    assert (root / "monitor" / "sessions" / "2025-06-04.json").read_bytes() == (
        root / "results" / "sessions" / "2025-06-04.json").read_bytes()
    assert _monitor_index(root) == _index(root)


def test_the_engine_status_after_a_session(paper, trade_bar):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)

    algorithm._decide_session()  # 2025-06-04 (a Wednesday), decided before its open

    assert _status(root) == {"at": "2025-06-04T13:00:00Z", "open_positions": 1, "next_session": "2025-06-05"}
    assert not list((root / "monitor").glob("*.tmp"))


def test_the_engine_status_after_a_fill_and_only_on_a_change_at_a_pass(paper, trade_bar):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.Time = datetime(2025, 6, 6, 15, 0)  # a Friday, after the open
    algorithm.UtcTime = datetime(2025, 6, 6, 19, 0)
    algorithm._write_engine_status()
    assert _status(root) == {"at": "2025-06-06T19:00:00Z", "open_positions": 1, "next_session": "2025-06-09"}

    algorithm.UtcTime = datetime(2025, 6, 6, 19, 1)
    algorithm._write_engine_status()  # nothing changed: not rewritten
    assert _status(root)["at"] == "2025-06-06T19:00:00Z"

    algorithm.Portfolio.Values = [SimpleNamespace(Quantity=0), SimpleNamespace(Quantity=0)]  # the stop filled
    algorithm._write_engine_status()
    assert _status(root) == {"at": "2025-06-06T19:01:00Z", "open_positions": 0, "next_session": "2025-06-09"}


def test_a_fill_rewrites_the_engine_status(paper, trade_bar):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 14, 0)
    algorithm._fills_since_decision = []
    algorithm._count_record_bytes = lambda *items: None
    algorithm._orders = {7: {"order_id": 7, "symbol": "AAA", "quantity": 10, "order_type": "market",
                             "status": "submitted", "submitted_for": "2025-06-04", "tag": "p_entry",
                             "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": []}}
    event = SimpleNamespace(OrderId=7, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=10,
                            FillPrice=50.5, Message="", OrderFee=SimpleNamespace(Value=SimpleNamespace(Amount=1.0)))

    algorithm.OnOrderEvent(event)

    assert _status(root)["at"] == "2025-06-04T14:00:00Z" and _status(root)["open_positions"] == 1


def test_an_unknown_next_session_is_null(paper, trade_bar):
    harness, root = paper
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    del algorithm.Securities["SPY"].Exchange.Hours.GetNextMarketOpen

    algorithm._write_engine_status()

    assert _status(root)["next_session"] is None and _status(root)["open_positions"] == 1


def test_the_engine_writes_only_the_monitors_files_and_a_backtest_none(paper, trade_bar):
    harness, root = paper
    _write_file(root)
    algorithm = _paper_algorithm(harness)
    algorithm.UtcTime = datetime(2025, 6, 4, 13, 0)
    algorithm._decide_session()
    algorithm._alert("protection", "AAA: something", ticker="AAA")

    written = {p.relative_to(root / "monitor").as_posix() for p in (root / "monitor").rglob("*") if p.is_file()}
    assert written == MONITOR_FILES | {"sessions/2025-06-04.json"}

    backtest = _algorithm(harness, {})
    backtest._write_engine_status()
    assert written == {p.relative_to(root / "monitor").as_posix() for p in (root / "monitor").rglob("*")
                       if p.is_file()}
