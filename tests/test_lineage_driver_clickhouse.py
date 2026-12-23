"""The lineage driver rebuilds exactly the stale pieces (ADR 0068 rules 5-9 and 11; #412).

Each test starts from one baseline: a database with the synthetic SEP/SFP/TICKERS rows from
``sigmarail_test``, the transforms behind ``daily_metrics``, ``daily_metrics_derived`` and
``weekly_metrics`` plus three date-grain targets, and one lineage run that built them all. A test
changes the sources (or a view), runs the driver and checks what it rebuilt; it then checks every
target against a fresh full rebuild of the same sources in a second database, and that the
weekly audit passes. Periods are cut as on ``TODAY``.
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from datetime import date, timedelta
from time import monotonic
from time import sleep as real_sleep  # bound before the no_waits fixture replaces time.sleep

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import gate_rekey
from sigmarail import lineage
from sigmarail import ticker_gate
from sigmarail.lineage_audit import audit
from sigmarail.populate import CHUNK_SIZE_LADDER as LADDER
from tests.support.query_size import SizeGuard
from tests.support.ticker_gate import install_gate

pytestmark = pytest.mark.integration

SOURCE_DB = "sigmarail_test"
DB = "t412_lineage"
BASE_DB = "t412_lineage_base"
FRESH_DB = "t412_lineage_fresh"
#: sp500_membership_periods: breadth's S&P 500 members (ADR 0130), copied as built in the source database.
SOURCES = ("sep", "sfp", "tickers", "sp500_membership_periods")
TARGETS = (
    "broad_market_constituents", "daily_price_sequence", "daily_prices", "daily_metrics",
    "weekly_metrics", "daily_metrics_derived", "broad_market_breadth",
)
TICKER_TARGETS = ("daily_prices", "daily_metrics", "weekly_metrics", "daily_metrics_derived")
TODAY = date(2024, 12, 31)


def _connect(database=None):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database or "default",
    )


def _one(client, sql, **parameters):
    return client.query(sql, parameters=parameters).result_rows[0][0]


def _view_specs():
    from sigmarail.transform_sql import discover_transform_specs

    specs = {s.target: s for s in discover_transform_specs() if s.target in TARGETS and s.shape == "view"}
    assert set(specs) == set(TARGETS)
    return specs


def _create_database(admin, database, views):
    """An empty database with the sources' and targets' tables, build_state, the gate and the views."""
    from sigmarail.config import get_schema_files
    from sigmarail.sql_script import split_sql_statements

    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    for table in SOURCES + TARGETS:
        admin.command(f"CREATE TABLE {database}.{table} AS {SOURCE_DB}.{table}")
    client = _connect(database)
    for name in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
        schema = next(path for path in get_schema_files() if path.name == name)
        for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
            client.command(statement)
    install_gate(client, actions_from=SOURCE_DB)  # every target takes its tickers from the gate (ADR 0135)
    for name, ddl in views.items():
        client.command(f"DROP VIEW IF EXISTS {name}")
        client.command(ddl)
    return client


def _copy(admin, source_db, target_db, tables):
    for table in tables:
        admin.command(f"TRUNCATE TABLE {target_db}.{table}")
        admin.command(f"INSERT INTO {target_db}.{table} SELECT * FROM {source_db}.{table}")


class Recorder:
    """Records each chunk the driver runs, and stops at one write step when asked."""

    def __init__(self, stop=None):
        self.chunks = []
        self.stop = stop  # (step, target)
        self.stopped = False

    def __call__(self, step, node, chunk):
        if step == "insert":
            self.chunks.append((node.target, chunk))
        if self.stop and not self.stopped and self.stop == (step, node.target if node else None):
            self.stopped = True
            raise RuntimeError(f"stopped at {step} in {node.target} (test)")

    def targets(self):
        return {target for target, _ in self.chunks}

    def of(self, target):
        return [chunk for t, chunk in self.chunks if t == target]


def _populator(client, today=TODAY, hook=None, bodies=None):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator()
    pop.client = SizeGuard(client)  # ADR 0127 rule 9: no query grows with the work
    pop._refresh_client = lambda: None  # keep the isolated client
    pop._refresh_screens = lambda: None  # no stored screens in this database
    pop._check_ticker_gate = lambda: None  # the gate check is tested in tests/test_ticker_gate.py
    pop._lineage_today = today
    if hook is not None:
        pop._lineage_hook = hook
    if bodies is not None:
        pop._view_bodies = lambda: bodies
        pop._register_scheduled_views = lambda specs: None  # the test registered its own view
    return pop


def _run(client, *, today=TODAY, stop=None, bodies=None, **options):
    recorder = Recorder(stop)
    pop = _populator(client, today, recorder, bodies)
    options.setdefault("metrics_to_process", list(TARGETS))
    pop.populate_metrics(end_date=str(today), lineage=True, **options)
    return recorder


#: A load stamp under another name: compared like lastupdated, it would differ on every write.
STAMPS = {"last_populated"}


def _shape(client, table):
    skip = STAMPS
    columns = [c for c in fpm.table_columns(client, table) if c.name not in skip]
    keys, final = fpm.table_shape(client, table)
    return columns, keys, final


def _fingerprints(client):
    """Each target's whole-table fingerprint (FINAL, without lastupdated, build_id and STAMPS)."""
    result = {}
    for table in TARGETS:
        columns, keys, final = _shape(client, table)
        rows = fpm.piece_fingerprints(client, fpm.fingerprint_query(table, "table", columns, keys, final=final))
        result[table] = next(iter(rows.values()))[0] if rows else None
    return result


def _stale(client, today=TODAY, bodies=None):
    """Stale pieces per target, by cause, as build_state shows them now (``bodies``: the views' SELECTs)."""
    pop = _populator(client, today)
    specs = pop._get_transform_specs(None)
    driver = lineage.Driver(pop, specs, specs, lineage.effective_today(client, today), today,
                            bodies=bodies or pop._view_bodies(), log=lambda line: None)
    return {r.target: r.counts for r in driver.plan() if r.counts}


@pytest.fixture(scope="module")
def chain(global_client, tmp_path_factory):
    """The baseline: every source row, built once by the driver, kept in BASE_DB."""
    os.environ["SIGMARAIL_REFRESH_STATE_DIR"] = str(tmp_path_factory.mktemp("lineage-state"))
    specs = _view_specs()
    views = {s.view_name: s.create_ddl for s in specs.values()}
    admin = _connect()
    client = _create_database(admin, DB, views)
    try:
        for table in SOURCES:
            client.command(f"INSERT INTO {table} SELECT * FROM {SOURCE_DB}.{table}")
        recorder = _run(client)
        assert recorder.targets() == set(TARGETS), "the first run builds every target"
        assert _stale(client) == {}, "the first run leaves nothing stale"
        base = _create_database(admin, BASE_DB, {})
        base.close()
        _copy(admin, DB, BASE_DB, SOURCES + TARGETS + ("build_state",))
        yield {"admin": admin, "client": client, "specs": specs, "views": views}
    finally:
        client.close()
        for database in (DB, BASE_DB, FRESH_DB):
            admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()
        os.environ.pop("SIGMARAIL_REFRESH_STATE_DIR", None)


@pytest.fixture
def db(chain):
    """The baseline, restored for each test."""
    admin, client = chain["admin"], chain["client"]
    for name, ddl in chain["views"].items():
        client.command(f"DROP VIEW IF EXISTS {name}")
        client.command(ddl)
    _copy(admin, BASE_DB, DB, SOURCES + TARGETS + ("build_state",))
    _copy(admin, SOURCE_DB, DB, ("actions",))  # the gate's actions, as the baseline was built on
    ticker_gate.write_gate(client)  # the stored gate, as the baseline's run wrote it (ADR 0135 rule 12)
    return chain


_FRESH = {"key": None, "fingerprints": None}


def _date_diff(client, table):
    """Dates whose rows differ between this database and the fresh rebuild."""
    columns, keys, final = _shape(client, table)
    _, date_column = fpm._piece_shape(columns, keys)
    if not date_column:
        return "no date column"
    pieces = []
    for database in (DB, FRESH_DB):
        sql = fpm.fingerprint_query(table, "date", columns, keys, date_column=date_column, final=final,
                                    database=database)
        pieces.append({k[3]: v[0] for k, v in fpm.piece_fingerprints(client, sql).items()})
    ours, fresh = pieces
    dates = sorted(d for d in set(ours) | set(fresh) if ours.get(d) != fresh.get(d))
    return f"{len(dates)} dates differ, from {dates[:8]}"


def _assert_matches_fresh(chain, views=None, bodies=None, today=TODAY):
    """Every target equals a full rebuild of the same sources, and the audit passes.

    A full rebuild depends only on the sources, the gate's actions and the views, so tests that
    end on the same rows share its fingerprints.
    """
    admin, client = chain["admin"], chain["client"]
    views = views or chain["views"]
    sources = []
    for table in SOURCES + ("actions",):
        rows = fpm.piece_fingerprints(client, fpm.table_fingerprint_query(client, table, "table"))
        sources.append(next(iter(rows.values()))[0] if rows else None)
    key = (tuple(sources), tuple(sorted(views.items())))
    ours = _fingerprints(client)
    differ = None
    if _FRESH["key"] != key:
        fresh = _create_database(admin, FRESH_DB, views)
        try:
            _copy(admin, DB, FRESH_DB, SOURCES + ("actions",))
            _run(fresh, bodies=bodies, today=today)
            _FRESH.update(key=key, fingerprints=_fingerprints(fresh))
            differ = {t: _date_diff(client, t) for t in TARGETS if ours[t] != _FRESH["fingerprints"][t]}
        finally:
            fresh.close()
            admin.command(f"DROP DATABASE IF EXISTS {FRESH_DB} SYNC")
    if differ is None:
        differ = {t: "differs" for t in TARGETS if ours[t] != _FRESH["fingerprints"][t]}
    assert not differ, differ
    assert _stale(client, today, bodies) == {}
    report = audit(client, TARGETS, apply=False)
    assert report.passed, [str(f) for f in report.findings] + list(report.errors.values())


def _restated_ticker(client):
    first = _one(client, "SELECT min(date) FROM sep")
    last = _one(client, "SELECT max(date) FROM sep")
    ticker = _one(
        client,
        "SELECT s.ticker FROM sep AS s FINAL INNER JOIN tickers AS t FINAL "
        "ON t.ticker = s.ticker AND t.`table` IN ('SEP', 'stocks') WHERE s.ticker != 'SPY' "
        "GROUP BY s.ticker HAVING min(s.date) = {f:Date} AND max(s.date) = {l:Date} ORDER BY s.ticker LIMIT 1",
        f=first, l=last,
    )
    return ticker, first, last


def _split(client, ticker, before):
    """A 2:1 split: the ticker's history before ``before`` is rescaled; closeunadj stays."""
    client.command(
        "INSERT INTO sep SELECT * REPLACE (open / 2 AS open, high / 2 AS high, low / 2 AS low, close / 2 AS close, "
        "volume * 2 AS volume, closeadj / 2 AS closeadj, now() AS lastupdated) "
        "FROM sep FINAL WHERE ticker = {t:String} AND date < {d:Date}",
        parameters={"t": ticker, "d": before},
    )


def _correct_close(client, ticker, since):
    """A price correction: the ticker's close from ``since`` on moves by 1%."""
    client.command(
        "INSERT INTO sep SELECT * REPLACE (close * 1.01 AS close, now() AS lastupdated) "
        "FROM sep FINAL WHERE ticker = {t:String} AND date >= {d:Date}",
        parameters={"t": ticker, "d": since},
    )


def _drop_day(client, ticker, before):
    """The vendor withdraws the ticker's last trading day before ``before``; returns that day."""
    day = _one(client, "SELECT max(date) FROM sep FINAL WHERE ticker = {t:String} AND date < {d:Date}",
               t=ticker, d=before)
    client.command("DELETE FROM sep WHERE ticker = {t:String} AND date = {d:Date}", parameters={"t": ticker, "d": day})
    return day


# --- split, restamp ----------------------------------------------------------------------------


def test_split_rebuilds_only_the_split_ticker_and_the_dates_it_moves(db):
    client = db["client"]
    ticker, first, last = _restated_ticker(client)
    split_date = first + (last - first) / 2
    _split(client, ticker, split_date)
    _populator(client).fingerprint_sources(today=TODAY)
    stale = _stale(client)
    assert set(stale) == {"broad_market_constituents", "daily_prices", "daily_metrics", "weekly_metrics"}, (
        "before the run, only the readers of sep are stale"
    )

    recorder = _run(client)
    for target in TICKER_TARGETS:
        chunks = recorder.of(target)
        assert chunks and all(_tickers(client, c) == (ticker,) for c in chunks), f"{target} rebuilds only {ticker}"
    assert "daily_price_sequence" not in recorder.targets(), "it reads only sep's keys"
    breadth = recorder.of("broad_market_breadth")
    assert breadth, "breadth reads the split ticker's prices across tickers"
    assert sum((c.end - c.start).days + 1 for c in breadth) < (last - first).days, "only the dates the split moves"
    _assert_matches_fresh(db)


def test_no_change_and_a_restamp_rebuild_nothing(db):
    client = db["client"]
    assert _run(client).chunks == [], "nothing changed"
    client.command("INSERT INTO sep SELECT * REPLACE (now() AS lastupdated) FROM sep FINAL")
    client.command("INSERT INTO sfp SELECT * REPLACE (now() AS lastupdated) FROM sfp FINAL")
    assert _run(client).chunks == [], "a restamp changes no fingerprint"


# --- crash and rerun ---------------------------------------------------------------------------

#: Stops in schedule order: after each transform that comes before daily_metrics, at each write
#: step of daily_metrics, after each later transform, then at the write steps of the date-grain
#: broad_market_breadth. Each run stops at the next one; the last run is not stopped.
CRASH_STEPS = (
    [("transform_done", t) for t in ("broad_market_constituents", "daily_price_sequence", "daily_prices")]
    + [(step, "daily_metrics") for step in ("insert", "partial_insert", "delete", "fingerprint", "state")]
    + [("transform_done", t) for t in ("daily_metrics", "weekly_metrics", "daily_metrics_derived")]
    + [(step, "broad_market_breadth") for step in ("insert", "delete", "fingerprint", "state")]
)


def _stopping_populator(client, step, target):
    """A populator that stops at ``step`` in ``target``; ``partial_insert`` writes half a chunk first."""
    from sigmarail.populate import DataPopulator

    recorder = Recorder(None if step == "partial_insert" else (step, target))
    pop = _populator(client, hook=recorder)
    if step == "partial_insert":
        real = DataPopulator._execute_transform_for_chunk_with_recovery.__get__(pop)

        def partial(spec, start, end, size, merge_table=None):
            if merge_table == target:
                first, last = date.fromisoformat(start), date.fromisoformat(end)
                real(spec, start, (first + (last - first) / 2).isoformat(), size,
                     merge_table=merge_table)
                recorder.stopped = True
                raise RuntimeError(f"stopped part way through {target} (test)")
            return real(spec, start, end, size, merge_table=merge_table)

        pop._execute_transform_for_chunk_with_recovery = partial
    return pop, recorder


def test_a_stop_at_every_step_is_completed_by_the_next_run(db):
    client = db["client"]
    ticker, _, last = _restated_ticker(client)
    _correct_close(client, ticker, date(last.year, last.month - 1, 1))  # two month pieces
    finished = set()
    for step, target in CRASH_STEPS:
        pop, recorder = _stopping_populator(client, step, target)
        with pytest.raises(RuntimeError, match="stopped"):
            pop.populate_metrics(end_date=str(TODAY), metrics_to_process=list(TARGETS), lineage=True)
        assert recorder.stopped, (step, target)
        assert not recorder.targets() & finished, f"before {step} in {target}: finished transforms ran again"
        if step == "state":
            # Half of the stopped chunk's state rows were written: those pieces are current.
            assert recorder.of(target), "the stopped chunk ran"
        if step == "transform_done":
            finished.add(target)
    rerun = _run(client)
    assert not rerun.targets() & finished
    assert rerun.of("broad_market_breadth"), "the last stop left breadth's pieces stale"
    _assert_matches_fresh(db)


# --- manual runs -------------------------------------------------------------------------------


def test_a_manual_run_leaves_its_downstream_stale_for_the_next_run(db):
    client = db["client"]
    ticker, first, last = _restated_ticker(client)
    _split(client, ticker, first + (last - first) / 2)
    manual = _run(client, metrics_to_process=["daily_metrics"], force_refresh=True, tickers=[ticker])
    assert manual.targets() == {"daily_metrics"} and all(_tickers(client, c) == (ticker,) for c in manual.of("daily_metrics"))

    stale = _stale(client)
    assert "daily_metrics" not in stale, "the manual run recorded its pieces"
    assert stale.get("daily_metrics_derived"), "what reads it is stale"
    nightly = _run(client)
    assert "daily_metrics" not in nightly.targets()
    assert all(_tickers(client, c) == (ticker,) for c in nightly.of("daily_metrics_derived"))
    _assert_matches_fresh(db)


# --- early cutoff ------------------------------------------------------------------------------


def test_a_closeadj_change_stops_at_readers_that_do_not_read_it(db):
    client = db["client"]
    ticker, first, last = _restated_ticker(client)
    client.command(
        "INSERT INTO sep SELECT * REPLACE (closeadj * 0.99 AS closeadj, now() AS lastupdated) "
        "FROM sep FINAL WHERE ticker = {t:String} AND date < {d:Date}",
        parameters={"t": ticker, "d": last - timedelta(days=90)},
    )
    recorder = _run(client)
    assert recorder.of("daily_metrics") and all(_tickers(client, c) == (ticker,) for c in recorder.of("daily_metrics"))
    assert recorder.of("broad_market_breadth"), "breadth counts its moves on closeadj (ADR 0023 rule 2)"
    assert "broad_market_constituents" not in recorder.targets()
    _assert_matches_fresh(db)


def _sequence_view(db, expression):
    spec = db["specs"]["daily_price_sequence"]
    original = "row_number() OVER (ORDER BY date) as trade_day_num"
    assert original in spec.create_ddl and original in spec.body
    views = dict(db["views"])
    views[spec.view_name] = spec.create_ddl.replace(original, f"{expression} as trade_day_num")
    pop = _populator(db["client"])
    bodies = pop._view_bodies()
    bodies[spec.view_name] = spec.body.replace(original, f"{expression} as trade_day_num")
    client = db["client"]
    client.command(f"DROP VIEW IF EXISTS {spec.view_name}")
    client.command(views[spec.view_name])
    return views, bodies


def test_a_rebuilt_date_piece_with_the_same_fingerprint_leaves_its_readers_current(db):
    views, bodies = _sequence_view(db, "(row_number() OVER (ORDER BY date) + 0)")
    assert _stale(db["client"], bodies=bodies).get("daily_price_sequence", {}).get("code"), "the SELECT changed"
    recorder = _run(db["client"], bodies=bodies)
    assert recorder.targets() == {"daily_price_sequence"}, "its output is unchanged, so its readers are current"
    _assert_matches_fresh(db, views, bodies)


def test_a_view_change_rebuilds_readers_only_where_its_output_changed(db):
    client = db["client"]
    changed_from = date(2024, 6, 3)
    views, bodies = _sequence_view(
        db, f"(row_number() OVER (ORDER BY date) + if(date >= toDate('{changed_from}'), 1, 0))"
    )
    recorder = _run(client, bodies=bodies)
    assert "daily_price_sequence" in recorder.targets()
    daily = recorder.of("daily_metrics")
    assert daily and min(c.start for c in daily) == date(2024, 6, 1), "pieces before the change stay current"
    assert "weekly_metrics" not in recorder.targets(), "it reads only the sequence's dates"
    _assert_matches_fresh(db, views, bodies)


# --- orphans -----------------------------------------------------------------------------------


def test_a_renamed_ticker_leaves_no_rows_under_its_old_symbol(db):
    client = db["client"]
    ticker, _, _ = _restated_ticker(client)
    renamed = f"{ticker}NEW"
    # The membership table is a source here: its rows carry the ticker the company's prices carry
    # (ADR 0130 decision 1), so a rename moves them with sep and tickers. Its actions stay under
    # the old symbol: nothing rewrites them (the load and the rename detection only read actions,
    # whose key includes the ticker).
    pieces = ("SELECT groupArray((period_start, period_end, fp)) FROM (SELECT period_start, period_end, fp "
              "FROM build_state FINAL WHERE `table` = {s:String} AND ticker = {t:String} ORDER BY period_start)")
    actions = _one(client, "SELECT count() FROM actions FINAL WHERE ticker = {t:String}", t=ticker)
    assert actions > 0, "the ticker has actions"
    built = {table: _one(client, pieces, s=table, t=ticker) for table in TICKER_TARGETS}
    for table in ("sep", "tickers", "sp500_membership_periods"):
        client.command(
            # Filter in a subquery: in the outer WHERE, `ticker` would mean the REPLACE alias.
            f"INSERT INTO {table} SELECT * REPLACE ({{n:String}} AS ticker) "
            f"FROM (SELECT * FROM {table} FINAL WHERE ticker = {{t:String}})",
            parameters={"n": renamed, "t": ticker},
        )
        client.command(f"DELETE FROM {table} WHERE ticker = {{t:String}}", parameters={"t": ticker})
        assert _one(client, f"SELECT count() FROM {table} WHERE ticker = {{t:String}}", t=renamed) > 0, ("moved", table)
    _run(client)
    for table in TICKER_TARGETS + ("broad_market_constituents",):
        assert _one(client, f"SELECT count() FROM {table} WHERE ticker = {{t:String}}", t=ticker) == 0, table
        assert _one(client, f"SELECT count() FROM {table} WHERE ticker = {{t:String}}", t=renamed) > 0, table
    assert _one(client, "SELECT count() FROM actions FINAL WHERE ticker = {t:String}", t=ticker) == actions
    assert _one(client, "SELECT count() FROM actions WHERE ticker = {t:String}", t=renamed) == 0
    # The old symbol's actions keep its pieces expected, so they are not orphans: each target
    # piece is written again with no rows and keeps its state row. Only the state of the moved
    # sources goes.
    recorded = _one(client, "SELECT arraySort(groupUniqArray(`table`)) FROM build_state FINAL WHERE ticker = {t:String}",
                    t=ticker)
    assert recorded == sorted(("actions",) + TICKER_TARGETS)
    empty = lineage.empty_fingerprint(client)
    for table in TICKER_TARGETS:
        before, after = built[table], _one(client, pieces, s=table, t=ticker)
        assert len(before) == 26, (table, "two years and 24 months, as cut on TODAY")
        assert all(fp != empty for _, _, fp in before), (table, "the baseline's pieces had rows")
        assert after == [(start, end, empty) for start, end, _ in before], table
    _assert_matches_fresh(db)


# --- the ticker gate (ADR 0135 rule 11) --------------------------------------------------------


def _action(client, ticker, day, action):
    client.command(
        "INSERT INTO actions (date, action, ticker, name) SELECT {d:Date}, {a:String}, {t:String}, 'synthetic'",
        parameters={"d": day, "a": action, "t": ticker},
    )


def _window(client, ticker):
    """The ticker's shell windows in the gate, as (shell_from, admitted_from) rows."""
    rows = client.query(
        "SELECT DISTINCT shell_from, admitted_from FROM admitted_tickers "
        "WHERE ticker = {t:String} AND shell_from IS NOT NULL", parameters={"t": ticker},
    ).result_rows
    return [tuple(row) for row in rows]


def _shell_pieces(client, kind):
    """The stored shell-day pieces of one kind, as (ticker, period_start, period_end, fp) rows."""
    rows = client.query(
        "SELECT ticker, period_start, period_end, fp FROM build_state FINAL "
        "WHERE `table` = 'admitted_tickers' AND kind = {k:String} ORDER BY ticker, period_start",
        parameters={"k": kind},
    ).result_rows
    return [tuple(row) for row in rows]


GATED = TICKER_TARGETS + ("broad_market_constituents",)


def _rows_in(client, table, ticker, start, end):
    """The ticker's rows of a gated table dated in [start, end), as a reader sees them."""
    final = "" if table == "broad_market_constituents" else " FINAL"  # a plain MergeTree has no FINAL
    return _one(
        client,
        f"SELECT count() FROM {table}{final} WHERE ticker = {{t:String}} AND date >= {{a:Date}} AND date < {{b:Date}}",
        t=ticker, a=start, b=end,
    )


def _shell_end(table, merger):
    """The first date a table may carry once the window ends at ``merger``.

    A weekly row is dated its week's Monday, so the merger's week keeps one row, built from the
    days from the merger on; every other table starts on the merger's day.
    """
    return merger - timedelta(days=merger.weekday()) if table == "weekly_metrics" else merger


def _assert_no_shell_rows(client, ticker, first, merger, last):
    for table in GATED:
        assert _rows_in(client, table, ticker, first, _shell_end(table, merger)) == 0, (table, "shell rows")
        assert _rows_in(client, table, ticker, merger, last + timedelta(days=1)) > 0, table
    monday = _shell_end("weekly_metrics", merger)
    assert monday < merger and _rows_in(client, "weekly_metrics", ticker, monday, merger) == 1, "the merger's week"


def _listed_then_merged(client):
    """A ticker listed on its first day, built, whose merger row then loads in the next year piece.

    Returns (ticker, first, merger, last, the merger run's recorder).
    """
    ticker, first, last = _restated_ticker(client)
    merger = date(first.year + 1, 6, 15)
    year = lambda y: (date(y, 1, 1), date(y, 12, 31))  # noqa: E731
    assert fpm.piece_period(first, TODAY) == year(first.year), "the first day is in a year piece"
    assert fpm.piece_period(merger, TODAY) == year(first.year + 1), "the merger is in the next year piece"
    assert _window(client, ticker) == [], "the baseline has no shell window for the ticker"

    _action(client, ticker, first, "listed")
    _run(client)
    assert _window(client, ticker) == [], "a listing alone opens no window"
    for table in GATED:
        assert _rows_in(client, table, ticker, first, merger) > 0, (table, "built")

    _action(client, ticker, merger, "spacmerger")
    _populator(client).fingerprint_sources(today=TODAY)
    recorder = _run(client)
    assert _window(client, ticker) == [(first, merger)]
    return ticker, first, merger, last, recorder


def test_a_merger_action_loaded_later_removes_the_earlier_shell_months(db):
    """The merger row lands in a later piece than the listing: the months between them, built
    while the ticker had no window, are rebuilt without their rows (ADR 0135 rule 11)."""
    client = db["client"]
    ticker, first, merger, last, recorder = _listed_then_merged(client)

    _assert_no_shell_rows(client, ticker, first, merger, last)
    for target in TICKER_TARGETS:
        chunks = recorder.of(target)
        assert chunks and all(_tickers(client, c) == (ticker,) for c in chunks), f"{target} rebuilds only {ticker}"
    assert min(c.start for c in recorder.of("daily_prices")) == date(first.year, 1, 1), "from the listing's piece"
    # The shell days are recorded as pieces: the ticker's two years, and one piece per day.
    periods = [(ticker, date(y, 1, 1), date(y, 12, 31)) for y in (first.year, merger.year)]
    assert [row[:3] for row in _shell_pieces(client, "ticker_period")] == periods
    days = [first + timedelta(days=n) for n in range((merger - first).days)]
    assert [row[:3] for row in _shell_pieces(client, "date")] == [("", day, day) for day in days]
    _assert_matches_fresh(db)
    # The audit, which that check ran, leaves the shell-day pieces: no run built them.
    assert [row[:3] for row in _shell_pieces(client, "ticker_period")] == periods


def test_a_piece_recorded_before_the_input_reads_as_having_no_shell_days(db):
    """State written before rule 11 has no shell-day entry: nothing is stale for that, and a
    window set later still rebuilds the pieces it covers (ADR 0135 rule 11)."""
    client = db["client"]
    with_entry = ("SELECT count() FROM build_state FINAL WHERE `table` IN {tables:Array(String)} "
                  "AND mapContains(input_fp, 'admitted_tickers')")
    readers = ["broad_market_constituents", "daily_metrics", "daily_prices", "weekly_metrics"]
    others = ["broad_market_breadth", "daily_metrics_derived", "daily_price_sequence"]
    assert sorted(readers + others) == sorted(TARGETS)
    built = ("SELECT count() FROM build_state FINAL WHERE `table` IN {tables:Array(String)} "
             "AND notEmpty(mapKeys(input_fp))")  # a target's pieces as a run wrote them, not as a source
    assert _one(client, with_entry, tables=readers) == _one(client, built, tables=readers) > 0, (
        "every piece of a gate reader records the input"
    )
    assert _one(client, with_entry, tables=others) == 0, "a view that does not read the gate has no such input"
    client.command(
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, "
        "input_fp, build_id) SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, "
        "mapFilter((k, v) -> k != 'admitted_tickers', input_fp), build_id FROM build_state FINAL "
        "WHERE mapContains(input_fp, 'admitted_tickers')"
    )
    assert _one(client, with_entry, tables=readers) == 0
    assert _stale(client) == {}, "no shell days, so no piece is stale for the missing entry"

    ticker, first, merger, last, recorder = _listed_then_merged(client)
    _assert_no_shell_rows(client, ticker, first, merger, last)
    for target in TICKER_TARGETS:
        chunks = recorder.of(target)
        assert chunks and all(_tickers(client, c) == (ticker,) for c in chunks), f"{target} rebuilds only {ticker}"
    _assert_matches_fresh(db)


def test_an_ordinary_action_changes_no_shell_day(db):
    """A dividend inside and after the window leaves the shell-day pieces as they were, so
    nothing is rebuilt through them (ADR 0135 rule 11)."""
    client = db["client"]
    ticker, first, merger, last, _ = _listed_then_merged(client)
    by_ticker, by_date = _shell_pieces(client, "ticker_period"), _shell_pieces(client, "date")
    assert len(by_ticker) == 2 and len(by_date) == (merger - first).days

    _action(client, ticker, first + timedelta(days=40), "dividend")
    _action(client, ticker, merger + timedelta(days=40), "dividend")
    _populator(client).fingerprint_sources(today=TODAY)
    assert _shell_pieces(client, "ticker_period") == by_ticker
    assert _shell_pieces(client, "date") == by_date
    causes = {cause for counts in _stale(client).values() for cause in counts}
    assert "input:admitted_tickers" not in causes, causes
    _run(client)
    assert _shell_pieces(client, "ticker_period") == by_ticker
    assert _window(client, ticker) == [(first, merger)]
    _assert_matches_fresh(db)


def test_a_category_change_to_a_held_out_kind_empties_the_tickers_whole_history(db):
    """The ticker list has one piece per ticker, read without a window (ADR 0068 rule 4): a
    category the gate holds out rebuilds every piece of the ticker, written empty."""
    client = db["client"]
    ticker, _, _ = _restated_ticker(client)
    pieces = ("SELECT groupArray((period_start, period_end, fp)) FROM (SELECT period_start, period_end, fp "
              "FROM build_state FINAL WHERE `table` = {s:String} AND ticker = {t:String} ORDER BY period_start)")
    built = {table: _one(client, pieces, s=table, t=ticker) for table in TICKER_TARGETS}
    assert _one(client, "SELECT count() FROM admitted_tickers WHERE ticker = {t:String}", t=ticker) == 1
    _to_warrant(client, ticker)
    held_out = "SELECT count() FROM admitted_tickers_definition WHERE ticker = {t:String}"
    assert _one(client, held_out, t=ticker) == 0, "held out"

    recorder = _run(client)
    assert _one(client, "SELECT count() FROM admitted_tickers WHERE ticker = {t:String}", t=ticker) == 0, "held out"
    for table in GATED:
        assert _one(client, f"SELECT count() FROM {table} WHERE ticker = {{t:String}}", t=ticker) == 0, table
    empty = lineage.empty_fingerprint(client)
    for table in TICKER_TARGETS:
        chunks = recorder.of(table)
        assert chunks and all(_tickers(client, c) == (ticker,) for c in chunks), f"{table} rebuilds only {ticker}"
        before, after = built[table], _one(client, pieces, s=table, t=ticker)
        assert len(before) == 26, (table, "two years and 24 months, as cut on TODAY")
        assert all(fp != empty for _, _, fp in before), (table, "the baseline's pieces had rows")
        assert after == [(start, end, empty) for start, end, _ in before], table
    _assert_matches_fresh(db)


# --- the stored gate (ADR 0135 rule 12) -----------------------------------------------------------

#: Rows stored, rows the definition gives now, rows only stored, rows only defined.
_GATE_ROWS = (
    "SELECT (SELECT count() FROM admitted_tickers), (SELECT count() FROM admitted_tickers_definition), "
    "(SELECT count() FROM (SELECT * FROM admitted_tickers EXCEPT SELECT * FROM admitted_tickers_definition)), "
    "(SELECT count() FROM (SELECT * FROM admitted_tickers_definition EXCEPT SELECT * FROM admitted_tickers))"
)


def _gate_rows(client):
    return tuple(client.query(_GATE_ROWS).result_rows[0])


def _stored(client, ticker):
    """The ticker's stored gate rows, as (security_type, shell_from, admitted_from)."""
    rows = client.query(
        "SELECT security_type, shell_from, admitted_from FROM admitted_tickers WHERE ticker = {t:String}",
        parameters={"t": ticker},
    ).result_rows
    return [tuple(row) for row in rows]


def _category(client, ticker):
    return _one(client, "SELECT category FROM tickers FINAL WHERE ticker = {t:String} "
                        "AND `table` IN ('SEP', 'stocks')", t=ticker)


def _to_warrant(client, ticker):
    client.command(
        "INSERT INTO tickers SELECT * REPLACE ('Domestic Common Stock Warrant' AS category, lastupdated + INTERVAL 1 DAY AS lastupdated) "
        "FROM (SELECT * FROM tickers FINAL WHERE ticker = {t:String})", parameters={"t": ticker},
    )


def _change_category(client, ticker, first):
    """The ticker's category becomes a warrant's: one row leaves the gate."""
    _to_warrant(client, ticker)
    return 1, []


def _add_spacmerger(client, ticker, first):
    """A listing and, a year and a half later, a merger: the ticker stays, with a shell window."""
    merger = date(first.year + 1, 6, 15)
    _action(client, ticker, first, "listed")
    _action(client, ticker, merger, "spacmerger")
    return 0, [("common_stock", first, merger)]


def _add_mapping_version(client, ticker, first):
    """Version 3: version 2, with the ticker's category held out. Every ticker of it leaves."""
    category = _category(client, ticker)
    client.command(
        "INSERT INTO security_type_map (mapping_version, match_on, value, security_type, admitted) "
        "SELECT 3, match_on, value, security_type, if(match_on = 'category' AND value = {c:String}, 0, admitted) "
        "FROM security_type_map FINAL WHERE mapping_version = 2", parameters={"c": category},
    )
    held_out = _one(
        client,
        "SELECT count() FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds') "
        "AND category = {c:String} AND toFloat64OrZero(siccode) != 6770", c=category,
    )
    return held_out, []


@pytest.fixture
def mapping_version_2(chain):
    """Removes a mapping version or row a test added, so the next test's gate is version 2's again:
    ``db`` does not load the mapping table again."""
    yield
    chain["client"].command(
        "ALTER TABLE security_type_map DELETE WHERE mapping_version > 2 OR value = 'A new category' "
        "SETTINGS mutations_sync = 2")
    ticker_gate.write_gate(chain["client"])


@pytest.mark.parametrize("change", [_change_category, _add_spacmerger, _add_mapping_version],
                         ids=["category", "spacmerger", "mapping_version"])
def test_a_run_writes_the_gate_from_its_sources_before_it_reads_it(db, mapping_version_2, change):
    """Rule 12 (b): the stored rows are built, a source of the gate changes, and the next run's
    rows follow the change. A run that read the rows stored before it would leave them here."""
    client = db["client"]
    ticker, first, _ = _restated_ticker(client)
    built = _gate_rows(client)
    admitted = built[0]
    assert built == (admitted, admitted, 0, 0) and admitted > 1, "the baseline's stored gate is its definition"
    assert _stored(client, ticker) == [("common_stock", None, None)]
    assert _one(client, "SELECT engine FROM system.tables WHERE database = currentDatabase() "
                        "AND name = 'admitted_tickers'") == "MergeTree"

    leaving, after = change(client, ticker, first)
    assert leaving >= 1 or after, "the change moves the gate"
    assert _stored(client, ticker) == [("common_stock", None, None)], "stored rows wait for a run"
    stale = _gate_rows(client)
    assert stale[:2] == (admitted, admitted - leaving) and stale[2] >= 1, "the definition moved, the stored rows did not"

    _run(client)
    assert _gate_rows(client) == (admitted - leaving, admitted - leaving, 0, 0)
    assert _stored(client, ticker) == after


# --- the one-off re-key (ADR 0135 rule 12, tests f to i) ---------------------------------------

#: The targets whose view names the gate; daily_metrics_derived is gated through what it reads.
GATE_READERS = ("daily_prices", "daily_metrics", "weekly_metrics", "broad_market_constituents")

_STATE = ("SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, input_fp, build_id "
          "FROM build_state FINAL ORDER BY `table`, kind, ticker, period_start, period_end")
#: Every piece's row with its built_at, which a re-key always moves later: one that writes nothing leaves
#: this as it was. FINAL, as a background merge may drop replaced rows between two reads.
_STATE_WRITTEN = "SELECT count(), max(built_at), sum(cityHash64(*)) FROM build_state FINAL"
_HASHES = "SELECT `table`, code_fp, count() FROM build_state FINAL GROUP BY `table`, code_fp ORDER BY `table`, code_fp"


def _rows(client, sql):
    return [tuple(row) for row in client.query(sql).result_rows]


def _gate_readers(client):
    """Each gate reader's (hash before rule 12, hash now), from the views' files."""
    pop = _populator(client)
    specs, bodies = pop._get_transform_specs(None), pop._view_bodies()
    return {
        node.target: (gate_rekey.old_code_fingerprint(bodies.get(node.spec.view_name) or node.spec.body), node.code_fp)
        for node in lineage.build_nodes(client, specs, specs, bodies) if node.gated
    }


def _built_before_rule_12(client):
    """The baseline as a populate before rule 12 recorded it: gate readers' rows at the old hash.

    The ``db`` fixture loads the gate's sources again for each test, after the baseline's run, so
    the rows, in the tables too, also take a run that started in the first millisecond the re-key
    accepts: one second after the newest load's part time, which is in whole seconds. Called again,
    it moves the run past a load made since.
    """
    readers = _gate_readers(client)
    assert set(readers) == set(GATE_READERS), "the gate's readers among this chain's targets"
    started = _one(client, "SELECT toUnixTimestamp(max(modification_time)) FROM system.parts "
                           "WHERE database = currentDatabase() AND active "
                           "AND `table` IN ('actions', 'tickers', 'security_type_map')") * 1000 + 1000
    run = f"bitOr(bitShiftLeft(toUInt64({started}), 20), bitAnd(toUInt64(build_id), 1048575))"
    for table, (old, new) in readers.items():
        assert old != new
        client.command(f"ALTER TABLE {table} UPDATE build_id = {run} WHERE build_id != 0 SETTINGS mutations_sync = 2")
        client.command(
            "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, "
            f"input_fp, build_id, built_at) SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, {old}, "
            f"input_fp, if(build_id = '', '', toString({run.replace('toUInt64(build_id)', 'toUInt64OrZero(build_id)')})), "
            f"greatest(fromUnixTimestamp64Milli(toInt64({started + 1}), 'UTC'), addMilliseconds(built_at, 1)) "
            f"FROM build_state FINAL WHERE `table` = '{table}'")
    _copy_build_state(client)
    return readers


#: The copy of ``build_state`` the Lead takes before the re-key.
COPY = "build_state_before_rekey"


def _copy_build_state(client):
    client.command(f"DROP TABLE IF EXISTS {COPY}")
    client.command(f"CREATE TABLE {COPY} AS build_state")
    client.command(f"INSERT INTO {COPY} SELECT * FROM build_state FINAL")


def _rekey(client):
    lines = []
    return gate_rekey.rekey(_populator(client), copy=COPY, log=lines.append), lines


def test_the_rekey_rewrites_only_the_code_hash_of_rows_at_the_old_hash_and_a_second_run_nothing(db):
    """Rule 12 (f), and (h)'s first half: after it a populate finds nothing stale."""
    client = db["client"]
    readers = _built_before_rule_12(client)
    pieces = {table: _one(client, "SELECT count() FROM build_state FINAL WHERE `table` = {s:String}", s=table)
              for table in GATE_READERS}
    assert all(n > 0 for n in pieces.values())
    # daily_metrics also records a row per date, for its by-date readers; the staleness query
    # reads its per-ticker pieces, and the re-key rewrites both.
    by_date = _one(client, "SELECT count() FROM build_state FINAL WHERE `table` = 'daily_metrics' AND kind = 'date'")
    assert by_date > 0
    read = {**pieces, "daily_metrics": pieces["daily_metrics"] - by_date}
    assert _stale(client) == {table: {"code": read[table]} for table in GATE_READERS}, "every gated piece reads changed SQL"
    state = _rows(client, _STATE)
    others = "SELECT `table`, code_fp, built_at FROM build_state FINAL WHERE `table` NOT IN %(t)s ORDER BY ALL"
    untouched = client.query(others, parameters={"t": list(GATE_READERS)}).result_rows
    assert untouched

    results, lines = _rekey(client)
    assert {r.table: (r.rewritten, r.already, r.left) for r in results} == {t: (pieces[t], 0, 0) for t in GATE_READERS}
    assert lines.pop(0).startswith("🔏 Shell days: ")
    assert lines[0] == "Re-key of 4 gate readers (ADR 0135 rule 12):"
    undo = f"To undo it, replace build_state's contents with the copy's: {gate_rekey.restore_sql(COPY)}. "
    assert lines[1].startswith(f"The move starts. If it stops partway, run the re-key again to finish it. {undo}")
    assert lines[-1].startswith(f"The move is finished. {undo}"), "and no piece is reported left"
    assert sorted(lines[2:-1]) == sorted(
        f"  {t}: {pieces[t]:,} rewritten, 0 already at the new hash, 0 left at another hash" for t in GATE_READERS)
    assert _rows(client, _STATE) == state, "fp, fp_cols, input_fp and build_id are as they were"
    assert client.query(others, parameters={"t": list(GATE_READERS)}).result_rows == untouched
    gated = [row for row in _rows(client, _HASHES) if row[0] in GATE_READERS]
    assert gated == sorted((t, readers[t][1], pieces[t]) for t in GATE_READERS), "every gated row is at the new hash"
    assert _stale(client) == {}, "nothing stale after the re-key"

    written = _rows(client, _STATE_WRITTEN)
    again, _ = _rekey(client)
    assert {r.table: (r.rewritten, r.already, r.left) for r in again} == {t: (0, pieces[t], 0) for t in GATE_READERS}
    assert _rows(client, _STATE_WRITTEN) == written, "a second run writes nothing"


def test_the_rekey_leaves_a_row_at_another_hash_and_reports_it_and_it_stays_stale_by_its_sql(db):
    """Rule 12 (g): a piece built from other reader SQL keeps its hash and is rebuilt next."""
    client = db["client"]
    readers = _built_before_rule_12(client)
    ticker, _, _ = _restated_ticker(client)
    other = 4242
    assert other not in readers["daily_prices"]
    piece = ("SELECT period_start, period_end, fp, code_fp, built_at FROM build_state FINAL "
             "WHERE `table` = 'daily_prices' AND ticker = {t:String} ORDER BY period_start LIMIT 1")
    start = client.query(piece, parameters={"t": ticker}).result_rows[0][0]
    client.command(
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, "
        f"build_id, built_at) SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, {other}, input_fp, "
        "build_id, addMilliseconds(built_at, 1) FROM build_state FINAL WHERE `table` = 'daily_prices' "
        "AND ticker = {t:String} AND period_start = {s:Date}", parameters={"t": ticker, "s": start})
    left = client.query(piece, parameters={"t": ticker}).result_rows[0]
    assert left[3] == other
    pieces = _one(client, "SELECT count() FROM build_state FINAL WHERE `table` = 'daily_prices'")

    results, lines = _rekey(client)
    counts = {r.table: (r.rewritten, r.already, r.left) for r in results}
    assert counts["daily_prices"] == (pieces - 1, 0, 1)
    assert f"  daily_prices: {pieces - 1:,} rewritten, 0 already at the new hash, 1 left at another hash" in lines
    assert all(counts[t][1:] == (0, 0) for t in GATE_READERS if t != "daily_prices")
    assert client.query(piece, parameters={"t": ticker}).result_rows[0] == left, "the row is as it was"
    assert _stale(client) == {"daily_prices": {"code": 1}}, "found stale by changed SQL"


@pytest.mark.parametrize("change", [_change_category, _add_spacmerger, _add_mapping_version],
                         ids=["category", "spacmerger", "mapping_version"])
def test_after_the_rekey_a_change_to_a_gate_source_still_rebuilds_the_pieces_it_reaches(db, mapping_version_2, change):
    """Rule 12 (h): the re-key leaves nothing stale and takes no input fingerprint with it."""
    client = db["client"]
    _built_before_rule_12(client)
    ticker, first, last = _restated_ticker(client)
    _rekey(client)
    assert _stale(client) == {}, "nothing stale after the re-key"
    assert all(_rows_in(client, t, ticker, first, last + timedelta(days=1)) > 0 for t in GATED)

    leaving, after = change(client, ticker, first)
    recorder = _run(client)
    assert set(TICKER_TARGETS) <= recorder.targets(), "the change reaches every per-ticker gated table"
    if after:
        _assert_no_shell_rows(client, ticker, first, after[0][2], last)
    else:
        assert leaving >= 1
        for table in GATED:
            assert _rows_in(client, table, ticker, first, last + timedelta(days=1)) == 0, table
    assert _stale(client) == {}


def sleep_until_next_second():
    """A part's time is in whole seconds: what is loaded next has a later one."""
    real_sleep(1.1)


def test_the_rekey_refuses_when_a_later_load_of_actions_shrank_a_shell_window(db, monkeypatch, capsys):
    """Rule 12 (i): code before rule 11 recorded no shell-day entry, and a missing entry reads as
    none. A window that a later load shrinks then leaves its rows missing with nothing stale."""
    client = db["client"]
    ticker, first, _ = _restated_ticker(client)
    merger, listed = date(first.year + 1, 6, 15), date(first.year + 1, 3, 1)
    _action(client, ticker, first, "listed")
    _action(client, ticker, merger, "spacmerger")
    _run(client)
    assert all(_rows_in(client, table, ticker, first, listed) == 0 for table in GATED), "held out"
    client.command(
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, "
        "build_id, built_at) SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, "
        "mapFilter((k, v) -> k != 'admitted_tickers', input_fp), build_id, addMilliseconds(built_at, 1) "
        "FROM build_state FINAL WHERE mapContains(input_fp, 'admitted_tickers')")
    client.command("ALTER TABLE build_state DELETE WHERE `table` = 'admitted_tickers' SETTINGS mutations_sync = 2")
    _built_before_rule_12(client)
    sleep_until_next_second()
    _action(client, ticker, listed, "listed")
    _populator(client).fingerprint_sources(today=TODAY)
    assert client.query("SELECT shell_from, admitted_from FROM admitted_tickers_definition "
                        "WHERE ticker = {t:String}", parameters={"t": ticker}).result_rows == [(listed, merger)]
    written, hashes, gate = _rows(client, _STATE_WRITTEN), _rows(client, _HASHES), _stored(client, ticker)

    with pytest.raises(gate_rekey.RekeyRefused) as refused:
        _rekey(client)
    pieces = dict(client.query("SELECT `table`, count() FROM build_state FINAL WHERE `table` IN %(t)s GROUP BY `table`",
                               parameters={"t": list(GATE_READERS)}).result_rows)
    for table in GATE_READERS:
        assert f"{table} ({pieces[table]:,} pieces)" in str(refused.value)
    assert "daily_metrics_derived" not in str(refused.value), "its rows are not the re-key's to move"
    assert _rows(client, _STATE_WRITTEN) == written, "nothing written"
    assert _rows(client, _HASHES) == hashes
    assert _stored(client, ticker) == gate == [("common_stock", first, merger)], "nor the stored gate"

    populator = _populator(client)
    monkeypatch.setattr("sigmarail.populate.DataPopulator", lambda: populator)
    assert gate_rekey.main(["--copy", COPY]) == 1
    assert "Refused, nothing written to build_state: These pieces were built by a run that started before the newest part" in capsys.readouterr().err


def test_the_rekey_leaves_pieces_stale_for_another_cause_and_the_next_populate_rebuilds_only_those(db):
    """Rule 12: a new, an orphan and an input piece are reported by table and cause, and each
    has the same cause after the re-key."""
    client = db["client"]
    ticker, first, last = _restated_ticker(client)
    other = _one(client, "SELECT min(ticker) FROM daily_prices WHERE ticker NOT IN ({t:String}, 'SPY')", t=ticker)
    _built_before_rule_12(client)
    client.command("ALTER TABLE build_state DELETE WHERE `table` = 'daily_prices' AND ticker = {t:String} "
                   "SETTINGS mutations_sync = 2", parameters={"t": ticker})
    client.command(
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, "
        "build_id, built_at) SELECT `table`, kind, 'GONE', period_start, period_end, fp, fp_cols, code_fp, input_fp, "
        "build_id, built_at FROM build_state FINAL WHERE `table` = 'weekly_metrics' AND ticker = {t:String} "
        "ORDER BY period_start LIMIT 1", parameters={"t": ticker})
    _correct_close(client, other, date(last.year, last.month, 1))
    _populator(client).fingerprint_sources(today=TODAY)
    _copy_build_state(client)  # taken with the orphan row in it
    before = _rows(client, "SELECT ticker, date, close FROM daily_prices FINAL ORDER BY ticker, date")

    _, lines = _rekey(client)
    stale = _stale(client)
    assert stale["daily_prices"] == {"new": 26, "input:sep": 1}
    assert stale["weekly_metrics"]["orphan"] == 1
    assert stale["daily_metrics"] == {"input:sep": 1}
    assert all("code" not in counts for counts in stale.values())
    reported = {line.split(": ")[0].strip(): line for line in lines if "left for the next populate" in line}
    assert set(reported) == set(stale) & set(GATE_READERS)
    assert reported["daily_prices"] == (
        "  daily_prices: 27 stale: new 26, input 1 (sep 1), left for the next populate")
    assert "orphan 1" in reported["weekly_metrics"]

    recorder = _run(client)
    built = {t for chunk in recorder.of("daily_prices") for t in _tickers(client, chunk)}
    assert built == {ticker, other}, "only the stale pieces' tickers"
    assert _one(client, "SELECT count() FROM build_state FINAL WHERE ticker = 'GONE'") == 0
    after = _rows(client, "SELECT ticker, date, close FROM daily_prices FINAL ORDER BY ticker, date")
    moved = [(b[0], b[1]) for b, a in zip(before, after) if a != b]
    assert len(after) == len(before) and moved and {t for t, _ in moved} == {other}
    assert min(d for _, d in moved) >= date(last.year, last.month, 1)
    _assert_matches_fresh(db)


def _held(client, monkeypatch, tmp_path, ticker):
    """Another run holds the populate lock."""
    return lineage.populate_lock(_populator(client)._lineage_lock_path())


def _seed_differs(client, monkeypatch, tmp_path, ticker):
    """The gate file's seed is no longer the old file's."""
    text = ticker_gate.GATE_SCHEMA_FILE.read_text(encoding="utf-8")
    assert text.count("SELECT 2,") == 1
    edited = tmp_path / "011-schema-admitted_tickers.sql"
    edited.write_text(text.replace("SELECT 2,", "SELECT 3,"), encoding="utf-8")
    monkeypatch.setattr(ticker_gate, "GATE_SCHEMA_FILE", edited)


@contextmanager
def _schema_not_loaded(client, monkeypatch, tmp_path, ticker):
    """The gate's definition is not in the database: the schema of rule 12 was never loaded."""
    client.command("RENAME TABLE admitted_tickers_definition TO admitted_tickers_definition_away")
    try:
        yield
    finally:
        client.command("RENAME TABLE admitted_tickers_definition_away TO admitted_tickers_definition")


def _no_copy(client, monkeypatch, tmp_path, ticker):
    """No copy of ``build_state`` was taken."""
    client.command(f"DROP TABLE {COPY}")


def _copy_lacks_rows(client, monkeypatch, tmp_path, ticker):
    """The copy was taken before ``daily_prices`` was last built: it holds none of its rows as they are."""
    client.command(f"ALTER TABLE {COPY} DELETE WHERE `table` = 'daily_prices' SETTINGS mutations_sync = 2")


@contextmanager
def _no_background_merges(client):
    """No background merge of a table the ticker gate reads."""
    for table in gate_rekey.GATE_SOURCES:
        client.command(f"SYSTEM STOP MERGES {table}")
    try:
        yield
    finally:
        for table in gate_rekey.GATE_SOURCES:
            client.command(f"SYSTEM START MERGES {table}")


def _loaded_since(client, monkeypatch, tmp_path, ticker):
    """``actions`` is loaded after the run that built the pieces."""
    sleep_until_next_second()
    _action(client, ticker, date(2023, 3, 1), "dividend")


def _tickers_loaded_since(client, monkeypatch, tmp_path, ticker):
    """``tickers`` is loaded after the run that built the pieces, and the ticker leaves the gate."""
    sleep_until_next_second()
    _to_warrant(client, ticker)


def _mapping_written_since(client, monkeypatch, tmp_path, ticker):
    """A row of the mapping version in force is written by hand: the seed's text stays as it was."""
    sleep_until_next_second()
    client.command("INSERT INTO security_type_map (mapping_version, match_on, value, security_type, admitted) "
                   "SELECT max(mapping_version), 'category', 'A new category', 'other', 1 FROM security_type_map")


def _loaded_during_the_run(client, monkeypatch, tmp_path, ticker):
    """``actions`` is loaded after the run that built ``daily_prices`` started, and before it
    recorded its pieces: the run starts one millisecond before the first the re-key accepts."""
    client.command(
        "INSERT INTO build_state (`table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, "
        "build_id, built_at) SELECT `table`, kind, ticker, period_start, period_end, fp, fp_cols, code_fp, input_fp, "
        "toString(toUInt64(build_id) - bitShiftLeft(toUInt64(1), 20)), addMilliseconds(built_at, 1) "
        "FROM build_state FINAL WHERE `table` = 'daily_prices' AND build_id != ''")
    _copy_build_state(client)  # so the copy is not what refuses


def _stored_gate_not_its_definition(client, monkeypatch, tmp_path, ticker):
    """The write leaves stored rows that are not the definition's."""
    _to_warrant(client, ticker)
    _built_before_rule_12(client)  # so the load itself is not what refuses
    monkeypatch.setattr(ticker_gate, "write_gate", lambda client: None)


def _guard_fails(client, monkeypatch, tmp_path, ticker):
    """A derived table holds a ticker the gate, once written, holds out."""
    _to_warrant(client, ticker)
    _built_before_rule_12(client)  # so the load itself is not what refuses


@pytest.mark.parametrize("fail, error, message", [
    (_held, lineage.PopulateLockHeld, "another populate holds the lock"),
    (_seed_differs, gate_rekey.RekeyRefused, "definition or mapping seed differs from the file at 1c234724"),
    (_schema_not_loaded, gate_rekey.RekeyRefused, "the schema of the stored gate is not loaded. Run --rebuild of"),
    (_no_copy, gate_rekey.RekeyRefused, "there is no table build_state_before_rekey. Make one with CREATE TABLE"),
    (_copy_lacks_rows, gate_rekey.RekeyRefused,
     r"as it is now: daily_prices \([\d,]+ pieces\)\. Copy build_state again first"),
    (_loaded_since, gate_rekey.RekeyRefused,
     r"That part is a load \(actions at .*Rebuild these tables with --rebuild first"),
    (_tickers_loaded_since, gate_rekey.RekeyRefused, r"That part is a load \(tickers at "),
    (_mapping_written_since, gate_rekey.RekeyRefused, r"That part is a load \(security_type_map at "),
    (_loaded_during_the_run, gate_rekey.RekeyRefused, r"gate reads: daily_prices \([\d,]+ pieces\)\. That part is a load"),
    (_stored_gate_not_its_definition, gate_rekey.RekeyRefused, "stored gate differs from its definition in 1 rows"),
    (_guard_fails, gate_rekey.RekeyRefused, r"daily_prices \(1 held-out ticker, 0 rows in a shell window\)"),
], ids=["lock", "definition_or_seed", "schema_not_loaded", "no_copy", "copy_lacks_rows", "actions_load",
        "tickers_load", "mapping_write", "actions_load_in_run", "stored_gate", "guard"])
def test_the_rekey_writes_nothing_when_a_precondition_fails(
        db, mapping_version_2, monkeypatch, tmp_path, fail, error, message):
    """Rule 12 (i), one case per precondition."""
    client = db["client"]
    _built_before_rule_12(client)
    ticker, _, _ = _restated_ticker(client)
    with _no_background_merges(client):  # one would hide the load the message names
        _refuses_and_writes_nothing(client, monkeypatch, tmp_path, ticker, fail, error, message)


def _refuses_and_writes_nothing(client, monkeypatch, tmp_path, ticker, fail, error, message):
    held = fail(client, monkeypatch, tmp_path, ticker)
    written = _rows(client, _STATE_WRITTEN)
    hashes = _rows(client, _HASHES)
    try:
        if held is not None:
            held.__enter__()
        with pytest.raises(error, match=message):
            _rekey(client)
    finally:
        if held is not None:
            held.__exit__(None, None, None)
    assert _rows(client, _STATE_WRITTEN) == written, "nothing written"
    assert _rows(client, _HASHES) == hashes


def test_a_failed_gate_write_stops_the_run_before_any_transform_and_records_no_piece(db):
    """Rule 12 (c). The write fails on the server: its definition is not there to read."""
    client = db["client"]
    ticker, _, last = _restated_ticker(client)
    _to_warrant(client, ticker)  # work for the run: every piece of the ticker
    pieces = ("SELECT `table`, kind, ticker, period_start, period_end, fp, build_id FROM build_state FINAL "
              "WHERE `table` IN {tables:Array(String)} ORDER BY ALL")
    recorded = lambda tables: client.query(pieces, parameters={"tables": list(tables)}).result_rows  # noqa: E731
    targets_before = recorded(TARGETS + ("admitted_tickers",))
    sources_before = recorded(("tickers",))
    stored = _gate_rows(client)[0]
    rows_before = _fingerprints(client)

    client.command("RENAME TABLE admitted_tickers_definition TO admitted_tickers_definition_away")
    try:
        recorder = Recorder()
        pop = _populator(client, hook=recorder)
        with pytest.raises(Exception, match="admitted_tickers_definition"):
            pop.populate_metrics(end_date=str(TODAY), metrics_to_process=list(TARGETS), lineage=True)
    finally:
        client.command("RENAME TABLE admitted_tickers_definition_away TO admitted_tickers_definition")

    assert recorder.chunks == [], "no transform ran"
    assert recorded(TARGETS + ("admitted_tickers",)) == targets_before, "no piece recorded"
    assert _fingerprints(client) == rows_before, "no target row written"
    assert _one(client, "SELECT count() FROM admitted_tickers") == stored, "the stored rows of before are still read"
    assert _stored(client, ticker) == [("common_stock", None, None)]
    assert recorded(("tickers",)) != sources_before, "the source fingerprints already written stay"

    rerun = _run(client)
    assert rerun.of("daily_prices") and _stored(client, ticker) == []
    _assert_matches_fresh(db)


def test_a_corrected_row_is_left_for_the_merge_and_only_a_withdrawn_day_is_deleted(db):
    """A rewritten key needs no delete: the insert replaces the earlier row when ClickHouse
    merges the parts. Only the day the vendor withdrew, which nothing replaces, is deleted."""
    client = db["client"]
    ticker, _, last = _restated_ticker(client)
    month = date(last.year, last.month - 1, 1)
    _correct_close(client, ticker, month)
    sent = FailingClient(client, _starts("DELETE FROM daily_prices"), times=0)
    _failing_run(client, sent)
    assert sent.sent == [], "every corrected key was written again"
    _assert_matches_fresh(db)

    day = _drop_day(client, ticker, date(last.year, last.month, 1))
    sent = FailingClient(client, _starts("DELETE FROM daily_prices"), times=0)
    _failing_run(client, sent)
    assert len(sent.sent) == 1, sent.sent
    # Read without FINAL: the withdrawn day is gone at once, not at the next merge.
    assert _one(client, "SELECT count() FROM daily_prices WHERE ticker = {t:String} AND date = {d:Date}",
                t=ticker, d=day) == 0
    _assert_matches_fresh(db)


def test_a_row_that_would_outrank_the_rewrite_is_deleted(db):
    """A row the run did not write, with a later lastupdated than the row it writes for the
    same key, would win the merge: the driver deletes it rather than leave it to ClickHouse."""
    client = db["client"]
    ticker, _, _ = _restated_ticker(client)
    day = _one(client, "SELECT max(date) FROM daily_prices FINAL WHERE ticker = {t:String}", t=ticker)
    client.command(
        "INSERT INTO daily_prices SELECT * REPLACE (close * 2 AS close, lastupdated + INTERVAL 1 YEAR AS lastupdated, "
        "toUInt64(1) AS build_id) FROM (SELECT * FROM daily_prices FINAL WHERE ticker = {t:String} AND date = {d:Date})",
        parameters={"t": ticker, "d": day},
    )
    _correct_close(client, ticker, day)  # the run writes the key again
    _run(client)
    assert _one(client, "SELECT count() FROM daily_prices WHERE build_id = 1") == 0
    _assert_matches_fresh(db)


def test_a_row_dated_before_its_tickers_first_day_is_kept(db):
    """A listing on a Thursday: weekly_metrics dates that week's row on Monday, in the
    previous month's piece, which no source has. It is expected, not an orphan."""
    client = db["client"]
    ticker, _, _ = _restated_ticker(client)
    listed, monday = date(2024, 8, 1), date(2024, 7, 29)
    for table in ("sep", "sfp"):
        client.command(f"DELETE FROM {table} WHERE ticker = {{t:String}} AND date < {{d:Date}}",
                       parameters={"t": ticker, "d": listed})
    _run(client)
    week = "SELECT count() FROM weekly_metrics FINAL WHERE ticker = {t:String} AND date = {d:Date}"
    assert _one(client, week, t=ticker, d=monday) == 1, "the listing week's row"
    again = _run(client)
    assert not again.targets(), "nothing is stale or orphaned"
    assert _one(client, week, t=ticker, d=monday) == 1, "kept by the next run"
    _assert_matches_fresh(db)


# --- year-end rollover -------------------------------------------------------------------------


def test_the_first_run_of_a_year_merges_last_years_months_without_a_rebuild(db):
    client = db["client"]
    new_year = date(TODAY.year + 1, 1, 2)
    aged = TODAY.year - 1
    months = (
        "SELECT count() FROM build_state FINAL WHERE kind = 'ticker_period' "
        f"AND period_start >= toDate('{aged}-01-01') AND period_end <= toDate('{aged}-12-31') "
        "AND dateDiff('day', period_start, period_end) < 31"
    )
    assert _one(client, months) > 0
    before = _fingerprints(client)
    recorder = _run(client, today=new_year)
    assert recorder.chunks == [], "nothing changed, so nothing is rebuilt"
    assert _one(client, months) == 0, "the months were merged"
    years = _one(client, "SELECT groupUniqArray(`table`) FROM build_state FINAL WHERE kind = 'ticker_period' "
                         f"AND period_start = toDate('{aged}-01-01') AND period_end = toDate('{aged}-12-31')")
    assert {"sep", "sfp", *TICKER_TARGETS} <= set(years)
    assert lineage.effective_today(client, new_year) == new_year
    assert _stale(client, new_year) == {}
    assert _run(client, today=new_year).chunks == [], "the merged pieces are current"
    assert _fingerprints(client) == before
    report = audit(client, TARGETS, apply=False)
    assert report.passed, [str(f) for f in report.findings]


def test_the_rollover_waits_for_a_run_that_leaves_nothing_stale(db):
    client = db["client"]
    new_year = date(TODAY.year + 1, 1, 2)
    ticker, first, last = _restated_ticker(client)
    _split(client, ticker, first + (last - first) / 2)
    with pytest.raises(RuntimeError, match="stopped"):
        _run(client, today=new_year, stop=("transform_done", "daily_metrics"))
    assert lineage.effective_today(client, new_year) == TODAY, "a stopped run merges nothing"
    _run(client, today=new_year)
    assert lineage.effective_today(client, new_year) == new_year, "the next full run merges"
    _assert_matches_fresh(db, today=new_year)


# --- plan --------------------------------------------------------------------------------------


def test_plan_prints_stale_counts_and_writes_nothing(db, capsys):
    client = db["client"]
    ticker, first, last = _restated_ticker(client)
    _split(client, ticker, first + (last - first) / 2)
    _populator(client).fingerprint_sources(today=TODAY)
    state = "SELECT count(), max(built_at) FROM build_state"
    before = client.query(state).result_rows[0]
    targets_before = _fingerprints(client)
    pop = _populator(client)
    pop.use_file_specs = True
    assert pop.populate_metrics(end_date=str(TODAY), metrics_to_process=list(TARGETS), plan_only=True, lineage=True)
    out = capsys.readouterr().out
    assert "Lineage plan" in out
    assert any(line.strip().startswith("🧭   daily_prices:") and "input" in line for line in out.splitlines())
    assert any(line.strip().startswith("🧭   daily_price_sequence: current") for line in out.splitlines())
    assert client.query(state).result_rows[0] == before
    assert _fingerprints(client) == targets_before


# --- memory failures (#1256) -------------------------------------------------------------------

#: The first line of ClickHouse's Code 241, as the server-wide memory cap returns it.
MEMORY_241 = ("Code: 241. DB::Exception: Memory limit (total) exceeded: would use 9.50 GiB, "
              "maximum: 9.50 GiB. OvercommitTracker decision: Query was selected to stop by "
              "OvercommitTracker. (MEMORY_LIMIT_EXCEEDED) (test)")
#: A key delete whose mutation failed on memory (Code 341).
MEMORY_341 = ("Code: 341. DB::Exception: Exception happened during execution of mutation "
              "'mutation_9.txt' with part 'all_1_1_0' reason: 'Code: 241. DB::Exception: Memory limit "
              "(total) exceeded. (MEMORY_LIMIT_EXCEEDED)'. (UNFINISHED) (test)")


class FailingClient:
    """The real client, except that a statement ``match`` accepts fails on memory ``times`` times.

    With ``send_first`` the failing statement reaches the server before the error is raised, as
    an insert that wrote some of its rows before the cap stopped it. ``sent`` lists every
    statement ``match`` accepts that was handed to the server, whether or not the server then
    raised (a failed mutation raises Code 341 from the server itself).
    """

    def __init__(self, client, match, *, error=MEMORY_241, times=1, send_first=False):
        self.inner = client
        self.match = match
        self.error = error
        self.left = times
        self.send_first = send_first
        self.failed = []
        self.sent = []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def command(self, sql, *args, **kwargs):
        return self._call("command", sql, args, kwargs)

    def query(self, sql, *args, **kwargs):
        return self._call("query", sql, args, kwargs)

    def insert(self, table, *args, **kwargs):
        return self._call("insert", table, args, kwargs, text=f"INSERT INTO {table}")

    def _call(self, method, sql, args, kwargs, text=None):
        from clickhouse_connect.driver.exceptions import DatabaseError

        text = text or sql
        matched = isinstance(text, str) and self.match(text)
        if matched and self.left and not self.send_first:
            self.left -= 1
            self.failed.append(text)
            raise DatabaseError(self.error)
        if matched:
            self.sent.append(text)
        result = getattr(self.inner, method)(sql, *args, **kwargs)
        if matched:
            if self.left:
                self.left -= 1
                self.failed.append(text)
                raise DatabaseError(self.error)
        return result


def _starts(prefix):
    """A ``match`` for statements that start with ``prefix`` as whole words, each word with or
    without backticks: ``DELETE FROM daily_metrics`` matches the driver's ``DELETE FROM
    `daily_metrics` WHERE``, and ``INSERT INTO daily_metrics`` does not match an insert into
    daily_metrics_derived."""
    words = [r"`?" + re.escape(word) + r"`?(?![\w`])" for word in prefix.split()]
    pattern = re.compile(r"\s*" + r"\s+".join(words), re.IGNORECASE)
    return lambda sql: bool(pattern.match(sql))


@pytest.fixture
def no_waits(monkeypatch):
    """The clock's waits, recorded instead of slept; no pause or merge wait between chunks."""
    import time

    monkeypatch.setenv("SIGMARAIL_POPULATE_INTER_CHUNK_SLEEP_SEC", "0")
    monkeypatch.setenv("SIGMARAIL_POPULATE_MERGE_WAIT_SEC", "0")
    waits = []
    monkeypatch.setattr(time, "sleep", waits.append)
    return waits


def _failing_run(client, failing, *, today=TODAY):
    """A full lineage run whose populator talks to ``failing``; returns the populator."""
    pop = _populator(failing, today, Recorder())
    pop.populate_metrics(end_date=str(today), metrics_to_process=list(TARGETS), lineage=True)
    return pop


def _record(pop, target):
    return next(r for r in pop.run_transforms if r["target"] == target)


def _smaller(days):
    """The next chunk size below a chunk of ``days`` days: the next rung, or the largest below it."""
    return LADDER[LADDER.index(days) + 1] if days in LADDER[:-1] else next((n for n in LADDER if n < days), None)


def _ladder_waits(waits):
    """The populate's own waits, without the 5-second polls for deletes still running."""
    from sigmarail.ch_deletes import DELETE_POLL_SECONDS

    return [w for w in waits if w != DELETE_POLL_SECONDS]


def _tickers(client, chunk):
    """The tickers a chunk rebuilds, read from its rows in lineage_work; None for every ticker."""
    if not chunk.scoped:
        return None
    rows = client.query(f"SELECT DISTINCT ticker FROM lineage_work WHERE {chunk.work.where()} ORDER BY ticker")
    return tuple(row[0] for row in rows.result_rows)


def _first_chunk(pop, target):
    return next(chunk for name, chunk in pop._lineage_hook.chunks if name == target)


@pytest.mark.parametrize("target, one_ticker", [
    # A scoped per-ticker view: the chunk holds the one restated ticker, so there are no ticker
    # halves to try and the dates are split.
    ("daily_metrics", True),
    # A date-grain view: the chunk holds every ticker and is not split by ticker.
    ("broad_market_breadth", False),
])
def test_a_memory_failure_on_a_chunk_is_retried_and_the_run_completes(db, no_waits, capsys, target, one_ticker):
    """A month of one ticker's closes is corrected, so each target rebuilds about a month. Its
    first chunk fails once on memory and runs again in the next smaller chunk size."""
    client = db["client"]
    ticker, _, last = _restated_ticker(client)
    _correct_close(client, ticker, date(last.year, last.month - 1, 1))
    failing = FailingClient(client, _starts(f"INSERT INTO {target}"))
    pop = _failing_run(client, failing)

    chunk = _first_chunk(pop, target)
    assert chunk.scoped is one_ticker
    days = (chunk.end - chunk.start).days + 1
    assert _smaller(days) is not None, f"a {days}-day chunk is split, not waited on"
    assert len(failing.failed) == 1
    record = _record(pop, target)
    assert (record["retries"], record["failed"]) == (1, False)
    assert all(r["retries"] == 0 for r in pop.run_transforms if r["target"] != target)
    assert _ladder_waits(no_waits) == [3]
    out = capsys.readouterr().out
    assert f"⚠️  Chunk failed: {target}, " in out
    assert "ClickHouse said: Code: 241. DB::Exception: Memory limit (total) exceeded" in out
    assert (f"🔄 Retrying {target} {chunk.start} to {chunk.end} in {_smaller(days)}-day chunks "
            f"instead of {days}-day chunks.") in out
    assert "two halves" not in out
    assert "already one day long" not in out
    _assert_matches_fresh(db)


def test_a_key_delete_that_fails_on_memory_is_sent_again_when_no_change_is_left_running(db, no_waits, capsys):
    """The 341 comes back before any mutation starts: nothing waits in system.mutations, so the
    delete is sent again after the first wait."""
    client = db["client"]
    ticker, _, last = _restated_ticker(client)
    _correct_close(client, ticker, date(last.year, last.month - 1, 1))
    _drop_day(client, ticker, date(last.year, last.month, 1))  # a key to delete: a rewrite needs none
    failing = FailingClient(client, _starts("DELETE FROM daily_metrics IN PARTITION"), error=MEMORY_341)
    pop = _failing_run(client, failing)

    assert len(failing.failed) == 1
    assert failing.failed[0].startswith("DELETE FROM `daily_metrics` IN PARTITION ID '")
    assert failing.sent.count(failing.failed[0]) == 1, "the delete reached the server once, after the wait"
    assert no_waits.count(30) == 1
    assert _record(pop, "daily_metrics")["retries"] == 1
    assert "Waiting 30 seconds, then running the same statement again (1 of 3)." in capsys.readouterr().out
    _assert_matches_fresh(db)


def test_an_unfinished_change_is_waited_for_then_stopped_and_never_sent_twice(db, no_waits):
    """A real update that fails on one row stays unfinished in system.mutations, its failure
    reason set. With mutations_sync=2 ClickHouse waits for it and reports the failure as Code 341
    with that reason. The wrapper waits instead of queueing a copy; when the reason has lasted
    180 seconds of its waits (the third), it stops the update and reports ClickHouse's reason.
    The waits are recorded, not slept, so the test cannot hang."""
    from sigmarail.populate_retry import RetryFailed, RetryingClient

    client = db["client"]
    client.command("DROP TABLE IF EXISTS t1256_mutation")
    client.command("CREATE TABLE t1256_mutation (x UInt8, y UInt8) ENGINE = MergeTree ORDER BY x")
    try:
        client.command("INSERT INTO t1256_mutation VALUES (1, 0), (2, 0)")
        update = "ALTER TABLE t1256_mutation UPDATE y = throwIf(x = 1, 'MEMORY_LIMIT_EXCEEDED (test)') WHERE 1"
        sent = FailingClient(client, _starts("ALTER TABLE t1256_mutation"), times=0)
        lines, retries = [], []
        retrying = RetryingClient(lambda: sent, sleep=no_waits.append, say=lines.append,
                                  on_retry=lambda: retries.append(1))
        with pytest.raises(RetryFailed, match="The unfinished change to t1256_mutation was stopped; "
                                              "ClickHouse's reason: .*MEMORY_LIMIT_EXCEEDED \\(test\\)"):
            retrying.command(update, settings={"mutations_sync": 2})
        assert len(sent.sent) == 1, "the update reached the server once"
        assert lines[0].startswith("Statement failed on memory: ALTER TABLE t1256_mutation UPDATE "
                                   "y = throwIf(x = 1, 'MEMORY_LIMIT_EXCEEDED (test)') WHERE 1. "
                                   "ClickHouse said: ")
        assert "341" in lines[0], "ClickHouse reports the failed update as Code 341"
        assert no_waits == [30, 60, 120]
        assert len(retries) == 3
        assert lines.count("The change to t1256_mutation that failed is still running in ClickHouse; "
                           "waiting for it instead of sending the statement again.") == 2
        assert _one(client, "SELECT count() FROM system.mutations WHERE database = currentDatabase() "
                            "AND table = 't1256_mutation' AND NOT is_done") == 0
        assert client.query("SELECT x, y FROM t1256_mutation ORDER BY x").result_rows == [(1, 0), (2, 0)]
    finally:
        client.command("DROP TABLE IF EXISTS t1256_mutation")


def _wait_for_mutations(client, table, seconds=60):
    """Really wait, up to ``seconds``, until ``table`` has no unfinished mutation."""
    deadline = monotonic() + seconds
    while _one(client, "SELECT count() FROM system.mutations WHERE database = currentDatabase() "
                       "AND table = {t:String} AND NOT is_done", t=table):
        assert monotonic() < deadline, f"{table}: a mutation was still running after {seconds} s"
        real_sleep(0.2)


def test_a_change_still_running_is_waited_for_and_the_statement_sent_again_after_it(db, no_waits):
    """The update reached the server and its mutation runs for about two seconds, with no
    failure reason. The wrapper waits for it through its three waits and then in 5-second polls,
    stops nothing, and sends the update again once it is done."""
    from sigmarail.populate_retry import RetryingClient

    client = db["client"]
    client.command("DROP TABLE IF EXISTS t1256_running")
    client.command("CREATE TABLE t1256_running (x UInt8, y UInt8) ENGINE = MergeTree ORDER BY x")
    try:
        client.command("INSERT INTO t1256_running VALUES (1, 0), (2, 0)")
        update = "ALTER TABLE t1256_running UPDATE y = y + 1 + sleepEachRow(1) WHERE 1"
        sent = FailingClient(client, _starts("ALTER TABLE t1256_running"), send_first=True)
        lines = []

        def wait(seconds):  # recorded, and a short real wait so the mutation can finish
            no_waits.append(seconds)
            real_sleep(0.05)

        retrying = RetryingClient(lambda: sent, sleep=wait, say=lines.append)
        retrying.command(update, settings={"mutations_sync": 0})
        _wait_for_mutations(client, "t1256_running")

        assert len(sent.sent) == 2, "sent, then sent again after the first finished"
        assert no_waits[:3] == [30, 60, 120]
        assert len(no_waits) > 3 and set(no_waits[3:]) == {5.0}, "then polled until it finished"
        assert lines.count("The change to t1256_running that failed is still running in ClickHouse; "
                           "waiting for it instead of sending the statement again.") == 3
        assert not any("stopped" in line or "Could not" in line for line in lines)
        assert client.query("SELECT x, y FROM t1256_running ORDER BY x").result_rows == [(1, 2), (2, 2)]
    finally:
        client.command("DROP TABLE IF EXISTS t1256_running")


def test_a_failed_clock_read_stops_nothing_and_sends_nothing_again(db, no_waits):
    """Without the server's time before the delete, the wrapper cannot tell its own mutation
    from others on the table: it reports that and neither stops nor resends anything."""
    from sigmarail.populate_retry import RetryFailed, RetryingClient

    client = db["client"]
    client.command("DROP TABLE IF EXISTS t1256_clock")
    client.command("CREATE TABLE t1256_clock (x UInt8) ENGINE = MergeTree ORDER BY x")
    try:
        client.command("INSERT INTO t1256_clock VALUES (1), (2)")
        no_clock = FailingClient(client, _starts("SELECT toUnixTimestamp(now())"),
                                 error="Code: 210. Connection refused (test)")
        sent = FailingClient(no_clock, _starts("DELETE FROM t1256_clock"))
        retrying = RetryingClient(lambda: sent, sleep=no_waits.append, say=lambda line: None)
        with pytest.raises(RetryFailed, match="ClickHouse's clock could not be read before it was sent"):
            retrying.command("DELETE FROM t1256_clock WHERE x = 1")
        assert (len(no_clock.failed), sent.sent, no_waits) == (1, [], [])
        assert client.query("SELECT x FROM t1256_clock ORDER BY x").result_rows == [(1,), (2,)]
    finally:
        client.command("DROP TABLE IF EXISTS t1256_clock")


def test_a_failed_mutations_read_is_waited_on_then_the_delete_is_sent(db, no_waits):
    """The first read of system.mutations fails: the wrapper does not send the delete, waits
    again, reads nothing unfinished and then sends it."""
    from sigmarail.populate_retry import RetryingClient

    client = db["client"]
    client.command("DROP TABLE IF EXISTS t1256_lookup")
    client.command("CREATE TABLE t1256_lookup (x UInt8) ENGINE = MergeTree ORDER BY x")
    try:
        client.command("INSERT INTO t1256_lookup VALUES (1), (2)")
        no_lookup = FailingClient(client, _starts("SELECT mutation_id"),
                                  error="Code: 210. Connection refused (test)")
        sent = FailingClient(no_lookup, _starts("DELETE FROM t1256_lookup"))
        lines, retries = [], []
        retrying = RetryingClient(lambda: sent, sleep=no_waits.append, say=lines.append,
                                  on_retry=lambda: retries.append(1))
        retrying.command("DELETE FROM t1256_lookup WHERE x = 1", settings={"mutations_sync": 2})
        assert no_waits == [30, 60]
        assert len(retries) == 2
        assert lines.count("Could not read the unfinished changes to t1256_lookup; waiting again "
                           "instead of sending the statement.") == 1
        assert (len(no_lookup.failed), sent.sent) == (1, ["DELETE FROM t1256_lookup WHERE x = 1"])
        assert client.query("SELECT x FROM t1256_lookup ORDER BY x").result_rows == [(2,)]
    finally:
        client.command("DROP TABLE IF EXISTS t1256_lookup")


def test_an_insert_that_fails_on_memory_is_named_by_its_table_and_written_once(db, no_waits):
    from sigmarail.populate_retry import RetryingClient

    client = db["client"]
    client.command("DROP TABLE IF EXISTS t1256_insert")
    client.command("CREATE TABLE t1256_insert (x UInt8) ENGINE = MergeTree ORDER BY x")
    try:
        sent = FailingClient(client, _starts("INSERT INTO t1256_insert"))
        lines = []
        retrying = RetryingClient(lambda: sent, sleep=no_waits.append, say=lines.append)
        retrying.insert("t1256_insert", [[1], [2]], column_names=["x"])
        assert no_waits == [30]
        assert lines == [
            "Statement failed on memory: INSERT INTO t1256_insert. ClickHouse said: " + MEMORY_241 + ".",
            "Waiting 30 seconds, then running the same statement again (1 of 3).",
        ]
        assert (sent.failed, sent.sent) == (["INSERT INTO t1256_insert"], ["INSERT INTO t1256_insert"])
        assert client.query("SELECT x FROM t1256_insert ORDER BY x").result_rows == [(1,), (2,)]
    finally:
        client.command("DROP TABLE IF EXISTS t1256_insert")


def test_a_whole_table_insert_that_fails_on_memory_writes_each_row_once(db, no_waits, capsys):
    """broad_market_constituents is written by one INSERT into a plain MergeTree. The failed
    insert wrote its rows; the retry removes this run's rows first, so no (date, ticker) is doubled."""
    client = db["client"]
    ticker, _, last = _restated_ticker(client)
    _correct_close(client, ticker, date(last.year, last.month - 1, 1))
    failing = FailingClient(client, _starts("INSERT INTO broad_market_constituents"), send_first=True)
    pop = _failing_run(client, failing)

    assert len(failing.sent) == 2, "the insert ran, failed and ran again"
    assert _record(pop, "broad_market_constituents")["retries"] == 1
    assert _one(client, "SELECT count() FROM (SELECT date, ticker FROM broad_market_constituents "
                        "GROUP BY date, ticker HAVING count() > 1)") == 0
    out = capsys.readouterr().out
    assert "🧹 Removing the rows this run wrote to broad_market_constituents before running the statement again." in out
    _assert_matches_fresh(db)


def test_a_chunk_that_still_fails_after_every_retry_writes_no_state_and_stays_stale(db, no_waits):
    """Every insert into daily_metrics fails on memory. The one-ticker chunk is split down the
    ladder to one day, each failure followed by a 3-second pause; the one-day chunk then waits
    30, 60 and 120 seconds and fails. The run stops with no state for daily_metrics."""
    client = db["client"]
    ticker, _, last = _restated_ticker(client)
    _correct_close(client, ticker, date(last.year, last.month - 1, 1))
    failing = FailingClient(client, _starts("INSERT INTO daily_metrics"), times=10**6)
    pop = _populator(failing, TODAY, Recorder())
    with pytest.raises(RuntimeError, match="daily_metrics: chunk"):
        pop.populate_metrics(end_date=str(TODAY), metrics_to_process=list(TARGETS), lineage=True)

    chunk = _first_chunk(pop, "daily_metrics")
    assert chunk.scoped
    days = (chunk.end - chunk.start).days + 1
    sizes = [days]
    while _smaller(sizes[-1]) is not None:
        sizes.append(_smaller(sizes[-1]))
    # One failed send per size, the last a one-day chunk; then three more after the waits.
    assert len(failing.failed) == len(sizes) + 3
    assert _ladder_waits(no_waits) == [3] * len(sizes) + [30, 60, 120]
    record = _record(pop, "daily_metrics")
    assert record["failed"] is True
    assert record["retries"] == len(sizes) - 1 + 3, "each smaller size and each wait is a retry"
    from sigmarail.build_id import build_id_text

    assert _one(client, "SELECT count() FROM build_state WHERE `table` = 'daily_metrics' "
                        "AND build_id = {b:String}", b=build_id_text(pop.build_id)) == 0
    assert "daily_metrics" in _stale(client)
