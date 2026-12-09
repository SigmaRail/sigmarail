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
# These tests decide before the open, on data through the previous session (ADR 0015); the
# example itself trades at the close (ADR 0096), which tests/test_v3_at_close.py covers.
SPY_DOC["schedule"] = {"decide": "before_open", "minutes": 30}
for _rule in SPY_DOC["execution"]["rules"]:
    for _action in _rule["then"]:
        if _action.get("type") == "order" and _action.get("session") == "close":
            _action["session"] = "open"  # its market order, at the open under before_open
D = [date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 5), date(2025, 3, 6)]


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def times(node, k):
    return {"type": "mul", "left": node, "right": lit(k)}


def side_is(side):
    return {"type": "eq", "left": ref("order", "side"), "right": lit(side)}


def doc_with(order: dict) -> dict:
    """Buys use ``order``; sells go at the open (ADR 0050's pivot recipe)."""
    doc = json.loads(json.dumps(SPY_DOC))
    doc["universe"]["query"]["fields"]["closeunadj"] = ref("row", "closeunadj")
    doc["params"]["target"]["value"] = 0.5
    doc["execution"]["rules"] = [
        {"id": "e_buy", "label": "Buy", "when": side_is("buy"), "then": [order]},
        {"id": "e_sell", "label": "Sell at the open", "when": side_is("sell"),
         "then": [{"type": "order", "order_type": "market", "session": "open"}]},
    ]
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
    # ADR 0061 rule 1: the session record names the stop in force and the rule that set it.
    assert rt.records[0]["stops"] == []
    assert rt.records[-1]["stops"] == [{"symbol": "SPY", "stop": pytest.approx(92.0), "rule": "e_buy"}]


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
    from sigmarail_lab.v3.runtime import _intent_type
    from sigmarail_spec.rules.effects import Order

    # Validation stops a buy-only rule that could see a sell; reaching one anyway is an error.
    with pytest.raises(NotRunnable, match="rule e_buy placed a stop order for a sell of SPY"):
        _intent_type("SPY", Order("SPY", "stop", "day", stop=102.0), -10, "e_buy", D[1], decide="before_open")
    bad = doc_with({"type": "order", "order_type": "stop_limit", "session": "day",
                    "stop": times(ref("row", "closeunadj"), 1.02), "limit": ref("row", "closeunadj")})
    with pytest.raises(NotRunnable, match="below its stop"):
        runtime(bad).decide(context(1))


def test_a_buy_only_order_without_a_buy_condition_is_a_diagnostic_that_admission_sees():
    """#248 item 2: run admission refuses a document with any ``diagnose`` result (ADR 0027 rule 3,
    ``v3_document_diagnostics``); ``diagnose`` reports ``buy_only_order`` (ADR 0050 rule 4)."""
    from sigmarail_spec.edits import diagnose

    guarded = doc_with(STOP_ENTRY)
    assert diagnose(guarded) == []
    unguarded = json.loads(json.dumps(guarded))
    unguarded["execution"]["rules"] = [{"id": "e_any", "label": "Stop either way", "when": lit(True),
                                        "then": [STOP_ENTRY]}]
    assert [(d.code, d.rule_id) for d in diagnose(unguarded)] == [("buy_only_order", "e_any")]


def test_an_exit_after_a_stop_entry_goes_through_the_sell_rule():
    doc = doc_with(STOP_ENTRY)
    doc["portfolio"]["rules"].insert(0, {"id": "p0", "label": "Exit", "when": ref("pos", "is_open"),
                                         "then": [{"type": "exit"}]})
    rt = runtime(doc)
    rt.book.order_submitted("SPY", 490)
    (intent,) = rt.decide(context(1, cash=50_020.0, qty=490, avg=102.0,
                                  last=OrderState(1, "SPY", 490, "stop_day", "filled", D[0])))
    assert (intent.order_type, intent.quantity) == ("moo", -490)


def test_an_order_whose_side_changes_at_its_price_is_not_placed():
    # Held 490 shares: at the 100 close the 0.5 target is 500 (buy 10); at the 102 stop it is
    # 490, no order (ADR 0050 rule 3).
    doc = doc_with(STOP_ENTRY)
    doc["portfolio"]["rules"][0]["when"] = {"type": "not", "item": ref("order", "is_pending")}
    rt = runtime(doc)
    rt.book.order_submitted("SPY", 490)
    intents = rt.decide(context(1, cash=51_000.0, qty=490, avg=100.0,
                                last=OrderState(1, "SPY", 490, "stop_day", "filled", D[0])))
    assert intents == []
    (changed,) = rt.records[-1]["side_changed"]
    assert (changed["rule"], changed["side"], changed["shares"]) == ("e_buy", "buy", 0)


def test_a_day_limit_buy_is_sized_at_its_limit():
    order = {"type": "order", "order_type": "limit", "session": "day", "limit": times(ref("row", "closeunadj"), 0.98)}
    (intent,) = runtime(doc_with(order)).decide(context(1))
    assert (intent.order_type, intent.quantity, intent.limit) == ("limit_day", 510, pytest.approx(98.0))


def test_an_order_from_a_later_rule_is_tagged_and_traced_with_that_rule():
    """#637: the first matched rule has no price (ADR 0042), so a lower-priority rule places the
    order. The tag, the side-change trace and the attached stop's rule name the rule whose order
    is used, not the first match."""
    pivot_entry = dict(STOP_ENTRY, stop=ref("row", "pivot"), attach_stop=times(ref("row", "closeunadj"), 0.90))
    doc = doc_with(STOP_ENTRY)
    doc["universe"]["query"]["fields"]["pivot"] = times(ref("row", "closeunadj"), 1.02)
    doc["execution"]["rules"].insert(0, {"id": "e_pivot", "label": "Buy at the pivot", "priority": 1,
                                         "when": side_is("buy"), "then": [pivot_entry]})
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "closeunadj", "pivot"],
        "members": {d.isoformat(): [{"ticker": "SPY", "closeunadj": 100.0, "pivot": None}] for d in D},
    })
    rt = StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)
    (intent,) = rt.decide(context(1))
    trace = rt.records[-1]["execution"][0]
    assert [r["id"] for r in trace["rules"] if r["status"] == "matched"] == ["e_pivot", "e_buy"]
    assert (intent.tag, intent.stop, intent.attach_stop) == ("v3:e_buy", pytest.approx(102.0), pytest.approx(92.0))
    assert rt.book.orders["SPY"].attach_stop_rule == "e_buy"
    filled = OrderState(1, "SPY", intent.quantity, "stop_day", "filled", D[1])
    rt.decide(context(2, cash=100_000.0 - 490 * 102.0, qty=490, avg=102.0, last=filled))
    assert rt.records[-1]["stops"] == [{"symbol": "SPY", "stop": pytest.approx(92.0), "rule": "e_buy"}]

    # A side change at the used order's price names that rule too (ADR 0050 rule 3).
    doc["portfolio"]["rules"][0]["when"] = {"type": "not", "item": ref("order", "is_pending")}
    rt = StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)
    rt.book.order_submitted("SPY", 490)
    assert rt.decide(context(1, cash=51_000.0, qty=490, avg=100.0,
                             last=OrderState(1, "SPY", 490, "stop_day", "filled", D[0]))) == []
    (changed,) = rt.records[-1]["side_changed"]
    assert changed["rule"] == "e_buy"
