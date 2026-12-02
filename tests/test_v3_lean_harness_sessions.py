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
    algorithm._runtime = types.SimpleNamespace(records=[{"session": "2025-06-03"}])
    algorithm._decisions, algorithm._sessions, algorithm._corporate_actions = [], [{"session": "2025-06-03"}], []
    algorithm._benchmark = {"symbol": "SPY", "price_basis": "raw", "closes": [], "corporate_actions": []}
    algorithm._orders = {}
    algorithm.Log = lambda message: None

    algorithm._write_sessions_artifact()

    text = (tmp_path / harness.SESSIONS_ARTIFACT).read_text()
    assert "\n" not in text and ": " not in text
    assert json.loads(text)["sessions"] == [{"session": "2025-06-03"}]
