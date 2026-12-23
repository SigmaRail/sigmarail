"""Move a renamed company's stored fundamentals to its new symbol (ADR 0132, rules 1 to 5).

The vendor files a company's whole served history under its current symbol,
but serves only about the last five years, a window that moves forward daily.
Older rows stay stored under the old symbol, so the renamed company has no
market cap or filings before the window its new symbol was first loaded with.

One check per rename decides all seven tables: on every ``sf1`` period both
symbols hold, revenue, assets and net income must agree. An accepted rename's
rows are backed up unchanged, moved where the new symbol lacks the key, logged,
and then removed from the old symbol, only while they still equal their backup.
ClickHouse selects and copies the rows; Python only holds the list of renames.

Without ``--apply`` nothing is written. Rule 6 (numbered keys) is not here.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from sigmarail.ch_deletes import delete_and_wait
from sigmarail.price_renames import (
    APPLIED,
    NOTHING_TO_MOVE,
    REFUSED,
    PriceRenamer,
    ReadOnlyClient,
    Rename,
    _as_date,
    daily_update_lock_path,
    hold_daily_update_lock,
)

logger = logging.getLogger(__name__)

LOG_TABLE = "fundamentals_rename_log"

# Why a rename was refused.
VALUES_DISAGREE = "values_disagree"
NO_SHARED_PERIOD = "no_shared_period"
LATER_RENAME_APPLIED = "later_rename_applied"
# Why an applied rename's old rows, stored again or still, were not removed.
OLD_ROWS_CHANGED = "old_rows_changed"
NEW_ROWS_MISSING = "new_rows_missing"

EPOCH = date(1970, 1, 1)
# Renames per write, and per read: every statement carries its renames as
# parameters, and one parameter holds at most 128 KiB. A read scans a whole
# table when the ticker is not first in its key, so it takes many at once.
RENAMES_PER_BATCH = 200
RENAMES_PER_READ = 1500
# One insert may open at most 100 monthly partitions.
YEARS_PER_INSERT = 8


@dataclass(frozen=True)
class CoveredTable:
    """A table whose rows follow a rename. ``key`` is its exact key after the ticker."""

    name: str
    key: Tuple[str, ...]
    partition_date: Optional[str] = "date"

    @property
    def backup(self) -> str:
        return f"{self.name}_rename_backup"


COVERED_TABLES = (
    CoveredTable("sf1", ("date", "dimension", "reportperiod"), partition_date="calendardate"),
    CoveredTable("daily", ("date",)),
    CoveredTable("metrics", ("date",)),
    CoveredTable("sf2", ("date", "ownername", "formtype", "rownum"), partition_date=None),
    CoveredTable("sf3", ("date", "investorid", "securitytype")),
    CoveredTable("sf3a", ("date",)),
    CoveredTable("events", ("date",)),
)


@dataclass(frozen=True)
class Candidate:
    """One rename, the first day its old-symbol rows count from, and the company's later renames."""

    rename: Rename
    since: date = EPOCH
    later: Tuple[Rename, ...] = ()

    @property
    def symbols(self) -> Tuple[str, ...]:
        """The new symbol, then every symbol the company has had since."""
        return (self.rename.new, *(r.new for r in self.later))


@dataclass
class FundamentalsResult:
    rename: Rename
    status: str
    check: str = ""
    periods_shared: int = 0
    periods_agreed: int = 0
    # table -> keys, by what happens (or would happen) to them
    moved: Dict[str, int] = field(default_factory=dict)
    superseded: Dict[str, int] = field(default_factory=dict)
    first_date: Optional[date] = None
    last_date: Optional[date] = None

    @property
    def rows(self) -> int:
        return sum(self.moved.values()) + sum(self.superseded.values())

    def summary(self) -> Dict[str, Any]:
        return {
            "rename_date": self.rename.date.isoformat(),
            "old_ticker": self.rename.old,
            "new_ticker": self.rename.new,
            "old_name": self.rename.contraname,
            "new_name": self.rename.name,
            "status": self.status,
            "check": self.check,
            "periods_shared": self.periods_shared,
            "periods_agreed": self.periods_agreed,
            "moved": self.moved,
            "superseded": self.superseded,
            "first_date": self.first_date.isoformat() if self.first_date else None,
            "last_date": self.last_date.isoformat() if self.last_date else None,
        }


def _key(rename: Rename) -> Tuple[date, str, str]:
    return rename.date, rename.old, rename.new


def later_renames(rename: Rename, renames_from: Mapping[str, Sequence[Rename]]) -> Tuple[Rename, ...]:
    """The company's renames after this one, in date order."""
    chain = [rename]
    while True:
        last = chain[-1]
        following = next((r for r in renames_from.get(last.new, ()) if r.date > last.date), None)
        if following is None:
            return tuple(chain[1:])
        chain.append(following)


def candidates(renames: Iterable[Rename], done: Set[Tuple[date, str, str]]) -> List[Candidate]:
    """Each rename with the span of old-symbol rows that are its own.

    A symbol can be given up more than once, by different companies. Rows dated
    up to an earlier rename away from the symbol belong to that rename, unless
    it is already applied: its own rows are gone, and an older row under the
    symbol came from a company that moved to it since.

    A company that later took its old symbol back needs no move, so that rename
    is left out, and its rows count as its own when it gives the symbol up again.
    """
    renames_from: Dict[str, List[Rename]] = defaultdict(list)
    for r in sorted(renames, key=lambda r: (r.date, r.new, r.old)):
        renames_from[r.old].append(r)
    found = []
    for old_renames in renames_from.values():
        earlier: List[Tuple[Rename, Optional[date]]] = []
        for r in old_renames:
            later = later_renames(r, renames_from)
            back = next((step.date for step in later if step.new == r.old), None)
            if back is None:
                since = max(
                    (e.date + timedelta(days=1) for e, returned in earlier
                     if _key(e) not in done and not (returned and returned <= r.date)),
                    default=EPOCH,
                )
                found.append(Candidate(r, since, later))
            earlier.append((r, back))
    return sorted(found, key=lambda c: (c.rename.date, c.rename.new, c.rename.old))


def waves(items: Sequence[Candidate]) -> List[List[Candidate]]:
    """Date-ordered batches in which no symbol appears twice, so a chain moves one step per batch."""
    batches: List[List[Candidate]] = []
    last: Dict[str, int] = {}
    for c in items:
        pair = {c.rename.old, c.rename.new}
        at = max((last.get(s, -1) for s in pair), default=-1) + 1
        while at < len(batches) and len(batches[at]) >= RENAMES_PER_BATCH:
            at += 1
        if at == len(batches):
            batches.append([])
        batches[at].append(c)
        for s in pair:
            last[s] = at
    return batches


def _batches(items: Sequence[Candidate], size: int = RENAMES_PER_BATCH) -> Iterable[Sequence[Candidate]]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


# The batch's renames as rows: o and n (old and new symbol), d (rename date), f (first day).
RENAMES_SQL = (
    "SELECT r.1 AS o, r.2 AS n, toDate(r.3) AS d, toDate(r.4) AS f FROM (SELECT arrayJoin(arrayZip("
    "{o:Array(String)}, {n:Array(String)}, {d:Array(String)}, {f:Array(String)})) AS r)"
)
# The same renames with every symbol the company has had since: lo, ln, ld, ls.
LATER_SQL = (
    "SELECT r.1 AS lo, r.2 AS ln, toDate(r.3) AS ld, r.4 AS ls FROM (SELECT arrayJoin(arrayZip("
    "{lo:Array(String)}, {ln:Array(String)}, {ld:Array(String)}, {ls:Array(String)})) AS r)"
)


def rename_params(batch: Sequence[Candidate]) -> Dict[str, Any]:
    return {
        "o": [c.rename.old for c in batch],
        "n": [c.rename.new for c in batch],
        "d": [c.rename.date.isoformat() for c in batch],
        "f": [c.since.isoformat() for c in batch],
    }


def later_params(batch: Sequence[Candidate]) -> Dict[str, Any]:
    rows = [(c.rename.old, c.rename.new, c.rename.date.isoformat(), s) for c in batch for s in c.symbols]
    return {name: [r[i] for r in rows] for i, name in enumerate(("lo", "ln", "ld", "ls"))}


def evidence_sql() -> str:
    """Per rename, the ``sf1`` periods both symbols hold and how many carry the same values.

    A period can hold several filings; it agrees when both symbols hold one
    with the same revenue, assets and net income. Unknown equals unknown.
    """
    period = "toString(dimension), toString(calendardate), toString(reportperiod)"
    values = (
        "groupUniqArray((ifNull(toString(revenue), '-'), ifNull(toString(assets), '-'), "
        "ifNull(toString(netinc), '-')))"
    )
    return f"""
SELECT a.o, a.n, a.d, count() AS shared, countIf(hasAny(a.v, b.v)) AS agreed
FROM (
    SELECT r.o AS o, r.n AS n, r.d AS d, ({period}) AS p, {values} AS v
    FROM (SELECT ticker, date, dimension, calendardate, reportperiod, revenue, assets, netinc
          FROM sf1 FINAL WHERE ticker IN {{o:Array(String)}}) AS t
    INNER JOIN ({RENAMES_SQL}) AS r ON toString(t.ticker) = r.o
    WHERE t.date >= r.f AND t.date <= r.d
    GROUP BY o, n, d, p
) AS a
INNER JOIN (
    SELECT l.lo AS o, l.ln AS n, l.ld AS d, ({period}) AS p, {values} AS v
    FROM (SELECT ticker, dimension, calendardate, reportperiod, revenue, assets, netinc
          FROM sf1 FINAL WHERE ticker IN {{ls:Array(String)}}) AS t
    INNER JOIN ({LATER_SQL}) AS l ON toString(t.ticker) = l.ls
    GROUP BY o, n, d, p
) AS b ON a.o = b.o AND a.n = b.n AND a.d = b.d AND a.p = b.p
GROUP BY a.o, a.n, a.d"""


def counts_sql(table: CoveredTable) -> str:
    """Per rename, the old symbol's keys the new symbol lacks and the ones it already holds."""
    key = ", ".join(f"t.{c}" for c in table.key)
    return f"""
SELECT a.o, a.n, a.d, countIf(b.held = 0) AS moved, countIf(b.held = 1) AS superseded, min(a.day), max(a.day)
FROM (
    SELECT DISTINCT r.o AS o, r.n AS n, r.d AS d, t.date AS day, ({key},) AS k
    FROM (SELECT ticker, {", ".join(table.key)} FROM {table.name} WHERE ticker IN {{o:Array(String)}}) AS t
    INNER JOIN ({RENAMES_SQL}) AS r ON toString(t.ticker) = r.o
    WHERE t.date >= r.f AND t.date <= r.d
) AS a
LEFT JOIN (
    SELECT DISTINCT l.lo AS o, l.ln AS n, l.ld AS d, ({key},) AS k, 1 AS held
    FROM (SELECT ticker, {", ".join(table.key)} FROM {table.name} WHERE ticker IN {{ls:Array(String)}}) AS t
    INNER JOIN ({LATER_SQL}) AS l ON toString(t.ticker) = l.ls
) AS b ON a.o = b.o AND a.n = b.n AND a.d = b.d AND a.k = b.k
GROUP BY a.o, a.n, a.d
SETTINGS join_use_nulls = 0"""


def backup_ddl(table: CoveredTable) -> str:
    """The table's append-only backup: its own columns, then the rename."""
    order = ", ".join(("ticker", *table.key, "rename_date"))
    return (
        f"CREATE TABLE IF NOT EXISTS {table.backup} ENGINE = MergeTree ORDER BY ({order}) AS "
        f"SELECT *, toDate('1970-01-01') AS rename_date, '' AS new_ticker, "
        f"toLowCardinality('') AS reason, now('America/New_York') AS backed_up_at FROM {table.name} WHERE 0"
    )


# The backup rows of the batch's renames.
IN_BATCH = (
    "(toString(ticker), new_ticker, toString(rename_date)) IN "
    "arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)})"
)


def backup_sql(table: CoveredTable, columns: Sequence[str]) -> str:
    """Copy the batch's old rows, unchanged, once each. ``reason`` is what happens to the row next."""
    key = ", ".join(table.key)
    cols = ", ".join(columns)
    return f"""
INSERT INTO {table.backup} ({cols}, rename_date, new_ticker, reason, backed_up_at)
SELECT {", ".join(f"t.{c}" for c in columns)}, r.d, r.n,
       if((r.n, {", ".join(f"t.{c}" for c in table.key)}) IN (
           SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN {{n:Array(String)}}
       ), 'superseded', 'moved'), now()
FROM (SELECT {cols} FROM {table.name} FINAL WHERE ticker IN {{o:Array(String)}}) AS t
INNER JOIN ({RENAMES_SQL}) AS r ON toString(t.ticker) = r.o
WHERE t.date >= r.f AND t.date <= r.d
  AND (toString(t.ticker), r.d, {", ".join(f"t.{c}" for c in table.key)}) NOT IN (
      SELECT toString(ticker), rename_date, {key} FROM {table.backup} WHERE {IN_BATCH}
  )"""


def fill_sql(table: CoveredTable, columns: Sequence[str], years: Optional[Tuple[int, int]]) -> str:
    """Copy backed-up rows to the new symbol where it lacks the key. The values are unchanged."""
    key = ", ".join(table.key)
    others = [c for c in columns if c != "ticker"]
    span = f" AND toYear({table.partition_date}) BETWEEN {years[0]} AND {years[1]}" if years else ""
    return (
        f"INSERT INTO {table.name} (ticker, {', '.join(others)}) "
        f"SELECT new_ticker, {', '.join(others)} FROM {table.backup} WHERE {IN_BATCH}{span} "
        f"AND (new_ticker, {key}) NOT IN "
        f"(SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN {{n:Array(String)}})"
    )


def missing_sql(table: CoveredTable) -> str:
    """Per rename, backed-up keys the new symbol does not hold: none before anything is removed."""
    key = ", ".join(table.key)
    return (
        f"SELECT ticker, new_ticker, rename_date, count() FROM {table.backup} WHERE {IN_BATCH} "
        f"AND (new_ticker, {key}) NOT IN "
        f"(SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN {{n:Array(String)}}) "
        "GROUP BY ticker, new_ticker, rename_date"
    )


def changed_sql(table: CoveredTable, columns: Sequence[str]) -> str:
    """Per rename, old rows still stored whose values are no longer the backup's.

    The symbol's next holder can store rows on the same dates, so a key in the
    backup does not prove that the stored row is the one that was copied.
    """
    key = ", ".join(table.key)
    values = ", ".join(c for c in columns if c not in ("ticker", "lastupdated"))
    return f"""
SELECT b.o, b.n, b.d, count()
FROM (
    SELECT toString(ticker) AS o, new_ticker AS n, rename_date AS d, ({key},) AS k, toString(tuple({values})) AS v
    FROM {table.backup} WHERE {IN_BATCH}
) AS b
INNER JOIN (
    SELECT toString(ticker) AS o, ({key},) AS k, toString(tuple({values})) AS v
    FROM {table.name} FINAL WHERE ticker IN {{o:Array(String)}}
) AS s ON b.o = s.o AND b.k = s.k
WHERE b.v != s.v
GROUP BY b.o, b.n, b.d"""


def leftover_sql(table: CoveredTable) -> str:
    """Per rename, old-symbol keys that are in its backup and stored."""
    key = ", ".join(table.key)
    return (
        f"SELECT ticker, new_ticker, rename_date, count() FROM {table.backup} WHERE (toString(ticker), {key}) IN "
        f"(SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN "
        f"(SELECT DISTINCT ticker FROM {table.backup})) GROUP BY ticker, new_ticker, rename_date"
    )


def delete_where(table: CoveredTable) -> str:
    key = ", ".join(table.key)
    return (
        f"ticker IN {{o:Array(String)}} AND (toString(ticker), {key}) IN "
        f"(SELECT toString(ticker), {key} FROM {table.backup} WHERE {IN_BATCH})"
    )


class FundamentalsRenamer:
    """Check, and with ``apply`` carry out, every rename not yet in the log."""

    def __init__(
        self,
        client: Any,
        *,
        apply: bool = False,
        settings: Optional[Dict[str, Any]] = None,
        tables: Sequence[CoveredTable] = COVERED_TABLES,
        today: Optional[date] = None,
    ):
        self.apply = apply
        self.client = client if apply else ReadOnlyClient(client)
        self.settings = settings or {}
        self.tables = tables
        self.today = today or date.today()
        self._columns: Dict[str, List[str]] = {}

    def _query(self, sql: str, parameters: Optional[Mapping[str, Any]] = None, settings: Any = None) -> List[Any]:
        return self.client.query(
            sql, parameters=dict(parameters or {}), settings={**self.settings, **(settings or {})}
        ).result_rows

    def _exists(self, table: str) -> bool:
        return bool(self._query(f"EXISTS TABLE {table}")[0][0])

    def distinct_renames(self) -> List[Rename]:
        """Every rename that has happened: ACTIONS also lists announced ones."""
        found = PriceRenamer(self.client, settings=self.settings).distinct_renames()
        return [r for r in found if r.date <= self.today]

    def backfilled(self) -> bool:
        """Whether the first apply has been run (``main``), which creates the log."""
        return self._exists(LOG_TABLE)

    def logged(self) -> Dict[Tuple[date, str, str], Dict[str, int]]:
        """Each logged rename's tables, with the ``sf1`` periods it was accepted on."""
        found: Dict[Tuple[date, str, str], Dict[str, int]] = defaultdict(dict)
        if self.backfilled():
            for table, day, old, new, agreed in self._query(
                f"SELECT source_table, rename_date, old_ticker, new_ticker, max(periods_agreed) FROM {LOG_TABLE} "
                "GROUP BY source_table, rename_date, old_ticker, new_ticker"
            ):
                found[(_as_date(day), str(old), str(new))][str(table)] = int(agreed)
        return found

    def _done(self) -> Set[Tuple[date, str, str]]:
        """The renames logged for every table."""
        names = {t.name for t in self.tables}
        return {k for k, tables in self.logged().items() if names <= set(tables)}

    def stored_symbols(self) -> Set[str]:
        """Every symbol a covered table holds a row under."""
        return {
            str(row[0])
            for table in self.tables
            for row in self._query(f"SELECT DISTINCT ticker FROM {table.name}")
        }

    def unlogged(self, renames: Optional[Sequence[Rename]] = None) -> List[Candidate]:
        """Renames not yet logged for every table, whose old symbol still holds a row."""
        done = self._done()
        stored = self.stored_symbols()
        return [
            c for c in candidates(self.distinct_renames() if renames is None else renames, done)
            if _key(c.rename) not in done and c.rename.old in stored
        ]

    def run(self, *, tickers: Optional[Set[str]] = None) -> List[FundamentalsResult]:
        left: List[FundamentalsResult] = []
        if self.apply:
            self._ensure_tables()
            left = self._finish()
        renames = self.distinct_renames()
        items = self.unlogged(renames)
        if tickers:
            items = [c for c in items if tickers & {c.rename.old, *c.symbols}]
        # A chain is checked against every later symbol, so the plan needs no simulated moves.
        results = {
            r.rename: r for batch in _batches(items, RENAMES_PER_READ) for r in self.check(batch)
        }
        if self.apply:
            for batch in waves(self._to_apply(renames, results)):
                # Each step is checked again after the last one: it may have brought rows to a
                # symbol, or cleared an earlier holder's rows from it.
                spans = {c.rename: c for c in candidates(renames, self._done())}
                batch = [spans[c.rename] for c in batch]
                checked = self.check(batch)
                self._write([c for c, r in zip(batch, checked) if r.status == APPLIED], checked)
                results.update((r.rename, r) for r in checked)
        return left + sorted(results.values(), key=lambda r: (r.rename.date, r.rename.new, r.rename.old))

    def _to_apply(
        self, renames: Sequence[Rename], plan: Mapping[Rename, FundamentalsResult],
    ) -> List[Candidate]:
        """The renames that passed, and each later step of a company whose rows one of them moves."""
        done, reached, found = self._done(), set(), []
        for c in candidates(renames, done):
            passed = c.rename in plan and plan[c.rename].status == APPLIED
            if _key(c.rename) not in done and (passed or c.rename.old in reached):
                found.append(c)
                reached.add(c.rename.new)
        return found

    def check(self, batch: Sequence[Candidate]) -> List[FundamentalsResult]:
        """The verdict and row counts of each rename. Reads only."""
        params = {**rename_params(batch), **later_params(batch)}
        accepted = self.logged()
        evidence = {
            (_as_date(d), str(o), str(n)): (int(shared), int(agreed))
            for o, n, d, shared, agreed in self._query(evidence_sql(), params)
        }
        results = {}
        for c in batch:
            r = c.rename
            shared, agreed = evidence.get(_key(r), (0, 0))
            result = FundamentalsResult(r, APPLIED, periods_shared=shared, periods_agreed=agreed)
            # A rename already logged for one table passed this check before its rows moved.
            before = accepted.get(_key(r))
            if before:
                result.periods_shared = result.periods_agreed = max(before.values())
            elif not shared:
                result.status, result.check = REFUSED, NO_SHARED_PERIOD
            elif agreed != shared:
                result.status, result.check = REFUSED, VALUES_DISAGREE
            elif any(_key(step) in accepted for step in c.later):
                # The next step is done, so rows moved to the new symbol would stay there.
                result.status, result.check = REFUSED, LATER_RENAME_APPLIED
            results[_key(r)] = result
        for table in self.tables:
            for o, n, d, moved, superseded, first, last in self._query(counts_sql(table), params):
                result = results[(_as_date(d), str(o), str(n))]
                result.moved[table.name] = int(moved)
                result.superseded[table.name] = int(superseded)
                first, last = _as_date(first), _as_date(last)
                result.first_date = min(result.first_date or first, first)
                result.last_date = max(result.last_date or last, last)
            logger.info("%s: %d renames counted", table.name, len(batch))
        for result in results.values():
            if not result.rows:
                result.status, result.check = NOTHING_TO_MOVE, ""
        return [results[_key(c.rename)] for c in batch]

    # writes

    def _ensure_tables(self) -> None:
        from sigmarail.database import _split_sql_statements

        path = Path(__file__).parent / "sql" / "operations" / "fundamentals_renames.sql"
        for statement in _split_sql_statements(path.read_text(encoding="utf-8")):
            self.client.command(statement)
        for table in self.tables:
            self.client.command(backup_ddl(table))

    def _table_columns(self, table: CoveredTable) -> List[str]:
        if table.name not in self._columns:
            stored = {
                name: [str(r[0]) for r in self._query(
                    "SELECT name FROM system.columns WHERE database = currentDatabase() AND table = {t:String} "
                    "AND default_kind NOT IN ('ALIAS', 'MATERIALIZED') ORDER BY position", {"t": name},
                )]
                for name in (table.name, table.backup)
            }
            missing = set(stored[table.name]) - set(stored[table.backup])
            if missing:
                raise RuntimeError(f"{table.backup} lacks {', '.join(sorted(missing))}: add them before moving rows")
            self._columns[table.name] = stored[table.name]
        return self._columns[table.name]

    def _command(self, sql: str, params: Mapping[str, Any]) -> None:
        self.client.command(sql, parameters=dict(params), settings=self.settings)

    def _write(self, batch: Sequence[Candidate], checked: Sequence[FundamentalsResult]) -> None:
        """Back up, fill, log, then remove: a stop at any point is finished by the next run."""
        if not batch:
            return
        logged = self.logged()
        by_rename = {r.rename: r for r in checked}
        for table in self.tables:
            todo = [
                c for c in batch
                if table.name not in logged.get(_key(c.rename), {})
            ]
            if not todo:
                continue
            params = rename_params(todo)
            columns = self._table_columns(table)
            self._command(backup_sql(table, columns), params)
            for years in self._year_spans(table, params):
                self._command(fill_sql(table, columns, years), params)
            for keys, problem in (
                (self._missing(table, params), "backed-up rows are not under the new symbol"),
                (self._changed(table, params), "stored rows no longer equal their backup"),
            ):
                if keys:
                    raise RuntimeError(f"{table.name}: {problem}, so nothing was removed: " + ", ".join(
                        f"{old} -> {new} ({day}, {count} keys)" for (day, old, new), count in sorted(keys.items())
                    ))
            counts = {
                (_as_date(d), str(o), str(n)): (int(moved), int(superseded))
                for o, n, d, moved, superseded in self._query(
                    f"SELECT ticker, new_ticker, rename_date, countIf(reason = 'moved'), countIf(reason = 'superseded') "
                    f"FROM {table.backup} WHERE {IN_BATCH} GROUP BY ticker, new_ticker, rename_date", params,
                )
            }
            rows = []
            for c in todo:
                r = c.rename
                moved, superseded = counts.get(_key(r), (0, 0))
                by_rename[r].moved[table.name], by_rename[r].superseded[table.name] = moved, superseded
                rows.append([
                    table.name, r.date, r.old, r.new, moved, superseded, by_rename[r].periods_agreed, r.actions_row(),
                ])
            self.client.insert(LOG_TABLE, rows, column_names=[
                "source_table", "rename_date", "old_ticker", "new_ticker",
                "rows_moved", "rows_superseded", "periods_agreed", "actions_row",
            ])
            if counts:
                self._delete(table, params)
            logger.info(
                "%s: %d renames, %d keys moved, %d superseded", table.name, len(todo),
                sum(m for m, _ in counts.values()), sum(s for _, s in counts.values()),
            )

    def _year_spans(self, table: CoveredTable, params: Mapping[str, Any]) -> List[Optional[Tuple[int, int]]]:
        if table.partition_date is None:
            return [None]
        count, first, last = self._query(
            f"SELECT count(), min(toYear({table.partition_date})), max(toYear({table.partition_date})) "
            f"FROM {table.backup} WHERE {IN_BATCH}", params,
        )[0]
        if not count:
            return []
        return [(y, y + YEARS_PER_INSERT - 1) for y in range(int(first), int(last) + 1, YEARS_PER_INSERT)]

    def _keys_per_rename(self, sql: str, params: Mapping[str, Any]) -> Dict[Tuple[date, str, str], int]:
        return {(_as_date(d), str(o), str(n)): int(count) for o, n, d, count in self._query(sql, params)}

    def _missing(self, table: CoveredTable, params: Mapping[str, Any]) -> Dict[Tuple[date, str, str], int]:
        return self._keys_per_rename(missing_sql(table), params)

    def _changed(self, table: CoveredTable, params: Mapping[str, Any]) -> Dict[Tuple[date, str, str], int]:
        return self._keys_per_rename(changed_sql(table, self._table_columns(table)), params)

    def _delete(self, table: CoveredTable, params: Mapping[str, Any]) -> None:
        delete_and_wait(
            self.client, self._query, table.name, delete_where(table),
            {k: params[k] for k in ("o", "n", "d")}, rerun_hint="then rerun; logged renames are finished first",
        )

    def _finish(self) -> List[FundamentalsResult]:
        """Remove old rows a stopped run had already moved and logged.

        Returns the renames left as they are: their old symbol now holds other
        values, or their new symbol no longer holds the rows.
        """
        logged = self.logged()
        kept: Dict[Tuple[date, str, str, str], FundamentalsResult] = {}
        for table in self.tables:
            stored = {
                key: count for key, count in self._keys_per_rename(leftover_sql(table), {}).items()
                if table.name in logged.get(key, {})
            }
            left = [Candidate(Rename(date=d, old=o, new=n)) for d, o, n in sorted(stored)]
            for batch in _batches(left):
                params = rename_params(batch)
                changed, missing = self._changed(table, params), self._missing(table, params)
                for c in batch:
                    key = _key(c.rename)
                    check = OLD_ROWS_CHANGED if key in changed else NEW_ROWS_MISSING if key in missing else None
                    if check:
                        result = kept.setdefault((*key, check), FundamentalsResult(c.rename, REFUSED, check))
                        result.superseded[table.name] = stored[key]
                clear = [c for c in batch if _key(c.rename) not in changed and _key(c.rename) not in missing]
                if clear:
                    self._delete(table, rename_params(clear))
        return [kept[key] for key in sorted(kept)]


def report(results: Sequence[FundamentalsResult], *, applied: bool, limit: int = 25) -> str:
    """The load report: totals by table, then every refused rename up to ``limit``."""
    moving = [r for r in results if r.status == APPLIED]
    refused = sorted((r for r in results if r.status == REFUSED), key=lambda r: -r.rows)
    lines = [
        f"FUNDAMENTALS RENAMES ({'applied' if applied else 'read-only'}): {len(results)} checked; "
        f"{'applied' if applied else 'would apply'} {len(moving)}; refused {len(refused)}; "
        f"nothing to move {sum(r.status == NOTHING_TO_MOVE for r in results)}"
    ]
    for table in COVERED_TABLES:
        lines.append(
            f"  {table.name}: {sum(r.moved.get(table.name, 0) for r in moving)} keys to the new symbol, "
            f"{sum(r.superseded.get(table.name, 0) for r in moving)} superseded copies removed"
        )
    for check, words in (
        (VALUES_DISAGREE, "some shared filing periods differ"),
        (NO_SHARED_PERIOD, "no filing period under both symbols"),
        (LATER_RENAME_APPLIED, "the new symbol's own later rename is already applied"),
        (OLD_ROWS_CHANGED, "applied before, and the old symbol's rows now differ from their backup"),
        (NEW_ROWS_MISSING, "applied before, and the new symbol no longer holds the rows"),
    ):
        rows = [r for r in refused if r.check == check]
        lines.append(f"Refused, {words}: {len(rows)}")
        for r in rows[:limit]:
            periods = f"{r.periods_agreed} of {r.periods_shared} periods agree, " if r.periods_shared else ""
            lines.append(f"  {r.rename.date} {r.rename.old} -> {r.rename.new}: {periods}{r.rows} rows stay")
        if len(rows) > limit:
            lines.append(f"  and {len(rows) - limit} more")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args
    from sigmarail.database import get_client

    parser = argparse.ArgumentParser(
        description="Move renamed companies' stored fundamentals to the new symbol (ADR 0132). Read-only unless --apply.",
        parents=[create_shared_parser()],
    )
    parser.add_argument(
        "--apply", action="store_true",
        help=(
            "Write: back up, move, log and remove, holding the daily update's lock (as sigmarail-price-renames "
            "does). The first apply also lets the daily load apply later renames"
        ),
    )
    parser.add_argument("--tickers", nargs="+", help="Only renames involving these symbols")
    parser.add_argument("--report", type=Path, help="Also write every result as JSON lines to this file")
    parser.add_argument("--limit", type=int, default=25, help="Refused renames printed for each reason")
    args = parser.parse_args(argv)
    process_shared_args(args)

    lock = None
    client = get_client()
    tickers = {t.strip().upper() for v in (args.tickers or []) for t in v.split(",") if t.strip()}
    if args.apply:
        if tickers and not FundamentalsRenamer(client).backfilled():
            # The nightly load applies renames once the log exists, so a first apply of a
            # few symbols would let it move all the others.
            print("The first --apply covers every rename: run it without --tickers.", flush=True)
            return 2
        path = daily_update_lock_path()
        lock = hold_daily_update_lock(path) if path else None
        if lock is None:
            print(
                "--apply needs the daily update's lock: set SIGMARAIL_UPDATE_LOCK_FILE or SIGMARAIL_LOG_DIR, "
                f"and wait until no update holds it ({path}).", flush=True,
            )
            return 2
    try:
        results = FundamentalsRenamer(client, apply=args.apply).run(tickers=tickers or None)
        print(report(results, applied=args.apply, limit=args.limit), flush=True)
        if args.report:
            args.report.write_text("".join(json.dumps(r.summary()) + "\n" for r in results), encoding="utf-8")
        return 0
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
