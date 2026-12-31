"""The nightly's two populate runs: recent dates first, then history (#1681).

The lineage driver builds the real ``ema_daily`` and ``ema_weekly`` on a private ClickHouse, from
made-up closes for October 2023 to Friday 17 January 2025. AAA closes at 50 every day. SPL closes at
200 until a 2:1 split on 17 January, when its whole history is restated to 100. With constant closes
every expected value is worked out by hand: an EMA of a constant is that constant. Both views
restart a restated ticker from its first bar, so SPL's recent rows are right after the recent run.

As of 2025-01-17 the pieces are 2023 as one year and then one per month. ``ema_weekly`` dates a row
on its week's Monday, so the build of January 2025 also writes the row of 30 December 2024, which
belongs to December's piece. It also reads five sessions ahead, so a new session in January stales
December for every ticker: that piece is older than the recent run's start and waits for history.

A starting point several tests share (the built tables, the split after its recent run, the restated
benchmark, a held run) is prepared once for the module, and each test works on a copy of its own.
"""
from __future__ import annotations

import io
import json
import shutil
import sys
from contextlib import ExitStack, contextmanager, redirect_stdout
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail import lineage, populate, populate_runs
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import discover_transform_specs, parse_transform
from tests.support.clickhouse_server import copy_tables, own_database, private_server
from tests.support.query_size import SizeGuard
from tests.support.ticker_gate import gate_statements, raw_table_ddl

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs the clickhouse binary")

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
EMA_FILES = {"ema_daily": SCHEMA / "212-schema-ema_daily.sql", "ema_weekly": SCHEMA / "213-schema-ema_weekly.sql"}
TODAY = date(2025, 1, 17)
YESTERDAY = date(2025, 1, 16)
SESSIONS = [d for d in (date(2023, 10, 2) + timedelta(days=i) for i in range(474)) if d.weekday() < 5]
#: Every piece, by its first month: 2023 as one year (its first day is 1 January), then the months.
PIECES = ["2023-01"] + [f"2024-{m:02d}" for m in range(1, 13)] + ["2025-01"]
OLDER = PIECES[:-1]
#: What waits for the history run after the split's recent run: 27 pieces.
QUEUED = {("ema_daily", "SPL"): OLDER, ("ema_weekly", "SPL"): OLDER, ("ema_weekly", "AAA"): ["2024-12"]}


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as http_port:
        yield http_port


def _insert_prices(client, ticker: str, close: float, days, stamp: str) -> None:
    client.command(
        "INSERT INTO sep (ticker,date,open,high,low,close,volume,closeadj,closeunadj,lastupdated) VALUES "
        + ",".join(f"('{ticker}','{d}',{close},{close},{close},{close},1000,{close},{close},'{stamp}')" for d in days))


def _insert_sequence(client, days) -> None:
    client.command("INSERT INTO daily_price_sequence (date, trade_day_num) VALUES "
                   + ",".join(f"('{d}',{SESSIONS.index(d) + 1})" for d in days))


@lru_cache(maxsize=None)
def _source_specs(modules: tuple) -> tuple:
    return tuple(discover_transform_specs(modules=list(modules)))


def _work_on(client, folder: Path, patch) -> None:
    """Every populator reads and writes ``client``; the run records and the lock are in ``folder``."""
    patch.setattr(populate.DataPopulator, "_lineage_lock_path", lambda self: folder / "populate.lock")
    patch.setenv("SIGMARAIL_LOG_DIR", str(folder))
    for variable in ("SIGMARAIL_HISTORY_PIECE_LIMIT", "SIGMARAIL_OWNER_APPROVED_REBUILD"):
        patch.delenv(variable, raising=False)
    # A populate parses every schema file about three times. The files do not change here: parse them once.
    patch.setattr(populate, "discover_transform_specs",
                  lambda modules=None: list(_source_specs(tuple(modules or ()))))
    patch.setattr(populate, "get_client", lambda: client)


@pytest.fixture(scope="module")
def prepare(port, tmp_path_factory):
    """``prepare(name, source)``: build a starting point in the block. Its settings end with the block;
    its database, a copy of ``source`` when given, stays for the module."""
    with ExitStack() as databases:
        @contextmanager
        def prepared(name: str, source: str | None = None):
            client = databases.enter_context(own_database(port, name))
            if source:
                copy_tables(port, source, name)
            folder = tmp_path_factory.mktemp(name)
            with pytest.MonkeyPatch.context() as patch:
                _work_on(client, folder, patch)
                yield client, folder, patch

        yield prepared


@pytest.fixture
def copy_of(port, tmp_path, monkeypatch):
    """``copy_of(source)``: a client on the test's own copy of a starting point."""
    name = f"recent_{tmp_path.name.replace('-', '_')}"[:60]
    with own_database(port, name) as client:
        def copied(source: str):
            copy_tables(port, source, name)
            _work_on(client, tmp_path, monkeypatch)
            return client

        yield copied


@pytest.fixture(scope="module")
def built(prepare):
    """The database with both tables built through 16 January, everything current."""
    with prepare("built") as (client, _, _):
        statements = [raw_table_ddl(t).strip().rstrip(";") for t in ("tickers", "sep", "sfp")]
        statements += [s.strip().rstrip(";") for s in gate_statements(admit_all=True)]
        statements += split_sql_statements((SCHEMA / "06-schema-daily_price-sequence.sql").read_text())[:1]
        for name in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
            statements += split_sql_statements((SCHEMA / name).read_text())
        for path in EMA_FILES.values():
            statements += split_sql_statements(path.read_text())
        for statement in statements:
            client.command(statement)
        client.command("INSERT INTO tickers (`table`,permaticker,ticker,lastupdated) VALUES "
                       "('SEP','1','AAA',now()),('SEP','2','SPL',now())")
        _insert_sequence(client, SESSIONS[:-1])
        _insert_prices(client, "AAA", 50, SESSIONS[:-1], "2025-01-16 18:00:00")
        _insert_prices(client, "SPL", 200, SESSIONS[:-1], "2025-01-16 18:00:00")
        _populate(client)
        assert _stale(client) == {}
    return "built"


@pytest.fixture
def db(copy_of, built):
    """A copy of ``built``."""
    return copy_of(built)


def _populator(client, views=None):
    """A populator whose schedule is ``views`` ({table: CREATE VIEW}), or the two EMA tables."""
    specs = {}
    for target, path in EMA_FILES.items():
        statement = next(s for s in split_sql_statements(path.read_text()) if "CREATE VIEW" in s)
        specs[target] = parse_transform(statement, path=path)
    if views:
        specs = {target: specs[target] if ddl is None else parse_transform(ddl) for target, ddl in views.items()}
    pop = populate.DataPopulator()
    pop.client = SizeGuard(client)  # ADR 0127 rule 9: no query grows with the work
    pop._refresh_client = lambda: None
    pop._refresh_screens = lambda: None
    pop._check_ticker_gate = lambda **run: None
    pop._lineage_today = TODAY
    pop.allowed_transform_targets = set(specs)
    pop._get_all_derived_tables = lambda: list(specs)
    pop._view_bodies = lambda: {f"xform_{target}": spec.body for target, spec in specs.items()}
    pop._register_scheduled_views = lambda specs: None
    return pop


def _populate(client, views=None, **options) -> populate.DataPopulator:
    pop = _populator(client, views)
    pop.populate_metrics(end_date=str(TODAY), lineage=True, **options)
    return pop


def _stale(client, views=None) -> dict:
    """{(table, ticker): the first months of its stale pieces}."""
    pop = _populator(client, views)
    pop.fingerprint_sources(today=TODAY)
    specs = pop._get_transform_specs(None)
    driver = lineage.Driver(pop, specs, specs, TODAY, TODAY, bodies=pop._view_bodies(), log=lambda line: None)
    found: dict = {}
    for node in driver.nodes:
        for ticker, start, _, _, _ in lineage.query_staleness(client, node, driver._inputs(node)):
            found.setdefault((node.target, ticker), []).append(f"{start:%Y-%m}")
    return {key: sorted(months) for key, months in found.items()}


def _rows(client, table: str, ticker: str, columns: str, since: date = date(2023, 1, 1)) -> list:
    return client.query(
        f"SELECT date, {columns} FROM {table} FINAL WHERE ticker = '{ticker}' AND date >= '{since}' ORDER BY date"
    ).result_rows


def _split_today(client) -> None:
    """17 January arrives: AAA trades on, and SPL's whole history is restated to half."""
    _insert_sequence(client, [TODAY])
    _insert_prices(client, "AAA", 50, [TODAY], "2025-01-17 18:00:00")
    _insert_prices(client, "SPL", 100, SESSIONS, "2025-01-17 18:00:00")


@pytest.fixture(scope="module")
def split_and_recent(prepare, built):
    """``built`` after the split of 17 January and its recent run, and what the run printed."""
    with prepare("split_and_recent", built) as (client, _, _):
        _split_today(client)
        assert _stale(client)[("ema_daily", "SPL")] == PIECES
        with redirect_stdout(io.StringIO()) as out:
            _populate(client, recent=True)
    return "split_and_recent", out.getvalue()


@pytest.fixture
def split_db(copy_of, split_and_recent):
    """A copy of ``split_and_recent``."""
    return copy_of(split_and_recent[0])


def test_the_recent_run_writes_a_split_tickers_recent_rows_and_leaves_its_history_queued(
        split_db, split_and_recent):
    db, out = split_db, split_and_recent[1]
    # The latest closed week stored was Monday 6 January, so ema_weekly's first incomplete session is the 7th.
    assert "Recent run: stale pieces from 2025-01-06 on" in out
    assert _rows(db, "ema_daily", "AAA", "close, ema21d", TODAY) == [(TODAY, 50.0, pytest.approx(50.0))]
    assert _rows(db, "ema_daily", "SPL", "close, ema21d, ema50d", date(2025, 1, 1)) == [
        (d, 100.0, pytest.approx(100.0), pytest.approx(100.0)) for d in SESSIONS if d.year == 2025]
    assert _rows(db, "ema_weekly", "SPL", "close, ema12w", date(2025, 1, 1)) == [
        (d, 100.0, pytest.approx(100.0)) for d in (date(2025, 1, 6), date(2025, 1, 13))]
    # No older piece is hidden, December's weekly one included though January's build wrote its last
    # week, and no recent piece is queued again.
    assert _stale(db) == QUEUED


def test_a_history_run_at_the_limit_equals_a_full_recompute_and_leaves_other_tickers_alone(split_db, monkeypatch):
    db = split_db
    builds = _rows(db, "ema_daily", "AAA", "build_id")
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", "27")  # as many as are queued

    _populate(db, history=True)

    assert _stale(db) == {}
    assert _rows(db, "ema_daily", "AAA", "build_id") == builds
    daily = _rows(db, "ema_daily", "SPL", "close, ema21d, ema50d")
    assert [row[:2] for row in daily] == [(d, 100.0) for d in SESSIONS]
    assert [row[2] for row in daily] == [None] * 20 + [pytest.approx(100.0)] * (len(SESSIONS) - 20)
    assert [row[3] for row in daily] == [None] * 49 + [pytest.approx(100.0)] * (len(SESSIONS) - 49)
    weekly = _rows(db, "ema_weekly", "SPL", "close, ema12w, ema20w, ema26w")
    mondays = [d for d in SESSIONS if d.weekday() == 0]
    assert [row[:2] for row in weekly] == [(d, 100.0) for d in mondays]
    for column, weeks in ((2, 12), (3, 20), (4, 26)):
        assert [row[column] for row in weekly] == (
            [None] * (weeks - 1) + [pytest.approx(100.0)] * (len(mondays) - weeks + 1))


def test_a_piece_never_built_stays_queued_when_a_later_build_writes_into_it(db):
    _split_today(db)
    db.command("ALTER TABLE build_state DELETE WHERE `table` = 'ema_weekly' AND ticker = 'SPL' "
               "AND period_start < '2025-01-01'", settings={"mutations_sync": 2})

    _populate(db, recent=True)

    assert _stale(db) == QUEUED


def test_an_empty_table_is_named_and_only_its_recent_pieces_are_built(db, capsys):
    _insert_sequence(db, [TODAY])
    for ticker, close in (("AAA", 50), ("SPL", 200)):
        _insert_prices(db, ticker, close, [TODAY], "2025-01-17 18:00:00")
    db.command("TRUNCATE TABLE ema_weekly")
    db.command("ALTER TABLE build_state DELETE WHERE `table` = 'ema_weekly'", settings={"mutations_sync": 2})
    capsys.readouterr()

    _populate(db, recent=True)

    out = capsys.readouterr().out
    # 30 December is the 15th session back from 17 January.
    assert "No complete session since 2024-12-30 or earlier in: ema_weekly." in out
    # ema_daily lacks only the 17th: the empty table does not move the start.
    assert "Recent run: stale pieces from 2025-01-13 on" in out
    assert _rows(db, "ema_weekly", "AAA", "close", date(2025, 1, 1)) == [
        (date(2025, 1, 6), 50.0), (date(2025, 1, 13), 50.0)]
    assert _stale(db) == {("ema_weekly", "AAA"): OLDER, ("ema_weekly", "SPL"): OLDER}


def test_a_history_run_over_the_limit_rebuilds_nothing_without_the_owners_reason(split_db, monkeypatch, capsys):
    db = split_db
    before = _rows(db, "ema_daily", "SPL", "close, build_id")
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", "26")
    monkeypatch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", "  ")
    capsys.readouterr()

    with pytest.raises(populate.HistoryNeedsApproval, match="27 pieces are stale, over the limit of 26"):
        _populate(db, history=True)

    assert "History run: 27 stale: input 27 (sep 27) (limit 26 pieces)" in capsys.readouterr().out
    assert _rows(db, "ema_daily", "SPL", "close, build_id") == before
    assert _stale(db) == QUEUED

    monkeypatch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", "the split of SPL")
    _populate(db, history=True)
    assert "Rebuild approved by the owner: the split of SPL" in capsys.readouterr().out
    assert _stale(db) == {}


# --- the ticker gate check, on a ticker newly held out ---------------------------------------------

def _hold_out_spl(client) -> None:
    """17 January arrives, and SPL loses its price-list entry (ADR 0135 rule 4)."""
    _insert_sequence(client, [TODAY])
    for ticker, close in (("AAA", 50), ("SPL", 200)):
        _insert_prices(client, ticker, close, [TODAY], "2025-01-17 18:00:00")
    client.command("ALTER TABLE tickers DELETE WHERE ticker = 'SPL'", settings={"mutations_sync": 2})


def _gated_populate(client, monkeypatch, **options) -> list:
    """A populate that runs the real gate check; the screens it refreshed."""
    pop = _populator(client)
    del pop._check_ticker_gate
    refreshed: list = []
    pop._refresh_screens = lambda: refreshed.append(True)
    pop.populate_metrics(end_date=str(TODAY), lineage=True, **options)
    return refreshed


def _last_day(client, table: str, ticker: str):
    days = [row[0] for row in _rows(client, table, ticker, "close")]
    return days[-1] if days else None


def test_the_recent_run_passes_with_a_held_out_tickers_older_rows_and_the_history_run_removes_them(
        db, monkeypatch, capsys):
    _hold_out_spl(db)

    assert _gated_populate(db, monkeypatch, recent=True) == [True]

    assert "2 derived tables hold rows the gate excludes: ema_daily (1 held-out ticker" in capsys.readouterr().out
    assert _last_day(db, "ema_daily", "AAA") == TODAY
    assert _last_day(db, "ema_daily", "SPL") == date(2024, 12, 31)

    assert _gated_populate(db, monkeypatch, history=True) == [True]
    assert _last_day(db, "ema_daily", "SPL") is None
    assert _last_day(db, "ema_weekly", "SPL") is None

    # A history run fails on a row it leaves behind: no state records this one, so nothing is stale.
    db.command("INSERT INTO ema_daily (ticker, date, close) VALUES ('SPL', '2024-06-03', 200)")
    with pytest.raises(RuntimeError, match=r"1 derived table holds rows the gate excludes: ema_daily \(1 held-out"):
        _gated_populate(db, monkeypatch, history=True)


@pytest.mark.parametrize("limits, last", [
    ({"start_date": "2025-01-17"}, date(2024, 12, 31)),  # January's whole piece is rebuilt, without SPL
    ({"force_refresh": True, "tickers": ["AAA"]}, date(2025, 1, 16)),  # SPL is not touched
])
def test_a_manual_run_limited_by_date_or_ticker_passes_with_a_held_out_tickers_rows(db, monkeypatch, limits, last):
    _hold_out_spl(db)
    assert _gated_populate(db, monkeypatch, **limits) == [True]
    assert _last_day(db, "ema_daily", "AAA") == TODAY
    assert _last_day(db, "ema_daily", "SPL") == last


# --- the limit while the history run goes on -------------------------------------------------------

def _view(target: str, order: int, source: str, column: str, select: str, **config) -> str:
    comment = json.dumps({"order": order, "target": target, "sources": [source], "chunk_size": "12m", "grain": "ticker",
                          "lookback": 0, "lookahead_sessions": 0, "benchmarks": [], "reads": {source: [column]},
                          **config})
    return (f"CREATE VIEW xform_{target} COMMENT '{comment}' AS {select} "
            "BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})")


#: Made-up tables: a copy of the closes, then each close over AAA's on the date, so one rebuilt AAA
#: piece of the copy stales that month for every ticker.
BENCHMARK_VIEWS = {
    "copied": _view("copied", 1, "sep", "close",
                    "SELECT ticker, date, toFloat64(assumeNotNull(close)) AS value, now() AS lastupdated "
                    "FROM sep FINAL WHERE date"),
    "relative": _view("relative", 2, "copied", "value",
                      "SELECT c.ticker AS ticker, c.date AS date, c.value / b.value AS value, "
                      "now() AS lastupdated FROM copied AS c FINAL "
                      "INNER JOIN (SELECT date, value FROM copied FINAL WHERE ticker = 'AAA') AS b "
                      "ON b.date = c.date WHERE c.date", benchmarks=["AAA"]),
}
#: The real ema_daily, and a made-up table with one piece a date that reads it.
CARRIED_VIEWS = {
    "ema_daily": None,
    "ema_dates": _view("ema_dates", 2, "ema_daily", "close",
                       "SELECT date, sum(close) AS value, now() AS lastupdated "
                       "FROM ema_daily FINAL GROUP BY date HAVING date", grain="date"),
}


def _add_tables(client, views) -> None:
    """Create the made-up tables and views of ``views`` and build them."""
    for target, ddl in views.items():
        if ddl:
            ticker = "" if '"grain": "date"' in ddl else "ticker String, "
            client.command(f"CREATE TABLE {target} ({ticker}date Date, value Float64, "
                           "lastupdated DateTime DEFAULT now(), build_id UInt64 DEFAULT 0) "
                           f"ENGINE = ReplacingMergeTree(lastupdated) ORDER BY ({'ticker, ' if ticker else ''}date)")
            client.command(ddl)
    _populate(client, views)
    assert _stale(client, views) == {}


def _restate(client, ticker: str, close: float, start: date, end: date) -> None:
    _insert_prices(client, ticker, close, [d for d in SESSIONS if start <= d <= end], "2025-01-17 18:00:00")


def _pieces(pop) -> dict:
    return {record["target"]: record["pieces"] for record in pop.run_transforms}


def _values(client, table: str, ticker: str, month: str) -> set:
    return {row[0] for row in client.query(
        f"SELECT value FROM {table} FINAL WHERE ticker = '{ticker}' AND formatDateTime(date, '%Y-%m') = '{month}'"
    ).result_rows}


#: Made-up daily_metrics, and a screener projection that drops SPL's row of the latest session.
UNCOVERED_VIEWS = {
    "daily_metrics": BENCHMARK_VIEWS["copied"].replace("xform_copied", "xform_daily_metrics").replace(
        '"target": "copied"', '"target": "daily_metrics"'),
    "screener_price_tech_daily": _view(
        "screener_price_tech_daily", 2, "daily_metrics", "value",
        "SELECT ticker, date, value, now() AS lastupdated FROM daily_metrics FINAL "
        "WHERE NOT (ticker = 'SPL' AND date = '2025-01-17') AND date"),
}


def test_the_recent_run_still_fails_when_the_latest_session_is_not_covered(db, monkeypatch):
    _add_tables(db, UNCOVERED_VIEWS)
    _split_today(db)
    pop = _populator(db, UNCOVERED_VIEWS)
    with pytest.raises(RuntimeError, match="missing_tickers=1, extra_tickers=0"):
        pop.populate_metrics(end_date=str(TODAY), lineage=True, recent=True)


@pytest.fixture(scope="module")
def benchmark_built(prepare, built):
    """``built`` with the tables of ``BENCHMARK_VIEWS``, everything current."""
    with prepare("benchmark_built", built) as (client, _, _):
        _add_tables(client, BENCHMARK_VIEWS)
    return "benchmark_built"


@pytest.fixture(scope="module")
def benchmark_restated(prepare, benchmark_built):
    """AAA's closes of November and December 2024 are restated from 50 to 40: 2 stale pieces, which
    stale 4 of ``relative`` (2 months for each of 2 tickers)."""
    with prepare("benchmark_restated", benchmark_built) as (client, _, _):
        _restate(client, "AAA", 40, date(2024, 11, 1), date(2024, 12, 31))
        assert _stale(client, BENCHMARK_VIEWS) == {("copied", "AAA"): ["2024-11", "2024-12"]}
    return "benchmark_restated"


@pytest.fixture
def benchmark_db(copy_of, benchmark_restated):
    """A copy of ``benchmark_restated``."""
    return copy_of(benchmark_restated)


def test_a_small_change_whose_cascade_passes_the_limit_stops_the_run_partway(benchmark_db, monkeypatch, tmp_path,
                                                                             capsys):
    db = benchmark_db
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", "5")
    monkeypatch.setenv("SIGMARAIL_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("SIGMARAIL_SKIP_SCHEMA", "1")
    monkeypatch.setattr(populate, "process_shared_args", lambda args: None)
    pop = _populator(db, BENCHMARK_VIEWS)
    refreshed = []
    pop._refresh_screens = lambda: refreshed.append(True)
    monkeypatch.setattr(populate, "DataPopulator", lambda *args, **kwargs: pop)
    monkeypatch.setattr(sys, "argv", ["sigmarail-populate", "--metrics", "all", "--history", "--lineage"])

    assert populate.main() == 76

    held = ("The history rebuild stopped at relative: it has rebuilt or deleted 2 pieces, and the 4 pieces now "
            "stale there would take it over the limit of 5.")
    out = capsys.readouterr().out
    assert "History run: 2 stale: input 2 (sep 2) (limit 5 pieces)" in out
    assert held in out
    start, line = [json.loads(text) for text in (tmp_path / "populate-runs.jsonl").read_text().splitlines()]
    assert (start["outcome"], start["build_id"], start["ended"]) == ("started", pop.build_id, None)
    assert (line["outcome"], line["exit_code"]) == ("held", 76)
    assert line["error"].startswith(held)
    assert [(t["target"], t["pieces"], t["failed"]) for t in line["transforms"]] == [
        ("copied", 2, False), ("relative", 0, False)]
    assert refreshed == [True]
    # The copy is finished and current; the table after it is untouched and waits.
    assert _values(db, "copied", "AAA", "2024-12") == {40.0}
    assert _values(db, "relative", "SPL", "2024-12") == {4.0}
    waiting = ["2024-11", "2024-12"]
    assert _stale(db, BENCHMARK_VIEWS) == {("relative", "AAA"): waiting, ("relative", "SPL"): waiting}

    monkeypatch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", "AAA was restated")
    assert _pieces(_populate(db, BENCHMARK_VIEWS, history=True)) == {"copied": 0, "relative": 4}
    assert _values(db, "relative", "SPL", "2024-12") == {5.0}
    assert _stale(db, BENCHMARK_VIEWS) == {}


@pytest.mark.parametrize("limit, reason, approvals", [("6", "", 0), ("1", "AAA was restated", 1)])
def test_a_cascade_within_the_limit_or_approved_runs_to_the_end(benchmark_db, monkeypatch, capsys, limit, reason,
                                                                approvals):
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", limit)
    monkeypatch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", reason)

    assert _pieces(_populate(benchmark_db, BENCHMARK_VIEWS, history=True)) == {"copied": 2, "relative": 4}

    assert capsys.readouterr().out.count("Rebuild approved by the owner: AAA was restated") == approvals
    assert _stale(benchmark_db, BENCHMARK_VIEWS) == {}


# --- a held rebuild stays held ---------------------------------------------------------------------

def _nightly(client, patch):
    """``run(*argv, limit=, reason=)``: the real ``main()`` on ``client``, which holds the benchmark
    tables. Returns its exit code and the pieces it rebuilt."""
    patch.setenv("SIGMARAIL_SKIP_SCHEMA", "1")
    patch.setattr(populate, "process_shared_args", lambda args: None)

    def run(*argv, limit="", reason=""):
        pop = _populator(client, BENCHMARK_VIEWS)
        patch.setattr(populate, "DataPopulator", lambda *args, **kwargs: pop)
        patch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", limit)
        patch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", reason)
        patch.setattr(sys, "argv", ["sigmarail-populate", "--metrics", "all", "--lineage",
                                    *(argv or ("--history",))])
        return populate.main(), _pieces(pop)

    return run


@pytest.fixture(scope="module")
def held(prepare, benchmark_restated):
    """``benchmark_restated`` after a held run, 2 stale pieces against a limit of 1, and the run records."""
    with prepare("held", benchmark_restated) as (client, folder, patch):
        assert _nightly(client, patch)(limit="1") == (76, {})
    return "held", (folder / populate_runs.FILE_NAME).read_text()


@pytest.fixture
def held_db(copy_of, held, tmp_path):
    """A copy of ``held``, its run records in ``tmp_path``."""
    source, records = held
    (tmp_path / populate_runs.FILE_NAME).write_text(records)
    return copy_of(source)


@pytest.fixture
def nightly(held_db, monkeypatch):
    """``_nightly`` on ``held_db``: every run here follows a held one."""
    return _nightly(held_db, monkeypatch)


def _outcomes(logs) -> list:
    return [json.loads(line)["outcome"] for line in (logs / "populate-runs.jsonl").read_text().splitlines()]


def test_a_held_rebuild_does_not_start_the_next_night_however_small(held_db, nightly, tmp_path, capsys):
    assert nightly() == (76, {})  # 2 stale pieces, against the default limit of 100,000

    assert ("The history rebuild is held: an earlier history run was held, and no approved one has completed "
            "since. 2 pieces are stale.") in capsys.readouterr().out
    assert _outcomes(tmp_path) == ["held", "held"]
    assert _values(held_db, "copied", "AAA", "2024-12") == {50.0}


def test_an_approved_run_that_completes_clears_the_hold(held_db, nightly, tmp_path):
    assert nightly(reason="AAA was restated") == (0, {"copied": 2, "relative": 4})

    _restate(held_db, "AAA", 25, date(2024, 12, 1), date(2024, 12, 31))
    assert nightly() == (0, {"copied": 1, "relative": 2})
    assert _outcomes(tmp_path) == ["held", "started", "completed", "started", "completed"]


def test_an_approved_run_that_fails_partway_leaves_the_hold(held_db, nightly, tmp_path):
    # AAA at 40 makes SPL's ratio 5, which the table refuses: the copy is rebuilt, then the run fails.
    held_db.command("ALTER TABLE relative ADD CONSTRAINT below CHECK value < 4.5")
    assert nightly(reason="AAA was restated")[0] == 1
    held_db.command("ALTER TABLE relative DROP CONSTRAINT below")
    assert _values(held_db, "copied", "AAA", "2024-12") == {40.0}

    assert nightly() == (76, {})

    assert _values(held_db, "relative", "SPL", "2024-12") == {4.0}
    assert _outcomes(tmp_path) == ["held", "started", "failed", "held"]
    assert nightly(reason="AAA was restated") == (0, {"copied": 0, "relative": 4})


def test_with_nothing_stale_a_held_run_completes_and_clears_the_hold(held_db, nightly, tmp_path):
    # A manual run is not a history run: the hold does not stop it, and it rebuilds what was stale.
    assert nightly("--start-date", "2024-11-01")[0] == 0
    assert _stale(held_db, BENCHMARK_VIEWS) == {}

    assert nightly() == (0, {"copied": 0, "relative": 0})

    _restate(held_db, "AAA", 25, date(2024, 12, 1), date(2024, 12, 31))
    assert nightly() == (0, {"copied": 1, "relative": 2})
    assert _outcomes(tmp_path) == ["held", "completed", "started", "completed", "started", "completed"]


def test_the_recent_run_ignores_the_hold_and_does_not_clear_it(held_db, nightly, tmp_path):
    _restate(held_db, "AAA", 25, date(2025, 1, 1), YESTERDAY)

    assert nightly("--recent") == (0, {"copied": 1, "relative": 2})
    assert nightly() == (76, {})
    assert _outcomes(tmp_path) == ["held", "completed", "held"]


def test_a_history_run_is_refused_when_the_records_cannot_be_read(held_db, nightly, tmp_path, capsys):
    (tmp_path / "populate-runs.jsonl").write_text('{"outcome": "comp\n')

    assert nightly() == (76, {})

    assert ("The history rebuild is held: populate-runs.jsonl, which records whether an earlier run was held, "
            "cannot be used (line 1 is not a record") in capsys.readouterr().out
    assert _values(held_db, "copied", "AAA", "2024-12") == {50.0}


def test_an_approved_run_of_some_tables_leaves_the_hold(held_db, nightly, tmp_path):
    assert nightly("--history", "--metrics", "copied", reason="AAA was restated") == (0, {"copied": 2})

    assert nightly() == (76, {})

    assert _outcomes(tmp_path) == ["held", "started", "completed", "held"]
    assert _values(held_db, "relative", "SPL", "2024-12") == {4.0}


def test_the_hold_is_recorded_under_the_lock_and_before_the_screens(benchmark_db, monkeypatch, tmp_path):
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", "5")
    pop = _populator(benchmark_db, BENCHMARK_VIEWS)
    append, seen = populate_runs.append, []

    def watched(record, log_dir=None):
        written = append(record, log_dir)
        with pytest.raises(lineage.PopulateLockHeld):
            with lineage.populate_lock(tmp_path / "populate.lock"):
                pass
        seen.append(_outcomes(tmp_path)[-1])
        return written

    monkeypatch.setattr(populate_runs, "append", watched)
    pop._refresh_screens = lambda: seen.append("screens")

    with pytest.raises(populate.HistoryNeedsApproval):
        pop.populate_metrics(end_date=str(TODAY), lineage=True, history=True)

    assert seen == ["started", "held", "screens"]


def test_a_hold_that_cannot_be_recorded_ends_the_run_as_failed(held_db, nightly, monkeypatch, capsys):
    append = populate_runs.append

    def no_room_for_a_hold(record, log_dir=None):
        record = record()
        return False if record["outcome"] == "held" else append(record, log_dir)

    monkeypatch.setattr(populate_runs, "append", no_room_for_a_hold)

    assert nightly(limit="1") == (1, {})
    assert "The hold could not be recorded in populate-runs.jsonl" in capsys.readouterr().out


# --- runs that do not complete count towards the limit ---------------------------------------------

@pytest.fixture
def unheld(nightly, tmp_path):
    """``nightly`` with the hold of its first run gone from the records."""
    (tmp_path / "populate-runs.jsonl").unlink()
    return nightly


def _kill_at_relative(monkeypatch) -> None:
    """The process dies when ``relative`` is next: KeyboardInterrupt skips ``main``'s last record."""
    run_node = lineage.Driver._run_node

    def killed(self, node, *args):
        if node.target == "relative":
            raise KeyboardInterrupt
        return run_node(self, node, *args)

    monkeypatch.setattr(lineage.Driver, "_run_node", killed)


def test_what_a_killed_run_rebuilt_counts_towards_the_next_runs_limit(held_db, unheld, monkeypatch, tmp_path,
                                                                       capsys):
    with monkeypatch.context() as patch:
        _kill_at_relative(patch)
        with pytest.raises(KeyboardInterrupt):
            unheld(limit="5")
    assert _values(held_db, "copied", "AAA", "2024-12") == {40.0}

    # 2 pieces rebuilt by the killed run and 4 stale now: 6, over 5.
    assert unheld(limit="5") == (76, {})

    assert ("The history rebuild was not started: 4 pieces are stale, and history runs without approval have rebuilt "
            "or deleted 2 since the last complete one, over the limit of 5.") in capsys.readouterr().out
    assert _outcomes(tmp_path) == ["started", "held"]
    assert _values(held_db, "relative", "SPL", "2024-12") == {4.0}


def test_a_small_night_that_did_not_finish_runs_again_the_next_night(held_db, unheld, monkeypatch, tmp_path):
    with monkeypatch.context() as patch:
        _kill_at_relative(patch)
        with pytest.raises(KeyboardInterrupt):
            unheld(limit="6")

    assert unheld(limit="6") == (0, {"copied": 0, "relative": 4})

    # That run completed, so the count starts again: 1 and its 2 readers are within a limit of 3.
    _restate(held_db, "AAA", 25, date(2024, 12, 1), date(2024, 12, 31))
    assert unheld(limit="3") == (0, {"copied": 1, "relative": 2})
    assert _outcomes(tmp_path) == ["started", "started", "completed", "started", "completed"]


def test_a_history_run_whose_start_cannot_be_recorded_rebuilds_nothing(held_db, unheld, monkeypatch, capsys):
    monkeypatch.setattr(populate_runs, "append", lambda record, log_dir=None: False)

    assert unheld() == (1, {})
    assert "its start could not be recorded in populate-runs.jsonl" in capsys.readouterr().out
    assert _values(held_db, "copied", "AAA", "2024-12") == {50.0}


def test_deleted_pieces_count_towards_the_limit(copy_of, benchmark_built, monkeypatch, tmp_path):
    db = copy_of(benchmark_built)
    db.command("DELETE FROM sep WHERE ticker = 'SPL' AND date < '2024-01-01'")
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", "1")

    with pytest.raises(populate.HistoryNeedsApproval, match="stopped at relative: it has rebuilt or deleted 1 pieces"):
        _populate(db, BENCHMARK_VIEWS, history=True)
    start, _ = [json.loads(line) for line in (tmp_path / "populate-runs.jsonl").read_text().splitlines()]
    assert lineage.done_count(db, [start["build_id"]]) == 1

    assert _values(db, "copied", "SPL", "2023-12") == set()
    assert _values(db, "relative", "SPL", "2023-12") == {4.0}
    assert _stale(db, BENCHMARK_VIEWS) == {("relative", "SPL"): ["2023-01"]}


def test_a_cascade_through_a_tables_own_rows_stops_before_the_round_that_passes_the_limit(db, monkeypatch):
    """SPL's closes of 2023 are restated from 200 to 100. ema_daily reads 60 sessions back (94 days),
    so the pieces of 2023 and January to April 2024 are stale; then each later month in turn."""
    _add_tables(db, CARRIED_VIEWS)
    _restate(db, "SPL", 100, date(2023, 10, 2), date(2023, 12, 31))
    assert _stale(db, CARRIED_VIEWS) == {("ema_daily", "SPL"): PIECES[:5]}
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", "7")

    with pytest.raises(populate.HistoryNeedsApproval,
                       match="stopped at ema_daily: it has rebuilt or deleted 7 pieces, and the 1 pieces now stale"):
        _populate(db, CARRIED_VIEWS, history=True)

    # May and June were carried forward; July waits, and no later month is reached yet.
    stale = _stale(db, CARRIED_VIEWS)
    assert stale[("ema_daily", "SPL")] == ["2024-07"]
    # Every date of the finished rows has its state, so the table that reads by date sees them.
    dates = db.query("SELECT period_start FROM build_state FINAL WHERE `table` = 'ema_daily' AND kind = 'date' "
                     "ORDER BY period_start").result_rows
    assert [row[0] for row in dates] == SESSIONS[:-1]
    # ema_dates sums the closes, which changed in 2023 alone.
    assert set(stale) == {("ema_daily", "SPL"), ("ema_dates", "")}
    assert {month[:4] for month in stale[("ema_dates", "")]} == {"2023"}

    monkeypatch.setenv("SIGMARAIL_OWNER_APPROVED_REBUILD", "SPL was restated")
    _populate(db, CARRIED_VIEWS, history=True)
    assert _stale(db, CARRIED_VIEWS) == {}


# --- a manual run keeps to its dates ---------------------------------------------------------------

@pytest.fixture
def restated_2023(db):
    """SPL's closes of 2023 are restated from 200 to 100. ema_daily reads 60 sessions back (94 days)."""
    _restate(db, "SPL", 100, date(2023, 10, 2), date(2023, 12, 31))
    assert _stale(db)[("ema_daily", "SPL")] == PIECES[:5]
    return db


def test_a_manual_run_leaves_the_stale_pieces_before_its_start_date(restated_2023):
    db = restated_2023
    weekly = [piece for piece in _stale(db)[("ema_weekly", "SPL")] if piece < "2024-10"]
    before = _rows(db, "ema_daily", "SPL", "close, build_id")

    pop = _populate(db, start_date="2024-10-01")

    # October 2024 to January 2025 is 4 pieces for each of 2 tickers, in each table.
    assert _pieces(pop) == {"ema_daily": 8, "ema_weekly": 8}
    after = _rows(db, "ema_daily", "SPL", "close, build_id")
    october = sum(d < date(2024, 10, 1) for d in SESSIONS)
    assert after[:october] == before[:october]
    assert {row[2] for row in after[october:]} == {pop.build_id}
    assert _stale(db) == {("ema_daily", "SPL"): PIECES[:5], ("ema_weekly", "SPL"): weekly}


def test_a_manual_run_of_a_ticker_without_dates_rebuilds_its_whole_history(restated_2023):
    pop = _populate(restated_2023, force_refresh=True, tickers=["SPL"])

    assert _pieces(pop) == {"ema_daily": len(PIECES), "ema_weekly": len(PIECES)}
    assert _stale(restated_2023) == {}
    assert _rows(restated_2023, "ema_daily", "SPL", "close")[0] == (date(2023, 10, 2), 100.0)


# --- where a recent run starts --------------------------------------------------------------------

@pytest.fixture
def calendar(port, tmp_path):
    """``sep`` with the weekdays of 2 December 2024 to 17 January 2025, one date table and one ticker table."""
    with own_database(port, f"start_{tmp_path.name.replace('-', '_')}"[:60]) as client:
        client.command("CREATE TABLE sep (ticker String, date Date) ENGINE = MergeTree ORDER BY date")
        client.command("CREATE TABLE by_ticker (ticker String, date Date) ENGINE = MergeTree ORDER BY date")
        for statement in split_sql_statements((SCHEMA / "211-schema-build_state.sql").read_text()):
            client.command(statement)
        client.insert("sep", [["AAA", d] for d in SESSIONS if d >= date(2024, 12, 2)], column_names=["ticker", "date"])
        yield client


NODES = [SimpleNamespace(target="by_date", kind="date", date_column="date"),
         SimpleNamespace(target="by_ticker", kind="ticker_period", date_column="date"),
         SimpleNamespace(target="one_piece", kind="table", date_column=None)]


def _start(client, *, date_pieces, latest_row):
    client.insert("build_state", [["by_date", "date", "", d, d] for d in date_pieces],
                  column_names=["table", "kind", "ticker", "period_start", "period_end"])
    if latest_row:
        client.insert("by_ticker", [["AAA", latest_row]], column_names=["ticker", "date"])
    lines: list = []
    return lineage.recent_start(client, NODES, lines.append), lines


DECEMBER_ON = [d for d in SESSIONS if d >= date(2024, 12, 2)]


@pytest.mark.parametrize("missing, latest_row, start", [
    ([TODAY], YESTERDAY, date(2025, 1, 13)),                    # the ordinary night
    ([date(2025, 1, 8), TODAY], YESTERDAY, date(2025, 1, 6)),   # a hole in a date table's recent sessions
    ([TODAY], date(2025, 1, 3), date(2025, 1, 6)),              # the ticker table stops a week earlier
    ([], TODAY, date(2025, 1, 13)),                             # everything complete: the latest week
])
def test_the_start_is_the_monday_of_the_first_session_some_table_lacks(calendar, missing, latest_row, start):
    assert _start(calendar, date_pieces=[d for d in DECEMBER_ON if d not in missing],
                  latest_row=latest_row) == (start, [])


def test_a_table_far_behind_is_reported_and_does_not_set_the_start(calendar):
    start, lines = _start(calendar, date_pieces=DECEMBER_ON[:-1], latest_row=date(2024, 12, 6))

    assert start == date(2025, 1, 13)
    # 30 December is the 15th session back from 17 January.
    assert lines == ["🧭 No complete session since 2024-12-30 or earlier in: by_ticker. This run builds only their "
                     "recent pieces; the older ones wait for the history run."]


def test_with_every_table_empty_the_run_covers_only_the_recent_window(calendar):
    start, lines = _start(calendar, date_pieces=[], latest_row=None)

    assert start == date(2024, 12, 30)
    assert len(lines) == 1 and "in: by_date, by_ticker." in lines[0]


def test_without_prices_there_is_no_start(calendar):
    calendar.command("TRUNCATE TABLE sep")
    with pytest.raises(RuntimeError, match="sep has no rows"):
        lineage.recent_start(calendar, NODES, lambda line: None)
