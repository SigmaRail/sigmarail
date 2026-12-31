"""The comparison of the statements two versions of the code compile (#1682)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from sigmarail_spec.lang.screener import use_screener_components
import pytest
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare-compiled-statements.py"
_spec = importlib.util.spec_from_file_location("compare_compiled_statements", SCRIPT)
comparison = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(comparison)

QUERIES = {
    "spine": comparison.screener_query(where={"type": "gt", "left": comparison.ref("rs_rating"),
                                              "right": comparison.ref("floor", "param")}),
    "refused": comparison.screener_query(where={
        "type": "gt", "left": comparison.ref("technical_rating"),
        "right": {"type": "lag", "of": comparison.ref("rs_rating"), "sessions": comparison.lit(1)}}),
}
KINDS = ["one day", "held, one day", "range members", "range columns", "held, range"]


def test_the_same_code_gives_no_difference_and_another_table_gives_one_for_each_statement():
    before = comparison.compile_all(QUERIES)
    assert comparison.differences(before, comparison.compile_all(QUERIES)) == []
    with use_screener_components(True):
        after = comparison.compile_all(QUERIES)
    changed = comparison.differences(before, after)
    assert [(key, kind) for key, kind, _, _ in changed] == [("spine", kind) for kind in KINDS]
    for _, _, (was, _), (now, _) in changed:
        assert was.replace("screener_price_tech_daily", "screener_core_daily") == now
    assert {statement[0] for statement in before["refused"].values()} == {"refused"}


def test_a_changed_bound_value_is_a_difference(monkeypatch):
    before = comparison.compile_all({"spine": QUERIES["spine"]})
    monkeypatch.setitem(comparison.PARAMS, "floor", 21)
    changed = comparison.differences(before, comparison.compile_all({"spine": QUERIES["spine"]}))
    assert [kind for _, kind, _, _ in changed] == KINDS


def test_queries_are_found_at_any_depth_of_a_document():
    inner, outer = QUERIES["spine"], comparison.screener_query(where={"nested": QUERIES["refused"]})
    document = json.loads(json.dumps({"universe": {"query": inner}, "alphas": [{"query": outer}, {"type": "query", "from": "x"}]}))
    assert comparison.screener_queries(document) == [inner, outer, QUERIES["refused"]]
