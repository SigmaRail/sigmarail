"""Trade at the close (ADR 0096) in backtests: the decision at D's close on data through D.

The runtime is driven with hand-built decision contexts, and the LEAN harness with
``AlgorithmImports`` stubbed and LEAN's calls made by hand in the order LEAN's backtest loop
makes them in D's 16:00 step: the slice set and D's bar in the security cache, the
resting-order scan, the scheduled decision (``realtime.SetTime``, before OnData), OnData, then
the scan that fills market orders placed in the step. Lean-smoke runs the LEAN side.
"""

from __future__ import annotations

import importlib
import json
import math
import sys
import types
from datetime import date, datetime, time
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar, DecisionContext, Fill, OrderIntent, OrderState, Position as BrokerPosition
from sigmarail_lab.v3.runtime import Capture, NotRunnable, StrategyRuntime
from sigmarail_lab.v3.fills import DailyBar
from sigmarail_lab.v3.order_log import rejected_on
from sigmarail_lab.v3.state import StateError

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


def _decide(rt, session, through, *, cash=100_000.0, held=None, closes=None, fills=(), splits=None, orders=(),
            split_points=None):
    """One decision; ``fills`` are ``(quantity, price, session)`` of SPY."""
    held, closes = held or {}, closes or {}
    return rt.decide(DecisionContext(
        session=session, data_through=through, strategy=rt.doc, params={"target": 0.95},
        cash=cash, equity=cash + sum(q * closes.get(s, a) for s, (q, a) in held.items()),
        bars={s: Bar(through, c, c, c, c, 1e6) for s, c in closes.items()},
        positions={s: BrokerPosition(s, q, a) for s, (q, a) in held.items()},
        open_orders=(), last_orders={o.symbol: o for o in orders}, splits=splits or {},
        split_points=split_points or {},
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


def _held(rt):
    pos = rt.book.positions["SPY"]
    return pos.quantity, pos.entry_price, pos.highest_price, pos.lowest_price


@pytest.mark.parametrize("ratio, held, closes, on_split_day, next_day", [
    # 100 shares at 100, then 2-for-1: old lows of 100 are 50 in new shares, never 25.5.
    (2.0, (200, 50.0), (51.0, 52.0), (200, 50.0, 51.0, 50.0), (200, 50.0, 52.0, 50.0)),
    # 1-for-10: the high is the 1,000 close, never 10,000.
    (0.1, (10, 1000.0), (1000.0, 980.0), (10, 1000.0, 1000.0, 1000.0), (10, 1000.0, 1000.0, 980.0)),
], ids=["2-for-1", "1-for-10"])
def test_shares_held_through_a_split_keep_their_highest_and_lowest_price(ratio, held, closes, on_split_day, next_day):
    """#1607: D's close is in new shares (ADR 0096 rule 4), so it marks the position in them."""
    rt = _runtime(_quiet(SPY_DOC), [D[2], D[3], D[4]])
    _decide(rt, D[2], D[2], cash=0.0, held={"SPY": (100, 100.0)}, closes={"SPY": 100.0},
            fills=[(100, 100.0, D[2])])
    _decide(rt, D[3], D[3], cash=0.0, held={"SPY": held}, closes={"SPY": closes[0]}, splits={"SPY": ratio})
    assert _held(rt) == on_split_day
    _decide(rt, D[4], D[4], cash=0.0, held={"SPY": held}, closes={"SPY": closes[1]})
    assert _held(rt) == next_day


@pytest.mark.parametrize("cost, ratios, held, close, side", [
    (111.72, (3.0,), (300, 37.24), 43.58, "highest_price"),
    (111.72, (3.0,), (300, 37.24), 30.15, "lowest_price"),
    (100.0, (0.1,), (10, 1000.0), 1001.03, "highest_price"),
    (111.72, (3.0, 2.0), (600, 18.62), 21.79, "highest_price"),
    (111.72, (3.0, 2.0), (600, 18.62), 15.09, "lowest_price"),
], ids=["3-for-1-high", "3-for-1-low", "1-for-10-high", "two-splits-high", "two-splits-low"])
def test_a_new_high_or_low_on_the_split_day_is_exactly_that_days_close(cost, ratios, held, close, side):
    """#1607: so a rule such as ``row.closeunadj >= pos.highest_price`` sees it. These closes, times
    the ratio and divided by it again, don't come back to the same number."""
    rt = _runtime(_quiet(SPY_DOC), [D[2], D[3]])
    _decide(rt, D[2], D[2], cash=0.0, held={"SPY": (100, cost)}, closes={"SPY": cost}, fills=[(100, cost, D[2])])
    _decide(rt, D[3], D[3], cash=0.0, held={"SPY": held}, closes={"SPY": close},
            splits={"SPY": math.prod(ratios)}, split_points={"SPY": tuple((0, r) for r in ratios)})
    assert rt.book.positions["SPY"].quantity == held[0]
    assert _read(rt, "pos", side) == close
    assert _read(rt, "pos", "last_price") == close
    assert (_read(rt, "sym", "price_known"), rt.book.last_price_session["SPY"]) == (True, rt.book.session)


def test_a_split_of_one_holding_leaves_the_others_prices_alone():
    rt = _runtime(_quiet(SPY_DOC), [D[2], D[3]])
    _decide(rt, D[2], D[2], cash=0.0, held={"AAA": (10, 50.0), "SPY": (100, 111.72)},
            closes={"AAA": 50.0, "SPY": 111.72}, fills=[(100, 111.72, D[2])])
    _decide(rt, D[3], D[3], cash=0.0, held={"AAA": (10, 50.0), "SPY": (300, 37.24)},
            closes={"AAA": 53.0, "SPY": 43.58}, splits={"SPY": 3.0})
    aaa, spy = rt.book.positions["AAA"], rt.book.positions["SPY"]
    assert (aaa.quantity, aaa.highest_price, aaa.lowest_price, aaa.last_price) == (10, 53.0, 50.0, 53.0)
    assert (spy.quantity, spy.highest_price, spy.last_price) == (300, 43.58, 43.58)
    assert rt.book.stale_holdings() == []


def test_a_position_opened_on_the_split_day_starts_in_new_shares():
    """Bought at 40 after the 3-for-1 split at the open: its low is its price, its high the close."""
    rt = _runtime(_quiet(SPY_DOC), [D[2], D[3]])
    _decide(rt, D[2], D[2], closes={"SPY": 111.72})
    _decide(rt, D[3], D[3], cash=96_000.0, held={"SPY": (100, 40.0)}, closes={"SPY": 43.58}, splits={"SPY": 3.0},
            fills=[(100, 40.0, D[3])], split_points={"SPY": ((0, 3.0),)})
    assert _held(rt) == (100, 40.0, 43.58, 40.0)
    assert rt.book.symbols["SPY"].trade_quantity == 100
    assert rt.book.symbols["SPY"].trade_buys == 4_000.0


@pytest.mark.parametrize("ratio, add, sale, held, close, after, last_sale, pnl, bought", [
    # 125 shares for 12,750 become 250 at 51; 30 are sold at 55 and the other 220 at 52.
    (2.0, (25, 110.0), (-30, 55.0), (220, 51.0), 52.0, (220, 51.0, 52.0, 50.0), (-220, 52.0), 340.0, 12_750.0),
    # 120 shares for 12,000 become 12 at 1,000; 2 are sold at 1,010 and the other 10 at 990.
    (0.1, (20, 100.0), (-2, 1010.0), (10, 1000.0), 1005.0, (10, 1000.0, 1005.0, 1000.0), (-10, 990.0), -80.0, 12_000.0),
], ids=["2-for-1", "1-for-10"])
def test_fills_either_side_of_a_split_count_in_their_own_shares(ratio, add, sale, held, close, after, last_sale,
                                                                pnl, bought):
    """#896, #1607: an add filled at D's close is in old shares and a sale after the split in new
    ones, both first seen at D+1's decision; the trade's result shows each was counted so."""
    rt = _runtime(_quiet(SPY_DOC), [D[2], D[3], D[4]])
    _decide(rt, D[2], D[2], cash=0.0, held={"SPY": (100, 100.0)}, closes={"SPY": 100.0},
            fills=[(100, 100.0, D[2])])
    _decide(rt, D[3], D[3], cash=0.0, held={"SPY": held}, closes={"SPY": close}, splits={"SPY": ratio},
            fills=[(*add, D[2]), (*sale, D[3])], split_points={"SPY": ((1, ratio),)})
    assert _held(rt) == pytest.approx(after, rel=1e-12)
    _decide(rt, D[4], D[4], cash=0.0, closes={"SPY": last_sale[1]}, fills=[(*last_sale, D[4])])
    assert rt.records[-1]["closed_trades"] == [{"symbol": "SPY", "session": "2024-12-04", "pnl": pytest.approx(pnl),
                                                "return": pytest.approx(pnl / bought)}]


@pytest.mark.parametrize("ratio, held, after", [
    (2.0, (200, 50.0), (200, 50.0, 51.0, 50.0)),
    (0.1, (10, 1000.0), (10, 1000.0, 1020.0, 1000.0)),
], ids=["2-for-1", "1-for-10"])
def test_before_open_marks_the_close_before_a_split_in_old_shares(ratio, held, after):
    """ADR 0015: under before_open the split follows D-1's close (102, in old shares)."""
    doc = _quiet(SPY_DOC)
    doc["schedule"] = {"decide": "before_open", "minutes": 30}
    doc["execution"]["rules"][0]["then"][0]["session"] = "open"
    rt = _runtime(doc, [D[2], D[3]])
    _decide(rt, D[3], D[2], cash=0.0, held={"SPY": (100, 100.0)}, closes={"SPY": 100.0},
            fills=[(100, 100.0, D[2])])
    _decide(rt, D[4], D[3], cash=0.0, held={"SPY": held}, closes={"SPY": 102.0}, splits={"SPY": ratio})
    assert _held(rt) == after


def test_a_stop_out_after_a_split_at_the_open_is_booked_in_new_shares():
    """#896 review of 147a48cd, 2: under at_close a fill on the split's own session, after the
    split, is already in new shares. Only the fills before it are rescaled with the book."""
    rt = _runtime(_quiet(SPY_DOC), [D[2], D[3], D[4]])
    _decide(rt, D[2], D[2], cash=0.0, held={"SPY": (100, 100.0)}, closes={"SPY": 100.0},
            fills=[(100, 100.0, D[2])])
    rt.book.set_stop("SPY", 90.0)
    _decide(rt, D[3], D[3], cash=9_000.0, closes={"SPY": 46.0}, splits={"SPY": 2.0},
            fills=[(-200, 45.0, D[3])], split_points={"SPY": ((0, 2.0),)})
    assert "SPY" not in rt.book.positions
    assert rt.records[-1]["closed_trades"] == [{"symbol": "SPY", "session": "2024-12-03", "pnl": -1000.0,
                                                "return": -0.1}]  # 200 at 50 (100 at 100), sold at 45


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

    # A stop that sold during D[5] reads 0 at D[5]'s closing decision.
    _decide(skipped, D[5], D[5], cash=100_000.0, closes={"SPY": 95.0}, fills=[(-950, 95.0, D[5])])
    assert _read(skipped, "sym", "days_since_exit") == 0


def test_a_skipped_decision_keeps_one_session_base_for_entries_exits_and_rejects():
    """ADR 0096 rule 3 amendment: the book's session advances by the data dates since the last
    decision, so a session whose decision was skipped still counts for what was stored before
    it: an entry, an exit and a rejection all read their full count after the skip."""
    days = [D[2], D[3], D[4], D[5], D[6]]
    entry = _runtime(_quiet(SPY_DOC), days)
    _decide(entry, D[2], D[2])
    _decide(entry, D[3], D[3], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 101.0},
            fills=[(950, 100.0, D[2])])
    # D[4]'s decision was skipped
    _decide(entry, D[5], D[5], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 102.0})
    assert (_read(entry, "pos", "days_held"), _read(entry, "pos", "sessions_since_entry")) == (3, 3)

    exit_ = _runtime(_quiet(SPY_DOC), days)
    _decide(exit_, D[2], D[2])
    _decide(exit_, D[3], D[3], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 101.0},
            fills=[(950, 100.0, D[2])])
    _decide(exit_, D[4], D[4], cash=100_900.0, closes={"SPY": 101.0}, fills=[(-950, 101.0, D[3])])
    # D[5]'s decision was skipped
    _decide(exit_, D[6], D[6], cash=100_900.0, closes={"SPY": 101.0})
    assert _read(exit_, "sym", "days_since_exit") == 3

    reject = _runtime(_quiet(SPY_DOC), days)
    _decide(reject, D[2], D[2])
    _decide(reject, D[3], D[3], orders=[OrderState(1, "SPY", 950, "moc", "rejected", D[2], "no buying power",
                                                    rejected_on=D[2])])
    # D[4]'s decision was skipped
    _decide(reject, D[5], D[5])
    assert _read(reject, "order", "days_since_reject") == 3


def test_an_exit_and_an_add_at_the_close_read_one_session_at_the_next_decision():
    """ADR 0096 rule 3 amendment: a market-on-close exit at D reads days_since_exit 1 at D+1.
    A D entry reads sessions_since_entry 1 at D+1, so 0044's add recipe can add at D+1's close;
    that add reads 1 at D+2 while days_held counts from the first entry."""
    days = [D[2], D[3], D[4], D[5]]
    exits = _runtime(_quiet(SPY_DOC), days)
    _decide(exits, D[2], D[2])
    _decide(exits, D[3], D[3], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 101.0},
            fills=[(950, 100.0, D[2])])
    _decide(exits, D[4], D[4], cash=100_900.0, closes={"SPY": 101.0}, fills=[(-950, 101.0, D[3])])
    assert _read(exits, "sym", "days_since_exit") == 1

    adds = _runtime(_quiet(SPY_DOC), days)
    _decide(adds, D[2], D[2])
    _decide(adds, D[3], D[3], cash=5_000.0, held={"SPY": (950, 100.0)}, closes={"SPY": 101.0},
            fills=[(950, 100.0, D[2])])
    assert _read(adds, "pos", "sessions_since_entry") == 1  # >= 1: the add recipe passes at D+1
    _decide(adds, D[4], D[4], cash=0.0, held={"SPY": (1000, 100.05)}, closes={"SPY": 102.0},
            fills=[(50, 101.0, D[3])])
    assert (_read(adds, "pos", "sessions_since_entry"), _read(adds, "pos", "days_held"),
            _read(adds, "pos", "entry_date")) == (1, 2, "2024-12-02")


def test_a_rejection_is_dated_by_the_session_it_happened_in():
    """ADR 0096 rule 3 amendment: an order rejected at submission at D's close reads
    days_since_reject 1 at D+1's decision; one rejected during D+1 reads 0 there."""
    def rejected(on):
        return OrderState(1, "SPY", 950, "moc", "rejected", D[2], "no buying power", rejected_on=on)

    for on, reads in ((D[2], 1), (D[3], 0), (None, 0)):
        rt = _runtime(_quiet(SPY_DOC), [D[2], D[3]])
        _decide(rt, D[2], D[2])
        _decide(rt, D[3], D[3], orders=[rejected(on)])
        assert _read(rt, "order", "days_since_reject") == reads, on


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

    class _EquityFillModel:
        def MarketOnCloseFill(self, asset, order):
            return "lean market on close fill"

    stub.EquityFillModel = _EquityFillModel
    stub.MarketOnCloseOrder = types.SimpleNamespace(FillDailyDataAtSubmissionClose=False)
    stub.__all__ = ["QCAlgorithm", "FeeModel", "OrderStatus", "UpdateOrderFields", "SplitType", "EquityFillModel",
                    "MarketOnCloseOrder"]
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
    algorithm._benchmark = {"symbol": "AAA", "closes": [], "corporate_actions": []}
    algorithm._orders, algorithm._protective, algorithm._invalid_orders = {}, {}, 0
    algorithm._decisions, algorithm._decided_sessions, algorithm._pending_splits = [], set(), {}
    algorithm._fills_since_decision, algorithm._corporate_actions = [], []
    algorithm._last_bars = {}
    algorithm.CurrentSlice = None
    algorithm.recorded = []  # the sessions OnData recorded state for
    algorithm._record_session = lambda: algorithm.recorded.append(algorithm.Time.date())
    algorithm.Debug = algorithm.Log = lambda message: None
    algorithm._count_record_bytes = lambda *items: None
    algorithm._check_record_size = lambda: None
    algorithm.placed = []

    def order(name):
        def place(*args):
            algorithm.placed.append((name, args))
            return types.SimpleNamespace(OrderId=len(algorithm.placed), Status=harness.OrderStatus.Submitted)
        return place

    for name in ("MarketOrder", "MarketOnOpenOrder", "MarketOnCloseOrder", "LimitOrder", "StopMarketOrder",
                 "StopLimitOrder"):
        setattr(algorithm, name, order(name))
    algorithm.contexts, algorithm.intents = [], []
    algorithm._decide = lambda context: algorithm.contexts.append(context) or list(algorithm.intents)
    return algorithm


def _slice(at, bars=None, splits=None):
    return types.SimpleNamespace(Time=at, Bars=_Keyed(bars or {}), Splits=_Keyed(splits or {}), Dividends=_Keyed())


def _session_bar(algorithm, session, o, h, l, c):
    """LEAN's step at ``session``'s close: the slice is set and the bar is in the security's
    cache, before the scan, the decision and OnData."""
    algorithm.Time = _close(session)
    algorithm.bar = types.SimpleNamespace(EndTime=_close(session), Open=o, High=h, Low=l, Close=c)
    lean_bar = types.SimpleNamespace(Time=datetime.combine(session, time(9, 30)), Open=o, High=h, Low=l, Close=c,
                                     Volume=1e6)
    algorithm.CurrentSlice = _slice(_close(session), {"sym-AAA": lean_bar})


def _on_data(algorithm):
    algorithm.OnData(algorithm.CurrentSlice)


def _decide_at_close(algorithm, session, intents=()):
    """The scheduled decision at the close: in the step, before OnData."""
    assert algorithm.Time == _close(session)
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


def test_the_decision_at_the_close_reads_ds_bar_before_ondata(harness):
    """ADR 0096 rule 1: LEAN fires the event before OnData; the decision takes D's slice, and
    OnData doesn't record it twice."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 101.0, 98.0, 100.0)
    context = _decide_at_close(algorithm, D[3])
    assert algorithm._decisions == [] or not algorithm._decisions[-1]["skipped"]
    assert context.data_through == D[3] and context.bars["AAA"] == Bar(D[3], 99.0, 101.0, 98.0, 100.0, 1e6)
    assert algorithm._benchmark["closes"] == [{"session": "2024-12-03", "close": 100.0}]
    _on_data(algorithm)
    assert algorithm.recorded == [D[3]] and len(algorithm._benchmark["closes"]) == 1


def test_a_market_on_close_entry_fills_at_the_decision_sessions_close(harness):
    """ADR 0096 rule 2: sent as a LEAN market-on-close order at D's close, which the SigmaRail
    image scans in D's step, it fills at D's close with the run's slippage, executed and dated
    at D's close."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 101.0, 98.0, 100.0)
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "moc", tag="v3:e1")])
    assert algorithm.placed == [("MarketOnCloseOrder", ("sym-AAA", 10, False, "v3:e1"))]
    record = algorithm._orders[1]
    assert (record["order_type"], record["data_through"], record["decision_close"]) == ("moc", "2024-12-03", 100.0)
    _on_data(algorithm)

    event = algorithm._close_fill(algorithm.security, _lean_order(harness, 1, 10))  # the step's second scan
    assert (event.Status, event.FillQuantity, event.FillPrice) == (harness.OrderStatus.Filled, 10, pytest.approx(100.1))
    algorithm.OnOrderEvent(_fill_event(harness, 1, 10, event.FillPrice))
    assert record["events"][-1]["time"] == "2024-12-03T16:00:00"
    assert algorithm._fills_since_decision[-1].session == D[3]
    assert algorithm._close_fill(algorithm.security, _lean_order(harness, 1, 10)).FillQuantity == 0  # once


def test_the_fill_model_sends_only_market_on_close_orders_to_the_close_fill(harness):
    algorithm = _algorithm(harness, _close(D[3]))
    algorithm._with_costs = lambda asset, order, fill: fill
    algorithm._close_fill = lambda asset, order: "close fill"
    algorithm._orders = {1: {"order_type": "moc"}, 2: {"order_type": "moo"}}
    model = harness._daily_fill_model(algorithm)
    assert model.MarketOnCloseFill(algorithm.security, _lean_order(harness, 1, 10)) == "close fill"
    assert model.MarketOnCloseFill(algorithm.security, _lean_order(harness, 3, 10)) == "lean market on close fill"


def test_a_market_on_close_order_filled_inside_its_own_submission_takes_the_runs_slippage(harness):
    """LEAN scans its orders while it processes a submission, and the SigmaRail image fills a
    market-on-close order sent at the close in that scan: the Submitted event and the fill both
    arrive inside the order call, before ``_record_intent``. The fill is still the decision's:
    D's close plus the run's expression slippage (5 bps), with the SigmaRail message and costs."""
    from sigmarail_spec.run_costs import parse_run_costs

    class _CashAmount:
        def __init__(self, amount, currency):
            self.Amount = amount

    harness.CashAmount = _CashAmount
    harness.OrderFee = type("OrderFee", (), {"Zero": 0, "__init__": lambda self, cash: setattr(self, "Value", cash)})
    algorithm = _algorithm(harness, _close(D[3]))
    algorithm._ticker_of = lambda symbol: "AAA"
    costs = parse_run_costs({"schema_version": 2, "commission": {"type": "lit", "value": 0},
                             "fees": {"type": "lit", "value": 0}, "slippage_bps": {"type": "lit", "value": 5},
                             "max_fill_quantity": {"type": "lit", "value": 1_000_000}})
    algorithm._package = types.SimpleNamespace(strategy={}, params={}, run_spec=types.SimpleNamespace(costs=costs))
    algorithm._runtime = types.SimpleNamespace(capture=Capture(fields=("ticker",), members={}), records=[])
    model = harness._daily_fill_model(algorithm, market=True)
    lean_order = _lean_order(harness, 1, 10)
    algorithm.Transactions.GetOrderById = lambda order_id: types.SimpleNamespace(Quantity=10, Tag="v3:e1")

    def market_on_close_order(symbol, quantity, asynchronous, tag):
        # LEAN: PlaceOrder reports the submission, then the request's scan fills the order.
        algorithm.OnOrderEvent(types.SimpleNamespace(
            OrderId=1, Symbol=symbol, Status=harness.OrderStatus.Submitted, FillQuantity=0, FillPrice=0.0,
            OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)), Message=""))
        fill = model.MarketOnCloseFill(algorithm.security, lean_order)
        fill.OrderId, fill.Symbol = 1, symbol
        algorithm.OnOrderEvent(fill)
        return types.SimpleNamespace(OrderId=1, Status=harness.OrderStatus.Filled)

    algorithm.MarketOnCloseOrder = market_on_close_order
    _session_bar(algorithm, D[3], 99.0, 101.0, 98.0, 100.0)
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "moc", tag="v3:e1")])

    record = algorithm._orders[1]
    assert (record["order_type"], record["decision_close"], record["status"]) == ("moc", 100.0, "filled")
    assert record["fill_price"] == pytest.approx(100.05)  # D's close plus 5 bps
    filled = record["events"][-1]
    assert filled["message"].startswith("SigmaRail fill: market on close")
    assert filled["costs"]["slippage_bps"] == 5 and filled["costs"]["slippage"] == pytest.approx(0.5)
    assert (filled["time"], filled["processed_at"]) == ("2024-12-03T16:00:00", "2024-12-03T16:00:00")
    assert algorithm._fills_since_decision[-1].session == D[3]
    assert algorithm._placing is None


def test_the_session_is_recorded_again_after_the_decision_and_fills_at_its_close(harness):
    """ADR 0096 rules 1-2: OnData records D before the decision; the session's record holds the
    orders decided at the close and the state after their fills."""
    algorithm = _algorithm(harness, _close(D[3]))
    algorithm._sessions = []
    algorithm._record_session = lambda: algorithm._sessions.append(
        {"session": algorithm.Time.date().isoformat(), "orders": len(algorithm._orders),
         "quantity": algorithm.Portfolio["sym-AAA"].Quantity})
    _session_bar(algorithm, D[3], 99.0, 101.0, 98.0, 100.0)
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "moc", tag="v3:e1")])
    assert algorithm._sessions == [{"session": "2024-12-03", "orders": 1, "quantity": 0}]
    _on_data(algorithm)
    algorithm.Portfolio["sym-AAA"].Quantity = 10
    algorithm.OnOrderEvent(_fill_event(harness, 1, 10, 100.1))
    assert algorithm._sessions == [{"session": "2024-12-03", "orders": 1, "quantity": 10}]


def test_a_market_on_close_entrys_attached_stop_rests_from_the_next_session(harness):
    """ADR 0096 rule 5: the stop is placed when the entry fills in D's step and can't fill on
    D's bar, even when D's low is under it."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 101.0, 90.0, 100.0)
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "moc", tag="v3:e1", attach_stop=95.0)])
    _on_data(algorithm)
    algorithm.Portfolio["sym-AAA"].Quantity = 10
    algorithm.OnOrderEvent(_fill_event(harness, 1, 10, 100.1))
    stop_id = algorithm._protective["AAA"]
    stop = algorithm._orders[stop_id]
    assert (stop["entry_session"], stop["entry_bar_fill"], stop["data_through"]) == ("2024-12-03", None, "2024-12-03")
    assert algorithm._resting_fill(algorithm.security, _lean_order(harness, stop_id, -10, stop=95.0)).FillQuantity == 0
    _session_bar(algorithm, D[4], 99.0, 100.0, 94.0, 96.0)
    event = algorithm._resting_fill(algorithm.security, _lean_order(harness, stop_id, -10, stop=95.0))
    assert (event.FillQuantity, event.FillPrice) == (-10, 95.0)


def test_a_split_between_d_and_d1_rescales_the_resting_stops_record_with_leans_order(harness):
    """ADR 0096 Consequences: an entry filled at D's close leaves its protective stop resting
    into a 2-for-1 split at D+1's open. LEAN halves the stop and doubles its quantity; the
    record's copy follows, so D+1's post-split bar is judged at the new stop, not at a gap."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 101.0, 98.0, 100.0)
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "moc", tag="v3:e1", attach_stop=95.0)])
    _on_data(algorithm)
    algorithm.Portfolio["sym-AAA"].Quantity = 10
    algorithm.OnOrderEvent(_fill_event(harness, 1, 10, 100.1))
    stop_id = algorithm._protective["AAA"]
    stop = algorithm._orders[stop_id]

    split = types.SimpleNamespace(Type=harness.SplitType.SplitOccurred, SplitFactor=0.5, ReferencePrice=100.0)
    algorithm.Time = datetime.combine(D[4], time(0, 0))
    algorithm.Portfolio["sym-AAA"].Quantity = 20
    algorithm.OnData(_slice(algorithm.Time, splits={"sym-AAA": split}))
    assert (stop["stop"], stop["quantity"]) == (47.5, -20)
    assert algorithm._orders[1]["attach_stop"] == 95.0  # the filled entry is history, as it was

    _session_bar(algorithm, D[4], 49.5, 50.0, 47.0, 48.0)  # post-split: the low reaches 47.5
    event = algorithm._resting_fill(algorithm.security, _lean_order(harness, stop_id, -20, stop=47.5))
    assert (event.FillQuantity, event.FillPrice) == (-20, 47.5)  # not a gap fill at the 49.5 open


def test_a_buy_stop_decided_at_the_close_rests_through_the_next_session(harness):
    """ADR 0096 rule 2: judged on D+1's bar under 0028 rule 4, and canceled at D+1's close."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 99.0, 103.0, 98.0, 100.0)  # D's high already passed the stop
    _decide_at_close(algorithm, D[3], [OrderIntent("AAA", 10, "stop_day", tag="v3:e1", stop=102.0)])
    assert algorithm.placed == [("StopMarketOrder", ("sym-AAA", 10, 102.0, False, "v3:e1"))]
    buy_stop = _lean_order(harness, 1, 10, stop=102.0)
    assert algorithm._resting_fill(algorithm.security, buy_stop).FillQuantity == 0  # not D's bar
    _on_data(algorithm)
    _session_bar(algorithm, D[4], 101.0, 104.0, 100.0, 103.0)
    event = algorithm._resting_fill(algorithm.security, buy_stop)
    assert (event.FillQuantity, event.FillPrice) == (10, 102.0)

    # Unfilled through D+1, it is canceled by D+1's decision, before D+2's bar.
    unfilled = _algorithm(harness, _close(D[3]))
    _session_bar(unfilled, D[3], 99.0, 101.0, 98.0, 100.0)
    _decide_at_close(unfilled, D[3], [OrderIntent("AAA", 10, "stop_day", tag="v3:e1", stop=102.0)])
    _on_data(unfilled)
    _session_bar(unfilled, D[4], 100.0, 101.0, 99.0, 100.5)
    assert unfilled._resting_fill(unfilled.security, _lean_order(harness, 1, 10, stop=102.0)).FillQuantity == 0
    _decide_at_close(unfilled, D[4])
    assert [order_id for order_id, _ in unfilled.Transactions.canceled] == [1]
    assert unfilled._orders[1]["status"] == "canceled"


def test_an_exit_decided_at_the_close_sees_the_stop_that_sold_on_d(harness):
    """ADR 0096 rule 5: the stop is judged on D's bar in the scan before the decision at D's
    close, which sees the position sold and the stop's fill dated D."""
    algorithm = _algorithm(harness, _close(D[3]))
    algorithm.Portfolio["sym-AAA"].Quantity = 100
    algorithm._orders[7] = {
        "order_id": 7, "symbol": "AAA", "quantity": -100, "order_type": harness.PROTECTIVE_STOP, "tag": "",
        "setup": None, "submitted_for": "2024-12-02", "data_through": "2024-12-02", "status": "pending",
        "fill_price": None, "fill_quantity": 0, "fees": 0.0, "events": [], "stop": 95.0,
        "entry_session": "2024-12-01", "entry_bar_fill": None}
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
    _on_data(algorithm)
    # LEAN's split slice before D+1's bar: it doubles the shares and halves the order's price.
    split = types.SimpleNamespace(Type=harness.SplitType.SplitOccurred, SplitFactor=0.5, ReferencePrice=100.0)
    algorithm.Time = datetime.combine(D[4], time(0, 0))
    algorithm.OnData(_slice(algorithm.Time, splits={"sym-AAA": split}))
    _session_bar(algorithm, D[4], 50.5, 51.0, 48.5, 50.0)  # post-split
    event = algorithm._resting_fill(algorithm.security, _lean_order(harness, 1, 20, limit=49.0))
    assert (event.FillQuantity, event.FillPrice) == (20, 49.0)
    context = _decide_at_close(algorithm, D[4])
    assert context.splits == {"AAA": 2.0} and context.data_through == D[4]
    assert context.bars["AAA"].close == 50.0


def test_an_order_rejected_at_the_close_carries_its_rejection_session():
    record = {"status": "rejected", "submitted_for": "2024-12-03", "events": []}
    assert rejected_on(record) == D[3]  # refused at submission, no event
    record["events"] = [{"time": "2024-12-03T16:00:00"}, {"time": "2024-12-04T16:00:00"}]
    assert rejected_on(record) == D[4]
    assert rejected_on({**record, "status": "canceled"}) is None


def test_only_at_close_turns_on_the_images_close_fill(harness):
    """The LEAN image's at-close fill is opt-in; before_open leaves LEAN's behaviour alone."""
    harness._enable_close_fills("before_open")
    assert harness.MarketOnCloseOrder.FillDailyDataAtSubmissionClose is False
    harness._enable_close_fills("at_close")
    assert harness.MarketOnCloseOrder.FillDailyDataAtSubmissionClose is True
    # The setting is process-wide: a before_open run turns it off again, not only leaves it.
    harness._enable_close_fills("before_open")
    assert harness.MarketOnCloseOrder.FillDailyDataAtSubmissionClose is False


def test_the_decision_time_follows_the_schedule_and_live_at_close_is_refused(harness):
    rules = types.SimpleNamespace(BeforeMarketOpen=lambda anchor, minutes: ("before open", anchor, minutes),
                                  BeforeMarketClose=lambda anchor, minutes: ("before close", anchor, minutes))
    assert harness._decision_time_rule(rules, "SPY", "before_open", False) == ("before open", "SPY", 30)
    assert harness._decision_time_rule(rules, "SPY", "at_close", False) == ("before close", "SPY", 0)
    with pytest.raises(RuntimeError, match="live"):
        harness._decision_time_rule(rules, "SPY", "at_close", True)
    with pytest.raises(ValueError, match="at_noon"):
        harness._decision_time_rule(rules, "SPY", "at_noon", False)


# ----- an add and its stop in one bar (#1545) ----------------------------------------------

class _LeanOrders:
    """LEAN's backtest order handling, as its BrokerageTransactionHandler and BacktestingBrokerage
    do it: a cancel or an update only queues a request; a submission queues its own, then works
    the queue, scanning the open orders after each request. A scan offers the orders to the fill
    model in id order, passes over one placed in this same step (its time is now), and moves the
    portfolio before the fill's event. Order prices are rounded to the cent."""

    def __init__(self, harness, algorithm):
        self.harness, self.algorithm = harness, algorithm
        self.model = harness._daily_fill_model(algorithm)
        self.orders, self.queue, self.next_id = {}, [], 1
        self.log = []  # what happened, in order
        for name, kind in (("StopMarketOrder", "stop"), ("StopLimitOrder", "stop_limit"), ("LimitOrder", "limit"),
                           ("MarketOnOpenOrder", "moo")):
            setattr(algorithm, name, self._placer(kind))
        algorithm.Transactions = self
        algorithm.SubmitOrderRequest = self._submit_checked
        self.refusal = None  # why the algorithm's checks before an order refuse it, if they do
        algorithm._ticker_of = lambda symbol: "AAA"
        harness.OrderEvent = lambda order, utc_time, fee: types.SimpleNamespace(
            OrderId=order.Id, Symbol="sym-AAA", Status=order.Status, FillQuantity=0, FillPrice=0.0, Message="",
            OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)))
        harness.OrderType = types.SimpleNamespace(StopMarket="stop")
        harness.SecurityType = types.SimpleNamespace(Equity="equity")
        harness.SubmitOrderRequest = lambda kind, security_type, symbol, quantity, stop, limit, time, tag: (
            types.SimpleNamespace(kind=kind, quantity=quantity, stop=stop, limit=limit, time=time, tag=tag, OrderId=0))

    # -- the calls the algorithm makes
    def _placer(self, kind):
        def place(symbol, quantity, *rest):
            *prices, _asynchronous, tag = rest
            stop = prices[0] if kind.startswith("stop") else None
            limit = prices[-1] if kind.endswith("limit") else None
            return self.AddOrder(types.SimpleNamespace(kind=kind, quantity=quantity, stop=stop, limit=limit,
                                                       time=self.algorithm.UtcTime, tag=tag, OrderId=0))
        return place

    def _submit_checked(self, request):
        """QCAlgorithm.SubmitOrderRequest: a refused request is no order and has no event."""
        if self.refusal is not None:
            return types.SimpleNamespace(
                OrderId=request.OrderId, Status=self.harness.OrderStatus.Invalid,
                SubmitRequest=types.SimpleNamespace(Response=types.SimpleNamespace(ErrorMessage=self.refusal)))
        return self.AddOrder(request)

    def SetOrderId(self, request):
        if request.OrderId < 1:
            request.OrderId, self.next_id = self.next_id, self.next_id + 1

    def AddOrder(self, request):
        self.SetOrderId(request)
        cents = lambda price: None if price is None else round(price, 2)  # noqa: E731
        order = types.SimpleNamespace(
            Id=request.OrderId, Status=self.harness.OrderStatus.New, Quantity=request.quantity, Time=request.time,
            StopPrice=cents(request.stop), LimitPrice=cents(request.limit), Tag=request.tag, kind=request.kind)
        self.orders[order.Id] = order
        self.queue.append(("submitted", order, {}))
        self._drain()
        return types.SimpleNamespace(OrderId=order.Id, Status=order.Status)

    def CancelOrder(self, order_id, tag):
        self.orders[order_id].Status = self.harness.OrderStatus.CancelPending
        self.queue.append(("canceled", self.orders[order_id], {}))

    def GetOrderTicket(self, order_id):
        return types.SimpleNamespace(Update=lambda fields: self.queue.append(
            ("updated", self.orders[order_id], {"Quantity": fields.Quantity, "StopPrice": round(fields.StopPrice, 2)})))

    def GetOrderById(self, order_id):
        return self.orders[order_id]

    # -- the engine
    def _drain(self):
        status = self.harness.OrderStatus
        while self.queue:
            what, order, changes = self.queue.pop(0)
            if order.Status in (status.Filled, status.Canceled):
                continue
            vars(order).update(changes)
            order.Status = {"submitted": status.Submitted, "updated": status.UpdateSubmitted,
                            "canceled": status.Canceled}[what]
            self.log.append((what, order.Id, order.Quantity))
            self.algorithm.OnOrderEvent(self.harness.OrderEvent(order, None, 0))
            self._scan()

    def _scan(self):
        status = self.harness.OrderStatus
        for order_id in sorted(self.orders):
            order = self.orders[order_id]
            if order.Status in (status.New, status.Filled, status.Canceled) or order.Time == self.algorithm.UtcTime:
                continue
            security = self.algorithm.security
            if order.kind == "moo":
                fill = self.harness.OrderEvent(order, None, 0)
                fill.Status, fill.FillQuantity, fill.FillPrice = status.Filled, order.Quantity, self.algorithm.bar.Open
            else:
                fill = {"stop": self.model.StopMarketFill, "stop_limit": self.model.StopLimitFill,
                        "limit": self.model.LimitFill}[order.kind](security, order)
            if not fill.FillQuantity:
                continue
            order.Status = fill.Status
            holding = self.algorithm.Portfolio["sym-AAA"]
            holding.Quantity += fill.FillQuantity
            holding.AveragePrice = fill.FillPrice
            self.log.append(("filled", order_id, fill.FillQuantity, fill.FillPrice))
            self.algorithm.OnOrderEvent(fill)

    def session(self, session, bar, intents=()):
        """One 16:00 step: the bar, the queue and a scan, the decision, OnData, the queue and a scan."""
        self.log = []
        self.algorithm.UtcTime = _close(session)
        _session_bar(self.algorithm, session, *bar)
        self._drain()
        self._scan()
        context = _decide_at_close(self.algorithm, session, intents)
        _on_data(self.algorithm)
        self._drain()
        self._scan()
        return context


SELL_ALL = ["sell all"]  # the decision sells at the next open every share it sees held


def _run_with_the_book(harness):
    """The harness on LEAN's order handling, with the strategy's own book behind the decision."""
    algorithm = _algorithm(harness, _close(D[2]))
    algorithm.Securities["sym-AAA"].Exchange.Hours.GetNextMarketOpen = (
        lambda t, extended: datetime.combine(t.date(), time(9, 30)))
    days = [D[2], D[3], D[4], D[5], D[6]]
    algorithm._runtime = runtime = StrategyRuntime(_quiet(SPY_DOC), {}, Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
        "members": {d.isoformat(): [{"ticker": "AAA"}] for d in days}}), initial_cash=100_000.0)

    def decide(context):
        algorithm.contexts.append(context)
        held = context.positions["AAA"].quantity
        lean.log.append(("decided", held))
        runtime.decide(context)  # its rules never order: it only takes in what LEAN reports
        if algorithm.intents == SELL_ALL:
            algorithm.intents = [OrderIntent("AAA", -held, "moo", tag="v3:sell")] if held else []
        for intent in algorithm.intents:
            runtime.book.order_submitted(intent.symbol, intent.quantity, attach_stop=intent.attach_stop)
        return list(algorithm.intents)

    algorithm._decide = decide
    lean = _LeanOrders(harness, algorithm)
    return algorithm, runtime, lean


def _held_590(harness, stop=35.46):
    """590 shares bought on D3 with a stop resting at ``stop``: orders 1 (the entry) and 2."""
    algorithm, runtime, lean = _run_with_the_book(harness)
    lean.session(D[2], (34.0, 34.5, 33.9, 34.4),
                 [OrderIntent("AAA", 590, "stop_limit_day", tag="v3:entry", stop=34.82, limit=35.86, attach_stop=stop)])
    lean.session(D[3], (34.5, 40.0, 36.0 if stop < 36 else 34.4, 39.9))
    assert algorithm.Portfolio["sym-AAA"].Quantity == 590 and algorithm._protective == {"AAA": 2}
    return algorithm, runtime, lean


def _add(stop, **prices):
    return OrderIntent("AAA", 1, "stop_limit_day", tag="v3:add", **{"stop": 42.15, "limit": 43.41, **prices},
                       attach_stop=stop)


def test_an_adds_stop_reached_in_the_adds_bar_sells_the_shares_once_before_the_decision(harness):
    """#1545, run 92939509 on 2012-02-01: 590 held with a stop at 35.46; an add of 1 fills at the
    42.67 open and raises the stop to 39.20, over the bar's 38.05 low. The stop sells all 591 in
    that bar and the decision at its close sees none (ADR 0096 rule 5), so the next session holds
    none and the strategy's book agrees."""
    algorithm, runtime, lean = _held_590(harness)
    lean.session(D[4], (40.0, 41.9, 39.5, 41.5), [_add(39.20)])
    context = lean.session(D[5], (42.67, 42.90, 38.05, 38.38), SELL_ALL)
    added = lean.log
    lean.session(D[6], (39.45, 39.60, 38.90, 39.28))  # before #1545: "fill -1182 exceeds pending -591"
    assert added == [("filled", 3, 1, 42.67), ("canceled", 2, -590), ("submitted", 4, -591),
                        ("filled", 4, -591, 39.20), ("decided", 0)]
    assert [(f.order_id, f.quantity, f.price, f.session) for f in context.fills] == [
        (3, 1, 42.67, D[5]), (4, -591, 39.20, D[5])]
    stop = algorithm._orders[4]
    assert (stop["status"], stop["quantity"], stop["fill_quantity"], stop["fill_price"], stop["entry_order_id"],
            stop["entry_session"], stop.get("assumed_fill")) == ("filled", -591, -591, 39.20, 3, "2024-12-05", None)
    assert algorithm._orders[2]["status"] == "canceled" and algorithm._protective == {}
    assert algorithm.Portfolio["sym-AAA"].Quantity == 0
    assert "AAA" not in runtime.book.positions and runtime.book.orders["AAA"].pending_quantity == 0


def test_the_book_refuses_shares_sold_twice(harness):
    """The check that stopped run 92939509 stays: 1182 reported sold against 591 pending."""
    _, runtime, _ = _held_590(harness)
    runtime.book.fill("AAA", 1, 42.67)
    runtime.book.order_submitted("AAA", -591)
    with pytest.raises(StateError, match="AAA: fill -1182 exceeds pending -591"):
        runtime.book.fill("AAA", -1182, 39.45)


def test_an_adds_stop_the_close_recovered_from_fills_as_assumed(harness):
    """Rule 4: the add fills in-session at its 42.15 stop and the 38.05 low is under the 39.20
    stop, but the 41.00 close isn't, so the bar can't say the low came after the fill."""
    algorithm, runtime, lean = _held_590(harness)
    lean.session(D[4], (40.0, 41.9, 39.5, 41.5), [_add(39.20)])
    context = lean.session(D[5], (40.00, 42.90, 38.05, 41.00))
    assert lean.log == [("filled", 3, 1, 42.15), ("canceled", 2, -590), ("submitted", 4, -591),
                        ("filled", 4, -591, 39.20), ("decided", 0)]
    assert algorithm._orders[4]["assumed_fill"] is True
    assert context.positions["AAA"].quantity == 0 and "AAA" not in runtime.book.positions


def test_an_adds_stop_above_an_in_session_adds_open_fills_at_the_stop(harness):
    """Rule 4: the add fills in-session at 42.15, after the 39.00 open, so the open under the
    39.20 stop isn't its price; the close below the stop makes the fill known."""
    algorithm, runtime, lean = _held_590(harness)
    lean.session(D[4], (40.0, 41.9, 39.5, 41.5), [_add(39.20)])
    lean.session(D[5], (39.00, 42.90, 38.05, 38.38))
    assert lean.log[3:] == [("filled", 4, -591, 39.20), ("decided", 0)]
    assert "assumed_fill" not in algorithm._orders[4] and "AAA" not in runtime.book.positions


def test_an_adds_stop_its_bar_did_not_reach_moves_the_resting_stop(harness):
    """Unchanged: the 39.50 low is above 39.20, so the one resting stop moves to all 591 shares."""
    algorithm, runtime, lean = _held_590(harness)
    lean.session(D[4], (40.0, 41.9, 39.5, 41.5), [_add(39.20)])
    lean.session(D[5], (42.67, 42.90, 39.50, 41.00))
    assert lean.log == [("filled", 3, 1, 42.67), ("decided", 591), ("updated", 2, -591)]
    assert algorithm._protective == {"AAA": 2} and sorted(algorithm._orders) == [1, 2, 3]
    assert (algorithm._orders[2]["quantity"], algorithm._orders[2]["stop"]) == (-591, 39.20)
    lean.session(D[6], (40.00, 40.10, 39.00, 39.10))
    assert lean.log[0] == ("filled", 2, -591, 39.20) and "AAA" not in runtime.book.positions


def test_a_bar_that_reaches_the_old_stop_and_the_adds_sells_each_share_once(harness):
    """#1552: the old stop is offered first and sells its 590 at 35.46. The add's one share is
    then a new position, and its own stop sells it at 39.20 in the same bar, so the decision
    sees none and sells none."""
    algorithm, runtime, lean = _held_590(harness)
    lean.session(D[4], (40.0, 41.9, 39.5, 41.5), [_add(39.20)])
    context = lean.session(D[5], (42.67, 42.90, 35.00, 38.38), SELL_ALL)
    assert lean.log == [("filled", 2, -590, 35.46), ("filled", 3, 1, 42.67), ("submitted", 4, -1),
                        ("filled", 4, -1, 39.20), ("decided", 0)]
    assert [(f.order_id, f.quantity, f.price, f.session) for f in context.fills] == [
        (2, -590, 35.46, D[5]), (3, 1, 42.67, D[5]), (4, -1, 39.20, D[5])]
    lean.session(D[6], (39.45, 39.60, 38.90, 39.28))
    assert lean.log == [("decided", 0)]
    assert algorithm.Portfolio["sym-AAA"].Quantity == 0 and "AAA" not in runtime.book.positions


def test_the_decision_sees_what_a_capped_fill_of_an_adds_stop_left(harness):
    """ADR 0046: costs that cap the stop's fill at 400 leave 191 shares; the decision sees them."""
    algorithm, runtime, lean = _held_590(harness)
    lean.session(D[4], (40.0, 41.9, 39.5, 41.5), [_add(39.20)])
    whole = algorithm._with_costs

    def capped(asset, order, event):
        event = whole(asset, order, event)
        if order.Id == 4 and event.FillQuantity:
            event.FillQuantity, event.Status = -400, harness.OrderStatus.PartiallyFilled
        return event

    algorithm._with_costs = capped
    context = lean.session(D[5], (42.67, 42.90, 38.05, 38.38))
    assert ("filled", 4, -400, 39.20) in lean.log and context.positions["AAA"].quantity == 191
    assert runtime.book.positions["AAA"].quantity == 191


def test_a_refused_replacement_stop_ends_the_run(harness):
    """The old stop is already canceled, so a refused new one would leave 591 shares with none."""
    _, _, lean = _held_590(harness)
    lean.session(D[4], (40.0, 41.9, 39.5, 41.5), [_add(39.20)])
    lean.refusal = "The security with symbol 'AAA' is marked as non-tradable."
    with pytest.raises(RuntimeError) as refused:
        lean.session(D[5], (42.67, 42.90, 38.05, 38.38))
    assert str(refused.value) == (
        "AAA: LEAN refused the stop at 39.2 for 591 shares that replaces the resting stop after an add, so the "
        "shares would have no stop: The security with symbol 'AAA' is marked as non-tradable.")


# ----- a first entry and its stop in one bar (#1552) -----------------------------------------

def _entry(order_type="stop_limit_day", **prices):
    """100 shares with a stop attached at 95; resting entries buy through 100, up to 103."""
    if order_type == "stop_limit_day":
        prices = {"stop": 100.0, "limit": 103.0, **prices}
    return OrderIntent("AAA", 100, order_type, tag="v3:entry", attach_stop=95.0, **prices)


@pytest.mark.parametrize("intents", [SELL_ALL, []], ids=["the rules exit", "the rules hold"])
@pytest.mark.parametrize("entry, bar, bought, sold, assumed", [
    # Rule 4: in at the open, then down through 95.
    (_entry("moo"), (101.0, 102.0, 94.0, 98.0), 101.0, 95.0, None),
    # The open is already under the stop: sold at that open.
    (_entry("moo"), (94.0, 99.0, 93.0, 98.0), 94.0, 94.0, None),
    # In during the session, closing under the stop.
    (_entry(), (98.0, 102.0, 93.0, 94.0), 100.0, 95.0, None),
    # In during the session, closing over the stop: the bar can't say which came first.
    (_entry(), (98.0, 102.0, 94.0, 99.0), 100.0, 95.0, True),
    # A limit entry fills on the way down, before the stop under it.
    (_entry("limit_day", limit=97.0), (98.0, 102.0, 94.0, 99.0), 97.0, 95.0, None),
], ids=["open", "open under the stop", "closed under the stop", "assumed", "limit"])
def test_a_first_entrys_stop_reached_in_its_bar_fills_before_the_decision(
        harness, entry, bar, bought, sold, assumed, intents):
    """#1552, ADR 0096 rule 5: whether or not its rules exit, D3's decision sees no shares and
    both fills of D3, and nothing of the entry is left for D4."""
    algorithm, runtime, lean = _run_with_the_book(harness)
    lean.session(D[2], (97.0, 98.5, 96.5, 98.0), [entry])
    context = lean.session(D[3], bar, intents)
    assert lean.log == [("filled", 1, 100, bought), ("submitted", 2, -100), ("filled", 2, -100, sold), ("decided", 0)]
    assert [(f.order_id, f.quantity, f.price, f.session) for f in context.fills] == [
        (1, 100, bought, D[3]), (2, -100, sold, D[3])]
    assert context.positions["AAA"].quantity == 0
    stop = algorithm._orders[2]
    assert (stop["status"], stop["fill_quantity"], stop["fill_price"], stop["stop"], stop["entry_order_id"],
            stop["entry_session"], stop.get("assumed_fill")) == ("filled", -100, sold, 95.0, 1, "2024-12-03", assumed)
    assert [(e["time"], e["fill_quantity"]) for e in stop["events"]] == [
        ("2024-12-03T16:00:00", 0), ("2024-12-03T16:00:00", -100)]
    assert [(t["session"], t["pnl"]) for t in runtime.records[-1]["closed_trades"]] == [
        ("2024-12-03", pytest.approx(100 * (sold - bought)))]

    later = lean.session(D[4], (96.0, 97.0, 90.0, 91.0))
    assert lean.log == [("decided", 0)] and later.fills == ()
    assert sorted(algorithm._orders) == [1, 2] and algorithm._protective == {}
    assert algorithm.Portfolio["sym-AAA"].Quantity == 0 and "AAA" not in runtime.book.positions


def test_a_first_entry_whose_bar_did_not_reach_its_stop_keeps_it_resting(harness):
    """Unchanged: D3's 95.50 low is over 95, so the stop rests and D4's low fills it."""
    algorithm, runtime, lean = _run_with_the_book(harness)
    lean.session(D[2], (97.0, 98.5, 96.5, 98.0), [_entry()])
    lean.session(D[3], (98.0, 102.0, 95.5, 99.0))
    assert lean.log == [("filled", 1, 100, 100.0), ("submitted", 2, -100), ("decided", 100)]
    assert algorithm._protective == {"AAA": 2} and algorithm._orders[2]["entry_bar_fill"] is None
    lean.session(D[4], (98.0, 99.0, 94.0, 96.0))
    assert lean.log == [("filled", 2, -100, 95.0), ("decided", 0)] and "AAA" not in runtime.book.positions


def test_an_entry_filled_at_the_close_is_not_stopped_by_the_bar_it_was_decided_on(harness):
    """Unchanged (ADR 0096 rule 5): the entry fills at D3's 98 close, after D3's 94 low, so its
    stop at 95 rests from D4."""
    algorithm = _algorithm(harness, _close(D[3]))
    _session_bar(algorithm, D[3], 98.0, 102.0, 94.0, 98.0)
    algorithm.Portfolio["sym-AAA"].Quantity = 100
    algorithm.SubmitOrderRequest = lambda request: pytest.fail("the entry's own session must not fill its stop")
    record = {"order_id": 9, "symbol": "AAA", "quantity": 100, "order_type": "moc", "setup": None,
              "submitted_for": "2024-12-03", "data_through": "2024-12-03", "fill_price": 98.0, "fill_quantity": 100,
              "attach_stop": 95.0}
    algorithm._protect("AAA", record)
    assert algorithm.placed == [("StopMarketOrder", ("sym-AAA", -100, 95.0, False, "v3:attach_stop:9"))]
    stop = algorithm._orders[1]
    assert (stop["status"], stop["entry_session"], stop["entry_bar_fill"]) == ("pending", "2024-12-03", None)


def test_a_refused_first_stop_ends_the_run(harness):
    """The 95 stop was reached; refused, it would leave 100 shares with no stop."""
    _, _, lean = _run_with_the_book(harness)
    lean.session(D[2], (97.0, 98.5, 96.5, 98.0), [_entry()])
    lean.refusal = "The security with symbol 'AAA' is marked as non-tradable."
    with pytest.raises(RuntimeError) as refused:
        lean.session(D[3], (98.0, 102.0, 94.0, 99.0))
    assert str(refused.value) == (
        "AAA: LEAN refused the stop at 95 for 100 shares that the entry's own bar reached, so the shares would have "
        "no stop: The security with symbol 'AAA' is marked as non-tradable.")


@pytest.mark.parametrize("intents", [SELL_ALL, []], ids=["the rules exit", "the rules hold"])
def test_before_open_the_next_decision_sees_a_first_entry_its_own_bar_stopped_as_sold(harness, intents):
    """#1552 under before_open (ADR 0028 rule 4): the entry decided before D3's open fills and
    is stopped on D3's bar. LEAN runs D4's decision, at 9:00, ahead of D4's scan, so a stop left
    waiting for that scan would still show 100 shares held."""
    algorithm, runtime, lean = _run_with_the_book(harness)
    algorithm._decide_mode = "before_open"
    previous = {D[3]: D[2], D[4]: D[3]}
    algorithm.security.Exchange.Hours.GetPreviousTradingDay = lambda t: _close(previous[t.date()])

    def decide_before(session, intents):
        lean.log = []
        algorithm.Time = algorithm.UtcTime = datetime.combine(session, time(9, 0))
        algorithm.intents = intents
        algorithm._decide_session()

    def close(session, bar):
        algorithm.Time = algorithm.UtcTime = _close(session)
        _session_bar(algorithm, session, *bar)
        lean._drain()
        lean._scan()
        _on_data(algorithm)

    algorithm.Time = _close(D[2])
    _session_bar(algorithm, D[2], 97.0, 98.5, 96.5, 98.0)
    _on_data(algorithm)
    decide_before(D[3], [_entry()])
    close(D[3], (98.0, 102.0, 94.0, 99.0))
    decide_before(D[4], intents)
    assert lean.log == [("decided", 0)]
    assert [(f.order_id, f.quantity, f.price, f.session) for f in algorithm.contexts[-1].fills] == [
        (1, 100, 100.0, D[3]), (2, -100, 95.0, D[3])]
    close(D[4], (96.0, 97.0, 90.0, 91.0))
    assert lean.log == [("decided", 0)] and sorted(algorithm._orders) == [1, 2]
    assert algorithm.Portfolio["sym-AAA"].Quantity == 0 and "AAA" not in runtime.book.positions
