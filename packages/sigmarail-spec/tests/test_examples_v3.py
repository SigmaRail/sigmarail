"""The version 3 example strategies (docs/architecture/reference/example-strategies.md).

Each example must validate with no diagnostics and must actually use the capabilities the
reference document says it exercises, so the examples can't quietly lose what they test.
"""

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sigmarail_spec.document import DocumentError, load_document, parse_document, validate_document

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples" / "v3"
EXPECTED = {
    "spy-buy-and-hold",
    "liquid-rs-leaders",
    "trend-template-breakout",
    "pullback-in-uptrend",
    "etf-momentum-rotation",
}
SLOTS = ("universe", "alpha", "portfolio", "risk", "execution")


def load(name: str) -> dict[str, Any]:
    return json.loads((EXAMPLES_DIR / f"{name}.json").read_text())


def nodes(value: Any) -> Iterator[dict[str, Any]]:
    """Every JSON object in a document, depth first."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from nodes(child)


def rules(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for slot in SLOTS for r in doc[slot].get("rules", [])]


def actions(doc: dict[str, Any]) -> set[str]:
    return {a["type"] for r in rules(doc) for a in r["then"]}


def node_types(doc: dict[str, Any]) -> set[str]:
    return {n["type"] for n in nodes(doc) if isinstance(n.get("type"), str)}


def refs(doc: dict[str, Any]) -> set[str]:
    return {f"{n['ns']}.{n['field']}" for n in nodes(doc) if n.get("type") == "ref"}


def codes(data: dict[str, Any]) -> list[str]:
    try:
        return sorted({d.code for d in validate_document(parse_document(data))})
    except DocumentError as exc:
        return ["parse:" + str(exc)[:80]]


def test_the_example_set_is_the_documented_set():
    assert {p.stem for p in EXAMPLES_DIR.glob("*.json")} - {"manifest"} == EXPECTED


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_example_is_valid_and_runnable(name):
    doc = load_document(load(name))
    assert doc.name


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_rule_ids_are_unique_per_slot(name):
    doc = load(name)
    for slot in SLOTS:
        ids = [r["id"] for r in doc[slot].get("rules", [])]
        assert len(ids) == len(set(ids)), slot


def test_liquid_rs_leaders_capabilities():
    doc = load("liquid-rs-leaders")
    assert set(doc["params"]) == {"max_names", "min_rs", "exit_rs", "min_dollar_volume"}
    assert "def.liquid" in refs(doc)
    assert doc["portfolio"]["allocation"]["max_positions"] == {"type": "ref", "ns": "param", "field": "max_names"}
    assert "row.in_universe" in refs(doc)
    assert any(r.get("priority") for r in doc["portfolio"]["rules"])
    assert doc["risk"] == {"mode": "none"}


def test_liquid_rs_leaders_never_sells_at_a_rating_it_buys():
    """No allowed pair of values has the sell number above the buy number (#1356)."""
    params = load("liquid-rs-leaders")["params"]
    assert params["min_rs"] == {"type": "number", "value": 80, "min": 75, "max": 95}
    assert params["exit_rs"] == {"type": "number", "value": 70, "min": 50, "max": 75}


def test_liquid_rs_leaders_universe_floor_is_not_above_the_lowest_sell_number():
    """The floor keeps the run's record small; it must never sell what ``exit_rs`` would keep (#1356)."""
    doc = load("liquid-rs-leaders")
    query = doc["universe"]["query"]
    liquid, floor = query["where"]["items"]
    assert query["where"]["type"] == "all"
    assert liquid == {"type": "ref", "ns": "def", "field": "liquid"}
    assert floor == {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "rs_rating"},
                     "right": {"type": "lit", "value": 50}}
    assert floor["right"]["value"] <= doc["params"]["exit_rs"]["min"]
    assert "limit" not in query


def test_liquid_rs_leaders_minimum_dollar_volume():
    assert load("liquid-rs-leaders")["params"]["min_dollar_volume"] == {
        "type": "number", "value": 50_000_000, "min": 5_000_000, "max": 100_000_000}


def test_trend_template_breakout_capabilities():
    doc = load("trend-template-breakout")
    assert {"target_quantity", "set_stop", "exit_fraction", "cooldown"} <= actions(doc)
    assert {"acct.equity", "pos.r", "pos.stop", "sym.cooldown_active", "def.stop_distance"} <= refs(doc)
    assert "is_known" in node_types(doc)
    risk = doc["risk"]["rules"]
    assert [r["id"] for r in sorted(risk, key=lambda r: -r.get("priority", 0))] == ["r0", "r1", "r2", "r3", "r4"]
    assert {r["id"] for r in risk if r.get("once") == "position"} == {"r2", "r3"}
    assert doc["portfolio"]["allocation"]["overflow"] == "scale"


def test_pullback_in_uptrend_capabilities():
    doc = load("pullback-in-uptrend")
    assert {"coalesce", "if"} <= node_types(doc)
    assert "pos.days_held" in refs(doc)
    # price_vs_sma20 is a percentage of the average (100 = at the average), perf_5d a fraction.
    assert doc["params"]["pullback"]["value"] == -0.05
    recovery = [n for n in nodes(doc["portfolio"]) if n.get("type") == "gte"
                and n["left"] == {"type": "ref", "ns": "row", "field": "price_vs_sma20"}]
    assert recovery and recovery[0]["right"] == {"type": "lit", "value": 100}


def test_etf_momentum_rotation_capabilities():
    doc = load("etf-momentum-rotation")
    where = json.dumps(doc["universe"]["query"]["where"])
    assert '"etf"' in where
    assert doc["universe"]["rules"][0]["when"] == {"type": "ref", "ns": "row", "field": "price_above_sma200d"}
    insight = doc["alpha"]["rules"][0]["then"][0]
    assert insight["weight"] == {"type": "ref", "ns": "row", "field": "perf_3m"}


def test_examples_cover_what_spy_does_not():
    """Together the examples use every action and state namespace version 3 offers."""
    docs = [load(n) for n in EXPECTED]
    used_actions = set().union(*(actions(d) for d in docs))
    assert used_actions >= {"include", "insight", "target_weight", "target_quantity", "exit",
                            "exit_fraction", "set_stop", "cooldown", "order"}
    used_ns = {r.split(".")[0] for d in docs for r in refs(d)}
    assert used_ns >= {"row", "param", "def", "pos", "sym", "acct", "order"}


def test_portfolio_can_read_cooldowns():
    """Risk sets a cooldown; Portfolio must be able to read it to block re-entry (ADR 0012)."""
    doc = copy.deepcopy(load("trend-template-breakout"))
    assert codes(doc) == []
    doc["alpha"]["rules"][0]["when"] = {"type": "ref", "ns": "sym", "field": "cooldown_active"}
    assert codes(doc) == ["namespace_not_allowed"]  # Alpha has no symbol state


def test_risk_based_size_is_a_share_count():
    """Account money and raw prices share a basis, so equity ÷ price is a plain number."""
    doc = load("trend-template-breakout")
    assert codes(doc) == []
    broken = copy.deepcopy(doc)
    # Dividing by a split-adjusted ATR in price units mixes bases and is rejected.
    quantity = broken["portfolio"]["rules"][0]["then"][0]["quantity"]
    quantity["right"] = {"type": "ref", "ns": "row", "field": "atr_14"}
    broken["universe"]["query"]["fields"]["atr_14"] = {"type": "ref", "ns": "row", "field": "atr_14"}
    assert "basis_mismatch" in codes(broken)
