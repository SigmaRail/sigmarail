"""#865: fills under version 1 costs record their costs block, as expression costs do (ADR 0046).

Studio's run form states version 1 costs (commission per share with a minimum, slippage in bps).
Their slippage is applied to the fill price; each fill now records it in dollars: the distance
from the price before slippage, times the shares. ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import importlib
import sys
import types
from datetime import datetime

import pytest
from sigmarail_spec.run_costs import parse_run_costs

V1 = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0}


@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")

    class _Base:
        def __init__(self, *args, **kwargs):
            pass

    class _EquityFillModel:
        def MarketOnOpenFill(self, asset, order):
            # LEAN: the open plus the slippage model's amount, in the order's direction.
            slip = asset.SlippageModel.GetSlippageApproximation(asset, order)
            return types.SimpleNamespace(FillQuantity=order.Quantity,
                                         FillPrice=asset.open + slip if order.Quantity > 0 else asset.open - slip)

    stub.QCAlgorithm = _Base
    stub.FeeModel = _Base
    stub.EquityFillModel = _EquityFillModel
    stub.OrderStatus = types.SimpleNamespace(New=0, Submitted=1, UpdateSubmitted=2, CancelPending=3,
                                             PartiallyFilled=4, Filled=5, Canceled=6, Invalid=7)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "EquityFillModel", "OrderStatus"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    module = importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    module.OrderEvent = lambda order, utc_time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    module.OrderFee = types.SimpleNamespace(Zero=0)
    yield module
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _algorithm(harness, costs=V1):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm.UtcTime = "now"
    algorithm._package = types.SimpleNamespace(run_spec=types.SimpleNamespace(costs=parse_run_costs(costs)),
                                               capture={})
    algorithm._orders = {}
    return algorithm


def _asset(open_, slip, bar=None):
    return types.SimpleNamespace(
        open=open_, GetLastData=lambda: bar,
        SlippageModel=types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: slip))


def test_a_market_on_open_fill_records_its_slippage_in_dollars(harness):
    algorithm = _algorithm(harness)
    order = types.SimpleNamespace(Id=1, Quantity=300)
    model = harness._daily_fill_model(algorithm, market=False)
    event = model.MarketOnOpenFill(_asset(50.0, 50.0 * 0.0005), order)
    assert event.FillPrice == pytest.approx(50.025)
    costs = algorithm._fill_costs[1]
    assert costs == {"slippage_bps": pytest.approx(5.0), "slippage": pytest.approx(7.5),
                     "commission": 1.5, "fees": 0.0}


def test_a_sale_at_the_open_records_the_slippage_below_the_open(harness):
    algorithm = _algorithm(harness)
    model = harness._daily_fill_model(algorithm, market=False)
    model.MarketOnOpenFill(_asset(50.0, 0.025), types.SimpleNamespace(Id=2, Quantity=-100))
    assert algorithm._fill_costs[2]["slippage"] == pytest.approx(2.5)
    assert algorithm._fill_costs[2]["commission"] == 1.0  # the $1 minimum


def test_a_market_on_close_fill_records_its_slippage_from_the_decision_close(harness):
    algorithm = _algorithm(harness)
    algorithm._orders = {1: {"order_type": "moc", "decision_close": 100.0, "fill_quantity": 0}}
    order = types.SimpleNamespace(Id=1, Quantity=10, Status=1)
    event = algorithm._close_fill(_asset(99.0, 0.0), order)
    assert event.FillPrice == pytest.approx(100.05)
    assert algorithm._fill_costs[1]["slippage"] == pytest.approx(0.5)


def test_a_resting_stops_gap_fill_records_the_slippage_from_the_open(harness):
    algorithm = _algorithm(harness)
    algorithm._orders = {1: {"order_id": 1, "symbol": "AAA", "order_type": "stop_day", "quantity": 100,
                             "submitted_for": "2025-01-10", "status": "pending", "stop": 47.0}}
    bar = types.SimpleNamespace(EndTime=datetime(2025, 1, 10, 16), Open=47.42, High=48.1, Low=47.1, Close=47.9)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=100, StopPrice=47.0, LimitPrice=None)
    event = algorithm._resting_fill(_asset(None, 0.02371, bar), order)
    assert event.FillPrice == pytest.approx(47.44371)
    assert algorithm._fill_costs[1]["slippage"] == pytest.approx(2.371)


def test_the_fills_order_event_carries_the_costs_block(harness):
    """OnOrderEvent puts the fill's block on its event, as it does for expression costs."""
    algorithm = _algorithm(harness)
    algorithm._orders = {1: {"order_id": 1, "symbol": "AAA", "order_type": "stop_day", "quantity": 100,
                             "submitted_for": "2025-01-10", "status": "pending", "stop": 47.0,
                             "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": []}}
    algorithm.Time = datetime(2025, 1, 10, 16)
    algorithm._count_record_bytes = lambda *items: None
    bar = types.SimpleNamespace(EndTime=datetime(2025, 1, 10, 16), Open=47.42, High=48.1, Low=47.1, Close=47.9)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=100, StopPrice=47.0, LimitPrice=None)
    fill = algorithm._resting_fill(_asset(None, 0.02371, bar), order)
    algorithm.OnOrderEvent(types.SimpleNamespace(
        OrderId=1, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=fill.FillQuantity,
        FillPrice=fill.FillPrice, Message=fill.Message,
        OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=1.0))))
    event = algorithm._orders[1]["events"][-1]
    assert event["fee"] == 1.0
    assert event["costs"] == {"slippage_bps": pytest.approx(5.0), "slippage": pytest.approx(2.371),
                              "commission": 1.0, "fees": 0.0}


def test_expression_costs_keep_their_own_block(harness):
    """ADR 0046 fills are recorded by ``_with_costs``; the version 1 note leaves them alone."""
    algorithm = _algorithm(harness, {"schema_version": 2, "commission": {"type": "lit", "value": 1},
                                     "fees": {"type": "lit", "value": 0},
                                     "slippage_bps": {"type": "lit", "value": 5},
                                     "max_fill_quantity": {"type": "lit", "value": 1_000_000}})
    algorithm._note_stated_slippage(types.SimpleNamespace(Id=1, Quantity=10),
                                    types.SimpleNamespace(FillQuantity=10, FillPrice=100.05), 100.0)
    assert not getattr(algorithm, "_fill_costs", {})


@pytest.mark.parametrize("open_, fill, slippage", [
    (49.90, 49.925, 2.5),   # the whole slippage, below the limit
    (49.98, 50.0, 2.0),     # capped at the limit: only the part the cap left is charged (#865)
])
def test_a_limit_fill_records_the_slippage_left_after_the_limit_cap(harness, open_, fill, slippage):
    algorithm = _algorithm(harness)
    algorithm._orders = {1: {"order_id": 1, "symbol": "AAA", "order_type": "limit_day", "quantity": 100,
                             "submitted_for": "2025-01-10", "status": "pending", "limit": 50.0}}
    bar = types.SimpleNamespace(EndTime=datetime(2025, 1, 10, 16), Open=open_, High=50.4, Low=49.6, Close=50.1)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=100, StopPrice=None, LimitPrice=50.0)
    event = algorithm._resting_fill(_asset(None, 0.025, bar), order)
    assert event.FillPrice == pytest.approx(fill)
    assert algorithm._fill_costs[1]["slippage"] == pytest.approx(slippage)
