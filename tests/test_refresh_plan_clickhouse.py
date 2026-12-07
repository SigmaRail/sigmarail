"""A planned populate on the test ClickHouse picks the right tickers and dates (#402).

The test builds its own database from the synthetic SEP/SFP/DAILY/TICKERS rows
in ``sigmarail_test``, so it changes nothing other tests read. It runs the
transforms behind every session-dated target (``SESSION_DATED_TARGETS``):

1. a baseline up to the session before the last;
2. one ticker restated by a 2:1 split over its older history, and every ticker
   gaining the last session;
3. a planned run that stops part way through ``daily_metrics`` (a partial
   insert), then a planned rerun.

The rerun's plan holds no ticker the first plan lacked, and after it every
session-dated target has ``daily_metrics``'s latest date for each ticker, the
restated ticker's rows equal a fresh recomputation, and other tickers' older
rows were not rewritten.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

import pytest

from sigmarail.refresh_scope import SESSION_DATED_TARGETS, detect_restatements

pytestmark = pytest.mark.integration

SOURCE_DB = "sigmarail_test"
DB = "t402_refresh_plan"
BASE_TABLES = ("sep", "sfp", "tickers", "daily")
TARGETS = (
    "daily_prices", "daily_price_sequence", "broad_market_constituents", "daily_metrics",
    "ticker_classification_daily", "daily_metrics_derived", "relative_strength_base",
    "relative_strength_ranks", "relative_strength", "industry_group_strength",
    "minervini_trend_template", "screener_price_tech_daily",
)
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
    pop.client = client
    pop._refresh_client = lambda: None  # keep the isolated client
    pop._refresh_screens = lambda: None  # no stored screens in this database
    return pop


def _latest_by_ticker(client, table):
    return dict(client.query(f"SELECT ticker, max(date) FROM {table} GROUP BY ticker").result_rows)


def _rows(client, table, ticker, columns):
    cols = ", ".join(f"`{c}`" for c in columns)
    return client.query(
        f"SELECT {cols} FROM {table} FINAL WHERE ticker = {{t:String}} ORDER BY date", parameters={"t": ticker}
    ).result_rows


def test_a_planned_run_that_stops_part_way_is_completed_by_the_rerun(isolated):
    client, specs = isolated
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

    # 3. A planned run stops part way through daily_metrics: the restated
    #    ticker's first chunk is written for one month, then it fails. (A stop
    #    after daily_metrics completes is #404.)
    stopping = _populator(client)
    real = stopping._execute_transform_for_chunk_with_recovery
    seen = {"stopped": False}

    def stop_part_way(spec, start, end, size, merge_table=None, force_refresh=False):
        scope = stopping._chunk_scope
        if merge_table == "daily_metrics" and scope == [restated] and not seen["stopped"]:
            seen["stopped"] = True
            # Its first month only: the split's rescaled rows run for two years.
            part = (datetime.strptime(start, "%Y-%m-%d") + timedelta(days=30)).strftime("%Y-%m-%d")
            real(spec, start, part, size, merge_table=merge_table, force_refresh=force_refresh)
            raise RuntimeError("stopped part way (test)")
        return real(spec, start, end, size, merge_table=merge_table, force_refresh=force_refresh)

    stopping._execute_transform_for_chunk_with_recovery = stop_part_way
    with pytest.raises(RuntimeError, match="stopped part way"):
        stopping.populate_metrics(end_date=str(last), metrics_to_process=names)
    assert seen["stopped"]

    rerun_plan = detect_restatements(client)
    assert set(rerun_plan.tickers) <= {restated}, "a stopped run adds no ticker to the next plan"
    assert rerun_plan.tickers == [restated], "the unfinished ticker is still planned"

    assert _populator(client).populate_metrics(end_date=str(last), metrics_to_process=names)
    assert detect_restatements(client).restated == {}, "the rerun completed the restated ticker"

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
    columns = {
        t: [c for c in specs[t].columns if c not in ("lastupdated",)]
        for t in ("daily_metrics", "daily_metrics_derived")
    }
    planned = {t: _rows(client, t, restated, cols) for t, cols in columns.items()}
    assert _populator(client).populate_metrics(
        start_date=str(first), end_date=str(last), force_refresh=True, tickers=[restated],
        metrics_to_process=list(columns),
    )
    for target, cols in columns.items():
        fresh = _rows(client, target, restated, cols)
        assert len(fresh) == len(planned[target]) > 0
        for p_row, f_row in zip(planned[target], fresh):
            for col, p, f in zip(cols, p_row, f_row):
                if isinstance(p, float) and isinstance(f, float):
                    assert p == pytest.approx(f, rel=1e-9, abs=1e-12, nan_ok=True), (target, col, p_row[1])
                else:
                    assert p == f, (target, col, p_row[1])

    # Other tickers' older rows were not rewritten: only the new session.
    rewritten = client.query(
        "SELECT ticker, min(date) FROM daily_metrics_derived FINAL WHERE ticker != {t:String} "
        "AND toUnixTimestamp(lastupdated) >= {b:UInt32} GROUP BY ticker HAVING min(date) < {d:Date}",
        parameters={"t": restated, "b": before, "d": prev},
    ).result_rows
    assert rewritten == [], "unrestated tickers start at the target's latest stored date"
