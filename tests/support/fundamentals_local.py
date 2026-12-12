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

SCHEMA = Path(__file__).resolve().parents[2] / "src" / "sigmarail" / "sql" / "schema"

needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

#: SF1 as the transforms read it: the key columns and every value column they name.
SF1_VALUES = (
    "revenue", "gp", "ebit", "ebitda", "netinccmn", "epsdil", "fcf", "dps", "grossmargin", "netmargin",
    "ebitdamargin", "currentratio", "de", "roa", "roe", "roic", "assetsavg", "equityavg", "invcapavg",
    "ncfo", "capex", "depamor", "fxusd",
)
SF1_DDL = (
    "CREATE TABLE sf1 (ticker LowCardinality(String), dimension LowCardinality(String), calendardate Date, "
    "date Date, reportperiod Date, lastupdated DateTime DEFAULT now(), "
    + ", ".join(f"{c} Float64 DEFAULT 0" for c in SF1_VALUES)
    + ") ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date, dimension, reportperiod);\n"
)


def sf1_row(ticker: str, dimension: str, filed: str, reportperiod: str, calendardate: str, **values: float) -> str:
    """One SF1 INSERT: ``filed`` is ``sf1.date``, the filing date of an as-reported row."""
    unknown = set(values) - set(SF1_VALUES)
    assert not unknown, unknown
    columns = ["ticker", "dimension", "date", "reportperiod", "calendardate", *values]
    literals = [f"'{ticker}'", f"'{dimension}'", f"'{filed}'", f"'{reportperiod}'", f"'{calendardate}'"]
    literals += [repr(float(v)) for v in values.values()]
    return f"INSERT INTO sf1 ({', '.join(columns)}) VALUES ({', '.join(literals)});\n"


def fill(file_name: str, start: str = "1990-01-01", end: str = "2030-12-31", params: str = "") -> str:
    """SQL applying one transform file and filling its target over one chunk."""
    text = (SCHEMA / file_name).read_text(encoding="utf-8")
    spec = parse_transform(text[text.index("CREATE VIEW"):], path=SCHEMA / file_name)
    columns = ", ".join(spec.columns)
    view = re.search(r"CREATE VIEW IF NOT EXISTS (\w+)", text).group(1)
    return (
        text + "\n"
        f"INSERT INTO {spec.target} ({columns}) SELECT {columns} FROM {view}("
        f"chunk_start_date='{start}', chunk_end_date='{end}'{params});\n"
    )


def run(statements: Iterable[str], query: str) -> list[list[str]]:
    """Run the statements, then the query; rows come back as lists of text (``\\N`` is NULL)."""
    sql = "".join(statements) + query.rstrip().rstrip(";") + " FORMAT TSV;"
    # On stdin: a long setup exceeds Linux's 128 KiB limit on one argument (#1032).
    done = subprocess.run(
        ["clickhouse", "local", "--multiquery"], input=sql,
        capture_output=True, text=True, timeout=180,
    )
    assert done.returncode == 0, done.stderr[:1500] + " ... " + done.stderr[-500:]
    return [line.split("\t") for line in done.stdout.splitlines()]


def rows(statements: Sequence[str], query: str) -> list[tuple[str, ...]]:
    return [tuple(r) for r in run(statements, query)]
