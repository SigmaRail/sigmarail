"""``sigmarail-populate --rebuild --metrics <tables>`` builds beside the old table, then swaps (#1309).

On synthetic SEP rows for AAA and SPL from October 2023 to 30 December 2024, ``ema_daily`` is
built once by the lineage driver. A 2:1 split then restates SPL's closes before 3 June 2024
without a populate, so the stored EMAs are those of the old closes. ``rebuild_and_swap``:

* builds ``ema_daily_rebuild`` a quarter at a time, oldest first, through a copy of
  ``xform_ema_daily`` whose own-table read (its EMA seed) is pointed at the new table; the
  stored rows then equal a full recompute of the restated history, which they would not if a
  quarter had seeded from the old table;
* leaves the old table as it was until the new one is complete, prints both key counts, swaps,
  keeps the old rows as ``ema_daily_before_rebuild`` and records every piece in build_state;
* swaps nothing and keeps the old table and build_state when a piece fails;
* splits a piece by ticker hash when it runs out of memory or the server drops the connection;
* holds the populate lock from before the schema load;
* drops, with the swap, a column the schema no longer declares (#1066), while drift in a table
  it does not rebuild still stops the schema load.

The SQL runs on a real ClickHouse: ``pytest --sigmarail-clickhouse`` starts the test container.
"""
from __future__ import annotations

import os
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail import database, lineage
from sigmarail.build_id import build_id_text
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import parse_transform
from tests.test_ema_state_table import reference
from tests.support.query_size import SizeGuard

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
DAILY = SCHEMA / "212-schema-ema_daily.sql"
DB = "t1309_rebuild_swap"
TODAY = date(2024, 12, 31)
UPTO = date(2024, 12, 30)
SESSIONS = [date(2023, 10, 2) + timedelta(days=i) for i in range(457)]
SESSIONS = [d for d in SESSIONS if d.weekday() < 5 and d <= UPTO]
SPLIT = date(2024, 6, 3)
OLD = "2024-12-31 18:00:00"
NEW = "2024-12-31 19:00:00"
#: The quarters the rebuild runs, oldest first.
QUARTERS = [("2023-10-01", "2023-12-31"), ("2024-01-01", "2024-03-31"), ("2024-04-01", "2024-06-30"),
            ("2024-07-01", "2024-09-30"), ("2024-10-01", "2024-12-31")]


def _close(ticker: str, k: int, restated: bool) -> float:
    if ticker == "AAA":
        return 50 + 0.25 * k
    day = SESSIONS[k]
    price = 200 + (k % 7) - 3 if day < SPLIT else 100 + (k % 5) - 2
    return price / 2 if restated and day < SPLIT else price


def _connect(database_name=None):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database_name or "default",
    )


def _prices(ticker: str, upto: date, restated: bool, stamp: str) -> str:
    rows = [(d, _close(ticker, k, restated)) for k, d in enumerate(SESSIONS) if d <= upto]
    return ("INSERT INTO sep (ticker,date,open,high,low,close,volume,closeadj,closeunadj,lastupdated) VALUES "
            + ",".join(f"('{ticker}','{d}',{c},{c},{c},{c},1000,{c},{c},'{stamp}')" for d, c in rows))


class Faults(SizeGuard):
    """The test client: records each insert into the rebuilt table with the work part it ran for,
    and runs one of them as ``fault`` says (a real ClickHouse failure, or a dropped connection)."""

    def __init__(self, client, pop=None):
        super().__init__(client)
        self.pop, self.inserts, self.fault, self.at = pop, [], None, None

    def command(self, cmd, parameters=None, *args, **kwargs):
        if isinstance(cmd, str) and cmd.startswith("INSERT INTO ema_daily_rebuild "):
            work = self.pop._work
            self.inserts.append((work["work_parts"], work["work_part"]) if work else None)
            if len(self.inserts) == self.at:
                if self.fault == "drop_view":  # a real error: the view the insert reads is gone
                    self._client.command("DROP VIEW rebuild_xform_ema_daily")
                elif self.fault == "memory":  # a real error: ClickHouse's memory limit
                    kwargs["settings"] = {**(kwargs.get("settings") or {}), "max_memory_usage": 1}
                elif self.fault == "connection":
                    raise ConnectionError("('Connection aborted.', RemoteDisconnected('Remote end closed "
                                          "connection without response'))")
        return super().command(cmd, parameters, *args, **kwargs)


@pytest.fixture
def db(sigmarail_clickhouse_service, tmp_path, monkeypatch):
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    monkeypatch.setenv("SIGMARAIL_REFRESH_STATE_DIR", str(tmp_path))
    monkeypatch.setattr("sigmarail.populate.time.sleep", lambda seconds: None)
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = _connect(DB)
    data = split_sql_statements((SCHEMA / "01-schema-data-tables.sql").read_text())
    tables = [s for s in data if re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (tickers|sep|sfp)\s*$", s)]
    assert len(tables) == 3
    sequence = split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[0]
    state = [*split_sql_statements((SCHEMA / "000-schema-lineage_work.sql").read_text()),
             *split_sql_statements((SCHEMA / "211-schema-build_state.sql").read_text())]
    for statement in [*tables, sequence, *state, *split_sql_statements(DAILY.read_text())]:
        client.command(statement)
    client.command("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
                   "('SEP','1','AAA',now()),('SEP','2','SPL',now())")
    client.command("INSERT INTO daily_price_sequence (date, trade_day_num) VALUES "
                   + ",".join(f"('{d}',{k + 1})" for k, d in enumerate(SESSIONS)))
    for ticker in ("AAA", "SPL"):
        client.command(_prices(ticker, UPTO, restated=False, stamp=OLD))
    _populator(client).populate_metrics(end_date=str(TODAY), lineage=True, metrics_to_process=["ema_daily"])
    # The split, loaded without a populate: the stored SPL EMAs are those of the old closes.
    client.command(_prices("SPL", SPLIT - timedelta(days=1), restated=True, stamp=NEW))
    yield client
    admin.command(f"DROP DATABASE IF EXISTS {DB}")


def _daily_spec():
    statement = next(s for s in split_sql_statements(DAILY.read_text()) if "CREATE VIEW" in s)
    return parse_transform(statement, path=DAILY)


def _populator(client, calls=None):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator()
    pop.client = Faults(client, pop)
    pop._refresh_client = lambda: None
    pop._refresh_screens = lambda: calls.append(("refresh",)) if calls is not None else None
    pop._lineage_today = TODAY
    pop.allowed_transform_targets = {*pop.allowed_transform_targets, "ema_daily"}
    pop._view_bodies = lambda: {"xform_ema_daily": _daily_spec().body}
    pop._register_scheduled_views = lambda specs: None
    if calls is not None:
        pop._note_screener_rewrite = lambda target, start: calls.append(("invalidate", target, start))
    return pop


def _stale(client) -> dict:
    pop = _populator(client)
    pop.fingerprint_sources(today=TODAY)
    specs = pop._get_transform_specs(["ema_daily"])
    driver = lineage.Driver(pop, specs, specs, TODAY, TODAY, bodies=pop._view_bodies(), log=lambda line: None)
    (node,) = driver.nodes
    return {(t, f"{s:%Y-%m}"): cause for t, s, _, cause, _ in lineage.query_staleness(client, node, driver._inputs(node))}


def _rows(client, table="ema_daily") -> list[tuple]:
    return client.query(f"SELECT ticker, date, close, ema21d, ema50d, build_id FROM {table} FINAL "
                        "ORDER BY ticker, date").result_rows


def _state(client) -> list[tuple]:
    return client.query("SELECT ticker, period_start, period_end, fp, input_fp, build_id FROM build_state FINAL "
                        "WHERE `table` = 'ema_daily' ORDER BY ticker, period_start").result_rows


def _tables(client) -> set:
    return {r[0] for r in client.query("SELECT name FROM system.tables WHERE database = currentDatabase() "
                                       "AND name LIKE '%rebuild%'").result_rows}


def _assert_full_recompute(client, ticker: str, restated: bool, build: int):
    closes = [_close(ticker, k, restated) for k in range(len(SESSIONS))]
    rows = [r for r in _rows(client) if r[0] == ticker]
    assert [r[1] for r in rows] == SESSIONS
    assert [r[2] for r in rows] == closes
    assert {r[5] for r in rows} == {build}
    for column, n in ((3, 21), (4, 50)):
        for row, value in zip(rows, reference(closes, n)):
            if value is None:
                assert row[column] is None, (ticker, row[1], column)
            else:
                assert row[column] == pytest.approx(value, rel=1e-9), (ticker, row[1], column)


def _unchanged(client, rows, state):
    assert _rows(client) == rows
    assert _state(client) == state
    assert _tables(client) == set()


# --- the swap ---------------------------------------------------------------------------------------

@pytest.mark.integration
def test_a_rebuild_builds_oldest_first_beside_the_old_table_then_swaps_and_records(db, capsys):
    # A key the sources no longer produce: in the old table's count, not in the new one's.
    db.command("INSERT INTO ema_daily (ticker, date, close, lastupdated, build_id) "
               "VALUES ('GONE', '2024-05-01', 1, now(), 7)")
    rows, n = _rows(db), 2 * len(SESSIONS)
    assert _stale(db) == {("SPL", f"{2023 + (9 + i) // 12}-{(9 + i) % 12 + 1:02d}"): "input:sep" for i in range(12)}
    calls = []
    pop = _populator(db, calls)
    seen = {}

    def at_swap(step, node, chunk):
        if step == "rebuild_swap":
            seen["old"], seen["new"] = _rows(db), _rows(db, "ema_daily_rebuild")
    pop._lineage_hook = at_swap

    assert pop.rebuild_and_swap(["ema_daily"]) == 0

    out = capsys.readouterr().out
    assert f"🔢 ema_daily: {n + 1:,} keys in the old table, {n:,} in the new one" in out
    assert [line.split(": ")[1] for line in out.splitlines() if re.match(r"🔨 ema_daily: \d{4}-", line)] == [
        f"{lo} to {hi}" for lo, hi in QUARTERS]
    assert pop.client.inserts == [(1, 0)] * len(QUARTERS)
    assert seen["old"] == rows and len(seen["new"]) == n
    assert _rows(db, "ema_daily_before_rebuild") == rows
    for ticker, restated in (("AAA", False), ("SPL", True)):
        _assert_full_recompute(db, ticker, restated, pop.build_id)
    assert _stale(db) == {}
    assert {r[5] for r in _state(db)} == {build_id_text(pop.build_id)} and len(_state(db)) == 2 * 15
    assert _tables(db) == {"ema_daily_before_rebuild"}
    assert calls == [("invalidate", "ema_daily", "2023-10-01"), ("refresh",)]


@pytest.mark.integration
def test_the_next_rebuild_replaces_the_rows_kept_from_the_last(db):
    first = _populator(db)
    assert first.rebuild_and_swap(["ema_daily"]) == 0
    rebuilt = _rows(db)
    second = _populator(db)
    assert second.rebuild_and_swap(["ema_daily"]) == 0
    assert _rows(db, "ema_daily_before_rebuild") == rebuilt
    assert {r[5] for r in _rows(db)} == {second.build_id}


# --- failures ---------------------------------------------------------------------------------------

@pytest.mark.integration
def test_a_failed_piece_swaps_nothing_and_leaves_the_table_and_state(db, capsys):
    rows, state = _rows(db), _state(db)
    pop = _populator(db)
    pop.client.fault, pop.client.at = "drop_view", 2

    assert pop.rebuild_and_swap(["ema_daily"]) == 1

    _unchanged(db, rows, state)
    assert pop.client.inserts == [(1, 0), (1, 0)]
    assert "❌ ema_daily: the rebuild stopped; the table and its build state are unchanged." in capsys.readouterr().out


@pytest.mark.integration
@pytest.mark.parametrize("fault", ["memory", "connection"])
def test_a_piece_that_runs_out_of_memory_or_loses_the_server_is_split_by_ticker(db, fault):
    pop = _populator(db)
    pop.client.fault, pop.client.at = fault, 2
    fresh = []
    if fault == "connection":
        def refresh():
            fresh.append(1)
            pop.client = Faults(_connect(DB), pop)
            pop.client.inserts = old.inserts
        old = pop.client
        pop._refresh_client = refresh

    assert pop.rebuild_and_swap(["ema_daily"]) == 0

    assert pop.client.inserts == [(1, 0), (1, 0), (2, 0), (2, 1), (1, 0), (1, 0), (1, 0)]
    assert len(fresh) == (1 if fault == "connection" else 0)
    for ticker, restated in (("AAA", False), ("SPL", True)):
        _assert_full_recompute(db, ticker, restated, pop.build_id)
    assert _stale(db) == {}


@pytest.mark.integration
def test_a_held_lock_changes_nothing(db):
    rows, state = _rows(db), _state(db)
    pop = _populator(db)
    loads = []
    with lineage.populate_lock(pop._lineage_lock_path()):
        with pytest.raises(lineage.PopulateLockHeld):
            pop.rebuild_and_swap(["ema_daily"], schema=lambda: loads.append(1) or True)
    assert loads == []
    _unchanged(db, rows, state)


@pytest.mark.integration
def test_base_and_snapshot_tables_are_refused(db, capsys):
    from sigmarail.populate import DataPopulator

    rows, state = _rows(db), _state(db)
    pop = _populator(db)
    snapshot = sorted(DataPopulator.SNAPSHOT_TABLES)[0]
    assert pop.rebuild_and_swap(["ema_daily", "sep"]) == 1
    assert pop.rebuild_and_swap([snapshot]) == 1
    out = capsys.readouterr().out
    assert "❌ Not rebuilt: sep is loaded data, not built from a view." in out
    assert f"❌ Not rebuilt: {snapshot} is a point-in-time snapshot, written once and never rebuilt." in out
    _unchanged(db, rows, state)


# --- a column the schema no longer declares (#1066) ------------------------------------------------

def _schema_on(db, monkeypatch):
    """load_schema on this test's database, with the ema_daily schema file only."""
    contract = [table for table in database.get_schema_contract() if table["name"] == "ema_daily"]
    monkeypatch.setattr(database, "get_schema_files", lambda modules=None: [DAILY])
    monkeypatch.setattr(database, "get_schema_contract", lambda modules=None: contract)
    config = SimpleNamespace(**vars(database.get_database_config()))
    config.database = DB
    monkeypatch.setattr(database, "get_database_config", lambda: config)
    monkeypatch.setattr(database, "get_client", lambda *args, **kwargs: _connect(DB))


@pytest.mark.integration
def test_a_column_the_schema_no_longer_declares_goes_with_the_swap(db, monkeypatch):
    db.command("ALTER TABLE ema_daily ADD COLUMN retired Float64 DEFAULT 0")
    _schema_on(db, monkeypatch)
    pop = _populator(db)

    assert pop.rebuild_and_swap(["ema_daily"], schema=lambda: database.load_schema(rebuilding=["ema_daily"])) == 0

    def columns(table):
        return {r[0] for r in db.query(
            f"SELECT name FROM system.columns WHERE database = '{DB}' AND table = '{table}'").result_rows}
    assert "retired" not in columns("ema_daily") and "retired" in columns("ema_daily_before_rebuild")
    _assert_full_recompute(db, "SPL", True, pop.build_id)


@pytest.mark.integration
def test_drift_in_a_table_not_rebuilt_still_stops_the_load(db, monkeypatch):
    db.command("ALTER TABLE ema_daily ADD COLUMN retired Float64 DEFAULT 0")
    rows, state = _rows(db), _state(db)
    _schema_on(db, monkeypatch)
    pop = _populator(db)

    assert database.load_schema() is False
    assert pop.rebuild_and_swap(["ema_daily"], schema=lambda: database.load_schema(rebuilding=["ema_weekly"])) == 1
    _unchanged(db, rows, state)
