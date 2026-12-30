"""The load keeps the price rows older than the vendor's window on the vendor's basis (ADR 0131, #1682).

Everything runs on a real ClickHouse with made-up tickers. ``World.vendor`` is one vendor file: the dates it
serves, on the vendor's current basis, rounded to three decimals as the vendor does.
"""

from __future__ import annotations

import threading
import uuid
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from sigmarail import load, price_adjustment as pa, price_runs
from sigmarail.price_adjustment import Bar, Events, estimate, step
from tests.support.clickhouse_server import own_database, private_server
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import raw_table_ddl

pytestmark = needs_local

EDGE = date(2021, 12, 20)      # the oldest date the vendor serves
TODAY = date(2026, 12, 18)
OLD_STAMP, NEW_STAMP = "2026-12-01 00:00:00", "2026-12-18 00:00:00"
OLDER = [EDGE - timedelta(days=n) for n in (3000, 40, 3)]
SERVED = [EDGE + timedelta(days=n) for n in range(30)] + [TODAY]


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as port:
        yield port


class Stopped(RuntimeError):
    """The process ended here."""


class Client:
    """The real client; it stops before the write numbered ``stop_at``."""

    def __init__(self, client):
        self._client, self.stop_at, self.writes = client, None, 0

    def _write(self):
        self.writes += 1
        if self.writes == self.stop_at:
            raise Stopped

    def command(self, sql, **kw):
        if sql.lstrip().startswith(("INSERT", "TRUNCATE", "ALTER")):
            self._write()
        return self._client.command(sql, **kw)

    def insert(self, *args, **kw):
        self._write()
        return self._client.insert(*args, **kw)

    def query(self, sql, **kw):
        return self._client.query(sql, **kw)


class World:
    def __init__(self, client):
        self.real, self.client = client, Client(client)
        for table in ("sep", "sfp", "actions"):
            for statement in raw_table_ddl(table).split(";\n"):
                if statement.strip():
                    client.command(statement)

    def store(self, ticker, days, price=lambda d: 100.0, *, px=1.0, tr=1.0, unadj=1.0, stamp=OLD_STAMP, table="sep"):
        """Rows whose close is ``price * px``, closeadj ``price * tr`` and closeunadj ``price * unadj``."""
        self.real.raw_insert(table, insert_block=self.csv(ticker, days, price, px, tr, unadj, stamp), fmt="CSVWithNames")

    @staticmethod
    def csv(ticker, days, price, px, tr, unadj, stamp):
        lines = ["ticker,date,open,high,low,close,volume,closeadj,closeunadj,lastupdated"]
        for d in days:
            p = price(d)
            c = round(p * px, 3)
            lines.append(f"{ticker},{d},{c},{round(p * px * 1.01, 3)},{round(p * px * .99, 3)},{c},{1200 / px},"
                         f"{round(p * tr, 3)},{round(p * unadj, 3)},{stamp}")
        return "\n".join(lines) + "\n"

    def event(self, ticker, day, action, value):
        self.real.command("INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname) VALUES "
                          f"('{day}', '{action}', '{ticker}', '', {value}, '', '')")

    def pays(self, ticker, tr, close=100.0, day=TODAY):
        """The dividend that lowers earlier closeadj to ``tr`` of itself: the vendor divides by 1 + dividend / close."""
        self.event(ticker, day, "dividend", close * (1 / tr - 1))

    def load(self, *files, table="sep", **kw):
        """One vendor file made of ``csv`` texts, loaded as the nightly load does."""
        header = files[0].split("\n")[0]
        text = header + "\n" + "".join(f.split("\n", 1)[1] for f in files)

        def insert(name, into):
            self.client._write()
            self.real.raw_insert(into, insert_block=text, fmt="CSVWithNames")
            return True

        return pa.load_prices(self.client, table, "SHARADAR_SEP.csv", kw.pop("insert", insert), **kw)

    def rows(self, ticker, days, table="sep", columns="open, high, low, close, volume, closeadj, closeunadj"):
        days = ", ".join(f"'{d}'" for d in days)
        return [tuple(round(v, 6) for v in r) for r in self.real.query(
            f"SELECT {columns} FROM {table} FINAL WHERE ticker = '{ticker}' AND date IN ({days}) ORDER BY date").result_rows]

    def all(self, table="sep"):
        return self.real.query(f"SELECT * FROM {table} FINAL ORDER BY ticker, date").result_rows

    def stored_copies(self, ticker):
        return self.real.query(f"SELECT count() FROM sep WHERE ticker = '{ticker}' AND date < '{EDGE}'").result_rows[0][0]


@pytest.fixture
def world(port):
    with own_database(port, f"p_{uuid.uuid4().hex}") as client:
        yield World(client)


def wavy(d):
    """A price that differs each day, so that rounding differs too."""
    return 40 + (d.toordinal() * 7 % 23) * 0.317


def vendor(ticker, days=SERVED, price=lambda d: 100.0, *, px=1.0, tr=1.0, unadj=1.0):
    return World.csv(ticker, days, price, px, tr, unadj, NEW_STAMP)


# --- the factor -----------------------------------------------------------------


def test_a_split_scales_prices_up_and_volume_down_and_leaves_closeunadj(world):
    world.store("SPLT", OLDER + SERVED[:-1])
    world.event("SPLT", TODAY, "split", 0.5)  # 1-for-2 today: every earlier price doubles
    report = world.load(vendor("SPLT", px=2.0, tr=2.0))
    assert world.rows("SPLT", OLDER) == [(200, 202, 198, 200, 600, 200, 100)] * 3
    assert (report.adjusted, report.held, report.new_breaks, report.open_breaks) == (["SPLT"], [], [], [])


def test_a_dividend_scales_closeadj_only(world):
    world.store("DIVD", OLDER + SERVED[:-1])
    world.pays("DIVD", 0.98)
    world.load(vendor("DIVD", tr=0.98))
    assert world.rows("DIVD", OLDER) == [(100, 101, 99, 100, 1200, 98, 100)] * 3


@pytest.mark.parametrize("size", [0.0008, 0.0002])
def test_a_small_dividend_is_carried(world, size):
    """The old rule dropped a step under 0.2% as rounding, and four of them a year added up."""
    world.store("TINY", OLDER + SERVED[:-1], wavy)
    world.pays("TINY", 1 - size, wavy(TODAY))
    world.load(vendor("TINY", price=wavy, tr=1 - size))
    (_, _, _, close, volume, closeadj, _), *_ = world.rows("TINY", OLDER)
    assert close == round(wavy(OLDER[0]), 3) and volume == 1200
    assert closeadj == pytest.approx(wavy(OLDER[0]) * (1 - size), abs=0.0007)


def test_small_dividends_do_not_add_up_to_a_drift(world):
    world.store("QRTR", OLDER + SERVED[:-1], wavy)
    level = 1.0
    for quarter in range(8):
        level *= 0.999
        days = SERVED + [TODAY + timedelta(days=n + 1) for n in range(quarter)]
        world.pays("QRTR", 0.999, wavy(days[-1]), days[-1])
        text = World.csv("QRTR", days, wavy, 1.0, level, 1.0, f"2026-12-{18 + quarter} 00:00:00")
        world.load(text)
    ((closeadj,),) = world.rows("QRTR", OLDER[:1], columns="closeadj")
    assert closeadj / wavy(OLDER[0]) == pytest.approx(0.999 ** 8, abs=4e-5)


def test_a_dividend_adjusted_for_a_later_split_is_taken_from_the_vendors_prices(world):
    """NFE paid 3.00 in its prices of the time; after a 1-for-50 split the file of events says 5.00 a share of 1,220.

    Dividing by the 24.66 that traded gave the older rows a 20% cut. The vendor's own rows say 0.41%.
    """
    ex = EDGE
    world.store("NFEX", OLDER, lambda d: 1233.0, unadj=0.02)
    world.store("NFEX", SERVED[:-1], lambda d: 1220.0, unadj=0.02)
    world.event("NFEX", ex, "dividend", 5.0)
    world.pays("NFEX", 0.99, 1220)
    world.load(vendor("NFEX", price=lambda d: 1220.0, unadj=0.02, tr=0.99))
    assert world.rows("NFEX", OLDER, columns="close, closeadj") == [(1233, pytest.approx(1233 * 0.99, abs=0.002))] * 3


def test_a_split_and_a_dividend_in_one_file(world):
    world.store("BOTH", OLDER + SERVED[:-1])
    world.event("BOTH", TODAY, "split", 4)
    world.pays("BOTH", 0.98, 25)
    world.load(vendor("BOTH", px=0.25, tr=0.245))
    assert world.rows("BOTH", OLDER) == [(25, 25.25, 24.75, 25, 4800, 24.5, 100)] * 3


def test_a_low_price_does_not_turn_rounding_into_a_factor(world):
    """At 0.09 a price is a rounding unit in ninety. The vendor re-sent the rows rounded another way."""
    penny = lambda d: 0.09 + (d.toordinal() % 7) * 0.0011
    world.store("PNNY", OLDER + SERVED[:-1], penny)
    before = world.rows("PNNY", OLDER)
    shifted = World.csv("PNNY", SERVED, lambda d: penny(d) + (0.0004 if d.toordinal() % 2 else -0.0004), 1, 1, 1, NEW_STAMP)
    world.load(shifted)
    assert world.rows("PNNY", OLDER) == before and world.stored_copies("PNNY") == 3


def test_an_unchanged_ticker_is_not_written_again(world):
    world.store("SAME", OLDER + SERVED[:-1])
    world.store("DIVD", OLDER + SERVED[:-1])
    world.pays("DIVD", 0.98)
    world.load(vendor("SAME"), vendor("DIVD", tr=0.98))
    assert world.stored_copies("SAME") == 3
    assert world.real.query("SELECT DISTINCT ticker FROM price_adjustment_factor").result_rows == [("DIVD",)]


def test_a_split_on_the_edge_followed_by_a_later_one(world):
    """The step at the edge mixes both, so the old rule skipped the ticker. The shared dates show only the new one."""
    world.store("TWOS", OLDER, px=0.5, tr=0.5)
    world.store("TWOS", SERVED[:-1], px=0.5, tr=0.5, unadj=0.5)
    world.event("TWOS", EDGE, "split", 2)
    world.event("TWOS", TODAY, "split", 5)
    report = world.load(vendor("TWOS", px=0.1, tr=0.1, unadj=0.5))
    assert world.rows("TWOS", OLDER, columns="close, volume, closeadj, closeunadj") == [(10, 12000, 10, 100)] * 3
    assert report.problems == []


def test_a_spinoff_on_the_edge_followed_by_a_dividend(world):
    world.store("SPIN", OLDER, tr=0.8)
    world.store("SPIN", SERVED[:-1])
    world.event("SPIN", EDGE, "spinoff", 20)
    world.pays("SPIN", 0.98)
    world.load(vendor("SPIN", tr=0.98))
    assert world.rows("SPIN", OLDER, columns="close, closeadj") == [(100, 78.4)] * 3


def test_the_older_rows_follow_whatever_their_distance_from_the_edge(world):
    """The old rule read only the fourteen days before the edge and left this ticker without a word."""
    world.store("HALT", OLDER[:1] + SERVED[:-1])
    world.pays("HALT", 0.98)
    world.load(vendor("HALT", tr=0.98))
    assert world.rows("HALT", OLDER[:1], columns="closeadj") == [(98,)]


# --- files that are not a restatement ------------------------------------------------


def test_a_corrected_row_is_not_a_factor(world):
    world.store("FIXD", OLDER + SERVED[:-1])
    bad = {SERVED[3]: 104.0}
    world.load(vendor("FIXD", price=lambda d: bad.get(d, 100.0)))
    assert world.stored_copies("FIXD") == 3
    assert world.rows("FIXD", OLDER, columns="close, closeadj") == [(100, 100)] * 3


def test_a_re_sent_stretch_that_now_fits_the_rows_before_it_leaves_them(world):
    """The vendor corrected the last days alone. The rows before them were right."""
    days = [TODAY - timedelta(days=n) for n in range(40, 0, -1)]
    world.store("WORX", OLDER + days[:20])
    world.store("WORX", days[20:], px=30, tr=30)
    report = world.load(vendor("WORX", days[20:] + [TODAY]))
    assert world.rows("WORX", OLDER + days[:20], columns="close") == [(100,)] * 23
    assert report.adjusted == [] and report.held == [] and report.new_breaks == []


def test_a_new_session_alone_writes_nothing_older(world):
    world.store("DAYS", OLDER + SERVED[:-1])
    world.load(vendor("DAYS", [TODAY]))
    assert world.stored_copies("DAYS") == 3
    assert world.real.query("SELECT count() FROM price_adjustment_factor").result_rows == [(0,)]


def test_a_stored_row_newer_than_the_files_is_the_one_that_counts(world):
    world.store("LATE", OLDER + SERVED[:-1], stamp="2026-12-19 00:00:00")
    world.pays("LATE", 0.98)
    world.load(vendor("LATE", tr=0.98))
    assert world.rows("LATE", OLDER + SERVED[:1], columns="closeadj") == [(100,)] * 4


def test_a_placeholder_identity_is_left_alone(world):
    """Rows of nobody known share their old ticker's dates, not its name."""
    world.store("REUS", OLDER[-1:] + SERVED[:-1])
    world.store("UNKNOWN:SEP:REUS:2009-01-02", OLDER)
    world.event("REUS", TODAY, "split", 0.5)
    world.load(vendor("REUS", px=2, tr=2))
    assert world.rows("REUS", OLDER[-1:], columns="close, closeadj") == [(200, 200)]
    assert world.rows("UNKNOWN:SEP:REUS:2009-01-02", OLDER, columns="close, closeadj") == [(100, 100)] * 3


def test_no_shared_date_and_a_step_at_the_edge_is_reported_and_the_rest_goes_on(world):
    world.store("GAPS", OLDER)
    world.store("DIVD", OLDER + SERVED[:-1])
    world.pays("DIVD", 0.98)
    report = world.load(vendor("GAPS", px=2, tr=2), vendor("DIVD", tr=0.98))
    assert world.rows("GAPS", OLDER, columns="close") == [(100,)] * 3
    assert world.rows("DIVD", OLDER, columns="closeadj") == [(98,)] * 3
    assert report.new_breaks == ["GAPS 2021-12-20 (close x2, closeadj/close x1)"]


def test_prices_no_one_factor_explains_hold_that_ticker_only(world):
    world.store("MESS", OLDER + SERVED[:-1])
    world.store("DIVD", OLDER + SERVED[:-1])
    noise = [vendor("MESS", [d], px=1 + n % 5, tr=1 + n % 5) for n, d in enumerate(SERVED)]
    world.pays("DIVD", 0.98)
    report = world.load(*noise, vendor("DIVD", tr=0.98))
    assert world.rows("MESS", OLDER, columns="close") == [(100,)] * 3
    assert world.rows("DIVD", OLDER, columns="closeadj") == [(98,)] * 3
    assert report.held == ["MESS before 2021-12-20: the new and stored prices differ by no one factor"]


def test_funds_are_adjusted_too(world):
    world.store("FUND", OLDER + SERVED[:-1], table="sfp")
    world.pays("FUND", 0.98)
    world.load(vendor("FUND", tr=0.98), table="sfp")
    assert world.rows("FUND", OLDER, table="sfp", columns="closeadj") == [(98,)] * 3


# --- exactly once --------------------------------------------------------------------


def _two(world):
    world.store("SPLT", OLDER + SERVED[:-1])
    world.store("DIVD", OLDER + SERVED[:-1])
    world.event("SPLT", TODAY, "split", 0.5)
    world.pays("DIVD", 0.98)
    return vendor("SPLT", px=2, tr=2), vendor("DIVD", tr=0.98)


def test_the_same_file_twice_scales_once(world):
    files = _two(world)
    world.load(*files)
    first = world.all()
    report = world.load(*files)
    assert world.all() == first and report.adjusted == []
    assert world.rows("SPLT", OLDER, columns="close") == [(200,)] * 3


def test_a_load_stopped_before_any_write_is_finished_by_the_next(port):
    """Every write in turn is the one that never happens. The next night's file has no trace of the split."""
    with own_database(port, f"p_{uuid.uuid4().hex}") as client:
        whole = World(client)
        whole.load(*_two(whole))
        expected, writes = whole.all(), whole.client.writes
    assert writes >= 8
    for stop_at in range(1, writes + 1):
        with own_database(port, f"p_{uuid.uuid4().hex}") as client:
            world = World(client)
            files = _two(world)
            world.client.stop_at = stop_at
            with pytest.raises(Stopped):
                world.load(*files)
            world.client.stop_at = None
            started = client.query(f"SELECT count() FROM sep FINAL WHERE date = '{TODAY}'").result_rows[0][0]
            ready = pa.open_runs(client, "sep")
            assert ready or not started, "a file that began to load has its factors saved"
            if ready:
                pa.finish_open_runs(client, "sep")
            else:
                world.load(*files)  # its rows are not stored, so the download asks for them again
            assert world.all() == expected, f"stopped at write {stop_at}"
            assert pa.open_runs(client, "sep") == []


def test_a_file_that_fails_to_load_is_finished_from_the_saved_copy(world):
    files = _two(world)
    calls = []

    def fails(name, into):
        calls.append(into)
        if into == "sep":
            return False
        world.real.raw_insert(into, insert_block=files[0], fmt="CSVWithNames")
        return True

    assert world.load(files[0], insert=fails).loaded is False
    assert calls == ["sep_incoming", "sep"]
    assert world.rows("SPLT", OLDER, columns="close") == [(100,)] * 3
    world.load(vendor("OTHR", [TODAY]))
    assert world.rows("SPLT", OLDER + [EDGE, TODAY], columns="close") == [(200,)] * 5


def test_a_run_whose_saved_rows_are_gone_stops_the_load_and_changes_nothing(world):
    files = _two(world)
    world.load(*files)
    run = world.real.query("SELECT any(run_id) FROM price_adjustment_run").result_rows[0][0]
    world.real.command("ALTER TABLE price_adjustment_run DELETE WHERE state = 'done' SETTINGS mutations_sync = 1")
    world.real.command(f"ALTER TABLE price_adjustment_rows DROP PARTITION '{run}'")
    before = world.all()
    with pytest.raises(pa.AdjustmentError, match="saved 6 older rows and 0 are left"):
        world.load(vendor("OTHR", [TODAY]))
    assert world.all() == before


# --- the check -------------------------------------------------------------------------


def _reported(world):
    """What a load says about the whole table at its end."""
    return pa.check_recent(world.client, "sep").problems


def test_a_break_is_reported_by_every_load_until_it_is_accepted(world):
    world.store("OLDB", OLDER, px=3, tr=3)
    world.store("OLDB", SERVED[:-1])
    broken = ["OLDB 2021-12-20 (close x0.333333, closeadj/close x1)"]
    assert world.load(vendor("OLDB")).new_breaks == broken
    for night in range(2):
        world.load(vendor("OTHR", [TODAY]))
        assert _reported(world) == broken
    again = world.load(vendor("OLDB"))
    assert (again.new_breaks, again.open_breaks) == ([], broken)
    price_runs.accept(world.client, "sep", "OLDB", EDGE, "the owner looked")
    assert _reported(world) == [] and world.load(vendor("OLDB")).problems == []


def test_a_break_repaired_by_hand_is_closed(world):
    world.store("OLDB", OLDER, px=3, tr=3)
    world.store("OLDB", SERVED[:-1])
    assert len(world.load(vendor("OLDB")).new_breaks) == 1
    world.store("OLDB", OLDER)
    assert _reported(world) == []
    assert [i.status for i in pa.read_items(world.client, "sep", ("open", "repaired"))] == ["repaired"]


def test_an_unchanged_tickers_edge_is_checked(world):
    """The file says nothing new, so no factor is measured. The step between its oldest row and the one before counts."""
    world.store("OLDB", OLDER, tr=0.9)
    world.store("OLDB", SERVED[:-1])
    report = world.load(vendor("OLDB"))
    assert world.real.query("SELECT count() FROM price_adjustment_factor").result_rows == [(0,)]
    assert report.new_breaks == ["OLDB 2021-12-20 (close x1, closeadj/close x1.11111)"]


def test_a_break_is_reported_wherever_the_load_before_stopped(port):
    """A stopped load once left its break on the list of known ones."""
    broken = ["GAPS 2021-12-20 (close x2, closeadj/close x1)"]
    with own_database(port, f"p_{uuid.uuid4().hex}") as client:
        whole = World(client)
        whole.store("GAPS", OLDER)
        assert whole.load(vendor("GAPS", px=2, tr=2)).new_breaks == broken
        writes = whole.client.writes
    for stop_at in range(1, writes + 1):
        with own_database(port, f"p_{uuid.uuid4().hex}") as client:
            world = World(client)
            world.store("GAPS", OLDER)
            world.client.stop_at = stop_at
            with pytest.raises(Stopped):
                world.load(vendor("GAPS", px=2, tr=2))
            world.client.stop_at = None
            report = world.load(vendor("GAPS", px=2, tr=2))
            assert report.new_breaks + report.open_breaks == broken, f"stopped at write {stop_at}"
            assert _reported(world) == broken


# --- a ticker that is held ----------------------------------------------------------------


def test_a_corrected_stretch_is_not_a_split(world):
    """Ten rows were 50 and are now 100, the traded price too. An adjustment never changes the traded price."""
    days = [TODAY - timedelta(days=n) for n in range(10, 0, -1)]
    world.store("CORR", OLDER, px=0.5, tr=0.5, unadj=0.5)
    world.store("CORR", days, px=0.5, tr=0.5, unadj=0.5)
    world.event("CORR", TODAY, "split", 0.5)
    report = world.load(vendor("CORR", days + [TODAY]))
    assert world.rows("CORR", OLDER, columns="close, closeadj") == [(50, 50)] * 3
    assert report.adjusted == []
    assert report.held == [f"CORR before {days[0]}: the vendor changed the traded price of shared dates"]


def test_a_factor_no_event_explains_is_held(world):
    days = [TODAY - timedelta(days=n) for n in range(5, 0, -1)]
    world.store("CORR", OLDER + days)
    report = world.load(vendor("CORR", days, px=0.9, tr=0.9))
    assert world.rows("CORR", OLDER, columns="close, closeadj") == [(100, 100)] * 3
    assert report.held == [f"CORR before {days[0]}: no recorded split, dividend or spinoff explains close x0.9 and closeadj x0.9"]


def test_a_dividend_of_another_size_does_not_explain_the_factor(world):
    world.store("DIVD", OLDER + SERVED[:-1])
    world.pays("DIVD", 0.99)
    report = world.load(vendor("DIVD", tr=0.95))
    assert world.rows("DIVD", OLDER, columns="closeadj") == [(100,)] * 3
    assert report.held == ["DIVD before 2021-12-20: no recorded split, dividend or spinoff explains close x1 and closeadj x0.95"]


def test_a_full_re_send_over_wrong_stored_rows_leaves_the_right_older_ones(world):
    """The five served years were stored at half; the rows before them were right."""
    world.store("WORX", OLDER)
    world.store("WORX", SERVED[:-1], px=0.5, tr=0.5)
    report = world.load(vendor("WORX"))
    assert world.rows("WORX", OLDER + [EDGE], columns="close, closeadj") == [(100, 100)] * 4
    assert report.problems == []
    world.store("BADX", OLDER, tr=0.8)  # and here the older rows were wrong as well, by another size
    world.store("BADX", SERVED[:-1], px=0.5, tr=0.5)
    report = world.load(vendor("BADX"))
    assert world.rows("BADX", OLDER, columns="close, closeadj") == [(100, 80)] * 3
    assert report.held == ["BADX before 2021-12-20: no recorded split, dividend or spinoff explains close x2 and closeadj x2"]
    assert report.new_breaks == ["BADX 2021-12-20 (close x1, closeadj/close x1.25)"]


def test_a_held_ticker_is_carried_once_its_event_is_recorded(world):
    """Two shared dates and no event yet: held, and every load says so until ``actions`` has the split."""
    days = [TODAY - timedelta(days=n) for n in (2, 1, 0)]
    world.store("HELD", OLDER + days[:2])
    held = [f"HELD before {days[0]}: no recorded split, dividend or spinoff explains close x2 and closeadj x2"]
    assert world.load(vendor("HELD", days, px=2, tr=2)).held == held
    world.load(vendor("OTHR", [TODAY]))
    assert _reported(world) == held
    world.event("HELD", TODAY, "split", 0.5)
    report = world.load(vendor("OTHR", [TODAY]))
    assert report.adjusted == ["HELD"]
    assert world.rows("HELD", OLDER, columns="close, volume, closeadj") == [(200, 600, 200)] * 3
    assert _reported(world) == []
    world.load(vendor("OTHR", [TODAY]))
    assert world.rows("HELD", OLDER, columns="close") == [(200,)] * 3


def test_a_spinoff_without_its_value_is_held_until_the_value_is_recorded(world):
    """A probe's x0.5 was applied because any lower closeadj passed for a spinoff's. Its size is not known."""
    world.store("SPIN", OLDER + SERVED[:-1])
    world.event("SPIN", TODAY, "spinoff", 1)
    held = [f"SPIN before {EDGE}: no recorded split, dividend or spinoff explains close x1 and closeadj x0.5: "
            f"the spinoff of {TODAY} is recorded without its value"]
    report = world.load(vendor("SPIN", tr=0.5))
    assert world.rows("SPIN", OLDER, columns="close, closeadj") == [(100, 100)] * 3
    assert (report.adjusted, report.held) == ([], held)
    world.event("SPIN", TODAY, "spinoffdividend", 100)  # 100 a share on a close of 100 halves the older closeadj
    assert world.load(vendor("OTHR", [TODAY])).adjusted == ["SPIN"]
    assert world.rows("SPIN", OLDER, columns="close, closeadj") == [(100, 50)] * 3


def test_a_spinoff_of_another_value_does_not_explain_the_factor(world):
    world.store("SPIN", OLDER + SERVED[:-1])
    world.event("SPIN", TODAY, "spinoff", 1)
    world.event("SPIN", TODAY, "spinoffdividend", 25)  # x0.8
    report = world.load(vendor("SPIN", tr=0.5))
    assert world.rows("SPIN", OLDER, columns="close, closeadj") == [(100, 100)] * 3
    assert report.held == [f"SPIN before {EDGE}: no recorded split, dividend or spinoff explains close x1 and closeadj x0.5"]


@pytest.mark.parametrize("later_edge", [False, True])
def test_a_held_ticker_with_a_new_event_keeps_its_older_rows_until_a_person_resolves_it(world, later_edge):
    """Held at x2, then a dividend of x0.98. The older rows need both; the file's own rows show only the second."""
    days = [TODAY - timedelta(days=n) for n in range(8, 0, -1)]
    world.store("HELD", OLDER + days)
    first = "no recorded split, dividend or spinoff explains close x2 and closeadj x2"
    assert world.load(vendor("HELD", days + [TODAY], px=2, tr=2)).held == [f"HELD before {days[0]}: {first}"]
    ex = TODAY + timedelta(days=1)
    world.pays("HELD", 0.98, 200, ex)
    edge = days[3] if later_edge else days[0]
    sent = [d for d in days if d >= edge] + [TODAY, ex]
    text = World.csv("HELD", sent, lambda d: 100.0, 2, 1.96, 1, "2026-12-19 00:00:00")
    report = world.load(text)
    assert report.adjusted == []
    assert world.rows("HELD", OLDER, columns="close, closeadj") == [(100, 100)] * 3
    again = f"HELD before {edge}: {first}; then close x1 and closeadj x0.98 before a person had resolved that"
    assert again in report.held
    # The split arrives late. It explains the first factor alone, so nothing is carried by itself any more.
    world.event("HELD", TODAY, "split", 0.5)
    assert world.load(vendor("OTHR", [TODAY])).adjusted == []
    assert world.rows("HELD", OLDER, columns="close, closeadj") == [(100, 100)] * 3
    assert again in _reported(world)


def test_two_shared_dates_that_nothing_confirms_stay_held(world):
    """The older rows already have a step at the edge, so two dates are all there is to go by."""
    days = [TODAY - timedelta(days=n) for n in (2, 1, 0)]
    world.store("HELD", OLDER, px=3, tr=3)
    world.store("HELD", days[:2])
    world.event("HELD", TODAY, "split", 0.5)
    held = [f"HELD before {days[0]}: only 2 shared date(s), and the step at the edge does not confirm them"]
    assert world.load(vendor("HELD", days, px=2, tr=2)).held == held
    for night in range(2):
        world.load(vendor("OTHR", [TODAY]))
        assert _reported(world) == held
    assert world.rows("HELD", OLDER, columns="close") == [(300,)] * 3


def test_a_held_ticker_whose_older_rows_changed_since_is_not_carried(world):
    days = [TODAY - timedelta(days=n) for n in (2, 1, 0)]
    world.store("HELD", OLDER + days[:2])
    world.load(vendor("HELD", days, px=2, tr=2))
    world.store("HELD", OLDER, px=2, tr=2)
    world.event("HELD", TODAY, "split", 0.5)
    assert world.load(vendor("OTHR", [TODAY])).adjusted == []
    assert world.rows("HELD", OLDER, columns="close") == [(200,)] * 3
    assert len(_reported(world)) == 1


# --- one writer, and the saved copies ----------------------------------------------------


def test_a_second_load_at_the_same_time_is_refused(world):
    files = _two(world)
    refused = []

    def other():
        try:
            world.load(vendor("OTHR", [TODAY]))
        except pa.AdjustmentError as error:
            refused.append(str(error))

    def insert(name, into):
        if into == "sep":  # the factors are saved and the file is about to load
            thread = threading.Thread(target=other)
            thread.start()
            thread.join()
        world.real.raw_insert(into, insert_block=files[0], fmt="CSVWithNames")
        return True

    world.load(files[0], insert=insert)
    assert len(refused) == 1 and refused[0].startswith("another process is writing prices")
    assert world.rows("SPLT", OLDER, columns="close") == [(200,)] * 3
    assert world.rows("OTHR", [TODAY]) == []
    world.load(vendor("OTHR", [TODAY]))
    assert world.rows("OTHR", [TODAY], columns="close") == [(100,)]


def test_a_saved_copy_with_another_value_is_not_used(world):
    world.load(*_two(world))
    world.real.command("ALTER TABLE price_adjustment_run DELETE WHERE state = 'done' SETTINGS mutations_sync = 1")
    world.real.command("ALTER TABLE price_adjustment_rows UPDATE close = close + 1 WHERE ticker = 'SPLT' SETTINGS mutations_sync = 1")
    before = world.all()
    with pytest.raises(pa.AdjustmentError, match="saved 6 older rows and their values have changed"):
        world.load(vendor("OTHR", [TODAY]))
    assert world.all() == before


def test_a_copy_that_differs_from_the_stored_rows_stops_the_run_before_any_price_changes(world):
    files = _two(world)
    before = world.all()
    command = world.client.command

    def damaged(sql, **kw):
        out = command(sql, **kw)
        if sql.startswith("INSERT INTO price_adjustment_rows"):
            world.real.command("ALTER TABLE price_adjustment_rows UPDATE volume = 0 WHERE ticker = 'DIVD' SETTINGS mutations_sync = 1")
        return out

    world.client.command = damaged
    with pytest.raises(pa.AdjustmentError, match="the saved copy of the older rows differs from the stored rows"):
        world.load(*files)
    assert world.all() == before


def test_a_copy_is_kept_while_its_ticker_is_open(world):
    """SPLT's factor was applied over a break that was there. Its copy stays after 14 days, and DIVD's does not."""
    world.store("SPLT", OLDER, tr=0.8)
    world.store("SPLT", SERVED[:-1])
    world.store("DIVD", OLDER + SERVED[:-1])
    world.event("SPLT", TODAY, "split", 0.5)
    world.pays("DIVD", 0.98)
    world.load(vendor("SPLT", px=2, tr=2))
    world.load(vendor("DIVD", tr=0.98))
    world.real.command("INSERT INTO price_adjustment_run SELECT * REPLACE (at - INTERVAL 15 DAY AS at) FROM price_adjustment_run")
    world.real.command("ALTER TABLE price_adjustment_run DELETE WHERE at > now() - INTERVAL 1 DAY SETTINGS mutations_sync = 1")
    copies = "SELECT DISTINCT ticker FROM price_adjustment_rows ORDER BY ticker"
    world.load(vendor("OTHR", [TODAY]))
    assert world.real.query(copies).result_rows == [("SPLT",)]
    price_runs.accept(world.client, "sep", "SPLT", EDGE, "looked at")
    world.load(vendor("OTHR", [TODAY]))
    assert world.real.query(copies).result_rows == []


# --- the recent check ------------------------------------------------------------------------


def test_the_recent_check_finds_a_dividend_the_older_rows_never_got(world):
    days = [TODAY - timedelta(days=n) for n in range(30, -1, -1)]
    ex = TODAY - timedelta(days=9)
    for ticker in ("GOOD", "MISS", "SOON"):
        world.store(ticker, days, stamp="2026-12-01 00:00:00")
    world.store("GOOD", [d for d in days if d < ex], tr=100 / 102, stamp="2026-12-10 00:00:00")
    assert pa.check_recent(world.client, "sep") == pa.Report()
    world.event("GOOD", ex, "dividend", 2)
    world.event("MISS", ex, "dividend", 2)
    world.event("SOON", TODAY - timedelta(days=2), "dividend", 2)
    found = pa.check_recent(world.client, "sep")
    assert found.new_breaks == [f"MISS {ex} (close x1, closeadj/close x0.980392)"]
    assert found.open_breaks == []
    assert pa.check_recent(world.client, "sep").open_breaks == found.new_breaks


def test_the_first_recent_check_reports_what_it_finds(world):
    days = [TODAY - timedelta(days=n) for n in range(30, -1, -1)]
    world.store("MISS", days, stamp="2026-12-01 00:00:00")
    world.event("MISS", TODAY - timedelta(days=9), "split", 2)
    assert pa.check_recent(world.client, "sep").new_breaks == [f"MISS {TODAY - timedelta(days=9)} (close x0.5, closeadj/close x1)"]


def test_a_rename_that_joins_two_bases_is_a_new_break(world):
    world.store("NEWN", OLDER, px=2, tr=2)
    world.store("NEWN", SERVED)
    report = pa.check_joins(world.client, "sep", {"NEWN": OLDER[-1]})
    assert report.new_breaks == ["NEWN 2021-12-20 (close x0.5, closeadj/close x1)"]


# --- the arithmetic ------------------------------------------------------------------------


def _bar(close, closeadj, closeunadj):
    return Bar(EDGE, close, closeadj, closeunadj)


def test_the_vendors_dividend_step_is_the_dividend_over_the_ex_days_close():
    # 5.00 on an ex-day close of 1,220: the row before is multiplied by 1220 / 1225.
    prev = _bar(1233, round(1233 * 1220 / 1225, 3), 24.66)
    now = step(prev, _bar(1220, 1220, 24.40), Events(dividend=5.0))
    assert now.clean and now.tr == pytest.approx(1, abs=1e-6)
    wrong = _bar(1233, round(1233 * (1 - 5 / 24.66), 3), 24.66)
    assert not step(wrong, _bar(1220, 1220, 24.40), Events(dividend=5.0)).clean


def test_a_dividend_stored_as_traded_is_explained_by_the_traded_close():
    prev = _bar(1000, 1000 / 1.05, 100)
    assert step(prev, _bar(1000, 1000, 100), Events(dividend=5.0)).clean


def test_one_corrected_first_row_does_not_set_the_factor():
    found = estimate([(130.0, 100.0)] + [(98.0, 100.0)] * 20)
    assert found is None
    assert estimate([(98.0, 100.0)] * 20).factor == pytest.approx(0.98, abs=1e-12)


def test_a_later_event_inside_the_shared_dates_does_not_dilute_the_factor():
    pairs = [(EDGE + timedelta(days=n), 50.0 if n < 8 else 100.0, 100.0, 50.0 if n < 8 else 100.0, 100.0, 100.0, 100.0)
             for n in range(48)]
    split = pa.Event(EDGE + timedelta(days=8), "split", 2.0, 100.0, 100.0)
    prev, edge = Bar(EDGE - timedelta(days=3), 100, 100, 100), Bar(EDGE, 50, 50, 100)
    found = pa.decide("LATR", pairs, prev, Bar(EDGE, 100, 100, 100), edge, Events(), [split])
    assert (found.status, found.px, found.tr, found.shared) == ("apply", 0.5, 0.5, 8)


def test_a_revised_event_counts_once_at_its_latest_value(world):
    """#1421: ``actions`` keeps a revised row beside the first copy until ClickHouse merges them."""
    world.real.command("SYSTEM STOP MERGES actions")
    # DIV's payment and SPL's ratio are revised; TWO's is repeated under the other spelling of no contra ticker.
    for ticker, action, first, second, contra in (
            ("DIV", "dividend", 1.96, 2, "N/A"), ("SPL", "split", 0.51, 0.5, "N/A"), ("TWO", "dividend", 2, 2, "")):
        world.real.command("INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) "
                           f"VALUES ('{EDGE}', '{action}', '{ticker}', '', {first}, '{contra}', '{contra}', '2026-10-05')")
        world.real.command("INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) "
                           f"VALUES ('{EDGE}', '{action}', '{ticker}', '', {second}, 'N/A', 'N/A', '2026-12-19')")
    before = EDGE - timedelta(days=3)
    for ticker in ("DIV", "SPL", "TWO"):
        world.store(ticker, [before, EDGE])
    where = "ticker IN ('DIV', 'SPL', 'TWO')"
    events = {t: (e.dividend, e.split) for t, _, _, e in pa.read_steps(world.real, pa.steps_sql(
        "sep", first=EDGE, last=EDGE + timedelta(days=1), where=where, having="1"))}
    assert events == {"DIV": (2.0, 1.0), "SPL": (0.0, 0.5), "TWO": (2.0, 1.0)}


def test_the_price_watermark_reads_only_the_vendors_midnight_stamps(monkeypatch):
    client = MagicMock()
    client.query.return_value.result_rows = [(None,)]
    monkeypatch.setattr(load, "get_client", lambda: client)
    load.get_incremental_download_params("SEP")
    load.get_incremental_download_params("SF1")
    sep_sql, sf1_sql = (c.args[0] for c in client.query.call_args_list)
    assert sep_sql.endswith(".sep FINAL WHERE lastupdated = toStartOfDay(lastupdated)")
    assert "WHERE" not in sf1_sql
