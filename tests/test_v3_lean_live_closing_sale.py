"""Live, a sale that closes a position waits for the broker to confirm its stop's cancel (ADR 0028 rule 6).

#807: a market exit and a stop whose cancel was still pending both filled at the open. Live, the
sale is held, the cancel is requested, and the sale is sent on the confirmed cancel. If the stop
fills first there is no sale (``stop_filled_first``). With no confirmed cancel by 09:25 ET the sale
isn't sent (``cancel_unconfirmed``) and, if the cancel confirms later, the stop is placed again
(ADR 0099, amended). A trim waits the same way for its stop's confirmed shrink (ADR 0028 rule 6,
as amended for the #896 redesign). The broker is ``tests.v3_fake_broker``; ``AlgorithmImports``
is stubbed.
"""

from __future__ import annotations

import types
from datetime import datetime

import pytest

from sigmarail_lab.v3.decision import Bar, OrderIntent
from tests.test_v3_lean_harness_unpriced import PREVIOUS, _algorithm, harness  # noqa: F401
from tests.v3_fake_broker import FakeBroker

EXIT = OrderIntent("AAA", -10, "moo", "v3:exit")


def _ticket(order_id):
    return types.SimpleNamespace(OrderId=order_id, Status=1)


def _book(stop=45.0):
    return types.SimpleNamespace(book=types.SimpleNamespace(
        positions={"AAA": types.SimpleNamespace(stop=stop, stop_attached=True)}, orders={}), records=[])


@pytest.fixture
def live(harness):  # noqa: F811
    """10 AAA held, guarded by stop 7 at 45; the decision exits it. Sales get ids from 21."""
    bars = {"AAA": Bar(PREVIOUS, 50.0, 51.0, 49.0, 50.0, 1e5)}
    algorithm = _algorithm(harness, bars, decide=lambda context: [EXIT], tickets=[])
    algorithm.LiveMode = True
    algorithm.broker = broker = FakeBroker(algorithm, harness, held={"AAA": 10}, first_id=20)
    broker.rest(7, "AAA", -10, 45.0, "v3:attach_stop:3")
    algorithm._orders[7] = {"order_id": 7, "symbol": "AAA", "quantity": -10, "order_type": harness.PROTECTIVE_STOP,
                            "status": "pending", "stop": 45.0, "events": [], "submitted_for": "2025-06-03",
                            "tag": "v3:attach_stop:3", "fill_price": None, "fill_quantity": 0, "fees": 0.0}
    algorithm._protective = {"AAA": 7}  # the backtest's own bookkeeping
    algorithm._runtime = _book()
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
    broker = algorithm.broker
    algorithm._decide_session()

    assert broker.cancels == [7]
    assert algorithm._decisions[0]["order_ids"] == [] and broker.sales() == []  # nothing sent yet
    assert _trace(algorithm)["outcome"] == "waiting"
    broker.check()

    broker.confirm_cancel(7)

    assert algorithm._decisions[0]["order_ids"] == [21] and broker.sales() == [(21, 10, "moo")]
    assert algorithm._orders[21]["quantity"] == -10 and algorithm._orders[21]["order_type"] == "moo"
    assert _trace(algorithm) == {"symbol": "AAA", "stop_order_id": 7, "tag": "v3:exit", "outcome": "sent",
                                 "order_id": 21}
    assert broker.stops() == []
    broker.check()


def test_a_stop_that_fills_first_means_no_sale(live):
    harness, algorithm = live
    broker = algorithm.broker
    algorithm._decide_session()

    broker.fill(7)

    assert algorithm._decisions[0]["order_ids"] == [] and broker.sales() == []
    assert _trace(algorithm)["outcome"] == "stop_filled_first"
    broker.check()


def test_no_confirmation_by_the_deadline_keeps_the_stop_and_places_it_again_if_the_cancel_confirms_late(live):
    harness, algorithm = live
    broker = algorithm.broker
    algorithm._decide_session()

    algorithm.Time = datetime(2025, 6, 4, 9, 25)
    algorithm._protection_pass()  # 09:25 ET

    assert _trace(algorithm)["outcome"] == "cancel_unconfirmed"
    assert broker.stops() == [(7, 10, 45.0)]  # it still guards the position

    broker.confirm_cancel(7)

    assert algorithm._decisions[0]["order_ids"] == [] and broker.sales() == []  # no sale after the deadline
    ((stop_id, shares, price),) = broker.stops()  # the position is never left unprotected
    assert (shares, price) == (10, 45.0) and algorithm._orders[stop_id]["restored"] == "placed"
    broker.check()


def test_a_sent_sale_that_is_rejected_gets_the_stop_back_at_once(live):
    harness, algorithm = live
    broker = algorithm.broker
    algorithm._decide_session()
    broker.confirm_cancel(7)

    broker.reject(21)

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_a_trim_waits_for_its_stops_confirmed_shrink(live):
    harness, algorithm = live
    broker = algorithm.broker
    algorithm._decide = lambda context: [OrderIntent("AAA", -4, "moo", "v3:trim")]

    algorithm._decide_session()

    # The stop shrinks to what stays (an adopted stop's size is first asserted, then this replaces it).
    assert broker.cancels == [] and broker.updates[-1] == (7, -6, 45.0)
    assert algorithm._decisions[0]["order_ids"] == [] and broker.sales() == []  # not before the broker says so
    assert broker.stops() == [(7, 10, 45.0)]
    broker.check()

    broker.confirm_update(7)

    assert broker.sales() == [(21, 4, "moo")] and broker.stops() == [(7, 6, 45.0)]
    assert _trace(algorithm)["outcome"] == "sent"
    broker.check()


def test_a_backtest_sends_the_closing_sale_and_cancels_the_stop_at_once(live):
    harness, algorithm = live
    algorithm.LiveMode = False

    algorithm._decide_session()

    assert algorithm._decisions[0]["order_ids"] == [21] and algorithm.broker.cancels == [7]
