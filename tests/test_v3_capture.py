"""Universe capture for a version 3 run (ADR 0014, ADR 0015; issue #33 M1)."""

from __future__ import annotations

import copy
import gc
import json
import re
import tracemalloc
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

SPY_DOCUMENT = Path(__file__).resolve().parents[1] / "packages" / "sigmarail-spec" / "examples" / "v3" / "spy-buy-and-hold.json"


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def liquidity_document() -> dict:
    """The SPY reference document with a two-name liquidity Universe query."""
    doc = json.loads(SPY_DOCUMENT.read_text(encoding="utf-8"))
    doc["params"]["min_adv"] = {"type": "number", "value": 20e6}
    doc["universe"]["query"] = {
        "type": "query", "version": 3, "from": "screener",
        "fields": {"ticker": ref("ticker"), "closeunadj": ref("closeunadj"), "adv20_dollar": ref("adv20_dollar")},
        "where": {"type": "gte", "left": ref("adv20_dollar"), "right": ref("min_adv", "param")},
        "order_by": [{"expr": ref("adv20_dollar"), "direction": "desc"}],
        "limit": lit(2),
    }
    return doc


# --- decision dates -------------------------------------------------------------------------

def test_decision_dates_are_the_sessions_before_each_session_in_range():
    from sigmarail.v3_capture import decision_dates

    sessions = ["2024-12-05", "2024-11-27", "2024-11-29", "2024-12-02", "2024-12-03", "2024-12-04"]
    # Sessions 12-02..12-05 decide on 11-29, 12-02, 12-03 and 12-04.
    assert decision_dates(sessions, start="2024-12-02", end="2024-12-05") == [
        "2024-11-29", "2024-12-02", "2024-12-03", "2024-12-04"]
    # A start that is not a session still uses the latest session before it.
    assert decision_dates(sessions, start="2024-11-30", end="2024-12-02") == ["2024-11-29"]
    # Nothing before start: the first session has no decision date.
    assert decision_dates(sessions, start="2024-11-01", end="2024-11-29") == ["2024-11-27"]
    with pytest.raises(ValueError):
        decision_dates(sessions, start="2024-12-05", end="2024-12-02")


# --- capture with a fake warehouse ------------------------------------------------------------

class _Result:
    def __init__(self, names, rows):
        self.column_names = names
        self.result_rows = rows


class _FakeScreener:
    """Answers the session listing and v3 queries from an in-memory screener."""

    def __init__(self, rows: dict[str, dict[str, dict]]):
        self.rows = rows  # {as_of: {ticker: {closeunadj, adv20_dollar}}}
        self.calls: list[tuple[str, dict]] = []

    def query(self, sql, parameters=None):
        self.calls.append((sql, dict(parameters or {})))
        if "regime_signals_canonical" in sql:
            from sigmarail_spec.document import MARKET_FIELDS

            names = [f.name for f in MARKET_FIELDS]
            assert parameters["ticker"] == "SPY"
            wanted = {d.isoformat() for d in parameters["dates"]}
            rows = [(d, *[FAKE_MARKET[d].get(n) for n in names]) for d in sorted(FAKE_MARKET) if d in wanted]
            return _Result(["d", *names], rows)
        if "classification_pit" in sql:
            # ADR 0047: members whose screener row is not point-in-time, per date.
            keys = set(parameters["keys"])
            counts = {}
            for d in (x.isoformat() for x in parameters["dates"]):
                for t, row in self.rows.get(d, {}).items():
                    if f"{d}|{t}" in keys and not row.get("pit", True):
                        counts[d] = counts.get(d, 0) + 1
            return _Result(["d", "n"], sorted(counts.items()))
        if "GROUP BY date" in sql:
            through = parameters["through"]
            return _Result(["date"], [(date.fromisoformat(d),) for d in sorted(self.rows, reverse=True) if d <= through])
        if "FROM daily_prices" in sql:
            return _Result(["date", "ticker", "open", "high", "low", "closeunadj", "volume"],
                           [(d.isoformat(), t, *self.bar(d.isoformat(), t)) for d in parameters["days"]
                            for t in parameters["tickers"] if self.bar(d.isoformat(), t) is not None])
        if "FROM actions" in sql:
            return _Result(["ticker", "date", "action", "value"],
                           [row for row in self.actions if row[0] in parameters["tickers"]])
        names = ["ticker", "closeunadj", "adv20_dollar"]
        held = "has(" in sql
        if "as_of" in parameters:
            day = parameters["as_of"]
            return _Result(names, [self.fields(day, t) for t in self.picked(day, parameters, held)])
        # The range statements (ADR 0158): the same rows for every session of the range.
        return _Result(["_sigmarail_date", "_sigmarail_ticker", *names],
                       [(date.fromisoformat(day), t, *self.fields(day, t)) for day in self.sessions(parameters)
                        for t in self.picked(day, parameters, held)])

    #: ``(ticker, date, action, value)``, as the actions statement answers.
    actions: tuple = ()

    def bar(self, as_of, ticker):
        """The stored whole numbers: an open and low a dollar under the close, a high a dollar over."""
        row = self.rows[as_of].get(ticker)
        if row is None:
            return None
        close = round(row["closeunadj"] * 10000)
        return close - 10000, close + 10000, close - 10000, close, 1000

    def sessions(self, parameters):
        return [d for d in sorted(self.rows) if parameters["range_start"] <= d <= parameters["range_end"]]

    def fields(self, as_of, ticker):
        row = self.rows[as_of][ticker]
        return ticker, row["closeunadj"], row["adv20_dollar"]

    def picked(self, as_of, parameters, held):
        day = self.rows.get(as_of, {})
        if held:
            wanted = {t for v in parameters.values() if isinstance(v, list) for t in v}
            return sorted(t for t in day if t in wanted)
        floor = next(v for k, v in parameters.items() if k not in {"as_of", "row_limit", "range_start", "range_end"})
        return sorted((t for t in day if day[t]["adv20_dollar"] >= floor),
                      key=lambda t: (-day[t]["adv20_dollar"], t))[: parameters.get("row_limit")]


#: SPY's market row (ADR 0033); 2032-03-02 has none.
FAKE_MARKET = {
    "2032-03-01": {"s_ma200_macro": 0.75, "s_breadth200": 0.5, "s_breadth50": 0.25},
    "2032-03-03": {"s_ma200_macro": 0.25, "s_breadth200": 0.5, "s_breadth50": 0.75},
}


def _row(px, adv):
    return {"closeunadj": px, "adv20_dollar": adv}


FAKE_ROWS = {
    "2032-03-01": {"A": _row(10.0, 100e6), "B": _row(20.0, 50e6), "C": _row(30.0, 30e6)},
    "2032-03-02": {"A": _row(11.0, 100e6), "B": _row(21.0, 10e6), "C": {**_row(31.0, 60e6), "pit": False}},
    "2032-03-03": {"A": _row(12.0, 100e6), "B": _row(22.0, 5e6), "D": _row(40.0, 40e6)},
    "2032-03-04": {"A": _row(13.0, 100e6), "B": _row(23.0, 90e6), "D": _row(41.0, 40e6)},
}

EXPECTED_MEMBERS = {
    "2032-03-01": [{"ticker": "A", "closeunadj": 10.0, "adv20_dollar": 100e6},
                   {"ticker": "B", "closeunadj": 20.0, "adv20_dollar": 50e6}],
    "2032-03-02": [{"ticker": "A", "closeunadj": 11.0, "adv20_dollar": 100e6},
                   {"ticker": "C", "closeunadj": 31.0, "adv20_dollar": 60e6}],
    "2032-03-03": [{"ticker": "A", "closeunadj": 12.0, "adv20_dollar": 100e6},
                   {"ticker": "D", "closeunadj": 40.0, "adv20_dollar": 40e6}],
}


def _dollar_bar(close):
    return {"open": close - 1, "high": close + 1, "low": close - 1, "closeunadj": close, "volume": 1000.0}


def test_capture_has_members_in_query_order_with_their_prices_and_no_other_row():
    from sigmarail.v3_capture import build_capture
    from sigmarail_lab.v3.runtime import Capture

    client = _FakeScreener(FAKE_ROWS)
    client.actions = (("A", "2032-03-02", "dividend", "0.5"), ("C", "2032-03-03", "split", "2"))
    capture = build_capture(liquidity_document(), {}, start="2032-03-02", end="2032-03-04", client=client)

    assert capture["kind"] == "sigmarail.universe_capture" and capture["version"] == 2
    assert capture["fields"] == ["ticker", "closeunadj", "adv20_dollar"]
    assert capture["members"] == EXPECTED_MEMBERS
    assert capture["others"] == {}
    assert capture["bars"] == {"2032-03-01": {"A": _dollar_bar(10.0), "B": _dollar_bar(20.0)},
                               "2032-03-02": {"A": _dollar_bar(11.0), "C": _dollar_bar(31.0)},
                               "2032-03-03": {"A": _dollar_bar(12.0), "D": _dollar_bar(40.0)}}
    # C isn't listed on the date of its split.
    assert capture["actions"] == {"2032-03-01": {}, "2032-03-02": {"A": [{"action": "dividend", "value": 0.5}]},
                                  "2032-03-03": {}}
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", capture["query_sql_hash"])
    # A strategy that does not read the market carries no market rows (ADR 0033).
    assert "market" not in capture and not any("regime_signals_canonical" in sql for sql, _ in client.calls)
    # The session listing never looks at the end session itself.
    assert client.calls[0][1] == {"through": "2032-03-03"}
    # One statement for the month's rows (ADR 0158), and none for a stock the query doesn't list (ADR 0159).
    assert len([1 for _, params in client.calls if "range_start" in params]) == 1
    assert not [sql for sql, _ in client.calls if '"_sigmarail_held"' in sql]
    assert [params["tickers"] for sql, params in client.calls if "FROM daily_prices" in sql] == [["A", "B", "C", "D"]]
    # ADR 0047: each date's members, and those read without a point-in-time classification.
    assert capture["classification"] == {"2032-03-01": {"rows": 2, "not_pit": 0},
                                         "2032-03-02": {"rows": 2, "not_pit": 1},
                                         "2032-03-03": {"rows": 2, "not_pit": 0}}
    # The runtime accepts it.
    assert [row["ticker"] for row in Capture.from_json(capture).rows(date(2032, 3, 2))] == ["A", "C"]


def test_capture_is_deterministic_and_binds_parameter_overrides():
    from sigmarail.v3_capture import build_capture
    from sigmarail_lab.v3.run_package import canonical_json

    first = build_capture(liquidity_document(), {}, start="2032-03-02", end="2032-03-04", client=_FakeScreener(FAKE_ROWS))
    again = build_capture(liquidity_document(), {}, start="2032-03-02", end="2032-03-04", client=_FakeScreener(FAKE_ROWS))
    assert canonical_json(first) == canonical_json(again)

    strict = build_capture(liquidity_document(), {"min_adv": 95e6}, start="2032-03-02", end="2032-03-04",
                           client=_FakeScreener(FAKE_ROWS))
    assert {d: [r["ticker"] for r in rows] for d, rows in strict["members"].items()} == {
        "2032-03-01": ["A"], "2032-03-02": ["A"], "2032-03-03": ["A"]}
    assert {d: list(bars) for d, bars in strict["bars"].items()} == {
        "2032-03-01": ["A"], "2032-03-02": ["A"], "2032-03-03": ["A"]}


#: The capture of ``FAKE_ROWS`` with market rows left out, as text written by hand.
EXPECTED_TEXT = (
    '{"actions":{"2032-03-01":{},"2032-03-02":{},"2032-03-03":{}},"bars":{'
    '"2032-03-01":{"A":{"closeunadj":10.0,"high":11.0,"low":9.0,"open":9.0,"volume":1000.0},'
    '"B":{"closeunadj":20.0,"high":21.0,"low":19.0,"open":19.0,"volume":1000.0}},'
    '"2032-03-02":{"A":{"closeunadj":11.0,"high":12.0,"low":10.0,"open":10.0,"volume":1000.0},'
    '"C":{"closeunadj":31.0,"high":32.0,"low":30.0,"open":30.0,"volume":1000.0}},'
    '"2032-03-03":{"A":{"closeunadj":12.0,"high":13.0,"low":11.0,"open":11.0,"volume":1000.0},'
    '"D":{"closeunadj":40.0,"high":41.0,"low":39.0,"open":39.0,"volume":1000.0}}},'
    '"classification":{"2032-03-01":{"not_pit":0,"rows":2},"2032-03-02":{"not_pit":1,"rows":2},'
    '"2032-03-03":{"not_pit":0,"rows":2}},"cost_fields":["adv20_dollar"],"cost_rows":{'
    '"2032-03-01":{"A":{"adv20_dollar":100000000.0},"B":{"adv20_dollar":50000000.0}},'
    '"2032-03-02":{"A":{"adv20_dollar":100000000.0},"C":{"adv20_dollar":60000000.0}},'
    '"2032-03-03":{"A":{"adv20_dollar":100000000.0},"D":{"adv20_dollar":40000000.0}}},'
    '"fields":["ticker","closeunadj","adv20_dollar"],"kind":"sigmarail.universe_capture","members":{'
    '"2032-03-01":[{"adv20_dollar":100000000.0,"closeunadj":10.0,"ticker":"A"},'
    '{"adv20_dollar":50000000.0,"closeunadj":20.0,"ticker":"B"}],'
    '"2032-03-02":[{"adv20_dollar":100000000.0,"closeunadj":11.0,"ticker":"A"},'
    '{"adv20_dollar":60000000.0,"closeunadj":31.0,"ticker":"C"}],'
    '"2032-03-03":[{"adv20_dollar":100000000.0,"closeunadj":12.0,"ticker":"A"},'
    '{"adv20_dollar":40000000.0,"closeunadj":40.0,"ticker":"D"}]},'
    '"next_splits":{"2032-03-01":{},"2032-03-02":{},"2032-03-03":{}},"others":{},'
    '"query_sql_hash":"QUERY_SQL_HASH","version":2}')


class _CostScreener(_FakeScreener):
    """Also answers the cost-row query, two dates to a statement in the test below."""

    def query(self, sql, parameters=None):
        if "AS d, ticker, `adv20_dollar`" not in sql:
            return super().query(sql, parameters)
        self.calls.append((sql, dict(parameters)))
        return _Result(["d", "ticker", "adv20_dollar"], [
            (d.isoformat(), t, self.rows[d.isoformat()][t]["adv20_dollar"])
            for d in parameters["dates"] for t in parameters["tickers"] if t in self.rows[d.isoformat()]])


def test_a_capture_kept_on_disk_has_the_text_hash_and_queries_it_had_in_memory(monkeypatch):
    """Issue #1331: the rows wait in a file, and what they say is the same as in memory."""
    from sigmarail import v3_capture
    from sigmarail_lab.v3.run_package import canonical_json

    monkeypatch.setattr(v3_capture, "COST_ROWS_BATCH_DATES", 2)
    monkeypatch.setattr(v3_capture, "CLASSIFICATION_BATCH_KEYS", 3)
    client = _CostScreener(FAKE_ROWS)
    capture = v3_capture.build_capture(liquidity_document(), {}, start="2032-03-02", end="2032-03-04", client=client,
                                       cost_fields=["adv20_dollar"])
    capture["query_sql_hash"] = "QUERY_SQL_HASH"  # the statement's own hash may change with its compiler
    assert canonical_json(capture) == EXPECTED_TEXT
    days = [date(2032, 3, 1), date(2032, 3, 2), date(2032, 3, 3)]
    assert [p for sql, p in client.calls if "AS d, ticker," in sql] == [
        {"dates": days[:2], "tickers": ["A", "B", "C"]}, {"dates": days[2:], "tickers": ["A", "D"]}]
    assert [p for sql, p in client.calls if "classification_pit" in sql] == [
        {"dates": days[:2], "tickers": ["A", "B"], "keys": ["2032-03-01|A", "2032-03-01|B", "2032-03-02|A"]},
        {"dates": days[1:], "tickers": ["A", "C", "D"], "keys": ["2032-03-02|C", "2032-03-03|A", "2032-03-03|D"]}]


def test_capture_rejects_invalid_documents_and_undeclared_parameters():
    from sigmarail_spec.document import DocumentError

    from sigmarail.v3_capture import build_capture

    client = _FakeScreener(FAKE_ROWS)
    with pytest.raises(DocumentError):
        build_capture(liquidity_document(), {"nope": 1}, start="2032-03-02", end="2032-03-04", client=client)
    broken = copy.deepcopy(liquidity_document())
    del broken["execution"]
    with pytest.raises(DocumentError):
        build_capture(broken, {}, start="2032-03-02", end="2032-03-04", client=client)
    assert client.calls == []


# --- a long, wide run's memory (issue #1331) ----------------------------------------------------

class _WideScreener(_FakeScreener):
    """Every ticker has a row on every session, and the Universe lists them all. Rows are made per
    query, so the client holds none."""

    def __init__(self, sessions: int):
        super().__init__({})
        self.days = [(date(2031, 1, 1) + timedelta(days=n)).isoformat() for n in range(sessions + 1)]
        self.tickers = [f"T{n:04d}" for n in range(300)]

    def query(self, sql, parameters=None):
        if "classification_pit" in sql:
            return _Result(["d", "n"], [])
        if "AS d, ticker, `adv20_dollar`" in sql:
            return _Result(["d", "ticker", "adv20_dollar"],
                           [(d.isoformat(), t, 50e6 + int(t[1:])) for d in parameters["dates"] for t in parameters["tickers"]])
        if "GROUP BY date" in sql:
            return _Result(["date"], [(date.fromisoformat(d),) for d in self.days if d <= parameters["through"]])
        return super().query(sql, parameters)

    def sessions(self, parameters):
        return [d for d in self.days if parameters["range_start"] <= d <= parameters["range_end"]]

    def fields(self, as_of, ticker):
        n = int(ticker[1:])
        return ticker, 10.0 + n + self.days.index(as_of) / 100, 50e6 + n

    def picked(self, as_of, parameters, held):
        return self.tickers

    def bar(self, as_of, ticker):
        return 90000, 110000, 90000, 100000, 1000 + int(ticker[1:])


def _wide_capture(sessions: int) -> dict:
    from sigmarail.v3_capture import build_capture

    client = _WideScreener(sessions)
    return build_capture(liquidity_document(), {}, start=client.days[0], end=client.days[-1], client=client,
                         cost_fields=["adv20_dollar"])


def test_a_wide_capture_keeps_its_rows_out_of_memory(monkeypatch):
    """Issue #1331: the rows of every session were held as Python objects, about 18 GB for 2008-2026.
    The peak counts, since that is what gets a worker killed: one month's rows and prices, one cost
    statement's rows, and what Python has yet to collect. As objects these rows are about five times their text."""
    from sigmarail import v3_capture
    from sigmarail_lab.v3.run_package import canonical_json

    monkeypatch.setattr(v3_capture, "COST_ROWS_BATCH_DATES", 2)  # of 400 sessions here
    monkeypatch.setattr(v3_capture, "MAX_MEMBER_ROWS", 600)  # two sessions of 300 tickers

    _wide_capture(2)  # what the queries cache is not the capture's
    gc.collect()
    tracemalloc.start()
    try:
        capture = _wide_capture(400)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(capture["members"]) == 400
    assert {len(rows) for rows in capture["members"].values()} == {300}
    assert capture["bars"]["2031-01-02"]["T0299"] == {
        "open": 9.0, "high": 11.0, "low": 9.0, "closeunadj": 10.0, "volume": 1299.0}
    assert {len(rows) for rows in capture["cost_rows"].values()} == {300}
    assert capture["members"]["2031-01-02"][299] == {
        "ticker": "T0299", "closeunadj": 309.01, "adv20_dollar": 50000299.0}
    assert capture["cost_rows"]["2031-01-02"]["T0299"] == {"adv20_dollar": 50000299.0}
    assert peak < len(canonical_json(capture)) // 2


# --- ClickHouse -----------------------------------------------------------------------------

SEED_DATES = sorted(FAKE_ROWS)


@pytest.fixture
def seeded(global_client):
    table = "screener_price_tech_daily"

    def clear():
        global_client.command(
            f"ALTER TABLE {table} DELETE WHERE date >= %(lo)s AND date <= %(hi)s SETTINGS mutations_sync = 2",
            parameters={"lo": SEED_DATES[0], "hi": SEED_DATES[-1]})

    clear()
    rows = []
    for day, tickers in FAKE_ROWS.items():
        for ticker, values in tickers.items():
            rows.append((f"V3C{ticker}", date.fromisoformat(day), "common_stock", values["closeunadj"],
                         values["adv20_dollar"], datetime(2032, 3, 9, 18, 0)))
    global_client.insert(
        table, rows,
        column_names=["ticker", "date", "security_type", "closeunadj", "adv20_dollar", "lastupdated"],
    )
    yield global_client
    clear()


def _prefixed(value):
    if isinstance(value, dict):
        return {(f"V3C{k}" if len(k) == 1 else k): _prefixed(v) for k, v in value.items()} | (
            {"ticker": f"V3C{value['ticker']}"} if "ticker" in value else {})
    if isinstance(value, list):
        return [_prefixed(v) for v in value]
    return value


@pytest.mark.integration
def test_capture_on_clickhouse_matches_the_seeded_screener(seeded):
    from sigmarail.v3_capture import build_capture

    doc = liquidity_document()
    # Only the seeded tickers: the shared baseline ends long before 2032.
    capture = build_capture(doc, {}, start="2032-03-02", end="2032-03-04", client=seeded)

    assert capture["members"] == _prefixed(EXPECTED_MEMBERS)
    assert list(capture["members"]) == ["2032-03-01", "2032-03-02", "2032-03-03"]


def test_a_strategy_that_reads_the_market_captures_its_market_rows():
    from sigmarail.v3_capture import build_capture
    from sigmarail_lab.v3.runtime import Capture

    document = liquidity_document()
    document["regime"] = {"weights": {"s_ma200_macro": 1.0}, "threshold": 0.5, "confirm_on": 1,
                          "confirm_off": 1, "missing": "block"}
    capture = build_capture(document, {}, start="2032-03-02", end="2032-03-04", client=_FakeScreener(FAKE_ROWS))
    # Only the decision dates that have a row; fields the row lacks are None.
    assert set(capture["market"]) == {"2032-03-01", "2032-03-03"}
    assert capture["market"]["2032-03-01"]["s_ma200_macro"] == 0.75
    assert capture["market"]["2032-03-01"]["s_vix"] is None
    assert Capture.from_json(capture).market_row(date(2032, 3, 2)) is None


def test_capture_reports_progress_per_statement_and_phase():
    """Issue #135: the worker shows which phase the capture is in and how many dates are done."""
    from sigmarail.v3_capture import build_capture

    calls = []
    build_capture(liquidity_document(), {}, start="2032-03-02", end="2032-03-04", client=_FakeScreener(FAKE_ROWS),
                  progress=lambda phase, done, total: calls.append((phase, done, total)))
    assert calls == [("members", 0, 3), ("members", 3, 3)]


def test_capture_of_a_universe_wider_than_one_in_list_stays_under_the_form_field_limit():
    """Issue #141: ClickHouse refuses more than ``http_max_fields`` (1000) query parameters."""
    from sigmarail.v3_capture import build_capture

    # 1500 tickers are members on 2032-03-01 and another on 2032-03-02: the month's 1501 are one
    # list parameter of the prices statement.
    tickers = [f"T{i:04d}" for i in range(1500)]
    rows = {
        "2032-03-01": {t: _row(10.0, 100e6) for t in tickers},
        "2032-03-02": {**{t: _row(11.0, 1e6) for t in tickers}, "Z": _row(5.0, 100e6)},
        "2032-03-03": {"Z": _row(5.0, 100e6)},
    }
    document = liquidity_document()
    document["universe"]["query"]["limit"] = lit(1500)
    client = _FakeScreener(rows)
    capture = build_capture(document, {}, start="2032-03-02", end="2032-03-03", client=client)

    assert [r["ticker"] for r in capture["members"]["2032-03-01"]] == tickers
    assert [r["ticker"] for r in capture["members"]["2032-03-02"]] == ["Z"]
    assert list(capture["bars"]["2032-03-01"]) == tickers and list(capture["bars"]["2032-03-02"]) == ["Z"]
    assert [params["tickers"] for sql, params in client.calls if "FROM daily_prices" in sql] == [[*tickers, "Z"]]
    # The classification counts are one statement too, with list parameters (ADR 0047).
    assert len([sql for sql, _ in client.calls if "classification_pit" in sql]) == 1
    # Every statement sends a handful of parameters, never one per ticker.
    assert max(len(params) for _, params in client.calls) < 10


# --- holding ranks (ADR 0041) ---------------------------------------------------------------

def ranked_document() -> dict:
    """The liquidity document with a liquidity rank among the rows that pass ``where``."""
    doc = liquidity_document()
    doc["universe"]["query"]["fields"]["adv_pct"] = {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc"}
    return doc


#: Ranks among the rows with adv20_dollar >= 20e6 on each date (FAKE_ROWS).
EXPECTED_MEMBER_RANKS = {
    "2032-03-01": {"A": 1.0, "B": 2 / 3},
    "2032-03-02": {"A": 1.0, "C": 0.5},
    "2032-03-03": {"A": 1.0, "D": 0.5},
}
EXPECTED_OTHER_RANKS = {
    # C passed where and fell outside the limit: its ordinary rank of three.
    "2032-03-01": {"C": 1 / 3},
    # B fails where: lowest if added to {A, C} (or {A, D}), so 1/3, not 1 as the only held row.
    "2032-03-02": {"B": 1 / 3},
    "2032-03-03": {"B": 1 / 3},
}


def test_a_capture_with_ranks_is_version_2_and_the_runtime_reads_both_versions():
    from sigmarail.v3_capture import CAPTURE_VERSION, build_capture
    from sigmarail_lab.v3.runtime import Capture

    capture = build_capture(liquidity_document(), {}, start="2032-03-02", end="2032-03-04", client=_FakeScreener(FAKE_ROWS))
    assert CAPTURE_VERSION == 2 and capture["version"] == 2
    old = {**capture, "version": 1}
    assert Capture.from_json(old).rows(date(2032, 3, 2)) == Capture.from_json(capture).rows(date(2032, 3, 2))
    with pytest.raises(ValueError, match="version"):
        Capture.from_json({**capture, "version": 3})


@pytest.mark.integration
def test_capture_ranks_held_rows_against_the_population_on_clickhouse(seeded):
    from sigmarail.universe_v3 import run_held_rows_query
    from sigmarail.v3_capture import build_capture

    document = ranked_document()
    capture = build_capture(document, {}, start="2032-03-02", end="2032-03-04", client=seeded)

    members = {(d, r["ticker"]): r["adv_pct"] for d, rows in capture["members"].items() for r in rows}
    values = {name: param["value"] for name, param in document["params"].items()}
    held = {d: {r["ticker"]: r for r in run_held_rows_query(document["universe"]["query"], d, [f"V3C{t}" for t in ranks],
                                                            values, client=seeded)}
            for d, ranks in EXPECTED_OTHER_RANKS.items()}
    others = {(d, t): r["adv_pct"] for d, rows in held.items() for t, r in rows.items()}
    assert members == pytest.approx({(d, f"V3C{t}"): v for d, ranks in EXPECTED_MEMBER_RANKS.items() for t, v in ranks.items()})
    assert others == pytest.approx({(d, f"V3C{t}"): v for d, ranks in EXPECTED_OTHER_RANKS.items() for t, v in ranks.items()})
    # Every other field is still the ticker's own row.
    assert held["2032-03-02"]["V3CB"]["adv20_dollar"] == 10e6


def test_classification_counts_stay_under_the_form_field_limit_however_wide_and_long():
    """#233 review: the keys parameter is one form field (128 KiB). A wide, long run splits
    into statements of at most CLASSIFICATION_BATCH_KEYS keys, and a date's counts add up."""
    from sigmarail.v3_capture import CLASSIFICATION_BATCH_KEYS, classification_counts

    dates = [f"2032-{m:02d}-{d:02d}" for m in range(1, 13) for d in (1, 15)]  # 24 dates
    members = {d: [{"ticker": f"T{i:04d}"} for i in range(1500)] for d in dates}  # 36,000 rows
    rows = {d: {f"T{i:04d}": {"pit": i % 3 != 0} for i in range(1500)} for d in dates}
    client = _FakeScreener(rows)
    counts = classification_counts(members, client=client)

    calls = [params for sql, params in client.calls if "classification_pit" in sql]
    assert len(calls) == -(-36_000 // CLASSIFICATION_BATCH_KEYS)
    assert all(len(p["keys"]) <= CLASSIFICATION_BATCH_KEYS for p in calls)
    assert max(len(",".join(f"'{k}'" for k in p["keys"]).encode()) for p in calls) < 128 * 1024
    assert all(c == {"rows": 1500, "not_pit": 500} for c in counts.values())


def test_a_parameter_limit_caps_the_universe_and_an_override_changes_the_cap():
    """#273: a v3 Universe ``limit`` set by a declared parameter compiles to the row limit."""
    from sigmarail.v3_capture import build_capture

    doc = liquidity_document()
    doc["params"]["max_names"] = {"type": "number", "value": 2, "min": 1, "max": 10}
    doc["universe"]["query"]["limit"] = ref("max_names", "param")

    def members(params):
        client = _FakeScreener(FAKE_ROWS)
        capture = build_capture(doc, params, start="2032-03-02", end="2032-03-04", client=client)
        limits = {p["row_limit"] for _, p in client.calls if "row_limit" in (p or {})}
        return {d: [r["ticker"] for r in rows] for d, rows in capture["members"].items()}, limits

    declared, limits = members({})
    assert declared == {d: [r["ticker"] for r in rows] for d, rows in EXPECTED_MEMBERS.items()} and limits == {2}
    capped, limits = members({"max_names": 1})
    assert capped == {"2032-03-01": ["A"], "2032-03-02": ["A"], "2032-03-03": ["A"]} and limits == {1}


def test_a_fractional_limit_override_is_refused_before_the_capture_queries():
    """#284 review: an override the limit can't take fails at the start, not in the compiler."""
    from sigmarail_spec.document import DocumentError

    from sigmarail.v3_capture import build_capture

    doc = liquidity_document()
    doc["params"]["max_names"] = {"type": "number", "value": 2, "min": 1, "max": 10}
    doc["universe"]["query"]["limit"] = ref("max_names", "param")
    client = _FakeScreener(FAKE_ROWS)
    with pytest.raises(DocumentError, match="sets the Universe limit"):
        build_capture(doc, {"max_names": 1.5}, start="2032-03-02", end="2032-03-04", client=client)
    assert client.calls == []


# --- reading by month (ADR 0158) -------------------------------------------------------------

#: Three months: a decision date in March, two in April, three in May (the last is the run's end).
MONTHS_ROWS = {
    "2032-03-31": {"A": _row(10.0, 100e6), "B": _row(20.0, 50e6), "C": _row(30.0, 30e6)},
    "2032-04-01": {"A": _row(11.0, 100e6), "B": _row(21.0, 10e6), "C": _row(31.0, 60e6)},
    "2032-04-30": {"A": _row(12.0, 1e6), "B": _row(22.0, 5e6)},
    "2032-05-03": {"A": _row(13.0, 100e6), "B": _row(23.0, 90e6), "D": _row(41.0, 40e6)},
    "2032-05-04": {"B": _row(24.0, 90e6), "D": _row(42.0, 95e6)},
    "2032-05-05": {"B": _row(25.0, 90e6)},
}
MONTHS_MEMBERS = {"2032-03-31": ["A", "B"], "2032-04-01": ["A", "C"], "2032-04-30": [],
                  "2032-05-03": ["A", "B"], "2032-05-04": ["D", "B"]}
MONTHS_RUN = {"start": "2032-04-01", "end": "2032-05-05"}


def filled_look_back_document() -> dict:
    """The liquidity document with the highest of a look-back that is filled in, which is read per date."""
    doc = liquidity_document()
    before = {"type": "lag", "of": ref("adv20_dollar"), "sessions": lit(5)}
    doc["universe"]["query"]["fields"]["top"] = {
        "type": "window", "fn": "max", "of": {"type": "coalesce", "args": [before, lit(0)]}, "sessions": lit(5)}
    return doc


class _ShortOfMemory(_FakeScreener):
    """Refuses, as ClickHouse does, a range statement over more than ``most`` sessions."""

    def __init__(self, rows, most, message="Code: 241. DB::Exception: Query memory limit exceeded: would use 1.1 GiB. "
                                           "(MEMORY_LIMIT_EXCEEDED)"):
        super().__init__(rows)
        self.most, self.message = most, message

    def query(self, sql, parameters=None):
        if "range_start" in (parameters or {}) and len(self.sessions(parameters)) > self.most:
            self.calls.append((sql, dict(parameters)))
            raise RuntimeError(self.message)
        return super().query(sql, parameters)


def _ranges(client) -> list[tuple[bool, str, str]]:
    return [("has(" in sql, p["range_start"], p["range_end"]) for sql, p in client.calls if "range_start" in p]


def _per_date_calls(client) -> list[tuple[bool, str]]:
    return [("has(" in sql, p["as_of"]) for sql, p in client.calls if "as_of" in p]


def _listed(capture) -> dict:
    return {d: [r["ticker"] for r in rows] for d, rows in capture["members"].items()}


def _priced(capture) -> dict:
    return {d: list(bars) for d, bars in capture["bars"].items()}


def test_a_run_is_read_with_one_statement_for_each_month(caplog):
    from sigmarail.v3_capture import build_capture

    client = _FakeScreener(MONTHS_ROWS)
    progress = []
    with caplog.at_level("INFO", logger="sigmarail.v3_capture"):
        capture = build_capture(liquidity_document(), {}, **MONTHS_RUN, client=client,
                                progress=lambda *call: progress.append(call))

    assert _listed(capture) == MONTHS_MEMBERS
    assert _priced(capture) == {d: sorted(tickers) for d, tickers in MONTHS_MEMBERS.items()}
    # Each month starts and ends at the run's own dates.
    months = [("2032-03-31", "2032-03-31"), ("2032-04-01", "2032-04-30"), ("2032-05-03", "2032-05-04")]
    assert _ranges(client) == [(False, *m) for m in months]
    # Its prices are two more: no date of another month is in them.
    assert [[str(d) for d in p["days"]] for sql, p in client.calls if "FROM daily_prices" in sql] == [
        ["2032-03-31"], ["2032-04-01", "2032-04-30"], ["2032-05-03", "2032-05-04"]]
    assert [p["tickers"] for sql, p in client.calls if "FROM daily_prices" in sql] == [["A", "B"], ["A", "C"], ["A", "B", "D"]]
    assert _per_date_calls(client) == []
    assert progress == [("members", 0, 5), ("members", 1, 5), ("members", 3, 5), ("members", 5, 5)]
    assert [r.getMessage() for r in caplog.records] == ["Reading the Universe query for 5 sessions a month at a time"]


def test_a_run_of_a_wide_universe_reads_fewer_dates_in_each_statement(monkeypatch):
    from sigmarail import v3_capture

    monkeypatch.setattr(v3_capture, "MAX_MEMBER_ROWS", 3)  # two stocks a date: one date a statement
    client = _FakeScreener(MONTHS_ROWS)
    capture = v3_capture.build_capture(liquidity_document(), {}, **MONTHS_RUN, client=client)
    assert _ranges(client) == [(False, d, d) for d in MONTHS_MEMBERS]
    assert _listed(capture) == MONTHS_MEMBERS
    # A month's prices are still one statement.
    assert len([1 for sql, _ in client.calls if "FROM daily_prices" in sql]) == 3


def test_a_query_that_fills_in_a_look_back_is_read_per_date_for_the_whole_run(caplog):
    from sigmarail.v3_capture import build_capture

    class Filled(_FakeScreener):
        def query(self, sql, parameters=None):
            result = super().query(sql, parameters)
            if "as_of" in (parameters or {}):
                result = _Result([*result.column_names, "top"], [(*row, 1.5) for row in result.result_rows])
            return result

    client = Filled(MONTHS_ROWS)
    progress = []
    with caplog.at_level("INFO", logger="sigmarail.v3_capture"):
        capture = build_capture(filled_look_back_document(), {}, **MONTHS_RUN, client=client,
                                progress=lambda *call: progress.append(call))
    assert _listed(capture) == MONTHS_MEMBERS
    assert _ranges(client) == []
    assert _per_date_calls(client) == [(False, d) for d in MONTHS_MEMBERS]
    assert progress == [("members", n, 5) for n in range(6)]
    assert [r.getMessage() for r in caplog.records] == [
        "Reading the Universe query for 5 sessions one session at a time, because of this query: it looks back "
        "over sessions at “First known”, which can be known before the stock has every session looked back at inside it"]


def test_a_query_the_range_statements_refuse_is_read_per_date(monkeypatch):
    """No query is refused over a range and accepted per date today, so the refusal is raised here."""
    from sigmarail import universe_v3
    from sigmarail.lang.sql import SqlLoweringError
    from sigmarail.v3_capture import build_capture

    def refuse(*_, **__):
        raise SqlLoweringError("not over a range")

    monkeypatch.setattr(universe_v3, "query_range_rows_to_sql", refuse)
    client = _FakeScreener(MONTHS_ROWS)
    capture = build_capture(liquidity_document(), {}, **MONTHS_RUN, client=client)
    assert _listed(capture) == MONTHS_MEMBERS
    assert _ranges(client) == [] and len(_per_date_calls(client)) == 5


@pytest.mark.parametrize("most, ranges, per_date", [
    # April and May don't fit whole, and each of their dates does.
    (1, [("2032-03-31", "2032-03-31"), ("2032-04-01", "2032-04-30"), ("2032-04-01", "2032-04-01"),
         ("2032-04-30", "2032-04-30"), ("2032-05-03", "2032-05-04"), ("2032-05-03", "2032-05-03"),
         ("2032-05-04", "2032-05-04")], []),
    # Not even one date fits: each is read with the per-date statements.
    (0, [("2032-03-31", "2032-03-31"), ("2032-04-01", "2032-04-30"), ("2032-04-01", "2032-04-01"),
         ("2032-04-30", "2032-04-30"), ("2032-05-03", "2032-05-04"), ("2032-05-03", "2032-05-03"),
         ("2032-05-04", "2032-05-04")],
     [(False, d) for d in MONTHS_MEMBERS]),
])
def test_a_month_clickhouse_has_no_memory_for_is_read_in_smaller_pieces(most, ranges, per_date):
    from sigmarail.v3_capture import build_capture
    from sigmarail_lab.v3.run_package import content_hash

    whole = build_capture(liquidity_document(), {}, **MONTHS_RUN, client=_FakeScreener(MONTHS_ROWS))
    client = _ShortOfMemory(MONTHS_ROWS, most)
    progress = []
    capture = build_capture(liquidity_document(), {}, **MONTHS_RUN, client=client,
                            progress=lambda *call: progress.append(call))
    assert _ranges(client) == [(False, *r) for r in ranges]
    assert _per_date_calls(client) == per_date
    assert content_hash(capture) == content_hash(whole)
    assert progress == [("members", n, 5) for n in range(6)]


def test_any_other_clickhouse_error_ends_the_run_at_once():
    from sigmarail.v3_capture import build_capture

    client = _ShortOfMemory(MONTHS_ROWS, 0, "Code: 159. DB::Exception: Timeout exceeded. (TIMEOUT_EXCEEDED)")
    with pytest.raises(RuntimeError, match="Timeout exceeded"):
        build_capture(liquidity_document(), {}, **MONTHS_RUN, client=client)
    assert _ranges(client) == [(False, "2032-03-31", "2032-03-31")]


def test_a_cancelled_run_stops_after_the_statement_it_is_on():
    from sigmarail.v3_capture import build_capture

    class Stopped(Exception):
        pass

    def progress(phase, done, total):
        if done:
            raise Stopped

    client = _FakeScreener(MONTHS_ROWS)
    with pytest.raises(Stopped):
        build_capture(liquidity_document(), {}, **MONTHS_RUN, client=client, progress=progress)
    assert _ranges(client) == [(False, "2032-03-31", "2032-03-31")]
