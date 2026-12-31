"""Filling the divided price tables and comparing them with the present one, on a real ClickHouse (#1682).

The real views of the three tables run on a private server over made-up source rows: four sessions in
two calendar years, so a full-history run has two batches, the newest year first. AAA has no event,
DIV pays a dividend and SPL splits.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from sigmarail import component_compare as cc
from sigmarail import component_fill as cf
from sigmarail import fingerprints, lineage, populate, stock_key, ticker_gate
from sigmarail.replace_rows import replace_rows
from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import discover_transform_specs, view_call
from sigmarail.v3_session_capture import loaded_marker
from tests.support.clickhouse_server import copy_tables, own_database, private_server
from tests.support.ticker_gate import gate_statements, raw_table_ddl

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs the clickhouse binary")

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
CORE, SPLIT = cf.COMPONENTS
DAYS = [date(2024, 12, 30), date(2024, 12, 31), date(2025, 1, 2), date(2025, 1, 3)]
NEW_DAY = date(2025, 1, 6)
CLOSES = {"AAA": 50.0, "DIV": 80.0, "SPL": 200.0, "NEW": 50.0}
STOCKS = ("AAA", "DIV", "SPL")
#: Each stock's permaticker. NEW is the ticker AAA changes to.
NUMBERS = {"AAA": "1", "DIV": "2", "SPL": "3", "NEW": "1"}
STAMP = "2025-01-03 18:00:00"
SOURCES = ("daily_metrics", "daily_metrics_derived", "daily_prices", "ema_daily", "relative_strength",
           "industry_group_strength", "stage_analysis", "ticker_classification_daily", "minervini_trend_template")


def _insert(client, table: str, rows: list[dict], stamp: str = STAMP) -> None:
    columns = [*rows[0], "lastupdated"]
    values = ", ".join("(" + ", ".join(repr(str(v)) if isinstance(v, (date, str)) else str(v)
                                       for v in [*row.values(), stamp]) + ")" for row in rows)
    client.command(f"INSERT INTO {table} ({', '.join(columns)}) VALUES {values}")


def _sessions(client, ticker: str, close: float, days, stamp: str = STAMP, closeadj: float | None = None) -> None:
    """A stock's rows for ``days`` in each table the transforms read by ticker and date."""
    adjusted = close if closeadj is None else closeadj
    keys = [{"ticker": ticker, "date": d} for d in days]
    _insert(client, "daily_metrics", [
        {**k, "open": close - 1, "high": close + 1, "low": close - 2, "close": close, "volume": 1000,
         "closeadj": adjusted} for k in keys], stamp)
    _insert(client, "daily_metrics_derived", [{**k, "perf_5d": 1.5, "price_vs_52w_high": -2.5} for k in keys], stamp)
    _insert(client, "daily_prices", [{**k, "close": close, "closeadj": adjusted, "closeunadj": CLOSES[ticker]}
                                     for k in keys], stamp)
    _insert(client, "ema_daily", [{**k, "close": close, "ema21d": close} for k in keys], stamp)


@pytest.fixture(scope="module")
def port(tmp_path_factory):
    with private_server(tmp_path_factory.mktemp("clickhouse")) as http_port:
        yield http_port


@pytest.fixture(scope="module")
def sources(port):
    """The source tables with their rows, and the three price tables, empty."""
    with own_database(port, "component_sources") as client:
        statements = [raw_table_ddl(t).strip().rstrip(";") for t in ("tickers", "daily")]
        statements += [s.strip().rstrip(";") for s in gate_statements(admit_all=True)]
        for name in ("000-schema-lineage_work.sql", "211-schema-build_state.sql"):
            statements += split_sql_statements((SCHEMA / name).read_text())
        ddl = {m[1]: s for path in SCHEMA.glob("*.sql") for s in split_sql_statements(path.read_text())
               if (m := re.search(r"(?m)^CREATE TABLE IF NOT EXISTS (\w+)", s))}
        statements += [ddl[t] for t in (*SOURCES, cf.PRESENT, *cf.COMPONENTS)]
        present = split_sql_statements((SCHEMA / "176-schema-screener_price_tech_daily.sql").read_text())
        statements += [s for s in present if "CREATE VIEW" in s]
        for statement in statements:
            client.command(statement)
        client.command("INSERT INTO tickers (`table`,permaticker,ticker,name,lastupdated) VALUES "
                       "('SEP','1','AAA','Alpha Co',now()),('SEP','2','DIV','Dividend Co',now()),"
                       "('SEP','3','SPL','Split Co',now())")
        for ticker in STOCKS:
            _sessions(client, ticker, CLOSES[ticker], DAYS)
        _insert(client, "relative_strength", [{"ticker": "AAA", "date": DAYS[-1], "rs_rating": 88}])
        ticker_gate.write_gate(client)
        yield "component_sources"


@pytest.fixture
def db(port, sources, tmp_path, monkeypatch):
    name = f"component_{tmp_path.name.replace('-', '_')}"[:60]
    with own_database(port, name) as client:
        copy_tables(port, sources, name)
        for table in cf.COMPONENTS:
            client.command(f"SYSTEM STOP MERGES {table}")  # so a count without FINAL is what was written
        monkeypatch.setattr(populate, "get_client", lambda: client)
        monkeypatch.setattr(cc, "get_client", lambda: client)
        monkeypatch.setattr(cf, "process_shared_args", lambda args: None)
        monkeypatch.setattr(cc, "process_shared_args", lambda args: None)
        monkeypatch.setattr(populate.DataPopulator, "_lineage_lock_path", lambda self: tmp_path / "populate.lock")
        yield client


class Fails:
    """A client whose nth insert into ``table`` raises ``error`` once, before it reaches the server."""

    def __init__(self, client, table: str, nth: int, error: Exception):
        self._client, self._table, self._left, self._error = client, table, nth, error

    def command(self, sql, *args, **kwargs):
        if sql.replace("`", "").startswith(f"INSERT INTO {self._table} "):
            self._left -= 1
            if self._left == 0:
                raise self._error
        return self._client.command(sql, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._client, name)


def _fill(client, *argv: str) -> int:
    """Run the command's work on ``client``; returns the run's number."""
    pop = populate.DataPopulator()
    pop.client = client
    return cf.run(cf._parser().parse_args(argv), pop)


def _present(client, build_id: int, target: str = CORE) -> None:
    """Write the present table's rows for the run's batches with its own transform."""
    spec = cf.specs_of([cf.PRESENT])[cf.PRESENT]
    for batch in cf.batches(client, str(build_id), target, done=True):
        client.command(f"INSERT INTO {cf.PRESENT} ({', '.join(spec.columns)}) "
                       f"SELECT * FROM {view_call(spec, batch.params())}")


def _count(client, table: str, where: str = "1") -> int:
    return client.query(f"SELECT count() FROM {table} WHERE {where}").result_rows[0][0]


def _reports(client, build_id: int) -> dict:
    return {r.target: r for r in cc.compare(client, build_id, cf.memory_settings(1))}


# --- the fill --------------------------------------------------------------------------------


def test_a_list_is_filled_over_its_history_newest_year_first(db, capsys):
    run = _fill(db, "--tickers", "aaa,SPL,NONE")

    assert db.query(f"SELECT ticker, date, company_name, perf_5d, rs_rating, closeunadj, build_id FROM {CORE} FINAL "
                    "WHERE ticker = 'AAA' ORDER BY date").result_rows == [
        ("AAA", DAYS[0], "Alpha Co", 1.5, None, 50.0, run), ("AAA", DAYS[1], "Alpha Co", 1.5, None, 50.0, run),
        ("AAA", DAYS[2], "Alpha Co", 1.5, None, 50.0, run), ("AAA", DAYS[3], "Alpha Co", 1.5, 88.0, 50.0, run)]
    assert db.query(f"SELECT ticker, date, open, high, low, close, volume, ema21d, price_vs_52w_high FROM {SPLIT} FINAL "
                    f"WHERE ticker = 'SPL' AND date = '{DAYS[0]}'").result_rows == [
        ("SPL", DAYS[0], 199.0, 201.0, 198.0, 200.0, 1000.0, 200.0, -2.5)]
    assert [(_count(db, t), _count(db, t, "ticker = 'DIV'")) for t in cf.COMPONENTS] == [(8, 0), (8, 0)]
    assert [(b.work.no, b.start, b.end, b.tickers) for b in cf.batches(db, str(run), CORE, done=True)] == [
        (1, date(2025, 1, 1), date(2025, 12, 31), 2), (2, date(2024, 1, 1), date(2024, 12, 31), 2)]
    printed = capsys.readouterr().out
    assert "No rows for NONE\n" in printed
    assert f"--resume {run}" in printed
    assert re.search(rf"^{CORE}: 8 rows, 0 markers, [\d.]+ s, [\d.]+ s a million rows, peak [\d,]+ MB$", printed, re.M)


def test_every_stock_is_filled_only_inside_the_dates(db):
    _fill(db, "--all", "--start", "2024-12-31", "--end", "2025-01-02", "--table", CORE)

    assert db.query(f"SELECT ticker, date FROM {CORE} FINAL ORDER BY ticker, date").result_rows == [
        (t, d) for t in ("AAA", "DIV", "SPL") for d in DAYS[1:3]]
    assert _count(db, SPLIT) == 0


@pytest.mark.parametrize("table, nth, expected", [
    (CORE, 2, [1, 2]),            # batch 1's markers
    ("lineage_work", 4, [1, 2]),  # batch 1's record: the admitted tickers, the plan and its record come first
    (CORE, 3, [2]),               # batch 2's rows
])
def test_a_stopped_run_is_finished_by_its_number(db, table, nth, expected):
    with pytest.raises(ConnectionError):
        _fill(Fails(db, table, nth, ConnectionError("gone")), "--tickers", "AAA,SPL", "--table", CORE)
    run = db.query("SELECT any(build_id) FROM lineage_work").result_rows[0][0]
    written = _count(db, CORE)
    assert [b.work.no for b in cf.batches(db, run, CORE, done=False)] == expected
    assert written == 4

    assert _fill(db, "--resume", run) == int(run)

    assert cf.batches(db, run, CORE, done=False) == []
    assert _count(db, f"{CORE} FINAL") == 8
    # Each batch has 4 rows: the resumed run wrote the batches that were left and no other.
    assert _count(db, CORE) - written == 4 * len(expected)


@pytest.mark.parametrize("nth", [2, 3, 4])  # each table's plan, then the record that planning finished
def test_a_run_stopped_while_it_was_planned_is_refused(db, capsys, nth):
    with pytest.raises(ConnectionError):
        _fill(Fails(db, "lineage_work", nth, ConnectionError("gone")), "--tickers", "AAA,SPL")
    run = db.query("SELECT any(build_id) FROM lineage_work").result_rows[0][0]
    capsys.readouterr()

    assert (cf.main(["--resume", run]), cc.main(["--run", run])) == (2, 2)

    assert capsys.readouterr().err == f"run {run} stopped before all its work was planned: start a new run\n" * 2
    assert [_count(db, t) for t in cf.COMPONENTS] == [0, 0]


def test_a_run_from_before_planning_was_recorded_is_still_compared(db):
    # Such a run built its first batch only after it had planned every table.
    run = _fill(db, "--tickers", "AAA")
    _present(db, run)
    db.command("ALTER TABLE lineage_work DELETE WHERE round = 0 SETTINGS mutations_sync = 2")

    assert {t: r.passed for t, r in _reports(db, run).items()} == {CORE: True, SPLIT: True}


def test_a_batch_over_the_memory_limit_is_built_in_parts(db, capsys):
    error = RuntimeError("Code: 241. DB::Exception: Query memory limit exceeded: would use 5 GiB")
    spec = cf.specs_of([CORE])[CORE]
    cf.register_transform_view(db, spec)
    settings = cf.memory_settings(1)
    cf.plan(db, "7", CORE, cf.pieces_sql(CORE, cf.typed_sql(["AAA", "SPL"]), None, None), settings)
    batch = cf.batches(db, "7", CORE, done=False)[0]

    done = cf.fill_batch(Fails(db, CORE, 1, error), spec, batch, 7, settings)

    assert (done.parts, done.rows, done.markers) == (2, 4, 0)
    assert db.query(f"SELECT ticker, date FROM {CORE} ORDER BY ticker, date").result_rows == [
        (t, d) for t in ("AAA", "SPL") for d in DAYS[2:]]
    assert "batch 1 passed the memory limit; running it again in 2 parts" in capsys.readouterr().out


def test_a_withdrawn_session_is_marked_and_no_longer_read(db):
    _fill(db, "--tickers", "AAA")
    db.command("ALTER TABLE daily_metrics DELETE WHERE ticker = 'AAA' AND year(date) = 2024 SETTINGS mutations_sync = 2")

    _fill(db, "--tickers", "AAA")

    for table in cf.COMPONENTS:
        assert db.query(f"SELECT date FROM {table} FINAL ORDER BY date").result_rows == [(d,) for d in DAYS[2:]]
        assert _count(db, table, "is_deleted = 1") == 2


def _drop_ticker(client, ticker: str) -> None:
    """Take the ticker's rows out of every source of the two tables."""
    for table in ("daily_metrics", "daily_metrics_derived", "daily_prices", "ema_daily"):
        client.command(f"ALTER TABLE {table} DELETE WHERE ticker = '{ticker}' SETTINGS mutations_sync = 2")


def _list(client, *rows: tuple[str, str]) -> None:
    """Make (permaticker, ticker) rows the whole ticker list, and store the gate from it."""
    client.command("TRUNCATE TABLE tickers")
    client.command("INSERT INTO tickers (`table`,permaticker,ticker,name,lastupdated) VALUES "
                   + ", ".join(f"('SEP','{number}','{ticker}','{ticker} Co',now())" for number, ticker in rows))
    ticker_gate.write_gate(client)


def _rename(client, days=DAYS) -> None:
    """AAA becomes NEW, whose sources have ``days``."""
    _drop_ticker(client, "AAA")
    _sessions(client, "NEW", 50.0, days, "2025-01-04 18:00:00")
    _list(client, ("1", "NEW"), ("2", "DIV"), ("3", "SPL"))


def _keys(client, table: str, where: str = "1") -> list:
    return client.query(f"SELECT permaticker, ticker, date FROM {table} FINAL WHERE {where} "
                        "ORDER BY permaticker, date").result_rows


@pytest.mark.parametrize("days", [DAYS, DAYS[1:], DAYS[2:]])  # DAYS[2:]: 2024 is held only under the old ticker
def test_a_renamed_stock_replaces_its_own_rows(db, days):
    _fill(db, "--tickers", "AAA")
    _rename(db, days)

    _fill(db, "--tickers", "NEW")

    for table in cf.COMPONENTS:
        assert _keys(db, table) == [("1", "NEW", d) for d in days]
        assert _count(db, table, "is_deleted = 1") == 4 - len(days)


def test_a_ticker_taken_over_by_another_company_leaves_the_first_one_s_rows(db):
    _fill(db, "--tickers", "AAA")
    _rename(db)
    _sessions(db, "AAA", 7.0, DAYS[2:])
    _list(db, ("1", "NEW"), ("2", "DIV"), ("3", "SPL"), ("4", "AAA"))

    _fill(db, "--tickers", "AAA")

    # Company 1 is not filled again yet, so its rows still have the ticker it had.
    assert _keys(db, CORE) == [("1", "AAA", d) for d in DAYS] + [("4", "AAA", d) for d in DAYS[2:]]


def _admit(client, ticker: str, number: str) -> None:
    """Give an admitted ticker another permaticker, which the vendor's list itself cannot repeat."""
    client.command(f"ALTER TABLE admitted_tickers UPDATE permaticker = '{number}' WHERE ticker = '{ticker}' "
                   "SETTINGS mutations_sync = 2")


@pytest.mark.parametrize("number, said", [
    ("2", "DIV (permaticker 2); SPL (permaticker 2)"),
    ("", "SPL (permaticker missing)"),
])
def test_repeated_or_missing_permatickers_stop_the_fill_before_it_writes(db, capsys, number, said):
    _admit(db, "SPL", number)

    assert cf.main(["--tickers", "AAA"]) == 2

    assert capsys.readouterr().err == (
        f"{CORE} holds one row for each permaticker and date, and nothing was written, because these "
        f"admitted tickers have no permaticker or share one, or have two: {said}\n")
    assert [_count(db, t) for t in (*cf.COMPONENTS, "lineage_work")] == [0, 0, 0]


def test_a_ticker_with_two_permatickers_stops_the_fill(db):
    db.command("INSERT INTO admitted_tickers SELECT * REPLACE ('8' AS permaticker) FROM admitted_tickers WHERE ticker = 'AAA'")

    with pytest.raises(stock_key.RepeatedRowError, match=re.escape("have two: AAA (permaticker 1); AAA (permaticker 8)")):
        _fill(db, "--tickers", "DIV")

    assert _count(db, CORE) == 0


def _two_tickers_with_no_date_in_common(client) -> None:
    """AAA has the 2024 dates and NEW those of 2025, both admitted under permaticker 1."""
    _rename(client, DAYS[2:])
    _sessions(client, "AAA", 50.0, DAYS[:2])
    _list(client, ("9", "AAA"), ("1", "NEW"), ("2", "DIV"), ("3", "SPL"))
    _admit(client, "AAA", "1")


@pytest.mark.parametrize("tickers", ["AAA,NEW", "NEW"])
def test_two_tickers_of_one_permaticker_are_refused_whatever_their_dates(db, monkeypatch, tickers):
    # One ticker a batch: the second one's batch would mark the first one's rows deleted.
    monkeypatch.setattr(cf, "BATCH_TICKERS", 1)
    _fill(db, "--tickers", "AAA")
    before = [_keys(db, table) for table in cf.COMPONENTS]
    _two_tickers_with_no_date_in_common(db)

    with pytest.raises(stock_key.RepeatedRowError, match=re.escape("AAA (permaticker 1); NEW (permaticker 1)")):
        _fill(db, "--tickers", tickers)

    assert before == [[("1", "AAA", d) for d in DAYS]] * 2
    assert [_keys(db, table) for table in cf.COMPONENTS] == before


def _keyed_by_ticker(client, table: str) -> None:
    """The table as it is when it was made with the former key and the schema was loaded again."""
    ddl = client.query(f"SHOW CREATE TABLE {table}").result_rows[0][0]
    client.command(f"DROP TABLE {table}")
    assert "ORDER BY (permaticker, date)" in ddl
    client.command(ddl.replace("ORDER BY (permaticker, date)", "ORDER BY (ticker, date)"))


def test_a_table_with_the_former_key_is_neither_filled_nor_compared(db, capsys):
    run = _fill(db, "--tickers", "AAA")
    _keyed_by_ticker(db, SPLIT)
    planned = _count(db, "lineage_work")
    capsys.readouterr()

    assert (cf.main(["--tickers", "AAA"]), cf.main(["--resume", str(run)]), cc.main(["--run", str(run)])) == (2, 2, 2)

    assert capsys.readouterr().err == (
        f"{SPLIT} is keyed by (ticker, date) and its schema file by (permaticker, date): "
        "drop the table, load the schema and start a new fill\n") * 3
    assert (_count(db, SPLIT), _count(db, CORE), _count(db, "lineage_work")) == (0, 4, planned)


def _stopped(db) -> str:
    """The number of a run for AAA and SPL that stopped before its first batch."""
    with pytest.raises(ConnectionError):
        _fill(Fails(db, CORE, 1, ConnectionError("gone")), "--tickers", "AAA,SPL")
    return db.query("SELECT any(build_id) FROM lineage_work").result_rows[0][0]


@pytest.mark.parametrize("change, said", [
    ("renamed", "AAA (permaticker 1) is now NEW"),
    ("new permaticker", "AAA (permaticker 1) now has permaticker 8"),
    ("left the list", "AAA (permaticker 1) is no longer admitted"),
    ("name passed on", "AAA (permaticker 1) now has permaticker 9"),
])
def test_a_stopped_run_is_refused_when_a_planned_ticker_changed(db, capsys, change, said):
    run = _stopped(db)
    if change == "renamed":
        _rename(db)
    elif change == "new permaticker":
        _admit(db, "AAA", "8")
    elif change == "left the list":
        _list(db, ("2", "DIV"), ("3", "SPL"))
    else:  # AAA's security is NEW now, and another security took its ticker
        _list(db, ("1", "NEW"), ("2", "DIV"), ("3", "SPL"), ("9", "AAA"))
    capsys.readouterr()

    assert cf.main(["--resume", run]) == 2

    assert capsys.readouterr().err == (
        f"run {run} can't be resumed, because tickers it planned have changed since: {said}. Start a new run\n")
    assert [_count(db, table) for table in cf.COMPONENTS] == [0, 0]
    assert len(cf.batches(db, run, CORE, done=False)) == 2


def test_a_stopped_run_without_a_record_of_the_admitted_tickers_is_refused(db, capsys):
    run = _stopped(db)
    db.command("ALTER TABLE lineage_work DELETE WHERE round = 0 AND ticker != '' SETTINGS mutations_sync = 2")
    capsys.readouterr()

    assert cf.main(["--resume", run]) == 2

    assert capsys.readouterr().err == (
        f"run {run} has no record of the admitted tickers it was planned from, so a renamed stock could be "
        "left out: start a new run\n")
    assert [_count(db, table) for table in cf.COMPONENTS] == [0, 0]


def test_a_stopped_run_is_finished_when_only_other_tickers_changed(db, capsys):
    """DIV, which the run did not plan, is renamed, and IPO is a new listing."""
    run = _stopped(db)
    _list(db, ("1", "AAA"), ("2", "DVX"), ("3", "SPL"), ("4", "IPO"))
    capsys.readouterr()

    assert cf.main(["--resume", run]) == 0

    assert (f"Admitted since run {run} was planned, and not covered by it: DVX, IPO. Fill them with --tickers\n"
            in capsys.readouterr().out)
    assert db.query(f"SELECT ticker, count() FROM {CORE} FINAL GROUP BY ticker ORDER BY ticker").result_rows == [
        ("AAA", 4), ("SPL", 4)]


def test_the_sample_takes_each_kind_of_stock(db):
    kinds = {"SPN": ("spinoff", 1), "REV": ("split", 0.1), "SPL": ("split", 2), "DIV": ("dividend", 0.5)}
    db.command("INSERT INTO tickers (`table`,permaticker,ticker,name,lastupdated) VALUES "
               "('SEP','4','SPN','S',now()),('SEP','5','REV','R',now()),('SEP','6','AAB','B',now())")
    _insert(db, "daily_metrics", [{"ticker": t, "date": DAYS[0], "close": 1} for t in ("SPN", "REV", "AAB")])
    db.command("INSERT INTO actions (date, action, ticker, value) VALUES "
               + ", ".join(f"('{DAYS[0]}', '{a}', '{t}', {v})" for t, (a, v) in kinds.items()))
    # SPN also pays a dividend: the rarer kind counts.
    db.command(f"INSERT INTO actions (date, action, ticker, value) VALUES ('{DAYS[1]}', 'dividend', 'SPN', 1)")
    ticker_gate.write_gate(db)

    chosen = [row[0] for row in db.query(cf.sample_sql(5)).result_rows]

    assert len(chosen) == 5
    assert set(chosen) > {"SPN", "REV", "SPL", "DIV"}
    assert len(set(chosen) & {"AAA", "AAB"}) == 1


def test_plan_prints_the_work_and_writes_nothing(db, capsys):
    assert cf.main(["--tickers", "AAA,SPL", "--plan"]) == 0
    assert capsys.readouterr().out == f"{CORE}: 2 batches, 2 stocks\n{SPLIT}: 2 batches, 2 stocks\n"
    assert [_count(db, t) for t in ("lineage_work", CORE, SPLIT)] == [0, 0, 0]


@pytest.mark.parametrize("argv, reason", [
    (["--all", "--start", "2024-01-01", "--end", "2025-01-01"], "needs the owner's yes"),
    (["--all", "--start", "2025-01-01"], "--all needs --start"),
    (["--tickers", "AAA", "--start", "2025-01-01"], "go with --all"),
    (["--tickers", "NONE"], "no stock has a row to fill"),
    (["--resume", "12"], "no run 12"),
])
def test_a_fill_that_cannot_run_says_why_and_writes_nothing(db, capsys, argv, reason):
    # 2024 is a leap year, so the first range is 367 days.
    assert cf.main(argv) == 2
    assert reason in capsys.readouterr().err
    assert [_count(db, t) for t in ("lineage_work", CORE, SPLIT)] == [0, 0, 0]


def test_a_fill_waits_for_no_populate(db, tmp_path):
    with lineage.populate_lock(tmp_path / "populate.lock"):
        assert cf.main(["--tickers", "AAA"]) == populate.EXIT_LOCK_HELD
    assert _count(db, "lineage_work") == 0


# --- the comparison --------------------------------------------------------------------------


def test_equal_tables_pass(db, capsys):
    run = _fill(db, "--tickers", "AAA,SPL")
    _present(db, run)
    capsys.readouterr()

    assert cc.main(["--run", str(run)]) == 0

    assert capsys.readouterr().out == "".join(
        f"{t}: 8 rows, 8 in screener_price_tech_daily\n{t}: PASS\n" for t in cf.COMPONENTS)


def test_wrong_missing_and_extra_rows_fail_with_the_largest_difference(db):
    run = _fill(db, "--tickers", "AAA,SPL")
    _present(db, run)
    # Closes off by 3 and 0.5, an unknown average volume that the component now knows, one row gone and one invented.
    db.command(f"INSERT INTO {SPLIT} SELECT * REPLACE (close + if(ticker = 'AAA', 3, 0.5) AS close, "
               f"lastupdated + 10 AS lastupdated) FROM {SPLIT} FINAL WHERE date = '{DAYS[3]}'")
    db.command(f"INSERT INTO {SPLIT} SELECT * REPLACE (7 AS avg_vol_5d, lastupdated + 10 AS lastupdated) "
               f"FROM {SPLIT} FINAL WHERE date = '{DAYS[2]}' AND ticker = 'AAA'")
    db.command(f"INSERT INTO {SPLIT} (permaticker, ticker, date, is_deleted, lastupdated) VALUES ('3', 'SPL', '{DAYS[0]}', 1, now() + 10)")
    db.command(f"INSERT INTO {SPLIT} (permaticker, ticker, date) VALUES ('3', 'SPL', '2024-12-28')")

    reports = _reports(db, run)

    assert reports[CORE].passed
    report = reports[SPLIT]
    assert not report.passed
    assert (report.rows, report.present_rows) == (8, 8)
    assert {k: (d.values, d.behind, d.largest, d.where, d.tickers) for k, d in report.found.items()} == {
        "close": (2, 0, 3.0, ("AAA", DAYS[3]), {"AAA", "SPL"}),
        "avg_vol_5d": (1, 0, None, ("AAA", DAYS[2]), {"AAA"}),
        "missing row": (1, 0, None, ("SPL", DAYS[0]), {"SPL"}),
        "extra row": (1, 0, None, ("SPL", date(2024, 12, 28)), {"SPL"}),
    }


def test_a_present_table_behind_its_sources_is_listed_and_passes(db, capsys):
    run = _fill(db, "--tickers", "AAA")
    _present(db, run)
    # The source had been corrected from 49 to 50 before the fill, which the present table missed.
    db.command(f"INSERT INTO {cf.PRESENT} SELECT * REPLACE (49 AS close, lastupdated + 10 AS lastupdated) "
               f"FROM {cf.PRESENT} FINAL WHERE date = '{DAYS[3]}'")

    assert cc.main(["--run", str(run), "--mode", "prod"]) == 0

    assert (f"  close: 1 different, 1 because the present table is behind, largest difference 1 "
            f"(AAA {DAYS[3]}); 1 stocks: AAA\n{SPLIT}: PASS\n") in capsys.readouterr().out


def test_a_flag_the_present_table_is_behind_on_passes(db):
    # The view gives a flag as 0 or 1 and the stored tables as false or true: the same value.
    run = _fill(db, "--tickers", "AAA")
    _present(db, run)
    db.command(f"INSERT INTO {cf.PRESENT} SELECT * REPLACE (true AS classification_pit, "
               f"lastupdated + 10 AS lastupdated) FROM {cf.PRESENT} FINAL WHERE date = '{DAYS[3]}'")

    report = _reports(db, run)[CORE]

    found = report.found["classification_pit"]
    assert (found.values, found.behind, found.where) == (1, 1, ("AAA", DAYS[3]))
    assert report.passed


def _labels(client) -> None:
    """AAA has the 1970 seed and one genuine snapshot, of its third session; SPL has only the seed. A
    seed written before its read date was kept has 1970 there too (205-schema)."""
    seed = date(1970, 1, 1)
    _insert(client, "ticker_classification_daily", [
        {"ticker": t, "date": d, "sector": s, "observed_on": d}
        for t, d, s in (("AAA", seed, "Energy"), ("AAA", DAYS[2], "Technology"), ("SPL", seed, "Materials"))])


def test_a_label_from_the_seed_is_not_point_in_time(db):
    _labels(db)

    _fill(db, "--tickers", "AAA,SPL", "--table", CORE)

    assert db.query(f"SELECT ticker, date, sector, classification_pit FROM {CORE} FINAL ORDER BY ticker, date").result_rows == [
        ("AAA", DAYS[0], "Energy", False), ("AAA", DAYS[1], "Energy", False),
        ("AAA", DAYS[2], "Technology", True), ("AAA", DAYS[3], "Technology", True),
        *(("SPL", d, "Materials", False) for d in DAYS)]


def test_the_seed_s_corrected_flag_is_counted_and_passes(db):
    _labels(db)
    run = _fill(db, "--tickers", "AAA,SPL", "--table", CORE)
    _present(db, run)

    report = _reports(db, run)[CORE]

    # AAA's two sessions before its snapshot and SPL's four.
    assert list(report.found) == ["classification_pit"]
    found = report.found["classification_pit"]
    assert (found.values, found.behind, found.expected, found.tickers) == (6, 0, 6, {"AAA", "SPL"})
    assert report.lines()[1].startswith(
        "  classification_pit: 6 different, 0 because the present table is behind, 6 expected (the label is "
        "the 1970 seed's), largest difference 1 (")
    assert report.passed


@pytest.mark.parametrize("ticker, day, flag", [
    ("AAA", DAYS[2], "false"),  # a genuine snapshot's row, wrongly false
    ("SPL", DAYS[0], "true"),   # a seed's row, wrongly true, where the present table has false
])
def test_any_other_difference_in_the_flag_fails(db, ticker, day, flag):
    _labels(db)
    run = _fill(db, "--tickers", "AAA,SPL", "--table", CORE)
    _present(db, run)
    row = f"ticker = '{ticker}' AND date = '{day}'"
    db.command(f"INSERT INTO {CORE} SELECT * REPLACE ({flag} AS classification_pit, lastupdated + 10 AS lastupdated) "
               f"FROM {CORE} FINAL WHERE {row}")
    db.command(f"INSERT INTO {cf.PRESENT} SELECT * REPLACE (NOT {flag} AS classification_pit, "
               f"lastupdated + 10 AS lastupdated) FROM {cf.PRESENT} FINAL WHERE {row}")

    report = _reports(db, run)[CORE]

    found = report.found["classification_pit"]
    assert (found.values, found.behind, found.expected) == ((7, 0, 6) if ticker == "AAA" else (6, 0, 5))
    assert not report.passed


def test_a_component_behind_its_sources_fails(db):
    run = _fill(db, "--tickers", "AAA")
    _sessions(db, "AAA", 51.0, DAYS[3:], "2025-01-04 18:00:00")
    _present(db, run)

    report = _reports(db, run)[SPLIT]

    assert not report.passed
    assert (report.found["close"].values, report.found["close"].behind, report.found["close"].largest) == (1, 0, 1.0)


def test_a_row_only_the_present_table_still_holds_has_its_own_count(db):
    # No source row gives it any more, so the component is right not to hold it. But a source that lost
    # rows looks the same, so the last line says it too.
    db.command(f"INSERT INTO {cf.PRESENT} (ticker, date) VALUES ('AAA', '2023-06-01')")
    run = _fill(db, "--tickers", "AAA")
    _present(db, run)

    report = _reports(db, run)[CORE]

    assert {k: (d.values, d.behind, d.where) for k, d in report.found.items()} == {
        "row no longer given": (1, 1, ("AAA", date(2023, 6, 1)))}
    assert report.passed
    assert report.lines()[-1] == f"{CORE}: PASS, but 1 rows are only in {cf.PRESENT} and its transform no longer gives them"


def test_present_rows_under_a_former_ticker_have_their_own_count(db):
    _present(db, _fill(db, "--tickers", "AAA"))
    _rename(db)
    run = _fill(db, "--all", "--start", "2024-12-01", "--end", "2025-01-31")
    _present(db, run)  # NEW's rows; AAA's stay until the present table's own rename is applied

    report = _reports(db, run)[CORE]

    assert {k: d.values for k, d in report.found.items()} == {"row under a ticker no longer listed": 4}
    assert report.passed
    assert report.lines()[-1] == (f"{CORE}: PASS, but 4 rows are only in {cf.PRESENT}, "
                                  "under tickers that are no longer listed")


def test_a_row_the_transform_gives_and_neither_table_holds_fails(db):
    run = _fill(db, "--tickers", "AAA")
    _present(db, run)
    _sessions(db, "AAA", 50.0, [NEW_DAY], "2025-01-06 18:00:00")

    for report in _reports(db, run).values():
        assert {k: (d.values, d.behind, d.where) for k, d in report.found.items()} == {
            "row in neither table": (1, 0, ("AAA", NEW_DAY))}
        assert (report.passed, report.rows, report.present_rows) == (False, 4, 4)


class ShortOfMemory:
    """A client whose nth comparison query raises the query memory limit once."""

    def __init__(self, client, nth: int):
        self._client, self._left = client, nth

    def query(self, sql, *args, **kwargs):
        if "AS n_component" in sql:
            self._left -= 1
            if self._left == 0:
                raise RuntimeError("Code: 241. DB::Exception: Query memory limit exceeded: would use 5 GiB")
        return self._client.query(sql, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._client, name)


@pytest.mark.parametrize("nth", [1, 2])  # the first query of a batch, then the one that explains its differences
def test_a_comparison_over_the_memory_limit_runs_in_parts(db, capsys, nth):
    run = _fill(db, "--tickers", "AAA,SPL,DIV", "--table", SPLIT)
    _present(db, run, SPLIT)
    db.command(f"INSERT INTO {SPLIT} SELECT * REPLACE (close + 3 AS close, lastupdated + 10 AS lastupdated) "
               f"FROM {SPLIT} FINAL WHERE date = '{DAYS[3]}'")

    report = _reports(ShortOfMemory(db, nth), run)[SPLIT]

    assert "batch 1 passed the memory limit; running it again in 2 parts" in capsys.readouterr().out
    assert (report.rows, report.present_rows) == (12, 12)
    assert {k: (d.values, d.behind, d.largest, d.tickers) for k, d in report.found.items()} == {
        "close": (3, 0, 3.0, {"AAA", "DIV", "SPL"})}


def test_an_unfinished_run_fails(db):
    with pytest.raises(ConnectionError):
        _fill(Fails(db, CORE, 3, ConnectionError("gone")), "--tickers", "AAA", "--table", CORE)
    run = db.query("SELECT any(build_id) FROM lineage_work").result_rows[0][0]
    _present(db, int(run))

    report = _reports(db, int(run))[CORE]

    assert (report.passed, report.rows, report.unfinished, report.found) == (False, 2, 1, {})
    assert "  1 batches of the run are not built and were not compared" in report.lines()


# --- which events rewrite which table --------------------------------------------------------


def _populator(client, build_id: int | None = None):
    """A populator that schedules the two tables, as it will once they are off hold."""
    specs = [s for s in discover_transform_specs() if s.target in cf.COMPONENTS]
    for spec in specs:
        spec.config.pop("on_hold")
    pop = populate.DataPopulator()
    pop.client = client
    pop.build_id = build_id or pop.build_id
    pop.allowed_transform_targets = set(cf.COMPONENTS)
    pop._get_transform_specs = lambda *args, **kwargs: specs
    pop.fingerprint_sources(today=NEW_DAY)
    return pop, specs


def _driver(pop, specs, **options):
    return lineage.Driver(pop, specs, specs, NEW_DAY, NEW_DAY, bodies={f"xform_{s.target}": s.body for s in specs},
                          log=lambda line: None, **options)


def _stale(client) -> set:
    """(table, ticker, first month) of the pieces a populate would build. On 6 January 2025 the
    stored pieces are the year 2024, by its months, and January 2025."""
    driver = _driver(*_populator(client))
    return {(node.target, row[0], f"{row[1]:%Y-%m}") for node in driver.nodes
            for row in lineage.query_staleness(client, node, driver._inputs(node))}


@pytest.fixture
def current(db):
    """Both tables filled and their state recorded from the stored rows: nothing is stale."""
    run = _fill(db, "--all", "--start", "2024-12-01", "--end", "2025-01-31")
    _driver(*_populator(db, run), record_only=True).run(manual=(date(2024, 1, 1), NEW_DAY, None))
    assert _stale(db) == set()
    return db


def _action(client, ticker: str, action: str, value: float) -> None:
    client.command(f"INSERT INTO actions (date, action, ticker, value) VALUES ('{DAYS[3]}', '{action}', '{ticker}', {value})")


def test_the_prices_a_dividend_restates_rewrite_neither_table(current):
    # closeadj of every earlier session changes; the split-adjusted and traded closes do not.
    _sessions(current, "DIV", 80.0, DAYS[:3], "2025-01-04 18:00:00", closeadj=79.2)

    assert _stale(current) == set()


def test_a_dividend_s_own_entry_rewrites_only_the_month_it_is_dated_in(current):
    # Every table behind the ticker gate declares ``actions`` (ADR 0135), by ticker and period.
    _action(current, "DIV", "dividend", 0.8)

    assert _stale(current) == {(CORE, "DIV", "2025-01"), (SPLIT, "DIV", "2025-01")}


def test_a_split_rewrites_the_split_price_history_of_its_stock(current):
    # A 2:1 split halves the split-adjusted history. closeunadj, as traded, stays.
    _action(current, "SPL", "split", 2)
    _sessions(current, "SPL", 100.0, DAYS, "2025-01-04 18:00:00")

    assert _stale(current) == {(SPLIT, "SPL", "2024-12"), (SPLIT, "SPL", "2025-01"), (CORE, "SPL", "2025-01")}


def test_a_corrected_close_rewrites_its_month_of_split_prices(current):
    _sessions(current, "AAA", 50.5, DAYS[3:], "2025-01-04 18:00:00")

    assert _stale(current) == {(SPLIT, "AAA", "2025-01")}


def test_a_corrected_market_value_rewrites_core_from_its_month_on(current):
    _insert(current, "daily", [{"ticker": "AAA", "date": DAYS[0], "marketcap": 9.5}], "2025-01-04 18:00:00")

    assert _stale(current) == {(CORE, "AAA", "2024-12"), (CORE, "AAA", "2025-01")}


def test_a_new_session_rewrites_the_current_month_of_the_stocks_that_traded(current):
    _sessions(current, "AAA", 50.0, [NEW_DAY], "2025-01-06 18:00:00")

    assert _stale(current) == {(CORE, "AAA", "2025-01"), (SPLIT, "AAA", "2025-01")}


# --- the populate writes them by inserts only ------------------------------------------------


def _withdraw(client, ticker: str, where: str = "1", tables=("daily_metrics",)) -> None:
    for table in tables:
        client.command(f"ALTER TABLE {table} DELETE WHERE ticker = '{ticker}' AND {where} SETTINGS mutations_sync = 2")


def _rows(client, table: str, ticker: str) -> list:
    """(date, marker) of every stored row of the stock, replaced ones left out."""
    return client.query(f"SELECT date, argMax(is_deleted, lastupdated) FROM {table} WHERE permaticker = '{NUMBERS[ticker]}' "
                        "GROUP BY date ORDER BY date").result_rows


def _rewrites(client) -> int:
    """DELETE and ALTER statements the component tables got."""
    return client.query("SELECT count() FROM system.mutations WHERE database = currentDatabase() "
                        f"AND table IN ('{CORE}', '{SPLIT}')").result_rows[0][0]


def test_a_populate_marks_a_withdrawn_session_without_a_delete(current):
    _withdraw(current, "AAA", f"date = '{DAYS[3]}'")

    _driver(*_populator(current)).run()

    for table in cf.COMPONENTS:
        assert _rows(current, table, "AAA") == [(DAYS[0], 0), (DAYS[1], 0), (DAYS[2], 0), (DAYS[3], 1)]
        assert current.query(f"SELECT date FROM {table} FINAL WHERE ticker = 'AAA' ORDER BY date").result_rows == [
            (DAYS[0],), (DAYS[1],), (DAYS[2],)]
    assert _rewrites(current) == 0
    assert _stale(current) == set()


def test_a_populate_stopped_before_the_markers_leaves_the_piece_stale_and_the_next_one_finishes(current):
    _withdraw(current, "AAA", f"date = '{DAYS[3]}'")
    pop, specs = _populator(current)
    pop.client = Fails(current, CORE, 2, RuntimeError("stopped"))  # the first insert is the rows

    with pytest.raises(RuntimeError, match="stopped"):
        _driver(pop, specs).run()

    assert _rows(current, CORE, "AAA")[3] == (DAYS[3], 0)
    assert _stale(current) == {(CORE, "AAA", "2025-01"), (SPLIT, "AAA", "2025-01")}

    _driver(*_populator(current)).run()

    assert _rows(current, CORE, "AAA")[3] == (DAYS[3], 1)
    assert _stale(current) == set()


def test_a_populate_over_the_memory_limit_replaces_the_chunk_in_parts(current, capsys):
    for ticker in ("AAA", "DIV"):
        _sessions(current, ticker, CLOSES[ticker] + 1, DAYS[3:], "2025-01-04 18:00:00")
    pop, specs = _populator(current)
    pop.client = Fails(current, SPLIT, 1, RuntimeError("Code: 241. DB::Exception: Query memory limit exceeded"))

    _driver(pop, specs).run()

    assert f"{SPLIT}, 2025-01-01 to 2025-01-31 passed the memory limit; running it again in 2 parts" in capsys.readouterr().out
    assert current.query(f"SELECT ticker, close FROM {SPLIT} FINAL WHERE date = '{DAYS[3]}' ORDER BY ticker"
                         ).result_rows == [("AAA", 51.0), ("DIV", 81.0), ("SPL", 200.0)]
    assert _stale(current) == set()


def test_a_stock_gone_from_every_source_is_marked_without_a_delete(current):
    _withdraw(current, "AAA", tables=[table for table, in current.query(
        "SELECT name FROM system.tables WHERE database = currentDatabase() AND engine LIKE '%MergeTree' "
        f"AND name IN ({', '.join(map(repr, SOURCES))}) AND has_own_data AND name IN (SELECT table FROM "
        "system.columns WHERE database = currentDatabase() AND name = 'ticker')").result_rows])

    results = _driver(*_populator(current)).run()

    assert {r.target: r.orphans for r in results if r.target in cf.COMPONENTS} == {CORE: 2, SPLIT: 2}

    for table in cf.COMPONENTS:
        assert _rows(current, table, "AAA") == [(day, 1) for day in DAYS]
        assert _count(current, f"{table} FINAL") == 8  # DIV and SPL, four sessions each
    assert _rewrites(current) == 0
    assert _count(current, "build_state FINAL", f"ticker = 'AAA' AND table IN ('{CORE}', '{SPLIT}')") == 0


def _shown(client, table: str) -> list:
    """(permaticker, date, marker) of every key the table ever stored for AAA's security."""
    return client.query(f"SELECT permaticker, date, argMax(is_deleted, lastupdated) FROM {table} WHERE permaticker = '1' "
                        "GROUP BY permaticker, date ORDER BY date").result_rows


@pytest.mark.parametrize("days", [DAYS, DAYS[1:], DAYS[2:]])
def test_a_populate_moves_a_renamed_stock_s_whole_history(current, days):
    _rename(current, days)

    _driver(*_populator(current)).run()

    for table in cf.COMPONENTS:
        assert _keys(current, table, "permaticker = '1'") == [("1", "NEW", d) for d in days]
        assert _shown(current, table) == [("1", d, int(d not in days)) for d in DAYS]
        assert _count(current, f"{table} FINAL") == 8 + len(days)
    assert _rewrites(current) == 0
    assert _stale(current) == set()

    written = [_count(current, table) for table in cf.COMPONENTS]
    _driver(*_populator(current)).run()
    assert [_count(current, table) for table in cf.COMPONENTS] == written  # the next update writes nothing


def test_a_populate_stopped_before_a_former_ticker_is_marked_finishes_next_time(current):
    _rename(current, DAYS[2:])
    pop, specs = _populator(current)
    driver = _driver(pop, specs)
    driver._drop_old_ticker_rows = lambda *args: (_ for _ in ()).throw(RuntimeError("stopped"))
    with pytest.raises(RuntimeError, match="stopped"):
        driver.run()
    # The new ticker's rows are in. The dates it does not have are still under the old one.
    assert _keys(current, CORE, "permaticker = '1'") == [
        ("1", "AAA", DAYS[0]), ("1", "AAA", DAYS[1]), ("1", "NEW", DAYS[2]), ("1", "NEW", DAYS[3])]

    _driver(*_populator(current)).run()

    for table in cf.COMPONENTS:
        assert _keys(current, table, "permaticker = '1'") == [("1", "NEW", DAYS[2]), ("1", "NEW", DAYS[3])]
    assert _stale(current) == set()


def test_a_populate_keeps_two_companies_apart_when_a_ticker_passes_between_them(current):
    _rename(current)
    _sessions(current, "AAA", 7.0, DAYS[2:], "2025-01-04 18:00:00")
    _list(current, ("1", "NEW"), ("2", "DIV"), ("3", "SPL"), ("4", "AAA"))

    _driver(*_populator(current)).run()

    for table in cf.COMPONENTS:
        assert _keys(current, table, "permaticker IN ('1', '4')") == (
            [("1", "NEW", d) for d in DAYS] + [("4", "AAA", d) for d in DAYS[2:]])
    assert current.query(f"SELECT permaticker, close FROM {SPLIT} FINAL WHERE date = '{DAYS[3]}' "
                         "AND permaticker IN ('1', '4') ORDER BY permaticker").result_rows == [("1", 50.0), ("4", 7.0)]
    assert _stale(current) == set()


def test_a_populate_refuses_two_tickers_of_one_permaticker_before_it_writes(current):
    written = [_count(current, table) for table in cf.COMPONENTS]
    _admit(current, "SPL", "2")

    with pytest.raises(stock_key.RepeatedRowError, match=re.escape("DIV (permaticker 2); SPL (permaticker 2)")):
        _driver(*_populator(current)).run()

    assert [_count(current, table) for table in cf.COMPONENTS] == written


@pytest.mark.parametrize("admitted", [["NEW"], ["NEW", "OLD"]])
def test_a_table_keyed_by_permaticker_without_markers_is_updated_as_before(db, admitted):
    # sp500_membership_periods has no lastupdated or is_deleted, so a marker cannot be written to it.
    # Its ticker for a company may differ from the admitted one, and that is not a former ticker's row.
    target = "sp500_membership_periods"
    db.command(raw_table_ddl("sp500").strip().rstrip(";"))
    for statement in split_sql_statements(next(SCHEMA.glob(f"*-schema-{target}.sql")).read_text()):
        db.command(statement)
    db.command("INSERT INTO sp500 (date, action, ticker, name, lastupdated) VALUES "
               + ", ".join(f"('{d}', 'current', 'AAA', 'Alpha Co', now())" for d in DAYS))
    db.command("ALTER TABLE tickers UPDATE firstpricedate = '2020-01-02', lastpricedate = '2025-01-03' "
               "WHERE 1 SETTINGS mutations_sync = 2")
    ticker_gate.write_gate(db)
    specs = [s for s in discover_transform_specs() if s.target == target]
    pop = populate.DataPopulator()
    pop.client = db
    pop.allowed_transform_targets = {target}
    pop._get_transform_specs = lambda *args, **kwargs: specs
    pop.fingerprint_sources(today=NEW_DAY)

    _driver(pop, specs).run()
    db.command("ALTER TABLE admitted_tickers DELETE WHERE ticker = 'AAA' SETTINGS mutations_sync = 2")
    for ticker in admitted:
        db.command(f"INSERT INTO admitted_tickers (ticker, permaticker) VALUES ('{ticker}', '1')")

    _driver(pop, specs).run()

    assert db.query(f"SELECT permaticker, ticker, member_start_date, member_end_date FROM {target} FINAL"
                    ).result_rows == [("1", "AAA", DAYS[0], None)]


def test_a_marker_table_whose_view_cannot_take_a_part_is_refused(current):
    # Such a view would return every stock of the chunk once for each part.
    _sessions(current, "AAA", 51.0, DAYS[3:], "2025-01-04 18:00:00")
    pop, specs = _populator(current)
    driver = _driver(pop, specs)
    node = next(n for n in driver.nodes if n.target == SPLIT)
    node.spec.param_names = tuple(p for p in node.spec.param_names if p != "work_part")
    written = _count(current, SPLIT)

    with pytest.raises(ValueError, match=f"^{SPLIT} is replaced with deletion markers, so its view must limit its "
                                         "stocks to the parameters work_chunk and work_part$"):
        driver.run()

    assert _count(current, SPLIT) == written


def test_the_ticker_gate_check_does_not_count_marked_rows(current):
    current.command(f"INSERT INTO {CORE} (permaticker, ticker, date, lastupdated) VALUES ('9', 'HELD', '{DAYS[3]}', '{STAMP}')")
    assert ticker_gate.guard_counts(current, [(CORE, True)]) == [ticker_gate.GuardCount(CORE, 1, 1, 0)]

    replace_rows(current, CORE, scope="permaticker = '9'", selects=[], columns=[], build_id=9, key=("permaticker", "date"))

    assert ticker_gate.guard_counts(current, [(CORE, True)]) == [ticker_gate.GuardCount(CORE, 0, 0, 0)]


# --- a fill that records its state -----------------------------------------------------------


def _recorded(client, *argv: str) -> int:
    """A fill with --record on 6 January 2025."""
    return cf.run(cf._parser().parse_args([*argv, "--record"]), _scheduled(client))


def _scheduled(client):
    """A populator whose one scheduled transform reads daily_metrics and daily_prices by day, so both keep
    date pieces, as in the real schedule."""
    pop = populate.DataPopulator()
    pop.client, pop._lineage_today = client, NEW_DAY
    core = cf.specs_of([CORE])[CORE]
    by_day = replace(core, target="by_day", config={**core.config, "target": "by_day", "grain": "date"})
    pop._get_transform_specs = lambda *args, **kwargs: [by_day]
    return pop


def _state(client, table: str = CORE) -> list:
    return client.query("SELECT ticker, period_start, period_end, build_id FROM build_state FINAL "
                        f"WHERE table = '{table}' AND build_id != '' ORDER BY ticker, period_start").result_rows


def test_a_recorded_fill_leaves_nothing_to_build_off_hold(db):
    run = _recorded(db, "--tickers", "AAA,DIV,SPL")

    months = [(date(2024, 12, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 1, 31))]
    assert _state(db) == [(t, *month, str(run)) for t in ("AAA", "DIV", "SPL") for month in months]
    assert _stale(db) == set()


def test_a_close_corrected_after_a_recorded_fill_is_built_off_hold(db):
    _recorded(db, "--tickers", "AAA,DIV,SPL")

    _sessions(db, "AAA", 51.0, DAYS[3:], "2025-01-04 18:00:00")

    assert (SPLIT, "AAA", "2025-01") in _stale(db)
    assert {(table, ticker) for table, ticker, _ in _stale(db)} <= {(CORE, "AAA"), (SPLIT, "AAA")}


def test_a_period_the_dates_cut_is_not_recorded(db, capsys):
    _recorded(db, "--all", "--start", "2024-12-31", "--end", "2025-01-31", "--table", CORE)

    assert [row[:2] for row in _state(db)] == [(t, date(2025, 1, 1)) for t in ("AAA", "DIV", "SPL")]
    assert "a period only partly in 2024-12-31 to 2024-12-31 is not recorded" in capsys.readouterr().out
    assert {row for row in _stale(db) if row[0] == CORE} == {(CORE, t, "2024-12") for t in ("AAA", "DIV", "SPL")}


def test_a_stopped_recorded_fill_is_finished_and_recorded(db):
    with pytest.raises(ConnectionError):
        _recorded(Fails(db, CORE, 3, ConnectionError("gone")), "--tickers", "AAA", "--table", CORE)
    run = db.query("SELECT any(build_id) FROM lineage_work").result_rows[0][0]
    assert _state(db) == [("AAA", date(2025, 1, 1), date(2025, 1, 31), run)]

    _recorded(db, "--resume", run)

    assert _state(db) == [("AAA", date(2024, 12, 1), date(2024, 12, 31), run),
                          ("AAA", date(2025, 1, 1), date(2025, 1, 31), run)]


def test_a_fill_without_a_record_removes_the_state_of_the_rows_it_replaces(db):
    first = _recorded(db, "--tickers", "AAA,DIV", "--table", CORE)

    _fill(db, "--tickers", "AAA", "--table", CORE)

    assert _state(db) == [("DIV", date(2024, 12, 1), date(2024, 12, 31), str(first)),
                          ("DIV", date(2025, 1, 1), date(2025, 1, 31), str(first))]


def test_a_populate_keeps_the_state_of_a_table_on_hold(db):
    _recorded(db, "--tickers", "AAA", "--table", CORE)
    for table in ("sep", "sfp"):  # the ticker gate's prices, which a populate reads first
        db.command(raw_table_ddl(table).strip().rstrip(";"))
    db.command("INSERT INTO build_state (table, kind, ticker) VALUES ('gone_table', 'ticker_period', 'AAA')")
    pop = populate.DataPopulator()
    pop.client, pop._lineage_today = db, NEW_DAY
    pop._get_transform_specs = lambda *args, **kwargs: []

    pop._populate_lineage([], None, str(NEW_DAY), plan_only=False, manual=False)

    assert len(_state(db)) == 2
    assert _count(db, "build_state FINAL", "table = 'gone_table'") == 0


def test_the_year_s_rollover_does_not_wait_for_a_table_on_hold(db):
    _recorded(db, "--tickers", "AAA,DIV,SPL")
    db.command(f"SYSTEM START MERGES {CORE}")  # the merged year takes its build_id by an ALTER
    pop, specs = _populator(db)
    scheduled = [s for s in specs if s.target == CORE]
    # A populate first drops the state of tables that only the one on hold reads.
    lineage.drop_unscheduled_state(
        db, {*cf.COMPONENTS, *(p.table for p in fingerprints.source_plans(scheduled))}, lambda line: None)
    new_year = date(2026, 1, 2)
    effective = lineage.effective_today(db, new_year)
    driver = lineage.Driver(pop, scheduled, scheduled, effective, new_year,
                            bodies={f"xform_{CORE}": scheduled[0].body}, log=lambda line: None)

    assert driver.rollover() == new_year

    assert [row[1:3] for row in _state(db) if row[0] == "AAA"] == [
        (date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 1, 31))]
    assert [row[1] for row in _state(db, SPLIT) if row[0] == "AAA"] == [date(2025, 1, 1)]
    assert lineage.effective_today(db, new_year) == new_year


# --- the days a paper session finds loaded ---------------------------------------------------

RETURNS = "daily_total_return"
DECEMBER = ("--start", "2024-12-30", "--end", "2025-01-03")


def _loaded(client, day: date, *tables: str) -> set:
    return set(loaded_marker(client, tables or (CORE, SPLIT, RETURNS), day))


def _record_dates(client, *argv: str) -> int:
    pop = _scheduled(client)
    pop.fingerprint_sources(today=NEW_DAY)
    return cf.run(cf._parser().parse_args(["--record-dates", *(argv or DECEMBER)]), pop)


@pytest.fixture
def returns(db):
    """daily_total_return with a row for each stock and session."""
    ddl = split_sql_statements((SCHEMA / "217-schema-daily_total_return.sql").read_text())
    db.command(next(s for s in ddl if "CREATE TABLE" in s))
    db.command(f"INSERT INTO {RETURNS} (permaticker, ticker, date, closeadj, lastupdated) "
               "SELECT a.permaticker, p.ticker, p.date, p.close, p.lastupdated FROM daily_prices AS p FINAL "
               "INNER JOIN admitted_tickers AS a ON a.ticker = p.ticker")
    return db


def test_a_recorded_fill_of_every_stock_makes_its_days_loaded(db):
    _recorded(db, "--all", "--start", "2024-12-31", "--end", "2025-01-03")

    assert [_loaded(db, day) for day in DAYS] == [set(), {CORE, SPLIT}, {CORE, SPLIT}, {CORE, SPLIT}]


def test_days_filled_before_are_recorded_without_filling(returns):
    _fill(returns, "--all", *DECEMBER)
    rows = [_count(returns, table) for table in cf.ROW_SOURCES]
    assert _loaded(returns, DAYS[3]) == set()

    _record_dates(returns)

    assert [_loaded(returns, day) for day in DAYS] == [{CORE, SPLIT, RETURNS}] * 4
    assert _loaded(returns, date(2025, 1, 1)) == set()  # no session
    assert [_count(returns, table) for table in cf.ROW_SOURCES] == rows == [12, 12, 12]


def test_a_fill_of_some_stocks_makes_no_day_loaded(db):
    _recorded(db, "--tickers", "AAA,DIV")
    assert _loaded(db, DAYS[3]) == set()

    with pytest.raises(cf.FillError, match=f"{CORE} 2024-12-30: 1 of 3 stocks have no row, and 0 rows are not expected"):
        _record_dates(db, *DECEMBER, "--table", CORE)

    assert _loaded(db, DAYS[3]) == set()


def test_only_the_whole_days_of_a_range_are_recorded(db):
    _fill(db, "--all", "--start", "2025-01-02", "--end", "2025-01-03", "--table", CORE)

    with pytest.raises(cf.FillError, match="2024-12-31: 3 of 3 stocks have no row"):
        _record_dates(db, *DECEMBER, "--table", CORE)

    assert [_loaded(db, day) for day in DAYS] == [set(), set(), {CORE}, {CORE}]


def test_a_range_without_rows_is_refused(db):
    with pytest.raises(cf.FillError, match=f"{CORE}: no rows from 2023-01-01 to 2023-01-31"):
        _record_dates(db, "--start", "2023-01-01", "--end", "2023-01-31", "--table", CORE)


def test_a_day_its_source_is_not_loaded_for_is_not_recorded(db):
    _fill(db, "--all", *DECEMBER, "--table", CORE)
    pop = _scheduled(db)
    pop.fingerprint_sources(today=NEW_DAY)
    db.command(f"DELETE FROM build_state WHERE table = 'daily_metrics' AND kind = 'date' AND period_start = '{DAYS[3]}'")

    with pytest.raises(cf.FillError, match=f"{CORE} 2025-01-03: daily_metrics is not recorded as loaded"):
        cf.run(cf._parser().parse_args(["--record-dates", *DECEMBER, "--table", CORE]), pop)

    assert [_loaded(db, day) for day in DAYS] == [{CORE}, {CORE}, {CORE}, set()]


def test_a_later_fill_of_one_stock_renews_the_days_that_were_loaded(db):
    _recorded(db, "--all", "--start", "2025-01-02", "--end", "2025-01-03", "--table", CORE)
    before = [loaded_marker(db, [CORE], day) for day in DAYS]
    _insert(db, "daily_metrics_derived", [{"ticker": "AAA", "date": DAYS[3], "perf_5d": 9.5}], "2025-01-04 18:00:00")

    cf.run(cf._parser().parse_args(["--tickers", "AAA", "--table", CORE]), _scheduled(db))

    after = [loaded_marker(db, [CORE], day) for day in DAYS]
    assert after[:3] == before[:3] and before[:2] == [{}, {}]
    assert set(after[3]) == {CORE} and after[3] != before[3]
    _record_dates(db, "--start", "2025-01-02", "--end", "2025-01-03", "--table", CORE)
    assert [loaded_marker(db, [CORE], day) for day in DAYS] == after


def test_the_table_only_recorded_here_is_not_filled(db):
    with pytest.raises(cf.FillError, match="daily_total_return is not filled here"):
        _fill(db, "--tickers", "AAA", "--table", RETURNS)


def test_off_hold_the_driver_keeps_the_date_pieces_too(db):
    pop, specs = _populator(db)
    for path in (SCHEMA / "214-schema-screener_core_daily.sql", SCHEMA / "215-schema-screener_split_prices_daily.sql"):
        db.command(next(s for s in split_sql_statements(path.read_text()) if "CREATE VIEW" in s))
    driver = _driver(pop, specs)

    driver.run()

    assert [node.date_pieces for node in driver.nodes] == [True, True]
    assert _loaded(db, DAYS[3]) == {CORE, SPLIT}
