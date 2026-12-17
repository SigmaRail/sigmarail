"""Unit tests of the lineage driver's planning (ADR 0068 rules 5 and 9; #412). No ClickHouse."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import lineage
from sigmarail.lineage import Chunk, Node, Staleness, plan_chunks, split_range, staleness_sql, summarise
from sigmarail.refresh_scope import Lookback, SourceRead, TransformLineage

TODAY = date(2024, 12, 31)  # months from 2023, years before


def _node(target="daily_metrics", kind="ticker_period", *, scoped=True, ranged=True,
          lookback=Lookback("all"), lookahead=0, benchmarks=(), sources=("sep",)):
    grain = "ticker" if kind == "ticker_period" else "date"
    reads = {s: SourceRead(("close",)) for s in sources}
    return Node(
        spec=None,
        lineage=TransformLineage(target, tuple(sources), grain, lookback, lookahead, tuple(benchmarks), reads),
        target=target, kind=kind, date_column="date", keys=["ticker", "date"], columns=[], final=True,
        scoped=scoped, ranged=ranged, code_fp=12345,
    )


def _month(ticker, year, month):
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)
    return ticker, start, date.fromordinal(end.toordinal() - 1)


def _year(ticker, year):
    return ticker, date(year, 1, 1), date(year, 12, 31)


# --- chunks ------------------------------------------------------------------------------------


def test_split_range_ends_per_ticker_ranges_on_piece_ends():
    assert split_range(date(2021, 1, 1), date(2023, 3, 31), 365, per_ticker=True, today=TODAY) == [
        (date(2021, 1, 1), date(2021, 12, 31)),
        (date(2022, 1, 1), date(2022, 12, 31)),
        (date(2023, 1, 1), date(2023, 3, 31)),
    ]
    assert split_range(date(2023, 1, 1), date(2023, 3, 31), 45, per_ticker=True, today=TODAY) == [
        (date(2023, 1, 1), date(2023, 2, 28)),
        (date(2023, 3, 1), date(2023, 3, 31)),
    ]
    assert split_range(date(2024, 1, 1), date(2024, 1, 10), 4, per_ticker=False, today=TODAY) == [
        (date(2024, 1, 1), date(2024, 1, 4)), (date(2024, 1, 5), date(2024, 1, 8)), (date(2024, 1, 9), date(2024, 1, 10)),
    ]
    assert split_range(date(2024, 1, 1), date(2024, 1, 10), None, per_ticker=False, today=TODAY) == [
        (date(2024, 1, 1), date(2024, 1, 10)),
    ]


def test_a_scoped_view_runs_one_ticker_batch_per_stale_span():
    keys = [_year("AAA", 2021), _year("AAA", 2022), _month("AAA", 2024, 12),
            _month("BBB", 2024, 12), _month("CCC", 2024, 12), _month("DDD", 2024, 11), _month("DDD", 2024, 12)]
    chunks = plan_chunks(_node(), keys, TODAY, chunk_days=365, scoped_days=2920, ticker_batch=1)
    assert chunks == [
        Chunk(date(2021, 1, 1), date(2024, 12, 31), ("AAA",)),
        Chunk(date(2024, 11, 1), date(2024, 12, 31), ("DDD",)),
        Chunk(date(2024, 12, 1), date(2024, 12, 31), ("BBB",)),
        Chunk(date(2024, 12, 1), date(2024, 12, 31), ("CCC",)),
    ]
    batched = plan_chunks(_node(), keys[3:5], TODAY, chunk_days=365, scoped_days=2920, ticker_batch=250)
    assert batched == [Chunk(date(2024, 12, 1), date(2024, 12, 31), ("BBB", "CCC"))]


def test_an_unscoped_per_ticker_view_runs_every_ticker_over_the_merged_spans():
    keys = [_month("AAA", 2024, 11), _month("BBB", 2024, 12), _year("CCC", 2021)]
    assert plan_chunks(_node(scoped=False), keys, TODAY, chunk_days=None) == [
        Chunk(date(2021, 1, 1), date(2021, 12, 31)),
        Chunk(date(2024, 11, 1), date(2024, 12, 31)),
    ]


def test_a_date_grain_view_runs_stale_dates_merged_across_a_week():
    days = [date(2024, 12, d) for d in (2, 3, 9, 30)] + [date(2024, 6, 3)]
    keys = [("", d, d) for d in days]
    assert plan_chunks(_node(kind="date"), keys, TODAY, chunk_days=None) == [
        Chunk(date(2024, 6, 3), date(2024, 6, 3)),
        Chunk(date(2024, 12, 2), date(2024, 12, 9)),
        Chunk(date(2024, 12, 30), date(2024, 12, 30)),
    ]


def test_a_view_without_date_parameters_rewrites_its_whole_target():
    keys = [("", date(2024, 12, 2), date(2024, 12, 2))]
    assert plan_chunks(_node(kind="date", ranged=False), keys, TODAY, chunk_days=None) == [Chunk(*lineage.WHOLE_RANGE)]
    assert plan_chunks(_node(), [], TODAY, chunk_days=30) == []


def test_chunk_conditions_keep_whole_pieces_and_scope_tickers():
    chunk = Chunk(date(2024, 11, 1), date(2024, 12, 31), ("AAA", "B'B"))
    assert lineage.chunk_restrict(chunk) == (
        "period_start >= toDate('2024-11-01') AND period_end <= toDate('2024-12-31') AND ticker IN ('AAA', 'B\\'B')"
    )
    assert lineage.chunk_rows(_node(), chunk) == (
        "`date` BETWEEN toDate('2024-11-01') AND toDate('2024-12-31') AND toString(`ticker`) IN ('AAA', 'B\\'B')"
    )


# --- the staleness query -----------------------------------------------------------------------


def _inputs():
    return [lineage.SourceInput("sep", "ticker", "ticker_period", 7),
            lineage.SourceInput("daily_price_sequence", "date", "date", 9),
            lineage.SourceInput("tickers", "ticker", "ticker", 3),
            lineage.SourceInput("gone", "none", "")]


def test_the_staleness_query_reads_only_build_state_and_names_each_cause():
    sql = staleness_sql(_node(sources=("sep", "daily_price_sequence", "tickers", "gone"), benchmarks=("SPY",)), _inputs())
    assert "FROM build_state FINAL" in sql
    for table in ("sep", "daily_price_sequence", "tickers"):
        assert f"`table` = '{table}'" in sql
    assert "FROM sep" not in sql and "FROM daily_metrics" not in sql, "no data is scanned"
    for cause in ("'new'", "'code'", "'input:'", "'orphan'"):
        assert cause in sql
    assert "rcode != 12345" in sql
    assert "arrayDistinct([ticker, 'SPY'])" in sql, "benchmarks' pieces are inputs"
    assert "fp_cols[7]" in sql and "fp_cols[9]" in sql, "readers compare the columns they read"
    assert "toDate32('1900-01-01') AS lo" in sql, "lookback all"
    assert "'gone', toUInt64(0)" in sql


def test_windows_follow_lookback_and_lookahead():
    days = staleness_sql(_node(lookback=Lookback("days", 400), lookahead=None), _inputs()[:1])
    assert "toDate32(period_start) - 400 AS lo" in days and "toDate32('2299-12-31') AS hi" in days
    sessions = staleness_sql(_node(lookback=Lookback("sessions", 4), lookahead=5), _inputs()[:1])
    assert f"toDate32(period_start) - {lineage.sessions_to_days(4)} AS lo" in sessions
    assert f"toDate32(period_end) + {lineage.sessions_to_days(5)} AS hi" in sessions
    assert lineage.sessions_to_days(0) == 0
    assert lineage.sessions_to_days(252) >= 365, "a year of sessions covers a calendar year"


def test_a_chunk_or_key_query_reports_no_orphans():
    node = _node()
    assert "'orphan'" not in staleness_sql(node, _inputs()[:1], restrict="ticker IN ('A')", all_rows=True)
    keyed = staleness_sql(node, _inputs()[:1], keys=[("A", date(2024, 1, 1), date(2024, 1, 31))], all_rows=True)
    assert "'orphan'" not in keyed and "('A', '2024-01-01', '2024-01-31')" in keyed
    assert "WHERE cause != ''" not in keyed


def test_a_key_query_past_the_default_query_size_raises_it_with_the_request():
    # A chunk's self-input pass named 548,079 stale ema_daily pieces' keys inline and the server
    # refused the statement at the default max_query_size.
    sent = []

    class Client:
        def query(self, sql, settings=None):
            sent.append((sql, settings))
            return SimpleNamespace(result_rows=[])

    node, inputs = _node(), _inputs()[:1]
    lineage.query_staleness(Client(), node, inputs, keys=[_month("A", 2024, 1)], all_rows=True)
    many = [_month(f"T{i:05d}", 2024, 1) for i in range(20_000)]
    lineage.query_staleness(Client(), node, inputs, keys=many, all_rows=True)
    (small_sql, small), (big_sql, big) = sent
    assert "max_query_size" not in small
    assert big["max_query_size"] > len(big_sql.encode()) > 262144


def test_explicit_keys_are_one_array_of_constant_tuples():
    # A toDate() call in each key made every key several AST nodes: a few thousand keys passed
    # ClickHouse's max_ast_elements (TOO_BIG_AST). An array of constant tuples parses as one literal.
    sql = lineage.keys_sql([_month("A", 2024, 1), _month("B'C", 2024, 2)])
    array = sql[sql.index("arrayJoin([") + len("arrayJoin(["):sql.rindex("])")]
    assert array == "('A', '2024-01-01', '2024-01-31'), ('B\\'C', '2024-02-01', '2024-02-29')"
    assert "toDate(tupleElement(k, 2)) AS period_start" in sql


def test_the_driver_reads_a_key_condition_as_prewhere_only_on_key_columns():
    assert lineage.where_on_key(_node())  # ticker and date in the key
    assert lineage.where_on_key(replace(_node("market_breadth", "date"), keys=["date"]))
    # A ticker batch filters on ticker: not in this key, so the condition stays a WHERE.
    assert not lineage.where_on_key(replace(_node(), keys=["date", "sector"]))
    assert not lineage.where_on_key(replace(_node(), date_column="filed"))


def _stamp_sql(node):
    """The SQL ``Driver._fingerprint`` sends for a chunk's rows, captured at the client."""
    sent = []

    class Client:
        def query(self, sql, settings=None):
            sent.append(sql)
            return SimpleNamespace(result_rows=[])

    driver = object.__new__(lineage.Driver)
    driver.client, driver.settings, driver.effective = Client(), {}, TODAY
    where = lineage.chunk_rows(node, Chunk(date(1998, 1, 1), date(2005, 12, 31), ("BRCM", "GAI")))
    assert driver._fingerprint(node, where) == {}
    assert len(sent) == 1
    return sent[0], where


def test_the_stamp_sends_its_chunk_condition_as_prewhere_on_a_key():
    # The stamp of a 12-ticker chunk read 8 years of every ticker as a WHERE under FINAL (#1055).
    columns = [fpm.Column("ticker", "String"), fpm.Column("date", "Date"), fpm.Column("close", "Float64")]
    sql, where = _stamp_sql(replace(_node(), columns=columns))
    assert where == (
        "`date` BETWEEN toDate('1998-01-01') AND toDate('2005-12-31') AND toString(`ticker`) IN ('BRCM', 'GAI')"
    )
    assert f"FROM `daily_metrics` FINAL PREWHERE {where}) GROUP BY" in sql
    # ticker is not in this key: the condition stays a WHERE, applied after the merge.
    off_key = replace(_node(), columns=columns + [fpm.Column("sector", "String")], keys=["date", "sector"])
    sql, where = _stamp_sql(off_key)
    assert f"FROM `daily_metrics` FINAL WHERE {where}) GROUP BY" in sql


def test_the_code_fingerprint_ignores_layout_and_comments():
    one = lineage.code_fingerprint("SELECT a,\n  b -- note\nFROM t;")
    assert one == lineage.code_fingerprint("SELECT a, b FROM t")
    assert one == lineage.code_fingerprint("/* header */ SELECT a,   b FROM t")
    assert one != lineage.code_fingerprint("SELECT a, b + 1 FROM t")


# --- plan output -------------------------------------------------------------------------------


def test_summarise_counts_causes_and_sources():
    assert summarise({}) == "current"
    assert summarise({"new": 3, "input:sep": 2, "input:sfp": 1, "code": 4, "orphan": 1}) == (
        "11 stale: new 3, code 4, input 3 (sep 2, sfp 1), orphan 1"
    )


def test_plan_prints_counts_by_cause_and_writes_nothing(monkeypatch):
    nodes = [_node("daily_prices"), _node("daily_metrics"), _node("broad_market_breadth", kind="date")]
    found = {
        "daily_prices": Staleness(nodes[0], {_month("A", 2024, 12): "input:sep"}, []),
        "daily_metrics": Staleness(nodes[1], {_month("A", 2024, 12): "new", _month("B", 2024, 12): "code"},
                                   [_month("OLD", 2024, 12)]),
        "broad_market_breadth": Staleness(nodes[2], {}, []),
    }

    class NoWrites:
        def command(self, *a, **k):
            raise AssertionError("the plan writes nothing")

        insert = command

    driver = object.__new__(lineage.Driver)
    driver.client, driver.nodes, driver.effective, driver.settings = NoWrites(), nodes, TODAY, {}
    lines = []
    driver.log = lines.append
    monkeypatch.setattr(lineage.Driver, "_inputs", lambda self, node: [])
    monkeypatch.setattr(lineage, "find_stale", lambda client, node, inputs, settings=None: found[node.target])
    results = driver.plan()
    assert lines[0] == "🧭 Lineage plan (periods as of 2024-12-31):"
    assert lines[1:4] == [
        "🧭   daily_prices: 1 stale: input 1 (sep 1)",
        "🧭   daily_metrics: 3 stale: new 1, code 1, orphan 1",
        "🧭   broad_market_breadth: current",
    ]
    assert [r.counts for r in results] == [{"input:sep": 1}, {"new": 1, "code": 1, "orphan": 1}, {}]


# --- switch and lock ---------------------------------------------------------------------------


def test_the_driver_is_off_unless_asked_for(monkeypatch):
    from sigmarail.populate import DataPopulator

    monkeypatch.delenv("SIGMARAIL_POPULATE_LINEAGE", raising=False)
    assert DataPopulator._lineage_enabled(None) is False
    assert DataPopulator._lineage_enabled(True) is True
    monkeypatch.setenv("SIGMARAIL_POPULATE_LINEAGE", "1")
    assert DataPopulator._lineage_enabled(None) is True
    assert DataPopulator._lineage_enabled(False) is False


def test_one_populate_holds_the_lock(tmp_path):
    path = tmp_path / "populate-db.lock"
    with lineage.populate_lock(path):
        with pytest.raises(RuntimeError, match="another populate holds the lock"):
            with lineage.populate_lock(path):
                pass
    with lineage.populate_lock(path):
        pass


def test_rollover_is_due_once_a_year_has_aged_out():
    assert not lineage.rollover_due(TODAY, TODAY)
    assert lineage.rollover_due(TODAY, date(2025, 1, 2))
    assert not lineage.rollover_due(date(2025, 1, 2), date(2025, 12, 31))


def test_a_per_ticker_transform_reading_its_only_source_by_date_expects_that_sources_pieces():
    node = _node("screener_forward_returns_daily", sources=("screener_price_tech_daily",))
    by_date = [lineage.SourceInput("screener_price_tech_daily", "date", "date", 5, ticker_pieces=True)]
    sql = lineage.expected_sql(node, by_date)
    assert "`table` IN ('screener_price_tech_daily') AND kind = 'ticker_period'" in sql
    none = [lineage.SourceInput("screener_price_tech_daily", "none", "")]
    assert "`table` = 'screener_forward_returns_daily'" in lineage.expected_sql(node, none), (
        "with no source state, only what is recorded"
    )


# --- snapshots are never deleted (#996) --------------------------------------------------------


class SnapshotTable:
    """``ticker_classification_daily`` as the driver sees it: rows of (date, build_id).

    The view writes a date only when it has no snapshot yet, so rerunning a piece writes
    nothing; ``command`` applies the driver's row deletes to the rows.
    """

    def __init__(self, rows, newest, tickers):
        self.rows = list(rows)
        self.newest, self.tickers = newest, tickers
        self.commands = []

    def command(self, sql, **kwargs):
        self.commands.append(sql)
        if sql.startswith("DELETE FROM `ticker_classification_daily`") or sql.startswith(
            "DELETE FROM ticker_classification_daily"
        ):
            # The chunk's rows not written by this run (build_id 2).
            assert "build_id` != 2" in sql or "build_id != 2" in sql, sql
            self.rows = [r for r in self.rows if r[1] == 2]

    def query(self, sql, **kwargs):
        self.queries = getattr(self, "queries", []) + [sql]
        have = sum(1 for d, _ in self.rows if d == self.newest)

        class Result:
            result_rows = [(self.newest, have, self.tickers)]

        return Result()

    def insert(self, *a, **k):
        pass


def _snapshot_driver(monkeypatch, table, snapshot):
    node = _node("ticker_classification_daily", kind="date", scoped=False, sources=("daily_metrics", "tickers"))
    node.has_build_id, node.snapshot = True, snapshot
    driver = object.__new__(lineage.Driver)
    driver.client, driver.settings, driver.build_id, driver.build_text = table, {}, 2, "2"
    driver.hook = None
    driver.log = lambda *a: None

    class Pop:
        _chunk_scope = None

        @staticmethod
        def _execute_transform_for_chunk_with_recovery(*a, **k):
            return True  # every date in the chunk already has its snapshot: nothing is written

    driver.pop = Pop()
    monkeypatch.setattr(lineage, "query_staleness", lambda *a, **k: [])
    monkeypatch.setattr(lineage.Driver, "_hook", lambda self, *a: None)
    monkeypatch.setattr(lineage.Driver, "_written_range", lambda self, node, chunk: chunk)
    monkeypatch.setattr(lineage.Driver, "_fingerprint", lambda self, node, where, kind=None: {})
    monkeypatch.setattr(lineage.Driver, "_empty_fp", lambda self: 0)
    return driver, node


# The nightly (build 1) wrote the 12-08 and 12-10 snapshots; the 12-11 catch-up (build 2)
# reran the date pieces 12-08 to 12-10.
NIGHTLY = [(date(2026, 12, 8), 1)] * 5 + [(date(2026, 12, 10), 1)] * 5
CATCH_UP = Chunk(date(2026, 12, 8), date(2026, 12, 10))


def test_the_old_delete_loses_snapshots_a_rerun_does_not_rewrite(monkeypatch):
    table = SnapshotTable(NIGHTLY, newest=date(2026, 12, 10), tickers=5)
    driver, node = _snapshot_driver(monkeypatch, table, snapshot=False)
    driver._build_chunk(node, [], CATCH_UP)
    assert table.rows == [], "what #996 saw on staging"


def test_a_rerun_keeps_every_snapshot_row(monkeypatch):
    table = SnapshotTable(NIGHTLY, newest=date(2026, 12, 10), tickers=5)
    driver, node = _snapshot_driver(monkeypatch, table, snapshot=True)
    driver._build_chunk(node, [], CATCH_UP)
    assert table.rows == NIGHTLY
    assert not any(c.startswith("DELETE FROM `ticker_classification_daily`")
                   or c.startswith("DELETE FROM ticker_classification_daily") for c in table.commands)


def test_a_short_snapshot_of_the_newest_date_fails_the_run(monkeypatch):
    # 12-07 on staging: 3 rows where about 12,000 tickers were expected.
    table = SnapshotTable([(date(2026, 12, 7), 1)] * 3, newest=date(2026, 12, 7), tickers=12_000)
    driver, node = _snapshot_driver(monkeypatch, table, snapshot=True)
    with pytest.raises(RuntimeError, match="3 rows for 12,000 tickers") as raised:
        driver._build_chunk(node, [], Chunk(date(2026, 12, 7), date(2026, 12, 7)))
    # The error names the recovery: delete the short rows while the date is newest, then rerun.
    assert "ALTER TABLE ticker_classification_daily DELETE WHERE date = '2026-12-07'" in str(raised.value)
    assert "stops later transforms until the next data date" in str(raised.value)
    assert "the Lead runs" in str(raised.value)
    # The expected count leaves out index symbols, as the view does.
    assert "NOT startsWith(dm.ticker, '^')" in table.queries[-1]


def test_a_full_snapshot_or_a_chunk_without_the_newest_date_passes(monkeypatch):
    table = SnapshotTable([(date(2026, 12, 7), 1)] * 11_000, newest=date(2026, 12, 7), tickers=12_000)
    driver, node = _snapshot_driver(monkeypatch, table, snapshot=True)
    driver._build_chunk(node, [], Chunk(date(2026, 12, 7), date(2026, 12, 7)))
    short = SnapshotTable([], newest=date(2026, 12, 7), tickers=12_000)
    driver, node = _snapshot_driver(monkeypatch, short, snapshot=True)
    driver._build_chunk(node, [], Chunk(date(2026, 11, 1), date(2026, 11, 30)))


def test_only_snapshot_tables_are_marked_and_populate_shares_the_list():
    from sigmarail.populate import DataPopulator

    assert lineage.SNAPSHOT_TABLES == {"ticker_classification_daily"}
    assert DataPopulator.SNAPSHOT_TABLES == set(lineage.SNAPSHOT_TABLES)


def test_a_snapshot_orphan_keeps_its_rows_and_says_so(monkeypatch):
    table = SnapshotTable(NIGHTLY, newest=date(2026, 12, 10), tickers=5)
    driver, node = _snapshot_driver(monkeypatch, table, snapshot=True)
    lines = []
    driver.log = lines.append
    deleted = []
    monkeypatch.setattr(lineage, "delete_where", lambda client, target, conds: deleted.append(target))
    driver._delete_orphans(node, [("", date(2026, 12, 8), date(2026, 12, 8))])
    assert deleted == ["build_state"]
    assert lines == ["🧹 ticker_classification_daily: deleted the build state of 1 orphan piece(s); "
                     "its rows are kept (snapshot)"]
