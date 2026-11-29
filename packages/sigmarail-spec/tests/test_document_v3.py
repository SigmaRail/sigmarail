"""Strategy document version 3 (ADR 0009)."""

import copy
import json
from pathlib import Path

import pytest

from sigmarail_spec.document import DocumentError, load_document, param_values, parse_document, validate_document

SPY = json.loads((Path(__file__).resolve().parents[1] / "examples" / "v3" / "spy-buy-and-hold.json").read_text())
REF = lambda ns, f: {"type": "ref", "ns": ns, "field": f}  # noqa: E731


def codes(data):
    try:
        return sorted({d.code for d in validate_document(parse_document(data))})
    except DocumentError as exc:
        return ["parse:" + str(exc)[:60]]


def test_spy_reference_document_is_valid():
    doc = load_document(SPY)
    assert doc.name == "SPY buy and hold"
    assert param_values(doc) == {"target": 0.95}


def test_every_top_level_field_is_required():
    for key in ("params", "schedule", "universe", "alpha", "portfolio", "risk", "execution"):
        broken = {k: v for k, v in SPY.items() if k != key}
        assert codes(broken)[0].startswith("parse:"), key


def test_risk_none_must_be_stated_and_empty_slots_block():
    doc = copy.deepcopy(SPY)
    doc["execution"]["rules"] = []
    assert "empty_slot" in codes(doc)


def test_rules_are_validated_per_slot():
    doc = copy.deepcopy(SPY)
    doc["alpha"]["rules"][0]["then"] = [{"type": "target_weight", "weight": {"type": "lit", "value": 1}}]
    assert codes(doc)  # an action outside its slot is rejected
    doc = copy.deepcopy(SPY)
    doc["alpha"]["rules"][0]["when"] = {"type": "gt", "left": REF("row", "rs_rating"), "right": {"type": "lit", "value": 1}}
    assert codes(doc)  # rules read only the query's declared fields


def test_rules_read_query_fields_with_their_basis():
    doc = copy.deepcopy(SPY)
    doc["universe"]["query"]["fields"]["closeunadj"] = REF("row", "closeunadj")
    doc["universe"]["query"]["fields"]["close"] = REF("row", "close")
    doc["universe"]["rules"][0]["when"] = {"type": "gte", "left": REF("row", "closeunadj"), "right": {"type": "lit", "value": 10}}
    assert codes(doc) == []
    doc["universe"]["rules"][0]["when"] = {"type": "gt", "left": REF("row", "closeunadj"), "right": REF("row", "close")}
    assert "basis_mismatch" in codes(doc)


def test_query_must_return_ticker():
    doc = copy.deepcopy(SPY)
    doc["universe"]["query"]["fields"] = {"t": REF("row", "ticker")}
    assert "missing_ticker" in codes(doc)


def test_defs_are_inlined_and_cycles_rejected():
    doc = copy.deepcopy(SPY)
    doc["defs"] = {"liquid": {"type": "gte", "left": REF("row", "adv20_dollar"), "right": {"type": "lit", "value": 2e7}}}
    doc["universe"]["query"]["where"] = {"type": "all", "items": [doc["universe"]["query"]["where"], REF("def", "liquid")]}
    parsed = load_document(doc)
    assert "adv20_dollar" in json.dumps(parsed.universe.query.model_dump(mode="json", by_alias=True))
    doc["defs"] = {"a": REF("def", "b"), "b": REF("def", "a")}
    doc["universe"]["query"]["where"] = REF("def", "a")
    with pytest.raises(DocumentError, match="cycle"):
        parse_document(doc)


def test_params_override_only_declared_values_within_range():
    doc = load_document(SPY)
    assert param_values(doc, {"target": 0.6}) == {"target": 0.6}
    with pytest.raises(DocumentError, match="above max"):
        param_values(doc, {"target": 1.5})
    with pytest.raises(DocumentError, match="undeclared"):
        param_values(doc, {"stop": 0.1})


def test_allocation_limits_are_checked_expressions():
    doc = copy.deepcopy(SPY)
    doc["portfolio"]["allocation"]["max_weight"] = REF("param", "missing")
    assert codes(doc)
    doc = copy.deepcopy(SPY)
    del doc["portfolio"]["allocation"]["cash_buffer"]
    assert codes(doc)[0].startswith("parse:")
