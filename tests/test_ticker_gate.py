"""The ticker gate, its report and its guard (ADR 0135), on synthetic rows in ``clickhouse local``.

One synthetic world: a ticker list with each kind of row the record names, corporate actions
for two merged blank-check companies (one by its merger action, one by a ticker change after
its unit split), stock and fund prices with two tickers the list does not name, and derived
tables for the guard. The gate is the schema file as written, with mapping version 2 seeded.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from sigmarail import fingerprints, ticker_gate
from sigmarail.lineage import code_fingerprint
from sigmarail.populate import DataPopulator
from sigmarail_spec.lang.point_in_time import POINT_IN_TIME, shipped_transforms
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
    assert ticker_gate.guard_counts(kept, [(table, True)]) == [ticker_gate.GuardCount(table, 0, 0)]

    both = LocalClient(_world() + WEEKLY.format(name=table, rows=_values(KEPT_WEEKS + SHELL_WEEKS)))
    assert ticker_gate.guard_counts(both, [(table, True)]) == [ticker_gate.GuardCount(table, 0, 3)]


@needs_local
def test_the_guard_counts_a_daily_row_on_the_merger_weeks_monday():
    # The same rows in a table dated by the day: MRG's Monday 13 September is a shell day, so it
    # counts with the three shell weeks' Mondays.
    daily = LocalClient(_world() + WEEKLY.format(name="derived_daily", rows=_values(KEPT_WEEKS + SHELL_WEEKS)))
    assert ticker_gate.guard_counts(daily, [("derived_daily", True)]) == [
        ticker_gate.GuardCount("derived_daily", 0, 4)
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
