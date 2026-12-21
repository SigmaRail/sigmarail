"""The ticker gate for tests that build transforms on their own tables (ADR 0135).

Every derived table takes its tickers from ``admitted_tickers``. A test that builds a transform
over a few tables creates the gate beside them: ``gate_sql()`` is the ``actions`` table (unless
the test makes its own) and the gate's schema file, with mapping version 2 seeded.

A test that is not about the gate seeds ``ADMIT_ALL`` as well: a newer mapping version whose
only row is the fallback, admitting every ticker as common stock, so its synthetic tickers need
no category. A test of the gate itself uses mapping version 2 as seeded.
"""
from __future__ import annotations

import re
from pathlib import Path

from sigmarail.sql_script import split_sql_statements

SCHEMA = Path(__file__).resolve().parents[2] / "src" / "sigmarail" / "sql" / "schema"
GATE_FILE = SCHEMA / "011-schema-admitted_tickers.sql"

ADMIT_ALL = (
    "INSERT INTO security_type_map (mapping_version, match_on, value, security_type, admitted) "
    "VALUES (65535, 'fallback', '', 'common_stock', 1);\n"
)


def raw_table_ddl(table: str) -> str:
    statements = split_sql_statements((SCHEMA / "01-schema-data-tables.sql").read_text())
    (found,) = [s for s in statements if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {table}\s*$", s)]
    return found + ";\n"


def gate_statements(*, actions: bool = True, admit_all: bool = False) -> list[str]:
    statements = [raw_table_ddl("actions")] if actions else []
    statements += [s + ";\n" for s in split_sql_statements(GATE_FILE.read_text())]
    if admit_all:
        statements.append(ADMIT_ALL)
    return statements


def gate_sql(*, actions: bool = True, admit_all: bool = False) -> str:
    """The gate as one script: run it after ``tickers`` exists."""
    return "".join(gate_statements(actions=actions, admit_all=admit_all))
