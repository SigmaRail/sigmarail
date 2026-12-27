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
    return explain_trade(record, ticker, entry, strategy_copy(strategy))


def _steps(facts: dict) -> dict:
    assert [r["step"] for r in facts["rows"]] == ["screen", "alpha", "portfolio", "orders", "stops", "close"]
    return {r["step"]: r for r in facts["rows"]}


def _values(rule: dict) -> dict:
    return {v["field"]: (v["value"], v["gap"]) for v in rule["values"]}


def test_a_closed_trade_reads_in_order_from_the_screen_to_the_rule_that_closed_it():
    facts = _read(_record())
    assert facts["trade"] == {
        "ticker": "AAA", "entry_session": D1, "exit_session": D3, "open": False, "setup": "a1",
        "trades_opened_in_session": 1, "strategy_copy": True, "note": None}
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
        "open", "Still open at the end of the run.", None)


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
    record["orders"][1] |= {"order_type": "protective_stop", "tag": "v3:attach_stop:1"}
    for index in (1, 2):
        record["slot_records"][index]["stops"] = [_stop(46.0, "e1")]
    steps = _steps(_read(record))
    assert [(c["session"], c["stop"], c["rule"]) for c in steps["stops"]["changes"]] == [
        (D1, 46.0, {"slot": "execution", "id": "e1", "label": "At the open"})]
    assert (steps["close"]["how"], steps["close"]["rule"]["label"]) == ("stop", "At the open")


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
    assert pullback["gap"] == "Not checked: stopped by terminal effect of rule 'a1'"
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
        "No copy of the strategy is stored with this run, so rules are named by their IDs, and market signals "
        "and parameters they read can't be listed.")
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
    assert steps["orders"]["orders"][1]["slippage"] == 0.0


@pytest.mark.parametrize("ticker, entry, day", [("AAA", D2, "2 July 2024"), ("FOXA", D1, "1 July 2024")])
def test_no_such_trade_says_so_and_what_to_do(ticker, entry, day):
    assert _read(_record(), entry, ticker) is None
    assert no_trade(ticker, entry) == (
        f"This run opened no trade in {ticker} on {day}. Read the run's trades to find the session of its first fill.")


def test_a_paper_deployment_says_what_it_cannot_answer():
    facts = get_paper_run_facts(None, "trade", tickers=["AAA"], entry_session=D1, run_id="paper:1")
    assert (facts["run_id"], facts["rows"], facts["trade"]) == ("paper:1", [], None)
    assert facts["reason"] == (
        "A paper deployment's record doesn't hold its fills or how a position closed, so its trades can't be "
        "explained. Read its sessions to see what each one decided.")


@pytest.mark.parametrize("tickers, entry", [(None, D1), (["AAA", "BBB"], D1), (["AAA"], None)])
def test_the_trade_view_needs_one_ticker_and_the_entry_session(tickers, entry):
    assert get_run_facts(None, RUN_ID, "trade", tickers=tickers, entry_session=entry) == {
        "code": "invalid_argument",
        "error": "The trade view explains one trade. Pass one ticker and the session of the trade's first fill."}


def test_an_entry_session_belongs_to_the_trade_view_only():
    assert get_run_facts(None, RUN_ID, "alpha", entry_session=D1) == {
        "code": "invalid_argument",
        "error": "An entry session can be used only with the trade view. Leave it out, or choose the trade view and "
                 "pass one ticker."}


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
