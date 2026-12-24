"""Version 3 authoring metadata matches the contract it describes (ADR 0004, 0025)."""

from __future__ import annotations

import json
from pathlib import Path

from sigmarail_spec.authoring_v3 import v3_authoring
from sigmarail_spec.document import STATE_FIELDS
from sigmarail_spec.lang.nodes import NODE_TYPES
from sigmarail_spec.rules import ACTION_TYPES, SLOT_RULES, SLOTS

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "v3" / "spy-buy-and-hold.json"
KINDS = {"expr", "expr_list", "literal_list", "order_keys", "enum", "string", "integer", "number", "literal"}


def test_metadata_is_plain_json():
    assert json.loads(json.dumps(v3_authoring())) == v3_authoring()


def test_slots_match_the_slot_table():
    meta = v3_authoring()
    assert [s["slot"] for s in meta["slots"]] == list(SLOTS)
    for entry in meta["slots"]:
        rules = SLOT_RULES[entry["slot"]]
        assert set(entry["actions"]) == set(rules.actions)
        assert set(entry["namespaces"]) == set(rules.namespaces)
        assert entry["no_match"] == rules.no_match


def test_every_action_and_node_is_described_with_known_kinds():
    meta = v3_authoring()
    assert {a["type"] for a in meta["actions"]} == {c.model_fields["type"].default for c in ACTION_TYPES}
    assert [n["type"] for n in meta["nodes"]] == [c.model_fields["type"].default for c in NODE_TYPES]
    for item in meta["actions"] + meta["nodes"]:
        for field in item["fields"]:
            assert field["kind"] in KINDS, (item["type"], field)
    insight = next(a for a in meta["actions"] if a["type"] == "insight")
    assert {f["name"]: f["kind"] for f in insight["fields"]} == {
        "direction": "enum", "period_days": "expr", "confidence": "expr", "weight": "expr", "setup": "string",
    }
    assert not next(f for f in insight["fields"] if f["name"] == "setup")["required"]
    # ADR 0040: an insight is terminal in Alpha. ADR 0094: so is every Portfolio action.
    assert {a["type"] for a in meta["actions"] if a["terminal"]} == {
        "insight", "target_weight", "target_quantity", "exit"}


def test_allocation_limits_are_expressions_and_all_required():
    fields = {f["name"]: f for f in v3_authoring()["allocation"]["fields"]}
    for name in ("max_positions", "max_weight", "max_exposure", "cash_buffer"):
        assert fields[name]["kind"] == "expr" and fields[name]["required"]
    assert fields["overflow"]["values"] == ["skip", "scale"]
    assert fields["order_by"]["kind"] == "order_keys"


def test_rule_options_come_from_the_rule_model():
    fields = {f["name"]: f for f in v3_authoring()["rule"]["fields"]}
    priority = {k: v for k, v in fields["priority"].items() if k not in ("title", "unit", "meaning")}
    assert priority == {"name": "priority", "required": False, "kind": "integer", "default": 0}
    assert fields["once"]["values"] == ["symbol", "position", "strategy"]
    assert not fields["once"]["required"]


def test_state_fields_are_listed():
    names = {(f["ns"], f["name"]) for f in v3_authoring()["fields"]}
    assert {(s.ns, s.name) for s in STATE_FIELDS} <= names
    assert ("row", "closeunadj") in names


def test_reference_example_uses_only_described_actions_and_nodes():
    meta = v3_authoring()
    actions = {a["type"] for a in meta["actions"]}
    nodes = {n["type"] for n in meta["nodes"]} | {"query"}
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def walk(value):
        if isinstance(value, dict):
            if "type" in value and isinstance(value["type"], str):
                yield value["type"]
            for child in value.values():
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    for slot in SLOTS:
        body = document[slot]
        for rule in body.get("rules", []):
            for action in rule["then"]:
                assert action["type"] in actions
                assert action["type"] in next(s for s in meta["slots"] if s["slot"] == slot)["actions"]
            assert set(walk(rule["when"])) <= nodes


def test_allocation_order_and_settings_fields_serve_their_row_text():
    """#864: each field a person fills in has a label, a one-line meaning and the words shown
    beside its value; a fraction of equity says so, and each choice has its own title."""
    from sigmarail_spec.authoring_v3 import v3_authoring

    served = v3_authoring()
    allocation = {f["name"]: f for f in served["allocation"]["fields"]}
    order = {f["name"]: f for f in next(a for a in served["actions"] if a["type"] == "order")["fields"]}
    schedule = {f["name"]: f for f in served["schedule"]["fields"]}
    for field in [*allocation.values(), *order.values(), *schedule.values()]:
        assert field["title"] and field["summary"] and field["unit_text"], field["name"]
        assert len(field["summary"]) < len(field["meaning"]) or field["name"] == "decide", field["name"]
    for name in ("max_weight", "max_exposure", "cash_buffer"):
        assert allocation[name]["display"] == "percent_of_equity"
        assert allocation[name]["unit"] == "fraction"  # the stored form is unchanged
    assert allocation["max_weight"]["unit_text"] == "share of equity: 0.25 = 25%"
    titles = lambda field: {v["value"]: v["title"] for v in field["value_text"]}  # noqa: E731
    assert titles(allocation["overflow"]) == {"skip": "Skip", "scale": "Scale down"}
    assert titles(order["order_type"]) == {
        "market": "Market", "limit": "Limit", "stop": "Buy stop", "stop_limit": "Buy stop-limit"}
    assert titles(order["session"]) == {"open": "At the open", "close": "At the close", "day": "For the day"}
    assert titles(order["tif"]) == {"day": "Day"} and order["tif"]["unit_text"] == "fixed: Day"
    assert set(titles(allocation["overflow"])) == set(allocation["overflow"]["values"])
    assert set(titles(order["order_type"])) == set(order["order_type"]["values"])
    assert set(titles(order["session"])) == set(order["session"]["values"])
    assert served["param"]["title"] == "Parameter" and "param.name" in served["param"]["summary"]
    params = {f["name"]: f for f in served["param"]["fields"]}
    assert titles(params["type"]) == {"number": "Number", "bool": "True/false", "string": "Text"}
    assert served["problem_groups"] == [{
        "path": "portfolio.allocation", "code": "missing_value", "title": "Set the five limits (none is filled in for you)",
        "meaning": "The allocation needs a value for each limit."}]


def test_the_run_costs_setting_is_served_as_a_topic():
    """#855: the Learn walk's run-costs step reads model:run.costs from the served run settings."""
    from sigmarail_spec.authoring_v3 import v3_authoring

    costs = {f["name"]: f for f in v3_authoring()["run"]["fields"]}["costs"]
    assert costs["title"] == "Run costs"
    assert "already in the returns" in costs["meaning"] and "past its limit" in costs["meaning"]


def test_minutes_is_served_as_its_one_runnable_value():
    """#841: Check accepts only 30 minutes, so the editor is offered only 30 (ge = le = 30)."""
    from sigmarail_spec.authoring_v3 import v3_authoring
    from sigmarail_spec.document import Schedule

    minutes = {f["name"]: f for f in v3_authoring()["schedule"]["fields"]}["minutes"]
    assert (minutes["ge"], minutes["le"]) == (30, 30)
    assert Schedule.model_validate({"decide": "before_open", "minutes": 45}).minutes == 45  # the document allows it
