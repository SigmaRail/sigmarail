"""Unit tests of the lineage driver's planning (ADR 0068 rules 5 and 9; #412). No ClickHouse."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from sigmarail import fingerprints as fpm
from sigmarail import lineage
from sigmarail import populate_retry
from sigmarail.lineage import Chunk, Node, Work, split_range, staleness_sql, summarise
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


WORK = Work("7", "daily_metrics", 2, 3)
WORK_TICKERS = ("SELECT ticker FROM lineage_work WHERE build_id = '7' AND target = 'daily_metrics' "
                "AND round = 2 AND chunk_no = 3")


def test_chunk_conditions_keep_whole_pieces_and_read_a_scoped_chunks_tickers_from_the_work_table():
    chunk = Chunk(date(2024, 11, 1), date(2024, 12, 31), WORK, scoped=True)
    assert lineage.chunk_restrict(chunk) == (
        f"period_start >= toDate('2024-11-01') AND period_end <= toDate('2024-12-31') AND ticker IN ({WORK_TICKERS})"
    )
    assert lineage.chunk_rows(_node(), chunk) == (
        f"`date` BETWEEN toDate('2024-11-01') AND toDate('2024-12-31') AND toString(`ticker`) IN ({WORK_TICKERS})"
    )
    # An unscoped chunk runs every ticker: no ticker condition.
    assert "ticker" not in lineage.chunk_restrict(Chunk(chunk.start, chunk.end, WORK))
    assert WORK.params() == {"work_build": "7", "work_target": "daily_metrics", "work_round": 2,
                             "work_chunk": 3, "work_parts": 1, "work_part": 0}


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
    # The benchmark's pieces are read by its key and added, except on its own pieces.
    assert "`table` = 'sep' AND kind = 'ticker_period' AND ticker = 'SPY'" in sql
    assert "a0_v + if(e.ticker = 'SPY', toUInt64(0), ma0_0_v)" in sql
    assert "t2_v + if(e.ticker = 'SPY', toUInt64(0), (SELECT sum(h) FROM m2_0))" in sql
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


def test_inputs_are_running_totals_looked_up_at_the_window_bounds():
    """ADR 0141 rule 1: the total up to the window's end, less the total before its start."""
    node = _node(lookback=Lookback("days", 400), benchmarks=("SPY",))
    sql = staleness_sql(node, _inputs()[:2])
    assert "sum(sum(h)) OVER (PARTITION BY s_ticker ORDER BY s_start) AS a0_v FROM s0 GROUP BY s_ticker, s_start" in sql
    assert "sum(sum(h)) OVER (PARTITION BY s_ticker ORDER BY s_end) AS b0_v FROM s0 GROUP BY s_ticker, s_end" in sql
    assert "ASOF LEFT JOIN a0 ON a0.a0_t = e.ticker AND a0.a0_k <= e.hi" in sql
    assert "ASOF LEFT JOIN b0 ON b0.b0_t = e.ticker AND b0.b0_k < e.lo" in sql
    assert "'sep', toUInt64(a0_v - b0_v) + if(e.ticker = 'SPY', toUInt64(0), toUInt64(ma0_0_v - mb0_0_v))" in sql
    # A date source is one series: both totals run on the date, and no benchmark is added.
    assert "sum(sum(h)) OVER (ORDER BY s_start) AS b1_v FROM s1 GROUP BY s_start" in sql
    assert "ASOF LEFT JOIN b1 ON b1.b1_t = e.one AND b1.b1_k < e.lo" in sql
    assert "'daily_price_sequence', toUInt64(a1_v - b1_v))" in sql
    # No piece is joined to its ticker's source pieces any more.
    assert "arrayJoin" not in sql and "INNER JOIN" not in sql
    # An unbounded lookback has nothing before the window to take away.
    unbounded = staleness_sql(_node(), _inputs()[:1])
    assert "b0" not in unbounded and "'sep', a0_v)" in unbounded


def test_a_slice_and_a_chunks_tickers_narrow_every_per_ticker_read():
    node, inputs = _node(benchmarks=("SPY",)), _inputs()
    assert lineage.ticker_condition(node, (16, 3)) == "cityHash64(ticker) % 16 = 3"
    assert lineage.ticker_condition(node, (1, 0)) == ""
    assert lineage.ticker_condition(node, (4, 1), "SELECT 'A'") == "cityHash64(ticker) % 4 = 1 AND ticker IN (SELECT 'A')"
    assert lineage.ticker_condition(_node("market_breadth", "date"), (16, 3), "SELECT 'A'") == ""
    assert staleness_sql(node, inputs, part=(1, 0)) == staleness_sql(node, inputs)
    sql = staleness_sql(node, inputs, part=(16, 3))
    state = "FROM build_state FINAL WHERE `table` = '{}' AND kind = '{}'"
    only = " AND cityHash64(ticker) % 16 = 3"
    # The pieces expected and the target's recorded state, then each per-ticker source.
    assert sql.count(state.format("daily_metrics", "ticker_period") + only) == 2
    assert sql.count(state.format("sep", "ticker_period") + only) == 1
    assert sql.count(state.format("tickers", "ticker") + only) == 1
    # The benchmark is read by its key in every slice, and the date source whole.
    assert sql.count(state.format("sep", "ticker_period") + " AND ticker = 'SPY'") == 1
    assert state.format("daily_price_sequence", "date") + ")" in sql
    assert sql.count("cityHash64(ticker) % 16 = 3") == 5  # those four, and the expected pieces kept
    chunk = staleness_sql(node, inputs, tickers="SELECT ticker FROM lineage_work WHERE chunk_no = 2")
    assert chunk.count("AND ticker IN (SELECT ticker FROM lineage_work WHERE chunk_no = 2)") == 4
    assert chunk.count("ticker IN (SELECT ticker FROM lineage_work WHERE chunk_no = 2)") == 5


def test_the_query_before_adr_0141_is_kept_for_the_agreement_test_only():
    import inspect

    old = lineage.staleness_sql_by_join(_node(benchmarks=("SPY",)), _inputs())
    assert "arrayDistinct([ticker, 'SPY'])" in old and "ASOF" not in old
    source = inspect.getsource(lineage)
    assert source.count("staleness_sql_by_join(") == 1, "the populate does not call it"


def test_a_chunk_query_reports_no_orphans():
    node = _node()
    chunk = staleness_sql(node, _inputs()[:1], restrict="ticker IN ('A')", all_rows=True)
    assert "'orphan'" not in chunk and "WHERE cause != ''" not in chunk
    assert "'orphan'" not in staleness_sql(node, _inputs()[:1], orphans=False)


def test_a_manual_run_lists_its_pieces_without_joining_their_sources():
    """A manual run builds every piece in its range, so its survey reads the expected pieces
    only. The staleness query joins each piece to all its sources' pieces, which on a whole
    per-ticker table failed on memory during a rebuild."""
    node, inputs = _node(), _inputs()[:1]
    sql = lineage.manual_pieces_sql(node, inputs, "period_end >= toDate('2020-01-01')")
    assert sql.startswith("SELECT ticker, period_start, period_end, 'manual' AS cause FROM (")
    assert lineage.expected_sql(node, inputs) in sql
    assert sql.endswith(") WHERE period_end >= toDate('2020-01-01')")
    assert " JOIN " not in sql.replace(lineage.expected_sql(node, inputs), "")
    survey = lineage.survey_sql(sql, "b1", node.target, 3)
    assert "'b1', 'daily_metrics', 3, 0, ticker, period_start, period_end, cause" in survey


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
    where = lineage.chunk_rows(node, Chunk(date(1998, 1, 1), date(2005, 12, 31), WORK, scoped=True))
    assert driver._fingerprint(node, where) == {}
    assert len(sent) == 1
    return sent[0], where


def test_the_stamp_sends_its_chunk_condition_as_prewhere_on_a_key():
    # The stamp of a 12-ticker chunk read 8 years of every ticker as a WHERE under FINAL (#1055).
    columns = [fpm.Column("ticker", "String"), fpm.Column("date", "Date"), fpm.Column("close", "Float64")]
    sql, where = _stamp_sql(replace(_node(), columns=columns))
    assert where == (
        f"`date` BETWEEN toDate('1998-01-01') AND toDate('2005-12-31') AND toString(`ticker`) IN ({WORK_TICKERS})"
    )
    assert f"FROM `daily_metrics` FINAL PREWHERE {where}) GROUP BY" in sql
    # ticker is not in this key: the condition stays a WHERE, applied after the merge.
    off_key = replace(_node(), columns=columns + [fpm.Column("sector", "String")], keys=["date", "sector"])
    sql, where = _stamp_sql(off_key)
    assert f"FROM `daily_metrics` FINAL WHERE {where}) GROUP BY" in sql


PARTS = ("SELECT count() FROM system.parts WHERE database = currentDatabase() "
         "AND `table` = 'daily_metrics' AND active")


def _leftovers(node, parts=3):
    """The rows a chunk's delete removes, and the statements sent: the partitions holding a
    matching row, then the delete; with no partition found, then one, then two. ``parts`` is
    how many parts the table has."""
    sent = []

    class Client:
        def __init__(self, partitions):
            self.partitions = partitions

        def query(self, sql, settings=None):
            sent.append(sql)
            if "system.parts" in sql:
                return SimpleNamespace(result_rows=[(parts,)])
            return SimpleNamespace(result_rows=[(p,) for p in self.partitions])

        def command(self, sql):
            sent.append(sql)

    driver = object.__new__(lineage.Driver)
    driver.settings, driver.build_id = {}, "7"
    rows = driver._not_rewritten(node, "W")
    for partitions in ((), ("202401",), ("202402", "202401")):
        driver.client = Client(partitions)
        driver._delete_rows(node, rows)
    return rows, sent


def _find(rows):
    return (f"SELECT DISTINCT _partition_id FROM `daily_metrics` WHERE {rows} "
            f"LIMIT {lineage.SPLIT_DELETE_PARTITIONS + 1}")


def test_a_plain_merge_tree_deletes_every_row_an_earlier_build_wrote():
    rows, sent = _leftovers(_node())
    assert rows == "W AND build_id != 7"
    find = _find(rows)
    # No partition holds a row: no delete is sent. One: the delete names it. Two, on a table
    # of few parts: one delete over the table, never one a partition, each a mutation the
    # server waits for (#1308).
    assert sent == [find, find, f"DELETE FROM `daily_metrics` IN PARTITION ID '202401' WHERE {rows}",
                    find, PARTS, f"DELETE FROM `daily_metrics` WHERE {rows}"]


def test_a_table_of_many_parts_gets_one_delete_for_each_partition():
    # One delete over the table builds its subquery for every part, many at once: that
    # stopped the rebuild on the server's memory limit (#1531).
    rows, sent = _leftovers(_node(), parts=lineage.SPLIT_DELETE_PARTS + 1)
    assert sent[-4:] == [_find(rows), PARTS,
                         f"DELETE FROM `daily_metrics` IN PARTITION ID '202401' WHERE {rows}",
                         f"DELETE FROM `daily_metrics` IN PARTITION ID '202402' WHERE {rows}"]


@pytest.mark.parametrize("parts, partitions, split", [
    (lineage.SPLIT_DELETE_PARTS, 2, False),
    (lineage.SPLIT_DELETE_PARTS + 1, lineage.SPLIT_DELETE_PARTITIONS, True),
    (lineage.SPLIT_DELETE_PARTS + 1, lineage.SPLIT_DELETE_PARTITIONS + 1, False),
])
def test_the_delete_is_split_only_past_the_part_limit_and_up_to_the_partition_limit(parts, partitions, split):
    deletes = []

    class Client:
        def query(self, sql, settings=None):
            if "system.parts" in sql:
                return SimpleNamespace(result_rows=[(parts,)])
            return SimpleNamespace(result_rows=[(f"p{n:02d}",) for n in range(partitions)])

        def command(self, sql):
            deletes.append(sql)

    driver = object.__new__(lineage.Driver)
    driver.settings, driver.build_id, driver.client = {}, "7", Client()
    driver._delete_rows(_node(), "W")
    assert len(deletes) == (partitions if split else 1)
    assert all(("IN PARTITION ID" in sql) is split for sql in deletes)


def test_rows_in_too_many_partitions_get_one_delete_over_the_table():
    sent = []
    many = [(f"2024{m:02d}",) for m in range(1, 13)] + [("202501",)]

    class Client:
        def query(self, sql, settings=None):
            sent.append(sql)
            return SimpleNamespace(result_rows=many)

        def command(self, sql):
            sent.append(sql)

    driver = object.__new__(lineage.Driver)
    driver.settings, driver.build_id, driver.client = {}, "7", Client()
    driver._delete_rows(_node(), "W")
    # The part count is not asked for: thirteen mutations cost more than the one.
    assert sent == [_find("W"), "DELETE FROM `daily_metrics` WHERE W"]


def test_a_replacing_target_deletes_only_keys_this_run_did_not_write():
    # The insert replaces a rewritten key when ClickHouse merges the parts: no mutation for it.
    rows, _ = _leftovers(replace(_node(), replacing=True))
    assert rows == ("W AND build_id != 7 AND (`ticker`, `date`) NOT IN "
                    "(SELECT `ticker`, `date` FROM `daily_metrics` WHERE W AND build_id = 7)")


def test_a_versioned_target_also_deletes_a_row_that_would_outrank_the_rewrite():
    rows, _ = _leftovers(replace(_node(), replacing=True, version="lastupdated"))
    assert rows.startswith("W AND build_id != 7 AND (`ticker`, `date`, `lastupdated`) NOT IN (")
    assert "max(`lastupdated`) AS v FROM `daily_metrics` WHERE W AND build_id = 7 GROUP BY `ticker`, `date`" in rows
    assert rows.endswith("WHERE old.v <= new.v)"), "kept only where the rewrite wins the merge"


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
        "daily_prices": {"input:sep": 1},
        "daily_metrics": {"new": 1, "code": 1, "orphan": 1},
        "broad_market_breadth": {},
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
    monkeypatch.setattr(lineage, "stale_counts", lambda client, node, inputs, settings=None: found[node.target])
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


# --- the gate's shell days (ADR 0135 rule 11) --------------------------------------------------

GATE = "admitted_tickers"


def test_a_gate_reader_takes_the_shell_days_as_one_more_input_in_its_own_grain():
    def gate_input(kind, gated=True):
        node = replace(_node(kind=kind, sources=()), gated=gated)
        return lineage.source_inputs(None, node, {})

    assert gate_input("ticker_period") == [
        lineage.SourceInput(GATE, "ticker", "ticker_period", 0, ticker_pieces=False, input_only=True)]
    assert gate_input("date") == [lineage.SourceInput(GATE, "date", "date", 0, input_only=True)]
    assert gate_input("table") == [lineage.SourceInput(GATE, "all", "date", 0, input_only=True)]
    assert gate_input("ticker_period", gated=False) == []


def test_a_view_that_declares_the_gate_takes_its_ids_by_date_and_still_the_shell_days():
    def inputs(kind):
        return lineage.source_inputs(None, replace(_node(kind=kind, sources=(GATE,)), gated=True), {})

    ids = "admitted_tickers:permaticker"
    assert inputs("date") == [lineage.SourceInput(ids, "date", "date", input_only=True),
                              lineage.SourceInput(GATE, "date", "date", 0, input_only=True)]
    assert inputs("table") == [lineage.SourceInput(ids, "all", "date", input_only=True),
                               lineage.SourceInput(GATE, "all", "date", 0, input_only=True)]


def test_the_shell_days_make_no_piece_expected():
    shell = lineage.SourceInput(GATE, "ticker", "ticker_period", input_only=True)
    sep = lineage.SourceInput("sep", "ticker", "ticker_period", 7, ticker_pieces=True)
    assert "`table` IN ('sep') AND kind = 'ticker_period'" in lineage.expected_sql(_node(), [sep, shell])
    assert GATE not in lineage.expected_sql(_node(), [shell])

    by_date = _node("broad_market_constituents", "date")
    dates = lineage.SourceInput("sep", "date", "date", 7)
    shell_dates = lineage.SourceInput(GATE, "date", "date", input_only=True)
    assert "`table` IN ('sep') AND kind = 'date'" in lineage.expected_sql(by_date, [dates, shell_dates])
    assert GATE not in lineage.expected_sql(by_date, [shell_dates])

    whole = _node("t", "table")
    all_days = lineage.SourceInput(GATE, "all", "date", input_only=True)
    assert lineage.expected_sql(whole, [all_days]) == lineage.expected_sql(whole, [])


def test_only_the_shell_day_input_may_be_missing_from_a_recorded_piece():
    shell = lineage.SourceInput(GATE, "ticker", "ticker_period", input_only=True)
    sql = staleness_sql(_node(), [_inputs()[0], shell])
    assert ("arrayFirst(x -> (NOT mapContains(rin, x) AND x NOT IN ('admitted_tickers')) "
            "OR rin[x] != inputs[x], ['admitted_tickers', 'sep'])") in sql
    plain = staleness_sql(_node(), _inputs()[:1])
    assert "arrayFirst(x -> (NOT mapContains(rin, x)) OR rin[x] != inputs[x], ['sep'])" in plain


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
        found = [(self.newest, have, self.tickers)]
        if "_partition_id" in sql:  # the delete's partitions: one, while rows of another build remain
            found = [("202612",)] if any(b != 2 for _, b in self.rows) else []

        class Result:
            result_rows = found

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
        _work = None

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


@pytest.mark.parametrize("snapshot, restamped", [
    (True, {}),
    (False, {"ticker_classification_daily": [(date(2026, 12, 1), date(2026, 12, 7))]}),
])
def test_a_piece_before_the_chunk_is_restamped_and_recorded_except_in_a_snapshot(monkeypatch, snapshot, restamped):
    """The ticker gate check reads ``restamped``: there a build_id doesn't show who wrote a row (#1681)."""
    table = SnapshotTable(NIGHTLY, newest=date(2026, 12, 10), tickers=5)
    driver, node = _snapshot_driver(monkeypatch, table, snapshot=snapshot)
    driver.restamped = {}
    monkeypatch.setattr(lineage.Driver, "_written_range",
                        lambda self, node, chunk: Chunk(date(2026, 12, 1), chunk.end))
    monkeypatch.setattr(lineage.Driver, "_recorded", lambda self, *a: {})
    table.rows = [(date(2026, 12, 10), 1)] * 5
    driver._build_chunk(node, [], CATCH_UP)
    assert driver.restamped == restamped
    assert len([c for c in table.commands if c.startswith("ALTER TABLE")]) == len(restamped)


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
    driver._delete_orphans(node, 1, 1)
    # The state rows go, then the work rows are marked done; the table's own rows are not touched.
    assert [c.split(" (")[0].split(" WHERE")[0] for c in table.commands] == [
        "DELETE FROM build_state", "INSERT INTO lineage_work"]
    assert "SELECT ticker, period_start, period_end FROM lineage_work WHERE" in table.commands[0]
    assert table.rows == NIGHTLY
    assert lines == ["🧹 ticker_classification_daily: deleted the build state of 1 orphan piece(s); "
                     "its rows are kept (snapshot)"]


def test_a_query_carrying_the_work_set_fails_the_size_guard():
    # ADR 0127 rule 9: the 0126 rebuild sent about 7,000 pieces as query text.
    from types import SimpleNamespace

    from tests.support.query_size import MAX_QUERY_BYTES, SizeGuard

    sent = []
    guard = SizeGuard(SimpleNamespace(query=lambda *a, **k: sent.append(a), command=lambda *a, **k: sent.append(a)))
    guard.query(f"SELECT ticker FROM lineage_work WHERE {WORK.where()}")
    keys = ", ".join(f"('T{i:04d}', toDate('2024-01-01'))" for i in range(7000))
    with pytest.raises(AssertionError, match=f"over {MAX_QUERY_BYTES}"):
        guard.command(f"DELETE FROM build_state WHERE (ticker, period_start) IN ({keys})")
    with pytest.raises(AssertionError):
        guard.query("SELECT 1 WHERE has({t:Array(String)}, 'A')", {"t": [f"T{i:04d}" for i in range(7000)]})
    assert len(sent) == 1, "an oversized query never reaches ClickHouse"


def test_only_a_querys_own_memory_limit_reads_as_one():
    """The texts ClickHouse 26.5 and 26.6 sent on 2026-12-23, the first as the client reports it."""
    own = ("Received ClickHouse exception, code: 241, server response: Code: 241. DB::Exception: Query memory "
           "limit exceeded: would use 9.64 MiB (attempt to allocate chunk of 5.00 MiB), maximum: 4.77 MiB: "
           "While executing AggregatingTransform. (MEMORY_LIMIT_EXCEEDED)")
    server = ("Code: 241. DB::Exception: (total) memory limit exceeded: would use 988.97 MiB (attempt to allocate "
              "chunk of 512.00 MiB), current RSS: 495.48 MiB, maximum: 667.57 MiB. OvercommitTracker decision: "
              "Query was selected to stop by OvercommitTracker: While executing AggregatingTransform.")
    injected = "Code: 241. DB::Exception: Query memory tracker: fault injected. Would use 9.19 MiB, maximum: 0.00 B"
    assert lineage.is_query_memory_limit(RuntimeError(own)) is True
    assert [lineage.is_query_memory_limit(RuntimeError(text)) for text in (server, injected)] == [False] * 2
    assert lineage.is_query_memory_limit(RuntimeError("Code: 62. DB::Exception: Syntax error")) is False
    # Each of the three is a memory error to the client that waits.
    assert [populate_retry.is_memory_error(RuntimeError(text)) for text in (own, server, injected)] == [True] * 3
    # The retrying client's last word keeps ClickHouse's, so a slice it gave up on can still be cut.
    assert lineage.is_query_memory_limit(populate_retry.RetryFailed(
        f"SELECT still failed on memory after 3 waits. ClickHouse said: {own}")) is True
