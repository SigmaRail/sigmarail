"""Renames applied to stored fundamentals (ADR 0132, rules 1 to 5), on synthetic data.

The database tests run the renamer itself, each on a database of its own on one private server that the
``clickhouse`` binary runs for this module; one test repeats the whole run on the CI server.
"""

from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from dataclasses import replace
from datetime import date, datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from clickhouse_connect.driver.exceptions import DatabaseError

import sigmarail.ch_deletes as ch_deletes
import sigmarail.fundamentals_renames as fr
import sigmarail.load as load
from sigmarail.fundamentals_renames import (
    APPLIED,
    BACKUP_OUTDATED,
    CHANGED_SINCE_APPROVAL,
    COMPANY_NOT_LISTED,
    COVERED_TABLES,
    LATER_RENAME_APPLIED,
    LATER_STEP_REFUSED,
    NEW_ROWS_MISSING,
    NEW_SYMBOL_SHARED,
    NO_SHARED_PERIOD,
    NOT_APPROVED,
    NOTHING_TO_MOVE,
    OLD_ROWS_CHANGED,
    OLD_ROWS_HELD,
    OLD_ROWS_UNEXPLAINED,
    OLD_SYMBOL_SHARED,
    NEEDS_NAMING,
    REFUSED,
    ROWS_DIFFER,
    STARTED_UNFINISHED,
    VALUES_DISAGREE,
    WAITS_FOR_STEP,
    Candidate,
    FundamentalsRenamer,
    FundamentalsResult,
    report,
    waves,
)
from sigmarail import ticker_gate
from sigmarail.price_renames import NamedRenameError, PriceRenamer, Rename
from tests.support.clickhouse_server import own_database, private_server
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import install_gate, raw_table_ddl

TODAY = date(2026, 12, 23)


def _rename(day, old, new):
    return Rename(date.fromisoformat(day), old, new)


def _key(r):
    return r.date, r.old, r.new


# --- the order of the moves ------------------------------------------------------------------------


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
    found = [Candidate(ab, later=(bc,)), Candidate(bc), Candidate(xy, later=(yz,)), Candidate(yz)]
    client = MagicMock()
    client.query.return_value = SimpleNamespace(result_rows=[(0,)])  # no log
    plan = {_key(ab): FundamentalsResult(ab, APPLIED), _key(xy): FundamentalsResult(xy, REFUSED, VALUES_DISAGREE)}
    steps = FundamentalsRenamer(client)._to_apply(found, plan)
    assert [c.rename for c in steps] == [ab, bc], "B held nothing, so B -> C was not in the plan"


# --- the report and the command ------------------------------------------------------------------


def test_the_report_counts_every_result_and_lists_refused_ones_by_reason():
    results = [
        FundamentalsResult(_rename("2020-01-02", "A", "B"), APPLIED, moved={"sf1": 3}, superseded={"sf1": 1},
                           not_resent={"sf3": 2}),
        FundamentalsResult(_rename("2020-01-02", "N", "O"), NOTHING_TO_MOVE),
        *(FundamentalsResult(_rename("2020-01-02", f"R{i}", "T"), REFUSED, VALUES_DISAGREE, 4, 3, moved={"sf1": i})
          for i in range(1, 4)),
        FundamentalsResult(_rename("2020-01-02", "K", "L"), REFUSED, OLD_ROWS_CHANGED, superseded={"daily": 9}),
    ]
    text = report(results, applied=False, limit=2)
    assert text.splitlines()[0] == (
        "FUNDAMENTALS RENAMES (read-only): 6 checked; would apply 1; refused 4; nothing to move 1")
    assert "  sf1: 3 keys to the new symbol, 1 superseded copies removed" in text, "refused rows are not counted"
    assert "0 superseded copies removed, 2 the vendor did not send again removed" in text
    assert "sent their quarter again without them: 1" in text and "A -> B: 2 in sf3" in text
    assert "Refused, some shared filing periods differ: 3" in text
    assert "R3 -> T: 3 of 4 periods agree, 3 rows stay" in text and "R1 -> T" not in text and "and 1 more" in text
    assert "now differ from their backup: 1" in text and "K -> L: 9 rows stay" in text


def _approved_file(folder, *results):
    """A report file of these results, as --report writes it."""
    path = folder / "approved.jsonl"
    path.write_text("".join(json.dumps(r.summary()) + "\n" for r in results), encoding="utf-8")
    return path


AB = _rename("2020-01-02", "A", "B")


def _apply_ab(folder):
    """The arguments of an apply with a list that says A -> B moves."""
    return ["--apply", "--approved", str(_approved_file(folder, FundamentalsResult(AB, APPLIED, moved={"sf1": 3})))]


def _main(monkeypatch, tmp_path, argv, *, backfilled, lock, fetch_error=None, results=()):
    """The command on a stand-in renamer: its exit code or error, and what it did in order."""
    did = []

    class Renamer:
        def __init__(self, client, *, apply=False):
            self.apply = apply

        def backfilled(self):
            return backfilled

        def run(self, *, tickers=None, approved=None, only=None):
            if only:
                did.append(only)
            did.append((self.apply, tickers) if approved is None else (self.apply, tickers, sorted(approved)))
            return results

        def record_run(self, results):
            did.append("recorded")

    def fetch(loader):
        did.append("fetched")
        if fetch_error:
            raise fetch_error

    monkeypatch.setattr(fr, "FundamentalsRenamer", Renamer)
    monkeypatch.setattr(load, "DataLoader", MagicMock())
    monkeypatch.setattr(load, "fetch_for_fundamentals_renames", fetch)
    monkeypatch.setattr("sigmarail.database.get_client", MagicMock())
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    monkeypatch.setattr(fr, "daily_update_lock_path", lambda: tmp_path / "lock")
    monkeypatch.setattr(fr, "hold_daily_update_lock", lambda path: lock)
    try:
        return fr.main(argv), did
    except RuntimeError as e:
        return e, did


def test_the_command_reads_unless_told_to_apply(monkeypatch, tmp_path):
    assert _main(monkeypatch, tmp_path, ["--tickers", "a,b"], backfilled=False, lock=None) == (0, [(False, {"A", "B"})])


def test_apply_needs_the_daily_updates_lock(monkeypatch, tmp_path, capsys):
    assert _main(monkeypatch, tmp_path, _apply_ab(tmp_path), backfilled=True, lock=None) == (2, [])
    assert "needs the daily update's lock" in capsys.readouterr().out


def test_apply_downloads_first_and_records_the_completed_run(monkeypatch, tmp_path):
    lock = MagicMock()
    done = _main(monkeypatch, tmp_path, _apply_ab(tmp_path), backfilled=False, lock=lock)
    assert done == (0, ["fetched", (True, None, [_key(AB)]), "recorded"])
    lock.close.assert_called_once()


def test_apply_moves_nothing_when_the_download_fails(monkeypatch, tmp_path):
    error, lock = RuntimeError("The vendor served no ACTIONS rows"), MagicMock()
    done = _main(monkeypatch, tmp_path, _apply_ab(tmp_path), backfilled=True, lock=lock, fetch_error=error)
    assert done == (error, ["fetched"])
    lock.close.assert_called_once()


def test_the_first_apply_covers_every_rename(monkeypatch, tmp_path, capsys):
    argv = [*_apply_ab(tmp_path), "--tickers", "A"]
    assert _main(monkeypatch, tmp_path, argv, backfilled=False, lock=MagicMock()) == (2, [])
    assert "run it without --tickers" in capsys.readouterr().out
    done = _main(monkeypatch, tmp_path, argv, backfilled=True, lock=MagicMock())
    assert done == (0, ["fetched", (True, {"A"}, [_key(AB)])]), "a run over some renames is not the first move"


def test_a_run_over_named_renames_is_not_the_first_move_and_is_not_recorded(monkeypatch, tmp_path, capsys):
    argv = [*_apply_ab(tmp_path), "--renames", "a:b"]
    assert _main(monkeypatch, tmp_path, argv, backfilled=False, lock=MagicMock()) == (2, [])
    assert "run it without --tickers or --renames" in capsys.readouterr().out
    done = _main(monkeypatch, tmp_path, argv, backfilled=True, lock=MagicMock())
    assert done == (0, ["fetched", {("A", "B")}, (True, None, [_key(AB)])])
    assert _main(monkeypatch, tmp_path, ["--renames", "A-B"], backfilled=True, lock=None) == (2, [])
    assert capsys.readouterr().out.endswith("No row was moved. A-B doesn't name a rename. Write it as OLD:NEW.\n")


def test_apply_without_an_approved_list_it_can_read_does_nothing(monkeypatch, tmp_path, capsys):
    good = _approved_file(tmp_path, FundamentalsResult(AB, APPLIED, moved={"sf1": 3})).read_text()
    refused = json.dumps(FundamentalsResult(AB, REFUSED, VALUES_DISAGREE).summary())
    cases = {
        "missing.jsonl": (None, "cannot be read"),
        "empty.jsonl": ("", "lists no rename to move"),
        "refused.jsonl": (refused, "lists no rename to move"),
        "printed.txt": (report([], applied=False), "line 1, is not a line"),
        "cut.jsonl": (good + good[:40], "line 2, is not a line"),
        "older.jsonl": (good.replace('"not_resent"', '"other"'), "line 1, is not a line"),
        "nocontents.jsonl": (good.replace('"contents"', '"other"'), "line 1, is not a line"),
        "twice.jsonl": (good * 2, "twice"),
    }
    for name, (text, said) in cases.items():
        path = tmp_path / name
        if text is not None:
            path.write_text(text, encoding="utf-8")
        done = _main(monkeypatch, tmp_path, ["--apply", "--approved", str(path)], backfilled=True, lock=MagicMock())
        assert done == (2, []), name
        assert said in capsys.readouterr().out, name
    assert _main(monkeypatch, tmp_path, ["--apply"], backfilled=True, lock=MagicMock()) == (2, [])
    assert "--apply needs the approved list" in capsys.readouterr().out


def test_the_report_never_overwrites_the_approved_list(monkeypatch, tmp_path, capsys):
    argv = _apply_ab(tmp_path)
    assert _main(monkeypatch, tmp_path, [*argv, "--report", argv[-1]], backfilled=True, lock=MagicMock()) == (2, [])
    assert "would overwrite the approved list" in capsys.readouterr().out


def test_a_run_that_leaves_a_rename_for_approval_is_not_recorded(monkeypatch, tmp_path, capsys):
    left = FundamentalsResult(_rename("2020-01-02", "C", "D"), REFUSED, NOT_APPROVED, left="not on the approved list")
    done = _main(monkeypatch, tmp_path, _apply_ab(tmp_path), backfilled=False, lock=MagicMock(), results=[left])
    assert done == (0, ["fetched", (True, None, [_key(AB)])])
    out = capsys.readouterr().out
    assert "C -> D: not on the approved list" in out and "not recorded as complete" in out


@pytest.mark.parametrize("check", [
    STARTED_UNFINISHED, BACKUP_OUTDATED, OLD_ROWS_CHANGED, NEW_ROWS_MISSING, fr.NEW_ROWS_DIFFER, fr.OLD_ROWS_HELD])
def test_a_run_with_an_unfinished_rename_is_not_recorded(monkeypatch, tmp_path, capsys, check):
    rows = {"moved": {"daily": 1}} if check == STARTED_UNFINISHED else {"superseded": {"daily": 1}}
    open_one = FundamentalsResult(_rename("2020-01-02", "C", "D"), REFUSED, check, **rows)
    done = _main(monkeypatch, tmp_path, _apply_ab(tmp_path), backfilled=False, lock=MagicMock(), results=[open_one])
    assert done == (0, ["fetched", (True, None, [_key(AB)])])
    out = capsys.readouterr().out
    assert "Renames not finished: 1. This run is not recorded as complete" in out and "Renames left" not in out


# --- the renamer on a real database ---------------------------------------------------------------


class _Client:
    """The test database's client, keeping a list of the writes sent through it."""

    def __init__(self, client):
        self.client = client
        self.query = client.query
        self.writes = []

    def command(self, sql, parameters=None, settings=None):
        self.writes.append(sql)
        return self.client.command(sql, parameters=parameters, settings=settings)

    def insert(self, table, rows, column_names):
        self.writes.append(f"INSERT INTO {table}")
        self.client.insert(table, rows, column_names=column_names)


STORED = "2024-01-05 06:07:08"
EARLIER, LATER = "2023-12-01 00:00:00", "2100-01-01 00:00:00"
BEFORE_RENAME, ON_RENAME = "2023-04-28 00:00:00", "2023-05-01 23:00:00"  # most renames here are of 2023-05-01


class _World:
    """A database with the covered and price tables, ACTIONS and TICKERS, and short ways to fill and read them."""

    def __init__(self, client):
        self.client = client
        for table in ("actions", "tickers", "sep", "sfp", *(t.name for t in COVERED_TABLES)):
            client.command(raw_table_ddl(table).strip().rstrip(";"))
        install_gate(client, admit_all=True)
        client.writes.clear()

    def put(self, table, *rows):
        for row in rows:
            row = {k: date.fromisoformat(v) if k in DATES else v for k, v in row.items()}
            self.client.insert(table, [list(row.values())], column_names=list(row))

    def renames(self, *renames, filed=""):
        """The two ACTIONS rows of each rename, under the symbol it took or the company's latest (``filed``)."""
        for day, old, new in renames:
            for action, symbol in (("tickerchangefrom", old), ("tickerchangeto", new)):
                self.put("actions", {"date": day, "action": action, "ticker": filed or new, "contraticker": symbol})

    def listed(self, ticker, company, first="2000-01-03", *, table="stocks"):
        """TICKERS lists the company under this symbol, with its first price."""
        self.put("tickers", {"table": table, "permaticker": company, "ticker": ticker, "firstpricedate": first})

    def filing(self, ticker, period, filed, revenue=100.0, *, updated=STORED, **more):
        self.put("sf1", {"ticker": ticker, "dimension": "ARQ", "calendardate": period, "date": filed,
                         "reportperiod": period, "revenue": revenue, "assets": 5.0, "netinc": 1.0,
                         "lastupdated": datetime.fromisoformat(updated), **more})

    def cap(self, ticker, day, marketcap=1.0, updated=STORED):
        self.client.command(
            f"INSERT INTO daily (ticker, date, marketcap, lastupdated) VALUES ('{ticker}', '{day}', {marketcap}, "
            f"'{updated}')")

    def caps(self, ticker, first, last, updated=STORED):
        """A ``daily`` row on every day from ``first`` to ``last``."""
        self.client.command(
            f"INSERT INTO daily (ticker, date, marketcap, lastupdated) SELECT '{ticker}', toDate('{first}') + number, "
            f"1.0, '{updated}' FROM numbers(dateDiff('day', toDate('{first}'), toDate('{last}')) + 1) "
            "SETTINGS max_partitions_per_insert_block = 0")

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

    def candidates(self):
        found = FundamentalsRenamer(self.client, today=TODAY).candidates()
        return {(c.rename.old, c.rename.new): c for c in found}

    def backfilled(self):
        return FundamentalsRenamer(self.client, today=TODAY).backfilled()


DATES = {"date", "calendardate", "reportperiod"}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as port:
        yield port


@pytest.fixture
def world(server, monkeypatch):
    """A new, empty database for each test on the module's server."""
    monkeypatch.setattr(ch_deletes, "DELETE_POLL_SECONDS", 0.02)  # five seconds suits a real table, not one row
    with own_database(server, f"t_{uuid.uuid4().hex}") as client:
        yield _World(_Client(client))


@needs_local
def test_later_steps_follow_the_company_not_the_symbol(world):
    # Another company gave B up before A took it.
    world.renames(("2012-01-02", "B", "Z"), ("2015-01-02", "A", "B"), ("2018-01-02", "B", "C"), ("2020-01-02", "C", "D"))
    world.listed("D", "X")
    found = world.candidates()
    assert found["A", "B"].symbols == ("B", "C", "D")
    assert found["A", "B"].later == (_rename("2018-01-02", "B", "C"), _rename("2020-01-02", "C", "D"))
    assert found["C", "D"].later == found["B", "Z"].later == ()


@needs_local
def test_a_later_company_at_the_new_symbol_does_not_join_the_chain(world):
    # A company from Q took B in 2018 and moved on to D: that step is not A's.
    world.renames(("2012-01-04", "A", "B"), ("2018-01-02", "Q", "B"), ("2020-01-02", "B", "D"))
    world.listed("D", "Y")
    found = world.candidates()
    assert found["A", "B"].later == ()
    assert found["Q", "B"].symbols == ("B", "D")
    # Where the first company went from B is not in ACTIONS, so its current symbol is unknown.
    assert found["A", "B"].problem == COMPANY_NOT_LISTED


@needs_local
def test_a_company_that_took_its_old_symbol_back_is_left_out_until_it_gives_it_up_again(world):
    world.renames(("2010-01-04", "A", "B"), ("2012-01-04", "B", "A"), ("2020-01-02", "A", "C"))
    world.listed("C", "X", "2006-01-03")
    found = world.candidates()
    assert ("A", "B") not in found
    assert (found["A", "C"].since, found["A", "C"].problem) == (date(2004, 1, 3), ""), "its rows from before the trip too"


@needs_local
def test_a_rename_is_read_with_the_name_taken_and_moves_to_the_ticker_it_is_filed_under(world):
    # As MHP, MHFI and SPGI: both renames are filed under C. Each moves by itself, straight to C.
    world.renames(("2013-05-17", "A", "B"), ("2016-04-28", "B", "C"), filed="C")
    world.listed("C", "X")
    found = world.candidates()
    assert found["A", "C"].path == ((date(2013, 5, 17), "B"), (date(2016, 4, 28), "C"))
    assert (found["A", "C"].symbols, found["A", "C"].later, found["A", "C"].problem) == (("C",), (), "")
    assert (found["B", "C"].symbols, found["B", "C"].problem) == (("C",), "")
    for ticker, period, filed in (("A", "2012-09-30", "2012-11-01"), ("B", "2015-09-30", "2015-11-02")):
        world.filing(ticker, period, filed)
        world.filing("C", period, filed)
    world.cap("A", "2012-01-03", 1.0)
    world.cap("B", "2015-01-05", 2.0)
    results = world.run(apply=True)
    assert {k: r.status for k, r in results.items()} == {"A": APPLIED, "B": APPLIED}
    assert world.daily("A", "B", "C") == [("C", "2012-01-03", 1.0), ("C", "2015-01-05", 2.0)]


@needs_local
def test_a_name_taken_after_another_company_gave_it_up_has_one_company_from_then_on(world):
    # As Travelers and Citicorp: T took I on the day the other company, now C1, gave C up, and C weeks later.
    world.renames(("1998-11-12", "C", "C1"))
    world.renames(("1998-11-12", "T", "I"), ("1998-12-04", "I", "C"), filed="C")
    world.renames(("2001-03-01", "Z", "T"))
    world.listed("C1", "OTHER", "1996-01-02")
    world.listed("C", "X", "1996-01-02")
    world.listed("T", "Y", "1999-01-04")
    found = world.candidates()
    assert {k: c.problem for k, c in found.items()} == {
        ("C", "C1"): OLD_SYMBOL_SHARED, ("T", "C"): OLD_SYMBOL_SHARED, ("I", "C"): "", ("Z", "T"): ""}
    # Y may have started in 1997, before T was given up, and X may have been C's holder in 1998.
    assert found["T", "C"].path == ((date(1998, 11, 12), "I"), (date(1998, 12, 4), "C"))


@needs_local
def test_a_name_taken_back_after_another_company_held_it_moves_nothing_of_either(world):
    world.renames(("2010-01-04", "A", "B"), ("2015-01-02", "B", "A"), filed="A")
    world.renames(("2011-01-03", "Q", "A"), ("2014-01-03", "A", "D"), filed="D")
    world.listed("A", "X")
    world.listed("D", "Y", "2005-01-03")
    found = world.candidates()
    # A to B would bring the rows back to A, so it is left out; the rename away from A is Y's, and X holds A today.
    assert {k: (c.symbols, c.problem) for k, c in found.items()} == {
        ("B", "A"): (("A",), ""), ("Q", "D"): (("D",), ""), ("A", "D"): (("D",), OLD_SYMBOL_SHARED)}
    assert found["Q", "D"].path == ((date(2011, 1, 3), "A"), (date(2014, 1, 3), "D"))


@needs_local
def test_a_delisted_companys_renames_end_at_its_numbered_key_not_at_todays_holder(world):
    # The company of HQ1 took the bare name HQ last. Another company holds HQ today.
    world.renames(("2001-03-01", "A", "B"), ("2004-03-01", "B", "HQ"), filed="HQ1")
    world.listed("HQ1", "X", "1999-01-04")
    world.listed("HQ", "Y", "2010-01-04")
    for ticker, period, filed in (("A", "2000-09-30", "2000-11-01"), ("B", "2003-09-30", "2003-11-03")):
        world.filing(ticker, period, filed)
        world.filing("HQ1", period, filed)
    world.cap("A", "2000-06-01", 1.0)
    world.cap("B", "2003-06-02", 2.0)
    assert {k: r.status for k, r in world.run(apply=True).items()} == {"A": APPLIED, "B": APPLIED}
    assert world.daily("A", "B", "HQ", "HQ1") == [("HQ1", "2000-06-01", 1.0), ("HQ1", "2003-06-02", 2.0)]


@needs_local
def test_a_rename_left_filed_under_a_former_ticker_goes_on_with_the_company(world):
    # A to B to C stayed filed under C when C became D. B is another company's name today.
    world.renames(("2019-12-06", "A", "B"), ("2022-02-17", "B", "C"), filed="C")
    world.renames(("2025-08-07", "C", "D"), ("2026-08-07", "Q", "B"))
    world.listed("D", "X")
    world.listed("B", "Y", "2024-06-03")
    found = world.candidates()
    assert found["A", "C"].path == (
        (date(2019, 12, 6), "B"), (date(2022, 2, 17), "C"), (date(2025, 8, 7), "D"))
    assert (found["A", "C"].symbols, found["A", "C"].problem) == (("C", "D"), "")
    assert (found["B", "C"].symbols, found["B", "C"].problem) == (("C", "D"), "")


@needs_local
@pytest.mark.parametrize("given, taken", [
    pytest.param(["A"], [], id="no name taken"),
    pytest.param(["A"], ["B", "E"], id="two names taken"),
    pytest.param(["A", "E"], ["B"], id="two names given up"),
])
def test_a_rename_whose_date_does_not_name_one_symbol_each_way_has_no_known_company(world, given, taken):
    for action, symbols in (("tickerchangefrom", given), ("tickerchangeto", taken)):
        for symbol in symbols:
            world.put("actions", {"date": "2015-01-02", "action": action, "ticker": "B", "contraticker": symbol})
    world.listed("B", "X")
    assert {k: c.problem for k, c in world.candidates().items()} == {(o, "B"): COMPANY_NOT_LISTED for o in given}


def _incomplete(world, day, old, filed, *taken):
    """A rename whose "to" rows are missing (``taken`` empty) or name several symbols."""
    world.put("actions", {"date": day, "action": "tickerchangefrom", "ticker": filed, "contraticker": old})
    for symbol in taken:
        world.put("actions", {"date": day, "action": "tickerchangeto", "ticker": filed, "contraticker": symbol})


@needs_local
@pytest.mark.parametrize("filed, taken", [
    pytest.param("C", (), id="filed under the symbol"),
    pytest.param("F", ("C", "E"), id="named as one of two symbols taken"),
])
def test_a_company_that_may_have_taken_a_symbol_shares_it_with_a_later_holder(world, filed, taken):
    # Nobody knows whose the rename of 2005 was. It may have taken C, so the rows of 2006 may be its own, not X's.
    _incomplete(world, "2005-01-03", "A", filed, *taken)
    world.renames(("2015-01-02", "Q", "C"), ("2020-01-02", "C", "D"))
    world.listed("D", "X", "1999-01-04")
    world.filing("C", "2006-09-30", "2006-11-01", revenue=7.0)
    for ticker in ("C", "D"):
        world.filing(ticker, "2018-09-30", "2018-11-01")
    world.cap("C", "2006-06-01", 7.0)
    world.cap("C", "2018-06-01", 2.0)
    result = world.run(apply=True)["C"]
    assert (result.status, result.check) == (REFUSED, OLD_SYMBOL_SHARED)
    assert world.daily("C", "D") == [("C", "2006-06-01", 7.0), ("C", "2018-06-01", 2.0)]


@needs_local
def test_a_symbol_taken_with_no_symbol_given_up_has_an_unknown_holder(world):
    world.put("actions", {"date": "2005-01-03", "action": "tickerchangeto", "ticker": "F", "contraticker": "C"})
    world.renames(("2015-01-02", "Q", "C"), ("2020-01-02", "C", "D"))
    world.listed("D", "X", "1999-01-04")
    assert world.candidates()["C", "D"].problem == OLD_SYMBOL_SHARED


@needs_local
@pytest.mark.parametrize("filed, taken", [
    pytest.param("C", (), id="filed under the symbol"),
    pytest.param("F", ("C", "E"), id="named as one of two symbols taken"),
])
def test_a_path_does_not_go_on_past_a_company_that_may_have_taken_the_symbol(world, filed, taken):
    # P's company took C in 2000. Someone unknown may have taken it in 2005, so the step to D may not be P's company's.
    world.renames(("2000-01-03", "P", "C"), ("2010-01-04", "C", "D"))
    _incomplete(world, "2005-01-03", "A", filed, *taken)
    world.listed("D", "X", "1999-01-04")
    found = world.candidates()
    assert found["P", "C"].path == ((date(2000, 1, 3), "C"),)
    assert (found["P", "C"].problem, found["C", "D"].problem) == (COMPANY_NOT_LISTED, OLD_SYMBOL_SHARED)


@needs_local
def test_a_delisted_company_shares_the_bare_symbol_of_its_numbered_key(world):
    # HQ1's company took HQ in 2004. Y, which gave HQ up in 2020, can have started on 2004-06-01.
    world.renames(("2004-03-01", "A", "HQ"), filed="HQ1")
    world.renames(("2020-01-02", "HQ", "NEW"))
    world.listed("HQ1", "X", "1999-01-04")
    world.listed("NEW", "Y", "2006-06-01")
    world.filing("HQ", "2004-12-31", "2005-02-01", revenue=7.0)
    for ticker in ("HQ", "NEW"):
        world.filing(ticker, "2018-09-30", "2018-11-01")
    result = world.run(apply=True)["HQ"]
    assert (result.status, result.check) == (REFUSED, OLD_SYMBOL_SHARED)
    assert world.rows("SELECT ticker, date FROM sf1 FINAL ORDER BY ticker, date") == [
        ("HQ", "2005-02-01"), ("HQ", "2018-11-01"), ("NEW", "2018-11-01")]


@needs_local
def test_a_rename_before_todays_holder_can_have_started_has_no_known_company(world):
    # Y holds LM today and can have started on 2010-01-04, so the company that became LM in 2007 is another one.
    world.renames(("2007-03-01", "LC", "LM"))
    world.listed("LM", "Y", "2012-01-04")
    assert world.candidates()["LC", "LM"].problem == COMPANY_NOT_LISTED
    # When Y gives LM up, the rows there may be that other company's.
    world.client.command("TRUNCATE TABLE tickers")
    world.renames(("2020-01-02", "Q", "LM"), ("2022-01-03", "LM", "LN"))
    world.listed("LM", "Z", "2021-01-04", table="funds")
    world.listed("LN", "Y", "2012-01-04")
    found = world.candidates()
    assert (found["LC", "LM"].problem, found["LM", "LN"].problem) == (COMPANY_NOT_LISTED, OLD_SYMBOL_SHARED)


@needs_local
def test_a_rename_that_does_not_reach_its_ticker_is_not_given_to_a_later_holder_of_it(world):
    # How the company got from B to C is not in ACTIONS, and it gave C up in 2020. Y lists C today.
    world.renames(("2015-01-02", "A", "B"), filed="C")
    world.renames(("2020-01-02", "C", "D"))
    world.listed("D", "X")
    world.listed("C", "Y", "2010-01-04")
    found = world.candidates()
    assert (found["A", "C"].problem, found["C", "D"].problem) == (COMPANY_NOT_LISTED, OLD_SYMBOL_SHARED)


@needs_local
def test_a_rename_announced_for_a_later_day_is_not_a_rename_yet(world):
    world.renames(("2026-12-01", "A", "B"), ("2026-12-23", "C", "D"), ("2026-12-24", "E", "F"))
    assert set(world.candidates()) == {("A", "B"), ("C", "D")}


@needs_local
def test_an_investor_with_the_same_code_is_not_another_company(world):
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.listed("NEW", "X")
    world.cap("OLD", "2020-06-01")
    alone = world.candidates()
    world.listed("NEW", "INVESTOR", table="holdings_investor")
    assert alone and world.candidates() == alone
    world.listed("NEW", "Y", table="insiders")
    assert world.candidates() != alone


def _renamed_company(world):
    """OLD became NEW on 2023-05-01; NEW holds the served window; another company took OLD in 2024."""
    world.renames(("2023-05-01", "OLD", "NEW"), ("2023-05-01", "OLD", "NEW"))  # ACTIONS repeats rows
    world.listed("NEW", "X")
    world.listed("OLD", "Y", "2024-01-02", table="funds")  # a fund starts at its first price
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
    assert (plan.current, plan.in_start_margin, plan.differing, plan.shared) == ("NEW", 0, {}, {})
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
def test_a_batch_and_the_whole_plan_give_the_same_verdicts_and_counts(world, monkeypatch):
    """A batch is counted from its renames' facts; the whole plan works them out inside each statement."""
    _renamed_company(world)
    world.renames(("2015-01-02", "A", "B"), ("2019-06-03", "B", "C"),  # a chain
                  ("2012-03-01", "S", "S1"), ("2019-06-03", "S", "T"),  # a symbol given up twice
                  ("2018-02-01", "U", "U1"), ("2018-02-01", "V", "V1"), ("2018-02-01", "W", "W1"))
    for ticker, company, first in (("C", "1", "2005-01-03"), ("S1", "2", "2005-01-03"), ("T", "3", "2015-01-02"),
                                   ("U1", "4", "2010-01-04"), ("V1", "5", "2005-01-03")):
        world.listed(ticker, company, first)
    for ticker in ("A", "B", "C", "S", "S1", "U", "U1", "W", "W1"):
        world.filing(ticker, "2010-12-31", "2011-02-15")
    for ticker in ("S", "T"):
        world.filing(ticker, "2015-12-31", "2016-02-15")
    world.filing("V", "2010-12-31", "2011-02-15", revenue=1.0)
    world.filing("V1", "2010-12-31", "2011-02-15", revenue=2.0)
    for ticker, day in (("A", "2010-01-04"), ("B", "2018-01-02"), ("S", "2010-01-04"), ("S", "2016-01-04"),
                        ("U", "2009-06-01"), ("U", "2018-09-03"), ("W", "2017-01-03")):
        world.cap(ticker, day)

    batch = world.results(tables=COVERED_TABLES)
    monkeypatch.setattr(fr, "RENAMES_PER_BATCH", 0)
    whole = world.results(tables=COVERED_TABLES)

    def told(results):
        return [replace(r, moved=+Counter(r.moved), superseded=+Counter(r.superseded)) for r in results]

    assert told(batch) == told(whole)
    assert {(r.rename.old, r.rename.new): r.check for r in batch} == {
        ("OLD", "NEW"): "", ("A", "B"): "", ("B", "C"): "", ("S", "S1"): "", ("S", "T"): "",
        ("U", "U1"): OLD_ROWS_UNEXPLAINED, ("V", "V1"): VALUES_DISAGREE, ("W", "W1"): COMPANY_NOT_LISTED}
    assert {r.rename.old: r.in_start_margin for r in batch}["U"] == 1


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
    world.listed("NEW", "X")
    world.filing("OLD", "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing("NEW", "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing("NEW", "2022-03-31", "2022-11-02", revenue=22.0)
    result = world.run()["OLD"]
    assert (result.status, result.periods_agreed, result.periods_shared) == (APPLIED, 1, 1)


@needs_local
def test_a_chain_ends_under_the_companys_current_symbol(world):
    # The vendor files the served window under C only, so A and B are both checked against C.
    world.renames(("2015-01-02", "A", "B"), ("2023-05-01", "B", "C"))
    world.listed("C", "X")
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
    world.listed("C", "X")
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
    world.listed("NEW", "X")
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


DAILY = COVERED_TABLES[1:2]


def _stopped_in(world, monkeypatch, method, stop=None):
    """Apply the ``daily`` renames, stopping in this step of the write."""
    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, method, stop or MagicMock(side_effect=RuntimeError("stopped")))
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True, tables=DAILY)


def _one_old_row_removed(self, table, params):
    self.client.command("DELETE FROM daily WHERE ticker = 'OLD' AND date = '2020-06-01'")
    raise RuntimeError("stopped")


@needs_local
@pytest.mark.parametrize("method, stop, old, new, logged", [
    ("_year_spans", None, 2, 0, 0),  # backed up, not copied
    ("_missing", None, 2, 2, 0),  # copied, not logged
    ("_delete", None, 2, 2, 1),  # logged, nothing removed
    ("_delete", _one_old_row_removed, 1, 2, 1),
])
def test_a_run_stopped_at_any_step_is_finished_by_the_next_one(world, monkeypatch, method, stop, old, new, logged):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    world.cap("OLD", "2020-06-01", 1.0)
    world.cap("OLD", "2020-06-02", 2.0)
    _stopped_in(world, monkeypatch, method, stop)
    assert (len(world.daily("OLD")), len(world.daily("NEW"))) == (old, new)
    assert world.rows("SELECT count() FROM fundamentals_rename_log") == [(str(logged),)]
    results = world.results(apply=True, tables=DAILY)
    assert not [r.check for r in results if r.check]
    assert world.daily("OLD", "NEW") == [("NEW", "2020-06-01", 1.0), ("NEW", "2020-06-02", 2.0)]
    assert world.rows("SELECT count() FROM daily_rename_backup") == [("2",)], "backed up once"
    assert world.rows("SELECT count() FROM fundamentals_rename_log") == [("1",)]


@needs_local
@pytest.mark.parametrize("gone, stored", [
    (None, [("OLD", "2020-06-01", 7.0), ("OLD", "2020-06-02", 2.0)]),
    ("date = '2020-06-01'", [("OLD", "2020-06-02", 2.0)]),
    ("1", []),
])
def test_old_rows_that_changed_or_went_after_their_backup_are_not_written(
    world, monkeypatch, tmp_path, capsys, gone, stored,
):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"), ("2023-05-01", "SAME", "SAME2"))
    for symbol in ("OLD", "SAME"):
        world.cap(symbol, "2020-06-01", 1.0)
        world.cap(symbol, "2020-06-02", 2.0)
    _stopped_in(world, monkeypatch, "_year_spans")
    if gone:
        world.client.command(f"DELETE FROM daily WHERE ticker = 'OLD' AND {gone}")
    else:
        world.cap("OLD", "2020-06-01", 7.0, LATER)
    copies = "SELECT date, marketcap, reason, backed_up_at FROM daily_rename_backup WHERE ticker = 'OLD' ORDER BY date"
    before = world.rows(copies)
    # A new list is written and approved after the change.
    assert fr.main(_command_on(world, monkeypatch, tmp_path, DAILY)) == 0
    assert world.daily("OLD", "NEW") == stored, "nothing is written under the new symbol"
    assert world.rows(copies) == before and len(before) == 2, "the first copy is kept"
    assert world.daily("SAME", "SAME2") == [("SAME2", "2020-06-01", 1.0), ("SAME2", "2020-06-02", 2.0)]
    assert world.rows("SELECT old_ticker FROM fundamentals_rename_log") == [("SAME",)]
    out = capsys.readouterr().out
    assert f", {2 if gone == '1' else 1} in daily no longer equal the backup" in out
    assert "A person decides which are right" in out and "Renames not finished: 1." in out
    assert not world.backfilled()


@needs_local
def test_the_steps_after_one_with_an_outdated_backup_wait(world, monkeypatch):
    _agreeing(world, ("2015-01-02", "A", "B"), ("2023-05-01", "B", "C"))
    world.cap("A", "2010-01-04", 1.0)
    world.cap("B", "2018-01-02", 2.0)
    _stopped_in(world, monkeypatch, "_missing")  # A's row is also under B
    world.client.command("DELETE FROM daily WHERE ticker = 'A'")
    before = world.daily("A", "B", "C")
    assert before == [("B", "2010-01-04", 1.0), ("B", "2018-01-02", 2.0)]
    results = world.results(apply=True, tables=DAILY)
    assert ("A", BACKUP_OUTDATED, {"daily": 1}) in [(r.rename.old, r.check, r.stale) for r in results]
    assert [r.check for r in results if r.rename.old == "B"] == [WAITS_FOR_STEP]
    assert [r.check for r in results if r.rename.old == "A"] == [BACKUP_OUTDATED], "reported once"
    assert world.daily("A", "B", "C") == before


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
@pytest.mark.parametrize("ticker, problem", [
    ("OLD", "stored rows no longer equal their backup"),
    ("NEW", "the new symbol's rows differ from the backed-up ones"),
])
def test_a_row_stored_again_during_the_run_stops_it_before_any_delete(world, monkeypatch, ticker, problem):
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.listed("NEW", "X")
    for symbol in ("OLD", "NEW"):
        world.filing(symbol, "2022-03-31", "2022-05-02", updated=BEFORE_RENAME)
    missing = FundamentalsRenamer._missing

    def store_again(self, table, renames):  # after the backup and the fill, before the comparison
        world.client.command(
            f"ALTER TABLE sf1 UPDATE sharesbas = 42 WHERE ticker = '{ticker}' SETTINGS mutations_sync = 1")
        return missing(self, table, renames)

    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_missing", store_again)
        with pytest.raises(RuntimeError, match=rf"sf1: {problem}.*OLD -> NEW \(2023-05-01, 1 keys\)"):
            world.run(apply=True)
    # The next run sees that the two rows differ, and refuses the rename.
    assert world.run(apply=True)["OLD"].check == ROWS_DIFFER
    assert world.rows("SELECT ticker FROM sf1 FINAL ORDER BY ticker") == [("NEW",), ("OLD",)]
    assert world.rows("SELECT count() FROM fundamentals_rename_log") == [("0",)]


def _next_holder(world, first):
    """OLD became NEW in 2023. ZED took OLD in 2024, and its own history from 2015 is stored there."""
    world.renames(("2023-05-01", "OLD", "NEW"), ("2024-01-02", "ZED", "OLD"))
    world.listed("NEW", "X")
    world.listed("OLD", "Y", first)
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02")
    world.filing("OLD", "2015-03-31", "2015-04-30", revenue=999.0)
    world.cap("OLD", "2015-06-01", 999.0)


@needs_local
@pytest.mark.parametrize("first", ["2014-01-02", ""])
def test_a_next_holders_history_from_before_the_rename_does_not_move(world, first):
    _next_holder(world, first)  # a next holder whose start is unknown may have started at any time
    result = world.run(apply=True)["OLD"]
    assert (result.status, result.check, result.periods_agreed) == (REFUSED, OLD_SYMBOL_SHARED, 1)
    assert world.daily("OLD", "NEW") == [("OLD", "2015-06-01", 999.0)]
    assert world.rows("SELECT ticker, count() FROM sf1 FINAL GROUP BY ticker ORDER BY ticker") == [("NEW", "1"), ("OLD", "2")]


@needs_local
def test_a_symbol_given_up_twice_splits_its_rows_between_the_two_companies(world):
    world.renames(("2012-03-01", "S", "S1"), ("2019-06-03", "S", "T"))
    world.listed("S1", "W")
    world.listed("T", "X", "2015-01-02")
    for ticker, period, filed in (("S1", "2009-12-31", "2010-02-15"), ("T", "2015-12-31", "2016-02-15")):
        world.filing(ticker, period, filed)
        world.filing("S", period, filed)
    world.cap("S", "2010-01-04", 1.0)
    world.cap("S", "2016-01-04", 2.0)
    assert [(r.rename.new, r.status) for r in world.results(apply=True)] == [("S1", APPLIED), ("T", APPLIED)]
    assert world.daily("S", "S1", "T") == [("S1", "2010-01-04", 1.0), ("T", "2016-01-04", 2.0)]


@needs_local
def test_an_applied_earlier_rename_does_not_open_its_dates_to_the_next_one(world):
    world.renames(("2012-03-01", "S", "S1"))
    world.listed("S1", "W")
    for ticker in ("S", "S1"):
        world.filing(ticker, "2009-12-31", "2010-02-15")
    assert world.run(apply=True)["S"].status == APPLIED
    # The next company at S takes a new symbol, and a row from the first one's time is stored again.
    world.renames(("2019-06-03", "S", "T"))
    world.listed("T", "X", "2015-01-02")
    for ticker in ("S", "T"):
        world.filing(ticker, "2015-12-31", "2016-02-15")
    world.cap("S", "2010-01-04", 1.0)
    world.cap("S", "2016-01-04", 2.0)
    assert world.run(apply=True)["S"].status == APPLIED
    assert world.daily("S", "S1", "T") == [("S", "2010-01-04", 1.0), ("T", "2016-01-04", 2.0)]


@needs_local
def test_a_symbol_given_up_twice_is_refused_when_either_company_could_own_a_row(world):
    world.renames(("2012-03-01", "S", "S1"), ("2019-06-03", "S", "T"))
    world.listed("S1", "W")
    world.listed("T", "X", "2008-01-02")  # already a company while the first one held S
    found = world.candidates()
    assert found["S", "S1"].problem == OLD_SYMBOL_SHARED
    assert (found["S", "T"].problem, found["S", "T"].since) == ("", date(2012, 6, 2)), "after the first one's late rows"


@needs_local
@pytest.mark.parametrize("day", ["1997-06-02", "2024-06-03"])
def test_old_rows_no_known_company_explains_refuse_the_rename(world, day):
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.listed("NEW", "X")  # from 1998, with the margin
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02")
    world.cap("OLD", "2023-05-02")  # a day late: it stays, and refuses nothing
    assert world.run()["OLD"].status == APPLIED
    world.cap("OLD", day)
    result = world.run(apply=True)["OLD"]
    assert (result.status, result.check, result.unexplained) == (REFUSED, OLD_ROWS_UNEXPLAINED, 1)
    assert [d for _, d, _ in world.daily("OLD", "NEW")] == sorted([day, "2023-05-02"])


@needs_local
def test_a_step_waits_when_the_companys_next_step_is_refused(world):
    world.renames(("2015-01-02", "A", "B"), ("2023-05-01", "B", "C"))
    world.listed("C", "X")
    for ticker in ("A", "B", "C"):
        world.filing(ticker, "2014-09-30", "2014-11-03")
    world.cap("B", "2024-06-03")  # nobody is known to have taken B
    assert {k: r.check for k, r in world.run(apply=True).items()} == {"A": LATER_STEP_REFUSED, "B": OLD_ROWS_UNEXPLAINED}
    assert world.rows("SELECT count() FROM sf1 FINAL") == [("3",)], "no row stops half way, under B"


@needs_local
def test_a_company_tickers_does_not_list_is_refused(world):
    world.renames(("2023-05-01", "OLD", "NEW"))
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02")
    assert world.run()["OLD"].check == COMPANY_NOT_LISTED


@needs_local
def test_a_period_of_zeros_is_not_agreement(world):
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.listed("NEW", "X")
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02", 0.0, assets=0.0, netinc=0.0)
    result = world.run()["OLD"]
    assert (result.check, result.periods_shared) == (NO_SHARED_PERIOD, 0), "0 is how an unknown is stored"


@needs_local
def test_a_next_holders_row_equal_to_a_backup_is_kept(world):
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.listed("NEW", "X")
    for ticker in ("OLD", "NEW"):
        world.filing(ticker, "2022-03-31", "2022-05-02")
    assert world.run(apply=True)["OLD"].status == APPLIED
    world.listed("OLD", "Y", "2014-01-02")
    world.filing("OLD", "2022-03-31", "2022-05-02")
    kept = world.results(apply=True)[0]
    assert (kept.status, kept.check, kept.superseded) == (REFUSED, OLD_ROWS_HELD, {"sf1": 1})
    assert world.rows("SELECT count() FROM sf1 FINAL WHERE ticker = 'OLD'") == [("1",)]


def _command_on(world, monkeypatch, folder, tables=COVERED_TABLES):
    """Point the command at this database, without downloads, and return an apply of the list written now."""
    monkeypatch.setattr(load, "DataLoader", MagicMock())
    monkeypatch.setattr(load, "fetch_for_fundamentals_renames", MagicMock())
    monkeypatch.setattr("sigmarail.database.get_client", lambda: world.client)
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    monkeypatch.setattr(fr, "daily_update_lock_path", lambda: folder / "lock")
    monkeypatch.setattr(fr, "hold_daily_update_lock", lambda path: MagicMock())
    monkeypatch.setattr(fr, "FundamentalsRenamer", partial(FundamentalsRenamer, tables=tables))
    return ["--apply", "--approved", str(_approved_file(folder, *world.results(tables=tables)))]


@needs_local
def test_a_stopped_first_hand_run_does_not_let_the_daily_load_apply(world, monkeypatch, tmp_path):
    _renamed_company(world)
    # The list from before the first run also finishes it: the rows a stopped run moved are still the approved ones.
    apply = _command_on(world, monkeypatch, tmp_path)
    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_delete", MagicMock(side_effect=RuntimeError("stopped")))
        with pytest.raises(RuntimeError, match="stopped"):
            fr.main(apply)
    assert world.rows("SELECT DISTINCT source_table FROM fundamentals_rename_log") == [("sf1",)]
    assert not world.backfilled()
    assert fr.main(apply) == 0
    assert world.backfilled()
    assert world.rows("SELECT renames_checked, renames_applied FROM fundamentals_rename_runs") == [("1", "1")]


@needs_local
def test_a_first_hand_run_that_leaves_rows_under_both_symbols_is_not_recorded(world, monkeypatch, tmp_path):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"), ("2023-05-01", "SAME", "SAME2"))
    for symbol in ("OLD", "SAME"):
        world.cap(symbol, "2020-06-01")
    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_missing", MagicMock(side_effect=RuntimeError("stopped")))
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True, tables=COVERED_TABLES[1:2])
    world.listed("OLD", "Y", "2014-01-02")
    # A list written after that leaves OLD out, so nothing in the run waits for an approval.
    assert fr.main(_command_on(world, monkeypatch, tmp_path)) == 0
    assert world.daily("OLD", "NEW", "SAME", "SAME2") == [
        ("NEW", "2020-06-01", 1.0), ("OLD", "2020-06-01", 1.0), ("SAME2", "2020-06-01", 1.0)]
    assert not world.backfilled()


def _stopped_before(world, monkeypatch, argv, table):
    """Run the command, which stops with every table before this one moved, logged and removed."""
    back_up = FundamentalsRenamer._back_up

    def stop(self, covered, *more):
        if covered.name == table:
            raise RuntimeError("stopped")
        back_up(self, covered, *more)

    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_back_up", stop)
        with pytest.raises(RuntimeError, match="stopped"):
            fr.main(argv)


@needs_local
def test_a_rename_that_no_longer_passes_after_one_table_moved_is_not_recorded(world, monkeypatch, tmp_path, capsys):
    _agreeing(world, *(("2023-05-01", name, f"{name}2") for name in ("OLD", "LATE", "SAME")))
    for symbol in ("OLD", "LATE", "SAME"):
        world.cap(symbol, "2020-06-01")
    _stopped_before(world, monkeypatch, _command_on(world, monkeypatch, tmp_path, COVERED_TABLES[:3]), "daily")
    world.client.command("TRUNCATE TABLE tickers")
    for symbol in ("OLD2", "SAME2"):
        world.listed(symbol, f"company of {symbol}")
    world.listed("OLD", "Y", "2014-01-02")  # another company may own the old symbol's rows
    # This company now starts after its row in daily, so nothing shows whose that row is.
    world.listed("LATE2", "company of LATE2", "2022-12-01")
    # A list written now leaves those two out, so nothing in the run waits for an approval.
    assert fr.main([*_command_on(world, monkeypatch, tmp_path, COVERED_TABLES[:3]), "--limit", "0"]) == 0
    assert world.rows("SELECT ticker FROM sf1 FINAL ORDER BY ticker") == [("LATE2",), ("OLD2",), ("SAME2",)]
    assert world.daily("OLD", "OLD2", "LATE", "LATE2", "SAME", "SAME2") == [
        ("LATE", "2020-06-01", 1.0), ("OLD", "2020-06-01", 1.0), ("SAME2", "2020-06-01", 1.0)]
    assert not world.backfilled()
    out = capsys.readouterr().out
    assert "Renames not finished: 2. This run is not recorded as complete" in out
    assert "A person decides whether to finish it or undo it from the backup: 2\n  2023-05-01 LATE -> LATE2: 1 rows" in out
    assert "\n  2023-05-01 OLD -> OLD2: 1 rows" in out


@needs_local
def test_a_partly_moved_rename_that_is_no_longer_checked_is_reported(world, monkeypatch, tmp_path, capsys):
    _agreeing(world, *(("2023-05-01", name, f"{name}2") for name in ("DROP", "BACK", "SAME")))
    for symbol in ("DROP", "BACK", "SAME"):
        world.cap(symbol, "2020-06-01")
    tables = COVERED_TABLES[:2]
    _stopped_before(world, monkeypatch, _command_on(world, monkeypatch, tmp_path, tables), "daily")
    world.client.command("DELETE FROM actions WHERE ticker = 'DROP2'")  # ACTIONS no longer has this rename
    world.renames(("2024-06-03", "BACK2", "BACK"))  # this company takes its old symbol back
    assert not {("DROP", "DROP2"), ("BACK", "BACK2")} & set(world.candidates())
    assert fr.main([*_command_on(world, monkeypatch, tmp_path, tables), "--limit", "0"]) == 0
    assert world.daily("DROP", "DROP2", "BACK", "BACK2", "SAME", "SAME2") == [
        ("BACK", "2020-06-01", 1.0), ("DROP", "2020-06-01", 1.0), ("SAME2", "2020-06-01", 1.0)]
    assert not world.backfilled()
    out = capsys.readouterr().out
    assert "finish it or undo it from the backup: 2\n" in out
    for old in ("DROP", "BACK"):
        assert f"  2023-05-01 {old} -> {old}2: 1 rows" in out


@needs_local
def test_refused_renames_with_no_unfinished_table_do_not_keep_a_run_from_being_recorded(world, monkeypatch, tmp_path):
    _agreeing(world, *(("2023-05-01", name, f"{name}2") for name in ("OLD", "LATE", "SAME")))
    for symbol in ("OLD", "LATE", "SAME"):
        world.cap(symbol, "2020-06-01")
    world.put("metrics", {"ticker": "SAME", "date": "2020-06-01"})
    _stopped_before(world, monkeypatch, _command_on(world, monkeypatch, tmp_path, COVERED_TABLES[:3]), "metrics")
    # OLD and LATE are finished in every table that had rows. OLD's next holder then has a row in one of those,
    # LATE one from long after the rename in a table that had none, and NEVER was refused from the start.
    world.listed("OLD", "Y", "2014-01-02")
    world.cap("OLD", "2015-06-01")
    world.put("metrics", {"ticker": "LATE", "date": "2024-06-03"})
    world.renames(("2023-05-01", "NEVER", "NEVER2"))
    world.cap("NEVER", "2020-06-01")
    assert {k: (r.status, r.check, r.unexplained) for k, r in world.run(tables=COVERED_TABLES[:3]).items()} == {
        "OLD": (REFUSED, OLD_SYMBOL_SHARED, 0), "LATE": (NOTHING_TO_MOVE, "", 1), "NEVER": (REFUSED, NO_SHARED_PERIOD, 0),
        "SAME": (APPLIED, "", 0)}
    assert fr.main(_command_on(world, monkeypatch, tmp_path, COVERED_TABLES[:3])) == 0
    assert world.backfilled()


def _agreeing(world, *renames):
    """Renames of listed companies with one filing under every symbol."""
    world.renames(*renames)
    for symbol in dict.fromkeys(s for _, old, new in renames for s in (old, new)):
        world.filing(symbol, "2014-09-30", "2014-11-03")
    for symbol in {new for _, _, new in renames} - {old for _, old, _ in renames}:
        world.listed(symbol, f"company of {symbol}")


def _approve(world, folder):
    """The list a read-only run writes now, as ``--approved`` reads it."""
    return fr.read_approved(_approved_file(folder, *world.results()))


@needs_local
def test_only_renames_with_the_approved_rows_move(world, tmp_path):
    day = "2023-05-01"
    _agreeing(world, *((day, name, f"{name}2") for name in ("SAME", "GREW", "OTHER", "NOWBAD")))
    for name in ("SAME", "GREW", "OTHER", "NOWBAD"):
        world.cap(name, "2020-06-01")
    approved = _approve(world, tmp_path)
    assert len(approved) == 4
    # The download brings a row, another date for a row, a filing that differs, and a rename.
    world.cap("GREW", "2020-06-02")
    world.client.command("DELETE FROM daily WHERE ticker = 'OTHER'")
    world.cap("OTHER", "2020-06-03")
    world.filing("NOWBAD", "2015-03-31", "2015-05-04", revenue=1.0)
    world.filing("NOWBAD2", "2015-03-31", "2015-05-04", revenue=2.0)
    _agreeing(world, (day, "LATE", "LATE2"))
    stay = ("GREW", "OTHER", "NOWBAD", "LATE")
    before = world.daily(*stay)
    results = world.run(apply=True, approved=approved)
    assert {old: r.check for old, r in results.items()} == {
        "SAME": "", "GREW": CHANGED_SINCE_APPROVAL, "OTHER": CHANGED_SINCE_APPROVAL, "NOWBAD": VALUES_DISAGREE,
        "LATE": NOT_APPROVED}
    assert results["GREW"].left == "daily has 2 rows to move and 0 already under the new symbol, approved 1 and 0"
    assert "other dates" in results["OTHER"].left and "now refuse it" in results["NOWBAD"].left
    assert not results["SAME"].left and "not on the approved list" in results["LATE"].left
    assert world.daily("SAME", "SAME2") == [("SAME2", "2020-06-01", 1.0)]
    assert world.daily(*stay) == before
    assert world.rows("SELECT DISTINCT old_ticker FROM fundamentals_rename_log") == [("SAME",)]


@needs_local
def test_a_row_with_another_value_than_the_approved_one_stays(world, tmp_path):
    day = "2023-05-01"
    _agreeing(world, *((day, name, f"{name}2") for name in ("SAME", "MOVED", "REMOVED")))
    for name in ("SAME", "MOVED", "REMOVED"):
        world.cap(name, "2020-06-01")
        world.cap(name, "2020-06-02")
        world.cap(f"{name}2", "2020-06-02", 5.0, LATER)  # the later version, so the old one is removed
    approved = _approve(world, tmp_path)
    assert all(entry.contents["daily"].keys() == {"moved", "removed"} for entry in approved.values())
    world.cap("MOVED", "2020-06-01", 7.0, LATER)
    world.cap("REMOVED", "2020-06-02", 7.0)
    before = world.daily("MOVED", "MOVED2", "REMOVED", "REMOVED2")
    results = world.run(apply=True, approved=approved)
    assert {old: (r.check, r.left) for old, r in results.items()} == {
        "SAME": ("", ""),
        **{name: (CHANGED_SINCE_APPROVAL, "daily has rows to move or remove with other values than the approved ones")
           for name in ("MOVED", "REMOVED")}}
    assert world.daily("MOVED", "MOVED2", "REMOVED", "REMOVED2") == before
    assert world.daily("SAME", "SAME2") == [("SAME2", "2020-06-01", 1.0), ("SAME2", "2020-06-02", 5.0)]


@needs_local
def test_along_an_approved_chain_a_changed_value_is_seen_after_an_earlier_step_moved(world, monkeypatch, tmp_path):
    _agreeing(world, ("2015-01-02", "A", "B"), ("2023-05-01", "B", "C"))
    world.cap("A", "2010-01-04")
    world.cap("B", "2018-01-02")
    approved = _approve(world, tmp_path)
    write = FundamentalsRenamer._write

    def write_once(self, batch, checked):
        write(self, batch, checked)
        if [c.rename.old for c in batch] == ["A"]:
            raise RuntimeError("stopped")

    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_write", write_once)
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True, approved=approved)
    assert world.daily("A", "B") == [("B", "2010-01-04", 1.0), ("B", "2018-01-02", 1.0)]
    world.cap("B", "2018-01-02", 7.0, LATER)
    assert world.run(apply=True, approved=approved)["B"].check == CHANGED_SINCE_APPROVAL
    world.cap("B", "2018-01-02", 1.0)
    world.client.command("DELETE FROM daily WHERE ticker = 'B' AND marketcap = 7")
    assert world.run(apply=True, approved=approved)["B"].status == APPLIED
    assert world.daily("A", "B", "C") == [("C", "2010-01-04", 1.0), ("C", "2018-01-02", 1.0)]


@needs_local
def test_approved_dates_are_compared_when_only_some_tables_have_rows(world, tmp_path):
    _agreeing(world, ("2023-05-01", "OTHER", "OTHER2"))
    world.cap("OTHER", "2020-06-01")
    approved = fr.read_approved(_approved_file(tmp_path, *world.results(tables=COVERED_TABLES)))
    (entry,) = approved.values()
    assert len(entry.moved) < len(COVERED_TABLES)
    world.client.command("DELETE FROM daily WHERE ticker = 'OTHER'")
    world.cap("OTHER", "2019-03-04", 42.0)
    (result,) = world.results(apply=True, approved=approved, tables=COVERED_TABLES)
    assert result.check == CHANGED_SINCE_APPROVAL and "other dates" in result.left
    assert world.daily("OTHER", "OTHER2") == [("OTHER", "2019-03-04", 42.0)]


@needs_local
def test_an_approved_chain_moves_whole_or_not_at_all(world, tmp_path):
    _agreeing(world, ("2015-01-02", "A", "B"), ("2023-05-01", "B", "C"),
              ("2015-01-02", "X", "Y"), ("2023-05-01", "Y", "Z"))
    for symbol, day in (("A", "2010-01-04"), ("B", "2018-01-02"), ("X", "2010-01-04"), ("Y", "2018-01-02")):
        world.cap(symbol, day)
    approved = _approve(world, tmp_path)
    world.cap("Y", "2018-01-03")
    results = world.run(apply=True, approved=approved)
    assert {old: r.check for old, r in results.items()} == {
        "A": "", "B": "", "X": WAITS_FOR_STEP, "Y": CHANGED_SINCE_APPROVAL}
    assert [t for t, _, _ in world.daily("A", "B", "C", "X", "Y", "Z")] == ["C", "C", "X", "Y", "Y"]


# The new symbol's value and when it was sent, when the old copy (value 1) was sent, and whether the old copy goes.
VALUES_SENT = {
    "SAME": (1.0, STORED, STORED, True),
    "SAMEOLD": (1.0, BEFORE_RENAME, STORED, True),
    "LATER": (5.0, LATER, STORED, True),
    "EQUAL": (5.0, STORED, STORED, True),
    "EARLIER": (5.0, EARLIER, STORED, False),
    "ONDAY": (5.0, ON_RENAME, BEFORE_RENAME, False),
    "BEFORE": (5.0, BEFORE_RENAME, BEFORE_RENAME, False),
}


@needs_local
def test_an_old_row_with_another_value_is_removed_only_when_the_new_one_was_sent_after_the_rename(world):
    _agreeing(world, *(("2023-05-01", old, f"{old}2") for old in VALUES_SENT))
    for old, (stored, updated, old_updated, _) in VALUES_SENT.items():
        world.cap(old, "2020-06-01", 1.0, old_updated)
        world.cap(f"{old}2", "2020-06-01", stored, updated)
    results = world.run(apply=True)
    backed_up = world.rows("SELECT ticker, marketcap, reason FROM daily_rename_backup ORDER BY ticker")
    assert backed_up == [(old, "1.0", "superseded") for old in sorted(VALUES_SENT) if VALUES_SENT[old][3]]
    for old, (stored, _, _, removed) in VALUES_SENT.items():
        new, result = f"{old}2", results[old]
        text = report([result], applied=True)
        if removed:
            assert (result.status, result.superseded["daily"], result.differing) == (APPLIED, 1, {}), old
            assert result.outdated == ({"daily": 1} if stored != 1.0 else {}), old
            assert world.daily(old, new) == [(new, "2020-06-01", stored)], old
            assert (f"{old} -> {new}: 1 in daily" in text) == (stored != 1.0), old
        else:
            assert (result.status, result.check) == (REFUSED, ROWS_DIFFER), old
            assert (result.differing, result.outdated) == ({"daily": 1}, {}), old
            assert world.daily(old, new) == [(old, "2020-06-01", 1.0), (new, "2020-06-01", 5.0)], old
            assert "1 in daily differ" in text, old


# The first market cap sent for the new symbol and when it was sent, the codes its event of 2020-06-01 has where
# the old symbol's has 22 and 34, and whether the old event goes.
EVENTS_SENT = {
    "AGAIN": ("2020-06-01", STORED, "22|34|91", True),
    "OUTSIDE": ("2020-06-02", STORED, "22|34|91", False),
    "ONDAY": ("2020-06-01", ON_RENAME, "22|34|91", False),
    "BEFORE": ("2020-06-01", BEFORE_RENAME, "22|34|91", False),
    "LOSES": ("2020-06-01", STORED, "34|91", False),
    "EMPTY": ("2020-06-01", STORED, "", False),
}


@needs_local
def test_an_event_with_other_codes_is_removed_only_inside_the_window_and_when_no_code_is_lost(world):
    _agreeing(world, *(("2023-05-01", old, f"{old}2") for old in EVENTS_SENT))
    for old, (first, updated, codes, _) in EVENTS_SENT.items():
        world.cap(f"{old}2", first, 5.0, updated)
        world.cap(f"{old}2", "2023-05-02", 5.0, LATER)  # after the rename, so it opens no window
        for symbol, held in ((old, "22|34"), (f"{old}2", codes)):
            world.put("events", {"ticker": symbol, "date": "2020-06-01", "eventcodes": held})
    results = world.run(apply=True, tables=COVERED_TABLES)
    left = world.rows("SELECT ticker, eventcodes FROM events FINAL ORDER BY ticker")
    assert world.rows("SELECT ticker, eventcodes, reason FROM events_rename_backup") == [
        ("AGAIN", "22|34", "superseded")]
    for old, (_, _, codes, removed) in EVENTS_SENT.items():
        result = results[old]
        assert (f"{old}2", codes) in left, old
        assert ((old, "22|34") in left) != removed, old
        if removed:
            assert (result.status, result.outdated, result.differing) == (APPLIED, {"events": 1}, {}), old
        else:
            assert (result.check, result.differing, result.outdated) == (ROWS_DIFFER, {"events": 1}, {}), old


def _holding(ticker, day, investor, units):
    return {"ticker": ticker, "date": day, "investorid": investor, "securitytype": "SHR", "units": units}


def _quarters_sent_again(world):
    """OLD's holdings in shares; the vendor sent NEW's again from 2021-09-30 on, in thousands, without I1 in 2022-03."""
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    world.cap("NEW", "2021-09-30")
    world.cap("OLD", "2019-01-02")  # it moves to NEW, and does not make the window start in 2019
    world.put(
        "sf3",
        _holding("OLD", "2020-03-31", "I1", 1000.0), _holding("NEW", "2020-03-31", "I9", 9.0),  # before the window
        _holding("OLD", "2022-03-31", "I1", 1000.0), _holding("OLD", "2022-03-31", "I2", 2000.0),
        _holding("NEW", "2022-03-31", "I2", 2.0),
        _holding("OLD", "2022-06-30", "I1", 1000.0), _holding("OLD", "2022-06-30", "I2", 2000.0),  # NEW has none
    )


HOLDINGS_LEFT = [
    ("NEW", "2020-03-31", "I1", "1000.0"), ("NEW", "2020-03-31", "I9", "9.0"), ("NEW", "2022-03-31", "I2", "2.0"),
    ("NEW", "2022-06-30", "I1", "1000.0"), ("NEW", "2022-06-30", "I2", "2000.0")]


def _check_the_quarters_sent_again(world):
    holdings = "SELECT ticker, date, investorid, units FROM sf3 FINAL ORDER BY ticker, date, investorid"
    assert world.rows(holdings) == HOLDINGS_LEFT
    assert world.rows("SELECT date, investorid, units, reason FROM sf3_rename_backup ORDER BY date, investorid") == [
        ("2020-03-31", "I1", "1000.0", "moved"), ("2022-03-31", "I1", "1000.0", "not_resent"),
        ("2022-03-31", "I2", "2000.0", "superseded"), ("2022-06-30", "I1", "1000.0", "moved"),
        ("2022-06-30", "I2", "2000.0", "moved")]
    log = "SELECT rows_moved, rows_superseded, rows_not_resent FROM fundamentals_rename_log WHERE source_table = 'sf3'"
    assert world.rows(log) == [("3", "1", "1")]


@needs_local
def test_a_holding_left_out_of_a_quarter_sent_again_is_removed_and_not_moved(world, tmp_path):
    _quarters_sent_again(world)
    plan = world.results(tables=COVERED_TABLES)
    (result,) = plan
    assert (result.moved["sf3"], result.superseded["sf3"], result.not_resent) == (3, 1, {"sf3": 1})
    assert (result.outdated, result.differing) == ({"sf3": 1}, {})
    approved = fr.read_approved(_approved_file(tmp_path, *plan))
    done = world.run(apply=True, approved=approved, tables=COVERED_TABLES)["OLD"]
    assert (done.status, done.not_resent) == (APPLIED, {"sf3": 1})
    _check_the_quarters_sent_again(world)
    assert world.run(apply=True, tables=COVERED_TABLES) == {}, "nothing is left to check"


@needs_local
@pytest.mark.parametrize("step", ["_back_up", "_missing", "_delete"])
def test_a_run_stopped_among_the_holdings_ends_as_one_that_was_not(world, monkeypatch, tmp_path, step):
    _quarters_sent_again(world)
    approved = fr.read_approved(_approved_file(tmp_path, *world.results(tables=COVERED_TABLES)))
    whole = getattr(FundamentalsRenamer, step)

    def stop(self, table, *more):
        if table.name == "sf3":
            raise RuntimeError("stopped")
        return whole(self, table, *more)

    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, step, stop)
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True, approved=approved, tables=COVERED_TABLES)
    assert world.rows("SELECT count() FROM daily FINAL WHERE ticker = 'OLD'") == [("0",)]
    assert world.rows("SELECT count() FROM sf3 FINAL WHERE ticker = 'OLD'") == [("5",)]
    finished = world.results(apply=True, approved=approved, tables=COVERED_TABLES)
    assert {r.status for r in finished} <= {APPLIED}, "a rename with only the removal left is finished without a line"
    _check_the_quarters_sent_again(world)


@needs_local
def test_a_holding_is_kept_when_the_new_symbol_no_longer_holds_its_quarter(world, monkeypatch):
    _quarters_sent_again(world)
    delete = FundamentalsRenamer._delete

    def stop(self, table, params):
        if table.name == "sf3":
            raise RuntimeError("stopped")
        delete(self, table, params)

    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_delete", stop)
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True, tables=COVERED_TABLES)
    world.client.command("DELETE FROM sf3 WHERE ticker = 'NEW' AND date = '2022-03-31'")
    results = world.results(apply=True, tables=COVERED_TABLES)
    assert NEW_ROWS_MISSING in [r.check for r in results]
    assert world.rows("SELECT count() FROM sf3 FINAL WHERE ticker = 'OLD'") == [("5",)]


@needs_local
def test_holdings_left_out_since_the_approval_are_kept(world, tmp_path):
    _quarters_sent_again(world)
    approved = fr.read_approved(_approved_file(tmp_path, *world.results(tables=COVERED_TABLES)))
    world.put("sf3", _holding("NEW", "2022-06-30", "I9", 9.0))  # the download brings the quarter, without I1 and I2
    result = world.run(apply=True, approved=approved, tables=COVERED_TABLES)["OLD"]
    assert (result.check, result.not_resent) == (CHANGED_SINCE_APPROVAL, {"sf3": 3})
    assert world.rows("SELECT count() FROM sf3 FINAL WHERE ticker = 'OLD'") == [("5",)]


def test_a_started_rename_removes_no_more_holdings_than_approved():
    approved = fr.Approved({"sf3": 2}, {}, {"sf3": 1}, {}, {}, {}, ())
    gap = partial(fr.approval_gap, approved=approved, tables=["sf3"], started=["sf3"])
    assert not gap(FundamentalsResult(AB, APPLIED, moved={"sf3": 1}, superseded={"sf3": 1}, not_resent={"sf3": 1}))
    assert gap(FundamentalsResult(AB, APPLIED, moved={"sf3": 1}, not_resent={"sf3": 2})) == (
        "sf3 has 2 rows the vendor did not send again to remove, approved 1")


@needs_local
@pytest.mark.parametrize("updated, applied", [("2016-01-04 00:00:00", True), (STORED, False)])
def test_along_a_chain_each_symbols_row_counts_from_the_time_the_company_had_it(world, updated, applied):
    # The company was B from 2015 to 2023: what the vendor sent for B after that may be another company's.
    _agreeing(world, ("2015-01-02", "A", "B"), ("2023-05-01", "B", "C"))
    for symbol, value, sent in (("A", 1.0, "2014-12-01 00:00:00"), ("B", 2.0, updated), ("C", 3.0, LATER)):
        world.cap(symbol, "2010-01-04", value, sent)
    results = world.run(apply=True)
    assert (results["B"].status, results["B"].outdated) == (APPLIED, {"daily": 1})
    if applied:
        assert (results["A"].status, results["A"].outdated) == (APPLIED, {"daily": 1})
        assert world.daily("A", "B", "C") == [("C", "2010-01-04", 3.0)]
    else:
        assert (results["A"].check, results["A"].differing) == (ROWS_DIFFER, {"daily": 1})
        assert world.daily("A", "B", "C") == [("A", "2010-01-04", 1.0), ("C", "2010-01-04", 3.0)]
    kept = world.rows("SELECT ticker, marketcap FROM daily_rename_backup ORDER BY ticker")
    assert kept == [("A", "1.0"), ("B", "2.0")][0 if applied else 1:]


@needs_local
def test_older_copies_the_approved_list_does_not_count_are_kept(world, tmp_path):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    for symbol in ("OLD", "NEW"):
        world.cap(symbol, "2020-06-01", 1.0)
    approved = _approve(world, tmp_path)
    world.cap("NEW", "2020-06-01", 5.0, LATER)  # the download brings a later version of the same row
    result = world.run(apply=True, approved=approved)["OLD"]
    assert (result.check, result.left) == (
        CHANGED_SINCE_APPROVAL, "daily has 1 older copies with other values to remove, approved 0")
    assert world.daily("OLD", "NEW") == [("NEW", "2020-06-01", 5.0), ("OLD", "2020-06-01", 1.0)]
    assert world.run(apply=True, approved=_approve(world, tmp_path))["OLD"].status == APPLIED
    assert world.daily("OLD", "NEW") == [("NEW", "2020-06-01", 5.0)]


def _rows_that_differ(world):
    """Renames whose ``sf1`` rows differ in the first, the last or several value columns, and one that is the same."""
    names = ("AAA", "BBB", "CCC", "DDD", "ZZZ")
    _agreeing(world, *(("2023-05-01", name, f"{name}2") for name in names))
    first, *_, last = _value_columns(world)
    for name, day, more in (("AAA", "2015-02-02", {first: "2015-03-31"}), ("CCC", "2015-02-02", {last: 7.0}),
                            ("CCC", "2015-05-04", {last: 7.0, "sharesbas": 9.0}), ("ZZZ", "2020-02-03", {last: 7.0})):
        world.filing(name, day, day)
        world.filing(f"{name}2", day, day, updated=BEFORE_RENAME, **more)
    return {"AAA": {first: 1}, "CCC": {last: 2, "sharesbas": 1}, "ZZZ": {last: 1}}


def _value_columns(world):
    stored = [c for c, in world.rows("SELECT name FROM system.columns WHERE database = currentDatabase() "
                                     "AND table = 'sf1' ORDER BY position")]
    return [c for c in stored if c not in ("ticker", "lastupdated", *COVERED_TABLES[0].key)]


@needs_local
def test_comparing_in_pieces_finds_what_one_whole_comparison_finds(world, monkeypatch):
    expected = _rows_that_differ(world)

    def found(renames, columns):
        monkeypatch.setattr(fr, "RENAMES_PER_READ", renames)
        monkeypatch.setattr(fr, "COLUMNS_PER_READ", columns)
        return world.run(tables=COVERED_TABLES[:1])

    whole = found(1000, 1000)
    assert {k: r.differing_columns["sf1"] for k, r in whole.items() if r.differing} == expected
    assert {k: r.differing["sf1"] for k, r in whole.items() if r.differing} == {"AAA": 1, "CCC": 2, "ZZZ": 1}, (
        "a key that differs in two columns counts once")
    assert found(2, 25) == whole
    assert {k: r.check for k, r in whole.items()} == {
        "AAA": ROWS_DIFFER, "BBB": "", "CCC": ROWS_DIFFER, "DDD": "", "ZZZ": ROWS_DIFFER}


@needs_local
@pytest.mark.parametrize("apply", [False, True])
def test_a_piece_that_cannot_be_read_fails_the_run(world, monkeypatch, apply):
    """The check compares stored rows; an apply compares them with the backup too, before it deletes any."""
    _agreeing(world, *(("2023-05-01", name, f"{name}2") for name in ("AAA", "BBB", "CCC")))
    monkeypatch.setattr(fr, "RENAMES_PER_READ", 2)
    query, last = FundamentalsRenamer._query, _value_columns(world)[-1]

    def out_of_memory(self, sql, parameters=None, *more, **named):
        # Only the last piece: the last renames' last columns.
        if (last in (parameters or {}).get("columns", ()) and "CCC" in parameters["o"]
                and ("sf1_rename_backup" in sql) == apply):
            raise DatabaseError("Code: 241. MEMORY_LIMIT_EXCEEDED")
        return query(self, sql, parameters, *more, **named)

    monkeypatch.setattr(FundamentalsRenamer, "_query", out_of_memory)
    with pytest.raises(DatabaseError, match="MEMORY_LIMIT_EXCEEDED"):
        world.run(apply=apply)
    assert world.rows("SELECT countIf(ticker LIKE '%2'), count() FROM sf1 FINAL") == [("3", "6")], "no row is removed"


@needs_local
def test_the_newest_version_of_a_row_is_compared_when_its_quarter_changed(world):
    # The quarter is sf1's partition and not in its key, so one row's versions can be in two partitions.
    _agreeing(world, *(("2023-05-01", name, f"{name}2") for name in ("OLD", "NEW")))
    for symbol in ("OLD", "OLD2", "NEW", "NEW2"):
        world.filing(symbol, "2022-03-31", "2022-05-02")
    for symbol in ("OLD", "NEW2"):
        world.filing(symbol, "2022-03-31", "2022-05-02", calendardate="2022-06-30", updated=LATER)
    results = world.run()
    assert (results["OLD"].check, results["OLD"].differing_columns) == (ROWS_DIFFER, {"sf1": {"calendardate": 1}})
    assert (results["NEW"].status, results["NEW"].outdated) == (APPLIED, {"sf1": 1})


@needs_local
def test_the_newest_version_of_a_row_moves_when_its_quarter_changed(world):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    world.filing("OLD", "2022-03-31", "2022-05-02", sharesbas=1.0)
    world.filing("OLD", "2022-03-31", "2022-05-02", sharesbas=2.0, calendardate="2022-06-30", updated=LATER)
    assert world.run(apply=True)["OLD"].status == APPLIED
    row = "SELECT ticker, calendardate, toInt32(sharesbas) FROM {} WHERE date = '2022-05-02'"
    assert world.rows(row.format("sf1_rename_backup")) == [("OLD", "2022-06-30", "2")]
    assert world.rows(row.format("sf1")) == [("NEW", "2022-06-30", "2")], "neither old version stays"


@needs_local
def test_rows_backed_up_a_few_years_at_a_time_all_move(world, monkeypatch):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    days = ["2015-02-02", "2016-12-31", "2017-01-01", "2019-05-02", "2022-05-02"]  # two groups, then one year
    for day in days:
        world.filing("OLD", day, day)
        world.cap("OLD", day)
    monkeypatch.setattr(fr, "YEARS_PER_READ", 2)
    assert world.run(apply=True)["OLD"].moved == {"sf1": 5, "daily": 5}
    for table in ("sf1", "daily"):
        moved = "SELECT ticker, date FROM {} WHERE date != '2014-11-03' ORDER BY date"
        assert world.rows(moved.format(f"{table}_rename_backup")) == [("OLD", day) for day in days]
        assert world.rows(moved.format(f"{table} FINAL")) == [("NEW", day) for day in days]


@needs_local
@pytest.mark.parametrize("stored, updated, applied", [
    (1.0, "2012-01-03 00:00:00", True), (5.0, "2012-01-03 00:00:00", False), (5.0, STORED, True)])
def test_a_row_another_company_left_at_the_new_symbol_refuses_the_rename_when_it_differs(
        world, stored, updated, applied):
    # B became Z in 2012 and A took B in 2015: the row at B from 2011 is Z's, unless it was sent after 2015.
    world.renames(("2012-01-04", "B", "Z"), ("2015-01-02", "A", "B"))
    world.listed("Z", "X")
    world.listed("B", "Y", "2005-01-03")
    for symbol in ("A", "B"):
        world.filing(symbol, "2014-09-30", "2014-11-03")
    world.cap("A", "2011-06-01", 1.0, "2011-06-02 00:00:00")
    world.cap("B", "2011-06-01", stored, updated)
    before = world.daily("A", "B", "Z")
    results = world.run(apply=True)
    assert results["B"].check == NO_SHARED_PERIOD
    if applied:
        assert (results["A"].status, results["A"].shared) == (APPLIED, {})
        assert world.daily("A", "B", "Z") == [("B", "2011-06-01", stored)]
    else:
        assert (results["A"].check, results["A"].shared) == (NEW_SYMBOL_SHARED, {"daily": 1})
        assert world.daily("A", "B", "Z") == before


UNDATED = ("sf2", "sf3", "sf3a")


def _another_value_at(world, table, old, new, day):
    """A row for the same key under both symbols, with 1.0 in the old one and 5.0 in the new one."""
    column = world.rows(
        "SELECT name FROM system.columns WHERE database = currentDatabase() AND NOT is_in_sorting_key "
        f"AND table = '{table}' AND type LIKE '%Float%' ORDER BY position LIMIT 1")[0][0]
    world.put(table, *({"ticker": symbol, "date": day, column: value} for symbol, value in ((old, 1.0), (new, 5.0))))
    return column


# The first and last ``daily`` days sent again, the day of the row, and the tables where its new copy counts as sent
# again.
QUARTER_EARLIER = {
    "QUARTER": ("2011-08-15", "2023-05-01", "2011-06-30", ("sf2", "sf3a")),
    "ATQUARTEREND": ("2011-06-30", "2023-05-01", "2011-03-31", ("sf2", "sf3a")),
    "TOOEARLY": ("2011-08-15", "2023-05-01", "2011-06-29", ()),
    "NOWINDOW": (None, None, "2011-06-30", ()),
    "ONEDAY": ("2023-05-01", "2023-05-01", "2023-03-31", ()),
    "TWODAYS": ("2023-04-30", "2023-05-01", "2023-03-31", ()),  # the day before, corrected the day after
    "ONEOLDDAY": ("2011-08-15", "2011-08-15", "2011-06-30", ()),
}


@pytest.mark.parametrize("first, renamed, days, start", [
    ("2023-01-01", "2023-05-01", 60, "2022-12-31"),
    ("2023-01-01", "2023-05-01", 59, "2023-01-01"),  # under half of the 120 days
    ("2023-01-02", "2023-05-01", 80, "2023-01-02"),  # no whole quarter
    ("2023-06-30", "2023-07-01", 2, "2023-06-30"),  # a quarter end, corrected the day after the rename
])
def test_the_window_reaches_back_a_quarter_only_when_a_history_was_sent_again(first, renamed, days, start):
    table = next(t for t in COVERED_TABLES if t.name == "sf2")
    dates = map(date.fromisoformat, (first, renamed))
    assert table.window_start(*dates, days) == date.fromisoformat(start)


@needs_local
def test_ownership_rows_are_sent_again_from_a_quarter_before_the_daily_window(world):
    cases = {
        f"{name}{table}": (table, first, last, day, table in tables)
        for name, (first, last, day, tables) in QUARTER_EARLIER.items() for table in UNDATED
    }
    _agreeing(world, *(("2023-05-01", old, f"{old}2") for old in cases))
    columns = {}
    for old, (table, first, last, day, _) in cases.items():
        if first:
            world.caps(f"{old}2", first, last)
        columns[table] = _another_value_at(world, table, old, f"{old}2", day)
    results = world.run(apply=True, tables=COVERED_TABLES)
    for old, (table, _, _, _, removed) in cases.items():
        result, column = results[old], columns[table]
        stored = world.rows(f"SELECT ticker, {column} FROM {table} WHERE ticker IN ('{old}', '{old}2') ORDER BY ticker")
        backup = world.rows(f"SELECT {column}, reason FROM {table}_rename_backup WHERE ticker = '{old}'")
        if removed:
            assert (result.status, result.outdated) == (APPLIED, {table: 1}), old
            assert (stored, backup) == ([(f"{old}2", "5.0")], [("1.0", "superseded")]), old
        else:
            assert (result.check, result.differing, result.outdated) == (ROWS_DIFFER, {table: 1}, {}), old
            assert (stored, backup) == ([(old, "1.0"), (f"{old}2", "5.0")], []), old


@needs_local
def test_a_former_holders_undated_row_from_before_the_window_refuses_the_rename(world):
    # B became Z in 2012 and A took B in 2015. A row at B from 2011 is Z's, unless the daily window shows it was
    # sent again: the quarter before that window is no evidence while another company had the symbol.
    days = {"IN": ("2011-06-30", "2011-06-30"), "QUARTER": ("2011-07-01", "2011-06-30"),
            "OLDER": ("2011-07-01", "2011-03-31")}
    cases = {f"{case}{table}": (table, *days[case]) for case in days for table in UNDATED}
    world.renames(*(r for c in cases for r in (("2012-01-04", f"B{c}", f"Z{c}"), ("2015-01-02", f"A{c}", f"B{c}"))))
    for case, (table, first, day) in cases.items():
        old, new = f"A{case}", f"B{case}"
        world.listed(f"Z{case}", f"X{case}")
        world.listed(new, f"Y{case}", "2005-01-03")
        for symbol in (old, new):
            world.filing(symbol, "2014-09-30", "2014-11-03")
        world.caps(new, first, "2015-01-02")
        _another_value_at(world, table, old, new, day)
    results = world.run(apply=True, tables=COVERED_TABLES)
    for case, (table, first, day) in cases.items():
        result = results[f"A{case}"]
        if day >= first:
            assert (result.status, result.outdated) == (APPLIED, {table: 1}), case
        else:
            assert (result.check, result.shared) == (NEW_SYMBOL_SHARED, {table: 1}), case
            assert world.rows(f"SELECT count() FROM {table} WHERE ticker = 'A{case}'") == [("1",)], case


@needs_local
def test_a_stopped_run_keeps_the_old_row_when_another_company_may_own_the_new_one(world, monkeypatch):
    _agreeing(world, *(("2023-05-01", old, f"{old}2") for old in ("SAME", "OTHER")))
    for old in ("SAME", "OTHER"):
        world.caps(f"{old}2", "2011-08-15", "2023-05-01")
        column = _another_value_at(world, "sf3a", old, f"{old}2", "2011-06-30")
    delete = FundamentalsRenamer._delete

    def stop(self, table, params):
        if table.name == "sf3a":
            raise RuntimeError("stopped")
        delete(self, table, params)

    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_delete", stop)
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True, tables=COVERED_TABLES)
    # Since then, the vendor says that another company took the symbol in 2012, so it may own the row of 2011.
    world.renames(("2012-01-04", "FIRST", "OTHER2"))
    results = world.results(apply=True, tables=COVERED_TABLES)
    assert [(r.rename.old, r.check, r.superseded) for r in results if r.status == REFUSED] == [
        ("OTHER", fr.NEW_ROWS_DIFFER, {"sf3a": 1})]
    assert world.rows(f"SELECT ticker, {column} FROM sf3a FINAL ORDER BY ticker") == [
        ("OTHER", "1.0"), ("OTHER2", "5.0"), ("SAME2", "5.0")]


@needs_local
def test_a_holder_not_known_is_the_same_company_a_quarter_before_the_window_only_with_its_name(world):
    # The vendor files a company's earlier renames under its current symbol, so FIRST, then OLD, arrive at NEW.
    # A row from an older quarter stays refused whatever the names.
    cases = {"SAME": ("NEW CO", "2011-06-30"), "OTHER": ("OTHER CO", "2011-06-30"), "NONE": ("", "2011-06-30"),
             "OLDER": ("NEW CO", "2011-03-31")}
    for case, (name, day) in cases.items():
        world.put("actions", *(
            {"date": on, "action": action, "ticker": f"N{case}", "contraticker": symbol, "name": named}
            for on, old, named in (("2012-01-04", f"F{case}", name), ("2023-05-01", f"O{case}", "NEW CO"))
            for action, symbol in (("tickerchangefrom", old), ("tickerchangeto", f"N{case}"))))
        world.listed(f"N{case}", f"X{case}")
        for symbol in (f"O{case}", f"N{case}"):
            world.filing(symbol, "2014-09-30", "2014-11-03")
        world.caps(f"N{case}", "2011-08-15", "2023-05-01")
        _another_value_at(world, "sf3a", f"O{case}", f"N{case}", day)
    results = world.run(tables=COVERED_TABLES)
    assert {case: results[f"O{case}"].check for case in cases} == {
        "SAME": "", "OTHER": NEW_SYMBOL_SHARED, "NONE": NEW_SYMBOL_SHARED, "OLDER": NEW_SYMBOL_SHARED}


@needs_local
def test_rows_inside_the_start_margin_are_counted_for_the_approval(world):
    # A company TICKERS never listed could have held OLD in 2009: rule 2's two years let the row move.
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.listed("NEW", "X", "2010-06-01")
    for symbol in ("OLD", "NEW"):
        world.filing(symbol, "2014-09-30", "2014-11-03")
    world.cap("OLD", "2009-03-02")
    world.cap("OLD", "2010-06-01")
    result = world.run()["OLD"]
    assert (result.status, result.in_start_margin, result.rows) == (APPLIED, 1, 3)
    assert result.summary()["in_start_margin"] == 1
    assert "2023-05-01 OLD -> NEW: 1 of 3 rows" in report([result], applied=False, limit=0)


@needs_local
def test_a_rename_that_no_longer_passes_after_its_rows_were_copied_is_reported(world, monkeypatch):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    world.cap("OLD", "2020-06-01")
    daily = COVERED_TABLES[1:2]
    with monkeypatch.context() as m:
        m.setattr(FundamentalsRenamer, "_missing", MagicMock(side_effect=RuntimeError("stopped")))
        with pytest.raises(RuntimeError, match="stopped"):
            world.run(apply=True, tables=daily)
    both = [("NEW", "2020-06-01", 1.0), ("OLD", "2020-06-01", 1.0)]
    assert world.daily("OLD", "NEW") == both
    assert [r.status for r in world.results(tables=daily)] == [APPLIED], "the next run would finish it"
    world.listed("OLD", "Y", "2014-01-02")
    for apply in (False, True):
        results = world.results(apply=apply, tables=daily)
        assert [(r.check, r.moved) for r in results] == [
            (STARTED_UNFINISHED, {"daily": 1}), (OLD_SYMBOL_SHARED, {"daily": 0})]
        assert "A person decides whether to finish it or undo it" in report(results, applied=apply)
    assert world.daily("OLD", "NEW") == both, "neither finished nor undone"


@needs_local
def test_unexplained_rows_are_reported_when_there_is_nothing_to_move(world):
    world.renames(("2023-05-01", "OLD", "NEW"))
    world.listed("NEW", "X")
    world.cap("OLD", "2024-06-03")  # nobody is known to have taken OLD
    result = world.run()["OLD"]
    assert (result.status, result.unexplained) == (NOTHING_TO_MOVE, 1)
    text = report([result], applied=False, limit=0)
    assert "cannot be matched to a company: 1\n  2023-05-01 OLD -> NEW: 1 rows" in text


@needs_local
def test_a_fund_that_starts_on_the_rename_date_shares_the_old_symbol(world):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    world.listed("OLD", "Y", "2023-05-02", table="funds")
    assert world.run()["OLD"].status == APPLIED
    world.listed("OLD", "Z", "2023-05-01", table="funds")
    assert world.run()["OLD"].check == OLD_SYMBOL_SHARED


@needs_local
def test_a_next_holder_known_only_from_its_own_rename_shares_the_old_symbol(world):
    _agreeing(world, ("2023-05-01", "OLD", "NEW"))
    assert world.run()["OLD"].status == APPLIED
    world.renames(("2024-01-02", "ZED", "OLD"))  # TICKERS does not list ZED's company, so its start is unknown
    assert world.run()["OLD"].check == OLD_SYMBOL_SHARED


@needs_local
def test_only_the_named_symbols_are_checked(world):
    world.renames(("2023-05-01", "A", "B"), ("2023-05-01", "X", "Y"))
    world.cap("A", "2020-01-02")
    world.cap("X", "2020-01-02")
    assert set(world.run()) == {"A", "X"}
    assert set(world.run(tickers={"Y"})) == {"X"}


def _unlisted_company(world, old="OLD", new="NEW", company="X"):
    """The company went from ``old`` to ``new`` on 2023-05-02; only its fundamentals label, still ``old``, shows it."""
    world.listed(new, company)
    world.listed(old, company, table="fundamentals")
    ticker_gate.write_gate(world.client.client)
    for ticker, day, sent in ((old, "2023-04-28", "2023-04-28"), (old, "2023-05-01", "2023-05-01"),
                              (new, "2023-05-01", "2023-05-02"), (new, "2023-05-02", "2023-05-02")):
        world.put("sep", {"ticker": ticker, "date": day, "close": 3.0, "closeadj": 3.0, "closeunadj": 3.0,
                          "lastupdated": datetime.fromisoformat(f"{sent}T12:00")})
    for ticker in (old, new):
        world.filing(ticker, "2022-03-31", "2022-05-02", revenue=20.0)
    world.filing(old, "2010-12-31", "2011-02-15", revenue=10.0)
    world.cap(old, "2020-06-01", 2.0)


UNLISTED = _rename("2023-05-02", "OLD", "NEW")


@needs_local
def test_a_rename_only_tickers_shows_moves_and_logs_the_permaticker(world):
    _unlisted_company(world)
    plan = world.run(only={("OLD", "NEW")})["OLD"]
    assert (plan.rename, plan.status, plan.current) == (UNLISTED, APPLIED, "NEW")
    assert (plan.moved, plan.superseded) == ({"sf1": 1, "daily": 1}, {"sf1": 1, "daily": 0})
    assert FundamentalsRenamer(world.client, today=TODAY).stored_symbols() >= {"OLD"}

    done = world.run(apply=True, only={("OLD", "NEW")})["OLD"]
    assert (done.status, done.moved) == (APPLIED, {"sf1": 1, "daily": 1})
    assert world.daily("OLD", "NEW") == [("NEW", "2020-06-01", 2.0)]
    assert world.rows("SELECT ticker, reportperiod, toInt32(revenue) FROM sf1 FINAL ORDER BY reportperiod") == [
        ("NEW", "2010-12-31", "10"), ("NEW", "2022-03-31", "20")]
    evidence = world.rows("SELECT DISTINCT actions_row FROM fundamentals_rename_log")
    assert [json.loads(row) for row, in evidence] == [
        {"date": "2023-05-02", "evidence": "shared_permaticker", "permaticker": "X", "ticker": "NEW",
         "contraticker": "OLD"}]


@needs_local
def test_the_price_log_keeps_an_unlisted_rename_after_tickers_is_loaded_again(world):
    _unlisted_company(world)
    [moved] = PriceRenamer(world.client, apply=True).run(only={("OLD", "NEW")})
    assert (moved.rename, moved.status, [str(b.date) for b in moved.moved]) == (UNLISTED, APPLIED, ["2023-04-28"])
    world.client.command("TRUNCATE TABLE tickers")
    world.listed("NEW", "X")
    world.listed("NEW", "X", table="fundamentals")
    plan = world.run()["OLD"]
    assert (plan.rename, plan.status, plan.moved) == (UNLISTED, NEEDS_NAMING, {"sf1": 1, "daily": 1})


SIX = [("CPAC", "CPACY"), ("PULM", "MTXL"), ("HOWL", "AMBX"), ("BRAG", "BRGGF"), ("HTCO", "HTI"), ("SIXTH", "SIX")]


def _six_and_an_event(world):
    """Six companies only TICKERS shows as renamed, and A -> B, which ACTIONS lists."""
    for number, (old, new) in enumerate(SIX):
        _unlisted_company(world, old, new, f"X{number}")
    _agreeing(world, ("2023-05-01", "A", "B"))


def _nightly(world):
    """The daily load's step with --apply-renames, after the first hand run."""
    def no_download(*_, **__):
        raise AssertionError("none of these renames is recent")

    renamer = FundamentalsRenamer(world.client, apply=True, today=TODAY)
    renamer._ensure_tables()
    if not renamer.backfilled():
        renamer.record_run([])
    loader = SimpleNamespace(client=world.client, download_data=no_download)
    return {(r.rename.old, r.rename.new): r for r in load.apply_fundamentals_renames(loader, apply=True, today=TODAY)}


def _caps_under(world):
    return world.rows("SELECT ticker FROM daily FINAL WHERE date = '2020-06-01' ORDER BY ticker")


@needs_local
def test_the_load_moves_the_renames_of_actions_and_only_reports_the_unlisted_ones(world, capsys):
    _six_and_an_event(world)
    found = _nightly(world)
    assert {pair: r.status for pair, r in found.items()} == {("A", "B"): APPLIED, **{p: NEEDS_NAMING for p in SIX}}
    assert world.rows("SELECT DISTINCT old_ticker FROM fundamentals_rename_log") == [("A",)]
    assert _caps_under(world) == sorted((old,) for old, _ in SIX)
    said = capsys.readouterr().out.splitlines()
    [title] = [line for line in said if line.startswith("Not moved, because ACTIONS doesn't list the rename")]
    assert title == (
        "Not moved, because ACTIONS doesn't list the rename and only TICKERS shows it: 6. Check each one. To move it, "
        "write its list with sigmarail-fundamentals-renames --renames OLD:NEW --report FILE, then run the same --renames "
        "with --apply --approved FILE")
    for number, (old, new) in enumerate(SIX):
        assert (f"  2023-05-02 {old} -> {new}, permaticker X{number}: would move 1 in sf1, move 1 in daily, "
                "remove 1 in sf1") in said


@needs_local
def test_a_hand_run_moves_only_the_unlisted_renames_it_names(world, tmp_path):
    _six_and_an_event(world)
    path = tmp_path / "approved.jsonl"
    plans = [*world.results(only=set(SIX)), *world.results(only={("A", "B")})]
    path.write_text("".join(json.dumps(r.summary()) + "\n" for r in plans), encoding="utf-8")
    approved = fr.read_approved(path)
    assert {key[1:] for key in approved} == {("A", "B"), *SIX}

    everything = world.results(apply=True, approved=approved)
    assert {(r.rename.old, r.rename.new): (r.status, r.left) for r in everything} == {
        ("A", "B"): (APPLIED, ""), **{pair: (NEEDS_NAMING, "") for pair in SIX}}
    assert _caps_under(world) == sorted((old,) for old, _ in SIX)
    assert set(world.run(apply=True, tickers={"SIXTH"})) == {"SIXTH"}

    named = world.results(apply=True, approved=approved, only=set(SIX[:5]))
    assert {(r.rename.old, r.rename.new): r.status for r in named} == {pair: APPLIED for pair in SIX[:5]}
    assert _caps_under(world) == sorted([("SIXTH",), *((new,) for _, new in SIX[:5])])


@needs_local
def test_a_refused_unlisted_rename_the_vendor_settles_later_is_still_only_reported(world, capsys):
    _unlisted_company(world)
    world.filing("NEW", "2022-03-31", "2022-05-02", revenue=21.0, updated="2026-12-21 23:00:00")
    [refused] = _nightly(world).values()
    assert (refused.rename, refused.status, refused.check) == (UNLISTED, REFUSED, VALUES_DISAGREE)
    assert "  2023-05-02 OLD -> NEW: 0 of 1 periods agree, 3 rows stay" in capsys.readouterr().out.splitlines()
    world.filing("NEW", "2022-03-31", "2022-05-02", revenue=20.0, updated="2026-12-22 23:00:00")
    [settled] = _nightly(world).values()
    assert (settled.rename, settled.status, settled.rows) == (UNLISTED, NEEDS_NAMING, 3)
    assert world.daily("OLD", "NEW") == [("OLD", "2020-06-01", 2.0)]


@needs_local
def test_rows_left_after_a_logged_unlisted_rename_are_reported_and_not_removed(world):
    _unlisted_company(world)
    world.run(apply=True, only={("OLD", "NEW")})
    world.cap("OLD", "2020-06-01", 2.0)  # as if the run had stopped before it removed the row
    [result] = world.results(apply=True)
    assert (result.rename, result.status, result.superseded) == (UNLISTED, NEEDS_NAMING, {"daily": 1})
    assert world.daily("OLD", "NEW") == [("NEW", "2020-06-01", 2.0), ("OLD", "2020-06-01", 2.0)]
    world.run(apply=True, only={("OLD", "NEW")})
    assert world.daily("OLD", "NEW") == [("NEW", "2020-06-01", 2.0)]


@needs_local
def test_an_unlisted_rename_whose_filings_disagree_is_refused(world):
    _unlisted_company(world)
    world.filing("NEW", "2022-03-31", "2022-05-02", revenue=21.0, updated=LATER)
    refused = world.run(apply=True)["OLD"]
    assert (refused.rename, refused.status, refused.check) == (UNLISTED, REFUSED, VALUES_DISAGREE)
    assert world.daily("OLD", "NEW") == [("OLD", "2020-06-01", 2.0)]


@needs_local
def test_a_run_can_be_kept_to_named_renames(world):
    world.renames(("2023-05-01", "A", "B"), ("2023-05-01", "X", "Y"), ("2015-01-02", "K", "L"), ("2019-01-02", "L", "M"))
    for ticker in ("A", "X", "K"):
        world.cap(ticker, "2010-01-04")
    assert set(world.run(only={("X", "Y")})) == {"X"}
    with pytest.raises(NamedRenameError, match="No rename is known for Y:X"):
        world.run(only={("Y", "X")})
    with pytest.raises(NamedRenameError, match="K:L is linked to L:M, which still has rows to move. Name both"):
        world.cap("L", "2017-01-03")
        world.run(only={("K", "L")})
    assert set(world.run(only={("K", "L"), ("L", "M")})) == {"K", "L"}


@needs_local
def test_a_refused_rename_holds_back_no_named_one(world):
    world.renames(("2015-01-02", "K", "L"), ("2019-01-02", "L", "M"))
    world.listed("M", "X")
    world.filing("K", "2014-03-31", "2014-05-01", 100.0)
    world.filing("L", "2014-03-31", "2014-05-01", 900.0)  # K:L is refused: the filings disagree
    world.filing("M", "2014-03-31", "2014-05-01", 900.0)
    world.cap("L", "2017-01-03")
    results = world.run(only={("L", "M")})
    assert {old: result.status for old, result in results.items()} == {"L": APPLIED}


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
        _check_a_rename_moves_once(_World(_Client(client)))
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

        def first_daily(self):
            return {"LAT2": LATE.date}

        def run(self):
            calls.append(("run", self.apply))
            if state.run_error:
                raise state.run_error
            return [FundamentalsResult(LATE, APPLIED)]

    def download(table, *, incremental, tickers):
        assert incremental is False, "the whole served window"
        calls.append(("download", table, tuple(tickers or ())))
        return tmp_path / f"{table}.csv", int(table in state.served), None

    def load_csv(path, table):
        calls.append(("load", path, table))
        return state.load_ok

    monkeypatch.setattr(fr, "FundamentalsRenamer", Renamer)
    monkeypatch.setattr(load, "load_single_csv", load_csv)
    loader = SimpleNamespace(client=MagicMock(), data_dir=tmp_path, download_data=download)
    state.run = lambda **kwargs: load.apply_fundamentals_renames(loader, today=TODAY, **kwargs)
    state.fetch = lambda: load.fetch_for_fundamentals_renames(loader, today=TODAY)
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


def test_a_hand_run_downloads_the_records_then_the_renamed_companies(step):
    step.served = {"ACTIONS", "TICKERS", "SF1"}
    step.fetch()
    assert [c[1:] for c in step.calls if c[0] == "download"] == [
        ("ACTIONS", ()), ("TICKERS", ()), *((t.name.upper(), ("LAT2",)) for t in COVERED_TABLES)]
    assert [c[2] for c in step.calls if c[0] == "load"] == ["actions", "tickers", "sf1"]


@pytest.mark.parametrize("missing", ["ACTIONS", "TICKERS"])
def test_a_hand_run_stops_without_the_records(step, missing):
    step.served = {"ACTIONS", "TICKERS"} - {missing}
    with pytest.raises(RuntimeError, match=f"no {missing} rows"):
        step.fetch()
