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
from datetime import date, timedelta

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import lineage
from sigmarail.lineage_audit import audit

pytestmark = pytest.mark.integration

SOURCE_DB = "sigmarail_test"
DB = "t412_lineage"
BASE_DB = "t412_lineage_base"
FRESH_DB = "t412_lineage_fresh"
SOURCES = ("sep", "sfp", "tickers")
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
    """An empty database with the sources' and targets' tables, build_state and the views."""
    from sigmarail.config import get_schema_files
    from sigmarail.sql_script import split_sql_statements

    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    for table in SOURCES + TARGETS:
        admin.command(f"CREATE TABLE {database}.{table} AS {SOURCE_DB}.{table}")
    client = _connect(database)
    schema = next(path for path in get_schema_files() if path.name == "211-schema-build_state.sql")
    for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
        client.command(statement)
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
    pop.client = client
    pop._refresh_client = lambda: None  # keep the isolated client
    pop._refresh_screens = lambda: None  # no stored screens in this database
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

#: Columns whose values depend on where a chunk starts: a view bug, not the driver's (#467).
CHUNK_DEPENDENT = {
    "broad_market_breadth": {"pct_above_sma20d_sma5", "pct_above_sma50d_sma5", "pct_above_sma200d_sma5"},
}


def _shape(client, table):
    skip = STAMPS | CHUNK_DEPENDENT.get(table, set())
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

    A full rebuild depends only on the sources and the views, so tests that end on the same
    sources share its fingerprints.
    """
    admin, client = chain["admin"], chain["client"]
    views = views or chain["views"]
    sources = []
    for table in SOURCES:
        rows = fpm.piece_fingerprints(client, fpm.table_fingerprint_query(client, table, "table"))
        sources.append(next(iter(rows.values()))[0] if rows else None)
    key = (tuple(sources), tuple(sorted(views.items())))
    ours = _fingerprints(client)
    differ = None
    if _FRESH["key"] != key:
        fresh = _create_database(admin, FRESH_DB, views)
        try:
            _copy(admin, DB, FRESH_DB, SOURCES)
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
        assert chunks and all(c.tickers == (ticker,) for c in chunks), f"{target} rebuilds only {ticker}"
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

        def partial(spec, start, end, size, merge_table=None, force_refresh=False):
            if merge_table == target:
                first, last = date.fromisoformat(start), date.fromisoformat(end)
                real(spec, start, (first + (last - first) / 2).isoformat(), size,
                     merge_table=merge_table, force_refresh=force_refresh)
                recorder.stopped = True
                raise RuntimeError(f"stopped part way through {target} (test)")
            return real(spec, start, end, size, merge_table=merge_table, force_refresh=force_refresh)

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
    assert manual.targets() == {"daily_metrics"} and all(c.tickers == (ticker,) for c in manual.of("daily_metrics"))

    stale = _stale(client)
    assert "daily_metrics" not in stale, "the manual run recorded its pieces"
    assert stale.get("daily_metrics_derived"), "what reads it is stale"
    nightly = _run(client)
    assert "daily_metrics" not in nightly.targets()
    assert all(c.tickers == (ticker,) for c in nightly.of("daily_metrics_derived"))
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
    assert recorder.of("daily_metrics") and all(c.tickers == (ticker,) for c in recorder.of("daily_metrics"))
    assert "broad_market_breadth" not in recorder.targets(), "breadth reads close and its averages, not closeadj"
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
    for table in ("sep", "tickers"):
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
    assert _one(client, "SELECT count() FROM build_state FINAL WHERE ticker = {t:String}", t=ticker) == 0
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
