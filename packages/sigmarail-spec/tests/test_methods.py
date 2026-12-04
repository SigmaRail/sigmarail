"""The method catalog (ADR 0054 rule 5; #274).

Every method in ``methods/`` loads, keeps the catalog's rules (prefixed names, only additions,
no unverified citations) and inserts without diagnostics. Composed in order, the MVP's methods
give back the Researcher's two documents (#267): the same rules, query, allocation and regime,
with params and defs inlined, except the big-winner trail that #269 blocks.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from sigmarail_spec.edits import EditError, blank_document, diagnose
from sigmarail_spec.methods import CATALOG_DIR, Method, insert, is_inserted, load_catalog, problems

FIXTURES = Path(__file__).parent / "fixtures" / "methods"
CATALOG = load_catalog()

TARGET = ["leaders", "regime_gate", "stop_distance", "pivot_setup", "pivot_sizing", "sector_cap", "dd_pause",
          "stop_exit", "time_stop", "ema21_trail", "partial_profit", "breakeven_stop", "pivot_buy_stop_limit",
          "sell_open"]
NOW = ["leaders", "regime_gate", "stop_distance", "confirmed_breakout", "close_sizing", "sector_cap", "dd_pause",
       "stop_exit", "time_stop", "ema21_trail", "partial_profit", "breakeven_stop", "market_on_open"]


def compose(order, name="MVP"):
    doc = blank_document(name)
    for method_id in order:
        doc = insert(doc, CATALOG[method_id], CATALOG).document
    return doc


def test_the_catalog_is_in_the_spec_package_and_every_method_keeps_its_rules():
    assert CATALOG_DIR.name == "methods" and CATALOG_DIR.parent.name == "sigmarail-spec"
    assert set(TARGET) | set(NOW) == set(CATALOG)
    for method in CATALOG.values():
        assert problems(method) == [], method.id


def test_every_method_is_unverified_and_ships_without_a_citation():
    # ADR 0054 rule 5: no source has been checked against its text yet.
    for method in CATALOG.values():
        assert method.verification == "unverified" and method.sources == [], method.id
    with pytest.raises(ValueError, match="without a citation"):
        Method.model_validate({**CATALOG["dd_pause"].model_dump(), "sources": [
            {"citation": "A book", "locator": "ch. 1", "verified_on": "2026-12-04"}]})


@pytest.mark.parametrize("order", [TARGET, NOW], ids=["target", "now"])
def test_the_mvp_composes_from_the_catalog_without_diagnostics(order):
    doc = compose(order)
    assert diagnose(doc) == []
    assert all(is_inserted(doc, CATALOG[m]) for m in order)


def test_a_method_never_overwrites_what_the_document_has():
    doc = compose(TARGET)
    with pytest.raises(EditError, match="already has a rule|already has a param"):
        insert(doc, CATALOG["dd_pause"], CATALOG)
    # A document with its own query, and none of the method's names, still refuses a second query.
    other = blank_document()
    other["universe"]["query"] = copy.deepcopy(doc["universe"]["query"])
    with pytest.raises(EditError, match="already has a Universe query"):
        insert(other, CATALOG["leaders"], CATALOG)
    # The two sizing methods both set the allocation: only one can be in a document.
    with pytest.raises(EditError, match="allocation already sets"):
        insert(doc, CATALOG["close_sizing"], CATALOG)


def test_a_method_needs_what_it_requires():
    with pytest.raises(EditError, match="requires 'stop_distance'; insert it first"):
        insert(compose(["leaders", "regime_gate"]), CATALOG["pivot_sizing"], CATALOG)


def test_reads_fields_are_returned_by_the_leaders_query():
    provided = set(CATALOG["leaders"].provides_fields)
    for method in CATALOG.values():
        assert set(method.reads_fields) <= provided, (method.id, set(method.reads_fields) - provided)


# --- the composed MVP is the Researcher's document -------------------------------------------


def _inline(value, params, defs):
    if isinstance(value, dict):
        if value.get("type") == "ref" and value.get("ns") == "param":
            return {"type": "lit", "value": params[value["field"]]["value"]}
        if value.get("type") == "ref" and value.get("ns") == "def":
            return _inline(defs[value["field"]], params, defs)
        return {k: _inline(v, params, defs) for k, v in value.items()}
    if isinstance(value, list):
        return [_inline(v, params, defs) for v in value]
    return value


def _shape(doc, skip_rules=()):
    """The document with every param and def inlined and rule ids dropped, comparable across names."""
    inline = lambda v: _inline(v, doc["params"], doc["defs"])  # noqa: E731
    rules = {}
    for slot in ("universe", "alpha", "portfolio", "risk", "execution"):
        rules[slot] = sorted(
            (json.dumps(inline({k: v for k, v in r.items() if k != "id"}), sort_keys=True)
             for r in doc[slot].get("rules", []) if r["id"] not in skip_rules))
    return {"rules": rules, "query": inline(doc["universe"]["query"]),
            "allocation": inline(doc["portfolio"]["allocation"]), "regime": doc.get("regime"),
            "schedule": doc["schedule"]}


@pytest.mark.parametrize(("order", "fixture"), [(TARGET, "v3-mvp-growth-breakout"),
                                               (NOW, "v3-mvp-growth-breakout-now")], ids=["target", "now"])
def test_the_composed_mvp_is_the_researchers_document(order, fixture):
    original = json.loads((FIXTURES / f"{fixture}.json").read_text())
    composed = compose(order)
    composed["schedule"] = copy.deepcopy(original["schedule"])
    # trail_50 (R6) isn't in the catalog: its usual form needs a 50-day EMA (#269).
    assert _shape(composed) == _shape(original, skip_rules={"trail_50"})
