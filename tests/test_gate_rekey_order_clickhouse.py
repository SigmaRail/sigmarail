"""The order on staging for the one-off gate re-key (ADR 0135 rule 12, #1327), end to end.

The tables are built with the transform SQL of commit 1c234724, whose restated annual and
trailing ranks (``ary_derived_restated``, ``art_derived_restated``) kept periods inside a merged
blank-check company's shell window, and recorded as that commit recorded them: the old gate
hash, no shell-day entry, and ``admitted_tickers`` still a view. Then, from the code as it is:

* the re-key refuses, and the guard names those two tables and no other;
* ``--rebuild`` of the two works before the re-key has written the stored gate;
* the re-key moves the other tables' hashes, and a populate rebuilds only what is stale,
  the readers of the two rebuilt tables included, and ends with nothing stale.

Four companies share a sector and an industry, so each rank is a percent rank over them. SHEL is
listed 2021-03-01 and merges 2022-06-15. It files its 2021 annual period and its March 2022
quarter after the merger, so only the period's own date is in the window.

The SQL runs on a real ClickHouse: ``pytest --sigmarail-clickhouse`` starts the test container.
"""
from __future__ import annotations

import dataclasses
import os
import re
import subprocess
from datetime import date
from pathlib import Path
from time import sleep
from types import SimpleNamespace

import pytest

from sigmarail import database, gate_rekey, lineage, ticker_gate
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import discover_transform_specs
from tests.support.ticker_gate import gate_statements

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
DB = "t1327_rekey_order"
TODAY = date(2023, 3, 31)
RESTATED = ("ary_derived_restated", "art_derived_restated")
TARGETS = ("daily_prices", *RESTATED, "daily_fundamentals_restated")
SOURCES = ("sep", "sfp", "tickers", "ary", "art", "daily_metrics",
           "mrt", "mrt_derived", "mrq", "mrq_derived", "mry", "mry_derived")
FILES = {"ary_derived_restated": SCHEMA / "172-schema-ary_derived_restated.sql",
         "art_derived_restated": SCHEMA / "173-schema-art_derived_restated.sql"}

LISTED, MERGER = date(2021, 3, 1), date(2022, 6, 15)
BEFORE_SHELL = date(2021, 2, 1)
IN_SHELL = date(2022, 6, 14)
AFTER = date(2023, 2, 1)
LATE = date(2020, 12, 31)
DAYS = (BEFORE_SHELL, IN_SHELL, MERGER, AFTER)
#: Net margin, and capital spending over operating cash flow: SHEL sits between AAA and BBB.
VALUES = {"AAA": 0.10, "SHEL": 0.15, "BBB": 0.20, "CCC": 0.30}

#: What 16a690b0 added to the two views. A view's body has no comments, so that line may be blank.
_ADDED = re.compile(
    re.escape(" AS f\n    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, "
              "admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = f.ticker\n    ")
    + r"(?:-- A period dated inside [^\n]*)?"
    + re.escape("\n    WHERE (g.gate_from IS NULL OR f.calendardate < g.gate_from OR f.calendardate >= g.gate_to)\n"
                "      AND calendardate BETWEEN"))


def _as_at_1c234724(text):
    text, replaced = _ADDED.subn("\n    WHERE calendardate BETWEEN", text)
    assert replaced == 1
    return text


def _connect(name=None):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=name or "default",
    )


def _specs():
    specs = {s.target: s for s in discover_transform_specs() if s.target in TARGETS and s.shape == "view"}
    assert set(specs) == set(TARGETS)
    return specs


class Recorder:
    def __init__(self):
        self.targets = set()

    def __call__(self, step, node, chunk):
        if step == "insert":
            self.targets.add(node.target)


def _populator(client, bodies=None):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator()
    pop.client = client
    pop._refresh_client = lambda: None
    pop._refresh_screens = lambda: None  # no stored screens in this database
    pop._lineage_today = TODAY
    pop._lineage_hook = Recorder()
    if bodies is not None:
        pop._view_bodies = lambda: bodies
        pop._register_scheduled_views = lambda specs: None
    return pop


def _populate(client, bodies=None):
    """A populate of every target, the ticker gate's guard included; the targets it wrote to."""
    pop = _populator(client, bodies)
    assert pop.populate_metrics(end_date=str(TODAY), lineage=True, metrics_to_process=list(TARGETS))
    return pop._lineage_hook.targets


def _values(columns, rows):
    text = ",".join("(" + ",".join("NULL" if v is None else f"'{v}'" if isinstance(v, (str, date)) else str(v)
                                   for v in row) + ")" for row in rows)
    return f"({columns}) VALUES {text}"


def _load_sources(client):
    # The ranks are dated by period end, and a piece is a date something was filed: as in the
    # vendor's data, some filing (AAA's late one for 2020) falls on each period end.
    client.command("INSERT INTO tickers " + _values(
        "`table`, permaticker, ticker, name, category, sector, industry, siccode",
        [("SEP", str(k), t, t, "Domestic Common Stock", "Technology", "Software", "7372")
         for k, t in enumerate(VALUES)]))
    client.command("INSERT INTO actions " + _values(
        "date, action, ticker, name", [(LISTED, "listed", "SHEL", "x"), (MERGER, "spacmerger", "SHEL", "x")]))
    client.command("INSERT INTO sep " + _values(
        "ticker, date, open, high, low, close, volume, closeadj, closeunadj",
        [(t, d, 10, 10, 10, 10, 100, 10, 10) for t in VALUES for d in DAYS]))
    # daily_metrics is built through the gate, so it has no SHEL row in the shell window.
    client.command("INSERT INTO daily_metrics " + _values(
        "ticker, date", [(t, d) for t in VALUES for d in DAYS if (t, d) != ("SHEL", IN_SHELL)]))
    client.command("INSERT INTO ary " + _values(
        "ticker, date, reportperiod, calendardate, revenue, netmargin, ebitdamargin",
        [(t, filed, period, period, 100, v, v) for t, v in VALUES.items()
         for period, filed in ((date(2021, 12, 31), date(2022, 8, 1)), (date(2022, 12, 31), date(2023, 1, 20)))]
        + [("AAA", day, LATE, LATE, 100, 0.1, 0.1) for day in (date(2021, 12, 31), date(2022, 12, 31))]))
    client.command("INSERT INTO art " + _values(
        "ticker, date, reportperiod, calendardate, capex_abs, ncfo",
        [(t, filed, period, period, 100 * v, 100) for t, v in VALUES.items()
         for period, filed in ((date(2022, 3, 31), date(2022, 8, 1)), (date(2022, 12, 31), date(2023, 1, 20)))]
        + [("AAA", day, LATE, LATE, 10, 100) for day in (date(2022, 3, 31), date(2022, 12, 31))]))


@pytest.fixture
def staged(sigmarail_clickhouse_service, tmp_path, monkeypatch):
    """The tables as 1c234724 built and recorded them, with ``admitted_tickers`` still a view."""
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    monkeypatch.setenv("SIGMARAIL_REFRESH_STATE_DIR", str(tmp_path))
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = _connect(DB)
    for table in SOURCES + TARGETS:
        client.command(database.declared_create_table(table))
    for name in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
        for statement in split_sql_statements((SCHEMA / name).read_text(encoding="utf-8")):
            client.command(statement)
    for statement in gate_statements():
        client.command(statement)
    _load_sources(client)
    sleep(1.1)  # a part's time is in whole seconds: the build starts after the load's second

    specs = _specs()
    old = {t: dataclasses.replace(s, body=_as_at_1c234724(s.body), create_ddl=_as_at_1c234724(s.create_ddl))
           if t in RESTATED else s for t, s in specs.items()}
    for spec in old.values():
        client.command(spec.create_ddl)
    bodies = {s.view_name: s.body for s in old.values()}
    pop = _populator(client, bodies)
    pop._check_ticker_gate = lambda: None  # the build this repairs passed no guard for the two tables
    assert pop.populate_metrics(end_date=str(TODAY), lineage=True, metrics_to_process=list(TARGETS))

    # Recorded as 1c234724 recorded it: the hash with the whole gate file, and no shell days.
    for target, spec in old.items():
        client.command(
            "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, "
            "build_id, built_at) SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, "
            f"{gate_rekey.old_code_fingerprint(spec.body)}, mapFilter((k, v) -> k != 'admitted_tickers', input_fp), "
            f"build_id, addMilliseconds(built_at, 1) FROM build_state FINAL WHERE `table` = '{target}'")
    client.command("ALTER TABLE build_state DELETE WHERE `table` = 'admitted_tickers' SETTINGS mutations_sync = 2")
    client.command("DROP TABLE admitted_tickers")
    client.command("DROP VIEW admitted_tickers_definition")
    (view,) = [s for s in split_sql_statements(gate_rekey.OLD_GATE_FILE) if "CREATE VIEW" in s]
    client.command(view)
    # A price correction loaded since: one piece is stale by its input.
    client.command("INSERT INTO sep " + _values(
        "ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated",
        [("AAA", AFTER, 10, 12, 10, 12, 100, 12, 12, "2099-01-01 00:00:00")]))
    yield client
    admin.command(f"DROP DATABASE IF EXISTS {DB}")


@pytest.fixture
def schema(monkeypatch):
    """The schema load a run does first, on this database: the gate's file and the two tables'."""
    names = {"security_type_map", *RESTATED}
    files = [ticker_gate.GATE_SCHEMA_FILE, *FILES.values()]
    contract = [table for table in database.get_schema_contract() if table["name"] in names]
    config = SimpleNamespace(**vars(database.get_database_config()))
    config.database = DB
    monkeypatch.setattr(database, "get_schema_files", lambda modules=None: files)
    monkeypatch.setattr(database, "get_schema_contract", lambda modules=None: contract)
    monkeypatch.setattr(database, "get_database_config", lambda: config)
    monkeypatch.setattr(database, "get_client", lambda *args, **kwargs: _connect(DB))
    return lambda: database.load_schema(rebuilding=RESTATED)


def _rows(client, sql):
    return client.query(sql).result_rows


def _ranks(client, table, column, day):
    return {t: None if v is None else round(v, 4) for t, v in _rows(
        client, f"SELECT ticker, {column} FROM {table} FINAL WHERE date = '{day}'")}


def _builds(client):
    """Each recorded piece of a target, as (table, ticker, period_start): when it was written."""
    return {row[:3]: row[3] for row in _rows(
        client, "SELECT `table`, ticker, period_start, built_at FROM build_state FINAL "
                f"WHERE `table` IN {TARGETS} ORDER BY ALL")}


def _stale(client):
    """Each stale piece as (table, ticker, period_start), and its cause."""
    pop = _populator(client)
    specs = pop._get_transform_specs(None)
    driver = lineage.Driver(pop, specs, specs, lineage.effective_today(client, TODAY), TODAY,
                            bodies=pop._view_bodies(), log=lambda line: None)
    return {(node.target, ticker, start): cause for node in driver.nodes
            for ticker, start, _, cause, _ in lineage.query_staleness(client, node, driver._inputs(node))}


def _hashes(client):
    return _rows(client, "SELECT `table`, ticker, period_start, code_fp, build_id, built_at FROM build_state FINAL "
                         f"WHERE `table` IN {TARGETS} ORDER BY ALL")


WITH_SHELL = {"AAA": 0.0, "SHEL": 33.3333, "BBB": 66.6667, "CCC": 100.0}
WITHOUT_SHELL = {"AAA": 0.0, "BBB": 50.0, "CCC": 100.0}


@pytest.mark.parametrize("target", RESTATED)
def test_the_old_sql_is_the_file_at_1c234724(target):
    path = FILES[target]
    shown = subprocess.run(["git", "show", f"1c234724:{path.relative_to(ROOT)}"], cwd=ROOT,
                           capture_output=True, text=True)
    if shown.returncode:
        pytest.skip("a shallow checkout does not hold the commit")
    assert _as_at_1c234724(path.read_text(encoding="utf-8")) == shown.stdout


def test_before_the_two_tables_are_rebuilt_the_guard_refuses_the_rekey_and_names_only_them(staged, schema):
    assert schema()
    before = _hashes(staged)
    with pytest.raises(gate_rekey.RekeyRefused) as refused:
        gate_rekey.rekey(_populator(staged), log=lambda line: None)
    named = {table for table in TARGETS if table in str(refused.value)}
    assert named == set(RESTATED), str(refused.value)
    assert _hashes(staged) == before, "nothing written"


def test_rebuild_then_rekey_then_populate_ends_right_with_only_the_named_and_stale_rebuilt(staged, schema):
    # As built: SHEL's shell periods are ranked beside the others'.
    assert _ranks(staged, "ary_derived_restated", "netmargin_sector_rank", "2021-12-31") == WITH_SHELL
    assert _ranks(staged, "art_derived_restated", "capex_to_ocf_sector_rank", "2022-03-31") == WITH_SHELL
    first = _builds(staged)

    # 1. --rebuild of the two. Until its schema load `admitted_tickers` is the old view.
    assert _rows(staged, "SELECT engine FROM system.tables WHERE database = currentDatabase() "
                         "AND name = 'admitted_tickers'") == [("View",)]
    pop = _populator(staged)
    assert pop.rebuild_and_swap(list(RESTATED), schema=schema) == 0
    assert pop._lineage_hook.targets <= set(RESTATED), "it builds no reader of the two"
    assert _rows(staged, "SELECT ticker, shell_from, admitted_from FROM admitted_tickers ORDER BY ticker") == [
        ("AAA", None, None), ("BBB", None, None), ("CCC", None, None), ("SHEL", LISTED, MERGER)]
    for column in ("netmargin_industry_rank", "netmargin_sector_rank", "ebitdamargin_sector_rank"):
        assert _ranks(staged, "ary_derived_restated", column, "2021-12-31") == WITHOUT_SHELL
        assert _ranks(staged, "ary_derived_restated", column, "2022-12-31") == WITH_SHELL
    assert _ranks(staged, "art_derived_restated", "capex_to_ocf_sector_rank", "2022-03-31") == WITHOUT_SHELL
    assert _ranks(staged, "art_derived_restated", "capex_to_ocf_sector_rank", "2022-12-31") == WITH_SHELL
    rebuilt = _builds(staged)
    assert {k: v for k, v in rebuilt.items() if k[0] not in RESTATED} == {
        k: v for k, v in first.items() if k[0] not in RESTATED}, "the other tables are as they were"

    # 2. The re-key moves the other two, and reports what it leaves.
    lines = []
    results = {r.table: r for r in gate_rekey.rekey(_populator(staged), log=lines.append)}
    count = {t: sum(k[0] == t for k in rebuilt) for t in TARGETS}
    assert {t: (r.rewritten, r.already, r.left) for t, r in results.items()} == {
        "daily_prices": (count["daily_prices"], 0, 0),
        "daily_fundamentals_restated": (count["daily_fundamentals_restated"], 0, 0),
        "ary_derived_restated": (0, count["ary_derived_restated"], 0),
        "art_derived_restated": (0, count["art_derived_restated"], 0),
    }
    rekeyed, stale = _builds(staged), _stale(staged)
    assert {t for t, _, _ in stale} == {"daily_prices", "daily_fundamentals_restated"}
    # daily_prices: AAA's corrected month, and SHEL's pieces that hold shell days.
    prices = {k[1:]: cause for k, cause in stale.items() if k[0] == "daily_prices"}
    assert {t for t, _ in prices} == {"AAA", "SHEL"}
    assert {cause for (t, _), cause in prices.items() if t == "SHEL"} == {"input:admitted_tickers"}
    assert {cause for (t, _), cause in prices.items() if t == "AAA"} == {"input:sep"}
    # The restated fundamentals: every date from the shell window's start on, by the rebuilt ranks.
    dates = {k[2] for k in rekeyed if k[0] == "daily_fundamentals_restated"}
    assert BEFORE_SHELL in dates and LISTED in dates
    assert {k[2] for k in stale if k[0] == "daily_fundamentals_restated"} == dates - {BEFORE_SHELL}
    assert [line for line in lines if "left for the next populate" in line and "daily_prices" in line]
    assert [line for line in lines if "left for the next populate" in line and "daily_fundamentals_restated" in line]

    # 3. The populate, whose guard passes, rebuilds those pieces and no other.
    assert _populate(staged) == {"daily_prices", "daily_fundamentals_restated"}
    last = _builds(staged)
    assert {k for k in last if last[k] != rekeyed.get(k)} == set(stale)
    assert _stale(staged) == {}
    rank = "ary_netmargin_sector_rank"
    assert _ranks(staged, "daily_fundamentals_restated", rank, MERGER) == {**WITHOUT_SHELL, "SHEL": None}
    assert _ranks(staged, "daily_fundamentals_restated", rank, AFTER) == WITH_SHELL
    assert _ranks(staged, "daily_fundamentals_restated", "art_capex_to_ocf_sector_rank", MERGER) == {
        **WITHOUT_SHELL, "SHEL": None}
    assert _rows(staged, "SELECT ticker, date, close FROM daily_prices FINAL ORDER BY ticker, date") == [
        (t, d, 12.0 if (t, d) == ("AAA", AFTER) else 10.0)
        for t in sorted(VALUES) for d in DAYS if (t, d) != ("SHEL", IN_SHELL)]
    assert _populate(staged) == set(), "a second populate finds nothing"
