"""History functions over each ticker's own sessions (ADR 0039)."""

import pytest
from sigmarail_spec.lang import (
    MAX_HISTORY_SESSIONS,
    FieldCatalog,
    FieldSpec,
    check_expr,
    check_query,
    history_lookback,
    parse_expr,
    parse_query,
)

CATALOG = FieldCatalog([
    FieldSpec("row", "ticker", "string"), FieldSpec("row", "sector", "string"),
    FieldSpec("row", "highadj", "number", "total_return"), FieldSpec("row", "close", "number", "split_adjusted"),
    FieldSpec("row", "sma50d", "number", "split_adjusted"), FieldSpec("row", "closeunadj", "number", "raw"),
    FieldSpec("row", "rs_rating", "number"), FieldSpec("row", "breakout_signal", "bool"),
    FieldSpec("param", "n", "number"), FieldSpec("param", "label", "string"),
])


def ref(field, ns="row"):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


ABOVE = {"type": "gt", "left": ref("close"), "right": ref("sma50d")}
LAG = {"type": "lag", "of": ref("close"), "sessions": lit(1)}
WINDOW = {"type": "window", "fn": "max", "of": ref("highadj"), "sessions": lit(20)}
COUNT = {"type": "count", "when": ABOVE, "sessions": lit(3)}
SINCE = {"type": "since", "when": ref("breakout_signal"), "sessions": lit(10)}
VALUE_AT = {"type": "value_at", "when": ref("breakout_signal"), "of": ref("highadj"), "sessions": lit(10)}
NODES = [LAG, WINDOW, COUNT, SINCE, VALUE_AT]


def codes(diags):
    return sorted({d.code for d in diags})


def check(data, backend="sql"):
    return check_expr(parse_expr(data), CATALOG, namespaces={"row", "param"}, backend=backend)


def typed(data):
    from sigmarail_spec.lang import CheckContext
    return parse_expr(data).check(CheckContext(CATALOG, frozenset({"row", "param"}), "sql"))


def query(**over):
    q = {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker")}}
    q.update(over)
    return parse_query(q)


@pytest.mark.parametrize("node", NODES, ids=lambda n: n["type"])
def test_each_node_round_trips_and_checks(node):
    expr = parse_expr(node)
    assert expr.model_dump(mode="json") == node
    assert check(node) == []


def test_result_types_and_bases_follow_adr_0039():
    assert (typed(LAG).type, typed(LAG).basis) == ("number", "split_adjusted")
    assert (typed(WINDOW).type, typed(WINDOW).basis) == ("number", "total_return")
    assert (typed(VALUE_AT).type, typed(VALUE_AT).basis) == ("number", "total_return")
    assert (typed(COUNT).type, typed(COUNT).basis) == ("number", "none")
    assert (typed(SINCE).type, typed(SINCE).basis) == ("number", "none")
    assert typed({"type": "lag", "of": ABOVE, "sessions": lit(1)}).type == "bool"
    # std is in the units of its input, so it keeps the input's basis.
    assert typed({"type": "window", "fn": "std", "of": ref("close"), "sessions": lit(5)}).basis == "split_adjusted"


def test_history_is_allowed_in_query_fields_where_and_order_by():
    crossover = {"type": "all", "items": [
        {"type": "gt", "left": ref("close"), "right": ref("sma50d")},
        {"type": "lte", "left": LAG, "right": {"type": "lag", "of": ref("sma50d"), "sessions": lit(1)}},
    ]}
    q = query(fields={"ticker": ref("ticker"), "hi20": WINDOW, "streak": COUNT},
              where=crossover, order_by=[{"expr": SINCE, "direction": "asc"}])
    assert check_query(q, CATALOG) == []


@pytest.mark.parametrize("node", NODES, ids=lambda n: n["type"])
def test_history_is_sql_only_so_rules_read_the_field(node):
    assert codes(check(node, backend="python")) == ["history_sql_only"]


@pytest.mark.parametrize(("sessions", "code"), [
    (lit(0), "sessions_out_of_range"),
    (lit(MAX_HISTORY_SESSIONS + 1), "sessions_out_of_range"),
    (lit(2.5), "sessions_out_of_range"),
    (lit(True), "sessions_out_of_range"),
    (ref("rs_rating"), "sessions_not_constant"),
    ({"type": "add", "left": lit(1), "right": lit(2)}, "sessions_not_constant"),
    (ref("label", "param"), "type_mismatch"),
    (ref("missing", "param"), "unknown_field"),
])
def test_sessions_is_a_whole_number_literal_or_a_parameter(sessions, code):
    assert codes(check({**WINDOW, "sessions": sessions})) == [code]


def test_sessions_bounds_and_parameters_are_accepted():
    assert check({**WINDOW, "sessions": lit(1)}) == []
    assert check({**WINDOW, "sessions": lit(MAX_HISTORY_SESSIONS)}) == []
    assert check({**WINDOW, "sessions": lit(20.0)}) == []
    assert check({**WINDOW, "sessions": ref("n", "param")}) == []


def test_nested_lookback_is_capped_at_504_sessions():
    inner = {"type": "lag", "of": ref("close"), "sessions": lit(300)}
    ok = {"type": "window", "fn": "mean", "of": inner, "sessions": lit(204)}
    too_long = {"type": "window", "fn": "mean", "of": inner, "sessions": lit(205)}
    assert check(ok) == []
    assert codes(check(too_long)) == ["history_too_long"]
    # Reported once, at the node that first goes past the cap.
    outer = {"type": "lag", "of": too_long, "sessions": lit(1)}
    assert [d.path for d in check(outer)] == ["of"]
    assert history_lookback(parse_expr(ok), lambda r: 1) == 504


def test_raw_prices_cannot_be_history_inputs():
    # ADR 0049: a raw price carried across sessions is rejected.
    for of in (ref("closeunadj"), {"type": "sub", "left": ref("closeunadj"), "right": lit(1)}):
        assert codes(check({"type": "window", "fn": "max", "of": of, "sessions": lit(5)})) == ["raw_history_input"]
    assert codes(check({"type": "lag", "of": ref("closeunadj"), "sessions": lit(5)})) == ["raw_history_input"]
    assert codes(check({**VALUE_AT, "of": ref("closeunadj")})) == ["raw_history_input"]
    # A nested history node checks its own inputs: the lag is rejected.
    nested = {"type": "count", "when": {"type": "gt", "left": ref("closeunadj"), "right": {
        "type": "lag", "of": ref("closeunadj"), "sessions": lit(1)}}, "sessions": lit(5)}
    assert [(d.code, d.path) for d in check(nested)] == [("raw_history_input", "when.right.of")]
    # Anything that still yields the raw price is rejected, however it is wrapped.
    above_5 = {"type": "gt", "left": ref("closeunadj"), "right": lit(5)}
    for of in ({"type": "if", "when": above_5, "then": ref("closeunadj"), "otherwise": lit(0)},
               {"type": "abs", "arg": ref("closeunadj")}):
        assert [(d.code, d.path) for d in check({**WINDOW, "of": of})] == [("raw_history_input", "of")]
    # Raw mixed with an adjusted field is a basis mismatch, inside or outside history.
    assert codes(check({**WINDOW, "of": {"type": "div", "left": ref("closeunadj"), "right": ref("close")}})) == [
        "basis_mismatch"]
    assert codes(check({**COUNT, "when": {"type": "gt", "left": ref("closeunadj"), "right": ref("close")}})) == [
        "basis_mismatch"]


def test_raw_prices_compared_within_a_session_can_be_history_inputs():
    # ADR 0049: a comparison or a same-basis ratio has no basis, so a split can't mix it.
    at_least_5 = {"type": "gte", "left": ref("closeunadj"), "right": lit(5)}
    assert check({"type": "count", "when": at_least_5, "sessions": lit(20)}) == []
    assert check({"type": "since", "when": {"type": "lt", "left": ref("closeunadj"), "right": lit(1)},
                  "sessions": lit(30)}) == []
    # A $1 fall as a share of the traded price: raw over raw has no basis.
    dollar_share = {"type": "div", "left": {"type": "sub", "left": ref("closeunadj"), "right": lit(1)},
                    "right": ref("closeunadj")}
    assert check({"type": "window", "fn": "mean", "of": dollar_share, "sessions": lit(10)}) == []
    assert check({**VALUE_AT, "when": at_least_5}) == []


def test_inputs_must_have_the_right_types():
    assert codes(check({**COUNT, "when": ref("close")})) == ["type_mismatch"]
    assert codes(check({**WINDOW, "of": ABOVE})) == ["type_mismatch"]
    assert codes(check({**VALUE_AT, "when": ref("rs_rating")})) == ["type_mismatch"]


def test_history_of_a_rank_is_rejected_but_rank_of_history_is_not():
    rank = {"type": "rank", "of": ref("rs_rating"), "direction": "desc"}
    assert codes(check({**WINDOW, "of": rank})) == ["history_of_rank"]
    assert check({"type": "rank", "of": WINDOW, "direction": "desc"}) == []


def test_unknown_window_function_is_a_shape_error():
    with pytest.raises(ValueError):
        parse_expr({**WINDOW, "fn": "median"})


def test_history_nodes_describe_themselves():
    assert parse_expr(LAG).describe() == "close 1 sessions ago"
    assert parse_expr(WINDOW).describe() == "the highest of highadj over the last 20 sessions"
    assert parse_expr(COUNT).describe() == "the number of the last 3 sessions where close is above sma50d"
    assert parse_expr(SINCE).describe() == "sessions since breakout_signal was last true, within 10"
    assert parse_expr(VALUE_AT).describe() == "highadj on the latest of the last 10 sessions where breakout_signal"
    assert parse_expr({**WINDOW, "fn": "mean", "sessions": ref("n", "param")}).describe() == (
        "the average of highadj over the last parameter n sessions")


def test_history_cannot_be_evaluated_in_python():
    from sigmarail_spec.lang import EvaluationError, evaluate
    with pytest.raises(EvaluationError):
        evaluate(parse_expr(WINDOW), {("row", "highadj"): 1.0})
