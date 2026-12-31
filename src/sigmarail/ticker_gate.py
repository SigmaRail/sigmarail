"""The ticker gate's per-populate report and guard (ADR 0135 rules 4, 5 and 8).

``admitted_tickers`` (``sql/schema/011-schema-admitted_tickers.sql``) is the one gate every
derived table takes its tickers from. After each populate this module:

- reports the tickers held out for having no ticker-list entry (rule 4), the categories that
  fall to the mapping's fallback row with their ticker counts (rule 5), and every shell
  window with its dates (rule 3);
- counts, in every derived table, the held-out tickers and the rows dated inside a shell
  window (a weekly row by its whole week), and fails the run on any count above zero (rule 8).
  A run limited to some dates or tickers, and every run in a snapshot table, fails only for the
  excluded rows it wrote itself, and reports the rest.

It also holds the query for the gate's shell days, which ``fingerprints.py`` records as pieces
at the start of each run (rule 11), and the write of the stored gate (rule 12): ``admitted_tickers``
is a table holding the rows of the view ``admitted_tickers_definition``, and :func:`write_gate`
is the only code that fills it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from sigmarail.build_id import BUILD_ID_COLUMN, MARKER_COLUMN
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


def gate_statements(text: str) -> List[str]:
    """The definition's ``CREATE VIEW`` and every mapping-seed ``INSERT`` in a gate file's text.

    Comments are stripped and the text split at each ``;``; the statements come back in file
    order, each normalised as ``lineage.code_fingerprint`` normalises a view's SQL (rule 12).
    """
    pattern = _decides_rows(GATE_DEFINITION)
    text = re.sub(r"/\*.*?\*/", " ", re.sub(r"--[^\n]*", " ", text or ""), flags=re.S)
    statements = (normalise_sql(part) for part in text.split(";"))
    return [statement for statement in statements if pattern.match(statement)]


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


def _rows(n: int) -> str:
    return f"{n} {'row' if n == 1 else 'rows'}"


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


@dataclass(frozen=True)
class GateRun:
    """The populate the guard judges (rule 8).

    Where a run leaves excluded rows it could not remove, only the ones it wrote itself, found by
    its ``build_id``, fail it. That is every table of a ``limited`` run (recent dates, a date range
    or some tickers), which leaves older pieces and orphans to a later run, and in any run the
    ``snapshots``, whose rows are written once and never deleted.
    """

    build_id: int
    limited: bool = False
    snapshots: FrozenSet[str] = frozenset()
    #: Per table, the first and last days where the driver gave earlier runs' rows this run's
    #: ``build_id`` (``lineage.Driver.restamped``): there it doesn't show who wrote a row.
    restamped: Mapping[str, Sequence[Tuple[date, date]]] = field(default_factory=dict)

    def fails_only_for_its_own(self, table: str) -> bool:
        return self.limited or table in self.snapshots


def guard_sql(table: str, has_date: bool, run: Optional[GateRun] = None, *, final: bool = False) -> str:
    """Held-out tickers, their rows, and rows dated inside a shell window, in one derived table.

    A row of a week-dated table counts when its whole week, Monday to Sunday, is inside the
    window: the merger's week keeps its row, dated a Monday before the merger (rule 8).

    The fourth number is the excluded rows that ``run`` wrote, whatever their date, 0 without a
    ``run``. Rows in a stretch the driver restamped don't count, as they can be an earlier run's.

    ``final`` for a table with deletion markers: without it, a held-out ticker's marked rows count.
    """
    last_day = "toMonday(d.date) + 6" if table in WEEK_DATED_TABLES else "d.date"
    in_window = (
        "g.gate_ticker != '' AND g.gate_from IS NOT NULL "
        f"AND d.date >= g.gate_from AND {last_day} < g.gate_to"
    ) if has_date else "0"
    columns = "ticker, date" if has_date else "ticker"
    written = "toUInt64(0)"
    if run:
        columns += f", {BUILD_ID_COLUMN}"
        own = f"d.{BUILD_ID_COLUMN} = {int(run.build_id)}"
        for first, last in run.restamped.get(table, ()) if has_date else ():
            own += f" AND d.date NOT BETWEEN toDate('{first.isoformat()}') AND toDate('{last.isoformat()}')"
        written = f"countIf({own} AND (g.gate_ticker = '' OR ({in_window})))"
    return (
        f"SELECT uniqExactIf(d.ticker, g.gate_ticker = ''), countIf(g.gate_ticker = ''), "
        f"countIf({in_window}), {written} "
        f"FROM (SELECT {columns} FROM {table}{' FINAL' if final else ''}) AS d "
        f"LEFT JOIN {_GATE_ROWS} ON g.gate_ticker = d.ticker"
    )


@dataclass(frozen=True)
class GuardCount:
    table: str
    held_out_tickers: int
    held_out_rows: int
    window_rows: int
    #: The excluded rows this run wrote itself, counted where only those fail it; 0 elsewhere.
    written_rows: int = 0

    @property
    def failed(self) -> bool:
        return self.held_out_rows > 0 or self.window_rows > 0

    @property
    def left_over(self) -> bool:
        """Some excluded rows are not known to be this run's."""
        return self.held_out_rows + self.window_rows > self.written_rows


def guard_counts(client, tables: Iterable[Tuple[str, bool]], run: Optional[GateRun] = None) -> List[GuardCount]:
    """The counts of each table; with ``run``, also the excluded rows it wrote where only those fail it.

    A table without a ``build_id`` can't show them and reads 0. No table a transform writes is
    without one.
    """
    tables = list(tables)
    names = [table for table, _ in tables]
    stamped = _tables_with(client, names, BUILD_ID_COLUMN) if run else set()
    marked = _tables_with(client, names, MARKER_COLUMN)
    counts = []
    for table, has_date in tables:
        own = run if run and run.fails_only_for_its_own(table) and table in stamped else None
        sql = guard_sql(table, has_date, own, final=table in marked)
        counts.append(GuardCount(table, *(int(n) for n in _query(client, sql)[0])))
    return counts


def _tables_with(client, tables: Sequence[str], column: str) -> Set[str]:
    return {str(table) for table, in client.query(
        "SELECT table FROM system.columns WHERE database = currentDatabase() "
        f"AND table IN {{names:Array(String)}} AND name = '{column}'",
        parameters={"names": list(tables)},
    ).result_rows}


def _listed(failed: Sequence[GuardCount]) -> str:
    return "; ".join(
        f"{c.table} ({c.held_out_tickers} held-out {_tickers(c.held_out_tickers)} with {_rows(c.held_out_rows)}, "
        f"{_rows(c.window_rows)} in a shell window)"
        for c in failed
    )


def guard_message(counts: Sequence[GuardCount]) -> Optional[str]:
    """None when every derived table is clean; otherwise the reason the run fails."""
    failed = [c for c in counts if c.failed]
    if not failed:
        return None
    return (
        f"The populate failed the ticker gate check: {len(failed)} derived "
        f"{'table holds' if len(failed) == 1 else 'tables hold'} rows the gate excludes: "
        + _listed(failed)
        + ". Rebuild each table named, or delete its held-out rows, then run the populate again."
    )


def leftover_message(counts: Sequence[GuardCount]) -> Optional[str]:
    """What a limited run says of the excluded rows it left; None when there are none."""
    failed = [c for c in counts if c.left_over]
    if not failed:
        return None
    return (
        f"Ticker gate check: {len(failed)} derived {'table holds' if len(failed) == 1 else 'tables hold'} "
        f"rows the gate excludes: {_listed(failed)}. This run was limited to some dates or tickers, so rows "
        "from earlier runs do not fail it. The next history run or full populate rebuilds what is stale and "
        "fails on any that are left."
    )


def snapshot_message(counts: Sequence[GuardCount]) -> Optional[str]:
    """What any run says of the excluded rows it left in snapshot tables; None when there are none."""
    failed = [c for c in counts if c.left_over]
    if not failed:
        return None
    return (
        f"Ticker gate check: {len(failed)} snapshot {'table holds' if len(failed) == 1 else 'tables hold'} "
        f"rows the gate excludes: {_listed(failed)}. A snapshot is written once and no run rebuilds or deletes "
        "it, so rows from earlier runs do not fail this one. They stay until the owner approves removing them."
    )


def written_message(counts: Sequence[GuardCount]) -> Optional[str]:
    """None when the run wrote none of the excluded rows; otherwise the reason it fails."""
    wrote = [c for c in counts if c.written_rows]
    if not wrote:
        return None
    return (
        "The populate failed the ticker gate check: this run wrote rows the gate excludes: "
        + "; ".join(f"{c.table} ({_rows(c.written_rows)})" for c in wrote)
        + ". The transform of each table named does not apply the ticker gate: correct it, then run the "
        "populate again."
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


def report_and_guard(
    client, targets: Iterable[str], *, write: bool = True, run: Optional[GateRun] = None
) -> Optional[str]:
    """Log the report, run the guard; return the failure message, or None when it passes.

    Run by hand it writes the stored gate first (rule 12) and fails on any excluded row. A
    populate, which wrote the gate before its first transform, passes ``write=False`` and itself
    as ``run``: where it fails only for the excluded rows it wrote, the others are logged as a
    warning.
    """
    if write:
        write_gate(client)
    for line in gate_report(client).lines():
        logger.info(line)
        print(line, flush=True)
    counts = guard_counts(client, guarded_tables(client, targets), run)
    snapshots = [c for c in counts if run and c.table in run.snapshots]
    others = [c for c in counts if c not in snapshots]
    limited = bool(run and run.limited)
    for warning in (leftover_message(others) if limited else None, snapshot_message(snapshots)):
        if warning:
            logger.warning(warning)
            print(f"⚠️  {warning}", flush=True)
    failures = [guard_message(others), written_message(snapshots)] if not limited else [written_message(counts)]
    message = " ".join(failure for failure in failures if failure) or None
    if message:
        logger.error(message)
    return message
