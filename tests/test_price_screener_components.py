"""The two tables divided from screener_price_tech_daily: columns, declared reads, hold (#1682)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sigmarail.transform_sql import discover_transform_specs  # noqa: E402

SCHEMA = ROOT / "src/sigmarail/sql/schema"
PRESENT = "screener_price_tech_daily"
CORE, SPLIT = "screener_core_daily", "screener_split_prices_daily"
KEY = {"permaticker", "ticker", "date"}
STAMPS = {"lastupdated", "build_id", "is_deleted"}
#: What a dividend restates. Neither table holds or reads any of it.
DIVIDEND = {"openadj", "highadj", "lowadj", "closeadj", "total_return_5d", "total_return_10d",
            "total_return_1m", "total_return_3m", "total_return_6m", "total_return_1y"}


def _columns(table: str) -> dict[str, str]:
    """Each column's declaration: its type, default and comment."""
    ddl = next(SCHEMA.glob(f"*-schema-{table}.sql")).read_text()
    body = ddl[ddl.index("CREATE TABLE"):ddl.index("\nENGINE")]
    return {m[1]: m[2].rstrip(",") for m in re.finditer(r"^    `(\w+)` (.*)$", body, re.M)}


def _spec(table: str):
    return next(spec for spec in discover_transform_specs() if spec.target == table)


def test_the_two_tables_divide_the_present_columns_without_overlap():
    present, core, split = _columns(PRESENT), _columns(CORE), _columns(SPLIT)
    assert (len(set(core) - KEY - STAMPS), len(set(split) - KEY - STAMPS)) == (53, 52)
    assert set(core) & set(split) == KEY | STAMPS
    assert set(present) - set(core) - set(split) == DIVIDEND
    assert (set(core) | set(split)) - set(present) == {"permaticker", "is_deleted"}


def test_a_column_keeps_its_type_default_and_text():
    present = _columns(PRESENT)
    for table in (CORE, SPLIT):
        assert {n: d for n, d in _columns(table).items() if n in present and present[n] != d} == {
            "ticker": "String COMMENT 'The security''s current ticker, on every date'"}


def test_neither_table_reads_what_a_dividend_restates():
    for table in (CORE, SPLIT):
        reads = _spec(table).config["reads"]
        # Declared, not left out: a source without declared reads counts every column.
        assert set(reads) == set(_spec(table).config["sources"])
        read = {column for columns in reads.values() for column in columns}
        assert read & (DIVIDEND | {"total_return"}) == set()


def test_core_reads_only_the_keys_of_daily_metrics():
    assert _spec(CORE).config["reads"]["daily_metrics"] == []


def test_both_are_on_hold_with_yearly_partitions_and_the_marker_engine():
    for table in (CORE, SPLIT):
        assert _spec(table).config["on_hold"] is True
        ddl = next(SCHEMA.glob(f"*-schema-{table}.sql")).read_text()
        assert ("ENGINE = ReplacingMergeTree(lastupdated, is_deleted)\nPARTITION BY toYear(date)\n"
                "ORDER BY (permaticker, date)\n") in ddl
        # Left out of the view's own column list, the number would be stored empty.
        assert ddl[ddl.index("CREATE VIEW"):ddl.index("COMMENT '{")].count("    `permaticker`,\n") == 1
