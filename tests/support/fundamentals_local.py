"""Run the fundamentals transforms on synthetic SF1 rows in ``clickhouse local``.

Shared by the filing-date tests (ADR 0105). Each transform file is applied as it is
(table and view), and a table is filled the way the populate fills it: an INSERT of
the view's columns from the view over one chunk.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable, Sequence

import pytest

from sigmarail.transform_sql import parse_transform
from tests.support.ticker_gate import gate_sql, gate_write_sql, raw_table_ddl

SCHEMA = Path(__file__).resolve().parents[2] / "src" / "sigmarail" / "sql" / "schema"

needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

#: SF1 as the transforms read it: the key columns and every value column they name.
SF1_VALUES = (
    "revenue", "gp", "ebit", "ebitda", "netinccmn", "epsdil", "fcf", "dps", "grossmargin", "netmargin",
    "ebitdamargin", "currentratio", "de", "roa", "roe", "roic", "assetsavg", "equityavg", "invcapavg",
    "ncfo", "capex", "depamor", "fxusd",
    # Read only by the tests for a blank in art and mrt (ADR 0139).
    "cor", "equity", "assets", "ncfi", "ncff", "shareswadil", "shareswa", "sharefactor",
)
#: The dollar columns SF1 leaves NULL where it has no figure, as the stored table declares them.
SF1_NULLABLE = ("revenueusd", "netinccmnusd", "ebitusd", "ebitdausd", "equityusd")
SF1_DDL = (
    "CREATE TABLE sf1 (ticker LowCardinality(String), dimension LowCardinality(String), calendardate Date, "
    "date Date, reportperiod Date, lastupdated DateTime DEFAULT now(), "
    + ", ".join(f"{c} Float64 DEFAULT 0" for c in SF1_VALUES)
    + ", " + ", ".join(f"{c} Nullable(Float64)" for c in SF1_NULLABLE)
    + ") ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date, dimension, reportperiod);\n"
)


def sf1_row(ticker: str, dimension: str, filed: str, reportperiod: str, calendardate: str, **values: float) -> str:
    """One SF1 INSERT: ``filed`` is ``sf1.date``, the filing date of an as-reported row."""
    unknown = set(values) - set(SF1_VALUES) - set(SF1_NULLABLE)
    assert not unknown, unknown
    columns = ["ticker", "dimension", "date", "reportperiod", "calendardate", *values]
    literals = [f"'{ticker}'", f"'{dimension}'", f"'{filed}'", f"'{reportperiod}'", f"'{calendardate}'"]
    literals += [repr(float(v)) for v in values.values()]
    return f"INSERT INTO sf1 ({', '.join(columns)}) VALUES ({', '.join(literals)});\n"


def fill(file_name: str, start: str = "1990-01-01", end: str = "2030-12-31", params: str = "",
         text: str | None = None) -> str:
    """SQL applying one transform file, or ``text`` in its place, and filling its target over one chunk."""
    text = text or (SCHEMA / file_name).read_text(encoding="utf-8")
    spec = parse_transform(text[text.index("CREATE VIEW"):], path=SCHEMA / file_name)
    columns = ", ".join(spec.columns)
    view = re.search(r"CREATE VIEW IF NOT EXISTS (\w+)", text).group(1)
    # As a populate run does: the stored gate is written before the transform runs (ADR 0135 rule 12).
    return (
        text + "\n" + gate_write_sql() +
        f"INSERT INTO {spec.target} ({columns}) SELECT {columns} FROM {view}("
        f"chunk_start_date='{start}', chunk_end_date='{end}'{params});\n"
    )


#: The ticker list, for a test that does not make its own: each SF1 ticker is listed as a stock
#: as its first row arrives, and the gate admits every listed ticker (ADR 0135).
SF1_LISTED = (
    "CREATE MATERIALIZED VIEW sf1_listed TO tickers AS "
    "SELECT DISTINCT 'SEP' AS `table`, toString(ticker) AS permaticker, ticker FROM sf1;\n"
)


def with_ticker_list(statements: Iterable[str]) -> list[str]:
    """``statements`` with the ticker list and the gate, unless they make their own tickers."""
    statements = list(statements)
    if any("CREATE TABLE tickers" in s for s in statements):
        return statements
    listed = [raw_table_ddl("tickers"), gate_sql(admit_all=True)]
    if SF1_DDL in statements:
        at = statements.index(SF1_DDL) + 1
        return [*listed, *statements[:at], SF1_LISTED, *statements[at:]]
    return [*listed, *statements]


def run(statements: Iterable[str], query: str) -> list[list[str]]:
    """Run the statements, then the query; rows come back as lists of text (``\\N`` is NULL)."""
    sql = "".join(with_ticker_list(statements)) + gate_write_sql() + query.rstrip().rstrip(";") + " FORMAT TSV;"
    # On stdin: a long setup exceeds Linux's 128 KiB limit on one argument (#1032).
    done = subprocess.run(
        ["clickhouse", "local", "--multiquery"], input=sql,
        capture_output=True, text=True, timeout=180,
    )
    assert done.returncode == 0, done.stderr[:1500] + " ... " + done.stderr[-500:]
    return [line.split("\t") for line in done.stdout.splitlines()]


def rows(statements: Sequence[str], query: str) -> list[tuple[str, ...]]:
    return [tuple(r) for r in run(statements, query)]
