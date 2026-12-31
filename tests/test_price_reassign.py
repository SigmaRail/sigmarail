"""Rows stored under another company's ticker, moved from a reviewed list (ADR 0145), on made-up rows.

The command runs on a private ClickHouse server; only the daily update's lock path and the client's
address are set by the tests.
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

import pytest

from sigmarail import ch_deletes, price_reassign as pr, ticker_gate
from sigmarail.price_adjustment import price_writer
from sigmarail.price_renames import PriceRenamer, Rename, ReadOnlyClient, hold_daily_update_lock
from sigmarail.sql_script import split_sql_statements
from tests.support.clickhouse_server import own_database, private_server
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import install_gate, raw_table_ddl

pytestmark = needs_local

LIST_DATE = date(2026, 12, 1)
STAMP = 1_500_000_000
HEADER = "table,ticker,first_date,last_date,owner,evidence,confidence\n"
SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"


class _Stopped(RuntimeError):
    pass


class _Client:
    """The test database's client. It counts writes, and can stop right after one."""

    def __init__(self, client):
        self.client = client
        self.writes, self.stop_after = 0, None

    def query(self, *args, **kwargs):
        return self.client.query(*args, **kwargs)

    def _wrote(self):
        self.writes += 1
        if self.writes == self.stop_after:
            raise _Stopped

    def command(self, sql, **kwargs):
        self.client.command(sql, **kwargs)
        if sql.lstrip().upper().startswith(("DELETE", "ALTER")):
            self._wrote()

    def insert(self, *args, **kwargs):
        self.client.insert(*args, **kwargs)
        self._wrote()


class _World:
    def __init__(self, client, folder):
        self.client, self.folder = client, folder
        for table in ("sep", "sfp", "tickers", "actions"):
            client.command(raw_table_ddl(table).strip().rstrip(";"))

    def bar(self, ticker, day, close=10.0, *, table="sep", unadj=None, adj=None, volume=100.0, stamp=STAMP):
        self.client.client.insert(
            table,
            [[ticker, date.fromisoformat(day), close, close + 1, close - 1, close, volume,
              close if adj is None else adj, close if unadj is None else unadj, stamp]],
            column_names=["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj",
                          "lastupdated"])

    def listed(self, ticker, first, last="", *, label="stocks", company=None):
        self.client.client.insert(
            "tickers", [[label, company or ticker, ticker, first, last, "Domestic Common Stock"]],
            column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate", "category"])

    def split(self, ticker, day, value):
        self.client.client.insert("actions", [[date.fromisoformat(day), "split", ticker, value]],
                                  column_names=["date", "action", "ticker", "value"])

    def renamed(self, old, new, day):
        self.client.client.insert("actions", [[date.fromisoformat(day), "tickerchangefrom", new, old]],
                                  column_names=["date", "action", "ticker", "contraticker"])

    def state(self, table="sep"):
        """Every stored row, all its values and its stamp."""
        return self.client.query(
            "SELECT toString(ticker), toString(date), open, high, low, close, volume, closeadj, closeunadj, "
            f"toUnixTimestamp(lastupdated) FROM {table} FINAL ORDER BY ticker, date").result_rows

    def closes(self, table="sep"):
        return [(r[0], r[1], r[5]) for r in self.state(table)]

    def backups(self):
        return [tuple(r) for r in self.client.query(
            "SELECT ticker, toString(date), new_ticker, toString(rename_date), toString(reason), closeadj, volume "
            "FROM price_history_backup ORDER BY ticker, date").result_rows]

    def runs(self, *lines):
        path = self.folder / "runs.csv"
        path.write_text(HEADER + "".join(f"{line},seen by hand,high\n" for line in lines), encoding="utf-8")
        return pr.read_runs(path)

    def report(self, *lines, day=LIST_DATE):
        return pr.PriceReassigner(self.client).report(self.runs(*lines), day)

    def approved(self, lines, name="approved.jsonl"):
        path = self.folder / name
        path.write_text("".join(json.dumps(asdict(x)) + "\n" for x in lines), encoding="utf-8")
        return pr.read_approved(path)

    def apply(self, lines):
        return pr.PriceReassigner(self.client, apply=True).carry_out(self.approved(lines))

    def undo(self, lines):
        return pr.PriceReassigner(self.client, apply=True).undo(self.approved(lines))


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as port:
        yield port


@pytest.fixture
def world(server, monkeypatch, tmp_path):
    monkeypatch.setattr(ch_deletes, "DELETE_POLL_SECONDS", 0.02)
    with own_database(server, f"t_{uuid.uuid4().hex}") as client:
        yield _World(_Client(client), tmp_path)


RUN = "sep,XYZ,2001-01-02,2001-01-04,OLD1"


@pytest.fixture
def basic(world):
    """OLD1 was XYZ until 2001. Its first two days are only under XYZ; the third is under both."""
    world.listed("OLD1", "2001-01-02", "2001-01-05")
    world.listed("XYZ", "2015-01-02")
    world.bar("XYZ", "2001-01-02", 10.0)
    world.bar("XYZ", "2001-01-03", 11.0)
    world.bar("XYZ", "2001-01-04", 12.0, volume=900.0, adj=6.0)
    world.bar("OLD1", "2001-01-04", 12.000001)
    world.bar("OLD1", "2001-01-05", 13.0)
    world.bar("XYZ", "2015-01-02", 50.0)
    return world


def _counts(line):
    return line.result, line.reassigned, line.second_copy, line.unidentified


MOVED = [("OLD1", "2001-01-02", 10.0), ("OLD1", "2001-01-03", 11.0), ("OLD1", "2001-01-04", 12.000001),
         ("OLD1", "2001-01-05", 13.0), ("XYZ", "2015-01-02", 50.0)]


# --- rule 2: the stored rows decide ---------------------------------------------------------------


def test_a_missing_day_moves_unchanged_and_a_second_copy_is_removed(basic):
    before = basic.state()
    (line,) = basic.report(RUN)
    assert _counts(line) == (pr.MOVE, 2, 1, 0)
    assert (line.rows, line.volume_differs, line.closeadj_differs, line.company_lines) == (3, 1, 1, 1)
    assert basic.state() == before and basic.client.writes == 0, "a report writes nothing"

    (done,) = basic.apply([line])
    assert (done.left, done.written, done.removed, done.sent_again, done.kept) == ("", 2, 3, [], [])
    assert basic.closes() == MOVED
    old = {r[1]: r[1:] for r in before if r[0] == "XYZ"}
    new = {r[1]: r[1:] for r in basic.state() if r[0] == "OLD1"}
    assert new["2001-01-02"] == old["2001-01-02"] and new["2001-01-03"] == old["2001-01-03"], "every value and stamp"
    assert basic.backups() == [
        ("XYZ", "2001-01-02", "OLD1", "2026-12-01", "reassigned", 10.0, 100.0),
        ("XYZ", "2001-01-03", "OLD1", "2026-12-01", "reassigned", 11.0, 100.0),
        ("XYZ", "2001-01-04", "OLD1", "2026-12-01", "second_copy", 6.0, 900.0),
    ]


def test_different_prices_leave_the_whole_company(basic):
    basic.bar("OLD1", "2001-01-03", 11.001)
    before = basic.state()
    (line,) = basic.report(RUN)
    assert line.result == pr.LEFT
    assert "OLD1 already has different prices on 1 day (2001-01-03)" in line.why
    assert _counts(line)[0] == pr.LEFT
    with pytest.raises(ValueError, match="lists no run to change"):
        basic.approved([line])
    assert basic.state() == before


def test_a_run_with_no_rows_is_reported_empty(basic):
    lines = basic.report("sep,XYZ,1999-01-04,1999-01-08,OLD1")
    assert [(x.result, x.rows, x.why) for x in lines] == [(pr.EMPTY, 0, "No rows are stored on these days.")]


def test_unnamed_rows_take_a_placeholder_and_later_move_on(world):
    world.listed("XYZ", "2015-01-02")
    world.bar("XYZ", "2001-01-02", 10.0, unadj=7.0)
    before = world.state()
    lines = world.report("sep,XYZ,2001-01-02,2001-01-02,")
    name = "UNKNOWN:SEP:XYZ:2001-01-02"
    assert (lines[0].owner, _counts(lines[0])) == (name, (pr.MOVE, 0, 0, 1)), "its prices are not checked"
    world.apply(lines)
    assert world.closes() == [(name, "2001-01-02", 10.0)]
    assert [b[4] for b in world.backups()] == ["unidentified"]

    world.listed("OLD1", "2001-01-02", "2001-01-05")
    on = f"sep,{name},2001-01-02,2001-01-02,OLD1"
    (refused,) = world.report(on, day=date(2026, 12, 2))
    assert refused.result == pr.LEFT and "1.42857 times" in refused.why, "10 / 7, with no split"
    world.split("OLD1", "2001-01-03", 0.7)
    world.bar("OLD1", "2001-01-04", 10.0)
    later = world.report(on, day=date(2026, 12, 2))
    world.apply(later)
    assert [r[0] for r in world.closes()] == ["OLD1", "OLD1"]

    # The first list again: its row has moved on, so it isn't written a second time.
    (again,) = world.apply(lines)
    assert (again.left, again.written, again.removed) == ("", 0, 0)
    (blocked,) = world.undo(lines)
    assert "Undo that one first." in blocked.left
    world.undo(later)
    world.undo(lines)
    assert [r for r in world.state() if r[0] == "XYZ"] == before


def test_a_placeholder_is_absent_from_daily_prices(world):
    world.listed("XYZ", "2015-01-02")
    world.bar("XYZ", "2001-01-02", 10.0)
    world.bar("XYZ", "2015-01-02", 50.0)
    world.apply(world.report("sep,XYZ,2001-01-02,2001-01-02,"))
    db = world.client.client
    install_gate(db)
    for name in ("000-schema-lineage_work.sql", "007-schema-daily_prices.sql"):
        for statement in split_sql_statements((SCHEMA / name).read_text()):
            db.command(statement)
    ticker_gate.write_gate(db)
    for ticker in ("XYZ", "UNKNOWN:SEP:XYZ:2001-01-02"):
        db.command(
            "INSERT INTO lineage_work (build_id, target, round, chunk_no, ticker, period_start, period_end, cause, "
            f"chunk_start, chunk_end) VALUES ('t', 'daily_prices', 1, 1, '{ticker}', '2000-01-01', '2020-01-01', "
            "'test', '2000-01-01', '2020-01-01')")
    rows = db.query(
        "SELECT toString(ticker), toString(date), close FROM xform_daily_prices(chunk_start_date='2000-01-01', "
        "chunk_end_date='2020-01-01', work_build='t', work_target='daily_prices', work_round=1, work_chunk=1, "
        "work_parts=1, work_part=0)").result_rows
    assert [tuple(r) for r in rows] == [("XYZ", "2015-01-02", 50.0)]


# --- rule 3: a price is never rescaled ------------------------------------------------------------


def test_a_new_holders_later_split_is_not_applied(basic):
    basic.split("XYZ", "2015-06-01", 0.5)
    assert _counts(basic.report(RUN)[0]) == (pr.MOVE, 2, 1, 0)


def test_a_split_under_either_ticker_explains_the_ratio(world):
    world.listed("OLD1", "2001-01-02", "2001-01-05")
    world.listed("XYZ", "2015-01-02")
    world.bar("XYZ", "2001-01-02", 5.0, unadj=20.0)  # both splits still to come: 1 / (2 * 2)
    world.bar("XYZ", "2001-01-03", 5.0, unadj=10.0)  # the split of this day is already in: 1 / 2
    world.bar("OLD1", "2001-01-05", 5.0)
    world.split("XYZ", "2001-01-03", 2.0)
    (line,) = world.report("sep,XYZ,2001-01-02,2001-01-03,OLD1")
    assert line.result == pr.LEFT and "is 0.25 times the unadjusted close on 2001-01-02" in line.why
    world.split("OLD1", "2001-01-04", 2.0)
    assert _counts(world.report("sep,XYZ,2001-01-02,2001-01-03,OLD1")[0]) == (pr.MOVE, 2, 0, 0)


@pytest.mark.parametrize("unadj, result", [(10.0 / 1.0009, pr.MOVE), (10.0 / 1.0023, pr.LEFT)])
def test_an_unexplained_price_ratio_leaves_the_company(basic, unadj, result):
    basic.bar("XYZ", "2001-01-02", 10.0, unadj=unadj, stamp=STAMP + 1)
    (line,) = basic.report(RUN)
    assert line.result == result
    assert ("Find the missing or wrong split first." in line.why) == (result == pr.LEFT)


def test_a_new_holders_dividend_leaves_the_company(basic):
    basic.bar("XYZ", "2001-01-03", 11.0, adj=10.0, stamp=STAMP + 1)
    (line,) = basic.report(RUN)
    assert line.result == pr.LEFT
    assert "The dividend adjustment is 0.909091 on 2001-01-03, and it is 1 on OLD1's next row (2001-01-04)" in line.why


def test_the_last_row_needs_no_adjustment_when_the_owner_has_no_later_row(world):
    world.listed("OLD1", "2001-01-02", "2001-01-03")
    world.listed("XYZ", "2015-01-02")
    world.bar("XYZ", "2001-01-02", 10.0, adj=9.0)
    (line,) = world.report("sep,XYZ,2001-01-02,2001-01-02,OLD1")
    assert line.result == pr.LEFT and "OLD1 has no later row, so it should be 1" in line.why
    world.bar("XYZ", "2001-01-02", 10.0, stamp=STAMP + 1)
    assert world.report("sep,XYZ,2001-01-02,2001-01-02,OLD1")[0].result == pr.MOVE


def test_an_unknown_value_leaves_the_company(basic):
    basic.bar("XYZ", "2001-01-02", 10.0, unadj=0.0, stamp=STAMP + 1)
    assert "A closing price is missing on 1 day (2001-01-02)" in basic.report(RUN)[0].why
    basic.bar("XYZ", "2001-01-02", 10.0, stamp=STAMP + 2)
    basic.split("OLD1", "2001-01-03", None)
    assert "The split on 2001-01-03 has no ratio" in basic.report(RUN)[0].why


# --- rule 4: a company moves whole ----------------------------------------------------------------


def _short(world):
    """The list names one of the three days, so the report adds the other two."""
    return world.report("sep,XYZ,2001-01-03,2001-01-03,OLD1")


def test_the_owners_other_rows_are_added_and_hold_back_the_listed_ones(basic):
    before = basic.state()
    lines = _short(basic)
    assert [(x.first_date, x.last_date, x.added, x.rows, x.company_lines) for x in lines] == [
        ("2001-01-03", "2001-01-03", False, 1, 3), ("2001-01-02", "2001-01-02", True, 1, 3),
        ("2001-01-04", "2001-01-04", True, 1, 3)]
    (left,) = basic.apply([x for x in lines if not x.added])
    assert left.left.startswith("2 of its 3 lines were taken out")
    assert basic.state() == before and basic.backups() == []
    basic.apply(lines)
    assert basic.closes() == MOVED
    assert [b[4] for b in basic.backups()] == ["reassigned", "reassigned", "second_copy"]


def test_days_inside_both_companies_listed_dates_stay(world):
    world.listed("OLD1", "2001-01-02", "2001-01-31")
    world.listed("XYZ", "2001-01-04", label="funds")  # today's holder is a fund, the rows are a stock's
    for day in ("2001-01-02", "2001-01-03", "2001-01-04", "2001-01-05"):
        world.bar("XYZ", day)
    lines = world.report("sep,XYZ,2001-01-02,2001-01-02,OLD1")
    assert [(x.first_date, x.last_date, x.added) for x in lines] == [
        ("2001-01-02", "2001-01-02", False), ("2001-01-03", "2001-01-03", True)]
    world.apply(lines)
    assert [r[:2] for r in world.closes()] == [
        ("OLD1", "2001-01-02"), ("OLD1", "2001-01-03"), ("XYZ", "2001-01-04"), ("XYZ", "2001-01-05")]


@pytest.mark.parametrize("owner", ["", "OLD1"])
@pytest.mark.parametrize("label", ["stocks", "funds"])
@pytest.mark.parametrize("first, last, days", [
    ("2015-01-05", "", "1 day (2015-01-05)"),
    ("2015-01-02", "", "2 days (2015-01-02 to 2015-01-05)"),
    ("2000-01-03", "2001-01-02", "1 day (2001-01-02)"),
])
def test_a_listed_day_of_todays_company_leaves_the_whole_company(world, owner, label, first, last, days):
    """Both listed dates are inclusive, and the holder may be a fund where the rows are a stock's."""
    world.listed("OLD1", "2001-01-02", "2015-01-05")
    world.listed("XYZ", first, last, label=label)
    for day in ("2001-01-02", "2015-01-02", "2015-01-05"):
        world.bar("XYZ", day)
    (line,) = world.report(f"sep,XYZ,2001-01-02,2015-01-05,{owner}")
    assert _counts(line) == (pr.LEFT, 0, 0, 0)
    assert line.why == (
        f"The ticker list gives XYZ to the company that holds it now on {days}. "
        "Correct the run's dates in the list.")


def test_a_listed_day_with_an_undated_holder_leaves_the_company(world):
    world.listed("XYZ", "")
    world.bar("XYZ", "2001-01-02")
    (line,) = world.report("sep,XYZ,2001-01-02,2001-01-02,")
    assert line.result == pr.LEFT and "no first price date for today's XYZ" in line.why


@pytest.mark.parametrize("day, holders_last", [("2026-10-07", "2026-10-05"), ("2026-08-17", "2026-08-14")])
def test_a_day_after_the_holders_last_listed_day_takes_a_placeholder(world, day, holders_last):
    world.listed("XYZ", "2005-07-08", holders_last)
    world.bar("XYZ", holders_last)
    world.bar("XYZ", day)
    lines = world.report(f"sep,XYZ,{day},{day},")
    assert [_counts(x) for x in lines] == [(pr.MOVE, 0, 0, 1)]
    world.apply(lines)
    assert [r[:2] for r in world.closes()] == [(f"UNKNOWN:SEP:XYZ:{day}", day), ("XYZ", holders_last)]


def test_an_owner_the_ticker_list_does_not_date_is_left(world):
    world.bar("XYZ", "2001-01-02")
    (line,) = world.report("sep,XYZ,2001-01-02,2001-01-02,OLD1")
    assert line.result == pr.LEFT and "no first price date for OLD1" in line.why


def test_a_fund_rows_owner_may_be_listed_as_a_stock(world):
    world.listed("OLD1", "2001-01-02", "2001-01-31", label="stocks")
    world.listed("XYZ", "2015-01-02")
    world.bar("XYZ", "2001-01-02", table="sfp")
    world.apply(world.report("sfp,XYZ,2001-01-02,2001-01-02,OLD1"))
    assert world.closes("sfp") == [("OLD1", "2001-01-02", 10.0)] and world.closes("sep") == []


def test_days_two_listed_companies_could_own_leave_the_company_and_a_left_line_still_claims_its_days(world):
    world.listed("OLD1", "2001-01-02", "2001-01-03")
    world.listed("OLD2", "2001-01-03", "2001-01-04")
    world.listed("XYZ", "2015-01-02")
    for day in ("2001-01-02", "2001-01-03", "2001-01-04"):
        world.bar("XYZ", day)
    first, last = "sep,XYZ,2001-01-02,2001-01-02,OLD1", "sep,XYZ,2001-01-04,2001-01-04,OLD2"
    lines = world.report(first, last)
    assert [x.result for x in lines] == [pr.LEFT, pr.LEFT]
    assert "could belong to OLD1 or to OLD2" in lines[0].why
    world.bar("OLD2", "2001-01-03", 99.0)  # OLD2 is now left for its prices, and still claims 3 January
    lines = world.report(first, "sep,XYZ,2001-01-03,2001-01-04,OLD2")
    assert [x.result for x in lines] == [pr.MOVE, pr.LEFT]
    world.apply(lines)
    assert [r[:2] for r in world.closes()] == [
        ("OLD1", "2001-01-02"), ("OLD2", "2001-01-03"), ("XYZ", "2001-01-03"), ("XYZ", "2001-01-04")]


# --- rule 6: applying the approved file -----------------------------------------------------------


def _chain(world):
    """OLD1's row is under AAA and BBB, and not under OLD1."""
    world.listed("OLD1", "2001-01-02", "2001-01-31")
    for ticker in ("AAA", "BBB"):
        world.listed(ticker, "2015-01-02")
        world.bar(ticker, "2001-01-02")
    return world.report("sep,AAA,2001-01-02,2001-01-02,OLD1", "sep,BBB,2001-01-02,2001-01-02,OLD1")


def test_a_run_that_depends_on_an_earlier_one_waits_for_its_rows(world):
    lines = _chain(world)
    before = world.state()
    assert [_counts(x) for x in lines] == [(pr.MOVE, 1, 0, 0), (pr.MOVE, 0, 1, 0)]
    (left,) = world.apply(lines[1:])
    assert "are not the ones the approval was given on" in left.left
    assert world.state() == before, "it is left, and not moved instead"
    assert [(o.written, o.removed, o.left) for o in world.apply(lines)] == [(1, 1, ""), (0, 1, "")]
    assert world.closes() == [("OLD1", "2001-01-02", 10.0)]

    (blocked,) = world.undo(lines[:1])
    assert "Undo that one first." in blocked.left, "BBB's copy was removed because OLD1 holds this row"
    assert world.closes() == [("OLD1", "2001-01-02", 10.0)]
    world.undo(lines)
    assert world.state() == before


@pytest.mark.parametrize("ticker, day, said", [
    ("XYZ", "2001-01-02", "are not the approved ones any more"),
    ("OLD1", "2001-01-04", "are not the ones the approval was given on"),
])
def test_a_changed_row_leaves_the_company(basic, ticker, day, said):
    lines = basic.report(RUN)
    basic.bar(ticker, day, 10.0 if ticker == "XYZ" else 12.0, volume=101.0, stamp=STAMP + 5)
    before = basic.state()
    (left,) = basic.apply(lines)
    assert said in left.left
    assert basic.state() == before and basic.backups() == []


def test_a_check_of_the_approved_file_writes_nothing(basic):
    lines, before = basic.report(RUN), basic.state()
    (would,) = pr.PriceReassigner(basic.client).carry_out(basic.approved(lines))
    assert (would.written, would.removed) == (2, 3)
    assert basic.state() == before and basic.client.writes == 0


def test_a_list_date_with_a_rename_of_the_same_pair_is_refused(basic):
    lines = basic.report(RUN)
    basic.renamed("XYZ", "OLD1", LIST_DATE.isoformat())
    with pytest.raises(pr.ListDateTaken, match="XYZ was itself renamed to OLD1 on 2026-12-01"):
        basic.report(RUN)
    with pytest.raises(pr.ListDateTaken):
        basic.apply(lines)
    assert basic.report(RUN, day=date(2026, 12, 2))[0].result == pr.MOVE


def test_the_renamer_does_not_take_these_backups_for_its_own(basic):
    before = basic.state()
    lines = basic.report(RUN)
    basic.apply(lines)
    after = basic.state()
    renamer = PriceRenamer(basic.client)
    key = renamer._backup_key("sep", Rename(date(2001, 1, 5), "XYZ", "OLD1"))
    assert key[1]["d"] == date(2001, 1, 5)
    found = basic.client.query(
        f"SELECT count() FROM price_history_backup WHERE {key[0]}", parameters=key[1]).result_rows
    assert found == [(0,)]
    # Older backups of the same rows and pair, by a rename and by another list, are not read by this one.
    for day, reason in (("2026-12-01", "moved"), ("2026-11-01", "reassigned")):
        basic.client.client.command(
            f"INSERT INTO price_history_backup SELECT * REPLACE (toDate('{day}') AS rename_date, '{reason}' AS reason, "
            "777 AS close, backed_up_at - 1000 AS backed_up_at) FROM (SELECT * FROM price_history_backup WHERE close != 777)")
    assert len(basic.backups()) == 9
    assert basic.state() == after
    basic.undo(lines)
    assert basic.state() == before


# --- stops, and rule 9: undo ----------------------------------------------------------------------


def test_a_stop_after_each_write_then_a_rerun_then_an_undo(server, monkeypatch, tmp_path):
    """Backup, insert and delete: stop after each, in the apply and in the undo."""
    monkeypatch.setattr(ch_deletes, "DELETE_POLL_SECONDS", 0.02)

    def fresh(client, folder):
        world = _World(_Client(client), folder)
        world.listed("OLD1", "2001-01-02", "2001-01-05")
        world.listed("XYZ", "2015-01-02")
        for day, close in (("2001-01-02", 10.0), ("2001-01-03", 11.0), ("2001-01-04", 12.0)):
            world.bar("XYZ", day, close)
        world.bar("OLD1", "2001-01-04", 12.0, volume=5.0)
        world.bar("OLD1", "2001-01-05", 13.0)
        return world

    final = [("OLD1", "2001-01-02", 10.0), ("OLD1", "2001-01-03", 11.0), ("OLD1", "2001-01-04", 12.0),
             ("OLD1", "2001-01-05", 13.0)]
    for phase in ("rerun", "undo at once", "undo stopped"):
        for stop in (1, 2, 3):
            if phase == "undo stopped" and stop == 3:
                continue  # an undo has two writes: the old rows, then the delete
            with own_database(server, f"t_{uuid.uuid4().hex}") as client:
                world = fresh(client, tmp_path)
                before, lines = world.state(), world.report(RUN)
                if phase == "undo stopped":
                    world.apply(lines)
                    assert world.client.writes == 3
                world.client.writes, world.client.stop_after = 0, stop
                with pytest.raises(_Stopped):
                    (world.undo if phase == "undo stopped" else world.apply)(lines)
                world.client.stop_after = None
                if phase == "rerun":
                    world.apply(lines)
                    assert world.closes() == final, stop
                    assert [b[4] for b in world.backups()] == ["reassigned", "reassigned", "second_copy"], stop
                world.undo(lines)
                assert world.state() == before, (phase, stop)


def test_a_stop_part_way_through_the_backup_is_finished(basic, monkeypatch):
    """Rows of three months go in one insert each here, so a stop leaves some of them backed up."""
    basic.bar("XYZ", "2001-02-01", 13.0)
    basic.listed("OLD1", "2001-01-02", "2001-02-28")
    before = basic.state()
    lines = basic.report("sep,XYZ,2001-01-02,2001-02-01,OLD1")
    monkeypatch.setattr(pr, "month_chunks", lambda rows, day_of: [[row] for row in rows])
    basic.client.stop_after = 2
    with pytest.raises(_Stopped):
        basic.apply(lines)
    basic.client.stop_after = None
    assert len(basic.backups()) == 2
    basic.apply(lines)
    assert [r[:2] for r in basic.backups()] == [
        ("XYZ", "2001-01-02"), ("XYZ", "2001-01-03"), ("XYZ", "2001-01-04"), ("XYZ", "2001-02-01")]
    assert [r[1] for r in basic.closes() if r[0] == "XYZ"] == ["2015-01-02"]
    basic.undo(lines)
    assert basic.state() == before


def test_a_stopped_list_does_not_write_a_row_a_later_list_has_moved_on(world):
    world.listed("XYZ", "2015-01-02")
    world.listed("OLD1", "2001-01-02", "2001-01-31")
    world.bar("XYZ", "2001-01-02")
    first = world.report("sep,XYZ,2001-01-02,2001-01-02,")
    world.client.stop_after = 2  # backed up and written, and the old row not yet removed
    with pytest.raises(_Stopped):
        world.apply(first)
    world.client.stop_after = None
    world.apply(world.report("sep,UNKNOWN:SEP:XYZ:2001-01-02,2001-01-02,2001-01-02,OLD1", day=date(2026, 12, 2)))
    assert [r[0] for r in world.closes()] == ["OLD1", "XYZ"]
    (done,) = world.apply(first)
    assert (done.written, done.removed) == (0, 1)
    assert world.closes() == [("OLD1", "2001-01-02", 10.0)]


def test_a_rerun_leaves_its_own_copies_out_of_the_owners_rows(basic):
    lines = basic.report(RUN)
    basic.client.stop_after = 2
    with pytest.raises(_Stopped):
        basic.apply(lines)
    basic.client.stop_after = None
    basic.client.client.command(
        "DELETE FROM price_history_backup WHERE date = '2001-01-04' SETTINGS lightweight_deletes_sync = 2")
    (done,) = basic.apply(lines)
    assert (done.left, done.written, done.removed) == ("", 0, 3)
    assert basic.closes() == MOVED and [b[4] for b in basic.backups()] == ["reassigned", "reassigned", "second_copy"]


def test_an_apply_after_an_undo_moves_the_unchanged_rows_again(basic):
    lines, before = basic.report(RUN), basic.state()
    basic.apply(lines)
    basic.undo(lines)
    (done,) = basic.apply(lines)
    assert (done.left, done.written, done.removed) == ("", 2, 3)
    assert basic.closes() == MOVED and len(basic.backups()) == 3
    basic.undo(lines)
    assert basic.state() == before


@pytest.mark.parametrize("ticker, day, close, said", [
    ("XYZ", "2001-01-02", 10.0, "The rows under XYZ on 1 day (2001-01-02) are not the approved ones any more."),
    ("XYZ", "2001-01-04", 12.0, "The rows under XYZ on 1 day (2001-01-04) are not the approved ones any more."),
    ("OLD1", "2001-01-04", 12.0, "are not the ones the approval was given on"),
    ("OLD1", "2001-01-02", 10.0, "are not the ones the approval was given on"),
])
def test_an_apply_after_an_undo_checks_the_stored_rows_again(basic, ticker, day, close, said):
    lines = basic.report(RUN)
    basic.apply(lines)
    basic.undo(lines)
    basic.bar(ticker, day, close, volume=101.0, stamp=STAMP + 5)
    before = basic.state()
    (left,) = basic.apply(lines)
    assert basic.state() == before, "the company moves whole or not at all"
    assert (left.written, left.removed) == (0, 0)
    assert said in left.left
    assert left.left.endswith("Undo this file first, in case part of it is still applied.")


def test_second_copies_are_checked_again_after_an_undo(basic):
    basic.bar("OLD1", "2001-01-03", 11.0)
    basic.client.client.command(
        "DELETE FROM sep WHERE ticker = 'XYZ' AND date = '2001-01-02' SETTINGS lightweight_deletes_sync = 2")
    lines = basic.report("sep,XYZ,2001-01-03,2001-01-04,OLD1")
    assert [_counts(x) for x in lines] == [(pr.MOVE, 0, 2, 0)]
    basic.apply(lines)
    basic.undo(lines)
    basic.bar("OLD1", "2001-01-03", 11.5, stamp=STAMP + 5)
    before = basic.state()
    (left,) = basic.apply(lines)
    assert basic.state() == before
    assert "are not the ones the approval was given on" in left.left


def test_a_row_changed_after_a_stop_leaves_the_company_until_it_is_undone(basic):
    before, lines = basic.state(), basic.report(RUN)
    basic.client.stop_after = 1  # backed up, and nothing moved yet
    with pytest.raises(_Stopped):
        basic.apply(lines)
    basic.client.stop_after = None
    basic.bar("XYZ", "2001-01-02", 10.0, stamp=STAMP + 5)
    changed = basic.state()
    (left,) = basic.apply(lines)
    assert basic.state() == changed != before
    assert "on 1 day (2001-01-02) are not the approved ones any more" in left.left


def test_a_new_report_with_an_undone_lists_date_is_left(basic):
    """The backup of an undone list says the row moved; it is a second copy now."""
    lines = basic.report(RUN)
    basic.apply(lines)
    basic.undo(lines)
    basic.bar("OLD1", "2001-01-02", 10.0, volume=101.0)
    before = basic.state()
    again = basic.report(RUN)
    assert _counts(again[0]) == (pr.MOVE, 1, 2, 0)
    (left,) = basic.apply(again)
    assert basic.state() == before
    assert "already has a backup with another result for 1 day (2001-01-02)." in left.left
    (done,) = basic.apply(basic.report(RUN, day=date(2026, 12, 2)))
    assert (done.left, done.written, done.removed) == ("", 1, 3)


def test_undo_leaves_the_owners_other_rows_and_a_row_changed_since(basic):
    lines = basic.report(RUN)
    basic.apply(lines)
    basic.bar("OLD1", "2001-01-08", 14.0)  # the owner's own, after the move
    basic.bar("OLD1", "2001-01-03", 11.5, stamp=STAMP + 9)  # restated since
    (undone,) = basic.undo(lines)
    assert (undone.written, undone.removed, undone.kept) == (2, 1, [date(2001, 1, 3)])
    assert basic.closes() == [
        ("OLD1", "2001-01-03", 11.5), ("OLD1", "2001-01-04", 12.000001), ("OLD1", "2001-01-05", 13.0),
        ("OLD1", "2001-01-08", 14.0), ("XYZ", "2001-01-02", 10.0), ("XYZ", "2001-01-04", 12.0),
        ("XYZ", "2015-01-02", 50.0)]


def test_a_row_sent_again_is_reported_and_left(basic):
    lines = basic.report(RUN)
    basic.apply(lines)
    basic.bar("XYZ", "2001-01-03", 11.0, stamp=STAMP + 9)
    before = basic.state()
    done = basic.apply(lines)
    assert (done[0].written, done[0].removed, done[0].sent_again) == (0, 0, [date(2001, 1, 3)])
    assert basic.state() == before
    assert "Rows were stored again under XYZ on 1 day (2001-01-03)." in pr.outcome_text(done, mode="apply")


# --- files and the command ------------------------------------------------------------------------


@pytest.mark.parametrize("text, said", [
    ("table,ticker\nsep,XYZ\n", "has no column named first_date"),
    (HEADER, "lists no run"),
    (HEADER + "tickers,XYZ,2001-01-02,2001-01-03,OLD1,e,h\n", "line 2, names the table tickers"),
    (HEADER + "sep,XYZ,2001-01-02,3 Jan,OLD1,e,h\n", "line 2, has a date that is not written as YYYY-MM-DD"),
    (HEADER + "sep,XYZ,2001-01-04,2001-01-03,OLD1,e,h\n", "line 2, ends before it starts"),
    (HEADER + "sep,XYZ,2001-01-02,2001-01-03,xyz,e,h\n", "names the ticker itself"),
    (HEADER + "sep,XYZ,2001-01-02,2001-01-03,OLD1,e,h\nsep,XYZ,2001-01-03,2001-01-04,OLD2,e,h\n",
     "lists XYZ twice on 2001-01-03"),
])
def test_a_list_that_cannot_be_used_is_refused(tmp_path, text, said):
    path = tmp_path / "runs.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=said):
        pr.read_runs(path)


def test_an_unreadable_approved_file_is_refused(basic):
    (line,) = basic.report(RUN)
    good = json.dumps(asdict(line)) + "\n"
    other = json.dumps(asdict(replace(line, ticker="ABC", list_date="2026-12-02"))) + "\n"
    path = basic.folder / "file.jsonl"
    with pytest.raises(ValueError, match="cannot be read"):
        pr.read_approved(path)
    for text, said in (("", "lists no run to change"), (good + good[:40], "line 2, is not a line"),
                       (good.replace('"rows"', '"other"'), "line 1, is not a line"),
                       (good * 2, "from 2001-01-02 twice"),
                       (good + other, "different dates")):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match=said):
            pr.read_approved(path)


def test_the_command_reports_applies_and_undoes(basic, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr("sigmarail.database.get_client", lambda *a, **k: basic.client)
    monkeypatch.setenv("SIGMARAIL_UPDATE_LOCK_FILE", str(tmp_path / "update.lock"))
    basic.runs(RUN)
    runs, approved, before = str(tmp_path / "runs.csv"), str(tmp_path / "a.jsonl"), basic.state()
    assert pr.main(["--runs", runs]) == 2 and "needs the list's date" in capsys.readouterr().out
    assert pr.main(["--runs", runs, "--apply"]) == 2 and "need the approved file" in capsys.readouterr().out
    assert pr.main(["--runs", runs, "--list-date", "2026-12-01", "--report", approved]) == 0
    out = capsys.readouterr().out
    assert "Nothing was changed." in out and "2 rows would move to the owner's ticker, unchanged." in out
    assert "XYZ to OLD1 (stock prices, 2001-01-02 to 2001-01-04): 2 rows moved, 1 row removed as second copies." in out
    held = hold_daily_update_lock(tmp_path / "update.lock")
    assert pr.main(["--apply", "--approved", approved]) == 2 and "lock could not be taken" in capsys.readouterr().out
    held.close()
    assert basic.state() == before
    assert pr.main(["--apply", "--approved", approved]) == 0
    assert "Rows written under the owner's ticker: 2. Rows removed from the old ticker: 3." in capsys.readouterr().out
    assert basic.closes() == MOVED
    # XYZ's row of 2001-01-04 has half its price as closeadj, so with it back the step to 2015 has no event.
    assert pr.main(["--undo", "--approved", approved]) == 1
    out = capsys.readouterr().out
    assert "Rows put back under the old ticker: 3. Rows removed from the owner's ticker: 2." in out
    assert "NEW PRICE BREAKS, 1: XYZ 2015-01-02 (close x1, closeadj/close x2)" in out
    # Undone already, the command moves nothing, and the break is still reported.
    assert pr.main(["--undo", "--approved", approved]) == 1
    assert "XYZ 2015-01-02 (close x1, closeadj/close x2)" in capsys.readouterr().out
    assert basic.state() == before


def test_the_command_is_refused_while_a_load_writes_prices(basic, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr("sigmarail.database.get_client", lambda *a, **k: basic.client)
    monkeypatch.setenv("SIGMARAIL_UPDATE_LOCK_FILE", str(tmp_path / "update.lock"))
    approved = tmp_path / "a.jsonl"
    approved.write_text("".join(json.dumps(asdict(x)) + "\n" for x in basic.report(RUN)), encoding="utf-8")
    before, codes = basic.state(), []
    with price_writer(basic.client):
        other = threading.Thread(target=lambda: codes.append(pr.main(["--apply", "--approved", str(approved)])))
        other.start()
        other.join()
    assert codes == [2] and "No row was moved. another process is writing prices" in capsys.readouterr().out
    assert basic.state() == before


def test_a_report_never_replaces_a_file(basic, monkeypatch, capsys, tmp_path):
    """An approved file is the only way to undo its list. The refusal comes before anything is read."""
    def unread(*args, **kwargs):
        raise AssertionError("read")

    monkeypatch.setattr("sigmarail.database.get_client", unread)
    monkeypatch.setattr(pr, "read_runs", unread)
    approved = tmp_path / "a.jsonl"
    approved.write_text("approved\n", encoding="utf-8")
    args = ["--runs", str(tmp_path / "runs.csv"), "--list-date", "2026-12-01", "--report", str(approved)]
    assert pr.main(args) == 2
    assert f"Nothing was written, because {approved} already exists." in capsys.readouterr().out
    assert approved.read_text(encoding="utf-8") == "approved\n"


def test_a_report_cannot_write(basic):
    assert isinstance(pr.PriceReassigner(basic.client).store.client, ReadOnlyClient)
