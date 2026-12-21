"""The ticker gate, its report and its guard (ADR 0135), on synthetic rows in ``clickhouse local``.

One synthetic world: a ticker list with each kind of row the record names, corporate actions
for two merged blank-check companies (one by its merger action, one by a ticker change after
its unit split), stock and fund prices with two tickers the list does not name, and derived
tables for the guard. The gate is the schema file as written, with mapping version 2 seeded.
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import date

import pytest

from sigmarail import ticker_gate
from sigmarail.lineage import code_fingerprint
from sigmarail.populate import DataPopulator
from tests.support.ticker_gate import gate_sql, raw_table_ddl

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


def _world() -> str:
    sql = raw_table_ddl("tickers") + raw_table_ddl("sep") + raw_table_ddl("sfp") + gate_sql()
    sql += f"INSERT INTO tickers {TICKER_COLUMNS} VALUES {_values(TICKERS)};\n"
    sql += f"INSERT INTO actions (date, action, ticker, contraticker) VALUES {_values(ACTIONS)};\n"
    for table, rows in PRICES.items():
        sql += f"INSERT INTO {table} (ticker, date) VALUES {_values(rows)};\n"
    return sql + DERIVED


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
    assert rows == [
        ["AAA", "common_stock", None, None],
        ["ADRX", "adr", None, None],
        ["FND", "etf", None, None],
        ["MFND", "other", None, None],
        ["MRG", "common_stock", date(2021, 3, 1), date(2021, 9, 15)],
        ["NOL", "common_stock", None, None],
        ["SPL", "common_stock", date(2020, 1, 2), date(2020, 6, 1)],
        ["UNT", "unit", None, None],
    ]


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
        ticker_gate.GuardCount("derived_clean", 0, 0),
        ticker_gate.GuardCount("derived_nodate", 0, 0),
        ticker_gate.GuardCount("derived_x", 2, 2),
    ]
    assert ticker_gate.guard_message(counts) == (
        "The populate failed the ticker gate check: 1 derived table holds rows the gate excludes: "
        "derived_x (2 held-out tickers, 2 rows in a shell window). Rebuild each table named, or "
        "delete its held-out rows, then run the populate again."
    )
    assert ticker_gate.guard_message(counts[:2]) is None


def test_the_guard_message_names_every_failing_table():
    counts = [ticker_gate.GuardCount("a", 1, 0), ticker_gate.GuardCount("b", 0, 3), ticker_gate.GuardCount("c", 0, 0)]
    assert ticker_gate.guard_message(counts) == (
        "The populate failed the ticker gate check: 2 derived tables hold rows the gate excludes: "
        "a (1 held-out ticker, 0 rows in a shell window); b (0 held-out tickers, 3 rows in a shell "
        "window). Rebuild each table named, or delete its held-out rows, then run the populate again."
    )


@needs_local
def test_the_populate_fails_when_a_transform_target_holds_a_held_out_ticker():
    # daily_metrics is a transform target; a warrant's row in it fails the run.
    world = _world() + (
        "CREATE TABLE daily_metrics (ticker String, date Date) ENGINE = MergeTree ORDER BY ticker;\n"
        "INSERT INTO daily_metrics VALUES ('AAA','2021-01-04'),('WRT','2021-01-04');\n"
    )
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = LocalClient(world)
    pop.modules = []
    with pytest.raises(RuntimeError) as failed:
        pop._check_ticker_gate()
    assert str(failed.value) == (
        "The populate failed the ticker gate check: 1 derived table holds rows the gate excludes: "
        "daily_metrics (1 held-out ticker, 0 rows in a shell window). Rebuild each table named, or "
        "delete its held-out rows, then run the populate again."
    )


def test_a_reader_of_the_gate_is_fingerprinted_with_the_gate(tmp_path, monkeypatch):
    reader = "SELECT ticker FROM admitted_tickers"
    other = "SELECT ticker FROM tickers"
    gate = tmp_path / "gate.sql"
    gate.write_text("CREATE VIEW admitted_tickers AS SELECT 1;")
    monkeypatch.setattr(ticker_gate, "GATE_SCHEMA_FILE", gate)
    before = (code_fingerprint(reader), code_fingerprint(other))
    gate.write_text("CREATE VIEW admitted_tickers AS SELECT 2;")  # a new mapping version or view
    assert code_fingerprint(reader) != before[0]
    assert code_fingerprint(other) == before[1]
