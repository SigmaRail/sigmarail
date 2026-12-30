"""A new run keeps its own copy of the values its rules read (ADR 0147 rule 14, #1560).

Market signals once per session, each ordered ticker's screen row once per session, and the
parameters once per run. The runtime is driven with hand-built decision contexts, no LEAN.
"""

from __future__ import annotations

import copy
import importlib
import json
import sys
import types
from datetime import date
from itertools import pairwise

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features.run_facts import get_run_facts
from sigmarail_lab.v3 import runtime
from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderIntent, Position
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from tests.test_v3_pyramiding import SPY_DOC, lit, ref

DAYS = [date(2025, 1, d) for d in (2, 3, 6, 7)]
CLOSES = {"AAA": 50.0, "BBB": 20.0}
SIGNALS = {"s_ma200_macro": 0.8, "s_breadth200": 0.6, "s_vix": 1.0}


def _doc(*, reads_market: bool) -> dict:
    """Two tickers from the screen; bought while closed, and sold when ``row.sector`` changes."""
    doc = copy.deepcopy(SPY_DOC)
    doc["universe"]["query"]["fields"] |= {"closeunadj": ref("row", "closeunadj"), "sector": ref("row", "sector")}
    doc["universe"]["query"]["where"] = lit(True)
    doc["universe"]["query"]["limit"] = lit(10)
    allocation = doc["portfolio"]["allocation"]
    allocation["max_positions"], allocation["max_weight"] = lit(2), lit(0.4)
    doc["params"]["target"] |= {"min": 0.1, "value": 0.4}
    doc["portfolio"]["rules"].append(
        {"id": "p_exit", "label": "Sell", "then": [{"type": "exit"}], "when": {"type": "all", "items": [
            ref("pos", "is_open"), {"type": "eq", "left": ref("row", "sector"), "right": lit("Energy")}]}})
    if reads_market:
        doc["defs"] = {"calm": {"type": "gte", "left": ref("mkt", "s_vix"), "right": lit(0.5)}}
        doc["alpha"]["rules"].insert(0, {
            "id": "a_calm", "label": "Calm market", "when": ref("def", "calm"),
            "then": [{"type": "insight", "direction": "up", "period_days": lit(1)}]})
        doc["regime"] = {"weights": {"s_ma200_macro": 0.6, "s_breadth200": 0.4}, "threshold": 0.5,
                         "confirm_on": 1, "confirm_off": 1, "missing": "allow"}
    return doc


def _capture(market=None, rows=None) -> Capture:
    data = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "closeunadj", "sector"],
            "members": {d.isoformat(): (rows or {}).get(d, [
                {"ticker": s, "closeunadj": c, "sector": "Technology"} for s, c in CLOSES.items()]) for d in DAYS}}
    if market is not None:
        data["market"] = {d.isoformat(): row for d, row in market.items()}
    return Capture.from_json(data)


def _run(doc, capture, params=None):
    """Decide on each session, filling every order at the last close. Returns the runtime and its orders."""
    rt = StrategyRuntime(doc, params or {}, capture, initial_cash=100_000.0)
    cash, held, orders = 100_000.0, {}, []
    for through, session in pairwise(DAYS):
        intents = rt.decide(DecisionContext(
            session=session, data_through=through, strategy=doc, params=params or {}, cash=cash,
            equity=cash + sum(q * CLOSES[s] for s, q in held.items()),
            bars={s: Bar(through, c, c, c, c, 1e6) for s, c in CLOSES.items()},
            positions={s: Position(s, q, CLOSES[s]) for s, q in held.items()}, open_orders=(), last_orders={}))
        for i in intents:
            cash -= i.quantity * CLOSES[i.symbol]
            held[i.symbol] = held.get(i.symbol, 0) + i.quantity
        held = {s: q for s, q in held.items() if q}
        orders.append([(i.symbol, i.quantity) for i in intents])
    return rt, orders


MARKET = {DAYS[0]: dict(SIGNALS, s_breadth50=0.9), DAYS[1]: dict(SIGNALS, s_vix=None)}  # none on DAYS[2]


def test_the_market_signals_a_strategy_names_are_kept_once_per_session():
    rt, _ = _run(_doc(reads_market=True), _capture(MARKET))

    # The risk switch's signals and the one a definition names; s_breadth50 is not named.
    assert [r["market"] for r in rt.records] == [
        SIGNALS, dict(SIGNALS, s_vix=None), dict.fromkeys(SIGNALS)]
    for record in rt.records:
        rules = [r for slot in ("universe", "alpha", "portfolio") for t in record[slot] for r in t["rules"]]
        assert not [p for r in rules for p in r.get("read", {}) if p.startswith(("mkt.", "param."))]


def test_a_session_with_no_captured_universe_keeps_the_signals_behind_its_risk_switch():
    capture = _capture(MARKET)
    del capture.members[DAYS[0].isoformat()]
    rt, _ = _run(_doc(reads_market=True), capture)

    assert "no captured universe" in rt.records[0]["skipped"]
    assert rt.records[0]["regime"]["on"] is True and rt.records[0]["market"] == SIGNALS


def test_a_strategy_that_names_no_market_signal_adds_none():
    rt, _ = _run(_doc(reads_market=False), _capture(MARKET))

    assert not [r for r in rt.records if "market" in r]


def test_an_unused_definition_naming_no_known_signal_neither_stops_the_run_nor_is_recorded():
    doc = _doc(reads_market=True)
    doc["defs"]["unused"] = {"type": "gte", "left": ref("mkt", "nope"), "right": lit(0.5)}
    rt, orders = _run(doc, _capture(MARKET))

    assert orders[0] == [("AAA", 800), ("BBB", 2000)]
    assert rt.records[0]["market"] == SIGNALS


def test_each_ordered_ticker_keeps_its_screen_row():
    sold = [{"ticker": "AAA", "closeunadj": 50.0, "sector": "Energy"},
            {"ticker": "BBB", "closeunadj": None, "sector": "Technology"}]
    rt, orders = _run(_doc(reads_market=False), _capture(rows={DAYS[1]: sold}))

    assert [[s for s, _ in day] for day in orders] == [["AAA", "BBB"], ["AAA"], ["AAA"]]
    assert rt.records[0]["order_rows"] == {
        s: {"ticker": s, "closeunadj": c, "sector": "Technology", "in_universe": True} for s, c in CLOSES.items()}
    assert rt.records[1]["order_rows"] == {
        "AAA": {"ticker": "AAA", "closeunadj": 50.0, "sector": "Energy", "in_universe": True}}


def test_a_ticker_ordered_twice_in_a_session_keeps_one_row_and_one_without_a_row_reads_as_missing():
    def order(symbol):
        return OrderIntent(symbol=symbol, quantity=1, order_type="moo", tag="v3:e1")

    values = {"AAA": {("row", "sector"): "Energy", ("row", "in_universe"): True}}
    assert runtime._order_rows([order("AAA"), order("AAA"), order("GONE")], values) == {
        "AAA": {"sector": "Energy", "in_universe": True}, "GONE": None}


def test_a_session_without_orders_adds_no_rows():
    rt, orders = _run(_doc(reads_market=False), _capture())

    assert orders[1] == [] and "order_rows" not in rt.records[1]


def test_a_held_ticker_the_capture_no_longer_has_keeps_no_row():
    doc = _doc(reads_market=False)
    doc["portfolio"]["rules"][-1]["when"] = {"type": "all", "items": [
        ref("pos", "is_open"), {"type": "not", "item": ref("row", "in_universe")}]}
    rows = {DAYS[1]: [{"ticker": "BBB", "closeunadj": 20.0, "sector": "Technology"}]}
    rt, orders = _run(doc, _capture(rows=rows))

    assert [s for s, _ in orders[1]] == ["AAA"]
    assert rt.records[1]["order_rows"] == {"AAA": None}


# ----- the run's file ---------------------------------------------------------------------

@pytest.fixture
def harness(monkeypatch):
    stub = types.ModuleType("AlgorithmImports")
    stub.QCAlgorithm = stub.FeeModel = type("_Base", (), {})
    stub.__all__ = ["QCAlgorithm", "FeeModel"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def _artifact(harness, tmp_path, monkeypatch, rt):
    monkeypatch.setattr(harness, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(harness, "Path", lambda p: tmp_path / "absent" if p == "/Results" else harness.Path(p))
    algorithm = harness.SigmaRailV3Algorithm()
    algorithm._package = types.SimpleNamespace(
        hashes={"package": "sha256:x"}, run_spec=types.SimpleNamespace(to_dict=lambda: {"benchmark": "SPY"}))
    algorithm._runtime, algorithm._decide_mode = rt, "at_close"
    algorithm._decisions = [{"session": r["session"], "skipped": False} for r in rt.records]
    algorithm._sessions, algorithm._corporate_actions, algorithm._orders = [], [], {}
    algorithm._benchmark = {"symbol": "SPY", "price_basis": "raw", "closes": [], "corporate_actions": []}
    algorithm.Log = lambda message: None
    algorithm._write_sessions_artifact()
    return json.loads((tmp_path / harness.SESSIONS_ARTIFACT).read_text())


def test_the_run_keeps_the_parameter_values_it_used_once(harness, tmp_path, monkeypatch):
    rt, _ = _run(_doc(reads_market=True), _capture(MARKET), params={"target": 0.3})

    artifact = _artifact(harness, tmp_path, monkeypatch, rt)

    assert artifact["params"] == {"target": 0.3}  # the run's value, not the document's 0.4
    assert "target" not in json.dumps([r.get("market") for r in artifact["slot_records"]])
    assert artifact["slot_records"][0]["market"] == SIGNALS


class _Client:
    """Serves one stored session record."""

    def __init__(self, record):
        self.payload = encode(json.dumps(record), inline_bytes=1000)

    def query(self, sql, parameters=None):
        return types.SimpleNamespace(column_names=["artifact_json"], result_rows=[(self.payload,)])


ADDED_TO_SESSION = ("market", "order_rows")


def test_an_older_run_without_the_values_reads_as_before(harness, tmp_path, monkeypatch):
    rt, _ = _run(_doc(reads_market=True), _capture(MARKET))
    new = _artifact(harness, tmp_path, monkeypatch, rt)
    old = copy.deepcopy(new)
    del old["params"]
    for record in old["slot_records"]:
        for key in ADDED_TO_SESSION:
            record.pop(key, None)
    start, end = DAYS[1].isoformat(), DAYS[3].isoformat()

    for view in ("overview", "alpha", "portfolio", "execution"):
        assert get_run_facts(_Client(old), "r1", view, start, end) == \
            get_run_facts(_Client(new), "r1", view, start, end)
        assert len(get_run_facts(_Client(old), "r1", view, start, end)["rows"]) == 3


def test_the_orders_are_those_of_a_run_that_kept_no_copy():
    """These quantities came from the runtime before it kept the values (40% of 100,000 each)."""
    _, orders = _run(_doc(reads_market=True), _capture(MARKET))
    assert orders == [[("AAA", 800), ("BBB", 2000)], [], []]
