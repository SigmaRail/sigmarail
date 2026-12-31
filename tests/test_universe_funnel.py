"""The Universe funnel: one live scan of the Universe ``where``, line by line (ADR 0054 rule 3, #272)."""

from __future__ import annotations

import pytest

from sigmarail.universe_funnel import count_funnel, funnel_sql, universe_funnel, where_lines
from sigmarail.universe_v3 import UniverseQueryError
from tests.test_universe_v3 import HISTORY_AS_OF, _history_rows, history_seeded, lit, ref  # noqa: F401
from sigmarail_spec.lang.screener import use_screener_components


def _document(where, *, defs=None, params=None, limit=None):
    query = {"type": "query", "version": 3, "from": "screener",
             "fields": {"ticker": ref("ticker"), "close": ref("close")}}
    if where is not None:
        query["where"] = where
    if limit is not None:
        query["limit"] = limit
    # Only params, defs and universe.query are read: the other slots may be unfinished.
    return {"kind": "sigmarail.strategy", "version": 3, "name": "funnel", "params": params or {},
            "defs": defs or {}, "universe": {"query": query, "rules": []}}


class _Result:
    def __init__(self, names, rows):
        self.column_names, self.result_rows = names, rows


class _Client:
    def __init__(self, names, rows):
        self.result, self.calls = _Result(names, rows), []

    def query(self, sql, parameters):
        self.calls.append((sql, parameters))
        return self.result


GT_CLOSE = {"type": "gt", "left": ref("close"), "right": lit(10)}
LT_CLOSE = {"type": "lt", "left": ref("close"), "right": lit(50)}
IS_STOCK = {"type": "eq", "left": ref("security_type"), "right": lit("common_stock")}


def test_lines_are_the_items_of_a_top_level_all_or_the_whole_where():
    from sigmarail_spec.lang import parse_expr

    assert [p for p, _ in where_lines(parse_expr({"type": "all", "items": [GT_CLOSE, LT_CLOSE]}))] == [
        "universe.query.where.items[0]", "universe.query.where.items[1]"]
    assert [p for p, _ in where_lines(parse_expr({"type": "any", "items": [GT_CLOSE, LT_CLOSE]}))] == [
        "universe.query.where"]
    assert where_lines(None) == []


@use_screener_components(False)  # the former single table; test_screener_components.py covers the divided ones
def test_the_scan_is_one_select_of_every_line_without_where_order_or_limit():
    doc = _document({"type": "all", "items": [GT_CLOSE, LT_CLOSE]}, limit=lit(5))
    lines, sql, values, limit = funnel_sql(doc, "2031-01-02")

    assert [line["text"] for line in lines] == ["close is above 10", "close is below 50"]
    assert sql.count("SELECT") == 1 and '"line_0"' in sql and '"line_1"' in sql
    assert "LIMIT" not in sql and "row_limit" not in values
    # Only the session filter: every row of the date is scanned.
    assert sql.split("WHERE", 1)[1].split("ORDER BY")[0].strip() == "s.date = {as_of: DATE}"
    assert limit == 5 and values["as_of"] == "2031-01-02"


def test_history_nodes_in_a_line_are_lowered_as_a_run_lowers_them():
    window = {"type": "gt", "left": ref("close"),
              "right": {"type": "window", "fn": "mean", "of": ref("close"), "sessions": lit(3)}}
    _, sql, values, _ = funnel_sql(_document({"type": "all", "items": [window]}), "2031-01-02")
    assert "history_from" in values and "OVER" in sql


def test_counts_after_alone_redundant_and_three_values():
    lines = [{"path": "a", "text": "A"}, {"path": "b", "text": "B"}, {"path": "c", "text": "C"}]
    rows = [
        (True, True, True),     # member
        (True, None, True),     # only B fails (unknown)
        (False, True, True),    # only A fails
        (True, True, False),    # only C fails
        (False, False, True),   # A and B fail: neither alone
    ]
    out = count_funnel(lines, rows, limit=None)
    by = {line["path"]: line for line in out["lines"]}

    assert out["rows_scanned"] == 5 and out["matched"] == 1 and out["members"] == 1
    assert [line["after"] for line in out["lines"]] == [3, 2, 1]
    assert {p: (by[p]["removes_alone"], by[p]["redundant"]) for p in by} == {
        "a": (1, False), "b": (1, False), "c": (1, False)}
    assert (by["b"]["true"], by["b"]["false"], by["b"]["unknown"]) == (3, 1, 1)
    assert count_funnel(lines, [(True, True, True)] * 4, limit=2)["members"] == 2


def test_a_line_that_removes_nothing_on_its_own_is_redundant():
    lines = [{"path": "a", "text": "A"}, {"path": "b", "text": "B"}]
    out = count_funnel(lines, [(True, True), (False, False), (False, True)], limit=None)
    assert [line["redundant"] for line in out["lines"]] == [False, True]


def test_no_where_matches_every_row():
    out = count_funnel([], [(), (), ()], limit=None)
    assert (out["lines"], out["matched"], out["members"]) == ([], 3, 3)


def test_the_funnel_reads_the_scan_once_and_counts_it():
    doc = _document({"type": "all", "items": [GT_CLOSE, LT_CLOSE]}, limit=lit(1))
    client = _Client(["ticker", "line_0", "line_1"], [("A", 1, 1), ("B", 1, None), ("C", 0, 1)])
    out = universe_funnel(doc, "2031-01-02", client=client)

    assert len(client.calls) == 1
    assert out["as_of"] == "2031-01-02" and out["rows_scanned"] == 3
    assert [(l["after"], l["removes_alone"], l["unknown"]) for l in out["lines"]] == [(2, 1, 0), (1, 1, 1)]
    assert (out["matched"], out["limit"], out["members"]) == (1, 1, 1)


@pytest.mark.parametrize(("doc", "code"), [
    (_document({"type": "gt", "left": ref("no_such_field"), "right": lit(1)}), "unknown_field"),
    ({"params": {}, "defs": {}, "universe": {}}, "missing_query"),
    (_document({"type": "ref", "ns": "def", "field": "missing"}), "unknown_def"),
])
def test_an_invalid_universe_query_never_reaches_the_warehouse(doc, code):
    client = _Client([], [])
    with pytest.raises(UniverseQueryError) as caught:
        universe_funnel(doc, "2031-01-02", client=client)
    assert code in {d["code"] for d in caught.value.diagnostics} and client.calls == []


@pytest.mark.integration
def test_the_live_scan_evaluates_lag_window_and_as_raw(history_seeded):
    """On the synthetic sessions, each line's value per ticker and the funnel built from them.

    Last closes: V3HRISE 21 (20 before), V3HGAP 21 with close unknown two sessions back,
    V3HNEW 32 after 30 and 31, V3HFLAT 33.3 throughout. closeunadj equals close, so as_raw(close)
    is close.
    """
    close = ref("close")
    rising = {"type": "gt", "left": close, "right": {"type": "lag", "of": close, "sessions": lit(1)}}
    mean3 = {"type": "gt", "left": {"type": "window", "fn": "mean", "of": close, "sessions": lit(3)}, "right": lit(0)}
    cheap = {"type": "lt", "left": {"type": "as_raw", "of": close}, "right": lit(25)}
    ours = {"type": "in", "value": ref("ticker"), "items": list(_history_rows())}
    doc = _document({"type": "all", "items": [ours, {"type": "ref", "ns": "def", "field": "rising"}, mean3, cheap]},
                    defs={"rising": rising})

    out = universe_funnel(doc, HISTORY_AS_OF, client=history_seeded)
    lines = out["lines"]

    assert lines[0]["true"] == 4 and lines[0]["after"] == 4
    # rising: true for RISE, GAP and NEW; FLAT is not above its own last close.
    assert (lines[1]["after"], lines[1]["false"], lines[1]["unknown"]) == (3, 1, 0)
    # mean of 3 closes: unknown for GAP, whose window holds an unknown close.
    assert lines[2]["after"] == 2 and lines[2]["unknown"] >= 1
    # as_raw(close) < 25: RISE and GAP; NEW (32) and FLAT (33.3) are not.
    assert lines[3]["after"] == 1 and out["matched"] == 1 and out["members"] == 1
    # Alone: GAP is removed only by the window line, NEW only by the as_raw line;
    # nothing is removed only by rising or the ticker list.
    assert [line["removes_alone"] for line in lines] == [0, 0, 1, 1]
    assert [line["redundant"] for line in lines] == [True, True, False, False]
