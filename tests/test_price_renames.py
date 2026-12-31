"""Renames applied to stored SEP/SFP history (ADR 0024, rule 3), on synthetic rows.

The planner tests need no database. The splits listed under both symbols are read from a private
ClickHouse server. The integration test runs the whole apply path
(backup, fill, remove, log, run once) against the managed test ClickHouse.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import List

import pytest

import sigmarail.price_renames as price_renames
from sigmarail import load, ticker_gate
from sigmarail.price_renames import (
    ALREADY_APPLIED,
    APPLIED,
    CLOSEUNADJ_MISMATCH,
    NEEDS_NAMING,
    NO_SCALE_FACTOR,
    NO_TICKERS_ROW,
    NO_SHARED_DAY,
    NOTHING_TO_MOVE,
    OWNER_UNPROVEN,
    REFUSED,
    UNLISTED_UNSETTLED,
    BEFORE_FIRST_PRICE,
    OLD_SYMBOL_LISTING,
    SPLITS_DISAGREE,
    Bar,
    Listing,
    NamedRenameError,
    PriceRenamer,
    ReadOnlyClient,
    Rename,
    RenameTables,
    plan_rename,
    chain_symbols,
    named_pairs,
    one_split_a_date,
    report,
    split_factor,
)
from tests.support.clickhouse_server import own_database, private_server
from tests.support.fundamentals_local import needs_local
from tests.support.ticker_gate import install_gate, raw_table_ddl

STORED = datetime(2020, 6, 1, 23, 59, 59)


def _days(start: str, end: str) -> List[date]:
    d, stop, out = date.fromisoformat(start), date.fromisoformat(end), []
    while d <= stop:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _bars(days, close, *, closeunadj=None, closeadj=None, volume=1000.0, stored=STORED):
    return [
        Bar(d, close, close * 1.01, close * 0.99, close, volume,
            closeadj if closeadj is not None else close * 0.9,
            closeunadj if closeunadj is not None else close, stored)
        for d in days
    ]


# --- MERC -> MERCQ: the rename moves the company's older history ----------------

MERC = Rename(date(2026, 11, 20), "MERC", "MERCQ")
MERCQ_SECURITY = Listing("MERCQ", "199999", date(1997, 12, 31), None)


def test_merc_history_moves_to_mercq_and_fills_only_missing_dates():
    old = _bars(_days("2021-09-01", "2021-10-29"), 10.0)
    old += _bars(_days("2026-11-23", "2026-11-25"), 3.0)  # after the rename: stays
    new = _bars(_days("2021-09-30", "2026-11-25"), 10.0)
    result = plan_rename(MERC, "sep", old, new, MERCQ_SECURITY, [])
    assert result.status == APPLIED
    moved = [b.date for b in result.moved]
    assert moved == _days("2021-09-01", "2021-09-29")
    assert [b.date for b in result.superseded] == _days("2021-09-30", "2021-10-29")
    # Same price basis: nothing is rescaled.
    assert result.px_factor == pytest.approx(1.0) and result.tr_factor == pytest.approx(1.0)
    assert result.factor_source == "overlap" and result.factor_date == date(2021, 10, 29)
    # Rows dated after the rename date are never candidates.
    removed = {b.date for b, _ in result.removed}
    assert max(removed) < MERC.date
    # Moved rows keep their stored lastupdated, so a later vendor row wins.
    assert all(b.lastupdated == STORED for b in result.moved)


def test_rows_before_the_new_securitys_first_price_date_stay():
    security = Listing("MERCQ", "199999", date(2021, 9, 15), None)
    old = _bars(_days("2021-09-01", "2021-10-01"), 10.0)
    new = _bars(_days("2021-09-30", "2021-10-01"), 10.0)
    result = plan_rename(MERC, "sep", old, new, security, [])
    assert [b.date for b in result.moved] == _days("2021-09-15", "2021-09-29")
    assert result.rows_kept == len(_days("2021-09-01", "2021-09-14"))


# --- PMGMU -> PMGMU1: two securities, refused ------------------------------------

PMGMU = Rename(date(2023, 7, 24), "PMGMU", "PMGMU1")


def test_pmgmu_is_refused_because_its_own_tickers_row_covers_its_rows():
    old = _bars(_days("2021-03-01", "2023-07-21"), 10.0, closeunadj=10.09)
    new = _bars(_days("2021-03-01", "2023-07-21"), 10.0, closeunadj=9.98)
    security = Listing("PMGMU1", "634753", date(2021, 3, 1), None)
    own = [Listing("PMGMU", "633986", date(2021, 3, 1), date(2023, 7, 21))]
    result = plan_rename(PMGMU, "sep", old, new, security, own)
    assert result.status == REFUSED and result.check == OLD_SYMBOL_LISTING
    assert result.detail.startswith(f"of {len(old)} row(s), {len(old)} are covered by PMGMU's own TICKERS row")
    assert not result.moved and not result.removed


def test_one_closeunadj_disagreement_refuses_the_whole_rename():
    old = _bars(_days("2021-03-01", "2021-04-30"), 10.0, closeunadj=10.09)
    new = _bars(_days("2021-04-01", "2021-04-30"), 10.0, closeunadj=10.09)
    new[-1] = Bar(new[-1].date, 10, 10, 10, 10, 1000, 9, 9.98, STORED)
    security = Listing("PMGMU1", "634753", date(2021, 3, 1), None)
    result = plan_rename(PMGMU, "sep", old, new, security, [])
    assert result.status == REFUSED and result.check == CLOSEUNADJ_MISMATCH
    assert "10.09" in result.detail and "9.98" in result.detail


def test_closeunadj_tolerance_is_a_cent_or_a_tenth_of_a_percent():
    security = Listing("NEW", "1", date(2020, 1, 1), None)
    rename = Rename(date(2021, 1, 29), "OLD", "NEW")
    days = _days("2021-01-25", "2021-01-29")
    for old_px, new_px, ok in ((4.40, 4.41, True), (4.40, 4.415, False), (500.0, 500.5, True), (500.0, 500.6, False)):
        result = plan_rename(rename, "sep", _bars(days, old_px), _bars(days, new_px), security, [])
        assert (result.status == APPLIED) is ok, (old_px, new_px)


def test_a_new_symbol_without_tickers_row_is_refused():
    old = _bars(_days("2021-09-01", "2021-09-03"), 10.0)
    result = plan_rename(MERC, "sep", old, [], None, [])
    assert result.status == REFUSED and result.check == NO_TICKERS_ROW


def test_an_old_symbol_with_no_stored_rows_has_nothing_to_move():
    result = plan_rename(MERC, "sep", [], _bars(_days("2021-09-30", "2021-10-01"), 1.0), MERCQ_SECURITY, [])
    assert result.status == NOTHING_TO_MOVE


# --- BNRG -> BRNX: moved rows are rescaled to the new basis -----------------------

BNRG = Rename(date(2022, 5, 25), "BNRG", "BRNX")


def test_bnrg_rows_are_rescaled_four_times_at_the_latest_overlap():
    days_old = _days("2021-01-04", "2022-05-24")
    old = _bars(days_old, 46200.0, closeunadj=4.40, closeadj=40000.0, volume=800.0)
    new = _bars(_days("2021-09-30", "2022-05-24"), 184800.0, closeunadj=4.40, closeadj=160000.0, volume=200.0)
    security = Listing("BRNX", "555", date(2021, 1, 4), None)
    reverse = [(date(2022, 5, 25), 0.25)]  # the 1-for-4 reverse split ACTIONS records with the rename
    result = plan_rename(BNRG, "sep", old, new, security, [], check_splits=reverse)
    assert result.status == APPLIED
    assert result.px_factor == pytest.approx(4.0) and result.tr_factor == pytest.approx(4.0)
    first = result.moved[0]
    assert first.date == date(2021, 1, 4)
    assert first.close == pytest.approx(184800.0)
    assert first.open == pytest.approx(46200.0 * 4)
    assert first.volume == pytest.approx(200.0)
    assert first.closeadj == pytest.approx(160000.0)
    assert first.closeunadj == pytest.approx(4.40), "closeunadj is never changed"


def test_without_overlap_the_factor_comes_from_splits_after_the_rows_were_stored():
    old = _bars(_days("2019-01-02", "2019-01-31"), 40.0, stored=datetime(2019, 6, 1))
    splits = [(date(2018, 6, 1), 2.0), (date(2020, 3, 2), 4.0)]  # only the 2020 split is missing
    security = Listing("NEW", "1", date(2010, 1, 4), None)
    result = plan_rename(Rename(date(2019, 2, 1), "OLD", "NEW"), "sep", old, [], security, [], splits)
    assert result.status == APPLIED and result.factor_source == "splits"
    assert result.px_factor == pytest.approx(0.25)
    assert result.moved[0].close == pytest.approx(10.0)
    assert result.moved[0].volume == pytest.approx(4000.0)


def test_without_overlap_or_a_usable_split_ratio_nothing_moves():
    old = _bars(_days("2019-01-02", "2019-01-04"), 40.0, stored=datetime(2019, 6, 1))
    security = Listing("NEW", "1", date(2010, 1, 4), None)
    result = plan_rename(Rename(date(2019, 2, 1), "OLD", "NEW"), "sep", old, [], security, [], [(date(2020, 1, 2), None)])
    assert result.status == REFUSED and result.check == NO_SCALE_FACTOR


def test_split_factor_ignores_splits_a_row_already_includes():
    bar = _bars([date(2019, 1, 2)], 10.0, stored=datetime(2021, 1, 1))[0]
    assert split_factor(bar, [(date(2018, 1, 2), 2.0), (date(2020, 1, 2), 3.0)]) == 1.0
    assert split_factor(bar, [(date(2022, 1, 3), 0.1)]) == pytest.approx(10.0)  # 1-for-10 reverse split


# --- reused symbols: rows after the rename belong to a later company --------------

SATS = Rename(date(2026, 6, 24), "SATS", "ECHO")
ECHO_SECURITY = Listing("ECHO", "777", date(2008, 1, 2), None)
STRIVE = [Listing("SATS", "888", date(2026, 10, 20), None)]


def test_a_reused_old_symbols_later_rows_never_move():
    # EchoStar became ECHO on 2026-06-24; Strive took SATS from 2026-10-20.
    # ECHO has no rows after the rename here, so no date overlaps Strive's.
    old = _bars(_days("2021-09-01", "2026-06-23"), 30.0) + _bars(_days("2026-10-20", "2026-11-20"), 5.0)
    new = _bars(_days("2021-09-30", "2026-06-23"), 30.0)
    result = plan_rename(SATS, "sep", old, new, ECHO_SECURITY, STRIVE)
    assert result.status == APPLIED
    assert {b.date for b, _ in result.removed} == set(_days("2021-09-01", "2026-06-23"))


def test_rows_after_the_rename_date_are_not_compared():
    # Rule 3's candidates are rows on or before the rename date; the overlap
    # check compares those. ECHO and Strive's SATS both trade from 2026-10-20
    # with different prices, and the rename still applies.
    old = _bars(_days("2021-09-01", "2026-06-23"), 30.0) + _bars(_days("2026-10-20", "2026-11-20"), 5.0)
    new = _bars(_days("2021-09-30", "2026-11-20"), 30.0)
    result = plan_rename(SATS, "sep", old, new, ECHO_SECURITY, STRIVE)
    assert result.status == APPLIED
    assert {b.date for b, _ in result.removed} == set(_days("2021-09-01", "2026-06-23"))


def test_a_candidate_disagreement_still_refuses_the_whole_rename():
    old = _bars(_days("2021-09-01", "2026-06-23"), 30.0)
    new = _bars(_days("2021-09-30", "2026-06-23"), 30.0)
    new[5] = Bar(new[5].date, 30, 30, 30, 30, 1000, 27, 31.0, STORED)
    result = plan_rename(SATS, "sep", old, new, ECHO_SECURITY, STRIVE)
    assert result.status == REFUSED and result.check == CLOSEUNADJ_MISMATCH


# --- the renamer: chains, dry run, once only ----------------------------------------


BACKUP_STAMP = 1591070399  # the newest backed-up lastupdated the fake reports


def _covered(params, days):
    """(ticker, date) pairs from ``days`` that a ranges statement's parameters cover."""
    import bisect
    days = sorted(set(days))
    out = set()
    for key, value in params.items():
        if key.startswith("a") and "_" in key:
            ticker = params["t" + key[1:].split("_")[0]]
            lo, hi = value, params["b" + key[1:]]
            out |= {(ticker, d) for d in days[bisect.bisect_left(days, lo):bisect.bisect_right(days, hi)]}
    return sorted(out)


def _deleted(client, ticker, days):
    """Dates of ``ticker`` among ``days`` that the recorded DELETE statements remove."""
    return sorted(
        d for w in client.writes if w[0] == "command" and w[1] == "DELETE"
        for t, d in _covered(w[2], days) if t == ticker
    )


class _FakeClient:
    """In-memory sep/sfp/tickers/actions answering the renamer's reads."""

    def __init__(self, bars, listings, renames, splits=(), applied=()):
        self.bars, self.listings, self.renames = bars, listings, renames
        self.splits, self.applied = list(splits), list(applied)
        self.fetches: List[List[str]] = []
        self.backup_dates: List[date] = []
        self.newer_dates: List[date] = []
        self.writes: List[tuple] = []
        # Unfinished DELETE mutations: {"id", "table", "polls" (reads it stays
        # unfinished), "reasons" (latest_fail_reason per read)}. A DELETE adds
        # one that stays unfinished for new_mutation_polls reads.
        self.mutations: List[dict] = []
        self.new_mutation_polls = 0
        self.new_mutation_reasons: List[str] = []
        self.backup_stamps: dict = {}  # per-date backed-up stamps; BACKUP_STAMP otherwise
        self.command_settings: List[dict] = []

    def insert(self, table, rows, column_names=None):
        self.writes.append(("insert", table, len(rows), list(column_names or []), rows))

    def command(self, sql, parameters=None, settings=None):
        self.writes.append(("command", "CREATE" if "CREATE TABLE" in sql else sql.split()[0], parameters))
        self.command_settings.append(dict(settings or {}))
        if sql.startswith("DELETE FROM"):
            self.mutations.append({"id": f"mutation_{len(self.writes)}.txt", "table": sql.split()[2],
                                   "polls": self.new_mutation_polls, "reasons": list(self.new_mutation_reasons)})

    def query(self, sql, parameters=None, settings=None):
        p = parameters or {}
        if "admitted_tickers" in sql or "JSONExtractString" in sql:
            rows = []  # no rename here is missing from ACTIONS
        elif "system.mutations" in sql:
            rows = []
            for m in self.mutations:
                if m["table"] == p["t"] and m["polls"] > 0:
                    m["polls"] -= 1
                    rows.append((m["id"], m["reasons"].pop(0) if m["reasons"] else ""))
        elif "tickerchangefrom" in sql:
            rows = [(r.date, r.new, r.old, r.name, r.contraname) for r in self.renames]
        elif "GROUP BY ticker, date" in sql:
            # Stored dates inside the queued ranges, with their newest stamp.
            table = "sfp" if "FROM sfp" in sql else "sep"
            stored = {(t, b.date) for (tb, t), bars in self.bars.items() if tb == table for b in bars}
            days = sorted({d for _, d in stored})
            rows = [(t, d, BACKUP_STAMP + (1 if d in self.newer_dates else 0))
                    for t, d in _covered(p, days) if (t, d) in stored]
        elif "max(toUnixTimestamp(lastupdated))" in sql:
            # Each backed-up date's stamp: dates set up as backed up, plus
            # dates the renamer has inserted into the backup.
            inserted = [row[w[3].index("date")] for w in self.writes
                        if w[0] == "insert" and w[1].endswith("backup") for row in w[4]
                        if row[w[3].index("ticker")] == p.get("o")]
            rows = [(d, self.backup_stamps.get(d, BACKUP_STAMP)) for d in sorted(set(self.backup_dates) | set(inserted))]
        elif "new_ticker = " in sql:
            rows = [(d,) for d in self.backup_dates]
        elif "SELECT DISTINCT ticker FROM" in sql:
            table = "sfp" if sql.rstrip().endswith("sfp") else "sep"
            rows = [(t,) for (tb, t) in self.bars if tb == table]
        elif "permaticker" in sql:
            table = "sfp" if "SFP" in p["labels"] else "sep"
            rows = [(l.ticker, l.permaticker, str(l.first or ""), str(l.last or "")) for tb, l in self.listings if tb == table]
        elif "action = 'split'" in sql:
            rows = self.splits
        elif "system.tables" in sql:
            rows = [(1 if self.applied else 0,)]
        elif "old_ticker" in sql:
            rows = self.applied
        else:
            table = "sfp" if "FROM sfp" in sql else "sep"
            self.fetches.append(list(p["t"]))
            rows = [(t, b.date, b.open, b.high, b.low, b.close, b.volume, b.closeadj, b.closeunadj, b.lastupdated)
                    for t in sorted(p["t"]) for b in self.bars.get((table, t), [])]
        return SimpleNamespace(result_rows=rows)


def test_chains_end_at_the_current_symbol():
    # A -> B in 2019, B -> C in 2022. TICKERS lists the security as C only.
    bars = {
        ("sep", "A"): _bars(_days("2018-01-02", "2018-01-31"), 10.0),
        ("sep", "B"): _bars(_days("2019-03-01", "2019-03-29"), 10.0),
        ("sep", "C"): _bars(_days("2021-09-30", "2021-10-29"), 10.0),
    }
    listings = [("sep", Listing("C", "42", date(2010, 1, 4), None))]
    renames = [Rename(date(2019, 3, 1), "A", "B"), Rename(date(2022, 1, 3), "B", "C")]
    splits = []
    renamer = PriceRenamer(_FakeClient(bars, listings, renames, splits))
    results = renamer.run()
    assert [(r.rename.old, r.status) for r in results] == [("A", APPLIED), ("B", APPLIED)]
    # Every symbol the run needs is read in one batched query.
    assert [sorted(f) for f in renamer.client._client.fetches] == [["A", "B", "C"]]
    # The second step carries A's rows on to C, with B's own.
    assert len(results[1].moved) == len(_days("2018-01-02", "2018-01-31")) + len(_days("2019-03-01", "2019-03-29"))


def test_dry_run_never_writes():
    client = ReadOnlyClient(SimpleNamespace(query=lambda *a, **k: None))
    with pytest.raises(RuntimeError, match="dry run"):
        client.command("DELETE FROM sep WHERE 1")
    with pytest.raises(RuntimeError, match="dry run"):
        client.insert("sep", [])
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0),
            ("sep", "MERCQ"): _bars(_days("2021-09-30", "2021-10-01"), 10.0)}
    renamer = PriceRenamer(_FakeClient(bars, [("sep", MERCQ_SECURITY)], [MERC]))
    assert isinstance(renamer.client, ReadOnlyClient)
    results = renamer.run()
    assert results[0].status == APPLIED
    assert "Dry run (nothing written)" in report(results, applied=False)


def test_a_logged_rename_is_not_applied_again():
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0)}
    applied = [("sep", MERC.date, "MERC", "MERCQ")]
    renamer = PriceRenamer(_FakeClient(bars, [("sep", MERCQ_SECURITY)], [MERC], applied=applied))
    assert [r.status for r in renamer.run()] == [ALREADY_APPLIED]


# --- the whole apply path against the test ClickHouse ---------------------------------


@pytest.mark.integration
def test_apply_backs_up_moves_removes_and_logs_once(global_client):
    client = global_client
    tables = RenameTables(
        sep="t75_sep", sfp="t75_sfp", tickers="t75_tickers", actions="t75_actions",
        backup="t75_backup", log="t75_log",
    )
    for name, source in (("sep", "sep"), ("sfp", "sfp"), ("tickers", "tickers"), ("actions", "actions")):
        target = getattr(tables, name)
        client.command(f"DROP TABLE IF EXISTS {target}")
        client.command(f"CREATE TABLE {target} AS {source}")
    for name in (tables.backup, tables.log):
        client.command(f"DROP TABLE IF EXISTS {name}")
    try:
        cols = ["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj", "lastupdated"]

        def put(ticker, bars):
            client.insert(tables.sep, [[ticker, b.date, b.open, b.high, b.low, b.close, b.volume, b.closeadj,
                                        b.closeunadj, b.lastupdated] for b in bars], column_names=cols)

        put("MERC", _bars(_days("2021-09-01", "2021-10-29"), 10.0))
        put("MERCQ", _bars(_days("2021-09-30", "2021-10-29"), 10.0, closeadj=8.0))
        put("PMGMU", _bars(_days("2021-03-01", "2021-03-31"), 10.0, closeunadj=10.09))
        put("PMGMU1", _bars(_days("2021-03-01", "2021-03-31"), 10.0, closeunadj=9.98))
        put("BNRG", _bars(_days("2022-04-01", "2022-05-24"), 46200.0, closeunadj=4.40))
        put("BRNX", _bars(_days("2022-05-02", "2022-05-24"), 184800.0, closeunadj=4.40))
        tick_cols = ["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"]
        client.insert(tables.tickers, [
            ["SEP", "199999", "MERCQ", "1997-12-31", ""],
            ["SEP", "634753", "PMGMU1", "2021-03-01", ""],
            ["SEP", "633986", "PMGMU", "2021-03-01", "2023-07-21"],
            ["SEP", "555", "BRNX", "2021-01-04", ""],
        ], column_names=tick_cols)
        client.insert(tables.actions, [
            [MERC.date, "tickerchangefrom", "MERCQ", "MERC"],
            [MERC.date, "tickerchangefrom", "MERCQ", "MERC"],  # ACTIONS repeats renames
            [PMGMU.date, "tickerchangefrom", "PMGMU1", "PMGMU"],
            [BNRG.date, "tickerchangefrom", "BRNX", "BNRG"],
        ], column_names=["date", "action", "ticker", "contraticker"])
        # The 1-for-4 reverse split that explains BNRG's x4 rescale.
        client.insert(tables.actions, [[date(2022, 5, 25), "split", "BRNX", 0.25]],
                      column_names=["date", "action", "ticker", "value"])

        mercq_before = client.query(
            f"SELECT date, closeadj FROM {tables.sep} FINAL WHERE ticker = 'MERCQ' ORDER BY date").result_rows

        dry = PriceRenamer(client, tables=tables).run()
        assert {(r.rename.old, r.status) for r in dry} == {("MERC", APPLIED), ("PMGMU", REFUSED), ("BNRG", APPLIED)}
        assert client.query(f"SELECT count() FROM {tables.sep} WHERE ticker = 'MERC'").result_rows[0][0] > 0

        results = PriceRenamer(client, apply=True, tables=tables).run()
        by_old = {r.rename.old: r for r in results}
        assert by_old["PMGMU"].check == OLD_SYMBOL_LISTING

        def count(ticker):
            return client.query(f"SELECT count() FROM {tables.sep} FINAL WHERE ticker = '{ticker}'").result_rows[0][0]

        assert count("MERC") == 0 and count("BNRG") == 0
        assert count("MERCQ") == len(_days("2021-09-01", "2021-10-29"))
        assert count("PMGMU") == len(_days("2021-03-01", "2021-03-31")), "refused renames leave rows"
        # Fill, never overwrite: MERCQ's own rows are unchanged.
        mercq_after = client.query(
            f"SELECT date, closeadj FROM {tables.sep} FINAL WHERE ticker = 'MERCQ' AND date >= '2021-09-30' "
            "ORDER BY date").result_rows
        assert mercq_after == mercq_before
        # BNRG's rows moved on BRNX's basis.
        first = client.query(
            f"SELECT close, volume, closeunadj FROM {tables.sep} FINAL WHERE ticker = 'BRNX' ORDER BY date LIMIT 1"
        ).result_rows[0]
        assert first[0] == pytest.approx(184800.0) and first[1] == pytest.approx(250.0) and first[2] == pytest.approx(4.40)
        # Every removed row is in the backup, unchanged; one log row per rename.
        backup = dict(client.query(
            f"SELECT ticker, count() FROM {tables.backup} GROUP BY ticker").result_rows)
        assert backup == {"MERC": len(_days("2021-09-01", "2021-10-29")), "BNRG": len(_days("2022-04-01", "2022-05-24"))}
        assert client.query(f"SELECT max(close) FROM {tables.backup} WHERE ticker = 'BNRG'").result_rows[0][0] == 46200.0
        log = client.query(
            f"SELECT old_ticker, rows_moved, rows_superseded, round(px_factor, 6) FROM {tables.log} ORDER BY old_ticker"
        ).result_rows
        assert log == [
            ("BNRG", len(_days("2022-04-01", "2022-04-29")), len(_days("2022-05-02", "2022-05-24")), 4.0),
            ("MERC", len(_days("2021-09-01", "2021-09-29")), len(_days("2021-09-30", "2021-10-29")), 1.0),
        ]
        # A second run applies nothing.
        again = PriceRenamer(client, apply=True, tables=tables).run()
        assert {r.status for r in again if r.rename.old != "PMGMU"} <= {ALREADY_APPLIED, NOTHING_TO_MOVE}
        assert client.query(f"SELECT count() FROM {tables.log}").result_rows[0][0] == 2
    finally:
        for name in ("sep", "sfp", "tickers", "actions", "backup", "log"):
            client.command(f"DROP TABLE IF EXISTS {getattr(tables, name)}")


MAIR = Rename(date(2010, 10, 1), "MAIR", "MAIR1")
MAIR1_SECURITY = Listing("MAIR1", "31337", date(1997, 12, 31), None)
MAIR_DAYS = _days("2000-01-03", "2010-09-30")  # 129 months, as in production


def _months(rows, day_index):
    return {(row[day_index].year, row[day_index].month) for row in rows}


def test_month_chunks_span_at_most_100_months_in_date_order():
    from sigmarail.price_renames import MONTHS_PER_INSERT, month_chunks
    chunks = month_chunks(list(reversed(MAIR_DAYS)), lambda d: d)
    assert [len({(d.year, d.month) for d in c}) for c in chunks] == [MONTHS_PER_INSERT, 29]
    assert [d for c in chunks for d in c] == MAIR_DAYS
    assert month_chunks([], lambda d: d) == []


def test_a_rename_spanning_more_than_100_months_is_written_in_chunks():
    bars = {("sep", "MAIR"): _bars(MAIR_DAYS, 10.0)}
    client = _FakeClient(bars, [("sep", MAIR1_SECURITY)], [MAIR])
    results = PriceRenamer(client, apply=True).run()
    assert results[0].status == APPLIED and len(results[0].moved) == len(MAIR_DAYS)
    writes = [w for w in client.writes if not (w[0] == "command" and w[1] == "CREATE")]
    assert [(w[0], w[1]) for w in writes] == [
        ("insert", "price_history_backup"), ("insert", "price_history_backup"),
        ("insert", "sep"), ("insert", "sep"),
        ("insert", "price_rename_log"), ("command", "DELETE"),
    ]
    for kind, table, _, columns, rows in (w for w in writes if w[0] == "insert" and w[1] != "price_rename_log"):
        assert len(_months(rows, columns.index("date"))) <= 100
    assert sum(w[2] for w in writes if w[1] == "sep") == len(MAIR_DAYS)
    assert sum(w[2] for w in writes if w[1] == "price_history_backup") == len(MAIR_DAYS)


def test_a_rerun_after_the_backup_was_written_does_not_back_up_again():
    # Production 2026-12-02: MAIR's backup rows were written, then the fill
    # failed. Nothing was logged, so the rerun applies the rename again.
    bars = {("sep", "MAIR"): _bars(MAIR_DAYS, 10.0)}
    client = _FakeClient(bars, [("sep", MAIR1_SECURITY)], [MAIR])
    client.backup_dates = list(MAIR_DAYS[:-5])  # all but the last five dates
    results = PriceRenamer(client, apply=True).run()
    assert results[0].status == APPLIED
    backup = [w for w in client.writes if w[0] == "insert" and w[1] == "price_history_backup"]
    assert [row[2] for w in backup for row in w[4]] == MAIR_DAYS[-5:]
    assert sum(w[2] for w in client.writes if w[1] == "sep") == len(MAIR_DAYS)
    assert _deleted(client, "MAIR", MAIR_DAYS) == MAIR_DAYS


@pytest.mark.integration
def test_apply_over_more_than_100_months_resumes_without_duplicate_backups(global_client):
    from sigmarail.price_renames import ensure_tables, month_chunks
    client = global_client
    tables = RenameTables(
        sep="t191_sep", sfp="t191_sfp", tickers="t191_tickers", actions="t191_actions",
        backup="t191_backup", log="t191_log",
    )
    for name in ("sep", "sfp", "tickers", "actions"):
        client.command(f"DROP TABLE IF EXISTS {getattr(tables, name)}")
        client.command(f"CREATE TABLE {getattr(tables, name)} AS {name}")
    for name in (tables.backup, tables.log):
        client.command(f"DROP TABLE IF EXISTS {name}")
    try:
        cols = ["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj", "lastupdated"]
        rows = [["MAIR", b.date, b.open, b.high, b.low, b.close, b.volume, b.closeadj, b.closeunadj, b.lastupdated]
                for b in _bars(MAIR_DAYS, 10.0)]
        for chunk in month_chunks(rows, lambda row: row[1]):
            client.insert(tables.sep, chunk, column_names=cols)
        client.insert(tables.tickers, [["SEP", "31337", "MAIR1", "1997-12-31", ""]],
                      column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])
        client.insert(tables.actions, [[MAIR.date, "tickerchangefrom", "MAIR1", "MAIR"]],
                      column_names=["date", "action", "ticker", "contraticker"])
        # The failed first attempt: backup rows written for the first 2,000
        # dates, nothing moved, nothing logged.
        ensure_tables(client, tables)
        written = [["sep", *row, "MAIR1", MAIR.date, "moved"] for row in rows[:2000]]
        backup_cols = ["source_table", *cols, "new_ticker", "rename_date", "reason"]
        for chunk in month_chunks(written, lambda row: row[2]):
            client.insert(tables.backup, chunk, column_names=backup_cols)

        results = PriceRenamer(client, apply=True, tables=tables).run()
        assert [(r.rename.old, r.status, len(r.moved)) for r in results] == [("MAIR", APPLIED, len(MAIR_DAYS))]

        def scalar(sql):
            return client.query(sql).result_rows[0][0]

        assert scalar(f"SELECT count() FROM {tables.sep} FINAL WHERE ticker = 'MAIR1'") == len(MAIR_DAYS)
        assert scalar(f"SELECT count() FROM {tables.sep} FINAL WHERE ticker = 'MAIR'") == 0
        assert scalar(f"SELECT count() FROM {tables.backup}") == len(MAIR_DAYS), "no duplicate backup rows"
        assert scalar(f"SELECT uniqExact(date) FROM {tables.backup}") == len(MAIR_DAYS)
        assert scalar(f"SELECT count() FROM {tables.log}") == 1
    finally:
        for name in ("sep", "sfp", "tickers", "actions", "backup", "log"):
            client.command(f"DROP TABLE IF EXISTS {getattr(tables, name)}")


# Production ClickHouse's limits (read from system.settings on 2026-12-02; all
# server defaults). Each failed the production apply once.
PRODUCTION_LIMITS = {
    "max_partitions_per_insert_block": "100",
    "throw_on_max_partitions_per_insert_block": "1",
    "http_max_field_value_size": "131072",
    "http_max_fields": "1000",
}
HYB = Rename(date(2025, 11, 26), "HYB", "HYB1")


@pytest.mark.integration
def test_apply_at_production_limits_and_real_sizes_resumes_a_logged_rename(global_client):
    """The largest real sizes under production's limits.

    sfp HYB -> HYB1 is logged, backed up and filled but its old rows are not
    deleted, as the 2026-12-02 apply left it, at the largest real size (7,268
    dates). sep MAIR -> MAIR1 is a fresh rename over 129 months.
    """
    from sigmarail.price_renames import ensure_tables, month_chunks
    client = global_client
    settings = dict(client.query(
        "SELECT name, value FROM system.settings WHERE name IN {n:Array(String)}",
        parameters={"n": list(PRODUCTION_LIMITS)},
    ).result_rows)
    assert settings == PRODUCTION_LIMITS, "the test ClickHouse must have production's limits"
    # clickhouse-connect 1.14 (production's) sends bind parameters over 4 KiB
    # as multipart form fields, where http_max_field_value_size and
    # http_max_fields apply; older clients put them in the URL. Force the form
    # path so the limits apply whatever the installed client.
    form_before = client.form_encode_query_params
    client.form_encode_query_params = True

    tables = RenameTables(
        sep="t196_sep", sfp="t196_sfp", tickers="t196_tickers", actions="t196_actions",
        backup="t196_backup", log="t196_log",
    )
    for name in ("sep", "sfp", "tickers", "actions"):
        client.command(f"DROP TABLE IF EXISTS {getattr(tables, name)}")
        client.command(f"CREATE TABLE {getattr(tables, name)} AS {name}")
    for name in (tables.backup, tables.log):
        client.command(f"DROP TABLE IF EXISTS {name}")
    try:
        cols = ["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj", "lastupdated"]

        def rows_for(ticker, bars):
            return [[ticker, b.date, b.open, b.high, b.low, b.close, b.volume, b.closeadj, b.closeunadj,
                     b.lastupdated] for b in bars]

        def put(table, rows):
            for chunk in month_chunks(rows, lambda row: row[1]):
                client.insert(table, chunk, column_names=cols)

        hyb_days = _days("1997-12-31", "2026-12-31")[:7268]
        assert hyb_days[-1] < HYB.date
        later = _days("2026-11-02", "2026-11-20")  # a later fund under the reused symbol
        hyb_rows = rows_for("HYB", _bars(hyb_days, 8.0))
        put(tables.sfp, hyb_rows + rows_for("HYB", _bars(later, 3.0, stored=datetime(2026, 11, 21))))
        put(tables.sfp, rows_for("HYB1", _bars(hyb_days, 8.0)))  # filled by the first attempt
        put(tables.sep, rows_for("MAIR", _bars(MAIR_DAYS, 10.0)))
        client.insert(tables.tickers, [
            ["SFP", "4242", "HYB1", "1997-12-31", ""],
            ["SFP", "4343", "HYB", "2026-11-02", ""],
            ["SEP", "31337", "MAIR1", "1997-12-31", ""],
        ], column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])
        client.insert(tables.actions, [
            [HYB.date, "tickerchangefrom", "HYB1", "HYB"],
            [MAIR.date, "tickerchangefrom", "MAIR1", "MAIR"],
        ], column_names=["date", "action", "ticker", "contraticker"])
        ensure_tables(client, tables)
        backup = [["sfp", *row, "HYB1", HYB.date, "moved"] for row in hyb_rows]
        for chunk in month_chunks(backup, lambda row: row[2]):
            client.insert(tables.backup, chunk,
                          column_names=["source_table", *cols, "new_ticker", "rename_date", "reason"])
        client.insert(tables.log, [["sfp", HYB.date, "HYB", "HYB1", hyb_days[0], hyb_days[-1], len(hyb_days)]],
                      column_names=["source_table", "rename_date", "old_ticker", "new_ticker",
                                    "first_date", "last_date", "rows_moved"])
        # #200: a logged rename whose kept dates are scattered, so its DELETE
        # carries hundreds of ranges over several statements. Every 15th date
        # was never backed up (it must stay), and three backed-up dates have
        # rows the loader wrote after the backup (they stay too).
        scat_rows = rows_for("SCAT", _bars(hyb_days, 5.0))
        not_backed_up = set(hyb_days[::15])
        newer = [hyb_days[7], hyb_days[22], hyb_days[37]]
        put(tables.sfp, scat_rows + rows_for("SCAT", _bars(newer, 5.5, stored=datetime(2026, 11, 21))))
        put(tables.sfp, rows_for("SCAT1", _bars(hyb_days, 5.0)))
        client.insert(tables.tickers, [["SFP", "4444", "SCAT1", "1997-12-31", ""]],
                      column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])
        client.insert(tables.actions, [[HYB.date, "tickerchangefrom", "SCAT1", "SCAT"]],
                      column_names=["date", "action", "ticker", "contraticker"])
        scat_backup = [["sfp", *row, "SCAT1", HYB.date, "moved"] for row in scat_rows if row[1] not in not_backed_up]
        for chunk in month_chunks(scat_backup, lambda row: row[2]):
            client.insert(tables.backup, chunk,
                          column_names=["source_table", *cols, "new_ticker", "rename_date", "reason"])
        client.insert(tables.log, [["sfp", HYB.date, "SCAT", "SCAT1", hyb_days[0], hyb_days[-1], len(scat_backup)]],
                      column_names=["source_table", "rename_date", "old_ticker", "new_ticker",
                                    "first_date", "last_date", "rows_moved"])
        from sigmarail.price_renames import RANGES_PER_STATEMENT, date_ranges
        doomed = [d for d in hyb_days if d not in not_backed_up and d not in newer]
        assert len(date_ranges(doomed, not_backed_up | set(newer))) > 3 * RANGES_PER_STATEMENT

        results = PriceRenamer(client, apply=True, tables=tables).run()
        by_old = {r.rename.old: r for r in results}
        assert by_old["HYB"].status == ALREADY_APPLIED and "7268 backed-up row(s)" in by_old["HYB"].detail
        assert by_old["HYB"].rows_deleted == len(hyb_days) and by_old["HYB"].detail.endswith(f"removed {len(hyb_days)}")
        assert by_old["MAIR"].status == APPLIED and len(by_old["MAIR"].moved) == len(MAIR_DAYS)
        assert by_old["SCAT"].rows_deleted == len(doomed)
        assert by_old["SCAT"].kept_newer == newer

        def dates(table, ticker):
            return [r[0] for r in client.query(
                f"SELECT date FROM {table} FINAL WHERE ticker = {{t:String}} ORDER BY date",
                parameters={"t": ticker}).result_rows]

        assert dates(tables.sfp, "HYB") == later, "only the later fund's rows stay"
        assert len(dates(tables.sfp, "HYB1")) == len(hyb_days)
        assert dates(tables.sep, "MAIR") == [] and len(dates(tables.sep, "MAIR1")) == len(MAIR_DAYS)
        assert dates(tables.sfp, "SCAT") == sorted(not_backed_up | set(newer)), "only rows that must stay remain"
        assert client.query(f"SELECT count() FROM {tables.log}").result_rows[0][0] == 3
        assert client.query(f"SELECT count() FROM {tables.backup}").result_rows[0][0] == (
            len(hyb_days) + len(MAIR_DAYS) + len(scat_backup))
    finally:
        client.form_encode_query_params = form_before
        for name in ("sep", "sfp", "tickers", "actions", "backup", "log"):
            client.command(f"DROP TABLE IF EXISTS {getattr(tables, name)}")


def test_a_read_refused_for_memory_is_retried_in_halves():
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0),
            ("sep", "MERCQ"): _bars(_days("2021-09-30", "2021-10-01"), 10.0)}
    client = _FakeClient(bars, [("sep", MERCQ_SECURITY)], [MERC])
    real_query, failures = client.query, []

    def flaky(sql, parameters=None, settings=None):
        if parameters and "t" in parameters and len(parameters["t"]) > 1 and not failures:
            failures.append(1)
            raise RuntimeError("Code: 241. DB::Exception: User memory limit exceeded (MEMORY_LIMIT_EXCEEDED)")
        return real_query(sql, parameters, settings)

    client.query = flaky
    renamer = PriceRenamer(client)
    renamer._sleep = lambda seconds: None
    results = renamer.run()
    assert failures and results[0].status == APPLIED
    assert sorted(len(f) for f in client.fetches) == [1, 1]


def test_apply_writes_backup_fill_log_then_delete_with_the_actions_row():
    rename = Rename(MERC.date, "MERC", "MERCQ", name="Mercer International", contraname="Mercer")
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0),
            ("sep", "MERCQ"): _bars(_days("2021-09-30", "2021-10-01"), 10.0)}
    client = _FakeClient(bars, [("sep", MERCQ_SECURITY)], [rename])
    PriceRenamer(client, apply=True).run()
    kinds = [(w[0], w[1]) for w in client.writes if not (w[0] == "command" and w[1] == "CREATE")]
    assert kinds == [("insert", "price_history_backup"), ("insert", "sep"),
                     ("insert", "price_rename_log"), ("command", "DELETE")]
    log = next(w for w in client.writes if w[1] == "price_rename_log")
    row = dict(zip(log[3], log[4][0]))
    assert json.loads(row["actions_row"]) == {
        "date": "2026-11-20", "action": "tickerchangefrom", "ticker": "MERCQ", "contraticker": "MERC",
        "name": "Mercer International", "contraname": "Mercer",
    }


def test_a_logged_rename_whose_delete_did_not_run_is_finished():
    # The log row was written, then the run stopped before the DELETE: MERC's
    # backed-up rows are still stored.
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0)}
    applied = [("sep", MERC.date, "MERC", "MERCQ")]
    client = _FakeClient(bars, [("sep", MERCQ_SECURITY)], [MERC], applied=applied)
    client.backup_dates = _days("2021-09-01", "2021-09-15")
    dry = PriceRenamer(client).run()
    assert dry[0].status == ALREADY_APPLIED and "11 backed-up row(s) still stored" in dry[0].detail
    assert client.writes == []
    results = PriceRenamer(client, apply=True).run()
    assert results[0].status == ALREADY_APPLIED and results[0].detail.endswith("; removed 11")
    assert results[0].rows_deleted == 11
    delete = next(w for w in client.writes if w[0] == "command" and w[1] == "DELETE")
    # One range, ending before MERC's rows that were not backed up.
    assert delete[2] == {"t0": "MERC", "a0_0": date(2021, 9, 1), "b0_0": date(2021, 9, 15)}
    assert "lastupdated" not in delete[1], "the DELETE filters on symbol and dates only"


def test_rows_before_the_new_securitys_first_price_date_are_their_own_refusal():
    security = Listing("MERCQ", "199999", date(2022, 1, 3), None)
    old = _bars(_days("2021-09-01", "2021-09-30"), 10.0)
    result = plan_rename(MERC, "sep", old, [], security, [])
    assert result.status == REFUSED and result.check == BEFORE_FIRST_PRICE
    assert "0 are covered" in result.detail and f"{len(old)} predate MERCQ's first price date 2022-01-03" in result.detail


def test_a_factor_that_changes_inside_the_overlap_refuses_the_rename():
    security = Listing("BRNX", "555", date(2021, 1, 4), None)
    old = _bars(_days("2021-01-04", "2022-05-24"), 46200.0, closeunadj=4.40)
    new = _bars(_days("2022-05-02", "2022-05-24"), 184800.0, closeunadj=4.40)
    new[0] = Bar(new[0].date, 92400, 92400, 92400, 92400, 200, 160000, 4.40, STORED)  # one bad close
    result = plan_rename(BNRG, "sep", old, new, security, [])
    # A factor that changes inside the overlap is not established (rule 3).
    assert result.status == REFUSED and result.check == NO_SCALE_FACTOR
    assert "4 at the latest overlap 2022-05-24 but 2 at the earliest 2022-05-02" in result.detail
    assert not result.moved
    clean = plan_rename(BNRG, "sep", old, _bars(_days("2022-05-02", "2022-05-24"), 184800.0, closeunadj=4.40), security, [])
    assert not clean.factor_disagrees


def test_the_new_securitys_tickers_row_is_the_one_covering_the_rename_date():
    # BID was Sotheby's until 2019 and is a SPAC from 2026: the rename into BID
    # in 2026 belongs to the later company.
    listings = [("sep", Listing("BID", "1", date(1997, 12, 31), date(2019, 10, 2))),
                ("sep", Listing("BID", "2", date(2026, 3, 2), None))]
    renamer = PriceRenamer(_FakeClient({}, listings, []))
    renamer._load_reference()
    picked = renamer._security("sep", Rename(date(2026, 3, 2), "XYZ", "BID"), [])
    assert picked.permaticker == "2"


def test_a_split_after_a_chains_first_rename_refuses_that_step():
    # A -> B in 2019 and B -> C in 2023, with no shared day at either step. A's rows were stored in 2018.
    # B's 3:1 split in 2021 is listed under B alone, so A's rows stay where they are.
    bars = {("sep", "A"): _bars(_days("2018-01-02", "2018-01-05"), 60.0, stored=datetime(2018, 6, 1))}
    listings = [("sep", Listing("C", "42", date(2010, 1, 4), None))]
    renames = [Rename(date(2019, 6, 3), "A", "B"), Rename(date(2023, 1, 3), "B", "C")]
    splits = [("A", date(2019, 3, 1), 2.0)]
    first, second = PriceRenamer(_FakeClient(bars, listings, renames, splits)).run()
    assert [b.close for b in second.moved] == [pytest.approx(30.0)] * 4, "60 / 2: the split once"
    [only] = PriceRenamer(_FakeClient(bars, listings, renames, splits + [("B", date(2021, 5, 3), 3.0)])).run()
    assert (only.rename.old, only.status, only.check, only.moved) == ("A", REFUSED, NO_SCALE_FACTOR, [])


def test_tickers_take_the_whole_chain_in_date_order():
    renames = [Rename(date(2019, 3, 1), "A", "B"), Rename(date(2022, 1, 3), "B", "C"),
               Rename(date(2020, 1, 2), "X", "Y")]
    assert chain_symbols(renames, {"C"}) == {"A", "B", "C"}
    bars = {
        ("sep", "A"): _bars(_days("2018-01-02", "2018-01-31"), 10.0),
        ("sep", "B"): _bars(_days("2019-03-01", "2019-03-29"), 10.0),
        ("sep", "X"): _bars(_days("2018-01-02", "2018-01-05"), 10.0),
    }
    listings = [("sep", Listing("C", "42", date(2010, 1, 4), None)), ("sep", Listing("Y", "43", date(2010, 1, 4), None))]
    results = PriceRenamer(_FakeClient(bars, listings, renames)).run(tickers={"C"})
    assert [(r.rename.old, r.rename.new) for r in results] == [("A", "B"), ("B", "C")]


def test_a_rescale_the_split_ratios_do_not_explain_is_refused():
    security = Listing("BRNX", "555", date(2021, 1, 4), None)
    stored = datetime(2022, 5, 25, 23, 59, 59)
    old = _bars(_days("2021-01-04", "2022-05-24"), 46200.0, closeunadj=4.40, stored=stored)
    new = _bars(_days("2022-05-02", "2022-05-24"), 184800.0, closeunadj=4.40)
    reverse = [(date(2022, 6, 1), 0.25)]  # a 1-for-4 reverse split after the rows were stored
    explained = plan_rename(BNRG, "sep", old, new, security, [], check_splits=reverse)
    assert explained.status == APPLIED
    assert explained.px_from_splits == pytest.approx(4.0) and not explained.splits_disagree
    unexplained = plan_rename(BNRG, "sep", old, new, security, [], check_splits=[])
    assert unexplained.status == REFUSED and unexplained.check == SPLITS_DISAGREE
    assert "price factor 4 at the overlap 2022-05-24 but the ACTIONS splits predict 1" in unexplained.detail
    assert not unexplained.moved
    # The other way round (AXNX -> AXNX1): unscaled by the overlap, but splits predict x25.
    flat = _bars(_days("2022-05-02", "2022-05-24"), 46200.0, closeunadj=4.40)
    unscaled = plan_rename(BNRG, "sep", old, flat, security, [], check_splits=[(date(2022, 6, 1), 0.04)])
    assert unscaled.status == REFUSED and unscaled.check == SPLITS_DISAGREE


@pytest.fixture(scope="module")
def stored(tmp_path_factory):
    """A private server with the loader's four source tables and the ticker gate."""
    with private_server(tmp_path_factory.mktemp("clickhouse")) as port:
        with own_database(port, f"t_{uuid.uuid4().hex}") as client:
            for table in ("sep", "sfp", "tickers", "actions"):
                client.command(raw_table_ddl(table).strip().rstrip(";"))
            install_gate(client, admit_all=True)
            yield client


@needs_local
@pytest.mark.parametrize("old_ratio, new_ratio, new_close, status, check, predicted", [
    (2.0, 2.0, 30.0, APPLIED, None, 0.5),                  # one split under both symbols: 60 / 2
    (2.0, 2.0, 15.0, REFUSED, SPLITS_DISAGREE, 0.5),       # a quarter is not what one 2-for-1 split gives
    (0.04, 0.0399, 1500.0, APPLIED, None, 25.0),           # 0.25% apart: one 1-for-25 split
    (100.0, 99.0, 0.6, APPLIED, None, 0.01),               # exactly 1% apart: still one
    (2.0, 3.0, 30.0, APPLIED, None, None),                 # no usable ratio: predicts nothing
    (2.0, 3.0, 10.0, APPLIED, None, None),
])
def test_a_split_listed_under_both_symbols_counts_once(
    stored, old_ratio, new_ratio, new_close, status, check, predicted,
):
    """OLD's rows are from before the split of 2023-03-01, NEW's from after it. Both have 2023-01-04."""
    for table in ("sep", "tickers", "actions"):
        stored.command(f"TRUNCATE TABLE {table}")
    stored.insert("sep", [
        [ticker, day, close, close, close, close, 100.0, close, 60.0, stamp]
        for ticker, day, close, stamp in (
            ("OLD", date(2023, 1, 3), 60.0, datetime(2023, 1, 10)),
            ("OLD", date(2023, 1, 4), 60.0, datetime(2023, 1, 10)),
            ("NEW", date(2023, 1, 4), new_close, datetime(2023, 6, 1)),
        )
    ], column_names=["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj", "lastupdated"])
    stored.insert("tickers", [["SEP", "42", "NEW", "2010-01-04", ""]],
                  column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])
    stored.insert("actions", [[date(2023, 5, 1), "tickerchangefrom", "NEW", "OLD"]],
                  column_names=["date", "action", "ticker", "contraticker"])
    stored.insert("actions", [[date(2023, 3, 1), "split", "OLD", old_ratio], [date(2023, 3, 1), "split", "NEW", new_ratio]],
                  column_names=["date", "action", "ticker", "value"])

    [result] = PriceRenamer(stored).run()

    assert (result.status, result.check) == (status, check)
    assert result.px_from_splits == (None if predicted is None else pytest.approx(predicted, rel=1e-12))
    assert result.px_factor == pytest.approx(new_close / 60.0)
    assert [(b.date, b.close) for b in result.moved] == (
        [(date(2023, 1, 3), pytest.approx(new_close))] if status == APPLIED else [])


@pytest.mark.parametrize("second_ratio, status, check, closes", [
    (0.0333, APPLIED, None, [pytest.approx(60.0 / 0.033333)]),
    (0.05, REFUSED, NO_SCALE_FACTOR, []),
])
def test_a_split_the_old_symbol_lists_twice_counts_once(second_ratio, status, check, closes):
    """With no shared day the factor comes from the old symbol's splits alone."""
    day = date(2023, 3, 1)
    client = _FakeClient(
        {("sep", "OLD"): _bars([date(2023, 1, 3)], 60.0, stored=datetime(2023, 1, 10)),
         ("sep", "NEW"): _bars([date(2023, 5, 1)], 1800.0, stored=datetime(2023, 6, 1))},
        [("sep", Listing("NEW", "42", date(2010, 1, 4), None))],
        [Rename(date(2023, 5, 1), "OLD", "NEW")],
        splits=[("OLD", day, 0.033333), ("OLD", day, second_ratio)],
    )
    [result] = PriceRenamer(client).run()
    assert (result.status, result.check) == (status, check)
    assert [b.close for b in result.moved] == closes


MARCH, JUNE, OCTOBER = date(2023, 3, 1), date(2023, 6, 1), date(2023, 10, 2)


def _list_company_as(client, ticker):
    client.command("TRUNCATE TABLE tickers")
    client.insert("tickers", [["SEP", "42", ticker, "2010-01-04", ""]],
                  column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])


def _apply_a_to_b(client):
    """The run of the days in between, when the company was still B."""
    _list_company_as(client, "B")
    [first] = PriceRenamer(client, apply=True).run(CHAIN[:1])
    _list_company_as(client, "C")
    return first


CHAIN = [Rename(date(2023, 5, 1), "A", "B"), Rename(date(2023, 8, 1), "B", "C")]


def _store_chain(client, splits):
    for table in ("price_history_backup", "price_rename_log"):
        client.command(f"DROP TABLE IF EXISTS {table}")
    for table in ("sep", "actions"):
        client.command(f"TRUNCATE TABLE {table}")
    client.insert("sep", [["A", date(2023, 1, 3), 60.0, 60.0, 60.0, 60.0, 100.0, 60.0, 60.0, datetime(2023, 1, 10)]],
                  column_names=["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj",
                                "lastupdated"])
    _list_company_as(client, "C")
    client.insert("actions", [[r.date, "tickerchangefrom", r.new, r.old] for r in CHAIN],
                  column_names=["date", "action", "ticker", "contraticker"])
    client.insert("actions", [[day, "split", ticker, ratio] for ticker, day, ratio in splits],
                  column_names=["date", "action", "ticker", "value"])


@needs_local
@pytest.mark.parametrize("old_splits, new_splits, later, close", [
    # close is what OLD's 60.0 of 2023-01-03 becomes; None where the rename is refused.
    ([(MARCH, 2.0)], [(MARCH, 2.0)], False, 30.0),                 # one split under both symbols
    ([(MARCH, 2.0)], [], False, 30.0),
    ([(MARCH, 2.0)], [(MARCH, 3.0)], False, None),                 # the symbols disagree
    ([(MARCH, 2.0)], [(MARCH, None)], False, None),                # a blank or zero ratio beside a usable one
    ([(MARCH, 2.0)], [(MARCH, 0.0)], False, None),
    ([(MARCH, None)], [(MARCH, 2.0)], False, None),
    ([], [(MARCH, 2.0)], False, None),                             # only the new symbol lists it
    ([], [(JUNE, 2.0)], False, None),                              # and after the rename
    ([], [(date(2023, 1, 9), 2.0)], False, 60.0),                  # before OLD's row was stored: already in it
    ([], [(JUNE, 2.0)], True, None),                               # the company still held NEW
    ([], [(date(2023, 8, 1), 2.0)], True, None),                   # the day it gave NEW up: either's
    ([], [(OCTOBER, 2.0)], True, 60.0),                            # after it: another company's
    ([(MARCH, 2.0)], [(OCTOBER, 3.0)], True, 30.0),
])
def test_with_no_shared_day_a_split_the_symbols_do_not_agree_on_refuses(stored, old_splits, new_splits, later, close):
    """OLD became NEW on 2023-05-01; ``later``, NEW became LAST on 2023-08-01 and TICKERS lists LAST."""
    for table in ("sep", "tickers", "actions"):
        stored.command(f"TRUNCATE TABLE {table}")
    stored.insert("sep", [["OLD", date(2023, 1, 3), 60.0, 60.0, 60.0, 60.0, 100.0, 60.0, 60.0, datetime(2023, 1, 10)]],
                  column_names=["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj",
                                "lastupdated"])
    stored.insert("tickers", [["SEP", "42", "LAST" if later else "NEW", "2010-01-04", ""]],
                  column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])
    renames = [[date(2023, 5, 1), "tickerchangefrom", "NEW", "OLD"]]
    if later:
        renames.append([date(2023, 8, 1), "tickerchangefrom", "LAST", "NEW"])
    stored.insert("actions", renames, column_names=["date", "action", "ticker", "contraticker"])
    stored.insert("actions", [[day, "split", ticker, ratio] for ticker, splits in
                              (("OLD", old_splits), ("NEW", new_splits), ("OTHER", [(MARCH, 7.0)]))
                              for day, ratio in splits],
                  column_names=["date", "action", "ticker", "value"])

    result = PriceRenamer(stored).run()[0]

    assert (result.rename.old, result.status, result.check) == (
        ("OLD", REFUSED, NO_SCALE_FACTOR) if close is None else ("OLD", APPLIED, None))
    assert [(b.date, b.close) for b in result.moved] == (
        [] if close is None else [(date(2023, 1, 3), pytest.approx(close, rel=1e-12))])


@needs_local
@pytest.mark.parametrize("one_run", [True, False])
@pytest.mark.parametrize("split_under, closes", [
    # What A's 60.0 is under B, then under C; None where B to C is refused.
    ([("A", MARCH, 2.0), ("B", MARCH, 2.0)], (30.0, None)),        # A to B counted it
    ([("A", MARCH, 2.0), ("A", MARCH, 2.01), ("B", MARCH, 2.0)], (pytest.approx(60 / 2.01), None)),
    ([("A", MARCH, 2.0)], (30.0, 30.0)),
])
def test_a_chain_never_counts_a_split_listed_under_two_of_its_symbols_twice(stored, split_under, closes, one_run):
    """A became B on 2023-05-01 and B became C on 2023-08-01, with no shared day; A's row is from before the split."""
    _store_chain(stored, split_under)
    if one_run:
        first, second = PriceRenamer(stored).run()
    else:
        first = _apply_a_to_b(stored)
        [second] = [r for r in PriceRenamer(stored).run() if r.rename.old == "B"]
    assert [b.close for b in first.moved] == [closes[0]]
    assert (second.status, second.check) == ((REFUSED, NO_SCALE_FACTOR) if closes[1] is None else (APPLIED, None))
    assert [b.close for b in second.moved] == ([] if closes[1] is None else [closes[1]])


@needs_local
def test_a_chain_with_two_different_splits_gets_both(stored):
    """A's 2-for-1 is counted when A becomes B; B's 3-for-1 comes after that run, and counts when B becomes C."""
    _store_chain(stored, [("A", MARCH, 2.0)])
    first = _apply_a_to_b(stored)
    stored.insert("actions", [[JUNE, "split", "B", 3.0]], column_names=["date", "action", "ticker", "value"])
    [second] = [r for r in PriceRenamer(stored, apply=True).run() if r.rename.old == "B"]
    assert ([b.close for b in first.moved], [b.close for b in second.moved]) == ([30.0], [10.0])
    assert stored.query("SELECT ticker, close FROM sep FINAL").result_rows == [("C", 10.0)]


@needs_local
def test_a_split_counted_before_a_run_stopped_is_not_counted_again(stored, monkeypatch):
    """The run that moved A's row to B stopped before its log row, so the next one finds nothing left to move."""
    _store_chain(stored, [("A", MARCH, 2.0), ("B", MARCH, 2.0)])
    _list_company_as(stored, "B")
    insert = PriceRenamer(stored, apply=True).client.insert

    def stop_at_the_log(table, *args, **kwargs):
        if table == "price_rename_log":
            raise RuntimeError("stopped")
        return insert(table, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(stored, "insert", stop_at_the_log)
        with pytest.raises(RuntimeError, match="stopped"):
            PriceRenamer(stored, apply=True).run(CHAIN[:1])
    assert stored.query("SELECT ticker, close FROM sep FINAL ORDER BY ticker").result_rows == [("A", 60.0), ("B", 30.0)]
    _list_company_as(stored, "C")
    first, second = PriceRenamer(stored).run()
    assert (first.status, first.moved, len(first.superseded)) == (APPLIED, [], 1)
    assert (second.status, second.check, second.moved) == (REFUSED, NO_SCALE_FACTOR, [])


@needs_local
@pytest.mark.parametrize("listed_from, split_day, new_lists_it, close", [
    # A became B on 2023-05-01. close is what A's 60.0 becomes; None where the rename is refused.
    (date(2023, 9, 1), OCTOBER, False, 60.0),       # the next A's split
    (date(2023, 9, 1), date(2023, 9, 1), False, 60.0),
    (date(2023, 9, 1), date(2023, 5, 1), False, 30.0),  # the day of the rename: still the company's
    (date(2023, 9, 1), date(2023, 5, 3), False, None),  # nobody else is listed yet: the company's own, dated late?
    (None, OCTOBER, False, None),
    (date(2023, 9, 1), OCTOBER, True, None),        # B lists it too, so it may be the company's
])
def test_a_split_of_the_old_symbol_after_the_rename(stored, listed_from, split_day, new_lists_it, close):
    _store_chain(stored, [])
    stored.command("TRUNCATE TABLE actions")
    stored.command("TRUNCATE TABLE tickers")
    stored.insert("tickers", [["SEP", "42", "B", "2010-01-04", ""]]
                  + ([["SEP", "77", "A", listed_from.isoformat(), ""]] if listed_from else []),
                  column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])
    stored.insert("actions", [[CHAIN[0].date, "tickerchangefrom", "B", "A"]],
                  column_names=["date", "action", "ticker", "contraticker"])
    stored.insert("actions", [[split_day, "split", ticker, 2.0] for ticker in ("A", "B")[:1 + new_lists_it]],
                  column_names=["date", "action", "ticker", "value"])
    [result] = PriceRenamer(stored).run()
    assert (result.status, result.check) == ((REFUSED, NO_SCALE_FACTOR) if close is None else (APPLIED, None))
    assert [b.close for b in result.moved] == ([] if close is None else [close])


def test_symbols_reached_by_two_renames_carry_the_first_ones_splits():
    # A's rows went on to C through B, so a split listed under both A and C may already be in them.
    client = _FakeClient({}, [], [], splits=[("A", MARCH, 2.0), ("C", MARCH, 2.0), ("C", JUNE, 3.0)],
                         applied=[("sep", date(2023, 8, 1), "B", "C"), ("sep", date(2023, 5, 1), "A", "B")])
    renamer = PriceRenamer(client)
    renamer._load_reference()
    onward = Rename(date(2023, 11, 1), "C", "D")
    assert renamer._splits_for("sep", onward, None) == [(MARCH, None), (JUNE, 3.0)]
    assert renamer._splits_for("sfp", onward, None) == [(MARCH, 2.0), (JUNE, 3.0)], "only sep's rows moved"


@pytest.mark.parametrize("unusable", [None, 0.0, -2.0, float("nan")])
def test_a_ratio_that_is_not_usable_leaves_the_days_split_without_one(unusable):
    assert one_split_a_date([(MARCH, 2.0), (JUNE, 4.0), (MARCH, unusable)]) == [(MARCH, None), (JUNE, 4.0)]


def test_rows_rescaled_by_overlap_then_carried_on_without_overlap_take_each_split_once():
    # A -> B in 2019 by overlap, then B -> C in 2023 with no overlap. B split
    # 3:1 on 2019-01-02: after A's rows were stored (2018) but before B's were
    # (2019-09), so B's overlap rows already include it and the overlap factor
    # (1/3) applies it to A's rows. B -> C must not divide by it again.
    a_stored, b_stored = datetime(2018, 6, 1), datetime(2019, 9, 1)
    bars = {
        ("sep", "A"): _bars(_days("2018-01-02", "2018-01-05"), 60.0, closeunadj=60.0, stored=a_stored),
        ("sep", "B"): _bars(_days("2018-01-04", "2018-01-05"), 20.0, closeunadj=60.0, stored=b_stored)
        + _bars(_days("2019-07-01", "2019-07-05"), 20.0, stored=b_stored),
    }
    listings = [("sep", Listing("C", "42", date(2010, 1, 4), None))]
    renames = [Rename(date(2019, 6, 3), "A", "B"), Rename(date(2023, 1, 3), "B", "C")]
    splits = [("B", date(2019, 1, 2), 3.0)]
    first, second = PriceRenamer(_FakeClient(bars, listings, renames, splits)).run()
    assert first.status == APPLIED and first.px_factor == pytest.approx(1 / 3)
    assert first.moved[0].lastupdated == b_stored, "a rescaled row takes the overlap row's stamp"
    assert second.status == APPLIED and second.px_factor == pytest.approx(1.0)
    by_date = {b.date: b for b in second.moved}
    assert by_date[date(2018, 1, 2)].close == pytest.approx(20.0), "60 / 3: the split once"


def test_rows_kept_because_the_loader_wrote_newer_ones_are_a_report_warning():
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0),
            ("sep", "MERCQ"): _bars(_days("2021-09-30", "2021-10-01"), 10.0)}
    client = _FakeClient(bars, [("sep", MERCQ_SECURITY)], [MERC])
    client.newer_dates = [date(2021, 9, 2)]
    results = PriceRenamer(client, apply=True).run()
    assert results[0].kept_newer == [date(2021, 9, 2)]
    assert results[0].summary()["kept_newer"] == ["2021-09-02"]
    text = report(results, applied=True)
    assert "WARNING: 1 old-symbol row(s) in 1 rename(s) were kept" in text
    assert "sep MERC -> MERCQ (2026-11-20): 2021-09-02" in text


def test_a_row_the_loader_wrote_meanwhile_is_not_deleted():
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0),
            ("sep", "MERCQ"): _bars(_days("2021-09-30", "2021-10-01"), 10.0)}
    client = _FakeClient(bars, [("sep", MERCQ_SECURITY)], [MERC])
    client.newer_dates = [date(2021, 9, 2)]  # written under MERC after the backup
    PriceRenamer(client, apply=True).run()
    deleted = _deleted(client, "MERC", _days("2021-09-01", "2021-10-01"))
    assert date(2021, 9, 2) not in deleted
    assert date(2021, 9, 1) in deleted and date(2021, 10, 1) in deleted


def test_date_ranges_never_span_a_date_that_must_stay():
    from sigmarail.price_renames import date_ranges
    days = _days("2021-09-01", "2021-09-30")
    keep = {date(2021, 9, 15)}
    ranges = date_ranges([d for d in days if d not in keep], keep)
    assert ranges == [(date(2021, 9, 1), date(2021, 9, 14)), (date(2021, 9, 16), date(2021, 9, 30))]
    assert date_ranges(days) == [(date(2021, 9, 1), date(2021, 9, 30))]
    assert date_ranges([]) == []


def test_range_statements_stay_under_the_servers_form_field_limits():
    from sigmarail.price_renames import RANGES_PER_STATEMENT, range_statements, _where_ranges
    # A symbol with every other day kept: one range per day, 7,268 of them.
    many = [(date(1997, 12, 31) + timedelta(days=2 * i),) * 2 for i in range(7268)]
    statements = range_statements([("HYB", many), ("MAIR", many[:10])])
    assert sum(len(r) for s in statements for _, r in s) == 7268 + 10
    for statement in statements:
        where, params = _where_ranges(statement)
        assert sum(len(r) for _, r in statement) <= RANGES_PER_STATEMENT
        assert len(params) < 1000, "http_max_fields"
        assert len(where) < 131072, "http_max_field_value_size"


def test_the_old_rows_of_many_renames_are_removed_by_one_delete():
    # Thirty logged-but-not-deleted renames, as a resumed run finds them.
    renames = [Rename(date(2026, 11, 20), f"OLD{i}", f"NEW{i}") for i in range(30)]
    bars = {("sep", r.old): _bars(_days("2000-01-03", "2026-11-19"), 10.0) for r in renames}
    listings = [("sep", Listing(r.new, str(i), date(1997, 12, 31), None)) for i, r in enumerate(renames)]
    applied = [("sep", r.date, r.old, r.new) for r in renames]
    client = _FakeClient(bars, listings, renames, applied=applied)
    client.backup_dates = _days("2000-01-03", "2026-11-19")
    results = PriceRenamer(client, apply=True).run()
    assert {r.status for r in results} == {ALREADY_APPLIED}
    deletes = [w for w in client.writes if w[0] == "command" and w[1] == "DELETE"]
    assert len(deletes) == 1
    assert all(_deleted(client, r.old, client.backup_dates) == client.backup_dates for r in renames)


def test_a_queued_delete_runs_before_a_rename_fills_that_symbol():
    # A -> B is applied and its delete queued; then X -> A (A reused) fills
    # dates under A. A's old rows must be removed before X's rows land there.
    renames = [Rename(date(2006, 1, 3), "A", "B"), Rename(date(2007, 1, 2), "X", "A")]
    bars = {("sep", "A"): _bars(_days("2005-01-03", "2005-01-31"), 10.0),
            ("sep", "X"): _bars(_days("2006-07-03", "2006-07-31"), 20.0)}
    listings = [("sep", Listing("B", "1", date(1997, 12, 31), None)),
                ("sep", Listing("A", "2", date(2006, 6, 1), None))]  # the later company under A
    client = _FakeClient(bars, listings, renames)
    results = PriceRenamer(client, apply=True).run()
    assert [(r.rename.old, r.status) for r in results] == [("A", APPLIED), ("X", APPLIED)]
    deletes = [i for i, w in enumerate(client.writes) if w[0] == "command" and w[1] == "DELETE"]
    fills_of_a = [i for i, w in enumerate(client.writes) if w[0] == "insert" and w[1] == "sep" and w[4][0][0] == "A"]
    assert deletes and fills_of_a
    assert deletes[0] < fills_of_a[0], "A's queued delete runs before X's rows are written under A"


def test_a_read_that_timed_out_is_retried():
    from sigmarail.price_renames import is_retryable_read_error
    assert is_retryable_read_error(RuntimeError("HTTPConnectionPool: Read timed out. (read timeout=300)"))
    assert is_retryable_read_error(RuntimeError("Code: 373. DB::Exception: Session x is locked (SESSION_IS_LOCKED)"))
    assert is_retryable_read_error(TimeoutError("timed out"))
    assert not is_retryable_read_error(RuntimeError("Code: 62. Syntax error"))


# --- #200: deletes waited for by polling, reported as they ran, under the lock --------


def _merc_client():
    bars = {("sep", "MERC"): _bars(_days("2021-09-01", "2021-10-01"), 10.0),
            ("sep", "MERCQ"): _bars(_days("2021-09-30", "2021-10-01"), 10.0)}
    return _FakeClient(bars, [("sep", MERCQ_SECURITY)], [MERC])


def test_a_delete_runs_asynchronously_and_its_own_mutation_is_polled_until_done(monkeypatch):
    import sigmarail.price_renames as pr
    monkeypatch.setattr(pr.ch_deletes, "DELETE_POLL_SECONDS", 0)
    client = _merc_client()
    client.new_mutation_polls = 4  # unfinished for four reads after the submit
    results = PriceRenamer(client, apply=True).run()
    commands = [w for w in client.writes if w[0] == "command"]
    delete_settings = [s for w, s in zip(commands, client.command_settings) if w[1] == "DELETE"]
    assert delete_settings == [{"lightweight_deletes_sync": 0}]
    assert all(m["polls"] == 0 for m in client.mutations), "polled until the DELETE's mutation finished"
    assert results[0].rows_deleted == len(_days("2021-09-01", "2021-10-01"))


def test_a_transient_fail_reason_does_not_abort_a_healthy_delete(monkeypatch):
    import sigmarail.price_renames as pr
    monkeypatch.setattr(pr.ch_deletes, "DELETE_POLL_SECONDS", 0)
    client = _merc_client()
    client.new_mutation_polls = 4
    client.new_mutation_reasons = ["", "Code: 241. MEMORY_LIMIT_EXCEEDED", "", ""]  # one retry, then fine
    results = PriceRenamer(client, apply=True).run()
    assert results[0].rows_deleted == len(_days("2021-09-01", "2021-10-01"))


def test_a_persistent_fail_reason_stops_the_run_and_names_kill_mutation(monkeypatch):
    import sigmarail.price_renames as pr
    monkeypatch.setattr(pr.ch_deletes, "DELETE_POLL_SECONDS", 0)
    monkeypatch.setattr(pr.ch_deletes, "MUTATION_FAIL_SECONDS", 0)
    client = _merc_client()
    client.new_mutation_polls = 10
    client.new_mutation_reasons = ["Code: 241. MEMORY_LIMIT_EXCEEDED"] * 10
    renamer = PriceRenamer(client, apply=True)
    with pytest.raises(RuntimeError, match=r"has failed for 0 s: Code: 241.*KILL MUTATION WHERE"):
        renamer.run()
    assert renamer._pending == [], "the queued delete was taken; the rerun's _finish removes the rows"


def test_an_old_unfinished_delete_is_waited_for_at_the_start_and_unrelated_alters_are_not(monkeypatch):
    import sigmarail.price_renames as pr
    monkeypatch.setattr(pr.ch_deletes, "DELETE_POLL_SECONDS", 0)
    client = _merc_client()
    # An earlier run's DELETE is still running when --apply starts.
    client.mutations = [{"id": "mutation_7.txt", "table": "sep", "polls": 3, "reasons": []}]
    seen = []
    original = PriceRenamer._unfinished_deletes

    def spy(self, table):
        out = original(self, table)
        seen.append(dict(out))
        return out

    monkeypatch.setattr(PriceRenamer, "_unfinished_deletes", spy)
    PriceRenamer(client, apply=True).run()
    assert seen[0] == {"mutation_7.txt": ""}, "the first read, before any work, finds the old DELETE"
    assert client.mutations[0]["polls"] == 0, "and the run waited for it to finish"
    # Only lightweight DELETEs (UPDATE _row_exists = 0) are read.
    import inspect
    assert "position(command, '_row_exists') > 0" in inspect.getsource(pr.ch_deletes.unfinished_deletes)


def test_the_report_counts_rows_the_deletes_removed_and_rows_they_kept():
    client = _merc_client()
    client.newer_dates = [date(2021, 9, 2)]
    results = PriceRenamer(client, apply=True).run()
    results[0].kept_unknown = [date(2021, 9, 3)]  # as if found inside the ranges, not backed up
    text = report(results, applied=True)
    assert f"old rows deleted={len(_days('2021-09-01', '2021-10-01')) - 1} in 1 rename(s)" in text
    assert "kept because the loader wrote a newer row after the backup" in text
    assert "kept because the rename did not back them up" in text
    assert results[0].summary()["rows_deleted"] == len(_days("2021-09-01", "2021-10-01")) - 1


def test_a_queued_delete_that_never_ran_is_reported_as_such():
    result = plan_rename(MERC, "sep", _bars(_days("2021-09-01", "2021-09-30"), 10.0),
                         _bars(_days("2021-09-29", "2021-09-30"), 10.0), MERCQ_SECURITY, [])
    assert result.status == APPLIED and result.rows_deleted is None
    assert "1 rename(s) whose delete did not run" in report([result], applied=True)


def test_apply_holds_the_daily_update_lock(tmp_path, monkeypatch):
    import fcntl
    import sigmarail.price_renames as pr
    lock_file = tmp_path / "update.lock"
    monkeypatch.setenv("SIGMARAIL_UPDATE_LOCK_FILE", str(lock_file))
    assert pr.daily_update_lock_path() == lock_file
    held = lock_file.open("a")
    fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # the daily update (or a flock wrapper)
    try:
        assert pr.hold_daily_update_lock(lock_file) is None
        monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
        monkeypatch.setattr("sigmarail.database.get_client", lambda: pytest.fail("must not connect"))
        assert pr.main(["--apply"]) == 2
    finally:
        held.close()
    mine = pr.hold_daily_update_lock(lock_file)
    assert mine is not None
    mine.close()


def test_the_lock_path_follows_the_daily_update_script(monkeypatch, tmp_path):
    import sigmarail.price_renames as pr
    monkeypatch.delenv("SIGMARAIL_UPDATE_LOCK_FILE", raising=False)
    monkeypatch.setenv("SIGMARAIL_LOG_DIR", str(tmp_path))
    assert pr.daily_update_lock_path() == tmp_path / ".sigmarail-daily-update.lock"


def test_apply_refuses_without_the_production_lock_path(monkeypatch, tmp_path):
    import sigmarail.price_renames as pr
    monkeypatch.delenv("SIGMARAIL_UPDATE_LOCK_FILE", raising=False)
    monkeypatch.delenv("SIGMARAIL_LOG_DIR", raising=False)
    # No variable, and the checkout's logs/ lock does not exist: no lock to take.
    monkeypatch.setattr(pr, "__file__", str(tmp_path / "src" / "sigmarail" / "price_renames.py"))
    assert pr.daily_update_lock_path() is None
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    monkeypatch.setattr("sigmarail.database.get_client", lambda: pytest.fail("must not connect"))
    assert pr.main(["--apply"]) == 2
    # The checkout's lock counts once a daily update run from it has made it.
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / ".sigmarail-daily-update.lock").touch()
    assert pr.daily_update_lock_path() == tmp_path / "logs" / ".sigmarail-daily-update.lock"


def test_a_row_newer_than_its_own_dates_backup_is_kept_even_if_older_than_the_newest_backup():
    # 2021-09-02's backed-up copy is older than the rename's newest backed-up
    # row. The stored row there (stamp BACKUP_STAMP) was written after that
    # date's copy, so it stays; one stamp per rename would have deleted it.
    client = _merc_client()
    client.backup_stamps = {date(2021, 9, 2): BACKUP_STAMP - 10}
    results = PriceRenamer(client, apply=True).run()
    assert results[0].kept_newer == [date(2021, 9, 2)]
    assert date(2021, 9, 2) not in _deleted(client, "MERC", _days("2021-09-01", "2021-10-01"))


# --- renames ACTIONS doesn't list, found by the permaticker TICKERS gives both symbols --------------

SENT_OLD, SENT_NEW = datetime(2023, 6, 30, 12), datetime(2023, 7, 3, 12)
OLD_CLOSES = {date(2023, 6, 28): 50.0, date(2023, 6, 29): 60.0, date(2023, 6, 30): 61.0}
NEW_CLOSES = {date(2023, 6, 29): 120.0, date(2023, 6, 30): 122.0, date(2023, 7, 3): 124.0}
SHARED = Rename(date(2023, 7, 3), "OLD", "NEW")


def _put_bars(client, ticker, closes, sent, *, ratio=1.0):
    """Bars whose traded price is ``ratio`` of the close."""
    client.insert("sep", [[ticker, day, c, c, c, c, 100.0, c, c * ratio, sent] for day, c in closes.items()],
                  column_names=["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj",
                                "lastupdated"])


def _put_tickers(client, *rows):
    client.command("TRUNCATE TABLE tickers")
    client.insert("tickers", [list(r) for r in rows],
                  column_names=["table", "permaticker", "ticker", "firstpricedate", "lastpricedate"])
    ticker_gate.write_gate(client)


def _put_actions(client, *rows):
    client.insert("actions", [[date.fromisoformat(day), *rest] for day, *rest in rows],
                  column_names=["date", "action", "ticker", "contraticker"])


NEW_LISTED = ("stocks", "42", "NEW", "2010-01-04", "")
OLD_LISTED = ("fundamentals", "42", "OLD", "2010-01-04", "")


@pytest.fixture
def unlisted(stored):
    """Company 42 went from OLD to NEW, with a 1-for-2 reverse split, on 2023-07-03. ACTIONS lists only the split."""
    for table in ("price_history_backup", "price_rename_log"):
        stored.command(f"DROP TABLE IF EXISTS {table}")
    for table in ("sep", "sfp", "actions"):
        stored.command(f"TRUNCATE TABLE {table}")
    _put_bars(stored, "OLD", OLD_CLOSES, SENT_OLD)
    _put_bars(stored, "NEW", NEW_CLOSES, SENT_NEW, ratio=0.5)
    _put_tickers(stored, NEW_LISTED, OLD_LISTED)
    stored.insert("actions", [[date(2023, 7, 3), "split", "OLD", 0.5]],
                  column_names=["date", "action", "ticker", "value"])
    return stored


def _closes(client):
    return client.query("SELECT ticker, date, close FROM sep FINAL ORDER BY ticker, date").result_rows


@needs_local
def test_a_rename_only_tickers_shows_moves_once_and_logs_the_permaticker(unlisted):
    before = _closes(unlisted)
    [plan] = PriceRenamer(unlisted).run(only={("OLD", "NEW")})
    assert (plan.rename, plan.status) == (SHARED, APPLIED)
    assert [(b.date, b.close, b.closeunadj) for b in plan.moved] == [(date(2023, 6, 28), 100.0, 50.0)]
    assert [b.date for b in plan.superseded] == [date(2023, 6, 29), date(2023, 6, 30)]
    assert _closes(unlisted) == before, "a dry run writes nothing"

    [done] = PriceRenamer(unlisted, apply=True).run(only={("OLD", "NEW")})
    assert (done.status, done.rows_deleted) == (APPLIED, 3)
    assert _closes(unlisted) == [("NEW", date(2023, 6, 28), 100.0), *(("NEW", d, c) for d, c in NEW_CLOSES.items())]
    assert unlisted.query("SELECT ticker, date, close, reason FROM price_history_backup ORDER BY date").result_rows == [
        ("OLD", date(2023, 6, 28), 50.0, "moved"), ("OLD", date(2023, 6, 29), 60.0, "superseded"),
        ("OLD", date(2023, 6, 30), 61.0, "superseded")]
    [(day, evidence)] = unlisted.query("SELECT rename_date, actions_row FROM price_rename_log").result_rows
    assert day == date(2023, 7, 3)
    assert json.loads(evidence) == {"date": "2023-07-03", "evidence": "shared_permaticker", "permaticker": "42",
                                    "ticker": "NEW", "contraticker": "OLD"}

    # The next TICKERS load gives every label the new symbol. The log still has the rename.
    _put_tickers(unlisted, NEW_LISTED, ("fundamentals", "42", "NEW", "2010-01-04", ""))
    [known] = PriceRenamer(unlisted).distinct_renames()
    assert (known, known.permaticker) == (SHARED, "42")
    assert [r.status for r in PriceRenamer(unlisted, apply=True).run() if r.status != ALREADY_APPLIED] == []
    assert unlisted.query("SELECT count() FROM price_history_backup").result_rows == [(3,)]


@needs_local
@pytest.mark.parametrize("tickers, actions", [
    ([("stocks", "42", "NEW", "2010-01-04", ""), ("holdings_investor", "42", "OLD", "", "")], []),
    ([("stocks", "42", "NEW", "2010-01-04", ""), ("fundamentals", "43", "OLD", "2010-01-04", "")], []),
    ([("stocks", "42", "NEW", "2010-01-04", ""), ("funds", "42", "NEW2", "2010-01-04", ""), OLD_LISTED], []),
    ([NEW_LISTED, OLD_LISTED], [("2020-01-02", "tickerchangefrom", "OLD", "NEW")]),
], ids=["an investor's code", "two permatickers", "two current symbols", "ACTIONS has the opposite rename"])
def test_other_pairs_of_symbols_are_no_unlisted_rename(unlisted, tickers, actions):
    _put_tickers(unlisted, *tickers)
    _put_actions(unlisted, *actions)
    assert price_renames.shared_permaticker_renames(PriceRenamer(unlisted)._query) == []


@needs_local
def test_an_unlisted_rename_needs_an_admitted_symbol_and_a_session_after_the_old_one(unlisted):
    read = PriceRenamer(unlisted)._query
    unlisted.command("TRUNCATE TABLE admitted_tickers")
    assert price_renames.shared_permaticker_renames(read) == []
    ticker_gate.write_gate(unlisted)
    assert price_renames.shared_permaticker_renames(read) == [SHARED]
    _put_bars(unlisted, "OLD", {date(2023, 7, 3): 62.0}, SENT_NEW)
    assert price_renames.shared_permaticker_renames(read) == [], "OLD still trades on the last stored session"
    unlisted.command("DELETE FROM sep WHERE ticker = 'OLD' AND date = '2023-07-03'")
    assert price_renames.shared_permaticker_renames(read) == [SHARED]
    no_gate = RenameTables(admitted="not_created")
    assert price_renames.shared_permaticker_renames(read, no_gate) == [], "no symbol is known to be admitted"


@needs_local
def test_a_rename_actions_lists_keeps_its_own_date_and_evidence(unlisted):
    _put_actions(unlisted, ("2023-07-01", "tickerchangefrom", "NEW", "OLD"))
    [rename] = PriceRenamer(unlisted).distinct_renames()
    assert (rename, rename.permaticker) == (Rename(date(2023, 7, 1), "OLD", "NEW"), "")


def _sent_early(client):
    _put_bars(client, "NEW", {date(2023, 6, 27): 98.0}, datetime(2023, 6, 29, 12), ratio=0.5)


def _another_price(client):
    _put_bars(client, "NEW", {date(2023, 6, 30): 122.0}, datetime(2023, 7, 4, 12), ratio=0.45)


def _no_shared_day(client):
    client.command("DELETE FROM sep WHERE ticker = 'NEW' AND date < '2023-07-03'")


@needs_local
@pytest.mark.parametrize("change, check, said", [
    (_another_price, CLOSEUNADJ_MISMATCH, "2023-06-30"),
    (_no_shared_day, NO_SHARED_DAY, "no day has a row under both OLD and NEW"),
    (_sent_early, UNLISTED_UNSETTLED, "NEW has rows sent on 2023-06-29, before OLD stopped on 2023-06-30"),
    (lambda c: _put_actions(c, ("2015-03-02", "tickerchangefrom", "ELSE", "OLD")), UNLISTED_UNSETTLED,
     "ACTIONS has OLD changing hands on 2015-03-02, after NEW's first price date 2010-01-04"),
    (lambda c: _put_tickers(c, NEW_LISTED, OLD_LISTED, ("insiders", "77", "OLD", "2012-01-03", "2016-01-04")),
     UNLISTED_UNSETTLED, "TICKERS also lists OLD under permaticker 77 since 2010-01-04"),
    (lambda c: _put_tickers(c, ("stocks", "42", "NEW", "", ""), OLD_LISTED), UNLISTED_UNSETTLED,
     "TICKERS has no first price date for NEW"),
], ids=["prices differ", "no shared day", "new sent early", "ACTIONS shows another holder", "another company",
        "no first price"])
def test_an_unlisted_rename_the_evidence_cannot_settle_moves_nothing(unlisted, change, check, said):
    change(unlisted)
    before = _closes(unlisted)
    [result] = PriceRenamer(unlisted, apply=True).run(only={("OLD", "NEW")})
    assert (result.rename, result.status, result.check, result.moved) == (SHARED, REFUSED, check, [])
    assert said in result.detail
    assert _closes(unlisted) == before


@needs_local
@pytest.mark.parametrize("sent, status, check", [
    (datetime(2014, 6, 2, 12), REFUSED, OWNER_UNPROVEN),   # another company still held OLD, so the row can be its own
    (datetime(2016, 6, 1, 12), NEEDS_NAMING, None),             # sent once only company 42 held OLD
])
def test_rows_from_before_the_company_took_the_old_symbol_move_only_when_sent_since(unlisted, sent, status, check):
    """Another company gave OLD up before 42's first price; 42 took OLD from FIRST on 2016-01-04."""
    _put_actions(unlisted, ("2009-05-08", "tickerchangefrom", "ENDED", "OLD"),
                 ("2016-01-04", "tickerchangefrom", "OLD", "FIRST"), ("2016-01-04", "tickerchangeto", "OLD", "OLD"))
    _put_bars(unlisted, "OLD", {date(2014, 6, 2): 40.0}, sent)
    [result] = [r for r in PriceRenamer(unlisted).run() if r.rename.old == "OLD" and r.rename.new == "NEW"]
    assert (result.status, result.check) == (status, check)
    assert [(b.date, b.close) for b in result.moved] == (
        [(date(2014, 6, 2), 80.0), (date(2023, 6, 28), 100.0)] if status == NEEDS_NAMING else [])


@needs_local
def test_a_run_can_be_kept_to_named_renames(unlisted):
    _put_actions(unlisted, ("2023-07-03", "tickerchangefrom", "Y", "X"))
    _put_bars(unlisted, "X", {date(2023, 6, 28): 5.0}, SENT_OLD)
    assert [r.rename.old for r in PriceRenamer(unlisted).run()] == ["X", "OLD"]
    assert [r.rename.old for r in PriceRenamer(unlisted).run(only={("OLD", "NEW")})] == ["OLD"]
    with pytest.raises(NamedRenameError, match="No rename is known for NEW:OLD"):
        PriceRenamer(unlisted).run(only={("OLD", "NEW"), ("NEW", "OLD")})


SIX = [("CPAC", "CPACY"), ("PULM", "MTXL"), ("HOWL", "AMBX"), ("BRAG", "BRGGF"), ("HTCO", "HTI"), ("SIXTH", "SIX")]


@pytest.fixture
def six_and_an_event(unlisted):
    """Six companies only TICKERS shows as renamed, and X -> Y, which ACTIONS lists, all on 2023-07-03."""
    for table in ("sep", "actions"):
        unlisted.command(f"TRUNCATE TABLE {table}")
    listed = [("stocks", "99", "Y", "2010-01-04", "")]
    for number, (old, new) in enumerate(SIX):
        listed += [("stocks", str(number), new, "2010-01-04", ""), ("fundamentals", str(number), old, "2010-01-04", "")]
    _put_tickers(unlisted, *listed)
    _put_actions(unlisted, ("2023-07-03", "tickerchangefrom", "Y", "X"))
    for old, new in [*SIX, ("X", "Y")]:
        _put_bars(unlisted, old, {date(2023, 6, 28): 50.0, date(2023, 6, 29): 60.0, date(2023, 6, 30): 61.0}, SENT_OLD)
        _put_bars(unlisted, new, {date(2023, 6, 29): 60.0, date(2023, 6, 30): 61.0, date(2023, 7, 3): 62.0}, SENT_NEW)
    return unlisted


def _held(client):
    """Each symbol's number of stored rows."""
    return dict(client.query("SELECT ticker, count() FROM sep FINAL GROUP BY ticker").result_rows)


UNMOVED = {symbol: 3 for pair in SIX for symbol in pair}
SIX_UNNAMED = {pair: (NEEDS_NAMING, 1, 2) for pair in SIX}


def _by_pair(results):
    return {(r.rename.old, r.rename.new): (r.status, len(r.moved), len(r.superseded)) for r in results}


@needs_local
@pytest.mark.parametrize("today", [date(2023, 7, 10), date(2026, 12, 31)], ids=["the week after", "years after"])
def test_the_load_moves_the_renames_of_actions_and_only_reports_the_unlisted_ones(
        six_and_an_event, today, tmp_path, capsys):
    def no_download(*_, **__):
        raise AssertionError("every new symbol has rows from before its rename")

    loader = SimpleNamespace(client=six_and_an_event, data_dir=tmp_path, check_prices=False, download_data=no_download,
                             price_reports=[])
    results = load.apply_new_renames(loader, apply=True, today=today)
    recent = today.year == 2023  # the load looks back 30 days for the renames ACTIONS lists
    assert _by_pair(results) == {**({("X", "Y"): (APPLIED, 1, 2)} if recent else {}), **SIX_UNNAMED}
    assert _held(six_and_an_event) == {**UNMOVED, **({"Y": 4} if recent else {"X": 3, "Y": 3})}
    said = capsys.readouterr().out.splitlines()
    assert said[0].endswith("; not in ACTIONS, so left for a hand run 6 (rows to move 6, old rows to remove 18)")
    assert ("Not moved, because ACTIONS doesn't list the rename and only TICKERS shows it: 6. Check each one, then move "
            "it with sigmarail-price-renames --renames OLD:NEW --apply") in said
    for number, (old, new) in enumerate(SIX):
        assert (f"  sep {old} -> {new} (2023-07-03), permaticker {number}: "
                "would move 1 row(s) and remove 2 superseded") in said


@needs_local
def test_a_hand_run_moves_only_the_unlisted_renames_it_names(six_and_an_event):
    assert _by_pair(PriceRenamer(six_and_an_event).run()) == {("X", "Y"): (APPLIED, 1, 2), **SIX_UNNAMED}
    everything = PriceRenamer(six_and_an_event, apply=True).run()
    assert _by_pair(everything) == {("X", "Y"): (APPLIED, 1, 2), **SIX_UNNAMED}
    assert _held(six_and_an_event) == {**UNMOVED, "Y": 4}
    [one] = PriceRenamer(six_and_an_event, apply=True).run(tickers={"SIXTH"})
    assert (one.rename.new, one.status) == ("SIX", NEEDS_NAMING)

    five = PriceRenamer(six_and_an_event, apply=True).run(only=set(SIX[:5]))
    assert _by_pair(five) == {pair: (APPLIED, 1, 2) for pair in SIX[:5]}
    assert _held(six_and_an_event) == {"SIXTH": 3, "SIX": 3, "Y": 4, **{new: 4 for _, new in SIX[:5]}}


@needs_local
def test_rows_a_stopped_hand_run_left_are_reported_and_not_removed(unlisted):
    PriceRenamer(unlisted, apply=True).run(only={("OLD", "NEW")})
    _put_bars(unlisted, "OLD", OLD_CLOSES, SENT_OLD)  # logged, and its old rows are still stored
    [result] = PriceRenamer(unlisted, apply=True).run()
    assert (result.status, result.detail) == (NEEDS_NAMING, "3 backed-up row(s) still stored under OLD")
    assert _held(unlisted) == {"OLD": 3, "NEW": 4}
    [done] = PriceRenamer(unlisted, apply=True).run(only={("OLD", "NEW")})
    assert (done.status, done.rows_deleted) == (ALREADY_APPLIED, 3)
    assert _held(unlisted) == {"NEW": 4}


@needs_local
def test_a_named_rename_waits_for_the_one_before_it(stored):
    _store_chain(stored, [])
    with pytest.raises(NamedRenameError, match="B:C must follow A:B, which still has rows to move. Name both"):
        PriceRenamer(stored).run(only={("B", "C")})
    assert [r.rename.old for r in PriceRenamer(stored).run(only={("A", "B"), ("B", "C")})] == ["A", "B"]


@needs_local
def test_a_refused_rename_holds_back_no_named_one(stored):
    _store_chain(stored, [("B", MARCH, 2.0)])  # only the new symbol lists the split: A:B is refused
    [refused] = PriceRenamer(stored).run(only={("A", "B")})
    assert (refused.rename.old, refused.status) == ("A", REFUSED)
    assert PriceRenamer(stored).run(only={("B", "C")}) == []  # B has no rows, and nothing waits


def test_named_renames_are_written_old_colon_new(monkeypatch, capsys):
    assert named_pairs(["a:b,C:D", "E:F"]) == {("A", "B"), ("C", "D"), ("E", "F")}
    assert named_pairs(None) == set()
    for text in ("A", "A:", ":B", "A:A", "A:B:C"):
        with pytest.raises(NamedRenameError, match="Write it as OLD:NEW"):
            named_pairs([text])
    monkeypatch.setattr("sigmarail.config.process_shared_args", lambda args: None)
    monkeypatch.setattr("sigmarail.database.get_client", lambda: pytest.fail("must not connect"))
    assert price_renames.main(["--renames", "A-B"]) == 2
    assert capsys.readouterr().err == "No row was moved. A-B doesn't name a rename. Write it as OLD:NEW.\n"
