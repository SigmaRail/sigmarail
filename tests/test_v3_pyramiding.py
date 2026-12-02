"""The pyramiding recipe of ADR 0044 rule 5, through the five-slot runtime (no LEAN).

An Alpha rule with setup ``add`` fires when the position is open, has fewer than
``max_entries`` entries, was last entered a session or more ago, and the close is
``add_step`` above the last entry. A Portfolio rule raises the target by ``add_weight``.
The allocation step caps each increase by ``max_weight`` and the room under
``max_exposure`` and ``cash_buffer``.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
DAYS = [date(2025, 3, 3) + timedelta(days=i) for i in range(12)]


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def param(name):
    return ref("param", name)


def _pyramid_doc(max_entries: int, max_exposure: float, min_sessions: int = 1, risk=()) -> dict:
    doc = json.loads(json.dumps(SPY_DOC))
    doc["params"] = {
        "entry_weight": {"type": "number", "value": 0.3, "min": 0.0, "max": 1.0},
        "max_entries": {"type": "number", "value": max_entries, "min": 1, "max": 10},
        "add_step": {"type": "number", "value": 0.01, "min": 0.0, "max": 1.0},
        "add_weight": {"type": "number", "value": 0.2, "min": 0.0, "max": 1.0},
        "max_weight": {"type": "number", "value": 0.9, "min": 0.0, "max": 1.0},
    }
    doc["universe"]["query"]["fields"]["closeunadj"] = ref("row", "closeunadj")
    add_when = {"type": "all", "items": [
        ref("pos", "is_open"),
        {"type": "lt", "left": ref("pos", "entry_count"), "right": param("max_entries")},
        {"type": "gte", "left": ref("pos", "sessions_since_entry"), "right": lit(min_sessions)},
        {"type": "gte", "left": ref("row", "closeunadj"), "right": {
            "type": "mul", "left": ref("pos", "last_entry_price"),
            "right": {"type": "add", "left": lit(1), "right": param("add_step")}}},
    ]}
    insight = {"type": "insight", "direction": "up", "period_days": lit(1)}
    doc["alpha"]["rules"] = [
        {"id": "add", "label": "Add at the step", "priority": 5, "when": add_when, "then": [{**insight, "setup": "add"}]},
        {"id": "entry", "label": "Enter", "when": {"type": "not", "item": ref("pos", "is_open")}, "then": [insight]},
    ]
    not_pending = {"type": "not", "item": ref("order", "is_pending")}
    doc["portfolio"]["rules"] = [
        {"id": "p_add", "label": "Raise the target", "when": {"type": "all", "items": [
            {"type": "eq", "left": ref("cand", "setup"), "right": lit("add")}, not_pending]},
         "then": [{"type": "target_weight", "weight": {"type": "min", "args": [
             param("max_weight"), {"type": "add", "left": ref("pos", "weight"), "right": param("add_weight")}]}}]},
        {"id": "p_entry", "label": "Enter", "when": {"type": "all", "items": [
            {"type": "not", "item": ref("pos", "is_open")}, not_pending]},
         "then": [{"type": "target_weight", "weight": param("entry_weight")}]},
    ]
    if risk:
        doc["risk"] = {"rules": list(risk)}
    doc["portfolio"]["allocation"].update({"max_weight": param("max_weight"), "max_exposure": lit(max_exposure)})
    return doc


def _close(i: int) -> float:
    return round(100.0 * 1.02 ** i, 2)  # 2% a session: every session clears a 1% step


def _run(doc):
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "closeunadj"],
        "members": {d.isoformat(): [{"ticker": "SPY", "closeunadj": _close(i)}] for i, d in enumerate(DAYS)},
    })
    rt = StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)
    cash, qty, avg, last, pending, next_id = 100_000.0, 0, 0.0, {}, [], 1
    fills = []
    for i in range(1, len(DAYS)):
        session, through = DAYS[i], DAYS[i - 1]
        close = _close(i - 1)
        context = DecisionContext(
            session=session, data_through=through, strategy=doc, params={}, cash=cash,
            equity=cash + qty * close, bars={"SPY": Bar(through, close, close, close, close, 1e6)},
            positions={"SPY": Position("SPY", qty, avg)} if qty else {},
            open_orders=(), last_orders=dict(last))
        for intent in rt.decide(context):
            order = OrderState(next_id, intent.symbol, intent.quantity, "moo", "pending", session)
            next_id += 1
            last["SPY"] = order
            pending.append(order)
        for order in pending:  # fills at the session's open, the previous close
            cash -= order.quantity * close
            if order.quantity > 0:  # like LEAN, a sale leaves the average cost unchanged
                avg = (avg * qty + close * order.quantity) / (qty + order.quantity)
            qty += order.quantity
            last["SPY"] = OrderState(order.order_id, "SPY", order.quantity, "moo", "filled", session)
            fills.append((i, order.quantity, close))
        pending = []
    return rt, fills


def test_adds_at_the_step_at_most_max_entries_times():
    rt, fills = _run(_pyramid_doc(max_entries=3, max_exposure=0.95))

    pos = rt.book.positions["SPY"]
    assert pos.entry_count == 3 and len(fills) == 3
    # Entry, then an add every other session: each add waits a session after the last entry.
    assert [i for i, _, _ in fills] == [1, 3, 5]
    assert (pos.first_entry_price, pos.last_entry_price) == (fills[0][2], fills[-1][2])
    # The entry rule names no setup, so its id is the setup (ADR 0040).
    assert pos.entry_setup == "entry" and pos.last_entry_setup == "add"
    # Each add was a session or more after the last entry and at least 1% above its price.
    for (_, _, before), (_, _, price) in zip(fills, fills[1:]):
        assert price >= before * 1.01
    adds = [d for r in rt.records for d in r["allocation"]["decisions"] if d["status"] == "increased"]
    assert len(adds) == 2


def test_an_add_never_goes_past_max_exposure():
    rt, fills = _run(_pyramid_doc(max_entries=6, max_exposure=0.6))

    decisions = [d for r in rt.records for d in r["allocation"]["decisions"]]
    capped = [d for d in decisions if d["status"] == "capped_room"]
    assert capped
    for d in (d for d in decisions if d["status"] in ("increased", "capped_room")):
        # An add stops exactly at the limit; a holding that drifted above it keeps its weight.
        assert d["weight"] == pytest.approx(min(d["requested"], 0.9, max(0.6, d["held"]))), d
    # The cap leaves the position at the limit; later adds find no room and buy nothing more.
    final_weight = rt.book.namespaces("SPY", max_positions=1)[("pos", "weight")]
    assert final_weight == pytest.approx(0.6, abs=0.05)
    assert rt.book.positions["SPY"].entry_count < 6


def test_an_add_after_a_trim_through_the_reconcile_path():
    """LEAN's fills reach the book through reconcile: a trim keeps the entries, the add is entry 2."""
    trim = {"id": "r_trim", "label": "Trim a third the day after entry",
            "when": {"type": "eq", "left": ref("pos", "days_held"), "right": lit(1)},
            "then": [{"type": "exit_fraction", "fraction": lit(1 / 3)}]}
    rt, fills = _run(_pyramid_doc(max_entries=2, max_exposure=0.95, min_sessions=2, risk=[trim]))

    # Entry at session 1, the trim at 3, and the add at 4, two sessions after the entry.
    assert [(i, q > 0) for i, q, _ in fills] == [(1, True), (3, False), (4, True)]
    pos = rt.book.positions["SPY"]
    entry, add = fills[0][2], fills[2][2]
    assert (pos.entry_count, pos.first_entry_price, pos.last_entry_price) == (2, entry, pytest.approx(add))
    assert pos.last_entry_setup == "add" and pos.entry_setup == "entry"
    held = fills[0][1] + fills[1][1]
    assert pos.entry_price == pytest.approx((entry * held + add * fills[2][1]) / (held + fills[2][1]))
