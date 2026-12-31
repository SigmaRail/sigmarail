"""Forward returns and stage analysis no longer follow another stock's dividend, on a real ClickHouse (#1682).

A dividend restates ``closeadj`` on every earlier session of its stock. Both tables read that column by
date, so it made every stock's pieces stale. The held forward-returns view and the one-line switch
written in 83-schema-stage_analysis.sql are run here as they will be once they are switched on.
"""
from __future__ import annotations

import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from sigmarail import lineage, populate
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import discover_transform_specs, parse_transform, view_call
from tests.support.clickhouse_server import own_database, private_server
from tests.support.lineage_work import create_lineage_work, work_params

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs the clickhouse binary")

SQL = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql"
HELD = SQL / "operations" / "forward_returns_by_stock_1682.sql"
STAGE = SQL / "schema" / "83-schema-stage_analysis.sql"
FORWARD = "screener_forward_returns_daily"
TODAY = date(2025, 1, 31)
#: 23 sessions in a row, so the first two have a 21-session forward return.
DAYS = [date(2025, 1, 1) + timedelta(days=n) for n in range(23)]
STAMP = "2025-01-24 18:00:00"
TABLES = ("daily_total_return", "screener_core_daily", "screener_split_prices_daily", "screener_price_tech_daily",
          FORWARD, "daily_metrics", "stage_analysis")
KEYED_BY_PERMATICKER = ("daily_total_return", "screener_core_daily", "screener_split_prices_daily")


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as http_port:
        yield http_port


@pytest.fixture
def db(port, tmp_path, monkeypatch):
    with own_database(port, f"by_stock_{tmp_path.name.replace('-', '_')}"[:60]) as client:
        create_lineage_work(client)
        ddl = {m[1]: s for path in (SQL / "schema").glob("*.sql") for s in split_sql_statements(path.read_text())
               if (m := re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (\w+)", s))}
        for table in ("build_state", *TABLES):
            client.command(ddl[table])
        monkeypatch.setattr(populate, "get_client", lambda: client)
        yield client


def _insert(client, table: str, rows: list[dict], stamp: str = STAMP, build_id: int = 0) -> None:
    rows = [{**row, "lastupdated": stamp, "build_id": build_id} for row in rows]
    if table in KEYED_BY_PERMATICKER:
        rows = [{"permaticker": f"P-{row['ticker']}", **row} for row in rows]
    values = ", ".join("(" + ", ".join("NULL" if v is None else repr(str(v)) if isinstance(v, (date, str)) else str(v)
                                       for v in row.values()) + ")" for row in rows)
    client.command(f"INSERT INTO {table} ({', '.join(rows[0])}) VALUES {values}")


def _present() -> object:
    return next(s for s in discover_transform_specs() if s.target == FORWARD)


def _held() -> object:
    return parse_transform(HELD.read_text())


def _stage(switched: bool) -> object:
    """The stage analysis transform, with the switch that 83-schema-stage_analysis.sql describes made."""
    spec = parse_transform(STAGE.read_text())
    if switched:
        reads = spec.config["reads"]
        reads["daily_metrics"] = reads["daily_metrics"]["columns"]
    return spec


def _prices(client, ticker: str, closeadj: float, days=DAYS, stamp: str = STAMP) -> None:
    """A stock's adjusted close in each table that holds it."""
    keys = [{"ticker": ticker, "date": day} for day in days]
    for table in ("screener_price_tech_daily", "daily_metrics"):
        _insert(client, table, [{**k, "close": 50.0, "closeadj": closeadj} for k in keys], stamp)
    _insert(client, "daily_total_return", [{**k, "closeadj": closeadj, "total_return_5d": 0.0, "total_return_1m": 0.0}
                                           for k in keys], stamp)


def _by_id(row: dict) -> dict:
    """``row`` with its stock's ID, the key of the two price tables."""
    return {"permaticker": f"ID-{row['ticker']}", **row}


def _stock(client, ticker: str) -> None:
    """A stock with a price of 50 on every day and no event."""
    _prices(client, ticker, 50.0)
    keys = [{"ticker": ticker, "date": day} for day in DAYS]
    _insert(client, "screener_core_daily", [_by_id(k) for k in keys])
    _insert(client, "screener_split_prices_daily", [{**_by_id(k), "close": 50.0} for k in keys])


def _driver(client, spec, build_id: int = 1, **options) -> lineage.Driver:
    pop = populate.DataPopulator()
    pop.client, pop.build_id = client, build_id
    pop.allowed_transform_targets = {spec.target}
    pop._get_transform_specs = lambda *args, **kwargs: [spec]
    pop.fingerprint_sources(today=TODAY)
    return lineage.Driver(pop, [spec], [spec], TODAY, TODAY, bodies={spec.view_name: spec.body},
                          log=lambda line: None, **options)


def _stale(client, spec) -> set:
    driver = _driver(client, spec)
    return {row[0] for node in driver.nodes for row in lineage.query_staleness(client, node, driver._inputs(node))}


def _record(client, spec) -> None:
    """Record the stored rows of run 1 as built from the sources as they are."""
    _driver(client, spec, record_only=True).run(manual=(DAYS[0], TODAY, None))
    assert _stale(client, spec) == set()


# --- the values ------------------------------------------------------------------------------


def test_forward_returns_are_the_exact_returns_of_later_sessions(db):
    keys = {t: [{"ticker": t, "date": day} for day in DAYS] for t in ("AAA", "BBB", "NEW")}
    for ticker, close in (("AAA", 50.0), ("BBB", 20.0), ("NEW", 5.0)):
        _insert(db, "screener_core_daily", [_by_id(k) for k in keys[ticker]])
        # NEW was renamed, and its split prices still carry the old ticker: its ID finds them.
        named = "WAS" if ticker == "NEW" else ticker
        _insert(db, "screener_split_prices_daily", [{**_by_id(k), "ticker": named, "close": close}
                                                    for k in keys[ticker]])
    # The return of each session, by its place; NULL is an event with no known value. NEW has no rows.
    five = {"AAA": {5: 0.1, 6: None, 22: 0.25}, "BBB": {5: 0.3, 6: 0.5, 22: 0.75}}
    month = {"AAA": {21: 0.2, 22: 0.1}, "BBB": {21: 0.6, 22: None}}
    for ticker in five:
        _insert(db, "daily_total_return", [
            {**k, "total_return_5d": five[ticker].get(n, 0.0), "total_return_1m": month[ticker].get(n, 0.0)}
            for n, k in enumerate(keys[ticker])])
    spec = _held()
    for statement in split_sql_statements(HELD.read_text()):
        db.command(statement)

    params = {"chunk_start_date": "2025-01-01", "chunk_end_date": "2025-01-31",
              **work_params(db, ["AAA", "NEW"], DAYS[0], TODAY)}
    rows = db.query(
        "SELECT ticker, date, close, round(fwd_ret_5d, 4), round(fwd_ret_21d, 4), round(ew_universe_ret_5d, 4), "
        f"round(ew_universe_ret_21d, 4) FROM {view_call(spec, params)} ORDER BY ticker, date").result_rows

    assert len(rows) == 46
    got = {(r[0], DAYS.index(r[1])): tuple(None if v is None else round(v, 4) for v in r[2:]) for r in rows}
    # The averages count BBB, which the chunk doesn't write, and leave NULL out.
    assert got["AAA", 0] == (50.0, 0.1, 0.2, 0.2, 0.4)
    assert got["AAA", 1] == (50.0, None, 0.1, 0.5, 0.1)
    assert got["AAA", 2] == (50.0, 0.0, None, 0.0, None)     # 21 sessions later is past the last row
    assert got["AAA", 17] == (50.0, 0.25, None, 0.5, None)
    assert got["AAA", 18] == (50.0, None, None, None, None)  # and now so is 5 sessions later
    assert got["NEW", 0] == (5.0, None, None, 0.2, 0.4)


def test_forward_returns_do_not_depend_on_where_the_chunk_ends(db):
    _stock(db, "AAA")
    _insert(db, "daily_total_return", [{"ticker": "AAA", "date": DAYS[21], "total_return_5d": 0.5,
                                        "total_return_1m": 0.7}], "2025-01-25 18:00:00")
    for statement in split_sql_statements(HELD.read_text()):
        db.command(statement)

    params = {"chunk_start_date": "2025-01-01", "chunk_end_date": "2025-01-01",
              **work_params(db, ["AAA"], DAYS[0], TODAY)}
    rows = db.query(f"SELECT date, round(fwd_ret_21d, 4) FROM {view_call(_held(), params)}").result_rows

    assert [(day, round(value, 4)) for day, value in rows] == [(DAYS[0], 0.7)]


# --- what a dividend makes stale -------------------------------------------------------------


@pytest.mark.parametrize("spec, stale", [(_present, {"AAA", "DIV"}), (_held, set())], ids=["present", "held"])
def test_a_dividend_leaves_the_held_forward_returns_current(db, spec, stale):
    for ticker in ("AAA", "DIV"):
        _stock(db, ticker)
        _insert(db, FORWARD, [{"ticker": ticker, "date": day, "close": 50.0} for day in DAYS], build_id=1)
    _record(db, spec())

    _prices(db, "DIV", 49.5, DAYS[:20], "2025-01-25 18:00:00")

    assert _stale(db, spec()) == stale


def test_a_changed_return_makes_every_stock_of_its_dates_stale(db):
    for ticker in ("AAA", "BBB"):
        _stock(db, ticker)
        _insert(db, FORWARD, [{"ticker": ticker, "date": day, "close": 50.0} for day in DAYS], build_id=1)
    _record(db, _held())

    _insert(db, "daily_total_return", [{"ticker": "BBB", "date": DAYS[9], "total_return_5d": 0.1,
                                        "total_return_1m": 0.0}], "2025-01-25 18:00:00")

    assert _stale(db, _held()) == {"AAA", "BBB"}


@pytest.mark.parametrize("switched, stale", [(False, {"AAA", "DIV"}), (True, {"DIV"})], ids=["present", "switched"])
def test_a_dividend_makes_only_its_own_stage_analysis_stale_once_switched(db, switched, stale):
    for ticker in ("AAA", "DIV"):
        _stock(db, ticker)
        _insert(db, "stage_analysis", [{"ticker": ticker, "date": day} for day in DAYS], build_id=1)
    _record(db, _stage(switched))

    _prices(db, "DIV", 49.5, DAYS[:20], "2025-01-25 18:00:00")

    assert _stale(db, _stage(switched)) == stale


def test_the_switch_changes_only_how_stage_analysis_reads_daily_metrics():
    present, switched = _stage(False), _stage(True)

    assert present.config["reads"]["daily_metrics"]["by"] == "date"
    assert "closeadj" in switched.config["reads"]["daily_metrics"]
    # The SELECT is the same, so the code fingerprint of the stored pieces is too.
    assert switched.body == present.body
