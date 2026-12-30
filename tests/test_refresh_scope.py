"""Refresh planning for sigmarail-populate (ADR 0031, refined by ADR 0032).

Unit tests use a fake client. The restatement query itself runs against
synthetic SEP/SFP and daily_metrics rows in ``clickhouse local`` when the
binary is installed; it needs no server and no Docker.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta
from types import SimpleNamespace
from typing import List

import pytest

from sigmarail.populate import DataPopulator
from sigmarail.refresh_scope import (
    SESSION_SPINE_TARGETS,
    PendingPlan,
    RefreshPlan,
    RestatedTicker,
    date_scoped_targets,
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
from tests.support.ticker_gate import gate_sql, gate_write_sql


@pytest.fixture(autouse=True)
def _no_source_fingerprints(monkeypatch):
    """These populators use fake clients; the source step (#409) is tested in test_fingerprints."""
    monkeypatch.setattr(DataPopulator, "fingerprint_sources", lambda self, today=None, write_gate=False: [])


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


def test_per_ticker_transforms_read_their_tickers_from_lineage_work():
    # ADR 0127 rule 3: a chunk's tickers come from lineage_work by number, never as a list.
    for spec in _core_specs():
        if transform_grain(spec.config) != "ticker" or spec.config.get("on_hold"):
            continue
        assert "lineage_chunk(" in spec.body, spec.target
        assert spec.param_types.get("work_chunk") == "UInt32", spec.target
        assert "scope_tickers" not in spec.param_types, spec.target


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
    pop._work = None
    pop.scope = None  # the tickers of the running chunk, None for every ticker
    pop.chunk_size_mappings = {"1w": 7, "1m": 30, "3m": 90, "12m": 365}
    pop.calls = []
    pop._latest_target_start = lambda target: latest
    pop._get_freshness_start_date_for_source = lambda *a, **k: None
    pop._stale_in_target = lambda target: {}  # no client: nothing stale (see _target_populator)
    pop.source_tickers = ["AAA", "BBB", "SPY"]  # every SEP/SFP ticker (no client)
    pop._run_work_chunks = _work_chunks(pop)
    pop._screen_store = lambda: None  # stored screens are tested in tests/test_screen_store.py
    pop.unfinished = []  # the unfinished-plan file, in memory (#404)
    pop._read_pending_plans = lambda: [PendingPlan.from_json(e) for e in pop.unfinished]
    pop._write_pending_plans = lambda pending: setattr(pop, "unfinished", [e.to_json() for e in pending])

    def run(spec, start, end, size, merge_table=None):
        pop.calls.append((start, end, None if pop.scope is None else list(pop.scope)))
        return True

    pop._execute_transform_for_chunk_with_recovery = run
    return pop


def _work_chunks(pop):
    """What ``_run_work_chunks`` runs, without lineage_work: each date chunk, then each batch.

    The pieces are planned in SQL against lineage_work; tests/test_lineage_work_planning_clickhouse.py
    and the driver tests run that. Here a piece's tickers are ``pop.scope``.
    """
    def run_work(spec, label, chunks, days, merge_table, *, tickers=None, batch=None, cause="plain"):
        if not pop._ticker_separable(spec) or (tickers is None and batch is None):
            groups = [None]
        else:
            names = sorted(set(pop.source_tickers if tickers is None else tickers))
            per = batch or len(names) or 1
            groups = [names[i:i + per] for i in range(0, len(names), per)]
        for start, end in chunks:
            for group in groups:
                pop.scope = group
                try:
                    ok = pop._execute_transform_for_chunk_with_recovery(spec, start, end, days, merge_table=merge_table)
                finally:
                    pop.scope = None
                if not ok:
                    raise Exception(f"Failed to execute {label} for chunk {start} to {end}")
    return run_work


def _spec(target, grain, **extra):
    config = {"order": 1, "target": target, "sources": ["daily_metrics"], "chunk_size": "1m", **extra}
    if grain:
        config["grain"] = grain
    import json
    ddl = (
        f"CREATE VIEW xform_{target} (ticker, date) COMMENT '{json.dumps(config)}' AS "
        "SELECT ticker, date FROM daily_metrics WHERE date BETWEEN {chunk_start_date:String} "
        "AND {chunk_end_date:String}"
    )
    if grain == "ticker":
        ddl += (" AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, "
                "target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, "
                "parts = {work_parts:UInt32}, part = {work_part:UInt32}))")
    return parse_transform(ddl, name=target)


PLAN = RefreshPlan({
    "AAA": _ticker("AAA", "1998-01-02", "2026-11-20"),
    "SPY": _ticker("SPY", "1999-03-01", "2026-11-24"),
})


def test_per_ticker_transform_refreshes_restated_history_and_other_tickers_from_the_latest_date():
    # #402: the plan's action date (2026-11-20, from SPY's dividend) does not
    # move unrestated tickers of a transform built on each ticker's own prices.
    pop = _populator(latest="2026-11-27")
    pop._date_scoped = set()
    pop._run_planned_transform(_spec("daily_metrics", "ticker"), PLAN, {"daily_metrics"}, "2026-11-30")
    scoped = [c for c in pop.calls if c[2] is not None]
    unscoped = [c for c in pop.calls if c[2] is None]
    assert scoped[0][0] == "1998-01-02" and scoped[-1][1] == "2026-11-30", "restated tickers run to the end date"
    assert all(c[2] == ["AAA", "SPY"] for c in scoped)
    assert unscoped[0][0] == "2026-11-27" and unscoped[-1][1] == "2026-11-30", "the target's latest stored date"


def test_date_transform_refreshes_every_ticker_from_action_date_only():
    pop = _populator()
    pop._run_planned_transform(_spec("relative_strength_ranks", "date"), PLAN, {"relative_strength_ranks"}, "2026-11-30")
    assert all(c[2] is None for c in pop.calls)
    assert pop.calls[0][0] == "2026-11-20"


def test_new_sessions_only_when_nothing_restated():
    pop = _populator(latest="2026-11-27")
    pop._run_planned_transform(_spec("daily_metrics", "ticker"), RefreshPlan(), {"daily_metrics"}, "2026-11-30")
    assert pop.calls == [("2026-11-27", "2026-11-30", None)]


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
    # Every ticker from 1998, in ticker batches over long chunks (#238).
    assert pop.calls[0][0] == "1998-01-02" and pop.calls[-1][1] == "2026-11-30"
    assert {t for c in pop.calls for t in c[2]} == {"AAA", "BBB", "SPY"}


def test_price_derived_transform_without_grain_fails_loudly():
    pop = _populator()
    with pytest.raises(ValueError, match="declares no grain"):
        pop._run_planned_transform(_spec("daily_metrics", None), PLAN, {"daily_metrics"}, "2026-11-30")


def test_plan_only_executes_nothing():
    pop = _populator()
    pop._run_planned_transform(_spec("daily_metrics", "ticker"), PLAN, {"daily_metrics"}, "2026-11-30", plan_only=True)
    assert pop.calls == []


class _Target:
    """A price-derived target over synthetic source keys, answering populate's reads and writes."""

    def __init__(self, source, stored, columns=("ticker", "date", "close"), fail_deletes=0):
        self.source = set(source)  # (ticker, date) SEP/SFP still has
        self.rows = set(stored)  # (ticker, date) the target holds
        self.columns = columns
        self.deletes: List[dict] = []
        self.delete_settings: List[dict] = []
        self.fail_deletes = fail_deletes  # DELETE statements to accept before one fails

    def query(self, sql, parameters=None, settings=None):
        p = parameters or {}
        if "system.columns" in sql:
            rows = [(c,) for c in self.columns]
        elif "system.mutations" in sql:
            rows = []
        elif "SELECT ticker FROM sep" in sql and "SELECT ticker FROM sfp" in sql:
            lo, hi = p["lo"], p["hi"]
            rows = [(t,) for t in sorted({t for t, d in self.source if lo <= d <= hi})]
        elif "SELECT DISTINCT ticker FROM tickers" in sql:
            rows = [(t,) for t in sorted({t for t, _ in self.source | self.rows})]
        elif "AS stale_rows" in sql:
            lo, hi = p["lo"], p["hi"]
            found = {}
            for t, d in sorted(self.rows - self.source):
                if t >= lo and (hi == "" or t < hi):
                    first, n = found.get(t, (d, 0))
                    found[t] = (min(first, d), n + 1)
            rows = [(t, first, n) for t, (first, n) in sorted(found.items())]
        elif "AS stale" in sql:
            rows = [(t, d, (t, d) not in self.source) for t, d in sorted(self.rows) if t in p["tickers"]]
        else:
            raise AssertionError(sql)
        return SimpleNamespace(result_rows=rows)

    def command(self, sql, parameters=None, settings=None):
        assert sql.startswith("DELETE FROM")
        if self.fail_deletes == 0:
            raise RuntimeError("Code: 159. TIMEOUT_EXCEEDED")
        self.fail_deletes -= 1
        p = dict(parameters or {})
        self.deletes.append(p)
        self.delete_settings.append(dict(settings or {}))
        for key, lo in p.items():
            if key.startswith("a"):
                ticker, hi = p["t" + key[1:].split("_")[0]], p["b" + key[1:]]
                self.rows = {(t, d) for t, d in self.rows if not (t == ticker and lo <= d <= hi)}

    def refresh(self, start, end, scope):
        """What a refresh writes: the source's keys in [start, end] for the scope."""
        lo, hi = date.fromisoformat(start), date.fromisoformat(end)
        self.rows |= {(t, d) for t, d in self.source if lo <= d <= hi and (scope is None or t in scope)}


def _days(n, start=date(2026, 11, 2)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = _days(15)  # 2026-11-02 .. 2026-11-20


def _stale_world(**kw):
    # OLD's history moved away (a rename): SEP has none of it. MIX keeps its
    # first ten sessions in SEP; its last five are gone. AAA is untouched.
    source = {("AAA", d) for d in DAYS} | {("MIX", d) for d in DAYS[:10]}
    stored = source | {("OLD", d) for d in DAYS} | {("MIX", d) for d in DAYS[10:]}
    return _Target(source, stored, **kw)


def _target_populator(target, *, fail_chunks=0, latest="2026-11-20"):
    pop = _populator(latest=latest)
    del pop._stale_in_target  # the real per-target check, against the simulated target
    pop.source_tickers = sorted({t for t, _ in target.source})
    pop.client = target
    pop._populate_query_settings = lambda *a, **k: {}
    failures = {"left": fail_chunks}

    def run(spec, start, end, size, merge_table=None):
        if failures["left"]:
            failures["left"] -= 1
            return False
        scope = None if pop.scope is None else list(pop.scope)
        pop.calls.append((start, end, scope))
        target.refresh(start, end, scope)
        return True

    pop._execute_transform_for_chunk_with_recovery = run
    pop._execute_transform_without_params = lambda spec: target.refresh("1990-01-01", "2100-01-01", None) or True
    return pop


@pytest.fixture
def fast_deletes(monkeypatch):
    import sigmarail.ch_deletes as ch
    monkeypatch.setattr(ch, "DELETE_POLL_SECONDS", 0)


def test_a_targets_stale_keys_are_removed_after_its_refresh_and_reported(fast_deletes, capsys):
    target = _stale_world(fail_deletes=10)
    pop = _target_populator(target)
    pop._run_planned_transform(_spec("daily_prices", "ticker"), RefreshPlan(), {"daily_prices"}, "2026-11-20")
    assert target.rows == target.source, "exactly the keys SEP/SFP no longer has are gone"
    # The stale tickers were rewritten from source over the stale window first.
    scoped = [c for c in pop.calls if c[2] is not None]
    assert scoped and scoped[0][0] == "2026-11-02" and set(scoped[0][2]) == {"MIX", "OLD"}
    assert target.delete_settings == [{"lightweight_deletes_sync": 0}], "submitted, then polled"
    # MIX's deleted range stops before its dates SEP still has.
    assert {(v) for k, v in target.deletes[0].items() if k.startswith("a")} == {DAYS[0], DAYS[10]}
    out = capsys.readouterr().out
    assert "STALE ROWS REMOVED from daily_prices: 20 row(s) of 2 ticker(s)" in out
    assert "MIX 5 from 2026-11-16, OLD 15 from 2026-11-02" in out


def test_a_refresh_that_stops_leaves_the_stale_keys_and_the_rerun_removes_them(fast_deletes):
    target = _stale_world(fail_deletes=10)
    with pytest.raises(Exception, match="Failed to execute"):
        _target_populator(target, fail_chunks=1)._run_planned_transform(
            _spec("screener_price_tech_daily", "ticker"), RefreshPlan(), {"screener_price_tech_daily"}, "2026-11-20")
    assert ("OLD", DAYS[0]) in target.rows and target.deletes == [], "nothing deleted before the refresh"
    # The next night's plan no longer lists them (daily_metrics was fixed);
    # the target finds its own stale keys again.
    _target_populator(target)._run_planned_transform(
        _spec("screener_price_tech_daily", "ticker"), RefreshPlan(), {"screener_price_tech_daily"}, "2026-11-20")
    assert target.rows == target.source


def test_a_delete_that_stops_part_way_is_finished_by_the_rerun(fast_deletes, monkeypatch):
    # One DELETE per ticker (batch of one): the first succeeds, the second fails.
    monkeypatch.setattr(DataPopulator, "STALE_DELETE_BATCH", 1)
    target = _stale_world(fail_deletes=1)
    with pytest.raises(RuntimeError, match="TIMEOUT_EXCEEDED"):
        _target_populator(target)._run_planned_transform(
            _spec("daily_prices", "ticker"), RefreshPlan(), {"daily_prices"}, "2026-11-20")
    assert target.rows != target.source, "MIX was removed, OLD is still there"
    target.fail_deletes = 10
    _target_populator(target)._run_planned_transform(
        _spec("daily_prices", "ticker"), RefreshPlan(), {"daily_prices"}, "2026-11-20")
    assert target.rows == target.source, "no hole: rows SEP still has were never deleted"


@pytest.fixture
def declared(monkeypatch):
    """Declare extra targets session-dated for one test."""
    import sigmarail.refresh_scope as rs

    def declare(*targets):
        monkeypatch.setattr(rs, "SESSION_DATED_TARGETS", rs.SESSION_DATED_TARGETS | set(targets))
    return declare


def test_date_scoped_targets_refresh_every_ticker_from_the_first_stale_date(fast_deletes, declared):
    declared("relative_strength_ranks")
    target = _stale_world(fail_deletes=10)
    pop = _target_populator(target)
    pop._run_planned_transform(_spec("relative_strength_ranks", "date"), RefreshPlan(), {"relative_strength_ranks"}, "2026-11-20")
    assert pop.calls[0][0] == "2026-11-02" and all(c[2] is None for c in pop.calls)
    assert target.rows == target.source


def test_unchunked_targets_remove_stale_keys_after_their_full_rewrite(fast_deletes):
    target = _stale_world(fail_deletes=10)
    spec = _spec("broad_market_constituents", "date")
    spec.config.pop("chunk_size")
    _target_populator(target)._run_planned_transform(spec, RefreshPlan(), {"broad_market_constituents"}, "2026-11-20")
    assert target.rows == target.source


def test_a_calendar_dated_target_is_never_checked(fast_deletes):
    # weekly_metrics dates each week by its Monday. A Monday holiday, or a
    # Monday the ticker did not trade, has no SEP row; the row is not stale.
    monday_holiday = date(2026, 1, 19)  # Martin Luther King Jr. Day
    source = {("AAA", d) for d in _days(5, start=date(2026, 1, 20))}
    target = _Target(source, source | {("AAA", monday_holiday)}, fail_deletes=10)
    target.query = (lambda original: lambda sql, parameters=None, settings=None: (
        pytest.fail("a calendar-dated target is never checked") if "stale" in sql else original(sql, parameters, settings)
    ))(target.query)
    _target_populator(target, latest="2026-01-23")._run_planned_transform(
        _spec("weekly_metrics", "ticker"), RefreshPlan(), {"weekly_metrics"}, "2026-01-23")
    assert ("AAA", monday_holiday) in target.rows and target.deletes == []


def test_only_session_dated_targets_are_declared():
    from sigmarail.refresh_scope import SESSION_DATED_TARGETS, is_session_dated
    targets = {spec.target for spec in discover_transform_specs()}
    assert SESSION_DATED_TARGETS <= targets, "every declared target exists"
    for calendar_dated in ("weekly_metrics", "weekly_metrics_derived", "daily_fundamentals", "daily_price_sequence"):
        assert not is_session_dated(calendar_dated)
    assert not is_session_dated(None) and not is_session_dated("")


def test_tables_without_ticker_and_date_are_not_checked_or_deleted(fast_deletes, declared):
    declared("market_breadth_daily")
    target = _stale_world(columns=("date", "breadth"))
    _target_populator(target)._run_planned_transform(_spec("market_breadth_daily", "date"), RefreshPlan(), {"market_breadth_daily"}, "2026-11-20")
    assert target.deletes == [] and ("OLD", DAYS[0]) in target.rows


def test_plan_only_neither_checks_nor_deletes():
    target = _stale_world()
    target.query = lambda *a, **k: pytest.fail("plan-only reads nothing")
    _target_populator(target)._run_planned_transform(
        _spec("daily_prices", "ticker"), RefreshPlan(), {"daily_prices"}, "2026-11-20", plan_only=True)


def test_chunk_params_name_the_chunks_lineage_work_rows():
    from sigmarail.lineage import Work
    pop = _populator()
    spec = _spec("daily_metrics", "ticker")
    with pytest.raises(ValueError, match="lineage_work"):
        pop._chunk_sql_params(spec, "2026-01-01", "2026-01-31")
    pop._work = Work("7", "daily_metrics", 2, 3).params()
    params = pop._chunk_sql_params(spec, "2026-01-01", "2026-01-31")
    assert {k: params[k] for k in ("work_build", "work_target", "work_round", "work_chunk")} == {
        "work_build": "7", "work_target": "daily_metrics", "work_round": 2, "work_chunk": 3}
    assert not any(isinstance(v, (list, tuple)) for v in params.values()), "no ticker list is sent"


# --- the restatement query on synthetic rows ---------------------------------

_SYNTHETIC = """
CREATE TABLE tickers (ticker String, `table` String, lastupdated DateTime, category String DEFAULT '',
  siccode String DEFAULT '') ENGINE=ReplacingMergeTree(lastupdated) ORDER BY ticker;
""" + gate_sql(admit_all=True) + """
CREATE TABLE sep (ticker String, date Date, open Nullable(Float64), high Nullable(Float64), low Nullable(Float64),
  close Nullable(Float64), volume Nullable(Float64), closeadj Nullable(Float64), lastupdated DateTime)
  ENGINE=ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE sfp AS sep;
CREATE TABLE daily_metrics AS sep;
INSERT INTO tickers (ticker, `table`, lastupdated) VALUES ('AAA','SEP',now()),('BBB','SEP',now()),('CCC','SEP',now()),('DDD','SEP',now()),('EEE','SEP',now()),('FFF','SFP',now());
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
INSERT INTO tickers (ticker, `table`, lastupdated) VALUES ('GGG','SEP',now());
INSERT INTO sep SELECT 'GGG', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB';
INSERT INTO daily_metrics SELECT 'GGG', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB' AND i >= 200;
-- BBB: a new session after daily_metrics' latest date is not a restatement.
INSERT INTO sep SELECT 'BBB', d + 7, p, p*1.01, p*0.99, p, 1000, round(p, 3), now() FROM base WHERE t = 'BBB' AND i = 299;
""" + gate_write_sql()  # the stored gate, written as a run writes it (ADR 0135 rule 12)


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
-- row; the spine keeps every SEP/SFP row (ADR 0024 rule 2), so it expects them.
INSERT INTO daily_prices SELECT t, d, now() FROM base
WHERE t IN ('AAA', 'BBB', 'FFF') OR (t = 'CCC' AND NOT (i BETWEEN 10 AND 19)) OR (t = 'DDD' AND i < 299);
INSERT INTO sep SELECT 'ZZZ', d, p, p, p, p, 1000, p, now() FROM base WHERE t = 'BBB';
"""


def _check_coverage(rows: dict) -> None:
    assert set(rows) == {"CCC", "DDD", "EEE", "GGG", "ZZZ"}
    # ZZZ has no TICKERS row, and its SEP rows still belong in the spine.
    assert rows["ZZZ"] == ["2024-01-01", "2025-02-21"]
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


def _check_target_stale(rows: dict) -> None:
    # daily_prices holds OLD's 50 moved-away sessions and MIX's 10 gone ones.
    assert rows == {"OLD": ["2024-01-01", "50"], "MIX": ["2024-01-15", "10"]}


def _run_local_dates(script: str, query: str) -> list:
    out = subprocess.run(
        ["clickhouse", "local", "--param_tickers=['MIX']", "--multiquery", "--query", script + query + " FORMAT TSV;"],
        capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, check=True,
    ).stdout
    return [r.split("\t") for r in out.strip().splitlines()]


@_needs_local
def test_target_stale_queries_on_synthetic_prices():
    from sigmarail.refresh_scope import target_stale_dates_query, target_stale_query
    script = _SYNTHETIC + _SYNTHETIC_SPINE + _SYNTHETIC_STALE
    _check_target_stale(_run_local(script, target_stale_query("daily_prices")))
    rows = _run_local_dates(script, target_stale_dates_query("daily_prices"))
    assert len(rows) == 20 and {r[0] for r in rows} == {"MIX"}
    assert [r[2] for r in rows] == ["0"] * 10 + ["1"] * 10, "SEP keeps sessions 0-9; 10-19 are stale"


@pytest.mark.integration
def test_target_stale_query_on_the_test_clickhouse(global_client):
    from sigmarail.refresh_scope import target_stale_query
    _check_target_stale(_run_server(_SYNTHETIC + _SYNTHETIC_SPINE + _SYNTHETIC_STALE, target_stale_query("daily_prices")))


# --- #238: a manual run (--force-refresh / --start-date) replaces stale keys too ---


def test_a_forced_full_refresh_removes_stale_keys_from_session_dated_targets(fast_deletes, capsys):
    # The 2026-12-02 refresh ran `populate --force-refresh --start-date 1997-01-01`,
    # which takes the manual path (no refresh plan): MAIR's and HYB's moved
    # history stayed in daily_prices and daily_metrics under the old symbol.
    target = _stale_world(fail_deletes=10)
    pop = _target_populator(target)
    pop._run_freshness_transform(_spec("daily_prices", "ticker"), "1997-01-01", True, "2026-11-20")
    assert target.rows == target.source, "the old symbol's keys are gone; SEP/SFP keys stay"
    # Every SEP/SFP ticker, in batches over long chunks (#238); the stale keys go after.
    assert pop.calls and pop.calls[0][0] == "1997-01-01"
    assert {t for c in pop.calls for t in c[2]} == {"AAA", "MIX"}
    assert "STALE ROWS REMOVED from daily_prices: 20 row(s) of 2 ticker(s)" in capsys.readouterr().out


def test_a_forced_refresh_of_an_unchunked_session_dated_target_removes_stale_keys(fast_deletes):
    target = _stale_world(fail_deletes=10)
    spec = _spec("broad_market_constituents", "date")
    spec.config.pop("chunk_size")
    _target_populator(target)._run_freshness_transform(spec, None, True, "2026-11-20")
    assert target.rows == target.source


def test_a_forced_refresh_never_checks_an_undeclared_target(fast_deletes):
    monday_holiday = date(2026, 1, 19)
    source = {("AAA", d) for d in _days(5, start=date(2026, 1, 20))}
    target = _Target(source, source | {("AAA", monday_holiday)}, fail_deletes=10)
    target.query = (lambda original: lambda sql, parameters=None, settings=None: (
        pytest.fail("an undeclared target is never checked") if "stale" in sql else original(sql, parameters, settings)
    ))(target.query)
    _target_populator(target)._run_freshness_transform(_spec("weekly_metrics", "ticker"), "2026-01-01", True, "2026-01-23")
    assert ("AAA", monday_holiday) in target.rows and target.deletes == []


def test_a_forced_refresh_that_fails_leaves_stale_keys_for_the_rerun(fast_deletes):
    target = _stale_world(fail_deletes=10)
    with pytest.raises(Exception, match="Failed to execute"):
        _target_populator(target, fail_chunks=1)._run_freshness_transform(
            _spec("daily_metrics", "ticker"), "1997-01-01", True, "2026-11-20")
    assert target.deletes == [], "nothing removed before the transform finished"
    _target_populator(target)._run_freshness_transform(_spec("daily_metrics", "ticker"), "1997-01-01", True, "2026-11-20")
    assert target.rows == target.source


# --- #238: a ticker-scoped manual repair ---


def _scoped_populator(target, tickers):
    pop = _target_populator(target)
    pop._get_transform_specs = lambda metrics: [_spec(m, "ticker") for m in metrics]
    pop._warn_on_empty_targets = lambda specs: None
    pop.coverage_checks = []
    pop._verify_screener_price_tech_coverage = lambda end, tickers=None: pop.coverage_checks.append((end, tickers))
    pop._refresh_screens = lambda: None  # stored screens are tested in tests/test_screen_store.py
    pop._check_ticker_gate = lambda limited_from: None  # the gate check is tested in tests/test_ticker_gate.py
    return pop


def test_a_scoped_forced_run_writes_only_the_named_tickers_and_removes_stale_keys(fast_deletes, capsys):
    # Short ticker NEW lacks rows in the target; OLD and MIX have stale keys.
    target = _stale_world(fail_deletes=10)
    target.source |= {("NEW", d) for d in DAYS}
    pop = _scoped_populator(target, ["NEW", "OLD", "MIX"])
    assert pop.populate_metrics(start_date="1997-01-01", end_date="2026-11-20", metrics_to_process=["daily_prices"],
                                force_refresh=True, tickers=["NEW", "OLD", "MIX"])
    assert all(c[2] == ["MIX", "NEW", "OLD"] for c in pop.calls), "every chunk is scoped to the named tickers"
    assert target.rows == target.source, "NEW's rows filled, the stale keys removed"
    assert "Tickers: 3 (scoped manual run)" in capsys.readouterr().out


def test_a_scoped_screener_run_checks_coverage_for_its_tickers(fast_deletes):
    """#382: a --tickers run of screener_price_tech_daily answers for its own tickers."""
    target = _stale_world(fail_deletes=10**6)  # every delete succeeds
    pop = _scoped_populator(target, ["NEW", "OLD"])
    assert pop.populate_metrics(start_date="1997-01-01", end_date="2026-11-20",
                                metrics_to_process=["screener_price_tech_daily"],
                                force_refresh=True, tickers=["OLD", "NEW"])
    assert pop.coverage_checks == [("2026-11-20", ["NEW", "OLD"])]


def test_tickers_needs_a_manual_run_and_per_ticker_transforms():
    pop = _scoped_populator(_stale_world(), ["AAA"])
    with pytest.raises(ValueError, match="needs --force-refresh or --start-date"):
        pop.populate_metrics(end_date="2026-11-20", metrics_to_process=["daily_prices"], tickers=["AAA"])
    pop._get_transform_specs = lambda metrics: [_spec("relative_strength_ranks", "date")]
    with pytest.raises(ValueError, match="not: xform_relative_strength_ranks"):
        pop.populate_metrics(start_date="1997-01-01", end_date="2026-11-20",
                             metrics_to_process=["relative_strength_ranks"], force_refresh=True, tickers=["AAA"])


def test_tickers_are_read_from_arguments_or_a_file(tmp_path):
    from sigmarail.populate import _read_tickers
    listing = tmp_path / "repair.txt"
    listing.write_text("mair\nHYB, BKH\n\n")
    assert _read_tickers(["DHCC,alts", f"@{listing}"]) == ["ALTS", "BKH", "DHCC", "HYB", "MAIR"]
    assert _read_tickers(None) is None


def test_a_scoped_run_removes_only_the_named_tickers_stale_keys(fast_deletes, capsys):
    # OLD and MIX are both stale; only MIX is named. OLD's rows must survive.
    target = _stale_world(fail_deletes=10)
    pop = _scoped_populator(target, ["MIX"])
    assert pop.populate_metrics(start_date="1997-01-01", end_date="2026-11-20", metrics_to_process=["daily_prices"],
                                force_refresh=True, tickers=["MIX"])
    assert {("OLD", d) for d in DAYS} <= target.rows, "a stale ticker outside --tickers keeps its rows"
    assert not {("MIX", d) for d in DAYS[10:]} & target.rows, "the named ticker's stale keys are removed"
    out = capsys.readouterr().out
    assert "STALE ROWS KEPT in daily_prices: 1 ticker(s) outside --tickers, 15 row(s): OLD" in out
    assert "STALE ROWS REMOVED from daily_prices: 5 row(s) of 1 ticker(s)" in out


def test_a_scope_over_one_batch_runs_in_batches_and_a_failed_chunk_removes_nothing(fast_deletes):
    from sigmarail.populate import DataPopulator as DP
    names = [f"T{i:03d}" for i in range(DP.SCOPED_TICKER_BATCH + 50)] + ["MIX", "OLD"]
    target = _stale_world(fail_deletes=10)
    pop = _scoped_populator(target, names)
    assert pop.populate_metrics(start_date="1997-01-01", end_date="2026-11-20", metrics_to_process=["daily_prices"],
                                force_refresh=True, tickers=names)
    batches = {tuple(c[2]) for c in pop.calls}
    assert sorted(len(b) for b in batches) == [52, DP.SCOPED_TICKER_BATCH]
    target = _stale_world(fail_deletes=10)
    failing = _target_populator(target, fail_chunks=1)
    failing._get_transform_specs = lambda metrics: [_spec(m, "ticker") for m in metrics]
    with pytest.raises(Exception, match="Failed to execute"):
        failing.populate_metrics(start_date="1997-01-01", end_date="2026-11-20", metrics_to_process=["daily_prices"],
                                 force_refresh=True, tickers=["MIX", "OLD"])
    assert target.deletes == [], "nothing deleted when a chunk fails"


def test_main_rejects_tickers_with_rebuild_and_a_bad_file_before_dropping_anything(monkeypatch, tmp_path, capsys):
    import sys
    import sigmarail.populate as populate
    created = []

    class _Stub:
        def __init__(self, *a, **k):
            created.append(self)

        def __getattr__(self, name):
            raise AssertionError(f"nothing may run: {name}")

    monkeypatch.setattr(populate, "DataPopulator", _Stub)
    monkeypatch.setattr(populate, "process_shared_args", lambda args: None)
    monkeypatch.setattr(sys, "argv", ["sigmarail-populate", "--rebuild", "--metrics", "daily_prices", "--tickers", "AAA"])
    assert populate.main() == 2
    assert "cannot be combined with --rebuild" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["sigmarail-populate", "--force-refresh", "--metrics", "daily_prices",
                                      "--tickers", f"@{tmp_path / 'missing.txt'}"])
    assert populate.main() == 2
    assert "--tickers:" in capsys.readouterr().out


# --- #238: long all-ticker ranges and memory errors split tickers, not dates ---


def test_a_long_all_ticker_range_runs_in_ticker_batches_over_long_chunks(monkeypatch):
    pop = _populator()
    tickers = [f"T{i:04d}" for i in range(600)]
    pop.source_tickers = tickers
    pop._run_planned_transform(_spec("daily_metrics_derived", "ticker"), _plan_from("1998-05-01"),
                               {"daily_metrics_derived"}, "2026-12-02")
    batches = [c[2] for c in pop.calls if c[0] == "1998-05-01"]
    assert [len(b) for b in batches] == [250, 250, 100], "batches of SCOPED_TICKER_BATCH"
    assert sorted(t for b in batches for t in b) == tickers, "every ticker exactly once per chunk"
    spans = sorted({(c[0], c[1]) for c in pop.calls})
    assert spans[0] == ("1998-05-01", "2006-04-28") and spans[-1][1] == "2026-12-02", "2920-day chunks"
    assert len(pop.calls) == 3 * len(spans)


def test_a_scoped_chunk_stays_under_the_default_partitions_per_insert_block():
    """Monthly-partitioned targets get one partition per calendar month a chunk touches;
    ClickHouse refuses more than 100 in one INSERT block by default (#363)."""
    days = DataPopulator.SCOPED_CHUNK_DAYS
    for offset in range(4 * 366):
        start = date(1996, 1, 1) + timedelta(days=offset)
        end = start + timedelta(days=days - 1)
        assert (end.year - start.year) * 12 + end.month - start.month + 1 < 100, start


def test_a_transform_can_set_a_shorter_scoped_chunk(monkeypatch):
    """A transform whose memory grows with the months in a chunk sets its own (#375)."""
    monkeypatch.delenv("SIGMARAIL_POPULATE_CHUNK_SIZE", raising=False)  # CI's integration job sets 12m
    pop = _populator()
    pop.chunk_size_mappings = dict(pop.chunk_size_mappings, **{"6m": 180})
    tickers = [f"T{i:04d}" for i in range(300)]
    pop.source_tickers = tickers
    pop._run_planned_transform(_spec("daily_metrics_derived", "ticker", scoped_chunk_size="6m"),
                               _plan_from("1998-05-01"), {"daily_metrics_derived"}, "2026-12-02")
    spans = sorted({(c[0], c[1]) for c in pop.calls})
    assert spans[0] == ("1998-05-01", "1998-10-27"), "180-day chunks"
    assert spans[-1][1] == "2026-12-02"
    assert {len(c[2]) for c in pop.calls} == {250, 50}, "ticker batches are unchanged"


def test_a_scoped_chunk_size_must_be_a_chunk_size():
    pop = _populator()
    with pytest.raises(ValueError, match="scoped_chunk_size"):
        pop._scoped_chunk_days(_spec("daily_metrics_derived", "ticker", scoped_chunk_size="5y"), 30)


def test_a_scoped_chunk_is_never_shorter_than_the_transform_chunk():
    pop = _populator()
    assert pop._scoped_chunk_days(_spec("t", "ticker", scoped_chunk_size="1w"), 30) == 30
    assert pop._scoped_chunk_days(_spec("t", "ticker"), 30) == DataPopulator.SCOPED_CHUNK_DAYS


def test_the_measured_transforms_set_their_scoped_chunk():
    """Sizes measured on production for 250 tickers, under 1.5 GiB a chunk (#375)."""
    specs = {s.target: s for s in discover_transform_specs() if s.target}
    expected = {
        "daily_metrics_derived": "6m",
        "stage_analysis": "12m",
        "symbol_technical_features_daily": "12m",
        "screener_price_tech_daily": "12m",
    }
    for target, size in expected.items():
        assert specs[target].config.get("scoped_chunk_size") == size, target
    assert "scoped_chunk_size" not in specs["relative_strength_base"].config, "420 MiB at 2920 days"


def test_a_date_grain_transform_keeps_its_date_chunks_over_a_long_range(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_POPULATE_CHUNK_SIZE", raising=False)  # CI's integration job sets 12m
    pop = _populator()
    pop._run_planned_transform(_spec("relative_strength_ranks", "date"), _plan_from("1998-05-01"),
                               {"relative_strength_ranks"}, "2026-12-02")
    assert all(c[2] is None for c in pop.calls) and pop.calls[0][:2] == ("1998-05-01", "1998-05-30")


def _plan_from(day):
    """A plan whose action date is ``day`` for an unrelated ticker (every ticker refreshes from it)."""
    return RefreshPlan({"ZZZ": _ticker("ZZZ", day, day)})


OOM = ("Code: 241. DB::Exception: (total) memory limit exceeded: would use 8.80 GiB, current RSS: 8.80 GiB, "
       "maximum: 8.80 GiB. (MEMORY_LIMIT_EXCEEDED)")


class _MemoryClient:
    """Fails any chunk whose ticker scope holds more than ``fits`` tickers with a memory error."""

    def __init__(self, fits, all_tickers):
        self.fits = fits
        self.all_tickers = all_tickers
        self.done: List[tuple] = []

    def part(self, work):
        """The chunk's tickers in hash part ``work_part`` of ``work_parts`` (position stands in for the hash)."""
        return [t for i, t in enumerate(self.all_tickers) if i % work["work_parts"] == work["work_part"]]

    def command(self, params, parameters=None, settings=None):
        scope = self.part(params)
        if len(scope) > self.fits:
            raise RuntimeError(OOM)
        self.done.append((params["chunk_start_date"], params["chunk_end_date"], tuple(scope)))


def _recovering_populator(client):
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = client
    pop._work = None
    pop._transform_run_sql = lambda spec, params: params
    pop._populate_query_settings = lambda *a, **k: {}
    pop._pause_between_chunks = lambda merge_table=None: None
    pop._release_memory = lambda: None
    pop._server_is_darwin = lambda: False
    pop._work_part_tickers = lambda: len(client.part(pop._work))
    return pop


def test_a_memory_error_halves_the_tickers_and_keeps_the_dates(monkeypatch):
    monkeypatch.setattr("sigmarail.populate.time.sleep", lambda s: None)
    tickers = [f"T{i}" for i in range(8)]
    client = _MemoryClient(fits=3, all_tickers=tickers)
    pop = _recovering_populator(client)
    from sigmarail.lineage import Work
    outer = pop._work = Work("7", "daily_metrics_derived", 1, 1).params()
    assert pop._execute_transform_for_chunk_with_recovery(_spec("daily_metrics_derived", "ticker"), "2023-12-15", "2024-01-13", 30)
    assert {(lo, hi) for lo, hi, _ in client.done} == {("2023-12-15", "2024-01-13")}, "the dates never split"
    assert sorted(t for _, _, scope in client.done for t in scope) == tickers, "each ticker written once"
    assert [len(scope) for _, _, scope in client.done] == [2, 2, 2, 2]
    assert pop._work == outer, "the outer chunk is restored"


def test_a_single_ticker_that_still_fails_falls_back_to_date_halving(monkeypatch):
    monkeypatch.setattr("sigmarail.populate.time.sleep", lambda s: None)

    class _OneDay(_MemoryClient):
        def command(self, params, parameters=None, settings=None):
            if params["chunk_start_date"] != params["chunk_end_date"]:
                raise RuntimeError(OOM)
            super().command(params, parameters, settings)

    client = _OneDay(fits=1, all_tickers=["AAA"])
    pop = _recovering_populator(client)
    from sigmarail.lineage import Work
    pop._work = Work("7", "daily_metrics_derived", 1, 1).params()
    assert pop._execute_transform_for_chunk_with_recovery(_spec("daily_metrics_derived", "ticker"), "2024-01-01", "2024-01-03", 3)
    assert [c[0] for c in client.done] == ["2024-01-01", "2024-01-02", "2024-01-03"]


def test_a_date_grain_memory_error_still_halves_the_dates(monkeypatch):
    monkeypatch.setattr("sigmarail.populate.time.sleep", lambda s: None)

    class _Week(_MemoryClient):
        def command(self, params, parameters=None, settings=None):
            if params["chunk_start_date"] < "2024-01-03" < params["chunk_end_date"]:
                raise RuntimeError(OOM)
            self.done.append((params["chunk_start_date"], params["chunk_end_date"]))

    client = _Week(fits=0, all_tickers=[])
    pop = _recovering_populator(client)
    pop._work_part_tickers = lambda: pytest.fail("a date-grain transform is never split by ticker")
    assert pop._execute_transform_for_chunk_with_recovery(_spec("relative_strength_ranks", "date"), "2024-01-01", "2024-01-07", 7)
    assert client.done[0][0] == "2024-01-01" and client.done[-1][1] == "2024-01-07"


# --- #402: per-ticker transforms fed only by their own prices -----------------


def _lineage_specs():
    """A synthetic schedule: the session spine, two per-ticker price tables, a rank and a screener."""
    return [
        _spec("daily_price_sequence", "date", sources=["sep", "sfp"]),
        _spec("daily_metrics", "ticker", sources=["sep", "sfp", "daily_price_sequence"]),
        _spec("daily_metrics_derived", "ticker", sources=["daily_metrics"]),
        _spec("relative_strength", "date", sources=["daily_metrics_derived"]),
        _spec("screener_price_tech_daily", "ticker", sources=["daily_metrics", "relative_strength"]),
        _spec("screener_vcp_pivot_daily", "ticker", sources=["screener_price_tech_daily"]),
        _spec("daily_fundamentals_raw", "date", sources=["sf1"]),
    ]


def test_date_scoped_targets_are_date_grain_targets_and_their_readers():
    configs = {s.target: s.config for s in _lineage_specs()}
    assert date_scoped_targets(configs) == {
        "relative_strength", "screener_price_tech_daily", "screener_vcp_pivot_daily",
    }, "the spine holds no prices; sf1-only targets are not price-derived"


def test_the_session_spine_holds_dates_only():
    spine = {s.target: s for s in discover_transform_specs() if s.target in SESSION_SPINE_TARGETS}
    assert set(spine) == set(SESSION_SPINE_TARGETS)
    for spec in spine.values():
        assert transform_grain(spec.config) == "date"
        assert spec.columns and "ticker" not in spec.columns, "a spine has no ticker column"
        assert not set(spec.columns) & {"open", "high", "low", "close", "closeadj", "volume"}


def test_the_nightly_schedule_refreshes_own_price_tables_by_ticker():
    specs = [s for s in discover_transform_specs() if s.target]
    scoped = date_scoped_targets({s.target: s.config for s in specs})
    # Per-ticker tables built from each ticker's own prices (and the spine).
    for target in ("daily_prices", "daily_metrics", "daily_metrics_derived", "weekly_metrics",
                   "relative_strength_base"):
        assert target not in scoped, target
    # Per-ticker tables that read ranks or regimes move every ticker from the action date.
    for target in ("stage_analysis", "screener_price_tech_daily", "screener_forward_returns_daily"):
        assert target in scoped, target


def _own_prices_populator(latest="2026-11-27"):
    pop = _populator(latest=latest)
    pop._date_scoped = {"relative_strength", "screener_price_tech_daily"}
    return pop


OLD_RESTATEMENT = RefreshPlan({"AAA": _ticker("AAA", "1998-06-01", "2026-11-20", ratio_break="1998-06-01")})


def test_a_per_ticker_transform_on_its_own_prices_refreshes_restated_history_then_new_sessions(capsys):
    pop = _own_prices_populator()
    pop._run_planned_transform(
        _spec("daily_metrics_derived", "ticker"), OLD_RESTATEMENT, {"daily_metrics_derived"}, "2026-11-30"
    )
    scoped = [c for c in pop.calls if c[2] is not None]
    unscoped = [c for c in pop.calls if c[2] is None]
    assert scoped and all(c[2] == ["AAA"] for c in scoped)
    assert scoped[0][0] == "1998-06-01" and scoped[-1][1] == "2026-11-30"
    assert unscoped[0][0] == "2026-11-27" and unscoped[-1][1] == "2026-11-30", "others: latest stored date only"
    assert "1 restated ticker(s) 1998-06-01 → 2026-11-30; all tickers 2026-11-27 → 2026-11-30" in capsys.readouterr().out


def test_a_per_ticker_transform_that_reads_a_date_scoped_output_keeps_the_action_date():
    pop = _own_prices_populator()
    pop._run_planned_transform(
        _spec("screener_price_tech_daily", "ticker"), OLD_RESTATEMENT, {"screener_price_tech_daily"}, "2026-11-30"
    )
    unscoped = [c for c in pop.calls if c[2] is None or len(c[2]) > 1]
    assert min(c[0] for c in unscoped) == "1998-06-01", "every ticker from the action date (ADR 0032 rule 5)"


def test_a_date_transform_still_refreshes_every_ticker_from_the_action_date():
    pop = _own_prices_populator()
    pop._run_planned_transform(_spec("relative_strength", "date"), PLAN, {"relative_strength"}, "2026-11-30")
    assert all(c[2] is None for c in pop.calls)
    assert pop.calls[0][0] == "2026-11-20"


def test_a_restated_benchmark_still_refreshes_every_ticker_of_a_per_ticker_transform():
    plan = RefreshPlan({
        "AAA": _ticker("AAA", "1998-01-02", "2026-11-20"),
        "SPY": _ticker("SPY", "1999-03-01", "2026-11-24", split=True),
    })
    pop = _own_prices_populator()
    pop._run_planned_transform(
        _spec("relative_strength_base", "ticker", benchmarks=["SPY"]), plan, {"relative_strength_base"}, "2026-11-30"
    )
    assert pop.calls[0][0] == "1998-01-02" and pop.calls[-1][1] == "2026-11-30"
    assert {t for c in pop.calls for t in c[2]} == {"AAA", "BBB", "SPY"}


def test_unknown_lineage_keeps_the_action_date_for_every_transform():
    pop = _populator()  # _date_scoped unset: the schedule could not be read
    assert pop._planned_date_start(_spec("daily_metrics", "ticker"), OLD_RESTATEMENT, {"daily_metrics"}) == "1998-06-01"
    pop._date_scoped = set()
    assert pop._planned_date_start(_spec("daily_metrics", "ticker"), OLD_RESTATEMENT, {"daily_metrics"}) == "2026-11-27"


def test_one_ticker_restated_to_1998_among_1000_that_only_gain_a_session():
    # 2026-12-07: 3,653 restated tickers, action date 1998-06-01, and
    # daily_metrics_derived rewrote all 33,015 tickers over 28 years (#402).
    pop = _own_prices_populator(latest="2026-12-04")
    others = [f"T{i:04d}" for i in range(1000)]
    pop.source_tickers = ["OLD"] + others
    plan = RefreshPlan({"OLD": _ticker("OLD", "1998-06-01", "2026-12-01", ratio_break="1998-06-01")})
    for target in ("daily_metrics", "daily_metrics_derived"):
        pop.calls = []
        pop._run_planned_transform(_spec(target, "ticker"), plan, {target}, "2026-12-07")
        early = [c for c in pop.calls if c[0] < "2026-12-04"]
        assert early and all(c[2] == ["OLD"] for c in early), "only OLD's chunks start before the latest session"
        scoped = [c for c in pop.calls if c[2] is not None]
        assert all(c[2] == ["OLD"] for c in scoped)
        assert scoped[0][0] == "1998-06-01" and max(c[1] for c in scoped) == "2026-12-07"
        late = [c for c in pop.calls if c[2] is None]
        assert late and min(c[0] for c in late) == "2026-12-04" and max(c[1] for c in late) == "2026-12-07"
        assert all(c[0] >= "2026-12-04" for c in late), "every ticker, the 1,000 included, from the latest session"
        assert [c for c in pop.calls if c[2] is None] == late, "no unscoped chunk starts before the latest date"
        assert not any(t in others for c in early for t in c[2]), "no other ticker in an early chunk"


def test_the_plan_reports_its_size_by_cause():
    client = _FakeClient(
        ["AAA", "BBB", "CCC", "DDD"],
        {"": [
            ("AAA", date(2026, 11, 2), date(2026, 11, 20), date(1970, 1, 1), 0),  # a dividend
            ("BBB", date(1998, 1, 2), date(2026, 11, 20), date(1999, 3, 1), 0),  # an old unapplied restatement
        ]},
        {"": [("CCC", date(2003, 5, 1), date(2003, 5, 30))]},
        {"": [("DDD", date(1997, 12, 31), date(2026, 11, 20))]},
    )
    plan = detect_restatements(client, buckets=1)
    assert plan.causes == {"price_diff": {"AAA", "BBB"}, "ratio_break": {"BBB"},
                           "first_missing": {"CCC"}, "stale": {"DDD"}}
    assert plan.summary().startswith(
        "4 restated ticker(s) (price diff 2, ratio break 1, first_missing 1, stale 1, unfinished 0); "
        "history from 1997-12-31"
    )
    assert RefreshPlan().by_cause() == "price diff 0, ratio break 0, first_missing 0, stale 0, unfinished 0"


def test_plan_logs_restated_tickers_then_all_tickers_from_the_latest_date(monkeypatch, capsys):
    import sigmarail.populate as populate_module

    pop = _populator(latest="2026-12-04")
    specs = _lineage_specs()[:3]
    pop._get_transform_specs = lambda metrics: specs
    pop._populate_query_settings = lambda *a, **k: {}
    monkeypatch.setattr(populate_module, "detect_restatements", lambda client, settings=None: OLD_RESTATEMENT)
    assert pop.populate_metrics(end_date="2026-12-07", metrics_to_process=["all"], plan_only=True)
    out = capsys.readouterr().out
    assert "xform_daily_metrics_derived: 1 restated ticker(s) 1998-06-01 → 2026-12-07; all tickers 2026-12-04 → 2026-12-07" in out
    assert "xform_daily_metrics: 1 restated ticker(s) 1998-06-01 → 2026-12-07; all tickers 2026-12-04 → 2026-12-07" in out
    assert pop.calls == []


def test_stale_and_first_missing_tickers_take_the_per_ticker_path():
    # A rename left stale rows for OLD; NEW lacks spine rows from 2003. Both
    # are refreshed over their history, every other ticker from the latest date.
    plan = RefreshPlan()
    plan.add(RestatedTicker("NEW", date(2003, 5, 1), date(2003, 5, 30), split_adjusted_changed=False,
                            first_missing=date(2003, 5, 1)))
    plan.missing_price_rows.add("NEW")
    plan.add(RestatedTicker("OLD", date(1999, 1, 4), date(2026, 11, 20), split_adjusted_changed=False,
                            first_missing=date(1999, 1, 4)))
    plan.stale_from["OLD"] = date(1999, 1, 4)
    pop = _own_prices_populator(latest="2026-11-27")
    pop._stale_in_target = lambda target: {"OLD": (date(1999, 1, 4), 12)}
    removed = []
    pop._remove_stale_keys = lambda target, stale: removed.append((target, sorted(stale)))
    pop._run_planned_transform(_spec("daily_metrics_derived", "ticker"), plan, {"daily_metrics_derived"}, "2026-11-30")
    early = [c for c in pop.calls if c[0] < "2026-11-27"]
    assert early and all(c[2] == ["NEW", "OLD"] for c in early)
    assert early[0][0] == "1999-01-04" and max(c[1] for c in pop.calls if c[2]) == "2026-11-30"
    assert min(c[0] for c in pop.calls if c[2] is None) == "2026-11-27"
    assert removed == [("daily_metrics_derived", ["OLD"])]


def _two_target_run(pop, plan, fail_target=None):
    """populate_metrics over daily_metrics then daily_metrics_derived, stopping in ``fail_target``."""
    import sigmarail.populate as populate_module

    specs = [_spec("daily_metrics", "ticker", sources=["sep"]),
             _spec("daily_metrics_derived", "ticker", sources=["daily_metrics"])]
    pop._get_transform_specs = lambda metrics: specs
    pop._populate_query_settings = lambda *a, **k: {}
    pop._warn_on_empty_targets = lambda specs: None
    pop._check_ticker_gate = lambda limited_from: None  # the gate check is tested in tests/test_ticker_gate.py
    real = pop._execute_transform_for_chunk_with_recovery

    def run(spec, start, end, size, merge_table=None):
        if merge_table == fail_target:
            raise RuntimeError("stopped (test)")
        return real(spec, start, end, size, merge_table=merge_table)

    pop._execute_transform_for_chunk_with_recovery = run
    pop._transform_target_table = lambda spec: spec.target
    original = populate_module.detect_restatements
    populate_module.detect_restatements = lambda client, settings=None: plan
    try:
        return pop.populate_metrics(end_date="2026-11-30", metrics_to_process=["all"])
    finally:
        populate_module.detect_restatements = original
        pop._execute_transform_for_chunk_with_recovery = real


def test_a_run_that_stops_after_daily_metrics_carries_its_plan_to_the_rerun():
    # #404: daily_metrics already matches SEP, so the rerun detects nothing;
    # the unfinished plan still refreshes AAA's derived rows.
    pop = _own_prices_populator(latest="2026-11-27")
    with pytest.raises(RuntimeError, match="stopped"):
        _two_target_run(pop, OLD_RESTATEMENT, fail_target="daily_metrics_derived")
    assert [e["targets"] for e in pop.unfinished] == [["daily_metrics_derived"]]
    assert [r["ticker"] for r in pop.unfinished[0]["plan"]["restated"]] == ["AAA"]

    pop.calls = []
    assert _two_target_run(pop, RefreshPlan())
    by_target = {}
    for c in pop.calls:
        by_target.setdefault("scoped" if c[2] else "all", []).append(c)
    assert {tuple(c[2]) for c in by_target["scoped"]} == {("AAA",)}, "only the carried ticker"
    assert by_target["scoped"][0][0] == "1998-06-01"
    assert len({c[0] for c in by_target["scoped"]}) == len(by_target["scoped"]), "derived only, not daily_metrics again"
    assert pop.unfinished == [], "a completed run leaves nothing unfinished"


def test_an_unfinished_plan_is_logged_and_counted_by_cause(capsys):
    pop = _own_prices_populator(latest="2026-11-27")
    pop.unfinished = [PendingPlan(OLD_RESTATEMENT, {"daily_metrics_derived"}).to_json()]
    _two_target_run(pop, RefreshPlan())
    out = capsys.readouterr().out
    assert "1 restated ticker(s) (price diff 0, ratio break 0, first_missing 0, stale 0, unfinished 1)" in out
    assert "Unfinished refresh carried from an earlier run: 1 ticker(s) for 1 target(s): daily_metrics_derived" in out


def test_a_stop_in_the_first_target_keeps_every_planned_target_listed():
    pop = _own_prices_populator(latest="2026-11-27")
    with pytest.raises(RuntimeError, match="stopped"):
        _two_target_run(pop, OLD_RESTATEMENT, fail_target="daily_metrics")
    assert [e["targets"] for e in pop.unfinished] == [["daily_metrics", "daily_metrics_derived"]]


def test_plan_only_records_nothing():
    import sigmarail.populate as populate_module

    pop = _own_prices_populator()
    pop._get_transform_specs = lambda metrics: [_spec("daily_metrics", "ticker", sources=["sep"])]
    pop._populate_query_settings = lambda *a, **k: {}
    original = populate_module.detect_restatements
    populate_module.detect_restatements = lambda client, settings=None: OLD_RESTATEMENT
    try:
        assert pop.populate_metrics(end_date="2026-11-30", metrics_to_process=["all"], plan_only=True)
    finally:
        populate_module.detect_restatements = original
    assert pop.unfinished == [] and pop.calls == []


def test_the_unfinished_plan_round_trips_through_json():
    plan = RefreshPlan()
    plan.add(RestatedTicker("AAA", date(1998, 1, 2), date(2026, 11, 20), date(1999, 3, 1), True, date(2003, 5, 1)))
    plan.missing_price_rows.add("AAA")
    plan.stale_from["AAA"] = date(2001, 1, 2)
    plan.note("price_diff", "AAA")
    again = PendingPlan.from_json(json.loads(json.dumps(PendingPlan(plan, {"x", "y"}).to_json())))
    assert again.targets == {"x", "y"}
    assert again.plan.restated == plan.restated
    assert again.plan.missing_price_rows == {"AAA"} and again.plan.stale_from == plan.stale_from
    assert again.plan.causes == {"price_diff": {"AAA"}}


def test_the_unfinished_plan_file_is_per_database_and_removed_when_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGMARAIL_REFRESH_STATE_DIR", str(tmp_path))
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = SimpleNamespace(query=lambda sql, **k: SimpleNamespace(result_rows=[("sigmarail",)]))
    assert pop._read_pending_plans() == []
    pop._write_pending_plans([PendingPlan(OLD_RESTATEMENT, {"daily_metrics"})])
    path = tmp_path / "refresh-plan-unfinished-sigmarail.json"
    assert path.exists()
    assert [e.targets for e in pop._read_pending_plans()] == [{"daily_metrics"}]
    pop._write_pending_plans([])
    assert not path.exists()
