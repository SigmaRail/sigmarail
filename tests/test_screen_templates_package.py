"""The built-in screen templates ship as SigmaRail package data and all load (#991, ADR 0029)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from sigmarail.features import screen_templates
from sigmarail.features.template_catalog import list_templates

ROOT = Path(__file__).resolve().parents[1]


def test_the_28_version_3_template_bodies_ship_inside_the_sigmarail_package():
    # The 7 retired version 2 bodies sit apart, read by nothing, until stage 4 (#1144) deletes them.
    ids = screen_templates.list_template_ids()
    assert len(ids) == 28
    assert not set(ids) & set(RETIRED)
    assert screen_templates.templates_dir() == ROOT / "src" / "sigmarail" / "templates" / "screens"
    assert not (ROOT / "studio" / "screens" / "templates").exists(), "the retired Studio copy is gone"
    package_data = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]
    assert "templates/screens/*.json" in package_data["sigmarail"], "installed images carry the JSON"


def test_every_template_body_loads():
    for tid in screen_templates.list_template_ids():
        body = screen_templates.load_template_json(tid)
        assert isinstance(body, dict) and body, tid


def test_the_catalog_serves_a_body_for_every_template():
    """What the backend's template list and GetSigmaRailTemplate read (#624)."""
    bodies = {r["id"]: r["body"] for r in list_templates(kind="screener", include_body=True)}
    for tid in screen_templates.list_template_ids():
        assert bodies.get(tid), f"{tid} has no body in the catalog"
    assert bodies["minervini_trend_template"], "the MVP Universe's screen (#267)"


# The one served id without a body: its definition was never written, and its description reads
# SF1 growth fields that ADR 0071 rule 5 holds out. It stays listed as it was served until the
# owner removes it or its definition is written after #983 (#991).
NO_BODY = {"julian_komar_growth_leaders"}
NO_BODY_ALIASES = {"komar_growth"}


def test_every_catalog_id_and_alias_has_a_non_empty_body():
    """#991: no listed id, catalog entry or alias resolves to an empty body ("the screen has no query").

    The listing without bodies names the same ids as the one with them; ``get_template`` finds a
    body for each id and each alias of a served id. An alias of a retired screen is not served.
    """
    from sigmarail.features import template_catalog as tc

    listed = {r["id"] for r in tc.list_templates(kind="screener")}
    with_body = {r["id"] for r in tc.list_templates(kind="screener", include_body=True)}
    assert listed == with_body
    assert {tid for tid in with_body if not tc.get_template(tid)["body"]} == NO_BODY
    served_aliases = {a for a, target in tc._ALIASES.items() if target in listed}
    assert set(tc._ALIASES) - served_aliases == {"fair_value", "dividends"}
    for tid in sorted((listed | served_aliases) - NO_BODY - NO_BODY_ALIASES):
        assert tc.get_template(tid)["body"], f"{tid} has an empty body"
    for alias in ("fair_value", "dividends"):
        with pytest.raises(ValueError):
            tc.get_template(alias)


def test_the_one_template_without_a_definition_stays_listed_as_it_was_served():
    from sigmarail.features import template_catalog as tc

    rows = {r["id"]: r for r in tc.list_templates(kind="screener")}
    assert rows["julian_komar_growth_leaders"]["status"] == "active"
    for name in ("julian_komar_growth_leaders", "komar_growth"):
        record = tc.get_template(name)
        assert record["id"] == "julian_komar_growth_leaders" and record["body"] == {}


def test_julian_komar_is_its_own_preset_and_its_older_names_serve_the_same_screen():
    from sigmarail.features import template_catalog as tc

    komar = tc.get_template("julian_komar")
    assert komar["id"] == "julian_komar" and komar["body"]["where"]
    assert tc.get_template("komar")["id"] == "julian_komar"
    # Served as its own list row before #991 and still is; it carries the same filters.
    best = tc.get_template("julian_komar_best_winners")
    assert best["id"] == "julian_komar_best_winners" and best["body"] == komar["body"]
    listed = {r["id"] for r in tc.list_templates(kind="screener")}
    assert {"julian_komar", "julian_komar_best_winners", "julian_komar_growth_leaders"} <= listed
    # 43 rows were served before #991; 13 are retired (ADR 0113 rule 4).
    assert len(listed) == 30


# Built-in screens are version 3 (ADR 0113 rule 4, #1142). The golden file holds the converter's
# answer for each old version 1 or 2 body, written before the bodies were replaced.
# #1198 redefined minervini_trend_template; its entry is the screen as redefined.
GOLDEN = json.loads((ROOT / "tests" / "fixtures" / "builtin_screens_v3.json").read_text(encoding="utf-8"))

# The 13 that don't convert, with the converter's code: listed nowhere; stage 4 (#1144) deletes them.
RETIRED = {
    "affordable_growth_compounders": "not_joined",
    "canslim": "not_point_in_time",
    "capex_disciplined": "not_point_in_time",
    "capex_mrt_art_disagree": "not_point_in_time",
    "capex_reinvesting": "not_point_in_time",
    "dividend_growth_compounders": "not_joined",
    "fair_value_discount_compounders": "not_joined",
    "garp_minervini_forecast_template": "not_point_in_time",
    "insider_cluster_buy": "not_point_in_time",
    "minervini_fundamental_growth": "not_joined",
    "piotroski_undervalued_compounders": "not_joined",
    "strong_growth_technical_setups": "not_joined",
    "vcp_tight": "basis_mismatch",
}


def test_the_golden_file_refuses_exactly_the_13_retired_templates():
    assert len(GOLDEN) == 42
    refused = {tid: answer["code"] for tid, answer in GOLDEN.items() if not answer["usable"]}
    assert refused == RETIRED


def test_every_listed_template_body_is_the_converters_version_3_query():
    from sigmarail.universe_v3 import compile_universe_query

    served = {r["id"]: r["body"] for r in list_templates(kind="screener", include_body=True) if r["body"]}
    assert set(served) == {tid for tid, answer in GOLDEN.items() if answer["usable"]}
    assert len(served) == 29
    for tid, body in served.items():
        expected = GOLDEN[tid]["query"]
        assert body == expected, tid
        assert list(body["fields"]) == list(expected["fields"]), f"{tid}: column order"
        compile_universe_query(body, "2026-12-10")  # it checks as a version 3 query


def test_the_retired_templates_are_listed_nowhere_and_not_served():
    from sigmarail.features import template_catalog as tc

    listed = {r["id"] for r in tc.list_templates(kind="screener")}
    assert not listed & set(RETIRED)
    for tid in sorted(set(RETIRED) - set(tc._ALIASES)):
        with pytest.raises(ValueError):
            tc.get_template(tid)
    # The short id "canslim" always named the CANSLIM JSON screen, which converts.
    assert tc.get_template("canslim")["id"] == "canslim_template"


def test_minervini_trend_template_is_served_as_its_version_3_query():
    from sigmarail.features.template_catalog import get_template

    body = get_template("minervini_trend_template")["body"]
    assert body["type"] == "query" and body["version"] == 3 and body["from"] == "screener"
    assert body["limit"] == {"type": "lit", "value": 50}
    assert body["order_by"][-1] == {"expr": {"type": "ref", "ns": "row", "field": "ticker"}, "direction": "asc"}


def test_the_served_why_is_true_of_the_screen_it_describes():
    """#1142 review: the designer's sentences replace text the queries no longer bear out."""
    why = {t["id"]: t.get("why") for t in list_templates()}
    assert why["canslim_template"] == (
        "Finds the growth leaders CANSLIM looks for: earnings and sales growing, and a price "
        "outrunning most stocks. It doesn't check the market's direction."
    )
    assert why["julian_komar_growth_leaders"] == (
        "Planned as Julian Komar Best Winners with growth conditions added. Until they are written, "
        "use Julian Komar Best Winners."
    )
    assert why["composite_alpha_breakout"] == (
        "Kept so strategies that already use it still run. No other built-in screen compares the "
        "day's volume with its 20-day average."
    )


def test_minervini_trend_template_asks_the_books_eight_criteria():
    """#1198: price, average stack, 52-week range, relative strength, plus the volume floor."""
    from sigmarail.features.template_catalog import get_template

    def row(field):
        return {"type": "ref", "ns": "row", "field": field}

    def lit(value):
        return {"type": "lit", "value": value}

    def cmp(op, left, right):
        return {"type": op, "left": left, "right": right}

    def times(field, factor):
        return {"type": "mul", "left": row(field), "right": lit(factor)}

    served = get_template("minervini_trend_template")
    body = served["body"]
    assert body["where"] == {
        "type": "all",
        "items": [
            cmp("gt", row("close"), row("sma50d")),
            cmp("gt", row("close"), row("sma150d")),
            cmp("gt", row("close"), row("sma200d")),
            cmp("gt", row("sma50d"), row("sma150d")),
            cmp("gt", row("sma50d"), row("sma200d")),
            cmp("gt", row("sma150d"), row("sma200d")),
            cmp("eq", row("sma200d_rising_30d"), lit(True)),
            cmp("gte", row("close"), times("high_52w", 0.75)),
            cmp("gte", row("close"), times("low_52w", 1.25)),
            cmp("gte", row("rs_rating"), lit(70)),
            cmp("gte", row("avg_vol_50d"), lit(100000)),
        ],
    }
    assert list(body["fields"]) == [
        "ticker", "close", "high", "sma50d", "sma150d", "sma200d", "sma200d_rising_30d", "high_52w",
        "low_52w", "avg_vol_50d", "rs_rating", "technical_rating", "minervini_score", "overall_score",
        "classification",
    ]
    assert served["description"] == (
        "Price above the 50-, 150- and 200-day averages, stacked in that order, with the 200-day rising "
        "over 30 days; price within 25% of the 52-week high and at least 25% above the 52-week low; "
        "relative strength rating at least 70; average volume at least 100,000 shares."
    )
