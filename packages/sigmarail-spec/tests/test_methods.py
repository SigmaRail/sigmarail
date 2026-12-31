"""The method catalog (ADR 0054 rule 5; #274).

Every method in ``methods/`` loads, keeps the catalog's rules (prefixed names, only additions,
no unverified citations) and inserts without diagnostics. Composed in order, the MVP's methods
give back the Researcher's two documents (#267): the same rules, query, allocation and regime,
with params and defs inlined, except the big-winner trail that #269 blocks.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from sigmarail_spec.edits import EditError, apply, blank_document, diagnose
from sigmarail_spec.methods import (
    CATALOG_DIR,
    CatalogError,
    Method,
    insert,
    is_inserted,
    list_methods,
    load_catalog,
    problems,
)

FIXTURES = Path(__file__).parent / "fixtures" / "methods"
CATALOG = load_catalog()

TARGET = ["leaders", "regime_gate", "stop_distance", "pivot_setup", "pivot_sizing", "sector_cap", "dd_pause",
          "stop_exit", "time_stop", "ema21_trail", "partial_profit", "breakeven_stop", "pivot_buy_stop_limit",
          "sell_open"]
NOW = ["leaders", "regime_gate", "stop_distance", "confirmed_breakout", "close_sizing", "sector_cap", "dd_pause",
       "stop_exit", "time_stop", "ema21_trail", "partial_profit", "breakeven_stop", "market_on_open"]


def compose(order, name="MVP"):
    doc = blank_document(name)
    for method_id in order:
        doc = insert(doc, CATALOG[method_id], CATALOG).document
    return doc


def test_the_catalog_is_in_the_spec_package_and_every_method_keeps_its_rules():
    assert CATALOG_DIR.name == "methods" and CATALOG_DIR.parent.name == "sigmarail-spec"
    assert set(TARGET) | set(NOW) == set(CATALOG)
    for method in CATALOG.values():
        assert problems(method) == [], method.id


def test_every_method_is_unverified_and_ships_without_a_citation():
    # ADR 0054 rule 5: no source has been checked against its text yet.
    for method in CATALOG.values():
        assert method.verification == "unverified" and method.sources == [], method.id
    with pytest.raises(ValueError, match="without a citation"):
        Method.model_validate({**CATALOG["dd_pause"].model_dump(), "sources": [
            {"citation": "A book", "locator": "ch. 1", "verified_on": "2026-12-04"}]})


@pytest.mark.parametrize("order", [TARGET, NOW], ids=["target", "now"])
def test_the_mvp_composes_from_the_catalog_without_diagnostics(order):
    doc = compose(order)
    assert diagnose(doc) == []
    assert all(is_inserted(doc, CATALOG[m]) for m in order)


# --- insert_method: the edit operation (ADR 0054 rule 5 as amended; #683) -----------------------

NOT_INSERTED = {
    "dd_pause": '"Drawdown pause" was not inserted because',
    "leaders": '"Growth leaders universe" was not inserted because',
    "regime_gate": '"Market regime gate" was not inserted because',
    "stop_distance": '"Stop distance: the tighter of a percentage and an ATR multiple" was not inserted because',
    "pivot_sizing": '"Risk-based size at the pivot" was not inserted because',
    "close_sizing": '"Risk-based size at the last close" was not inserted because',
}
COLLISION = (" the strategy already has a rule, setting or definition named {name}. If this method is already in "
             "the strategy, nothing more is needed. If the name belongs to something else, remove that first.")
RENAME = {"op": "set_name", "value": "Renamed"}


def _op(method_id):
    return {"op": "insert_method", "method": method_id}


def _refused(document, operations):
    """The refusal of a batch, after checking that it changed nothing."""
    before = copy.deepcopy(document)
    with pytest.raises(EditError) as refusal:
        apply(document, operations)
    assert document == before
    return refusal.value.index, refusal.value.code, refusal.value.message


def test_insert_method_gives_the_document_that_insert_gives():
    for method_id in ("leaders", "dd_pause", "regime_gate", "market_on_open"):
        by_operation = apply(blank_document("MVP"), [_op(method_id)])
        by_function = insert(blank_document("MVP"), CATALOG[method_id], CATALOG)
        assert by_operation.document == by_function.document, method_id
        assert by_operation.touched == by_function.touched, method_id
    assert apply(blank_document("MVP"), [_op(m) for m in TARGET]).document == compose(TARGET)


def test_a_batch_inserts_a_required_method_then_the_one_that_needs_it():
    result = apply(blank_document(), [_op("stop_distance"), _op("stop_exit")])
    assert [rule["id"] for rule in result.document["risk"]["rules"]] == ["stop_exit_hit"]
    assert result.document["params"]["stop_distance_pct"]["value"] == 0.08
    assert _refused(blank_document(), [RENAME, _op("stop_exit"), _op("stop_distance")]) == (
        1, "missing_requirement",
        '"Exit below the stop (decision time)" was not inserted because it needs "Stop distance: the tighter of a '
        'percentage and an ATR multiple" first. Insert that method, then this one.')


def test_a_set_param_after_the_insert_changes_the_starting_value():
    result = apply(blank_document(), [
        _op("dd_pause"), {"op": "set_param", "name": "dd_pause_days", "value": {"type": "number", "value": 30}}])
    assert result.document["params"]["dd_pause_days"] == {"type": "number", "value": 30}
    assert result.document["params"]["dd_pause_limit"] == {"type": "number", "value": 0.1, "min": 0.05, "max": 0.15}


def test_a_second_insert_is_refused_and_keeps_the_authors_value():
    doc = apply(blank_document(), [_op("leaders"), {"op": "set_param", "name": "leaders_min_rs", "value": {
        "type": "number", "value": 93, "min": 70, "max": 95}}]).document
    assert _refused(doc, [RENAME, _op("leaders")]) == (
        1, "name_collision", NOT_INSERTED["leaders"] + COLLISION.format(name="leaders_min_price"))
    assert doc["params"]["leaders_min_rs"]["value"] == 93 and doc["name"] != "Renamed"


def test_a_method_never_replaces_a_rule_a_param_or_a_def():
    with_rule = blank_document()
    with_rule["risk"] = {"rules": [
        {**CATALOG["dd_pause"].operations[3]["rule"], "label": "The author's own pause"}]}
    assert _refused(with_rule, [RENAME, RENAME, _op("dd_pause")]) == (
        2, "name_collision", NOT_INSERTED["dd_pause"] + COLLISION.format(name="dd_pause_pause"))
    with_param = blank_document()
    with_param["params"]["dd_pause_days"] = {"type": "number", "value": 7}
    assert _refused(with_param, [_op("dd_pause")]) == (
        0, "name_collision", NOT_INSERTED["dd_pause"] + COLLISION.format(name="dd_pause_days"))
    with_def = blank_document()
    with_def["defs"]["stop_distance_initial_stop"] = {"type": "lit", "value": 1}
    assert _refused(with_def, [RENAME, _op("stop_distance")]) == (
        1, "name_collision", NOT_INSERTED["stop_distance"] + COLLISION.format(name="stop_distance_initial_stop"))


def test_a_method_never_replaces_the_query_the_regime_or_an_allocation_field():
    with_query = blank_document()
    with_query["universe"]["query"] = copy.deepcopy(compose(["leaders"])["universe"]["query"])
    assert _refused(with_query, [RENAME, _op("leaders")]) == (
        1, "already_set", NOT_INSERTED["leaders"] + " the strategy already has a Universe query. Keep your query, or "
                                                    "insert this method into a new strategy.")
    with_regime = blank_document()
    with_regime["regime"] = copy.deepcopy(compose(["regime_gate"])["regime"])
    assert _refused(with_regime, [RENAME, _op("regime_gate")]) == (
        1, "already_set", NOT_INSERTED["regime_gate"] + " the strategy already declares a market regime. Keep yours, "
                                                        "or remove it first.")
    # The author set one allocation field; the sizing method would set it too.
    with_field = compose(["stop_distance", "regime_gate"])
    with_field["portfolio"]["allocation"]["max_positions"] = {"type": "lit", "value": 4}
    assert _refused(with_field, [RENAME, _op("pivot_sizing")]) == (
        1, "already_set", NOT_INSERTED["pivot_sizing"] + " the strategy's allocation already sets Most positions. "
                                                         "Clear that setting first, or keep what you have.")
    # The two sizing methods set the same allocation fields: the second is refused at the first of them.
    assert _refused(compose(["stop_distance", "regime_gate", "pivot_sizing"]), [_op("close_sizing")]) == (
        0, "already_set", NOT_INSERTED["close_sizing"] + " the strategy's allocation already sets Candidate order. "
                                                         "Clear that setting first, or keep what you have.")


def test_group_limits_the_author_set_are_not_replaced():
    doc = blank_document()
    doc["portfolio"]["allocation"]["groups"] = [{"by": "industry", "max_positions": {"type": "lit", "value": 2}}]
    index, code, message = _refused(doc, [_op("sector_cap")])
    assert (index, code) == (0, "already_set")
    assert message == ('"Sector cap" was not inserted because the strategy\'s allocation already sets Group limits. '
                       "Clear that setting first, or keep what you have.")


def test_a_method_needs_what_it_requires():
    assert _refused(compose(["leaders", "regime_gate"]), [RENAME, _op("pivot_sizing")]) == (
        1, "missing_requirement", NOT_INSERTED["pivot_sizing"] + ' it needs "Stop distance: the tighter of a '
        'percentage and an ATR multiple" first. Insert that method, then this one.')


def test_the_sizing_methods_need_a_declared_regime_and_take_the_authors_own():
    # regime_gate writes no rule, param or def: it counts as inserted only when a regime is declared.
    assert not is_inserted(blank_document(), CATALOG["regime_gate"])
    assert _refused(compose(["stop_distance"]), [_op("pivot_sizing")]) == (
        0, "missing_requirement",
        NOT_INSERTED["pivot_sizing"] + ' it needs "Market regime gate" first. Insert that method, then this one.')
    own = compose(["stop_distance"])
    own["regime"] = {**copy.deepcopy(compose(["regime_gate"])["regime"]), "confirm_sessions": 5}
    assert is_inserted(own, CATALOG["regime_gate"])
    result = apply(own, [_op("pivot_sizing")]).document
    assert result["regime"] == own["regime"]
    assert [rule["id"] for rule in result["portfolio"]["rules"]] == ["pivot_sizing_enter"]


def test_a_required_method_missing_from_the_catalog_is_a_fault_in_the_list():
    # A custom catalog whose one method requires an id the catalog doesn't hold.
    faulty = Method.model_validate({**CATALOG["dd_pause"].model_dump(), "requires": ["no_such"]})
    document = blank_document()
    with pytest.raises(EditError) as refusal:
        insert(document, faulty, {"dd_pause": faulty})
    assert document == blank_document()
    assert (refusal.value.index, refusal.value.code, refusal.value.message) == (
        0, "catalog_fault",
        NOT_INSERTED["dd_pause"] + " it needs a method that is not in the list of methods. That is a fault in the "
        "list, not in your strategy: this method cannot be inserted until the list is corrected, and changing the "
        "strategy will not help.")


def _authors_rule(method_id, rule_id):
    """A rule of the author's own: the method's rule under another id, so it is a valid rule of the slot."""
    add = next(op for op in CATALOG[method_id].operations if op["op"] == "add_rule")
    return add["slot"], {**copy.deepcopy(add["rule"]), "id": rule_id, "label": "Mine"}


def test_a_methods_rule_goes_first_and_the_authors_rule_is_kept_unchanged():
    slot, mine = _authors_rule("market_on_open", "my_order")
    document = apply(blank_document(), [{"op": "add_rule", "slot": slot, "rule": mine, "after": None}]).document
    result = apply(document, [_op("market_on_open")])
    assert slot == "execution"
    assert [rule["id"] for rule in result.document["execution"]["rules"]] == ["market_on_open_order", "my_order"]
    assert result.document["execution"]["rules"][1] == mine
    assert result.touched == {"execution.order", "execution.rule.market_on_open_order"}


def test_a_risk_method_switches_risk_from_none_to_rules():
    assert blank_document()["risk"] == {"mode": "none"}
    result = apply(blank_document(), [_op("time_stop")])
    assert list(result.document["risk"]) == ["rules"]
    assert [rule["id"] for rule in result.document["risk"]["rules"]] == ["time_stop_exit"]
    assert result.touched == {"params.time_stop_r", "params.time_stop_sessions", "risk.mode", "risk.order",
                              "risk.rule.time_stop_exit"}


def test_a_risk_method_keeps_the_authors_rule_when_risk_already_has_rules():
    _, mine = _authors_rule("dd_pause", "my_pause")
    document = apply(blank_document(), [
        {"op": "set_risk_mode", "mode": "rules"},
        *[op for op in CATALOG["dd_pause"].operations if op["op"] == "set_param"],
        {"op": "add_rule", "slot": "risk", "rule": mine, "after": None}]).document
    result = apply(document, [_op("time_stop")])
    assert list(result.document["risk"]) == ["rules"]
    assert [rule["id"] for rule in result.document["risk"]["rules"]] == ["time_stop_exit", "my_pause"]
    assert result.document["risk"]["rules"][1] == mine
    assert result.touched == {"params.time_stop_r", "params.time_stop_sessions", "risk.order",
                              "risk.rule.time_stop_exit"}


def test_an_unknown_method_id_is_refused():
    assert _refused(blank_document(), [RENAME, _op("pivot")]) == (
        1, "unknown_method", "No method has the id pivot. List the methods to see the ids you can use.")


def test_a_methods_own_operations_may_not_insert_a_method():
    nested = Method.model_validate({**CATALOG["dd_pause"].model_dump(), "operations": [
        *CATALOG["dd_pause"].operations, {"op": "insert_method", "method": "time_stop"}]})
    assert problems(nested, CATALOG) == ["dd_pause: operation 4: a method can't insert_method"]


# --- the catalog's checks -----------------------------------------------------------------------


def _with_rule_reading(ns, field):
    rule = copy.deepcopy(CATALOG["dd_pause"].operations[3])
    rule["rule"]["when"]["right"] = {"type": "ref", "ns": ns, "field": field}
    return Method.model_validate({**CATALOG["dd_pause"].model_dump(),
                                  "operations": [*CATALOG["dd_pause"].operations[:3], rule]})


def test_a_method_reads_only_the_fields_params_and_defs_it_declares():
    assert problems(_with_rule_reading("row", "rs_pct"), CATALOG) == [
        "dd_pause: reads row.rs_pct, which isn't in its reads_fields"]
    assert problems(_with_rule_reading("param", "time_stop_r"), CATALOG) == [
        "dd_pause: reads the param 'time_stop_r', which neither it nor a method it requires declares"]
    assert problems(_with_rule_reading("def", "stop_distance_initial_stop"), CATALOG) == [
        "dd_pause: reads the def 'stop_distance_initial_stop', which neither it nor a method it requires declares"]
    # The same def is fine once the method requires the one that declares it.
    requiring = Method.model_validate({**_with_rule_reading("def", "stop_distance_initial_stop").model_dump(),
                                       "requires": ["stop_distance"]})
    assert problems(requiring, CATALOG) == []
    missing = Method.model_validate({**CATALOG["dd_pause"].model_dump(), "requires": ["no_such"]})
    assert problems(missing, CATALOG) == ["dd_pause: requires 'no_such', which isn't in the catalog"]


def test_a_regime_value_reads_only_what_the_method_declares():
    value = {**CATALOG["regime_gate"].operations[0]["value"],
             "threshold": {"type": "ref", "ns": "param", "field": "time_stop_r"},
             "missing": {"type": "ref", "ns": "row", "field": "rs_pct"}}
    reading = Method.model_validate({**CATALOG["regime_gate"].model_dump(),
                                     "operations": [{"op": "set_regime", "value": value}]})
    assert problems(reading, CATALOG) == [
        "regime_gate: reads the param 'time_stop_r', which neither it nor a method it requires declares",
        "regime_gate: reads row.rs_pct, which isn't in its reads_fields"]


def test_a_rule_reading_a_group_declares_the_field_the_group_is_by():
    for suffix in ("positions", "weight"):
        reading = _with_rule_reading("grp", f"sector_{suffix}")
        assert problems(reading, CATALOG) == [
            f"dd_pause: reads grp.sector_{suffix}, the group of row.sector, which isn't in its reads_fields"]
        declared = Method.model_validate({**reading.model_dump(), "reads_fields": ["sector"]})
        assert problems(declared, CATALOG) == []


def test_a_rule_reading_the_regime_requires_a_method_that_declares_it():
    reading = _with_rule_reading("regime", "on")
    assert problems(reading, CATALOG) == [
        "dd_pause: reads regime.on, but neither it nor a method it requires declares the regime"]
    requiring = Method.model_validate({**reading.model_dump(), "requires": ["regime_gate"]})
    assert problems(requiring, CATALOG) == []
    # stop_distance declares no regime, so requiring it is not enough.
    other = Method.model_validate({**reading.model_dump(), "requires": ["stop_distance"]})
    assert problems(other, CATALOG) == [
        "dd_pause: reads regime.on, but neither it nor a method it requires declares the regime"]


def test_the_fields_the_sizing_and_sector_methods_read_are_declared():
    assert CATALOG["pivot_sizing"].reads_fields == ["atr_raw", "pivot_raw", "rs_pct", "ticker"]
    assert CATALOG["close_sizing"].reads_fields == ["atr_raw", "closeunadj", "rs_pct", "ticker"]
    assert CATALOG["sector_cap"].reads_fields == ["sector"]
    undeclared = Method.model_validate({**CATALOG["sector_cap"].model_dump(), "reads_fields": []})
    assert problems(undeclared, CATALOG) == ["sector_cap: reads row.sector, which isn't in its reads_fields"]


def test_no_summary_names_a_record_an_issue_or_a_param():
    # A person reads these: they say what the method does, in words (#683).
    names = {name for method in CATALOG.values() for name in method.params}
    names |= {op["name"] for method in CATALOG.values() for op in method.operations if op["op"] == "set_def"}
    assert len(names) == 43
    for method in CATALOG.values():
        for text in (method.summary, method.differs_from_sources or ""):
            assert "ADR" not in text and "#" not in text, method.id
            assert [name for name in sorted(names) if name in text] == [], method.id
    assert CATALOG["sell_open"].summary == (
        "Places each sell as a market order at the next open. It covers sells only, so Execution also needs a rule "
        "for buys.")
    assert CATALOG["ema21_trail"].differs_from_sources == (
        "The companion 50-day trail for bigger winners isn't in the catalog.")
    assert [m.id for m in CATALOG.values() if m.differs_from_sources] == [
        "confirmed_breakout", "ema21_trail", "leaders", "stop_distance"]


# --- the catalog as it is served ----------------------------------------------------------------


def test_the_list_is_every_method_by_id_without_operations():
    rows = list_methods()
    assert [row["id"] for row in rows] == sorted(set(TARGET) | set(NOW))
    assert [set(row) for row in rows] == [{
        "id", "title", "summary", "slots", "verification", "sources", "differs_from_sources", "requires",
        "reads_fields", "provides_fields", "params"}] * 17
    pause = next(row for row in rows if row["id"] == "dd_pause")
    assert pause["params"] == [{"name": "dd_pause_limit", "type": "number", "value": 0.1, "min": 0.05, "max": 0.15},
                               {"name": "dd_pause_days", "type": "number", "value": 20, "min": 5, "max": 40}]
    assert (pause["title"], pause["slots"], pause["verification"], pause["requires"]) == (
        "Drawdown pause", ["risk"], "unverified", [])
    assert next(row for row in rows if row["id"] == "leaders")["params"][0] == {
        "name": "leaders_min_price", "type": "number", "value": 10}


def test_slot_and_ids_filter_and_ids_add_the_operations():
    assert [row["id"] for row in list_methods(slot="execution")] == ["market_on_open", "pivot_buy_stop_limit", "sell_open"]
    assert [row["id"] for row in list_methods(slot="risk")] == [
        "breakeven_stop", "dd_pause", "ema21_trail", "partial_profit", "stop_distance", "stop_exit", "time_stop"]
    named = list_methods(ids=["stop_distance", "dd_pause"])
    assert [row["id"] for row in named] == ["dd_pause", "stop_distance"]
    assert named[0]["operations"] == CATALOG["dd_pause"].operations
    assert [row["id"] for row in list_methods(slot="portfolio", ids=["stop_distance", "dd_pause"])] == ["stop_distance"]
    assert list_methods(slot="alpha", ids=["dd_pause"]) == []
    # A caller that changes what it was given doesn't change the catalog.
    named[0]["operations"].clear()
    assert len(list_methods(ids=["dd_pause"])[0]["operations"]) == 4


def test_an_unknown_slot_or_id_is_refused_not_an_empty_list():
    with pytest.raises(CatalogError) as slot:
        list_methods(slot="entries")
    assert (slot.value.code, slot.value.message) == (
        "unknown_slot", "No slot is named entries. Use universe, alpha, portfolio, risk or execution.")
    with pytest.raises(CatalogError) as method:
        list_methods(ids=["dd_pause", "pivot"])
    assert (method.value.code, method.value.message) == (
        "unknown_method", "No method has the id pivot. List the methods to see the ids you can use.")


def test_reads_fields_are_returned_by_the_leaders_query():
    provided = set(CATALOG["leaders"].provides_fields)
    for method in CATALOG.values():
        assert set(method.reads_fields) <= provided, (method.id, set(method.reads_fields) - provided)


# --- the composed MVP is the Researcher's document -------------------------------------------


def _inline(value, params, defs):
    if isinstance(value, dict):
        if value.get("type") == "ref" and value.get("ns") == "param":
            return {"type": "lit", "value": params[value["field"]]["value"]}
        if value.get("type") == "ref" and value.get("ns") == "def":
            return _inline(defs[value["field"]], params, defs)
        return {k: _inline(v, params, defs) for k, v in value.items()}
    if isinstance(value, list):
        return [_inline(v, params, defs) for v in value]
    return value


def _shape(doc, skip_rules=()):
    """The document with every param and def inlined and rule ids dropped, comparable across names."""
    inline = lambda v: _inline(v, doc["params"], doc["defs"])  # noqa: E731
    rules = {}
    for slot in ("universe", "alpha", "portfolio", "risk", "execution"):
        rules[slot] = sorted(
            (json.dumps(inline({k: v for k, v in r.items() if k != "id"}), sort_keys=True)
             for r in doc[slot].get("rules", []) if r["id"] not in skip_rules))
    return {"rules": rules, "query": inline(doc["universe"]["query"]),
            "allocation": inline(doc["portfolio"]["allocation"]), "regime": doc.get("regime"),
            "schedule": doc["schedule"]}


@pytest.mark.parametrize(("order", "fixture"), [(TARGET, "v3-mvp-growth-breakout"),
                                               (NOW, "v3-mvp-growth-breakout-now")], ids=["target", "now"])
def test_the_composed_mvp_is_the_researchers_document(order, fixture):
    original = json.loads((FIXTURES / f"{fixture}.json").read_text())
    composed = compose(order)
    composed["schedule"] = copy.deepcopy(original["schedule"])
    # trail_50 (R6) isn't in the catalog: its usual form needs a 50-day EMA (#269).
    assert _shape(composed) == _shape(original, skip_rules={"trail_50"})
