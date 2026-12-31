"""The checked event list and the exact total returns built from it (#1682), end to end.

Synthetic SEP and ACTIONS rows go through the populate (``daily_prices``) and then through
``exact_returns.build``: the recorder, ``checked_action_steps`` and ``xform_daily_total_return``
as the command fills it, on a real ClickHouse. Every expected value is worked by hand beside its rows.
"""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

from sigmarail import exact_returns
from sigmarail.build_id import new_build_id
from sigmarail.sql_script import split_sql_statements
from tests.support.ticker_gate import install_gate, raw_table_ddl

pytestmark = pytest.mark.integration

DB = "t1682_exact_returns"
TODAY = date(2024, 12, 31)
SCHEMAS = ("000-schema-lineage_work.sql", "06-schema-daily_price-sequence.sql", "007-schema-daily_prices.sql",
           "02-schema-daily_metrics.sql", "211-schema-build_state.sql", "216-schema-checked_actions.sql",
           "217-schema-daily_total_return.sql")

#: Tuesday 2024-01-02 and the weekdays after it.
DAYS = [d for d in (date(2024, 1, 2) + timedelta(days=n) for n in range(362)) if d.weekday() < 5]


def _connect(database="default"):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database,
    )


class World:
    def __init__(self, client, populator):
        self.client, self.populator = client, populator

    def prices(self, ticker, rows, sent="2024-01-31", permaticker=None):
        """``rows``: (day, closeunadj, close, closeadj); open, high and low are close - 1, + 1 and - 2."""
        self.client.insert("sep", [
            [ticker, d, c - 1, c + 1, c - 2, c, 1000.0, ca, cu, _at(sent)] for d, cu, c, ca in rows
        ], column_names=["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj",
                         "lastupdated"])
        self.client.command(f"INSERT INTO tickers (`table`, permaticker, ticker, lastupdated) VALUES "
                            f"('SEP', '{permaticker or 'P-' + ticker}', '{ticker}', now())")

    def event(self, ticker, day, action, value, contra="", sent="2024-01-31"):
        self.client.insert("actions", [[day, action, ticker, ticker, value, contra, "", _at(sent)]],
                           column_names=["date", "action", "ticker", "name", "value", "contraticker", "contraname",
                                         "lastupdated"])

    def build(self, *tickers):
        """The nightly for daily_prices, then the command."""
        self.nightly()
        return self.fill(*tickers)

    def nightly(self):
        self.populator.populate_metrics(metrics_to_process=["daily_price_sequence", "daily_prices"],
                                        end_date=str(TODAY), lineage=True)

    def fill(self, *tickers):
        """The command alone, as its own run: a run number belongs to one process."""
        self.populator.build_id = new_build_id()
        return exact_returns.build(self.populator, list(tickers), date(1990, 1, 1), TODAY)

    def one(self, sql):
        return self.client.query(sql).result_rows[0][0]

    def column(self, ticker, column="total_return"):
        return [row[0] for row in self.client.query(
            f"SELECT {column} FROM daily_total_return FINAL WHERE ticker = '{ticker}' ORDER BY date").result_rows]

    def events(self, ticker):
        return self.client.query(
            "SELECT date, action, value, status, trade_date, split_factor, previous_value "
            f"FROM checked_actions FINAL WHERE ticker = '{ticker}' ORDER BY date, action").result_rows


def _at(day):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.fromisoformat(f"{day} 18:00:00").replace(tzinfo=ZoneInfo("America/New_York"))


@pytest.fixture
def world(global_client, tmp_path, monkeypatch):
    from sigmarail.config import get_schema_files
    from sigmarail.populate import DataPopulator

    monkeypatch.setenv("SIGMARAIL_REFRESH_STATE_DIR", str(tmp_path))
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = _connect(DB)
    try:
        for table in ("sep", "sfp", "tickers"):
            client.command(raw_table_ddl(table))
        install_gate(client, admit_all=True)
        paths = {path.name: path for path in get_schema_files()}
        for name in SCHEMAS:
            for statement in split_sql_statements(paths[name].read_text(encoding="utf-8")):
                client.command(statement)
        pop = DataPopulator()
        pop.client = client
        pop._refresh_client = lambda: None  # keep the isolated client
        pop._refresh_screens = lambda: None  # no stored screens in this database
        pop._check_ticker_gate = lambda **run: None  # tested in tests/test_ticker_gate.py
        pop._lineage_today = TODAY
        yield World(client, pop)
    finally:
        client.close()
        admin.command(f"DROP DATABASE IF EXISTS {DB} SYNC")
        admin.close()


def close_to(*values):
    return [None if v is None else pytest.approx(v, abs=1e-12) for v in values]


def test_splits_dividends_and_a_spinoff_give_the_hand_worked_returns_and_prices(world):
    d = DAYS
    # 2:1 split: one share at 102 becomes two at 51.51, 103.02 / 102 - 1 = 1%.
    world.prices("SPLT", [(d[0], 100, 50, 50), (d[1], 102, 51, 51), (d[2], 51.51, 51.51, 51.51)])
    world.event("SPLT", d[2], "split", 2)
    # 1:10 reverse split: a tenth of a share at 10.50 for one at 1.00, 5%.
    world.prices("REVS", [(d[0], 1, 10, 10), (d[1], 10.5, 10.5, 10.5)])
    world.event("REVS", d[1], "split", 0.1)
    # $2 dividend: (99 + 2) / 100 - 1 = 1%. An earlier price is multiplied by 99 / 101.
    world.prices("DIVI", [(d[0], 100, 100, 98.02), (d[1], 99, 99, 99)])
    world.event("DIVI", d[1], "dividend", 2)
    # Both on one day, the dividend per new share: (2 x 50 + 2 x 0.50) / 100 - 1 = 1%.
    world.prices("BOTH", [(d[0], 100, 50, 49.505), (d[1], 50, 50, 50)])
    world.event("BOTH", d[1], "split", 2)
    world.event("BOTH", d[1], "dividend", 0.5)
    # Two companies spun off, $12 and $9 a share: (80 + 21) / 100 - 1 = 1%. The `spinoff` value is a share ratio.
    world.prices("SPIN", [(d[0], 100, 100, 79.208), (d[1], 80, 80, 80)])
    for contra, ratio, dollars in (("KIDA", 0.5, 12), ("KIDB", 0.25, 9)):
        world.event("SPIN", d[1], "spinoff", ratio, contra)
        world.event("SPIN", d[1], "spinoffdividend", dollars, contra)

    world.build("SPLT", "REVS", "DIVI", "BOTH", "SPIN")

    assert world.column("SPLT") == close_to(None, 0.02, 0.01)
    assert world.column("REVS") == close_to(None, 0.05)
    assert world.column("DIVI") == close_to(None, 0.01)
    assert world.column("BOTH") == close_to(None, 0.01)
    assert world.column("SPIN") == close_to(None, 0.01)
    assert world.column("SPLT", "closeadj") == close_to(50, 51, 51.51)
    assert world.column("REVS", "closeadj") == close_to(10, 10.5)
    assert world.column("DIVI", "closeadj") == close_to(100 * 99 / 101, 99)
    assert world.column("BOTH", "closeadj") == close_to(100 * 50 / 101, 50)
    assert world.column("SPIN", "closeadj") == close_to(100 * 80 / 101, 80)
    # The day's open, high and low move with its close: 99, 101 and 98 against a close of 100.
    assert world.column("DIVI", "openadj") == close_to(99 * 99 / 101, 98)
    assert world.column("DIVI", "highadj") == close_to(101 * 99 / 101, 100)
    assert world.column("DIVI", "lowadj") == close_to(98 * 99 / 101, 97)
    assert world.events("SPIN") == [(d[1], "spinoff", 21.0, "applied", d[1], 1.0, None)]


def test_a_later_split_and_its_restated_dividend_change_no_stored_return(world):
    d = DAYS
    # $1 dividend: (99.5 + 1) / 100 - 1 = 0.5%.
    world.prices("RSNT", [(d[0], 100, 100, 99.005), (d[1], 99.5, 99.5, 99.5)], sent=str(d[1]))
    world.event("RSNT", d[1], "dividend", 1, sent=str(d[1]))
    world.build("RSNT")
    assert world.column("RSNT") == close_to(None, 0.005)
    first = world.column("RSNT")
    recorded = world.one("SELECT max(lastupdated) FROM checked_actions WHERE action = 'dividend'")

    # A 3:1 split a day later; the vendor sends the old prices again divided by 3, and the
    # dividend as 0.33333: three of them are 0.99999, the $1 already recorded.
    world.prices("RSNT", [(d[0], 100, 33.333, 33.002), (d[1], 99.5, 33.167, 33.167), (d[2], 33.5, 33.5, 33.5)],
                 sent=str(d[2]))
    world.event("RSNT", d[2], "split", 3, sent=str(d[2]))
    world.event("RSNT", d[1], "dividend", 0.33333, sent=str(d[2]))
    world.build("RSNT")

    assert world.events("RSNT") == [
        (d[1], "dividend", 1.0, "applied", d[1], 1.0, None),
        (d[2], "split", 3.0, "applied", d[2], 1.0, None),
    ]
    assert world.one("SELECT max(lastupdated) FROM checked_actions WHERE action = 'dividend'") == recorded
    assert world.column("RSNT")[:2] == first, "a stored return is the same number after the split"
    assert world.column("RSNT")[2] == pytest.approx(3 * 33.5 / 99.5 - 1, abs=1e-12)


def test_a_dividend_first_seen_after_a_split_is_recorded_as_paid(world):
    d = DAYS
    world.prices("LATE", [(d[0], 100, 50, 49.5), (d[1], 99, 49.5, 49.5), (d[2], 50, 50, 50)])
    world.event("LATE", d[1], "dividend", 1, sent=str(d[2]))  # $2 paid, divided by the 2:1 split after it
    world.event("LATE", d[2], "split", 2, sent=str(d[2]))
    world.build("LATE")
    assert world.events("LATE")[0] == (d[1], "dividend", 2.0, "applied", d[1], 2.0, None)
    assert world.column("LATE") == close_to(None, 0.01, 100 / 99 - 1)


def test_a_real_correction_replaces_the_amount_and_keeps_the_old_one(world):
    d = DAYS
    world.prices("CORR", [(d[0], 100, 100, 98.02), (d[1], 99, 99, 99)])
    world.event("CORR", d[1], "dividend", 2)
    world.build("CORR")
    world.client.command("TRUNCATE TABLE actions")
    world.event("CORR", d[1], "dividend", 2.5, sent="2024-02-15")
    world.build("CORR")
    assert world.events("CORR") == [(d[1], "dividend", 2.5, "applied", d[1], 1.0, 2.0)]
    assert world.column("CORR") == close_to(None, 0.015)
    assert world.column("CORR", "closeadj") == close_to(100 * 99 / 101.5, 99)


def test_an_event_without_a_value_gives_an_unknown_return_and_leaves_adjusted_prices_out_of_it(world):
    d = DAYS
    # A spinoff without its dollar value, and on other days known returns: 101 / 100 and 88 / 80.
    world.prices("MISS", [(d[0], 100, 100, 100), (d[1], 101, 101, 101), (d[2], 80, 80, 80), (d[3], 88, 88, 88)])
    world.event("MISS", d[2], "spinoff", 0.5, "KIDC")
    # A $2 dividend on the same day is known: it still adjusts the earlier prices, by 80 / 82.
    world.event("MISS", d[2], "dividend", 2)
    world.prices("NORA", [(d[0], 100, 100, 100), (d[1], 101, 101, 101)])
    world.event("NORA", d[1], "split", None)  # neither a ratio nor a step in the prices
    world.prices("ZERO", [(d[0], 100, 100, 100), (d[1], 99, 99, 99)])
    world.event("ZERO", d[1], "dividend", 0)
    world.build("MISS", "ZERO", "NORA")
    assert world.events("MISS") == [(d[2], "dividend", 2.0, "applied", d[2], 1.0, None),
                                    (d[2], "spinoff", None, "unknown", d[2], 1.0, None)]
    assert world.column("MISS") == close_to(None, 0.01, None, 0.1)
    assert world.column("MISS", "closeadj") == close_to(100 * 80 / 82, 101 * 80 / 82, 80, 88)
    assert world.column("MISS", "openadj") == close_to(99 * 80 / 82, 100 * 80 / 82, 79, 87)
    assert world.column("ZERO") == [None, None]
    assert world.column("ZERO", "closeadj") == close_to(100, 99)
    assert world.events("NORA") == [(d[1], "split", None, "unknown", d[1], 1.0, None)]
    assert world.column("NORA") == [None, None]
    assert world.column("NORA", "closeadj") == close_to(100, 101)

    found = exact_returns.compare(world.client, ["MISS", "ZERO", "NORA"])
    assert [(row[0], row[1], row[3]) for row in found["unknown_days"]] == [
        ("MISS", d[2], "dividend 2 (recorded); spinoff unknown (the vendor gives no amount)"),
        ("NORA", d[1], "split unknown (the vendor gives no ratio)"),
        ("ZERO", d[1], "dividend unknown (the vendor gives no amount)")]
    assert found["listed"] == []


def test_every_horizon_that_spans_an_unknown_event_is_unknown(world):
    # Flat at $100 for 20 sessions; the event on the 11th has no amount. A 5-session return is
    # unknown on that day and the four after it, and known again on the next.
    world.prices("SPAN", [(day, 100, 100, 100) for day in DAYS[:20]])
    world.event("SPAN", DAYS[10], "spinoff", 0.5, "KIDD")
    world.build("SPAN")
    assert world.column("SPAN", "total_return_5d") == close_to(*[None] * 5, *[0.0] * 5, *[None] * 5, *[0.0] * 5)
    assert world.column("SPAN", "closeadj") == close_to(*[100] * 20)


def test_first_day_gaps_and_an_event_on_a_day_without_a_trade(world):
    d = DAYS
    # The dividend on the first day belongs to no return. Then no trade for two weeks, with a $1
    # dividend inside the gap: (100 + 1) / 100 - 1 on the first day back.
    world.prices("GAPS", [(d[0], 100, 100, 100), (d[10], 100, 100, 100)])
    world.event("GAPS", d[0], "dividend", 5)
    world.event("GAPS", d[4], "dividend", 1)
    # More than 400 days without a trade: no return across it.
    world.prices("LONG", [(d[0] - timedelta(days=401), 100, 100, 100), (d[0], 110, 110, 110), (d[1], 121, 121, 121)])
    world.build("GAPS", "LONG")
    assert world.events("GAPS") == [(d[4], "dividend", 1.0, "applied", d[10], 1.0, None)]
    assert world.column("GAPS") == close_to(None, 0.01)
    assert world.column("LONG") == close_to(None, None, 0.1)


def test_each_horizon_compounds_the_events_inside_it(world):
    # A flat $100 stock for 254 sessions with one $1 dividend on session 253: every horizon that ends
    # on it holds 1%, the day after too except the 1-day one, and none has a value before its length.
    rows = [(day, 100, 100, 100) for day in DAYS[:254]]
    world.prices("FLAT", rows)
    world.event("FLAT", DAYS[252], "dividend", 1)
    world.build("FLAT")
    lengths = {"total_return": 1, "total_return_5d": 5, "total_return_10d": 10, "total_return_1m": 21,
               "total_return_3m": 63, "total_return_6m": 126, "total_return_1y": 252}
    for column, n in lengths.items():
        after = 0.01 if n > 1 else 0.0
        expected = close_to(*[None] * n, *[0.0] * (252 - n), 0.01, after)
        assert world.column("FLAT", column) == expected, column


def test_a_split_the_prices_contradict_is_left_out_and_one_only_they_show_is_used(world):
    d = DAYS
    # Listed as 2:1, but neither the vendor's adjustment nor the traded price moved: 101 / 100.
    world.prices("NOSP", [(d[0], 100, 100, 100), (d[1], 101, 101, 101)])
    world.event("NOSP", d[1], "split", 2)
    # Not listed; the vendor divided the older price by 2 and the traded price halved: 2 x 50.5 / 100.
    world.prices("FIND", [(d[0], 100, 50, 50), (d[1], 50.5, 50.5, 50.5)])
    world.build("NOSP", "FIND")
    assert world.events("NOSP") == [(d[1], "split", 2.0, "not_applied", d[1], 1.0, None)]
    assert world.column("NOSP") == close_to(None, 0.01)
    assert world.events("FIND") == [(d[1], "split", 2.0, "applied", d[1], 1.0, None)]
    assert world.column("FIND") == close_to(None, 0.01)


def test_a_dividend_the_vendor_moves_to_another_day_counts_once(world):
    d = DAYS
    world.prices("MOVE", [(d[0], 100, 100, 99), (d[1], 100, 100, 99), (d[2], 99, 99, 99)])
    world.event("MOVE", d[1], "dividend", 1, sent="2024-02-01")
    world.build("MOVE")
    assert world.column("MOVE") == close_to(None, 0.01, -0.01)

    # A later delivery that covers d1 (it lists OTHR's dividend of the day before) has MOVE's dividend
    # on d2 only. ACTIONS keeps the old row: the loader only adds rows.
    world.event("OTHR", d[0], "dividend", 3, sent="2024-02-08")
    world.event("MOVE", d[2], "dividend", 1, sent="2024-02-08")
    world.build("MOVE")
    assert world.events("MOVE") == [(d[1], "dividend", 1.0, "withdrawn", d[1], 1.0, None),
                                    (d[2], "dividend", 1.0, "applied", d[2], 1.0, None)]
    assert world.column("MOVE") == close_to(None, 0.0, 0.0)
    assert world.column("MOVE", "closeadj") == close_to(99, 99, 99)
    assert exact_returns.record(world.client, ["MOVE"]) == 0

    # Listed on d1 again, it is applied again.
    world.event("MOVE", d[1], "dividend", 1, sent="2024-02-15")
    exact_returns.record(world.client, ["MOVE"])
    assert [row[3] for row in world.events("MOVE")] == ["applied", "applied"]


def test_an_event_missing_from_a_delivery_that_does_not_cover_it_stays(world):
    d = DAYS
    world.prices("STAY", [(d[0], 100, 100, 98), (d[1], 99, 99, 98), (d[2], 98, 98, 98), (d[3], 98, 98, 98)])
    world.event("STAY", d[1], "dividend", 1, sent="2024-02-01")
    world.build("STAY")
    # The daily delivery starts at d2; the full one, which covers d1, holds nothing of STAY.
    world.event("STAY", d[2], "dividend", 1, sent="2024-02-02")
    world.event("OTHR", d[3], "dividend", 1, sent="2024-02-02")
    world.event("OTHR", d[0], "dividend", 1, sent="2024-02-03")
    world.event("OTHR", d[2], "dividend", 1, sent="2024-02-03")
    exact_returns.record(world.client, ["STAY"])
    assert [(row[0], row[3]) for row in world.events("STAY")] == [(d[1], "applied"), (d[2], "applied")]
    # Nor does an ACTIONS table with no rows retire anything.
    world.client.command("TRUNCATE TABLE actions")
    assert exact_returns.record(world.client, ["STAY"]) == 0


def test_a_split_found_in_the_prices_is_superseded_when_the_vendor_lists_it_under_a_weekend(world):
    # Friday 2024-01-05, Monday 2024-01-08: 2 x 50.5 / 100 - 1 = 1%, not 4 x 50.5 / 100.
    friday, monday = DAYS[3], DAYS[4]
    world.prices("WKND", [(friday, 100, 50, 50), (monday, 50.5, 50.5, 50.5)])
    world.build("WKND")
    assert world.events("WKND") == [(monday, "split", 2.0, "applied", monday, 1.0, None)]
    saturday = friday + timedelta(days=1)
    world.event("WKND", saturday, "split", 2, sent="2024-02-01")
    world.build("WKND")
    assert world.events("WKND") == [(saturday, "split", 2.0, "applied", monday, 1.0, None),
                                    (monday, "split", 2.0, "superseded", monday, 1.0, None)]
    assert world.column("WKND") == close_to(None, 0.01)


def test_a_split_found_in_the_prices_is_withdrawn_when_the_vendor_repairs_them(world):
    d = DAYS
    # The traded price halves and the vendor divides the older price by 2; later it takes that back.
    world.prices("FIXD", [(d[0], 100, 50, 50), (d[1], 50, 50, 50)])
    world.build("FIXD")
    assert world.column("FIXD") == close_to(None, 0.0)
    world.prices("FIXD", [(d[0], 100, 100, 100), (d[1], 50, 50, 50)], sent="2024-02-01")
    world.build("FIXD")
    assert world.events("FIXD") == [(d[1], "split", 2.0, "withdrawn", d[1], 1.0, None)]
    assert world.column("FIXD") == close_to(None, -0.5)


def test_a_step_in_one_delivery_that_the_traded_price_does_not_show_or_the_next_day_undoes_is_left_out(world):
    d = DAYS
    # One day's adjusted price is wrong: 45 for a share that traded flat at 100 and 50 after a 2:1 split since.
    world.prices("ODDS", [(d[0], 100, 50, 50), (d[1], 101, 45.45, 45.45), (d[2], 102.01, 51.005, 51.005)])
    # As above, but the traded price falls 10%, as the step says, and stays there: either can be true.
    world.prices("LUCK", [(d[0], 100, 100, 100), (d[1], 90, 99, 99), (d[2], 90, 90, 90)])
    world.build("ODDS", "LUCK")
    assert [row[3] for row in world.events("ODDS")] == ["not_applied", "not_applied"]
    assert world.column("ODDS") == close_to(None, 0.01, 0.01)
    assert [row[3] for row in world.events("LUCK")] == ["unknown", "unknown"]
    assert world.column("LUCK") == close_to(None, None, None)


def test_a_small_step_in_the_adjusted_prices_the_vendor_does_not_list_gives_an_unknown_return(world):
    d = DAYS
    # Each steps by 1.05, as after a 5% stock dividend. Traded: up 3%, flat, down 4.8% as the step says.
    # An ordinary day moves as much, so none of them shows whether there was one.
    world.prices("RISE", [(d[0], 100, 100, 100), (d[1], 103, 108.15, 108.15), (d[2], 103, 108.15, 108.15)])
    world.prices("CALM", [(d[0], 100, 100, 100), (d[1], 100, 105, 105), (d[2], 101, 106.05, 106.05)])
    world.prices("FALL", [(d[0], 105, 100, 100), (d[1], 100, 100, 100), (d[2], 101, 101, 101)])
    # Fifteen times the price in the adjusted column only: no split of that size leaves the traded price flat.
    world.prices("HUGE", [(d[0], 10, 150, 150), (d[1], 10.1, 10.1, 10.1)])
    world.build("RISE", "CALM", "FALL", "HUGE")
    for ticker in ("RISE", "CALM", "FALL"):
        assert world.events(ticker) == [(d[1], "split", None, "unknown", d[1], 1.0, None)], ticker
    assert world.column("RISE") == close_to(None, None, 0.0)
    assert world.column("CALM") == close_to(None, None, 0.01)
    assert world.column("FALL") == close_to(None, None, 0.01)
    assert [row[3] for row in world.events("HUGE")] == ["not_applied"]
    assert world.column("HUGE") == close_to(None, 0.01)


def test_a_dividend_listed_again_nearby_is_withdrawn_where_only_the_new_day_shows_in_the_prices(world):
    d = DAYS
    # $1 on d1 from a first load, then on d2 from a delivery that starts at d2 and so doesn't cover d1.
    # The adjusted prices step on d2 only: closeadj / close is 0.99, 0.99, 1.
    world.prices("MOVE", [(d[0], 100, 100, 99), (d[1], 100, 100, 99), (d[2], 99, 99, 99)])
    # The same two rows, and the prices step on both days: two dividends of $1.
    world.prices("BOTH", [(d[0], 100, 100, 98), (d[1], 99, 99, 98), (d[2], 98, 98, 98)])
    for ticker in ("MOVE", "BOTH"):
        world.event(ticker, d[1], "dividend", 1, sent="2024-02-01")
        world.event(ticker, d[2], "dividend", 1, sent="2024-02-08")
    world.event("OTHR", d[3], "dividend", 1, sent="2024-02-08")
    world.build("MOVE", "BOTH")
    assert [(row[0], row[3]) for row in world.events("MOVE")] == [(d[2], "applied")]
    assert world.column("MOVE") == close_to(None, 0.0, 0.0)
    assert [(row[0], row[3]) for row in world.events("BOTH")] == [(d[1], "applied"), (d[2], "applied")]
    assert world.column("BOTH") == close_to(None, 0.0, 0.0)


def test_an_event_of_a_ticker_a_covering_delivery_lacks_is_withdrawn_when_no_price_shows_it(world):
    d = DAYS
    world.prices("GONE", [(d[0], 100, 100, 99), (d[1], 99, 99, 99)])
    world.prices("KEPT", [(d[0], 100, 100, 99), (d[1], 99, 99, 99)])
    for ticker in ("GONE", "KEPT"):
        world.event(ticker, d[1], "dividend", 1, sent="2024-02-01")
    world.build("GONE", "KEPT")
    # A delivery over d1 holds neither ticker. GONE's adjusted prices come without the dividend.
    for day in (d[0], d[2]):
        world.event("OTHR", day, "dividend", 1, sent="2024-02-08")
    world.prices("GONE", [(d[0], 100, 100, 100), (d[1], 99, 99, 99)], sent="2024-02-08")
    world.build("GONE", "KEPT")
    assert [row[3] for row in world.events("GONE")] == ["withdrawn"]
    assert world.column("GONE") == close_to(None, -0.01)
    assert [row[3] for row in world.events("KEPT")] == ["applied"]
    assert exact_returns.record(world.client, ["GONE", "KEPT"]) == 0


def test_the_build_lists_the_applied_events_no_adjusted_price_shows(world, capsys):
    d = DAYS
    world.prices("EVIL", [(d[0], 100, 100, 100), (d[1], 99, 99, 99)])
    world.event("EVIL", d[1], "dividend", 2)
    world.prices("GOOD", [(d[0], 100, 100, 98.0198), (d[1], 99, 99, 99)])
    world.event("GOOD", d[1], "dividend", 2)
    # $0.001 on a $1.00 price is no more than the prices' rounding, so its absence shows nothing.
    world.prices("TINY", [(d[0], 1, 1, 1), (d[1], 1, 1, 1)])
    world.event("TINY", d[1], "dividend", 0.001)
    world.build("EVIL", "GOOD", "TINY")
    lines = capsys.readouterr().out.splitlines()
    first = lines.index("1 applied events that the vendor's adjusted prices don't show; they may have been withdrawn:")
    assert lines[first + 1] == f"EVIL\t{d[1]}\tdividend 2"
    assert not [line for line in lines if line.startswith(("GOOD\t", "TINY\t"))]


def test_a_withdrawn_split_listed_again_without_a_ratio_keeps_its_known_ratio(world):
    d = DAYS
    # The traded price halves on a listed 2:1 split, though the vendor didn't adjust its prices. It takes
    # the split back, then lists it with no ratio.
    world.prices("BACK", [(d[0], 100, 100, 100), (d[1], 50, 50, 50)])
    world.event("BACK", d[1], "split", 2, sent="2024-02-01")
    world.build("BACK")
    world.event("BACK", d[0], "dividend", 1, sent="2024-02-08")
    world.event("OTHR", d[2], "dividend", 1, sent="2024-02-08")
    world.build("BACK")
    assert [(row[2], row[3]) for row in world.events("BACK")] == [(2.0, "withdrawn")]
    world.event("BACK", d[1], "split", None, sent="2024-02-15")
    world.build("BACK")
    assert world.events("BACK") == [(d[1], "split", 2.0, "applied", d[1], 1.0, None)]
    assert world.column("BACK") == close_to(None, 0.0)
    assert exact_returns.record(world.client, ["BACK"]) == 0


def test_a_step_the_traded_price_neither_shows_nor_rules_out_gives_an_unknown_return(world):
    d = DAYS
    # Adjusted, 300 to 200; traded, 1 to 2: a 1:3 reverse split on a day of -33%, or none and +100%.
    world.prices("HALF", [(d[0], 1, 300, 300), (d[1], 2, 200, 200), (d[2], 2.2, 220, 220)])
    world.build("HALF")
    assert world.events("HALF") == [(d[1], "split", None, "unknown", d[1], 1.0, None)]
    assert world.column("HALF") == close_to(None, None, 0.1)


def test_a_known_amount_stays_when_the_vendor_sends_the_event_again_without_one(world):
    d = DAYS
    # (99 + 1) / 100 - 1 = 0 and (80 + 21) / 100 - 1 = 1%.
    world.prices("TINY", [(d[0], 100, 100, 99), (d[1], 99, 99, 99)])
    world.event("TINY", d[1], "dividend", 1)
    world.prices("SPIN", [(d[0], 100, 100, 79.208), (d[1], 80, 80, 80)])
    world.event("SPIN", d[1], "spinoff", 0.5, "KIDA")
    world.event("SPIN", d[1], "spinoffdividend", 21, "KIDA")
    world.prices("SPLT", [(d[0], 100, 50, 50), (d[1], 50, 50, 50)])
    world.event("SPLT", d[1], "split", 2)
    world.build("TINY", "SPIN", "SPLT")
    world.client.command("TRUNCATE TABLE actions")
    world.event("TINY", d[1], "dividend", 0.0, sent="2024-02-01")
    world.event("SPIN", d[1], "spinoff", 0.5, "KIDA", sent="2024-02-01")
    world.event("SPLT", d[1], "split", None, sent="2024-02-01")
    assert exact_returns.record(world.client, ["TINY", "SPIN", "SPLT"]) == 0
    world.fill("TINY", "SPIN", "SPLT")
    assert world.events("TINY") == [(d[1], "dividend", 1.0, "applied", d[1], 1.0, None)]
    assert world.events("SPIN") == [(d[1], "spinoff", 21.0, "applied", d[1], 1.0, None)]
    assert world.events("SPLT") == [(d[1], "split", 2.0, "applied", d[1], 1.0, None)]
    assert world.column("TINY") == close_to(None, 0.0)
    assert world.column("SPIN") == close_to(None, 0.01)


def test_dividends_divided_before_the_price_day_of_their_split_are_no_correction(world):
    d = DAYS
    world.prices("WAIT", [(d[0], 100, 100, 99), (d[1], 99, 99, 99), (d[2], 99, 99, 99)], sent=str(d[2]))
    world.event("WAIT", d[1], "dividend", 1, sent=str(d[1]))
    world.build("WAIT")
    # The 2:1 split of d3 is listed and the dividend is divided by it, but d3 has no price yet. NEWD's
    # dividend is first seen like that: $0.50 is $1 as paid.
    world.event("WAIT", d[3], "split", 2, sent=str(d[3]))
    world.event("WAIT", d[1], "dividend", 0.5, sent=str(d[3]))
    world.prices("NEWD", [(d[0], 100, 100, 99), (d[1], 99, 99, 99), (d[2], 99, 99, 99)], sent=str(d[2]))
    world.event("NEWD", d[3], "split", 2, sent=str(d[3]))
    world.event("NEWD", d[1], "dividend", 0.5, sent=str(d[3]))
    world.build("WAIT", "NEWD")
    assert world.events("WAIT") == [(d[1], "dividend", 1.0, "applied", d[1], 1.0, None)]
    assert world.events("NEWD") == [(d[1], "dividend", 1.0, "applied", d[1], 2.0, None)]

    for ticker in ("WAIT", "NEWD"):
        world.prices(ticker, [(d[0], 100, 50, 49.5), (d[1], 99, 49.5, 49.5), (d[2], 99, 49.5, 49.5),
                              (d[3], 49.5, 49.5, 49.5)], sent=str(d[4]))
    world.build("WAIT", "NEWD")
    assert world.events("WAIT") == [(d[1], "dividend", 1.0, "applied", d[1], 1.0, None),
                                    (d[3], "split", 2.0, "applied", d[3], 1.0, None)]
    assert world.events("NEWD")[0] == (d[1], "dividend", 1.0, "applied", d[1], 2.0, None)
    assert world.column("WAIT") == close_to(None, 0.0, 0.0, 0.0)


def test_dividends_divided_the_day_before_their_split_are_no_correction(world):
    d = DAYS
    world.prices("EVES", [(d[0], 100, 100, 99), (d[1], 99, 99, 99), (d[20], 99, 99, 99)], sent=str(d[20]))
    world.event("EVES", d[1], "dividend", 1, sent=str(d[1]))
    world.build("EVES")
    world.event("EVES", d[21], "split", 2, sent=str(d[20]))
    world.event("EVES", d[1], "dividend", 0.5, sent=str(d[20]))
    assert exact_returns.record(world.client, ["EVES"]) == 0
    assert world.events("EVES") == [(d[1], "dividend", 1.0, "applied", d[1], 1.0, None)]


def test_events_are_recorded_in_batches_of_stocks(world, monkeypatch):
    d = DAYS
    monkeypatch.setattr(exact_returns.component_fill, "BATCH_TICKERS", 2)
    for ticker in ("AAA", "BBB", "CCC"):
        world.prices(ticker, [(d[0], 100, 100, 99), (d[1], 99, 99, 99)])
        world.event(ticker, d[1], "dividend", 1)
    world.nightly()
    meter = exact_returns.component_fill.Meter(world.client)
    assert exact_returns.record(meter, ["AAA", "BBB", "CCC"]) == 3
    assert len(meter.commands) == 8  # two batches of four statements


def test_a_fill_past_the_ticker_limit_needs_the_approved_reason_even_in_several_runs(world, monkeypatch):
    for ticker in ("AAA", "BBB", "CCC"):
        world.prices(ticker, [(DAYS[0], 100, 100, 100), (DAYS[1], 101, 101, 101)])
    monkeypatch.setattr(exact_returns, "UNAPPROVED_TICKERS", 2)
    world.build("AAA", "BBB")
    world.fill("BBB")  # built before: no more stocks than already there
    with pytest.raises(SystemExit, match="3 stocks.*--approved"):
        world.fill("CCC")
    assert world.column("CCC") == []
    monkeypatch.setattr("sigmarail.populate.DataPopulator", lambda: world.populator)
    world.populator.build_id = new_build_id()
    assert exact_returns.main(["build", "--tickers", "CCC", "--end-date", str(TODAY), "--approved", "a test"]) == 0
    assert world.column("CCC") == close_to(None, 0.01)


def test_recording_again_writes_nothing_and_a_row_without_a_price_is_replaced_by_a_marker(world):
    d = DAYS
    world.prices("AAA", [(d[0], 100, 100, 100), (d[1], 99, 99, 99), (d[2], 99, 99, 99)])
    world.event("AAA", d[1], "dividend", 1)
    world.build("AAA")
    assert exact_returns.record(world.client, ["AAA"]) == 0
    assert world.one("SELECT count() FROM checked_actions") == 1

    world.client.command(f"DELETE FROM daily_prices WHERE date = '{d[2]}'")
    done = world.fill("AAA")
    assert (done["events"], done["rows"], done["markers"]) == (0, 2, 1)
    assert world.column("AAA") == close_to(None, 0.0)
    assert world.one("SELECT count() FROM system.mutations WHERE database = currentDatabase() "
                     "AND table = 'daily_total_return'") == 0


def test_in_the_lineage_a_new_event_rebuilds_every_year_of_its_ticker_and_no_other(world):
    from sigmarail import fingerprints, lineage
    from sigmarail.component_fill import specs_of

    d = DAYS
    earlier = date(2023, 12, 29)  # another year, so another piece: an event moves its adjusted prices too
    for ticker in ("AAA", "BBB"):
        world.prices(ticker, [(earlier, 100, 100, 100), (d[0], 100, 100, 100), (d[1], 99, 99, 99)])
    world.event("BBB", d[1], "dividend", 1)
    world.build("AAA", "BBB")
    spec = specs_of([exact_returns.TARGET])[exact_returns.TARGET]
    others = world.populator._get_transform_specs(None)
    plan = next(p for p in fingerprints.source_plans([*others, spec]) if p.table == "checked_action_steps")

    def drive():
        """What the populate will do for the table once it is off hold."""
        fingerprints.fingerprint_source(world.client, plan, TODAY)
        driver = lineage.Driver(world.populator, [spec], [*others, spec], TODAY, TODAY,
                                bodies=world.populator._view_bodies(), log=lambda line: None)
        driver.run()
        return [(r.target, r.counts, r.pieces) for r in driver.results]

    drive()
    assert drive() == [("daily_total_return", {}, 0)]
    world.event("AAA", d[1], "dividend", 2)
    assert exact_returns.record(world.client, ["AAA", "BBB"]) == 1
    assert drive() == [("daily_total_return", {"input:checked_action_steps": 2}, 2)]
    assert world.column("BBB") == close_to(None, 0.0, 0.0)
    assert world.column("AAA") == close_to(None, 0.0, 0.01)
    assert world.column("AAA", "closeadj") == close_to(100 * 99 / 101, 100 * 99 / 101, 99)


def test_a_build_renews_the_days_that_were_loaded_and_makes_no_other_loaded(world):
    from sigmarail import component_fill
    from sigmarail.v3_session_capture import loaded_marker

    def marks():
        return [loaded_marker(world.client, [exact_returns.TARGET], day) for day in DAYS[:2]]

    for ticker in ("AAA", "BBB"):
        world.prices(ticker, [(DAYS[0], 100, 100, 100), (DAYS[1], 99, 99, 99)])
    world.build("AAA")
    assert marks() == [{}, {}]
    world.fill("BBB")
    assert marks() == [{}, {}]
    # The transform that reads daily_prices by day, and so gives it date pieces, is not in this database.
    world.client.insert("build_state", [["daily_prices", "date", "", DAYS[1], DAYS[1]]],
                        column_names=["table", "kind", "ticker", "period_start", "period_end"])
    component_fill.record_dates(world.populator, [exact_returns.TARGET], DAYS[1], DAYS[1], {})
    before = marks()
    assert before[0] == {} and set(before[1]) == {exact_returns.TARGET}

    world.event("AAA", DAYS[1], "dividend", 1)
    world.fill("AAA")

    assert world.column("AAA") == close_to(None, 0.0)
    after = marks()
    assert after[0] == {} and set(after[1]) == {exact_returns.TARGET}
    assert after != before


def test_the_populate_leaves_the_table_out(world):
    world.prices("AAA", [(DAYS[0], 100, 100, 100)])
    assert "daily_total_return" not in {s.target for s in world.populator._get_transform_specs(None)}
    assert world.populator._get_transform_specs(["daily_total_return"]) == []


def test_compare_lists_a_large_difference_with_its_event(world):
    d = DAYS
    world.prices("GOOD", [(d[0], 100, 100, 98.0198), (d[1], 99, 99, 99)])
    world.event("GOOD", d[1], "dividend", 2)
    # The vendor's closeadj has no adjustment for this dividend: -1% against our 1%.
    world.prices("EVIL", [(d[0], 100, 100, 100), (d[1], 99, 99, 99)])
    world.event("EVIL", d[1], "dividend", 2)
    world.build("GOOD", "EVIL")
    found = exact_returns.compare(world.client, ["GOOD", "EVIL"])
    assert (found["days"], found["not_built"], found["unknown"], found["over"]) == (2, 0, 0, 1)
    assert found["maximum"] == pytest.approx(0.02, abs=1e-12)
    assert found["listed"] == [("EVIL", d[1], pytest.approx(0.01), pytest.approx(-0.01), pytest.approx(0.02),
                                "dividend 2 (recorded)")]


def test_the_command_builds_a_list_of_tickers_and_prints_the_comparison(world, tmp_path, monkeypatch, capsys):
    d = DAYS
    # Ours 1%, the vendor's -1% (its closeadj leaves the $2 out); and a spinoff with no amount.
    world.prices("EVIL", [(d[0], 100, 100, 100), (d[1], 99, 99, 99)])
    world.event("EVIL", d[1], "dividend", 2)
    world.prices("MISS", [(d[0], 100, 100, 100), (d[1], 80, 80, 80)])
    world.event("MISS", d[1], "spinoff", 0.5, "KIDC")
    world.populator.populate_metrics(metrics_to_process=["daily_price_sequence", "daily_prices"],
                                     end_date=str(TODAY), lineage=True)
    monkeypatch.setattr("sigmarail.populate.DataPopulator", lambda: world.populator)
    monkeypatch.setattr("sigmarail.database.get_client", lambda: world.client)
    names = tmp_path / "tickers.txt"
    names.write_text("EVIL\nMISS\n")

    assert exact_returns.main(["build", "--tickers-file", str(names), "--end-date", str(TODAY)]) == 0
    out = capsys.readouterr().out
    assert "checked_actions: 2 rows written in " in out
    last = out.splitlines()[-1]
    assert last.startswith("2 tickers: 4 rows, 0 markers, ") and last.endswith(" MB")

    assert exact_returns.main(["compare", "--tickers", "EVIL,MISS"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "2 daily returns; 0 not built, 1 unknown",
        "difference: median 2.00000%, maximum 2.00000%; 1 over 0.1%, 0 of them within the rounding of the "
        "vendor's prices",
        f"EVIL\t{d[1]}\tours 1.00000%\tvendor -1.00000%\tdividend 2 (recorded)",
        "No return of ours, not a mismatch:",
        f"MISS\t{d[1]}\tvendor -20.00000%\tspinoff unknown (the vendor gives no amount)",
    ]


def test_an_event_a_full_reload_leaves_out_is_withdrawn_or_listed_unless_the_prices_show_it(world, capsys):
    d = DAYS
    # $1 on 99: (99 + 1) / 100 - 1 = 0. TINY's $0.001 on a $1 price is no more than the prices' rounding.
    for ticker in ("GONE", "KEPT"):
        world.prices(ticker, [(d[0], 100, 100, 99), (d[1], 99, 99, 99)])
        world.event(ticker, d[1], "dividend", 1, sent="2024-02-01")
    world.prices("TINY", [(d[0], 1, 1, 1), (d[1], 1, 1, 1)])
    world.event("TINY", d[1], "dividend", 0.001, sent="2024-02-01")
    world.build("GONE", "KEPT", "TINY")
    assert [row[3] for ticker in ("GONE", "KEPT", "TINY") for row in world.events(ticker)] == ["applied"] * 3

    # The table is loaded afresh and has none of the three. GONE's adjusted prices come without the dividend.
    world.client.command("TRUNCATE TABLE actions")
    for day in (d[0], d[2]):
        world.event("OTHR", day, "dividend", 1, sent="2024-02-08")
    world.prices("GONE", [(d[0], 100, 100, 100), (d[1], 99, 99, 99)], sent="2024-02-08")
    capsys.readouterr()
    world.build("GONE", "KEPT", "TINY")
    lines = capsys.readouterr().out.splitlines()

    assert world.events("GONE") == [(d[1], "dividend", 1.0, "withdrawn", d[1], 1.0, None)]
    assert world.column("GONE") == close_to(None, -0.01)
    assert world.events("KEPT") == [(d[1], "dividend", 1.0, "applied", d[1], 1.0, None)]
    assert world.events("TINY") == [(d[1], "dividend", 0.001, "applied", d[1], 1.0, None)]
    assert f"TINY\t{d[1]}\tdividend 0.001" in lines
    assert not [line for line in lines if line.startswith(("GONE\t", "KEPT\t"))]
    assert exact_returns.record(world.client, ["GONE", "KEPT", "TINY"]) == 0


@pytest.mark.parametrize("ratios", [(2, 3), (0,)])
def test_a_recorded_split_is_unknown_when_the_vendor_contradicts_itself(world, ratios):
    d = DAYS
    # The traded price halves on a 2:1 split, though the vendor didn't adjust its prices.
    world.prices("ODDS", [(d[0], 100, 100, 100), (d[1], 50, 50, 50)])
    world.event("ODDS", d[1], "split", 2, sent="2024-02-01")
    world.build("ODDS")
    assert world.column("ODDS") == close_to(None, 0.0)
    world.client.command("TRUNCATE TABLE actions")
    for n, ratio in enumerate(ratios):
        world.event("ODDS", d[1], "split", ratio, contra=f"KID{n}", sent="2024-02-08")
    world.build("ODDS")
    assert world.events("ODDS") == [(d[1], "split", None, "unknown", d[1], 1.0, 2.0)]
    assert world.column("ODDS") == close_to(None, None)
    assert exact_returns.record(world.client, ["ODDS"]) == 0


def test_an_unlisted_step_the_traded_price_shows_is_a_split_only_above_the_decidable_size(world):
    d = DAYS
    # Adjusted flat at 100; traded 124 to 100 and 126 to 100: steps of 1.24 and 1.26, either side of 1.25.
    world.prices("UNDR", [(d[0], 124, 100, 100), (d[1], 100, 100, 100)])
    world.prices("OVER", [(d[0], 126, 100, 100), (d[1], 100, 100, 100)])
    world.build("UNDR", "OVER")
    assert world.events("UNDR") == [(d[1], "split", None, "unknown", d[1], 1.0, None)]
    assert world.column("UNDR") == close_to(None, None)
    assert world.events("OVER") == [(d[1], "split", pytest.approx(1.26, abs=1e-12), "applied", d[1], 1.0, None)]
    assert world.column("OVER") == close_to(None, 0.0)


def test_a_renamed_stock_keeps_its_events_and_all_its_rows_move_to_the_new_ticker(world):
    d = DAYS
    past = date(2023, 12, 29)
    # $1 on d1 and $2 on d2: (99 + 1) / 100 - 1 = 0 and (97 + 2) / 99 - 1 = 0.
    rows = [(d[0], 100, 100, 97), (d[1], 99, 99, 97), (d[2], 97, 97, 97)]
    world.prices("OLDT", [(past, 100, 100, 97), *rows], permaticker="77")
    world.event("OLDT", d[1], "dividend", 1, sent="2024-02-01")
    world.event("OLDT", d[2], "dividend", 2, sent="2024-02-01")
    world.prices("SAME", [(d[0], 10, 10, 10), (d[1], 11, 11, 11)])
    world.build("OLDT", "SAME")
    assert world.column("OLDT") == close_to(None, 0.0, 0.0, 0.0)

    # The vendor sends the stock as NEWT: without the row of 2023, and with the second dividend only.
    world.client.command("TRUNCATE TABLE sep")
    world.client.command("TRUNCATE TABLE actions")
    world.prices("NEWT", [*rows, (d[3], 98.94, 98.94, 98.94)], sent="2024-02-08", permaticker="77")
    world.prices("SAME", [(d[0], 10, 10, 10), (d[1], 11, 11, 11)], sent="2024-02-08")
    world.event("NEWT", d[2], "dividend", 2, sent="2024-02-08")
    world.build("NEWT")

    assert world.events("NEWT") == [(d[1], "dividend", 1.0, "applied", d[1], 1.0, None),
                                    (d[2], "dividend", 2.0, "applied", d[2], 1.0, None)]
    assert world.column("NEWT") == close_to(None, 0.0, 0.0, 0.02)
    assert world.column("NEWT", "date") == d[:4]
    for table in ("checked_actions", "daily_total_return"):
        assert world.events("OLDT") == [] and world.column("OLDT") == []
        assert world.one(f"SELECT groupUniqArray(ticker) FROM {table} FINAL WHERE permaticker = '77'") == ["NEWT"]
    assert world.client.query("SELECT permaticker, date FROM daily_total_return WHERE is_deleted = 1").result_rows == [
        ("77", past)]
    assert world.column("SAME") == close_to(None, 0.1), "no other stock's rows change"
    assert exact_returns.record(world.client, ["NEWT"]) == 0


@pytest.mark.parametrize("identity, said", [
    ("INSERT INTO admitted_tickers SELECT * REPLACE ('TWIN' AS ticker) FROM admitted_tickers",
     "ONES has permaticker 77; TWIN has permaticker 77"),
    ("INSERT INTO admitted_tickers SELECT * REPLACE ('78' AS permaticker) FROM admitted_tickers WHERE ticker = 'ONES'",
     "ONES has permaticker 77; ONES has permaticker 78"),
    ("ALTER TABLE admitted_tickers UPDATE permaticker = '' WHERE ticker = 'ONES' SETTINGS mutations_sync = 1",
     "ONES has permaticker (none)"),
    ("TRUNCATE TABLE admitted_tickers", "ONES is not in admitted_tickers"),
])
def test_a_ticker_without_a_permaticker_of_its_own_stops_the_build_before_it_writes(world, identity, said):
    world.prices("ONES", [(DAYS[0], 100, 100, 99), (DAYS[1], 99, 99, 99)], permaticker="77")
    world.event("ONES", DAYS[1], "dividend", 1)
    world.nightly()
    world.client.command(identity)
    with pytest.raises(SystemExit) as refusal:
        world.fill("ONES")
    assert str(refusal.value).endswith("admitted_tickers. " + said)
    assert world.one("SELECT count() FROM checked_actions") == 0
    assert world.one("SELECT count() FROM daily_total_return") == 0
