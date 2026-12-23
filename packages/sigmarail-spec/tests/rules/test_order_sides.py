"""Check reports an order side no Execution rule is sure to match, and a rule with two orders (ADR 0072).

The document is synthetic: SPY buy and hold, with Portfolio's, Risk's and Execution's rules replaced.
Every expected message is the text agreed in #635, written out here.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from sigmarail_spec.document import DocumentError, document_hash, load_document, parse_document, validate_document
from sigmarail_spec.edits import blank_document, canonical, diagnose

EXAMPLES = Path(__file__).parents[2] / "examples" / "v3"
TRUE = {"type": "lit", "value": True}
FALSE = {"type": "lit", "value": False}
WEIGHT = {"type": "target_weight", "weight": {"type": "lit", "value": 0.1}}
WEIGHT_0 = {"type": "target_weight", "weight": {"type": "lit", "value": 0}}
SHARES = {"type": "target_quantity", "quantity": {"type": "lit", "value": 5}}
SHARES_0 = {"type": "target_quantity", "quantity": {"type": "lit", "value": 0}}
EXIT = {"type": "exit"}
SELL_PART = {"type": "exit_fraction", "fraction": {"type": "lit", "value": 0.5}}
SET_STOP = {"type": "set_stop", "price": {"type": "lit", "value": 9}}
MARKET = {"type": "order", "order_type": "market", "session": "open"}

RS = "Relative strength rating (percentile 0-100)"
STOPS = "A run stops at the first order that no rule matches."
WEIGHT_BUYS = "Portfolio's “Target a weight” can buy when you hold less than its target."
WEIGHT_SELLS = "Portfolio's “Target a weight” can sell when you hold more than its target."
EXIT_SELLS = "Portfolio's “Exit the position” sells the whole holding."
SKIP_BUYS = ("If you would rather skip those buys, move the extra tests to the Portfolio rule and keep only the order "
             "side in Execution.")
SPLIT = "Rules that split the orders between them can still miss one when a value is unknown."


def ref(ns: str, field: str) -> dict[str, Any]:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value: Any) -> dict[str, Any]:
    return {"type": "lit", "value": value}


def side(value: str) -> dict[str, Any]:
    return {"type": "eq", "left": ref("order", "side"), "right": lit(value)}


def every(*items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "all", "items": list(items)}


def either(*items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "any", "items": list(items)}


def over(ns: str, field: str, value: float = 1) -> dict[str, Any]:
    return {"type": "gt", "left": ref(ns, field), "right": lit(value)}


STRONG = over("row", "rs_rating", 80)


def rule(id_: str, label: str, when: dict[str, Any], *then: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"id": id_, "label": label, "when": when, "then": list(then or [MARKET]), **extra}


def document(execution: list[dict[str, Any]], portfolio: tuple = (WEIGHT,), risk: tuple = ()) -> dict[str, Any]:
    doc = json.loads((EXAMPLES / "spy-buy-and-hold.json").read_text())
    doc["schedule"] = {"decide": "at_close"}
    doc["params"] = {"floor": {"type": "number", "value": 80}}
    doc["defs"] = {"only_buys": side("buy"), "strong": STRONG}
    doc["universe"]["query"]["fields"] = {
        "ticker": ref("row", "ticker"), "rs_rating": ref("row", "rs_rating"),
        "my_score": {"type": "mul", "left": ref("row", "rs_rating"), "right": lit(2)}}
    doc["portfolio"]["rules"] = [rule(f"p{i}", f"Portfolio {i}", TRUE, action) for i, action in enumerate(portfolio)]
    doc["risk"] = ({"rules": [rule(f"r{i}", f"Risk {i}", TRUE, a) for i, a in enumerate(risk)]}
                   if risk else {"mode": "none"})
    doc["execution"]["rules"] = execution
    return doc


def found(doc: dict[str, Any]) -> list[tuple[str, str]]:
    """Check's problems; the runtime's own load must refuse the same ones."""
    problems = [(d.code, d.message) for d in diagnose(doc)]
    assert problems == [(d.code, d.message) for d in validate_document(parse_document(doc))]
    if problems:
        with pytest.raises(DocumentError) as refused:
            load_document(doc)
        assert [(d.code, d.message) for d in refused.value.diagnostics] == problems
    else:
        load_document(doc)
    return problems


def uncovered(doc: dict[str, Any]) -> list[str]:
    problems = found(doc)
    assert {code for code, _ in problems} <= {"uncovered_side"}
    return [message for _, message in problems]


def none_handles(which: str, sources: str) -> str:
    return (f"No Execution rule handles {which} orders. {sources} {STOPS} Add an Execution rule with the condition "
            f"“Order side equals {which}”, then choose the order it places.")


def can_miss(which: str, sources: str, reasons: str) -> str:
    return (f"Execution can miss some {which} orders. {sources} {reasons} {STOPS} Add an Execution rule with the "
            f"condition “Order side equals {which}” and the lowest priority, so it places the orders the other rules "
            "don't match.")


# ----- the sides Portfolio and Risk can produce ----------------------------------------------


NEVER = [rule("e1", "Never", FALSE)]


@pytest.mark.parametrize("portfolio, risk, buys, sells", [
    ((WEIGHT,), (), WEIGHT_BUYS, WEIGHT_SELLS),
    ((SHARES,), (), "Portfolio's “Target a share count” can buy when you hold less than its target.",
     "Portfolio's “Target a share count” can sell when you hold more than its target."),
    ((WEIGHT_0,), (), None, "Portfolio's “Target a weight” is set to 0, which sells the whole holding."),
    ((SHARES_0,), (), None, "Portfolio's “Target a share count” is set to 0, which sells the whole holding."),
    ((WEIGHT_0, WEIGHT), (), WEIGHT_BUYS, WEIGHT_SELLS),
    # A target of 0 is named after both target types.
    ((WEIGHT_0, SHARES), (), "Portfolio's “Target a share count” can buy when you hold less than its target.",
     "Portfolio's “Target a share count” can sell when you hold more than its target. "
     "Portfolio's “Target a weight” is set to 0, which sells the whole holding."),
    ((EXIT,), (), None, EXIT_SELLS),
    ((EXIT,), (SELL_PART,), None,
     f"{EXIT_SELLS} Risk's “Sell part of the position” can sell some or all of a holding."),
    ((EXIT, WEIGHT), (SET_STOP,), WEIGHT_BUYS, f"{WEIGHT_SELLS} {EXIT_SELLS}"),
])
def test_each_action_names_the_sides_it_can_produce(portfolio, risk, buys, sells):
    assert uncovered(document(NEVER, portfolio, risk)) == [
        none_handles(which, sources) for which, sources in (("buy", buys), ("sell", sells)) if sources]


def test_moving_a_stop_alone_produces_no_order():
    doc = document(NEVER, portfolio=(), risk=(SET_STOP,))
    assert [(d.code, d.path) for d in diagnose(doc)] == [("empty_slot", "portfolio.rules")]


# ----- the conditions that cover a side ------------------------------------------------------


@pytest.mark.parametrize("when", [
    TRUE,
    either(side("buy"), side("sell")),
    either(TRUE, STRONG),
    {"type": "in", "value": ref("order", "side"), "items": ["buy", "sell"]},
    {"type": "if", "when": side("buy"), "then": TRUE, "otherwise": side("sell")},
])
def test_a_condition_the_side_alone_makes_true_covers_both_sides(when):
    assert uncovered(document([rule("e1", "All", when)])) == []


def test_one_rule_for_each_side_covers_both():
    assert uncovered(document([rule("e1", "Buys", side("buy")), rule("e2", "Sells", side("sell"))])) == []


def test_a_rule_for_one_side_leaves_the_other():
    assert uncovered(document([rule("e1", "Buys", either(side("buy"), every(side("buy"), STRONG)))])) == [
        none_handles("sell", WEIGHT_SELLS)]


SELLS = rule("sells", "Sells", side("sell"))
BUYS = rule("buys", "Buys", side("buy"))


@pytest.mark.parametrize("when, tests", [
    (every(side("buy"), STRONG), RS),
    (every(side("buy"), over("row", "my_score")), "my_score"),
    (every(side("buy"), STRONG, over("row", "rs_rating", 90), over("acct", "equity")), f"{RS} and Account equity"),
    (every(side("buy"), over("param", "floor"), STRONG), f"{RS} and the parameter “floor”"),
    # "Is known" of a value that may be unknown isn't settled by the side either.
    ({"type": "not", "item": {"type": "is_known", "arg": ref("row", "rs_rating")}}, RS),
    # "Or true if unknown" applies only when the rating is unknown: a known rating can still make it false.
    ({"type": "coalesce", "args": [STRONG, TRUE]}, RS),
    # Either branch may be used, so a true "then" doesn't settle it.
    ({"type": "if", "when": STRONG, "then": TRUE, "otherwise": over("param", "floor")},
     f"{RS} and the parameter “floor”"),
])
def test_a_buy_rule_that_reads_more_than_the_side_can_miss_buys(when, tests):
    execution = [rule("e1", "Strong", when), SELLS]
    reason = f"“Strong” may not match every buy order, because it depends on {tests}."
    assert uncovered(document(execution)) == [f"{can_miss('buy', WEIGHT_BUYS, reason)} {SKIP_BUYS}"]


def test_a_sell_rule_that_reads_a_field_can_miss_sells_and_has_no_advice_on_skipping_buys():
    reason = f"“Weak” may not match every sell order, because it depends on {RS}."
    assert uncovered(document([BUYS, rule("e1", "Weak", every(side("sell"), STRONG))])) == [
        can_miss("sell", WEIGHT_SELLS, reason)]


def test_a_definition_is_not_looked_inside_even_when_it_only_tests_the_side():
    reason = ("“Named” may not match every buy order, because it depends on the definition “only_buys”, which Check "
              "doesn't look inside.")
    assert uncovered(document([rule("e1", "Named", ref("def", "only_buys")), SELLS])) == [
        can_miss("buy", WEIGHT_BUYS, reason)]


@pytest.mark.parametrize("name", ["only", "only it", "Only It", "Only-It"])
@pytest.mark.parametrize("which, sources, other", [("buy", WEIGHT_BUYS, SELLS), ("sell", WEIGHT_SELLS, BUYS)])
def test_a_definition_is_not_looked_inside_whatever_its_name(name, which, sources, other):
    """A field's name can't hold a space or a capital, but a definition's can."""
    reason = (f"“Named” may not match every {which} order, because it depends on the definition “{name}”, which "
              "Check doesn't look inside.")
    for when in (ref("def", name), either(every(side(which), ref("def", name)), FALSE)):
        doc = document([rule("e1", "Named", when), other])
        doc["defs"] = {name: side(which)}
        assert uncovered(doc) == [can_miss(which, sources, reason)]


def test_a_definition_that_holds_a_whole_rule_still_loads():
    doc = document([ref("def", "Any order")])
    doc["defs"] = {"Any order": rule("e1", "All", ref("def", "yes")), "yes": TRUE}
    reason = ("“All” may not match every {} order, because it depends on the definition “yes”, which Check doesn't "
              "look inside.")
    assert [d.message for d in validate_document(parse_document(doc))] == [
        can_miss("buy", WEIGHT_BUYS, reason.format("buy")), can_miss("sell", WEIGHT_SELLS, reason.format("sell"))]


def test_a_definition_used_for_a_list_of_values_leaves_the_condition_undecided():
    doc = document([rule("e1", "Listed", {"type": "in", "value": ref("order", "side"), "items": ref("def", "sides")})])
    doc["defs"] = {"sides": ["buy", "sell"]}
    reason = ("“Listed” may not match every {} order, because it depends on the definition “sides”, which Check "
              "doesn't look inside.")
    assert [d.message for d in validate_document(parse_document(doc))] == [
        can_miss("buy", WEIGHT_BUYS, reason.format("buy")), can_miss("sell", WEIGHT_SELLS, reason.format("sell"))]


def test_definitions_are_named_last_and_together():
    when = every(ref("def", "strong"), ref("def", "only_buys"), over("param", "floor"), STRONG)
    reason = (f"“Named” may not match every buy order, because it depends on {RS}, the parameter “floor” and the "
              "definitions “strong” and “only_buys”, which Check doesn't look inside.")
    assert uncovered(document([rule("e1", "Named", when), SELLS])) == [can_miss("buy", WEIGHT_BUYS, reason)]


@pytest.mark.parametrize("scope", ["symbol", "position", "strategy"])
def test_a_rule_that_acts_once_can_miss_a_later_order(scope):
    reason = f"“Once” can miss later buy orders, because it acts only once per {scope}."
    assert uncovered(document([rule("e1", "Once", side("buy"), once=scope), SELLS])) == [
        can_miss("buy", WEIGHT_BUYS, reason)]


def test_a_rule_that_reads_a_field_and_acts_once_gives_both_reasons():
    reason = (f"“Once” may not match every buy order, because it depends on {RS}, and it acts only once per "
              "position.")
    assert uncovered(document([rule("e1", "Once", every(side("buy"), STRONG), once="position"), SELLS])) == [
        f"{can_miss('buy', WEIGHT_BUYS, reason)} {SKIP_BUYS}"]


def test_two_rules_that_split_a_side_are_listed_in_priority_order_and_told_apart_by_id():
    weak = every(side("sell"), {"type": "not", "item": STRONG})
    execution = [rule("e1", "Sell", weak), rule("e2", "Sell", every(side("sell"), STRONG), priority=5), BUYS]
    reasons = (f"“Sell” (e2) may not match every sell order, because it depends on {RS}. “Sell” (e1) may not match "
               f"every sell order, because it depends on {RS}. {SPLIT}")
    assert uncovered(document(execution)) == [can_miss("sell", WEIGHT_SELLS, reasons)]


# ----- when it is and isn't reported ---------------------------------------------------------


def test_the_problem_is_on_the_execution_rules_and_no_one_rule():
    problem, = diagnose(document([BUYS], portfolio=(EXIT,)))
    assert (problem.code, problem.path, problem.rule_id) == ("uncovered_side", "execution.rules", None)


def test_an_empty_execution_slot_says_what_its_rules_must_handle():
    assert found(document([])) == [
        ("empty_slot", "Add a rule: Execution needs at least one rule that says how to place the order: its type, "
                       "when it works, and any stop."),
        ("uncovered_side", f"The Execution rules you add must handle buy orders. {WEIGHT_BUYS} A rule that matches "
                           "every order covers them."),
        ("uncovered_side", f"The Execution rules you add must handle sell orders. {WEIGHT_SELLS} A rule that matches "
                           "every order covers them."),
    ]


def test_a_blank_draft_has_only_the_empty_slot():
    assert [d.code for d in diagnose(blank_document()) if d.path.startswith("execution")] == ["empty_slot"]


def test_a_rule_check_cannot_read_leaves_the_side_unreported():
    """The rule may well cover the side once it is fixed, so only its own problem is shown."""
    broken = document([BUYS, {**SELLS, "then": []}])
    assert [(d.code, d.path) for d in diagnose(broken)] == [("schema", "execution.rules[id=sells].then")]
    mistyped = document([BUYS, rule("sells", "Sells", every(side("sell"), ref("row", "rs_rating")))])
    assert [(d.code, d.path) for d in diagnose(mistyped)] == [
        ("type_mismatch", "execution.rules[id=sells].when.items[1]")]


def test_the_condition_as_written_is_never_saved_served_or_hashed():
    doc = document([rule("e1", "Named", ref("def", "only_buys")), SELLS])
    before = copy.deepcopy(doc)
    digest = document_hash(doc)
    parsed = parse_document(doc)
    assert doc == before and document_hash(doc) == digest and canonical(doc) == canonical(before)
    served = parsed.model_dump(mode="json", by_alias=True)
    assert set(served) == {"kind", "version", "name", "params", "defs", "schedule", "universe", "alpha", "portfolio",
                           "risk", "execution", "regime"}
    assert served["execution"]["rules"][0]["when"] == side("buy")  # what the run evaluates: inlined


# ----- one rule, one order -------------------------------------------------------------------


def test_a_rule_with_two_orders_is_reported_on_that_rule():
    execution = [rule("e1", "Limit, then market", TRUE, MARKET, MARKET), rule("e2", "The rest", TRUE)]
    problem, = diagnose(document(execution))
    assert (problem.code, problem.path, problem.rule_id) == ("multiple_orders", "execution.rules[id=e1].then", "e1")
    assert problem.message == (
        "“Limit, then market” has 2 orders, but only one can be placed. A run uses the first one whose prices are "
        "known and ignores the rest. Keep one order in this rule. To have a fallback, put it in another Execution rule "
        "with a lower priority.")


def test_several_rules_that_match_the_same_order_stay_valid():
    assert found(document([rule("e1", "First", TRUE), rule("e2", "Second", TRUE)])) == []


@pytest.mark.parametrize("name", ["etf-momentum-rotation", "liquid-rs-leaders", "pullback-in-uptrend",
                                  "spy-buy-and-hold", "trend-template-breakout"])
def test_every_shipped_example_covers_both_sides(name):
    assert found(json.loads((EXAMPLES / f"{name}.json").read_text())) == []
