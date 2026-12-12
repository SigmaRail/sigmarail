"""The #983 rebuild file: each snapshot is taken once and refuses a second run."""

import re
from pathlib import Path

import pytest

from tests.support.fundamentals_local import needs_local, rows

STEP_1 = (Path(__file__).resolve().parents[1]
          / "src/sigmarail/sql/operations/fundamentals_filing_date_983.sql").read_text(encoding="utf-8")
TABLES = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)_before_983 AS \1;", STEP_1)


def _stand_ins() -> str:
    # One small table per snapshotted table, and build_state with a piece for arq and one for
    # a table the rebuild doesn't touch.
    sql = "".join(f"CREATE TABLE {t} (ticker String, v Int32) ENGINE = MergeTree ORDER BY ticker;\n"
                  f"INSERT INTO {t} VALUES ('AAA', 1), ('BBB', 2);\n" for t in TABLES if t != "build_state")
    return sql + ("CREATE TABLE build_state (`table` String, ticker String) ENGINE = ReplacingMergeTree "
                  "ORDER BY (`table`, ticker);\nINSERT INTO build_state VALUES ('arq', 'AAA'), ('mrq', 'AAA');\n")


def test_step_1_snapshots_the_ten_tables_and_their_pieces():
    assert TABLES == ["build_state", "arq", "ary", "art", "arq_derived", "ary_derived", "art_derived",
                      "daily_fundamentals", "screener_fundamentals_daily", "screener_ratings",
                      "screener_ratings_daily"]


@needs_local
def test_step_1_copies_each_table_once():
    got = rows([_stand_ins(), STEP_1],
               "SELECT (SELECT count() FROM screener_ratings_daily_before_983), "
               "(SELECT groupArray(`table`) FROM build_state_before_983)")
    assert got == [("2", "['arq']")]


@needs_local
def test_step_1_refuses_when_a_snapshot_already_holds_rows():
    # A second run after the rebuild started would copy rebuilt rows into the snapshot.
    with pytest.raises(AssertionError, match="already holds a snapshot: step 1 has run"):
        rows([_stand_ins(), STEP_1, STEP_1], "SELECT 1")
