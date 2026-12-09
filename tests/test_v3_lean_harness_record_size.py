"""A run whose session record would exceed the supported size stops early (#206, #208).

The harness counts every part of the record as it records it, projects the record's size once
enough sessions are recorded, and stops the run before LEAN finishes. The partial artifact
states the limit.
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
    stub.OrderStatus = types.SimpleNamespace(New=0, Submitted=1, UpdateSubmitted=2, CancelPending=3,
                                             PartiallyFilled=4, Filled=5, Canceled=6, Invalid=7)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _place_order(algorithm, order_id, events):
    """An order and its fill events, recorded as LEAN reports them: a high-turnover run's orders."""
    algorithm._orders[order_id] = {
        "order_id": order_id, "symbol": "AAA", "quantity": events, "order_type": "moo", "tag": "v3:p1",
        "setup": None, "submitted_for": "2025-06-02", "status": "pending", "fill_price": None,
        "fill_quantity": 0, "fees": 0.0, "events": []}
    algorithm._count_record_bytes(algorithm._orders[order_id])
    fee = types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.01))
    for _ in range(events):
        algorithm.OnOrderEvent(types.SimpleNamespace(
            OrderId=order_id, Symbol="sym-AAA", Status=4, OrderFee=fee, FillQuantity=1, FillPrice=20.0,
            Message="x" * 120))


def _algorithm(harness, tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(harness, "Path", lambda p: tmp_path / "absent" if p == "/Results" else harness.Path(p))
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._decide_mode = "before_open"  # Initialize sets it from the document's schedule
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    hours = types.SimpleNamespace(GetPreviousTradingDay=lambda t: datetime(2025, 6, 3, 0, 0),
                                  GetNextMarketOpen=lambda t, extended: datetime(2025, 6, 3, 9, 30))
    algorithm._anchor = "SPY"
    exchange = types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))
    algorithm.Securities = {"SPY": exchange, "sym-AAA": exchange}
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
    algorithm._orders = {}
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
    # The decisions and slot records alone project to about 5 MB. The orders' events, counted
    # as LEAN reports them (about 11 MB after 20 sessions), project the record past 200 MB.
    for order_id in range(1, 201):
        _place_order(algorithm, order_id, events=200)

    with pytest.raises(RuntimeError, match="above the supported 200 MB"):
        algorithm._decide_session_or_record_failure()

    artifact = json.loads((tmp_path / harness.SESSIONS_ARTIFACT).read_text())
    assert artifact["failure"]["session"] == "2025-06-04"
    assert "the session record is projected at" in artifact["failure"]["error"]
    assert "above the supported 200 MB; narrow the universe or shorten the period" in artifact["failure"]["error"]
    assert len(artifact["decisions"]) == 20  # the partial record keeps the decisions so far


def test_each_order_event_is_counted_as_it_is_recorded(harness, tmp_path, monkeypatch):
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    before = algorithm._record_bytes

    _place_order(algorithm, 1, events=3)

    order = algorithm._orders[1]
    assert len(order["events"]) == 3
    counted = algorithm._record_bytes - before
    stored = len(json.dumps(order, separators=(",", ":")))
    # Status, fill and fee fields change in place by a few bytes; the events are the growth.
    assert abs(counted - stored) < 100


def test_a_run_without_heavy_orders_is_decided(harness, tmp_path, monkeypatch):
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    _place_order(algorithm, 1, events=200)

    algorithm._decide_session_or_record_failure()

    assert len(algorithm._decisions) == 20
    assert not (tmp_path / harness.SESSIONS_ARTIFACT).exists()


def test_the_record_carries_the_captures_classification_totals(harness):
    """ADR 0047 rule 4: the report states the share of Universe rows read without a
    point-in-time classification; the harness sums the capture's per-date counts."""
    counts = {"2025-01-02": {"rows": 30, "not_pit": 30}, "2025-01-03": {"rows": 20, "not_pit": 5}}
    assert harness._classification_totals({"classification": counts}) == {"rows": 50, "not_pit": 35}
    # A capture made before the counts carries none.
    assert harness._classification_totals({"members": {}}) is None
