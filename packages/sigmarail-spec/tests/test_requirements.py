"""Coverage requirements: what a document leaves out or leaves unused (ADR 0086)."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from sigmarail_spec.authoring_v3 import v3_authoring
from sigmarail_spec.edits import blank_document, diagnose, requirements
from sigmarail_spec.requirements import REQUIREMENTS

ROOT = Path(__file__).resolve().parents[1]
ADR_DIR = ROOT.parents[1] / "docs" / "adr"
ORDER_BY = "portfolio.allocation.order_by"


def lit(value: Any) -> dict[str, Any]:
    return {"type": "lit", "value": value}


def ref(ns: str, field: str) -> dict[str, Any]:
    return {"type": "ref", "ns": ns, "field": field}


def below_stop(stop: dict[str, Any]) -> dict[str, Any]:
    return {"type": "lt", "left": ref("pos", "last_price"), "right": stop}


def order(**fields: Any) -> dict[str, Any]:
    return {"type": "order", "order_type": "market", "session": "open", **fields}


def weight(value: dict[str, Any]) -> dict[str, Any]:
    return {"type": "target_weight", "weight": value}


SET_STOP = {"type": "set_stop", "price": ref("pos", "entry_price")}
COOLDOWN = {"type": "cooldown", "sessions": lit(10)}
SELL_ALL = {"type": "exit_fraction", "fraction": lit(1)}
EXIT = {"type": "exit"}
STOP = ref("pos", "stop")
TRUE = lit(True)


def rule(rule_id: str, when: Any, *then: Any) -> dict[str, Any]:
    return {"id": rule_id, "label": rule_id, "when": when, "then": list(then)}


def document(*, defs: dict[str, Any] | None = None, order_by: Any = None, **slots: list[dict[str, Any]]) -> dict[str, Any]:
    doc = blank_document()
    doc["defs"] = defs or {}
    doc["params"] = {"zero": {"type": "number", "default": 0}}
    doc["portfolio"]["allocation"]["order_by"] = order_by
    for slot, rules in slots.items():
        if slot == "risk":
            doc["risk"] = {"rules": rules}
        else:
            doc[slot]["rules"] = rules
    return doc


def result(doc: dict[str, Any], requirement: str) -> tuple[bool, list[str]]:
    found = {r["id"]: (r["met"], r["paths"]) for r in requirements(doc)}
    return found[requirement]


# ----- exit_exists -----------------------------------------------------------------------------


@pytest.mark.parametrize("slot, action", [
    ("portfolio", EXIT),
    ("portfolio", weight(lit(0))),
    ("portfolio", weight(lit(0.0))),
    ("portfolio", {"type": "target_quantity", "quantity": lit(0)}),
    ("risk", SELL_ALL),
    ("risk", {"type": "exit_fraction", "fraction": lit(0)}),
    ("execution", order(attach_stop=ref("row", "low"))),
], ids=["exit", "weight 0", "weight 0.0", "quantity 0", "exit_fraction", "exit_fraction 0", "attach_stop"])
def test_each_written_exit_meets_exit_exists(slot, action):
    doc = document(**{slot: [rule("x1", TRUE, action)]})
    assert result(doc, "exit_exists") == (True, [f"{slot}.rules[id=x1].then[0]"])


@pytest.mark.parametrize("value", [
    ref("def", "none_held"), ref("param", "zero"), {"type": "sub", "left": lit(1), "right": lit(1)}, lit(False), lit(0.05),
], ids=["def of 0", "param of 0", "1 - 1", "false", "0.05"])
def test_a_target_not_written_as_zero_is_no_exit(value):
    doc = document(defs={"none_held": lit(0)}, portfolio=[rule("p1", TRUE, weight(value))])
    assert result(doc, "exit_exists") == (False, ["risk"])


def test_an_order_without_a_stop_is_no_exit():
    doc = document(execution=[rule("e1", TRUE, order()), rule("e2", TRUE, order(attach_stop=None))])
    assert result(doc, "exit_exists") == (False, ["risk"])


def test_every_exit_is_named_in_slot_order():
    doc = document(risk=[rule("r1", TRUE, COOLDOWN, SELL_ALL)], portfolio=[rule("p1", TRUE, EXIT)])
    assert result(doc, "exit_exists") == (True, ["portfolio.rules[id=p1].then[0]", "risk.rules[id=r1].then[1]"])


def test_an_exit_in_a_slot_that_does_not_allow_it_does_not_count():
    doc = document(alpha=[rule("a1", TRUE, EXIT)], risk=[rule("r1", TRUE, EXIT)])
    assert result(doc, "exit_exists") == (False, ["risk"])


def test_a_broken_action_or_condition_leaves_the_valid_exit_counted():
    broken = [{"type": "exit_fraction"}, {"type": "no_such_action"}, weight(ref("def", "missing")),
              weight(ref("def", "loop")), "exit", None]
    doc = document(defs={"loop": ref("def", "loop")},
                   portfolio=[rule("p1", {"type": "no_such_node"}, *broken, EXIT),
                              {"id": "p2", "then": "exit"}, {"id": "p3"}])
    assert result(doc, "exit_exists") == (True, ["portfolio.rules[id=p1].then[6]"])


# ----- stop_acted_on ---------------------------------------------------------------------------


def test_a_stop_alone_is_neither_acted_on_nor_an_exit():
    doc = document(risk=[rule("r1", TRUE, SET_STOP)])
    assert result(doc, "stop_acted_on") == (False, ["risk.rules[id=r1].then[0]"])
    assert result(doc, "exit_exists") == (False, ["risk"])


@pytest.mark.parametrize("slots", [
    {"execution": [rule("e1", TRUE, order(attach_stop=ref("row", "low")))]},
    {"risk": [rule("r2", below_stop(STOP), SELL_ALL)]},
    {"risk": [rule("r2", ref("def", "stopped_out"), SELL_ALL)]},
    {"portfolio": [rule("p1", below_stop(STOP), EXIT)]},
], ids=["attached stop", "Risk sells", "Risk sells through defs", "Portfolio exits"])
def test_a_stop_is_acted_on(slots):
    risk = [rule("r1", TRUE, SET_STOP), *slots.get("risk", [])]
    doc = document(defs={"stopped_out": below_stop(ref("def", "current_stop")), "current_stop": STOP},
                   **{**slots, "risk": risk})
    assert result(doc, "stop_acted_on") == (True, ["risk.rules[id=r1].then[0]"])


@pytest.mark.parametrize("slots", [
    {"risk": [rule("r2", below_stop(STOP), COOLDOWN)]},
    {"risk": [rule("r2", TRUE, SELL_ALL)]},
    {"portfolio": [rule("p1", below_stop(STOP), weight(lit(0.05)))]},
    {"alpha": [rule("a1", below_stop(STOP), EXIT)]},
], ids=["reads it, only cools down", "sells, doesn't read it", "reads it, resizes", "exit in a slot that can't exit"])
def test_a_stop_is_not_acted_on(slots):
    doc = document(**{**slots, "risk": [rule("r1", TRUE, SET_STOP), *slots.get("risk", [])]})
    assert result(doc, "stop_acted_on") == (False, ["risk.rules[id=r1].then[0]"])


def test_a_rule_that_reads_the_stop_only_to_set_it_does_not_act_on_it():
    """A runnable strategy: the breakout example with only its first-stop rule left in Risk."""
    doc = example("trend-template-breakout")
    doc["risk"]["rules"] = [r for r in doc["risk"]["rules"] if r["id"] == "r1"]
    assert diagnose(doc) == []
    assert result(doc, "stop_acted_on") == (False, ["risk.rules[id=r1].then[0]"])
    assert result(doc, "exit_exists") == (False, ["risk"])


# ----- cooldown_read ---------------------------------------------------------------------------


@pytest.mark.parametrize("slot, when, met", [
    ("portfolio", {"type": "not", "item": ref("sym", "cooldown_active")}, True),
    ("portfolio", ref("def", "cooling"), True),
    ("risk", ref("sym", "cooldown_active"), True),
    ("alpha", ref("sym", "cooldown_active"), False),
    ("portfolio", lit("sym.cooldown_active"), False),
], ids=["Portfolio", "through a def", "Risk", "Alpha can't read it", "a literal of its name"])
def test_cooldown_read(slot, when, met):
    reader = rule("x2", when, {"type": "pause_entries", "days": lit(1)} if slot == "risk" else EXIT)
    risk = [rule("r1", TRUE, COOLDOWN)] + ([reader] if slot == "risk" else [])
    doc = document(defs={"cooling": ref("sym", "cooldown_active")}, **{slot: [reader], "risk": risk})
    assert result(doc, "cooldown_read") == (met, ["risk.rules[id=r1].then[0]"])


# ----- holdings_sizing_read --------------------------------------------------------------------

NOT_HELD = {"type": "not", "item": ref("pos", "is_open")}


def test_only_the_sizing_rule_that_reads_no_position_is_named():
    doc = document(portfolio=[rule("p1", NOT_HELD, weight(lit(0.05))), rule("p2", TRUE, weight(lit(0.1)))])
    assert result(doc, "holdings_sizing_read") == (False, ["portfolio.rules[id=p2]"])


def test_every_sizing_rule_is_named_when_all_read_the_position():
    by_quantity = {"type": "target_quantity", "quantity": ref("pos", "quantity")}
    doc = document(portfolio=[rule("p1", NOT_HELD, weight(lit(0.05))), rule("p2", TRUE, by_quantity),
                              rule("p3", TRUE, EXIT)])
    assert result(doc, "holdings_sizing_read") == (True, ["portfolio.rules[id=p1]", "portfolio.rules[id=p2]"])


def test_a_position_read_counts_in_a_condition_that_does_not_parse():
    unknown_def = {"type": "all", "items": [NOT_HELD, ref("def", "missing")]}
    malformed = {"type": "all", "items": [NOT_HELD, {"type": "no_such_node"}]}
    doc = document(portfolio=[rule("p1", unknown_def, weight(lit(0.05))), rule("p2", malformed, weight(lit(0.05)))])
    assert result(doc, "holdings_sizing_read") == (True, ["portfolio.rules[id=p1]", "portfolio.rules[id=p2]"])


# ----- candidate_order_set ---------------------------------------------------------------------

BY_TICKER = {"expr": ref("row", "ticker"), "direction": "asc"}


@pytest.mark.parametrize("order_by, met", [
    ([], False), (None, False), ("row.ticker", False), (BY_TICKER, False), (5, False),
    ([{"expr": {"type": "no_such_node"}, "direction": "asc"}], False),
    ([{"expr": ref("def", "missing"), "direction": "asc"}], False),
    ([{"expr": ref("row", "ticker")}], False), (["row.ticker"], False),
    ([BY_TICKER], True), ([{"direction": "asc"}, BY_TICKER], True),
], ids=["empty", "null", "string", "object", "number", "unknown node", "unknown def", "no direction", "string key", "ticker only",
        "one key parses"])
def test_candidate_order_set(order_by, met):
    assert result(document(order_by=order_by), "candidate_order_set") == (met, [ORDER_BY])


# ----- whole documents -------------------------------------------------------------------------


def test_a_blank_document_reports_every_item():
    assert requirements(blank_document()) == [
        {"id": "stop_acted_on", "met": True, "paths": []},
        {"id": "cooldown_read", "met": True, "paths": []},
        {"id": "holdings_sizing_read", "met": True, "paths": []},
        {"id": "exit_exists", "met": False, "paths": ["risk"]},
        {"id": "candidate_order_set", "met": False, "paths": [ORDER_BY]},
    ]


def test_a_broken_outline_has_no_results():
    doc = document(portfolio=[rule("p1", TRUE, EXIT)])
    doc.pop("schedule")
    assert requirements(doc) == []
    assert requirements(None) == []


def test_the_document_is_not_changed():
    doc = example("trend-template-breakout")
    before = copy.deepcopy(doc)
    requirements(doc)
    assert doc == before


def example(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "examples" / "v3" / f"{name}.json").read_text())


PINNED_EXITS = {
    "spy-buy-and-hold": (False, ["risk"]),
    "etf-momentum-rotation": (True, ["portfolio.rules[id=p1].then[0]"]),
    "liquid-rs-leaders": (True, ["portfolio.rules[id=p1].then[0]"]),
    "pullback-in-uptrend": (True, ["portfolio.rules[id=p1].then[0]", "risk.rules[id=r1].then[0]"]),
    "trend-template-breakout": (True, ["risk.rules[id=r0].then[0]", "risk.rules[id=r3].then[0]",
                                       "risk.rules[id=r4].then[0]"]),
}


def test_every_example_is_pinned():
    assert set(PINNED_EXITS) == {p.stem for p in (ROOT / "examples" / "v3").glob("*.json")} - {"manifest"}


@pytest.mark.parametrize("name", PINNED_EXITS)
def test_example_results(name):
    results = {r["id"]: (r["met"], r["paths"]) for r in requirements(example(name))}
    assert results.pop("exit_exists") == PINNED_EXITS[name]
    assert {item: met for item, (met, _) in results.items()} == {
        "stop_acted_on": True, "cooldown_read": True, "holdings_sizing_read": True, "candidate_order_set": True}


# ----- the served texts ------------------------------------------------------------------------


def test_authoring_serves_each_item():
    served = v3_authoring()["requirements"]
    assert [(r["id"], r["slot"], r["records"]) for r in served] == [
        ("stop_acted_on", "risk", ["0015", "0028"]),
        ("cooldown_read", "risk", ["0012", "0082"]),
        ("holdings_sizing_read", "portfolio", ["0013", "0081"]),
        ("exit_exists", "risk", ["0006", "0028", "0072"]),
        ("candidate_order_set", "portfolio", ["0013", "0044"]),
    ]
    assert all(set(r) == {"id", "slot", "text", "records"} and r["text"].endswith(".") for r in served)


def test_every_cited_record_is_accepted():
    if not ADR_DIR.is_dir():
        pytest.skip("design records are not in this checkout")
    for record in sorted({r for item in REQUIREMENTS for r in item.records}):
        files = list(ADR_DIR.glob(f"{record}-*.md"))
        assert len(files) == 1, f"ADR {record}: {len(files)} files"
        status = next(line for line in files[0].read_text().splitlines() if "**Status:**" in line)
        assert status.split("**Status:**", 1)[1].strip().startswith("Accepted"), f"ADR {record}: {status}"
