"""Check refuses exactly the orders and decision time the v3 runtime can't run (#675).

ADR 0080 rules 1, 2 and 4 and ADR 0096 rule 2: Spec states what the runtime places and the
runtime states it again in its own tables. These tests fail when either changes alone.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from itertools import product
from pathlib import Path
from typing import get_args

import pytest

from sigmarail_lab.v3.runtime import INTENT_KINDS, NotRunnable, _intent_type
from sigmarail_spec.document import RUNTIME_DECISION_MINUTES, RUNTIME_ORDERS, Schedule
from sigmarail_spec.edits import diagnose
from sigmarail_spec.rules.actions import ORDER_TABLE
from sigmarail_spec.rules.effects import Order, OrderSession, OrderType

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
BUYS = {"type": "eq", "left": {"type": "ref", "ns": "order", "field": "side"}, "right": {"type": "lit", "value": "buy"}}

# Every value the contract's own types allow, and anything only one side's table names.
_TABLES = (RUNTIME_ORDERS, INTENT_KINDS)
DECIDES = set(get_args(Schedule.model_fields["decide"].annotation)).union(*_TABLES)
PAIRS = set(product(get_args(OrderType), get_args(OrderSession))).union(
    *(pairs for table in _TABLES for pairs in table.values()))


def _prices(order_type):
    """The prices the order type needs, all 10, so no refusal is about a price."""
    _sessions, prices = ORDER_TABLE.get(order_type, (frozenset(), frozenset()))
    return dict.fromkeys(prices, 10.0)


def _check_accepts(decide, order_type, session):
    doc = json.loads(json.dumps(SPY_DOC))
    doc["schedule"] = {"decide": decide}
    if decide == "before_open":
        doc["schedule"]["minutes"] = RUNTIME_DECISION_MINUTES
    order = {"type": "order", "order_type": order_type, "session": session,
             **{name: {"type": "lit", "value": price} for name, price in _prices(order_type).items()}}
    sells = {"id": "e2", "label": "Sell", "when": {"type": "lit", "value": True}, "priority": -1,
             "then": [{"type": "order", "order_type": "market", "session": "open"}]}  # placed under both modes
    doc["execution"]["rules"] = [{"id": "e1", "label": "Buy", "when": BUYS, "then": [order]}, sells]
    return diagnose(doc) == []


def _runtime_places(decide, order_type, session):
    try:
        _intent_type("SPY", Order("SPY", order_type, session, **_prices(order_type)), 10, "e1", decide=decide)
    except NotRunnable:
        return False
    return True


def test_check_accepts_exactly_the_orders_the_runtime_places():
    cases = [(decide, *pair) for decide in DECIDES for pair in PAIRS]
    accepted = {case for case in cases if _check_accepts(*case)}
    placed = {case for case in cases if _runtime_places(*case)}
    assert accepted == placed


@pytest.fixture
def harness(monkeypatch):
    """The LEAN harness module, with ``AlgorithmImports`` stubbed: only its constant is read."""
    stub = types.ModuleType("AlgorithmImports")
    stub.QCAlgorithm = stub.FeeModel = type("_Base", (), {})
    stub.__all__ = ["QCAlgorithm", "FeeModel"]
    monkeypatch.setitem(sys.modules, "AlgorithmImports", stub)
    monkeypatch.delitem(sys.modules, "sigmarail_lab.v3.lean_algorithm", raising=False)
    yield importlib.import_module("sigmarail_lab.v3.lean_algorithm")
    sys.modules.pop("sigmarail_lab.v3.lean_algorithm", None)


def test_check_accepts_the_minutes_the_runtime_decides_at(harness):
    assert RUNTIME_DECISION_MINUTES == harness.DECISION_MINUTES_BEFORE_OPEN
