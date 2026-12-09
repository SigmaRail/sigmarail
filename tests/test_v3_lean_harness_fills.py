"""The v3 harness hands each fill since the last decision to the next one (ADR 0091 rule 3).

A closed trade's P&L is its sales minus its buys minus every fee on its fills, so the
runtime gets LEAN's fills at their prices and fees, not only the net position change.
``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import importlib
import sys
import types
from datetime import date, datetime, timedelta

import pytest

from sigmarail_lab.v3.decision import Bar, Fill


@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")

    class _Base:
        def __init__(self, *args, **kwargs):
            pass

    stub.QCAlgorithm = _Base
    stub.FeeModel = _Base
    stub.OrderStatus = types.SimpleNamespace(New=0, Submitted=1, PartiallyFilled=2, Filled=3, Canceled=5,
                                             None_=6, Invalid=7, CancelPending=8, UpdateSubmitted=9)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _algorithm(harness, session):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._decide_mode = "before_open"  # Initialize sets it from the document's schedule
    algorithm.Time = session
    hours = types.SimpleNamespace(GetPreviousTradingDay=lambda t: datetime.combine(t.date() - timedelta(days=1), datetime.min.time()))
    algorithm._anchor = "SPY"
    algorithm.Securities = {"SPY": types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))}
    algorithm._symbols = {"AAA": "sym-AAA"}
    holding = types.SimpleNamespace(Quantity=0, AveragePrice=0.0)
    algorithm.Portfolio = type("P", (), {"Cash": 1000.0, "TotalPortfolioValue": 1000.0,
                                         "__getitem__": lambda self, s: holding})()
    algorithm._package = types.SimpleNamespace(strategy={}, params={})
    algorithm._benchmark = {"symbol": "SPY", "closes": []}
    algorithm._orders, algorithm._invalid_orders = {}, 0
    algorithm._decisions, algorithm._decided_sessions, algorithm._pending_splits = [], set(), {}
    algorithm._fills_since_decision = []
    algorithm.Debug = lambda message: None
    algorithm._count_record_bytes = lambda *items: None
    algorithm.contexts = []
    algorithm._decide = lambda context: algorithm.contexts.append(context) or []
    return algorithm


def _sale_filled(harness, algorithm, order_id, quantity, price, fee):
    algorithm._orders[order_id] = {
        "order_id": order_id, "symbol": "AAA", "quantity": -quantity, "order_type": "limit_day", "tag": "",
        "submitted_for": "2025-06-03", "status": "pending", "fill_price": None, "fill_quantity": 0,
        "fees": 0.0, "events": []}
    algorithm.OnOrderEvent(types.SimpleNamespace(
        OrderId=order_id, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=-quantity,
        FillPrice=price, OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=fee)), Message=""))


def test_the_next_decision_gets_each_fill_at_its_price_and_fee(harness):
    algorithm = _algorithm(harness, datetime(2025, 6, 3, 15, 0))
    _sale_filled(harness, algorithm, 5, 6, 101.5, 0.25)
    _sale_filled(harness, algorithm, 6, 4, 99.0, 0.5)

    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm._last_bars = {"AAA": Bar(date(2025, 6, 3), 100.0, 102.0, 98.0, 99.5, 1e5)}
    algorithm._decide_session()

    (context,) = algorithm.contexts
    assert context.fills == (Fill(5, "AAA", -6, 101.5, 0.25, date(2025, 6, 3)),
                             Fill(6, "AAA", -4, 99.0, 0.5, date(2025, 6, 3)))
    assert algorithm._fills_since_decision == []  # each fill goes to one decision


def test_a_skipped_session_keeps_its_fills_for_the_next_decision(harness):
    algorithm = _algorithm(harness, datetime(2025, 6, 3, 15, 0))
    _sale_filled(harness, algorithm, 5, 6, 101.5, 0.25)

    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm._last_bars = {}  # data not loaded: the session is skipped
    algorithm._decide_session()
    assert algorithm.contexts == []

    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    algorithm._last_bars = {"AAA": Bar(date(2025, 6, 4), 100.0, 102.0, 98.0, 99.5, 1e5)}
    algorithm._decide_session()
    (context,) = algorithm.contexts
    assert context.fills == (Fill(5, "AAA", -6, 101.5, 0.25, date(2025, 6, 3)),)
