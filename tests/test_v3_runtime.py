"""The five-slot v3 runtime against the SPY reference, with a simulated broker (no LEAN)."""

import json
from datetime import date
from pathlib import Path

import pytest

from sigmarail_lab.v3 import runtime
from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, NotRunnable, StrategyRuntime
from sigmarail_spec.document import DocumentError, parse_document

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
# These tests decide before the open, on data through the previous session (ADR 0015); the
# example itself trades at the close (ADR 0096), which tests/test_v3_at_close.py covers.
SPY_DOC["schedule"] = {"decide": "before_open", "minutes": 30}
for _rule in SPY_DOC["execution"]["rules"]:
    for _action in _rule["then"]:
        if _action.get("type") == "order" and _action.get("session") == "close":
            _action["session"] = "open"  # its market order, at the open under before_open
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


# Holding 200 SPY and 1,000 in cash: equity is 200 x 500 + 1,000 = 101,000. Portfolio sizes only what
# isn't held, so the sell comes from a rule that targets 0.
@pytest.mark.parametrize("held, side, want", [(0, "buy", 190), (200, "sell", 0)])
def test_target_without_execution_rule_is_not_runnable(monkeypatch, held, side, want):
    """Check refuses this document before a run (ADR 0072), so the invariant is reached only without it."""
    doc = json.loads(json.dumps(SPY_DOC))
    doc["execution"]["rules"][0]["when"] = {"type": "lit", "value": False}
    if held:
        doc["portfolio"]["rules"] = [{"id": "p1", "label": "Sell", "when": {"type": "lit", "value": True},
                                      "then": [{"type": "exit"}]}]
    with pytest.raises(DocumentError):
        StrategyRuntime(doc, {}, capture_for(DAYS), initial_cash=100_000.0)
    monkeypatch.setattr(runtime, "load_document", parse_document)
    rt = StrategyRuntime(doc, {}, capture_for(DAYS), initial_cash=100_000.0)
    broker = Broker(1_000.0 if held else 100_000.0)
    broker.qty, broker.avg = held, 500.0
    with pytest.raises(NotRunnable) as stopped:
        rt.decide(broker.context(DAYS[1], DAYS[0], {"target": 0.95}))
    assert str(stopped.value) == (
        f"2024-12-03: no Execution rule matched the {side} order for SPY (holding {held} shares, target {want} "
        "shares), so the run stopped. Check should have found this before the run. Add an Execution rule with the "
        f"condition “Order side equals {side}”, save the strategy and run it again.")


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


def test_a_second_decision_on_the_same_data_date_is_skipped():
    # Run 2143c3bd (#138): LEAN fired the 2025-09-09 decision again after it raised, with the
    # same data_through, and the book refused it ("session ... is not after ...").
    rt = StrategyRuntime(SPY_DOC, {}, capture_for(DAYS), initial_cash=100_000.0)
    broker = Broker(100_000.0)
    first = rt.decide(broker.context(DAYS[1], DAYS[0], {"target": 0.95}))
    again = rt.decide(broker.context(DAYS[1], DAYS[0], {"target": 0.95}))

    assert [(i.symbol, i.quantity) for i in first] == [("SPY", 190)]
    assert again == []
    assert rt.records[-1]["skipped"] == "no new data date: data through 2024-12-02 was already decided"
    # The next data date decides normally.
    broker.submit(first, DAYS[1])
    broker.open_session(DAYS[1])
    assert rt.decide(broker.context(DAYS[2], DAYS[1], {"target": 0.95})) == []
    assert "skipped" not in rt.records[-1]
    assert rt.book.positions["SPY"].quantity == 190


def test_an_unpriced_candidate_keeps_its_place_but_its_weight_is_unsized():
    # ADR 0042: SATS is a captured member with no bar on the data date (run 2143c3bd's recycled
    # ticker). The entry rule does not ask for a price, so SATS takes the one slot (allocation
    # runs before orders), and its weight cannot become shares: it is traced as unsized.
    rt = StrategyRuntime(SPY_DOC, {}, capture_for(DAYS, tickers=("SATS", "SPY")), initial_cash=100_000.0)

    intents = rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.95}))

    assert intents == []
    record = rt.records[0]
    assert record["allocation"]["targets"] == {"SATS": 0.95}
    assert record["unsized"] == [{"symbol": "SATS", "target_weight": 0.95,
                                  "reason": "no price for the data date to convert a weight to shares"}]
    assert record["no_price"] == {"holdings": [], "candidates": ["SATS"]}


def _entry_needs_price(doc):
    doc = json.loads(json.dumps(doc))
    rule = doc["portfolio"]["rules"][0]
    rule["when"] = {"type": "all", "items": [rule["when"], {"type": "ref", "ns": "sym", "field": "price_known"}]}
    return doc


def test_an_entry_rule_that_asks_for_a_price_leaves_the_slot_to_priced_candidates():
    # The recipe: add sym.price_known to the entry rule. SATS then matches no Portfolio rule,
    # the ADR 0006 default gives it no target, and SPY gets the slot.
    doc = _entry_needs_price(SPY_DOC)
    doc["portfolio"]["rules"][0]["once"] = "strategy"
    rt = StrategyRuntime(doc, {}, capture_for(DAYS, tickers=("SATS", "SPY")), initial_cash=100_000.0)

    intents = rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.95}))

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", 190)]
    traces = {t["symbol"]: t for t in rt.records[0]["portfolio"]}
    assert [r["status"] for r in traces["SATS"]["rules"]] == ["false"]  # no once spent
    assert [r["status"] for r in traces["SPY"]["rules"]] == ["matched"]
    assert "unsized" not in rt.records[0]


def test_a_share_target_for_a_symbol_never_priced_is_placed_and_lean_s_refusal_is_recorded():
    # ADR 0042 §3: target_quantity is sized in shares and placed, even with no price in the run.
    # It takes the slot and adds no weight. LEAN refuses it at submission (SecurityPriceZero);
    # the next decision records that, with LEAN's reason.
    doc = json.loads(json.dumps(SPY_DOC))
    doc["portfolio"]["rules"][0]["then"] = [{"type": "target_quantity", "quantity": {"type": "lit", "value": 10}}]
    rt = StrategyRuntime(doc, {}, capture_for(DAYS, tickers=("SATS",)), initial_cash=100_000.0)
    broker = Broker(100_000.0)

    intents = rt.decide(broker.context(DAYS[1], DAYS[0], {"target": 0.95}))

    assert [(i.symbol, i.quantity, i.reason["target_quantity"]) for i in intents] == [("SATS", 10, 10)]
    record = rt.records[0]
    assert "unsized" not in record
    assert {"symbol": "SATS", "status": "added", "weight": 0.0,
            "reason": "a share target with no price to weigh it: takes a slot, adds no weight"} in record["allocation"]["decisions"]

    message = "SecurityPriceZero: SATS: The security does not have an accurate price"
    ctx = broker.context(DAYS[2], DAYS[1], {"target": 0.95})
    refused = OrderState(-1, "SATS", 10, "moo", "rejected", DAYS[1], message)
    again = rt.decide(type(ctx)(**{**ctx.__dict__, "last_orders": {"SATS": refused}}))

    assert rt.records[1]["order_results"] == [
        {"order_id": -1, "symbol": "SATS", "quantity": 10, "status": "rejected", "message": message}]
    # Nothing is pending after the refusal, so the author's rule places the target again.
    assert [(i.symbol, i.quantity) for i in again] == [("SATS", 10)]


def test_a_fill_is_recorded_once_at_the_next_decision():
    rt, broker, _ = _buy_then_decide(SPY_DOC)

    assert rt.records[1]["order_results"] == [{"order_id": 1, "symbol": "SPY", "quantity": 190, "status": "filled"}]
    rt.decide(broker.context(DAYS[3], DAYS[2], {"target": 0.95}))
    assert "order_results" not in rt.records[2]


def _held_then_stale(doc):
    """Buy 190 SPY at D1's open, then decide D2 with no SPY bar for D1."""
    rt = StrategyRuntime(doc, {}, capture_for(DAYS), initial_cash=100_000.0)
    broker = Broker(100_000.0)
    broker.submit(rt.decide(broker.context(DAYS[1], DAYS[0], {"target": 0.95})), DAYS[1])
    broker.open_session(DAYS[1])
    ctx = broker.context(DAYS[2], DAYS[1], {"target": 0.95})
    return rt, rt.decide(type(ctx)(**{**ctx.__dict__, "bars": {}}))


def test_a_stale_holding_is_unchanged_by_default_and_rules_see_the_facts():
    rt, intents = _held_then_stale(SPY_DOC)

    assert intents == []  # Portfolio and Risk match nothing: the holding is unchanged (ADR 0006)
    assert rt.records[-1]["no_price"] == {"holdings": ["SPY"], "candidates": []}
    values = rt.book.namespaces("SPY", max_positions=1)
    assert (values[("sym", "price_known")], values[("sym", "sessions_since_price")]) == (False, 1)
    assert values[("acct", "stale_positions")] == 1
    assert values[("acct", "stale_weight")] == pytest.approx(values[("pos", "weight")])


def test_a_risk_rule_can_exit_a_stale_holding_without_a_price():
    # The recipe: exit a holding stale for N sessions. The exit is sized in shares.
    doc = json.loads(json.dumps(SPY_DOC))
    doc["risk"] = {"rules": [{
        "id": "r1", "label": "Exit when stale",
        "when": {"type": "gte", "left": {"type": "ref", "ns": "sym", "field": "sessions_since_price"},
                 "right": {"type": "lit", "value": 1}},
        "then": [{"type": "exit_fraction", "fraction": {"type": "lit", "value": 1}}],
    }]}
    rt, intents = _held_then_stale(doc)

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -190)]
    assert "unsized" not in rt.records[-1]


def _retarget_held(then):
    """SPY_DOC plus a Portfolio rule that sets a new target for the held position."""
    doc = json.loads(json.dumps(SPY_DOC))
    doc["portfolio"]["rules"].append({"id": "p2", "label": "Retarget the holding",
                                      "when": {"type": "ref", "ns": "pos", "field": "is_open"}, "then": [then]})
    return doc


HALF_WHEN_STALE = {
    "id": "r1", "label": "Sell half when stale",
    "when": {"type": "gte", "left": {"type": "ref", "ns": "sym", "field": "sessions_since_price"},
             "right": {"type": "lit", "value": 1}},
    "then": [{"type": "exit_fraction", "fraction": {"type": "lit", "value": 0.5}}],
}


def test_exit_fraction_on_a_stale_holding_after_a_new_target_weight_is_placed_in_shares():
    # ADR 0042 §3: Portfolio's new weight can't become shares without a price; the exit can.
    doc = _retarget_held({"type": "target_weight", "weight": {"type": "lit", "value": 0.5}})
    doc["risk"] = {"rules": [HALF_WHEN_STALE]}
    rt, intents = _held_then_stale(doc)

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -95)]
    # #762: sized in shares from the position, so the intent records no weight.
    assert (intents[0].reason["target_weight"], intents[0].reason["target_quantity"]) == (None, 95)
    assert rt.records[-1]["unsized"] == [{
        "symbol": "SPY", "target_weight": 0.5,
        "reason": "no price for the data date to convert a weight to shares; exit_fraction sized from the position instead"}]


def test_exit_fraction_on_a_stale_holding_after_a_full_portfolio_exit_stays_a_full_exit():
    doc = _retarget_held({"type": "exit"})
    doc["risk"] = {"rules": [HALF_WHEN_STALE]}
    rt, intents = _held_then_stale(doc)

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -190)]
    assert "unsized" not in rt.records[-1]


def test_exit_fraction_after_a_share_target_sells_a_fraction_of_the_shares():
    # Priced or not, an exit after target_quantity is sized from the share target.
    doc = _retarget_held({"type": "target_quantity", "quantity": {"type": "lit", "value": 100}})
    doc["risk"] = {"rules": [{**HALF_WHEN_STALE, "when": {"type": "lit", "value": True}}]}
    _, _, intents = _buy_then_decide(doc)
    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -140)]  # hold 50 of 100

    doc["risk"] = {"rules": [HALF_WHEN_STALE]}
    _, intents = _held_then_stale(doc)
    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -140)]


SHARE_TARGET = {"type": "target_quantity", "quantity": {"type": "lit", "value": 10}}


HALF_WEIGHT = {"type": "target_weight", "weight": {"type": "lit", "value": 0.5}}


def _two_targets(first, second):
    """SPY_DOC plus two Portfolio rules that both match the holding: p2, then p3."""
    doc = _retarget_held(first)
    doc["portfolio"]["rules"].append({"id": "p3", "label": "Lower target",
                                      "when": {"type": "ref", "ns": "pos", "field": "is_open"}, "then": [second]})
    return doc


def _portfolio_trace(rt):
    (trace,) = rt.records[-1]["portfolio"]
    return trace


def test_the_first_of_two_target_weights_wins_and_the_second_is_also_true():
    # ADR 0094: 0.5 of equity is 99 shares, so the 190 held are cut by 91; 0.25 is never set.
    lower = {"type": "target_weight", "weight": {"type": "lit", "value": 0.25}}
    rt, _, intents = _buy_then_decide(_two_targets(HALF_WEIGHT, lower))
    assert rt.records[-1]["allocation"]["targets"] == {"SPY": 0.5}
    assert [(i.symbol, i.quantity, i.reason["target_quantity"]) for i in intents] == [("SPY", -91, 99)]
    trace = _portfolio_trace(rt)
    assert (trace["stopped_by"], trace["also_true"]) == ("p2", ["p3"])


@pytest.mark.parametrize("lower", [HALF_WEIGHT, {"type": "exit"}])
def test_a_share_target_is_kept_when_a_lower_rule_also_matches(lower):
    # ADR 0094 rule 3: one target per symbol; the order goes from 190 shares to the 10 targeted.
    rt, _, intents = _buy_then_decide(_two_targets(SHARE_TARGET, lower))
    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -180)]
    assert (intents[0].reason["target_weight"], intents[0].reason["target_quantity"]) == (None, 10)
    assert _portfolio_trace(rt)["also_true"] == ["p3"]


def test_a_target_weight_leaves_no_share_count_from_a_lower_rule():
    rt, _, intents = _buy_then_decide(_two_targets(HALF_WEIGHT, SHARE_TARGET))
    assert rt.records[-1]["allocation"]["targets"] == {"SPY": 0.5}
    assert [(i.symbol, i.quantity, i.reason["target_quantity"]) for i in intents] == [("SPY", -91, 99)]


def test_a_second_target_in_one_rule_is_dropped_and_the_trace_says_so():
    doc = _retarget_held(SHARE_TARGET)
    doc["portfolio"]["rules"][-1]["then"].append(HALF_WEIGHT)
    rt, _, intents = _buy_then_decide(doc)
    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -180)]
    trace = _portfolio_trace(rt)
    (rule,) = [r for r in trace["rules"] if r["id"] == "p2"]
    assert [e["kind"] for e in rule["effects"]] == ["target_quantity"]
    assert rule["dropped"] == [
        {"type": "target_weight", "reason": "an earlier action in this rule already set the target"}]
    assert "also_true" not in trace


def test_a_risk_exit_sized_in_shares_records_no_target_weight():
    # #762: no slot decided a weight; the intent names the share target only.
    full_exit = {"id": "r1", "label": "Sell all", "when": {"type": "lit", "value": True},
                 "then": [{"type": "exit_fraction", "fraction": {"type": "lit", "value": 1.0}}]}
    _, _, intents = _buy_then_decide(_with_risk(full_exit))
    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -190)]
    assert intents[0].reason == {"target_weight": None, "target_quantity": 0, "setup": "a1"}


def test_a_portfolio_share_target_records_no_target_weight():
    _, _, intents = _buy_then_decide(_retarget_held(SHARE_TARGET))
    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -180)]
    assert intents[0].reason["target_weight"] is None
    assert intents[0].reason["target_quantity"] == 10


def test_stale_weight_can_pause_entries():
    # The recipe: pause on stale valuation, acct.stale_weight > param.max_stale_weight.
    doc = json.loads(json.dumps(SPY_DOC))
    doc["params"]["max_stale_weight"] = {"type": "number", "value": 0.5, "min": 0.0, "max": 1.0}
    doc["risk"] = {"rules": [{
        "id": "r1", "label": "Pause on stale valuation",
        "when": {"type": "gt", "left": {"type": "ref", "ns": "acct", "field": "stale_weight"},
                 "right": {"type": "ref", "ns": "param", "field": "max_stale_weight"}},
        "then": [{"type": "pause_entries", "days": {"type": "lit", "value": 3}}],
    }]}
    rt, intents = _held_then_stale(doc)

    assert intents == []
    assert rt.book.paused
    assert [(r["id"], r["status"]) for r in rt.records[-1]["risk"][0]["rules"]] == [("r1", "matched")]


def test_price_fields_of_a_priced_and_a_never_priced_symbol():
    rt = StrategyRuntime(SPY_DOC, {}, capture_for(DAYS, tickers=("SATS", "SPY")), initial_cash=100_000.0)
    rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.95}))

    spy, sats = rt.book.namespaces("SPY", max_positions=1), rt.book.namespaces("SATS", max_positions=1)
    assert (spy[("sym", "price_known")], spy[("sym", "sessions_since_price")]) == (True, 0)
    assert (sats[("sym", "price_known")], sats[("sym", "sessions_since_price")]) == (False, None)
    assert (spy[("acct", "stale_positions")], spy[("acct", "stale_weight")]) == (0, 0.0)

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
    # r1 set the stop in the first pass; r0 matched on it in the second.
    assert [(r["id"], r["status"], r["pass"]) for r in risk["rules"]] == [("r0", "matched", 2), ("r1", "matched", 1)]
    assert (risk["passes"], risk["stopped_by"]) == (2, "r0")
    pos = rt.book.positions["SPY"]
    assert (pos.stop, pos.initial_stop) == (507.0, 507.0)


def test_a_stop_set_after_the_fill_and_not_breached_holds():
    rt, broker, intents = _buy_then_decide(_with_risk(STOP_EXIT, _initial_stop(-5.0)))

    assert intents == []
    assert rt.book.positions["SPY"].stop == 497.0
    # Once the stop is set and unchanged, Risk runs once per decision.
    assert rt.decide(broker.context(DAYS[3], DAYS[2], {"target": 0.95})) == []
    assert "passes" not in rt.records[2]["risk"][0]


def test_effects_of_the_stop_setting_pass_apply_once():
    # The once rule that sets the stop also pauses entries, cools the symbol down and sells half.
    # It is false once the stop is known, but its effects still apply, once.
    setup = {**_initial_stop(-5.0), "once": "position", "then": _initial_stop(-5.0)["then"] + [
        {"type": "pause_entries", "days": _lit(3)},
        {"type": "cooldown", "sessions": _lit(4)},
        {"type": "exit_fraction", "fraction": _lit(0.5)},
    ]}
    rt, broker, intents = _buy_then_decide(_with_risk(STOP_EXIT, setup))

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -95)]  # half, not three quarters
    assert rt.book.positions["SPY"].stop == 497.0
    assert rt.book.paused
    assert rt.book.symbols["SPY"].cooldown_until_session == rt.book.session + 4
    assert rt.once["risk"].has_fired("position", "r1", "SPY")
    # The once rule does not fire again at a later decision, even with the stop known.
    broker.submit(intents, DAYS[2])
    broker.open_session(DAYS[2])
    rt.decide(broker.context(DAYS[3], DAYS[2], {"target": 0.95}))
    statuses = {r["id"]: r["status"] for r in rt.records[2]["risk"][0]["rules"]}
    assert statuses["r1"] == "skipped"


def _ratchet(once=None):
    rule = {
        "id": "r2", "label": "Raise the stop by 1", "priority": 10,
        "when": {"type": "is_known", "arg": _ref("pos", "stop")},
        "then": [{"type": "set_stop", "price": {"type": "add", "left": _ref("pos", "stop"), "right": _lit(1)}}],
    }
    return {**rule, "once": once} if once else rule


def test_a_stop_relative_to_the_stop_moves_once_per_decision():
    rt, broker, _ = _buy_then_decide(_with_risk(_initial_stop(-50.0), _ratchet()))

    # r1 sets 452, then r2 raises it once on the second pass: 453, not a runaway.
    assert rt.book.positions["SPY"].stop == 453.0
    rt.decide(broker.context(DAYS[3], DAYS[2], {"target": 0.95}))
    assert rt.book.positions["SPY"].stop == 454.0


def test_a_once_stop_ratchet_fires_once_across_passes_and_decisions():
    rt, broker, _ = _buy_then_decide(_with_risk(_initial_stop(-50.0), _ratchet(once="position")))

    assert rt.book.positions["SPY"].stop == 453.0
    rt.decide(broker.context(DAYS[3], DAYS[2], {"target": 0.95}))
    assert rt.book.positions["SPY"].stop == 453.0


def test_exit_fractions_in_two_passes_never_sell_more_than_held():
    # Pass 1: r1 sets the stop at 507 and sells half. Pass 2: r0 sees the stop breached by the
    # fill session's close (505) and sells the rest. 190 shares in all, not more.
    half = {**_initial_stop(5.0), "then": _initial_stop(5.0)["then"] + [
        {"type": "exit_fraction", "fraction": _lit(0.5)}]}
    rt, _, intents = _buy_then_decide(_with_risk(STOP_EXIT, half))

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -190)]
    assert [(r["id"], r["pass"]) for r in rt.records[1]["risk"][0]["rules"] if r["status"] == "matched"] == [
        ("r0", 2), ("r1", 1)]


def test_two_partial_exits_in_two_passes_compound():
    # Each pass sells half of what is left: floor(190 / 2) = 95, then floor(95 / 2) = 47.
    half = {**_initial_stop(-5.0), "then": _initial_stop(-5.0)["then"] + [
        {"type": "exit_fraction", "fraction": _lit(0.5)}]}
    second_half = {"id": "r3", "label": "Half again once a stop is set", "priority": 5,
                   "when": {"type": "is_known", "arg": _ref("pos", "stop")},
                   "then": [{"type": "exit_fraction", "fraction": _lit(0.5)}]}
    _, _, intents = _buy_then_decide(_with_risk(half, second_half))

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -(95 + 47))]


def test_a_later_pass_reads_cooldown_and_pause_set_by_an_earlier_pass():
    setup = {**_initial_stop(-5.0), "then": _initial_stop(-5.0)["then"] + [
        {"type": "cooldown", "sessions": _lit(4)}, {"type": "pause_entries", "days": _lit(3)}]}
    reader = {"id": "r4", "label": "Reads state set this decision", "priority": 5,
              "when": {"type": "all", "items": [{"type": "is_known", "arg": _ref("pos", "stop")},
                                                _ref("sym", "cooldown_active"), _ref("acct", "paused")]},
              "then": [{"type": "exit_fraction", "fraction": _lit(1)}]}
    rt, _, intents = _buy_then_decide(_with_risk(setup, reader))

    assert [(i.symbol, i.quantity) for i in intents] == [("SPY", -190)]
    assert [(r["id"], r["pass"]) for r in rt.records[1]["risk"][0]["rules"] if r["status"] == "matched"] == [
        ("r1", 1), ("r4", 2)]


# --- named setups (ADR 0040) ---------------------------------------------------------------

def _insight_rule(rule_id, setup=None, priority=0):
    insight = {"type": "insight", "direction": "up", "period_days": _lit(1)}
    if setup is not None:
        insight["setup"] = setup
    return {"id": rule_id, "label": rule_id, "priority": priority, "when": _lit(True), "then": [insight]}


def _setup_is(ns, field, name):
    return {"type": "eq", "left": _ref(ns, field), "right": _lit(name)}


def _two_setups(risk_rules=()):
    """Pullback (a1) and breakout (a2, higher priority) both match; Portfolio sizes by setup."""
    doc = json.loads(json.dumps(SPY_DOC))
    doc["alpha"]["rules"] = [_insight_rule("a1"), _insight_rule("breakout_v2", "breakout", priority=5)]
    entry = doc["portfolio"]["rules"][0]
    doc["portfolio"]["rules"] = [
        {**entry, "id": "p_breakout", "when": {"type": "all", "items": [
            *entry["when"]["items"], _setup_is("cand", "setup", "breakout")]}},
        {**entry, "id": "p_pullback", "when": {"type": "all", "items": [
            *entry["when"]["items"], _setup_is("cand", "setup", "a1")]},
         "then": [{"type": "target_weight", "weight": _lit(0.5)}]},
    ]
    if risk_rules:
        doc["risk"] = {"rules": list(risk_rules)}
    return doc


def test_the_first_matching_alpha_rule_names_the_setup_and_portfolio_sizes_by_it():
    rt = StrategyRuntime(_two_setups(), {}, capture_for(DAYS), initial_cash=100_000.0)
    intents = rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.95}))

    # breakout_v2 has the higher priority: its setup wins, so the 0.95 breakout sizing applies.
    assert [(i.symbol, i.quantity, i.reason["setup"]) for i in intents] == [("SPY", 190, "breakout")]
    alpha = rt.records[0]["alpha"][0]
    assert alpha["stopped_by"] == "breakout_v2"
    assert alpha["rules"][0]["effects"][0]["setup"] == "breakout"
    # a1 was also true: before ADR 0040 its insight, the last match, would have won.
    assert alpha["also_true"] == ["a1"]
    # The breakout target ends Portfolio for SPY (ADR 0094); the pullback rule wasn't true.
    portfolio = rt.records[0]["portfolio"][0]
    assert [r["status"] for r in portfolio["rules"]] == ["matched", "skipped"]
    assert "also_true" not in portfolio


def test_the_position_remembers_its_entry_setup_for_risk_rules():
    widen = {"id": "r_breakout", "label": "Wide stop for breakouts",
             "when": {"type": "all", "items": [_setup_is("pos", "entry_setup", "breakout"),
                                               {"type": "not", "item": {"type": "is_known", "arg": _ref("pos", "stop")}}]},
             "then": [{"type": "set_stop", "price": {"type": "sub", "left": _ref("pos", "entry_price"), "right": _lit(20)}}]}
    tight = {**widen, "id": "r_pullback", "when": {"type": "all", "items": [
        _setup_is("pos", "entry_setup", "a1"), widen["when"]["items"][1]]},
        "then": [{"type": "set_stop", "price": {"type": "sub", "left": _ref("pos", "entry_price"), "right": _lit(5)}}]}
    rt, _, intents = _buy_then_decide(_two_setups([widen, tight]))

    assert intents == []
    pos = rt.book.positions["SPY"]
    assert (pos.entry_setup, pos.stop) == ("breakout", 482.0)
    assert rt.records[1]["state"]["entry_setups"] == {"SPY": "breakout"}


def _trail(offset):
    """Raise the stop to ``offset`` below the last close when that is above the stop."""
    level = {"type": "sub", "left": _ref("pos", "last_price"), "right": _lit(offset)}
    return {
        "id": "r2", "label": "Trail", "priority": 20,
        "when": {"type": "gt", "left": level, "right": _ref("pos", "stop")},
        "then": [{"type": "set_stop", "price": level}],
    }


def test_the_record_shows_the_stop_in_force_and_the_state_each_rule_read():
    # ADR 0061 rule 1. r1 sets the initial stop at entry - 5 = 497 in pass 1; r2 then trails it
    # to the last close - 3 in pass 2, and again when the close rises.
    rt, broker, _ = _buy_then_decide(_with_risk(_initial_stop(-5.0), _trail(3.0)))
    rt.decide(broker.context(DAYS[3], DAYS[2], {"target": 0.95}))
    rt.decide(broker.context(date(2024, 12, 6), DAYS[3], {"target": 0.95}))

    stops = [r["stops"] for r in rt.records]
    assert stops == [
        [],  # nothing held yet
        [{"symbol": "SPY", "stop": 502.0, "rule": "r2"}],  # D1 close 505
        [{"symbol": "SPY", "stop": 502.0, "rule": "r2"}],  # D2 close 504: unchanged
        [{"symbol": "SPY", "stop": 505.0, "rule": "r2"}],  # D3 close 508
    ]

    first = {r["id"]: r for r in rt.records[1]["risk"][0]["rules"]}
    # Each rule lists the state paths its condition read, as that pass saw them.
    assert (first["r1"]["status"], first["r1"]["pass"], first["r1"]["read"]) == ("matched", 1, {"pos.stop": None})
    assert (first["r2"]["status"], first["r2"]["pass"]) == ("matched", 2)
    assert first["r2"]["read"] == {"pos.last_price": 505.0, "pos.stop": 497.0}

    held = {r["id"]: r for r in rt.records[2]["risk"][0]["rules"]}
    assert (held["r1"]["status"], held["r1"]["pass"], held["r1"]["read"]) == ("false", 1, {"pos.stop": 502.0})
    assert held["r2"]["read"] == {"pos.last_price": 504.0, "pos.stop": 502.0}


def test_traces_record_the_state_paths_a_condition_read():
    # The SPY reference's Portfolio rule reads pos.is_open and order.is_pending; its Universe
    # rule reads nothing, so it carries no values.
    rt, _ = run(reject_first=False)
    assert "read" not in rt.records[0]["universe"][0]["rules"][0]
    assert rt.records[0]["portfolio"][0]["rules"][0]["read"] == {"pos.is_open": False, "order.is_pending": False}
    assert rt.records[1]["portfolio"][0]["rules"][0]["read"] == {"pos.is_open": True, "order.is_pending": False}


def test_a_rule_skipped_after_it_was_evaluated_keeps_its_evaluation():
    held_long = {"id": "r3", "label": "Held long", "priority": 10,
                 "when": {"type": "gt", "left": _ref("pos", "days_held"), "right": _lit(100)},
                 "then": [{"type": "exit_fraction", "fraction": _lit(1)}]}
    rt, _, _ = _buy_then_decide(_with_risk(STOP_EXIT, _initial_stop(5.0), held_long))
    rules = {r["id"]: r for r in rt.records[1]["risk"][0]["rules"]}
    # r0's full exit in pass 2 stopped r3; the record keeps r3's pass 1 evaluation.
    assert (rules["r3"]["status"], rules["r3"]["pass"], rules["r3"]["read"]) == ("false", 1, {"pos.days_held": 0})
    assert rules["r0"]["read"] == {"pos.stop": 507.0, "pos.last_price": 505.0}


def _rs_doc():
    """Universe includes rs_rating >= 80 and excludes below 50; Alpha goes long above 90."""
    doc = json.loads(json.dumps(SPY_DOC))
    rs = {"type": "ref", "ns": "row", "field": "rs_rating"}
    doc["universe"]["query"]["fields"]["rs_rating"] = rs
    doc["universe"]["query"]["where"] = {"type": "lit", "value": True}
    doc["universe"]["rules"] = [
        {"id": "u1", "label": "Strong", "when": {"type": "gte", "left": rs, "right": {"type": "lit", "value": 80}},
         "then": [{"type": "include"}]},
        {"id": "u2", "label": "Weak", "when": {"type": "lt", "left": rs, "right": {"type": "lit", "value": 50}},
         "then": [{"type": "exclude"}]},
    ]
    doc["alpha"]["rules"][0]["when"] = {"type": "all", "items": [
        {"type": "gt", "left": rs, "right": {"type": "lit", "value": 90}},
        {"type": "not", "item": {"type": "ref", "ns": "pos", "field": "is_open"}}]}
    return doc


def test_traces_record_the_row_fields_a_condition_read_for_the_rows_kept():
    """ADR 0061 rule 1, amended (#805): the row values behind a rule, only for rows the record keeps."""
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "rs_rating"],
        "members": {DAYS[0].isoformat(): [{"ticker": "AAA", "rs_rating": 95}, {"ticker": "BBB", "rs_rating": 60},
                                          {"ticker": "CCC", "rs_rating": 40}]},
    })
    rt = StrategyRuntime(_rs_doc(), {}, capture, initial_cash=100_000.0)
    rt.decide(DecisionContext(
        session=DAYS[1], data_through=DAYS[0], strategy=SPY_DOC, params={}, cash=100_000.0,
        equity=100_000.0, bars={t: Bar(DAYS[0], 50.0, 50.0, 50.0, 50.0, 1e6) for t in ("AAA", "BBB", "CCC")},
        positions={}, open_orders=(), last_orders={}))
    universe = {t["symbol"]: {r["id"]: r for r in t["rules"]} for t in rt.records[-1]["universe"]}
    # A member: each rule it evaluated records the rs_rating it read.
    assert universe["AAA"]["u1"]["read"] == {"row.rs_rating": 95}
    # A row a rule matched (the exclude) is kept, so its values are recorded too.
    assert universe["CCC"]["u2"]["read"] == {"row.rs_rating": 40}
    # A row no rule matched isn't kept: its rules carry no row values.
    assert all("read" not in r for r in universe["BBB"].values())
    # Other slots record row fields beside the state paths, in the order the condition names them.
    (alpha,) = [t for t in rt.records[-1]["alpha"] if t["symbol"] == "AAA"]
    assert alpha["rules"][0]["read"] == {"row.rs_rating": 95, "pos.is_open": False}
