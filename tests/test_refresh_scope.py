"""Refresh planning for sigmarail-populate (ADR 0031, refined by ADR 0032).

Unit tests use a fake client. The restatement query itself runs against
synthetic SEP/SFP and daily_metrics rows in ``clickhouse local`` when the
binary is installed; it needs no server and no Docker.
"""
from __future__ import annotations

import shutil
import subprocess
from datetime import date, timedelta
from types import SimpleNamespace
from typing import List

import pytest

from sigmarail.populate import DataPopulator
from sigmarail.refresh_scope import (
    RefreshPlan,
    RestatedTicker,
    detect_restatements,
    price_coverage_query,
    price_derived_targets,
    restatement_query,
    stale_rows_query,
    ticker_ranges,
    transform_benchmarks,
    transform_grain,
    transform_lookahead_sessions,
)
from sigmarail.transform_sql import _param_literal, discover_transform_specs, parse_transform


# --- metadata ----------------------------------------------------------------


def test_price_derived_targets_follow_sources_transitively():
    sources = {
        "daily_metrics": ["sep", "sfp", "tickers"],
        "relative_strength_ranks": ["relative_strength_base"],
        "relative_strength_base": ["daily_metrics"],
        "arq": ["sf1"],
        "arq_derived": ["arq"],
        "daily_fundamentals": ["daily_metrics", "arq_derived"],
    }
    assert price_derived_targets(sources) == {
        "daily_metrics",
        "relative_strength_base",
        "relative_strength_ranks",
        "daily_fundamentals",
    }


def test_transform_metadata_readers():
    assert transform_grain({"grain": "Ticker"}) == "ticker"
    assert transform_grain({}) is None
    with pytest.raises(ValueError):
        transform_grain({"grain": "weekly"})
    assert transform_benchmarks({"benchmarks": ["SPY"]}) == ["SPY"]
    assert transform_benchmarks(None) == []
    assert transform_lookahead_sessions({"lookahead_sessions": 21}) == 21
    assert transform_lookahead_sessions({}) == 0


def test_array_parameter_literal():
    assert _param_literal(["AAPL", "O'K"], "Array(String)") == "['AAPL', 'O\\'K']"
    assert _param_literal(1, "UInt8") == "1"


# --- plan --------------------------------------------------------------------


def _ticker(name, first, last, ratio_break=None, split=False):
    return RestatedTicker(name, date.fromisoformat(first), date.fromisoformat(last),
                          date.fromisoformat(ratio_break) if ratio_break else None, split)


def test_action_date_is_last_differing_row_unless_an_older_ratio_break():
    dividend = _ticker("AAA", "1998-01-02", "2026-11-27")
    assert dividend.action_date == date(2026, 11, 27)
    stale = _ticker("CCC", "1998-01-02", "2026-11-27", ratio_break="2024-11-01")
    assert stale.action_date == date(2024, 11, 1)


def test_plan_ranges_and_benchmarks():
    plan = RefreshPlan({
        "AAA": _ticker("AAA", "1998-01-02", "2026-11-27"),
        "SPY": _ticker("SPY", "1999-03-01", "2026-11-20"),
        "UVXY": _ticker("UVXY", "2011-10-04", "2026-11-25", split=True),
    })
    assert plan.tickers == ["AAA", "SPY", "UVXY"]
    assert plan.history_start == date(1998, 1, 2)
    assert plan.action_date == date(2026, 11, 20)
    # SPY's dividend restates closeadj only; benchmark readers use close.
    assert plan.restated_benchmarks(["SPY", "UVXY", "SVXY"]) == ["UVXY"]
    assert RefreshPlan().action_date is None
    assert "no restated" in RefreshPlan().summary()


class _FakeClient:
    def __init__(self, tickers, rows_by_low, missing_by_low=None, stale_by_low=None):
        self.tickers = tickers
        self.rows_by_low = rows_by_low
        self.missing_by_low = missing_by_low or {}
        self.stale_by_low = stale_by_low or {}
        self.calls: List[dict] = []
        self.coverage_calls: List[dict] = []
        self.stale_calls: List[dict] = []

    def query(self, sql, parameters=None, settings=None):
        if parameters is None:
            return SimpleNamespace(result_rows=[(t,) for t in self.tickers])
        if "first_stale" in sql:
            self.stale_calls.append(parameters)
            return SimpleNamespace(result_rows=self.stale_by_low.get(parameters["lo"], []))
        if "daily_metrics" in sql:
            self.calls.append(parameters)
            return SimpleNamespace(result_rows=self.rows_by_low.get(parameters["lo"], []))
        assert "daily_prices" in sql
        self.coverage_calls.append(parameters)
        return SimpleNamespace(result_rows=self.missing_by_low.get(parameters["lo"], []))


def test_ticker_ranges_cover_every_ticker_contiguously():
    ranges = ticker_ranges(["A", "B", "C", "D", "E"], 2)
    assert ranges == [("", "D"), ("D", "")]
    assert ticker_ranges([], 4) == [("", "")]
    assert ticker_ranges(["A", "B"], 8) == [("", "B"), ("B", "")]


def test_detect_restatements_reads_every_range():
    client = _FakeClient(["AAA", "BBB", "DDD"], {
        "": [("AAA", date(1998, 1, 2), date(2026, 11, 27), date(1970, 1, 1), 0)],
        "DDD": [("DDD", "2024-07-29", "2024-07-29", "1970-01-01", 1)],
    })
    plan = detect_restatements(client, buckets=3)
    assert [(c["lo"], c["hi"]) for c in client.calls] == [("", "BBB"), ("BBB", "DDD"), ("DDD", "")]
    assert plan.restated["AAA"].ratio_break is None
    assert plan.restated["AAA"].split_adjusted_changed is False
    assert plan.restated["DDD"].action_date == date(2024, 7, 29)
    assert plan.restated["DDD"].split_adjusted_changed is True


def test_rows_missing_from_daily_prices_join_the_plan():
    client = _FakeClient(
        ["AAA", "BBB", "DDD"],
        {"": [("AAA", date(2020, 1, 2), date(2026, 11, 20), date(1970, 1, 1), 1)]},
        {
            "": [("AAA", date(1998, 1, 2), date(2026, 11, 27))],
            "BBB": [("BBB", date(2003, 5, 1), date(2003, 5, 30))],
        },
    )
    plan = detect_restatements(client, buckets=3)
    # The coverage query runs over the same ranges, with no date bound.
    assert client.coverage_calls == client.calls
    assert "toDate(" not in price_coverage_query()
    # AAA is in both results: the wider range wins and the split flag is kept.
    assert plan.restated["AAA"].first_diff == date(1998, 1, 2)
    assert plan.restated["AAA"].last_diff == date(2026, 11, 27)
    assert plan.restated["AAA"].split_adjusted_changed is True
    # Its missing spine rows start in 1998, so date-scoped marts refill from there.
    assert plan.restated["AAA"].action_date == date(1998, 1, 2)
    # BBB misses spine rows only: refreshed from its first missing session,
    # with no benchmark effect.
    assert plan.restated["BBB"].action_date == date(2003, 5, 1)
    assert plan.restated["BBB"].split_adjusted_changed is False
    assert plan.missing_price_rows == {"AAA", "BBB"}
    assert "2 with rows missing from daily_prices" in plan.summary()
    assert plan.history_start == date(1998, 1, 2)


def test_a_multi_day_spine_gap_refills_date_marts_from_its_first_day():
    # The spine lacks AAA's 2026-11-20 .. 2026-11-27; nothing else changed.
    client = _FakeClient(["AAA"], {}, {"": [("AAA", date(2026, 11, 20), date(2026, 11, 27))]})
    plan = detect_restatements(client, buckets=1)
    assert plan.action_date == date(2026, 11, 20)
    pop = _populator(latest="2026-11-28")
    assert pop._planned_date_start(_spec("group_strength_daily", "date"), plan, {"group_strength_daily"}) == "2026-11-20"
    pop._run_planned_transform(_spec("group_strength_daily", "date"), plan, {"group_strength_daily"}, "2026-11-30")
    assert pop.calls[0][0] == "2026-11-20" and all(c[2] is None for c in pop.calls)


def test_an_old_spine_gap_inside_a_dividend_restatement_moves_the_action_date_back():
    # A dividend restates AAA up to 2026-11-20, and the spine also lacks a
    # 2003 session: the earlier date wins.
    found = RestatedTicker("AAA", date(1998, 1, 2), date(2026, 11, 20), split_adjusted_changed=False)
    plan = RefreshPlan()
    plan.add(found)
    plan.add(RestatedTicker("AAA", date(2003, 5, 1), date(2003, 5, 1), split_adjusted_changed=False,
                            first_missing=date(2003, 5, 1)))
    assert plan.restated["AAA"].action_date == date(2003, 5, 1)
    assert plan.restated["AAA"].first_diff == date(1998, 1, 2)


def test_stored_rows_the_source_no_longer_has_join_the_plan_as_stale():
    # MERC's history moved to MERCQ (ADR 0024): its stored rows have no SEP
    # row any more. It is restated from its first stale date and listed for
    # replacement; MERCQ's filled rows come in as missing spine rows.
    client = _FakeClient(
        ["MERC", "MERCQ"], {},
        {"": [("MERCQ", date(1997, 12, 31), date(2021, 9, 29))]},
        {"": [("MERC", date(1997, 12, 31), date(2026, 11, 20))]},
    )
    plan = detect_restatements(client, buckets=1)
    assert client.stale_calls == client.calls
    assert plan.stale_from == {"MERC": date(1997, 12, 31)}
    assert plan.restated["MERC"].action_date == date(1997, 12, 31)
    assert plan.restated["MERC"].split_adjusted_changed is False
    assert plan.tickers == ["MERC", "MERCQ"]
    assert "1 with stored rows SEP/SFP no longer has" in plan.summary()


def test_a_failed_stale_rows_query_fails_the_plan():
    class _Failing(_FakeClient):
        def query(self, sql, parameters=None, settings=None):
            if parameters is not None and "first_stale" in sql:
                raise RuntimeError("TIMEOUT_EXCEEDED")
            return super().query(sql, parameters, settings)

    with pytest.raises(RuntimeError, match="TIMEOUT_EXCEEDED"):
        detect_restatements(_Failing(["AAA"], {}), buckets=1)


def test_a_failed_coverage_query_fails_the_plan():
    class _Failing(_FakeClient):
        def query(self, sql, parameters=None, settings=None):
            if parameters is not None and "daily_prices" in sql:
                raise RuntimeError("MEMORY_LIMIT_EXCEEDED")
            return super().query(sql, parameters, settings)

    with pytest.raises(RuntimeError, match="MEMORY_LIMIT_EXCEEDED"):
        detect_restatements(_Failing(["AAA"], {}), buckets=1)


def test_populate_has_no_capped_price_coverage_check():
    assert not hasattr(DataPopulator, "PRICE_COVERAGE_LOOKBACK_DAYS")
    assert not hasattr(DataPopulator, "_get_daily_prices_coverage_gap_start")


# --- transform contract ------------------------------------------------------


def _core_specs():
    return [s for s in discover_transform_specs() if s.shape == "view" and s.target]


def test_every_price_derived_transform_declares_grain():
    specs = _core_specs()
    derived = price_derived_targets({s.target: s.config.get("sources", []) for s in specs})
    missing = sorted(s.target for s in specs if s.target in derived and transform_grain(s.config) is None)
    assert not missing, f"price-derived transforms without grain: {missing}"


def test_per_ticker_transforms_take_a_ticker_list():
    for spec in _core_specs():
        if transform_grain(spec.config) != "ticker" or spec.config.get("on_hold"):
            continue
        assert spec.param_types.get("scope_tickers") == "Array(String)", spec.target
        assert spec.param_types.get("scope_all") == "UInt8", spec.target


def test_membership_floors_compare_traded_prices():
    by_target = {s.target: s for s in _core_specs()}
    for target in ("broad_market_constituents", "group_strength_daily"):
        body = by_target[target].body
        assert "closeunadj >= 10.0" in body, target
        assert "`close` >= 10.0" not in body, target


# --- populate integration (fake execution) -----------------------------------


def _populator(latest="2026-11-27"):
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = None
    pop._chunk_scope = None
    pop.chunk_size_mappings = {"1w": 7, "1m": 30, "3m": 90, "12m": 365}
    pop.calls = []
    pop._latest_target_start = lambda target: latest
    pop._get_freshness_start_date_for_source = lambda *a, **k: None

    def run(spec, start, end, size, merge_table=None, force_refresh=False):
        pop.calls.append((start, end, None if pop._chunk_scope is None else list(pop._chunk_scope), force_refresh))
        return True

    pop._execute_transform_for_chunk_with_recovery = run
    return pop


def _spec(target, grain, **extra):
    config = {"order": 1, "target": target, "sources": ["daily_metrics"], "chunk_size": "1m", **extra}
    if grain:
        config["grain"] = grain
    import json
    ddl = (
        f"CREATE VIEW xform_{target} (ticker, date) COMMENT '{json.dumps(config)}' AS "
        "SELECT ticker, date FROM daily_metrics WHERE date BETWEEN {chunk_start_date:String} "
        "AND {chunk_end_date:String} AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, ticker))"
    )
    return parse_transform(ddl, name=target)


PLAN = RefreshPlan({
    "AAA": _ticker("AAA", "1998-01-02", "2026-11-20"),
    "SPY": _ticker("SPY", "1999-03-01", "2026-11-24"),
})


def test_per_ticker_transform_refreshes_restated_history_then_all_tickers_from_action_date():
    pop = _populator()
    pop._run_planned_transform(_spec("daily_metrics", "ticker"), PLAN, {"daily_metrics"}, "2026-11-30")
    scoped = [c for c in pop.calls if c[2] is not None]
    unscoped = [c for c in pop.calls if c[2] is None]
    assert scoped[0][0] == "1998-01-02" and scoped[-1][1] == "2026-11-19"
    assert all(c[2] == ["AAA", "SPY"] for c in scoped)
    assert unscoped[0][0] == "2026-11-20" and unscoped[-1][1] == "2026-11-30"
    assert all(c[3] for c in pop.calls), "planned chunks bypass internal freshness"


def test_date_transform_refreshes_every_ticker_from_action_date_only():
    pop = _populator()
    pop._run_planned_transform(_spec("relative_strength_ranks", "date"), PLAN, {"relative_strength_ranks"}, "2026-11-30")
    assert all(c[2] is None for c in pop.calls)
    assert pop.calls[0][0] == "2026-11-20"


def test_new_sessions_only_when_nothing_restated():
    pop = _populator(latest="2026-11-27")
    pop._run_planned_transform(_spec("daily_metrics", "ticker"), RefreshPlan(), {"daily_metrics"}, "2026-11-30")
    assert pop.calls == [("2026-11-27", "2026-11-30", None, True)]


def test_forward_window_moves_the_date_refresh_earlier():
    pop = _populator()
    pop._run_planned_transform(
        _spec("screener_forward_returns_daily", "ticker", lookahead_sessions=21),
        PLAN, {"screener_forward_returns_daily"}, "2026-11-30",
    )
    unscoped = [c for c in pop.calls if c[2] is None]
    assert unscoped[0][0] <= "2026-10-21"  # 21 sessions before 2026-11-20


def test_restated_benchmark_split_refreshes_every_ticker():
    plan = RefreshPlan({
        "AAA": _ticker("AAA", "1998-01-02", "2026-11-20"),
        "SPY": _ticker("SPY", "1999-03-01", "2026-11-24", split=True),
    })
    pop = _populator()
    pop._run_planned_transform(
        _spec("relative_strength_base", "ticker", benchmarks=["SPY"]), plan, {"relative_strength_base"}, "2026-11-30"
    )
    assert all(c[2] is None for c in pop.calls)
    assert pop.calls[0][0] == "1998-01-02"


def test_price_derived_transform_without_grain_fails_loudly():
    pop = _populator()
    with pytest.raises(ValueError, match="declares no grain"):
        pop._run_planned_transform(_spec("daily_metrics", None), PLAN, {"daily_metrics"}, "2026-11-30")


def test_plan_only_executes_nothing():
    pop = _populator()
    pop._run_planned_transform(_spec("daily_metrics", "ticker"), PLAN, {"daily_metrics"}, "2026-11-30", plan_only=True)
    assert pop.calls == []


class _CommandClient:
    """Answers the system.columns read and records commands, in order."""

    def __init__(self, columns=("ticker", "date", "close"), events=None):
        self.columns = columns
        self.commands: List[tuple] = []
        self.events = events if events is not None else []

    def query(self, sql, parameters=None, settings=None):
        assert "system.columns" in sql
        return SimpleNamespace(result_rows=[(c,) for c in self.columns])

    def command(self, sql, parameters=None, settings=None):
        self.commands.append((sql, dict(parameters or {}), dict(settings or {})))
        self.events.append("delete")


def _stale_plan(n=1):
    plan = RefreshPlan({"AAA": _ticker("AAA", "1998-01-02", "2026-11-20")})
    for i in range(n):
        name = f"OLD{i:03d}"
        plan.add(RestatedTicker(name, date(1997, 12, 31), date(2026, 11, 20),
                                split_adjusted_changed=False, first_missing=date(1997, 12, 31)))
        plan.stale_from[name] = date(1997, 12, 31) + timedelta(days=i)
    return plan


def test_stale_rows_are_deleted_before_the_target_refreshes():
    pop = _populator()
    events: List[str] = []
    pop.client = _CommandClient(events=events)
    original = pop._execute_transform_for_chunk_with_recovery

    def run(*args, **kwargs):
        events.append("insert")
        return original(*args, **kwargs)

    pop._execute_transform_for_chunk_with_recovery = run
    pop._run_planned_transform(_spec("daily_prices", "ticker"), _stale_plan(), {"daily_prices"}, "2026-11-30")
    assert events[0] == "delete" and "insert" in events[1:], "cleared before any chunk is written"
    (sql, params, settings), = pop.client.commands
    assert sql == "DELETE FROM daily_prices WHERE (ticker = {t0:String} AND date >= {d0:Date})"
    assert params == {"t0": "OLD000", "d0": date(1997, 12, 31)}
    assert settings == {"lightweight_deletes_sync": 2}
    # The first stale date is the plan's action date (ADR 0032 rule 5), so every
    # ticker, the stale one included, is rewritten from it: whatever SEP/SFP
    # still has for the stale ticker comes back, and the rest stays deleted.
    assert pop.calls[0][0] == "1997-12-31" and all(c[2] is None for c in pop.calls)


def test_date_scoped_targets_clear_stale_tickers_too_and_refresh_from_their_first_stale_date():
    pop = _populator()
    pop.client = _CommandClient()
    plan = _stale_plan()
    pop._run_planned_transform(_spec("relative_strength_ranks", "date"), plan, {"relative_strength_ranks"}, "2026-11-30")
    assert len(pop.client.commands) == 1
    assert pop.calls[0][0] == "1997-12-31", "every ticker is refreshed from the first stale date"


def test_stale_deletes_are_batched_and_skip_tables_without_ticker_and_date():
    pop = _populator()
    pop.client = _CommandClient()
    pop._clear_stale_rows("daily_prices", _stale_plan(n=120))
    assert [len(p) // 2 for _, p, _ in pop.client.commands] == [50, 50, 20]
    pop.client = _CommandClient(columns=("date", "breadth"))
    pop._clear_stale_rows("market_breadth_daily", _stale_plan())
    assert pop.client.commands == []
    pop._clear_stale_rows("daily_prices", RefreshPlan({"AAA": _ticker("AAA", "1998-01-02", "2026-11-20")}))
    assert pop.client.commands == [], "nothing stale, nothing read or deleted"


def test_chunk_params_carry_the_ticker_scope():
    pop = _populator()
    spec = _spec("daily_metrics", "ticker")
    assert pop._chunk_sql_params(spec, "2026-01-01", "2026-01-31")["scope_all"] == 1
    pop._chunk_scope = ["AAA"]
    params = pop._chunk_sql_params(spec, "2026-01-01", "2026-01-31")
    assert params["scope_all"] == 0 and params["scope_tickers"] == ["AAA"]


# --- the restatement query on synthetic rows ---------------------------------

_SYNTHETIC = """
CREATE TABLE tickers (ticker String, `table` String, lastupdated DateTime) ENGINE=ReplacingMergeTree(lastupdated) ORDER BY ticker;
CREATE TABLE sep (ticker String, date Date, open Nullable(Float64), high Nullable(Float64), low Nullable(Float64),
  close Nullable(Float64), volume Nullable(Float64), closeadj Nullable(Float64), lastupdated DateTime)
  ENGINE=ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE sfp AS sep;
CREATE TABLE daily_metrics AS sep;
INSERT INTO tickers VALUES ('AAA','SEP',now()),('BBB','SEP',now()),('CCC','SEP',now()),('DDD','SEP',now()),('EEE','SEP',now()),('FFF','SFP',now());
CREATE TABLE days ENGINE=Memory AS
  SELECT d, toUInt32(row_number() OVER (ORDER BY d) - 1) AS i
  FROM (SELECT toDate('2024-01-01') + number AS d FROM numbers(430) WHERE toDayOfWeek(toDate('2024-01-01') + number) <= 5)
  ORDER BY d LIMIT 300;
CREATE TABLE base ENGINE=Memory AS
  SELECT t, d, i, if(t='EEE', 0.05 + i*0.0001, 50 + i*0.1) AS p
  FROM days CROSS JOIN (SELECT arrayJoin(['AAA','BBB','CCC','DDD','EEE','FFF']) AS t) AS tt;
INSERT INTO daily_metrics SELECT t, d, p, p*1.01, p*0.99, p, 1000, round(p, 3), now() FROM base;
-- AAA: dividend at session 250. CCC: an older restatement at session 100 that
-- was never applied, plus a dividend at 280. DDD: one corrected close at 150.
-- EEE: a penny stock (rounding noise) with a dividend at 290. BBB, FFF: unchanged.
INSERT INTO sep SELECT t, d, p, p*1.01, p*0.99, if(t='DDD' AND i=150, p+1, p), 1000,
  round(p * multiIf(t='AAA' AND i<250, 0.99, t='CCC' AND i<100, 0.98*0.995, t='CCC' AND i<280, 0.995,
                    t='EEE' AND i<290, 0.97, 1.0), 3), now()
FROM base WHERE t != 'FFF';
INSERT INTO sfp SELECT t, d, p, p*1.01, p*0.99, p, 1000, round(p, 3), now() FROM base WHERE t = 'FFF';
-- GGG: a rename moved sessions 0-199 to it; daily_metrics holds 200 onward.
INSERT INTO tickers VALUES ('GGG','SEP',now());
INSERT INTO sep SELECT 'GGG', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB';
INSERT INTO daily_metrics SELECT 'GGG', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB' AND i >= 200;
-- BBB: a new session after daily_metrics' latest date is not a restatement.
INSERT INTO sep SELECT 'BBB', d + 7, p, p*1.01, p*0.99, p, 1000, round(p, 3), now() FROM base WHERE t = 'BBB' AND i = 299;
"""


def _run_local(script: str, query: str) -> dict:
    """Run a synthetic script and one query in ``clickhouse local``."""
    out = subprocess.run(
        ["clickhouse", "local", "--param_lo=", "--param_hi=", "--multiquery", "--query",
         script + query + " FORMAT TSV;"],
        capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, check=True,
    ).stdout
    return {r.split("\t")[0]: r.split("\t")[1:] for r in out.strip().splitlines()}


def _as_tsv(value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _run_server(script: str, query: str) -> dict:
    """Run a synthetic script and one query in a throwaway database on the test ClickHouse."""
    import os
    import clickhouse_connect
    from sigmarail.sql_script import split_sql_statements

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t107_refresh_scope"
    admin = clickhouse_connect.get_client(host=host, port=port, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(host=host, port=port, username="default", password="", database=database)
        for statement in split_sql_statements(script):
            client.command(statement)
        rows = client.query(query, parameters={"lo": "", "hi": ""}).result_rows
        client.close()
        return {r[0]: [_as_tsv(v) for v in r[1:]] for r in rows}
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


def _check_restatements(rows: dict) -> None:
    assert set(rows) == {"AAA", "CCC", "DDD", "EEE", "GGG"}
    # GGG: rows moved in by a rename count as restated, split-adjusted history.
    assert rows["GGG"][0] == "2024-01-01" and rows["GGG"][3] == "1"
    assert rows["GGG"][1] < "2024-10-11"
    # AAA: rescaled before the ex-date; refreshed from the last rescaled row.
    assert rows["AAA"] == ["2024-01-01", "2024-12-13", "1970-01-01", "0"]
    # CCC: an older ratio break moves its action date back to that month.
    assert rows["CCC"][2] == "2024-05-01"
    # DDD: one corrected close; split-adjusted prices changed on that date only.
    assert rows["DDD"] == ["2024-07-29", "2024-07-29", "1970-01-01", "1"]
    # EEE: rounding noise in a sub-$1 price raises no false ratio break.
    assert rows["EEE"][2] == "1970-01-01"


_SYNTHETIC_SPINE = """
CREATE TABLE daily_prices (ticker String, date Date, lastupdated DateTime) ENGINE=ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
-- AAA: complete. CCC: sessions 10-19 were never written (far older than any
-- lookback). DDD: the latest covered session is missing (a partly written
-- insert). EEE: no rows at all. FFF (a fund): complete. BBB: complete, and its
-- newer SEP session is a new session, not a gap. ZZZ has prices but no TICKERS
-- row, so the spine does not expect it.
INSERT INTO daily_prices SELECT t, d, now() FROM base
WHERE t IN ('AAA', 'BBB', 'FFF') OR (t = 'CCC' AND NOT (i BETWEEN 10 AND 19)) OR (t = 'DDD' AND i < 299);
INSERT INTO sep SELECT 'ZZZ', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB';
"""


def _check_coverage(rows: dict) -> None:
    assert set(rows) == {"CCC", "DDD", "EEE", "GGG"}
    # CCC: a ten-session hole far older than any lookback.
    assert rows["CCC"] == ["2024-01-15", "2024-01-26"]
    assert rows["DDD"] == ["2025-02-21", "2025-02-21"]
    assert rows["EEE"] == ["2024-01-01", "2025-02-21"]


_SYNTHETIC_STALE = """
-- OLD: a renamed symbol whose rows were moved away (ADR 0024); daily_metrics
-- and daily_prices still hold sessions 0-49, SEP has none. HHH lost its
-- TICKERS row but keeps its SEP rows, so it is not stale. MIX: SEP still has
-- sessions 0-9; sessions 10-19 are stored but gone from SEP.
INSERT INTO daily_metrics SELECT 'OLD', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB' AND i < 50;
INSERT INTO daily_prices SELECT 'OLD', d, now() FROM base WHERE t = 'BBB' AND i < 50;
INSERT INTO sep SELECT 'HHH', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB' AND i < 5;
INSERT INTO daily_metrics SELECT 'HHH', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB' AND i < 5;
INSERT INTO sep SELECT 'MIX', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB' AND i < 10;
INSERT INTO daily_prices SELECT 'MIX', d, now() FROM base WHERE t = 'BBB' AND i < 20;
"""


def _check_stale(rows: dict) -> None:
    assert set(rows) == {"OLD", "MIX"}
    assert rows["OLD"] == ["2024-01-01", "2024-03-08"]
    assert rows["MIX"] == ["2024-01-15", "2024-01-26"]


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
def test_stale_rows_query_on_synthetic_prices():
    _check_stale(_run_local(_SYNTHETIC + _SYNTHETIC_SPINE + _SYNTHETIC_STALE, stale_rows_query()))


@pytest.mark.integration
def test_stale_rows_query_on_the_test_clickhouse(global_client):
    _check_stale(_run_server(_SYNTHETIC + _SYNTHETIC_SPINE + _SYNTHETIC_STALE, stale_rows_query()))


@_needs_local
def test_restatement_query_on_synthetic_prices():
    _check_restatements(_run_local(_SYNTHETIC, restatement_query()))


@_needs_local
def test_price_coverage_query_on_synthetic_prices():
    _check_coverage(_run_local(_SYNTHETIC + _SYNTHETIC_SPINE, price_coverage_query()))


# CI's unit job has no clickhouse binary; the integration job runs the same
# synthetic checks on its managed ClickHouse.


@pytest.mark.integration
def test_restatement_query_on_the_test_clickhouse(global_client):
    _check_restatements(_run_server(_SYNTHETIC, restatement_query()))


@pytest.mark.integration
def test_price_coverage_query_on_the_test_clickhouse(global_client):
    _check_coverage(_run_server(_SYNTHETIC + _SYNTHETIC_SPINE, price_coverage_query()))
