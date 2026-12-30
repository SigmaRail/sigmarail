"""The ticker gate, its report and its guard (ADR 0135), on synthetic rows in ``clickhouse local``.

One synthetic world: a ticker list with each kind of row the record names, corporate actions
for two merged blank-check companies (one by its merger action, one by a ticker change after
its unit split), stock and fund prices with two tickers the list does not name, and derived
tables for the guard. The gate is the schema file as written, with mapping version 2 seeded.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail import database, fingerprints, lineage, populate, ticker_gate
from sigmarail.lineage import code_fingerprint
from sigmarail.populate import DataPopulator, discover_transform_specs
from sigmarail.sql_script import split_sql_statements
from sigmarail_spec.lang.point_in_time import POINT_IN_TIME, shipped_transforms
from tests.support.ticker_gate import GATE_FILE, gate_sql, gate_statements, gate_write_sql, raw_table_ddl

needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

TICKER_COLUMNS = "(`table`, permaticker, ticker, category, siccode)"
TICKERS = [
    # admitted
    ("SEP", "1", "AAA", "Domestic Common Stock", "3571"),
    ("SEP", "2", "ADRX", "ADR Common Stock", "3571"),
    ("SFP", "3", "FND", "ETF", ""),
    ("SFP", "4", "MFND", "MF", ""),
    ("SEP", "5", "UNT", "UNIT", "6792"),            # a royalty trust
    ("SEP", "6", "MRG", "Domestic Common Stock", "7372"),
    ("SEP", "7", "SPL", "Domestic Common Stock", "7372"),
    ("SEP", "8", "NOL", "Domestic Common Stock", "7372"),
    # held out
    ("SEP", "9", "WRT", "Domestic Common Stock Warrant", ""),
    ("SEP", "10", "PRF", "Domestic Preferred Stock", ""),
    ("SEP", "11", "BLK", "Domestic Common Stock", "6770.0"),  # blank check, whatever its category
    ("SEP", "12", "ODD", "Odd Category", ""),
    ("SEP", "13", "BLNK", "", ""),
    ("SF1", "14", "SFO", "Domestic Common Stock", "3571"),
]
ACTIONS = [
    # MRG: listed, then its merger action; the window ends the day before the merger.
    ("2021-03-01", "listed", "MRG", ""),
    ("2021-09-15", "spacmerger", "MRG", ""),
    # SPL: listed, split from its unit SPLU, then a ticker change within 1,100 days.
    ("2020-01-02", "listed", "SPL", ""),
    ("2020-02-01", "tickerchangefrom", "SPL", "SPLU"),
    ("2020-02-01", "tickerchangeto", "SPL", "SPL"),
    ("2020-06-01", "tickerchangefrom", "SPL", "OLDSPAC"),
    # NOL: a merger action but no listing: no window.
    ("2022-05-05", "spacmerger", "NOL", ""),
]
PRICES = {
    "sep": [("AAA", "2021-01-04"), ("MRG", "2021-09-14"), ("MRG", "2021-09-15"), ("GHOST", "2021-01-04"),
            ("WRT", "2021-01-04")],
    "sfp": [("FND", "2021-01-04"), ("ORPH", "2021-01-04")],
}
DERIVED = """
CREATE TABLE derived_x (ticker String, date Date) ENGINE = MergeTree ORDER BY (ticker, date);
INSERT INTO derived_x VALUES ('AAA','2021-01-04'),('WRT','2021-01-04'),('GHOST','2021-01-04'),
  ('GHOST','2021-01-05'),('MRG','2021-09-14'),('MRG','2021-09-15'),('SPL','2020-01-02');
CREATE TABLE derived_nodate (ticker String) ENGINE = MergeTree ORDER BY ticker;
INSERT INTO derived_nodate VALUES ('AAA');
CREATE TABLE derived_clean (ticker String, date Date) ENGINE = MergeTree ORDER BY (ticker, date);
INSERT INTO derived_clean VALUES ('AAA','2021-01-04'),('SPL','2020-06-01');
CREATE TABLE no_ticker (symbol String) ENGINE = MergeTree ORDER BY symbol;
"""


def _values(rows) -> str:
    return ",".join("(" + ",".join(f"'{v}'" for v in row) + ")" for row in rows)


def _sources() -> str:
    """The gate's schema and source rows; the stored gate is not written yet."""
    sql = raw_table_ddl("tickers") + raw_table_ddl("sep") + raw_table_ddl("sfp") + gate_sql()
    sql += f"INSERT INTO tickers {TICKER_COLUMNS} VALUES {_values(TICKERS)};\n"
    sql += f"INSERT INTO actions (date, action, ticker, contraticker) VALUES {_values(ACTIONS)};\n"
    for table, rows in PRICES.items():
        sql += f"INSERT INTO {table} (ticker, date) VALUES {_values(rows)};\n"
    return sql + DERIVED


def _world() -> str:
    """The sources, and the stored gate written from them as a run writes it (rule 12)."""
    return _sources() + gate_write_sql()


def _cell(text: str, kind: str):
    if text == "\\N":
        return None
    if "Date" in kind:
        return date.fromisoformat(text)
    if "Int" in kind:
        return int(text)
    if kind.startswith("Array"):
        return [v.strip("'") for v in text.strip("[]").split(",") if v]
    return text


class _Result:
    def __init__(self, result_rows):
        self.result_rows = result_rows


class LocalClient:
    """A ClickHouse client over ``clickhouse local``: the world, then one query, each call."""

    def __init__(self, world: str):
        self.world = world
        self.settings = []

    def query(self, sql, settings=None, parameters=None):
        self.settings.append(settings)
        args = ["clickhouse", "local", "--multiquery"]
        for name, value in (parameters or {}).items():
            args.append(f"--param_{name}=[" + ",".join(f"'{v}'" for v in value) + "]")
        done = subprocess.run(
            args, input=self.world + sql + " FORMAT TSVWithNamesAndTypes;",
            capture_output=True, text=True, timeout=120,
        )
        assert done.returncode == 0, done.stderr[:2000]
        lines = done.stdout.splitlines()
        kinds = lines[1].split("\t")
        return _Result([[_cell(v, k) for v, k in zip(line.split("\t"), kinds)] for line in lines[2:]])


@pytest.fixture(scope="module")
def client():
    return LocalClient(_world())


@needs_local
def test_the_gate_admits_only_the_mapped_types_of_the_price_lists_with_each_shell_window(client):
    rows = client.query(
        "SELECT ticker, security_type, shell_from, admitted_from FROM admitted_tickers ORDER BY ticker"
    ).result_rows
    assert rows == ADMITTED


# --- the stored gate (rule 12) ---------------------------------------------------------------------

ADMITTED = [
    ["AAA", "common_stock", None, None],
    ["ADRX", "adr", None, None],
    ["FND", "etf", None, None],
    ["MFND", "other", None, None],
    ["MRG", "common_stock", date(2021, 3, 1), date(2021, 9, 15)],
    ["NOL", "common_stock", None, None],
    ["SPL", "common_stock", date(2020, 1, 2), date(2020, 6, 1)],
    ["UNT", "unit", None, None],
]
_STORED = "SELECT ticker, security_type, shell_from, admitted_from FROM admitted_tickers ORDER BY ticker"
#: Rows stored, rows defined, rows only stored, rows only defined; then the same for the columns.
_STORED_AGAINST_DEFINITION = """
SELECT (SELECT count() FROM admitted_tickers), (SELECT count() FROM admitted_tickers_definition),
       (SELECT count() FROM (SELECT * FROM admitted_tickers EXCEPT SELECT * FROM admitted_tickers_definition)),
       (SELECT count() FROM (SELECT * FROM admitted_tickers_definition EXCEPT SELECT * FROM admitted_tickers)),
       (SELECT count() FROM system.columns WHERE database = currentDatabase() AND table = 'admitted_tickers'),
       (SELECT count() FROM system.columns WHERE database = currentDatabase() AND table = 'admitted_tickers_definition'),
       (SELECT count() FROM (
            SELECT name, type, position FROM system.columns
            WHERE database = currentDatabase() AND table = 'admitted_tickers'
            EXCEPT
            SELECT name, type, position FROM system.columns
            WHERE database = currentDatabase() AND table = 'admitted_tickers_definition'))
"""
_GATE_OBJECTS = (
    "SELECT name, engine FROM system.tables WHERE database = currentDatabase() "
    "AND name LIKE 'admitted\\_tickers%' ORDER BY name"
)


@needs_local
def test_the_write_stores_the_definitions_rows_and_columns_and_nothing_else():
    """Rule 12 (a): after the write, the stored rows equal the definition's."""
    def rows(script: str, query: str):
        return LocalClient(script).query(query).result_rows

    unwritten, written = _sources(), _sources() + gate_write_sql()
    assert rows(unwritten, _STORED) == [], "the schema file's table holds no row until a run writes it"
    assert rows(written, _STORED) == ADMITTED
    ((columns,),) = rows(unwritten, "SELECT count() FROM system.columns WHERE database = currentDatabase() "
                                    "AND table = 'admitted_tickers_definition'")
    assert columns > 4, "the ticker list's columns and the gate's"
    assert rows(written, _STORED_AGAINST_DEFINITION) == [[8, 8, 0, 0, columns, columns, 0]]
    assert rows(written, _GATE_OBJECTS) == [
        ["admitted_tickers", "MergeTree"], ["admitted_tickers_definition", "View"],
    ], "the table the write filled is dropped after the swap"
    # The rows are stored: a ticker listed after the write is in the definition, and in the stored
    # gate only once the next run writes it.
    listed = f"INSERT INTO tickers {TICKER_COLUMNS} VALUES ('SEP','20','NEWT','Domestic Common Stock','3571');\n"
    assert rows(written + listed, _STORED) == ADMITTED
    assert rows(written + listed, _STORED_AGAINST_DEFINITION) == [[8, 9, 0, 1, columns, columns, 0]]
    again = rows(written + listed + gate_write_sql(), _STORED)
    assert again == sorted(ADMITTED + [["NEWT", "common_stock", None, None]])
    assert rows(written + listed + gate_write_sql(), _STORED_AGAINST_DEFINITION) == [[9, 9, 0, 0, columns, columns, 0]]


# --- the schema file's view-to-table step, through the schema loader (rule 12) -------------------

SCHEMA_DB = "t1327_gate_schema"


def _connect(database_name=None):
    import clickhouse_connect

    return clickhouse_connect.get_client(
        host=os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"]),
        username="default", password="", database=database_name or "default",
    )


@pytest.fixture
def schema_db(sigmarail_clickhouse_service, tmp_path, monkeypatch):
    """An empty database the schema loader fills from the gate's file and its two source tables."""
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    sources = tmp_path / "001-schema-sources.sql"
    sources.write_text(raw_table_ddl("tickers") + raw_table_ddl("actions"), encoding="utf-8")
    names = ("tickers", "actions", "security_type_map")
    contract = [table for table in database.get_schema_contract() if table["name"] in names]
    assert [table["name"] for table in contract] == sorted(names, key=[t["name"] for t in contract].index)
    config = SimpleNamespace(**vars(database.get_database_config()))
    config.database = SCHEMA_DB
    monkeypatch.setattr(database, "get_schema_files", lambda modules=None: [sources, GATE_FILE])
    monkeypatch.setattr(database, "get_schema_contract", lambda modules=None: contract)
    monkeypatch.setattr(database, "get_database_config", lambda: config)
    monkeypatch.setattr(database, "get_client", lambda *args, **kwargs: _connect(SCHEMA_DB))
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {SCHEMA_DB}")
    admin.command(f"CREATE DATABASE {SCHEMA_DB}")
    yield _connect(SCHEMA_DB)
    admin.command(f"DROP DATABASE IF EXISTS {SCHEMA_DB}")


_TABLE_AND_DEFINITION = [("admitted_tickers", "MergeTree"), ("admitted_tickers_definition", "View")]


def _gate_objects(client):
    return [tuple(row) for row in client.query(_GATE_OBJECTS).result_rows]


def _stored_tickers(client):
    return [tuple(row) for row in client.query(
        "SELECT ticker, security_type FROM admitted_tickers ORDER BY ticker").result_rows]


@pytest.mark.integration
def test_the_schema_files_take_a_fresh_database_and_one_with_the_old_view_to_the_table(schema_db):
    """Rule 12: the view under the old name is dropped once, only while the name is a view; the
    table is created when none exists; re-applying the files never empties it."""
    assert database.load_schema(), "a fresh database"
    assert _gate_objects(schema_db) == _TABLE_AND_DEFINITION
    assert _stored_tickers(schema_db) == [], "empty until a run's first write"

    schema_db.command(
        f"INSERT INTO tickers {TICKER_COLUMNS} VALUES ('SEP','1','AAA','Domestic Common Stock','3571'), "
        "('SEP','2','WAR','Domestic Common Stock Warrant','3571'), ('SFP','3','FND','ETF','')")
    ticker_gate.write_gate(schema_db)
    written = [("AAA", "common_stock"), ("FND", "etf")]
    assert _stored_tickers(schema_db) == written

    assert database.load_schema(), "the files applied again"
    assert _gate_objects(schema_db) == _TABLE_AND_DEFINITION
    assert _stored_tickers(schema_db) == written, "re-applying keeps the stored rows"

    # A database from before rule 12: the gate is a view under the name, with a view reading it.
    schema_db.command("DROP TABLE admitted_tickers")
    schema_db.command("DROP VIEW admitted_tickers_definition")
    schema_db.command("CREATE VIEW admitted_tickers AS SELECT * FROM tickers FINAL WHERE ticker = 'WAR'")
    assert _gate_objects(schema_db) == [("admitted_tickers", "View")]
    assert database.load_schema(), "a database that holds the view"
    assert _gate_objects(schema_db) == _TABLE_AND_DEFINITION
    assert _stored_tickers(schema_db) == [], "the view's rows are not copied: the next run writes the table"
    ticker_gate.write_gate(schema_db)
    assert _stored_tickers(schema_db) == written
    assert _gate_objects(schema_db) == _TABLE_AND_DEFINITION, "the write leaves no table of its own behind"


_SQL_ROOT = Path(ticker_gate.__file__).resolve().parent / "sql"
_PACKAGE = Path(ticker_gate.__file__).resolve().parent
#: A statement that creates, fills, empties, alters, swaps, renames or drops the stored gate.
_GATE_WRITE = re.compile(
    r"(?is)\b(?:INSERT\s+INTO|TRUNCATE(?:\s+TABLE)?(?:\s+IF\s+EXISTS)?|ALTER\s+TABLE|"
    r"DROP\s+(?:TABLE|VIEW)(?:\s+IF\s+EXISTS)?|"
    r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:MATERIALIZED\s+VIEW|TABLE|VIEW)(?:\s+IF\s+NOT\s+EXISTS)?|"
    r"(?:EXCHANGE|RENAME)\s+TABLES?\b[^;]*?(?:\bAND|\bTO|,)|EXCHANGE\s+TABLES|RENAME\s+TABLE|\bTO)"
    r"\s+`?(?:admitted_tickers(?!_)\b|\{(?:ticker_gate\.)?GATE_VIEW\})"
)


def test_only_the_gate_file_names_the_definition_and_only_ticker_gate_writes_the_stored_gate():
    """Rule 12 (d)."""
    sql_files = sorted(_SQL_ROOT.rglob("*.sql"))
    assert ticker_gate.GATE_SCHEMA_FILE in sql_files and len(sql_files) > 30
    names_definition = [p.name for p in sql_files if "admitted_tickers_definition" in p.read_text()]
    assert names_definition == [ticker_gate.GATE_SCHEMA_FILE.name]
    python = sorted(_PACKAGE.rglob("*.py"))
    assert [p.name for p in python
            if re.search(r"admitted_tickers_definition|GATE_DEFINITION", p.read_text())] == ["ticker_gate.py"]
    # The stored gate's writers: the schema file's view-to-table step, and the write in ticker_gate.py.
    writers = {
        p.name: [" ".join(m.group(0).split()) for m in _GATE_WRITE.finditer(p.read_text())]
        for p in [*sql_files, *python]
    }
    assert {name: found for name, found in writers.items() if found} == {
        ticker_gate.GATE_SCHEMA_FILE.name: [
            "DROP VIEW IF EXISTS admitted_tickers", "CREATE TABLE IF NOT EXISTS admitted_tickers",
        ],
        "ticker_gate.py": ["EXCHANGE TABLES {GATE_NEW} AND {GATE_VIEW}"],
    }
    assert ticker_gate.WRITE_SQL == (
        "DROP TABLE IF EXISTS admitted_tickers_new",
        "CREATE TABLE admitted_tickers_new ENGINE = MergeTree ORDER BY ticker AS SELECT * FROM admitted_tickers_definition",
        "EXCHANGE TABLES admitted_tickers_new AND admitted_tickers",
        "DROP TABLE admitted_tickers_new",
    )
    # The scan sees a write wherever one is added.
    for write in ("INSERT INTO admitted_tickers SELECT 1", "TRUNCATE TABLE admitted_tickers",
                  "ALTER TABLE admitted_tickers DELETE WHERE 1", "DROP TABLE IF EXISTS admitted_tickers",
                  "EXCHANGE TABLES x AND admitted_tickers", "EXCHANGE TABLES admitted_tickers AND x",
                  "RENAME TABLE x TO admitted_tickers", 'f"INSERT INTO {GATE_VIEW} SELECT 1"',
                  'f"TRUNCATE TABLE {ticker_gate.GATE_VIEW}"'):
        assert _GATE_WRITE.search(write), write
    for read in ("SELECT ticker FROM admitted_tickers", "JOIN admitted_tickers AS g ON g.ticker = t.ticker",
                 "INSERT INTO admitted_tickers_new SELECT 1", "DROP VIEW IF EXISTS admitted_tickers_definition"):
        assert not _GATE_WRITE.search(read), read


@needs_local
def test_the_report_names_unlisted_tickers_unmapped_categories_and_each_window(client):
    report = ticker_gate.gate_report(client)
    assert report.lines() == [
        "Held out with no ticker-list entry, from the stock prices: 1 ticker: GHOST.",
        "Held out with no ticker-list entry, from the fund prices: 1 ticker: ORPH.",
        "Held out because the security-type mapping does not name the category: "
        "a blank category (1 ticker); 'Odd Category' (1 ticker).",
        "Shell months held out: 2 tickers, each from its listing to the day before its merger.",
        "  MRG: 2021-03-01 to 2021-09-14.",
        "  SPL: 2020-01-02 to 2020-05-31.",
    ]
    assert client.settings[-3:] == [ticker_gate.QUERY_SETTINGS] * 3


@needs_local
def test_the_shell_days_are_every_day_from_the_listing_to_the_day_before_the_merger(client):
    rows = client.query(
        f"SELECT ticker, min(day), max(day), count(), uniqExact(day) FROM ({ticker_gate.SHELL_DAYS_SQL}) "
        "GROUP BY ticker ORDER BY ticker"
    ).result_rows
    # MRG: 31 + 30 + 31 + 30 + 31 + 31 days of March to August and 14 of September 2021.
    # SPL: 30 days of January 2020 from the 2nd, then 29 + 31 + 30 + 31 to the end of May.
    assert rows == [
        ["MRG", date(2021, 3, 1), date(2021, 9, 14), 198, 198],
        ["SPL", date(2020, 1, 2), date(2020, 5, 31), 151, 151],
    ]


@needs_local
def test_the_shell_days_are_cut_into_pieces_by_ticker_and_period_and_by_date(client):
    """ADR 0135 rule 11: months in the current and previous year, years before, and each date."""
    def pieces(today, kind):
        return [tuple(row) for row in client.query(
            "SELECT `table`, ticker, period_start, period_end FROM "
            f"({fingerprints.shell_day_pieces_sql(today)}) WHERE kind = '{kind}' ORDER BY ticker, period_start"
        ).result_rows]

    ends = {1: 31, 2: 29, 3: 31, 4: 30, 5: 31}
    assert pieces(date(2021, 12, 31), "ticker_period") == (
        [("admitted_tickers", "MRG", date(2021, m, 1), date(2021, m, 31 if m in (3, 5, 7, 8) else 30))
         for m in range(3, 10)]
        + [("admitted_tickers", "SPL", date(2020, m, 1), date(2020, m, ends[m])) for m in range(1, 6)]
    )
    assert pieces(date(2026, 12, 7), "ticker_period") == [
        ("admitted_tickers", "MRG", date(2021, 1, 1), date(2021, 12, 31)),
        ("admitted_tickers", "SPL", date(2020, 1, 1), date(2020, 12, 31)),
    ]
    by_date = pieces(date(2026, 12, 7), "date")
    assert len(by_date) == 198 + 151
    assert by_date[0] == ("admitted_tickers", "", date(2020, 1, 2), date(2020, 1, 2))
    assert by_date[-1] == ("admitted_tickers", "", date(2021, 9, 14), date(2021, 9, 14))
    assert all(start == end for _, _, start, end in by_date)

    # A piece's fingerprint is the hash of its sorted (ticker, day) hashes: one pair for a date.
    fp, expected, year_fp, month_fp = client.query(
        "SELECT anyIf(fp, kind = 'date' AND period_start = '2021-09-14'), "
        "cityHash64([cityHash64('MRG', toDate('2021-09-14'))]), "
        "anyIf(fp, kind = 'ticker_period' AND ticker = 'MRG'), "
        "(SELECT cityHash64(arraySort(groupArray(cityHash64('MRG', toDate('2021-03-01') + number)))) "
        "FROM numbers(198)) "
        f"FROM ({fingerprints.shell_day_pieces_sql(date(2026, 12, 7))})"
    ).result_rows[0]
    assert fp == expected and fp != 0
    assert year_fp == month_fp and year_fp != 0


def test_an_empty_report_says_so_in_three_sentences():
    assert ticker_gate.GateReport((), (), ()).lines() == [
        "Every ticker in the stock and fund prices has a ticker-list entry.",
        "The security-type mapping names every category in the ticker list.",
        "No ticker has shell months held out.",
    ]


@needs_local
def test_the_guard_counts_held_out_tickers_and_window_rows_in_each_derived_table(client):
    tables = ticker_gate.guarded_tables(client, ["derived_x", "derived_nodate", "derived_clean", "no_ticker", "absent"])
    assert tables == [("derived_clean", True), ("derived_nodate", False), ("derived_x", True)]
    counts = ticker_gate.guard_counts(client, tables)
    # derived_x: WRT and GHOST held out (GHOST's two rows count once); MRG on 14 September and
    # SPL on 2 January are inside their windows. SPL on 1 June is its merger date: admitted.
    assert counts == [
        ticker_gate.GuardCount("derived_clean", 0, 0, 0),
        ticker_gate.GuardCount("derived_nodate", 0, 0, 0),
        ticker_gate.GuardCount("derived_x", 2, 3, 2),
    ]
    assert ticker_gate.guard_message(counts) == (
        "The populate failed the ticker gate check: 1 derived table holds rows the gate excludes: "
        "derived_x (2 held-out tickers with 3 rows, 2 rows in a shell window). Rebuild each table named, or "
        "delete its held-out rows, then run the populate again."
    )
    assert ticker_gate.guard_message(counts[:2]) is None


WEEKLY = """
CREATE TABLE {name} (ticker String, date Date) ENGINE = MergeTree ORDER BY (ticker, date);
INSERT INTO {name} VALUES {rows};
"""
# MRG's window is 2021-03-01 (a Monday) to its merger on Wednesday 2021-09-15; SPL's is Thursday
# 2020-01-02 to its merger on Monday 2020-06-01. Each row is dated its week's Monday.
KEPT_WEEKS = [
    ("AAA", "2021-01-04"),
    ("MRG", "2021-02-22"),   # the week before the listing
    ("MRG", "2021-09-13"),   # the merger's week: Monday and Tuesday in the window, built from Wednesday on
    ("MRG", "2021-09-20"),
    ("SPL", "2019-12-30"),   # the listing's week: its Monday is before the window
    ("SPL", "2020-06-01"),   # the merger's own Monday
]
SHELL_WEEKS = [
    ("MRG", "2021-03-01"),   # Monday 1 to Sunday 7 March: the window's first week
    ("MRG", "2021-09-06"),   # Monday 6 to Sunday 12 September: the last week wholly before the merger
    ("SPL", "2020-05-25"),   # Monday 25 to Sunday 31 May: ends the day before the merger
]


@needs_local
@pytest.mark.parametrize("table", sorted(ticker_gate.WEEK_DATED_TABLES))
def test_the_guard_counts_a_weekly_row_only_when_its_whole_week_is_in_the_window(table):
    """ADR 0135 rule 8: the merger week's row, dated a Monday inside the window, is kept."""
    kept = LocalClient(_world() + WEEKLY.format(name=table, rows=_values(KEPT_WEEKS)))
    assert ticker_gate.guard_counts(kept, [(table, True)]) == [ticker_gate.GuardCount(table, 0, 0, 0)]

    both = LocalClient(_world() + WEEKLY.format(name=table, rows=_values(KEPT_WEEKS + SHELL_WEEKS)))
    assert ticker_gate.guard_counts(both, [(table, True)]) == [ticker_gate.GuardCount(table, 0, 0, 3)]


@needs_local
def test_the_guard_counts_a_daily_row_on_the_merger_weeks_monday():
    # The same rows in a table dated by the day: MRG's Monday 13 September is a shell day, so it
    # counts with the three shell weeks' Mondays.
    daily = LocalClient(_world() + WEEKLY.format(name="derived_daily", rows=_values(KEPT_WEEKS + SHELL_WEEKS)))
    assert ticker_gate.guard_counts(daily, [("derived_daily", True)]) == [
        ticker_gate.GuardCount("derived_daily", 0, 0, 4)
    ]


def _schema_tables() -> dict[str, str]:
    """Each stored table of the schema files, with its column lines."""
    tables = {}
    for path in sorted(ticker_gate.GATE_SCHEMA_FILE.parent.glob("*.sql")):
        for name, columns in re.findall(
            r"CREATE TABLE IF NOT EXISTS\s+`?(\w+)`?\s*\((.*?)\n\)\s*\n?\s*ENGINE", path.read_text(), re.S
        ):
            tables[name] = columns
    return tables


def test_the_week_dated_tables_are_the_ticker_tables_whose_date_is_a_weeks_monday():
    """Every stored table with a ticker whose ``date`` column says it is a week's Monday."""
    weekly = set()
    for name, columns in _schema_tables().items():
        dated = re.search(r"^\s*`date`\s+Date\b[^\n]*COMMENT\s+'([^\n]*)'", columns, re.M)
        if dated and re.search(r"^\s*`ticker`\s", columns, re.M) and re.search(r"\bMonday\b", dated.group(1)):
            weekly.add(name)
    assert weekly == {"ema_weekly", "weekly_metrics", "weekly_metrics_derived"}
    assert ticker_gate.WEEK_DATED_TABLES == weekly


def test_the_guard_message_names_every_failing_table():
    counts = [ticker_gate.GuardCount("a", 1, 1, 0), ticker_gate.GuardCount("b", 0, 0, 3),
              ticker_gate.GuardCount("c", 0, 0, 0)]
    assert ticker_gate.guard_message(counts) == (
        "The populate failed the ticker gate check: 2 derived tables hold rows the gate excludes: "
        "a (1 held-out ticker with 1 row, 0 rows in a shell window); b (0 held-out tickers with 0 rows, 3 rows "
        "in a shell window). Rebuild each table named, or delete its held-out rows, then run the populate again."
    )


@needs_local
def test_the_populate_fails_when_a_transform_target_holds_a_held_out_ticker():
    # daily_metrics is a transform target; a warrant's row in it fails the run, whichever run wrote it.
    world = _world() + (
        "CREATE TABLE daily_metrics (ticker String, date Date) ENGINE = MergeTree ORDER BY ticker;\n"
        "INSERT INTO daily_metrics VALUES ('AAA','2021-01-04'),('WRT','2021-01-04');\n"
    )
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = LocalClient(world)
    pop.modules = []
    pop.build_id = 7
    with pytest.raises(RuntimeError) as failed:
        pop._check_ticker_gate()
    assert str(failed.value) == (
        "The populate failed the ticker gate check: 1 derived table holds rows the gate excludes: "
        "daily_metrics (1 held-out ticker with 1 row, 0 rows in a shell window). Rebuild each table named, or "
        "delete its held-out rows, then run the populate again."
    )


@needs_local
def test_the_populate_leaves_a_table_on_hold_out_of_the_check_and_says_so(capsys):
    # No populate writes screener_vcp_pivot_daily, so its old rows must not fail every run.
    # A table that is not on hold still fails beside it.
    held = (
        "CREATE TABLE screener_vcp_pivot_daily (ticker String, date Date) ENGINE = MergeTree ORDER BY ticker;\n"
        "INSERT INTO screener_vcp_pivot_daily VALUES ('AAA','2021-01-04'),('WRT','2021-01-04');\n"
    )
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = LocalClient(_world() + held)
    pop.modules = []
    pop.build_id = 7
    pop._check_ticker_gate()
    assert "screener_vcp_pivot_daily is on hold, so the ticker gate check leaves it out." in capsys.readouterr().out

    pop.client = LocalClient(_world() + held + (
        "CREATE TABLE daily_metrics (ticker String, date Date) ENGINE = MergeTree ORDER BY ticker;\n"
        "INSERT INTO daily_metrics VALUES ('WRT','2021-01-04');\n"
    ))
    with pytest.raises(RuntimeError, match="1 derived table holds rows the gate excludes: daily_metrics "):
        pop._check_ticker_gate()


# Tables of a run whose build is 7. Build 5 is an earlier run's: it left three excluded rows, a
# warrant's, an unlisted ticker's and one in MRG's shell window. MRG's merger was on 15 September.
RUN = 7
BUILT = """
CREATE TABLE {name} (ticker String, date Date, build_id UInt64) ENGINE = MergeTree ORDER BY (ticker, date);
INSERT INTO {name} VALUES ('AAA','2021-01-04',7),('MRG','2021-09-20',7),('WRT','2021-01-04',5),
  ('GHOST','2021-01-05',5),('MRG','2021-09-06',5){own};
"""
#: Two warrant rows, the first dated the January before the others, and one shell-window row.
OWN_ROWS = ",('WRT','2020-01-06',7),('WRT','2021-01-11',7),('MRG','2021-08-30',7)"
UNDATED = """
CREATE TABLE sp500_membership_periods (ticker String, build_id UInt64) ENGINE = MergeTree ORDER BY ticker;
INSERT INTO sp500_membership_periods VALUES ('AAA',7),('WRT',5),('GHOST',7);
"""
SNAPSHOT = "ticker_classification_daily"
LEFT_ROWS = "(2 held-out tickers with 2 rows, 1 row in a shell window)"
SNAPSHOT_KEPT = (
    f"Ticker gate check: 1 snapshot table holds rows the gate excludes: {SNAPSHOT} {LEFT_ROWS}. A snapshot is "
    "written once and no run rebuilds or deletes it, so rows from earlier runs do not fail this one. They stay "
    "until the owner approves removing them."
)
WROTE = (
    "The populate failed the ticker gate check: this run wrote rows the gate excludes: {tables}. The transform of "
    "each table named does not apply the ticker gate: correct it, then run the populate again."
)


def _built(name: str, own: str = "") -> str:
    return BUILT.format(name=name, own=own)


def _gate_populator(*tables: str) -> DataPopulator:
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = LocalClient(_world() + "".join(tables))
    pop.modules = []
    pop.build_id = RUN
    return pop


def _failure(pop: DataPopulator, **run) -> str:
    with pytest.raises(RuntimeError) as failed:
        pop._check_ticker_gate(**run)
    return str(failed.value)


@needs_local
def test_a_limited_run_reports_the_excluded_rows_of_earlier_runs_and_passes(capsys):
    _gate_populator(_built("daily_metrics"))._check_ticker_gate(limited=True)
    assert (
        f"Ticker gate check: 1 derived table holds rows the gate excludes: daily_metrics {LEFT_ROWS}. "
        "This run was limited to some dates or tickers, so rows from earlier runs do "
        "not fail it. The next history run or full populate rebuilds what is stale and fails on any that are left."
    ) in capsys.readouterr().out


@needs_local
@pytest.mark.parametrize("table", ["daily_metrics", "weekly_metrics"])
def test_a_limited_run_fails_for_every_excluded_row_it_wrote_whatever_its_date(table):
    """All three of its rows count, in a daily and in a weekly table; the earlier run's three do not."""
    assert _failure(_gate_populator(_built(table, OWN_ROWS)), limited=True) == WROTE.format(tables=f"{table} (3 rows)")


@needs_local
def test_a_limited_run_fails_for_an_excluded_row_it_wrote_to_a_table_without_a_date():
    message = _failure(_gate_populator(UNDATED), limited=True)
    assert message == WROTE.format(tables="sp500_membership_periods (1 row)")


@needs_local
def test_a_weekly_row_a_limited_run_wrote_in_the_mergers_week_is_not_excluded():
    # Dated Monday 13 September, inside the window, but built from Wednesday's merger on.
    _gate_populator(_built("weekly_metrics", ",('MRG','2021-09-13',7)"))._check_ticker_gate(limited=True)


@needs_local
def test_rows_the_driver_restamped_are_reported_and_do_not_fail_a_limited_run(capsys):
    """The driver gave the January 2020 piece of weekly_metrics this run's build_id: its warrant row can
    be an earlier run's. The other two rows, and the same stretch of another table, still count."""
    restamped = {"weekly_metrics": [(date(2020, 1, 1), date(2020, 1, 31))]}
    pop = _gate_populator(_built("weekly_metrics", OWN_ROWS), _built("daily_metrics", OWN_ROWS))
    assert _failure(pop, limited=True, restamped=restamped) == WROTE.format(
        tables="daily_metrics (3 rows); weekly_metrics (2 rows)")

    only = _gate_populator(_built("weekly_metrics", ",('WRT','2020-01-06',7)"))
    capsys.readouterr()
    only._check_ticker_gate(limited=True, restamped=restamped)
    assert "weekly_metrics (2 held-out tickers with 3 rows, 1 row in a shell window)" in capsys.readouterr().out


def test_every_table_with_a_ticker_that_a_transform_writes_shows_which_run_wrote_a_row():
    """Without a ``build_id`` a limited run could not be failed for a row it wrote (rule 8)."""
    targets = {spec.target for spec in discover_transform_specs() if spec.target}
    tables = {name: columns for name, columns in _schema_tables().items()
              if name in targets and re.search(r"^\s*`?ticker`?\s", columns, re.M)}
    assert SNAPSHOT in tables and "sp500_membership_periods" in tables
    assert [name for name, columns in tables.items() if not re.search(r"\bbuild_id\b", columns)] == []


# --- a history run and the snapshot table (#1681) --------------------------------------------------

@pytest.fixture
def history_run(monkeypatch, tmp_path):
    """``run(*tables)``: the real ``main()`` of a history run whose transforms wrote ``tables``.

    Returns its exit code, whether it refreshed the screens, and its last line's outcome and error in
    populate-runs.jsonl. The transforms and the source fingerprints are left out; the gate check is
    the real one, on ``clickhouse local``."""
    class Driver:
        nodes, results = [], []

        def __init__(self, *args, **kwargs):
            self.restamped = {}

        def plan(self):
            return []

        def run(self, admit=None):
            pass

        def rollover(self):
            pass

    monkeypatch.setenv("SIGMARAIL_SKIP_SCHEMA", "1")
    monkeypatch.setenv("SIGMARAIL_LOG_DIR", str(tmp_path))
    monkeypatch.delenv("SIGMARAIL_OWNER_APPROVED_REBUILD", raising=False)
    monkeypatch.setattr(populate, "process_shared_args", lambda args: None)
    monkeypatch.setattr(fingerprints, "table_exists", lambda *args: True)
    monkeypatch.setattr(lineage, "effective_today", lambda client, today: today)
    monkeypatch.setattr(lineage, "populate_lock", lambda path: nullcontext())
    monkeypatch.setattr(lineage, "drop_unscheduled_state", lambda *args: None)
    monkeypatch.setattr(lineage, "Driver", Driver)
    monkeypatch.setattr(sys, "argv", ["sigmarail-populate", "--metrics", "all", "--lineage", "--history"])

    def run(*tables):
        pop = _gate_populator(*tables)
        refreshed = []
        spec = next(s for s in discover_transform_specs() if s.target == SNAPSHOT)
        pop.fingerprint_sources = lambda today=None, write_gate=False: []
        pop._get_transform_specs = lambda metrics=None: [spec]
        pop._get_all_derived_tables = lambda: [SNAPSHOT]
        pop._retrying_client = lambda: pop.client
        pop._lineage_lock_path = lambda: None
        for name in ("_register_scheduled_views", "_warn_on_empty_targets", "_report_unmapped_sp500"):
            setattr(pop, name, lambda *args: None)
        pop._view_bodies = dict
        pop._refresh_screens = lambda: refreshed.append(True)
        monkeypatch.setattr(populate, "DataPopulator", lambda *args, **kwargs: pop)
        code = populate.main()
        last = json.loads((tmp_path / "populate-runs.jsonl").read_text().splitlines()[-1])
        return code, refreshed, last["outcome"], last["error"]

    return run


@needs_local
def test_a_history_run_completes_with_the_old_snapshot_rows_of_a_held_out_ticker(history_run, capsys):
    assert history_run(_built(SNAPSHOT)) == (0, [True], "completed", None)
    assert SNAPSHOT_KEPT in capsys.readouterr().out


@needs_local
def test_a_history_run_fails_for_an_excluded_snapshot_row_it_wrote(history_run):
    message = WROTE.format(tables=f"{SNAPSHOT} (3 rows)")
    assert history_run(_built(SNAPSHOT, OWN_ROWS)) == (1, [], "failed", message)


@needs_local
@pytest.mark.parametrize("own, second", [("", ""), (OWN_ROWS, " " + WROTE.format(tables=f"{SNAPSHOT} (3 rows)"))],
                         ids=["old snapshot rows", "snapshot rows it wrote"])
def test_a_history_run_fails_for_any_excluded_row_in_a_table_it_can_rebuild(history_run, own, second):
    """The snapshot's old rows are left out of the reason; the ones the run wrote are a second reason."""
    assert history_run(_built("daily_metrics"), _built(SNAPSHOT, own)) == (1, [], "failed", (
        "The populate failed the ticker gate check: 1 derived table holds rows the gate excludes: "
        f"daily_metrics {LEFT_ROWS}. Rebuild each table named, or delete its held-out rows, then run "
        "the populate again.") + second)


@needs_local
def test_a_limited_run_reports_old_snapshot_rows_and_fails_for_the_ones_it_wrote(capsys):
    _gate_populator(_built(SNAPSHOT))._check_ticker_gate(limited=True)
    out = capsys.readouterr().out
    assert SNAPSHOT_KEPT in out
    assert "The next history run" not in out, "no run removes a snapshot's rows"
    message = _failure(_gate_populator(_built(SNAPSHOT, OWN_ROWS)), limited=True)
    assert message == WROTE.format(tables=f"{SNAPSHOT} (3 rows)")


# --- every populate runs the report and guard (rules 4, 5 and 8) ----------------------------------

RUN_DB = "t1327_gate_populate"
RUN_DAY = date(2024, 12, 30)


def _schema_statements(filename: str) -> list[str]:
    return split_sql_statements((ticker_gate.GATE_SCHEMA_FILE.parent / filename).read_text(encoding="utf-8"))


@pytest.fixture
def run_db(sigmarail_clickhouse_service, tmp_path, monkeypatch):
    """A stock and a warrant with one price each, ``daily_prices`` still to build, and the
    warrant's label in ``ticker_classification_daily``, which no populate rewrites (rule 7)."""
    if sigmarail_clickhouse_service is None:
        pytest.skip("needs --sigmarail-clickhouse")
    monkeypatch.setenv("SIGMARAIL_REFRESH_STATE_DIR", str(tmp_path))
    admin = _connect()
    admin.command(f"DROP DATABASE IF EXISTS {RUN_DB}")
    admin.command(f"CREATE DATABASE {RUN_DB}")
    client = _connect(RUN_DB)
    # The refresh plan reads daily_metrics; it stays empty.
    tables = [s for name in ("02-schema-daily_metrics.sql", "205-schema-ticker_classification_daily.sql")
              for s in _schema_statements(name) if "CREATE TABLE IF NOT EXISTS" in s]
    for statement in [
        *(raw_table_ddl(table).rstrip().rstrip(";") for table in ("tickers", "sep", "sfp")),
        *(s.rstrip().rstrip(";") for s in gate_statements()),
        *_schema_statements("000-schema-lineage_work.sql"),
        *_schema_statements("211-schema-build_state.sql"),
        *_schema_statements("007-schema-daily_prices.sql"),
        *tables,
    ]:
        client.command(statement)
    client.command(f"INSERT INTO tickers {TICKER_COLUMNS} VALUES "
                   "('SEP','1','AAA','Domestic Common Stock','3571'), "
                   "('SEP','9','WRT','Domestic Common Stock Warrant','')")
    client.command("INSERT INTO sep (ticker, date, open, high, low, close, volume, closeadj, closeunadj) VALUES "
                   f"('AAA','{RUN_DAY}',10,10,10,10,100,10,10), ('WRT','{RUN_DAY}',1,1,1,1,100,1,1)")
    client.command(f"INSERT INTO ticker_classification_daily (ticker, date) VALUES ('AAA','{RUN_DAY}'), ('WRT','{RUN_DAY}')")
    yield client
    client.close()
    admin.command(f"DROP DATABASE IF EXISTS {RUN_DB}")
    admin.close()


def _run_populator(client) -> DataPopulator:
    pop = DataPopulator()
    pop.client = client
    pop._refresh_client = lambda: None  # keep this database's client
    pop._lineage_today = date(2024, 12, 31)
    return pop


@pytest.mark.integration
@pytest.mark.parametrize("lineage_run", [False, True], ids=["refresh plan", "lineage"])
def test_a_populate_judges_old_snapshot_rows_apart_from_a_table_it_can_rebuild(run_db, capsys, lineage_run):
    options = {"end_date": "2024-12-31", "metrics_to_process": ["daily_prices"], "lineage": lineage_run}
    assert _run_populator(run_db).populate_metrics(**options)
    assert (f"1 snapshot table holds rows the gate excludes: {SNAPSHOT} (1 held-out ticker with 1 row, 0 rows in "
            "a shell window).") in capsys.readouterr().out
    # The stock's price is built, the warrant's is not, and the warrant's old snapshot row stays.
    assert run_db.query("SELECT ticker, date, close FROM daily_prices FINAL").result_rows == [("AAA", RUN_DAY, 10.0)]
    assert run_db.query(f"SELECT ticker FROM {SNAPSHOT} ORDER BY ticker").result_rows == [("AAA",), ("WRT",)]

    # The same row in daily_metrics, which a run can rebuild, fails the run.
    run_db.command(f"INSERT INTO daily_metrics (ticker, date) VALUES ('WRT','{RUN_DAY}')")
    with pytest.raises(RuntimeError) as failed:
        _run_populator(run_db).populate_metrics(**options)
    assert str(failed.value) == (
        "The populate failed the ticker gate check: 1 derived table holds rows the gate excludes: "
        "daily_metrics (1 held-out ticker with 1 row, 0 rows in a shell window). Rebuild each table named, or "
        "delete its held-out rows, then run the populate again."
    )


_GATE_TEXT = """
-- the mapping table
CREATE TABLE IF NOT EXISTS security_type_map (`value` String COMMENT 'one; two') ENGINE = Memory;
INSERT INTO security_type_map (value) SELECT 'ETF' WHERE 1;
DROP VIEW IF EXISTS admitted_tickers_definition;
CREATE VIEW IF NOT EXISTS admitted_tickers_definition AS
SELECT ticker FROM tickers WHERE category != 'Warrant';
DROP VIEW IF EXISTS admitted_tickers;
CREATE TABLE IF NOT EXISTS admitted_tickers ENGINE = MergeTree ORDER BY ticker
EMPTY AS SELECT * FROM admitted_tickers_definition;
"""

_STORAGE_ONLY_EDITS = {
    "stored_table_ddl": ("ENGINE = MergeTree ORDER BY ticker", "ENGINE = ReplacingMergeTree ORDER BY ticker"),
    "mapping_table_ddl": ("COMMENT 'one; two'", "COMMENT 'three'"),
    "comment": ("-- the mapping table", "-- the mapping table, and a note; with a semicolon"),
    "comment_in_the_definition": ("SELECT ticker FROM tickers", "SELECT ticker /* note */ FROM tickers -- note\n"),
    "drop": ("DROP VIEW IF EXISTS admitted_tickers;", ""),
    "layout": ("SELECT ticker FROM tickers WHERE", "SELECT ticker\n    FROM tickers\n    WHERE"),
}
_ROW_EDITS = {
    "definition_select": ("category != 'Warrant'", "category NOT IN ('Warrant', 'Unit')"),
    "seed": ("SELECT 'ETF' WHERE 1", "SELECT 'ETN' WHERE 1"),
    "second_seed": ("DROP VIEW IF EXISTS admitted_tickers_definition;",
                    "INSERT INTO security_type_map (value) SELECT 'CEF';\n"
                    "DROP VIEW IF EXISTS admitted_tickers_definition;"),
}


def _gate_file(tmp_path, monkeypatch, text):
    gate = tmp_path / "gate.sql"
    gate.write_text(text)
    monkeypatch.setattr(ticker_gate, "GATE_SCHEMA_FILE", gate)
    return gate


def test_the_gates_part_of_a_readers_hash_is_its_definition_and_seed(tmp_path, monkeypatch):
    """ADR 0135 rule 12: the statements that decide rows, in file order, each normalised."""
    _gate_file(tmp_path, monkeypatch, _GATE_TEXT)
    assert ticker_gate.gate_sql() == (
        "INSERT INTO security_type_map (value) SELECT 'ETF' WHERE 1;\n"
        "CREATE VIEW IF NOT EXISTS admitted_tickers_definition AS "
        "SELECT ticker FROM tickers WHERE category != 'Warrant'"
    )


@pytest.mark.parametrize("edit", sorted(_STORAGE_ONLY_EDITS))
def test_a_storage_only_edit_to_the_gate_file_leaves_a_readers_hash(tmp_path, monkeypatch, edit):
    """ADR 0135 rule 12, test (e): the tables' DDL, a comment and a DROP stay out of the hash."""
    reader = "SELECT ticker FROM admitted_tickers"
    gate = _gate_file(tmp_path, monkeypatch, _GATE_TEXT)
    before = code_fingerprint(reader)
    old, new = _STORAGE_ONLY_EDITS[edit]
    assert _GATE_TEXT.count(old) == 1
    gate.write_text(_GATE_TEXT.replace(old, new))
    assert code_fingerprint(reader) == before


@pytest.mark.parametrize("edit", sorted(_ROW_EDITS))
def test_an_edit_to_the_definition_or_the_seed_changes_a_readers_hash_only(tmp_path, monkeypatch, edit):
    """ADR 0135 rules 1 and 12, test (e): a new definition or mapping version stales every reader."""
    reader = "SELECT ticker FROM admitted_tickers"
    other = "SELECT ticker FROM tickers"
    gate = _gate_file(tmp_path, monkeypatch, _GATE_TEXT)
    before = (code_fingerprint(reader), code_fingerprint(other))
    old, new = _ROW_EDITS[edit]
    assert _GATE_TEXT.count(old) == 1
    gate.write_text(_GATE_TEXT.replace(old, new))
    assert code_fingerprint(reader) != before[0]
    assert code_fingerprint(other) == before[1]


def test_the_gate_file_has_one_definition_and_one_seed_in_its_hash():
    """The shipped file: the hash text is the version 2 seed, then the definition, nothing else."""
    seed, definition = ticker_gate.gate_sql().split(";\n")
    assert seed.startswith("INSERT INTO security_type_map (mapping_version, match_on, value, security_type, admitted) SELECT 2,")
    assert definition.startswith("CREATE VIEW IF NOT EXISTS admitted_tickers_definition AS WITH map AS (")
    assert definition.endswith("WHERE typed.admitted = 1")
    assert "--" not in seed + definition and "\n" not in seed + definition


# --- Guard (b) of ADR 0135 rule 9: a named gate reader reads the gate's columns only through the gate ---

ROOT = Path(__file__).resolve().parents[1]
GATE_READERS = [
    "arq", "arq_derived", "art", "art_derived", "ary", "ary_derived", "broad_market_constituents",
    "daily_fundamentals_restated", "daily_metrics", "daily_valuation", "mrq_derived", "mrt_derived", "mry_derived",
    "relative_strength_base",
]
_GATE_WORDS = ("actions", "security_type_map", "security_type", "siccode")
_WINDOW_COLUMN = re.compile(r"\b(?:shell_from|admitted_from|gate_from|gate_to)\b")
#: The gate's join, and its date condition: rows dated in [shell_from, admitted_from) are dropped.
_GATE_JOIN = re.compile(r"\bJOIN\s+(?:\(SELECT DISTINCT [^()]*\bFROM\s+)?admitted_tickers\b")
_GATE_DATES = re.compile(
    r"\((\w+)\.(shell_from|gate_from) IS NULL OR \w+\.date < \1\.\2 OR \w+\.date >= \1\.(?:admitted_from|gate_to)\)")


def _named_readers(pattern: str) -> list[str]:
    (key,) = [k for k in POINT_IN_TIME if k.startswith(f"{pattern} for ")]
    return [r.strip() for r in key.partition(" for ")[2].split(",")]


def gate_reads_outside_the_gate(sql: str, target: str, *, category: bool) -> list[str]:
    """``line: word`` for each gate word in ``sql`` outside the declaration of ``target``, and each
    window column outside the gate's join and date condition."""
    found = []
    words = (*_GATE_WORDS, "category") if category else _GATE_WORDS
    declarations = 0
    for number, line in enumerate(sql.splitlines(), 1):
        if line.startswith("COMMENT '{") and f'"target":"{target}"' in line:
            declarations += 1
            continue
        found += [f"{number}: {w}" for w in words if re.search(rf"(?i)\b{w}\b", line)]
        rest = _GATE_DATES.sub("", line) if _GATE_DATES.search(line) else line
        if _GATE_JOIN.search(rest):
            continue
        found += [f"{number}: {m.group(0)}" for m in _WINDOW_COLUMN.finditer(rest)]
    assert declarations == 1, target
    return found


def test_the_scan_names_each_gate_word_and_window_column_read_as_a_value():
    sql = "\n".join([
        "SELECT p.ticker, t.siccode, t.category,",                                    # 1
        "       t.security_type, t.shell_from AS first_shell_day",                    # 2
        "FROM sep AS p",                                                              # 3
        "INNER JOIN admitted_tickers AS t ON t.ticker = p.ticker",                    # 4
        "LEFT JOIN actions AS a ON a.ticker = p.ticker",                              # 5
        "WHERE (t.shell_from IS NULL OR p.date < t.shell_from OR p.date >= t.admitted_from)",  # 6
        "  AND p.date > t.admitted_from",                                             # 7
        "  AND p.ticker IN (SELECT ticker FROM security_type_map)",                   # 8
        """COMMENT '{"target":"x","reads":{"tickers":["category","siccode"],"actions":[]}}'""",  # 9
    ])
    assert gate_reads_outside_the_gate(sql, "x", category=True) == [
        "1: siccode", "1: category", "2: security_type", "2: shell_from", "5: actions", "7: admitted_from",
        "8: security_type_map",
    ]
    assert gate_reads_outside_the_gate(sql, "x", category=False) == [
        "1: siccode", "2: security_type", "2: shell_from", "5: actions", "7: admitted_from",
        "8: security_type_map",
    ]
    aliased = (
        "INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to "
        "FROM admitted_tickers) AS g ON g.gate_ticker = arq.ticker\n"
        "  AND (g.gate_from IS NULL OR arq.date < g.gate_from OR arq.date >= g.gate_to)\n"
        "  AND arq.date < g.gate_to\n"
        """COMMENT '{"target":"x"}'"""
    )
    assert gate_reads_outside_the_gate(aliased, "x", category=True) == ["3: gate_to"]


def test_a_named_gate_reader_reads_the_gates_columns_only_through_the_gate():
    assert _named_readers("actions.*") == GATE_READERS
    assert _named_readers("security_type_map.*") == GATE_READERS
    assert _named_readers("tickers.siccode") == GATE_READERS
    of_category = _named_readers("tickers.category")
    assert of_category == [r for r in GATE_READERS if r != "broad_market_constituents"]
    joins = {}
    for reader in GATE_READERS:
        sql = (ROOT / shipped_transforms()[reader]["sql_file"]).read_text()
        assert gate_reads_outside_the_gate(sql, reader, category=reader in of_category) == [], reader
        joins[reader] = len(re.findall(r"\b(?:FROM|JOIN)\s+admitted_tickers\b", sql))
    # The scan sees each reader's gate read: two in daily_metrics (stocks and funds), one in the others.
    assert joins == {**dict.fromkeys(GATE_READERS, 1), "daily_metrics": 2}
