"""The ticker gate's per-populate report and guard (ADR 0135 rules 4, 5 and 8).

``admitted_tickers`` (``sql/schema/011-schema-admitted_tickers.sql``) is the one gate every
derived table takes its tickers from. After each populate this module:

- reports the tickers held out for having no ticker-list entry (rule 4), the categories that
  fall to the mapping's fallback row with their ticker counts (rule 5), and every shell
  window with its dates (rule 3);
- counts, in every derived table, the held-out tickers and the rows dated inside a shell
  window (a weekly row by its whole week), and fails the run on any count above zero (rule 8).

It also holds the query for the gate's shell days, which ``fingerprints.py`` records as pieces
at the start of each run (rule 11), and the write of the stored gate (rule 12): ``admitted_tickers``
is a table holding the rows of the view ``admitted_tickers_definition``, and :func:`write_gate`
is the only code that fills it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from sigmarail.sql_script import normalise_sql

logger = logging.getLogger(__name__)

#: The stored gate, a table: what every transform, the shell days and the guard read (rule 12).
GATE_VIEW = "admitted_tickers"
#: The view that defines the gate. Only the write reads it (rule 12).
GATE_DEFINITION = "admitted_tickers_definition"
#: The table the write fills before it swaps it in.
GATE_NEW = "admitted_tickers_new"
GATE_SCHEMA_FILE = Path(__file__).resolve().parent / "sql" / "schema" / "011-schema-admitted_tickers.sql"
PRICE_LISTS = "'SEP', 'stocks', 'SFP', 'funds'"
# Each guard and report query reads at most this much (the nightly job's limits).
QUERY_SETTINGS = {"max_memory_usage": 2_000_000_000, "max_threads": 4}

#: The derived tables that date a row its week's Monday. Such a row is built from the week's
#: admitted days only, so the guard counts it when its whole week is inside a window (rule 8).
WEEK_DATED_TABLES = frozenset({"ema_weekly", "weekly_metrics", "weekly_metrics_derived"})

_GATE_ROWS = (
    "(SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to "
    f"FROM {GATE_VIEW}) AS g"
)


#: The statements of the gate's file that decide its rows (rule 12).
def _decides_rows(view: str) -> "re.Pattern[str]":
    return re.compile(
        rf"(?i)^(CREATE\s+VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?)`?{view}`?(\s)|^INSERT\s+INTO\s+`?security_type_map`?[\s(]"
    )


def gate_statements(text: str, view: str = GATE_DEFINITION) -> List[str]:
    """The definition's ``CREATE VIEW`` and every mapping-seed ``INSERT`` in a gate file's text.

    Comments are stripped and the text split at each ``;``; the statements come back in file
    order, each normalised as ``lineage.code_fingerprint`` normalises a view's SQL (rule 12).
    ``view`` is the name the text gives the definition: the file before rule 12 named it
    ``admitted_tickers``, and its statement comes back under the definition's name, so the
    one-off re-key can compare the two files.
    """
    pattern = _decides_rows(view)
    text = re.sub(r"/\*.*?\*/", " ", re.sub(r"--[^\n]*", " ", text or ""), flags=re.S)
    statements = (normalise_sql(part) for part in text.split(";"))
    kept = [statement for statement in statements if pattern.match(statement)]
    if view != GATE_DEFINITION:
        kept = [pattern.sub(lambda m: f"{m.group(1)}{GATE_DEFINITION}{m.group(2)}" if m.group(1) else m.group(0),
                            statement, count=1) for statement in kept]
    return kept


#: Rows the stored gate and its definition do not share: 0 after a write (rule 12, test a).
STORED_GATE_DIFFERENCE_SQL = f"""
SELECT (SELECT count() FROM (SELECT * FROM {GATE_VIEW} EXCEPT SELECT * FROM {GATE_DEFINITION}))
     + (SELECT count() FROM (SELECT * FROM {GATE_DEFINITION} EXCEPT SELECT * FROM {GATE_VIEW}))
"""


def gate_sql() -> str:
    """The gate's part of a reader's code fingerprint: its definition and its mapping seed.

    A new mapping version or a change to the definition marks every piece that reads the gate
    stale (rule 1). The mapping table's and the stored table's DDL, the ``DROP``s and the
    comments stay out, so a storage-only edit to the file marks nothing (rule 12).
    """
    return ";\n".join(gate_statements(GATE_SCHEMA_FILE.read_text(encoding="utf-8")))


def reads_gate(body: str) -> bool:
    return GATE_VIEW in (body or "")


# --- report (rules 3, 4 and 5) ------------------------------------------------------------------

UNLISTED_SQL = f"""
SELECT price_table, ticker
FROM (
    SELECT 'sep' AS price_table, ticker FROM sep GROUP BY ticker
    UNION ALL
    SELECT 'sfp' AS price_table, ticker FROM sfp GROUP BY ticker
)
WHERE ticker NOT IN (SELECT ticker FROM tickers FINAL WHERE `table` IN ({PRICE_LISTS}))
ORDER BY price_table, ticker
"""

FALLBACK_SQL = f"""
WITH map AS (
    SELECT match_on, value
    FROM security_type_map FINAL
    WHERE mapping_version = (SELECT max(mapping_version) FROM security_type_map)
)
SELECT category, uniqExact(ticker) AS tickers
FROM tickers FINAL
WHERE `table` IN ({PRICE_LISTS})
  AND category NOT IN (SELECT value FROM map WHERE match_on = 'category')
  AND toFloat64OrZero(siccode) NOT IN (SELECT toFloat64(value) FROM map WHERE match_on = 'siccode')
GROUP BY category
ORDER BY category
"""

WINDOWS_SQL = f"""
SELECT DISTINCT ticker, shell_from, admitted_from
FROM {GATE_VIEW}
WHERE shell_from IS NOT NULL
ORDER BY ticker
"""

#: The write (rule 12): a new table filled from the definition, swapped in so that a reader sees
#: the old rows or the new, never none. The table takes the definition's columns each time.
WRITE_SQL = (
    f"DROP TABLE IF EXISTS {GATE_NEW}",
    f"CREATE TABLE {GATE_NEW} ENGINE = MergeTree ORDER BY ticker AS SELECT * FROM {GATE_DEFINITION}",
    f"EXCHANGE TABLES {GATE_NEW} AND {GATE_VIEW}",
    f"DROP TABLE {GATE_NEW}",
)


def gate_is_stored(client) -> bool:
    """Whether the gate is a stored table with its definition beside it: the rule 12 schema is loaded."""
    engines = dict(client.query(
        "SELECT name, engine FROM system.tables WHERE database = currentDatabase() "
        f"AND name IN ('{GATE_VIEW}', '{GATE_DEFINITION}')").result_rows)
    return engines.get(GATE_DEFINITION) == "View" and engines.get(GATE_VIEW, "View") != "View"


def write_gate(client) -> None:
    """Store the gate's rows: fill a new table from the definition and swap it in (rule 12).

    Called once by every run that executes a gated transform, before the first one, and by the
    guard and report when run by hand. Any error is raised: the caller stops before a transform.
    """
    for statement in WRITE_SQL:
        client.command(statement, settings=QUERY_SETTINGS)
    logger.info("Ticker gate: %s written from %s", GATE_VIEW, GATE_DEFINITION)


#: One (ticker, day) row for every day inside a shell window, [shell_from, admitted_from). The
#: lineage records these days as pieces, and every gate reader takes them as an input (rule 11).
SHELL_DAYS_SQL = f"""
SELECT
    toString(ticker) AS ticker,
    arrayJoin(arrayMap(n -> shell_from + n, range(toUInt32(dateDiff('day', shell_from, admitted_from))))) AS day
FROM (
    SELECT DISTINCT ticker, assumeNotNull(shell_from) AS shell_from, assumeNotNull(admitted_from) AS admitted_from
    FROM {GATE_VIEW}
    WHERE shell_from IS NOT NULL AND admitted_from > shell_from
)
"""


@dataclass(frozen=True)
class GateReport:
    unlisted: Tuple[Tuple[str, str], ...]          # (price table, ticker)
    fallback: Tuple[Tuple[str, int], ...]          # (category, tickers)
    windows: Tuple[Tuple[str, date, date], ...]    # (ticker, shell_from, admitted_from)

    def lines(self) -> List[str]:
        """The report as sentences a person reads in the populate log."""
        out: List[str] = []
        if self.unlisted:
            by_table = {}
            for table, ticker in self.unlisted:
                by_table.setdefault(table, []).append(ticker)
            names = {"sep": "stock", "sfp": "fund"}
            for table in sorted(by_table):
                tickers = by_table[table]
                out.append(
                    f"Held out with no ticker-list entry, from the {names.get(table, table)} prices: "
                    f"{len(tickers)} {_tickers(len(tickers))}: {', '.join(tickers)}."
                )
        else:
            out.append("Every ticker in the stock and fund prices has a ticker-list entry.")
        if self.fallback:
            parts = [f"{_quoted(category)} ({count} {_tickers(count)})" for category, count in self.fallback]
            out.append(
                "Held out because the security-type mapping does not name the category: "
                + "; ".join(parts) + "."
            )
        else:
            out.append("The security-type mapping names every category in the ticker list.")
        if self.windows:
            out.append(
                f"Shell months held out: {len(self.windows)} {_tickers(len(self.windows))}, "
                "each from its listing to the day before its merger."
            )
            for ticker, shell_from, admitted_from in self.windows:
                last = date.fromordinal(admitted_from.toordinal() - 1)
                out.append(f"  {ticker}: {shell_from.isoformat()} to {last.isoformat()}.")
        else:
            out.append("No ticker has shell months held out.")
        return out


def _tickers(n: int) -> str:
    return "ticker" if n == 1 else "tickers"


def _quoted(category: str) -> str:
    return f"'{category}'" if category else "a blank category"


def _query(client, sql: str) -> list:
    return client.query(sql, settings=QUERY_SETTINGS).result_rows


def gate_report(client) -> GateReport:
    return GateReport(
        unlisted=tuple((str(t), str(k)) for t, k in _query(client, UNLISTED_SQL)),
        fallback=tuple((str(c), int(n)) for c, n in _query(client, FALLBACK_SQL)),
        windows=tuple((str(t), f, a) for t, f, a in _query(client, WINDOWS_SQL)),
    )


# --- guard (rule 8) -------------------------------------------------------------------------------


def guard_sql(table: str, has_date: bool) -> str:
    """Held-out tickers and rows dated inside a shell window, in one derived table.

    A row of a week-dated table counts when its whole week, Monday to Sunday, is inside the
    window: the merger's week keeps its row, dated a Monday before the merger (rule 8).
    """
    last_day = "toMonday(d.date) + 6" if table in WEEK_DATED_TABLES else "d.date"
    window = (
        "countIf(g.gate_ticker != '' AND g.gate_from IS NOT NULL "
        f"AND d.date >= g.gate_from AND {last_day} < g.gate_to)"
        if has_date
        else "toUInt64(0)"
    )
    columns = "ticker, date" if has_date else "ticker"
    return (
        f"SELECT uniqExactIf(d.ticker, g.gate_ticker = ''), {window} "
        f"FROM (SELECT {columns} FROM {table}) AS d "
        f"LEFT JOIN {_GATE_ROWS} ON g.gate_ticker = d.ticker"
    )


@dataclass(frozen=True)
class GuardCount:
    table: str
    held_out_tickers: int
    window_rows: int

    @property
    def failed(self) -> bool:
        return self.held_out_tickers > 0 or self.window_rows > 0


def guard_counts(client, tables: Iterable[Tuple[str, bool]]) -> List[GuardCount]:
    counts = []
    for table, has_date in tables:
        held, rows = _query(client, guard_sql(table, has_date))[0]
        counts.append(GuardCount(table, int(held), int(rows)))
    return counts


def guard_message(counts: Sequence[GuardCount]) -> Optional[str]:
    """None when every derived table is clean; otherwise the reason the run fails."""
    failed = [c for c in counts if c.failed]
    if not failed:
        return None
    parts = [
        f"{c.table} ({c.held_out_tickers} held-out {_tickers(c.held_out_tickers)}, "
        f"{c.window_rows} {'row' if c.window_rows == 1 else 'rows'} in a shell window)"
        for c in failed
    ]
    return (
        f"The populate failed the ticker gate check: {len(failed)} derived "
        f"{'table holds' if len(failed) == 1 else 'tables hold'} rows the gate excludes: "
        + "; ".join(parts)
        + ". Rebuild each table named, or delete its held-out rows, then run the populate again."
    )


def guarded_tables(client, targets: Iterable[str]) -> List[Tuple[str, bool]]:
    """The derived tables with a ticker column, and whether each also has a date column."""
    names = sorted(set(targets))
    if not names:
        return []
    rows = client.query(
        "SELECT table, groupArray(name) FROM system.columns "
        "WHERE database = currentDatabase() AND table IN {names:Array(String)} "
        "AND name IN ('ticker', 'date') GROUP BY table",
        parameters={"names": names},
    ).result_rows
    return [(table, "date" in cols) for table, cols in sorted(rows) if "ticker" in cols]


def report_and_guard(client, targets: Iterable[str], *, write: bool = True) -> Optional[str]:
    """Log the report, run the guard; return the failure message, or None when it passes.

    Run by hand it writes the stored gate first (rule 12). A populate, which wrote the gate
    before its first transform, passes ``write=False``.
    """
    if write:
        write_gate(client)
    for line in gate_report(client).lines():
        logger.info(line)
        print(line, flush=True)
    message = guard_message(guard_counts(client, guarded_tables(client, targets)))
    if message:
        logger.error(message)
    return message
