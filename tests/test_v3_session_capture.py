"""A paper deployment's per-session capture files (ADR 0099 rules 1-3, as amended; issue #883).

Synthetic data only: the in-memory screener of ``test_v3_capture`` plus an in-memory
``build_state`` for the daily-load marker.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path

import pytest

from tests.test_v3_capture import (
    FAKE_MARKET,
    FAKE_ROWS,
    _FakeScreener,
    _Result,
    liquidity_document,
)
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

SCREENER = "screener_price_tech_daily"
MARKET = "regime_signals_canonical"
BARS = "daily_prices"
COSTS = ["adv20_dollar", "closeunadj"]
DATES = ["2032-03-01", "2032-03-02", "2032-03-03"]
#: The session after each data date: a backtest ending there has decision dates through it.
NEXT = {"2032-03-01": "2032-03-02", "2032-03-02": "2032-03-03", "2032-03-03": "2032-03-04"}

BAR_FIELDS = ["open", "high", "low", "closeunadj", "volume"]
#: As-traded bars. H, held only, has no screener row; Z has no bar on any date; D has none on
#: 03-01; SPY is the benchmark.
FAKE_BARS = {
    "2032-03-01": {"A": (9.5, 10.5, 9.25, 10.0, 1e7), "B": (19.0, 20.5, 18.5, 20.0, 2e6),
                   "C": (29.0, 31.0, 28.0, 30.0, 1e6), "H": (5.0, 5.5, 4.5, 5.25, 4e5),
                   "SPY": (500.0, 505.0, 499.0, 504.0, 7e7)},
    "2032-03-02": {"A": (10.0, 11.5, 10.0, 11.0, 9e6), "B": (20.0, 21.5, 19.5, 21.0, 5e5),
                   "C": (30.0, 32.0, 29.5, 31.0, 2e6), "H": (None, None, None, 5.5, 3e5),
                   "SPY": (504.0, 506.0, 501.0, 502.5, 6e7)},
    "2032-03-03": {"A": (11.0, 12.5, 11.0, 12.0, 8e6), "B": (21.0, 22.5, 20.5, 22.0, 2e5),
                   "D": (39.0, 41.0, 38.0, 40.0, 1e6), "SPY": (502.0, 503.0, 498.0, 499.0, 8e7)},
}
#: {date: {ticker: ([(action, value)], [(later split date, ratio)])}}, as the actions query answers.
FAKE_ACTIONS = {
    "2032-03-02": {"B": ([("split", 2.0), ("dividend", 0.25)], []), "H": ([("dividend", None)], []),
                   "C": ([("dividend", 0.1)], [(date(2032, 3, 3), 2.0), (date(2032, 3, 4), 1.5)]),
                   "SPY": ([("dividend", 1.75)], [])},
}


class _Warehouse(_FakeScreener):
    """The fake screener, with cost rows, price bars, corporate actions, a ``build_state`` of date
    pieces and a market row for every date marked loaded."""

    def __init__(self, rows, pieces=None):
        super().__init__(rows)
        #: SPY's market rows: the fake screener's, and 03-02's, which a loaded date has.
        self.market = {**FAKE_MARKET, "2032-03-02": {"s_ma200_macro": 0.5, "s_breadth200": 0.5,
                                                     "s_breadth50": 0.5}}
        self.pieces = dict(pieces if pieces is not None else
                           {(t, d): 1000 + i for i, d in enumerate(sorted(rows)) for t in (SCREENER, MARKET, BARS)})
        #: Called after the first marker read: a load during the capture.
        self.after_marker = None

    def query(self, sql, parameters=None):
        if "build_state" in sql:
            self.calls.append((sql, dict(parameters or {})))
            if "end" in parameters:  # a backtest's marker, one number for every date up to its end
                end = parameters["end"].isoformat()
                return _Result(["marker"], [(str(sum(
                    fp for (t, d), fp in self.pieces.items() if t in parameters["tables"] and d <= end)),)])
            day = parameters["day"].isoformat()
            out = [(t, str(self.pieces[(t, day)])) for t in parameters["tables"] if (t, day) in self.pieces]
            if self.after_marker is not None:
                hook, self.after_marker = self.after_marker, None
                hook(self)
            return _Result(["table", "fp"], out)
        if "days" in (parameters or {}):  # a backtest's bars, many dates to a statement (ADR 0159)
            self.calls.append((sql, dict(parameters)))
            return _Result(["date", "ticker", *BAR_FIELDS], [
                (d.isoformat(), t, *[round((row[3] if v is None else v) * 10000) for v in row[:4]], row[4])
                for d in parameters["days"] for t, row in FAKE_BARS.get(d.isoformat(), {}).items()
                if t in parameters["tickers"]])
        if "after" in (parameters or {}):  # and its dividends and splits
            self.calls.append((sql, dict(parameters)))
            return _Result(["ticker", "date", "action", "value"], sorted({
                row for day, found in FAKE_ACTIONS.items() for t, (effective, later) in found.items()
                if t in parameters["tickers"]
                for row in [*((t, day, action, str(value)) for action, value in effective if value is not None),
                            *((t, split.isoformat(), "split", str(ratio)) for split, ratio in later)]}))
        if "FROM actions" in sql or f"FROM {BARS}" in sql:
            self.calls.append((sql, dict(parameters or {})))
            rows = (FAKE_ACTIONS if "FROM actions" in sql else FAKE_BARS).get(parameters["day"].isoformat(), {})
            names = ["effective", "later_splits"] if "FROM actions" in sql else BAR_FIELDS
            return _Result(["ticker", *names], [(t, *rows[t]) for t in sorted(rows) if t in parameters["tickers"]])
        if MARKET in sql:
            from sigmarail_spec.document import MARKET_FIELDS

            self.calls.append((sql, dict(parameters or {})))
            names = [f.name for f in MARKET_FIELDS]
            wanted = {d.isoformat() for d in parameters["dates"]}
            rows = [(d, *[self.market[d].get(n) for n in names]) for d in sorted(self.market) if d in wanted]
            return _Result(["d", *names], rows)
        if "ORDER BY date, ticker" in sql:  # cost rows (ADR 0046)
            self.calls.append((sql, dict(parameters or {})))
            fields = [f for f in COSTS if f"`{f}`" in sql]
            wanted = set(parameters["tickers"])
            rows = [(d.isoformat(), t, *[self.rows[d.isoformat()][t][f] for f in fields])
                    for d in sorted(parameters["dates"]) for t in sorted(self.rows.get(d.isoformat(), {}))
                    if t in wanted]
            return _Result(["d", "ticker", *fields], rows)
        return super().query(sql, parameters)


def market_document() -> dict:
    doc = liquidity_document()
    doc["regime"] = {"weights": {"s_ma200_macro": 1.0}, "threshold": 0.5, "confirm_on": 1,
                     "confirm_off": 1, "missing": "block"}
    return doc


def produce(tmp_path, client, day, *, document=None, held=(), costs=COSTS, **options):
    from sigmarail.v3_session_capture import produce_session_capture

    return produce_session_capture(tmp_path, document or market_document(), {}, data_date=day, held=held,
                                   client=client, cost_fields=costs, **options)


def index_lines(tmp_path) -> list[str]:
    return (tmp_path / "capture" / "index.jsonl").read_text(encoding="utf-8").splitlines()


# --- the producer's content -------------------------------------------------------------------

def test_each_date_equals_the_backtest_capture_of_a_run_through_it(tmp_path):
    """Members with their bars, actions and cost rows, the market row and the classification equal a
    backtest's entry for the date. A backtest's file has no others (ADR 0159)."""
    from sigmarail.v3_capture import build_capture

    client = _Warehouse(FAKE_ROWS)
    for day in DATES:
        result = produce(tmp_path, client, day)
        assert result.status == "written"
        written = json.loads(result.path.read_bytes())
        backtest = build_capture(market_document(), {}, start="2032-03-02", end=NEXT[day],
                                 client=_Warehouse(FAKE_ROWS), cost_fields=COSTS)
        assert list(backtest["members"])[-1] == day
        assert written["members"] == {day: backtest["members"][day]}
        assert backtest["others"] == {}
        listed = {row["ticker"] for row in backtest["members"][day]}
        for section in ("bars", "actions", "cost_rows"):
            assert {t: v for t, v in written[section][day].items() if t in listed} == backtest[section][day]
        assert written["market"] == ({day: backtest["market"][day]} if day in backtest["market"] else {})
        assert written["classification"] == {day: backtest["classification"][day]}
        assert written["cost_fields"] == COSTS
        for key in ("kind", "version", "fields", "query_sql_hash"):
            assert written[key] == backtest[key]
    # 03-02's others: B, a member on 03-01 that the 03-02 query drops.
    assert json.loads((tmp_path / "capture" / "2032-03-02.json").read_bytes())["others"] == {
        "2032-03-02": {"B": {"ticker": "B", "closeunadj": 21.0, "adv20_dollar": 10e6}}}


def test_others_add_held_tickers_and_never_future_members(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    # C is held on 03-01 without being a member; D, a member only from 03-03, isn't an other yet.
    first = json.loads(produce(tmp_path, client, "2032-03-01", held=["C", "D"]).path.read_bytes())
    assert first["others"] == {"2032-03-01": {"C": {"ticker": "C", "closeunadj": 30.0, "adv20_dollar": 30e6}}}
    # A held ticker's cost row is captured, as an other's is.
    assert set(first["cost_rows"]["2032-03-01"]) == {"A", "B", "C"}
    # The held-rows query asked only for C and D (A and B are members).
    held_calls = [p for sql, p in client.calls if "has(" in sql and "classification_pit" not in sql
                  and "build_state" not in sql]
    assert [next(v for v in p.values() if isinstance(v, list)) for p in held_calls] == [["C", "D"]]


def test_a_strategy_without_the_market_reads_only_the_screener_and_bar_markers(tmp_path):
    from sigmarail.v3_session_capture import marker_tables

    client = _Warehouse(FAKE_ROWS, pieces={(SCREENER, "2032-03-01"): 7, (BARS, "2032-03-01"): 6})
    result = produce(tmp_path, client, "2032-03-01", document=liquidity_document(), costs=())
    written = json.loads(result.path.read_bytes())
    assert "market" not in written and "cost_rows" not in written
    assert written["loaded"] == {SCREENER: "7", BARS: "6"}
    assert marker_tables(liquidity_document()) == [BARS, SCREENER]
    assert marker_tables(market_document()) == [BARS, MARKET, SCREENER]


# --- price bars, dividends, splits and the benchmark (ADR 0150 rules 3 and 8) ---------------------

def _bar(day, ticker) -> dict:
    return dict(zip(BAR_FIELDS, FAKE_BARS[day][ticker]))


def test_the_file_has_the_bar_of_every_member_dropped_and_held_ticker(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-01")
    # 03-02's members are A and C; the query dropped B; H and Z are held, without a screener row.
    result = produce(tmp_path, client, "2032-03-02", held=["B", "H", "Z"])
    written = json.loads(result.path.read_bytes())
    assert [r["ticker"] for r in written["members"]["2032-03-02"]] == ["A", "C"]
    assert set(written["others"]["2032-03-02"]) == {"B"}
    assert written["bars"] == {"2032-03-02": {
        "A": {"open": 10.0, "high": 11.5, "low": 10.0, "closeunadj": 11.0, "volume": 9e6},
        "B": {"open": 20.0, "high": 21.5, "low": 19.5, "closeunadj": 21.0, "volume": 5e5},
        "C": {"open": 30.0, "high": 32.0, "low": 29.5, "closeunadj": 31.0, "volume": 2e6},
        # The source's open, high and low are unknown, so they stay unknown.
        "H": {"open": None, "high": None, "low": None, "closeunadj": 5.5, "volume": 3e5},
        "Z": None}}


def test_a_ticker_without_a_bar_that_day_has_none_and_not_an_earlier_days(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    for day in DATES:
        result = produce(tmp_path, client, day, held=["H"])
    # H traded on 03-01 and 03-02; C, a member on 03-02, has no 03-03 bar either.
    assert json.loads(result.path.read_bytes())["bars"] == {"2032-03-03": {
        "A": _bar("2032-03-03", "A"), "B": _bar("2032-03-03", "B"), "C": None, "D": _bar("2032-03-03", "D"),
        "H": None}}


def test_the_file_has_the_dates_dividends_splits_and_benchmark(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-01", benchmark="SPY")
    result = produce(tmp_path, client, "2032-03-02", held=["B", "H"], benchmark="SPY")
    first = json.loads((tmp_path / "capture" / "2032-03-01.json").read_bytes())
    written = json.loads(result.path.read_bytes())
    assert first["actions"] == {"2032-03-01": {}}
    assert first["benchmark"] == {"2032-03-01": {"ticker": "SPY", "closeunadj": 504.0, "actions": []}}
    assert written["actions"] == {"2032-03-02": {
        "B": [{"action": "dividend", "value": 0.25}, {"action": "split", "value": 2.0}],
        # 0.1 a share after the later 2:1 and 3:2 splits was 0.1 x 2 x 1.5 a share that day.
        "C": [{"action": "dividend", "value": 0.3}],
        "H": [{"action": "dividend", "value": None}]}}
    assert written["benchmark"] == {"2032-03-02": {
        "ticker": "SPY", "closeunadj": 502.5, "actions": [{"action": "dividend", "value": 1.75}]}}
    # The benchmark is not one of the file's tickers.
    assert "SPY" not in written["bars"]["2032-03-02"]


def test_a_benchmark_without_a_bar_has_no_close_and_without_a_benchmark_there_is_no_key(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    missing = json.loads(produce(tmp_path / "a", client, "2032-03-01", benchmark="Z").path.read_bytes())
    assert missing["benchmark"] == {"2032-03-01": {"ticker": "Z", "closeunadj": None, "actions": []}}
    assert "benchmark" not in json.loads(produce(tmp_path / "b", client, "2032-03-01").path.read_bytes())


def test_nothing_is_written_before_the_bars_are_loaded(tmp_path):
    from sigmarail.v3_session_capture import NotLoaded, find_corrections

    client = _Warehouse(FAKE_ROWS)
    del client.pieces[(BARS, "2032-03-01")]
    with pytest.raises(NotLoaded) as caught:
        produce(tmp_path, client, "2032-03-01")
    assert caught.value.missing == [BARS]
    assert not (tmp_path / "capture" / "2032-03-01.json").exists()
    client.pieces[(BARS, "2032-03-01")] = 1000
    assert produce(tmp_path, client, "2032-03-01").status == "written"
    client.pieces[(BARS, "2032-03-01")] = 1001  # bars loaded again later
    assert [(c.table, c.recorded, c.current) for c in find_corrections(tmp_path, client)] == [(BARS, "1000", "1001")]


def test_the_same_inputs_give_the_same_bytes_and_hash(tmp_path):
    runs = [produce(tmp_path / name, _Warehouse(FAKE_ROWS), "2032-03-02", held=held, benchmark="SPY")
            for name, held in (("a", ["H", "B", "Z"]), ("b", ["Z", "B", "H"]))]
    assert runs[0].path.read_bytes() == runs[1].path.read_bytes() and runs[0].sha256 == runs[1].sha256
    # The bars and actions are in those bytes.
    assert {"bars", "actions", "benchmark"} <= set(json.loads(runs[0].path.read_bytes()))


def test_a_backtests_capture_has_the_prices_of_the_listed_stocks_only():
    from sigmarail.v3_capture import build_capture

    client = _Warehouse(FAKE_ROWS)
    capture = build_capture(market_document(), {}, start="2032-03-02", end="2032-03-04", client=client,
                            cost_fields=COSTS)
    assert capture["bars"] == {"2032-03-01": {"A": _bar("2032-03-01", "A"), "B": _bar("2032-03-01", "B")},
                               "2032-03-02": {"A": _bar("2032-03-02", "A"), "C": _bar("2032-03-02", "C")},
                               "2032-03-03": {"A": _bar("2032-03-03", "A"), "D": _bar("2032-03-03", "D")}}
    # B's dividend and split are of a date that doesn't list it.
    assert capture["actions"] == {"2032-03-01": {}, "2032-03-02": {"C": [{"action": "dividend", "value": 0.3}]},
                                  "2032-03-03": {}}
    assert "benchmark" not in capture


DB = "t1573_session_bars"


@pytest.fixture
def prices(sigmarail_clickhouse_service):
    """An empty database with the ``daily_prices`` and ``actions`` tables."""
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    import clickhouse_connect

    from sigmarail.sql_script import split_sql_statements

    def connect(database):
        return clickhouse_connect.get_client(
            host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
            port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
            username="default", password="", database=database)

    schema = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
    statements = [s for name in ("007-schema-daily_prices.sql", "01-schema-data-tables.sql")
                  for s in split_sql_statements((schema / name).read_text(encoding="utf-8"))]
    tables = [s for s in statements if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (daily_prices|actions)\s*$", s)]
    assert len(tables) == 2
    admin = connect("default")
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = connect(DB)
    for statement in tables:
        client.command(statement)
    yield client
    admin.command(f"DROP DATABASE IF EXISTS {DB}")


OLD, NEW = "2032-03-04 18:00:00", "2032-03-04 19:00:00"
PRICE_ROWS = f"""
INSERT INTO daily_prices (ticker, date, open, high, low, close, volume, closeunadj, lastupdated) VALUES
('SPL', '2032-03-02', 1, 1, 1, 1, 1, 1, '{OLD}'),
('SPL', '2032-03-02', 24.5, 26, 24, 25, 4000, 100, '{NEW}'),
('PLN', '2032-03-01', 7, 7, 7, 7, 700, 7, '{OLD}'),
('PLN', '2032-03-02', NULL, 8.5, 7.5, 8, 800, 8, '{OLD}'),
('OLD', '2032-03-01', 5, 5, 5, 5, 500, 5, '{OLD}'),
('NOV', '2032-03-02', 5, 5, 5, 5, NULL, 5, '{OLD}'),
('OUT', '2032-03-02', 5, 5, 5, 5, 500, 5, '{OLD}'),
('THR', '2032-03-02', 2, 4, 1, 3, 1001, 10, '{OLD}'),
('ZCL', '2032-03-02', 5, 5, 5, 0, 500, 5, '{OLD}'),
('ZUN', '2032-03-02', 5, 5, 5, 5, 500, 0, '{OLD}'),
('NUN', '2032-03-02', 5, 5, 5, 5, 500, NULL, '{OLD}'),
('PLN', '2032-03-04', 8, 8, 8, 8, 800, 8, '{OLD}')"""
ACTION_ROWS = f"""
INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) VALUES
('2032-03-02', 'dividend', 'SPL', 'Spl', 9, '', '', '{OLD}'),
('2032-03-02', 'dividend', 'SPL', 'Spl', 0.25, '', '', '{NEW}'),
('2032-03-02', 'dividend', 'SPL', 'Spl', 0.25, 'N/A', 'N/A', '{NEW}'),
('2032-03-02', 'split', 'SPL', 'Spl', 3, '', '', '{OLD}'),
('2032-03-03', 'split', 'SPL', 'Spl', 2, '', '', '{OLD}'),
('2032-03-03', 'split', 'SPL', 'Spl', 2, 'N/A', 'N/A', '{OLD}'),
('2032-03-04', 'split', 'SPL', 'Spl', 2, '', '', '{OLD}'),
('2032-03-05', 'split', 'SPL', 'Spl', 5, '', '', '{OLD}'),
('2032-03-02', 'dividend', 'PLN', 'Pln', NULL, '', '', '{OLD}'),
('2032-03-02', 'listed', 'PLN', 'Pln', 1, '', '', '{OLD}'),
('2032-03-03', 'dividend', 'OLD', 'Old', 1, '', '', '{OLD}'),
('2032-03-02', 'dividend', 'OUT', 'Out', 1, '', '', '{OLD}')"""


@pytest.mark.integration
def test_bars_and_actions_on_clickhouse_are_as_traded_on_the_date(prices):
    """SPL split 2:1 on 03-03 and again on 03-04, so its 03-02 bar is stored at a quarter of its
    price and four times its volume, and its dividend at a quarter of its cash. The 03-05 split is
    after the last loaded price, so nothing is restated for it. THR's ratio is 10/3: its prices are
    rounded to four decimals and its volume (300.3) to whole shares. ZCL (close 0), ZUN and NUN
    (closeunadj 0 and unknown) and NOV (volume unknown) have no bar."""
    from sigmarail.v3_capture import action_rows, bar_rows

    prices.command(PRICE_ROWS)
    prices.command(ACTION_ROWS)
    tickers = ["NOV", "NUN", "OLD", "PLN", "SPL", "THR", "ZCL", "ZUN"]
    assert bar_rows("2032-03-02", tickers, client=prices) == {
        "PLN": {"open": None, "high": 8.5, "low": 7.5, "closeunadj": 8.0, "volume": 800.0},
        "SPL": {"open": 98.0, "high": 104.0, "low": 96.0, "closeunadj": 100.0, "volume": 1000.0},
        "THR": {"open": 6.6667, "high": 13.3333, "low": 3.3333, "closeunadj": 10.0, "volume": 300.0}}
    assert action_rows("2032-03-02", tickers, client=prices) == {
        "PLN": [{"action": "dividend", "value": None}],
        "SPL": [{"action": "dividend", "value": 1.0}, {"action": "split", "value": 3.0}]}


#: Friday 03-05, Monday 03-08 and Tuesday 03-09 are sessions.
WEEKEND_PRICES = f"""
INSERT INTO daily_prices (ticker, date, open, high, low, close, volume, closeunadj, lastupdated) VALUES
('WKD', '2032-03-05', 5, 5, 5, 5, 500, 5, '{OLD}'),
('WKD', '2032-03-08', 5, 5, 5, 5, 500, 5, '{OLD}'),
('WKD', '2032-03-09', 5, 5, 5, 5, 500, 5, '{OLD}')"""


@pytest.mark.integration
def test_a_row_dated_on_a_weekend_is_in_the_next_sessions_file_only(prices):
    """As LEAN's provider applies it. WKD's dividends are restated by the splits after the file's
    date: 0.5 x 2 x 3 on Friday, 0.25 x 3 on Monday. MON's Saturday dividend is per share after
    Monday's split, which is in the same file."""
    from sigmarail.v3_capture import action_rows

    prices.command(WEEKEND_PRICES)
    prices.command(f"""
INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) VALUES
('2032-03-04', 'dividend', 'WKD', 'Wkd', 7, '', '', '{OLD}'),
('2032-03-05', 'dividend', 'WKD', 'Wkd', 0.5, '', '', '{OLD}'),
('2032-03-06', 'dividend', 'WKD', 'Wkd', 0.25, '', '', '{OLD}'),
('2032-03-06', 'dividend', 'WKD', 'Wkd', 0.25, 'N/A', 'N/A', '{OLD}'),
('2032-03-07', 'split', 'WKD', 'Wkd', 2, '', '', '{OLD}'),
('2032-03-08', 'dividend', 'WKD', 'Wkd', 0.25, '', '', '{OLD}'),
('2032-03-09', 'dividend', 'WKD', 'Wkd', 0.1, '', '', '{OLD}'),
('2032-03-09', 'split', 'WKD', 'Wkd', 3, '', '', '{OLD}'),
('2032-03-06', 'dividend', 'MON', 'Mon', 0.4, '', '', '{OLD}'),
('2032-03-08', 'split', 'MON', 'Mon', 2, '', '', '{OLD}')""")
    files = {day: action_rows(day, ["MON", "WKD"], client=prices)
             for day in ("2032-03-05", "2032-03-08", "2032-03-09")}
    assert files == {
        # No session before the first one: only its own rows, not 03-04's.
        "2032-03-05": {"WKD": [{"action": "dividend", "value": 3.0}]},
        "2032-03-08": {
            "MON": [{"action": "dividend", "value": 0.4}, {"action": "split", "value": 2.0}],
            # Saturday's and Monday's equal payments are two events; Saturday's repeated row is one.
            "WKD": [{"action": "dividend", "value": 0.75}, {"action": "dividend", "value": 0.75},
                    {"action": "split", "value": 2.0}]},
        "2032-03-09": {"WKD": [{"action": "dividend", "value": 0.1}, {"action": "split", "value": 3.0}]}}


@pytest.mark.integration
def test_a_dividend_or_split_of_zero_or_below_is_not_an_event(prices):
    """LEAN's provider drops them. An unknown value is kept, as unknown."""
    from sigmarail.v3_capture import action_rows

    prices.command(WEEKEND_PRICES)
    prices.command(f"""
INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) VALUES
('2032-03-08', 'dividend', 'ZRO', 'Zro', 0, '', '', '{OLD}'),
('2032-03-08', 'split', 'ZRO', 'Zro', 0, '', '', '{OLD}'),
('2032-03-08', 'dividend', 'NEG', 'Neg', -1, '', '', '{OLD}'),
('2032-03-08', 'split', 'NEG', 'Neg', 2, '', '', '{OLD}'),
('2032-03-08', 'dividend', 'UNK', 'Unk', NULL, '', '', '{OLD}')""")
    assert action_rows("2032-03-08", ["NEG", "UNK", "ZRO"], client=prices) == {
        "NEG": [{"action": "split", "value": 2.0}],
        "UNK": [{"action": "dividend", "value": None}]}


# --- the file and its index line ---------------------------------------------------------------

def test_the_file_is_canonical_json_and_its_line_holds_its_hash(tmp_path):
    from sigmarail_lab.v3.run_package import canonical_json, content_hash
    from sigmarail_lab.v3.runtime import Capture

    client = _Warehouse(FAKE_ROWS)
    result = produce(tmp_path, client, "2032-03-01")
    data = result.path.read_bytes()
    payload = json.loads(data)
    assert result.path == tmp_path / "capture" / "2032-03-01.json"
    assert data == canonical_json(payload).encode("utf-8")
    assert result.sha256 == "sha256:" + hashlib.sha256(data).hexdigest() == content_hash(payload)
    assert index_lines(tmp_path) == [json.dumps({"date": "2032-03-01", "sha256": result.sha256},
                                                separators=(",", ":"))]
    # The marker's fingerprint of each table the date read.
    assert payload["loaded"] == {BARS: "1000", MARKET: "1000", SCREENER: "1000"}
    # One date of the version 2 format: the runtime reads it.
    parsed = Capture.from_json(payload)
    assert [r["ticker"] for r in parsed.rows(date(2032, 3, 1))] == ["A", "B"]
    assert parsed.market_row(date(2032, 3, 1))["s_ma200_macro"] == 0.75
    assert not list((tmp_path / "capture").glob(".*.tmp"))


def test_a_written_date_is_never_rewritten(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    first = produce(tmp_path, client, "2032-03-01")
    before = first.path.read_bytes()
    # Different screener rows now, same marker: the file is not touched and no line is added.
    changed = copy.deepcopy(FAKE_ROWS)
    changed["2032-03-01"]["A"]["closeunadj"] = 99.0
    client.rows = changed
    again = produce(tmp_path, client, "2032-03-01")
    assert again.status == "exists" and again.sha256 == first.sha256 and not again.corrections
    assert first.path.read_bytes() == before
    assert len(index_lines(tmp_path)) == 1


def test_a_reload_after_the_file_was_written_is_a_correction_and_the_file_stays(tmp_path):
    from sigmarail.v3_session_capture import find_corrections

    client = _Warehouse(FAKE_ROWS)
    for day in DATES[:2]:
        produce(tmp_path, client, day)
    before = (tmp_path / "capture" / "2032-03-01.json").read_bytes()
    assert find_corrections(tmp_path, client) == []

    client.pieces[(SCREENER, "2032-03-01")] = 5555  # 03-01 loaded again, with other rows
    again = produce(tmp_path, client, "2032-03-01")
    assert again.status == "corrected"
    assert [(c.data_date, c.table, c.recorded, c.current) for c in again.corrections] == [
        ("2032-03-01", SCREENER, "1000", "5555")]
    assert "loaded again" in again.corrections[0].message()
    assert (tmp_path / "capture" / "2032-03-01.json").read_bytes() == before
    assert len(index_lines(tmp_path)) == 2

    del client.pieces[(MARKET, "2032-03-02")]  # 03-02's market date piece is being rebuilt
    found = find_corrections(tmp_path, client)
    assert [(c.data_date, c.table, c.current) for c in found] == [
        ("2032-03-01", SCREENER, "5555"), ("2032-03-02", MARKET, None)]


def test_a_dividend_or_split_that_arrives_after_the_file_is_found_for_the_tickers_held(tmp_path, monkeypatch):
    from sigmarail.v3_session_capture import LateAction, find_late_actions

    client = _Warehouse(FAKE_ROWS)
    for day in DATES[:2]:
        produce(tmp_path, client, day, held=["H"])
    before = (tmp_path / "capture" / "2032-03-02.json").read_bytes()
    held = {"2032-03-01": ["A"], "2032-03-02": ["A", "B", "H"], "2032-03-03": ["A"]}  # 03-03 has no file yet
    assert find_late_actions(tmp_path, held, client) == []

    monkeypatch.setitem(FAKE_ACTIONS, "2032-03-02", {
        "A": ([("dividend", 0.5), ("split", 3.0)], []),
        "B": ([("split", 2.0), ("dividend", 0.3)], []),  # only the amount changed
        "H": ([("dividend", 0.2)], []),  # the file has it with no amount, so it added nothing
        "C": ([("dividend", 0.1), ("split", 5.0)], [])})  # not held
    monkeypatch.setitem(FAKE_ACTIONS, "2032-03-03", {"A": ([("dividend", 0.5)], [])})
    found = [LateAction("2032-03-02", "A", "dividend"), LateAction("2032-03-02", "A", "split"),
             LateAction("2032-03-02", "H", "dividend")]
    assert find_late_actions(tmp_path, held, client) == found
    assert (tmp_path / "capture" / "2032-03-02.json").read_bytes() == before

    # While the prices of the date before are being rebuilt, its session can't be told.
    piece = client.pieces.pop((BARS, "2032-03-01"))
    assert find_late_actions(tmp_path, held, client) == []
    client.pieces[(BARS, "2032-03-01")] = piece
    assert find_late_actions(tmp_path, held, client) == found


def test_a_stop_between_the_file_and_its_line_is_finished_by_the_next_run(tmp_path):
    client = _Warehouse(FAKE_ROWS)
    first = produce(tmp_path, client, "2032-03-01")
    (tmp_path / "capture" / "index.jsonl").unlink()
    again = produce(tmp_path, client, "2032-03-01")
    assert again.status == "indexed" and again.sha256 == first.sha256
    assert index_lines(tmp_path) == [json.dumps({"date": "2032-03-01", "sha256": first.sha256},
                                                separators=(",", ":"))]


@pytest.mark.parametrize("cut", [1, 20, "all_but_newline"])
def test_a_crash_mid_append_leaves_the_next_pass_working(tmp_path, caplog, cut):
    """A crash while the index line is appended leaves the date's file and a torn last line
    (#932). The torn line was never a record: reading skips it with a warning, the next run
    cuts it and appends the date's line, and every complete line is kept."""
    from sigmarail.v3_session_capture import read_index

    client = _Warehouse(FAKE_ROWS)
    first = produce(tmp_path, client, DATES[0])
    second = produce(tmp_path, client, DATES[1])
    index = tmp_path / "capture" / "index.jsonl"
    whole = index.read_bytes()
    keep = len(whole) - (1 if cut == "all_but_newline" else len(whole.splitlines()[-1]) + 1 - cut)
    index.write_bytes(whole[:keep])  # the crash: 03-02's file is written, its line is torn
    assert not index.read_bytes().endswith(b"\n")

    with caplog.at_level("WARNING", logger="sigmarail.v3_session_capture"):
        assert read_index(tmp_path) == [{"date": DATES[0], "sha256": first.sha256}]
    assert "torn" in caplog.text

    again = produce(tmp_path, client, DATES[1])
    assert again.status == "indexed" and again.sha256 == second.sha256
    third = produce(tmp_path, client, DATES[2])
    assert third.status == "written"
    assert read_index(tmp_path) == [{"date": d, "sha256": r.sha256}
                                    for d, r in zip(DATES, (first, second, third))]
    assert index.read_bytes().startswith(whole)  # the cut line came back whole, as it was
    assert index.read_bytes().endswith(b"\n") and len(index_lines(tmp_path)) == 3


def test_a_torn_line_before_the_last_is_corruption_and_fails_loudly(tmp_path):
    """A torn line with complete lines after it is not a crash the producer can repair (#932):
    reading refuses the index, and nothing is appended."""
    from sigmarail.v3_session_capture import CaptureIndexError, read_index

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, DATES[0])
    index = tmp_path / "capture" / "index.jsonl"
    torn = index.read_bytes()[:20]
    produce(tmp_path, client, DATES[1])
    index.write_bytes(torn + index.read_bytes())  # a torn line, then two complete ones
    before = index.read_bytes()
    with pytest.raises(CaptureIndexError, match="line 1"):
        read_index(tmp_path)
    with pytest.raises(CaptureIndexError, match="line 1"):
        produce(tmp_path, client, DATES[2])
    assert index.read_bytes() == before
    assert not (tmp_path / "capture" / f"{DATES[2]}.json").exists()


# --- the daily-load marker ---------------------------------------------------------------------

def test_no_marker_for_every_table_read_writes_nothing(tmp_path):
    from sigmarail.v3_session_capture import NotLoaded

    client = _Warehouse(FAKE_ROWS)
    del client.pieces[(MARKET, "2032-03-01")]
    with pytest.raises(NotLoaded) as caught:
        produce(tmp_path, client, "2032-03-01")
    assert caught.value.missing == [MARKET]
    # The producer did not start: only the marker was read.
    assert all("build_state" in sql for sql, _ in client.calls)
    assert not (tmp_path / "capture" / "2032-03-01.json").exists()
    assert not (tmp_path / "capture" / "index.jsonl").exists()


def test_a_load_while_the_capture_runs_writes_nothing(tmp_path):
    from sigmarail.v3_session_capture import NotLoaded

    client = _Warehouse(FAKE_ROWS)
    client.after_marker = lambda c: c.pieces.__setitem__((SCREENER, "2032-03-01"), 4242)
    with pytest.raises(NotLoaded, match="loaded again while the capture ran"):
        produce(tmp_path, client, "2032-03-01")
    assert not (tmp_path / "capture" / "2032-03-01.json").exists()
    # The next run, on a settled marker, writes the date with the new fingerprint.
    assert json.loads(produce(tmp_path, client, "2032-03-01").path.read_bytes())["loaded"][SCREENER] == "4242"


def test_a_missing_market_row_while_marked_loaded_writes_nothing(tmp_path):
    """A rebuild keeps D's market piece while it rewrites D's row: between its delete and its
    insert, the row is gone. An empty market would be read as the regime's ``missing`` setting."""
    from sigmarail.v3_session_capture import NotLoaded

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-01")
    before = index_lines(tmp_path)
    del client.market["2032-03-02"]
    assert (MARKET, "2032-03-02") in client.pieces
    with pytest.raises(NotLoaded, match="market row missing while marked loaded") as caught:
        produce(tmp_path, client, "2032-03-02")
    assert caught.value.missing == [MARKET]
    assert any(MARKET in sql and "build_state" not in sql for sql, _ in client.calls)
    assert not (tmp_path / "capture" / "2032-03-02.json").exists()
    assert not list((tmp_path / "capture").glob(".*.tmp"))
    assert index_lines(tmp_path) == before
    # The next run, after the row is inserted again, writes the date.
    client.market["2032-03-02"] = {"s_ma200_macro": 0.5}
    assert produce(tmp_path, client, "2032-03-02").status == "written"
    assert len(index_lines(tmp_path)) == 2


def stage_document() -> dict:
    """The liquidity strategy with a sibling field (weekly stage) as its last sort key."""
    doc = liquidity_document()
    doc["universe"]["query"].setdefault("order_by", []).append(
        {"expr": {"type": "ref", "ns": "row", "field": "price_vs_sma30w"}, "direction": "desc"})
    return doc


STAGE = "screener_stage_weekly_daily"


def test_a_capture_waits_for_every_sibling_table_its_query_reads(tmp_path):
    """#987: the siblings populate after the spine; a capture in between would read them as unknown."""
    from sigmarail.v3_session_capture import NotLoaded, marker_tables

    assert marker_tables(stage_document()) == [BARS, SCREENER, STAGE]
    assert marker_tables(liquidity_document(), ["inst_shrholders"]) == [
        BARS, "screener_ownership_daily", SCREENER]
    client = _Warehouse(FAKE_ROWS, pieces={(SCREENER, "2032-03-01"): 7, (BARS, "2032-03-01"): 6})
    with pytest.raises(NotLoaded) as wait:
        produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert STAGE in str(wait.value)
    assert not (tmp_path / "capture" / "2032-03-01.json").exists(), "nothing is written before the sibling loads"

    client.pieces[(STAGE, "2032-03-01")] = 8
    result = produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert result.status == "written"
    assert json.loads(result.path.read_bytes())["loaded"] == {BARS: "6", SCREENER: "7", STAGE: "8"}


def test_a_sibling_table_loaded_again_is_reported_as_a_correction(tmp_path):
    from sigmarail.v3_session_capture import find_corrections

    client = _Warehouse(FAKE_ROWS, pieces={(SCREENER, "2032-03-01"): 7, (STAGE, "2032-03-01"): 8,
                                           (BARS, "2032-03-01"): 6})
    produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert find_corrections(tmp_path, client) == []
    client.pieces[(STAGE, "2032-03-01")] = 9
    again = produce(tmp_path, client, "2032-03-01", document=stage_document(), costs=())
    assert again.status == "corrected"
    assert [(c.table, c.recorded, c.current) for c in again.corrections] == [(STAGE, "8", "9")]
    assert [c.table for c in find_corrections(tmp_path, client)] == [STAGE]


def test_the_marker_reads_date_pieces_of_build_state():
    from sigmarail.v3_session_capture import loaded_marker

    client = _Warehouse(FAKE_ROWS)
    assert loaded_marker(client, [SCREENER, MARKET], "2032-03-02") == {SCREENER: "1001", MARKET: "1001"}
    sql, params = client.calls[-1]
    assert "build_state FINAL" in sql and "kind = 'date'" in sql
    assert params == {"tables": [MARKET, SCREENER], "day": date(2032, 3, 2)}


# --- refusals ----------------------------------------------------------------------------------

def test_dates_are_written_in_order_and_earlier_files_must_match_the_index(tmp_path):
    from sigmarail.v3_session_capture import CaptureIndexError

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-02")
    with pytest.raises(CaptureIndexError, match="date order"):
        produce(tmp_path, client, "2032-03-01")

    other = tmp_path / "tampered"
    produce(other, client, "2032-03-01")
    path = other / "capture" / "2032-03-01.json"
    path.write_bytes(path.read_bytes().replace(b'"A"', b'"Z"'))
    with pytest.raises(CaptureIndexError, match="does not match its index line"):
        produce(other, client, "2032-03-02")

    doubled = tmp_path / "doubled"
    produce(doubled, client, "2032-03-01")
    index = doubled / "capture" / "index.jsonl"
    index.write_text(index.read_text() * 2)
    with pytest.raises(CaptureIndexError, match="more than one line"):
        produce(doubled, client, "2032-03-02")


def test_a_query_that_compiles_to_another_statement_is_refused(tmp_path):
    from sigmarail.v3_session_capture import CaptureIndexError

    client = _Warehouse(FAKE_ROWS)
    produce(tmp_path, client, "2032-03-01")
    changed = market_document()
    changed["universe"]["query"]["where"]["type"] = "gt"  # another statement, the same rows here
    with pytest.raises(CaptureIndexError, match="captured under"):
        produce(tmp_path, client, "2032-03-02", document=changed)
    assert len(index_lines(tmp_path)) == 1


# --- the initial capture -----------------------------------------------------------------------

def test_the_initial_capture_has_the_fields_and_no_dates_under_the_query_hash():
    from sigmarail.v3_capture import build_capture, initial_capture
    from sigmarail_lab.v3.runtime import Capture

    first = initial_capture(market_document(), {}, cost_fields=COSTS)
    assert first == {
        "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker", "closeunadj", "adv20_dollar"],
        "members": {}, "others": {}, "market": {}, "cost_fields": COSTS, "cost_rows": {}, "classification": {},
        "query_sql_hash": first["query_sql_hash"]}
    backtest = build_capture(market_document(), {}, start="2032-03-02", end="2032-03-04",
                             client=_Warehouse(FAKE_ROWS), cost_fields=COSTS)
    assert first["query_sql_hash"] == backtest["query_sql_hash"]
    assert Capture.from_json(first).market == {}
    plain = initial_capture(liquidity_document(), {})
    assert "market" not in plain and "cost_rows" not in plain
