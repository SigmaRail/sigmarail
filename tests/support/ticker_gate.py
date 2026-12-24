"""The ticker gate for tests that build transforms on their own tables (ADR 0135).

Every derived table takes its tickers from ``admitted_tickers``. A test that builds a transform
over a few tables creates the gate beside them: ``gate_sql()`` is the ``actions`` table (unless
the test makes its own) and the gate's schema file, with mapping version 2 seeded.

A test that is not about the gate seeds ``ADMIT_ALL`` as well: a newer mapping version whose
only row is the fallback, admitting every ticker as common stock, so its synthetic tickers need
no category. A test of the gate itself uses mapping version 2 as seeded.

``admitted_tickers`` is a table the run writes from the gate's definition before its first
transform (rule 12). A test's script does the same with ``gate_write_sql()``: after the rows the
gate reads (``tickers``, ``actions``, the mapping) and before a transform or a query reads the
gate. A populate run through ``DataPopulator`` writes it itself.

A test that builds its own database on a ClickHouse server calls ``install_gate`` once the
database has ``tickers``; with ``actions_from`` the gate reads that database's ``actions`` rows.
It writes the stored gate from the rows the database holds at that moment.
"""
from __future__ import annotations

import re
from pathlib import Path

from sigmarail import ticker_gate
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


#: The schema file's view-to-table step. The schema loader runs it only while the name is still
#: the view of before rule 12; a test's database never held that view, and the statement fails
#: on the table, so a test's script leaves it out.
VIEW_TO_TABLE = f"DROP VIEW IF EXISTS {ticker_gate.GATE_VIEW}"


def gate_statements(*, actions: bool = True, admit_all: bool = False) -> list[str]:
    statements = [raw_table_ddl("actions")] if actions else []
    file_statements = split_sql_statements(GATE_FILE.read_text())
    kept = [s for s in file_statements if not s.rstrip().endswith(VIEW_TO_TABLE)]
    assert len(kept) == len(file_statements) - 1
    statements += [s + ";\n" for s in kept]
    if admit_all:
        statements.append(ADMIT_ALL)
    return statements


def gate_sql(*, actions: bool = True, admit_all: bool = False) -> str:
    """The gate as one script: run it after ``tickers`` exists."""
    return "".join(gate_statements(actions=actions, admit_all=admit_all))


def gate_write_statements() -> list[str]:
    """The run's write of the stored gate, as ``ticker_gate.write_gate`` runs it."""
    return [s + ";\n" for s in ticker_gate.WRITE_SQL]


def gate_write_sql() -> str:
    """The write as one script: run it after the gate's source rows, before anything reads the gate."""
    return "".join(gate_write_statements())


def install_gate(client, *, actions_from: str | None = None, admit_all: bool = False) -> None:
    """Create the gate in the client's database, which already holds ``tickers``.

    ``actions_from`` names a database whose ``actions`` table and rows are copied, so the shell
    windows are that database's; without it ``actions`` is created empty.
    """
    if actions_from:
        client.command(f"CREATE TABLE IF NOT EXISTS actions AS {actions_from}.actions")
        client.command("TRUNCATE TABLE actions")
        client.command(f"INSERT INTO actions SELECT * FROM {actions_from}.actions")
    for statement in gate_statements(actions=not actions_from, admit_all=admit_all):
        client.command(statement)
    ticker_gate.write_gate(client)
