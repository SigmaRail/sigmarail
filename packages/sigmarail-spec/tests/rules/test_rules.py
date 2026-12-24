"""Unit tests for the v3 rule engine (ADR 0003, 0005, 0006; design sections 4.5 and 4.6)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sigmarail_spec.lang import EvaluationError, FieldCatalog, FieldSpec
from sigmarail_spec.rules import (
    SLOT_ACTIONS,
    SLOT_NAMESPACES,
    SLOTS,
    Cooldown,
    Exclude,
    Exit,
    ExitFraction,
    Include,
    Insight,
    OnceState,
    Order,
    RuleSet,
    SetStop,
    TargetQuantity,
    TargetWeight,
    parse_action,
    parse_rule,
    validate_rules,
)
from sigmarail_spec.rules.actions import RuleContext

PY = frozenset({"python"})
CATALOG = FieldCatalog([
    FieldSpec("row", "closeunadj", "number", "raw"),
    FieldSpec("row", "close", "number", "split_adjusted"),
    FieldSpec("row", "rs", "number"),
    FieldSpec("row", "sector", "string"),
    FieldSpec("param", "target", "number"),
    FieldSpec("param", "stop_pct", "number"),
    FieldSpec("def", "trend_ok", "bool", backends=PY),
    FieldSpec("pos", "is_open", "bool", backends=PY),
    FieldSpec("pos", "r", "number", backends=PY),
    FieldSpec("pos", "entry_price", "number", "raw", backends=PY),
    FieldSpec("order", "is_pending", "bool", backends=PY),
    FieldSpec("acct", "equity", "number", backends=PY),
    FieldSpec("cand", "score", "number", backends=PY),
])


def ref(ns: str, field: str) -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def gt(left: dict, right: dict) -> dict:
    return {"type": "gt", "left": left, "right": right}


def rule(id: str, when: dict, *then: dict, **extra) -> dict:
    return {"id": id, "label": id, "when": when, "then": list(then), **extra}


def ruleset(slot: str, *rules: dict) -> RuleSet:
    return RuleSet(slot=slot, rules=[parse_rule(r) for r in rules])


TRUE = lit(True)


# --- every action's effects -------------------------------------------------------------

@pytest.mark.parametrize(
    "action, values, expected",
    [
        ({"type": "include"}, {}, [Include("AAA")]),
        ({"type": "exclude"}, {}, [Exclude("AAA")]),
        (
            {"type": "insight", "direction": "up", "period_days": lit(5)},
            {},
            [Insight("AAA", "up", 5.0)],
        ),
        (
            {"type": "insight", "direction": "down", "period_days": lit(1),
             "confidence": ref("row", "rs"), "weight": lit(0.5)},
            {("row", "rs"): 0.8},
            [Insight("AAA", "down", 1.0, 0.8, 0.5)],
        ),
        ({"type": "target_weight", "weight": ref("param", "target")}, {("param", "target"): 0.95},
         [TargetWeight("AAA", 0.95)]),
        ({"type": "target_quantity", "quantity": lit(100)}, {}, [TargetQuantity("AAA", 100.0)]),
        ({"type": "exit"}, {}, [Exit("AAA")]),
        ({"type": "exit_fraction", "fraction": lit(0.5)}, {}, [ExitFraction("AAA", 0.5)]),
        (
            {"type": "set_stop", "price": {"type": "mul", "left": ref("pos", "entry_price"), "right": lit(0.92)}},
            {("pos", "entry_price"): 100.0},
            [SetStop("AAA", 92.0)],
        ),
        ({"type": "cooldown", "sessions": lit(10)}, {}, [Cooldown("AAA", 10.0)]),
        ({"type": "order", "order_type": "market", "session": "open"}, {}, [Order("AAA", "market", "open")]),
        (
            {"type": "order", "order_type": "limit", "session": "close", "limit": ref("row", "closeunadj")},
            {("row", "closeunadj"): 50.5},
            [Order("AAA", "limit", "close", 50.5, "day")],
        ),
    ],
)
def test_action_effects_from_inputs(action, values, expected):
    assert parse_action(action).effects(RuleContext(values, "AAA")) == expected


@pytest.mark.parametrize(
    "action",
    [
        {"type": "target_weight", "weight": lit(1)},
        {"type": "insight", "direction": "flat", "period_days": lit(2), "confidence": lit(0.1)},
        {"type": "order", "order_type": "limit", "session": "open", "limit": lit(10)},
        {"type": "exit"},
    ],
)
def test_actions_describe_and_round_trip(action):
    parsed = parse_action(action)
    assert parsed.describe()
    assert parse_action(parsed.model_dump(mode="json")) == parsed


def test_action_shape_is_validated():
    with pytest.raises(ValidationError):
        parse_action({"type": "order", "order_type": "limit", "session": "open"})
    with pytest.raises(ValidationError):
        parse_action({"type": "order", "order_type": "market", "session": "open", "limit": lit(1)})
    with pytest.raises(ValidationError):
        parse_action({"type": "target_weight", "weight": 0.5})  # numbers are expressions
    with pytest.raises(ValidationError):
        parse_action({"type": "exit", "extra": 1})
    with pytest.raises(ValidationError):
        parse_rule(rule("r1", TRUE))  # empty then


def test_actions_are_pure_and_frozen():
    action = parse_action({"type": "target_weight", "weight": ref("param", "target")})
    values = {("param", "target"): 0.5}
    assert action.effects(RuleContext(values, "AAA")) == action.effects(RuleContext(values, "AAA"))
    assert values == {("param", "target"): 0.5}
    with pytest.raises(ValidationError):
        action.weight = lit(1)


# --- ordering -----------------------------------------------------------------------------

def test_priority_descending_then_authored_order():
    rs = ruleset(
        "risk",
        rule("a", TRUE, {"type": "set_stop", "price": lit(1)}),
        rule("b", TRUE, {"type": "set_stop", "price": lit(2)}, priority=5),
        rule("c", TRUE, {"type": "set_stop", "price": lit(3)}),
        rule("d", TRUE, {"type": "set_stop", "price": lit(4)}, priority=5),
    )
    trace = rs.evaluate("AAA", {})
    assert [r.rule_id for r in trace.rules] == ["b", "d", "a", "c"]
    assert [e.price for e in trace.effects] == [2, 4, 1, 3]


def test_duplicate_rule_ids_rejected():
    with pytest.raises(ValidationError):
        ruleset("universe", rule("a", TRUE, {"type": "include"}), rule("a", TRUE, {"type": "exclude"}))


# --- terminal actions ---------------------------------------------------------------------

def test_full_exit_stops_later_rules_for_the_symbol():
    rs = ruleset(
        "portfolio",
        rule("stop_out", gt(lit(1), ref("pos", "r")), {"type": "exit"}, priority=10),
        rule("hold", TRUE, {"type": "target_weight", "weight": lit(0.5)}),
    )
    trace = rs.evaluate("AAA", {("pos", "r"): -1.5})
    assert trace.effects == (Exit("AAA"),)
    assert trace.stopped_by == "stop_out"
    assert trace.result("hold").status == "skipped"
    assert "stop_out" in trace.result("hold").skipped_reason
    # Not matched: later rules run.
    trace = rs.evaluate("AAA", {("pos", "r"): 2.0})
    assert trace.effects == (TargetWeight("AAA", 0.5),)
    assert trace.stopped_by == "hold"


@pytest.mark.parametrize("action, effect", [
    ({"type": "target_weight", "weight": lit(0.1)}, TargetWeight("AAA", 0.1)),
    ({"type": "target_weight", "weight": lit(0)}, TargetWeight("AAA", 0.0)),
    ({"type": "target_quantity", "quantity": lit(10)}, TargetQuantity("AAA", 10.0)),
])
def test_the_first_portfolio_target_stops_later_rules(action, effect):
    # ADR 0094 rule 1: every Portfolio target is terminal, a weight of 0 included.
    rs = ruleset("portfolio", rule("first", TRUE, action, priority=1), rule("second", TRUE, {"type": "exit"}))
    trace = rs.evaluate("AAA", {})
    assert trace.effects == (effect,)
    assert trace.stopped_by == "first"
    assert trace.result("second").status == "skipped"


def test_a_portfolio_target_with_unknown_inputs_leaves_the_target_to_the_next_rule():
    rs = ruleset(
        "portfolio",
        rule("unsized", TRUE, {"type": "target_weight", "weight": ref("param", "target")}, priority=2),
        rule("sized", TRUE, {"type": "target_quantity", "quantity": lit(10)}, priority=1),
        rule("last", TRUE, {"type": "exit"}),
    )
    trace = rs.evaluate("AAA", {("param", "target"): None})
    assert trace.effects == (TargetQuantity("AAA", 10.0),)
    assert trace.result("unsized").actions[0].unknown_inputs == ("weight",)
    assert trace.stopped_by == "sized"


def test_a_second_target_in_the_same_portfolio_rule_is_dropped_and_recorded():
    rs = ruleset("portfolio", rule(
        "p", TRUE, {"type": "target_quantity", "quantity": lit(10)}, {"type": "target_weight", "weight": lit(0.5)},
    ))
    trace = rs.evaluate("AAA", {})
    assert trace.effects == (TargetQuantity("AAA", 10.0),)
    first, second = trace.result("p").actions
    assert first.dropped_reason is None
    assert (second.type, second.effects, second.dropped_reason) == (
        "target_weight", (), "an earlier action in this rule already set the target")


def test_exit_fraction_of_one_is_terminal_and_partial_is_not():
    later = rule("later", TRUE, {"type": "cooldown", "sessions": lit(3)})
    full = ruleset("risk", rule("x", TRUE, {"type": "exit_fraction", "fraction": lit(1)}), later)
    part = ruleset("risk", rule("x", TRUE, {"type": "exit_fraction", "fraction": lit(0.5)}), later)
    assert full.evaluate("AAA", {}).effects == (ExitFraction("AAA", 1.0),)
    assert part.evaluate("AAA", {}).effects == (ExitFraction("AAA", 0.5), Cooldown("AAA", 3.0))


def test_actions_after_a_terminal_action_in_the_same_rule_still_run():
    rs = ruleset("risk", rule(
        "x", TRUE, {"type": "exit_fraction", "fraction": lit(1)}, {"type": "cooldown", "sessions": lit(5)},
    ))
    assert rs.evaluate("AAA", {}).effects == (ExitFraction("AAA", 1.0), Cooldown("AAA", 5.0))


# --- once -----------------------------------------------------------------------------------

def _trim(scope: str) -> RuleSet:
    return ruleset("risk", rule(
        "trim", gt(ref("pos", "r"), lit(2)), {"type": "exit_fraction", "fraction": lit(0.5)}, once=scope,
    ))


@pytest.mark.parametrize("scope", ["symbol", "position"])
def test_once_per_symbol_or_position(scope):
    rs = _trim(scope)
    values = {("pos", "r"): 3.0}
    first = rs.evaluate("AAA", values)
    assert first.effects == (ExitFraction("AAA", 0.5),)
    second = rs.evaluate("AAA", values, first.once_state)
    assert second.effects == ()
    assert second.result("trim").status == "skipped"
    assert second.result("trim").skipped_reason == f"once per {scope}: already fired"
    # Other symbols are unaffected.
    assert rs.evaluate("BBB", values, second.once_state).effects == (ExitFraction("BBB", 0.5),)


def test_once_position_resets_on_full_close_and_symbol_does_not():
    values = {("pos", "r"): 3.0}
    pos_state = _trim("position").evaluate("AAA", values).once_state.clear_position("AAA")
    assert _trim("position").evaluate("AAA", values, pos_state).effects == (ExitFraction("AAA", 0.5),)
    sym_state = _trim("symbol").evaluate("AAA", values).once_state.clear_position("AAA")
    assert _trim("symbol").evaluate("AAA", values, sym_state).effects == ()


def test_once_per_strategy_spans_symbols():
    rs = _trim("strategy")
    values = {("pos", "r"): 3.0}
    state = rs.evaluate("AAA", values).once_state
    assert rs.evaluate("BBB", values, state).effects == ()


def test_once_state_is_supplied_not_stored():
    rs = _trim("symbol")
    values = {("pos", "r"): 3.0}
    rs.evaluate("AAA", values)
    assert rs.evaluate("AAA", values).effects == (ExitFraction("AAA", 0.5),)
    empty = OnceState()
    rs.evaluate("AAA", values, empty)
    assert empty.fired == frozenset()


def test_once_rule_that_does_not_match_does_not_fire():
    rs = _trim("symbol")
    state = rs.evaluate("AAA", {("pos", "r"): 1.0}).once_state
    assert state.fired == frozenset()


# --- unknown handling -----------------------------------------------------------------------

def test_unknown_condition_does_not_match_and_records_unknown_fields():
    rs = ruleset("portfolio", rule(
        "p", {"type": "all", "items": [gt(ref("cand", "score"), lit(1)), gt(ref("acct", "equity"), lit(0))]},
        {"type": "target_weight", "weight": lit(0.1)},
    ))
    trace = rs.evaluate("AAA", {("cand", "score"): None, ("acct", "equity"): 1000.0})
    result = trace.result("p")
    assert result.status == "unknown"
    assert trace.effects == ()
    assert [(u.path, u.field) for u in result.unknown] == [("$.items[0].left", "cand.score")]
    assert trace.no_match


def test_not_unknown_is_not_a_match():
    rs = ruleset("universe", rule("u", {"type": "not", "item": gt(ref("row", "rs"), lit(80))}, {"type": "include"}))
    assert rs.evaluate("AAA", {("row", "rs"): None}).result("u").status == "unknown"
    assert rs.evaluate("AAA", {("row", "rs"): 90}).result("u").status == "false"
    assert rs.evaluate("AAA", {("row", "rs"): 70}).effects == (Include("AAA"),)


def test_division_by_zero_is_reported_as_the_unknown_part():
    when = gt({"type": "div", "left": ref("row", "rs"), "right": lit(0)}, lit(1))
    trace = ruleset("universe", rule("u", when, {"type": "include"})).evaluate("AAA", {("row", "rs"): 5})
    (part,) = trace.result("u").unknown
    assert part.path == "$.left" and part.field is None


def test_unknown_numeric_input_produces_no_effect_and_says_why():
    rs = ruleset("portfolio", rule(
        "p", TRUE,
        {"type": "target_weight", "weight": ref("param", "target")},
        {"type": "target_quantity", "quantity": lit(10)},
    ))
    trace = rs.evaluate("AAA", {("param", "target"): None})
    result = trace.result("p")
    assert result.status == "matched"
    assert result.actions[0].effects == () and result.actions[0].unknown_inputs == ("weight",)
    assert trace.effects == (TargetQuantity("AAA", 10.0),)


def test_unknown_optional_insight_input_drops_the_insight():
    action = parse_action({"type": "insight", "direction": "up", "period_days": lit(1), "confidence": ref("row", "rs")})
    ctx = RuleContext({("row", "rs"): None}, "AAA")
    assert action.effects(ctx) == []
    assert action.unknown_inputs(ctx) == ("confidence",)


def test_unknown_terminal_input_does_not_stop_later_rules():
    rs = ruleset(
        "risk",
        rule("x", TRUE, {"type": "exit_fraction", "fraction": ref("pos", "r")}),
        rule("y", TRUE, {"type": "cooldown", "sessions": lit(2)}),
    )
    trace = rs.evaluate("AAA", {("pos", "r"): None})
    assert trace.stopped_by is None
    assert trace.effects == (Cooldown("AAA", 2.0),)


def test_unknown_once_rule_with_no_effect_does_not_fire():
    rs = ruleset("risk", rule("x", TRUE, {"type": "exit_fraction", "fraction": ref("pos", "r")}, once="position"))
    assert rs.evaluate("AAA", {("pos", "r"): None}).once_state.fired == frozenset()


def test_missing_input_is_an_error_not_unknown():
    rs = ruleset("universe", rule("u", gt(ref("row", "rs"), lit(1)), {"type": "include"}))
    with pytest.raises(EvaluationError):
        rs.evaluate("AAA", {})


# --- slot validation ------------------------------------------------------------------------

def _codes(rules: list[dict], slot: str) -> list[tuple[str, str]]:
    return [(d.code, d.path) for d in validate_rules([parse_rule(r) for r in rules], slot, CATALOG)]


def test_slot_table_is_exported_data():
    assert SLOTS == ("universe", "alpha", "portfolio", "risk", "execution")
    assert SLOT_ACTIONS["universe"] == {"include", "exclude"}
    assert SLOT_ACTIONS["execution"] == {"order"}
    assert SLOT_NAMESPACES["universe"] == {"row", "def", "param", "mkt", "regime"}
    assert SLOT_NAMESPACES["risk"] == {"pos", "sym", "acct", "order", "row", "grp", "param", "def", "mkt", "regime"}
    assert "pause_entries" in SLOT_ACTIONS["risk"]
    # Cooldowns (ADR 0012 ``sym``) are set by Risk and read by Portfolio to block re-entry.
    assert "sym" in SLOT_NAMESPACES["portfolio"]
    for slot in SLOTS:
        # ADR 0033: every slot reads the market row and the declared regime.
        assert {"param", "def", "mkt", "regime"} <= SLOT_NAMESPACES[slot]


@pytest.mark.parametrize(
    "slot, action",
    [
        ("universe", {"type": "target_weight", "weight": lit(1)}),
        ("alpha", {"type": "include"}),
        ("portfolio", {"type": "exit_fraction", "fraction": lit(1)}),
        ("risk", {"type": "exit"}),
        ("execution", {"type": "insight", "direction": "up", "period_days": lit(1)}),
    ],
)
def test_action_not_allowed_in_slot(slot, action):
    assert ("action_not_allowed", "rules[0].then[0].type") in _codes([rule("r", TRUE, action)], slot)


def test_every_action_is_allowed_in_exactly_one_slot():
    owners = {}
    for slot in SLOTS:
        for action in SLOT_ACTIONS[slot]:
            assert action not in owners
            owners[action] = slot
    assert set(owners) == {
        "include", "exclude", "insight", "target_weight", "target_quantity", "exit",
        "exit_fraction", "set_stop", "cooldown", "pause_entries", "order",
    }


# ADR 0011: version 1 is long only. down and flat still parse, but validation rejects them at the rule.
@pytest.mark.parametrize("direction", ["down", "flat"])
def test_short_and_flat_insights_are_rejected_at_the_rule(direction):
    rules = [
        rule("a1", TRUE, {"type": "insight", "direction": "up", "period_days": lit(1)}),
        rule("a2", TRUE, {"type": "insight", "direction": direction, "period_days": lit(1)}),
    ]
    found = validate_rules([parse_rule(r) for r in rules], "alpha", CATALOG)
    assert [(d.code, d.path, d.message, d.rule_id) for d in found] == [(
        "unsupported_direction", "rules[1].then[0].direction",
        "SigmaRail is long only: an insight's direction must be up.", "a2",
    )]


def test_an_up_insight_has_no_direction_diagnostic():
    rules = [rule("a1", TRUE, {"type": "insight", "direction": "up", "period_days": lit(1)})]
    assert _codes(rules, "alpha") == []


def test_when_must_be_bool():
    assert _codes([rule("r", ref("row", "rs"), {"type": "include"})], "universe") == [
        ("type_mismatch", "rules[0].when"),
    ]


def test_numeric_inputs_must_be_numbers():
    codes = _codes([rule("r", TRUE, {"type": "target_weight", "weight": ref("row", "sector")})], "portfolio")
    assert codes == [("type_mismatch", "rules[0].then[0].weight")]


def test_namespace_limited_to_slot_context():
    codes = _codes([rule("r", ref("pos", "is_open"), {"type": "include"})], "universe")
    assert codes == [("namespace_not_allowed", "rules[0].when")]
    codes = _codes([rule("r", TRUE, {"type": "set_stop", "price": ref("cand", "score")})], "risk")
    assert codes == [("namespace_not_allowed", "rules[0].then[0].price")]


def test_param_and_def_available_in_every_slot():
    when = {"type": "all", "items": [ref("def", "trend_ok"), gt(ref("param", "target"), lit(0))]}
    for slot in SLOTS:
        assert not [c for c in _codes([rule("r", when, {"type": "include"})], slot) if c[0] == "namespace_not_allowed"]


def test_unknown_field_is_a_validation_error():
    assert _codes([rule("r", gt(ref("row", "sma_200d"), lit(1)), {"type": "include"})], "universe") == [
        ("unknown_field", "rules[0].when.left"),
    ]


def test_price_basis_of_inputs():
    # A stop is a raw traded price; an adjusted close is rejected, a weight must be scale-free.
    assert _codes([rule("r", TRUE, {"type": "set_stop", "price": ref("row", "close")})], "risk") == [
        ("basis_mismatch", "rules[0].then[0].price"),
    ]
    assert _codes([rule("r", TRUE, {"type": "set_stop", "price": ref("row", "closeunadj")})], "risk") == []
    assert _codes([rule("r", TRUE, {"type": "target_weight", "weight": ref("row", "closeunadj")})], "portfolio") == [
        ("basis_mismatch", "rules[0].then[0].weight"),
    ]


def test_duplicate_ids_reported_by_validation():
    rules = [rule("a", TRUE, {"type": "include"}), rule("a", TRUE, {"type": "exclude"})]
    assert ("duplicate_rule_id", "rules[1].id") in _codes(rules, "universe")


# --- SPY buy-and-hold reference rule p1 -----------------------------------------------------

P1 = rule(
    "p1",
    {"type": "all", "items": [
        {"type": "not", "item": ref("pos", "is_open")},
        {"type": "not", "item": ref("order", "is_pending")},
    ]},
    {"type": "target_weight", "weight": ref("param", "target")},
)


def _p1(is_open: bool, is_pending: bool):
    values = {("pos", "is_open"): is_open, ("order", "is_pending"): is_pending, ("param", "target"): 0.95}
    return ruleset("portfolio", P1).evaluate("SPY", values)


def test_spy_p1_is_valid_in_portfolio():
    assert validate_rules([parse_rule(P1)], "portfolio", CATALOG) == []


def test_spy_p1_targets_095_when_flat():
    trace = _p1(False, False)
    assert trace.effects == (TargetWeight("SPY", 0.95),)
    assert trace.matched == ("p1",)


@pytest.mark.parametrize("is_open, is_pending", [(True, False), (False, True), (True, True)])
def test_spy_p1_no_effect_when_open_or_pending(is_open, is_pending):
    trace = _p1(is_open, is_pending)
    assert trace.effects == ()
    assert trace.result("p1").status == "false"
    assert trace.no_match  # Portfolio: no change (ADR 0006)


# --- named setups (ADR 0040) -------------------------------------------------------------

def _insight(**extra) -> dict:
    return {"type": "insight", "direction": "up", "period_days": lit(5), **extra}


def test_insight_names_its_setup_or_takes_the_rule_id():
    named = ruleset("alpha", rule("breakout_v2", TRUE, _insight(setup="breakout")))
    assert named.evaluate("AAA", {}).effects == (Insight("AAA", "up", 5.0, setup="breakout"),)
    unnamed = ruleset("alpha", rule("pullback", TRUE, _insight()))
    assert unnamed.evaluate("AAA", {}).effects == (Insight("AAA", "up", 5.0, setup="pullback"),)
    # Outside a rule set there is no rule to name it after.
    assert parse_action(_insight()).effects(RuleContext({}, "AAA")) == [Insight("AAA", "up", 5.0)]


def test_setup_name_follows_the_rule_id_pattern():
    with pytest.raises(ValidationError):
        parse_action(_insight(setup="Breakout"))
    with pytest.raises(ValidationError):
        parse_action(_insight(setup=""))
    assert "breakout" in parse_action(_insight(setup="breakout")).describe()


def test_first_matching_insight_wins_in_priority_then_authored_order():
    rs = ruleset(
        "alpha",
        rule("pullback", TRUE, _insight()),
        rule("breakout", TRUE, _insight(setup="breakout", confidence=lit(0.9)), priority=5),
        rule("late", TRUE, _insight()),
    )
    trace = rs.evaluate("AAA", {})
    assert trace.effects == (Insight("AAA", "up", 5.0, 0.9, setup="breakout"),)
    assert trace.stopped_by == "breakout"
    assert trace.result("pullback").status == "skipped"
    assert "breakout" in trace.result("pullback").skipped_reason
    # Equal priority: the earlier rule wins, where the last match used to.
    rs = ruleset("alpha", rule("a", TRUE, _insight()), rule("b", TRUE, _insight()))
    assert rs.evaluate("AAA", {}).effects == (Insight("AAA", "up", 5.0, setup="a"),)


def test_an_insight_that_is_not_produced_does_not_stop_later_rules():
    rs = ruleset(
        "alpha",
        rule("needs_rs", TRUE, _insight(confidence=ref("row", "rs"))),
        rule("fallback", TRUE, _insight()),
    )
    trace = rs.evaluate("AAA", {("row", "rs"): None})
    assert trace.effects == (Insight("AAA", "up", 5.0, setup="fallback"),)
    assert trace.stopped_by == "fallback"


# ----- ADR 0028: resting session orders ---------------------------------------------------------


def _order(order_type, session, **prices):
    return {"type": "order", "order_type": order_type, "session": session, **prices}


@pytest.mark.parametrize("action", [
    _order("market", "open"), _order("market", "close"),
    _order("limit", "open", limit=lit(10)), _order("limit", "close", limit=lit(10)), _order("limit", "day", limit=lit(10)),
    _order("stop", "day", stop=lit(10)),
    _order("stop_limit", "day", stop=lit(10), limit=lit(10.5)),
    _order("stop", "day", stop=lit(10), attach_stop=lit(9.2)),
    _order("market", "open", attach_stop=lit(9.2)),
])
def test_the_order_table_admits_each_type_at_its_sessions_with_its_prices(action):
    parsed = parse_action(action)
    assert parsed.describe()
    assert parse_action(parsed.model_dump(mode="json")) == parsed


@pytest.mark.parametrize("action, message", [
    (_order("market", "day"), "rests at the close or open"),
    (_order("stop", "open", stop=lit(10)), "rests at the day"),
    (_order("stop_limit", "close", stop=lit(10), limit=lit(11)), "rests at the day"),
    (_order("stop", "day"), "needs a stop price"),
    (_order("stop_limit", "day", stop=lit(10)), "needs a limit price"),
    (_order("stop", "day", stop=lit(10), limit=lit(11)), "has no limit price"),
    (_order("limit", "day", limit=lit(10), stop=lit(9)), "has no stop price"),
    (_order("market", "open", stop=lit(9)), "has no stop price"),
])
def test_the_order_table_refuses_other_shapes(action, message):
    with pytest.raises(ValidationError, match=message):
        parse_action(action)


def test_a_stop_order_carries_its_prices_in_the_effect():
    action = _order("stop_limit", "day", stop=ref("row", "pivot"), limit=lit(10.5), attach_stop=lit(9.2))
    effects = parse_action(action).effects(RuleContext({("row", "pivot"): 10.0}, "AAA"))
    assert effects == [Order("AAA", "stop_limit", "day", 10.5, "day", 10.0, 9.2)]
    # An unknown price yields no order, like any unknown input.
    assert parse_action(action).effects(RuleContext({("row", "pivot"): None}, "AAA")) == []


def test_stop_and_attach_stop_are_raw_prices():
    raw = _order("stop", "day", stop=ref("row", "closeunadj"), attach_stop=ref("row", "closeunadj"))
    adjusted = _order("stop", "day", stop=ref("row", "close"), attach_stop=ref("row", "close"))
    assert _codes([rule("e", TRUE, raw)], "execution") == []
    assert _codes([rule("e", TRUE, adjusted)], "execution") == [
        ("basis_mismatch", "rules[0].then[0].stop"), ("basis_mismatch", "rules[0].then[0].attach_stop")]


# ----- ADR 0050: buy-only orders need order.side = "buy" ------------------------------------------


def test_a_buy_only_order_needs_a_buy_side_condition():
    import copy
    import json
    from pathlib import Path

    from sigmarail_spec.document import load_document, parse_document, validate_document

    spy = json.loads((Path(__file__).parents[2] / "examples/v3/spy-buy-and-hold.json").read_text())
    spy["universe"]["query"]["fields"]["closeunadj"] = ref("row", "closeunadj")
    buy = {"type": "eq", "left": ref("order", "side"), "right": lit("buy")}
    stop = _order("stop", "day", stop=ref("row", "closeunadj"))

    def codes(when):
        doc = copy.deepcopy(spy)
        doc["execution"]["rules"] = [{"id": "e1", "label": "Stop", "when": when, "then": [stop]},
                                     {"id": "e2", "label": "The rest", "when": TRUE, "then": [_order("market", "open")]}]
        return [(d.code, d.rule_id) for d in validate_document(parse_document(doc))]

    assert codes(TRUE) == [("buy_only_order", "e1")]
    assert codes({"type": "any", "items": [buy, TRUE]}) == [("buy_only_order", "e1")]
    assert codes(buy) == []
    assert codes({"type": "all", "items": [TRUE, {"type": "eq", "left": lit("buy"), "right": ref("order", "side")}]}) == []
    # order.side is a string fact of the order namespace.
    assert codes({"type": "all", "items": [buy, {"type": "neq", "left": ref("order", "side"), "right": lit("x")}]}) == []


# ----- #665, #666: Validate refuses what the v3 runtime can't run --------------------------------


OPEN = {"decide": "before_open", "minutes": 30}
CLOSE = {"decide": "at_close"}


def _spy(schedule=None):
    import json
    from pathlib import Path

    doc = json.loads((Path(__file__).parents[2] / "examples/v3/spy-buy-and-hold.json").read_text())
    if schedule is not None:
        doc["schedule"] = dict(schedule)
        if schedule["decide"] == "before_open":  # the example trades at the close; at the open it buys at the open
            for rule in doc["execution"]["rules"]:
                for action in rule["then"]:
                    if action.get("session") == "close":
                        action["session"] = "open"
    return doc


@pytest.mark.parametrize(("schedule", "action"), [
    (OPEN, _order("limit", "open", limit=lit(10))), (OPEN, _order("limit", "close", limit=lit(10))),
    (CLOSE, _order("limit", "open", limit=lit(10))), (CLOSE, _order("limit", "close", limit=lit(10))),
])
def test_validate_refuses_orders_the_runtime_does_not_place(schedule, action):
    from sigmarail_spec.document import DECIDE_VALUES, parse_document, validate_document
    from sigmarail_spec.edits import diagnose

    doc = _spy(schedule)
    doc["execution"]["rules"] = [{"id": "e1", "label": "Order", "when": TRUE, "then": [action]}]
    found = [d for d in validate_document(parse_document(doc)) if d.code == "unsupported_order"]
    assert [(d.path, d.rule_id) for d in found] == [("execution.rules[0].then[0].session", "e1")]
    assert f"{action['order_type']} order at the {action['session']}" in found[0].message
    assert DECIDE_VALUES[schedule["decide"]]["title"] in found[0].message
    assert "for the day" in found[0].message and "execution.rules" not in found[0].message
    # Check (the editor's diagnose) reports it at the rule.
    assert [d.code for d in diagnose(doc) if d.rule_id == "e1"] == ["unsupported_order"]


@pytest.mark.parametrize(("schedule", "action"), [
    (OPEN, _order("market", "open")), (OPEN, _order("limit", "day", limit=lit(10))),
    (CLOSE, _order("market", "close")), (CLOSE, _order("market", "open")),
    (CLOSE, _order("limit", "day", limit=lit(10))),
])
def test_validate_accepts_orders_the_runtime_places(schedule, action):
    from sigmarail_spec.document import parse_document, validate_document

    doc = _spy(schedule)
    doc["execution"]["rules"] = [{"id": "e1", "label": "Order", "when": TRUE, "then": [action]}]
    assert [d.code for d in validate_document(parse_document(doc))] == []


@pytest.mark.parametrize("minutes", [1, 29, 31, 360])
def test_validate_refuses_a_schedule_other_than_the_runtime_decision_time(minutes):
    from sigmarail_spec.document import parse_document, validate_document
    from sigmarail_spec.edits import diagnose

    doc = _spy({**OPEN, "minutes": minutes})
    found = validate_document(parse_document(doc))
    assert [(d.code, d.path) for d in found] == [("unsupported_schedule", "schedule.minutes")]
    assert "30 minutes before the open" in found[0].message
    assert [d.code for d in diagnose(doc)] == ["unsupported_schedule"]


def test_a_market_order_at_the_close_under_trade_at_the_open_says_how_to_fix_it():
    """#839: built under the other mode, so the message names it, for a person, with no path."""
    from sigmarail_spec.document import parse_document, validate_document

    doc = _spy(OPEN)
    doc["execution"]["rules"] = [{"id": "e1", "label": "Order", "when": TRUE, "then": [_order("market", "close")]}]
    (found,) = [d for d in validate_document(parse_document(doc)) if d.code == "unsupported_order"]
    assert found.path == "execution.rules[0].then[0].session" and found.rule_id == "e1"
    assert found.message == ("A market order at the close needs Trade at the close. Choose it in Settings, "
                             "or pick the open.")


def test_each_decide_values_orders_are_served():
    """#839: the authoring payload serves the pairs the runtime places under each decide value."""
    from sigmarail_spec.authoring_v3 import v3_authoring
    from sigmarail_spec.document import RUNTIME_ORDERS

    served = v3_authoring()["schedule"]["orders"]
    assert {d: {(o["order_type"], o["session"]) for o in pairs} for d, pairs in served.items()} == RUNTIME_ORDERS
    assert {"order_type": "market", "session": "close"} in served["at_close"]
    assert {"order_type": "market", "session": "close"} not in served["before_open"]


def test_check_refuses_minutes_under_trade_at_the_close():
    """ADR 0096 rule 1: at_close takes no minutes."""
    from sigmarail_spec.document import parse_document, validate_document

    found = validate_document(parse_document(_spy({**CLOSE, "minutes": 30})))
    assert [(d.code, d.path) for d in found] == [("unsupported_schedule", "schedule.minutes")]
    assert "remove minutes" in found[0].message
    assert validate_document(parse_document(_spy(CLOSE))) == []


def test_trade_at_the_open_still_needs_minutes():
    from sigmarail_spec.document import DocumentError, parse_document

    with pytest.raises((DocumentError, ValueError)):
        parse_document(_spy({"decide": "before_open"}))


def test_each_decide_value_has_a_title_and_meaning_served():
    """ADR 0096 amendment: every schedule.decide value is served with its title and meaning."""
    from typing import get_args

    from sigmarail_spec.authoring_v3 import v3_authoring
    from sigmarail_spec.document import DECIDE_VALUES, Schedule

    values = get_args(Schedule.model_fields["decide"].annotation)
    assert set(values) == set(DECIDE_VALUES)
    decide = next(f for f in v3_authoring()["schedule"]["fields"] if f["name"] == "decide")
    served = {v["value"]: v for v in decide["value_text"]}
    assert served["before_open"]["title"] == "Trade at the open"
    assert served["at_close"]["title"] == "Trade at the close"
    assert all(v["meaning"] for v in served.values()) and set(served) == set(values)


def test_examples_use_only_what_the_runtime_runs():
    from pathlib import Path

    from sigmarail_spec.document import load_document

    for path in sorted((Path(__file__).parents[2] / "examples/v3").glob("*.json")):
        import json

        if path.stem == "manifest":
            continue
        load_document(json.loads(path.read_text()))


def test_check_reports_each_refused_order_at_its_rule_and_action():
    from sigmarail_spec.edits import diagnose

    doc = _spy()
    doc["execution"]["rules"] = [
        {"id": "ok", "label": "Open", "when": TRUE, "then": [_order("market", "open")]},
        {"id": "bad", "label": "Two orders", "when": TRUE,
         "then": [_order("market", "open"), _order("limit", "close", limit=lit(10))]},
    ]
    found = [(d.path, d.rule_id) for d in diagnose(doc) if d.code == "unsupported_order"]
    assert found == [("execution.rules[id=bad].then[1].session", "bad")]


@pytest.mark.parametrize("action", [
    _order("stop", "day", stop=lit(10)), _order("stop_limit", "day", stop=lit(10), limit=lit(10.5)),
])
def test_validate_accepts_buy_stops_for_the_day(action):
    from sigmarail_spec.document import parse_document, validate_document

    doc = _spy()
    buy = {"type": "eq", "left": ref("order", "side"), "right": lit("buy")}
    doc["execution"]["rules"] = [{"id": "e1", "label": "Stop", "when": buy, "then": [action]},
                                 {"id": "e2", "label": "Rest", "when": TRUE, "then": [_order("market", "open")]}]
    assert [d.code for d in validate_document(parse_document(doc))] == []


def test_the_limit_text_says_slippage_never_passes_the_limit():
    """ADR 0087 (#844): a limit or stop-limit fill is capped at its limit after slippage."""
    from sigmarail_spec.rules.actions import OrderAction

    limit = OrderAction.model_fields["limit"]
    for text in (limit.description, limit.json_schema_extra["summary"]):
        assert "never" in text and "past" in text
        assert "can be past" not in text
