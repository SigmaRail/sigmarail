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


# ----- describing a change (#1480) -----------------------------------------------------------

A1 = ("when Relative strength rating (percentile 0-100) is at least parameter min_rs and "
      "Close above the 200-day moving average (yes/no): emit an up insight for 1 sessions")
P1 = ("when Position open and Relative strength rating (percentile 0-100) is known and (not (In the universe) or "
      "Relative strength rating (percentile 0-100) is below parameter exit_rs): exit the whole position")
P2 = "when not (Position open) and not (Order working): target a weight of 0.95 / parameter max_names"
NO_TEXT = {"title": None, "unit": None, "display": None}
A1_LABEL = "Long while rated high enough and above the 200-day average"
P1_LABEL, P2_LABEL = "Exit leaders that lost leadership", "Enter at an equal weight"


def titled(title):
    return {"title": title, "unit": None, "display": None}


def changes(operations, base=None):
    base = base or leaders()
    return edits.describe_changes(base, apply(base, operations).document)


def test_equal_documents_have_no_changes():
    assert edits.describe_changes(leaders(), leaders()) == []
    assert changes([label("alpha", "a1", "Long while rated high enough and above the 200-day average")]) == []


def test_an_added_a_removed_and_an_edited_rule_are_each_described():
    after = apply(leaders(), [
        {"op": "add_rule", "slot": "alpha", "after": "a1", "rule": RULE},
        {"op": "remove_rule", "slot": "portfolio", "rule": "p2"},
        {"op": "set_rule", "slot": "execution", "rule": "e1", "field": "then",
         "value": [{"type": "order", "order_type": "market", "session": "open"}]},
    ]).document
    e1 = leaders()["execution"]["rules"][0]
    assert edits.describe_changes(leaders(), after) == [
        {"item": "alpha.rule.a2", "change": "added", "before": None, "after": RULE,
         "described": [{"path": "alpha.rule.a2", "before": None,
                        "after": "when true: emit an up insight for 1 sessions"},
                       {"path": "alpha.order", "before": None, "after": f"{A1_LABEL}, then Second"}],
         "title": "Second", "unit": None, "display": None},
        {"item": "portfolio.rule.p2", "change": "removed", "before": leaders()["portfolio"]["rules"][1], "after": None,
         "described": [{"path": "portfolio.rule.p2", "before": P2, "after": None}],
         "title": "Enter at an equal weight", "unit": None, "display": None},
        {"item": "execution.rule.e1", "change": "changed", "before": e1,
         "after": {**e1, "then": [{"type": "order", "order_type": "market", "session": "open"}]},
         "described": [{"path": "execution.rule.e1", "before": "when true: place a market order at the close",
                        "after": "when true: place a market order at the open, good for the day"}],
         "title": "Market on close", "unit": None, "display": None},
    ]


def test_a_moved_rule_is_one_change_to_the_rule_order():
    assert changes([{"op": "move_rule", "slot": "portfolio", "rule": "p2", "after": None}]) == [
        {"item": "portfolio.order", "change": "moved", "before": ["p1", "p2"], "after": ["p2", "p1"],
         "described": [{"path": "portfolio.order", "before": f"{P1_LABEL}, then {P2_LABEL}",
                        "after": f"{P2_LABEL}, then {P1_LABEL}"}],
         **titled("Rule order")}]


def test_an_added_or_removed_rule_is_not_also_reported_as_moved():
    first = {"op": "add_rule", "slot": "portfolio", "after": None, "rule": {**RULE, "id": "p0"}}
    assert [(c["item"], c["change"]) for c in changes([first])] == [("portfolio.rule.p0", "added")]
    removed = changes([{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}])
    assert [(c["item"], c["change"]) for c in removed] == [("portfolio.rule.p1", "removed")]
    # Risk gaining its rule list is the mode's change, never a move.
    assert [(c["item"], c["change"]) for c in changes([{"op": "set_risk_mode", "mode": "rules"}])] == [
        ("risk.mode", "changed")]


def test_each_fixed_part_has_its_title_and_a_name_a_param_and_the_regime_have_no_described_lines():
    regime = {"benchmark": "SPY"}
    got = changes([
        {"op": "set_name", "value": "Leaders"},
        {"op": "set_param", "name": "min_rs", "value": {"type": "number", "value": 85, "min": 75, "max": 95}},
        {"op": "set_param", "name": "fresh", "value": {"type": "bool", "value": True}},
        {"op": "set_schedule", "value": {"decide": "at_open"}},
        {"op": "set_regime", "value": regime},
        {"op": "set_risk_mode", "mode": "rules"},
    ])
    assert got == [
        {"item": "name", "change": "changed", "before": "Liquid relative-strength leaders", "after": "Leaders",
         "described": [], **titled("Strategy name")},
        {"item": "params.min_rs", "change": "changed", "before": {"type": "number", "value": 80, "min": 75, "max": 95},
         "after": {"type": "number", "value": 85, "min": 75, "max": 95}, "described": [],
         "title": "min_rs", "unit": None, "display": None},
        {"item": "params.fresh", "change": "added", "before": None, "after": {"type": "bool", "value": True},
         "described": [], "title": "fresh", "unit": None, "display": None},
        {"item": "schedule", "change": "changed", "before": {"decide": "at_close"}, "after": {"decide": "at_open"},
         # at_open is no time the Spec knows, so that side has no description.
         "described": [{"path": "schedule", "before": "Trade at the close", "after": None}],
         **titled("When it trades")},
        {"item": "regime", "change": "added", "before": None, "after": regime, "described": [],
         **titled("Market regime")},
        {"item": "risk.mode", "change": "changed", "before": "none", "after": "rules",
         "described": [{"path": "risk.mode", "before": "No Risk rules", "after": "Risk rules"}],
         **titled("Risk mode")},
    ]


def test_a_changed_def_has_its_description_on_each_side():
    close = {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "closeunadj"},
             "right": {"type": "lit", "value": 5}}
    assert changes([{"op": "set_def", "name": "liquid", "value": close}]) == [
        {"item": "defs.liquid", "change": "changed", "before": leaders()["defs"]["liquid"], "after": close,
         "described": [{
             "path": "defs.liquid",
             "before": 'Security type (category) equals "common_stock" and Close, unadjusted as traded (price) is at '
                       "least 10 and Average daily dollar volume, 20 sessions (USD) is at least parameter "
                       "min_dollar_volume",
             "after": "Close, unadjusted as traded (price) is at least 5"}],
         "title": "liquid", "unit": None, "display": None}]


def test_an_allocation_limit_carries_its_served_title_unit_and_display():
    got = changes([
        {"op": "set_allocation", "field": "max_positions", "value": {"type": "lit", "value": 8}},
        {"op": "set_allocation", "field": "max_weight", "value": {"type": "lit", "value": 0.08}},
        {"op": "set_allocation", "field": "overflow", "value": "scale"},
    ])
    assert got == [
        {"item": "portfolio.allocation.max_positions", "change": "changed",
         "before": {"type": "ref", "ns": "param", "field": "max_names"}, "after": {"type": "lit", "value": 8},
         "described": [{"path": "portfolio.allocation.max_positions", "before": "parameter max_names", "after": "8"}],
         "title": "Most positions", "unit": "stocks", "display": None},
        # The stored value stays a fraction; display only says how a person reads it.
        {"item": "portfolio.allocation.max_weight", "change": "changed",
         "before": {"type": "lit", "value": 0.1}, "after": {"type": "lit", "value": 0.08},
         "described": [{"path": "portfolio.allocation.max_weight", "before": "0.1", "after": "0.08"}],
         "title": "Largest position", "unit": "share of equity: 0.25 = 25%", "display": "percent_of_equity"},
        {"item": "portfolio.allocation.overflow", "change": "changed", "before": "skip", "after": "scale",
         "described": [], "title": "When buys don't fit", "unit": "choice", "display": None},
    ]


def test_group_limits_have_a_line_for_each_group_expression_that_differs():
    group = {"by": {"type": "ref", "ns": "row", "field": "sector"}, "max_positions": {"type": "lit", "value": 2}}
    base = apply(leaders(), [{"op": "set_allocation", "field": "groups", "value": [group]}]).document
    wider = [{**group, "max_positions": {"type": "lit", "value": 3}}]
    assert changes([{"op": "set_allocation", "field": "groups", "value": wider}], base) == [
        {"item": "portfolio.allocation.groups", "change": "changed", "before": [group], "after": wider,
         "described": [{"path": "portfolio.allocation.groups[0].max_positions", "before": "2", "after": "3"}],
         "title": "Group limits", "unit": "optional", "display": None}]
    removed = changes([{"op": "set_allocation", "field": "groups", "value": None}], base)
    assert [(c["item"], c["change"], c["after"]) for c in removed] == [("portfolio.allocation.groups", "removed", None)]


def test_a_query_whose_filter_changes_lists_that_filter_only():
    query = leaders()["universe"]["query"]
    where = {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "rs_rating"},
             "right": {"type": "lit", "value": 90}}
    assert changes([{"op": "set_query", "value": {**query, "where": where}}]) == [
        {"item": "universe.query", "change": "changed", "before": query, "after": {**query, "where": where},
         "described": [{"path": "universe.query.where",
                        "before": "liquid and Relative strength rating (percentile 0-100) is at least 50",
                        "after": "Relative strength rating (percentile 0-100) is at least 90"}],
         **titled("Universe query")}]


def test_a_rule_that_does_not_parse_is_listed_with_a_null_description_and_both_values():
    broken = {"type": "no_such_node"}
    got = changes([{"op": "set_rule", "slot": "alpha", "rule": "a1", "field": "when", "value": broken}])
    a1 = leaders()["alpha"]["rules"][0]
    assert got == [
        {"item": "alpha.rule.a1", "change": "changed", "before": a1, "after": {**a1, "when": broken},
         "described": [{"path": "alpha.rule.a1", "before": A1, "after": None}],
         "title": "Long while rated high enough and above the 200-day average", "unit": None, "display": None}]


def test_a_rule_with_no_label_is_titled_by_its_id():
    bare = {"id": "a9", "when": {"type": "lit", "value": True}, "then": []}
    got = changes([{"op": "add_rule", "slot": "alpha", "after": None, "rule": bare}])
    assert [(c["item"], c["title"], c["described"]) for c in got] == [
        ("alpha.rule.a9", "a9", [{"path": "alpha.rule.a9", "before": None, "after": None},
                                 {"path": "alpha.order", "before": None, "after": f"a9, then {A1_LABEL}"}])]


def test_every_change_is_an_item_in_document_order():
    base = apply(leaders(), [{"op": "set_risk_mode", "mode": "rules"},
                             {"op": "add_rule", "slot": "risk", "after": None, "rule": {**RULE, "id": "r1"}}]).document
    operations = [
        {"op": "set_risk_mode", "mode": "none", "discard_rules": True},
        {"op": "set_rule", "slot": "execution", "rule": "e1", "field": "label", "value": "At the close"},
        {"op": "set_allocation", "field": "cash_buffer", "value": {"type": "lit", "value": 0.05}},
        {"op": "move_rule", "slot": "portfolio", "rule": "p2", "after": None},
        {"op": "remove_rule", "slot": "portfolio", "rule": "p1"},
        {"op": "add_rule", "slot": "portfolio", "after": "p2", "rule": {**RULE, "id": "p3"}},
        {"op": "set_query", "value": {**leaders()["universe"]["query"], "limit": {"type": "lit", "value": 5}}},
        {"op": "set_def", "name": "liquid", "value": None},
        {"op": "set_name", "value": "Leaders"},
    ]
    result = apply(base, operations)
    got = edits.describe_changes(base, result.document)
    assert [(c["item"], c["change"]) for c in got] == [
        ("name", "changed"), ("defs.liquid", "removed"), ("universe.query", "changed"),
        ("portfolio.rule.p3", "added"), ("portfolio.rule.p1", "removed"), ("portfolio.allocation.cash_buffer", "changed"),
        ("risk.mode", "changed"), ("risk.rule.r1", "removed"), ("execution.rule.e1", "changed"),
    ]
    keys = set(edits.items(base)) | set(edits.items(result.document))
    assert {c["item"] for c in got} <= keys
    # Nothing that differs is left out, except a rule order that only gained or lost rules.
    assert {c["item"] for c in got} == result.touched - {"portfolio.order", "risk.order"}


# ----- which operation changed which item (#1502) --------------------------------------------


def test_apply_names_the_operations_that_changed_each_item():
    result = apply(leaders(), [
        label("alpha", "a1", "First"),                                                    # 0
        {"op": "set_rule", "slot": "alpha", "rule": "a1", "field": "priority", "value": 5},  # 1: same rule
        {"op": "set_risk_mode", "mode": "rules"},                                          # 2
        {"op": "add_rule", "slot": "risk", "after": None, "rule": {**RULE, "id": "r1"}},      # 3
        {"op": "set_name", "value": "Liquid relative-strength leaders"},                   # 4: changes nothing
    ])
    assert result.changed_by == {"alpha.rule.a1": (0, 1), "risk.mode": (2,), "risk.rule.r1": (3,),
                                 "risk.order": ()}
    assert set(result.changed_by) == result.touched


def test_an_operation_that_makes_two_changes_is_named_under_both():
    base = apply(leaders(), [{"op": "set_risk_mode", "mode": "rules"},
                             {"op": "add_rule", "slot": "risk", "after": None, "rule": {**RULE, "id": "r1"}}]).document
    result = apply(base, [label("alpha", "a1", "First"),
                          {"op": "set_risk_mode", "mode": "none", "discard_rules": True}])
    assert result.changed_by == {"alpha.rule.a1": (0,), "risk.mode": (1,), "risk.rule.r1": (1,), "risk.order": ()}


def test_rule_order_names_only_operations_that_reorder_rules_already_there():
    result = apply(leaders(), [
        {"op": "add_rule", "slot": "portfolio", "after": None, "rule": {**RULE, "id": "p0"}},  # 0: no reorder
        {"op": "move_rule", "slot": "portfolio", "rule": "p2", "after": "p0"},                 # 1: p2 before p1
    ])
    assert result.document["portfolio"]["rules"][0]["id"] == "p0"
    assert [r["id"] for r in result.document["portfolio"]["rules"]] == ["p0", "p2", "p1"]
    assert result.changed_by == {"portfolio.rule.p0": (0,), "portfolio.order": (1,)}
    added_only = apply(leaders(), [{"op": "add_rule", "slot": "portfolio", "after": None, "rule": {**RULE, "id": "p0"}}])
    assert added_only.changed_by == {"portfolio.rule.p0": (0,), "portfolio.order": ()}


def test_a_rule_removed_and_added_back_elsewhere_names_both_operations_for_the_order():
    p1 = leaders()["portfolio"]["rules"][0]
    result = apply(leaders(), [{"op": "remove_rule", "slot": "portfolio", "rule": "p1"},
                               {"op": "add_rule", "slot": "portfolio", "after": "p2", "rule": p1}])
    assert result.touched == {"portfolio.order"}
    assert result.changed_by == {"portfolio.order": (0, 1)}
    assert [(c["item"], c["change"]) for c in edits.describe_changes(leaders(), result.document)] == [
        ("portfolio.order", "moved")]


# ----- a param, def or rule that is itself named "order" (#1480 review) ------------------------

ORDER_NUMBER = {"type": "number", "value": 5}
ORDER_RULE = {"id": "order", "when": {"type": "lit", "value": True},
              "then": [{"type": "insight", "direction": "up", "sessions": 1}]}
NAMED_ORDER = [
    ("params.order",
     {"op": "set_param", "name": "order", "value": ORDER_NUMBER},
     {"op": "set_param", "name": "order", "value": {"type": "number", "value": 6}},
     {"op": "set_param", "name": "order", "value": None}),
    ("defs.order",
     {"op": "set_def", "name": "order", "value": {"type": "lit", "value": 1}},
     {"op": "set_def", "name": "order", "value": {"type": "lit", "value": 2}},
     {"op": "set_def", "name": "order", "value": None}),
    ("alpha.rule.order",
     {"op": "add_rule", "slot": "alpha", "rule": ORDER_RULE, "after": None},
     label("alpha", "order", "renamed"),
     {"op": "remove_rule", "slot": "alpha", "rule": "order"}),
]


@pytest.mark.parametrize(("key", "add", "change", "remove"), NAMED_ORDER, ids=[row[0] for row in NAMED_ORDER])
def test_an_item_named_order_is_listed_under_the_operation_that_changed_it(key, add, change, remove):
    document = leaders()
    for operation, kind in ((add, "added"), (change, "changed"), (remove, "removed")):
        result = apply(document, [label("portfolio", "p1", f"first {kind}"), operation])
        listed = {c["item"]: c["change"] for c in edits.describe_changes(document, result.document)}
        assert listed[key] == kind
        assert result.changed_by[key] == (1,)
        assert result.changed_by["portfolio.rule.p1"] == (0,)
        document = result.document
    assert key not in edits.items(document)


def test_a_param_named_order_whose_keys_are_reordered_is_changed_not_moved():
    document = apply(leaders(), [{"op": "set_param", "name": "order", "value": {"type": "number", "value": 5,
                                                                                 "min": 1, "max": 9}}]).document
    swapped = {"op": "set_param", "name": "order", "value": {"max": 9, "min": 1, "value": 6, "type": "number"}}
    result = apply(document, [swapped])
    assert result.changed_by == {"params.order": (0,)}
    assert [(c["item"], c["change"]) for c in edits.describe_changes(document, result.document)] == [
        ("params.order", "changed")]
    # The same value with its keys in another order is no change at all.
    same = apply(document, [{"op": "set_param", "name": "order", "value": {"max": 9, "min": 1, "value": 5,
                                                                           "type": "number"}}])
    assert same.changed_by == {} and edits.describe_changes(document, same.document) == []


def test_a_stored_param_named_order_that_is_a_bare_number_can_be_set():
    document = leaders()
    document["params"]["order"] = 5
    assert check_outline(document) == []
    result = apply(document, [{"op": "set_param", "name": "order", "value": ORDER_NUMBER}])
    assert result.document["params"]["order"] == ORDER_NUMBER
    assert result.changed_by == {"params.order": (0,)}
    assert [(c["item"], c["change"], c["before"], c["after"])
            for c in edits.describe_changes(document, result.document)] == [("params.order", "changed", 5, ORDER_NUMBER)]


def test_merge_keeps_a_param_a_def_and_a_rule_named_order():
    base = leaders()
    mine = apply(base, [NAMED_ORDER[0][1], NAMED_ORDER[1][1], NAMED_ORDER[2][1]]).document
    theirs = apply(base, [label("portfolio", "p1", "theirs")]).document
    merged = edits.merge_documents(base, mine, theirs)
    assert merged.conflicts == ()
    assert merged.document["params"]["order"] == ORDER_NUMBER
    assert merged.document["defs"]["order"] == {"type": "lit", "value": 1}
    assert [rule["id"] for rule in merged.document["alpha"]["rules"]] == ["order", "a1"]
    assert merged.document["portfolio"]["rules"][0]["label"] == "theirs"


# ----- titles and the described lines built from served titles (#1480, decision 3) ---------------


def test_a_rules_title_is_its_label_or_its_id_when_the_label_is_blank():
    got = changes([label("alpha", "a1", "Named"), label("portfolio", "p1", "   "), label("portfolio", "p2", "")])
    assert [(c["item"], c["title"]) for c in got] == [
        ("alpha.rule.a1", "Named"), ("portfolio.rule.p1", "p1"), ("portfolio.rule.p2", "p2")]


def test_a_removed_regime_and_a_changed_one_keep_the_title():
    base = apply(leaders(), [{"op": "set_regime", "value": {"benchmark": "SPY"}}]).document
    assert [(c["change"], c["title"], c["described"]) for c in changes(
        [{"op": "set_regime", "value": None}], base)] == [("removed", "Market regime", [])]
    assert [(c["change"], c["title"], c["described"]) for c in changes(
        [{"op": "set_regime", "value": {"benchmark": "QQQ"}}], base)] == [("changed", "Market regime", [])]


def schedule_line(before, after):
    """The schedule's entry between two stored schedules, as (item, change, title, described)."""
    one, two = leaders(), leaders()
    one["schedule"], two["schedule"] = before, after
    return [(c["item"], c["change"], c["title"], c["described"]) for c in edits.describe_changes(one, two)]


SCHEDULE_STATES = [
    # minutes absent: the time's served title alone
    ({"decide": "at_close"}, {"decide": "before_open"}, "Trade at the close", "Trade at the open"),
    # minutes null reads as minutes absent
    ({"decide": "at_close"}, {"decide": "before_open", "minutes": None}, "Trade at the close", "Trade at the open"),
    # minutes present: the title, then the minutes' served title and the number
    ({"decide": "at_close"}, {"decide": "before_open", "minutes": 30},
     "Trade at the close", "Trade at the open; Minutes before the open: 30"),
    # a change to the minutes alone
    ({"decide": "before_open", "minutes": 30}, {"decide": "before_open", "minutes": 45},
     "Trade at the open; Minutes before the open: 30", "Trade at the open; Minutes before the open: 45"),
    # what is stored, not what runs: minutes kept with a trade at the close
    ({"decide": "before_open", "minutes": 30}, {"decide": "at_close", "minutes": 30},
     "Trade at the open; Minutes before the open: 30", "Trade at the close; Minutes before the open: 30"),
    # minutes that are not a whole number: that side is null, and the line is kept
    ({"decide": "before_open", "minutes": 30}, {"decide": "before_open", "minutes": "30"},
     "Trade at the open; Minutes before the open: 30", None),
    ({"decide": "before_open", "minutes": 30}, {"decide": "before_open", "minutes": True},
     "Trade at the open; Minutes before the open: 30", None),
    ({"decide": "before_open", "minutes": 30}, {"decide": "before_open", "minutes": 30.5},
     "Trade at the open; Minutes before the open: 30", None),
    # a time the Spec doesn't know, or none: null on that side
    ({"decide": "at_noon"}, {"decide": "at_close"}, None, "Trade at the close"),
    ({}, {"decide": "at_close"}, None, "Trade at the close"),
]


@pytest.mark.parametrize(("before", "after", "was", "now"), SCHEDULE_STATES)
def test_the_schedule_is_described_by_its_served_titles(before, after, was, now):
    assert schedule_line(before, after) == [
        ("schedule", "changed", "When it trades", [{"path": "schedule", "before": was, "after": now}])]


@pytest.mark.parametrize(("before", "after"), [
    ({"decide": "at_noon"}, {"decide": "at_dusk"}),                                          # both null
    ({"decide": "before_open", "minutes": 30.5}, {"decide": "before_open", "minutes": "x"}),  # both null
    ({"decide": "at_close"}, {"decide": "at_close", "minutes": None}),                       # both read the same
])
def test_a_schedule_line_that_reads_the_same_on_both_sides_is_left_out(before, after):
    assert schedule_line(before, after) == [("schedule", "changed", "When it trades", [])]


def test_the_risk_mode_is_described_by_the_modes_served_title_both_ways():
    base = apply(leaders(), [{"op": "set_risk_mode", "mode": "rules"}]).document
    got = changes([{"op": "set_risk_mode", "mode": "none"}], base)
    assert [(c["item"], c["title"], c["described"]) for c in got] == [
        ("risk.mode", "Risk mode", [{"path": "risk.mode", "before": "Risk rules", "after": "No Risk rules"}])]


def order_line(rules_before, rules_after):
    """The rule order's title and lines for Portfolio rules given as ``(ID, label)`` in order on each side."""
    def doc(rules):
        document = leaders()
        document["portfolio"]["rules"] = [
            {"id": rule_id, "when": RULE["when"], "then": RULE["then"], **({} if text is None else {"label": text})}
            for rule_id, text in rules]
        return document
    got = edits.describe_changes(doc(rules_before), doc(rules_after))
    return [(c["title"], c["described"]) for c in got if c["item"] == "portfolio.order"]


def test_a_rule_order_is_described_by_its_rules_names_joined_by_then():
    assert order_line([("x1", "Sell, all"), ("x2", "Buy"), ("x3", None), ("x4", "  ")],
                      [("x4", "  "), ("x3", None), ("x2", "Buy"), ("x1", "Sell, all")]) == [
        ("Rule order", [{"path": "portfolio.order", "before": "Sell, all, then Buy, then x3, then x4",
                         "after": "x4, then x3, then Buy, then Sell, all"}])]


def test_rules_that_would_get_the_same_name_are_written_with_their_ids():
    # Two equal labels on both sides: without the IDs both sides would read the same.
    assert order_line([("exit-20", "Exit"), ("exit-50", "Exit"), ("b", "Buy")],
                      [("exit-50", "Exit"), ("exit-20", "Exit"), ("b", "Buy")]) == [
        ("Rule order", [{"path": "portfolio.order", "before": "Exit (exit-20), then Exit (exit-50), then Buy",
                         "after": "Exit (exit-50), then Exit (exit-20), then Buy"}])]
    # Decided for each side by itself: the labels are equal only after the change.
    assert order_line([("x1", "Exit"), ("x2", "Trim")], [("x2", "Exit"), ("x1", "Exit")]) == [
        ("Rule order", [{"path": "portfolio.order", "before": "Exit, then Trim",
                         "after": "Exit (x2), then Exit (x1)"}])]
    # A rule with no label whose ID is another rule's label is written as its ID alone.
    assert order_line([("exit", None), ("x2", "exit")], [("x2", "exit"), ("exit", None)]) == [
        ("Rule order", [{"path": "portfolio.order", "before": "exit, then exit (x2)",
                         "after": "exit (x2), then exit"}])]


def test_rules_that_swap_both_labels_and_places_leave_the_order_line_out():
    assert order_line([("x1", "Exit"), ("x2", "Trim")], [("x2", "Exit"), ("x1", "Trim")]) == [("Rule order", [])]


def test_an_added_rule_has_a_second_line_only_when_the_slot_then_holds_other_rules():
    first = {**RULE, "id": "p0", "label": P2_LABEL}  # the same label as p2, so both are written with their IDs
    got = changes([{"op": "add_rule", "slot": "portfolio", "after": "p1", "rule": first}])
    assert [(c["item"], c["title"], c["described"][1:]) for c in got] == [
        ("portfolio.rule.p0", P2_LABEL, [{"path": "portfolio.order", "before": None,
                                          "after": f"{P1_LABEL}, then {P2_LABEL} (p0), then {P2_LABEL} (p2)"}])]
    # The slot's only rule: one line, the rule's own description.
    empty = apply(leaders(), [{"op": "remove_rule", "slot": "alpha", "rule": "a1"}]).document
    alone = changes([{"op": "add_rule", "slot": "alpha", "after": None, "rule": RULE}], empty)
    assert [(c["item"], c["described"]) for c in alone] == [
        ("alpha.rule.a2", [{"path": "alpha.rule.a2", "before": None,
                            "after": "when true: emit an up insight for 1 sessions"}])]
    # A removed or a changed rule has no second line.
    other = changes([{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}, label("alpha", "a1", "x")])
    assert [(c["item"], [line["path"] for line in c["described"]]) for c in other] == [
        ("alpha.rule.a1", ["alpha.rule.a1"]), ("portfolio.rule.p1", ["portfolio.rule.p1"])]


# ----- which operations an entry names when rules are added, removed and moved (#1480 ruling) ----


def add(rule, after=None, slot="portfolio"):
    return {"op": "add_rule", "slot": slot, "after": after,
            "rule": rule if isinstance(rule, dict) else {**RULE, "id": rule}}


def remove(rule, slot="portfolio"):
    return {"op": "remove_rule", "slot": slot, "rule": rule}


def move(rule, after=None, slot="portfolio"):
    return {"op": "move_rule", "slot": slot, "rule": rule, "after": after}


def named(operations, base=None):
    """``{item: (change, operations named)}`` for each entry of the change list."""
    base = base or leaders()
    result = apply(base, operations)
    return {c["item"]: (c["change"], result.changed_by[c["item"]])
            for c in edits.describe_changes(base, result.document)}


def one_rule():
    """Leaders with Portfolio holding p1 alone."""
    return apply(leaders(), [remove("p2")]).document


def test_case_a_the_rule_order_names_the_moves_and_the_remove_and_add_that_cause_it():
    p1 = leaders()["portfolio"]["rules"][0]
    operations = [move("p2"), move("p2", "p1"), remove("p1"), add(p1, "p2")]
    assert ids(apply(leaders(), operations).document, "portfolio") == ["p2", "p1"]
    assert named(operations) == {"portfolio.order": ("moved", (0, 1, 2, 3))}


def test_case_b_a_move_of_a_rule_added_in_the_same_list_is_named_on_that_rule():
    operations = [add("p0", "p2"), move("p0")]
    assert ids(apply(leaders(), operations).document, "portfolio") == ["p0", "p1", "p2"]
    assert named(operations) == {"portfolio.rule.p0": ("added", (0, 1))}


def test_a_set_rule_on_a_rule_added_in_the_same_list_is_named_on_that_rule():
    assert named([add("p0"), label("portfolio", "p0", "New")]) == {"portfolio.rule.p0": ("added", (0, 1))}


def test_a_move_no_entry_would_name_is_named_on_every_rule_added_to_the_slot():
    # Only p1 is on both sides, so there is no order entry, and p1 itself is unchanged.
    assert named([add("p0"), move("p1", "p0")], one_rule()) == {"portfolio.rule.p0": ("added", (0, 1))}
    assert named([add("p0"), add("p9"), move("p1", "p9")], one_rule()) == {
        "portfolio.rule.p0": ("added", (0, 2)), "portfolio.rule.p9": ("added", (1, 2))}
    # A rule added to another slot is not named: the move is of a Portfolio rule.
    assert named([add("a9", slot="alpha"), add("p0"), move("p1", "p0")], one_rule()) == {
        "alpha.rule.a9": ("added", (0,)), "portfolio.rule.p0": ("added", (1, 2))}


def test_a_rule_removed_and_added_back_changed_and_elsewhere_is_named_on_the_rule_and_the_order():
    p1 = {**leaders()["portfolio"]["rules"][0], "label": "Changed"}
    assert named([remove("p1"), add(p1, "p2")]) == {
        "portfolio.rule.p1": ("changed", (0, 1)), "portfolio.order": ("moved", (0, 1))}


def test_an_added_rule_and_a_separate_move_of_two_old_rules_share_no_operation():
    assert named([add("p0"), move("p2", "p0")]) == {
        "portfolio.rule.p0": ("added", (0,)), "portfolio.order": ("moved", (1,))}


def test_moves_that_cancel_each_other_list_nothing():
    result = apply(leaders(), [move("p2"), move("p2", "p1")])
    assert edits.describe_changes(leaders(), result.document) == []
    assert {key: by for key, by in result.changed_by.items() if by} == {}


def test_an_operation_is_named_by_no_entry_only_when_nothing_it_touched_is_listed():
    # Removed and added back as it was, in the same place: nothing is listed for it.
    p1 = leaders()["portfolio"]["rules"][0]
    assert named([remove("p1"), add(p1), label("alpha", "a1", "x")]) == {"alpha.rule.a1": ("changed", (2,))}
    # A move that leaves the rule where it is, with no rule added to the slot.
    assert named([move("p1"), label("alpha", "a1", "x")]) == {"alpha.rule.a1": ("changed", (1,))}


def _generated_operations(seed):
    """A base document and a list of Portfolio rule operations that all apply to it in turn."""
    import random

    rng = random.Random(seed)
    base = leaders() if seed % 3 else one_rule()
    doc, operations, spare = base, [], [f"n{i}" for i in range(4)]
    removed: dict[str, dict] = {}
    for _ in range(rng.randint(1, 7)):
        here = ids(doc, "portfolio")
        after = rng.choice([None, *here])
        kind = rng.choice(["add", "add_back", "remove", "move", "move", "label"])
        if kind == "add" and spare:
            operation = add(spare.pop(), after)
        elif kind == "add_back" and removed:
            rule_id = rng.choice(sorted(removed))
            operation = add({**removed.pop(rule_id), **({"label": "back"} if rng.random() < 0.5 else {})}, after)
        elif kind == "remove" and here:
            operation = remove(rng.choice(here))
            removed[operation["rule"]] = next(r for r in doc["portfolio"]["rules"] if r["id"] == operation["rule"])
        elif kind == "move" and here:
            rule_id = rng.choice(here)
            operation = move(rule_id, rng.choice([None, *[r for r in here if r != rule_id]]))
        elif kind == "label" and here:
            operation = label("portfolio", rng.choice(here), rng.choice(["one", "two"]))
        else:
            continue
        doc = apply(doc, [operation]).document
        operations.append(operation)
    return base, operations


@pytest.mark.parametrize("seed", range(300))
def test_the_naming_rule_holds_over_generated_operation_lists(seed):
    base, operations = _generated_operations(seed)
    result = apply(base, operations)
    entries = {c["item"]: c for c in edits.describe_changes(base, result.document)}
    names = {item: set(result.changed_by[item]) for item in entries}
    assert all(names.values()), ("every entry names at least one operation", operations)
    assert all(index in range(len(operations)) for by in names.values() for index in by)

    before, after = ids(base, "portfolio"), ids(result.document, "portfolio")
    added = {f"portfolio.rule.{rule}" for rule in after if rule not in before}
    for index, operation in enumerate(operations):
        if operation["op"] == "set_rule":
            continue  # it changes a rule's value only; the tests above pin where it is named
        rule = operation["rule"]["id"] if operation["op"] == "add_rule" else operation["rule"]
        expected = {f"portfolio.rule.{rule}"} & set(entries)                     # 1: the rule's own entry
        if "portfolio.order" in entries and rule in before and rule in after:
            expected.add("portfolio.order")                                      # 2: the slot's rule order
        if not expected:
            expected = added                                                     # 3: every rule added to the slot
        assert {item for item, by in names.items() if index in by} == expected, (index, operations)
