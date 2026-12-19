"""The #1104 rebuild files (ADR 0130): step 1 snapshots each table once, and step 4's checks
list exactly the mappings, sessions and readers they name. The SQL runs in ``clickhouse
local`` on synthetic tables; the expected rows are worked by hand below."""

import re
from pathlib import Path

import pytest

from tests.support.fundamentals_local import needs_local, rows
from tests import test_breadth_by_universe as breadth
from tests import test_breadth_mcclellan_daily as mcclellan
from tests.test_sp500_membership_periods import _membership_world

OPERATIONS = Path(__file__).resolve().parents[1] / "src/sigmarail/sql/operations"
SCHEMA = Path(__file__).resolve().parents[1] / "src/sigmarail/sql/schema"
STEP_1 = (OPERATIONS / "breadth_universe_1104.sql").read_text(encoding="utf-8")
CHECKS = (OPERATIONS / "breadth_universe_1104_check.sql").read_text(encoding="utf-8")
TABLES = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)_before_1104 AS \1;", STEP_1)
#: The check file's statements by number: CHECK[2] is "Check 2." with its comment.
CHECK = {n: "-- " + body for n, body in re.findall(r"(?ms)^-- Check (\d)\.(.*?)(?=^-- Check \d\.|\Z)", CHECKS)}
READERS = {"broad_market_breadth_weekly": "lastupdated", "market_regime_signals": "last_populated",
           "market_regime_signals_daily": "lastupdated", "enhanced_bear_market_signals": "lastupdated",
           "regime_signals_canonical": "lastupdated", "market_context_daily": "lastupdated"}


def _stand_ins() -> str:
    # One table per snapshotted table, partitioned by month over 150 months (more than the
    # server's 100 partitions per insert block), and build_state with a piece for
    # broad_market_breadth and one for a table the rebuild doesn't touch.
    sql = "".join(f"CREATE TABLE {t} (date Date, v Int32) ENGINE = MergeTree PARTITION BY toYYYYMM(date) "
                  f"ORDER BY date;\nINSERT INTO {t} SELECT toDate('2010-01-01') + INTERVAL number MONTH, 1 "
                  f"FROM numbers(150) SETTINGS max_partitions_per_insert_block = 0;\n"
                  for t in TABLES if t != "build_state")
    return sql + ("CREATE TABLE build_state (`table` String, ticker String) ENGINE = ReplacingMergeTree "
                  "ORDER BY (`table`, ticker);\nINSERT INTO build_state VALUES ('broad_market_breadth', ''), "
                  "('daily_metrics', 'AAA');\n")


def test_step_1_snapshots_the_eight_tables_and_their_pieces():
    assert TABLES == ["build_state", "sp500_membership_periods", "broad_market_breadth",
                      "broad_market_breadth_weekly", "market_regime_signals", "market_regime_signals_daily",
                      "enhanced_bear_market_signals", "regime_signals_canonical", "market_context_daily"]


@needs_local
def test_step_1_copies_each_table_once_across_many_partitions():
    got = rows([_stand_ins(), STEP_1],
               "SELECT (SELECT count() FROM broad_market_breadth_before_1104), "
               "(SELECT count() FROM regime_signals_canonical_before_1104), "
               "(SELECT groupArray(`table`) FROM build_state_before_1104)")
    assert got == [("150", "150", "['broad_market_breadth']")]


@needs_local
def test_step_1_refuses_when_a_snapshot_already_holds_rows():
    # A second run after the rebuild started would copy rebuilt rows into the snapshot.
    with pytest.raises(AssertionError, match="already holds a snapshot: step 1 has run"):
        rows([_stand_ins(), STEP_1, STEP_1], "SELECT 1")


def test_the_checks_repeat_the_membership_mapping_word_for_word():
    view = (SCHEMA / "21-schema-sp500_membership_periods.sql").read_text(encoding="utf-8")
    start = view.index("WITH\n    first_daily_list AS (")
    mapping = view[start:view.index("    list_members AS (")].rstrip().rstrip(",")
    lists = view[start:view.index("    list_rows AS (")].rstrip().rstrip(",")
    assert mapping + ",\n" in CHECK["2"]
    assert lists + ",\n" in CHECK["3"]


@needs_local
def test_check_2_lists_every_mapping_the_data_did_not_settle_alone():
    # On the membership test's lists and stocks rows (test_sp500_membership_periods):
    # TIE ties in step 2 (two related rows, neither named TIE nor in sp500), so its own row,
    # first priced 2021, maps it in step 5; CS (related CSX first priced 2020-05-01) and SPIN
    # (first priced 2020-07-01) map in step 5 too. PS has three related rows priced, none with
    # its name; only SK appears in sp500. AMB's two related rows are both in sp500: unknown.
    # GHOST has no stocks row. The lists of 2020-08-14 and 2020-08-17 name two tickers.
    got = rows([_membership_world()], CHECK["2"])
    assert got == [
        ("last step", "TIE", "2020-03-31", "5", "1", "PTIE"),
        ("last step", "CS", "2020-04-28", "5", "1", "PCSX"),
        ("last step", "SPIN", "2020-06-30", "5", "1", "PSPIN"),
        ("skipped list", "", "2020-08-14", "0", "2", ""),
        ("skipped list", "", "2020-08-17", "0", "2", ""),
        ("step found none", "AMB", "2020-03-31", "2", "2", ""),
        ("step found none", "TIE", "2020-03-31", "2", "2", ""),
        ("tie-broken by S&P 500 ticker", "PS", "2020-03-31", "2", "3", "PSK"),
        ("tie-broken by S&P 500 ticker", "PS", "2020-06-30", "2", "3", "PSK"),
        ("tie-broken by S&P 500 ticker", "PS", "2020-07-08", "2", "3", "PSK"),
        ("tie-broken by S&P 500 ticker", "PS", "2020-09-30", "2", "3", "PSK"),
        ("unknown", "AMB", "2020-03-31", "0", "0", ""),
        ("unknown", "GHOST", "2020-03-31", "0", "0", ""),
    ]


@needs_local
def test_check_3_lists_members_per_list_kept():
    # 2020-03-31 names 14 tickers; AMB and GHOST map to no company: 12 members. On 06-30 the
    # members are NEWA, BACK, CSX, CUR, ECO, GONE, NEW, SK and SPIN; on 07-08 and 09-30 GONE
    # is out and LATE in. The truncated lists of 08-14 and 08-17 are not kept.
    got = rows([_membership_world()], CHECK["3"])
    assert got == [("2020-03-31", "14", "12"), ("2020-06-30", "10", "9"),
                   ("2020-07-08", "9", "9"), ("2020-09-30", "9", "9")]


_PCT = ["pct_near_52w_high", "pct_near_52w_low", "pct_above_sma20d", "pct_above_sma50d", "pct_above_sma200d",
        "pct_above_sma20d_sma5", "pct_above_sma50d_sma5", "pct_above_sma200d_sma5"]


def _breadth(table: str, with_universe: bool, values: dict) -> str:
    key = "universe, date" if with_universe else "date"
    cols = ("universe String, " if with_universe else "") + "date Date, " + ", ".join(f"{c} Float64" for c in _PCT)
    sql = f"CREATE TABLE {table} ({cols}) ENGINE = ReplacingMergeTree ORDER BY ({key});\n"
    for (universe, day), row in values.items():
        lead = f"'{universe}', " if with_universe else ""
        sql += f"INSERT INTO {table} VALUES ({lead}'{day}', {', '.join(map(str, row))});\n"
    return sql


@needs_local
def test_check_4_lists_the_broad_market_sessions_that_differ_from_the_snapshot():
    same = [0.5, 0.1, 0.6, 0.55, 0.52, 0.61, 0.56, 0.53]
    sma5 = same[:5] + [0.62, 0.56, 0.53]  # the 20-day share's 5-session average differs
    value = same[:3] + [0.4] + same[4:]  # the share above the 50-day average differs
    before = {("", "2019-12-31"): same, ("", "2020-01-02"): same, ("", "2020-01-03"): same,
              ("", "2020-01-06"): same}
    rebuilt = {("broad_market", "2020-01-02"): sma5, ("broad_market", "2020-01-03"): same,
               ("broad_market", "2020-01-06"): value, ("broad_market", "2020-01-07"): same,
               # The S&P 500's rows are not compared.
               ("sp500", "2020-01-03"): value}
    got = rows([_breadth("broad_market_breadth", True, rebuilt),
                _breadth("broad_market_breadth_before_1104", False, before)], CHECK["4"])
    # session_of_year counts the snapshot's sessions in their year; 0 where it has none.
    assert got == [("differs", "2020-01-06", "3"),
                   ("differs in a 5-session average only", "2020-01-02", "1"),
                   ("only after the rebuild", "2020-01-07", "0"),
                   ("only in the snapshot", "2019-12-31", "1")]


def _reader(table: str, stamp: str, values: list, built: int) -> str:
    sql = (f"CREATE TABLE {table} (ticker String, date Date, v Float64, {stamp} DateTime, build_id UInt64) "
           f"ENGINE = ReplacingMergeTree ORDER BY (ticker, date);\n")
    return sql + "".join(f"INSERT INTO {table} VALUES ('{t}', '{d}', {v}, now() - {built}, {built});\n"
                         for t, d, v in values)


@needs_local
def test_check_5_lists_the_sessions_each_reader_changed():
    base = [("A", "2020-01-02", 1.0), ("A", "2020-01-03", 2.0), ("B", "2020-01-03", 3.0)]
    changed = {
        "enhanced_bear_market_signals": [("A", "2020-01-02", 1.0), ("A", "2020-01-03", 2.5), ("B", "2020-01-03", 3.0)],
        "regime_signals_canonical": [("A", "2020-01-02", 1.0), ("A", "2020-01-03", 2.0), ("B", "2020-01-03", 3.5)],
        "market_context_daily": base + [("A", "2020-01-06", 4.0)],
    }
    sql = []
    for table, stamp in READERS.items():
        # The rebuilt rows carry another write time and build_id: those are not compared.
        sql.append(_reader(table, stamp, changed.get(table, base), 1))
        sql.append(_reader(f"{table}_before_1104", stamp, base, 900))
    got = rows(sql, CHECK["5"])
    assert got == [("enhanced_bear_market_signals", "1", "2020-01-03", "2020-01-03", "['2020-01-03']"),
                   ("market_context_daily", "1", "2020-01-06", "2020-01-06", "['2020-01-06']"),
                   ("regime_signals_canonical", "1", "2020-01-03", "2020-01-03", "['2020-01-03']")]


@needs_local
def test_check_1_counts_periods_open_periods_and_companies():
    # The membership test's 17 periods (PERIODS): 9 with no end yet, 16 companies (PBACK twice).
    assert rows([_membership_world()], CHECK["1"]) == [("17", "9", "16")]


def _counts_loaded() -> str:
    view = breadth._view_sql()
    return breadth._counts_world() + breadth._breadth_table(view) + breadth._chunk(view, breadth.S[0], breadth.S[-1])


@needs_local
def test_check_6_gives_sessions_and_the_fewest_and_most_moved_per_universe():
    # From WANT in test_breadth_by_universe: advancers + decliners + unchanged per session is
    # 0, 5, 5, 4, 4, 4, 4 for the broad market and 0, 2, 2, 2, 3, 3, 2 for the S&P 500; all
    # seven sessions (2024-01-01 to 2024-01-09) fall in the last year.
    assert rows([_counts_loaded()], CHECK["6"]) == [
        ("broad_market", "7", "2024-01-01", "2024-01-09", "0", "5"),
        ("sp500", "7", "2024-01-01", "2024-01-09", "0", "3")]


@needs_local
def test_check_8_finds_the_stored_session_equal_to_the_view_and_a_changed_share_not():
    check = "SET param_check_date = '2024-01-09';\n" + CHECK["8"]
    assert rows([_counts_loaded()], check) == [("broad_market", "2024-01-09", "1"), ("sp500", "2024-01-09", "1")]
    # A stored 5-session average of the S&P 500's 50-day share that no longer matches the view.
    changed = ("ALTER TABLE broad_market_breadth UPDATE pct_above_sma50d_sma5 = ifNull(pct_above_sma50d_sma5, 0) + 0.5 "
               "WHERE universe = 'sp500' AND date = '2024-01-09' SETTINGS mutations_sync = 2;\n")
    assert rows([_counts_loaded(), changed], check) == [
        ("broad_market", "2024-01-09", "1"), ("sp500", "2024-01-09", "0")]


@needs_local
def test_check_7_counts_unknown_sessions_and_shows_the_last_sessions_own_values():
    # The McClellan test's worlds: 39 sessions of 60 up and 50 down. The S&P 500's 40th has no
    # mover: mco and mcsi are unknown there, and net steps to 10 - 1 - (10 - 0.5) = -0.5. The
    # broad market's 40th is the same as the others: every series is 0 there. Fewer than 504
    # sessions: no z-score.
    days = mcclellan._sessions(40)
    world = mcclellan._world([("sp500", d, 60, 50) for d in days[:39]] + [("sp500", days[39], 0, 0)]
                             + [("broad_market", d, 60, 50) for d in days])
    view = mcclellan._view()
    got = rows([world, view + "\n", mcclellan._chunk(view, days[0], days[-1])], CHECK["7"])
    assert [r[:7] for r in got] == [("broad_market", "40", str(days[39]), "38", "38", "38", "40"),
                                    ("sp500", "40", str(days[39]), "38", "39", "39", "40")]
    (*_, b_mco, b_net, b_mcsi, b_z), (*_, s_mco, s_net, s_mcsi, s_z) = got
    assert [abs(float(x)) < 1e-9 for x in (b_mco, b_net, b_mcsi)] == [True, True, True] and b_z == "\\N"
    assert (s_mco, s_mcsi, s_z) == ("\\N", "\\N", "\\N")
    assert float(s_net) == pytest.approx(-0.5, rel=1e-12)
