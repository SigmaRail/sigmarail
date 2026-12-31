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

from sigmarail import config, database, fingerprints, key_copy, lineage, populate, ticker_gate
from sigmarail.lineage_audit import audit
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import discover_transform_specs
from tests.support.clickhouse_server import copy_tables, own_database, private_server
from tests.support.old_key import FILES, old_key_schema
from tests.support.ticker_gate import gate_statements, raw_table_ddl

TABLE, SOURCE = "screener_ownership_daily", "ownership_signals_daily"
NEW, BEFORE = f"{TABLE}_rebuild", f"{TABLE}_before_key_copy"
EARLIER = f"{TABLE}_before_rebuild"
DAYS = [date(2024, 11, 29), date(2024, 12, 30), date(2024, 12, 31), date(2025, 1, 2)]
TODAY = date(2025, 1, 6)
HOLDERS = {"AAA": 10, "OLD": 20, "SPL": 30}
COPIED = [("1", "AAA", d, 10) for d in DAYS] + [("3", "SPL", d, 30) for d in DAYS]
real_clickhouse = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs the clickhouse binary")


@pytest.fixture(scope="module", autouse=True)
def schema(tmp_path_factory):
    """The schema files with the old key for all five tables, whichever are committed with the new one."""
    folder = old_key_schema(tmp_path_factory.mktemp("old_key") / "schema")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "get_schema_dir", lambda: folder)
        yield folder


@pytest.fixture
def written(schema, tmp_path, monkeypatch):
    """Writes the new key into one table's file, as a commit after its copy does."""
    folder = tmp_path / "written"
    shutil.copytree(schema, folder)
    monkeypatch.setattr(config, "get_schema_dir", lambda: folder)
    return lambda table: key_copy.main(["--write-schema", "--table", table])


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as http_port:
        yield http_port


@pytest.fixture(scope="module")
def built(port, schema):
    """The present table with its recorded state; OLD left the ticker list afterwards."""
    with own_database(port, "key_copy_built") as client:
        statements = [raw_table_ddl("tickers").strip().rstrip(";")]
        statements += [s.strip().rstrip(";") for s in gate_statements(admit_all=True)]
        for name in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
            statements += split_sql_statements((schema / name).read_text())
        ddl = _ddl(schema)
        for statement in [*statements, ddl[SOURCE], ddl[TABLE], raw_table_ddl("sep"), raw_table_ddl("sfp")]:
            client.command(statement)
        client.command("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
                       "('SEP','1','AAA',now()),('SEP','3','SPL',now())")
        for ticker, holders in HOLDERS.items():
            _source(client, ticker, DAYS, holders)
            _prices(client, ticker, DAYS)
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
        }.items():
            monkeypatch.setattr(populate.DataPopulator, attribute, value, raising=False)
        yield client


def _ddl(schema: Path) -> dict:
    return {m[1]: s for path in sorted(schema.glob("*.sql")) for s in split_sql_statements(path.read_text())
            if (m := re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (\w+)", s))}


def _present():
    return next(s for s in discover_transform_specs() if s.target == TABLE)


def _source(client, ticker: str, days, holders: int, stamp: str = "2025-01-03 18:00:00") -> None:
    client.command(f"INSERT INTO {SOURCE} (ticker, date, inst_shrholders, lastupdated) VALUES "
                   + ", ".join(f"('{ticker}', '{d}', {holders}, '{stamp}')" for d in days))


def _prices(client, ticker: str, days, table: str = "sep") -> None:
    client.command(f"INSERT INTO {table} (ticker, date, close, lastupdated) VALUES "
                   + ", ".join(f"('{ticker}', '{d}', 1, now())" for d in days))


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


def _stopped(monkeypatch, step: str, table: str = TABLE) -> None:
    """Run a copy that stops at ``step``, as a killed process would."""
    def hook(at, *args):
        if at == step:
            raise ConnectionError("gone")

    with monkeypatch.context() as patch:
        patch.setattr(populate.DataPopulator, "_lineage_hook", staticmethod(hook), raising=False)
        with pytest.raises(ConnectionError):
            key_copy.main(["--approved", "the owner said yes", "--table", table])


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
    assert file.view.sources == [*file.present.sources, "admitted_tickers"]
    assert file.view.config["reads"] == {**file.present.config["reads"], "admitted_tickers": ["permaticker", "ticker"]}
    assert re.findall(r"(?m)^INNER JOIN admitted_tickers.*\n.*$", file.view.body) == [
        f"INNER JOIN admitted_tickers AS t ON {alias}.ticker = t.ticker\n"
        f"WHERE {alias}.date BETWEEN {{chunk_start_date:String}} AND {{chunk_end_date:String}}"]


def test_the_forecasts_new_declaration_keeps_the_model_in_the_key_and_joins_its_sources_by_ticker():
    file = key_copy.declared(FORECAST)

    assert file.view.columns == ["`permaticker`", *file.present.columns]
    assert re.findall(r"(?m)^ORDER BY .*$", file.create_table) == ["ORDER BY (permaticker, date, model_type)"]
    assert re.findall(r"(?m)^    `(?:perma)?ticker` (.*) COMMENT", file.create_table) == [
        "String", "LowCardinality(String)"]
    assert file.view.config["reads"] == {**file.present.config["reads"], "admitted_tickers": ["permaticker", "ticker"]}
    assert file.view.body.startswith(
        "SELECT\n    t.permaticker AS permaticker,\n    f.ticker AS ticker,\n    f.date AS date,\n")
    assert file.view.body[file.view.body.index("\nFROM "):] == (
        "\nFROM screener_fundamentals_daily f FINAL\n"
        "INNER JOIN screener_price_tech_daily p FINAL ON f.ticker = p.ticker AND f.date = p.date\n"
        "INNER JOIN admitted_tickers AS t ON f.ticker = t.ticker\n"
        "WHERE f.mrt_epsdil > 0 AND p.close > 0\n"
        "  AND f.date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})")


def test_the_new_declaration_is_written_into_one_schema_file_and_read_as_it_is(written, schema, capsys):
    before, name = key_copy.declared(TABLE), FILES[TABLE].name

    assert written(TABLE) == 0

    after = key_copy.declared(TABLE)
    assert capsys.readouterr().out == f"{name}: {TABLE} keyed (permaticker, date)\n"
    assert (before.written, after.written) == (False, True)
    assert after.path.read_text() == before.text == after.text
    assert (after.present.body, after.present.columns) == (before.view.body, before.view.columns)
    assert [p.name for p in sorted(schema.glob("*.sql")) if p.read_text() != (after.path.parent / p.name).read_text()
            ] == [name]
    assert written(TABLE) == 0
    assert capsys.readouterr().out == f"{name}: {TABLE} already declares the new key; not changed\n"
    assert after.path.read_text() == before.text


def test_writing_a_schema_file_needs_a_table(written, schema, capsys):
    assert key_copy.main(["--write-schema"]) == 2

    assert capsys.readouterr() == (
        "", "--write-schema needs --table: write only the file of a table whose copy is finished\n")
    assert [key_copy.declared(t).written for t in key_copy.TABLES] == [False] * 5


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
               f"SELECT permaticker, ticker, date, 99, build_id FROM {TABLE} "
               f"WHERE ticker = 'AAA' AND date = '{DAYS[0]}'")

    assert _copy() == 2

    assert f"{TABLE}: month 202411 has changed since the copy" in capsys.readouterr().err
    assert _state(db) == []


@real_clickhouse
def test_a_second_copy_changes_nothing(db, capsys):
    _copy()
    state = _state(db)
    capsys.readouterr()

    assert _copy() == 0

    assert (f"{TABLE}: already copied and recorded; the next populate finds nothing to calculate\n"
            in capsys.readouterr().out)
    assert (_rows(db), _state(db)) == (COPIED, state)


# --- pieces that are out of date ------------------------------------------------------------------

LATEST = date(2025, 1, 3)
#: One date of each kind: its source rows are gone, its source changed, and it was never calculated.
OUT_OF_DATE = [(DAYS[0], "orphan"), (DAYS[1], f"input:{SOURCE}"), (LATEST, "new")]
SUMMARY = f"3 stale: new 1, input 1 ({SOURCE} 1), orphan 1"


@pytest.fixture
def mixed(db):
    """DAYS[2] and DAYS[3] are current; the other dates are as ``OUT_OF_DATE`` says."""
    db.command(f"ALTER TABLE {SOURCE} DELETE WHERE date = '{DAYS[0]}' SETTINGS mutations_sync = 2")
    _source(db, "SPL", DAYS[1:2], 31, "2025-01-04 18:00:00")
    _source(db, "AAA", [LATEST], 11, "2025-01-04 18:00:00")
    assert _stale_dates(db, _present()) == OUT_OF_DATE
    return db


@real_clickhouse
def test_a_copy_moves_stale_rows_as_they_are_and_the_next_update_calculates_only_those(mixed, capsys):
    assert _copy() == 0

    assert _rows(mixed) == COPIED
    assert _stale_dates(mixed) == OUT_OF_DATE
    assert [row[1] for row in _state(mixed)] == DAYS
    assert _state(mixed, BEFORE) == []
    assert (f"{TABLE}: copied and recorded; the next populate still has to calculate {SUMMARY}\n"
            in capsys.readouterr().out)

    (update,) = _driver(mixed, key_copy.declared(TABLE).view).run()

    assert update.counts == {"new": 1, f"input:{SOURCE}": 1, "orphan": 1}
    assert _rows(mixed) == [("1", "AAA", DAYS[1], 10), ("1", "AAA", DAYS[2], 10), ("1", "AAA", DAYS[3], 10),
                            ("1", "AAA", LATEST, 11),
                            ("3", "SPL", DAYS[1], 31), ("3", "SPL", DAYS[2], 30), ("3", "SPL", DAYS[3], 30)]
    assert _stale_dates(mixed) == []


@real_clickhouse
@pytest.mark.parametrize("step", ["key_copy_swap", "key_copy_swapped", "key_copy_recorded"])
def test_a_stopped_copy_of_stale_pieces_is_finished_by_the_next(mixed, monkeypatch, step):
    _stopped(monkeypatch, step)
    assert [row[1] for row in _state(mixed, BEFORE)] == ([] if step == "key_copy_swap" else DAYS)

    assert _copy() == 0

    assert (_rows(mixed), _old_rows(mixed, BEFORE)) == (COPIED, OLD_ROWS)
    assert _stale_dates(mixed) == OUT_OF_DATE
    assert _state(mixed, BEFORE) == []


@real_clickhouse
def test_a_rerun_records_again_a_copy_whose_recorded_state_differs(mixed, capsys, monkeypatch):
    _stopped(monkeypatch, "key_copy_recorded")
    mixed.command(f"DELETE FROM build_state WHERE `table` = '{TABLE}' AND period_start = '{DAYS[2]}'")
    assert _stale_dates(mixed) == [*OUT_OF_DATE[:2], (DAYS[2], "new"), OUT_OF_DATE[2]]

    assert _copy() == 0

    assert f"{TABLE}: copied and recorded; the next populate still has to calculate {SUMMARY}\n" in (
        capsys.readouterr().out)
    assert _stale_dates(mixed) == OUT_OF_DATE
    assert [row[1] for row in _state(mixed)] == DAYS


@real_clickhouse
def test_a_source_that_changes_before_the_rerun_leaves_its_date_stale(mixed, monkeypatch):
    _stopped(monkeypatch, "key_copy_swapped")
    _source(mixed, "AAA", DAYS[3:], 12, "2025-01-05 18:00:00")

    assert _copy() == 0

    assert _rows(mixed) == COPIED
    assert _stale_dates(mixed) == [*OUT_OF_DATE[:2], (DAYS[3], f"input:{SOURCE}"), OUT_OF_DATE[2]]


@real_clickhouse
def test_a_second_copy_of_stale_pieces_changes_nothing(mixed, capsys):
    _copy()
    state = _state(mixed)
    capsys.readouterr()

    assert _copy() == 0

    assert (f"{TABLE}: already copied and recorded; the next populate still has to calculate {SUMMARY}\n"
            in capsys.readouterr().out)
    assert (_rows(mixed), _state(mixed)) == (COPIED, state)


@real_clickhouse
def test_a_stale_piece_recorded_as_current_fails_the_copy_and_the_next_run_finishes(mixed, monkeypatch, capsys):
    with monkeypatch.context() as patch:
        patch.setattr(key_copy.Copier, "_carry_state",
                      lambda self, new, old: self.driver(new).run(manual=(DAYS[0], LATEST, None)))
        assert _copy() == 2
    assert capsys.readouterr().err == (
        f"{TABLE}: recorded, but the next populate would not calculate the same pieces as before the copy "
        f"(before: {SUMMARY}; after: 1 stale: orphan 1). All its state was removed, also any that "
        "a populate recorded since the copy. Run the copy again before any "
        "populate, which would calculate the whole table\n")
    assert (_state(mixed), [row[1] for row in _state(mixed, BEFORE)]) == ([], DAYS)

    assert _copy() == 0

    assert _stale_dates(mixed) == OUT_OF_DATE


@real_clickhouse
def test_the_plan_says_how_many_pieces_stay_out_of_date_and_why(mixed, capsys):
    before = _state(mixed)

    assert key_copy.main(["--plan", "--table", TABLE]) == 0

    assert (f"{TABLE}: {SUMMARY}. The copy leaves these pieces out of date, and the next populate calculates them. "
            "A source that changed after the last update can add to them\n") in capsys.readouterr().out
    assert (_key(mixed, TABLE), _state(mixed)) == (["ticker", "date"], before)


@real_clickhouse
def test_the_plan_says_when_no_piece_is_out_of_date(db, capsys):
    assert key_copy.main(["--plan", "--table", TABLE]) == 0

    assert f"{TABLE}: no piece is out of date in build_state\n" in capsys.readouterr().out


@real_clickhouse
def test_pieces_of_another_version_of_the_view_refuse_the_copy(mixed, capsys):
    mixed.command("INSERT INTO build_state SELECT * REPLACE (1 AS code_fp, now() + 60 AS built_at) FROM build_state "
                  f"FINAL WHERE `table` = '{TABLE}' AND period_start = '{DAYS[3]}'")
    why = (f"1 pieces of {TABLE} were calculated by another version of its view (4 stale: new 1, code 1, "
           f"input 1 ({SOURCE} 1), orphan 1), and the copy can't keep that reason")

    assert key_copy.main(["--plan", "--table", TABLE]) == 0
    assert f"{TABLE}: the copy would refuse, because {why}\n" in capsys.readouterr().out
    assert _copy() == 2

    assert capsys.readouterr().err == f"{why}. {TABLE} was not copied. Run a populate of this table first\n"
    assert (_key(mixed, TABLE), _old_rows(mixed)) == (["ticker", "date"], OLD_ROWS)


@real_clickhouse
def test_a_table_without_state_refuses_the_copy(db, capsys):
    db.command(f"DELETE FROM build_state WHERE `table` = '{TABLE}'")

    assert _copy() == 2

    assert capsys.readouterr().err == (f"build_state has nothing for {TABLE}, so the copy has no state to keep. "
                                       f"{TABLE} was not copied. Run a populate of this table first\n")
    assert (_key(db, TABLE), _old_rows(db)) == (["ticker", "date"], OLD_ROWS)


# --- two tickers with one ID ---------------------------------------------------------------------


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


# --- which dates a change of a ticker or its ID makes stale ---------------------------------------


def _stale_dates(client, spec=None) -> list:
    """The dates the next update of the table would calculate, with why: the copied table's by default."""
    driver = _driver(client, spec or key_copy.declared(TABLE).view)
    (node,) = driver.nodes
    return client.query("SELECT period_start, cause FROM ("
                        f"{lineage.staleness_sql(node, driver._inputs(node))}) ORDER BY period_start").result_rows


def _ticker_row(client, permaticker: str, ticker: str, name: str = "") -> None:
    client.command(f"ALTER TABLE tickers DELETE WHERE permaticker = '{permaticker}' SETTINGS mutations_sync = 2")
    if ticker:
        client.command("INSERT INTO tickers (`table`, permaticker, ticker, name, lastupdated) VALUES "
                       f"('SFP', '{permaticker}', '{ticker}', '{name}', '2025-01-05 18:00:00')")


def _rename_prices(client, old: str, new: str) -> None:
    client.command(f"INSERT INTO sfp SELECT * REPLACE ('{new}' AS ticker) FROM sfp WHERE ticker = '{old}'")
    client.command(f"DELETE FROM sfp WHERE ticker = '{old}'")


IDS = "input:admitted_tickers:permaticker"


@real_clickhouse
@pytest.mark.parametrize("change, first", [
    (lambda ch: (_ticker_row(ch, "7", "NEW"), _prices(ch, "NEW", DAYS[3:])), 3),       # a new listing
    (lambda ch: (_ticker_row(ch, "5", ""), _ticker_row(ch, "6", "LATE")), 2),          # a corrected ID
    (lambda ch: _ticker_row(ch, "5", ""), 2),                                          # held out
    (lambda ch: _ticker_row(ch, "2", "OLD"), 0),                                       # admitted again
    (lambda ch: (_ticker_row(ch, "5", "LTR"), _rename_prices(ch, "LATE", "LTR")), 2),  # renamed
    (lambda ch: _ticker_row(ch, "5", "LATE", "Another name"), None),                   # any other column
    (lambda ch: _ticker_row(ch, "8", "NONE"), None),                                   # no price yet
], ids=["listing", "corrected", "held_out", "admitted", "renamed", "other_column", "no_price"])
def test_a_change_makes_stale_the_dates_from_the_tickers_first_price(db, change, first):
    _ticker_row(db, "5", "LATE")
    _prices(db, "LATE", DAYS[2:], "sfp")  # its first price is on the third session
    _copy()
    assert _stale_dates(db) == []

    change(db)

    assert _stale_dates(db) == ([] if first is None else [(d, IDS) for d in DAYS[first:]])


@real_clickhouse
def test_a_shell_day_still_makes_its_date_of_a_copied_table_stale(db):
    _copy()
    db.command("INSERT INTO actions (date, action, ticker) VALUES ('2024-12-31', 'listed', 'AAA'), "
               "('2025-01-02', 'spacmerger', 'AAA')")

    assert _stale_dates(db) == [(date(2024, 12, 31), "input:admitted_tickers")]
    # The run above recorded the shell day; fingerprinting the sources again must not delete it.
    assert [row[1] for row in _state(db, "admitted_tickers") if row[0] == "date"] == [
        date(2024, 12, 31), date(2025, 1, 1)]
    assert _stale_dates(db) == [(date(2024, 12, 31), "input:admitted_tickers")]
    # Nor does the clean-up of tables that no transform names, which keeps the IDs by date too.
    lineage.drop_unscheduled_state(db, {TABLE, SOURCE}, lambda line: None)
    assert [row[1] for row in _state(db, "admitted_tickers") if row[0] == "date"] == [
        date(2024, 12, 31), date(2025, 1, 1)]
    assert [row[1] for row in _state(db, "admitted_tickers:permaticker")] == DAYS


@real_clickhouse
def test_a_copy_refreshes_no_screen(db, monkeypatch):
    asked = []
    for name in ("_refresh_screens", "_note_screener_rewrite"):
        monkeypatch.setattr(populate.DataPopulator, name, lambda self, *args: asked.append(args))

    assert _copy() == 0

    assert asked == []


# --- one table at a time --------------------------------------------------------------------------


@real_clickhouse
@pytest.mark.parametrize("other", [
    "screener_ratings_daily", "screener_stage_weekly_daily", "screener_forecast_models_daily",
    "screener_fundamentals_daily"])
def test_a_table_is_planned_and_copied_once_another_tables_file_has_the_new_key(db, written, other, capsys):
    assert written(other) == 0

    assert key_copy.main(["--plan", "--table", TABLE]) == 0
    assert f"{TABLE}: key (ticker, date), 12 rows in 3 months" in capsys.readouterr().out
    assert _copy() == 0

    assert (_rows(db), _old_rows(db, BEFORE)) == (COPIED, OLD_ROWS)


@real_clickhouse
def test_a_finished_copy_stays_current_once_its_own_file_is_written(db, written, capsys):
    _copy()
    before = _state(db)
    assert written(TABLE) == 0
    capsys.readouterr()

    assert _stale(db, _present()) == {}
    assert _copy() == 0

    assert (f"{TABLE}: already copied and recorded; the next populate finds nothing to calculate\n"
            in capsys.readouterr().out)
    assert (_rows(db), _state(db)) == (COPIED, before)


@real_clickhouse
@pytest.mark.parametrize("stop", [None, "key_copy_swapped"])
def test_an_unfinished_copy_is_refused_once_its_own_file_is_written(db, written, monkeypatch, stop, capsys):
    if stop:
        _stopped(monkeypatch, stop)
    before = (_key(db, TABLE), _state(db), _state(db, BEFORE))
    assert written(TABLE) == 0
    capsys.readouterr()

    assert _copy() == 2

    assert capsys.readouterr().err == (
        f"{FILES[TABLE].name} already declares the new key, but the copy of {TABLE} is not finished. Nothing was "
        "changed. Run the copy from code whose file still declares the old key, and write the new one afterwards\n")
    assert (_key(db, TABLE), _state(db), _state(db, BEFORE)) == before


# --- the forecast, then the fundamentals -----------------------------------------------------------------------------

FORECAST, FUNDAMENTALS = "screener_forecast_models_daily", "screener_fundamentals_daily"
PRICE_TECH = "screener_price_tech_daily"
KEPT, FORECAST_KEPT = f"{FUNDAMENTALS}_before_key_copy", f"{FORECAST}_before_key_copy"
FORECAST_STATE = f"{FORECAST}_before_fundamentals_copy"


def _forecast_rows(client, table: str = FORECAST) -> list:
    return client.query(f"SELECT ticker, date, model_type FROM {table} FINAL ORDER BY ticker, date").result_rows


FORECASTS = [(t, d, "historical_cagr_3y") for t in ("AAA", "OLD", "SPL") for d in DAYS[2:]]
ADMITTED = [r for r in FORECASTS if r[0] != "OLD"]


@pytest.fixture
def forecast(db, schema, monkeypatch):
    """The fundamentals and the forecast table calculated from them, both current; OLD is not admitted.

    The fundamentals' rows are written here, not calculated, and recorded as a populate leaves them."""
    ddl = _ddl(schema)
    specs = {s.target: s for s in discover_transform_specs() if s.target in (FORECAST, FUNDAMENTALS)}
    for name in (FORECAST, FUNDAMENTALS, PRICE_TECH, *specs[FUNDAMENTALS].sources):
        if not fingerprints.table_exists(db, name):
            db.command(ddl[name])
    for table, column in ((FUNDAMENTALS, "mrt_epsdil"), (PRICE_TECH, "close")):
        db.command(f"INSERT INTO {table} (ticker, date, {column}, build_id) VALUES "
                   + ", ".join(f"('{t}', '{d}', 2, 1)" for t, d, _ in FORECASTS))
    db.command("INSERT INTO daily_fundamentals (ticker, date) VALUES "
               + ", ".join(f"('{t}', '{d}')" for t, d, _ in FORECASTS))
    scheduled = [specs[FUNDAMENTALS], specs[FORECAST]]
    monkeypatch.setattr(populate.DataPopulator, "_get_transform_specs", lambda self, *a, **k: scheduled)
    for spec in scheduled:
        key_copy.register_transform_view(db, spec)
    pop = populate.DataPopulator()
    pop.build_id = 1
    pop.fingerprint_sources(today=TODAY, write_gate=True)
    for spec, record in ((scheduled[0], True), (scheduled[1], False)):
        lineage.Driver(pop, [spec], scheduled, TODAY, TODAY, bodies={s.view_name: s.body for s in scheduled},
                       log=lambda line: None, record_only=record).run(manual=(DAYS[0], DAYS[-1], None))
    assert _forecast_rows(db) == FORECASTS
    return db


def _copy_forecast() -> int:
    return key_copy.main(["--approved", "the owner said yes", "--table", FORECAST])


def _copy_fundamentals() -> int:
    return key_copy.main(["--approved", "the owner said yes", "--table", FUNDAMENTALS])


def _copy_both() -> int:
    """Named in the wrong order on purpose: the command copies them in the right one."""
    return key_copy.main(["--approved", "the owner said yes", "--table", FUNDAMENTALS, "--table", FORECAST])


def _populate(client, table: str, build_id: int) -> None:
    """Calculate every date of ``table`` again, as a populate with the new views does."""
    copier = key_copy.Copier(populate.DataPopulator(), {}, lambda line: None)
    copier.fingerprint_sources()
    copier.pop.build_id = build_id
    spec = next(s for s in copier.specs if s.target == table)
    lineage.Driver(copier.pop, [spec], copier.specs, TODAY, TODAY, log=lambda line: None,
                   bodies={**copier.bodies, **{s.view_name: s.body for s in copier.specs}}
                   ).run(manual=(DAYS[0], DAYS[-1], None))


def _forecast_state(client) -> tuple:
    """The forecast's stale pieces, what the audit finds, and the run recorded for each date."""
    copier = key_copy.Copier(populate.DataPopulator(), {}, lambda line: None)
    copier.client = client
    copier.fingerprint_sources()
    report = audit(client, [FORECAST], apply=False)
    assert report.errors == {}
    return (copier.stale(copier._forecast_spec()), report.findings,
            [(row[1], row[4]) for row in _state(client, FORECAST)])


CURRENT = ({}, [], [(DAYS[2], "1"), (DAYS[3], "1")])


def _forecast_new(client) -> None:
    client.command(f"DELETE FROM build_state WHERE `table` = '{FORECAST}' AND period_start = '{DAYS[3]}'")


def _forecast_input_changed(client) -> None:
    client.command(f"INSERT INTO {PRICE_TECH} (ticker, date, close, build_id, lastupdated) "
                   f"VALUES ('AAA', '{DAYS[3]}', 3, 2, now() + 60)")


def _fundamentals_calculated_again(client) -> None:
    """DAYS[3] of the fundamentals has other values, recorded, and the forecast was not calculated since."""
    client.command(f"INSERT INTO {FUNDAMENTALS} (ticker, date, mrt_epsdil, build_id, lastupdated) "
                   f"VALUES ('AAA', '{DAYS[3]}', 4, 1, now() + 60)")
    copier = key_copy.Copier(populate.DataPopulator(), {}, lambda line: None)
    copier.fingerprint_sources()
    copier.pop.build_id = 1
    copier.driver(key_copy.declared(FUNDAMENTALS).present).run(manual=(DAYS[3], DAYS[3], None))


def _forecast_code_changed(client) -> None:
    client.command("INSERT INTO build_state SELECT * REPLACE (1 AS code_fp, now() + 60 AS built_at) FROM build_state "
                   f"FINAL WHERE `table` = '{FORECAST}' AND period_start = '{DAYS[3]}'")


def _stale_forecast_dates(client) -> set:
    copier = key_copy.Copier(populate.DataPopulator(), {}, lambda line: None)
    copier.fingerprint_sources()
    return copier.stale_pieces(copier._forecast_spec())


OUT_OF_DATE_FORECASTS = [(_forecast_new, "new"), (_forecast_input_changed, f"input:{PRICE_TECH}"),
                         (_fundamentals_calculated_again, f"input:{FUNDAMENTALS}")]


@real_clickhouse
@pytest.mark.parametrize("stop", [None, "key_copy_swap", "key_copy_swapped", "key_copy_recorded"])
def test_the_forecast_copy_leaves_the_rows_not_admitted_in_the_old_table(forecast, monkeypatch, capsys, stop):
    """AAA has a second model on DAYS[3]: both rows are copied. A stopped copy is finished by the next."""
    forecast.command(f"INSERT INTO {FORECAST} (ticker, date, model_type, growth_rate_pct, created_at, build_id) "
                     f"VALUES ('AAA', '{DAYS[3]}', 'other', 7, '2025-01-03 18:00:00', 1)")
    columns = "ticker, date, model_type, growth_rate_pct, fwd_eps_1y, created_at"
    rows = f"SELECT {columns} FROM %s FINAL WHERE %s ORDER BY ticker, date, model_type"
    before = forecast.query(rows % (FORECAST, 1)).result_rows
    if stop:
        _stopped(monkeypatch, stop, FORECAST)
    capsys.readouterr()

    assert _copy_forecast() == 0

    if stop is None or stop == "key_copy_swap":
        assert (f"{FORECAST}: 2 rows not copied, because their ticker is not admitted: OLD (2)\n"
                in capsys.readouterr().out)
    assert _key(forecast, FORECAST) == ["permaticker", "date", "model_type"]
    assert forecast.query(f"SELECT permaticker, ticker, date, model_type FROM {FORECAST} FINAL "
                          "ORDER BY permaticker, date, model_type").result_rows == [
        ("1", "AAA", DAYS[2], "historical_cagr_3y"), ("1", "AAA", DAYS[3], "historical_cagr_3y"),
        ("1", "AAA", DAYS[3], "other"),
        ("3", "SPL", DAYS[2], "historical_cagr_3y"), ("3", "SPL", DAYS[3], "historical_cagr_3y")]
    assert (len(before), forecast.query(rows % (FORECAST_KEPT, 1)).result_rows) == (7, before)
    assert forecast.query(rows % (FORECAST, 1)).result_rows == [r for r in before if r[0] != "OLD"]
    assert _stale_forecast_dates(forecast) == set()
    assert _state(forecast, FORECAST_KEPT) == []


@real_clickhouse
def test_the_plan_names_the_forecast_rows_that_stay_behind_and_the_order(forecast, capsys):
    _forecast_new(forecast)

    assert key_copy.main(["--plan", "--table", FUNDAMENTALS, "--table", FORECAST]) == 0

    out = capsys.readouterr().out
    assert f"{FORECAST}: key (ticker, date, model_type), 6 rows in 2 months" in out
    assert f"{FORECAST}: the old rows are kept as {FORECAST_KEPT}\n" in out
    assert f"{FORECAST}: 2 rows not copied, because their ticker is not admitted: OLD (2)\n" in out
    assert f"{FORECAST}: 1 stale: new 1. The copy leaves these pieces out of date" in out
    assert (f"{FUNDAMENTALS}: copied only after {FORECAST}. {FORECAST} still has the key (ticker, date, model_type), "
            f"and a populate after the copy of {FUNDAMENTALS} would delete its rows of tickers that are not admitted "
            "without keeping them\n") in out

    assert _copy_forecast() == 0
    capsys.readouterr()
    assert key_copy.main(["--plan", "--table", FUNDAMENTALS]) == 0
    out = capsys.readouterr().out
    assert "copied only after" not in out
    assert f"{FORECAST}: 1 stale: new 1. The copy leaves these pieces out of date" in out


@real_clickhouse
@pytest.mark.parametrize("stop", [None, "key_copy_swap", "key_copy_swapped", "key_copy_recorded"])
def test_the_fundamentals_copy_refuses_until_the_forecast_copy_is_finished(forecast, monkeypatch, capsys, stop):
    if stop:
        _stopped(monkeypatch, stop, FORECAST)
    state, rows = _state(forecast, FUNDAMENTALS), _forecast_rows(forecast)
    capsys.readouterr()

    assert _copy_fundamentals() == 2

    why = (f"The copy of {FORECAST} is not finished" if stop in ("key_copy_swapped", "key_copy_recorded") else
           f"{FORECAST} still has the key (ticker, date, model_type), and a populate after the copy of {FUNDAMENTALS} "
           "would delete its rows of tickers that are not admitted without keeping them")
    assert capsys.readouterr().err == f"{why}. {FUNDAMENTALS} was not copied. Copy {FORECAST} first\n"
    assert _key(forecast, FUNDAMENTALS) == ["ticker", "date"]
    assert not fingerprints.table_exists(forecast, f"{FUNDAMENTALS}_rebuild")
    assert (_state(forecast, FUNDAMENTALS), _forecast_rows(forecast)) == (state, rows)


@real_clickhouse
@pytest.mark.parametrize("other", [None, "screener_ownership_daily", FORECAST])
def test_both_copies_leave_nothing_to_calculate(forecast, written, other):
    """Also with another table's file written in between, as the commit after its copy does."""
    assert _copy_forecast() == 0
    if other:
        assert written(other) == 0

    assert _copy_fundamentals() == 0

    assert _key(forecast, FUNDAMENTALS) == ["permaticker", "date"]
    stale, findings, recorded = _forecast_state(forecast)
    assert (stale, findings, [day for day, _ in recorded]) == ({}, [], DAYS[2:])
    assert (_forecast_rows(forecast), _forecast_rows(forecast, FORECAST_KEPT)) == (ADMITTED, FORECASTS)
    assert _state(forecast, FORECAST_STATE) == []


@real_clickhouse
@pytest.mark.parametrize("stop", [None, "key_copy_swap", "key_copy_swapped", "key_copy_recorded",
                                  "key_copy_forecast_recorded"])
@pytest.mark.parametrize("change, cause", OUT_OF_DATE_FORECASTS)
def test_both_copies_keep_a_stale_forecast_date_stale(forecast, monkeypatch, change, cause, stop):
    """DAYS[2] stays current and DAYS[3] stale, also when the fundamentals copy stops and both are started again."""
    change(forecast)
    assert _copy_forecast() == 0
    assert _stale_forecast_dates(forecast) == {(DAYS[3], DAYS[3], cause)}
    if stop:
        _stopped(monkeypatch, stop, FUNDAMENTALS)

    assert _copy_both() == 0

    assert _stale_forecast_dates(forecast) == {(DAYS[3], DAYS[3], cause)}
    assert [row[1] for row in _state(forecast, FORECAST)] == DAYS[2:3 if cause == "new" else 4]
    assert [_state(forecast, t) for t in (KEPT, FORECAST_KEPT, FORECAST_STATE)] == [[], [], []]
    assert _key(forecast, FUNDAMENTALS) == ["permaticker", "date"]
    assert (_forecast_rows(forecast), _forecast_rows(forecast, FORECAST_KEPT)) == (ADMITTED, FORECASTS)


@real_clickhouse
def test_a_stale_fundamentals_date_stays_stale_and_the_forecast_current(forecast):
    forecast.command("INSERT INTO daily_fundamentals (ticker, date, arq_revenue, lastupdated) "
                     f"VALUES ('AAA', '{DAYS[3]}', 3, now() + 60)")

    assert _copy_both() == 0

    copier = key_copy.Copier(populate.DataPopulator(), {}, lambda line: None)
    copier.fingerprint_sources()
    assert copier.stale_pieces(key_copy.declared(FUNDAMENTALS).view) == {
        (DAYS[3], DAYS[3], "input:daily_fundamentals")}
    assert _stale_forecast_dates(forecast) == set()


@real_clickhouse
def test_the_fundamentals_copy_refuses_a_copied_forecast_of_other_code_or_without_state(forecast, capsys):
    assert _copy_forecast() == 0
    _forecast_code_changed(forecast)
    capsys.readouterr()
    assert _copy_fundamentals() == 2
    assert capsys.readouterr().err == (
        f"1 pieces of {FORECAST} were calculated by another version of its view (1 stale: code 1), and the copy "
        f"can't keep that reason. {FUNDAMENTALS} was not copied. Run a populate of {FORECAST} first\n")

    forecast.command(f"DELETE FROM build_state WHERE `table` = '{FORECAST}'")
    assert _copy_fundamentals() == 2
    assert capsys.readouterr().err == (
        f"build_state has nothing for {FORECAST}, so the copy has no state to keep. {FUNDAMENTALS} was not copied. "
        f"Run a populate of {FORECAST} first\n")
    assert _key(forecast, FUNDAMENTALS) == ["ticker", "date"]
    assert not fingerprints.table_exists(forecast, f"{FUNDAMENTALS}_rebuild")


@real_clickhouse
@pytest.mark.parametrize("copy", [_copy_forecast, _copy_both])
def test_a_populate_after_the_copy_writes_each_copied_forecast_row_again(forecast, copy):
    """Between the two copies the view reads the fundamentals under the old key, afterwards under the new one.
    The rows not admitted stay in the old table."""
    values = f"SELECT * EXCEPT (created_at, build_id) FROM {FORECAST} FINAL ORDER BY permaticker, date"
    assert copy() == 0
    before = forecast.query(values).result_rows

    _populate(forecast, FORECAST, 5)

    assert (len(before), forecast.query(values).result_rows) == (4, before)
    assert _forecast_state(forecast) == ({}, [], [(DAYS[2], "5"), (DAYS[3], "5")])
    assert (_forecast_rows(forecast), _forecast_rows(forecast, FORECAST_KEPT)) == (ADMITTED, FORECASTS)


@real_clickhouse
def test_a_populate_after_both_copies_drops_only_rows_whose_source_row_is_gone(forecast):
    """SPL has no price and no vendor fundamentals on DAYS[3] any more; every other copied row stays."""
    assert _copy_both() == 0
    for source in (PRICE_TECH, "daily_fundamentals"):
        forecast.command(f"DELETE FROM {source} WHERE ticker = 'SPL' AND date = '{DAYS[3]}'")

    _populate(forecast, FORECAST, 5)
    _populate(forecast, FUNDAMENTALS, 6)

    left = [r for r in ADMITTED if r[:2] != ("SPL", DAYS[3])]
    assert _forecast_rows(forecast) == left
    assert forecast.query(f"SELECT ticker, date FROM {FUNDAMENTALS} FINAL ORDER BY ticker, date"
                          ).result_rows == [r[:2] for r in left]
    assert _forecast_rows(forecast, FORECAST_KEPT) == FORECASTS
    assert _count(forecast, KEPT) == 6


@real_clickhouse
def test_a_source_of_the_forecast_that_changes_before_the_rerun_leaves_its_date_stale(forecast, monkeypatch):
    assert _copy_forecast() == 0
    _stopped(monkeypatch, "key_copy_recorded", FUNDAMENTALS)
    _forecast_input_changed(forecast)

    assert _copy_fundamentals() == 0

    assert _stale_forecast_dates(forecast) == {(DAYS[3], DAYS[3], f"input:{PRICE_TECH}")}


@real_clickhouse
def test_the_forecast_is_not_recorded_when_the_copied_rows_changed(forecast, monkeypatch, capsys):
    assert _copy_forecast() == 0
    _stopped(monkeypatch, "key_copy_recorded", FUNDAMENTALS)
    forecast.command(f"INSERT INTO {FUNDAMENTALS} SELECT * REPLACE (9 AS mrt_epsdil, now() + 60 AS lastupdated) "
                     f"FROM {FUNDAMENTALS} FINAL WHERE ticker = 'AAA' AND date = '{DAYS[3]}'")
    state = _state(forecast, FORECAST)
    capsys.readouterr()

    assert _copy_fundamentals() == 2

    assert capsys.readouterr().err == (f"{FUNDAMENTALS}: month 202501 has changed since the copy. {FORECAST} was not "
                                       "changed: the next populate calculates it\n")
    assert _state(forecast, FORECAST) == state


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
    (contract,) = [t for t in database.get_schema_contract() if t["name"] == TABLE]
    expected = [{**contract, "columns": [c for c in contract["columns"] if c["name"] != "permaticker"]}]
    actual = db.query("SELECT table, name, type, comment FROM system.columns "
                      f"WHERE database = currentDatabase() AND table = '{TABLE}'").result_rows

    _, issues = database._schema_reconciliation_statements(expected, actual)

    assert issues == [f"{TABLE}: undeclared columns permaticker; review deletion with --drop-extra-columns, "
                      "then apply with --apply"]


# --- each of the tables --------------------------------------------------------------------


@real_clickhouse
@pytest.mark.parametrize("table, value, count", [
    ("screener_ownership_daily", "inst_shrholders_qoq_pct", 22), ("screener_ratings_daily", "technical_rating", 36),
    ("screener_stage_weekly_daily", "sma30w_slope", 34), ("screener_fundamentals_daily", "mrt_roa", 162),
    ("screener_forecast_models_daily", "growth_rate_pct", 14),
])
def test_the_generated_statements_copy_each_table(db, schema, table, value, count):
    file = key_copy.declared(table)
    ddl = _ddl(schema)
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
    assert _key(db, new) == ["permaticker", "date", *(["model_type"] if table == FORECAST else [])]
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
