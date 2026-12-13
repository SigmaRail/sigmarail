"""The one text form of version 3 expressions (ADR 0107 rules 1-5 and 9)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Literal

import pytest

from sigmarail_spec.document import DocumentError, parse_document, prefixed
from sigmarail_spec.lang import (
    NODE_TYPES,
    SCREENER_TABLE,
    Diagnostic,
    Node,
    TextError,
    check_text,
    dump_expr,
    parse_expr,
    parse_text,
    print_text,
    screener_field_tables,
)
from sigmarail_spec.lang.screener import SCREENER_SIBLING_TABLES, SCREENER_TABLE_PREFIXES
from sigmarail_spec.lang.text import text_spans, tree_key
from sigmarail_spec.rules.validate import _rebase

SPEC = Path(__file__).resolve().parents[2]


def ref(ns: str, field: str) -> dict[str, Any]:
    return {"type": "ref", "ns": ns, "field": field}


def row(field: str) -> dict[str, Any]:
    return ref("row", field)


def lit(value: Any) -> dict[str, Any]:
    return {"type": "lit", "value": value}


def tree(text: str) -> dict[str, Any]:
    return dump_expr(parse_text(text))


def refused(text: str) -> Diagnostic:
    with pytest.raises(TextError) as info:
        parse_text(text)
    return info.value.diagnostic


# --- rule 4: every node class has a spelling ---------------------------------------------------

#: One canonical text and its hand-written tree per node type. A node type added to the Spec
#: without a sample here fails ``test_every_node_type_has_a_spelling``.
SAMPLES: dict[str, tuple[str, dict[str, Any]]] = {
    "lit": ("1e-07", lit(1e-07)),
    "ref": ("px.close", row("close")),
    "gt": ("px.close > 10", {"type": "gt", "left": row("close"), "right": lit(10)}),
    "gte": ("px.close >= 10.0", {"type": "gte", "left": row("close"), "right": lit(10.0)}),
    "lt": ("px.close < param.n", {"type": "lt", "left": row("close"), "right": ref("param", "n")}),
    "lte": ("px.close <= -2", {"type": "lte", "left": row("close"), "right": lit(-2)}),
    "eq": ('px.security_type == "common_stock"',
           {"type": "eq", "left": row("security_type"), "right": lit("common_stock")}),
    "neq": ("px.close != 0", {"type": "neq", "left": row("close"), "right": lit(0)}),
    "in": ('px.sector in ("Technology", "Energy")',
           {"type": "in", "value": row("sector"), "items": ["Technology", "Energy"]}),
    "all": ("def.trend and px.close > 1",
            {"type": "all", "items": [ref("def", "trend"), {"type": "gt", "left": row("close"), "right": lit(1)}]}),
    "any": ("def.trend or false", {"type": "any", "items": [ref("def", "trend"), lit(False)]}),
    "not": ("not def.trend", {"type": "not", "item": ref("def", "trend")}),
    "add": ("px.close + 1", {"type": "add", "left": row("close"), "right": lit(1)}),
    "sub": ("0 - px.close", {"type": "sub", "left": lit(0), "right": row("close")}),
    "mul": ("px.close * 2", {"type": "mul", "left": row("close"), "right": lit(2)}),
    "div": ("px.close / px.open", {"type": "div", "left": row("close"), "right": row("open")}),
    "min": ("min(px.close, px.open, 3)", {"type": "min", "args": [row("close"), row("open"), lit(3)]}),
    "max": ("max(px.close, px.open)", {"type": "max", "args": [row("close"), row("open")]}),
    "abs": ("abs(px.close)", {"type": "abs", "arg": row("close")}),
    "pow": ("pow(px.close, 0.5)", {"type": "pow", "base": row("close"), "exponent": lit(0.5)}),
    "is_known": ("is_known(px.close)", {"type": "is_known", "arg": row("close")}),
    "coalesce": ("coalesce(px.close, 0)", {"type": "coalesce", "args": [row("close"), lit(0)]}),
    "if": ("if(def.trend, 1, 0)", {"type": "if", "when": ref("def", "trend"), "then": lit(1), "otherwise": lit(0)}),
    "rank": ("rank(px.close, asc, within=px.sector)",
             {"type": "rank", "of": row("close"), "direction": "asc", "within": row("sector")}),
    "as_raw": ("as_raw(px.close)", {"type": "as_raw", "of": row("close")}),
    "lag": ("lag(px.close, param.n)", {"type": "lag", "of": row("close"), "sessions": ref("param", "n")}),
    "window": ("window(std, px.close, 20)",
               {"type": "window", "fn": "std", "of": row("close"), "sessions": lit(20)}),
    "count": ("count(px.close > 1, 5)",
              {"type": "count", "when": {"type": "gt", "left": row("close"), "right": lit(1)}, "sessions": lit(5)}),
    "since": ("since(def.trend, 10)", {"type": "since", "when": ref("def", "trend"), "sessions": lit(10)}),
    "value_at": ("value_at(def.trend, px.close, 10)",
                 {"type": "value_at", "when": ref("def", "trend"), "of": row("close"), "sessions": lit(10)}),
}


@pytest.mark.parametrize("cls", NODE_TYPES, ids=lambda c: c.__name__)
def test_every_node_type_has_a_spelling(cls):
    kind = cls.model_fields["type"].default
    assert kind in SAMPLES, f"{cls.__name__} has no text form: add its spelling to lang/text.py and a sample here"
    text, expected = SAMPLES[kind]
    assert tree(text) == expected
    printed = print_text(parse_expr(expected))
    assert printed.writable and printed.text == text


# --- rule 2: spelling ----------------------------------------------------------------------------


def test_an_int_and_a_float_stay_different():
    assert tree("5") == lit(5) and type(tree("5")["value"]) is int
    assert tree("5.0") == lit(5.0) and type(tree("5.0")["value"]) is float
    assert print_text(parse_expr(lit(5))).text == "5"
    assert print_text(parse_expr(lit(5.0))).text == "5.0"
    assert print_text(parse_expr(lit(20000000.0))).text == "20000000.0"
    assert print_text(parse_expr(lit(True))).text == "true"


def test_text_literals_escape_quote_backslash_and_newline():
    value = 'a "b" \\ c\nd'
    assert print_text(parse_expr(lit(value))).text == r'"a \"b\" \\ c\nd"'
    assert tree(r'"a \"b\" \\ c\nd"') == lit(value)


def test_a_minus_after_an_operand_subtracts():
    minus_three = {"type": "sub", "left": row("close"), "right": lit(3)}
    assert tree("px.close -3") == minus_three
    assert tree("px.close - 3") == minus_three
    assert tree("px.close - -3") == {"type": "sub", "left": row("close"), "right": lit(-3)}
    assert tree("-3 * px.close") == {"type": "mul", "left": lit(-3), "right": row("close")}


def test_unary_minus_is_refused():
    d = refused("-px.close > 1")
    assert (d.code, d.message, d.span) == ("unary_minus", "A minus sign can't stand alone before px.close: "
                                           "write 0 - px.close.", (0, 9))
    assert print_text(parse_expr({"type": "sub", "left": lit(0), "right": row("close")})).text == "0 - px.close"


def test_a_single_equals_reads_as_double_and_is_never_printed():
    assert tree("param.n = 3") == {"type": "eq", "left": ref("param", "n"), "right": lit(3)}
    assert print_text(parse_text("param.n = 3")).text == "param.n == 3"


def test_precedence_and_left_association():
    assert tree("px.close - px.open - 1") == {
        "type": "sub", "left": {"type": "sub", "left": row("close"), "right": row("open")}, "right": lit(1)}
    right_nested = {"type": "sub", "left": row("close"), "right": {"type": "sub", "left": row("open"), "right": lit(1)}}
    assert tree("px.close - (px.open - 1)") == right_nested
    assert print_text(parse_expr(right_nested)).text == "px.close - (px.open - 1)"
    assert tree("1 + 2 * 3") == {"type": "add", "left": lit(1), "right": {"type": "mul", "left": lit(2), "right": lit(3)}}
    assert print_text(parse_text("(1 + 2) * 3")).text == "(1 + 2) * 3"
    assert print_text(parse_text("((px.close))")).text == "px.close"


def test_mixed_any_all_not():
    a, b, c = (ref("param", x) for x in "abc")
    # and binds tighter than or, and not tighter than and.
    assert tree("param.a and param.b or not param.c") == {
        "type": "any", "items": [{"type": "all", "items": [a, b]}, {"type": "not", "item": c}]}
    # A chain is one node; a same-operator child in brackets is its own node.
    assert tree("param.a and param.b and param.c") == {"type": "all", "items": [a, b, c]}
    nested = {"type": "all", "items": [{"type": "all", "items": [a, b]}, c]}
    assert tree("(param.a and param.b) and param.c") == nested
    assert print_text(parse_expr(nested)).text == "(param.a and param.b) and param.c"
    mixed = {"type": "all", "items": [{"type": "any", "items": [a, b]}, {"type": "not", "item": {"type": "all", "items": [b, c]}}]}
    assert print_text(parse_expr(mixed)).text == "(param.a or param.b) and not (param.b and param.c)"
    assert tree("(param.a or param.b) and not (param.b and param.c)") == mixed
    one = {"type": "any", "items": [{"type": "all", "items": [a]}]}
    assert print_text(parse_expr(one)).text == "any(all(param.a))"


def test_param_def_and_nested_history_round_trip():
    text = ("def.trend and lag(window(mean, px.close, param.n), 5) > value_at(count(px.close > lag(px.close, 1), "
            "10) >= 3, px.close, param.n)")
    node = parse_text(text)
    assert dump_expr(node)["items"][0] == ref("def", "trend")
    assert dump_expr(node)["items"][1]["left"] == {
        "type": "lag", "of": {"type": "window", "fn": "mean", "of": row("close"), "sessions": ref("param", "n")},
        "sessions": lit(5)}
    assert print_text(node).text == text


def test_comparisons_do_not_chain():
    d = refused("1 < px.close < 5")
    assert (d.code, d.span) == ("chained_comparison", (13, 14))


def test_in_takes_literals_only():
    d = refused("px.close in (px.open)")
    assert (d.code, d.span) == ("in_literals", (13, 15))


# --- rule 9: field prefixes ----------------------------------------------------------------------


def test_the_prefix_map_names_every_source_table_once():
    assert sorted(SCREENER_TABLE_PREFIXES.values()) == sorted({SCREENER_TABLE, *SCREENER_SIBLING_TABLES})
    assert SCREENER_TABLE_PREFIXES == {
        "px": "screener_price_tech_daily", "fd": "screener_fundamentals_daily", "rt": "screener_ratings_daily",
        "st": "screener_stage_weekly_daily", "ow": "screener_ownership_daily",
    }


@pytest.mark.parametrize("field", sorted(screener_field_tables()))
def test_every_catalog_field_prints_with_its_table_prefix(field):
    table = screener_field_tables()[field]
    prefix = next(p for p, t in SCREENER_TABLE_PREFIXES.items() if t == table)
    printed = print_text(parse_expr(row(field)))
    assert printed.text == f"{prefix}.{field}"
    assert tree(printed.text) == row(field)


def test_a_wrong_prefix_is_refused_naming_the_right_one():
    d = refused("fd.close > 1")
    assert (d.code, d.message, d.span) == ("wrong_prefix", "close is in another table. Write it as px.close.",
                                           (0, 8))


def test_row_and_bare_names_are_refused():
    d = refused("px.open < row.close")
    assert (d.code, d.message, d.span) == ("wrong_prefix", "close needs its table name. Write it as px.close.",
                                           (10, 19))
    d = refused("close > 1")
    assert (d.code, d.message, d.span) == ("bare_name", "close needs its table name. Write it as px.close.", (0, 5))
    d = refused("rs_rating > 1")
    assert d.message == "rs_rating needs its table name. Write it as px.rs_rating."
    d = refused("px.pivot > 1")
    assert (d.code, d.message, d.span) == ("unknown_field", "There is no field called pivot. Check the spelling.",
                                           (0, 8))


def test_a_row_field_with_no_table_is_unwritable():
    printed = print_text(parse_expr({"type": "gt", "left": row("in_universe"), "right": lit(1)}))
    assert printed == type(printed)(False, None, "in_universe is not a field of a source table, so this "
                                                 "condition has no text form. It opens read-only.")


# --- rule 3: exact, never silent -----------------------------------------------------------------


class _Future(Node):
    type: Literal["future"] = "future"


def test_a_node_with_no_spelling_is_unwritable():
    printed = print_text(_Future())
    assert (printed.writable, printed.text) == (False, None)
    assert printed.reason == "A future expression has no text form yet, so it opens read-only."


def test_a_document_value_that_is_not_a_node_is_unwritable():
    printed = print_text({"type": "gt", "left": row("close")})
    assert (printed.writable, printed.reason) == (False, "This value is not a valid expression, so it opens "
                                                         "read-only.")


def test_a_tree_that_would_read_back_differently_is_unwritable():
    # A ref in a namespace named like a prefix prints as px.close, which reads back as a row field.
    printed = print_text(parse_expr(ref("px", "close")))
    assert (printed.writable, printed.text) == (False, None)


def test_printing_does_not_change_the_tree():
    data = {"type": "gt", "left": row("in_universe"), "right": lit(1)}
    before = copy.deepcopy(data)
    print_text(data)
    assert data == before


# --- rule 4: shipped examples and methods --------------------------------------------------------


def _walk(value: Any, path: str = ""):
    if isinstance(value, dict):
        yield path, value
        for k, v in value.items():
            yield from _walk(v, f"{path}.{k}" if path else k)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")


def _shipped_sites():
    files = sorted((SPEC / "examples" / "v3").glob("*.json")) + sorted((SPEC / "methods").glob("*.json"))
    for file in files:
        for path, node in _walk(json.loads(file.read_text())):
            if node.get("type") == "query":
                for name, expr in node["fields"].items():
                    yield f"{file.name}:{path}.fields.{name}", expr
                if node.get("where") is not None:
                    yield f"{file.name}:{path}.where", node["where"]
                for i, key in enumerate(node.get("order_by", [])):
                    yield f"{file.name}:{path}.order_by[{i}].expr", key["expr"]
                if node.get("limit") is not None:
                    yield f"{file.name}:{path}.limit", node["limit"]
            if "when" in node and "then" in node:
                yield f"{file.name}:{path}.when", node["when"]


SHIPPED = dict(_shipped_sites())

#: Shipped rule conditions that read a row field no source table has: a query output name or
#: ``in_universe``. Rule 9 gives them no spelling, so they open read-only (rule 3).
UNWRITABLE = {
    "etf-momentum-rotation.json:portfolio.rules[0].when": "in_universe",
    "etf-momentum-rotation.json:portfolio.rules[1].when": "in_universe",
    "liquid-rs-leaders.json:portfolio.rules[0].when": "in_universe",
    "confirmed_breakout.json:operations[4].rule.when": "pivot_prev",
    "pivot_setup.json:operations[3].rule.when": "pivot",
}


def test_the_shipped_sites_are_all_found():
    assert len(SHIPPED) == 115
    assert set(UNWRITABLE) <= set(SHIPPED)


@pytest.mark.parametrize("site", sorted(SHIPPED))
def test_every_shipped_query_and_rule_condition_round_trips(site):
    node = parse_expr(SHIPPED[site])
    printed = print_text(node)
    if site in UNWRITABLE:
        assert not printed.writable
        assert printed.reason.startswith(f"{UNWRITABLE[site]} is not a field of a source table")
        return
    assert printed.writable, printed.reason
    again = parse_text(printed.text)
    assert tree_key(again) == tree_key(node)  # tree -> text -> tree is equal
    assert print_text(again).text == printed.text  # text -> tree -> text is identical


# --- rule 5: checking with spans -----------------------------------------------------------------


def _document(**changes: Any) -> dict[str, Any]:
    doc = json.loads((SPEC / "examples" / "v3" / "pullback-in-uptrend.json").read_text())
    doc["defs"] = {"cheap": {"type": "lt", "left": row("close"), "right": lit(50)}}
    doc.update(changes)
    return doc


def test_check_text_types_a_clean_where():
    checked = check_text("def.cheap and px.close > param.pullback", "universe.query.where", _document())
    assert dump_expr(checked.tree)["items"][0] == ref("def", "cheap")  # the def is never expanded
    assert (checked.result_type, checked.diagnostics) == ("bool", [])


def test_check_text_reports_check_query_problems_with_spans():
    text = 'px.close > "a" and px.volume > 1'
    checked = check_text(text, "universe.query.where", _document())
    assert [(d.code, d.path, d.span) for d in checked.diagnostics] == [
        ("type_mismatch", "universe.query.where.items[0]", (0, 14))]
    assert text[0:14] == 'px.close > "a"'
    checked = check_text("rank(px.close, desc) > 0.5", "universe.query.where", _document())
    assert [(d.code, d.span) for d in checked.diagnostics] == [("rank_in_where", (0, 26))]


def test_check_text_runs_the_limit_check():
    checked = check_text("px.close", "universe.query.limit", _document())
    assert [(d.code, d.path, d.span) for d in checked.diagnostics] == [("limit_not_constant", "universe.query.limit",
                                                                         (0, 8))]
    assert check_text("param.max_names * 2", "universe.query.limit", _document()).diagnostics == []


def test_check_text_names_an_unknown_site():
    with pytest.raises(ValueError):
        check_text("true", "universe.rules[5].when", _document())


def test_check_text_runs_the_rule_check_for_the_slot():
    # pos is not a Universe rule namespace, and a rule reads only the fields the query returns.
    checked = check_text("pos.entry_price > 1 and px.close > 1", "universe.rules[0].when", _document())
    assert [(d.code, d.path, d.span) for d in checked.diagnostics] == [
        ("namespace_not_allowed", "universe.rules[0].when.items[0].left", (0, 15)),
        ("unknown_field", "universe.rules[0].when.items[1].left", (24, 32)),
    ]
    checked = check_text("px.atr_14_pct > pos.entry_price", "risk.rules[0].when", _document())
    assert (checked.result_type, checked.diagnostics) == ("bool", [])


def test_check_text_spans_a_problem_inside_a_def_on_its_reference():
    doc = _document(defs={"bad": {"type": "gt", "left": row("close"), "right": lit("x")}})
    checked = check_text("px.volume > 1 and def.bad", "universe.query.where", doc)
    assert [(d.code, d.span) for d in checked.diagnostics] == [("type_mismatch", (18, 25))]
    checked = check_text("px.volume > 1 and def.nope", "universe.query.where", doc)
    assert [(d.code, d.path, d.span) for d in checked.diagnostics] == [
        ("unknown_def", "universe.query.where.items[1]", (18, 26))]


def _draft() -> dict[str, Any]:
    # A new strategy before the author has chosen what happens to money that doesn't fit, and with a
    # risk rule whose action isn't picked yet: the whole document doesn't parse, each condition does.
    doc = _document()
    doc["portfolio"]["allocation"]["overflow"] = None
    doc["risk"]["rules"][0]["then"] = []
    return doc


def test_check_text_reads_an_unfinished_draft_only_for_the_sites_context():
    with pytest.raises(DocumentError):
        parse_document(_draft())
    checked = check_text("def.cheap and px.close > param.pullback", "universe.query.where", _draft())
    assert dump_expr(checked.tree) == {"type": "all", "items": [
        ref("def", "cheap"), {"type": "gt", "left": row("close"), "right": ref("param", "pullback")}]}
    assert (checked.result_type, checked.diagnostics) == ("bool", [])
    checked = check_text("px.atr_14_pct > pos.entry_price", "risk.rules[0].when", _draft())
    assert (checked.result_type, checked.diagnostics) == ("bool", [])


def test_check_text_still_reports_the_sites_own_problems_on_an_unfinished_draft():
    text = "def.nope and px.close > param.missing"
    checked = check_text(text, "universe.query.where", _draft())
    assert [(d.code, d.path, d.span) for d in checked.diagnostics] == [
        ("unknown_def", "universe.query.where.items[0]", (0, 8))]
    checked = check_text("px.close > param.missing", "universe.query.where", _draft())
    assert [(d.code, d.path, d.span) for d in checked.diagnostics] == [
        ("unknown_field", "universe.query.where.right", (11, 24))]
    assert "px.close > param.missing"[11:24] == "param.missing"
    # A rule reads only the fields the query returns, whatever else the draft lacks.
    checked = check_text("px.close > 1", "risk.rules[0].when", _draft())
    assert [(d.code, d.path, d.span) for d in checked.diagnostics] == [
        ("unknown_field", "risk.rules[0].when.left", (0, 8))]


def test_check_text_gives_a_parse_error_with_its_span():
    checked = check_text("px.close >", "universe.query.where", _document())
    assert checked.tree is None and checked.result_type is None
    assert [(d.code, d.span) for d in checked.diagnostics] == [("incomplete", (10, 10))]


def test_spans_are_kept_where_diagnostics_are_rebuilt():
    d = Diagnostic("x", "left", "m", "r1", span=(2, 5))
    assert _rebase([d], "rules[0].when") == [Diagnostic("x", "rules[0].when.left", "m", "r1", span=(2, 5))]
    assert prefixed("alpha", [d]) == [Diagnostic("x", "alpha.left", "m", "r1", span=(2, 5))]


def test_spans_are_keyed_by_tree_path():
    _, spans = text_spans("px.close > 1 and not px.open < 2")
    assert spans == {"": (0, 32), "items[0]": (0, 12), "items[0].left": (0, 8), "items[0].right": (11, 12),
                     "items[1]": (17, 32), "items[1].item": (21, 32), "items[1].item.left": (21, 28),
                     "items[1].item.right": (31, 32)}


# --- depth: text nested past MAX_DEPTH is one diagnostic, never a RecursionError -------------------

TOO_DEEP = ("This expression is more than 100 levels deep. Write it with fewer brackets, calls or operators "
            "inside one another.")


def _added(terms: int) -> Node:
    """``1 + 1 + ... + 1``: a left-nested tree ``terms`` levels deep, built without the parser."""
    node = parse_expr(lit(1))
    for _ in range(terms - 1):
        node = parse_expr({"type": "add", "left": dump_expr(node), "right": lit(1)})
    return node


def test_the_depth_limit_is_100_levels():
    from sigmarail_spec.lang.text import MAX_DEPTH
    assert MAX_DEPTH == 100


def test_thousands_of_open_brackets_are_one_diagnostic_on_the_first_bracket_past_the_limit():
    text = "(" * 5000 + "1" + ")" * 5000
    assert refused(text) == Diagnostic("too_deep", "$", TOO_DEEP, span=(100, 101))
    checked = check_text(text, "universe.query.where", _document())
    assert (checked.tree, checked.result_type) == (None, None)
    assert checked.diagnostics == [Diagnostic("too_deep", "$", TOO_DEEP, span=(100, 101))]


def test_brackets_100_deep_read_and_101_deep_are_refused():
    assert tree("(" * 100 + "1" + ")" * 100) == lit(1)
    assert refused("(" * 101 + "1" + ")" * 101).span == (100, 101)
    # A call's brackets count: abs( 99 times holds a tree 100 levels deep; 100 times is 101 levels.
    assert tree("abs(" * 99 + "1" + ")" * 99)["type"] == "abs"
    assert refused("abs(" * 100 + "1" + ")" * 100) == Diagnostic("too_deep", "$", TOO_DEEP, span=(0, 501))


def test_a_tree_more_than_100_levels_deep_is_refused_without_brackets():
    # 100 terms: 99 additions over a literal, 100 levels.
    assert tree(" + ".join(["1"] * 100)) == dump_expr(_added(100))
    text = " + ".join(["1"] * 101)
    assert refused(text) == Diagnostic("too_deep", "$", TOO_DEEP, span=(0, 401))
    # 101 nots over a literal: the innermost not past the limit is spanned.
    text = "not " * 5000 + "true"
    assert refused(text) == Diagnostic("too_deep", "$", TOO_DEEP, span=(4 * 4900, 20004))


def test_a_tree_too_deep_for_text_is_unwritable():
    reason = "This expression is more than 100 levels deep, so it has no text form. It opens read-only."
    printed = print_text(_added(100))
    assert printed.writable and printed.text == " + ".join(["1"] * 100)
    assert print_text(_added(101)).reason == reason
    deep: dict[str, Any] = lit(1)
    for _ in range(5000):
        deep = {"type": "not", "item": deep}
    assert print_text(deep).reason == reason


def test_check_text_refuses_a_condition_its_defs_make_too_deep():
    # "deep" is 60 levels: 58 nots over a comparison (2 levels). "deeper" is 40 nots over it: 100
    # levels. Under the "and", written in, the condition is 101 levels deep.
    deep: dict[str, Any] = {"type": "gt", "left": row("close"), "right": lit(1)}
    for _ in range(58):
        deep = {"type": "not", "item": deep}
    deeper: dict[str, Any] = ref("def", "deep")
    for _ in range(40):
        deeper = {"type": "not", "item": deeper}
    doc = _document(defs={"deep": deep, "deeper": deeper})
    text = "px.volume > 1 and def.deeper"
    checked = check_text(text, "universe.query.where", doc)
    message = ("With its definitions written in, this expression is more than 100 levels deep. Use fewer "
               "definitions inside one another, or shorten them.")
    assert (checked.tree is not None, checked.result_type) == (True, None)
    assert checked.diagnostics == [Diagnostic("too_deep", "universe.query.where.items[1]", message, span=(18, 28))]
    assert text[18:28] == "def.deeper"
    # Without the "and" it is 100 levels, and checks clean.
    checked = check_text("def.deeper", "universe.query.where", doc)
    assert (checked.result_type, checked.diagnostics) == ("bool", [])


def test_check_text_leaves_out_a_query_field_too_deep_to_read():
    deep: dict[str, Any] = row("close")
    for _ in range(5000):
        deep = {"type": "abs", "arg": deep}
    doc = _document()
    doc["universe"]["query"]["fields"]["deep"] = deep
    checked = check_text("px.close > 1", "universe.query.where", doc)
    assert (checked.result_type, checked.diagnostics) == ("bool", [])


# --- type messages a person reads -------------------------------------------------------------------


def test_a_where_that_is_not_true_or_false_says_how_to_make_it_a_condition():
    checked = check_text("px.close", "universe.query.where", _document())
    assert [(d.code, d.message, d.span) for d in checked.diagnostics] == [(
        "type_mismatch", ("A condition must be true or false, but this gives a number. Compare it with a value, "
                          "for example by adding >= and a number."), (0, 8))]
    checked = check_text('"A"', "universe.query.where", _document())
    assert [d.message for d in checked.diagnostics] == [
        ("A condition must be true or false, but this gives text. Compare it with a value, for example by adding "
         "== and text in double quotes.")]


def test_a_limit_that_is_not_a_number_names_what_it_gives():
    checked = check_text("true", "universe.query.limit", _document())
    assert [(d.code, d.path, d.message, d.span) for d in checked.diagnostics] == [(
        "type_mismatch", "universe.query.limit",
        "This must be a number, but it gives true or false. Change it to something that gives a number.", (0, 4))]


def test_an_ordering_comparison_names_the_side_that_is_not_a_number():
    def message(text: str) -> str:
        return check_text(text, "universe.query.where", _document()).diagnostics[0].message

    assert message("px.close >= true") == ("The comparison >= works on two numbers, but the right side is true or "
                                           "false. Use a number there.")
    assert message('"a" < px.close') == ("The comparison < works on two numbers, but the left side is text. Use a "
                                         "number there.")
    assert message('true > "a"') == ("The comparison > works on two numbers, but the left side is true or false and "
                                     "the right side is text. Use numbers there.")
    assert message("true <= false") == ("The comparison <= works on two numbers, but both sides are true or false. "
                                        "Use numbers there.")


def test_an_equality_of_two_kinds_of_value_names_both_sides():
    checked = check_text('px.close == "a"', "universe.query.where", _document())
    assert [(d.code, d.message) for d in checked.diagnostics] == [(
        "type_mismatch", ("The comparison == needs the same kind of value on both sides, but the left side is a "
                          "number and the right side is text. Make both sides the same kind."))]


def test_a_name_that_is_not_a_field_says_how_to_write_one():
    d = refused("nope > 1")
    assert (d.code, d.message, d.span) == ("unknown_name", (
        "nope is not a field or a function. Write a field with its table name, such as px.close, or a parameter "
        "with param., such as param.n."), (0, 4))


def test_no_message_a_person_reads_carries_a_backtick():
    for text in ("fd.close > 1", "px.open < row.close", "close > 1", "px.pivot > 1", "nope > 1", "px.close",
                 'px.close == "a"', "px.close >= true"):
        diagnostics = check_text(text, "universe.query.where", _document()).diagnostics
        assert diagnostics and all("`" not in d.message for d in diagnostics), text
