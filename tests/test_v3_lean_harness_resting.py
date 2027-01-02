"""The LEAN harness's resting orders (ADR 0028), with ``AlgorithmImports`` stubbed.

Placement by order kind, expiry before the next decision, the fill judgments the fill model
makes on a daily bar, and the protective stop kept at the position's stop and quantity. The
LEAN side (orders, fill model callbacks) runs in lean-smoke.
"""

from __future__ import annotations

import importlib
import sys
import types
from datetime import date, datetime

import pytest

from sigmarail_lab.v3.decision import OrderIntent
from sigmarail_lab.v3.fills import DailyBar


@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")

    class _Base:
        def __init__(self, *args, **kwargs):
            pass

    class _Fields:
        Quantity = None
        StopPrice = None

    stub.QCAlgorithm = _Base
    stub.FeeModel = _Base
    stub.UpdateOrderFields = _Fields
    stub.OrderStatus = types.SimpleNamespace(New=0, Submitted=1, UpdateSubmitted=2, CancelPending=3,
                                             PartiallyFilled=4, Filled=5, Canceled=6, Invalid=7)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus", "UpdateOrderFields"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


class _Transactions:
    def __init__(self):
        self.canceled, self.updates = [], []

    def CancelOrder(self, order_id, tag):
        self.canceled.append((order_id, tag))

    def GetOrderTicket(self, order_id):
        return types.SimpleNamespace(Update=lambda fields: self.updates.append((order_id, fields.Quantity, fields.StopPrice)))


def _algorithm(harness):
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._orders, algorithm._protective = {}, {}
    algorithm._symbols = {"AAA": "sym-AAA"}
    algorithm.Transactions = _Transactions()
    algorithm.Portfolio = {"sym-AAA": types.SimpleNamespace(Quantity=100)}
    placed = []
    for name in ("MarketOnOpenOrder", "LimitOrder", "StopMarketOrder", "StopLimitOrder"):
        setattr(algorithm, name, lambda *args, _n=name: placed.append((_n, args)) or types.SimpleNamespace(OrderId=len(placed)))
    algorithm.placed = placed
    return algorithm


def _record(order_id, order_type, quantity, status="pending", session="2025-06-03", **prices):
    return {"order_id": order_id, "symbol": "AAA", "quantity": quantity, "order_type": order_type, "tag": "",
            "setup": None, "submitted_for": session, "status": status, "fill_price": None, "fill_quantity": 0,
            "fees": 0.0, "events": [], **prices}


def test_each_intent_kind_is_placed_as_its_lean_order(harness):
    algorithm = _algorithm(harness)
    for intent in (OrderIntent("AAA", 10, "moo"), OrderIntent("AAA", 10, "limit_day", limit=98.0),
                   OrderIntent("AAA", 10, "stop_day", stop=102.0),
                   OrderIntent("AAA", 10, "stop_limit_day", stop=102.0, limit=103.0)):
        algorithm._place("sym-AAA", intent)
    assert [(name, args[2:4]) for name, args in algorithm.placed] == [
        ("MarketOnOpenOrder", (False, "")), ("LimitOrder", (98.0, False)), ("StopMarketOrder", (102.0, False)),
        ("StopLimitOrder", (102.0, 103.0))]


def test_a_day_order_from_an_earlier_session_expires_before_the_next_decision(harness):
    algorithm = _algorithm(harness)
    algorithm._orders = {1: _record(1, "stop_day", 10, stop=102.0), 2: _record(2, "moo", 10),
                         3: _record(3, "limit_day", 10, session="2025-06-04", limit=98.0),
                         4: _record(4, "limit_day", 10, status="partially_filled", limit=98.0)}
    algorithm._expire_day_orders(date(2025, 6, 4))
    assert [order_id for order_id, _ in algorithm.Transactions.canceled] == [1, 4]
    assert algorithm._orders[1]["expired"] and algorithm._orders[1]["status"] == "canceled"
    assert "expired" not in algorithm._orders[3] and algorithm._orders[2]["status"] == "pending"


@pytest.mark.parametrize(("paper", "cancels"), [(False, [21, 21]), (True, [21])])
def test_a_part_that_fills_after_the_cancel_is_cancelled_again_with_real_money(harness, paper, cancels):
    algorithm = _algorithm(harness)
    algorithm._paper = paper
    if paper:
        algorithm._note_expiring = lambda record: None  # the alert has its own tests
    algorithm._orders = {21: _record(21, "limit_day", 10, limit=98.0)}
    algorithm._expire_day_orders(date(2025, 6, 4))
    algorithm._orders[21].update(status="partially_filled", fill_quantity=4)
    algorithm._expire_day_orders(date(2025, 6, 5))
    assert [order_id for order_id, _ in algorithm.Transactions.canceled] == cancels


def test_protective_stops_are_not_the_targets_orders(harness):
    algorithm = _algorithm(harness)
    algorithm._orders = {1: _record(1, "stop_day", 10), 2: _record(2, harness.PROTECTIVE_STOP, -10)}
    assert [o.order_id for o in algorithm._order_log().pending()] == [1]


BAR = DailyBar(100, 106, 94, 99)


def _order(quantity, stop=None, limit=None):
    return types.SimpleNamespace(Quantity=quantity, StopPrice=stop, LimitPrice=limit)


def test_the_fill_model_judges_each_kind_by_rule_4(harness):
    algorithm = _algorithm(harness)
    judge = lambda record, order: algorithm._judge(record, order, "2025-06-04", BAR)  # noqa: E731
    assert judge(_record(1, "stop_day", 10), _order(10, stop=102.0)).price == 102.0
    assert judge(_record(1, "stop_limit_day", 10), _order(10, stop=102.0, limit=103.0)).price == 102.0
    assert algorithm._judge(_record(1, "stop_limit_day", 10), _order(10, stop=102.0, limit=103.0), "2025-06-04",
                            DailyBar(104, 106, 103.5, 105)) is None  # gapped above the limit
    assert judge(_record(1, "limit_day", 10), _order(10, limit=95.0)).price == 95.0
    assert judge(_record(1, "limit_day", -10), _order(-10, limit=105.0)).price == 105.0


def test_a_protective_stop_and_a_sell_limit_on_one_bar_assume_the_stop(harness):
    algorithm = _algorithm(harness)
    algorithm._orders = {1: _record(1, "limit_day", -100, limit=105.0),
                         2: _record(2, harness.PROTECTIVE_STOP, -100, stop=95.0, entry_session="2025-06-02")}
    algorithm._protective = {"AAA": 2}
    stop = algorithm._judge(algorithm._orders[2], _order(-100, stop=95.0), "2025-06-04", BAR)
    limit = algorithm._judge(algorithm._orders[1], _order(-100, limit=105.0), "2025-06-04", BAR)
    assert (stop.price, stop.assumed, limit) == (95.0, True, None)


def test_the_entry_bar_decides_a_protective_stop_first(harness):
    algorithm = _algorithm(harness)
    entry_fill = {"price": 96.0, "assumed": True, "reason": "unknown"}
    record = _record(2, harness.PROTECTIVE_STOP, -100, stop=96.0, entry_session="2025-06-03", entry_bar_fill=entry_fill)
    # Were it first offered with a later bar, that bar would not reprice it.
    fill = algorithm._judge(record, _order(-100, stop=96.0), "2025-06-04", DailyBar(99, 101, 98, 100))
    assert (fill.price, fill.assumed) == (96.0, True) and record["entry_bar_done"]
    # Without one, the entry bar fills nothing and later bars are ordinary sell stops.
    quiet = _record(3, harness.PROTECTIVE_STOP, -100, stop=96.0, entry_session="2025-06-03", entry_bar_fill=None)
    assert algorithm._judge(quiet, _order(-100, stop=96.0), "2025-06-03", BAR) is None
    assert algorithm._judge(quiet, _order(-100, stop=96.0), "2025-06-04", BAR).price == 96.0


def test_the_protective_stop_follows_the_position_and_closes_with_it(harness):
    algorithm = _algorithm(harness)
    algorithm._orders = {7: _record(7, harness.PROTECTIVE_STOP, -100, stop=92.0)}
    algorithm._protective = {"AAA": 7}
    position = types.SimpleNamespace(stop=95.0)
    algorithm._runtime = types.SimpleNamespace(book=types.SimpleNamespace(positions={"AAA": position}))
    # Risk raised the stop and this decision trims 40 shares.
    algorithm._sync_protective_stops([OrderIntent("AAA", -40, "moo")])
    assert algorithm.Transactions.updates == [(7, -60, 95.0)]
    # A full exit cancels it.
    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "moo")])
    assert algorithm.Transactions.canceled[-1][0] == 7 and "AAA" not in algorithm._protective


def _held_with_stop(harness, stop=95.0):
    """100 AAA held with its attached stop resting at ``stop`` (order 7)."""
    algorithm = _algorithm(harness)
    algorithm._orders = {7: _record(7, harness.PROTECTIVE_STOP, -100, stop=stop, entry_order_id=3)}
    algorithm._protective = {"AAA": 7}
    algorithm._runtime = types.SimpleNamespace(book=types.SimpleNamespace(
        positions={"AAA": types.SimpleNamespace(stop=stop, stop_attached=True)}))
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm._count_record_bytes = lambda *items: None
    return algorithm


def test_a_full_exit_by_a_day_sell_limit_keeps_the_attached_stop(harness):
    """#763 (ADR 0028 rule 3): the limit may not fill, so the stop keeps protecting the position."""
    algorithm = _held_with_stop(harness)
    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "limit_day", limit=110.0)])
    assert algorithm.Transactions.canceled == [] and algorithm.Transactions.updates == []
    assert algorithm._protective == {"AAA": 7} and algorithm._orders[7]["status"] == "pending"
    # The limit didn't fill and expired; the next session's decision places no sale: the stop
    # still rests at the position's stop and full quantity.
    algorithm._sync_protective_stops([])
    assert algorithm._protective == {"AAA": 7} and algorithm.Transactions.canceled == []
    # On a bar that reaches both, only one of them fills (rule 4: the stop is assumed first).
    algorithm._orders[1] = _record(1, "limit_day", -100, limit=105.0)
    stop = algorithm._judge(algorithm._orders[7], _order(-100, stop=95.0), "2025-06-05", BAR)
    limit = algorithm._judge(algorithm._orders[1], _order(-100, limit=105.0), "2025-06-05", BAR)
    assert (stop.price, limit) == (95.0, None)


def test_a_market_sale_and_a_resting_sale_shrink_the_stop_to_what_the_market_sale_leaves(harness):
    algorithm = _held_with_stop(harness)
    algorithm._sync_protective_stops([OrderIntent("AAA", -50, "moo"), OrderIntent("AAA", -50, "limit_day", limit=110.0)])
    assert algorithm.Transactions.updates == [(7, -50, 95.0)] and algorithm.Transactions.canceled == []


def test_a_stop_a_market_sale_canceled_is_placed_again_when_the_position_is_still_held(harness):
    """#763: a full market sale cancels the stop; if it didn't close the position (rejected,
    or not filled), the next decision re-places the stop at the position's stop and quantity."""
    algorithm = _held_with_stop(harness)
    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "moo")])
    assert algorithm.Transactions.canceled[-1][0] == 7 and "AAA" not in algorithm._protective
    # The next decision sells it at the open again: no stop is placed only to be canceled.
    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "moo")])
    assert algorithm.placed == []
    # The one after places none: the 100 shares are still held, so the stop rests again.
    algorithm._sync_protective_stops([])
    assert algorithm.placed == [("StopMarketOrder", ("sym-AAA", -100, 95.0, False, "v3:attach_stop:replaced-AAA"))]
    replaced = algorithm._orders[algorithm._protective["AAA"]]
    assert (replaced["order_type"], replaced["quantity"], replaced["stop"], replaced["restored"],
            replaced["entry_order_id"], replaced["submitted_for"]) == (
        harness.PROTECTIVE_STOP, -100, 95.0, "replaced", 3, "2025-06-04")


def test_a_position_a_market_sale_closed_gets_no_stop_back(harness):
    algorithm = _held_with_stop(harness)
    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "moo")])
    algorithm.Portfolio["sym-AAA"].Quantity = 0
    algorithm._runtime.book.positions.clear()
    algorithm._sync_protective_stops([])
    assert algorithm.placed == [] and algorithm._closed_by_sale == {}


def test_a_limit_that_filled_leaves_no_stop_to_sell_the_next_bar(harness):
    """#763 review: no double sale across bars. The limit sells 100 on D; the next decision
    cancels the stop before D+1, and a stop judged with nothing held fills nothing."""
    algorithm = _held_with_stop(harness)
    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "limit_day", limit=110.0)])
    algorithm.Portfolio["sym-AAA"].Quantity = 0  # the limit filled on D
    held_stop = _resting_stop(harness, algorithm)
    assert (held_stop.Status, held_stop.FillQuantity) == (None, 0)  # nothing held: no fill
    algorithm._runtime.book.positions.clear()
    algorithm._sync_protective_stops([])
    assert algorithm.Transactions.canceled[-1][0] == 7 and "AAA" not in algorithm._protective
    assert algorithm.placed == []


def test_a_stop_never_sells_more_than_is_held(harness):
    algorithm = _held_with_stop(harness)
    algorithm.Portfolio["sym-AAA"].Quantity = 60  # the limit sold 40 of 100 on an earlier bar
    event = _resting_stop(harness, algorithm)
    assert (event.Status, event.FillQuantity, event.FillPrice) == (4, -60, 95.0)  # partially filled


def test_a_partly_filled_limit_shrinks_the_stop_at_the_next_decision(harness):
    algorithm = _held_with_stop(harness)
    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "limit_day", limit=110.0)])
    algorithm.Portfolio["sym-AAA"].Quantity = 60  # 40 of the 100 filled; the rest expired
    algorithm._sync_protective_stops([])
    assert algorithm.Transactions.updates == [(7, -60, 95.0)] and algorithm._protective == {"AAA": 7}


def test_a_full_market_sale_refused_at_submission_leaves_the_stop(harness):
    algorithm = _held_with_stop(harness)
    algorithm._orders[-1] = _record(-1, "moo", -100, status="rejected")
    algorithm._sync_after_placement([(OrderIntent("AAA", -100, "moo"), -1)])
    assert algorithm.Transactions.canceled == [] and algorithm._protective == {"AAA": 7}


def _resting_stop(harness, algorithm):
    """The fill model's event for order 7, the protective stop at 95, on a bar that reaches it."""
    algorithm.UtcTime = "now"
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    harness.OrderFee = types.SimpleNamespace(Zero=0)
    algorithm._orders[7].update(entry_session="2025-06-02", entry_bar_fill=None, submitted_for="2025-06-03")
    order = types.SimpleNamespace(Id=7, Status=1, Quantity=-100, StopPrice=95.0, LimitPrice=None)
    lean_bar = types.SimpleNamespace(EndTime=datetime(2025, 6, 5, 16), Open=100, High=101, Low=94, Close=96)
    slip = types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: 0.0)
    asset = types.SimpleNamespace(Symbol="sym-AAA", GetLastData=lambda: lean_bar, SlippageModel=slip)
    return algorithm._resting_fill(asset, order)


def test_an_order_lean_reported_before_the_decision_recorded_it_keeps_the_intent(harness):
    """LEAN sends the submission event while the order call runs (#235's first LEAN run)."""
    algorithm = _algorithm(harness)
    algorithm._count_record_bytes = lambda *items: None
    early = {"order_id": 1, "symbol": "AAA", "quantity": 476, "order_type": "moo", "status": "pending",
             "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": [{"status": "pending"}]}

    algorithm._orders[1] = dict(early)  # recorded by OnOrderEvent during the order call
    intent = OrderIntent("AAA", 476, "stop_day", stop=105.0, attach_stop=99.75)
    algorithm._record_intent(1, intent, date(2025, 6, 3))
    ticket = types.SimpleNamespace(OrderId=1)
    record = algorithm._orders[ticket.OrderId]
    assert (record["order_type"], record["stop"], record["attach_stop"]) == ("stop_day", 105.0, 99.75)
    assert record["events"] == [{"status": "pending"}]


def test_a_resting_order_is_judged_only_on_a_bar_of_its_session(harness):
    algorithm = _algorithm(harness)
    algorithm._orders = {1: _record(1, "stop_day", 10, session="2025-06-04", stop=102.0)}
    algorithm.UtcTime = "now"
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(Status=None, FillQuantity=0)
    harness.OrderFee = types.SimpleNamespace(Zero=0)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=10, StopPrice=102.0)
    bar = types.SimpleNamespace(EndTime=datetime(2025, 6, 3, 16), Open=100, High=106, Low=99, Close=104)
    asset = types.SimpleNamespace(GetLastData=lambda: bar)
    # The previous session's bar reached 102, but the order rests only for 06-04.
    assert algorithm._resting_fill(asset, order).FillQuantity == 0


def _fill_once(harness, algorithm, record, order, bar, slippage=0.0):
    """One fill-model call for a resting order on a bar of its session."""
    algorithm._orders = {record["order_id"]: record}
    algorithm.UtcTime = "now"
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    harness.OrderFee = types.SimpleNamespace(Zero=0)
    lean_bar = types.SimpleNamespace(EndTime=datetime(2025, 1, 10, 16), Open=bar.open, High=bar.high,
                                     Low=bar.low, Close=bar.close)
    slip = types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: slippage)
    asset = types.SimpleNamespace(GetLastData=lambda: lean_bar, SlippageModel=slip)
    return algorithm._resting_fill(asset, order)


def test_a_gap_open_buy_stop_says_it_filled_at_the_open(harness):
    """#817, YPF on 10 Jan 2025: the stop gapped open and filled at the open, 47.42 × 1.0005."""
    algorithm = _algorithm(harness)
    record = _record(1, "stop_day", 100, session="2025-01-10", stop=47.0)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=100, StopPrice=47.0, LimitPrice=None)
    event = _fill_once(harness, algorithm, record, order, DailyBar(47.42, 48.1, 47.1, 47.9), slippage=47.42 * 0.0005)
    assert event.FillPrice == pytest.approx(47.44371)
    assert event.Message == "SigmaRail fill: the open was at or above the stop, so it filled at the open"


@pytest.mark.parametrize(("bar", "unfilled"), [
    (DailyBar(97, 99.5, 96, 99), {"outcome": "never_triggered", "reason": "the high 99.5 stayed below the stop 100"}),
    (DailyBar(102, 105, 101.5, 104), {"outcome": "gapped_past_limit", "reason": "the open 102 was above the limit 101"}),
])
def test_an_unfilled_stop_limits_record_says_why_from_its_sessions_bar(harness, bar, unfilled):
    """#815: never triggered, or gapped past its limit, as the session's bar shows it."""
    algorithm = _algorithm(harness)
    record = _record(1, "stop_limit_day", 100, session="2025-01-10", stop=100.0, limit=101.0)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=100, StopPrice=100.0, LimitPrice=101.0)
    assert _fill_once(harness, algorithm, record, order, bar).FillQuantity == 0
    assert algorithm._orders[1]["unfilled"] == {"session": "2025-01-10", **unfilled, "open": bar.open,
                                                "high": bar.high, "stop": 100.0, "limit": 101.0}


def test_a_filled_stop_limits_record_has_no_unfilled_reason(harness):
    algorithm = _algorithm(harness)
    record = _record(1, "stop_limit_day", 100, session="2025-01-10", stop=100.0, limit=101.0)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=100, StopPrice=100.0, LimitPrice=101.0)
    assert _fill_once(harness, algorithm, record, order, DailyBar(98, 103, 97, 101)).FillQuantity == 100
    assert "unfilled" not in algorithm._orders[1]


def _take_timed_stops(harness, algorithm):
    """LEAN's submission of a stop with its own time (#1552); each request sent is returned."""
    sent = []
    algorithm.UtcTime = datetime(2025, 6, 3, 20)
    harness.OrderType = types.SimpleNamespace(StopMarket="stop")
    harness.SecurityType = types.SimpleNamespace(Equity="equity")
    harness.SubmitOrderRequest = lambda kind, security, symbol, quantity, stop, limit, time, tag: types.SimpleNamespace(
        OrderId=0, sent=(kind, symbol, quantity, stop, time, tag))
    algorithm.Transactions.SetOrderId = lambda request: setattr(request, "OrderId", 2)
    algorithm.SubmitOrderRequest = lambda request: sent.append(request.sent) or types.SimpleNamespace(
        OrderId=request.OrderId, Status=harness.OrderStatus.Submitted)
    return sent


def _filled_entry(harness, algorithm, order_type, slippage, bar, **prices):
    """Run the fill model on an entry carrying ``attach_stop``, then the fill event's protection."""
    algorithm._orders = {1: _record(1, order_type, 100, attach_stop=96.0, **prices)}
    _take_timed_stops(harness, algorithm)
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    harness.OrderFee = types.SimpleNamespace(Zero=0)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=100, StopPrice=prices.get("stop"),
                                  LimitPrice=prices.get("limit"))
    lean_bar = types.SimpleNamespace(EndTime=datetime(2025, 6, 3, 16), Open=bar.open, High=bar.high,
                                     Low=bar.low, Close=bar.close)
    slip = types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: slippage)
    asset = types.SimpleNamespace(GetLastData=lambda: lean_bar, SlippageModel=slip)
    algorithm.Securities = {"sym-AAA": asset}
    algorithm._count_record_bytes = lambda *items: None
    event = algorithm._resting_fill(asset, order)
    record = algorithm._orders[1]
    record["fill_price"], record["fill_quantity"] = event.FillPrice, event.FillQuantity
    algorithm._protect("AAA", record)
    return event, algorithm._orders[algorithm._protective["AAA"]]["entry_bar_fill"]


@pytest.mark.parametrize("slippage", [0.0, 0.25])
def test_an_entry_filled_at_the_open_judges_its_stop_at_the_open_whatever_the_slippage(harness, slippage):
    """#248: the slipped fill price isn't the open, but the entry still filled at the open (rule 4)."""
    algorithm = _algorithm(harness)
    # A stop-limit at 100/103 opens at 101, above the stop: it fills at the open. The bar then
    # falls through the 96 stop and closes above it.
    event, stop_fill = _filled_entry(harness, algorithm, "stop_limit_day", slippage, DailyBar(101, 102, 95, 97),
                                     stop=100.0, limit=103.0)
    assert event.FillPrice == 101.0 + slippage
    assert stop_fill == {"price": 96.0, "assumed": False,
                         "reason": "the entry filled at the open and the low reached the stop"}


def test_a_market_on_open_entry_judges_its_stop_at_the_open(harness):
    algorithm = _algorithm(harness)
    algorithm.Securities = {"sym-AAA": types.SimpleNamespace(GetLastData=lambda: types.SimpleNamespace(
        EndTime=datetime(2025, 6, 3, 16), Open=95.0, High=99.0, Low=94.0, Close=98.0))}
    algorithm._count_record_bytes = lambda *items: None
    # LEAN's market-on-open fill at the 95 open, slipped to 95.25; the 96 stop is above the open.
    record = _record(1, "moo", 100, attach_stop=96.0, fill_price=95.25, fill_quantity=100)
    algorithm._orders = {1: record}
    sent = _take_timed_stops(harness, algorithm)
    algorithm._protect("AAA", record)
    # Timed a second before this step, so LEAN offers it in this step (#1552).
    assert sent == [("stop", "sym-AAA", -100, 96.0, datetime(2025, 6, 3, 19, 59, 59), "v3:attach_stop:1")]
    assert algorithm.placed == []
    stop_fill = algorithm._orders[algorithm._protective["AAA"]]["entry_bar_fill"]
    assert (stop_fill["price"], stop_fill["assumed"]) == (95.0, False)


def test_an_entry_during_the_session_still_assumes_its_stop(harness):
    algorithm = _algorithm(harness)
    _, stop_fill = _filled_entry(harness, algorithm, "stop_day", 0.25, DailyBar(98, 102, 95, 97), stop=100.0)
    assert (stop_fill["price"], stop_fill["assumed"]) == (96.0, True)


def test_a_limit_entry_during_the_session_records_its_stop_as_a_known_fill(harness):
    """ADR 0028 rule 4 (amended, #818): the protection reads the entry's order type."""
    algorithm = _algorithm(harness)
    event, stop_fill = _filled_entry(harness, algorithm, "limit_day", 0.0, DailyBar(98, 102, 95, 97), limit=97.0)
    assert event.FillPrice == 97.0
    assert (stop_fill["price"], stop_fill["assumed"]) == (96.0, False)


# --- after a live restart (#224 review, round 2) -----------------------------------------------


def _restored(harness, broker_open=()):
    """A live process after a restart. Live, the stops are kept by the per-ticker protection
    (``sigmarail_lab.v3.live_protection``; #896 redesign), not by the backtest's stop sync."""
    algorithm = _algorithm(harness)
    algorithm.LiveMode = True
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm.Transactions.GetOpenOrders = lambda: list(broker_open)
    position = types.SimpleNamespace(stop=95.0, stop_attached=True)
    algorithm._runtime = types.SimpleNamespace(book=types.SimpleNamespace(positions={"AAA": position}, orders={}))
    return algorithm


def test_a_position_that_filled_while_down_gets_its_stop_at_the_first_pass(harness):
    """The entry filled while no process could place its stop: the first minute places it."""
    algorithm = _restored(harness)
    algorithm._protection_pass()
    ((kind, (symbol, quantity, stop, asynchronous, tag)),) = algorithm.placed
    assert (kind, symbol, quantity, stop, asynchronous) == ("StopMarketOrder", "sym-AAA", -100, 95.0, True)
    assert tag.startswith("v3:attach_stop:AAA:")  # its client order id, saved before it is sent
    order_id = algorithm.placed and 1
    assert algorithm._orders[order_id]["order_type"] == harness.PROTECTIVE_STOP
    assert algorithm._orders[order_id]["restored"] == "placed"


def test_a_stop_an_earlier_process_left_is_adopted_not_doubled(harness):
    earlier = types.SimpleNamespace(Id=31, Symbol=types.SimpleNamespace(Value="AAA"), Quantity=-100,
                                    StopPrice=92.0, Tag="v3:attach_stop:12")
    algorithm = _restored(harness, broker_open=[earlier])
    algorithm._protection_pass()
    assert algorithm.placed == [] and algorithm._orders[31]["restored"] == "adopted"
    # It is moved to the state's stop.
    assert algorithm.Transactions.updates == [(31, -100, 95.0)]


def test_a_fill_of_an_earlier_processs_entry_still_places_its_attached_stop(harness):
    """The entry was placed before the restart; its fill event reaches a process with no record."""
    algorithm = _restored(harness)
    pending = types.SimpleNamespace(attach_stop=95.0, pending_quantity=100)
    algorithm._runtime.book.orders = {"AAA": pending}
    algorithm.Transactions.GetOrderById = lambda order_id: types.SimpleNamespace(Quantity=100, Tag="p_entry")
    hours = types.SimpleNamespace(GetNextMarketOpen=lambda t, extended: datetime(2025, 6, 4, 9, 30))
    algorithm.Securities = {"sym-AAA": types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))}
    event = types.SimpleNamespace(
        OrderId=12, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=100, FillPrice=100.0,
        OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=1.0)), Message="")
    algorithm._ticker_of = lambda symbol: "AAA"
    algorithm.OnOrderEvent(event)
    ((kind, (symbol, quantity, stop, asynchronous, tag)),) = algorithm.placed
    assert (kind, symbol, quantity, stop, asynchronous) == ("StopMarketOrder", "sym-AAA", -100, 95.0, True)
    assert tag.startswith("v3:attach_stop:AAA:")  # its client order id, saved before it is sent


def _slipped_fill(harness, algorithm, order_type, quantity, slippage, bar, **prices):
    """The fill event the fill model gives a resting order on ``bar``, with version 1 slippage."""
    algorithm._orders = {1: _record(1, order_type, quantity, **prices)}
    algorithm.UtcTime = "now"
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    harness.OrderFee = types.SimpleNamespace(Zero=0)
    order = types.SimpleNamespace(Id=1, Status=1, Quantity=quantity, StopPrice=prices.get("stop"),
                                  LimitPrice=prices.get("limit"))
    lean_bar = types.SimpleNamespace(EndTime=datetime(2025, 6, 3, 16), Open=bar.open, High=bar.high,
                                     Low=bar.low, Close=bar.close)
    slip = types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: slippage)
    asset = types.SimpleNamespace(GetLastData=lambda: lean_bar, SlippageModel=slip)
    return algorithm._resting_fill(asset, order)


@pytest.mark.parametrize(("order_type", "quantity", "bar", "prices", "slippage", "expected"), [
    # A limit buy that opens 0.50 under its 100 limit slips 1.00, but only as far as the limit.
    ("limit_day", 100, DailyBar(99.5, 101, 98, 100), {"limit": 100.0}, 1.0, 100.0),
    # Slippage that stays inside the limit is kept.
    ("limit_day", 100, DailyBar(99.0, 101, 98, 100), {"limit": 100.0}, 0.25, 99.25),
    # A limit sell that opens above its limit gets at least the limit.
    ("limit_day", -100, DailyBar(100.5, 102, 99, 101), {"limit": 100.0}, 1.0, 100.0),
    # A stop-limit filled at a 100.80 open, inside its 101 limit, slips only to the limit.
    ("stop_limit_day", 100, DailyBar(100.8, 102, 99, 101), {"stop": 100.0, "limit": 101.0}, 0.5, 101.0),
    # Stop fills stay uncapped.
    ("stop_day", 100, DailyBar(100.8, 102, 99, 101), {"stop": 100.0}, 0.5, 101.3),
])
def test_version_1_slippage_never_moves_a_limit_fill_past_its_limit(harness, order_type, quantity, bar, prices,
                                                                     slippage, expected):
    """ADR 0087 rules 2, 3 and 6."""
    event = _slipped_fill(harness, _algorithm(harness), order_type, quantity, slippage, bar, **prices)
    assert event.FillPrice == pytest.approx(expected)


def test_a_full_exit_on_a_gap_down_below_the_stop_sells_once(harness):
    """#807: an entry with attach_stop, then a Risk exit at the open decided on a gap-down
    session that opens below the stop. The exit cancels the stop. LEAN may still offer the
    stop to the fill model while the cancel is pending, so the model must not fill it:
    only the exit sells."""
    algorithm = _held_with_stop(harness, stop=95.0)
    algorithm._orders[7].update(entry_session="2025-06-02", entry_bar_fill=None, submitted_for="2025-06-03")
    algorithm.UtcTime = "now"
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    harness.OrderFee = types.SimpleNamespace(Zero=0)
    gap_down = types.SimpleNamespace(EndTime=datetime(2025, 6, 4, 16), Open=90, High=91, Low=88, Close=89)
    slip = types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: 0.0)
    asset = types.SimpleNamespace(Symbol="sym-AAA", GetLastData=lambda: gap_down, SlippageModel=slip)
    stop_order = lambda status: types.SimpleNamespace(Id=7, Status=status, Quantity=-100, StopPrice=95.0,
                                                      LimitPrice=None)
    # Left alone, the stop fills on this bar at the open.
    assert algorithm._resting_fill(asset, stop_order(harness.OrderStatus.Submitted)).FillQuantity == -100

    algorithm._sync_protective_stops([OrderIntent("AAA", -100, "moo")])
    assert algorithm.Transactions.canceled[-1][0] == 7
    # LEAN reports the cancel as pending, which the record reads as pending again.
    algorithm.OnOrderEvent(types.SimpleNamespace(
        OrderId=7, Symbol="sym-AAA", Status=harness.OrderStatus.CancelPending, FillQuantity=0, FillPrice=0.0,
        OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)), Message=""))
    for status in (harness.OrderStatus.CancelPending, harness.OrderStatus.Submitted):
        assert algorithm._resting_fill(asset, stop_order(status)).FillQuantity == 0


def _stop_offered_on_a_gap_down(harness, algorithm, lean_quantity):
    """The fill model's event for order 7, the protective stop at 95, on a bar that opens at 90.
    ``lean_quantity`` is the stop's quantity as LEAN offers it, which a pending update may not
    have changed yet (#807)."""
    algorithm._orders[7].update(entry_session="2025-06-02", entry_bar_fill=None, submitted_for="2025-06-03")
    algorithm.UtcTime = "now"
    harness.OrderEvent = lambda order, time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    harness.OrderFee = types.SimpleNamespace(Zero=0)
    gap_down = types.SimpleNamespace(EndTime=datetime(2025, 6, 4, 16), Open=90, High=91, Low=88, Close=89)
    slip = types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: 0.0)
    asset = types.SimpleNamespace(Symbol="sym-AAA", GetLastData=lambda: gap_down, SlippageModel=slip)
    order = types.SimpleNamespace(Id=7, Status=harness.OrderStatus.Submitted, Quantity=lean_quantity,
                                  StopPrice=95.0, LimitPrice=None)
    return algorithm._resting_fill(asset, order)


def test_a_partial_exit_and_the_stop_never_sell_more_than_is_held(harness):
    """#807 (XPEV): a Risk exit_fraction sells 25 of 100 at the open, and the stop, still at
    100 as LEAN offers it, fills on the same gap-down bar. Together they sell 100."""
    algorithm = _held_with_stop(harness)
    algorithm._record_intent(1, OrderIntent("AAA", -25, "moo"), date(2025, 6, 4))
    algorithm._sync_after_placement([(OrderIntent("AAA", -25, "moo"), 1)])
    assert algorithm.Transactions.updates == [(7, -75, 95.0)]
    # The market sale hasn't filled yet: the stop sells only what it will leave.
    assert _stop_offered_on_a_gap_down(harness, algorithm, -100).FillQuantity == -75
    # The market sale filled first: the stop sells what is held.
    algorithm._orders[1].update(status="filled", fill_quantity=-25)
    algorithm.Portfolio["sym-AAA"].Quantity = 75
    assert _stop_offered_on_a_gap_down(harness, algorithm, -100).FillQuantity == -75


def test_a_resting_sale_leaves_the_stop_at_what_the_market_sales_leave(harness):
    """Rule 4 lets only one of the stop and a sell limit fill in a bar, the stop assumed first,
    so a stop shrunk by the limit would leave the limit's shares unsold and unprotected."""
    algorithm = _held_with_stop(harness)
    algorithm._sync_protective_stops([OrderIntent("AAA", -40, "limit_day", limit=110.0)])
    assert algorithm.Transactions.updates == [] and algorithm._orders[7]["quantity"] == -100
    algorithm._record_intent(1, OrderIntent("AAA", -40, "limit_day", limit=110.0), date(2025, 6, 4))
    assert _stop_offered_on_a_gap_down(harness, algorithm, -100).FillQuantity == -100


@pytest.mark.parametrize("status", ["Canceled", "Invalid"])
def test_a_market_sale_that_does_not_fill_restores_the_stop(harness, status):
    algorithm = _held_with_stop(harness)
    algorithm._record_intent(1, OrderIntent("AAA", -25, "moo"), date(2025, 6, 4))
    algorithm._sync_after_placement([(OrderIntent("AAA", -25, "moo"), 1)])
    assert algorithm.Transactions.updates == [(7, -75, 95.0)]
    algorithm.OnOrderEvent(types.SimpleNamespace(
        OrderId=1, Symbol="sym-AAA", Status=getattr(harness.OrderStatus, status), FillQuantity=0,
        FillPrice=0.0, OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)), Message=""))
    assert algorithm.Transactions.updates[-1] == (7, -100, 95.0)
    assert algorithm._orders[7]["quantity"] == -100


def _event(harness, order_id, status, fill_quantity=0):
    return types.SimpleNamespace(
        OrderId=order_id, Symbol="sym-AAA", Status=getattr(harness.OrderStatus, status), FillQuantity=fill_quantity,
        FillPrice=0.0, OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)), Message="")


def test_live_an_earlier_processs_stop_whose_event_comes_first_is_recorded_as_a_stop(harness):
    """Live, an event for a protective stop this process has no record of is adopted as the stop
    it is (its tag says so), never taken for a sale (#824 review, #896 redesign)."""
    algorithm = _held_with_stop(harness)
    algorithm.LiveMode = True
    del algorithm._orders[7]
    algorithm.Transactions.GetOpenOrders = lambda: []
    algorithm.Transactions.GetOrderById = lambda order_id: types.SimpleNamespace(
        Quantity=-100, Tag="v3:attach_stop:3", StopPrice=95.0)
    algorithm._ticker_of = lambda symbol: "AAA"
    algorithm.OnOrderEvent(_event(harness, 7, "Submitted"))
    assert algorithm._orders[7]["order_type"] == harness.PROTECTIVE_STOP and algorithm._orders[7]["stop"] == 95.0
    assert algorithm._pending_sales("AAA") == 0


@pytest.mark.parametrize("live", [False])
def test_a_stop_whose_submission_event_came_first_is_not_its_own_pending_sale(harness, live):
    """#824 review: LEAN reports the stop's submission while StopMarketOrder runs, so
    OnOrderEvent records it first as an unknown sale; _protect then overwrites the record.
    The stop must not count as a pending sale, or a sale that ends unfilled never restores it."""
    algorithm = _held_with_stop(harness)
    algorithm.LiveMode = live
    del algorithm._orders[7]
    algorithm.Transactions.GetOrderById = lambda order_id: types.SimpleNamespace(Quantity=-100, Tag="v3:attach_stop:3")
    algorithm._ticker_of = lambda symbol: "AAA"
    algorithm.OnOrderEvent(_event(harness, 7, "Submitted"))
    algorithm._orders[7] = _record(7, harness.PROTECTIVE_STOP, -100, stop=95.0, entry_order_id=3)  # as _protect does
    assert algorithm._pending_sales("AAA") == 0
    sale = OrderIntent("AAA", -25, "moo" if not live else "limit_day", limit=None if not live else 110.0)
    algorithm._record_intent(1, sale, date(2025, 6, 4))
    algorithm._sync_after_placement([(sale, 1)])
    assert algorithm.Transactions.updates == [(7, -75, 95.0)]
    algorithm.OnOrderEvent(_event(harness, 1, "Canceled"))
    assert algorithm.Transactions.updates[-1] == (7, -100, 95.0)


def test_a_canceled_sale_whose_cancel_is_pending_is_no_longer_a_pending_sale(harness):
    """#824 review, after #811: LEAN reports our cancel as CancelPending, which the record reads
    as "pending" again. Only ``cancel_requested`` keeps the cancelled sale out of the stop's cap.
    A fill limit (ADR 0046 rule 4) let a market sale of 25 sell 10; its rest expires."""
    algorithm = _held_with_stop(harness)
    algorithm._expression_costs = lambda: True
    sale = OrderIntent("AAA", -25, "moo")
    algorithm._record_intent(1, sale, date(2025, 6, 3))
    algorithm._sync_after_placement([(sale, 1)])
    assert algorithm.Transactions.updates == [(7, -75, 95.0)]
    algorithm._orders[1].update(status="partially_filled", fill_quantity=-10)
    algorithm.Portfolio["sym-AAA"].Quantity = 90
    assert algorithm._pending_sales("AAA") == 15
    algorithm._expire_day_orders(date(2025, 6, 4))
    algorithm.OnOrderEvent(_event(harness, 1, "CancelPending"))
    assert algorithm._orders[1]["status"] == "pending" and algorithm._orders[1]["cancel_requested"]
    assert algorithm._pending_sales("AAA") == 0
    assert _stop_offered_on_a_gap_down(harness, algorithm, -100).FillQuantity == -90
    algorithm.OnOrderEvent(_event(harness, 1, "Canceled"))
    assert algorithm.Transactions.updates[-1] == (7, -90, 95.0)


def _earlier_processs_entry_filled(harness, bar):
    """A fill of an entry an earlier process placed (#224): no record, so no known order type."""
    algorithm = _restored(harness)
    algorithm._runtime.book.orders = {"AAA": types.SimpleNamespace(attach_stop=96.0, pending_quantity=100)}
    algorithm.Transactions.GetOrderById = lambda order_id: types.SimpleNamespace(Quantity=100, Tag="p_entry")
    lean_bar = types.SimpleNamespace(EndTime=datetime(2025, 6, 3, 16), Open=bar.open, High=bar.high,
                                     Low=bar.low, Close=bar.close)
    algorithm.Securities = {"sym-AAA": types.SimpleNamespace(GetLastData=lambda: lean_bar)}
    algorithm._ticker_of = lambda symbol: "AAA"
    algorithm._count_record_bytes = lambda *items: None
    algorithm.Time = datetime(2025, 6, 3, 16, 0)
    event = _event(harness, 12, "Filled", fill_quantity=100)
    event.FillPrice = 98.0
    algorithm.OnOrderEvent(event)
    return algorithm


def test_an_order_with_no_record_has_no_assumed_type(harness):
    """#824 review: an order this process has no record of isn't taken for a market-on-open
    order. Its type is unknown, so its fill keeps LEAN's processing time, not the open's."""
    algorithm = _earlier_processs_entry_filled(harness, DailyBar(99, 101, 97, 100))
    record = algorithm._orders[12]
    assert record["order_type"] is None
    assert record["events"][-1]["time"] == record["events"][-1]["processed_at"] == "2025-06-03T16:00:00"


def test_live_the_stop_of_an_entry_of_unknown_type_is_placed_at_its_attached_stop(harness):
    """Live, the broker fills the stop: no fill model judges it on the entry's bar (rule 4 is
    the backtest's). The earlier process's entry gets its attached stop for the shares held."""
    algorithm = _earlier_processs_entry_filled(harness, DailyBar(99, 101, 95, 99))
    ((kind, (symbol, quantity, stop, asynchronous, tag)),) = algorithm.placed
    assert (kind, symbol, quantity, stop, asynchronous) == ("StopMarketOrder", "sym-AAA", -100, 96.0, True)
    assert tag.startswith("v3:attach_stop:AAA:")  # its client order id, saved before it is sent
    assert algorithm._orders[1]["entry_bar_fill"] is None


def test_a_broker_order_with_no_record_has_no_assumed_type(harness):
    earlier = types.SimpleNamespace(Id=40, Symbol=types.SimpleNamespace(Value="AAA"), Quantity=-30,
                                    Tag="p_exit", Time=datetime(2025, 6, 3, 9, 0))
    algorithm = _restored(harness, broker_open=[earlier])
    (state,) = algorithm._broker_open_orders()
    assert (state.order_id, state.quantity, state.order_type) == (40, -30, None)
