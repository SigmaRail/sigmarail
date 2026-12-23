"""Renames applied to stored fundamentals (ADR 0132, rules 1 to 5), on synthetic data.

The database tests run the renamer itself. ``_LocalClient`` gives it a database kept in a
temporary folder by the ``clickhouse`` binary; one test repeats the whole run on the CI server.
"""

from __future__ import annotations

import json
import subprocess
import time
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import sigmarail.fundamentals_renames as fr
import sigmarail.load as load
from sigmarail.fundamentals_renames import (
    APPLIED,
    COVERED_TABLES,
    LATER_RENAME_APPLIED,
    NEW_ROWS_MISSING,
    NO_SHARED_PERIOD,
    NOTHING_TO_MOVE,
    OLD_ROWS_CHANGED,
    REFUSED,
    VALUES_DISAGREE,
    Candidate,
    FundamentalsRenamer,
    FundamentalsResult,
    candidates,
    later_renames,
    report,
    waves,
)
from sigmarail.price_renames import Rename
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import raw_table_ddl

TODAY = date(2026, 12, 23)


def _rename(day, old, new):
    return Rename(date.fromisoformat(day), old, new)


def _key(r):
    return r.date, r.old, r.new


# --- which rows are a rename's own ------------------------------------------------------------


def test_later_renames_follow_the_company_not_the_symbol():
    ab, bc, cd = _rename("2015-01-02", "A", "B"), _rename("2018-01-02", "B", "C"), _rename("2020-01-02", "C", "D")
    earlier_b = _rename("2012-01-02", "B", "Z")  # another company gave B up before A took it
    from_symbol = {"A": [ab], "B": [earlier_b, bc], "C": [cd]}
    assert later_renames(ab, from_symbol) == (bc, cd)
    assert Candidate(ab, later=(bc, cd)).symbols == ("B", "C", "D")
    assert later_renames(cd, from_symbol) == ()


def test_a_symbol_given_up_twice_splits_its_rows_at_the_earlier_rename():
    first, second = _rename("2012-03-01", "S", "S1"), _rename("2019-06-03", "S", "T")
    assert [(c.rename, c.since) for c in candidates([second, first], set())] == [
        (first, fr.EPOCH), (second, date(2012, 3, 2))]
    # Once the earlier rename is applied its own rows are gone: what is left older than it
    # came with the company that took the symbol since.
    assert [c.since for c in candidates([second, first], {_key(first)})] == [fr.EPOCH, fr.EPOCH]


def test_a_company_that_took_its_old_symbol_back_is_left_out_until_it_gives_it_up_again():
    away, back, again = _rename("2010-01-04", "A", "B"), _rename("2012-01-04", "B", "A"), _rename("2020-01-02", "A", "C")
    found = {c.rename: c for c in candidates([away, back, again], set())}
    assert away not in found
    assert found[again].since == fr.EPOCH, "its rows from before the round trip are its own"


def test_waves_move_a_chain_one_step_at_a_time_in_date_order():
    ab, bc, xy = _rename("2015-01-02", "A", "B"), _rename("2018-01-02", "B", "C"), _rename("2019-01-02", "X", "Y")
    assert [[c.rename for c in w] for w in waves([Candidate(r) for r in (ab, bc, xy)])] == [[ab, xy], [bc]]


def test_waves_hold_at_most_a_batch(monkeypatch):
    monkeypatch.setattr(fr, "RENAMES_PER_BATCH", 2)
    items = [Candidate(_rename("2015-01-02", f"O{i}", f"N{i}")) for i in range(5)]
    assert [len(w) for w in waves(items)] == [2, 2, 1]


def test_apply_takes_the_renames_that_pass_and_the_later_steps_they_reach():
    ab, bc = _rename("2015-01-02", "A", "B"), _rename("2018-01-02", "B", "C")
    xy, yz = _rename("2015-01-02", "X", "Y"), _rename("2018-01-02", "Y", "Z")
    client = MagicMock()
    client.query.return_value = SimpleNamespace(result_rows=[(0,)])  # no log
    plan = {ab: FundamentalsResult(ab, APPLIED), xy: FundamentalsResult(xy, REFUSED, VALUES_DISAGREE)}
    found = FundamentalsRenamer(client)._to_apply([ab, bc, xy, yz], plan)
    assert [c.rename for c in found] == [ab, bc], "B held nothing, so B -> C was not in the plan"


def test_a_rename_announced_for_a_later_day_is_not_a_rename_yet(monkeypatch):
    past, today, coming = _rename("2026-12-01", "A", "B"), _rename("2026-12-23", "C", "D"), _rename("2026-12-24", "E", "F")
    monkeypatch.setattr(fr.PriceRenamer, "distinct_renames", lambda self: [past, today, coming])
    assert FundamentalsRenamer(MagicMock(), today=TODAY).distinct_renames() == [past, today]


# --- the report and the command ------------------------------------------------------------------


def test_the_report_counts_every_result_and_lists_refused_ones_by_reason():
    results = [
        FundamentalsResult(_rename("2020-01-02", "A", "B"), APPLIED, moved={"sf1": 3}, superseded={"sf1": 1}),
        FundamentalsResult(_rename("2020-01-02", "N", "O"), NOTHING_TO_MOVE),
        *(FundamentalsResult(_rename("2020-01-02", f"R{i}", "T"), REFUSED, VALUES_DISAGREE, 4, 3, moved={"sf1": i})
          for i in range(1, 4)),
        FundamentalsResult(_rename("2020-01-02", "K", "L"), REFUSED, OLD_ROWS_CHANGED, superseded={"daily": 9}),
    ]
    text = report(results, applied=False, limit=2)
    assert text.splitlines()[0] == (
        "FUNDAMENTALS RENAMES (read-only): 6 checked; would apply 1; refused 4; nothing to move 1")
    assert "  sf1: 3 keys to the new symbol, 1 superseded copies removed" in text, "refused rows are not counted"
    assert "Refused, some shared filing periods differ: 3" in text
    assert "R3 -> T: 3 of 4 periods agree, 3 rows stay" in text and "R1 -> T" not in text and "and 1 more" in text
    assert "now differ from their backup: 1" in text and "K -> L: 9 rows stay" in text


def _main(monkeypatch, tmp_path, argv, *, backfilled, lock):
    runs = []

    class Renamer:
        def __init__(self, client, *, apply=False):
            self.apply = apply

        def backfilled(self):
            return backfilled

        def run(self, *, tickers=None):
            runs.append((self.apply, tickers))
            return []

    monkeypatch.setattr(fr, "FundamentalsRenamer", Renamer)
    monkeypatch.setattr("sigmarail.database.get_client", MagicMock())
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    monkeypatch.setattr(fr, "daily_update_lock_path", lambda: tmp_path / "lock")
    monkeypatch.setattr(fr, "hold_daily_update_lock", lambda path: lock)
    return fr.main(argv), runs


def test_the_command_reads_unless_told_to_apply(monkeypatch, tmp_path):
    assert _main(monkeypatch, tmp_path, ["--tickers", "a,b"], backfilled=False, lock=None) == (0, [(False, {"A", "B"})])


def test_apply_needs_the_daily_updates_lock(monkeypatch, tmp_path, capsys):
    assert _main(monkeypatch, tmp_path, ["--apply"], backfilled=True, lock=None) == (2, [])
    assert "needs the daily update's lock" in capsys.readouterr().out
    lock = MagicMock()
    assert _main(monkeypatch, tmp_path, ["--apply"], backfilled=True, lock=lock) == (0, [(True, None)])
    lock.close.assert_called_once()


def test_the_first_apply_covers_every_rename(monkeypatch, tmp_path, capsys):
    argv = ["--apply", "--tickers", "A"]
    assert _main(monkeypatch, tmp_path, argv, backfilled=False, lock=MagicMock()) == (2, [])
    assert "run it without --tickers" in capsys.readouterr().out
    assert _main(monkeypatch, tmp_path, argv, backfilled=True, lock=MagicMock()) == (0, [(True, {"A"})])


# --- the renamer on a real database ---------------------------------------------------------------


class _LocalClient:
    """The client calls the renamer makes, each one ``clickhouse local`` on the same folder."""

    def __init__(self, folder):
        self.folder = folder
        self.writes = []

    def _run(self, sql, parameters=None):
        def literal(value):
            if isinstance(value, (list, tuple)):
                return "[" + ",".join(f"'{v}'" for v in value) + "]"
            return str(value)

        out = subprocess.run(
            ["clickhouse", "local", "--path", str(self.folder), "--output-format", "JSONCompactEachRow",
             *(f"--param_{k}={literal(v)}" for k, v in (parameters or {}).items()), "--query", sql],
            capture_output=True, text=True, timeout=120, check=False,
        )
        assert out.returncode == 0, f"{out.stderr[-3000:]}\n{sql}"
        return [json.loads(line) for line in out.stdout.splitlines()]

    def query(self, sql, parameters=None, settings=None):
        return SimpleNamespace(result_rows=self._run(sql, parameters))

    def command(self, sql, parameters=None, settings=None):
        # Each call is its own process, so a DELETE runs to its end here instead of being polled.
        self.writes.append(sql)
        self._run(sql, parameters)

    def insert(self, table, rows, column_names):
        self.writes.append(f"INSERT INTO {table}")

        def literal(v):
            return str(v) if isinstance(v, (int, float)) else "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"

        values = ", ".join("(" + ", ".join(map(literal, row)) + ")" for row in rows)
        self._run(f"INSERT INTO {table} ({', '.join(column_names)}) VALUES {values}")


STORED = "2024-01-05 06:07:08"


class _World:
    """A database with the seven covered tables and ACTIONS, and short ways to fill and read them."""

    def __init__(self, client):
        self.client = client
        for table in ("actions", *(t.name for t in COVERED_TABLES)):
            client.command(raw_table_ddl(table).strip().rstrip(";"))

    def put(self, table, *rows):
        for row in rows:
            row = {k: date.fromisoformat(v) if k in DATES else v for k, v in row.items()}
            self.client.insert(table, [list(row.values())], column_names=list(row))

    def renames(self, *renames):
        for day, old, new in renames:
            self.put("actions", {"date": day, "action": "tickerchangefrom", "ticker": new, "contraticker": old})

    def filing(self, ticker, period, filed, revenue=100.0, **more):
        self.put("sf1", {"ticker": ticker, "dimension": "ARQ", "calendardate": period, "date": filed,
                         "reportperiod": period, "revenue": revenue, "assets": 5.0, "netinc": 1.0, **more})

    def cap(self, ticker, day, marketcap=1.0):
        self.client.command(
            f"INSERT INTO daily (ticker, date, marketcap, lastupdated) VALUES ('{ticker}', '{day}', {marketcap}, "
            f"'{STORED}')")

    def rows(self, sql):
        return [tuple(str(v) for v in row) for row in self.client.query(sql).result_rows]

    def daily(self, *tickers):
        names = ", ".join(f"'{t}'" for t in tickers)
        return [(t, d, float(m)) for t, d, m in self.rows(
            f"SELECT ticker, date, marketcap FROM daily FINAL WHERE ticker IN ({names}) ORDER BY ticker, date")]

    def results(self, *, apply=False, tables=COVERED_TABLES[:2], **more):
        """``sf1`` and ``daily`` take every path; the whole-run test covers all seven tables."""
        return FundamentalsRenamer(self.client, apply=apply, tables=tables, today=TODAY).run(**more)

    def run(self, **more):
        return {r.rename.old: r for r in self.results(**more)}


DATES = {"date", "calendardate", "reportperiod"}


@pytest.fixture
def world(tmp_path):
    return _World(_LocalClient(tmp_path / "db"))


def _renamed_company(world):
    """OLD became NEW on 2023-05-01; NEW holds the served window; another company took OLD in 2024."""
    world.renames(("2023-05-01", "OLD", "NEW"), ("2023-05-01", "OLD", "NEW"))  # ACTIONS repeats rows
    world.filing("OLD", "2010-12-31", "2011-02-15", revenue=10.0)
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing("OLD", "2024-03-31", "2024-05-02", revenue=999.0)
    world.cap("OLD", "2005-01-03", 1.0)  # over eight years before the next: a second insert
    world.cap("OLD", "2020-06-01", 2.0)
    world.cap("OLD", "2023-05-01", 3.0)
    world.cap("NEW", "2023-05-01", 3.0)
    world.cap("OLD", "2024-06-03", 999.0)
    one = {"ticker": "OLD", "date": "2012-06-29"}
    world.put("metrics", one)
    world.put("sf2", {**one, "ownername": "A B", "formtype": "4", "rownum": 1},
              {**one, "ownername": "A B", "formtype": "4", "rownum": 2})
    world.put("sf3", {**one, "investorid": "I1", "securitytype": "SHR", "units": 7.0})
    world.put("sf3a", one)
    world.put("events", one)


def _check_a_rename_moves_once(world):
    _renamed_company(world)
    moved = {"sf1": 1, "daily": 2, "metrics": 1, "sf2": 2, "sf3": 1, "sf3a": 1, "events": 1}
    superseded = {"sf1": 1, "daily": 1, "metrics": 0, "sf2": 0, "sf3": 0, "sf3a": 0, "events": 0}

    def nonzero(counts):
        return {k: v for k, v in counts.items() if v}

    before = world.daily("OLD", "NEW")
    plan = world.run(tables=COVERED_TABLES)["OLD"]
    assert (plan.status, plan.periods_shared, plan.periods_agreed) == (APPLIED, 1, 1)
    assert (nonzero(plan.moved), nonzero(plan.superseded)) == (nonzero(moved), nonzero(superseded))
    assert (plan.first_date, plan.last_date) == (date(2005, 1, 3), date(2023, 5, 1))
    assert world.daily("OLD", "NEW") == before, "a read-only run writes nothing"
    assert world.rows("EXISTS TABLE fundamentals_rename_log") == [("0",)]

    done = world.run(apply=True, tables=COVERED_TABLES)["OLD"]
    assert (done.status, done.moved, done.superseded) == (APPLIED, moved, superseded)
    assert world.daily("OLD", "NEW") == [
        ("NEW", "2005-01-03", 1.0), ("NEW", "2020-06-01", 2.0), ("NEW", "2023-05-01", 3.0),
        ("OLD", "2024-06-03", 999.0)], "the symbol's next holder keeps its rows"
    assert world.rows("SELECT ticker, reportperiod, toInt32(revenue) FROM sf1 FINAL ORDER BY ticker, reportperiod") == [
        ("NEW", "2010-12-31", "10"), ("NEW", "2022-03-31", "20"), ("OLD", "2024-03-31", "999")]
    assert world.rows("SELECT ticker, units FROM sf3 FINAL")[0][0] == "NEW"
    assert world.rows("SELECT ticker, count() FROM sf2 FINAL GROUP BY ticker") == [("NEW", "2")]
    # Only the ticker changes: the stored time stays, so nothing reads the row as newly sent.
    assert world.rows("SELECT DISTINCT toString(lastupdated) FROM daily WHERE ticker = 'NEW'") == [(STORED,)]
    assert world.rows("SELECT ticker, new_ticker, date, reason FROM daily_rename_backup ORDER BY date") == [
        ("OLD", "NEW", "2005-01-03", "moved"), ("OLD", "NEW", "2020-06-01", "moved"),
        ("OLD", "NEW", "2023-05-01", "superseded")]
    log = world.rows(
        "SELECT source_table, rows_moved, rows_superseded, periods_agreed FROM fundamentals_rename_log")
    assert sorted(log) == sorted((t.name, str(moved[t.name]), str(superseded[t.name]), "1") for t in COVERED_TABLES)

    assert world.run(apply=True, tables=COVERED_TABLES) == {}, "logged, so neither checked nor finished again"
    assert world.rows("SELECT count() FROM daily_rename_backup") == [("3",)]


@needs_local
def test_a_rename_moves_once_and_leaves_the_next_holders_rows(world):
    _check_a_rename_moves_once(world)


@needs_local
def test_renames_without_agreeing_filings_are_refused_in_every_table(world):
    world.renames(("2023-05-01", "DIF", "DIF2"), ("2023-05-01", "ALONE", "ALONE2"))
    world.filing("DIF", "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing("DIF2", "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing("DIF", "2022-06-30", "2022-08-02", revenue=30.0)
    world.filing("DIF2", "2022-06-30", "2022-08-02", revenue=31.0)
    world.cap("DIF", "2020-01-02")
    world.cap("ALONE", "2020-01-02")
    before = world.daily("DIF", "DIF2", "ALONE", "ALONE2")
    results = world.run(apply=True)
    assert (results["DIF"].check, results["DIF"].periods_agreed, results["DIF"].periods_shared) == (VALUES_DISAGREE, 1, 2)
    assert results["ALONE"].check == NO_SHARED_PERIOD
    assert world.daily("DIF", "DIF2", "ALONE", "ALONE2") == before
    assert world.rows("SELECT count() FROM fundamentals_rename_log") == [("0",)], "checked again on the next load"


@needs_local
def test_a_restated_period_agrees_when_one_filing_of_it_does(world):
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.filing("OLD", "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing("NEW", "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing("NEW", "2022-03-31", "2022-11-02", revenue=22.0)
    result = world.run()["OLD"]
    assert (result.status, result.periods_agreed, result.periods_shared) == (APPLIED, 1, 1)


@needs_local
def test_a_chain_ends_under_the_companys_current_symbol(world):
    # The vendor files the served window under C only, so A and B are both checked against C.
    world.renames(("2015-01-02", "A", "B"), ("2023-05-01", "B", "C"))
    for ticker in ("A", "B", "C"):
        world.filing(ticker, "2014-09-30", "2014-11-03")
    world.cap("A", "2010-01-04", 1.0)
    world.cap("B", "2018-01-02", 2.0)
    results = world.run(apply=True)
    assert {k: r.status for k, r in results.items()} == {"A": APPLIED, "B": APPLIED}
    assert world.daily("A", "B", "C") == [("C", "2010-01-04", 1.0), ("C", "2018-01-02", 2.0)]


@needs_local
def test_a_rename_whose_next_step_is_applied_is_refused(world):
    world.renames(("2023-05-01", "B", "C"))
    for ticker in ("B", "C"):
        world.filing(ticker, "2014-09-30", "2014-11-03")
    assert world.run(apply=True)["B"].status == APPLIED
    # The vendor sends the company's earlier rename afterwards.
    world.renames(("2015-01-02", "A", "B"))
    world.filing("A", "2014-09-30", "2014-11-03")
    world.cap("A", "2010-01-04")
    result = world.run(apply=True)["A"]
    assert (result.status, result.check) == (REFUSED, LATER_RENAME_APPLIED)
    assert world.daily("A", "B", "C") == [("A", "2010-01-04", 1.0)], "nothing is left under B"


def _stopped_before_the_delete(world, monkeypatch):
    """A run that moved and logged the ``sf1`` rows and stopped before removing the old ones."""
    world.renames(("2023-05-01", "OLD", "NEW"))
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02")
    world.filing("OLD", "2010-12-31", "2011-02-15", revenue=10.0)
    world.cap("OLD", "2020-06-01", 2.0)
    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_delete", MagicMock(side_effect=RuntimeError("stopped")))
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True)
    assert world.rows("SELECT count() FROM sf1 FINAL WHERE ticker = 'OLD'") == [("2",)]


@needs_local
def test_a_stopped_run_is_finished_by_the_next_one(world, monkeypatch):
    _stopped_before_the_delete(world, monkeypatch)
    assert world.run(apply=True)["OLD"].status == APPLIED, "the other tables follow the logged verdict"
    assert world.rows("SELECT count() FROM sf1 FINAL WHERE ticker = 'OLD'") == [("0",)]
    assert world.daily("OLD", "NEW") == [("NEW", "2020-06-01", 2.0)]
    assert world.rows("SELECT count() FROM sf1_rename_backup") == [("2",)], "backed up once"


@needs_local
@pytest.mark.parametrize("change, check", [
    ("INSERT INTO sf1 (ticker, dimension, calendardate, date, reportperiod, revenue, assets, netinc, lastupdated) "
     "VALUES ('OLD', 'ARQ', '2010-12-31', '2011-02-15', '2010-12-31', 777, 5, 1, now() + 60)", OLD_ROWS_CHANGED),
    ("DELETE FROM sf1 WHERE ticker = 'NEW' AND reportperiod = '2010-12-31'", NEW_ROWS_MISSING),
])
def test_old_rows_that_are_not_safe_copies_are_kept_and_reported(world, monkeypatch, change, check):
    _stopped_before_the_delete(world, monkeypatch)
    world.client.command(change)
    kept = "SELECT reportperiod, toInt32(revenue) FROM sf1 FINAL WHERE ticker = 'OLD' ORDER BY reportperiod"
    before = world.rows(kept)
    results = world.results(apply=True)
    assert (REFUSED, check, {"sf1": 2}) in [(r.status, r.check, r.superseded) for r in results]
    assert world.rows(kept) == before and len(before) == 2


@needs_local
def test_a_row_that_no_longer_equals_its_backup_stops_the_run_before_any_delete(world, monkeypatch):
    world.renames(("2023-05-01", "OLD", "NEW"))
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02")
    # Stopped after the backup, before the log; then the old row is stored again with another value.
    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_missing", MagicMock(side_effect=RuntimeError("stopped")))
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True)
    world.client.command("ALTER TABLE sf1 UPDATE sharesbas = 42 WHERE ticker = 'OLD' SETTINGS mutations_sync = 1")
    with pytest.raises(RuntimeError, match=r"sf1: stored rows no longer equal their backup.*OLD -> NEW \(2023-05-01, 1 keys\)"):
        world.run(apply=True)
    assert world.rows("SELECT ticker FROM sf1 FINAL ORDER BY ticker") == [("NEW",), ("OLD",)]
    assert world.rows("SELECT count() FROM fundamentals_rename_log") == [("0",)]


@needs_local
def test_only_the_named_symbols_are_checked(world):
    world.renames(("2023-05-01", "A", "B"), ("2023-05-01", "X", "Y"))
    world.cap("A", "2020-01-02")
    world.cap("X", "2020-01-02")
    assert set(world.run()) == {"A", "X"}
    assert set(world.run(tickers={"Y"})) == {"X"}


@pytest.mark.integration
def test_a_rename_moves_once_on_the_server(sigmarail_clickhouse_service):
    if sigmarail_clickhouse_service is None:
        pytest.skip("Use --sigmarail-clickhouse to run the ClickHouse tests")
    import clickhouse_connect

    database = "t1301_fundamentals_renames"
    server = dict(host=sigmarail_clickhouse_service["host"], port=int(sigmarail_clickhouse_service["http_port"]),
                  username="default", password="")
    # The service can hand over the port a moment before it accepts queries.
    deadline = time.monotonic() + 60
    while True:
        try:
            admin = clickhouse_connect.get_client(**server)
            break
        except clickhouse_connect.driver.exceptions.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(**server, database=database)
        _check_a_rename_moves_once(_World(client))
        client.close()
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


# --- the daily load's step -------------------------------------------------------------------------

RECENT = _rename("2026-12-10", "RCT", "RCT2")
LATE = _rename("2025-07-17", "LAT", "LAT2")
UNSERVED = _rename("2024-02-01", "UNS", "UNS2")
ANCIENT = _rename("2012-02-01", "ANC", "ANC2")


def test_only_symbols_the_vendor_may_serve_and_the_store_lacks_are_fetched():
    items = [Candidate(r) for r in (RECENT, LATE, UNSERVED, ANCIENT)]

    def fetch(first):
        return load.fundamentals_symbols_to_fetch(items, first, TODAY)

    assert fetch({}) == ["RCT2"], "a symbol with no daily row is tried only while its rename is recent"
    assert fetch({"LAT2": LATE.date, "ANC2": ANCIENT.date}) == ["LAT2", "RCT2"], "first stored on the rename: not fetched yet"
    assert fetch({"LAT2": date(2021, 12, 23), "RCT2": date(2021, 12, 23)}) == [], "fetched before"
    chain = Candidate(LATE, later=(_rename("2026-01-05", "LAT2", "LAT3"),))
    assert load.fundamentals_symbols_to_fetch([chain], {"LAT3": date(2026, 1, 5)}, TODAY) == ["LAT3"], "the current symbol"


@pytest.fixture
def step(monkeypatch, tmp_path):
    """The step on a stand-in renamer and loader; ``calls`` is what it did, in order."""
    calls = []
    state = SimpleNamespace(calls=calls, backfilled=True, served={"SF1", "DAILY"}, load_ok=True, run_error=None)

    class Renamer:
        def __init__(self, client, *, apply=False, today=None):
            self.apply = apply

        def backfilled(self):
            return state.backfilled

        def unlogged(self):
            return [Candidate(LATE)]

        def run(self):
            calls.append(("run", self.apply))
            if state.run_error:
                raise state.run_error
            return [FundamentalsResult(LATE, APPLIED)]

    def download(table, incremental, tickers):
        assert incremental is False, "the whole served window"
        calls.append(("download", table, tuple(tickers)))
        return tmp_path / f"{table}.csv", int(table in state.served), None

    def load_csv(path, table):
        calls.append(("load", path, table))
        return state.load_ok

    monkeypatch.setattr(fr, "FundamentalsRenamer", Renamer)
    monkeypatch.setattr(load, "load_single_csv", load_csv)
    client = MagicMock()
    client.query.return_value = SimpleNamespace(result_rows=[("LAT2", LATE.date)])
    loader = SimpleNamespace(client=client, data_dir=tmp_path, download_data=download)
    state.run = lambda **kwargs: load.apply_fundamentals_renames(loader, today=TODAY, **kwargs)
    return state


def test_the_step_fetches_all_seven_tables_before_it_checks(step, capsys):
    step.run()
    assert [c[1] for c in step.calls if c[0] == "download"] == [t.name.upper() for t in COVERED_TABLES]
    assert {c[2] for c in step.calls if c[0] == "download"} == {("LAT2",)}
    assert [c[1:] for c in step.calls if c[0] == "load"] == [("SF1.csv", "sf1"), ("DAILY.csv", "daily")]
    assert step.calls[-1] == ("run", False), "read-only unless asked to apply"
    assert "FUNDAMENTALS RENAMES (read-only): 1 checked; would apply 1" in capsys.readouterr().out


def test_the_nightly_load_never_makes_the_first_move(step, capsys):
    step.backfilled = False
    step.run(apply=True)
    assert step.calls[-1] == ("run", False)
    out = capsys.readouterr().out
    assert "the first move is made by hand" in out and "(read-only)" in out
    step.backfilled = True
    step.run(apply=True)
    assert step.calls[-1] == ("run", True)
    assert "FUNDAMENTALS RENAMES (applied)" in capsys.readouterr().out


def test_a_failed_step_says_whether_rows_had_started_to_change(step):
    step.load_ok = False
    with pytest.raises(load.RenameStepError, match="loading SF1.csv into sf1 failed") as err:
        step.run()
    assert err.value.inserted is True
    step.served, step.run_error = set(), RuntimeError("Code: 241")
    for apply in (False, True):
        with pytest.raises(load.RenameStepError, match="Code: 241") as err:
            step.run(apply=apply)
        assert err.value.inserted is apply


def test_symbols_the_vendor_does_not_serve_are_named(step, caplog):
    step.served = set()
    with caplog.at_level("WARNING", logger="sigmarail.load"):
        step.run()
    assert "served no fundamentals for renamed symbol(s) LAT2" in caplog.text
