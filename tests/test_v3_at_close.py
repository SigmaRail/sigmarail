"""Trade at the close (ADR 0096) in backtests: the decision at D's close on data through D.

The runtime is driven with hand-built decision contexts, and the LEAN harness with
``AlgorithmImports`` stubbed and LEAN's calls made by hand in the order LEAN makes them: D's
bar and its resting-order scan, then the decision at D's close (a scheduled event runs only
once its time is before a slice's), then the next slice's scan with D+1's bar. Lean-smoke runs
the LEAN side.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from datetime import date, datetime, time
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar, DecisionContext, Fill, OrderIntent, Position as BrokerPosition
from sigmarail_lab.v3.runtime import Capture, NotRunnable, StrategyRuntime
from sigmarail_lab.v3.fills import DailyBar

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
# Weeks of December 2024: Mon 2, ..., Fri 6; Mon 9, ...
D = {n: date(2024, 12, n) for n in range(2, 32)}


# ----- the runtime ------------------------------------------------------------------------

def _quiet(doc):
    """The document with rules that never order, so only the broker's facts move the book."""
    doc = json.loads(json.dumps(doc))
    for rule in doc["portfolio"]["rules"]:
        rule["when"] = {"type": "lit", "value": False}
    return doc


def _runtime(doc, days):
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
        "members": {d.isoformat(): [{"ticker": "SPY"}] for d in days},
    })
    return StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)


def _decide(rt, session, through, *, cash=100_000.0, held=None, closes=None, fills=(), splits=None):
    """One decision; ``fills`` are ``(quantity, price, session)`` of SPY."""
    held, closes = held or {}, closes or {}
    return rt.decide(DecisionContext(
        session=session, data_through=through, strategy=rt.doc, params={"target": 0.95},
        cash=cash, equity=cash + sum(q * closes.get(s, a) for s, (q, a) in held.items()),
        bars={s: Bar(through, c, c, c, c, 1e6) for s, c in closes.items()},
        positions={s: BrokerPosition(s, q, a) for s, (q, a) in held.items()},
        open_orders=(), last_orders={}, splits=splits or {},
        fills=tuple(Fill(order_id=i + 1, symbol="SPY", quantity=q, price=p, fee=0.0, session=s)
                    for i, (q, p, s) in enumerate(fills))))


def _read(rt, ns, field):
    return rt.book.namespaces("SPY", max_positions=None)[(ns, field)]


def test_a_market_order_at_the_close_is_a_market_on_close_intent_under_at_close_only():
    """ADR 0096 rule 2: decided at D's close on D's bar, sized at D's close."""
    (intent,) = _decide(_runtime(SPY_DOC, [D[2]]), D[2], D[2], closes={"SPY": 100.0})
    assert (intent.symbol, intent.quantity, intent.order_type) == ("SPY", 950, "moc")
    from sigmarail_lab.v3.runtime import _intent_type
    from sigmarail_spec.rules.effects import Order
    with pytest.raises(NotRunnable, match="before_open"):
        _intent_type("SPY", Order("SPY", "market", "close"), 10, "e1", D[2], decide="before_open")
    with pytest.raises(NotRunnable, match="at_noon"):
        _intent_type("SPY", Order("SPY", "market", "close"), 10, "e1", D[2], decide="at_noon")


def test_week_return_under_at_close_includes_the_week_opening_session():
    """ADR 0096 rule 3 amendment: the data date is inside the decision week, so Monday's
    decision anchors on Friday's close and reads Monday's own return."""
    rt = _runtime(_quiet(SPY_DOC), [D[5], D[6], D[9], D[10]])
    _decide(rt, D[5], D[5], cash=100_000.0)
    _decide(rt, D[6], D[6], cash=100_000.0)
    assert _read(rt, "acct", "week_return") is None  # the run's first calendar week
    _decide(rt, D[9], D[9], cash=101_000.0)
    assert _read(rt, "acct", "week_return") == pytest.approx(101_000.0 / 100_000.0 - 1)
    _decide(rt, D[10], D[10], cash=99_000.0)
    assert _read(rt, "acct", "week_return") == pytest.approx(99_000.0 / 100_000.0 - 1)


def test_a_split_between_d_and_d1_rescales_the_book_but_not_d1s_post_split_prices():
    """ADR 0096 rule 4: the split reaches D+1's decision before D+1's bar, which is already in
    the new share terms. The book from D is rescaled; D+1's close is the mark as it is."""
    rt = _runtime(_quiet(SPY_DOC), [D[2], D[3], D[4]])
    _decide(rt, D[2], D[2], cash=0.0, held={"SPY": (100, 100.0)}, closes={"SPY": 100.0},
            fills=[(100, 100.0, D[2])])
    rt.book.set_stop("SPY", 90.0)
    _decide(rt, D[3], D[3], cash=0.0, held={"SPY": (200, 50.0)}, closes={"SPY": 51.0}, splits={"SPY": 2.0})
    pos = rt.book.positions["SPY"]
    assert (pos.quantity, pos.entry_price, pos.stop) == (200, 50.0, 45.0)
    assert pos.last_price == pytest.approx(51.0)  # not 25.5: D+1's bar is post-split


def test_sessions_count_from_the_fill_session_not_the_decision_that_sees_it():
    """ADR 0096 rule 3 amendment: a fill at D's close reads 1 at D+1's decision; a fill during
    D+1 reads 0 there; a decision skipped in between doesn't shift the fill's session."""
    days = [D[2], D[3], D[4], D[5]]
    at_close_entry = _runtime(_quiet(SPY_DOC), days)
    _decide(at_close_entry, D[2], D[2])
    _decide(at_close_entry, D[3], D[3], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 101.0},
            fills=[(950, 100.0, D[2])])
    assert (_read(at_close_entry, "pos", "days_held"), _read(at_close_entry, "pos", "sessions_since_entry"),
            _read(at_close_entry, "pos", "entry_date")) == (1, 1, "2024-12-02")

    during_session = _runtime(_quiet(SPY_DOC), days)
    _decide(during_session, D[2], D[2])
    _decide(during_session, D[3], D[3], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 101.0},
            fills=[(950, 100.0, D[3])])
    assert (_read(during_session, "pos", "days_held"), _read(during_session, "pos", "entry_date")) == (0, "2024-12-03")

    skipped = _runtime(_quiet(SPY_DOC), days)
    _decide(skipped, D[2], D[2])  # D[3]'s decision was skipped: the runtime never saw it
    _decide(skipped, D[4], D[4], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 101.0},
            fills=[(950, 100.0, D[2])])
    assert _read(skipped, "pos", "days_held") == 2

    # A stop that sold during D[4] reads 0 at D[4]'s closing decision, 1 at the next.
    _decide(skipped, D[5], D[5], cash=100_000.0, closes={"SPY": 95.0}, fills=[(-950, 95.0, D[5])])
    assert _read(skipped, "sym", "days_since_exit") == 0


# ----- the LEAN harness -------------------------------------------------------------------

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
    stub.SplitType = types.SimpleNamespace(SplitOccurred=1, Warning=0)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus", "UpdateOrderFields", "SplitType"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    module = importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    module.OrderEvent = lambda order, utc_time, fee: types.SimpleNamespace(
        Status=None, FillQuantity=0, FillPrice=0.0, Message="")
    module.OrderFee = types.SimpleNamespace(Zero=0)
    yield module
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


class _Keyed(dict):
    """A LEAN slice collection: ``ContainsKey`` and indexing by symbol."""

    def ContainsKey(self, key):
        return key in self


class _Portfolio(dict):
    Cash = 100_000.0
    TotalPortfolioValue = 100_000.0


class _Transactions:
    def __init__(self):
        self.canceled, self.updates = [], []

    def CancelOrder(self, order_id, tag):
        self.canceled.append((order_id, tag))

    def GetOrderTicket(self, order_id):
        return types.SimpleNamespace(Update=lambda fields: self.updates.append((order_id, fields.Quantity, fields.StopPrice)))


def _close(session):
    return datetime.combine(session, time(16, 0))


def _algorithm(harness, now):
    """A harness that trades at the close, at ``now`` (a session's close)."""
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._decide_mode = "at_close"
    algorithm.Time, algorithm.UtcTime = now, "now"
    hours = types.SimpleNamespace(
        GetPreviousTradingDay=lambda t: pytest.fail("at_close decides on its own session's data"),
        GetNextMarketClose=lambda t, extended: _close(t.date()),
    )
    algorithm.bar = None  # the security's latest daily bar, as LEAN's cache holds it
    security = types.SimpleNamespace(
        Symbol="sym-AAA", Exchange=types.SimpleNamespace(Hours=hours),
        GetLastData=lambda: algorithm.bar,
        SlippageModel=types.SimpleNamespace(GetSlippageApproximation=lambda asset, order: 0.0))
    algorithm.security = security
    algorithm._anchor = "sym-AAA"
    algorithm.Securities = {"sym-AAA": security}
    algorithm._symbols = {"AAA": "sym-AAA"}
    algorithm.Portfolio = _Portfolio({"sym-AAA": types.SimpleNamespace(Quantity=0, AveragePrice=0.0)})
    algorithm.Transactions = _Transactions()
    algorithm._package = types.SimpleNamespace(strategy={}, params={}, run_spec=types.SimpleNamespace(
        costs=types.SimpleNamespace(slippage_fraction=0.001, commission=lambda quantity: 1.0)))
    algorithm._benchmark = {"symbol": "AAA", "closes": []}
    algorithm._orders, algorithm._protective, algorithm._invalid_orders = {}, {}, 0
    algorithm._decisions, algorithm._decided_sessions, algorithm._pending_splits = [], set(), {}
    algorithm._fills_since_decision, algorithm._corporate_actions = [], []
    algorithm._last_bars = {}
    algorithm.Debug = algorithm.Log = lambda message: None
    algorithm._count_record_bytes = lambda *items: None
    algorithm._check_record_size = lambda: None
    algorithm.placed = []

    def order(name):
        def place(*args):
            algorithm.placed.append((name, args))
            return types.SimpleNamespace(OrderId=len(algorithm.placed), Status=harness.OrderStatus.Submitted)
        return place

    for name in ("MarketOnOpenOrder", "MarketOnCloseOrder", "LimitOrder", "StopMarketOrder", "StopLimitOrder"):
        setattr(algorithm, name, order(name))
    algorithm.contexts, algorithm.intents = [], []
    algorithm._decide = lambda context: algorithm.contexts.append(context) or list(algorithm.intents)
    return algorithm


def _session_bar(algorithm, session, o, h, l, c):
    """LEAN's slice for ``session``'s daily bar: the cache, then OnData's record of it."""
    algorithm.bar = types.SimpleNamespace(EndTime=_close(session), Open=o, High=h, Low=l, Close=c)
    algorithm._last_bars["AAA"] = Bar(session, o, h, l, c, 1e6)


def _decide_at_close(algorithm, session, intents=()):
    algorithm.Time = _close(session)
    algorithm.intents = list(intents)
    algorithm._decide_session()
    return algorithm.contexts[-1]


def _lean_order(harness, order_id, quantity, **prices):
    return types.SimpleNamespace(Id=order_id, Status=harness.OrderStatus.Submitted, Quantity=quantity,
                                 StopPrice=prices.get("stop"), LimitPrice=prices.get("limit"))


def _fill_event(harness, order_id, quantity, price):
    return types.SimpleNamespace(
        OrderId=order_id, Symbol="sym-AAA", Status=harness.OrderStatus.Filled, FillQuantity=quantity,
        FillPrice=price, OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=1.0)), Message="")


def test_a_market_on_close_entry_fills_at_the_decision_sessions_close(harness):
    """ADR 0096 rules 1-2: decided at D's close on D's bar; LEAN offers the order at the next
    slice with D+1's bar, and it fills at D's stored close with the run's slippage."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 101.0, 98.0, 100.0)
    context = _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "moc", tag="v3:e1")])
    assert (context.session, context.data_through, context.bars["AAA"].close) == (D[3], D[3], 100.0)
    assert algorithm.placed == [("MarketOnCloseOrder", ("sym-AAA", 10, False, "v3:e1"))]
    record = algorithm._orders[1]
    assert (record["data_through"], record["decision_close"]) == ("2024-12-03", 100.0)

    _session_bar(algorithm, D[4], 104.0, 106.0, 103.0, 105.0)  # the next slice's bar
    algorithm.Time = _close(D[4])
    event = algorithm._close_fill(algorithm.security, _lean_order(harness, 1, 10))
    assert (event.Status, event.FillQuantity, event.FillPrice) == (harness.OrderStatus.Filled, 10, pytest.approx(100.1))
    algorithm.OnOrderEvent(_fill_event(harness, 1, 10, event.FillPrice))
    assert record["events"][-1]["time"] == "2024-12-03T16:00:00"  # executed at D's close
    assert algorithm._fills_since_decision[-1].session == D[3]
    # LEAN offers it again before the next decision: no second fill.
    assert algorithm._close_fill(algorithm.security, _lean_order(harness, 1, 10)).FillQuantity == 0


def test_a_market_on_close_entrys_attached_stop_rests_from_the_next_session(harness):
    """ADR 0096 rule 5: the stop can't fill in the entry's own session."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 101.0, 90.0, 100.0)  # D's low is below the stop
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "moc", tag="v3:e1", attach_stop=95.0)])
    _session_bar(algorithm, D[4], 99.0, 100.0, 94.0, 96.0)
    algorithm.Portfolio["sym-AAA"].Quantity = 10
    algorithm.OnOrderEvent(_fill_event(harness, 1, 10, 100.1))
    stop_id = algorithm._protective["AAA"]
    stop = algorithm._orders[stop_id]
    assert (stop["entry_session"], stop["entry_bar_fill"]) == ("2024-12-03", None)
    # Offered with D's bar (a slice before D+1's): the entry's own session, no fill.
    algorithm.bar = types.SimpleNamespace(EndTime=_close(D[3]), Open=99.0, High=101.0, Low=90.0, Close=100.0)
    assert algorithm._resting_fill(algorithm.security, _lean_order(harness, stop_id, -10, stop=95.0)).FillQuantity == 0
    # D+1's bar reaches it: a plain sell stop, at the stop.
    _session_bar(algorithm, D[4], 99.0, 100.0, 94.0, 96.0)
    event = algorithm._resting_fill(algorithm.security, _lean_order(harness, stop_id, -10, stop=95.0))
    assert (event.FillQuantity, event.FillPrice) == (-10, 95.0)


def test_a_buy_stop_decided_at_the_close_rests_through_the_next_session(harness):
    """ADR 0096 rule 2: judged on D+1's bar under 0028 rule 4, and canceled at D+1's close."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 103.0, 98.0, 100.0)  # D's high already passed the stop
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "stop_day", tag="v3:e1", stop=102.0)])
    assert algorithm.placed == [("StopMarketOrder", ("sym-AAA", 10, 102.0, False, "v3:e1"))]
    buy_stop = _lean_order(harness, 1, 10, stop=102.0)
    assert algorithm._resting_fill(algorithm.security, buy_stop).FillQuantity == 0  # not D's bar
    _session_bar(algorithm, D[4], 101.0, 104.0, 100.0, 103.0)
    event = algorithm._resting_fill(algorithm.security, buy_stop)
    assert (event.FillQuantity, event.FillPrice) == (10, 102.0)

    # Unfilled through D+1, it is canceled by D+1's decision, before D+2's bar.
    unfilled = _algorithm(harness, _close(D[3]))
    _session_bar(unfilled, D[3], 99.0, 101.0, 98.0, 100.0)
    _decide_at_close(unfilled, D[3], [OrderIntent("AAA", 10, "stop_day", tag="v3:e1", stop=102.0)])
    _session_bar(unfilled, D[4], 100.0, 101.0, 99.0, 100.5)
    assert unfilled._resting_fill(unfilled.security, _lean_order(harness, 1, 10, stop=102.0)).FillQuantity == 0
    _decide_at_close(unfilled, D[4])
    assert [order_id for order_id, _ in unfilled.Transactions.canceled] == [1]
    assert unfilled._orders[1]["status"] == "canceled"


def test_an_exit_decided_at_the_close_sees_the_stop_that_sold_on_d(harness):
    """ADR 0096 rule 5: the stop is judged on D's bar before the decision at D's close, which
    sees the position sold and the stop's fill dated D."""
    algorithm = _algorithm(harness, _close(D[3]))
    algorithm.Portfolio["sym-AAA"].Quantity = 100
    algorithm._orders[7] = {
        "order_id": 7, "symbol": "AAA", "quantity": -100, "order_type": harness.PROTECTIVE_STOP, "tag": "",
        "setup": None, "submitted_for": "2024-12-02", "status": "pending", "fill_price": None,
        "fill_quantity": 0, "fees": 0.0, "events": [], "stop": 95.0, "entry_session": "2024-12-01",
        "entry_bar_fill": None}
    algorithm._protective = {"AAA": 7}
    _session_bar(algorithm, D[3], 99.0, 100.0, 94.0, 97.0)  # D's low reaches the 95 stop
    event = algorithm._resting_fill(algorithm.security, _lean_order(harness, 7, -100, stop=95.0))
    assert (event.FillQuantity, event.FillPrice) == (-100, 95.0)
    algorithm.OnOrderEvent(_fill_event(harness, 7, -100, 95.0))
    algorithm.Portfolio["sym-AAA"].Quantity = 0
    context = _decide_at_close(algorithm, D[3])
    assert context.positions["AAA"].quantity == 0
    assert context.fills == (Fill(7, "AAA", -100, 95.0, 1.0, D[3]),)


def test_a_split_between_d_and_d1_leaves_the_resting_order_to_leans_adjusted_price(harness):
    """ADR 0096 rule 4: a limit decided at D's close rests into a split at D+1's open. LEAN
    adjusts the open order's price; the fill model judges D+1's post-split bar at that price,
    and the split reaches D+1's decision."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 101.0, 102.0, 99.0, 100.0)
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "limit_day", tag="v3:e1", limit=98.0)])
    # LEAN's slice for the split at D+1's open: it doubles the shares and halves the order's price.
    split = types.SimpleNamespace(Type=harness.SplitType.SplitOccurred, SplitFactor=0.5, ReferencePrice=100.0)
    algorithm.Portfolio["sym-AAA"].Quantity = 0
    algorithm._record_corporate_actions(types.SimpleNamespace(Splits=_Keyed({"sym-AAA": split}), Dividends=_Keyed()))
    _session_bar(algorithm, D[4], 50.5, 51.0, 48.5, 50.0)  # post-split
    event = algorithm._resting_fill(algorithm.security, _lean_order(harness, 1, 20, limit=49.0))
    assert (event.FillQuantity, event.FillPrice) == (20, 49.0)
    context = _decide_at_close(algorithm, D[4])
    assert context.splits == {"AAA": 2.0} and context.data_through == D[4]


def test_the_decision_time_follows_the_schedule_and_live_at_close_is_refused(harness):
    rules = types.SimpleNamespace(BeforeMarketOpen=lambda anchor, minutes: ("before open", anchor, minutes),
                                  BeforeMarketClose=lambda anchor, minutes: ("before close", anchor, minutes))
    assert harness._decision_time_rule(rules, "SPY", "before_open", False) == ("before open", "SPY", 30)
    assert harness._decision_time_rule(rules, "SPY", "at_close", False) == ("before close", "SPY", 0)
    with pytest.raises(RuntimeError, match="live"):
        harness._decision_time_rule(rules, "SPY", "at_close", True)
    with pytest.raises(ValueError, match="at_noon"):
        harness._decision_time_rule(rules, "SPY", "at_noon", False)
