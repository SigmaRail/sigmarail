"""Market regime and drawdown pause in strategy documents (ADR 0033)."""

import copy
import json
from pathlib import Path

from sigmarail_spec.document import (
    MARKET_FIELDS,
    DocumentError,
    load_document,
    parse_document,
    validate_document,
)
from sigmarail_spec.rules import PauseEntries, RuleContext, parse_rule

SPY = json.loads((Path(__file__).resolve().parents[1] / "examples" / "v3" / "spy-buy-and-hold.json").read_text())
REF = lambda ns, f: {"type": "ref", "ns": ns, "field": f}  # noqa: E731
LIT = lambda v: {"type": "lit", "value": v}  # noqa: E731

REGIME = {
    "weights": {"s_ma200_macro": 0.40, "s_breadth200": 0.35, "s_breadth50": 0.25},
    "threshold": 0.5,
    "confirm_on": 3,
    "confirm_off": 1,
    "missing": "block",
}


def codes(data):
    try:
        return sorted({d.code for d in validate_document(parse_document(data))})
    except DocumentError as exc:
        return ["parse:" + str(exc)[:80]]


def gated(regime=REGIME):
    doc = copy.deepcopy(SPY)
    if regime is not None:
        doc["regime"] = regime
    doc["alpha"]["rules"][0]["when"] = REF("regime", "on")
    return doc


def test_regime_gate_document_is_valid():
    doc = load_document(gated())
    assert doc.regime is not None and doc.regime.confirm_on == 3


def test_regime_fields_need_a_regime_block():
    assert "unknown_field" in codes(gated(regime=None))


def test_regime_block_is_optional_for_existing_documents():
    assert load_document(SPY).regime is None


def test_regime_weights_must_name_market_fields():
    bad = dict(REGIME, weights={"s_ma200_self": 1.0})
    assert codes(gated(bad))[0].startswith("parse:")


def test_regime_confirmation_needs_at_least_one_day():
    assert codes(gated(dict(REGIME, confirm_on=0)))[0].startswith("parse:")


def test_every_slot_reads_the_market_row():
    doc = copy.deepcopy(SPY)
    doc["universe"]["rules"][0]["when"] = {"type": "gte", "left": REF("mkt", "s_breadth50"), "right": LIT(0.5)}
    assert codes(doc) == []


def test_market_fields_are_the_spy_macro_columns():
    names = {f.name for f in MARKET_FIELDS}
    assert {"s_ma200_macro", "s_breadth200", "s_breadth50", "s_ma200_macro_raw"} <= names
    assert not any(n.endswith("_self") or "_self_" in n for n in names)


def drawdown_risk():
    return {"rules": [{
        "id": "r1", "label": "Flatten and pause after a 10% drawdown",
        "when": {"type": "gte", "left": REF("acct", "drawdown"), "right": LIT(0.10)},
        "then": [{"type": "exit_fraction", "fraction": LIT(1)}, {"type": "pause_entries", "days": LIT(20)}],
    }]}


def test_drawdown_pause_is_a_risk_rule():
    doc = copy.deepcopy(SPY)
    doc["risk"] = drawdown_risk()
    doc["portfolio"]["rules"][0]["when"]["items"].append({"type": "not", "item": REF("acct", "paused")})
    assert codes(doc) == []


def test_pause_entries_is_not_a_portfolio_action():
    doc = copy.deepcopy(SPY)
    doc["portfolio"]["rules"][0]["then"] = [{"type": "pause_entries", "days": LIT(20)}]
    assert "action_not_allowed" in codes(doc)


def test_pause_entries_effect_carries_calendar_days():
    rule = parse_rule(drawdown_risk()["rules"][0])
    ctx = RuleContext(values={("acct", "drawdown"): 0.12}, symbol="AAA")
    effects = [e for a in rule.then for e in a.effects(ctx)]
    assert PauseEntries("AAA", 20.0) in effects


# ----- shared editing (ADR 0026) --------------------------------------------------------------

def test_editing_accepts_sets_and_removes_the_regime_block():
    from sigmarail_spec.edits import apply, diagnose, from_items, items

    doc = gated()
    assert diagnose(doc) == []
    assert from_items(items(doc))["regime"] == REGIME
    removed = apply(doc, [{"op": "set_regime", "value": None}])
    assert "regime" not in removed.document
    restored = apply(removed.document, [{"op": "set_regime", "value": REGIME}])
    assert restored.document["regime"] == REGIME


def test_editing_reports_a_bad_regime_block():
    from sigmarail_spec.edits import diagnose

    paths = {d.path for d in diagnose(gated(dict(REGIME, confirm_off=0)))}
    assert any(p.startswith("regime") for p in paths)
