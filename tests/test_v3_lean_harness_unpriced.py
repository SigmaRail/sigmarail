"""The v3 harness decides a session when only some symbols lack a bar (ADR 0042).

A data date with no bar for any symbol, and no benchmark close, is not loaded: the session is
skipped with an alert (ADR 0015). A holding without a bar is the rules' to handle, so that
session is decided. An order LEAN refuses at submission, such as one for a security that has
never had a price, is recorded with LEAN's reason. ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import importlib
import sys
import types
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from sigmarail_lab.v3.decision import Bar, OrderIntent

SESSION = datetime(2025, 6, 4, 9, 0)
PREVIOUS = date(2025, 6, 3)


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
    stub.UpdateOrderFields = types.SimpleNamespace
    stub.SplitType = types.SimpleNamespace(Warning=0, SplitOccurred=1)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus", "UpdateOrderFields", "SplitType"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    module = importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    monkeypatch.setattr(module, "lean_provider", lambda: None)  # LEAN's engine isn't here
    monkeypatch.setattr(module, "lean_listing_dates", lambda: lambda ticker: None)
    yield module
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _holding(quantity, price):
    return types.SimpleNamespace(Quantity=quantity, AveragePrice=price, HoldingsValue=quantity * price)


def _algorithm(harness, bars, *, benchmark_closes=(), decide=None, tickets=None):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._decide_mode = "before_open"  # Initialize sets it from the document's schedule
    algorithm.Time = SESSION
    # The real clock, told to agree with LEAN's; a test of a late decision sets it apart.
    algorithm._wall_clock = lambda: (
        algorithm.UtcTime.replace(tzinfo=timezone.utc) if getattr(algorithm, "UtcTime", None)
        else algorithm.Time.replace(tzinfo=ZoneInfo("America/New_York")))
    hours = types.SimpleNamespace(GetPreviousTradingDay=lambda t: datetime(2025, 6, 3, 0, 0),
                                  GetNextMarketOpen=lambda t, extended: datetime(t.year, t.month, t.day, 9, 30))
    algorithm._anchor = "SPY"
    algorithm.Securities = {"SPY": types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))}
    algorithm._symbols = {"AAA": "sym-AAA", "SATS": "sym-SATS"}
    holdings = {"sym-AAA": _holding(10, 50.0), "sym-SATS": _holding(0, 0.0)}
    algorithm.Portfolio = type("P", (), {"Cash": 500.0, "TotalPortfolioValue": 1000.0,
                                         "__getitem__": lambda self, s: holdings[s]})()
    algorithm._package = types.SimpleNamespace(strategy={}, params={})
    algorithm._last_bars = bars
    algorithm._benchmark = {"symbol": "SPY", "closes": list(benchmark_closes)}
    algorithm._orders, algorithm._invalid_orders = {}, 0
    algorithm._decisions, algorithm._decided_sessions, algorithm._pending_splits = [], set(), {}
    algorithm.alerts = []
    algorithm.Debug = algorithm.alerts.append
    algorithm.contexts = []
    algorithm._decide = decide or (lambda context: algorithm.contexts.append(context) or [])
    algorithm.MarketOnOpenOrder = lambda symbol, quantity, asynchronous, tag: tickets.pop(0)
    return algorithm


def test_a_data_date_with_no_bars_and_no_benchmark_close_is_skipped_with_an_alert(harness):
    stale = Bar(date(2025, 6, 2), 50.0, 51.0, 49.0, 50.0, 1e5)
    algorithm = _algorithm(harness, {"AAA": stale},
                           benchmark_closes=[{"session": "2025-06-02", "close": 590.0}])

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert record["skipped"] is True
    assert record["reason"] == "no completed 2025-06-03 bar for any symbol: data not loaded"
    assert algorithm.alerts == ["SigmaRail v3 alert: session 2025-06-04 skipped, "
                                "no completed 2025-06-03 bar for any symbol: data not loaded"]
    assert algorithm.contexts == []  # no decision


def test_a_session_where_one_holding_lacks_a_bar_is_decided(harness):
    # AAA is held and has no 2025-06-03 bar; SATS has one. The rules see AAA without a price.
    bars = {"AAA": Bar(date(2025, 6, 2), 50.0, 51.0, 49.0, 50.0, 1e5),
            "SATS": Bar(PREVIOUS, 20.0, 21.0, 19.0, 20.0, 1e5)}
    algorithm = _algorithm(harness, bars)

    algorithm._decide_session()

    (record,) = algorithm._decisions
    assert record["skipped"] is False
    assert algorithm.alerts == []
    (context,) = algorithm.contexts
    assert list(context.bars) == ["SATS"]
    assert context.positions["AAA"].quantity == 10


def test_the_benchmark_close_alone_counts_as_data_loaded(harness):
    algorithm = _algorithm(harness, {}, benchmark_closes=[{"session": "2025-06-03", "close": 592.0}])

    algorithm._decide_session()

    assert algorithm._decisions[0]["skipped"] is False
    assert len(algorithm.contexts) == 1


def _refused_ticket():
    response = types.SimpleNamespace(
        ErrorCode="SecurityPriceZero",
        ErrorMessage="SATS: The security does not have an accurate price as it has not yet received a bar of data.")
    return types.SimpleNamespace(OrderId=0, Status=7, SubmitRequest=types.SimpleNamespace(Response=response))


def test_an_order_lean_refuses_at_submission_is_recorded_with_its_reason(harness):
    # ADR 0042 §3: a share target for a symbol that has never had a price is placed. LEAN's
    # pre-order checks refuse it (SecurityPriceZero) before giving it an id; no order event follows.
    intents = [OrderIntent("SATS", 10, "moo", "v3:p1", {"setup": None}),
               OrderIntent("SATS", 5, "moo", "v3:p1", {"setup": None})]
    bars = {"SATS": Bar(PREVIOUS, 20.0, 21.0, 19.0, 20.0, 1e5)}
    algorithm = _algorithm(harness, bars, decide=lambda context: intents,
                           tickets=[_refused_ticket(), _refused_ticket()])

    algorithm._decide_session()

    assert algorithm._decisions[0]["order_ids"] == [-1, -2]  # each refusal keeps its own record
    order = algorithm._orders[-1]
    assert (order["symbol"], order["quantity"], order["status"]) == ("SATS", 10, "rejected")
    (event,) = order["events"]
    assert event["error_code"] == "SecurityPriceZero"
    assert event["message"].startswith("SecurityPriceZero: SATS: The security does not have an accurate price")
    # The runtime sees the latest order for the symbol, rejected, with LEAN's reason.
    states = algorithm._order_log().last_by_symbol()
    assert (states["SATS"].order_id, states["SATS"].status) == (-2, "rejected")
    assert states["SATS"].message.startswith("SecurityPriceZero")


def test_a_full_sale_refused_at_submission_leaves_the_attached_stop(harness):
    """#763 review: the decision syncs protective stops with the orders it placed; a sale LEAN
    refused sells nothing, so the held position keeps its stop."""
    bars = {"AAA": Bar(PREVIOUS, 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars, decide=lambda context: [OrderIntent("AAA", -10, "moo", "v3:exit")],
                           tickets=[_refused_ticket()])
    algorithm._orders[7] = {"order_id": 7, "symbol": "AAA", "quantity": -10, "order_type": harness.PROTECTIVE_STOP,
                            "status": "pending", "submitted_for": "2026-07-10", "stop": 45.0, "events": []}
    algorithm._protective = {"AAA": 7}
    algorithm._runtime = types.SimpleNamespace(
        book=types.SimpleNamespace(positions={"AAA": types.SimpleNamespace(stop=45.0, stop_attached=True)}), records=[])
    canceled = []
    algorithm.Transactions = types.SimpleNamespace(CancelOrder=lambda order_id, tag: canceled.append(order_id))

    algorithm._decide_session()

    assert algorithm._orders[-1]["status"] == "rejected"
    assert canceled == [] and algorithm._protective == {"AAA": 7}
