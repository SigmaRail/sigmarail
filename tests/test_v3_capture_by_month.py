"""A capture read by month is the one read per date, byte for byte (ADR 0158).

Whole captures on synthetic rows in ``clickhouse local``. The period crosses two month ends and
starts and ends inside a month; its history reaches back before the first month read. One ticker
is back from a long halt, one lists during the run and one misses every fourth session.
"""

from __future__ import annotations

import shutil

import pytest

from sigmarail import v3_capture
from sigmarail_lab.v3.run_package import canonical_json, content_hash
from tests.test_condition_counts import (
    FIXTURE,
    HIDING_NODES,
    RISING,
    STOCK,
    UP_DAYS,
    LocalClient,
    lag,
    lit,
    ref,
    window,
)
from tests.test_v3_capture import liquidity_document
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

PITS = "ALTER TABLE screener_price_tech_daily ADD COLUMN classification_pit Bool DEFAULT cityHash64(ticker, date) % 3 > 0;"
#: Each screener row's bar, less CCC's on one date, and a dividend and a split of one ticker.
PRICES = """
CREATE TABLE daily_prices (ticker String, date Date, open Nullable(Float64), high Nullable(Float64), low Nullable(Float64),
  close Nullable(Float64), volume Nullable(Float64), closeunadj Nullable(Float64), lastupdated DateTime)
  ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
INSERT INTO daily_prices SELECT ticker, date, close - 1, close + 1, NULL, close, 1000, closeunadj, now()
FROM screener_price_tech_daily WHERE NOT (ticker = 'CCC' AND date = '2024-03-13');
CREATE TABLE actions (date Date, action LowCardinality(String), ticker String, value Nullable(Float64), lastupdated DateTime)
  ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date, action);
INSERT INTO actions SELECT date, 'dividend', ticker, 0.5, now() FROM screener_price_tech_daily WHERE date = '2024-04-02';
INSERT INTO actions SELECT '2024-04-10', 'split', ticker, 2, now() FROM screener_price_tech_daily WHERE date = '2024-04-10';
"""
RUN = {"start": "2024-03-14", "end": "2024-05-03"}
MONTHS = [("2024-03-13", "2024-03-29"), ("2024-04-01", "2024-04-30"), ("2024-05-01", "2024-05-02")]


class _Warehouse(LocalClient):
    def __init__(self):
        super().__init__(FIXTURE + PITS + PRICES)
        self.parameters = []

    def query(self, sql, parameters=None, settings=None):
        self.parameters.append(dict(parameters or {}))
        if "%(through)s" in sql:  # the client fills these in; clickhouse local has only typed parameters
            sql = sql.replace("%(through)s", f"'{parameters['through']}'")
            result = super().query(sql)
            result.result_rows = [(v3_capture.date.fromisoformat(d), *rest) for d, *rest in result.result_rows]
            return result
        return super().query(sql, parameters, settings)

    def ranges(self) -> list[tuple[str, str]]:
        return [(p["range_start"], p["range_end"]) for p in self.parameters if "range_start" in p]


def _document(**query) -> dict:
    doc = liquidity_document()
    doc["universe"]["query"] = {"type": "query", "version": 3, "from": "screener", "limit": lit(3), **query}
    return doc


DOCUMENTS = {
    "history": _document(
        fields={"ticker": ref("ticker"), "close": ref("close"), "low": window("min", ref("close"), 6),
                "high": window("max", lag(ref("close"), 2), 4), "up_days": UP_DAYS["left"],
                "pct": {"type": "rank", "of": ref("closeunadj"), "direction": "desc"},
                "low_pct": {"type": "rank", "of": window("min", ref("close"), 6), "direction": "desc",
                            "within": ref("sector")}},
        where={"type": "all", "items": [RISING, STOCK]},
        order_by=[{"expr": window("min", ref("close"), 6), "direction": "desc"}]),
    "no_history": _document(
        fields={"ticker": ref("ticker"), "closeunadj": ref("closeunadj"), "sector": ref("sector"),
                "pct": {"type": "rank", "of": ref("closeunadj"), "direction": "desc", "within": ref("sector")}},
        where=STOCK, order_by=[{"expr": ref("highadj"), "direction": "desc"}]),
}


def _hiding(node: dict) -> dict:
    """At least 2 of the last 3 sessions pass ``node`` (or fail it, where it always fails)."""
    few = node["type"] == "all"
    seen = {"type": "count", "when": node, "sessions": lit(3)}
    return _document(
        fields={"ticker": ref("ticker"), "close": ref("close"), "seen": seen,
                "pct": {"type": "rank", "of": ref("closeunadj"), "direction": "desc"}},
        where={"type": "all", "items": [STOCK, {"type": "lt" if few else "gt", "left": seen, "right": lit(1)}]},
        order_by=[{"expr": ref("closeunadj"), "direction": "desc"}])


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_a_capture_read_by_month_is_the_per_date_capture_byte_for_byte(name, monkeypatch):
    by_month = _Warehouse()
    capture = v3_capture.build_capture(DOCUMENTS[name], {}, **RUN, client=by_month)
    monkeypatch.setattr(v3_capture, "why_not_by_range", lambda *_: "the test reads it per date")
    per_date = _Warehouse()
    expected = v3_capture.build_capture(DOCUMENTS[name], {}, **RUN, client=per_date)

    assert canonical_json(capture) == canonical_json(expected)
    assert content_hash(capture) == content_hash(expected)
    assert by_month.ranges() == MONTHS and per_date.ranges() == []
    # 13 March to 2 May is 37 sessions, one of them with no screener rows.
    assert len(capture["members"]) == 36
    assert {len(rows) for rows in capture["members"].values()} <= {0, 1, 2, 3}
    assert capture["others"] == {}
    listed = {d: sorted(r["ticker"] for r in rows) for d, rows in capture["members"].items()}
    assert {d: sorted(bars) for d, bars in capture["bars"].items()} == listed
    # The dividend was paid on shares the split later made two of, but GAP has no split.
    assert {d: found for d, found in capture["actions"].items() if found} == {
        "2024-04-02": {t: [{"action": "dividend", "value": 0.5 if t == "GAP" else 1.0}]
                       for t in listed["2024-04-02"]},
        "2024-04-10": {t: [{"action": "split", "value": 2.0}] for t in listed["2024-04-10"]}}


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_an_answer_read_in_one_statement_has_the_rows_each_date_gives_a_held_stock(name, monkeypatch, tmp_path):
    """ADR 0159 rule 8: a request's rows, ranked in each date's whole population (ADR 0041)."""
    from sigmarail.universe_v3 import run_held_rows_query
    from sigmarail.v3_run_answers import RunAnswers
    from sigmarail.v3_session_capture import without_dates, write_run_files
    from sigmarail_spec.document import load_document

    sessions = [f"2024-03-{d:02d}" for d in (25, 26, 27, 28, 29)] + [f"2024-04-{d:02d}" for d in (1, 2, 3, 4)]
    staged = {"kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"],
              "members": {day: [] for day in sessions}, "others": {}, "classification": {}, "query_sql_hash": "sha256:q"}
    client = _Warehouse()
    worker = RunAnswers(tmp_path, strategy=DOCUMENTS[name], params={}, capture=without_dates(staged),
                        index_hash=write_run_files(tmp_path, staged), connect=lambda: client,
                        marker="", end=sessions[-1])
    tickers = ["CCC", "GAP", "HALT"]

    found = worker._read(sessions, tickers)

    assert client.ranges() == [("2024-03-25", "2024-04-04")]
    query = load_document(DOCUMENTS[name]).universe.query
    per_date = {day: {row["ticker"]: row for row in run_held_rows_query(query, day, tickers, {}, client=client)}
                for day in sessions}
    assert canonical_json(found["others"]) == canonical_json(per_date)
    # HALT is back on 25 March; GAP misses every fourth session, where its row is absent.
    assert all("HALT" in rows for rows in found["others"].values())
    assert {"GAP" in rows for rows in found["others"].values()} == {True, False}
    assert {day: sorted(bars) for day, bars in found["bars"].items()} == dict.fromkeys(sessions, tickers)


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
@pytest.mark.parametrize("name", sorted(HIDING_NODES))
def test_a_look_back_inside_a_node_that_hides_an_unknown_gives_the_per_date_capture(name, monkeypatch):
    """NEW lists on 11 March and HALT is back on 25 March: with fewer than 23 sessions each, the
    per-date statement knows the count and the range one doesn't."""
    document = _hiding(HIDING_NODES[name])
    run = {"start": "2024-03-28", "end": "2024-04-11"}
    capture = v3_capture.build_capture(document, {}, **run, client=_Warehouse())
    monkeypatch.setattr(v3_capture, "why_not_by_range", lambda *_: "the test reads it per date")
    expected = v3_capture.build_capture(document, {}, **run, client=_Warehouse())
    assert canonical_json(capture) == canonical_json(expected)

    # Read by month, the capture would be another one: the case is a real one.
    monkeypatch.setattr(v3_capture, "why_not_by_range", lambda *_: None)
    by_month = v3_capture.build_capture(document, {}, **run, client=_Warehouse())
    assert content_hash(by_month) != content_hash(expected)


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
def test_a_stock_with_three_sessions_keeps_its_place_when_a_node_hides_its_missing_look_back():
    """On 13 March every close is above 5, so ``any`` is true for each stock with three known closes.
    By close: NUL 33.4 (unknown on the 11th, so left out), CCC 26.1, NEW 24.3, DDD 23.2, BBB 13.6."""
    capture = v3_capture.build_capture(_hiding(HIDING_NODES["any"]), {}, start="2024-03-14", end="2024-03-14",
                                       client=_Warehouse())
    assert [(row["ticker"], row["close"], row["seen"]) for row in capture["members"]["2024-03-13"]] == [
        ("CCC", 26.1, 3), ("NEW", 24.3, 3), ("DDD", 23.2, 3)]
