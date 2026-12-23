"""The order on staging for the one-off gate re-key (ADR 0135 rule 12, #1327), end to end.

The tables are built with the transform SQL of commit 1c234724, whose restated annual and
trailing ranks (``ary_derived_restated``, ``art_derived_restated``) kept periods inside a merged
blank-check company's shell window, and recorded as that commit recorded them: the old gate
hash, no shell-day entry, and ``admitted_tickers`` still a view. Then, from the code as it is:

* the re-key refuses, and the guard names those two tables and no other;
* ``--rebuild`` of the two works before the re-key has written the stored gate;
* the re-key moves the other tables' hashes and records their shell days, and a populate rebuilds
  only the readers of the two rebuilt tables and what another change reaches;
* the tables then hold the rows, and the shell-day entries, of a build from nothing by the code as it is.

Four companies share a sector and an industry, so each rank is a percent rank over them. SHEL is
listed 2021-03-01 and merges 2022-06-15. It files its 2021 annual period and its March 2022
quarter after the merger, so only the period's own date is in the window.

The SQL runs on a real ClickHouse: ``pytest --sigmarail-clickhouse`` starts the test container.
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path
from time import sleep
from types import SimpleNamespace

import pytest

from sigmarail import database, gate_rekey, lineage, ticker_gate
from sigmarail.sql_script import normalise_sql, split_sql_statements
from sigmarail.transform_sql import discover_transform_specs
from tests.support.ticker_gate import gate_statements

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
DB = "t1327_rekey_order"
FRESH = "t1327_rekey_order_fresh"
TODAY = date(2023, 3, 31)
RESTATED = ("ary_derived_restated", "art_derived_restated")
SCREENER = "screener_price_tech_daily"
TARGETS = ("daily_prices", *RESTATED, "daily_fundamentals_restated", SCREENER)
SOURCES = ("sep", "sfp", "tickers", "ary", "art", "daily_metrics",
           "mrt", "mrt_derived", "mrq", "mrq_derived", "mry", "mry_derived",
           "ema_daily", "daily_metrics_derived", "daily", "ticker_classification_daily", "relative_strength",
           "industry_group_strength", "minervini_trend_template", "daily_price_sequence")
#: Gate readers whose SQL reads shell days: a 20-day average, a membership list, a dated consensus.
ESTIMATES = "ext_analyst_estimates_screener_estimates_daily"
READ_SHELL_DAYS = ("broad_market_constituents", "sp500_membership_periods", ESTIMATES)
EXTENSION = ["analyst_estimates"]
CONSENSUS, ACTUALS = "ext_analyst_estimates_analyst_consensus_asof", "ext_analyst_estimates_analyst_actuals"
FILES = {"ary_derived_restated": SCHEMA / "172-schema-ary_derived_restated.sql",
         "art_derived_restated": SCHEMA / "173-schema-art_derived_restated.sql",
         SCREENER: SCHEMA / "176-schema-screener_price_tech_daily.sql",
         "broad_market_constituents": SCHEMA / "20-schema-broad_market_constituents.sql",
         "sp500_membership_periods": SCHEMA / "21-schema-sp500_membership_periods.sql",
         ESTIMATES: SCHEMA.parent / "extensions" / "analyst_estimates" / "197-schema-screener_estimates_daily.sql"}

#: The copy of ``build_state`` the Lead takes before the first step.
COPY = "build_state_before_rekey"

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


#: What 0135 rule 6 changed in the screener view's SELECT.
_TYPE_NOW = """multiIf(
        c.category = '', 'unknown',
        stc.admitted = 1, stc.security_type,
        t.security_type
    ) AS security_type"""
_TYPE_THEN = "if(stc.admitted = 1, stc.security_type, t.security_type) AS security_type"


def _screener_as_at_1c234724(text):
    assert text.count(_TYPE_NOW) == 1
    return text.replace(_TYPE_NOW, _TYPE_THEN)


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


def _specs(targets=TARGETS, modules=None):
    specs = {s.target: s for s in discover_transform_specs(modules=modules)
             if s.target in targets and s.shape == "view"}
    assert set(specs) == set(targets)
    return specs


class Recorder:
    def __init__(self):
        self.targets = set()

    def __call__(self, step, node, chunk):
        if step == "insert":
            self.targets.add(node.target)


def _populator(client, bodies=None, modules=None):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator(modules)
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


def _load_sources(client, unclassified=()):
    # The ranks are dated by period end, and a piece is a date something was filed: as in the
    # vendor's data, some filing (AAA's late one for 2020) falls on each period end.
    client.command("INSERT INTO tickers " + _values(
        "`table`, permaticker, ticker, name, category, sector, industry, siccode",
        [("SEP", str(k), t, t, "Domestic Common Stock", "Technology", "Software", "7372")
         for k, t in enumerate(VALUES)]))
    client.command("INSERT INTO actions " + _values(
        "date, action, ticker, name", [(LISTED, "listed", "SHEL", "x"), (MERGER, "spacmerger", "SHEL", "x")]))
    client.command("INSERT INTO daily_price_sequence " + _values(
        "date, trade_day_num", [(d, k) for k, d in enumerate(DAYS, 1)]))
    client.command("INSERT INTO sep " + _values(
        "ticker, date, open, high, low, close, volume, closeadj, closeunadj",
        [(t, d, 10, 10, 10, 10, 100, 10, 10) for t in VALUES for d in DAYS]))
    # daily_metrics is built through the gate, so it has no SHEL row in the shell window.
    client.command("INSERT INTO daily_metrics " + _values(
        "ticker, date", [(t, d) for t in VALUES for d in DAYS if (t, d) != ("SHEL", IN_SHELL)]))
    client.command("INSERT INTO ticker_classification_daily " + _values(
        "ticker, date, sector, industry, category",
        [(t, "1970-01-01", "Technology", "Software", "Domestic Common Stock") for t in VALUES if t not in unclassified]))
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


def _create(name, tables, ddl):
    """An empty database with the tables, ``build_state`` and the gate as the code now has it."""
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {name}")
    admin.command(f"CREATE DATABASE {name}")
    client = _connect(name)
    for table in tables:
        client.command(ddl(table))
    for path in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
        for statement in split_sql_statements((SCHEMA / path).read_text(encoding="utf-8")):
            client.command(statement)
    for statement in gate_statements():
        client.command(statement)
    return client


def _build_as_1c234724(client, old, modules=None):
    """Build ``old``'s targets from its SQL, recorded as 1c234724 recorded them, the gate its view."""
    for spec in old.values():
        client.command(spec.create_ddl)
    pop = _populator(client, {s.view_name: s.body for s in old.values()}, modules)
    pop._check_ticker_gate = lambda: None  # the build this repairs passed no guard for the two tables
    assert pop.populate_metrics(end_date=str(TODAY), lineage=True, metrics_to_process=list(old))

    # Recorded as 1c234724 recorded it: the hash with the whole gate file, and no shell days.
    for target, spec in old.items():
        client.command(
            "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, "
            "build_id, built_at) SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, "
            f"{gate_rekey.old_code_fingerprint(spec.body)}, mapFilter((k, v) -> k != 'admitted_tickers', input_fp), "
            f"build_id, addMilliseconds(built_at, 1) FROM build_state FINAL WHERE `table` = '{target}'")
    client.command("ALTER TABLE build_state DELETE WHERE `table` = 'admitted_tickers' SETTINGS mutations_sync = 2")
    client.command(f"CREATE TABLE {COPY} AS build_state")
    client.command(f"INSERT INTO {COPY} SELECT * FROM build_state FINAL")
    client.command("DROP TABLE admitted_tickers")
    client.command("DROP VIEW admitted_tickers_definition")
    (view,) = [s for s in split_sql_statements(gate_rekey.OLD_GATE_FILE) if "CREATE VIEW" in s]
    client.command(view)


@pytest.fixture
def service(sigmarail_clickhouse_service, tmp_path, monkeypatch):
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    monkeypatch.setenv("SIGMARAIL_REFRESH_STATE_DIR", str(tmp_path))
    yield
    for name in (DB, FRESH):
        _connect().command(f"DROP DATABASE IF EXISTS {name}")


@pytest.fixture
def staged(request, service):
    """The tables as 1c234724 built and recorded them, with ``admitted_tickers`` still a view.

    A parameter names the tickers with no dated classification.
    """
    client = _create(DB, SOURCES + TARGETS, database.declared_create_table)
    _load_sources(client, getattr(request, "param", ()))
    sleep(1.1)  # a part's time is in whole seconds: the build starts after the load's second
    old = {t: dataclasses.replace(s, body=_as_at_1c234724(s.body), create_ddl=_as_at_1c234724(s.create_ddl))
           if t in RESTATED else s for t, s in _specs().items()}
    old[SCREENER] = dataclasses.replace(
        old[SCREENER], body=_screener_as_at_1c234724(old[SCREENER].body),
        create_ddl=_screener_as_at_1c234724(old[SCREENER].create_ddl))
    _build_as_1c234724(client, old)
    # A price correction loaded since: one piece is stale by its input.
    client.command("INSERT INTO sep " + _values(
        "ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated",
        [("AAA", AFTER, 10, 12, 10, 12, 100, 12, 12, "2099-01-01 00:00:00")]))
    return client


@pytest.fixture
def schema(monkeypatch):
    """The schema load a run does first, on this database: the gate's file and the two tables'."""
    names = {"security_type_map", *RESTATED}
    files = [ticker_gate.GATE_SCHEMA_FILE, *(FILES[t] for t in RESTATED)]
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


def _stale(client, modules=None):
    """Each stale piece as (table, ticker, period_start), and its cause."""
    pop = _populator(client, modules=modules)
    specs = pop._get_transform_specs(None)
    driver = lineage.Driver(pop, specs, specs, lineage.effective_today(client, TODAY), TODAY,
                            bodies=pop._view_bodies(), log=lambda line: None)
    return {(node.target, ticker, start): cause for node in driver.nodes
            for ticker, start, _, cause, _ in lineage.query_staleness(client, node, driver._inputs(node))}


def _from_nothing(client, sources, targets, modules=None):
    """The targets built from nothing by the code as it is, from the same source rows."""
    fresh = _create(FRESH, sources + targets, lambda table: f"CREATE TABLE {table} AS {DB}.{table}")
    for table in sources + ("actions",):
        fresh.command(f"INSERT INTO {table} SELECT * FROM {DB}.{table}")
    for spec in _specs(targets, modules).values():
        fresh.command(spec.create_ddl)
    assert _populator(fresh, modules=modules).populate_metrics(
        end_date=str(TODAY), lineage=True, metrics_to_process=list(targets))
    return fresh


def _table(client, table, where="1", source=None):
    """A table's rows (or ``source``'s, in its columns), without when and by which run each was written."""
    skip = {"lastupdated", "build_id", "last_populated"}
    columns = [name for (name,) in _rows(client, "SELECT name FROM system.columns WHERE database = currentDatabase() "
                                                 f"AND `table` = '{table}' ORDER BY position") if name not in skip]
    source = source or (table if table == "broad_market_constituents" else f"{table} FINAL")
    return _rows(client, f"SELECT {', '.join(f'toString({c})' for c in columns)} FROM {source} "
                         f"WHERE {where} ORDER BY ALL")


def _shell_entries(client, targets):
    """Each recorded piece's shell-day entry, None when it has none."""
    return {row[:3]: row[3] for row in _rows(
        client, "SELECT `table`, ticker, period_start, if(mapContains(input_fp, 'admitted_tickers'), "
                "toNullable(input_fp['admitted_tickers']), NULL) FROM build_state FINAL "
                f"WHERE `table` IN {tuple(targets)} ORDER BY ALL")}


def _hashes(client):
    return _rows(client, "SELECT `table`, ticker, period_start, code_fp, build_id, built_at FROM build_state FINAL "
                         f"WHERE `table` IN {TARGETS} ORDER BY ALL")


WITH_SHELL = {"AAA": 0.0, "SHEL": 33.3333, "BBB": 66.6667, "CCC": 100.0}
WITHOUT_SHELL = {"AAA": 0.0, "BBB": 50.0, "CCC": 100.0}


#: Each file as it was at 1c234724: its size in bytes and its SHA-256. A checkout without history
#: (CI's) does not hold the commit, so the tests below assert against these.
AT_1C234724 = {
    "ary_derived_restated": (6202, "e2fbf797ddfac742b3b6ed5c7d36189ad4034d0cf42b16cd4cc9343a3388e6c0"),
    "art_derived_restated": (4792, "3d929d699ca3ad2a7fc23a86fe593839f32dbcf777aa6f8befe2be1d2973bd5a"),
    SCREENER: (29556, "b11512eac0738f8b94ef83beb05b84e2fcec926d56eefe4bf26ba6194c80a050"),
    "broad_market_constituents": (3265, "dfc068ead8008f3513294b83a138be5636b480e76826671625a2d6465cb536ca"),
    "sp500_membership_periods": (12613, "d7a24fc38e288754740caeb82ea5c80ea53f65852e4dbd74dff2836ed099e816"),
    ESTIMATES: (18642, "fc98c81e5d270229c8137d74ce5ad64d1bb47a58e0b3b28e201d93c5de6bdf8c"),
}
#: The screener file's view at that commit, normalised: what the type-case test compares.
SCREENER_VIEW_AT_1C234724 = (13290, "a369965326a7129ee2c3dddd1cfe04d6d16902396313f3234deea06c5e575cce")


def _digest(text):
    return len(text.encode("utf-8")), hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now(target):
    return FILES[target].read_text(encoding="utf-8")


def _view(text):
    return normalise_sql(text[text.index("CREATE VIEW"):])


def _at_1c234724(target):
    """The target's file in that commit, or None in a checkout that does not hold it."""
    shown = subprocess.run(["git", "show", f"1c234724:{FILES[target].relative_to(ROOT)}"], cwd=ROOT,
                           capture_output=True, text=True)
    return None if shown.returncode else shown.stdout


def _assert_is_file_at_1c234724(target, text):
    """``text`` is the target's file at the commit: by its digest, and by the commit where it is held."""
    assert _digest(text) == AT_1C234724[target]
    then = _at_1c234724(target)
    if then is not None:  # a shallow checkout does not hold the commit; the digest above does
        assert then == text


def test_the_type_case_is_the_only_change_to_the_screener_views_sql_since_1c234724():
    now = _view(_now(SCREENER))
    assert now.count(normalise_sql(_TYPE_NOW)) == 1
    assert _digest(now.replace(normalise_sql(_TYPE_NOW), _TYPE_THEN)) == SCREENER_VIEW_AT_1C234724
    then = _at_1c234724(SCREENER)
    if then is not None:  # the digests are that commit's
        assert _digest(then) == AT_1C234724[SCREENER]
        assert _digest(_view(then)) == SCREENER_VIEW_AT_1C234724


def test_the_rekeys_old_screener_sql_is_the_one_at_1c234724():
    spec = _specs()[SCREENER]
    assert gate_rekey.old_screener_body(spec.body) is not None
    assert normalise_sql(gate_rekey.old_screener_body(spec.body)) == normalise_sql(_screener_as_at_1c234724(spec.body))
    assert gate_rekey.old_screener_body(spec.body.replace("dp.closeunadj", "dp.close")) is None, "another edit"


@pytest.mark.parametrize("target", READ_SHELL_DAYS)
def test_the_sql_of_the_tables_that_read_shell_days_is_the_file_at_1c234724(target):
    _assert_is_file_at_1c234724(target, _now(target))


@pytest.mark.parametrize("target", RESTATED)
def test_the_old_sql_is_the_file_at_1c234724(target):
    _assert_is_file_at_1c234724(target, _as_at_1c234724(_now(target)))


def test_before_the_schema_is_loaded_the_rekey_refuses_and_names_the_rebuild_that_loads_it(staged):
    """The re-key run first, on the database as 1c234724 left it: the gate is still its view."""
    before = _hashes(staged)
    with pytest.raises(gate_rekey.RekeyRefused, match="the schema of the stored gate is not loaded. Run --rebuild of "
                                                      "ary_derived_restated and art_derived_restated first"):
        gate_rekey.rekey(_populator(staged), copy=COPY, log=lambda line: None)
    assert _hashes(staged) == before, "nothing written"
    assert _rows(staged, "SELECT name, engine FROM system.tables WHERE database = currentDatabase() "
                         "AND name LIKE 'admitted_tickers%'") == [("admitted_tickers", "View")], "nor the gate"


def test_before_the_two_tables_are_rebuilt_the_guard_refuses_the_rekey_and_names_only_them(staged, schema):
    assert schema()
    before = _hashes(staged)
    with pytest.raises(gate_rekey.RekeyRefused) as refused:
        gate_rekey.rekey(_populator(staged), copy=COPY, log=lambda line: None)
    named = {table for table in TARGETS if table in str(refused.value)}
    assert named == set(RESTATED), str(refused.value)
    assert _hashes(staged) == before, "nothing written"


def _copy_as(client, statement):
    client.command(f"DROP TABLE IF EXISTS {COPY}")
    client.command(statement)


@pytest.mark.parametrize("copy, made, message", [
    ("build_state", None, "'build_state' does not name a copy of build_state. Make one with CREATE TABLE"),
    ("build_state; DROP TABLE sep", None, "does not name a copy of build_state"),
    ("no_such_table", None, "there is no table no_such_table. Make one with CREATE TABLE"),
    (COPY, f"CREATE VIEW {COPY} AS SELECT * FROM build_state",
     r"build_state_before_rekey \(View\) is not a stored table with build_state's engine, keys and columns"),
    (COPY, f"CREATE TABLE {COPY} ENGINE = MergeTree ORDER BY (`table`, kind, ticker, period_start, period_end) "
           "AS SELECT * FROM build_state FINAL",
     r"build_state_before_rekey \(MergeTree\) is not a stored table with build_state's engine"),
    (COPY, f"CREATE TABLE {COPY} ENGINE = ReplacingMergeTree(built_at) ORDER BY (`table`, kind, ticker, period_start) "
           "AS SELECT * FROM build_state FINAL",
     r"build_state_before_rekey \(ReplacingMergeTree\) is not a stored table with build_state's engine, keys"),
    (COPY, f"CREATE TABLE {COPY} ENGINE = ReplacingMergeTree(built_at) "
           "ORDER BY (`table`, kind, ticker, period_start, period_end) "
           "AS SELECT * EXCEPT (fp_cols) FROM build_state FINAL",
     r"build_state_before_rekey \(ReplacingMergeTree\) is not a stored table with build_state's engine, keys"),
], ids=["build_state itself", "a bad name", "no table", "a view", "another engine", "other keys", "other columns"])
def test_the_rekey_refuses_a_copy_that_could_not_put_build_state_back(staged, schema, copy, made, message):
    """A view over build_state holds every row and keeps none; another engine cannot be put back."""
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    if made:
        _copy_as(staged, made)
    before = _hashes(staged)
    with pytest.raises(gate_rekey.RekeyRefused, match=message):
        gate_rekey.rekey(_populator(staged), copy=copy, log=lambda line: None)
    assert _hashes(staged) == before, "nothing written"


#: One piece of the copy made to differ from build_state's row, in one column the re-key copies.
_ONE_PIECE = "`table` = 'daily_prices' AND ticker = 'BBB'"


@pytest.mark.parametrize("change", [
    "fp = fp + 1",
    "code_fp = code_fp + 1",
    "build_id = concat(build_id, '0')",
    "fp_cols = mapApply((k, v) -> (k, v + 1), fp_cols)",
    "input_fp = mapApply((k, v) -> (k, v + 1), input_fp)",
], ids=["fp", "code_fp", "build_id", "fp_cols", "input_fp"])
def test_the_rekey_refuses_a_copy_whose_row_differs_in_any_column_it_keeps(staged, schema, change):
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    pieces = _rows(staged, f"SELECT count() FROM build_state FINAL WHERE {_ONE_PIECE}")[0][0]
    assert pieces == 3, "BBB's prices are three pieces"
    staged.command(f"ALTER TABLE {COPY} UPDATE {change} WHERE {_ONE_PIECE} SETTINGS mutations_sync = 2")
    before = _hashes(staged)
    with pytest.raises(gate_rekey.RekeyRefused, match=(
            r"build_state_before_rekey does not hold every row the re-key would move, as it is now: "
            r"daily_prices \(3 pieces\)\. Copy build_state again first")):
        gate_rekey.rekey(_populator(staged), copy=COPY, log=lambda line: None)
    assert _hashes(staged) == before, "nothing written"


def test_one_insert_into_a_table_the_gate_reads_refuses_as_a_load(staged, schema):
    """The insert drops replaced rows itself, so its part is at level 1 and no merge wrote it."""
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    sleep(1.1)
    staged.command("SYSTEM STOP MERGES actions")
    try:
        staged.command("INSERT INTO actions SELECT * REPLACE (ticker || 'X' AS ticker) FROM actions LIMIT 1")
        assert _rows(staged, "SELECT level, min_block_number = max_block_number FROM system.parts WHERE database = "
                             "currentDatabase() AND `table` = 'actions' AND active "
                             "ORDER BY modification_time DESC LIMIT 1") == [(1, 1)]
        before = _hashes(staged)
        with pytest.raises(gate_rekey.RekeyRefused, match=(
                r"That part is a load \(actions at .*Rebuild these tables with --rebuild first")):
            gate_rekey.rekey(_populator(staged), copy=COPY, log=lambda line: None)
        assert _hashes(staged) == before, "nothing written"
    finally:
        staged.command("SYSTEM START MERGES actions")


def test_a_merge_of_a_table_the_gate_reads_refuses_and_says_a_rebuild_is_not_the_first_step(staged, schema):
    """A merge writes a new part and no row: the part's time moves, and no load can be ruled out."""
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    sleep(1.1)
    staged.command("OPTIMIZE TABLE actions FINAL")
    assert _rows(staged, "SELECT min(level) > 1 FROM system.parts WHERE database = currentDatabase() "
                         "AND `table` = 'actions' AND active") == [(1,)]
    before = _hashes(staged)
    with pytest.raises(gate_rekey.RekeyRefused) as refused:
        gate_rekey.rekey(_populator(staged), copy=COPY, log=lambda line: None)
    message = str(refused.value)
    assert "That part was written by a background merge (actions at " in message
    assert "A rebuild is not the first step: see whether a load of actions, tickers or security_type_map ran" in message
    assert "That part is a load" not in message
    assert f"daily_prices ({sum(row[0] == 'daily_prices' for row in before):,} pieces)" in message
    assert _hashes(staged) == before, "nothing written"


def test_restoring_the_copy_brings_the_old_hashes_back_and_every_piece_reads_stale(staged, schema):
    """The undo the command prints. Inserting the copy's rows back would leave the re-key in place."""
    at_copy = _rows(staged, f"SELECT * FROM {COPY} FINAL ORDER BY ALL")
    first = _builds(staged)
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    lines = []
    gate_rekey.rekey(_populator(staged), copy=COPY, log=lines.append)
    assert not any(cause == "code" for cause in _stale(staged).values())
    undo = f"replace build_state's contents with the copy's: ALTER TABLE build_state REPLACE PARTITION tuple() FROM {COPY}. "
    said = [i for i, line in enumerate(lines) if undo in line]
    first_move = min(i for i, line in enumerate(lines) if line.startswith("  ") and " rewritten" in line)
    assert len(said) == 2 and said[0] < first_move < said[1], "before the first move, and when the move is finished"
    assert lines[said[1]].startswith("The move is finished. To undo it")

    staged.command(gate_rekey.restore_sql(COPY))
    assert _rows(staged, "SELECT * FROM build_state FINAL ORDER BY ALL") == at_copy
    assert _rows(staged, f"SELECT * FROM {COPY} FINAL ORDER BY ALL") == at_copy, "the copy keeps its rows"
    assert _stale(staged) == {k: "code" for k in first}


def test_a_rekey_stopped_partway_is_finished_by_a_second_run(staged, schema, monkeypatch):
    """The first run stops after one table; the second moves the rest and rewrites none of the first."""
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    count = {t: sum(k[0] == t for k in _builds(staged)) for t in TARGETS}
    move, moved = gate_rekey._move_sql, []

    def stop_after_one(client, node, was, kinds):
        if moved:
            raise RuntimeError("stopped")
        moved.append(node.target)
        return move(client, node, was, kinds)

    monkeypatch.setattr(gate_rekey, "_move_sql", stop_after_one)
    with pytest.raises(RuntimeError, match="stopped"):
        gate_rekey.rekey(_populator(staged), copy=COPY, log=lambda line: None)
    monkeypatch.setattr(gate_rekey, "_move_sql", move)
    (done,) = moved
    partway = {key: row for key, *row in _rows(
        staged, "SELECT `table`, code_fp, built_at FROM build_state FINAL "
                f"WHERE `table` = '{done}' ORDER BY ALL")}
    assert {t for t, cause in ((k[0], c) for k, c in _stale(staged).items()) if cause == "code"} == (
        {"daily_prices", "daily_fundamentals_restated", SCREENER} - {done})

    results = {r.table: (r.rewritten, r.already, r.left) for r in gate_rekey.rekey(
        _populator(staged), copy=COPY, log=lambda line: None)}
    assert results == {
        t: (0, count[t], 0) if t in (*RESTATED, done) else (count[t], 0, 0) for t in TARGETS}
    assert {key: row for key, *row in _rows(
        staged, "SELECT `table`, code_fp, built_at FROM build_state FINAL "
                f"WHERE `table` = '{done}' ORDER BY ALL")} == partway, "the first table is not written again"
    assert not any(cause == "code" for cause in _stale(staged).values())


def test_a_failed_closing_report_says_the_move_finished_and_does_not_fail_the_run(staged, schema, monkeypatch):
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    count = {t: sum(k[0] == t for k in _builds(staged)) for t in TARGETS}

    def fail(*args, **kwargs):
        raise RuntimeError("the report's query failed")

    monkeypatch.setattr(lineage, "stale_counts", fail)
    lines = []
    results = gate_rekey.rekey(_populator(staged), copy=COPY, log=lines.append)
    monkeypatch.undo()
    assert {r.table: r.rewritten for r in results} == {
        t: 0 if t in RESTATED else count[t] for t in TARGETS}
    assert lines[-1] == (
        "The move is finished and stands. Only the report of the pieces left for the next populate failed "
        "(RuntimeError: the report's query failed). A populate with --plan gives that report; do not run the "
        "re-key again for it.")
    assert not any(cause == "code" for cause in _stale(staged).values())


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

    # A populate now, before the re-key, would rebuild every piece of the other three: each is stale
    # by its hash, and no piece of the two just rebuilt is stale.
    assert _stale(staged) == {k: "code" for k in rebuilt if k[0] not in RESTATED}

    # 2. The re-key moves the other three, and reports what it leaves.
    lines = []
    results = {r.table: r for r in gate_rekey.rekey(_populator(staged), copy=COPY, log=lines.append)}
    count = {t: sum(k[0] == t for k in rebuilt) for t in TARGETS}
    assert {t: (r.rewritten, r.already, r.left) for t, r in results.items()} == {
        "daily_prices": (count["daily_prices"], 0, 0),
        "daily_fundamentals_restated": (count["daily_fundamentals_restated"], 0, 0),
        SCREENER: (count[SCREENER], 0, 0),
        "ary_derived_restated": (0, count["ary_derived_restated"], 0),
        "art_derived_restated": (0, count["art_derived_restated"], 0),
    }
    rekeyed, stale = _builds(staged), _stale(staged)
    # Two causes, neither the shell days: AAA's corrected price, and the rebuilt ranks from the first
    # rebuilt period, 2021-12-31, on.
    assert {k[:2]: cause for k, cause in stale.items() if k[0] != "daily_fundamentals_restated"} == {
        ("daily_prices", "AAA"): "input:sep"}
    dates = {k[2] for k in rekeyed if k[0] == "daily_fundamentals_restated"}
    assert {k[2]: cause for k, cause in stale.items() if k[0] == "daily_fundamentals_restated"} == {
        day: "input:ary_derived_restated" if day < date(2022, 3, 31) else "input:art_derived_restated"
        for day in dates if day >= date(2021, 12, 31)}
    # What the re-key moved is what the code as it is builds from nothing, and is recorded so.
    fresh = _from_nothing(staged, SOURCES, TARGETS)
    entries, fresh_entries = _shell_entries(staged, TARGETS), _shell_entries(fresh, TARGETS)
    assert entries == fresh_entries and None not in entries.values()
    assert {k[0] for k, entry in entries.items() if k[1] == "SHEL" and entry} == {"daily_prices", SCREENER}
    for table in ("daily_prices", SCREENER):
        rows = _table(staged, table, "ticker != 'AAA'")
        assert len(rows) == 11 and rows == _table(fresh, table, "ticker != 'AAA'")
    assert [line for line in lines if "left for the next populate" in line and "daily_prices" in line]
    assert [line for line in lines if "left for the next populate" in line and "daily_fundamentals_restated" in line]

    # 3. The populate, whose guard passes, rebuilds those pieces and no other.
    assert _populate(staged) == {"daily_prices", "daily_fundamentals_restated", SCREENER}
    last = _builds(staged)
    # AAA's corrected price reaches its screener piece once daily_prices is rebuilt.
    corrected = {(SCREENER, t, start) for table, t, start in stale if table == "daily_prices" and t == "AAA"}
    assert len(corrected) == 1 and corrected <= set(last)
    assert {k for k in last if last[k] != rekeyed.get(k)} == set(stale) | corrected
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
    for table in TARGETS:
        rows = _table(staged, table)
        assert rows and rows == _table(fresh, table), table


@pytest.mark.parametrize("gone, loaded, window, prices, moved", [
    ("spacmerger", (date(2023, 3, 1), "spacmerger"), (LISTED, date(2023, 3, 1)), [BEFORE_SHELL], AFTER),
    (None, (date(2021, 6, 1), "spacmerger"), (LISTED, date(2021, 6, 1)), list(DAYS), IN_SHELL),
    ("listed", None, (None, None), list(DAYS), IN_SHELL),
], ids=["the merger moves later", "an earlier merger", "the listing is withdrawn"])
def test_after_the_rekey_a_load_of_actions_that_moves_a_window_rebuilds_the_pieces_it_reaches(
        staged, schema, gone, loaded, window, prices, moved):
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    gate_rekey.rekey(_populator(staged), copy=COPY, log=lambda line: None)
    assert not [k for k in _stale(staged) if k[:2] == ("daily_prices", "SHEL")], "nothing stale before the load"
    shel = "SELECT date FROM {} FINAL WHERE ticker = 'SHEL' ORDER BY date"
    for table in ("daily_prices", SCREENER):
        assert _rows(staged, shel.format(table)) == [(d,) for d in (BEFORE_SHELL, MERGER, AFTER)], table

    if gone:
        staged.command(f"ALTER TABLE actions DELETE WHERE action = '{gone}' SETTINGS mutations_sync = 2")
    if loaded:
        staged.command("INSERT INTO actions " + _values("date, action, ticker, name", [(*loaded, "SHEL", "x")]))
    _populator(staged).fingerprint_sources(TODAY, write_gate=True)
    assert _rows(staged, "SELECT shell_from, admitted_from FROM admitted_tickers WHERE ticker = 'SHEL'") == [window]
    pieces = _rows(staged, "SELECT period_start, period_end FROM build_state FINAL WHERE `table` = 'daily_prices' "
                           "AND kind = 'ticker_period' AND ticker = 'SHEL'")
    causes = {start: cause for (table, ticker, start), cause in _stale(staged).items()
              if (table, ticker) == ("daily_prices", "SHEL")}
    # Its piece holds no changed row of actions, so only the shell-day entry shows it.
    (start,) = [start for start, end in pieces if start <= moved <= end]
    assert causes[start] == "input:admitted_tickers", causes

    if window[0]:  # these three are loaded by hand here; a full populate rebuilds them through the gate too
        for table in ("ary", "art", "daily_metrics"):
            staged.command(f"ALTER TABLE {table} DELETE WHERE ticker = 'SHEL' AND date >= '{window[0]}' "
                           f"AND date < '{window[1]}' SETTINGS mutations_sync = 2")
    _populate(staged)
    assert _rows(staged, shel.format("daily_prices")) == [(d,) for d in prices]
    assert _stale(staged) == {}


#: SHEL trades 25 sessions as a shell with no volume, then 15 at 4,000,000 shares a session.
SESSIONS = [d for d in (date(2022, 5, 11) + timedelta(days=n) for n in range(56)) if d.weekday() < 5]
SHELL_SESSIONS = [d for d in SESSIONS if d < MERGER]
MERGED_SESSIONS = [d for d in SESSIONS if d >= MERGER]
SHELL_SOURCES = ("sep", "sfp", "tickers", "sp500", CONSENSUS, ACTUALS, SCREENER)


def _load_shell_day_sources(client):
    assert (len(SHELL_SESSIONS), len(MERGED_SESSIONS)) == (25, 15)
    client.command("INSERT INTO tickers " + _values(
        "`table`, permaticker, ticker, name, category, siccode, exchange, currency, firstpricedate, lastpricedate",
        [("SEP", str(k), t, t, "Domestic Common Stock", "7372", "NYSE", "USD", SESSIONS[0], SESSIONS[-1])
         for k, t in ((1, "AAA"), (2, "SHEL"))]))
    client.command("INSERT INTO actions " + _values(
        "date, action, ticker, name", [(LISTED, "listed", "SHEL", "x"), (MERGER, "spacmerger", "SHEL", "x")]))
    client.command("INSERT INTO sep " + _values(
        "ticker, date, open, high, low, close, volume, closeadj, closeunadj",
        [(t, d, 20, 20, 20, 20, 0 if t == "SHEL" and d < MERGER else 4_000_000, 20, 20)
         for t in ("AAA", "SHEL") for d in SESSIONS]))
    client.command("INSERT INTO sp500 " + _values(
        "date, action, ticker, name",
        [(date(2022, 3, 31), "historical", "AAA", "AAA"), (date(2022, 6, 1), "added", "SHEL", "SHEL")]))
    client.command(f"INSERT INTO {CONSENSUS} " + _values(
        "ticker, asof_date, available_at, vendor, metric, periodicity, relative_period, period_end_date, mean",
        [("SHEL", date(2022, 6, 1), "2022-06-01 09:00:00", "v", "eps", "Q", 0, date(2022, 6, 30), 1.5)]))
    client.command(f"INSERT INTO {ACTUALS} " + _values(
        "ticker, period_end_date, available_at, metric, vendor, reported, estimate_at_print, surprise_pct",
        [("SHEL", date(2022, 3, 31), "2022-06-02 09:00:00", "eps", "v", 1.25, 1.0, 0.25)]))
    client.command(f"INSERT INTO {SCREENER} " + _values(
        "ticker, date", [("AAA", d) for d in SESSIONS] + [("SHEL", d) for d in MERGED_SESSIONS]))


def test_tables_that_read_shell_days_hold_equal_rows_from_the_old_code_and_the_new(service):
    """Each reads SHEL's days as a shell, so its rows follow them: the entry the re-key records says
    which shell days a row was built with, not that its SQL drops them."""
    client = _create(DB, SHELL_SOURCES + READ_SHELL_DAYS,
                     lambda table: database.declared_create_table(table, EXTENSION))
    _load_shell_day_sources(client)
    sleep(1.1)
    _build_as_1c234724(client, _specs(READ_SHELL_DAYS, EXTENSION), EXTENSION)
    built = {t: _table(client, t) for t in READ_SHELL_DAYS}
    # The rows by hand. SHEL's 20-day dollar volume passes 20,000,000 on its fifth merged session:
    # 5 sessions of 80,000,000 over 20, the other 15 its shell days.
    assert MERGED_SESSIONS[4] == date(2022, 6, 21)
    assert _rows(client, "SELECT ticker, date FROM broad_market_constituents ORDER BY ALL") == (
        [("AAA", d) for d in SESSIONS] + [("SHEL", d) for d in MERGED_SESSIONS[4:]])
    assert _rows(client, "SELECT ticker, member_start_date, member_end_date FROM sp500_membership_periods FINAL "
                         "ORDER BY ALL") == [("AAA", date(2022, 3, 31), None), ("SHEL", date(2022, 6, 1), None)]
    assert _rows(client, f"SELECT ticker, date, eps_cq_mean, eps_last_reported FROM {ESTIMATES} FINAL ORDER BY ALL"
                 ) == [("SHEL", d, 1.5, 1.25) for d in MERGED_SESSIONS]
    # The old view gives the stored rows too: they were built through the stored gate.
    assert _rows(client, "SELECT ticker, date FROM xform_broad_market_constituents ORDER BY ALL") == _rows(
        client, "SELECT ticker, date FROM broad_market_constituents ORDER BY ALL")
    assert _rows(client, "SELECT * FROM xform_sp500_membership_periods ORDER BY ALL") == _rows(
        client, "SELECT * EXCEPT (build_id) FROM sp500_membership_periods FINAL ORDER BY ALL")
    view = _specs([ESTIMATES], EXTENSION)[ESTIMATES].view_name
    assert _table(client, ESTIMATES, source=(
        f"{view}(chunk_start_date = '{SESSIONS[0]}', chunk_end_date = '{SESSIONS[-1]}')")) == built[ESTIMATES]

    client.command("DROP VIEW admitted_tickers")
    for statement in gate_statements():
        client.command(statement)
    results = gate_rekey.rekey(_populator(client, modules=EXTENSION), copy=COPY, log=lambda line: None)
    assert {r.table for r in results if r.rewritten and not r.left} == set(READ_SHELL_DAYS)
    assert _stale(client, EXTENSION) == {}, "nothing for a populate to rebuild"
    assert {t: _table(client, t) for t in READ_SHELL_DAYS} == built

    fresh = _from_nothing(client, SHELL_SOURCES, READ_SHELL_DAYS, EXTENSION)
    assert {t: _table(fresh, t) for t in READ_SHELL_DAYS} == built
    entries = _shell_entries(client, READ_SHELL_DAYS)
    assert entries == _shell_entries(fresh, READ_SHELL_DAYS)
    assert {k[0] for k, entry in entries.items() if entry} == set(READ_SHELL_DAYS)


@pytest.mark.parametrize("staged", [("BBB",)], indirect=True, ids=["BBB has no dated classification"])
def test_a_screener_row_that_would_change_type_leaves_the_table_stale_and_is_counted(staged, schema):
    types = f"SELECT ticker, date, category, security_type FROM {SCREENER} FINAL WHERE ticker = 'BBB' ORDER BY date"
    assert _rows(staged, types) == [("BBB", d, "", "common_stock") for d in DAYS]
    assert _populator(staged).rebuild_and_swap(list(RESTATED), schema=schema) == 0
    before = [row for row in _hashes(staged) if row[0] == SCREENER]
    assert before

    lines = []
    results = {r.table: r for r in gate_rekey.rekey(_populator(staged), copy=COPY, log=lines.append)}
    assert (results[SCREENER].rewritten, results[SCREENER].already, results[SCREENER].left) == (0, 0, len(before))
    assert [line for line in lines if SCREENER in line and "4 rows" in line], lines
    assert results["daily_prices"].left == 0, "the other tables are moved"
    assert [row for row in _hashes(staged) if row[0] == SCREENER] == before
    stale = {k: cause for k, cause in _stale(staged).items() if k[0] == SCREENER}
    assert len(stale) == len(before) and set(stale.values()) == {"code"}

    _populate(staged)
    assert _rows(staged, types) == [("BBB", d, "", "unknown") for d in DAYS]
    assert _stale(staged) == {}
