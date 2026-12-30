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
"""
from __future__ import annotations

import shutil
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail import lineage, populate
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import parse_transform
from tests.support.clickhouse_server import own_database, private_server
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


@pytest.fixture
def db(port, tmp_path, monkeypatch):
    """Both tables built through 16 January, everything current."""
    monkeypatch.setattr(populate.DataPopulator, "_lineage_lock_path", lambda self: tmp_path / "populate.lock")
    for name in ("SIGMARAIL_HISTORY_PIECE_LIMIT", "SIGMARAIL_OWNER_APPROVED_REBUILD"):
        monkeypatch.delenv(name, raising=False)
    with own_database(port, f"recent_{tmp_path.name.replace('-', '_')}"[:60]) as client:
        monkeypatch.setattr(populate, "get_client", lambda: client)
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
        yield client


def _populator(client):
    specs = {}
    for target, path in EMA_FILES.items():
        statement = next(s for s in split_sql_statements(path.read_text()) if "CREATE VIEW" in s)
        specs[target] = parse_transform(statement, path=path)
    pop = populate.DataPopulator()
    pop.client = SizeGuard(client)  # ADR 0127 rule 9: no query grows with the work
    pop._refresh_client = lambda: None
    pop._refresh_screens = lambda: None
    pop._check_ticker_gate = lambda: None
    pop._lineage_today = TODAY
    # The schedule is these two tables alone.
    pop.allowed_transform_targets = set(EMA_FILES)
    pop._view_bodies = lambda: {f"xform_{target}": spec.body for target, spec in specs.items()}
    pop._register_scheduled_views = lambda specs: None
    return pop


def _populate(client, **options) -> populate.DataPopulator:
    pop = _populator(client)
    pop.populate_metrics(end_date=str(TODAY), lineage=True, **options)
    return pop


def _stale(client) -> dict:
    """{(table, ticker): the first months of its stale pieces}."""
    pop = _populator(client)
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


def test_the_recent_run_writes_a_split_tickers_recent_rows_and_leaves_its_history_queued(db, capsys):
    _split_today(db)
    assert _stale(db)[("ema_daily", "SPL")] == PIECES

    _populate(db, recent=True)

    # The latest closed week stored was Monday 6 January, so ema_weekly's first incomplete session is the 7th.
    assert "Recent run: stale pieces from 2025-01-06 on" in capsys.readouterr().out
    assert _rows(db, "ema_daily", "AAA", "close, ema21d", TODAY) == [(TODAY, 50.0, pytest.approx(50.0))]
    assert _rows(db, "ema_daily", "SPL", "close, ema21d, ema50d", date(2025, 1, 1)) == [
        (d, 100.0, pytest.approx(100.0), pytest.approx(100.0)) for d in SESSIONS if d.year == 2025]
    assert _rows(db, "ema_weekly", "SPL", "close, ema12w", date(2025, 1, 1)) == [
        (d, 100.0, pytest.approx(100.0)) for d in (date(2025, 1, 6), date(2025, 1, 13))]
    # No older piece is hidden, December's weekly one included though January's build wrote its last
    # week, and no recent piece is queued again.
    assert _stale(db) == QUEUED


def test_the_history_run_then_equals_a_full_recompute_and_leaves_other_tickers_alone(db):
    _split_today(db)
    _populate(db, recent=True)
    builds = _rows(db, "ema_daily", "AAA", "build_id")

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


def test_a_history_run_over_the_limit_rebuilds_nothing_without_the_owners_reason(db, monkeypatch, capsys):
    _split_today(db)
    _populate(db, recent=True)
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


def test_a_history_run_at_the_limit_runs(db, monkeypatch):
    _split_today(db)
    _populate(db, recent=True)
    monkeypatch.setenv("SIGMARAIL_HISTORY_PIECE_LIMIT", "27")

    _populate(db, history=True)

    assert _stale(db) == {}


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
