"""Move a renamed company's stored fundamentals to its new symbol (ADR 0132, rules 1 to 5).

The vendor files a company's whole served history under its current symbol,
but serves only about the last five years, a window that moves forward daily.
Older rows stay stored under the old symbol, so the renamed company has no
market cap or filings before the window its new symbol was first loaded with.

One check per rename decides all seven tables: on every ``sf1`` period both
symbols hold, revenue, assets and net income must agree, and ACTIONS and TICKERS
must show the renamed company as the only one the old symbol's rows can belong
to (``candidates_sql``). An accepted rename's rows are backed up unchanged,
moved where the new symbol lacks the key, logged, and then removed from the old
symbol, only while they still equal their backup. ClickHouse selects and copies
the rows; Python only holds the list of renames.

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
    ReadOnlyClient,
    Rename,
    _as_date,
    daily_update_lock_path,
    hold_daily_update_lock,
)

logger = logging.getLogger(__name__)

LOG_TABLE = "fundamentals_rename_log"
# One row per completed hand run over every rename: the daily load applies renames once it has one.
RUNS_TABLE = "fundamentals_rename_runs"

# Why a rename was refused.
VALUES_DISAGREE = "values_disagree"
NO_SHARED_PERIOD = "no_shared_period"
LATER_RENAME_APPLIED = "later_rename_applied"
COMPANY_NOT_LISTED = "company_not_listed"
OLD_SYMBOL_SHARED = "old_symbol_shared"
OLD_ROWS_UNEXPLAINED = "old_rows_unexplained"
LATER_STEP_REFUSED = "later_step_refused"
# Why an applied rename's old rows, stored again or still, were not removed.
OLD_ROWS_CHANGED = "old_rows_changed"
NEW_ROWS_MISSING = "new_rows_missing"
OLD_ROWS_HELD = "old_rows_held"

EPOCH = date(1970, 1, 1)
# A company's rows can still arrive under its old symbol for about a quarter after it left.
LATE_DAYS = 92
# TICKERS' first quarter and first price can be later than a company's first stored filing.
START_MARGIN_YEARS = 2
# TICKERS' lists of companies and funds, under both of their names. The one left out,
# holdings_investor, lists investors, whose codes aren't symbols.
COMPANY_LISTS = "'SEP', 'stocks', 'SFP', 'funds', 'SF1', 'fundamentals', 'insiders'"
# Renames per statement that names them: they are parameters, of at most 128 KiB each. The
# plan names none; ClickHouse selects them from ACTIONS.
RENAMES_PER_BATCH = 200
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


# A rename: its date, the old symbol and the new one.
Key = Tuple[date, str, str]


@dataclass(frozen=True)
class Candidate:
    """One rename, the first day of the old-symbol rows it may move, and the company's later renames.

    ``problem`` says why ACTIONS and TICKERS cannot show whose the old symbol's rows are.
    """

    rename: Rename
    since: date = EPOCH
    later: Tuple[Rename, ...] = ()
    problem: str = ""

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
    # keys under the old symbol that no company the records name explains
    unexplained: int = 0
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
            "unexplained": self.unexplained,
            "first_date": self.first_date.isoformat() if self.first_date else None,
            "last_date": self.last_date.isoformat() if self.last_date else None,
        }


def _key(rename: Rename) -> Key:
    return rename.date, rename.old, rename.new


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


def hold_steps(found: Sequence[Candidate], results: Mapping[Key, FundamentalsResult]) -> None:
    """Refuse a step of a chain whose rows could not go on to the company's current symbol."""
    by_key = {_key(c.rename): c for c in found}
    refused = []
    for key, result in results.items():
        if result.status != APPLIED:
            continue
        for step in by_key[key].later:
            following = by_key.get(_key(step))
            if following is None:
                continue  # the company came back to the symbol this step left
            checked = results.get(_key(step))
            if (
                following.problem
                or (checked and (checked.status == REFUSED or checked.unexplained))
                or (result.first_date and result.first_date < following.since)
            ):
                refused.append(result)
                break
    for result in refused:
        result.status, result.check = REFUSED, LATER_STEP_REFUSED


def _batches(items: Sequence[Candidate], size: int = RENAMES_PER_BATCH) -> Iterable[Sequence[Candidate]]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


# The batch's renames as rows: o and n (old and new symbol), d (rename date), f (first day).
RENAMES_SQL = (
    "SELECT r.1 AS o, r.2 AS n, toDate(r.3) AS d, toDate(r.4) AS f FROM (SELECT arrayJoin(arrayZip("
    "{o:Array(String)}, {n:Array(String)}, {d:Array(String)}, {f:Array(String)})) AS r)"
)


def rename_params(batch: Sequence[Candidate]) -> Dict[str, Any]:
    return {
        "o": [c.rename.old for c in batch],
        "n": [c.rename.new for c in batch],
        "d": [c.rename.date.isoformat() for c in batch],
        "f": [c.since.isoformat() for c in batch],
    }


def candidates_sql(batch: bool = False, stored_in: str = "") -> str:
    """Every rename to {today}, with the old-symbol rows ACTIONS and TICKERS show to be its company's.

    The vendor files a company's whole history under its current symbol, so a row's
    date does not say who it belongs to: a symbol's next holder can have rows there
    from long before it took the symbol. A row is the renamed company's when

    - TICKERS lists exactly one company under the symbol its renames end at (``p``),
    - every other company known to hold the old symbol on or after the rename
      (listed there, renamed to it, or renamed away from it later) started after
      the rename, so it can have no earlier row (``other_first``), and
    - the row is dated after the last earlier holder left (``left_on``), plus the
      days in which that holder's rows can still arrive (``quiet_to``), and not
      before the company itself started (``first``).

    ``since`` is the first day that meets the last test. A company starts two years
    before its first quarter or price in TICKERS, a fund at its first price; a
    company whose start is unknown may have started at any time. ``path`` is the
    rename and the company's later ones; a later departure from the new symbol is
    the company's only if no other company arrived there in between. A company that
    later took its old symbol back needs no move, so that rename is left out.
    ``batch`` keeps only the renames in the parameters o, n and d, ``stored_in`` those
    whose old symbol has rows in that table.
    """
    only = (
        " AND (o, n, toString(d)) IN arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)})"
        if batch else ""
    ) + (f" AND o IN (SELECT DISTINCT toString(ticker) FROM {stored_in})" if stored_in else "")
    never, always = "toDate('2149-06-06')", "toDate('1970-01-01')"
    return f"""
WITH RECURSIVE
renames AS (
    SELECT toString(contraticker) AS o, toString(ticker) AS n, toDate(date) AS d,
           min(toString(name)) AS new_name, min(toString(contraname)) AS old_name
    FROM (SELECT * FROM actions FINAL) AS a
    WHERE action = 'tickerchangefrom' AND ticker != '' AND contraticker != ''
      AND toString(ticker) != toString(contraticker) AND toDate(date) <= {{today:Date}}
    GROUP BY o, n, d
),
departures AS (SELECT o AS s, arraySort(groupArray((d, n))) AS gone FROM renames GROUP BY o),
arrivals AS (SELECT n AS s, arraySort(groupArray((d, o))) AS came FROM renames GROUP BY n),
steps AS (
    SELECT r.o AS o, r.n AS n, r.d AS d, arrayFirst(x -> x.1 > r.d, g.gone) AS step
    FROM renames AS r INNER JOIN departures AS g ON g.s = r.n INNER JOIN arrivals AS c ON c.s = r.n
    WHERE step.2 != '' AND NOT arrayExists(x -> x.1 > r.d AND x.1 < step.1 AND x.2 != r.o, c.came)
),
chain AS (
    SELECT o, n, d, o AS from_s, n AS to_s, d AS on_day, [(d, n)] AS path FROM renames
    UNION ALL
    SELECT c.o, c.n, c.d, c.to_s, s.step.2, s.step.1, arrayPushBack(c.path, s.step)
    FROM chain AS c INNER JOIN steps AS s ON s.o = c.from_s AND s.n = c.to_s AND s.d = c.on_day
),
ends AS (
    SELECT o, n, d, argMax((from_s, to_s), on_day) AS last, max(on_day) AS last_day, argMax(path, on_day) AS path
    FROM chain GROUP BY o, n, d
),
listed AS (
    SELECT toString(ticker) AS s, toString(permaticker) AS p, min(if(
        `table` IN ('SFP', 'funds'), toDateOrNull(toString(firstpricedate)),
        subtractYears(
            arrayJoin([toDateOrNull(toString(firstpricedate)), toDateOrNull(toString(firstquarter))]),
            {START_MARGIN_YEARS}
        )
    )) AS first
    FROM (SELECT * FROM tickers FINAL WHERE `table` IN ({COMPANY_LISTS})) AS t
    WHERE ticker != '' AND permaticker != '' GROUP BY s, p
),
companies AS (
    SELECT s, if(count() = 1, any(l.p), '') AS p, min(coalesce(l.first, {always})) AS start
    FROM listed AS l GROUP BY s
),
owned AS (
    SELECT e.o AS o, e.n AS n, e.d AS d, e.path AS path,
           if(arrayExists(x -> x.1 > e.last_day AND x.2 != e.last.1, a.came), '', c.p) AS p,
           if(p = '', {always}, c.start) AS first
    FROM ends AS e
    LEFT JOIN companies AS c ON c.s = e.last.2
    LEFT JOIN arrivals AS a ON a.s = e.last.2
),
holders AS (
    SELECT s, groupArray((p, first, until)) AS held FROM (
        SELECT s, p, coalesce(first, {always}) AS first, {never} AS until FROM listed
        UNION ALL SELECT n, p, first, if(length(path) > 1, path[2].1, {never}) FROM owned
        UNION ALL SELECT o, p, first, d FROM owned
    ) GROUP BY s
),
exits AS (SELECT o AS s, groupArray((d, p, path)) AS gone FROM owned GROUP BY o)
SELECT
    w.o AS o, w.n AS n, w.d AS d, r.new_name AS new_name, r.old_name AS old_name, w.path AS path,
    arrayMap(x -> x.2, w.path) AS symbols, w.first AS first,
    arrayMin(arrayPushBack(
        arrayMap(h -> h.2, arrayFilter(h -> h.1 != w.p AND h.3 >= w.d, others.held)), {never}
    )) AS other_first,
    arrayFilter(x -> x.1 < w.d AND NOT has(x.3, (w.d, w.n)), leavers.gone) AS before,
    arrayMax(arrayPushBack(arrayMap(x -> x.1, before), {always})) AS left_on,
    if(arrayExists(x -> x.1 = left_on AND x.2 != w.p, before), left_on + {LATE_DAYS}, left_on) AS quiet_to,
    if(arrayExists(x -> x.1 > w.d AND x.2 = w.p, leavers.gone), w.d, other_first) AS explained_from,
    multiIf(w.first = {always}, '{COMPANY_NOT_LISTED}', other_first <= w.d, '{OLD_SYMBOL_SHARED}', '') AS problem,
    if(problem = '', greatest(w.first, quiet_to + 1), left_on + 1) AS since
FROM owned AS w
INNER JOIN renames AS r ON r.o = w.o AND r.n = w.n AND r.d = w.d
INNER JOIN holders AS others ON others.s = w.o
INNER JOIN exits AS leavers ON leavers.s = w.o
WHERE NOT has(symbols, o){only}"""


def evidence_sql(batch: bool = False) -> str:
    """Per rename, the ``sf1`` periods both symbols hold and how many carry the same values.

    A period can hold several filings; it agrees when both symbols hold one
    with the same revenue, assets and net income. Unknown equals unknown, but a
    filing with none of the three known shows nothing, and 0 is how the table
    stores an unknown: a period with only such filings on both sides is not counted.
    """
    period = "toString(dimension), toString(calendardate), toString(reportperiod)"
    values = (
        "groupUniqArrayIf((ifNull(toString(revenue), '-'), ifNull(toString(assets), '-'), "
        "ifNull(toString(netinc), '-')), ifNull(revenue, 0) != 0 OR ifNull(assets, 0) != 0 OR ifNull(netinc, 0) != 0)"
    )
    found = f"SELECT o, n, d, since, symbols FROM ({candidates_sql(batch, 'sf1')})"
    later = f"SELECT o, n, d, arrayJoin(symbols) AS s FROM ({found})"
    return f"""
SELECT a.o, a.n, a.d, countIf(notEmpty(a.v) OR notEmpty(b.v)) AS shared, countIf(hasAny(a.v, b.v)) AS agreed
FROM (
    SELECT r.o AS o, r.n AS n, r.d AS d, ({period}) AS p, {values} AS v
    FROM (SELECT ticker, date, dimension, calendardate, reportperiod, revenue, assets, netinc
          FROM sf1 FINAL WHERE ticker IN (SELECT o FROM ({found}))) AS t
    INNER JOIN ({found}) AS r ON toString(t.ticker) = r.o
    WHERE t.date >= r.since AND t.date <= r.d
    GROUP BY o, n, d, p
) AS a
INNER JOIN (
    SELECT l.o AS o, l.n AS n, l.d AS d, ({period}) AS p, {values} AS v
    FROM (SELECT ticker, dimension, calendardate, reportperiod, revenue, assets, netinc
          FROM sf1 FINAL WHERE ticker IN (SELECT s FROM ({later}))) AS t
    INNER JOIN ({later}) AS l ON toString(t.ticker) = l.s
    GROUP BY o, n, d, p
) AS b ON a.o = b.o AND a.n = b.n AND a.d = b.d AND a.p = b.p
GROUP BY a.o, a.n, a.d"""


def counts_sql(table: CoveredTable, batch: bool = False) -> str:
    """Per rename, the company's old-symbol keys the new symbol lacks and already holds, and the unexplained ones.

    A key is unexplained when it is dated before the company started and after the
    earlier holder's rows end, when it could be either's, or when it is dated after
    the company left and before any other holder started.
    """
    key = ", ".join(f"t.{c}" for c in table.key)
    names = ", ".join(table.key)
    found = candidates_sql(batch, table.name)
    return f"""
SELECT a.o, a.n, a.d, countIf(a.own AND b.held = 0) AS moved, countIf(a.own AND b.held = 1) AS superseded,
       countIf(a.unexplained) AS unexplained, minIf(a.day, a.own) AS first_day, maxIf(a.day, a.own) AS last_day
FROM (
    SELECT DISTINCT r.o AS o, r.n AS n, r.d AS d, t.date AS day, ({key},) AS k,
           t.date >= r.since AND t.date <= r.d AS own,
           r.problem = '' AND (
               (t.date > r.left_on AND (t.date < r.first) != (t.date <= r.quiet_to))
               OR (t.date > r.d + {LATE_DAYS} AND t.date < r.explained_from)
           ) AS unexplained
    FROM (SELECT ticker, {names} FROM {table.name} WHERE ticker IN (SELECT o FROM ({found}))) AS t
    INNER JOIN (
        SELECT o, n, d, since, first, left_on, quiet_to, explained_from, problem FROM ({found})
    ) AS r ON toString(t.ticker) = r.o
    WHERE own OR unexplained
) AS a
LEFT JOIN (
    SELECT DISTINCT l.o AS o, l.n AS n, l.d AS d, ({key},) AS k, 1 AS held
    FROM (SELECT ticker, {names} FROM {table.name}
          WHERE ticker IN (SELECT arrayJoin(symbols) FROM ({found}))) AS t
    INNER JOIN (SELECT o, n, d, since, arrayJoin(symbols) AS s FROM ({found})) AS l ON toString(t.ticker) = l.s
    WHERE t.date >= l.since AND t.date <= l.d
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


# The backup rows of the batch's renames, within the span that is the company's.
IN_BATCH = (
    "(toString(ticker), new_ticker, toString(rename_date)) IN "
    "arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)}) AND date <= rename_date "
    "AND toString(date) >= {f:Array(String)}[indexOf(arrayZip({o:Array(String)}, {n:Array(String)}, "
    "{d:Array(String)}), (toString(ticker), new_ticker, toString(rename_date)))]"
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

    def candidates(self) -> List[Candidate]:
        """Every rename that has happened, in date order: ACTIONS also lists announced ones."""
        found = []
        for old, new, day, new_name, old_name, path, since, problem in self._query(
            f"SELECT o, n, d, new_name, old_name, path, since, problem FROM ({candidates_sql()}) ORDER BY d, n, o",
            {"today": self.today.isoformat()},
        ):
            steps = [(_as_date(step[0]), str(step[1])) for step in path]
            found.append(Candidate(
                Rename(date=_as_date(day), old=str(old), new=str(new), name=str(new_name), contraname=str(old_name)),
                _as_date(since),
                tuple(Rename(date=d, old=before, new=s) for (_, before), (d, s) in zip(steps, steps[1:])),
                str(problem),
            ))
        return found

    def backfilled(self) -> bool:
        """Whether a hand run over every rename has completed (``main``)."""
        return self._exists(RUNS_TABLE) and bool(self._query(f"SELECT count() FROM {RUNS_TABLE}")[0][0])

    def record_run(self, results: Sequence[FundamentalsResult]) -> None:
        """Record a completed hand run over every rename: the daily load may apply renames from here on."""
        self.client.insert(
            RUNS_TABLE, [[len(results), sum(r.status == APPLIED for r in results)]],
            column_names=["renames_checked", "renames_applied"],
        )

    def logged(self) -> Dict[Tuple[date, str, str], Dict[str, int]]:
        """Each logged rename's tables, with the ``sf1`` periods it was accepted on."""
        found: Dict[Tuple[date, str, str], Dict[str, int]] = defaultdict(dict)
        if self._exists(LOG_TABLE):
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
        """Every renamed company's old symbol a covered table holds a row under."""
        return {
            str(row[0])
            for table in self.tables
            for row in self._query(
                f"SELECT DISTINCT ticker FROM {table.name} WHERE ticker IN "
                "(SELECT contraticker FROM actions WHERE action = 'tickerchangefrom')"
            )
        }

    def first_daily(self) -> Dict[str, date]:
        """Each renamed company's new symbols with their first ``daily`` date."""
        return {
            str(ticker): _as_date(day) for ticker, day in self._query(
                "SELECT ticker, min(date) FROM daily WHERE ticker IN "
                "(SELECT ticker FROM actions WHERE action = 'tickerchangefrom') GROUP BY ticker"
            )
        }

    def unlogged(self, found: Optional[Sequence[Candidate]] = None) -> List[Candidate]:
        """Renames not yet logged for every table, whose old symbol still holds a row."""
        done = self._done()
        stored = self.stored_symbols()
        return [
            c for c in (self.candidates() if found is None else found)
            if _key(c.rename) not in done and c.rename.old in stored
        ]

    def run(self, *, tickers: Optional[Set[str]] = None) -> List[FundamentalsResult]:
        found = self.candidates()
        left: List[FundamentalsResult] = []
        if self.apply:
            self._ensure_tables()
            left = self._finish(found)
        items = self.unlogged(found)
        if tickers:
            named = [c for c in items if tickers & {c.rename.old, *c.symbols}]
            # A step is decided with the company's later ones, so those are checked too.
            wanted = {_key(r) for c in named for r in (c.rename, *c.later)}
            items = [c for c in items if _key(c.rename) in wanted]
        # A chain is checked against every later symbol, so the plan needs no simulated moves.
        results = {_key(r.rename): r for r in self.check(items)}
        hold_steps(found, results)
        if self.apply:
            for batch in waves(self._to_apply(found, results)):
                # Each step is checked again after the last one, which brought rows to its symbol.
                checked = self.check(batch)
                self._write([c for c, r in zip(batch, checked) if r.status == APPLIED], checked)
                results.update((_key(r.rename), r) for r in checked)
        return left + sorted(results.values(), key=lambda r: (r.rename.date, r.rename.new, r.rename.old))

    def _to_apply(
        self, found: Sequence[Candidate], plan: Mapping[Key, FundamentalsResult],
    ) -> List[Candidate]:
        """The renames that passed, and each later step of a company whose rows one of them moves."""
        done = self._done()
        passed = [c for c in found if _key(c.rename) in plan and plan[_key(c.rename)].status == APPLIED]
        wanted = {_key(r) for c in passed for r in (c.rename, *c.later)}
        return [c for c in found if _key(c.rename) in wanted and _key(c.rename) not in done]

    def check(self, items: Sequence[Candidate]) -> List[FundamentalsResult]:
        """The verdict and row counts of each rename. Reads only."""
        if not items:
            return []
        # A few renames are named; for many, ClickHouse selects every rename and the others are ignored.
        batch = len(items) <= RENAMES_PER_BATCH
        params = {"today": self.today.isoformat()}
        if batch:
            params.update({k: v for k, v in rename_params(items).items() if k != "f"})
        accepted = self.logged()
        evidence = {
            (_as_date(d), str(o), str(n)): (int(shared), int(agreed))
            for o, n, d, shared, agreed in self._query(evidence_sql(batch), params)
        }
        results = {}
        for c in items:
            shared, agreed = evidence.get(_key(c.rename), (0, 0))
            results[_key(c.rename)] = FundamentalsResult(
                c.rename, APPLIED, periods_shared=shared, periods_agreed=agreed,
            )
        for table in self.tables:
            for o, n, d, moved, superseded, unexplained, first, last in self._query(counts_sql(table, batch), params):
                result = results.get((_as_date(d), str(o), str(n)))
                if result is None:
                    continue
                result.moved[table.name] = int(moved)
                result.superseded[table.name] = int(superseded)
                result.unexplained += int(unexplained)
                if moved or superseded:
                    first, last = _as_date(first), _as_date(last)
                    result.first_date = min(result.first_date or first, first)
                    result.last_date = max(result.last_date or last, last)
            logger.info("%s: %d renames counted", table.name, len(items))
        for c in items:
            result = results[_key(c.rename)]
            # A rename already logged for one table passed the values check before its rows moved.
            before = accepted.get(_key(c.rename))
            if before:
                result.periods_shared = result.periods_agreed = max(before.values())
            if not result.rows:
                result.status = NOTHING_TO_MOVE
            elif not result.periods_shared:
                result.status, result.check = REFUSED, NO_SHARED_PERIOD
            elif result.periods_agreed != result.periods_shared:
                result.status, result.check = REFUSED, VALUES_DISAGREE
            elif c.problem:
                result.status, result.check = REFUSED, c.problem
            elif result.unexplained:
                result.status, result.check = REFUSED, OLD_ROWS_UNEXPLAINED
            elif not before and any(_key(step) in accepted for step in c.later):
                # The next step is done, so rows moved to the new symbol would stay there.
                result.status, result.check = REFUSED, LATER_RENAME_APPLIED
        return [results[_key(c.rename)] for c in items]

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
            params, rerun_hint="then rerun; logged renames are finished first",
        )

    def _finish(self, found: Sequence[Candidate]) -> List[FundamentalsResult]:
        """Remove old rows a stopped run had already moved and logged.

        Returns the renames left as they are: another company may now own the old
        symbol's rows, they hold other values, or the new symbol no longer has them.
        """
        logged = self.logged()
        by_key = {_key(c.rename): c for c in found}
        kept: Dict[Tuple[date, str, str, str], FundamentalsResult] = {}

        def keep(key: Key, check: str, table: CoveredTable, count: int) -> None:
            day, old, new = key
            result = kept.setdefault((*key, check), FundamentalsResult(Rename(date=day, old=old, new=new), REFUSED, check))
            result.superseded[table.name] = count

        for table in self.tables:
            stored = {
                key: count for key, count in self._keys_per_rename(leftover_sql(table), {}).items()
                if table.name in logged.get(key, {})
            }
            for batch in _batches([by_key[key] for key in sorted(stored) if key in by_key]):
                unsure = {
                    _key(r.rename) for c, r in zip(batch, self.check(batch)) if c.problem or r.unexplained
                }
                params = rename_params(batch)
                changed, missing = self._changed(table, params), self._missing(table, params)
                clear = []
                for c in batch:
                    key = _key(c.rename)
                    check = (
                        OLD_ROWS_HELD if key in unsure else OLD_ROWS_CHANGED if key in changed
                        else NEW_ROWS_MISSING if key in missing else None
                    )
                    if check:
                        keep(key, check, table, stored[key])
                    else:
                        clear.append(c)
                if clear:
                    self._delete(table, rename_params(clear))
            # ACTIONS no longer has the rename, or the company has its old symbol back.
            for key in stored.keys() - by_key.keys():
                keep(key, OLD_ROWS_HELD, table, stored[key])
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
        (COMPANY_NOT_LISTED, "TICKERS does not show one company under the symbol it has now"),
        (OLD_SYMBOL_SHARED, "another company under the old symbol may own rows from before the rename"),
        (OLD_ROWS_UNEXPLAINED, "some of the old symbol's rows cannot be matched to a company"),
        (LATER_STEP_REFUSED, "a later rename of the same company cannot be applied to these rows"),
        (LATER_RENAME_APPLIED, "the new symbol's own later rename is already applied"),
        (OLD_ROWS_CHANGED, "applied before, and the old symbol's rows now differ from their backup"),
        (NEW_ROWS_MISSING, "applied before, and the new symbol no longer holds the rows"),
        (OLD_ROWS_HELD, "applied before, and the old symbol's rows may now be another company's"),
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
            "does), after downloading the renamed companies' latest data. The first apply that completes also "
            "lets the daily load apply later renames"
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
            # The first apply is the one the owner has agreed to: the whole list, not a part of it.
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
        if args.apply:
            # ADR 0132, rule 2: fetch first. A failed download stops here, before anything moves.
            from sigmarail.load import DataLoader, fetch_for_fundamentals_renames

            fetch_for_fundamentals_renames(DataLoader())
        renamer = FundamentalsRenamer(client, apply=args.apply)
        results = renamer.run(tickers=tickers or None)
        if args.apply and not tickers:
            renamer.record_run(results)
        print(report(results, applied=args.apply, limit=args.limit), flush=True)
        if args.report:
            args.report.write_text("".join(json.dumps(r.summary()) + "\n" for r in results), encoding="utf-8")
        return 0
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
