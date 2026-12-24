"""Editing contract: outline, diagnostics, items, operations and merge (strategy-editing design, 7.1)."""

import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from sigmarail_spec import edits
from sigmarail_spec.edits import EditError, apply, blank_document, canonical, check_outline, diagnose

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted(p.stem for p in (ROOT / "examples" / "v3").glob("*.json") if p.stem != "manifest")
FIXTURES = ROOT / "tests" / "fixtures" / "editing"


def example(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "examples" / "v3" / f"{name}.json").read_text())


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def codes(diags) -> list[tuple[str, str]]:
    return [(d.code, d.path) for d in diags]


def leaders() -> dict[str, Any]:
    return example("liquid-rs-leaders")


def label(slot: str, rule: str, value: str) -> dict[str, Any]:
    return {"op": "set_rule", "slot": slot, "rule": rule, "field": "label", "value": value}


# ----- fixtures are current -----------------------------------------------------------------


def test_fixtures_are_generated_from_the_current_examples():
    spec = importlib.util.spec_from_file_location("editing_fixtures", ROOT / "tools" / "editing_fixtures.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = module.fixtures()
    on_disk = {p.name for p in FIXTURES.glob("*.json")}
    assert on_disk == set(expected), "run tools/editing_fixtures.py"
    for name, data in expected.items():
        assert fixture(name) == json.loads(json.dumps(data)), f"{name} is stale; run tools/editing_fixtures.py"


# ----- examples ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_has_no_diagnostics(name):
    assert diagnose(example(name)) == []


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_items_match_fixture(name):
    assert edits.items(example(name)) == fixture(f"items-{name}.json")


def test_rule_descriptions_match_snapshot():
    snapshot = fixture("describe-rules.json")
    assert {name: edits.describe_rules(example(name)) for name in EXAMPLES} == snapshot
    trend = snapshot["trend-template-breakout"]
    # Fields read by their served titles, as on the Universe page (#671); a definition keeps its name.
    assert trend["risk.rule.r1"] == "when not (Current stop is known): set the stop at Average entry price - stop_distance"
    assert "parameter risk_pct" in trend["portfolio.rule.p1"]  # parameters have no title yet


def test_expression_descriptions_match_snapshot():
    snapshot = fixture("describe-expressions.json")
    assert {name: edits.describe_expressions(example(name)) for name in EXAMPLES} == snapshot
    etf = snapshot["etf-momentum-rotation"]
    assert etf["universe.query.where"] == (
        'Security type (category) equals "etf" and Average daily dollar volume, 20 sessions (USD) is at least 50,000,000')
    assert etf["universe.query.order_by[0].expr"] == "Price return, 3 months (fraction)"


def test_describe_names_fields_by_title_only_inside_the_editors_descriptions():
    from sigmarail_spec.lang import parse_expr

    node = parse_expr({"type": "ref", "ns": "pos", "field": "stop"})
    with edits.plain_field_titles():
        assert node.describe() == "Current stop"
    assert node.describe() == "position stop"  # every other caller keeps namespace and name


def test_expression_descriptions_skip_what_does_not_parse():
    doc = example("liquid-rs-leaders")
    doc["universe"]["query"]["where"] = {"type": "gte", "left": None, "right": {"type": "lit", "value": 1}}
    doc["alpha"]["rules"][0]["when"] = None
    described = edits.describe_expressions(doc)
    assert "universe.query.where" not in described
    assert "alpha.rules[id=a1].when" not in described
    assert described["alpha.rules[id=a1].then[0].period_days"] == "1"


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_rebuilds_from_blank(name):
    """The operations can express every part of a real strategy."""
    result = apply(blank_document(), fixture(f"build-{name}.json")["operations"])
    assert canonical(result.document) == canonical(example(name))
    assert diagnose(result.document) == []


@pytest.mark.parametrize("name", EXAMPLES)
def test_items_round_trip(name):
    doc = example(name)
    assert canonical(edits.from_items(edits.items(doc))) == canonical(doc)


# ----- outline -------------------------------------------------------------------------------


def test_blank_document_passes_the_outline():
    assert check_outline(blank_document()) == []


def test_outline_refuses_duplicate_rule_ids():
    doc = leaders()
    doc["portfolio"]["rules"].append(copy.deepcopy(doc["portfolio"]["rules"][0]))
    found = check_outline(doc)
    assert codes(found) == [("invalid_outline", "portfolio.rules[id=p1].id")]
    assert found[0].rule_id == "p1"


@pytest.mark.parametrize("bad_id", ["A1", "1a", "a-b", "", None, "a" * 64])
def test_outline_refuses_bad_rule_ids(bad_id):
    doc = leaders()
    doc["alpha"]["rules"][0]["id"] = bad_id
    assert codes(check_outline(doc)) == [("invalid_outline", "alpha.rules[0].id")]


def test_outline_refuses_a_missing_slot_and_unknown_parts():
    doc = leaders()
    del doc["execution"]
    doc["extra"] = 1
    assert codes(check_outline(doc)) == [("invalid_outline", "execution"), ("invalid_outline", "extra")]


@pytest.mark.parametrize("risk", [{}, {"mode": "rules"}, {"mode": "none", "rules": []}, {"rules": {}}, []])
def test_outline_refuses_other_risk_forms(risk):
    doc = leaders()
    doc["risk"] = risk
    assert ("invalid_outline", "risk") in codes(check_outline(doc)) or codes(check_outline(doc)) == [
        ("invalid_outline", "risk.rules")]


def test_outline_problems_are_returned_alone():
    doc = blank_document()
    doc["alpha"] = []
    assert codes(diagnose(doc)) == [("invalid_outline", "alpha")]


# ----- diagnostics ---------------------------------------------------------------------------


def test_blank_document_reports_every_empty_slot_and_allocation_problem():
    """#863: in the order a person fixes them: the slots in run order, the query before Universe's
    rules, Portfolio's rules before its limits."""
    assert codes(diagnose(blank_document())) == [
        ("missing_query", "universe.query"),
        ("empty_slot", "universe.rules"),
        ("empty_slot", "alpha.rules"),
        ("empty_slot", "portfolio.rules"),
        ("missing_value", "portfolio.allocation.max_positions"),
        ("missing_value", "portfolio.allocation.max_weight"),
        ("missing_value", "portfolio.allocation.max_exposure"),
        ("missing_value", "portfolio.allocation.cash_buffer"),
        ("missing_value", "portfolio.allocation.overflow"),
        ("empty_slot", "execution.rules"),
    ]


def test_blank_document_problems_say_what_to_do_in_plain_words():
    """#863: each line starts with what to do; no raw key in it."""
    messages = {d.path: d.message for d in diagnose(blank_document())}
    assert messages["universe.query"].startswith("Pick a screen: ")
    assert messages["alpha.rules"] == (
        "Add a rule: Alpha needs at least one rule that says when a stock has a setup worth buying.")
    # The group heading says none is filled in; each line only names its limit and unit (#864).
    assert messages["portfolio.allocation.max_weight"] == "Set Largest position (share of equity: 0.25 = 25%)."
    assert messages["portfolio.allocation.max_positions"] == "Set Most positions (stocks)."
    assert messages["portfolio.allocation.overflow"] == "Set When buys don't fit (Skip or Scale down)."
    for message in messages.values():
        assert "_" not in message and "defaults exist" not in message and "% of equity)" not in message


EMPTY_SORT_KEY = "This sort key is empty. Choose a field or a formula, or remove it."


def test_an_empty_universe_sort_key_is_named_in_plain_words():
    """#1402 decision 5: the code stays `schema`; only the message changes, at the key's own path."""
    doc = example("etf-momentum-rotation")
    doc["universe"]["query"]["order_by"] = [
        {"expr": None, "direction": "desc"},
        {"expr": {"type": "ref", "ns": "row", "field": "ticker"}, "direction": "asc"},
        {"expr": None, "direction": "asc"},
    ]
    assert [(d.code, d.path, d.message) for d in diagnose(doc)] == [
        ("schema", "universe.query.order_by[0].expr", EMPTY_SORT_KEY),
        ("schema", "universe.query.order_by[2].expr", EMPTY_SORT_KEY),
    ]


REF = {"type": "ref", "ns": "row", "field": "ticker"}


SORT_KEY_SHAPES = json.loads((ROOT / "tests" / "fixtures" / "sort-key-shapes.json").read_text())


def _sorted_by(expr, defs=None):
    doc = example("etf-momentum-rotation")
    key = {"direction": "desc"} if expr == "missing" else {"expr": expr, "direction": "desc"}
    doc["universe"]["query"]["order_by"] = [{"expr": REF, "direction": "asc"}, key]
    doc["defs"] = defs or {}
    return [(d.code, d.path, d.message) for d in diagnose(doc)]


@pytest.mark.parametrize(
    "expr",
    [pytest.param("missing", id="no expr at all"), *(pytest.param(s["expr"], id=s["name"]) for s in SORT_KEY_SHAPES["empty"])],
)
def test_a_sort_key_with_nothing_chosen_yet_is_said_once_as_empty(expr):
    """What each choice in Studio's sort key writes before a field is picked or anything is typed:
    one message at the key, not the schema's messages beneath it."""
    assert _sorted_by(expr) == [("schema", "universe.query.order_by[1].expr", EMPTY_SORT_KEY)]


@pytest.mark.parametrize("expr", [pytest.param(s["expr"], id=s["name"]) for s in SORT_KEY_SHAPES["not_empty"]])
def test_a_sort_key_with_something_chosen_is_never_called_empty(expr):
    """The shapes Studio reads the same way: a key that isn't empty keeps its own problems, or has none."""
    assert EMPTY_SORT_KEY not in [message for _, _, message in _sorted_by(expr)]


AT_KEY = "universe.query.order_by[1].expr"


def test_a_half_written_sort_key_keeps_its_own_problems():
    """A formula the author has begun, a value that isn't an expression, and a field with no
    namespace are not empty keys."""
    assert _sorted_by({"type": "add", "left": REF, "right": None}) == [
        ("schema", f"{AT_KEY}.right", "Input should be a valid dictionary or object to extract fields from"),
    ]
    assert _sorted_by({}) == [("schema", AT_KEY, "Unable to extract tag using discriminator 'type'")]
    assert _sorted_by({"type": "ref", "field": "ticker"}) == [("schema", f"{AT_KEY}.ns", "Field required")]
    assert _sorted_by({"type": "ref", "ns": None, "field": "ticker"}) == [
        ("schema", f"{AT_KEY}.ns", "Input should be a valid string"),
    ]


def test_a_mistake_in_an_empty_sort_key_keeps_its_own_message():
    """The empty message stands in only for what nothing being chosen causes (#1409)."""
    # A node type the schema doesn't have is only that.
    [(code, path, message)] = _sorted_by({"type": "nope", "of": None})
    assert (code, path) == ("schema", AT_KEY)
    assert message.startswith("Input tag 'nope' found using 'type' does not match any of the expected tags")
    # A property the node doesn't have is said beside the empty key.
    assert _sorted_by({"type": "ref", "ns": None, "field": None, "bogus": None}) == [
        ("schema", AT_KEY, EMPTY_SORT_KEY),
        ("schema", f"{AT_KEY}.bogus", "Extra inputs are not permitted"),
    ]


def test_a_sort_key_that_reads_a_definition_is_not_empty_whatever_the_definition_holds():
    """Empty is decided on the query as written, before definitions are inlined (#1409)."""
    found = _sorted_by({"type": "ref", "ns": "def", "field": "blank"}, {"blank": {"type": "add", "left": None, "right": None}})
    assert EMPTY_SORT_KEY not in [message for _, _, message in found]
    assert ("schema", f"{AT_KEY}.left", "Input should be a valid dictionary or object to extract fields from") in found
    assert ("schema", f"{AT_KEY}.right", "Input should be a valid dictionary or object to extract fields from") in found


def test_an_empty_sort_key_hides_no_other_problem_of_the_key_or_the_query():
    doc = example("etf-momentum-rotation")
    doc["universe"]["query"]["order_by"] = [{"expr": {"type": "ref", "ns": None, "field": None}, "direction": "sideways"}]
    doc["universe"]["query"]["limit"] = "ten"
    found = [(d.path, d.message) for d in diagnose(doc)]
    assert ("universe.query.order_by[0].expr", EMPTY_SORT_KEY) in found
    assert [path for path, _ in found] == ["universe.query.order_by[0].expr", "universe.query.order_by[0].direction", "universe.query.limit"]


def test_an_empty_portfolio_sort_key_keeps_its_own_message():
    """Only the Universe query's sort keys are covered (#434 holds Portfolio's own order)."""
    doc = leaders()
    doc["portfolio"]["allocation"]["order_by"] = [{"expr": None, "direction": "desc"}]
    found = diagnose(doc)
    assert [(d.code, d.path) for d in found] == [("invalid_expression", "portfolio.allocation.order_by[0].expr")]
    assert found[0].message.startswith("1 validation error for tagged-union")


def test_schema_errors_carry_rule_id_paths():
    doc = leaders()
    doc["portfolio"]["rules"][1]["when"] = {"type": "gt", "left": {"type": "ref", "ns": "row", "field": "rs_rating"}}
    found = diagnose(doc)
    assert codes(found) == [("schema", "portfolio.rules[id=p2].when.right")]
    assert found[0].rule_id == "p2"


@pytest.mark.parametrize("name", EXAMPLES)
def test_removing_the_only_action_gives_one_diagnostic_at_that_rule(name):
    doc = example(name)
    slot, rule = next((s, r) for s in ("alpha", "portfolio", "execution") for r in doc[s]["rules"] if len(r["then"]) == 1)
    rule["then"] = []
    found = diagnose(doc)
    assert [(d.code, d.path, d.rule_id) for d in found] == [("schema", f"{slot}.rules[id={rule['id']}].then", rule["id"])]


def test_a_broken_rule_does_not_hide_problems_elsewhere():
    doc = leaders()
    doc["alpha"]["rules"][0]["then"] = []
    doc["execution"]["rules"] = []
    assert codes(diagnose(doc)) == [("schema", "alpha.rules[id=a1].then"), ("empty_slot", "execution.rules"),
                                    ("uncovered_side", "execution.rules"), ("uncovered_side", "execution.rules")]


def test_semantic_problems_carry_rule_ids():
    doc = leaders()
    doc["portfolio"]["rules"][1]["when"] = {"type": "ref", "ns": "row", "field": "not_a_field"}
    found = diagnose(doc)
    assert [d.rule_id for d in found] == ["p2"]
    assert found[0].path.startswith("portfolio.rules[id=p2].when")


@pytest.mark.parametrize("direction", ["down", "flat"])
def test_short_and_flat_insights_get_a_diagnostic_at_the_rule(direction):
    # ADR 0011: version 1 is long only; ADR 0027: the document saves but can't run.
    doc = leaders()
    doc["alpha"]["rules"][0]["then"][0]["direction"] = direction
    found = diagnose(doc)
    assert [(d.code, d.path, d.message, d.rule_id) for d in found] == [(
        "unsupported_direction", "alpha.rules[id=a1].then[0].direction",
        "SigmaRail is long only: an insight's direction must be up.", "a1",
    )]


def test_no_example_uses_a_short_or_flat_insight():
    for name in EXAMPLES:
        doc = example(name)
        directions = {a.get("direction") for r in doc["alpha"]["rules"] for a in r["then"] if a.get("type") == "insight"}
        assert directions <= {"up"}, name


def test_mixed_price_bases_are_reported():
    doc = example("trend-template-breakout")
    doc["universe"]["query"]["fields"]["sma50d"] = {"type": "ref", "ns": "row", "field": "sma50d"}
    doc["alpha"]["rules"][0]["when"] = {"type": "lt", "left": {"type": "ref", "ns": "row", "field": "closeunadj"},
                                        "right": {"type": "ref", "ns": "row", "field": "sma50d"}}
    assert [(d.code, d.path, d.rule_id) for d in diagnose(doc)] == [("basis_mismatch", "alpha.rules[id=a1].when", "a1")]


def test_unknown_def_is_reported_where_it_is_used():
    doc = example("trend-template-breakout")
    doc["risk"]["rules"][1]["then"][0]["price"]["right"]["field"] = "nope"
    found = diagnose(doc)
    assert [(d.code, d.path, d.rule_id) for d in found] == [("unknown_def", "risk.rules[id=r1]", "r1")]


# ----- operations ----------------------------------------------------------------------------

RULE = {"id": "a2", "label": "Second", "when": {"type": "lit", "value": True},
        "then": [{"type": "insight", "direction": "up", "period_days": {"type": "lit", "value": 1}}]}


def ids(doc, slot):
    return [r["id"] for r in doc[slot]["rules"]]


def test_add_rule_after_and_first():
    doc = apply(leaders(), [{"op": "add_rule", "slot": "alpha", "rule": RULE, "after": "a1"}])
    assert ids(doc.document, "alpha") == ["a1", "a2"]
    assert doc.touched == {"alpha.rule.a2", "alpha.order"}
    first = apply(leaders(), [{"op": "add_rule", "slot": "alpha", "rule": RULE, "after": None}])
    assert ids(first.document, "alpha") == ["a2", "a1"]


def test_remove_and_move_rule():
    removed = apply(leaders(), [{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}])
    assert ids(removed.document, "portfolio") == ["p2"]
    assert removed.touched == {"portfolio.rule.p1", "portfolio.order"}
    moved = apply(leaders(), [{"op": "move_rule", "slot": "portfolio", "rule": "p2", "after": None}])
    assert ids(moved.document, "portfolio") == ["p2", "p1"]
    assert moved.touched == {"portfolio.order"}


def test_set_rule_fields():
    result = apply(leaders(), [
        {"op": "set_rule", "slot": "portfolio", "rule": "p2", "field": "priority", "value": 5},
        {"op": "set_rule", "slot": "portfolio", "rule": "p2", "field": "once", "value": "position"},
        {"op": "set_rule", "slot": "portfolio", "rule": "p1", "field": "priority", "value": None},
    ])
    p1, p2 = result.document["portfolio"]["rules"]
    assert (p2["priority"], p2["once"]) == (5, "position")
    assert "priority" not in p1
    assert result.touched == {"portfolio.rule.p1", "portfolio.rule.p2"}


def test_document_level_operations_touch_their_items():
    doc = leaders()
    result = apply(doc, [
        {"op": "set_name", "value": "Renamed"},
        {"op": "set_schedule", "value": {"decide": "before_open", "minutes": 45}},
        {"op": "set_allocation", "field": "overflow", "value": "scale"},
        {"op": "set_param", "name": "lookback", "value": {"type": "number", "value": 20}},
        {"op": "set_param", "name": "exit_rs", "value": None},
        {"op": "set_def", "name": "strong", "value": {"type": "lit", "value": True}},
        {"op": "set_query", "value": {**doc["universe"]["query"], "limit": {"type": "lit", "value": 50}}},
    ])
    assert result.touched == {"name", "schedule", "portfolio.allocation.overflow", "params.lookback",
                              "params.exit_rs", "defs.strong", "universe.query"}


def test_set_risk_mode_both_ways():
    on = apply(leaders(), [{"op": "set_risk_mode", "mode": "rules"},
                           {"op": "add_rule", "slot": "risk", "rule": {**RULE, "id": "r1"}, "after": None}])
    assert on.document["risk"]["rules"][0]["id"] == "r1"
    assert on.touched == {"risk.mode", "risk.rule.r1", "risk.order"}
    off = apply(on.document, [{"op": "set_risk_mode", "mode": "none", "discard_rules": True}])
    assert off.document["risk"] == {"mode": "none"}


def test_operations_do_not_check_expressions():
    """An agent may add a rule now and fill in its condition later; diagnose reports it."""
    rule = {"id": "a2", "label": "Later", "when": None, "then": []}
    result = apply(leaders(), [{"op": "add_rule", "slot": "alpha", "rule": rule, "after": "a1"}])
    assert {d.rule_id for d in diagnose(result.document)} == {"a2"}


@pytest.mark.parametrize("op,code", [
    ({"op": "add_rule", "slot": "alpha", "rule": {**RULE, "id": "a1"}, "after": None}, "duplicate_rule"),
    ({"op": "add_rule", "slot": "alpha", "rule": RULE, "after": "zz"}, "unknown_after"),
    ({"op": "add_rule", "slot": "risk", "rule": RULE, "after": None}, "risk_mode_none"),
    ({"op": "add_rule", "slot": "alpha", "rule": {**RULE, "id": "Bad"}, "after": None}, "invalid_rule_id"),
    ({"op": "remove_rule", "slot": "alpha", "rule": "zz"}, "unknown_rule"),
    ({"op": "move_rule", "slot": "alpha", "rule": "zz", "after": None}, "unknown_rule"),
    ({"op": "move_rule", "slot": "portfolio", "rule": "p1", "after": "zz"}, "unknown_after"),
    ({"op": "set_rule", "slot": "alpha", "rule": "zz", "field": "label", "value": "x"}, "unknown_rule"),
    ({"op": "set_rule", "slot": "alpha", "rule": "a1", "field": "id", "value": "x"}, "invalid_operation"),
    ({"op": "set_allocation", "field": "leverage", "value": 2}, "invalid_operation"),
    ({"op": "set_param", "name": "nope", "value": None}, "unknown_param"),
    ({"op": "set_def", "name": "nope", "value": None}, "unknown_def"),
    ({"op": "rename_rule", "slot": "alpha", "rule": "a1"}, "invalid_operation"),
    ({"op": "set_name", "value": "x", "extra": 1}, "invalid_operation"),
])
def test_each_failure(op, code):
    with pytest.raises(EditError) as err:
        apply(leaders(), [op])
    assert (err.value.index, err.value.code) == (0, code)


def test_switching_risk_off_with_rules_needs_discard():
    trend = example("trend-template-breakout")
    with pytest.raises(EditError) as err:
        apply(trend, [{"op": "set_risk_mode", "mode": "none"}])
    assert err.value.code == "rules_exist"


def test_apply_is_all_or_nothing_and_pure():
    doc = leaders()
    before = canonical(doc)
    with pytest.raises(EditError) as err:
        apply(doc, [{"op": "set_name", "value": "Changed"}, {"op": "remove_rule", "slot": "alpha", "rule": "zz"}])
    assert err.value.index == 1
    assert canonical(doc) == before
    apply(doc, [{"op": "set_name", "value": "Changed"}])
    assert canonical(doc) == before


def test_touched_equals_changed_items():
    doc = leaders()
    result = apply(doc, [label("alpha", "a1", "x"), label("alpha", "a1", doc["alpha"]["rules"][0]["label"])])
    assert result.touched == set()


def test_apply_refuses_a_document_that_fails_the_outline():
    doc = leaders()
    del doc["alpha"]
    with pytest.raises(EditError) as err:
        apply(doc, [{"op": "set_name", "value": "x"}])
    assert err.value.code == "invalid_outline"


# ----- merge (reference for Studio's twin) ---------------------------------------------------

MERGE_CASES = sorted(p.stem.removeprefix("merge-") for p in FIXTURES.glob("merge-*.json"))


@pytest.mark.parametrize("case", MERGE_CASES)
def test_merge_fixture(case):
    data = fixture(f"merge-{case}.json")
    assert canonical(apply(data["base"], data["mine_operations"]).document) == canonical(data["mine"])
    assert canonical(apply(data["base"], data["theirs_operations"]).document) == canonical(data["theirs"])
    result = edits.merge_documents(data["base"], data["mine"], data["theirs"])
    assert canonical(result.document) == canonical(data["expected"]["document"])
    assert [c.key for c in result.conflicts] == data["expected"]["conflicts"]


def merge(mine_ops, theirs_ops, base=None):
    base = base or leaders()
    return edits.merge_documents(base, apply(base, mine_ops).document, apply(base, theirs_ops).document)


def test_merge_keeps_edits_to_different_rules():
    result = merge([label("alpha", "a1", "mine")], [label("portfolio", "p2", "theirs")])
    assert result.conflicts == ()
    assert result.document["alpha"]["rules"][0]["label"] == "mine"
    assert result.document["portfolio"]["rules"][1]["label"] == "theirs"


def test_merge_conflicts_on_the_same_rule_and_on_edit_against_delete():
    assert [c.key for c in merge([label("alpha", "a1", "m")], [label("alpha", "a1", "t")]).conflicts] == ["alpha.rule.a1"]
    edit_delete = merge([label("portfolio", "p1", "m")], [{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}])
    assert [c.key for c in edit_delete.conflicts] == ["portfolio.rule.p1"]
    delete_edit = merge([{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}], [label("portfolio", "p1", "t")])
    assert [c.key for c in delete_edit.conflicts] == ["portfolio.rule.p1"]


def test_merge_order_when_both_sides_reorder():
    extra = {**RULE, "id": "p3", "then": [{"type": "exit"}]}
    result = merge([{"op": "add_rule", "slot": "portfolio", "rule": extra, "after": "p2"}],
                   [{"op": "move_rule", "slot": "portfolio", "rule": "p2", "after": None}])
    assert ids(result.document, "portfolio") == ["p2", "p1", "p3"]


def test_merge_drops_rules_deleted_on_either_side_from_the_order():
    result = merge([{"op": "move_rule", "slot": "portfolio", "rule": "p2", "after": None}],
                   [{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}])
    assert result.conflicts == ()
    assert ids(result.document, "portfolio") == ["p2"]


def test_merge_parameters():
    doc = leaders()
    p = lambda n, v: {"op": "set_param", "name": n, "value": {**doc["params"][n], "value": v}}  # noqa: E731
    result = merge([p("max_names", 12), p("exit_rs", 60)], [p("min_rs", 85), p("exit_rs", 65)], doc)
    assert [c.key for c in result.conflicts] == ["params.exit_rs"]
    assert result.document["params"]["max_names"]["value"] == 12
    assert result.document["params"]["min_rs"]["value"] == 85
