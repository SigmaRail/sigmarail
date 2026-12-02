"""A run whose session record would exceed the supported size stops early (#206).

The harness projects the record's size once enough sessions are recorded, counting every part
it writes, and stops the run before LEAN finishes. The partial artifact states the limit.
``AlgorithmImports`` is stubbed: the decision and the failure wrapper run here.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from datetime import date, datetime

import pytest

from sigmarail_lab.v3.decision import Bar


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


def _order(order_id):
    """An order with many events, as a high-turnover run accumulates (about 45 KB)."""
    event = {"time": "2025-06-03T09:30:00", "processed_at": "2025-06-03T16:00:00", "status": "partially_filled",
             "fill_price": 20.0, "fill_quantity": 1, "fee": 0.01, "message": "x" * 120}
    return {"order_id": order_id, "symbol": "AAA", "quantity": 200, "order_type": "moo", "tag": "v3:p1",
            "setup": None, "submitted_for": "2025-06-02", "status": "filled", "fill_price": 20.0,
            "fill_quantity": 200, "fees": 2.0, "events": [event] * 200}


def _algorithm(harness, tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(harness, "Path", lambda p: tmp_path / "absent" if p == "/Results" else harness.Path(p))
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    hours = types.SimpleNamespace(GetPreviousTradingDay=lambda t: datetime(2025, 6, 3, 0, 0))
    algorithm._anchor = "SPY"
    algorithm.Securities = {"SPY": types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))}
    algorithm._symbols = {"AAA": "sym-AAA"}
    holding = types.SimpleNamespace(Quantity=0, AveragePrice=0.0, HoldingsValue=0.0)
    algorithm.Portfolio = type("P", (), {"Cash": 1000.0, "TotalPortfolioValue": 1000.0,
                                         "__getitem__": lambda self, s: holding})()
    algorithm._package = types.SimpleNamespace(
        strategy={}, params={}, hashes={"package": "sha256:x"},
        run_spec=types.SimpleNamespace(to_dict=lambda: {"benchmark": "SPY"}))
    algorithm._runtime = types.SimpleNamespace(records=[])
    algorithm._decide = lambda context: []
    algorithm._last_bars = {"AAA": Bar(date(2025, 6, 3), 20.0, 21.0, 19.0, 20.0, 1e5)}
    algorithm._benchmark = {"symbol": "SPY", "price_basis": "raw", "closes": [], "corporate_actions": []}
    algorithm._sessions, algorithm._corporate_actions, algorithm._pending_splits = [], [], {}
    algorithm._decided_sessions, algorithm._invalid_orders = set(), 0
    algorithm.Log = algorithm.Debug = lambda message: None
    # 19 sessions already recorded, small ones: 10 KB each.
    algorithm._decisions = [{"session": f"2025-05-{i + 1:02d}", "skipped": False} for i in range(19)]
    algorithm._record_bytes = 19 * 10_000
    algorithm._total_sessions = 500
    return algorithm


def test_orders_count_toward_the_projection_and_the_partial_artifact_states_the_limit(harness, tmp_path, monkeypatch):
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    # The decisions and slot records alone project to about 5 MB. The orders' events (about
    # 9 MB after 20 sessions) project the record past 200 MB.
    algorithm._orders = {n: _order(n) for n in range(1, 201)}

    with pytest.raises(RuntimeError, match="above the supported 200 MB"):
        algorithm._decide_session_or_record_failure()

    artifact = json.loads((tmp_path / harness.SESSIONS_ARTIFACT).read_text())
    assert artifact["failure"]["session"] == "2025-06-04"
    assert "the session record is projected at" in artifact["failure"]["error"]
    assert "above the supported 200 MB; narrow the universe or shorten the period" in artifact["failure"]["error"]
    assert len(artifact["decisions"]) == 20  # the partial record keeps the decisions so far


def test_a_run_without_heavy_orders_is_decided(harness, tmp_path, monkeypatch):
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    algorithm._orders = {1: _order(1)}

    algorithm._decide_session_or_record_failure()

    assert len(algorithm._decisions) == 20
    assert not (tmp_path / harness.SESSIONS_ARTIFACT).exists()
