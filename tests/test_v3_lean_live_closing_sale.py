"""Live, a sale that closes a position waits for the broker to confirm its stop's cancel (ADR 0028 rule 6).

#807: a market exit and a stop whose cancel was still pending both filled at the open. Live, the
sale is held, the cancel is requested, and the sale is sent on the confirmed cancel. If the stop
fills first there is no sale (``stop_filled_first``). With no confirmed cancel by 09:25 ET the
sale isn't sent (``cancel_unconfirmed``) and, if the cancel confirms later, the stop is placed
again (ADR 0099, amended). ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import types
from datetime import date

import pytest

from sigmarail_lab.v3.decision import Bar, OrderIntent
from tests.test_v3_lean_harness_unpriced import PREVIOUS, _algorithm, harness  # noqa: F401

EXIT = OrderIntent("AAA", -10, "moo", "v3:exit")


def _ticket(order_id):
    return types.SimpleNamespace(OrderId=order_id, Status=1)


@pytest.fixture
def live(harness):  # noqa: F811
    bars = {"AAA": Bar(PREVIOUS, 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars, decide=lambda context: [EXIT], tickets=[_ticket(21), _ticket(22)])
    algorithm.LiveMode = True
    algorithm._orders[7] = {"order_id": 7, "symbol": "AAA", "quantity": -10, "order_type": harness.PROTECTIVE_STOP,
                            "status": "pending", "stop": 45.0, "events": [], "submitted_for": "2025-06-03",
                            "tag": "v3:attach_stop:3", "fill_price": None, "fill_quantity": 0, "fees": 0.0}
    algorithm._protective = {"AAA": 7}
    algorithm._protection_restored = True
    algorithm._runtime = types.SimpleNamespace(
        book=types.SimpleNamespace(positions={"AAA": types.SimpleNamespace(stop=45.0)}, orders={}), records=[])
    algorithm.canceled = []
    algorithm.Transactions = types.SimpleNamespace(
        CancelOrder=lambda order_id, tag: algorithm.canceled.append(order_id), GetOpenOrders=lambda: [],
        GetOrderById=lambda order_id: None)
    algorithm.stops = []
    algorithm.StopMarketOrder = lambda symbol, quantity, stop, asynchronous, tag: (
        algorithm.stops.append((symbol, quantity, stop)) or _ticket(30))
    algorithm._count_record_bytes = lambda *items: None
    return harness, algorithm


def _event(harness, order_id, status, quantity=0, symbol="sym-AAA"):
    return types.SimpleNamespace(OrderId=order_id, Symbol=symbol, Status=status, FillQuantity=quantity,
                                 FillPrice=45.0 if quantity else 0.0, Message="",
                                 OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)))


def _trace(algorithm):
    (trace,) = algorithm._decisions[0]["held_for_cancel"]
    return trace


def test_the_sale_waits_for_the_confirmed_cancel(live):
    harness, algorithm = live
    algorithm._decide_session()

    assert algorithm.canceled == [7]
    assert algorithm._decisions[0]["order_ids"] == []  # nothing sent yet
    assert _trace(algorithm)["outcome"] == "waiting"

    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))

    assert algorithm._decisions[0]["order_ids"] == [21]
    assert algorithm._orders[21]["quantity"] == -10 and algorithm._orders[21]["order_type"] == "moo"
    assert _trace(algorithm) == {"symbol": "AAA", "stop_order_id": 7, "tag": "v3:exit", "outcome": "sent",
                                 "order_id": 21}


def test_a_stop_that_fills_first_means_no_sale(live):
    harness, algorithm = live
    algorithm._decide_session()

    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Filled, quantity=-10))

    assert algorithm._decisions[0]["order_ids"] == [] and 21 not in algorithm._orders
    assert _trace(algorithm)["outcome"] == "stop_filled_first"


def test_no_confirmation_by_the_deadline_keeps_the_stop_and_places_it_again_if_the_cancel_confirms_late(live):
    harness, algorithm = live
    algorithm._decide_session()

    algorithm._expire_held_sales()  # 09:25 ET

    assert _trace(algorithm)["outcome"] == "cancel_unconfirmed"
    assert algorithm._protective == {"AAA": 7}  # it still guards the position

    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))

    assert algorithm._decisions[0]["order_ids"] == []  # no sale after the deadline
    assert algorithm.stops == [("sym-AAA", -10, 45.0)]  # the position is never left unprotected
    assert algorithm._protective == {"AAA": 30} and algorithm._orders[30]["restored"] == "cancel_unconfirmed"


def test_a_sent_sale_that_is_rejected_gets_the_stop_back_at_once(live):
    harness, algorithm = live
    algorithm._decide_session()
    algorithm.OnOrderEvent(_event(harness, 7, harness.OrderStatus.Canceled))

    algorithm.OnOrderEvent(_event(harness, 21, harness.OrderStatus.Invalid))

    assert algorithm.stops == [("sym-AAA", -10, 45.0)] and algorithm._protective == {"AAA": 30}


def test_a_partial_sale_keeps_the_stop_and_sends_at_once(live):
    harness, algorithm = live
    partial = OrderIntent("AAA", -4, "moo", "v3:trim")
    algorithm._decide = lambda context: [partial]
    resized = []
    algorithm._update_stop = lambda order_id, quantity, stop: resized.append((order_id, quantity, stop))

    algorithm._decide_session()

    assert algorithm.canceled == [] and algorithm._decisions[0]["order_ids"] == [21]
    assert resized == [(7, -6, 45.0)]  # the stop covers what the sale leaves
    assert "held_for_cancel" not in algorithm._decisions[0]


def test_a_backtest_sends_the_closing_sale_and_cancels_the_stop_at_once(live):
    harness, algorithm = live
    algorithm.LiveMode = False

    algorithm._decide_session()

    assert algorithm._decisions[0]["order_ids"] == [21] and algorithm.canceled == [7]
