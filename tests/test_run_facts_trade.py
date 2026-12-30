"""runFacts' ``trade`` view: one trade explained from what the run recorded (ADR 0147 rules 12 and 13, #1558)."""

from __future__ import annotations

import copy
import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features.run_facts import get_paper_run_facts, get_run_facts
from sigmarail.features.run_trade import explain_trade, no_trade, strategy_copy
from sigmarail.features.session_record import SessionRecord
from sigmarail.sql_script import split_sql_statements

RUN_ID = "00000000-0000-0000-0000-000000001558"
D1, D2, D3, D4, D5, D6, D7 = (f"2024-07-0{i}" for i in range(1, 8))


def _ref(path: str) -> dict:
    ns, field = path.split(".")
    return {"type": "ref", "ns": ns, "field": field}


def _rule(rule_id: str, label: str, *reads: str) -> dict:
    return {"id": rule_id, "label": label, "when": {"type": "and", "args": [_ref(r) for r in reads]}, "then": []}


STRATEGY = {
    "kind": "sigmarail.strategy", "version": 3, "name": "Made up", "params": {}, "defs": {},
    "regime": {"weights": {"spy_above_sma_200": 1.0}, "threshold": 0.5},
    "universe": {"rules": [_rule("u1", "Liquid", "row.close")]},
    "alpha": {"rules": [_rule("a1", "Breakout", "row.close", "param.lookback", "mkt.spy_above_sma_200"),
                        _rule("a2", "Pullback", "row.close")]},
    "portfolio": {"rules": [_rule("p1", "Risk off", "pos.is_open", "regime.on", "regime.score"),
                            _rule("p2", "Half size", "cand.weight")]},
    "risk": {"rules": [_rule("r1", "Trail the stop", "pos.stop")]},
    "execution": {"rules": [_rule("e1", "At the open", "order.side")]},
}


def _trace(rule_id: str, status: str = "matched", effects: list | None = None, **extra) -> dict:
    return {"id": rule_id, "status": status, "unknown": [], "skipped": None, "effects": effects or [], **extra}


def _slot(*rules: dict, **extra) -> dict:
    return {"symbol": "AAA", "rules": list(rules), "stopped_by": None, **extra}


def _order(order_id: int, submitted: str, filled: str, quantity: int, price: float, slippage: float, **extra) -> dict:
    return {
        "order_id": order_id, "symbol": "AAA", "quantity": quantity, "order_type": "moo", "tag": "v3:e1", "setup": "a1",
        "submitted_for": submitted, "status": "filled", "fill_price": price, "fill_quantity": quantity, "fees": 1.0,
        "events": [{"time": f"{filled}T09:30:00", "status": "filled", "fill_price": price, "fill_quantity": quantity,
                    "fee": 1.0, "message": "", "costs": {"slippage": slippage, "slippage_bps": 5.0}}]} | extra


def _intent(quantity: int, weight: float | None, target: int) -> dict:
    return {"symbol": "AAA", "quantity": quantity, "order_type": "moo", "tag": "v3:e1",
            "reason": {"target_weight": weight, "target_quantity": target, "setup": "a1"}}


def _session(session: str, stops: list | None = None, **extra) -> dict:
    return {"session": session, "regime": {"score": 1.0, "on": True, "market_row": True}, "universe": [], "alpha": [],
            "portfolio": [], "risk": [], "execution": [], "orders": [], "stops": stops or [],
            "allocation": {"limits": {"max_weight": 0.1}, "decisions": [], "targets": {}}} | extra


def _entry(session: str) -> dict:
    """The decision that buys: the rule asks for 20% and the 10% limit cuts it."""
    return _session(
        session,
        universe=[_slot(_trace("u1", read={"row.close": 50.0}), included=True)],
        alpha=[_slot(
            _trace("a1", effects=[{"kind": "insight", "direction": "up", "setup": "a1"}], read={"row.close": 50.0}),
            _trace("a2", "skipped", skipped="stopped by terminal effect of rule 'a1'"))],
        portfolio=[_slot(_trace("p1", "false", read={"pos.is_open": False}),
                         _trace("p2", effects=[{"kind": "target_weight", "weight": 0.2}], read={"cand.weight": None}))],
        allocation={"limits": {"max_weight": 0.1}, "targets": {"AAA": 0.1}, "decisions": [
            {"symbol": "AAA", "status": "capped_max_weight", "weight": 0.1, "reason": "capped to max_weight 0.1"},
            {"symbol": "AAA", "status": "added", "weight": 0.1, "reason": "fits all limits"},
            {"symbol": "BBB", "status": "skipped", "weight": 0.0, "reason": "max_positions 1 reached"}]},
        execution=[_slot(_trace("e1", read={"order.side": "buy"}), quantity=20)],
        orders=[_intent(20, 0.1, 20)])


def _exit(session: str, stop: dict) -> dict:
    return _session(
        session, [stop],
        portfolio=[_slot(_trace("p1", effects=[{"kind": "exit"}], read={"pos.is_open": True}),
                         _trace("p2", "skipped", skipped="stopped by terminal effect of rule 'p1'"))],
        execution=[_slot(_trace("e1", read={"order.side": "sell"}), quantity=-20)],
        orders=[_intent(-20, 0.0, 0)])


def _stop(price: float | None, rule: str | None) -> dict:
    return {"symbol": "AAA", "stop": price, "rule": rule}


def _record() -> dict:
    """AAA is bought on D1 and sold on D3 by p1, then bought again on D5 and still held at the end."""
    days = [D1, D2, D3, D4, D5, D6, D7]
    return {
        "kind": "sigmarail.v3.sessions", "version": 0, "run_spec": {"start": D1, "end": D7},
        "decisions": [{"session": d, "data_through": d, "skipped": False} for d in days],
        "sessions": [{"session": d, "cash": 1.0, "equity": 1.0, "positions": {}} for d in days],
        "slot_records": [
            _entry(D1), _session(D2, [_stop(None, None)]), _exit(D3, _stop(None, None)), _session(D4), _entry(D5),
            _session(D6, [_stop(45.0, "r1")], risk=[_slot(
                _trace("r1", effects=[{"kind": "set_stop", "price": 45.0}], read={"pos.stop": None}))]),
            _session(D7, [_stop(48.0, "r1")], risk=[_slot(
                _trace("r1", effects=[{"kind": "set_stop", "price": 48.0}], read={"pos.stop": 45.0}))])],
        "corporate_actions": [],
        "orders": [_order(1, D1, D1, 20, 50.0, 0.5), _order(2, D3, D3, -20, 55.0, 0.55),
                   _order(3, D5, D5, 20, 52.0, 0.52)],
    }


def _read(record, entry=D1, ticker="AAA", strategy=STRATEGY):
    return explain_trade(SessionRecord(record), ticker, entry, strategy_copy(strategy))


def _steps(facts: dict) -> dict:
    assert [r["step"] for r in facts["rows"]] == ["screen", "alpha", "portfolio", "orders", "stops", "close"]
    return {r["step"]: r for r in facts["rows"]}


def _values(rule: dict) -> dict:
    return {v["field"]: (v["value"], v["gap"]) for v in rule["values"]}


def test_a_closed_trade_reads_in_order_from_the_screen_to_the_rule_that_closed_it():
    facts = _read(_record())
    assert facts["trade"] == {
        "ticker": "AAA", "entry_session": D1, "exit_session": D3, "open": False, "setup": "a1",
        "trades_opened_in_session": 1, "trade_shown": 1, "strategy_copy": True, "note": None}
    steps = _steps(facts)
    assert (steps["screen"]["session"], steps["screen"]["row"], steps["screen"]["row_gap"]) == (D1, None, "Not recorded")
    assert (steps["screen"]["included"], steps["screen"]["rules"][0]["label"]) == (True, "Liquid")
    signal = steps["alpha"]
    assert (signal["session"], signal["setup"], signal["setup_source"]) == (D1, "a1", "order")
    assert (signal["rule"]["id"], signal["rule"]["label"], signal["rule"]["status"]) == ("a1", "Breakout", "matched")
    order = steps["orders"]["orders"][0]
    assert (order["fill_quantity"], order["fill_price"], order["slippage"], order["target_weight"]) == (20, 50.0, 0.5, 0.1)
    assert order["fills"] == [{"time": f"{D1}T09:30:00", "quantity": 20, "price": 50.0, "fee": 1.0, "slippage": 0.5,
                               "slippage_bps": 5.0, "slippage_gap": None}]
    assert order["rule"]["label"] == "At the open"
    assert [o["order_id"] for o in steps["orders"]["orders"]] == [1, 2]
    assert (steps["stops"]["changes"], steps["stops"]["text"]) == ([], "No stop was set.")
    close = steps["close"]
    assert (close["session"], close["how"], close["rule"]["label"]) == (D3, "rule", "Risk off")
    assert _values(close["rule"]) == {"pos.is_open": (True, None), "regime.on": (True, None), "regime.score": (1.0, None)}
    assert (close["risk_switch"]["on"], close["risk_switch"]["score"]) == (True, 1.0)
    assert [(s["field"], s["value"], s["gap"]) for s in close["risk_switch"]["signals"]] == [
        ("mkt.spy_above_sma_200", None, "Not recorded")]


def test_a_second_trade_in_the_ticker_is_its_own_and_reads_as_still_open():
    facts = _read(_record(), D5)
    assert (facts["trade"]["entry_session"], facts["trade"]["exit_session"], facts["trade"]["open"]) == (D5, None, True)
    steps = _steps(facts)
    assert [o["order_id"] for o in steps["orders"]["orders"]] == [3]
    assert (steps["close"]["how"], steps["close"]["text"], steps["close"]["rule"]) == (
        "open", "The trade was still open at the end of the run.", None)


def test_a_target_cut_by_a_limit_says_what_was_asked_and_what_cut_it():
    target = _steps(_read(_record()))["portfolio"]
    assert (target["requested_weight"], target["target_weight"], target["target_quantity"]) == (0.2, 0.1, 20)
    assert target["limited_by"] == [{"symbol": "AAA", "status": "capped_max_weight", "weight": 0.1,
                                     "reason": "capped to max_weight 0.1"}]


def test_every_stop_change_names_the_rule_that_made_it():
    stops = _steps(_read(_record(), D5))["stops"]
    assert [(c["session"], c["stop"], c["rule"]["label"], c["split"]) for c in stops["changes"]] == [
        (D6, 45.0, "Trail the stop", False), (D7, 48.0, "Trail the stop", False)]
    assert (stops["text"], stops["gap"]) == (None, None)


def test_a_trade_closed_by_its_attached_stop_names_the_order_rule_that_set_it():
    record = _record()
    record["orders"][0]["attach_stop"] = 46.0
    record["orders"][1] |= {"order_type": "protective_stop", "tag": "v3:attach_stop:1", "stop": 46.0}
    for index in (1, 2):
        record["slot_records"][index]["stops"] = [_stop(46.0, "e1")]
    steps = _steps(_read(record))
    assert [(c["session"], c["stop"], c["rule"]) for c in steps["stops"]["changes"]] == [
        (D1, 46.0, {"slot": "execution", "id": "e1", "label": "At the open"})]
    assert (steps["close"]["how"], steps["close"]["stop"], steps["close"]["rule"]["label"]) == (
        "stop", 46.0, "At the open")


def test_a_risk_rule_that_sells_everything_closed_the_trade():
    record = _record()
    record["slot_records"][2] |= {"portfolio": [_slot(_trace("p1", "false", read={"pos.is_open": True}))], "risk": [_slot(
        _trace("r1", effects=[{"kind": "exit_fraction", "fraction": 1.0}], read={"pos.stop": None}))]}
    close = _steps(_read(record))["close"]
    assert (close["rule"]["slot"], close["rule"]["label"]) == ("risk", "Trail the stop")


def test_the_three_gaps_stay_apart():
    steps = _steps(_read(_record()))
    breakout, pullback = steps["alpha"]["rules"]
    assert _values(breakout) == {"row.close": (50.0, None), "param.lookback": (None, "Not recorded"),
                                 "mkt.spy_above_sma_200": (None, "Not recorded")}
    assert (pullback["status"], pullback["values"]) == ("skipped", [])
    assert pullback["gap"] == (
        'Not checked: the rule "Breakout" acted first and ended this slot\'s rules for the stock in that session')
    assert _values(steps["portfolio"]["rules"][1]) == {"cand.weight": (None, "No value")}


def test_a_session_with_no_market_row_read_every_market_signal_as_missing():
    record = _record()
    record["slot_records"][0]["regime"] = {"score": None, "on": False, "market_row": False}
    signal = _steps(_read(record))["alpha"]
    assert _values(signal["rule"])["mkt.spy_above_sma_200"] == (None, "No value")
    assert (signal["risk_switch"]["on"], signal["risk_switch"]["gap"]) == (False, "No value")


@pytest.mark.parametrize("strategy", [None, {"SchemaVersion": 2}], ids=["no copy", "not version 3"])
def test_without_a_strategy_copy_rules_are_named_by_their_ids(strategy):
    facts = _read(_record(), strategy=strategy)
    assert facts["trade"]["strategy_copy"] is False
    assert facts["trade"]["note"] == (
        "No copy of the strategy is stored with this run, so rules are named by their IDs. Whether a rule read the "
        "risk switch, a market signal or a parameter can't be shown.")
    steps = _steps(facts)
    assert steps["close"]["rule"]["label"] == "p1"
    assert _values(steps["close"]["rule"]) == {"pos.is_open": (True, None)}
    assert (steps["close"]["risk_switch"]["signals"], steps["close"]["risk_switch"]["signals_gap"]) == (
        None, "Not recorded")


def test_what_an_older_run_lacks_reads_as_not_recorded():
    record = copy.deepcopy(_record())
    del record["orders"][0]["events"][0]["costs"]
    for session in record["slot_records"]:
        del session["stops"], session["regime"]
        session["portfolio"] = []
    steps = _steps(_read(record))
    order = steps["orders"]["orders"][0]
    assert (order["slippage"], order["slippage_gap"], order["fills"][0]["slippage_gap"]) == (
        None, "Not recorded", "Not recorded")
    assert (steps["stops"]["text"], steps["stops"]["gap"]) == (None, "Not recorded")
    assert (steps["close"]["how"], steps["close"]["rule"], steps["close"]["gap"]) == (None, None, "Not recorded")


def test_a_delisting_sale_is_the_engines_and_no_rule_is_named():
    record = _record()
    record["orders"][1] |= {"order_type": None, "tag": ""}
    record["orders"][1]["events"][0] |= {"message": "Liquidate from delisting", "fee": 0.0, "costs": None}
    steps = _steps(_read(record))
    assert (steps["close"]["how"], steps["close"]["rule"], steps["close"]["text"]) == (
        "delisted", None, "The stock was delisted, so the backtest engine sold the position.")
    sale = steps["orders"]["orders"][1]
    assert (sale["slippage"], sale["decided_by"], sale["decided_by_gap"], sale["rule"]) == (0.0, None, None, None)


@pytest.mark.parametrize("ticker, entry, day", [("AAA", D2, "2 July 2024"), ("FOXA", D1, "1 July 2024")])
def test_no_such_trade_says_so_and_what_to_do(ticker, entry, day):
    assert _read(_record(), entry, ticker) is None
    assert no_trade(ticker, entry) == (
        f"This run opened no trade in {ticker} on {day}. Read the run's orders and fills to find the session of the "
        "trade's first fill.")


def test_a_paper_deployment_says_what_it_cannot_answer():
    facts = get_paper_run_facts(None, "trade", tickers=["AAA"], entry_session=D1, run_id="paper:1")
    assert (facts["run_id"], facts["rows"], facts["trade"]) == ("paper:1", [], None)
    assert facts["reason"] == (
        "A paper deployment's record doesn't hold fills or how a position closed, so its trades can't be explained. "
        "Read the deployment's sessions to see what each one decided.")


@pytest.mark.parametrize("tickers, entry", [(None, D1), (["AAA", "BBB"], D1), (["AAA"], None)])
def test_the_trade_view_needs_one_ticker_and_the_entry_session(tickers, entry):
    assert get_run_facts(None, RUN_ID, "trade", tickers=tickers, entry_session=entry) == {
        "code": "invalid_argument",
        "error": "The trade view explains one trade at a time. Pass one ticker, and the session of the trade's first "
                 "fill as the entry session."}


def test_an_entry_session_belongs_to_the_trade_view_only():
    assert get_run_facts(None, RUN_ID, "alpha", entry_session=D1) == {
        "code": "invalid_argument",
        "error": "An entry session can be used only with the trade view, because it picks out one trade. Leave it out, "
                 "or choose the trade view and pass one ticker."}


# --- which rule an order names (ADR 0084) ---------------------------------------------------------------

CUT = {"kind": "exit_fraction", "fraction": 0.5}


def _named(slot: str, rule_id: str, label: str) -> dict:
    return {"slot": slot, "id": rule_id, "label": label}


def test_an_order_names_the_only_rule_that_set_its_target():
    entry, sale = _steps(_read(_record()))["orders"]["orders"]
    assert (entry["decided_by"], entry["decided_by_gap"], entry["traced_rules"]) == (
        _named("portfolio", "p2", "Half size"), None, [_named("portfolio", "p2", "Half size")])
    assert sale["decided_by"] == _named("portfolio", "p1", "Risk off")


def test_an_order_with_two_candidate_rules_names_neither_and_lists_both():
    record = _record()
    record["slot_records"][2] |= {
        "portfolio": [_slot(_trace("p1", "false"), _trace("p2", effects=[{"kind": "target_weight", "weight": 0.05}]))],
        "risk": [_slot(_trace("r1", effects=[CUT]))]}
    steps = _steps(_read(record))
    both = [_named("portfolio", "p2", "Half size"), _named("risk", "r1", "Trail the stop")]
    sale, close = steps["orders"]["orders"][1], steps["close"]
    assert (sale["decided_by"], sale["decided_by_gap"], sale["traced_rules"]) == (None, "Not recorded", both)
    assert (close["how"], close["rule"], close["gap"]) == ("rule", None, "Not recorded")
    assert [{k: rule[k] for k in ("slot", "id", "label")} for rule in close["rules"]] == both


def test_a_buy_that_risk_also_cut_names_neither_rule():
    record = _record()
    record["slot_records"][0]["risk"] = [_slot(_trace("r1", effects=[CUT]))]
    entry = _steps(_read(record))["orders"]["orders"][0]
    assert (entry["decided_by"], [r["id"] for r in entry["traced_rules"]]) == (None, ["p2", "r1"])


@pytest.mark.parametrize("effect", [{"kind": "exit"}, {"kind": "target_weight", "weight": 0.0},
                                    {"kind": "target_quantity", "quantity": 0}], ids=lambda e: e["kind"])
def test_a_full_portfolio_exit_counts_alone(effect):
    record = _record()
    record["slot_records"][2] |= {"portfolio": [_slot(_trace("p1", effects=[effect]))],
                                  "risk": [_slot(_trace("r1", effects=[CUT]))]}
    steps = _steps(_read(record))
    assert steps["orders"]["orders"][1]["decided_by"] == _named("portfolio", "p1", "Risk off")
    assert (steps["close"]["rule"]["label"], steps["close"]["gap"]) == ("Risk off", None)


def test_two_insight_rules_in_one_session_leave_the_alpha_rule_not_recorded():
    record = _record()
    insight = {"kind": "insight", "direction": "up", "setup": "a1"}
    record["slot_records"][0]["alpha"] = [_slot(_trace("a1", effects=[insight]), _trace("a2", effects=[insight]))]
    signal = _steps(_read(record))["alpha"]
    assert (signal["session"], signal["rule"], signal["gap"]) == (D1, None, "Not recorded")
    assert [r["label"] for r in signal["rules"]] == ["Breakout", "Pullback"]


@pytest.mark.parametrize("setup", [None, "breakout"], ids=["rules without a setup", "rules with a setup"])
def test_two_insight_rules_and_no_setup_on_the_order_leave_the_setup_not_recorded(setup):
    record = _record()
    record["orders"][0]["setup"] = None
    insight = {"kind": "insight", "direction": "up", "setup": setup}
    record["slot_records"][0]["alpha"] = [_slot(_trace("a1", effects=[insight]), _trace("a2", effects=[insight]))]
    facts = _read(record)
    signal = _steps(facts)["alpha"]
    assert (facts["trade"]["setup"], signal["setup"], signal["setup_source"]) == (None, None, "not_recorded")
    assert (signal["session"], signal["rule"], signal["gap"]) == (D1, None, "Not recorded")


def test_one_insight_rule_and_no_setup_on_the_order_still_gives_the_setup():
    record = _record()
    record["orders"][0]["setup"] = None
    record["slot_records"][0]["alpha"] = [_slot(_trace("a1", effects=[{"kind": "insight", "direction": "up"}]))]
    facts = _read(record)
    signal = _steps(facts)["alpha"]
    assert (facts["trade"]["setup"], signal["setup"], signal["setup_source"]) == ("a1", "a1", "alpha_rule")


# --- why a rule was skipped -----------------------------------------------------------------------------

@pytest.mark.parametrize("reason, text", [
    ("stopped by terminal effect of rule 'p1'",
     'Not checked: the rule "Risk off" acted first and ended this slot\'s rules for the stock in that session'),
    ("once per position: already fired", "Not checked: this rule acts at most once per position, and it already had"),
    ("once per symbol: already fired", "Not checked: this rule acts at most once per stock in a run, and it already had"),
    ("once per strategy: already fired", "Not checked: this rule acts at most once in a run, and it already had"),
    ("some other reason", "Not checked: some other reason"),
    (None, "Not checked: no reason was recorded")])
def test_a_skipped_rule_says_why(reason, text):
    record = _record()
    record["slot_records"][2]["portfolio"][0]["rules"][1]["skipped"] = reason
    assert _steps(_read(record))["close"]["rules"][1]["gap"] == text


def test_without_a_strategy_copy_a_skip_names_the_rule_by_its_id():
    assert _steps(_read(_record(), strategy=None))["close"]["rules"][1]["gap"] == (
        'Not checked: the rule "p1" acted first and ended this slot\'s rules for the stock in that session')


@pytest.mark.parametrize("slot, session, rule, label", [("portfolio", 2, 1, "Risk off"), ("alpha", 0, 1, "Breakout")])
def test_a_stopped_rule_whose_condition_was_also_true_was_checked_but_not_used(slot, session, rule, label):
    record = _record()
    trace = record["slot_records"][session][slot][0]
    trace["also_true"] = [trace["rules"][rule]["id"]]
    row = _steps(_read(record))["close" if slot == "portfolio" else "alpha"]
    assert row["rules"][rule]["gap"] == (
        f'Not used: the rule "{label}" acted first and ended this slot\'s rules for the stock in that session. '
        "This rule's condition was also true.")


# --- definitions, limits, and stops over adds, part sales and splits -------------------------------------

def test_a_rule_that_reads_through_a_definition_lists_what_the_definition_reads():
    strategy = copy.deepcopy(STRATEGY)
    strategy["defs"] = {"trend": {"type": "and", "args": [_ref("def.above"), _ref("param.lookback")]},
                        "above": {"type": "and", "args": [_ref("row.close"), _ref("mkt.spy_above_sma_200")]}}
    strategy["alpha"]["rules"][0]["when"] = _ref("def.trend")
    assert _values(_steps(_read(_record(), strategy=strategy))["alpha"]["rule"]) == {
        "row.close": (50.0, None), "mkt.spy_above_sma_200": (None, "Not recorded"),
        "param.lookback": (None, "Not recorded")}


def test_a_target_nothing_cut_has_an_empty_list_and_no_gap():
    record = _record()
    record["slot_records"][0]["allocation"]["decisions"] = [
        {"symbol": "AAA", "status": "added", "weight": 0.2, "reason": "fits all limits"}]
    target = _steps(_read(record))["portfolio"]
    assert (target["limited_by"], target["limited_by_gap"]) == ([], None)
    assert (target["requested_weight"], target["requested_gap"]) == (0.2, None)


@pytest.mark.parametrize("missing, requested", [
    ({"allocation": None}, (0.2, None)),
    ({"allocation": {"limits": {}, "decisions": [], "targets": {}}}, (0.2, None)),
    ({"portfolio": [], "allocation": {"decisions": [{"symbol": "AAA", "status": "added", "weight": 0.1}]}},
     (None, "Not recorded"))], ids=["no allocation", "no decision", "no rule trace"])
def test_a_limit_the_run_did_not_record_is_unknown_not_absent(missing, requested):
    record = _record()
    record["slot_records"][0] |= missing
    target = _steps(_read(record))["portfolio"]
    assert (target["limited_by"], target["limited_by_gap"]) == (None, "Not recorded")
    assert (target["requested_weight"], target["requested_gap"]) == requested


def test_a_cut_is_still_listed_when_the_rule_trace_is_missing():
    record = _record()
    record["slot_records"][0]["portfolio"] = []
    target = _steps(_read(record))["portfolio"]
    assert ([d["status"] for d in target["limited_by"]], target["limited_by_gap"]) == (["capped_max_weight"], None)


def _two_order_rules() -> dict:
    strategy = copy.deepcopy(STRATEGY)
    strategy["execution"]["rules"].append(_rule("e2", "Add at the stop", "order.side"))
    return strategy


def _with_add(first_stop: float | None, add_stop: float) -> dict:
    """AAA is bought on D1, added to on D2 by e2 with a stop of its own, and closed by a stop."""
    record = _record()
    record["orders"][0]["attach_stop"] = first_stop
    record["orders"].insert(1, _order(4, D2, D2, 10, 54.0, 0.27, tag="v3:e2", attach_stop=add_stop))
    record["slot_records"][1]["stops"] = [_stop(first_stop, "e1" if first_stop else None)]
    return record


def _stopped(record: dict, day: str, price: float, quantity: int = -30, entry_order_id: int = 4) -> dict:
    record["orders"][2] = _order(5, day, day, quantity, price, 0.55, order_type="protective_stop", stop=price,
                                 tag=f"v3:attach_stop:{entry_order_id}", entry_order_id=entry_order_id)
    return record


def _changes(steps: dict) -> list:
    return [(c["session"], c["stop"], c["rule"] and (c["rule"]["slot"], c["rule"]["label"]), c["split"])
            for c in steps["stops"]["changes"]]


def test_an_adds_stop_hit_before_the_next_decision_closed_the_trade():
    steps = _steps(_read(_stopped(_with_add(None, 51.0), D2, 51.0), strategy=_two_order_rules()))
    assert _changes(steps) == [(D2, 51.0, ("execution", "Add at the stop"), False)]
    assert steps["stops"]["text"] is None
    assert (steps["close"]["session"], steps["close"]["stop"], steps["close"]["rule"]["label"]) == (
        D2, 51.0, "Add at the stop")


def test_the_closing_stop_is_the_one_the_protective_order_carried():
    # The add's stop joined at 51, but the order that sold still carried the first entry's 46.
    record = _stopped(_with_add(46.0, 51.0), D2, 46.0, entry_order_id=1)
    steps = _steps(_read(record, strategy=_two_order_rules()))
    assert _changes(steps) == [(D1, 46.0, ("execution", "At the open"), False),
                               (D2, 51.0, ("execution", "Add at the stop"), False)]
    assert (steps["close"]["stop"], steps["close"]["rule"]["label"]) == (46.0, "At the open")


def test_an_adds_resting_stop_keeps_its_slot_and_label_at_the_next_decision():
    record = _stopped(_with_add(46.0, 51.0), D3, 51.0)
    record["slot_records"][2]["stops"] = [_stop(51.0, "e2")]
    steps = _steps(_read(record, strategy=_two_order_rules()))
    assert _changes(steps) == [(D1, 46.0, ("execution", "At the open"), False),
                               (D2, 51.0, ("execution", "Add at the stop"), False)]
    assert steps["close"]["rule"] == _named("execution", "e2", "Add at the stop")


def test_a_closing_stop_no_record_explains_is_not_recorded():
    record = _record()
    record["orders"][1] |= {"order_type": "protective_stop", "tag": "v3:attach_stop:1", "stop": 47.0}
    steps = _steps(_read(record))
    assert (steps["stops"]["changes"], steps["stops"]["text"], steps["stops"]["gap"]) == ([], None, "Not recorded")
    assert (steps["close"]["how"], steps["close"]["stop"], steps["close"]["rule"], steps["close"]["gap"]) == (
        "stop", 47.0, None, "Not recorded")


def _set_stop(session: str, price: float) -> dict:
    """A decision whose Risk rule r1 sets the stop, so the record holds it in force."""
    return _session(session, [_stop(price, "r1")], risk=[_slot(
        _trace("r1", effects=[{"kind": "set_stop", "price": price}], read={"pos.stop": None}))])


def _at_close(*later: dict, orders: tuple = ()) -> dict:
    """Trade at the close: decided at D1's close, AAA's limit buy fills during D2, whose close decision sees it."""
    record = _record()
    record["slot_records"] = [_entry(D1), *later]
    record["orders"] = [_order(1, D1, D2, 20, 50.0, 0.0, order_type="limit_day", limit=50.0), *orders]
    return record


TRAILED = (D2, 48.0, ("risk", "Trail the stop"), False)


def test_at_close_a_stop_set_in_the_fill_session_is_read_when_a_limit_sale_closes():
    decided = _set_stop(D2, 48.0)
    decided["portfolio"] = [_slot(_trace("p1", effects=[{"kind": "exit"}], read={"pos.is_open": True}))]
    record = _at_close(decided, _session(D3), orders=(
        _order(2, D2, D3, -20, 55.0, 0.0, order_type="limit_day", limit=55.0),))
    steps = _steps(_read(record, D2))
    assert (_changes(steps), steps["stops"]["text"], steps["stops"]["gap"]) == ([TRAILED], None, None)
    assert (steps["close"]["session"], steps["close"]["decided_on"], steps["close"]["rule"]["label"]) == (
        D3, D2, "Risk off")


def test_at_close_a_stop_set_in_the_fill_session_is_the_rule_that_closed_the_trade():
    record = _at_close(_set_stop(D2, 48.0), _session(D3), orders=(
        _order(2, D2, D3, -20, 48.0, 0.48, order_type="protective_stop", stop=48.0, tag="v3:attach_stop:replaced-AAA"),))
    steps = _steps(_read(record, D2))
    assert _changes(steps) == [TRAILED]
    close = steps["close"]
    assert (close["session"], close["how"], close["stop"], close["gap"]) == (D3, "stop", 48.0, None)
    assert (close["rule"]["slot"], close["rule"]["label"]) == ("risk", "Trail the stop")


def test_at_close_a_held_positions_stop_is_dated_by_the_decision_that_set_it():
    steps = _steps(_read(_at_close(_set_stop(D2, 48.0), _session(D3, [_stop(48.0, "r1")])), D2))
    assert _changes(steps) == [TRAILED]
    assert steps["close"]["how"] == "open"


def test_at_close_an_adds_stop_comes_before_the_stop_its_fill_sessions_decision_set():
    add = _order(4, D2, D3, 10, 54.0, 0.0, order_type="limit_day", limit=54.0, tag="v3:e2", attach_stop=51.0)
    record = _at_close(_session(D2, [_stop(None, None)]), _set_stop(D3, 52.0), _session(D4, [_stop(52.0, "r1")]),
                       orders=(add,))
    assert _changes(_steps(_read(record, D2, strategy=_two_order_rules()))) == [
        (D3, 51.0, ("execution", "Add at the stop"), False), (D3, 52.0, ("risk", "Trail the stop"), False)]


def test_at_open_an_adds_stop_comes_after_the_stop_its_own_decision_set():
    record = _with_add(None, 51.0)
    record["slot_records"] = [_entry(D1), _set_stop(D2, 47.0), _set_stop(D3, 52.0)]
    record["orders"] = record["orders"][:2]
    assert _changes(_steps(_read(record, strategy=_two_order_rules()))) == [
        (D2, 47.0, ("risk", "Trail the stop"), False), (D2, 51.0, ("execution", "Add at the stop"), False),
        (D3, 52.0, ("risk", "Trail the stop"), False)]


def _stop_sale(submitted: str, price: float) -> dict:
    return _order(2, submitted, D3, -20, price, 0.48, order_type="protective_stop", stop=price,
                  tag="v3:attach_stop:replaced-AAA")


def test_at_close_a_trade_reopened_in_the_session_a_stop_closed_it_owns_that_sessions_stop():
    # The 48 stop sells during D3, then the add decided at D2's close fills: D3's decision sees only the new trade.
    add = _order(4, D2, D3, 10, 47.0, 0.0, order_type="limit_day", limit=47.0)
    record = _at_close(_set_stop(D2, 48.0), _set_stop(D3, 45.0), _session(D4, [_stop(45.0, "r1")]),
                       orders=(_stop_sale(D2, 48.0), add))
    old, new = _read(record, D2), _read(record, D3)
    assert (old["trade"]["exit_session"], _changes(_steps(old))) == (D3, [TRAILED])
    assert (_steps(old)["close"]["stop"], _steps(old)["close"]["rule"]["label"]) == (48.0, "Trail the stop")
    assert (new["trade"]["open"], _changes(_steps(new))) == (
        True, [(D3, 45.0, ("risk", "Trail the stop"), False)])


@pytest.mark.parametrize("reopened", [False, True], ids=["no reopen", "reopened after the decision"])
def test_at_open_the_closing_sessions_own_stop_stays_with_the_trade_it_closed(reopened):
    record = _at_close(_set_stop(D2, 48.0), _set_stop(D3, 52.0))
    record["orders"] = [_order(1, D1, D1, 20, 50.0, 0.0), _stop_sale(D3, 52.0)]
    if reopened:
        record["orders"].append(_order(4, D3, D3, 10, 51.0, 0.0, order_type="limit_day", limit=51.0))
    steps = _steps(_read(record))
    assert _changes(steps) == [TRAILED, (D3, 52.0, ("risk", "Trail the stop"), False)]
    assert (steps["close"]["session"], steps["close"]["stop"]) == (D3, 52.0)


def test_a_part_sale_is_in_the_trade_and_the_last_sale_closes_it():
    record = _record()
    record["orders"].insert(1, _order(4, D2, D2, -8, 53.0, 0.21))
    record["orders"][2] = _order(2, D3, D3, -12, 55.0, 0.33)
    record["slot_records"][1]["risk"] = [_slot(_trace("r1", effects=[{"kind": "exit_fraction", "fraction": 0.4}]))]
    facts = _read(record)
    steps = _steps(facts)
    assert [(o["order_id"], o["session"], o["fill_quantity"], o["decided_by"]["label"])
            for o in steps["orders"]["orders"]] == [
        (1, D1, 20, "Half size"), (4, D2, -8, "Trail the stop"), (2, D3, -12, "Risk off")]
    assert (facts["trade"]["exit_session"], steps["close"]["rule"]["label"]) == (D3, "Risk off")


def test_a_split_rescales_the_stop_and_the_trade_still_closes():
    record = _record()
    record["corporate_actions"] = [{"type": "split", "symbol": "AAA", "session": D3, "quantity_after": 40}]
    record["orders"][0]["attach_stop"] = 46.0
    record["slot_records"][1]["stops"] = [_stop(46.0, "e1")]
    record["slot_records"][2]["stops"] = [_stop(23.0, "e1")]
    record["orders"][1] = _order(2, D3, D3, -40, 23.0, 0.46, order_type="protective_stop", stop=23.0,
                                 tag="v3:attach_stop:1")
    facts = _read(record)
    steps = _steps(facts)
    assert _changes(steps) == [(D1, 46.0, ("execution", "At the open"), False),
                               (D3, 23.0, ("execution", "At the open"), True)]
    assert (facts["trade"]["exit_session"], steps["close"]["stop"], steps["close"]["rule"]["label"]) == (
        D3, 23.0, "At the open")


def test_two_trades_opened_in_one_session_say_how_many_and_which_is_shown():
    record = _record()
    record["orders"][1] = _order(2, D1, D1, -20, 46.0, 0.46, order_type="protective_stop", stop=46.0,
                                 tag="v3:attach_stop:1")
    record["orders"][1]["events"][0]["time"] = f"{D1}T10:00:00"
    record["orders"][2] = _order(3, D1, D1, 15, 48.0, 0.36)
    record["orders"][2]["events"][0]["time"] = f"{D1}T11:00:00"
    facts = _read(record)
    assert (facts["trade"]["trades_opened_in_session"], facts["trade"]["trade_shown"]) == (2, 1)
    assert [o["order_id"] for o in _steps(facts)["orders"]["orders"]] == [1, 2]


# --- the stored record, read from a real ClickHouse ---------------------------------------------------

DB = "t1558_run_facts_trade"
SCHEMA = Path(__file__).parents[1] / "studio" / "screens" / "sql" / "schema"


def _connect(database: str = "default"):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database, autogenerate_session_id=False)


@pytest.fixture
def artifacts(sigmarail_clickhouse_service):
    """An empty ``strategy_run_artifacts``, in a database of this file's own."""
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB} SYNC")
    admin.command(f"CREATE DATABASE {DB}")
    client = _connect(DB)
    for file in ("03-strategy-run-artifacts.sql", "04-strategy-run-artifacts-v3-sessions.sql"):
        for statement in split_sql_statements((SCHEMA / file).read_text()):
            client.command(statement)
    yield client
    client.close()
    admin.command(f"DROP DATABASE {DB} SYNC")
    admin.close()


def _store(client, record: dict, run_id: str = RUN_ID, *, saved: str = "2024-07-08 00:00:00", **encoding) -> None:
    client.insert("strategy_run_artifacts",
                  [[run_id, "made-up", datetime(2024, 7, 8), "v3_sessions", encode(json.dumps(record), **encoding),
                    datetime.fromisoformat(saved)]],
                  column_names=["run_id", "strategy_id", "run_timestamp", "artifact_type", "artifact_json",
                                "created_at"])


def _facts(client, entry: str = D1, ticker: str = "AAA") -> dict:
    return get_run_facts(client, RUN_ID, "trade", tickers=[ticker], entry_session=entry, strategy=STRATEGY)


def test_the_stored_record_is_read_and_its_sessions_counted(artifacts):
    _store(artifacts, _record(), inline_bytes=1000)  # stored compressed, as a long run's is
    other = _record()
    other["orders"] = []
    _store(artifacts, other, "00000000-0000-0000-0000-000000001559")
    closed, still_open = _facts(artifacts), _facts(artifacts, D5)
    keys = ("view", "from", "to", "sessions_total", "reason")
    assert [closed[k] for k in keys] == ["trade", D1, D3, 7, None]
    assert [still_open[k] for k in keys] == ["trade", D5, D7, 7, None]
    assert {k: closed[k] for k in ("trade", "rows")} == _read(_record())


def test_a_record_saved_again_replaces_the_first(artifacts):
    first = _record()
    first["orders"] = []
    _store(artifacts, first, saved="2024-07-08 00:00:00")
    _store(artifacts, _record(), saved="2024-07-09 00:00:00")
    assert _facts(artifacts)["trade"]["exit_session"] == D3


def test_a_stored_run_without_that_trade_is_not_found(artifacts):
    _store(artifacts, _record())
    assert _facts(artifacts, D2) == {"code": "not_found", "error": no_trade("AAA", D2)}


def test_a_run_with_no_session_record_gives_the_reason(artifacts):
    facts = _facts(artifacts)
    assert (facts["rows"], facts["trade"], facts["sessions_total"]) == ([], None, None)
    assert facts["reason"] == (
        "This run has no session record, so its trades can't be explained. Its report is still available.")
