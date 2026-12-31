"""Copying a joined screener table to the key (permaticker, date), on a real ClickHouse (#1682).

``screener_ownership_daily`` is built by its present transform from made-up rows of four sessions in
three months: AAA (permaticker 1) and SPL (permaticker 3). OLD has rows too, but is no longer admitted.
"""
from __future__ import annotations

import dataclasses
import re
import shutil
from datetime import date
from pathlib import Path

import pytest

from sigmarail import database, fingerprints, key_copy, lineage, populate, ticker_gate
from sigmarail.lineage_audit import audit
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import discover_transform_specs
from tests.support.clickhouse_server import copy_tables, own_database, private_server
from tests.support.ticker_gate import gate_statements, raw_table_ddl

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
TABLE, SOURCE = "screener_ownership_daily", "ownership_signals_daily"
NEW, BEFORE = f"{TABLE}_rebuild", f"{TABLE}_before_key_copy"
EARLIER = f"{TABLE}_before_rebuild"
DAYS = [date(2024, 11, 29), date(2024, 12, 30), date(2024, 12, 31), date(2025, 1, 2)]
TODAY = date(2025, 1, 6)
HOLDERS = {"AAA": 10, "OLD": 20, "SPL": 30}
COPIED = [("1", "AAA", d, 10) for d in DAYS] + [("3", "SPL", d, 30) for d in DAYS]
real_clickhouse = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs the clickhouse binary")


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as http_port:
        yield http_port


@pytest.fixture(scope="module")
def built(port):
    """The present table with its recorded state; OLD left the ticker list afterwards."""
    with own_database(port, "key_copy_built") as client:
        statements = [raw_table_ddl("tickers").strip().rstrip(";")]
        statements += [s.strip().rstrip(";") for s in gate_statements(admit_all=True)]
        for name in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
            statements += split_sql_statements((SCHEMA / name).read_text())
        ddl = {m[1]: s for path in SCHEMA.glob("*.sql") for s in split_sql_statements(path.read_text())
               if (m := re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (\w+)", s))}
        for statement in [*statements, ddl[SOURCE], ddl[TABLE]]:
            client.command(statement)
        client.command("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
                       "('SEP','1','AAA',now()),('SEP','3','SPL',now())")
        for ticker, holders in HOLDERS.items():
            _source(client, ticker, DAYS, holders)
        ticker_gate.write_gate(client)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(populate, "get_client", lambda: client)
            _build(client, _present())
        yield "key_copy_built"


@pytest.fixture
def db(port, built, tmp_path, monkeypatch):
    name = f"key_copy_{tmp_path.name.replace('-', '_')}"[:60]
    with own_database(port, name) as client:
        copy_tables(port, built, name)
        monkeypatch.setattr(populate, "get_client", lambda: client)
        monkeypatch.setattr(key_copy, "process_shared_args", lambda args: None)
        for attribute, value in {
            "_lineage_lock_path": lambda self: tmp_path / "populate.lock",
            "_lineage_today": TODAY,
            "_get_transform_specs": lambda self, *args, **kwargs: [_present()],
            "_refresh_screens": lambda self: None,
        }.items():
            monkeypatch.setattr(populate.DataPopulator, attribute, value, raising=False)
        yield client


def _present():
    return next(s for s in discover_transform_specs() if s.target == TABLE)


def _source(client, ticker: str, days, holders: int, stamp: str = "2025-01-03 18:00:00") -> None:
    client.command(f"INSERT INTO {SOURCE} (ticker, date, inst_shrholders, lastupdated) VALUES "
                   + ", ".join(f"('{ticker}', '{d}', {holders}, '{stamp}')" for d in days))


def _driver(client, spec) -> lineage.Driver:
    """The next populate's check and build of the table, with ``spec`` as its transform."""
    pop = populate.DataPopulator()
    pop.client = client
    pop.allowed_transform_targets = {*pop.allowed_transform_targets, TABLE}
    pop._get_transform_specs = lambda *args, **kwargs: [spec]
    pop.fingerprint_sources(today=TODAY, write_gate=True)
    return lineage.Driver(pop, [spec], [spec], TODAY, TODAY, bodies={spec.view_name: spec.body},
                          log=lambda line: None)


def _build(client, spec) -> None:
    key_copy.register_transform_view(client, spec)
    _driver(client, spec).run()


def _stale(client, spec) -> dict:
    driver = _driver(client, spec)
    (node,) = driver.nodes
    return lineage.stale_counts(client, node, driver._inputs(node))


def _copy(*argv: str) -> int:
    return key_copy.main(["--approved", "the owner said yes", "--table", TABLE, *argv])


def _stopped(monkeypatch, step: str) -> None:
    """Run a copy that stops at ``step``, as a killed process would."""
    def hook(at, *args):
        if at == step:
            raise ConnectionError("gone")

    with monkeypatch.context() as patch:
        patch.setattr(populate.DataPopulator, "_lineage_hook", staticmethod(hook), raising=False)
        with pytest.raises(ConnectionError):
            _copy()


def _rows(client, table: str = TABLE) -> list:
    return client.query(f"SELECT permaticker, ticker, date, inst_shrholders FROM {table} FINAL "
                        "ORDER BY permaticker, date").result_rows


def _old_rows(client, table: str = TABLE) -> list:
    return client.query(f"SELECT ticker, date, inst_shrholders FROM {table} FINAL ORDER BY ticker, date").result_rows


def _count(client, table: str, where: str = "1") -> int:
    return client.query(f"SELECT count() FROM {table} WHERE {where}").result_rows[0][0]


def _state(client, table: str = TABLE) -> list:
    return client.query("SELECT kind, period_start, fp, code_fp, build_id FROM build_state FINAL "
                        f"WHERE `table` = '{table}' ORDER BY kind, period_start").result_rows


def _key(client, table: str) -> list:
    return list(fingerprints.table_shape(client, table)[0])


OLD_ROWS = [(t, d, n) for t, n in HOLDERS.items() for d in DAYS]


# --- the new declaration ---------------------------------------------------------------------


@pytest.mark.parametrize("table, alias", [
    ("screener_ownership_daily", "os"), ("screener_ratings_daily", "sr"),
    ("screener_stage_weekly_daily", "sa"), ("screener_fundamentals_daily", "d"),
])
def test_the_new_declaration_adds_the_id_and_changes_the_key(table, alias):
    file = key_copy.declared(table)

    assert file.view.columns == ["`permaticker`", *file.present.columns]
    assert re.findall(r"(?m)^ORDER BY .*$", file.create_table) == ["ORDER BY (permaticker, date)"]
    assert file.view.sources == [*file.present.sources, "tickers", "security_type_map", "actions"]
    assert re.findall(r"(?m)^INNER JOIN admitted_tickers.*\n.*$", file.view.body) == [
        f"INNER JOIN admitted_tickers AS t ON {alias}.ticker = t.ticker\n"
        f"WHERE {alias}.date BETWEEN {{chunk_start_date:String}} AND {{chunk_end_date:String}}"]


def test_a_file_that_already_has_the_new_key_is_refused():
    with pytest.raises(key_copy.KeyCopyError, match="the schema file already declares the new key"):
        key_copy.rekeyed(key_copy.declared(TABLE).text)


def test_the_new_declaration_is_written_into_the_schema_file(tmp_path, monkeypatch, capsys):
    file = dataclasses.replace(key_copy.declared(TABLE), path=tmp_path / "ownership.sql")
    monkeypatch.setattr(key_copy, "declared", lambda table: file)

    assert key_copy.main(["--write-schema", "--table", TABLE]) == 0

    assert file.path.read_text() == file.text
    assert capsys.readouterr().out == f"ownership.sql: {TABLE} keyed (permaticker, date)\n"


# --- the copy --------------------------------------------------------------------------------


@real_clickhouse
def test_a_copy_has_every_admitted_row_with_its_id_and_leaves_nothing_to_calculate(db, capsys):
    assert _copy() == 0

    assert _key(db, TABLE) == ["permaticker", "date"]
    assert _rows(db) == COPIED
    assert _old_rows(db, BEFORE) == OLD_ROWS
    assert _state(db, BEFORE) == []
    assert _count(db, "system.tables", f"database = currentDatabase() AND name = '{NEW}'") == 0
    assert _stale(db, key_copy.declared(TABLE).view) == {}
    report = audit(db, [TABLE], apply=False)
    assert (report.checked[TABLE], report.findings, report.errors) == (len(_state(db)), [], {})
    printed = capsys.readouterr().out
    assert f"{TABLE}: 4 rows not copied, because their ticker is not admitted: OLD (4)\n" in printed
    assert f"{TABLE}: 8 rows equal in both; 3 months copied in " in printed


@real_clickhouse
def test_the_next_update_calculates_only_what_changed_after_the_copy(db):
    _copy()
    builds = {r[0] for r in db.query(f"SELECT DISTINCT build_id FROM {TABLE}").result_rows}
    _source(db, "SPL", DAYS[-1:], 31, "2025-01-04 18:00:00")

    _build(db, key_copy.declared(TABLE).view)

    assert _rows(db) == [*COPIED[:-1], ("3", "SPL", DAYS[-1], 31)]
    assert len(builds) == 1
    assert _count(db, f"{TABLE} FINAL", f"build_id = {builds.pop()}") == 6  # 2025-01-02 was written again


@real_clickhouse
def test_a_plan_writes_nothing(db, capsys):
    before = _state(db)

    assert key_copy.main(["--plan", "--table", TABLE]) == 0

    assert (_key(db, TABLE), _old_rows(db), _state(db)) == (["ticker", "date"], OLD_ROWS, before)
    assert _count(db, "system.tables", "database = currentDatabase() AND name LIKE '%rebuild%'") == 0
    assert f"{TABLE}: key (ticker, date), 12 rows in 3 months" in capsys.readouterr().out


@real_clickhouse
def test_a_stopped_copy_goes_on_with_the_months_that_differ(db, monkeypatch, capsys):
    _stopped(monkeypatch, "key_copy_swap")
    assert _old_rows(db) == OLD_ROWS
    run = db.query(f"SELECT DISTINCT build_id FROM {NEW}").result_rows
    db.command(f"ALTER TABLE {NEW} DELETE WHERE ticker = 'SPL' AND date = '{DAYS[1]}' SETTINGS mutations_sync = 2")
    capsys.readouterr()

    assert _copy() == 0

    assert "8 rows equal in both; 1 months copied in " in capsys.readouterr().out
    assert _rows(db) == COPIED
    assert db.query(f"SELECT DISTINCT build_id FROM {TABLE}").result_rows == run


class NoExchange:
    """A client that loses the connection before the server gets the exchange of the two tables."""

    def __init__(self, client):
        self._client = client

    def command(self, sql, *args, **kwargs):
        if sql.startswith(f"EXCHANGE TABLES `{TABLE}`"):
            raise ConnectionError("gone")
        return self._client.command(sql, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._client, name)


@real_clickhouse
def test_a_failed_exchange_keeps_the_old_table_and_the_next_run_finishes(db, monkeypatch, capsys):
    with monkeypatch.context() as patch:
        patch.setattr(populate, "get_client", lambda: NoExchange(db))
        assert _copy() == 2
    printed = capsys.readouterr()
    assert printed.err == f"{TABLE}: not exchanged\n"
    assert "the old table is still in use" in printed.out
    assert (_key(db, TABLE), _old_rows(db), _state(db)) == (["ticker", "date"], OLD_ROWS, [])

    assert _copy() == 0

    assert "8 rows equal in both; 0 months copied in " in capsys.readouterr().out
    assert _rows(db) == COPIED
    assert _stale(db, key_copy.declared(TABLE).view) == {}


@real_clickhouse
def test_a_run_stopped_after_the_exchange_is_recorded_by_the_next(db, monkeypatch):
    _stopped(monkeypatch, "key_copy_swapped")
    assert (_key(db, TABLE), _state(db)) == (["permaticker", "date"], [])

    assert _copy() == 0

    assert _rows(db) == COPIED
    assert _old_rows(db, BEFORE) == OLD_ROWS
    assert _state(db, BEFORE) == []
    assert _stale(db, key_copy.declared(TABLE).view) == {}


@real_clickhouse
def test_rows_changed_after_the_exchange_are_not_recorded_as_a_copy(db, monkeypatch, capsys):
    _stopped(monkeypatch, "key_copy_swapped")
    db.command(f"INSERT INTO {TABLE} (permaticker, ticker, date, inst_shrholders, build_id) "
               f"SELECT permaticker, ticker, date, 99, build_id FROM {TABLE} WHERE ticker = 'AAA' AND date = '{DAYS[0]}'")

    assert _copy() == 2

    assert f"{TABLE}: month 202411 has changed since the copy" in capsys.readouterr().err
    assert _state(db) == []


@real_clickhouse
def test_a_second_copy_changes_nothing(db, capsys):
    _copy()
    state = _state(db)
    capsys.readouterr()

    assert _copy() == 0

    assert f"{TABLE}: already copied and recorded\n" in capsys.readouterr().out
    assert (_rows(db), _state(db)) == (COPIED, state)


@real_clickhouse
def test_a_stale_piece_refuses_the_copy(db, capsys):
    _source(db, "SPL", DAYS[-1:], 31, "2025-01-04 18:00:00")

    assert _copy() == 2

    assert f"{TABLE}: build_state shows rows that are not current (1 stale: input 1" in capsys.readouterr().err
    assert (_key(db, TABLE), _old_rows(db)) == (["ticker", "date"], OLD_ROWS)


@real_clickhouse
def test_two_admitted_tickers_with_one_id_refuse_the_copy(db, monkeypatch, capsys):
    gate = populate.DataPopulator.fingerprint_sources

    def share(self, **kwargs):
        gate(self, **kwargs)
        db.command("ALTER TABLE admitted_tickers UPDATE permaticker = '1' WHERE ticker = 'SPL' "
                   "SETTINGS mutations_sync = 2")

    monkeypatch.setattr(populate.DataPopulator, "fingerprint_sources", share)

    assert _copy() == 2

    assert "AAA (permaticker 1); SPL (permaticker 1)" in capsys.readouterr().err
    assert (_key(db, TABLE), _old_rows(db)) == (["ticker", "date"], OLD_ROWS)


@real_clickhouse
def test_an_update_of_a_copied_table_refuses_two_tickers_with_one_id(db):
    _copy()
    spec = key_copy.declared(TABLE).view
    _source(db, "SPL", DAYS[-1:], 31, "2025-01-04 18:00:00")
    driver = _driver(db, spec)
    db.command("ALTER TABLE admitted_tickers UPDATE permaticker = '1' WHERE ticker = 'SPL' SETTINGS mutations_sync = 2")

    with pytest.raises(key_copy.RepeatedRowError, match=re.escape("AAA (permaticker 1); SPL (permaticker 1)")):
        driver.run()

    assert _rows(db) == COPIED


# --- names that are taken ----------------------------------------------------------------------


def _earlier(client, name: str) -> list:
    """A table of ``name`` that holds the one row an earlier rebuild kept."""
    client.command(f"CREATE TABLE {name} AS {TABLE}")
    client.command(f"INSERT INTO {name} (ticker, date, inst_shrholders) VALUES ('AAA', '2024-11-29', 7)")
    return [("AAA", date(2024, 11, 29), 7)]


@real_clickhouse
@pytest.mark.parametrize("stop", [None, "key_copy_swap", "key_copy_swapped"])
def test_the_old_rows_of_an_earlier_rebuild_stay(db, monkeypatch, stop):
    kept = _earlier(db, EARLIER)
    if stop:
        _stopped(monkeypatch, stop)

    assert _copy() == 0

    assert _old_rows(db, EARLIER) == kept
    assert _old_rows(db, BEFORE) == OLD_ROWS
    assert _rows(db) == COPIED


@real_clickhouse
def test_a_taken_name_refuses_the_copy_before_anything_is_written(db, capsys):
    kept = _earlier(db, BEFORE)
    everything = "SELECT name, uuid, total_rows FROM system.tables WHERE database = currentDatabase() ORDER BY name"
    before = (db.query(everything).result_rows, _state(db))
    gate = db.query("SELECT * FROM build_state FINAL ORDER BY ALL").result_rows

    assert key_copy.main(["--plan", "--table", TABLE]) == 0
    assert f"{TABLE}: the copy would refuse, because {BEFORE}, the name for the old rows, already exists\n" in (
        capsys.readouterr().out)
    assert _copy() == 2

    assert capsys.readouterr().err == (
        f"{BEFORE} already exists, and the copy keeps the old rows under that name. Nothing was written. "
        "Rename the existing table, then run the copy again\n")
    assert (db.query(everything).result_rows, _state(db)) == before
    assert db.query("SELECT * FROM build_state FINAL ORDER BY ALL").result_rows == gate
    assert (_old_rows(db, BEFORE), _old_rows(db)) == (kept, OLD_ROWS)


@real_clickhouse
def test_a_name_taken_after_the_exchange_stops_the_run_and_drops_nothing(db, monkeypatch, capsys):
    _stopped(monkeypatch, "key_copy_swapped")
    db.command(f"CREATE TABLE {BEFORE} AS {NEW}")

    assert _copy() == 2

    assert capsys.readouterr().err.startswith(f"{BEFORE} already exists")
    assert (_old_rows(db, NEW), _old_rows(db, BEFORE)) == (OLD_ROWS, [])
    db.command(f"DROP TABLE {BEFORE}")
    assert _copy() == 0
    assert (_rows(db), _old_rows(db, BEFORE)) == (COPIED, OLD_ROWS)


# --- what is printed ----------------------------------------------------------------------------


@real_clickhouse
def test_the_plan_and_the_run_name_every_ticker_left_out_and_say_updates_stay_stopped(db, capsys):
    for n in range(1, 8):  # with OLD: eight tickers
        _source(db, f"GONE{n}", DAYS[:1], n)
    _build(db, _present())
    left_out = (f"{TABLE}: 11 rows not copied, because their ticker is not admitted: OLD (4), GONE1 (1), GONE2 (1), "
                "GONE3 (1), GONE4 (1), GONE5 (1), GONE6 (1), GONE7 (1)\n")
    stopped = ("Once a table is copied, updates must stay stopped until the running code has the new schema files: "
               "code with the old files fails when it loads the schema.\n")

    assert key_copy.main(["--plan", "--table", TABLE]) == 0
    plan = capsys.readouterr().out
    assert _copy() == 0
    run = capsys.readouterr().out

    assert (plan.count(left_out), run.count(left_out)) == (1, 1)
    assert (plan.count(stopped), run.count(stopped)) == (1, 1)
    assert f"{TABLE}: the old rows are kept as {BEFORE}\n" in plan


@real_clickhouse
def test_the_old_schema_files_do_not_load_over_a_copied_table(db):
    _copy()
    expected = [t for t in database.get_schema_contract() if t["name"] == TABLE]
    actual = db.query("SELECT table, name, type, comment FROM system.columns "
                      f"WHERE database = currentDatabase() AND table = '{TABLE}'").result_rows

    _, issues = database._schema_reconciliation_statements(expected, actual)

    assert issues == [f"{TABLE}: undeclared columns permaticker; review deletion with --drop-extra-columns, "
                      "then apply with --apply"]


# --- each of the four tables --------------------------------------------------------------------


@real_clickhouse
@pytest.mark.parametrize("table, value, count", [
    ("screener_ownership_daily", "inst_shrholders_qoq_pct", 22), ("screener_ratings_daily", "technical_rating", 36),
    ("screener_stage_weekly_daily", "sma30w_slope", 34), ("screener_fundamentals_daily", "mrt_roa", 162),
])
def test_the_generated_statements_copy_each_table(db, table, value, count):
    file = key_copy.declared(table)
    ddl = {m[1]: s for path in sorted(SCHEMA.glob("*.sql")) for s in split_sql_statements(path.read_text())
           if (m := re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (\w+)", s))}
    db.command(f"DROP TABLE IF EXISTS {table}")  # the module's own rows
    for name in (table, *file.present.sources):
        db.command(ddl[name])
    db.command(file.create_table.replace(f"EXISTS {table}\n", f"EXISTS {table}_rebuild\n"))
    db.command(f"INSERT INTO {table} (ticker, date, {value}, build_id) VALUES ('AAA', '2024-12-31', 1.5, 1), "
               "('AAA', '2025-01-02', 2.5, 1), ('OLD', '2025-01-02', 3.5, 1), ('SPL', '2025-01-02', 4.5, 1)")
    said = []

    rows = key_copy.Rows(key_copy.Meter(db), table, f"{table}_rebuild", {})
    assert key_copy.copy_rows(rows, 9, said.append) == 3

    new = f"{table}_rebuild"
    assert db.query(f"SELECT permaticker, ticker, date, {value}, build_id FROM {new} ORDER BY permaticker, date"
                    ).result_rows == [("1", "AAA", date(2024, 12, 31), 1.5, 9), ("1", "AAA", date(2025, 1, 2), 2.5, 9),
                                      ("3", "SPL", date(2025, 1, 2), 4.5, 9)]
    assert said[0].startswith(f"{table}: 3 rows equal in both; 2 months copied in ")
    assert _key(db, new) == ["permaticker", "date"]
    old_columns, new_columns = ([c.name for c in fingerprints.table_columns(db, t)] for t in (table, new))
    assert new_columns == ["permaticker", *old_columns]
    key_copy.register_transform_view(db, file.view)
    written = [r[0] for r in db.query(
        f"DESCRIBE TABLE (SELECT * FROM {file.view.view_name}(chunk_start_date = '2025-01-01', "
        "chunk_end_date = '2025-01-31'))").result_rows]
    assert written == [c.strip("`") for c in file.view.columns]
    assert (len(written), written[:3]) == (count, ["permaticker", "ticker", "date"])
    db.command(f"INSERT INTO {new} (permaticker, ticker, date, {value}, build_id) "
               "VALUES ('3', 'SPL', '2025-01-02', 5.5, 9)")
    assert rows.same("202501") == (False, 2, 2)


def test_a_copy_needs_a_reason(capsys):
    assert key_copy.main(["--approved", " "]) == 2
    assert capsys.readouterr().err == "--approved needs the owner's reason\n"
