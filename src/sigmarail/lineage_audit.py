"""Weekly lineage audit (ADR 0068 rule 10, populate-lineage.md §6).

For every transform target, the audit takes the pieces that ``build_state`` records as built and
reads their rows again. A piece passes when its recomputed fingerprint equals the recorded ``fp``
and every one of its rows carries exactly the recorded ``build_id``. Otherwise the piece's state
row is deleted, which makes the piece stale (``new``) so the next populate rebuilds it, and the
audit logs the piece with its cause:

* ``fingerprint``: the rows changed after the populate wrote them, for example an in-place edit;
* ``build_id``: some rows were written by something other than the run recorded, such as a manual
  INSERT, the healer, or a run that stopped part way;
* ``missing``: the state row names a piece that has no rows.

A piece that has rows but no state row is already stale and is left to the populate. The audit
only reads targets, and writes nothing but the ``DELETE`` of failing state rows; ``apply=False``
writes nothing at all.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sigmarail.build_id import BUILD_ID_COLUMN, NO_BUILD
from sigmarail.fingerprints import (
    EXCLUDED_COLUMNS,
    NO_PERIOD,
    Column,
    month_pieces_from,
    period_end_sql,
    period_start_sql,
    quote_identifier,
    quote_string,
    row_hash_sql,
    table_columns,
    table_shape,
)

logger = logging.getLogger(__name__)

#: Read-only limits for a production audit run (issue #411).
AUDIT_SETTINGS = {"max_threads": 2, "max_memory_usage": 2_000_000_000}

#: Years of year pieces read by one query; halved down to one on a memory error.
YEARS_PER_QUERY = 4

#: State rows deleted by one statement.
DELETE_PIECES_PER_STATEMENT = 500

CAUSES = ("fingerprint", "build_id", "missing")

_DATE_TYPE = re.compile(r"^(?:Nullable\()?(?:LowCardinality\()?(Date|Date32)\)*$")

PieceKey = Tuple[str, date, date]  # (ticker, period_start, period_end)


@dataclass(frozen=True)
class Finding:
    """One piece that failed the audit."""

    table: str
    kind: str
    ticker: str
    period_start: date
    period_end: date
    cause: str
    detail: str = ""

    def __str__(self) -> str:
        piece = ", ".join(
            part
            for part in (self.ticker, None if self.period_start == NO_PERIOD else str(self.period_start),
                         None if self.period_end in (NO_PERIOD, self.period_start) else str(self.period_end))
            if part
        )
        return f"{self.table} ({self.kind}{': ' + piece if piece else ''}) {self.cause}{': ' + self.detail if self.detail else ''}"


@dataclass
class AuditReport:
    """What the audit checked and what failed."""

    checked: Dict[str, int] = field(default_factory=dict)  # table -> state pieces checked
    findings: List[Finding] = field(default_factory=list)
    skipped: Dict[str, str] = field(default_factory=dict)  # table -> reason
    deleted: int = 0

    @property
    def passed(self) -> bool:
        return not self.findings


# --- reading a target ------------------------------------------------------------------------


def date_key_column(columns: Sequence[Column], keys: Sequence[str]) -> Optional[str]:
    """The first ``Date`` or ``Date32`` column of the table's key: the column pieces are dated by."""
    types = {column.name: column.type for column in columns}
    return next((key for key in keys if _DATE_TYPE.match(types.get(key, ""))), None)


def audit_query(
    table: str,
    kind: str,
    columns: Sequence[Column],
    key_columns: Sequence[str],
    *,
    today: date,
    date_column: Optional[str],
    final: bool = True,
    where: Optional[str] = None,
) -> str:
    """One row per piece of ``table``: its key, ``fp`` and the distinct ``build_id``s of its rows.

    ``fp`` is computed exactly as :func:`sigmarail.fingerprints.fingerprint_query` computes it
    (same row hash, same grouping), so it compares with ``build_state.fp``.
    """
    stored = [column for column in columns if column.name not in EXCLUDED_COLUMNS]
    by_name = {column.name: column for column in stored}
    keys = [by_name[name] for name in key_columns]
    if BUILD_ID_COLUMN not in {column.name for column in columns}:
        raise ValueError(f"{table} has no {BUILD_ID_COLUMN} column")
    no_period = f"toDate('{NO_PERIOD.isoformat()}')"
    if kind == "ticker_period":
        ticker_expr, start_expr, end_expr = "toString(`ticker`)", period_start_sql(quote_identifier(date_column), today), period_end_sql("_period_start", today)
    elif kind == "date":
        ticker_expr, start_expr, end_expr = "''", f"toDate({quote_identifier(date_column)})", "_period_start"
    elif kind == "ticker":
        ticker_expr, start_expr, end_expr = "toString(`ticker`)", no_period, no_period
    elif kind == "table":
        ticker_expr, start_expr, end_expr = "''", no_period, no_period
    else:
        raise ValueError(f"unknown piece kind {kind!r}")
    if kind in ("ticker_period", "date") and not date_column:
        raise ValueError(f"{table}: a {kind} piece needs a date column in the table's key")
    inner = (
        f"SELECT {ticker_expr} AS _ticker, {start_expr} AS _period_start, "
        f"{row_hash_sql(keys, stored)} AS _row_hash, {quote_identifier(BUILD_ID_COLUMN)} AS _build_id "
        f"FROM {quote_identifier(table)}{' FINAL' if final else ''}"
        + (f" WHERE {where}" if where else "")
    )
    return (
        f"SELECT _ticker AS ticker, _period_start AS period_start, {end_expr} AS period_end, "
        "cityHash64(arraySort(groupUniqArray(_row_hash))) AS fp, "
        "arraySort(groupUniqArray(_build_id)) AS build_ids "
        f"FROM ({inner}) GROUP BY _ticker, _period_start"
    )


def year_chunks(first: date, last: date, today: date, years_per_query: int) -> List[Tuple[date, date]]:
    """Date ranges covering [first, last] that never split a piece.

    Year pieces are grouped ``years_per_query`` at a time; the month-piece years are one range
    each, since a year of months is a whole number of pieces.
    """
    cutoff = month_pieces_from(today)
    chunks: List[Tuple[date, date]] = []
    year = first.year
    while year <= last.year:
        end_year = year if year >= cutoff.year else min(year + years_per_query - 1, cutoff.year - 1, last.year)
        chunks.append((date(year, 1, 1), date(end_year, 12, 31)))
        year = end_year + 1
    return chunks


def is_memory_limit_error(error: Exception) -> bool:
    text = str(error)
    return "MEMORY_LIMIT_EXCEEDED" in text or "memory limit exceeded" in text.lower()


def _final_settings(client, table: str, keys: Sequence[str]) -> Dict[str, object]:
    """``FINAL`` per partition when every key lies in one partition: the partition key reads only key columns."""
    rows = client.query(
        "SELECT partition_key FROM system.tables WHERE database = currentDatabase() "
        f"AND name = {quote_string(table)}"
    ).result_rows
    partition_key = (rows[0][0] if rows else "") or ""
    names = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b(?!\s*\()", partition_key))
    if names and names <= set(keys):
        return {"do_not_merge_across_partitions_select_final": 1}
    return {}


def _data_pieces(
    client,
    table: str,
    kind: str,
    columns: Sequence[Column],
    keys: Sequence[str],
    final: bool,
    today: date,
    date_column: Optional[str],
    span: Optional[Tuple[date, date]],
    settings: Mapping[str, object],
) -> Dict[PieceKey, Tuple[int, List[int]]]:
    """Fingerprint and build ids of every piece of ``kind`` in ``span``, splitting on memory errors."""

    def run(where: Optional[str]) -> Dict[PieceKey, Tuple[int, List[int]]]:
        sql = audit_query(table, kind, columns, keys, today=today, date_column=date_column, final=final, where=where)
        return {
            (ticker, start, end): (fp, list(build_ids))
            for ticker, start, end, fp, build_ids in client.query(sql, settings=dict(settings)).result_rows
        }

    if span is None or not date_column:
        return run(None)
    result: Dict[PieceKey, Tuple[int, List[int]]] = {}
    pending = year_chunks(span[0], span[1], today, YEARS_PER_QUERY)
    ident = quote_identifier(date_column)
    while pending:
        lo, hi = pending.pop(0)
        try:
            result.update(run(f"{ident} BETWEEN toDate('{lo.isoformat()}') AND toDate('{hi.isoformat()}')"))
        except Exception as error:  # noqa: BLE001 - only memory errors are split
            if not is_memory_limit_error(error) or lo.year == hi.year:
                raise
            middle = lo.year + (hi.year - lo.year + 1) // 2
            pending[:0] = [(lo, date(middle - 1, 12, 31)), (date(middle, 1, 1), hi)]
            logger.info("audit %s: memory limit on %s..%s, splitting", table, lo, hi)
    return result


def _state_pieces(client, table: str) -> Dict[str, Dict[PieceKey, Tuple[int, str]]]:
    """Built pieces of ``table`` in ``build_state``: kind -> key -> (fp, build_id)."""
    rows = client.query(
        "SELECT toString(kind), ticker, period_start, period_end, fp, build_id FROM build_state FINAL "
        f"WHERE `table` = {quote_string(table)} AND build_id != ''"
    ).result_rows
    pieces: Dict[str, Dict[PieceKey, Tuple[int, str]]] = {}
    for kind, ticker, start, end, fp, build_id in rows:
        pieces.setdefault(kind, {})[(ticker, start, end)] = (fp, build_id)
    return pieces


def compare(
    table: str,
    kind: str,
    state: Mapping[PieceKey, Tuple[int, str]],
    data: Mapping[PieceKey, Tuple[int, Sequence[int]]],
) -> List[Finding]:
    """Findings for each recorded piece whose rows don't match its state row."""
    findings: List[Finding] = []
    for key in sorted(state):
        fp, build_id = state[key]
        found = data.get(key)
        if found is None:
            findings.append(Finding(table, kind, *key, "missing", "no rows"))
            continue
        data_fp, build_ids = found
        expected = [int(build_id)] if build_id.isdigit() else []
        if list(build_ids) != expected:
            shown = ", ".join("outside the populate" if value == NO_BUILD else str(value) for value in build_ids)
            findings.append(Finding(table, kind, *key, "build_id", f"rows from {shown}; state has {build_id}"))
        elif data_fp != fp:
            findings.append(Finding(table, kind, *key, "fingerprint", f"{data_fp} != {fp}"))
    return findings


def delete_state_rows(client, findings: Sequence[Finding]) -> int:
    """Delete the state rows of failing pieces, making them stale. Returns how many were deleted."""
    by_table: Dict[Tuple[str, str], List[Finding]] = {}
    for finding in findings:
        by_table.setdefault((finding.table, finding.kind), []).append(finding)
    deleted = 0
    for (table, kind), items in sorted(by_table.items()):
        for start in range(0, len(items), DELETE_PIECES_PER_STATEMENT):
            batch = items[start:start + DELETE_PIECES_PER_STATEMENT]
            tuples = ", ".join(
                f"({quote_string(item.ticker)}, toDate('{item.period_start.isoformat()}'), "
                f"toDate('{item.period_end.isoformat()}'))"
                for item in batch
            )
            client.command(
                f"DELETE FROM build_state WHERE `table` = {quote_string(table)} AND kind = {quote_string(kind)} "
                f"AND (ticker, period_start, period_end) IN ({tuples})"
            )
            deleted += len(batch)
    return deleted


# --- the audit -------------------------------------------------------------------------------


def audit_table(
    client,
    table: str,
    *,
    today: date,
    settings: Optional[Mapping[str, object]] = None,
) -> Tuple[int, List[Finding], Optional[str]]:
    """Audit one target. Returns (pieces checked, findings, reason skipped)."""
    state = _state_pieces(client, table)
    if not state:
        return 0, [], "no built pieces in build_state"
    columns = table_columns(client, table)
    if BUILD_ID_COLUMN not in {column.name for column in columns}:
        return 0, [], f"no {BUILD_ID_COLUMN} column"
    keys, final = table_shape(client, table)
    date_column = date_key_column(columns, keys)
    query_settings = {**AUDIT_SETTINGS, **(settings or {})}
    if final:
        query_settings = {**_final_settings(client, table, keys), **query_settings}
    findings: List[Finding] = []
    checked = 0
    for kind, pieces in sorted(state.items()):
        checked += len(pieces)
        span = None
        if kind in ("ticker_period", "date"):
            span = (min(key[1] for key in pieces), max(key[2] for key in pieces))
        data = _data_pieces(client, table, kind, columns, keys, final, today, date_column, span, query_settings)
        findings.extend(compare(table, kind, pieces, data))
    return checked, findings, None


def audit(
    client,
    targets: Iterable[str],
    *,
    today: Optional[date] = None,
    apply: bool = True,
    settings: Optional[Mapping[str, object]] = None,
) -> AuditReport:
    """Audit each target; with ``apply``, delete the state rows of the pieces that fail."""
    today = today or date.today()
    report = AuditReport()
    for table in targets:
        checked, findings, skipped = audit_table(client, table, today=today, settings=settings)
        if skipped:
            report.skipped[table] = skipped
            logger.info("audit %s: skipped (%s)", table, skipped)
            continue
        report.checked[table] = checked
        report.findings.extend(findings)
        for finding in findings:
            logger.warning("audit: %s", finding)
        logger.info("audit %s: %d pieces checked, %d failed", table, checked, len(findings))
    if apply and report.findings:
        report.deleted = delete_state_rows(client, report.findings)
        logger.warning("audit: deleted %d state rows; the next populate rebuilds those pieces", report.deleted)
    return report
