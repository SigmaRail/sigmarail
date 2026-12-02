"""Resting session orders through the five-slot runtime (ADR 0028), without LEAN.

The runtime places a day order sized at its stop or limit price, records its prices, and reads
what LEAN did with it at the next decision: an expiry leaves nothing pending, an expiry after
a partial fill reads ``partial`` (rule 6), and a filled entry takes its attached stop (rule 3).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, NotRunnable, StrategyRuntime

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
D = [date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 5), date(2025, 3, 6)]


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def times(node, k):
    return {"type": "mul", "left": node, "right": lit(k)}


def doc_with(order: dict) -> dict:
    doc = json.loads(json.dumps(SPY_DOC))
    doc["universe"]["query"]["fields"]["closeunadj"] = ref("row", "closeunadj")
    doc["params"]["target"]["value"] = 0.5
    doc["execution"]["rules"][0]["then"] = [order]
    return doc


STOP_ENTRY = {"type": "order", "order_type": "stop", "session": "day",
              "stop": times(ref("row", "closeunadj"), 1.02), "attach_stop": times(ref("row", "closeunadj"), 0.92)}


def runtime(doc, closes=(100.0, 100.0, 100.0, 100.0)):
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "closeunadj"],
        "members": {d.isoformat(): [{"ticker": "SPY", "closeunadj": c}] for d, c in zip(D, closes)},
    })
    return StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)


def context(i, *, cash=100_000.0, qty=0, avg=0.0, last=None, splits=None, close=100.0):
    return DecisionContext(
        session=D[i], data_through=D[i - 1], strategy={}, params={}, cash=cash, equity=cash + qty * close,
        bars={"SPY": Bar(D[i - 1], close, close, close, close, 1e6)},
        positions={"SPY": Position("SPY", qty, avg)} if qty else {}, open_orders=(),
        last_orders={"SPY": last} if last else {}, splits=splits or {})


def test_a_buy_stop_is_sized_at_its_stop_and_carries_its_prices():
    rt = runtime(doc_with(STOP_ENTRY))
    (intent,) = rt.decide(context(1))
    # Target 0.5 of 100,000 at the 102 stop: 490 shares, not 500 at the 100 close.
    assert (intent.order_type, intent.quantity) == ("stop_day", 490)
    assert (intent.stop, intent.attach_stop, intent.limit) == (pytest.approx(102.0), pytest.approx(92.0), None)
    assert rt.records[-1]["orders"][0]["stop"] == pytest.approx(102.0)
    assert "limit" not in rt.records[-1]["orders"][0]


def test_an_expired_day_order_leaves_nothing_pending_and_is_placed_again():
    rt = runtime(doc_with(STOP_ENTRY))
    (first,) = rt.decide(context(1))
    expired = OrderState(1, "SPY", first.quantity, "stop_day", "canceled", D[1], "expired: day order not filled")
    (again,) = rt.decide(context(2, last=expired))
    assert rt.book.orders["SPY"].last_status == "submitted" and again.order_type == "stop_day"
    assert rt.records[-1]["order_results"][0]["status"] == "canceled"


def test_a_partial_fill_then_expiry_keeps_the_fill_and_reads_partial():
    rt = runtime(doc_with(STOP_ENTRY))  # enters only when no position is open
    (first,) = rt.decide(context(1))
    expired = OrderState(1, "SPY", first.quantity, "stop_day", "canceled", D[1])
    rt.decide(context(2, cash=100_000.0 - 200 * 102.0, qty=200, avg=102.0, last=expired))
    assert rt.book.orders["SPY"].last_status == "partial"
    assert rt.book.positions["SPY"].quantity == 200


def test_a_filled_entry_takes_its_attached_stop():
    rt = runtime(doc_with(STOP_ENTRY))
    (first,) = rt.decide(context(1))
    filled = OrderState(1, "SPY", first.quantity, "stop_day", "filled", D[1])
    rt.decide(context(2, cash=100_000.0 - 490 * 102.0, qty=490, avg=102.0, last=filled))
    pos = rt.book.positions["SPY"]
    assert (pos.stop, pos.initial_stop) == (pytest.approx(92.0), pytest.approx(92.0))


def test_order_prices_from_before_a_split_at_the_open_are_rescaled():
    rt = runtime(doc_with(STOP_ENTRY))
    (intent,) = rt.decide(context(1, splits={"SPY": 2.0}))
    assert (intent.stop, intent.attach_stop) == (pytest.approx(51.0), pytest.approx(46.0))


def test_an_unknown_order_price_is_unsized_not_a_crash():
    order = dict(STOP_ENTRY, stop=ref("row", "pivot"))
    doc = doc_with(order)
    doc["universe"]["query"]["fields"]["pivot"] = times(ref("row", "closeunadj"), 1.02)
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "closeunadj", "pivot"],
        "members": {d.isoformat(): [{"ticker": "SPY", "closeunadj": 100.0, "pivot": None}] for d in D},
    })
    rt = StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)
    assert rt.decide(context(1)) == []
    assert rt.records[-1]["unsized"][0]["reason"].endswith("an order price is unknown")


def test_a_stop_order_on_a_sell_and_a_bad_stop_limit_are_not_runnable():
    doc = doc_with(STOP_ENTRY)
    doc["portfolio"]["rules"] = [{"id": "p1", "label": "Exit", "when": ref("pos", "is_open"), "then": [{"type": "exit"}]}]
    rt = runtime(doc)
    rt.book.order_submitted("SPY", 10)
    with pytest.raises(NotRunnable, match="a sell stop is Risk's set_stop"):
        rt.decide(context(1, cash=99_000.0, qty=10, avg=100.0,
                          last=OrderState(1, "SPY", 10, "moo", "filled", D[0])))
    bad = doc_with({"type": "order", "order_type": "stop_limit", "session": "day",
                    "stop": times(ref("row", "closeunadj"), 1.02), "limit": ref("row", "closeunadj")})
    with pytest.raises(NotRunnable, match="below its stop"):
        runtime(bad).decide(context(1))


def test_a_day_limit_buy_is_sized_at_its_limit():
    order = {"type": "order", "order_type": "limit", "session": "day", "limit": times(ref("row", "closeunadj"), 0.98)}
    (intent,) = runtime(doc_with(order)).decide(context(1))
    assert (intent.order_type, intent.quantity, intent.limit) == ("limit_day", 510, pytest.approx(98.0))
