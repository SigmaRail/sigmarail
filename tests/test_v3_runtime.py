"""The five-slot v3 runtime against the SPY reference, with a simulated broker (no LEAN)."""

import json
from datetime import date
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, NotRunnable, StrategyRuntime

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
DAYS = [date(2024, 12, 2), date(2024, 12, 3), date(2024, 12, 4), date(2024, 12, 5)]
BARS = {  # raw open, close (reference prices)
    DAYS[0]: (500.00, 500.00), DAYS[1]: (502.00, 505.00), DAYS[2]: (506.00, 504.00), DAYS[3]: (503.00, 508.00),
}


def capture_for(days, tickers=("SPY",)):
    return Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
        "members": {d.isoformat(): [{"ticker": t} for t in tickers] for d in days},
    })


class Broker:
    """Market-on-open orders fill at the next session's raw open, unless rejected."""

    def __init__(self, cash, reject_first=False):
        self.cash, self.qty, self.avg = cash, 0, 0.0
        self.reject_first, self.next_id, self.last = reject_first, 1, {}
        self.pending = []

    def open_session(self, day):
        o, _ = BARS[day]
        for order in self.pending:
            if self.reject_first:
                self.reject_first = False
                self.last["SPY"] = OrderState(order.order_id, "SPY", order.quantity, "moo", "rejected", day)
                continue
            self.cash -= order.quantity * o
            self.avg = (self.avg * self.qty + o * order.quantity) / (self.qty + order.quantity)
            self.qty += order.quantity
            self.last["SPY"] = OrderState(order.order_id, "SPY", order.quantity, "moo", "filled", day)
        self.pending = []

    def context(self, session, through, doc_params):
        close = BARS[through][1]
        return DecisionContext(
            session=session, data_through=through, strategy=SPY_DOC, params=doc_params,
            cash=self.cash, equity=self.cash + self.qty * close,
            bars={"SPY": Bar(through, BARS[through][0], close, close, close, 1e6)},
            positions={"SPY": Position("SPY", self.qty, self.avg)} if self.qty else {},
            open_orders=tuple(self.pending), last_orders=dict(self.last))

    def submit(self, intents, day):
        for i in intents:
            st = OrderState(self.next_id, i.symbol, i.quantity, "moo", "pending", day)
            self.next_id += 1
            self.pending.append(st)
            self.last[i.symbol] = st

    def equity(self, day):
        return self.cash + self.qty * BARS[day][1]


def run(reject_first):
    rt = StrategyRuntime(SPY_DOC, {}, capture_for(DAYS), initial_cash=100_000.0)
    broker = Broker(100_000.0, reject_first)
    out = []
    for i in range(1, 4):
        session, through = DAYS[i], DAYS[i - 1]
        intents = rt.decide(broker.context(session, through, {"target": 0.95}))
        broker.submit(intents, session)
        broker.open_session(session)
        out.append(([(x.symbol, x.quantity) for x in intents], round(broker.cash, 2), broker.qty,
                    round(broker.equity(session), 2)))
    return rt, out


def test_case_1_order_fills():
    rt, out = run(reject_first=False)
    assert out == [
        ([("SPY", 190)], 4_620.00, 190, 100_570.00),
        ([], 4_620.00, 190, 100_380.00),
        ([], 4_620.00, 190, 101_140.00),
    ]
    d1 = rt.records[0]
    assert d1["portfolio"][0]["rules"][0]["status"] == "matched"
    assert d1["allocation"]["targets"] == {"SPY": 0.95}
    assert rt.records[1]["portfolio"][0]["rules"][0]["status"] == "false"  # pos.is_open


def test_case_2_first_order_rejected():
    rt, out = run(reject_first=True)
    assert out == [
        ([("SPY", 190)], 100_000.00, 0, 100_000.00),
        ([("SPY", 188)], 4_872.00, 188, 99_624.00),
        ([], 4_872.00, 188, 100_376.00),
    ]
    assert rt.records[1]["portfolio"][0]["rules"][0]["status"] == "matched"


def test_target_without_execution_rule_is_not_runnable():
    doc = json.loads(json.dumps(SPY_DOC))
    doc["execution"]["rules"][0]["when"] = {"type": "lit", "value": False}
    rt = StrategyRuntime(doc, {}, capture_for(DAYS), initial_cash=100_000.0)
    with pytest.raises(NotRunnable, match="no Execution rule"):
        rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.95}))


def test_missing_capture_date_skips_the_session():
    rt = StrategyRuntime(SPY_DOC, {}, capture_for(DAYS[1:]), initial_cash=100_000.0)
    assert rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.95})) == []
    assert "no captured universe" in rt.records[0]["skipped"]


def test_param_override_changes_target():
    rt = StrategyRuntime(SPY_DOC, {"target": 0.5}, capture_for(DAYS), initial_cash=100_000.0)
    intents = rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.5}))
    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", 100)]


def test_split_rescales_the_book_instead_of_booking_a_trade():
    rt = StrategyRuntime(SPY_DOC, {}, capture_for(DAYS), initial_cash=100_000.0)
    broker = Broker(100_000.0)
    rt.decide(broker.context(DAYS[1], DAYS[0], {"target": 0.95}))
    broker.submit([type("I", (), {"symbol": "SPY", "quantity": 190})()], DAYS[1])
    broker.open_session(DAYS[1])
    rt.decide(broker.context(DAYS[2], DAYS[1], {"target": 0.95}))  # books the 190 @ 502 fill
    rt.book.set_stop("SPY", 480.0)
    # LEAN applies a 2-for-1 split before D3's decision; the D2 bar is still pre-split.
    broker.qty, broker.avg = 380, 251.0
    ctx = broker.context(DAYS[3], DAYS[2], {"target": 0.95})
    ctx = type(ctx)(**{**ctx.__dict__, "splits": {"SPY": 2.0}})
    assert rt.decide(ctx) == []  # still held: no order
    pos = rt.book.positions["SPY"]
    assert (pos.quantity, pos.entry_price, pos.stop, pos.initial_stop) == (380, 251.0, 240.0, 240.0)
    assert pos.last_price == pytest.approx(504.00 / 2)
    assert pos.entry_session == 2 and pos.highest_price == pytest.approx(505.00 / 2)  # no phantom re-entry


def _ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def _lit(value):
    return {"type": "lit", "value": value}


STOP_EXIT = {
    "id": "r0", "label": "Stopped out", "priority": 40,
    "when": {"type": "all", "items": [{"type": "is_known", "arg": _ref("pos", "stop")},
                                      {"type": "lt", "left": _ref("pos", "last_price"), "right": _ref("pos", "stop")}]},
    "then": [{"type": "exit_fraction", "fraction": _lit(1)}],
}


def _initial_stop(offset):
    return {
        "id": "r1", "label": "Initial stop", "priority": 30,
        "when": {"type": "not", "item": {"type": "is_known", "arg": _ref("pos", "stop")}},
        "then": [{"type": "set_stop", "price": {"type": "add", "left": _ref("pos", "entry_price"), "right": _lit(offset)}}],
    }


def _with_risk(*rules):
    doc = json.loads(json.dumps(SPY_DOC))
    doc["risk"] = {"rules": list(rules)}
    return doc


def _buy_then_decide(doc):
    """D1 buys 190 SPY filled at D1's open (502); returns the runtime and D2's decision."""
    rt = StrategyRuntime(doc, {}, capture_for(DAYS), initial_cash=100_000.0)
    broker = Broker(100_000.0)
    broker.submit(rt.decide(broker.context(DAYS[1], DAYS[0], {"target": 0.95})), DAYS[1])
    broker.open_session(DAYS[1])
    return rt, broker, rt.decide(broker.context(DAYS[2], DAYS[1], {"target": 0.95}))


def test_a_stop_set_after_the_fill_is_checked_against_the_fill_session_close():
    # The first decision after the fill sets the stop at entry + 5 = 507. The fill session
    # (D1) closed at 505, below it, so the position exits at D2's open (ADR 0015).
    rt, _, intents = _buy_then_decide(_with_risk(STOP_EXIT, _initial_stop(5.0)))

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -190)]
    risk = rt.records[1]["risk"][0]
    statuses = {r["id"]: r["status"] for r in risk["rules"]}
    assert statuses == {"r0": "matched", "r1": "skipped"}  # the full exit is terminal
    # The pass that set the stop is kept in the record.
    assert [{r["id"]: r["status"] for r in p["rules"]} for p in risk["stop_passes"]] == [{"r0": "false", "r1": "matched"}]
    pos = rt.book.positions["SPY"]
    assert (pos.stop, pos.initial_stop) == (507.0, 507.0)


def test_a_stop_set_after_the_fill_and_not_breached_holds():
    rt, broker, intents = _buy_then_decide(_with_risk(STOP_EXIT, _initial_stop(-5.0)))

    assert intents == []
    assert rt.book.positions["SPY"].stop == 497.0
    # Once the stop is set and unchanged, Risk runs once per decision.
    assert rt.decide(broker.context(DAYS[3], DAYS[2], {"target": 0.95})) == []
    assert "stop_passes" not in rt.records[2]["risk"][0]


def test_stops_that_never_settle_make_the_run_fail():
    ratchet = {
        "id": "r2", "label": "Raise the stop every pass", "priority": 10,
        "when": {"type": "is_known", "arg": _ref("pos", "stop")},
        "then": [{"type": "set_stop", "price": {"type": "add", "left": _ref("pos", "stop"), "right": _lit(1)}}],
    }
    with pytest.raises(NotRunnable, match="Risk stops did not settle"):
        _buy_then_decide(_with_risk(_initial_stop(-50.0), ratchet))
