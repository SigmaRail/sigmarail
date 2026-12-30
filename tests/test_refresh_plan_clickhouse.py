"""A planned populate on the test ClickHouse picks the right tickers and dates (#402).

The test builds its own database from the synthetic SEP/SFP/DAILY/TICKERS rows
in ``sigmarail_test``, so it changes nothing other tests read. It runs the
transforms behind every session-dated target (``SESSION_DATED_TARGETS``):

1. a baseline up to the session before the last;
2. one ticker restated by a 2:1 split over its older history, and every ticker
   gaining the last session;
3. planned runs that stop: part way through ``daily_metrics`` (a partial
   insert), after ``daily_metrics`` completes (#404), and part way through a
   later downstream target (``relative_strength_base``); then a planned rerun.

No rerun's plan holds a ticker the first plan lacked. After the last one,
every session-dated target has ``daily_metrics``'s latest date for each
ticker, the restated ticker's rows equal a fresh recomputation, no unfinished
plan is left, and other tickers' older rows in each own-price per-ticker
target were not rewritten.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

import pytest

from sigmarail.refresh_scope import SESSION_DATED_TARGETS, date_scoped_targets, detect_restatements
from tests.support.query_size import SizeGuard
from tests.support.ticker_gate import install_gate

pytestmark = pytest.mark.integration

SOURCE_DB = "sigmarail_test"
DB = "t402_refresh_plan"
BASE_TABLES = ("sep", "sfp", "tickers", "daily")
TARGETS = (
    "daily_prices", "daily_price_sequence", "broad_market_constituents", "daily_metrics", "ema_daily",
    "ticker_classification_daily", "daily_metrics_derived", "relative_strength_base",
    "relative_strength_ranks", "relative_strength", "industry_group_strength",
    "minervini_trend_template", "screener_price_tech_daily",
    "weekly_metrics", "ema_weekly", "weekly_metrics_derived", "stage_analysis",
)
# Per-ticker targets built from each ticker's own prices (refresh_scope.date_scoped_targets).
OWN_PRICE_TARGETS = ("daily_prices", "daily_metrics", "daily_metrics_derived", "weekly_metrics",
                     "relative_strength_base")
# Per-ticker targets recomputed for the restated ticker by a scoped forced run.
RECOMPUTED = ("daily_metrics", "daily_metrics_derived", "weekly_metrics")
PRICE_COLUMNS = ("open", "high", "low", "close", "volume", "closeadj")


def _connect(database=None):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database or "default",
    )


def _one(client, sql, **parameters):
    return client.query(sql, parameters=parameters).result_rows[0][0]


@pytest.fixture
def isolated(global_client):
    """A database with the base tables, the targets and their transform views."""
    from sigmarail.config import get_schema_files
    from sigmarail.sql_script import split_sql_statements
    from sigmarail.transform_sql import discover_transform_specs

    assert SESSION_DATED_TARGETS <= set(TARGETS), "every session-dated target is built here"
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {DB}")
    admin.command(f"CREATE DATABASE {DB}")
    client = None
    try:
        for table in BASE_TABLES + TARGETS:
            admin.command(f"CREATE TABLE {DB}.{table} AS {SOURCE_DB}.{table}")
        client = _connect(DB)
        # Every populate run first fingerprints its sources into build_state (ADR 0068 rule 8).
        for name in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
            schema = next(path for path in get_schema_files() if path.name == name)
            for statement in split_sql_statements(schema.read_text(encoding="utf-8")):
                client.command(statement)
        install_gate(client, actions_from=SOURCE_DB)  # every target takes its tickers from the gate (ADR 0135)
        specs = {s.target: s for s in discover_transform_specs() if s.target in TARGETS and s.shape == "view"}
        assert set(specs) == set(TARGETS)
        for spec in specs.values():
            client.command(f"DROP VIEW IF EXISTS {spec.view_name}")
            client.command(spec.create_ddl)
        yield client, specs
    finally:
        if client is not None:
            client.close()
        admin.command(f"DROP DATABASE IF EXISTS {DB}")
        admin.close()


def _populator(client):
    from sigmarail.populate import DataPopulator

    pop = DataPopulator()
    pop.client = SizeGuard(client)  # ADR 0127 rule 9: no query grows with the work
    pop._refresh_client = lambda: None  # keep the isolated client
    pop._refresh_screens = lambda: None  # no stored screens in this database
    pop._check_ticker_gate = lambda limited_from: None  # the gate check is tested in tests/test_ticker_gate.py
    return pop


def _latest_by_ticker(client, table):
    return dict(client.query(f"SELECT ticker, max(date) FROM {table} GROUP BY ticker").result_rows)


def _rows(client, table, ticker, columns):
    cols = ", ".join(f"`{c}`" for c in columns)
    return client.query(
        f"SELECT {cols} FROM {table} FINAL WHERE ticker = {{t:String}} ORDER BY date", parameters={"t": ticker}
    ).result_rows


def _stopping(client, restated, target, *, part_days=None):
    """A populator that stops in ``target``: in its first chunk of the restated
    ticker after ``part_days`` days of it are written, or (``part_days`` None)
    before writing anything to it."""
    pop = _populator(client)
    real = pop._execute_transform_for_chunk_with_recovery
    seen = {"stopped": False}

    def chunk_tickers():
        """The running chunk's tickers, read from its lineage_work rows."""
        if pop._work is None:
            return None
        return [t for (t,) in client.query(
            f"SELECT DISTINCT ticker FROM lineage_work WHERE {pop._work_where(pop._work)} ORDER BY ticker"
        ).result_rows]

    def run(spec, start, end, size, merge_table=None):
        if merge_table == target and not seen["stopped"] and (part_days is None or chunk_tickers() == [restated]):
            seen["stopped"] = True
            if part_days is not None:
                part = (datetime.strptime(start, "%Y-%m-%d") + timedelta(days=part_days)).strftime("%Y-%m-%d")
                real(spec, start, part, size, merge_table=merge_table)
            raise RuntimeError(f"stopped in {target} (test)")
        return real(spec, start, end, size, merge_table=merge_table)

    pop._execute_transform_for_chunk_with_recovery = run
    return pop, seen


def test_planned_runs_that_stop_are_completed_by_the_rerun(isolated, tmp_path, monkeypatch):
    client, specs = isolated
    monkeypatch.setenv("SIGMARAIL_REFRESH_STATE_DIR", str(tmp_path))
    unfinished_file = tmp_path / f"refresh-plan-unfinished-{DB}.json"
    scoped = date_scoped_targets({t: s.config for t, s in specs.items()})
    assert not scoped & set(OWN_PRICE_TARGETS) and "stage_analysis" in scoped
    names = list(TARGETS)
    last = _one(client, f"SELECT max(date) FROM {SOURCE_DB}.sep")
    prev = _one(client, f"SELECT max(date) FROM {SOURCE_DB}.sep WHERE date < {{d:Date}}", d=last)
    first = _one(client, f"SELECT min(date) FROM {SOURCE_DB}.sep")
    restated = _one(
        client,
        f"SELECT s.ticker FROM {SOURCE_DB}.sep AS s FINAL INNER JOIN {SOURCE_DB}.tickers AS t FINAL "
        "ON t.ticker = s.ticker AND t.`table` IN ('SEP', 'stocks') WHERE s.ticker != 'SPY' "
        "GROUP BY s.ticker HAVING min(s.date) = {f:Date} AND max(s.date) = {l:Date} ORDER BY s.ticker LIMIT 1",
        f=first, l=last,
    )
    split_date = first + (prev - first) / 2

    # 1. Baseline up to the session before the last.
    client.command(f"INSERT INTO tickers SELECT * FROM {SOURCE_DB}.tickers")
    for table in ("sep", "sfp", "daily"):
        client.command(
            f"INSERT INTO {table} SELECT * FROM {SOURCE_DB}.{table} WHERE date <= {{d:Date}}", parameters={"d": prev}
        )
    assert _populator(client).populate_metrics(
        start_date=str(first), end_date=str(prev), metrics_to_process=names, force_refresh=True,
    )
    assert detect_restatements(client).restated == {}, "the baseline is consistent"
    latest_before = {t: _one(client, f"SELECT max(date) FROM {t}") for t in OWN_PRICE_TARGETS}
    before = int(_one(client, "SELECT toUnixTimestamp(now())"))

    # 2. A 2:1 split rescales the restated ticker's older history; every ticker gains the last session.
    client.command(
        "INSERT INTO sep SELECT * REPLACE (open / 2 AS open, high / 2 AS high, low / 2 AS low, close / 2 AS close, "
        "volume * 2 AS volume, closeadj / 2 AS closeadj, now() AS lastupdated) "
        "FROM sep FINAL WHERE ticker = {t:String} AND date < {d:Date}",
        parameters={"t": restated, "d": split_date},
    )
    for table in ("sep", "sfp", "daily"):
        client.command(
            f"INSERT INTO {table} SELECT * FROM {SOURCE_DB}.{table} WHERE date = {{d:Date}}", parameters={"d": last}
        )
    plan = detect_restatements(client)
    assert plan.tickers == [restated]
    assert plan.causes.get("price_diff") == {restated}

    # 3a. A stop part way through daily_metrics: one month of the restated ticker is written.
    pop, seen = _stopping(client, restated, "daily_metrics", part_days=30)
    with pytest.raises(RuntimeError, match="stopped in daily_metrics"):
        pop.populate_metrics(end_date=str(last), metrics_to_process=names)
    assert seen["stopped"]
    assert detect_restatements(client).tickers == [restated], "daily_metrics still differs: detected again"

    # 3b. A stop after daily_metrics completes, before daily_metrics_derived writes (#404).
    pop, seen = _stopping(client, restated, "daily_metrics_derived")
    with pytest.raises(RuntimeError, match="stopped in daily_metrics_derived"):
        pop.populate_metrics(end_date=str(last), metrics_to_process=names)
    assert seen["stopped"]
    assert detect_restatements(client).restated == {}, "daily_metrics matches SEP: detection alone forgets it"
    assert unfinished_file.exists(), "the unfinished plan is recorded"

    # 3c. A stop part way through a later downstream target (relative_strength_base).
    pop, seen = _stopping(client, restated, "relative_strength_base", part_days=30)
    with pytest.raises(RuntimeError, match="stopped in relative_strength_base"):
        pop.populate_metrics(end_date=str(last), metrics_to_process=names)
    assert seen["stopped"]
    carried = _populator(client)._read_pending_plans()
    assert {t for e in carried for t in e.plan.restated} == {restated}, "no stop adds a ticker"
    remaining = set().union(*(e.targets for e in carried))
    assert "relative_strength_base" in remaining and "stage_analysis" in remaining
    assert not remaining & {"daily_metrics", "daily_metrics_derived", "weekly_metrics"}, "completed targets are done"

    # 4. The rerun completes everything.
    assert _populator(client).populate_metrics(end_date=str(last), metrics_to_process=names)
    assert not unfinished_file.exists(), "a completed run leaves nothing unfinished"
    assert detect_restatements(client).restated == {}

    # Every session-dated target reaches daily_metrics's latest date for each ticker.
    expected = _latest_by_ticker(client, "daily_metrics")
    assert set(expected.values()) == {last}
    for target in sorted(SESSION_DATED_TARGETS):
        latest = _latest_by_ticker(client, target)
        wrong = {t: d for t, d in latest.items() if t in expected and d != expected[t]}
        assert not wrong, f"{target}: latest date differs from daily_metrics for {wrong}"

    # The restated ticker's history equals SEP and a fresh recomputation.
    sep_rows = _rows(client, "sep", restated, ("date",) + PRICE_COLUMNS)
    stored = _rows(client, "daily_metrics", restated, ("date",) + PRICE_COLUMNS)
    assert [r[0] for r in stored] == [r[0] for r in sep_rows]
    for s_row, t_row in zip(sep_rows, stored):
        assert list(t_row[1:]) == pytest.approx(list(s_row[1:]), rel=1e-9), t_row[0]
    columns = {t: [c for c in specs[t].columns if c != "lastupdated"] for t in RECOMPUTED}
    planned = {t: _rows(client, t, restated, cols) for t, cols in columns.items()}
    assert _populator(client).populate_metrics(
        start_date=str(first), end_date=str(last), force_refresh=True, tickers=[restated],
        metrics_to_process=list(columns),
    )
    for target, cols in columns.items():
        fresh = _rows(client, target, restated, cols)
        assert len(fresh) == len(planned[target]) > 0, target
        for p_row, f_row in zip(planned[target], fresh):
            for col, p, f in zip(cols, p_row, f_row):
                if isinstance(p, float) and isinstance(f, float):
                    assert p == pytest.approx(f, rel=1e-9, abs=1e-12, nan_ok=True), (target, col, p_row[:2])
                else:
                    assert p == f, (target, col, p_row[:2])

    # Other tickers' older rows were not rewritten, in any own-price per-ticker target.
    for target in OWN_PRICE_TARGETS:
        rewritten = client.query(
            f"SELECT ticker, min(date) FROM {target} FINAL WHERE ticker != {{t:String}} "
            "AND toUnixTimestamp(lastupdated) >= {b:UInt32} GROUP BY ticker HAVING min(date) < {d:Date}",
            parameters={"t": restated, "b": before, "d": latest_before[target]},
        ).result_rows
        assert rewritten == [], f"{target}: unrestated tickers start at its latest stored date"
