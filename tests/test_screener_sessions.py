"""Readers that pick their own sessions wait for the component tables a query reads (#1682)."""

from __future__ import annotations

import shutil
import subprocess
from datetime import date
from types import SimpleNamespace

import pytest
from sigmarail_spec.lang import parse_query
from sigmarail_spec.lang.screener import use_screener_components

from sigmarail import screen_store, universe_v3_results, v3_capture
from sigmarail.screener_sessions import unloaded_sessions

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

PRESENT, CORE, SPLIT, RATINGS = (
    "screener_price_tech_daily", "screener_core_daily", "screener_split_prices_daily", "screener_ratings_daily")
#: Tue Jan 2 .. Fri Jan 5, 2024.
D1, D2, D3, D4 = DAYS = [date(2024, 1, d) for d in (2, 3, 4, 5)]


class _Warehouse:
    """A client that runs each statement on real ClickHouse, over tables holding the given sessions."""

    def __init__(self, deleted: tuple[str, date] | None = None, **held: list[date]):
        self.held = {PRESENT: DAYS, CORE: DAYS, SPLIT: DAYS, RATINGS: DAYS, **held}
        self.deleted, self.read = deleted, []

    def query(self, sql, parameters=None, settings=None):
        self.read.append(sql)
        script = ""
        for table, days in self.held.items():
            script += (f"CREATE TABLE {table} (ticker String, date Date, lastupdated DateTime, is_deleted UInt8) "
                       "ENGINE = ReplacingMergeTree(lastupdated, is_deleted) ORDER BY (ticker, date);"
                       f"SYSTEM STOP MERGES {table};")
            script += "".join(f"INSERT INTO {table} VALUES ('AAA', '{d}', '2024-02-01 00:00:00', 0);" for d in days)
        if self.deleted:
            script += "INSERT INTO {} VALUES ('AAA', '{}', '2024-02-02 00:00:00', 1);".format(*self.deleted)
        for name, value in (parameters or {}).items():
            sql = sql.replace(f"%({name})s", f"'{value}'")
        args = [f"--param_{k}={v}" for k, v in (parameters or {}).items()]
        done = subprocess.run(["clickhouse", "local", "--multiquery", *args, "--query", f"{script} {sql} FORMAT TSV"],
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert done.returncode == 0, done.stderr
        return SimpleNamespace(result_rows=[tuple(None if v == "\\N" else date.fromisoformat(v) for v in line.split("\t"))
                                            for line in done.stdout.splitlines()])

    def run(self, sql, params):
        return self.query(sql, parameters=params).result_rows

    def close(self):
        pass


def ref(field):
    return {"type": "ref", "ns": "row", "field": field}


def _query(where_field="rs_rating", **extra) -> dict:
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker"), **extra},
            "where": {"type": "gt", "left": ref(where_field), "right": {"type": "lit", "value": 1}}}


CORE_ONLY, WITH_PRICES = _query(), _query("close")
WITH_RATING = _query("dividend_rating")
LOOK_BACK = _query(before={"type": "lag", "of": ref("rs_rating"), "sessions": {"type": "lit", "value": 1}})


def _document(query: dict) -> dict:
    return {"universe": {"query": query}}


# --- the sessions a query can be answered on ----------------------------------------------------


@pytest.mark.parametrize("query, held, expected", [
    (CORE_ONLY, {}, {}),
    (CORE_ONLY, {CORE: DAYS[:3]}, {D4: (CORE, D4)}),
    (CORE_ONLY, {SPLIT: DAYS[:3]}, {}),
    (WITH_PRICES, {SPLIT: [D1, D3]}, {D2: (SPLIT, D2), D4: (SPLIT, D4)}),
    (WITH_RATING, {RATINGS: DAYS[:3]}, {}),
    (LOOK_BACK, {CORE: [D1, D3, D4]}, {D2: (CORE, D2), D3: (CORE, D2), D4: (CORE, D2)}),
], ids=["all held", "main table late", "unread table late", "price table gaps", "sibling late", "look-back gap"])
def test_a_session_a_needed_table_lacks_is_named(query, held, expected):
    with use_screener_components(True):
        assert unloaded_sessions(parse_query(query), DAYS, _Warehouse(**held).run) == expected


def test_a_session_whose_rows_are_all_marked_deleted_is_lacking():
    with use_screener_components(True):
        warehouse = _Warehouse(deleted=(SPLIT, D4))
        assert unloaded_sessions(parse_query(WITH_PRICES), DAYS, warehouse.run) == {D4: (SPLIT, D4)}


def test_nothing_is_read_while_the_one_table_answers():
    warehouse = _Warehouse(**{CORE: []})
    with use_screener_components(False):
        assert unloaded_sessions(parse_query(WITH_PRICES), DAYS, warehouse.run) == {} and warehouse.read == []


# --- the Universe views -------------------------------------------------------------------------


def _members_on(monkeypatch, warehouse, as_of="2024-01-05"):
    monkeypatch.setattr(universe_v3_results, "execute_universe_query",
                        lambda query, session, params, client: {"rows": [{"ticker": session}], "sql_hash": "x"})
    monkeypatch.setattr(universe_v3_results, "sector_summary", lambda query, session, params, client: session)
    return universe_v3_results.universe_members(_document(CORE_ONLY), as_of, client=warehouse)


def test_members_are_of_the_last_session_every_needed_table_holds(monkeypatch):
    late = {CORE: DAYS[:2]}
    with use_screener_components(False):
        assert _members_on(monkeypatch, _Warehouse(**late))["as_of"] == "2024-01-05"
    with use_screener_components(True):
        assert _members_on(monkeypatch, _Warehouse())["as_of"] == "2024-01-05"
        answer = _members_on(monkeypatch, _Warehouse(**late))
        assert (answer["as_of"], answer["rows"], answer["sectors"]) == ("2024-01-03", [{"ticker": "2024-01-03"}], "2024-01-03")
        assert _members_on(monkeypatch, _Warehouse(**{CORE: []}))["as_of"] is None


def test_the_member_history_leaves_out_a_session_a_needed_table_lacks(monkeypatch):
    monkeypatch.setattr(universe_v3_results, "sector_counts", lambda query, d, params, client: [("Tech", 2)])
    with use_screener_components(True):
        history = universe_v3_results.universe_history(
            _document(CORE_ONLY), "2024-01-02", "2024-01-05", client=_Warehouse(**{CORE: DAYS[:3]}),
            client_factory=lambda: _Warehouse())
    assert history["dates"] == ["2024-01-02", "2024-01-03", "2024-01-04"] and history["member_counts"] == [2, 2, 2]


# --- a backtest's captured members --------------------------------------------------------------


def test_a_run_is_refused_when_a_decision_date_is_not_loaded(monkeypatch):
    from tests.test_v3_capture import liquidity_document

    document = liquidity_document()  # filters on adv20_dollar, which the main table holds
    with use_screener_components(True), pytest.raises(RuntimeError, match="2024-01-04 is not fully loaded yet"):
        v3_capture.build_capture(document, {}, start="2024-01-03", end="2024-01-05", client=_Warehouse(**{CORE: DAYS[:2]}))


# --- stored screens -----------------------------------------------------------------------------


class _Store(screen_store.ScreenStore):
    """A store whose registry is in memory; a write to any other table is recorded."""

    def __init__(self, warehouse, query, first, last, sql=None):
        super().__init__(warehouse)
        mask = screen_store.screen_mask(query)
        self.row = screen_store.Registered(screen_store.screen_hash(mask), mask, sql or screen_store.sql_hash(mask),
                                           first, last, ("screen:1",), (), None)
        self.writes = []

    def registered(self):
        return [self.row]

    def _write(self, r, *, grain="ticker"):
        self.writes.append(("span", r.first_session, r.last_session))
        self.row = r

    def _delete(self, table, span):
        self.writes.append(("delete", table))


@pytest.mark.parametrize("query, held, table", [
    (CORE_ONLY, {CORE: DAYS[:3]}, CORE), (WITH_PRICES, {SPLIT: DAYS[:3]}, SPLIT)], ids=["main table", "price table"])
@pytest.mark.parametrize("span, sql", [((D1, D2), None), ((None, None), None), ((D1, D3), "compiled for the one table")],
                         ids=["next sessions", "backfill", "statement changed"])
def test_a_stored_screen_waits_for_a_needed_table_and_keeps_its_rows(query, held, table, span, sql):
    with use_screener_components(True):
        store = _Store(_Warehouse(**held), query, *span, sql=sql)
        before = store.row
        assert store.refresh() == {before.screen_hash: f"waits: {table} has no rows for 2024-01-05"}
    assert store.writes == [] and store.row == before


def test_a_direct_rebuild_is_refused_before_anything_is_deleted():
    with use_screener_components(True):
        store = _Store(_Warehouse(**{CORE: [D1, D2, D4]}), CORE_ONLY, D1, D2)
        with pytest.raises(screen_store.SessionNotLoaded, match="screener_core_daily has no rows for 2024-01-04"):
            store.rebuild(store.row.screen_hash, D4, D4)  # widened to start on Jan 4
    assert store.writes == []
