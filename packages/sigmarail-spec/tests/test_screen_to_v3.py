"""A Screens screen as a version 3 Universe query (ADR 0071 rule 7, #624).

Ported from Studio's ``screenToV3Query`` tests, plus the field and place of each refusal.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sigmarail_spec.screen_to_v3 import screen_to_v3_query


def col(name):
    return {"type": "col", "name": name}


def lit(value):
    return {"type": "lit", "value": value}


def ref(field):
    return {"type": "ref", "ns": "row", "field": field}


HIGH_RS = {
    "version": 1,
    "from": "daily_screener",
    "select": ["ticker", "rs_rating", "close", "not_a_v3_field"],
    "where": {"type": "all", "items": [
        {"type": "gte", "left": col("rs_rating"), "right": lit(90)},
        {"type": "gte", "left": col("close"), "right": lit(5)},
    ]},
    "order_by": [{"field": "rs_rating", "direction": "desc"}],
    "limit_per_day": 50,
}


def test_keeps_the_screens_where_order_by_and_limit_as_the_universe_query():
    assert screen_to_v3_query(HIGH_RS) == {"usable": True, "query": {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker"), "rs_rating": ref("rs_rating"), "close": ref("close")},
        "where": {"type": "all", "items": [
            {"type": "gte", "left": ref("rs_rating"), "right": lit(90)},
            {"type": "gte", "left": ref("close"), "right": lit(5)},
        ]},
        # Screens breaks ties by ticker; the query says so.
        "order_by": [{"expr": ref("rs_rating"), "direction": "desc"}, {"expr": ref("ticker"), "direction": "asc"}],
        "limit": lit(50),
    }}


def test_maps_not_any_neq_and_arithmetic_chains_onto_version_3_nodes():
    out = screen_to_v3_query({
        "from": "daily_screener", "select": ["ticker"],
        "where": {"type": "any", "items": [
            {"type": "not", "item": {"type": "lt", "left": col("close"), "right": col("sma50d")}},
            {"type": "neq", "left": col("close"), "right": lit(0)},
            {"type": "gt",
             "left": {"type": "formula", "op": "-", "args": [col("close"), col("sma200d"), lit(1)]},
             "right": {"type": "formula", "op": "*", "args": [col("sma200d"), lit(0.1)]}},
        ]},
        "order_by": [{"expr": {"type": "formula", "op": "/", "args": [col("close"), col("sma50d")]}, "direction": "asc"}],
    })
    assert out["usable"], out
    q = out["query"]
    assert q["where"] == {"type": "any", "items": [
        {"type": "not", "item": {"type": "lt", "left": ref("close"), "right": ref("sma50d")}},
        {"type": "not", "item": {"type": "eq", "left": ref("close"), "right": lit(0)}},
        {"type": "gt",
         "left": {"type": "sub", "left": {"type": "sub", "left": ref("close"), "right": ref("sma200d")}, "right": lit(1)},
         "right": {"type": "mul", "left": ref("sma200d"), "right": lit(0.1)}},
    ]}
    assert q["order_by"][0] == {"expr": {"type": "div", "left": ref("close"), "right": ref("sma50d")}, "direction": "asc"}
    assert q["limit"] is None


def test_an_empty_screen_has_no_where():
    out = screen_to_v3_query({"from": "daily_screener", "select": ["ticker"], "where": {"type": "all", "items": []}})
    assert out["usable"] and out["query"]["where"] is None


def test_a_node_version_3_lacks_is_refused_with_its_place():
    where = {"type": "all", "items": [
        {"type": "gte", "left": col("close"), "right": lit(5)},
        {"type": "between", "left": col("close"), "low": lit(1), "high": lit(2)},
    ]}
    out = screen_to_v3_query({**HIGH_RS, "where": where})
    assert out == {"usable": False, "code": "no_v3_form", "field": "close", "place": "filter 2",
                   "reason": "Its filter “Close, split-adjusted” uses the condition “between”, which a strategy "
                             "can't express."}


def test_an_unknown_field_names_the_field_and_its_place():
    out = screen_to_v3_query({**HIGH_RS, "where": {"type": "gt", "left": col("legacy_score"), "right": lit(1)}})
    assert (out["code"], out["field"], out["place"]) == ("unknown_field", "legacy_score", "filter 1")
    assert out["reason"] == "Its filter uses “legacy_score”, a field a strategy can't read."
    order = [{"field": "rs_rating", "direction": "desc"}, {"field": "mrt_roe", "direction": "desc"}]
    out = screen_to_v3_query({**HIGH_RS, "order_by": order})
    assert (out["field"], out["place"]) == ("mrt_roe", "second sort key")


def test_a_check_failure_after_conversion_names_its_place():
    where = {"type": "all", "items": [
        {"type": "gte", "left": col("close"), "right": lit(5)},
        {"type": "gt", "left": col("close"), "right": col("closeadj")},
    ]}
    out = screen_to_v3_query({**HIGH_RS, "where": where})
    assert (out["usable"], out["code"], out["place"]) == (False, "basis_mismatch", "filter 2")


def test_an_any_holding_an_empty_all_is_always_true():
    where = {"type": "all", "items": [{"type": "gte", "left": col("close"), "right": lit(5)},
                                      {"type": "any", "items": [{"type": "all", "items": []},
                                                                {"type": "gt", "left": col("close"), "right": lit(9)}]}]}
    out = screen_to_v3_query({**HIGH_RS, "where": where})
    assert out["usable"] and out["query"]["where"] == {"type": "all", "items": [
        {"type": "gte", "left": ref("close"), "right": lit(5)}]}


def test_a_check_failure_names_the_field_at_its_path():
    where = {"type": "all", "items": [
        {"type": "gte", "left": col("rs_rating"), "right": lit(5)},
        {"type": "gt", "left": col("closeadj"), "right": col("close")},
    ]}
    out = screen_to_v3_query({**HIGH_RS, "where": where})
    assert (out["code"], out["field"], out["place"]) == ("basis_mismatch", "closeadj", "filter 2")


def test_refuses_an_empty_any_group_which_screens_refuses_too():
    where = {"type": "all", "items": [{"type": "gte", "left": col("close"), "right": lit(5)}, {"type": "any", "items": []}]}
    out = screen_to_v3_query({**HIGH_RS, "where": where})
    assert out["code"] == "empty_any"
    assert out["reason"] == "It has an empty “any” group, which Screens can't run either."


def test_a_bad_node_inside_a_group_is_refused_not_dropped():
    where = {"type": "all", "items": [{"type": "gte", "left": col("close"), "right": lit(5)},
                                      {"type": "gt", "left": {"type": "col", "name": "close", "offset": 1}, "right": lit(1)}]}
    out = screen_to_v3_query({**HIGH_RS, "where": where})
    assert (out["usable"], out["place"], out["field"]) == (False, "filter 2", "close")


def test_refuses_parts_that_change_membership_but_have_no_version_3_place():
    out = screen_to_v3_query({**HIGH_RS, "post_where": {"type": "gt", "left": col("close"), "right": lit(1)}})
    assert out["reason"] == ("It uses a filter applied after ranking, which a strategy's Universe "
                             "can't express.")
    assert not screen_to_v3_query({**HIGH_RS, "computed": {"ratio": {}}})["usable"]
    assert screen_to_v3_query({**HIGH_RS, "post_where": None, "computed": {}})["usable"]


def test_refuses_another_source_and_a_non_integer_limit():
    assert screen_to_v3_query({**HIGH_RS, "from": "fundamentals"})["code"] == "other_source"
    out = screen_to_v3_query({**HIGH_RS, "limit_per_day": 2.5})
    assert (out["code"], out["place"]) == ("bad_limit", "the limit")
    assert out["reason"] == "Its limit “2.5” is not a whole number of stocks."


def test_sibling_fields_convert():
    where = {"type": "eq", "left": col("stage_primary"), "right": lit("2")}
    assert screen_to_v3_query({**HIGH_RS, "where": where})["usable"]


def test_a_flag_compared_with_1_or_0_compares_with_true_or_false():
    where = {"type": "all", "items": [{"type": "eq", "left": col("price_above_sma50d"), "right": lit(1)},
                                      {"type": "neq", "left": lit(0), "right": col("breakout_signal")}]}
    out = screen_to_v3_query({**HIGH_RS, "where": where})
    assert out["usable"], out
    assert out["query"]["where"]["items"] == [
        {"type": "eq", "left": ref("price_above_sma50d"), "right": lit(True)},
        {"type": "not", "item": {"type": "eq", "left": lit(False), "right": ref("breakout_signal")}},
    ]
    other = {"type": "eq", "left": col("rs_rating"), "right": lit(1)}
    assert screen_to_v3_query({**HIGH_RS, "where": other})["query"]["where"]["right"] == lit(1)


def test_no_screen_is_not_usable():
    assert screen_to_v3_query({})["code"] == "no_query"
    assert screen_to_v3_query(None)["code"] == "no_query"


def test_the_screeners_own_spine_is_not_a_custom_one():
    assert screen_to_v3_query({**HIGH_RS, "spine": "screener_price_tech_daily"})["usable"]
    assert screen_to_v3_query({**HIGH_RS, "spine": "daily_fundamentals"})["reason"] == (
        "It uses a base table other than the daily screener's, which a strategy's Universe can't express.")
    assert screen_to_v3_query({**HIGH_RS, "where": None, "where_sql": "close > 5"})["code"] == "unsupported_part"


TEMPLATES = Path(__file__).resolve().parents[3] / "src" / "sigmarail" / "templates" / "screens"


@pytest.mark.skipif(not TEMPLATES.is_dir(), reason="outside the SigmaRail repository")
@pytest.mark.parametrize("path", sorted(TEMPLATES.glob("*.json")) if TEMPLATES.is_dir() else [], ids=lambda p: p.stem)
def test_every_packaged_template_converts_or_names_a_field_and_place(path):
    """#624: a built-in template is never refused for its format; a refusal names where it is."""
    out = screen_to_v3_query(json.loads(path.read_text(encoding="utf-8")))
    if not out["usable"]:
        assert out["code"] in {"not_point_in_time", "not_joined"}, out
        assert out["place"] and out["field"], out


def test_a_held_out_column_says_why_not_that_it_is_missing():
    out = screen_to_v3_query({**HIGH_RS, "where": {"type": "gte", "left": col("mrt_roe"), "right": lit(0.2)}})
    assert (out["code"], out["field"], out["place"]) == ("not_point_in_time", "mrt_roe", "filter 1")
    assert out["reason"] == ("Its filter “Return on equity, trailing 12 months, restated” comes from restated "
                             "company figures, which show values that were not known on that date, so a backtest "
                             "could see the future.")


def test_the_as_reported_figures_and_the_ratings_convert():
    """ADR 0105 and 0106 (#983): filed figures and the ratings built on them are point in time."""
    for name in ("arq_revenue_growth_yoy", "high_growth_momentum_rating", "overall_score"):
        out = screen_to_v3_query({**HIGH_RS, "where": {"type": "gte", "left": col(name), "right": lit(0.25)}})
        assert out["usable"], (name, out)


def test_a_forecast_column_says_rule_6():
    out = screen_to_v3_query({**HIGH_RS, "where": {"type": "gt", "left": col("growth_rate_pct"), "right": lit(10)}})
    assert (out["code"], out["field"]) == ("not_joined", "growth_rate_pct")
    assert out["reason"] == ("Its filter “Estimated annual fundamental growth rate percentage” comes from a "
                             "forecast model, and a strategy can't yet say which model to use.")


def test_a_name_nobody_has_is_still_unknown():
    out = screen_to_v3_query({**HIGH_RS, "where": {"type": "gt", "left": col("no_such_column"), "right": lit(1)}})
    assert out["code"] == "unknown_field"


def test_the_insider_cluster_flag_is_not_point_in_time():
    out = screen_to_v3_query({**HIGH_RS, "where": {"type": "eq", "left": col("insider_cluster_buy_flag"), "right": lit(1)}})
    assert (out["code"], out["field"]) == ("not_point_in_time", "insider_cluster_buy_flag")
    assert out["reason"] == ("Its filter “Insider cluster buying” isn't known to use only what was public by "
                             "that day's close, so a backtest could see the future.")


def test_refuses_a_sort_direction_that_is_neither_asc_nor_desc():
    out = screen_to_v3_query({**HIGH_RS, "order_by": [{"field": "rs_rating", "direction": "sideways"}]})
    assert (out["code"], out["place"]) == ("bad_direction", "first sort key")
    assert screen_to_v3_query({**HIGH_RS, "order_by": [{"field": "rs_rating", "direction": "ASC"}]})["usable"]


def test_refuses_a_version_that_is_not_1_or_2():
    assert screen_to_v3_query({**HIGH_RS, "version": 3})["code"] == "unknown_version"
    assert screen_to_v3_query({**HIGH_RS, "version": 2})["usable"]
    assert screen_to_v3_query({k: v for k, v in HIGH_RS.items() if k != "version"})["usable"]


def test_a_refused_field_reads_for_a_person_with_the_name_and_place_beside_it():
    """#624 design check: the sentence has no column name, issue number or position."""
    out = screen_to_v3_query({**HIGH_RS, "order_by": [{"field": "rs_rating"}, {"field": "mrq_revenue"}]})
    assert out["reason"].startswith("Its sort “Revenue, quarter, restated” comes from restated company figures")
    assert (out["field"], out["place"]) == ("mrq_revenue", "second sort key")
    for text in ("mrq_revenue", "#", "SF1", "(", "version 3"):
        assert text not in out["reason"]


def test_every_refusal_is_a_sentence_for_a_person():
    """#624 design check: no column name, position in brackets, table name or “version 3”."""
    cases = [
        {"where": {"type": "between", "left": col("close"), "right": lit(1)}},
        {"where": {"type": "gt", "left": {**col("close"), "offset": 5}, "right": lit(1)}},
        {"where": {"type": "gt", "left": {"type": "formula", "op": "%", "args": [col("close"), lit(2)]}, "right": lit(1)}},
        {"where": {"type": "gt", "left": col("closeadj"), "right": col("close")}},
        {"where": {"type": "gt", "left": col("sector"), "right": lit(1)}},
        {"where": {"type": "any", "items": []}},
        {"where": {"type": "not", "item": {"type": "all", "items": []}}},
        {"where": {"type": "gt", "left": col("mrt_roe"), "right": lit(1)}},
        {"where": {"type": "eq", "left": col("is_bull_market"), "right": lit(True)}},
        {"where": {"type": "gt", "left": col("growth_rate_pct"), "right": lit(1)}},
        {"order_by": [{"field": "rs_rating", "direction": "sideways"}]},
        {"order_by": [{"direction": "asc"}]},
        {"limit_per_day": 2.5}, {"version": 7}, {"from": "weekly"}, {"post_where": {"type": "gt"}},
        {"spine": "daily_fundamentals"},
    ]
    for case in cases:
        out = screen_to_v3_query({**HIGH_RS, **case})
        reason = out["reason"]
        assert not out["usable"] and reason[0].isupper() and reason.endswith(".") and not reason.endswith(".."), reason
        for text in ("version 3", "(filter", "sort key)", "_", "#", "SF1", "row."):
            assert text not in reason, reason
    out = screen_to_v3_query({**HIGH_RS, "where": {"type": "gt", "left": col("closeadj"), "right": col("close")}})
    assert out["reason"].startswith("Its filter “Close, adjusted for splits and dividends” mixes prices on different")


def test_computed_columns_and_offsets_are_not_carried_over_rather_than_inexpressible():
    out = screen_to_v3_query({**HIGH_RS, "computed": [{"alias": "x"}]})
    assert out["reason"] == "It uses computed columns, which can't be carried over automatically yet."
    out = screen_to_v3_query({**HIGH_RS, "computed": [{"alias": "x"}], "post_where": {"type": "gt"}})
    assert out["reason"] == ("It uses a filter applied after ranking, which a strategy's Universe can't express; "
                             "and computed columns, which can't be carried over automatically yet.")
    out = screen_to_v3_query({**HIGH_RS, "where": {"type": "gt", "left": {**col("close"), "offset": 5}, "right": lit(1)}})
    assert out["reason"] == ("Its filter “Close, split-adjusted” reads an earlier day's value, which can't be "
                             "carried over automatically yet.")
