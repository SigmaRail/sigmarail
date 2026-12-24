"""Check refuses a Universe query that looks back over past sessions and also reads a field of
Fundamentals, Ratings, Stage analysis or Ownership (ADR 0080 rule 5, #1360)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sigmarail_spec.document import parse_document, validate_document
from sigmarail_spec.edits import diagnose
from sigmarail_spec.lang import check_query, parse_query, screener_catalog, screener_field_tables

CODE = "unsupported_look_back"
EXAMPLE = Path(__file__).parents[1] / "examples/v3/spy-buy-and-hold.json"

# One field of each kind, with its table and its served title.
FIELDS = {
    "arq_de": ("screener_fundamentals_daily", "Debt to equity, quarter as reported (ratio)"),
    "accumulation_distribution_rating": (
        "screener_ratings_daily", "Accumulation/distribution rating (score 1-99)"),
    "days_in_stage": ("screener_stage_weekly_daily", "Weeks in the current stage, older field (weeks)"),
    "insider_net_buy_value_90d": (
        "screener_ownership_daily", "Insider open-market buying minus selling, last 90 days (USD)"),
}


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def above(left: dict, right: dict) -> dict:
    return {"type": "gt", "left": left, "right": right}


def lag(of: dict) -> dict:
    return {"type": "lag", "of": of, "sessions": lit(5)}


LOOKS_BACK = above(ref("marketcap"), lag(ref("marketcap")))


def strategy(where: dict = LOOKS_BACK, fields: dict | None = None, order_by: tuple[dict, ...] = (),
             defs: dict | None = None) -> dict:
    doc = json.loads(EXAMPLE.read_text())
    query = doc["universe"]["query"]
    query["where"] = where
    query["fields"].update(fields or {})
    query["order_by"] = [{"expr": expr, "direction": "asc"} for expr in order_by]
    doc["defs"] = defs or {}
    return doc


def problems(doc: dict) -> list[tuple[str, str]]:
    return [(d.code, d.path) for d in validate_document(parse_document(doc))]


def message(title: str) -> str:
    return (f"Universe can't use {title} while it also looks back over past sessions. Remove the field, or remove "
            "what looks back: a condition, a computed column or the sort order.")


@pytest.mark.parametrize("field", FIELDS)
def test_each_kind_of_field_is_refused_beside_a_look_back(field):
    table, title = FIELDS[field]
    assert screener_field_tables()[field] == table
    doc = strategy(fields={"picked": ref(field)})
    (found,) = validate_document(parse_document(doc))
    assert (found.code, found.path, found.message, found.rule_id) == (
        CODE, "universe.query.fields.picked", message(title), None)
    assert diagnose(doc) == [found]  # Check, the editor's list, reports the same one problem


@pytest.mark.parametrize("field", FIELDS)
def test_each_kind_of_field_passes_without_a_look_back(field):
    where = above(ref(field), lit(1))
    assert problems(strategy(where, {"picked": ref(field)}, (ref(field),))) == []


def test_a_look_back_over_the_main_tables_fields_passes():
    doc = strategy(fields={"before": lag(ref("marketcap"))}, order_by=(lag(ref("marketcap")),))
    assert problems(doc) == []


def test_a_field_in_the_condition_is_refused():
    where = {"type": "all", "items": [LOOKS_BACK, above(ref("arq_de"), lit(1)), above(lit(3), ref("arq_de"))]}
    assert problems(strategy(where)) == [(CODE, "universe.query.where")]  # once, though read twice


def test_a_field_in_the_sort_is_refused():
    assert problems(strategy(order_by=(ref("marketcap"), ref("arq_de")))) == [
        (CODE, "universe.query.order_by[1].expr")]


@pytest.mark.parametrize("looks_back", [
    {"where": above(lag(ref("marketcap")), lit(5))},
    {"where": above(ref("marketcap"), lit(5)), "order_by": (lag(ref("marketcap")),)},
    {"where": above(ref("marketcap"), lit(5)), "fields": {"before": lag(ref("marketcap"))}},
], ids=["condition", "sort", "returned"])
def test_a_look_back_anywhere_in_the_query_counts(looks_back):
    fields = {"picked": ref("arq_de"), **looks_back.get("fields", {})}
    assert problems(strategy(**{**looks_back, "fields": fields})) == [(CODE, "universe.query.fields.picked")]


def test_a_look_back_over_the_field_itself_is_refused():
    where = above(ref("days_in_stage"), lag(ref("days_in_stage")))
    assert problems(strategy(where)) == [(CODE, "universe.query.where")]


def test_what_a_definition_brings_in_counts():
    defs = {"rising": LOOKS_BACK, "debt": ref("arq_de")}
    assert problems(strategy(ref("rising", "def"), {"picked": ref("debt", "def")}, defs=defs)) == [
        (CODE, "universe.query.fields.picked")]


def test_every_expression_that_reads_a_field_reports_it_and_each_field_once():
    both = {"type": "add", "left": ref("arq_de"),
            "right": {"type": "add", "left": ref("days_in_stage"), "right": ref("arq_de")}}
    doc = strategy(fields={"both": both}, order_by=(ref("arq_de"),))
    found = [(d.code, d.path, d.message) for d in validate_document(parse_document(doc))]
    assert found == [
        (CODE, "universe.query.fields.both", message(FIELDS["arq_de"][1])),
        (CODE, "universe.query.fields.both", message(FIELDS["days_in_stage"][1])),
        (CODE, "universe.query.order_by[0].expr", message(FIELDS["arq_de"][1])),
    ]


def test_every_catalog_field_outside_the_main_table_is_refused_and_no_other():
    tables = screener_field_tables()
    refused = {name: ref(name) for name, table in tables.items() if table != "screener_price_tech_daily"}
    main = {name: ref(name) for name, table in tables.items() if table == "screener_price_tech_daily"}
    assert problems(strategy(fields=refused)) == [(CODE, f"universe.query.fields.{name}") for name in refused]
    assert problems(strategy(fields=main)) == []


def test_the_query_check_alone_still_passes_it():
    """The funnel and the condition counts check the whole query but compile only its conditions."""
    query = parse_query(strategy(fields={"picked": ref("arq_de")})["universe"]["query"])
    assert check_query(query, screener_catalog()) == []


EMPTY_KEY = "This sort key is empty. Choose a field or a formula, or remove it."


def test_an_empty_sort_key_does_not_hide_a_look_back_problem():
    """#1385: an empty key reads nothing, so Check still says what else is wrong with the query."""
    doc = strategy(fields={"debt": ref("arq_de")})
    doc["universe"]["query"]["order_by"] = [{"expr": None, "direction": "desc"}]
    found = [(d.code, d.path) for d in diagnose(doc)]
    assert found == [("schema", "universe.query.order_by[0].expr"), (CODE, "universe.query.fields.debt")]


def test_a_problem_after_an_empty_sort_key_is_at_the_key_as_written():
    """The keys are numbered as the author wrote them, not as they are once the empty ones are left out."""
    doc = strategy(order_by=(ref("marketcap"), ref("marketcap"), ref("arq_de")))
    keys = doc["universe"]["query"]["order_by"]
    keys[0]["expr"] = None
    keys[1]["expr"] = {"type": "ref", "ns": "row", "field": None}
    written = json.loads(json.dumps(doc))
    found = [(d.code, d.path, d.message) for d in diagnose(doc)]
    assert found == [
        ("schema", "universe.query.order_by[0].expr", EMPTY_KEY),
        ("schema", "universe.query.order_by[1].expr", EMPTY_KEY),
        (CODE, "universe.query.order_by[2].expr", message(FIELDS["arq_de"][1])),
    ]
    assert doc == written  # Check changes nothing in the author's document.
