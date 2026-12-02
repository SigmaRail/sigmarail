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


def test_a_share_target_for_a_symbol_never_priced_is_unsized():
    doc = json.loads(json.dumps(SPY_DOC))
    doc["portfolio"]["rules"][0]["then"] = [{"type": "target_quantity", "quantity": {"type": "lit", "value": 10}}]
    rt = StrategyRuntime(doc, {}, capture_for(DAYS, tickers=("SATS",)), initial_cash=100_000.0)

    assert rt.decide(Broker(100_000.0).context(DAYS[1], DAYS[0], {"target": 0.95})) == []
    assert rt.records[0]["unsized"] == [{"symbol": "SATS", "target_quantity": 10,
                                         "reason": "no price in this run to weigh a share target"}]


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
    assert [r["status"] for r in rt.records[0]["portfolio"][0]["rules"]] == ["matched", "false"]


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
