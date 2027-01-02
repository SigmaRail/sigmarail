"""The v3 harness keeps its sessions artifact small on a wide universe (#188).

Run ffb971ec subscribed 1,632 symbols for 466 sessions; recording every symbol each session
and writing one indented JSON string ran LEAN out of memory at the end of the run.
``AlgorithmImports`` is stubbed: only the recording and writing code runs here.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from datetime import date, datetime

import pytest


@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")

    class _Base:
        def __init__(self, *args, **kwargs):
            pass

    stub.QCAlgorithm = _Base
    stub.FeeModel = _Base
    stub.__all__ = ["QCAlgorithm", "FeeModel"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _holding(quantity, price):
    return types.SimpleNamespace(Quantity=quantity, AveragePrice=price, HoldingsValue=quantity * price)


def test_sessions_record_held_positions_only(harness):
    from sigmarail_lab.v3.decision import Bar

    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.Time = datetime(2025, 6, 3, 16, 0)
    algorithm._symbols = {f"T{i:04d}": f"sym{i}" for i in range(500)}
    holdings = {sym: _holding(0, 0.0) for sym in algorithm._symbols.values()}
    holdings["sym7"] = _holding(10, 25.0)
    algorithm.Portfolio = type("P", (), {"Cash": 750.0, "TotalPortfolioValue": 1000.0, "TotalFees": 1.0,
                                         "__getitem__": lambda self, s: holdings[s]})()
    algorithm._last_bars = {"T0007": Bar(date(2025, 6, 3), 24.0, 26.0, 23.0, 25.0, 1e5)}
    algorithm._orders = {}
    algorithm._sessions = []

    algorithm._record_session()

    (session,) = algorithm._sessions
    assert list(session["positions"]) == ["T0007"]
    assert session["positions"]["T0007"]["quantity"] == 10
    assert (session["cash"], session["equity"]) == (750.0, 1000.0)


def test_the_artifact_is_streamed_as_compact_json(harness, tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(harness, "Path", lambda p: tmp_path / "absent" if p == "/Results" else harness.Path(p))
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._package = types.SimpleNamespace(
        hashes={"package": "sha256:x"}, run_spec=types.SimpleNamespace(to_dict=lambda: {"benchmark": "SPY"}))
    algorithm._runtime = types.SimpleNamespace(records=[{"session": "2025-06-03"}], params={})
    algorithm._decisions, algorithm._sessions, algorithm._corporate_actions = [], [{"session": "2025-06-03"}], []
    algorithm._benchmark = {"symbol": "SPY", "price_basis": "raw", "closes": [], "corporate_actions": []}
    algorithm._orders = {}
    algorithm._decide_mode = "at_close"
    algorithm.Log = lambda message: None

    algorithm._write_sessions_artifact()

    text = (tmp_path / harness.SESSIONS_ARTIFACT).read_text()
    assert "\n" not in text and ": " not in text
    artifact = json.loads(text)
    assert artifact["sessions"] == [{"session": "2025-06-03"}]
    # ADR 0096: the run says when it decided; minutes before the open only under before_open.
    assert (artifact["decide"], artifact["decision_minutes_before_open"]) == ("at_close", None)


def _projecting(harness, *, recorded, record_bytes, total):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._decisions = [{"session": f"s{i}"} for i in range(recorded)]
    algorithm._record_bytes = record_bytes
    algorithm._total_sessions = total
    return algorithm


def test_a_record_projected_above_the_supported_size_stops_the_run_early(harness):
    # #206: 20 sessions at 1 MB each project to 500 MB over 500 sessions, above 200 MB.
    algorithm = _projecting(harness, recorded=20, record_bytes=20_000_000, total=500)

    with pytest.raises(RuntimeError, match=(
            r"^This backtest was stopped after 20 of its 500 sessions because its session record would reach about "
            r"500 MB, and SigmaRail stores up to 200 MB\. Shorten the date range or narrow the universe, then run "
            r"it again\.$")):
        algorithm._check_record_size()


def test_a_record_within_the_supported_size_continues(harness):
    # Baseline's shape: about 100 KB a session over 466 sessions, about 47 MB.
    _projecting(harness, recorded=20, record_bytes=2_000_000, total=466)._check_record_size()
    # Too few sessions to project from yet.
    _projecting(harness, recorded=19, record_bytes=19_000_000, total=500)._check_record_size()


def test_recorded_items_are_counted_as_compact_json(harness):
    algorithm = harness.SigmaRailV3Algorithm()

    algorithm._count_record_bytes({"session": "2025-06-03"}, None, [1, 2])

    assert algorithm._record_bytes == len('{"session":"2025-06-03"}') + len("[1,2]")


def test_a_record_that_grows_faster_later_is_stopped_at_its_recent_rate(harness):
    # #208: 300 sessions at 200 KB, then 800 KB a session (holdings and turnover building up):
    # the full 500-session record would be 220 MB. The average rate would project above 200 MB
    # only at session 451; the recent rate projects it 17 sessions after the growth starts.
    algorithm = _projecting(harness, recorded=0, record_bytes=0, total=500)
    stopped = None
    for session in range(1, 501):
        algorithm._decisions.append({"session": f"s{session}"})
        algorithm._record_bytes += 200_000 if session <= 300 else 800_000
        try:
            algorithm._check_record_size()
        except RuntimeError as exc:
            stopped = session
            assert "This backtest was stopped after 317 of its 500 sessions because its session record" in str(exc)
            break

    assert stopped == 317
    assert algorithm._record_bytes / stopped * 500 < 200_000_000  # the average alone kept going


def test_a_record_growing_at_a_steady_rate_within_the_limit_runs_to_the_end(harness):
    algorithm = _projecting(harness, recorded=0, record_bytes=0, total=466)
    for session in range(1, 467):
        algorithm._decisions.append({"session": f"s{session}"})
        algorithm._record_bytes += 100_000 + (session % 3) * 10_000  # Baseline's shape, uneven
        algorithm._check_record_size()


def test_the_run_sessions_are_the_exchange_sessions_in_its_dates(harness):
    # #208: the projection's session count comes from the calendar, not the capture's dates.
    # January 2025: 23 weekdays; New Year's Day, the 9th (national day of mourning) and Martin
    # Luther King Jr. Day closed the exchange.
    closed = {date(2025, 1, 1), date(2025, 1, 9), date(2025, 1, 20)}
    hours = types.SimpleNamespace(IsDateOpen=lambda d: d.weekday() < 5 and d.date() not in closed)

    assert harness._trading_sessions(hours, date(2025, 1, 1), date(2025, 1, 31)) == 20
    assert harness._trading_sessions(hours, date(2025, 1, 2), date(2025, 1, 2)) == 1
    assert harness._trading_sessions(hours, date(2025, 1, 4), date(2025, 1, 5)) == 0


# ----- #861: progress as the simulation advances ----------------------------------------------


def _recording(harness, total=122, decide="at_close"):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._symbols, algorithm._last_bars, algorithm._orders, algorithm._sessions = {}, {}, {}, []
    algorithm.Portfolio = types.SimpleNamespace(Cash=100.0, TotalPortfolioValue=100.0, TotalFees=0.0)
    algorithm._total_sessions, algorithm._decide_mode = total, decide
    return algorithm


def test_each_recorded_session_rewrites_the_progress_the_worker_reads(harness, tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "RESULTS_DIR", tmp_path)
    algorithm = _recording(harness)
    progress = tmp_path / harness.PROGRESS_ARTIFACT

    for day in (2, 3):
        algorithm.Time = datetime(2025, 1, day, 16, 0)
        algorithm._record_session()
        assert json.loads(progress.read_text()) == {
            "kind": "sigmarail.v3.progress", "version": 1, "session": f"2025-01-0{day}",
            "sessions_done": day - 1, "sessions_total": 122, "decide": "at_close"}
    assert sorted(p.name for p in tmp_path.iterdir()) == [harness.PROGRESS_ARTIFACT]  # no partial file left

    # At the close the session is recorded again after its fills: the same count, no rewrite.
    progress.write_text("kept")
    algorithm._rerecord_session()
    assert progress.read_text() == "kept" and len(algorithm._sessions) == 2


def test_no_progress_is_written_outside_lean(harness, tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "RESULTS_DIR", tmp_path / "absent")
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path)
    algorithm = _recording(harness)
    algorithm.Time = datetime(2025, 1, 2, 16, 0)
    algorithm._record_session()
    assert len(algorithm._sessions) == 1 and not any(tmp_path.iterdir())
