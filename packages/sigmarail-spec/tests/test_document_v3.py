"""Strategy document version 3 (ADR 0009)."""

import copy
import json
from pathlib import Path

import pytest
from sigmarail_spec.document import (
    DocumentError,
    load_document,
    param_values,
    parse_document,
    validate_document,
)

SPY = json.loads((Path(__file__).resolve().parents[1] / "examples" / "v3" / "spy-buy-and-hold.json").read_text())
REF = lambda ns, f: {"type": "ref", "ns": ns, "field": f}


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


def _with_setups() -> dict:
    """SPY with two Alpha setups, ``breakout`` (named) and ``a2`` (the rule id)."""
    doc = copy.deepcopy(SPY)
    insight = doc["alpha"]["rules"][0]["then"][0]
    doc["alpha"]["rules"][0]["then"][0] = {**insight, "setup": "breakout"}
    doc["alpha"]["rules"].append({**doc["alpha"]["rules"][0], "id": "a2", "then": [insight]})
    return doc


def _setup_check(node: dict) -> dict:
    return {"type": "all", "items": [node, {"type": "not", "item": REF("pos", "is_open")}]}


def test_rules_read_setup_names_from_cand_and_pos():
    doc = _with_setups()
    doc["portfolio"]["rules"][0]["when"] = _setup_check(
        {"type": "eq", "left": REF("cand", "setup"), "right": {"type": "lit", "value": "breakout"}})
    doc["alpha"]["rules"][1]["when"] = {
        "type": "in", "value": REF("pos", "entry_setup"), "items": ["breakout", "a2"]}
    assert codes(doc) == []


def test_comparing_with_a_setup_no_insight_produces_is_a_diagnostic():
    doc = _with_setups()
    doc["portfolio"]["rules"][0]["when"] = _setup_check(
        {"type": "neq", "left": {"type": "lit", "value": "pullback"}, "right": REF("cand", "setup")})
    doc["alpha"]["rules"][1]["when"] = {
        "type": "in", "value": REF("pos", "entry_setup"), "items": ["a2", "a1"]}
    diags = [d for d in validate_document(parse_document(doc)) if d.code == "unknown_setup"]
    assert [d.path for d in diags] == ["alpha.rules[1].when.items[1]", "portfolio.rules[0].when.items[0].left"]
    assert "pullback" in diags[1].message and "a2, breakout" in diags[1].message
    # The rule id stops being a setup name once the insight names its own.
    assert "'a1'" in diags[0].message


def _with_history(doc, sessions, defs=None):
    """A Universe field and a rule over a 20-session high (ADR 0039)."""
    doc["defs"] = defs or {}
    doc["universe"]["query"]["fields"]["hi"] = {
        "type": "window", "fn": "max", "of": REF("row", "highadj"), "sessions": sessions}
    doc["universe"]["rules"][0]["when"] = {"type": "gt", "left": REF("row", "hi"), "right": {"type": "lit", "value": 0}}
    return doc


def test_rules_read_history_results_as_row_fields_and_defs_may_hold_history():
    doc = _with_history(copy.deepcopy(SPY), {"type": "lit", "value": 20})
    assert codes(doc) == []
    doc["defs"] = {"hi20": copy.deepcopy(doc["universe"]["query"]["fields"]["hi"])}
    doc["universe"]["query"]["fields"]["hi"] = REF("def", "hi20")
    assert codes(doc) == []
    # A rule can't compute history itself: it reads the query's field.
    doc["alpha"]["rules"][0]["when"] = {"type": "gt", "left": REF("def", "hi20"), "right": {"type": "lit", "value": 0}}
    assert "history_sql_only" in codes(doc)


def test_a_sessions_parameter_needs_whole_number_bounds_within_504():
    doc = _with_history(copy.deepcopy(SPY), REF("param", "n"))
    doc["params"]["n"] = {"type": "number", "value": 20, "min": 5, "max": 60}
    assert codes(doc) == []
    for bad in ({"type": "number", "value": 20},
                {"type": "number", "value": 20, "min": 0, "max": 60},
                {"type": "number", "value": 20, "min": 5, "max": 505},
                {"type": "number", "value": 20.5, "min": 5, "max": 60}):
        doc["params"]["n"] = bad
        assert codes(doc) == ["history_param_unbounded"], bad
    # At the parameter's max, nesting must still stay within 504 sessions.
    doc["params"]["n"] = {"type": "number", "value": 20, "min": 1, "max": 504}
    doc["universe"]["query"]["fields"]["hi"]["of"] = {
        "type": "lag", "of": REF("row", "highadj"), "sessions": {"type": "lit", "value": 1}}
    assert codes(doc) == ["history_too_long"]


def test_rules_read_an_as_raw_result_as_a_row_field_and_defs_may_hold_it():
    """ADR 0043 §3: as_raw is computed in the Universe query; rules read its field."""
    doc = copy.deepcopy(SPY)
    pivot = {"type": "as_raw", "of": {"type": "value_at", "when": REF("row", "breakout_signal"),
                                      "of": REF("row", "high"), "sessions": {"type": "lit", "value": 10}}}
    doc["defs"] = {"pivot": pivot}
    doc["universe"]["query"]["fields"]["pivot_raw"] = REF("def", "pivot")
    doc["universe"]["query"]["fields"]["closeunadj"] = REF("row", "closeunadj")
    doc["universe"]["rules"][0]["when"] = {"type": "gt", "left": REF("row", "closeunadj"),
                                           "right": REF("row", "pivot_raw")}
    assert codes(doc) == []
    # A rule can't convert by itself.
    doc["alpha"]["rules"][0]["when"] = {"type": "gt", "left": REF("row", "closeunadj"), "right": REF("def", "pivot")}
    assert "as_raw_sql_only" in codes(doc)


def test_rules_read_the_entry_fields_and_last_entry_setup_names_a_setup():
    """ADR 0044: the pos entry fields are readable, prices in the raw basis."""
    doc = _with_setups()
    step = {"type": "gte", "left": REF("pos", "last_price"), "right": {
        "type": "mul", "left": REF("pos", "last_entry_price"), "right": {"type": "lit", "value": 1.02}}}
    doc["alpha"]["rules"][1]["when"] = {"type": "all", "items": [
        step,
        {"type": "lt", "left": REF("pos", "entry_count"), "right": {"type": "lit", "value": 3}},
        {"type": "gte", "left": REF("pos", "sessions_since_entry"), "right": {"type": "lit", "value": 1}},
        {"type": "gt", "left": REF("pos", "first_entry_price"), "right": {"type": "lit", "value": 0}},
        {"type": "eq", "left": REF("pos", "last_entry_setup"), "right": {"type": "lit", "value": "breakout"}}]}
    assert codes(doc) == []
    doc["alpha"]["rules"][1]["when"]["items"][-1]["right"] = {"type": "lit", "value": "pullback"}
    assert codes(doc) == ["unknown_setup"]


def _limit_doc(spec, limit=None):
    doc = copy.deepcopy(SPY)
    doc["params"]["max_names"] = spec
    doc["universe"]["query"]["limit"] = limit or REF("param", "max_names")
    return doc


BOUNDED = {"type": "number", "value": 200, "min": 10, "max": 500}


def test_a_universe_limit_can_be_a_declared_whole_number_parameter():
    """#273: the limit is part of the mask (ADR 0051 rule 1); a bounded whole parameter may set it."""
    assert codes(_limit_doc(BOUNDED)) == []
    assert codes(_limit_doc({**BOUNDED, "min": 0})) == []


@pytest.mark.parametrize("spec", [
    {"type": "number", "value": 20.5, "min": 0, "max": 100},
    {"type": "number", "value": 20, "min": -1, "max": 100},
    {"type": "number", "value": 20, "min": 0, "max": 99.5},
    {"type": "number", "value": 200},                 # no bounds: any override could be fractional
    {"type": "number", "value": 200, "min": 10},      # no max
    {"type": "number", "value": 200, "max": 500},     # no min
])
def test_a_limit_parameter_must_be_a_bounded_whole_row_count(spec):
    assert codes(_limit_doc(spec)) == ["limit_param_not_whole"]


@pytest.mark.parametrize("limit", [
    {"type": "mul", "left": REF("param", "max_names"), "right": {"type": "lit", "value": 0.5}},
    {"type": "div", "left": REF("param", "max_names"), "right": {"type": "lit", "value": 3}},
    {"type": "sub", "left": REF("param", "max_names"), "right": {"type": "lit", "value": 300}},
])
def test_a_limit_parameter_must_be_the_whole_limit_not_an_expression(limit):
    assert codes(_limit_doc(BOUNDED, limit)) == ["limit_param_expression"]


@pytest.mark.parametrize("spec", [{"type": "bool", "value": True}, {"type": "string", "value": "200"}])
def test_a_limit_parameter_must_be_a_number(spec):
    found = codes(_limit_doc(spec))
    assert found and "limit_param_not_whole" not in found  # the query check reports the type


@pytest.mark.parametrize("override", [2.5, -5])
def test_a_run_override_of_a_limit_parameter_must_be_whole(override):
    from sigmarail_spec.document import DocumentError, param_values, parse_document

    doc = parse_document(_limit_doc({"type": "number", "value": 20, "min": -10, "max": 100}))
    with pytest.raises(DocumentError):
        param_values(doc, {"max_names": override})
    bounded = parse_document(_limit_doc(BOUNDED))
    with pytest.raises(DocumentError, match="sets the Universe limit"):
        param_values(bounded, {"max_names": 12.5})
    assert param_values(bounded, {"max_names": 12})["max_names"] == 12
