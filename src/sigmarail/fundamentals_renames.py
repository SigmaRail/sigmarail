"""Move a renamed company's stored fundamentals to its new symbol (ADR 0132, rules 1 to 5).

The vendor files a company's whole served history under its current symbol,
but serves only about the last five years, a window that moves forward daily.
Older rows stay stored under the old symbol, so the renamed company has no
market cap or filings before the window its new symbol was first loaded with.

One check per rename decides all seven tables: on every ``sf1`` period both
symbols hold, revenue, assets and net income must agree, and ACTIONS and TICKERS
must show the renamed company as the only one the old symbol's rows can belong
to (``candidates_sql``). Where the new symbol already holds a row's key, it must
hold the same values or a row the vendor sent for this company after the rename
(``differing_sql``): the row's ``lastupdated`` shows it, or, in a table without
one, a date inside the window the vendor sent again (``windows_sql``, and
``CoveredTable.window_start`` for the tables sent from a quarter earlier). An accepted
rename's rows are backed up unchanged, moved where the new symbol lacks the key,
logged, and then removed from the old symbol, only while they still equal their
backup and the new symbol's row passes the same test. Rows are moved from the
backup, so a stopped run is only taken up again while the old symbol still holds
every row it backed up, unchanged (``_check_backup``). ClickHouse selects and
copies the rows; Python only holds the list of renames.

A rename ACTIONS doesn't list, which ``price_renames.shared_permaticker_renames``
finds in TICKERS, takes the same path as if ACTIONS had filed it, and its log rows
name the shared permaticker. It moves only when ``--renames`` names it: the daily
load, and ``--apply`` without ``--renames``, report it with the rows it would move.
Move its prices first: the next TICKERS load can
remove that evidence, and then only the price move log still has it.

Without ``--apply`` nothing is written. ``--apply`` moves only what an approved
report lists (``read_approved``). Rule 6 (numbered keys) is not here.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from sigmarail.ch_deletes import delete_and_wait
from sigmarail.price_renames import (
    APPLIED,
    NEEDS_NAMING,
    NOTHING_TO_MOVE,
    REFUSED,
    NamedRenameError,
    ReadOnlyClient,
    Rename,
    _as_date,
    approved_lines,
    daily_update_lock_path,
    hold_daily_update_lock,
    named_pairs,
    shared_permaticker_renames,
    unknown_pairs,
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
ROWS_DIFFER = "rows_differ"
NEW_SYMBOL_SHARED = "new_symbol_shared"
# Why a rename that passed its checks was left by a run with an approved list.
NOT_APPROVED = "not_approved"
CHANGED_SINCE_APPROVAL = "changed_since_approval"
WAITS_FOR_STEP = "waits_for_step"
# A stopped run copied its rows, or finished some of its tables, and it no longer passes, so no run finishes it.
STARTED_UNFINISHED = "started_unfinished"
# A stopped run backed up rows that are no longer the ones stored under the old symbol.
BACKUP_OUTDATED = "backup_outdated"
# Why a row was backed up, next to 'moved' and 'superseded': the vendor sent its quarter again without it.
NOT_RESENT = "not_resent"
# Why an applied rename's old rows, stored again or still, were not removed.
OLD_ROWS_CHANGED = "old_rows_changed"
NEW_ROWS_MISSING = "new_rows_missing"
NEW_ROWS_DIFFER = "new_rows_differ"
OLD_ROWS_HELD = "old_rows_held"
# No run finishes these by itself, and rows can still be under both symbols.
UNFINISHED = frozenset({
    STARTED_UNFINISHED, BACKUP_OUTDATED, OLD_ROWS_CHANGED, NEW_ROWS_MISSING, NEW_ROWS_DIFFER, OLD_ROWS_HELD,
})

EPOCH = date(1970, 1, 1)
# A company's rows can still arrive under its old symbol for about a quarter after it left.
LATE_DAYS = 92
# TICKERS' first quarter and first price can be later than a company's first stored filing.
START_MARGIN_YEARS = 2
# TICKERS' lists of companies and funds, under both of their names. The one left out,
# holdings_investor, lists investors, whose codes aren't symbols.
COMPANY_LISTS = "'SEP', 'stocks', 'SFP', 'funds', 'SF1', 'fundamentals', 'insiders'"
# In SQL: a day after every stored row, and one before.
NEVER, ALWAYS = "toDate('2149-06-06')", "toDate('1970-01-01')"
NEVER_DAY = date(2149, 6, 6)
# A delisted security's key: its symbol with a number added (ADR 0024 rule 4), such as BID1.
NUMBERED_KEY = "^(.*[^0-9])[0-9]+$"
# Renames per statement that names them: they are parameters, of at most 128 KiB each. The
# plan names none; ClickHouse selects them from ACTIONS.
RENAMES_PER_BATCH = 200
# One insert may open at most 100 monthly partitions.
YEARS_PER_INSERT = 8
# A statement that reads values opens every column it names in every partition it reads, so the
# wide tables fit the memory limit of one query only in pieces: this many renames at a time, and
# this many value columns to compare or years of whole rows to back up.
RENAMES_PER_READ = 20
COLUMNS_PER_READ = 20
YEARS_PER_READ = 4


def _quarter_end_before(day: date) -> date:
    return date(day.year, day.month - (day.month - 1) % 3, 1) - timedelta(days=1)


@dataclass(frozen=True)
class CoveredTable:
    """A table whose rows follow a rename. ``key`` is its exact key after the ticker.

    ``codes`` is a column of codes joined by ``|``, all of which a differing row must also
    have under the new symbol. ``by_quarter``: the vendor sends a quarter's rows together,
    so one it left out of a quarter it sent again is not moved (``not_resent_sql``).
    ``quarter_earlier``: a history the vendor sent again starts one quarter before ``daily``.
    """

    name: str
    key: Tuple[str, ...]
    partition_date: Optional[str] = "date"
    codes: str = ""
    by_quarter: bool = False
    quarter_earlier: bool = False

    @property
    def backup(self) -> str:
        return f"{self.name}_rename_backup"

    def window_start(self, first: date, renamed: date, days: int) -> date:
        """The first day sent again in this table, from the ``first`` in ``daily``.

        With ``quarter_earlier``, it is the last quarter end strictly before that day, but only when
        ``daily`` shows a history sent again and not a few corrected days: from ``first`` to the rename
        there is a whole calendar quarter, and at least half of all days have a row sent again (``days``).
        """
        whole_quarter = first <= _quarter_end_before(_quarter_end_before(renamed)) + timedelta(days=1)
        if self.quarter_earlier and whole_quarter and 2 * days >= (renamed - first).days:
            return _quarter_end_before(first)
        return first


COVERED_TABLES = (
    CoveredTable("sf1", ("date", "dimension", "reportperiod"), partition_date="calendardate"),
    CoveredTable("daily", ("date",)),
    CoveredTable("metrics", ("date",)),
    CoveredTable("sf2", ("date", "ownername", "formtype", "rownum"), partition_date=None, quarter_earlier=True),
    CoveredTable("sf3", ("date", "investorid", "securitytype"), by_quarter=True),
    CoveredTable("sf3a", ("date",), quarter_earlier=True),
    CoveredTable("events", ("date",), codes="eventcodes"),
)


# A rename: its date, the old symbol and the new one.
Key = Tuple[date, str, str]


@dataclass(frozen=True)
class Candidate:
    """One rename, the first day of the old-symbol rows it may move, and the renames that move them on.

    ``rename.new`` is the ticker ACTIONS files the rename under, where the rows go; the symbol the
    company took that day can be another (``path``).
    ``problem`` says why ACTIONS and TICKERS cannot show whose the old symbol's rows are.
    """

    rename: Rename
    since: date = EPOCH
    later: Tuple[Rename, ...] = ()
    problem: str = ""
    # The symbols the company took from this rename on, with their dates; empty: those of the renames above.
    path: Tuple[Tuple[date, str], ...] = ()

    @property
    def symbols(self) -> Tuple[str, ...]:
        """The new symbol, then every symbol the rows go on to."""
        return (self.rename.new, *(r.new for r in self.later))

    def held(self, symbol: str) -> Tuple[date, date]:
        """The day the company took ``symbol``, for the last time, and the day it left it.

        A symbol no rename shows it taking has no such day: nothing sent for it is shown to be the company's.
        """
        path = self.path or tuple((r.date, r.new) for r in (self.rename, *self.later))
        for (taken, name), left in reversed(list(zip(path, (*(day for day, _ in path[1:]), NEVER_DAY)))):
            if name == symbol:
                return taken, left
        return NEVER_DAY, NEVER_DAY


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
    # table -> keys the new symbol lacks in a quarter the vendor sent again, removed and not moved
    not_resent: Dict[str, int] = field(default_factory=dict)
    # table -> keys counted above that an earlier step of the company brought to the old symbol
    arrived: Dict[str, int] = field(default_factory=dict)
    # table -> superseded keys whose old copy has other values and is removed: the vendor sent the new
    # symbol's row after the rename
    outdated: Dict[str, int] = field(default_factory=dict)
    # table -> keys the new symbol holds with other values, in a row not shown to be sent after the rename
    differing: Dict[str, int] = field(default_factory=dict)
    # table -> each value column that differs, with its number of keys
    differing_columns: Dict[str, Dict[str, int]] = field(default_factory=dict)
    # table -> those of the keys above that another holder of the new symbol may own
    shared: Dict[str, int] = field(default_factory=dict)
    # table a stopped run backed up and did not log -> backed-up keys whose old row is gone or has other values
    stale: Dict[str, int] = field(default_factory=dict)
    # table a stopped run did not reach, after it logged another -> old-symbol keys dated by the rename
    waiting: Dict[str, int] = field(default_factory=dict)
    # table -> a fingerprint of all the values of the old symbol's rows, for each part (contents_sql)
    contents: Dict[str, Dict[str, int]] = field(default_factory=dict)
    # keys under the old symbol that no company the records name explains
    unexplained: int = 0
    # keys to move or remove dated before the company's first quarter or price in TICKERS
    in_start_margin: int = 0
    # the symbol the company has now
    current: str = ""
    # why a run with an approved list left it
    left: str = ""
    first_date: Optional[date] = None
    last_date: Optional[date] = None

    @property
    def rows(self) -> int:
        return sum(self.moved.values()) + sum(self.superseded.values()) + sum(self.not_resent.values())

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
            "not_resent": self.not_resent,
            "arrived": self.arrived,
            "outdated": self.outdated,
            "contents": {
                table: {part: f"{value:016x}" for part, value in sorted(parts.items())}
                for table, parts in self.contents.items()
            },
            "differing": self.differing,
            "differing_columns": self.differing_columns,
            "shared": self.shared,
            "stale": self.stale,
            "unexplained": self.unexplained,
            "in_start_margin": self.in_start_margin,
            "current_ticker": self.current,
            "left": self.left,
            "first_date": self.first_date.isoformat() if self.first_date else None,
            "last_date": self.last_date.isoformat() if self.last_date else None,
        }


def _key(rename: Rename) -> Key:
    return rename.date, rename.old, rename.new


@dataclass(frozen=True)
class Approved:
    """What an approved report says one rename moves."""

    moved: Mapping[str, int]
    superseded: Mapping[str, int]
    not_resent: Mapping[str, int]
    arrived: Mapping[str, int]
    outdated: Mapping[str, int]
    contents: Mapping[str, Mapping[str, int]]
    # The rename's own dates, start margin and current symbol, as the report writes them.
    span: Tuple[Any, ...]


def _span(line: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(line[name] for name in ("first_date", "last_date", "in_start_margin", "current_ticker"))


def read_approved(path: Path) -> Dict[Key, Approved]:
    """The renames a ``--report`` file says would move. Raises ValueError unless all of it can be read."""

    def parse(line: Any) -> Tuple[Key, Approved, str]:
        key = (date.fromisoformat(line["rename_date"]), str(line["old_ticker"]), str(line["new_ticker"]))
        counts = [
            {str(table): int(count) for table, count in line[name].items()}
            for name in ("moved", "superseded", "not_resent", "arrived", "outdated")
        ]
        contents = {
            str(table): {str(part): int(value, 16) for part, value in parts.items()}
            for table, parts in line["contents"].items()
        }
        return key, Approved(*counts, contents, _span(line)), line["status"]

    approved: Dict[Key, Approved] = {}
    for key, entry, status in approved_lines(path, parse):
        if status != APPLIED:
            continue
        if key in approved:
            raise ValueError(f"{path} lists {key[1]} -> {key[2]} ({key[0]}) twice")
        approved[key] = entry
    if not approved:
        raise ValueError(f"{path} lists no rename to move")
    return approved


def _own_contents(parts: Mapping[str, int]) -> int:
    """The fingerprint of the old symbol's own rows, whether they are to be moved or removed."""
    return (parts.get("moved", 0) + parts.get("removed", 0)) % 2**64


def approval_gap(
    result: FundamentalsResult, approved: Optional[Approved], *, tables: Sequence[str], started: Iterable[str] = (),
    moving: bool = False,
) -> str:
    """How the rows a rename would move now differ from the approved ones; empty when they do not.

    ``tables`` are the ones not yet logged for the rename. Where a stopped run has
    already copied rows (``started``), an earlier step of the company has brought
    some, or this run is ``moving`` them, only the number and the values of the old
    symbol's own rows together can be compared. Rows an earlier step brought can be
    removed without being moved too, so their number is allowed on top of the approved ones.
    """
    then = approved or Approved({}, {}, {}, {}, {}, {}, ())
    begun = set(started)
    # The approved dates cover every table the list has rows in, so all of those must still be to do.
    listed = then.moved.keys() | then.superseded.keys() | then.not_resent.keys()
    untouched = not moving and not begun and listed <= set(tables)
    parts, changed = [], []
    for table in tables:
        now = result.moved.get(table, 0), result.superseded.get(table, 0), result.not_resent.get(table, 0)
        was = then.moved.get(table, 0), then.superseded.get(table, 0), then.not_resent.get(table, 0)
        brought, before = result.arrived.get(table, 0), then.arrived.get(table, 0)
        if moving or table in begun or brought != before:
            untouched = False
            if sum(now) - brought != sum(was) - before:
                parts.append(f"{table} has {sum(now) - brought} rows, approved {sum(was) - before}")
            if now[2] > was[2] + max(brought - before, 0):
                parts.append(f"{table} has {now[2]} rows the vendor did not send again to remove, approved {was[2]}")
        elif now[:2] != was[:2]:
            parts.append(
                f"{table} has {now[0]} rows to move and {now[1]} already under the new symbol, "
                f"approved {was[0]} and {was[1]}"
            )
        elif now != was:
            parts.append(f"{table} has {now[2]} rows the vendor did not send again to remove, approved {was[2]}")
        older, allowed = result.outdated.get(table, 0), then.outdated.get(table, 0)
        if older > allowed + max(brought - before, 0):
            parts.append(f"{table} has {older} older copies with other values to remove, approved {allowed}")
        values, listed_values = result.contents.get(table, {}), then.contents.get(table, {})
        if moving or table in begun or brought != before:
            same = _own_contents(values) == _own_contents(listed_values)
        else:
            same = values == listed_values
        if not same:
            changed.append(f"{table} has rows to move or remove with other values than the approved ones")
    if untouched and approved and not parts and _span(result.summary()) != approved.span:
        parts.append("as many rows as approved, but other dates or another current symbol")
    # Other rows have other values too, so this is only said when nothing else tells them apart.
    return "; ".join(parts or changed)


@dataclass
class Differences:
    """The keys of one rename and table whose two rows hold other values (``differing_sql``)."""

    # value column -> its keys, where the new symbol's row is not shown correct
    columns: Dict[str, Set[str]] = field(default_factory=lambda: defaultdict(set))
    # the keys where it is
    outdated: Set[str] = field(default_factory=set)
    # symbol, key and date of the first ones, and of the others from before the window in ``daily``
    refused: Set[Tuple[str, str, date]] = field(default_factory=set)
    earlier: Set[Tuple[str, str, date]] = field(default_factory=set)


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
    """Refuse a step of a chain whose rows could not go on to the company's current symbol.

    The steps after one with an outdated backup wait too: it may have brought some rows to their symbol.
    """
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
    waiting = [
        results[_key(step)] for key, result in results.items() if result.check == BACKUP_OUTDATED
        for step in by_key[key].later if _key(step) in results
    ]
    for result in refused:
        result.status, result.check = REFUSED, LATER_STEP_REFUSED
    for result in waiting:
        if result.status == APPLIED:
            result.status, result.check = REFUSED, WAITS_FOR_STEP


def _batches(items: Sequence[Any], size: int = RENAMES_PER_BATCH) -> Iterable[Sequence[Any]]:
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


def _reads(first: Any, last: Any, partitions: Iterable[Any]) -> Dict[str, Any]:
    """The parameters of ``IN_READS``."""
    return {
        "first": _as_date(first).isoformat(), "last": _as_date(last).isoformat(),
        "partitions": sorted(map(str, partitions)),
    }


def _dates(batch: Sequence[Candidate]) -> Dict[str, str]:
    """The first and last day any of the batch's old-symbol rows can be dated."""
    return {
        "first": min(c.since for c in batch).isoformat(), "last": max(c.rename.date for c in batch).isoformat(),
    }


IN_RENAMES = " AND (o, n, toString(d)) IN arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)})"


# The renames ACTIONS doesn't list (``shared_permaticker_renames``), as the two rows ACTIONS would have for each.
SHARED_CHANGES = """
    UNION ALL
    SELECT x.2 AS n, toDate(x.3) AS d, w.1 AS way, w.2 AS symbol, '' AS new_name, '' AS old_name
    FROM (
        SELECT arrayJoin(arrayZip({shared_o:Array(String)}, {shared_n:Array(String)}, {shared_d:Array(String)})) AS x,
               arrayJoin([('tickerchangefrom', x.1), ('tickerchangeto', x.2)]) AS w
    )
    WHERE toDate(x.3) <= {today:Date}"""


def shared_params(renames: Sequence[Rename]) -> Dict[str, Any]:
    return {
        "shared_o": [r.old for r in renames], "shared_n": [r.new for r in renames],
        "shared_d": [r.date.isoformat() for r in renames],
    }


def owners_sql(shared: bool = False) -> str:
    """The ``WITH`` clause both rename queries start with: who held which symbol, and when.

    ACTIONS files every rename of a company under one ``ticker``, the company's latest (``n``),
    not the symbol it took that day. That is ``contraticker`` of the ``tickerchangeto`` row of the
    same date and ticker (``took``): MHP to MHFI is filed under SPGI. ``took`` is empty, and the
    company unknown, unless that date and ticker name exactly one symbol given up and one taken.
    The company of such a rename may have taken the ticker it is filed under or any symbol a
    ``tickerchangeto`` row names (``perhaps``), so each has an unknown holder and an arrival that day.

    ``path`` is the rename and the company's later ones, as (date, symbol taken). A later rename is
    the company's when it gives up the symbol taken, no other company arrived there in between,
    and both are filed under the same ticker. Two more filings count as the same: the ticker of a
    later rename away from ``n`` (the vendor files only some of a company's rows again after its
    next rename), and any ticker after a row filed under the very symbol it took. A delisted
    company's numbered key (HQ1) stands for the bare symbol at the path's end, which another
    company may hold today; the company is a holder of both. ``route`` is where the command moves
    the rows: to ``n``, then on with each later rename of that symbol.

    The company (``p``) is the one TICKERS lists under the ticker the path's last rename is filed
    under (``listed_as``). It is empty when that ticker was given up or taken by another company
    later, or when a later rename filed there doesn't join the path: TICKERS may then list another
    company. It is also empty when the company listed there can't have started by the path's last
    rename (``early``; ``listed_p`` keeps that company): the vendor files some delisted companies'
    renames under the bare symbol another company holds today. ``first`` is the day it can have
    started and ``recorded`` the first quarter or price TICKERS has for it.
    ``holders`` has every company known to have held a symbol, from its own start to the day it
    left, and the ``name`` the vendor gives with the rename.

    ``shared`` adds the renames in the parameters of ``shared_params``.
    """
    never, always = NEVER, ALWAYS
    return f"""
WITH RECURSIVE
changes AS (
    SELECT toString(ticker) AS n, toDate(date) AS d, toString(action) AS way, toString(contraticker) AS symbol,
           toString(name) AS new_name, toString(contraname) AS old_name
    FROM (SELECT * FROM actions FINAL) AS a
    WHERE action IN ('tickerchangefrom', 'tickerchangeto') AND ticker != '' AND contraticker != ''
      AND toDate(date) <= {{today:Date}}{SHARED_CHANGES if shared else ""}
),
taken AS (
    SELECT n, d, groupArrayIf((symbol, new_name, old_name), way = 'tickerchangefrom') AS gave,
           groupUniqArrayIf(symbol, way = 'tickerchangeto') AS named,
           if(uniqExactIf(symbol, way = 'tickerchangefrom') = 1 AND length(named) = 1, named[1], '') AS took,
           if(took = '', arrayDistinct(arrayPushBack(named, n)), []) AS perhaps, min(new_name) AS name
    FROM changes GROUP BY n, d
),
renames AS (
    SELECT x.1 AS o, n, d, took, min(x.2) AS new_name, min(x.3) AS old_name
    FROM (SELECT n, d, took, arrayJoin(gave) AS x FROM taken) WHERE x.1 != took
    GROUP BY o, n, d, took
),
departures AS (SELECT o AS s, groupArray((d, took, n)) AS gone FROM renames GROUP BY o),
arrivals AS (
    -- An empty old symbol is an incomplete rename's: it is never the company of a known one.
    SELECT x.1 AS s, groupArray((d, x.2)) AS came
    FROM (SELECT d, arrayJoin(if(took != '', [(took, gave[1].1)], arrayMap(s -> (s, ''), perhaps))) AS x FROM taken)
    WHERE x.1 != x.2 GROUP BY s
),
filings AS (SELECT n AS s, max(d) AS last_filed FROM renames GROUP BY n),
steps AS (
    SELECT r.o AS o, r.n AS n, r.d AS d,
           arraySort(x -> (x.1, x.3 != r.n, x.2, x.3), arrayFilter(x -> x.1 > r.d, g.gone))[1] AS step
    FROM renames AS r INNER JOIN departures AS g ON g.s = r.took INNER JOIN arrivals AS c ON c.s = r.took
    LEFT JOIN departures AS f ON f.s = r.n
    WHERE step.3 != '' AND (step.3 = r.n OR r.n = r.took OR arrayExists(x -> x.1 > r.d AND x.3 = step.3, f.gone))
      AND NOT arrayExists(x -> x.1 > r.d AND x.1 < step.1 AND x.2 != r.o, c.came)
),
chain AS (
    SELECT o, n, d, o AS from_s, took AS to_s, n AS filed, d AS on_day, [(d, took)] AS path, [(d, n)] AS route
    FROM renames
    UNION ALL
    SELECT c.o, c.n, c.d, c.to_s, s.step.2, s.step.3, s.step.1, arrayPushBack(c.path, (s.step.1, s.step.2)),
           if(c.route[-1].2 = c.to_s AND s.step.3 != c.to_s, arrayPushBack(c.route, (s.step.1, s.step.3)), c.route)
    FROM chain AS c INNER JOIN (
        -- As a value, the steps are worked out once, not again for each level of the recursion.
        SELECT x.1 AS o, x.2 AS n, x.3 AS d, x.4 AS step
        FROM (SELECT arrayJoin((SELECT groupArray((o, n, d, step)) FROM steps)) AS x)
    ) AS s ON s.o = c.from_s AND s.n = c.filed AND s.d = c.on_day
),
ends AS (
    SELECT o, n, d, last, last_day, route,
           if(taken_path[-1].2 != '' AND extract(last.2, '{NUMBERED_KEY}') = taken_path[-1].2,
              arrayPushBack(arrayPopBack(taken_path), (last_day, last.2)), taken_path) AS path
    FROM (
        SELECT o, n, d, argMax((from_s, filed), on_day) AS last, max(on_day) AS last_day,
               argMax(route, on_day) AS route, argMax(path, on_day) AS taken_path
        FROM chain GROUP BY o, n, d
    )
),
listed AS (
    SELECT s, p, min(if(fund, day, subtractYears(day, {START_MARGIN_YEARS}))) AS first, min(day) AS recorded
    FROM (
        SELECT toString(ticker) AS s, toString(permaticker) AS p, `table` IN ('SFP', 'funds') AS fund,
               arrayJoin(if(
                   fund, [toDateOrNull(toString(firstpricedate))],
                   [toDateOrNull(toString(firstpricedate)), toDateOrNull(toString(firstquarter))]
               )) AS day
        FROM (SELECT * FROM tickers FINAL WHERE `table` IN ({COMPANY_LISTS})) AS t
        WHERE ticker != '' AND permaticker != ''
    ) GROUP BY s, p
),
companies AS (
    SELECT s, if(count() = 1, any(l.p), '') AS p, min(coalesce(l.first, {always})) AS start,
           min(coalesce(l.recorded, {always})) AS recorded
    FROM listed AS l GROUP BY s
),
owned AS (
    SELECT e.o AS o, e.n AS n, e.d AS d, e.path AS path, e.route AS route, e.last.2 AS listed_as,
           if(path[-1].2 = '' OR f.last_filed > e.last_day
              OR arrayExists(x -> x.1 > e.last_day AND x.2 != e.last.1, a.came)
              OR arrayExists(x -> x.1 > e.last_day, g.gone), '', c.p) AS listed_p,
           listed_p != '' AND c.start != {always} AND c.start > path[-1].1 AS early, if(early, '', listed_p) AS p,
           if(p = '', {always}, c.start) AS first, if(p = '', {always}, c.recorded) AS recorded,
           r.new_name AS name, r.took AS took
    FROM ends AS e
    INNER JOIN renames AS r ON r.o = e.o AND r.n = e.n AND r.d = e.d
    INNER JOIN filings AS f ON f.s = e.last.2
    LEFT JOIN companies AS c ON c.s = e.last.2
    LEFT JOIN arrivals AS a ON a.s = e.last.2
    LEFT JOIN departures AS g ON g.s = e.last.2
),
holders AS (
    SELECT s, groupArray((p, first, until, name)) AS held FROM (
        SELECT s, p, coalesce(first, {always}) AS first, {never} AS until, '' AS name FROM listed
        UNION ALL
        SELECT x.1, p, first, x.2, name FROM (
            SELECT p, first, name, arrayJoin([
                (path[1].2, if(length(path) > 1, path[2].1, {never})), (o, d),
                (if(path[1].2 != took, took, ''), {never})  -- the bare symbol of a numbered key
            ]) AS x FROM owned
        ) WHERE x.1 != ''
        UNION ALL SELECT arrayJoin(perhaps), '', {always}, {never}, name FROM taken
    ) GROUP BY s
)"""


def candidates_sql(batch: bool = False, stored_in: str = "", shared: bool = False) -> str:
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
    company whose start is unknown may have started at any time. A rename whose rows
    would go back to the old symbol (``symbols``, the ``route``'s) needs no move, so it
    is left out. A company that had the old symbol twice gave it up twice: each rename
    takes the rows dated after the one before it, unless that one is left out.
    ``batch`` keeps only the renames in the parameters o, n and d, ``stored_in`` those
    whose old symbol has rows in that table. ``shared`` is as in ``owners_sql``.
    """
    only = IN_RENAMES if batch else ""
    if stored_in:
        only += f" AND o IN (SELECT DISTINCT toString(ticker) FROM {stored_in})"
    never, always = NEVER, ALWAYS
    return f"""{owners_sql(shared)},
exits AS (
    SELECT o AS s, groupArray((d, p, path, has(arrayMap(x -> x.2, route), o))) AS gone FROM owned GROUP BY o
)
SELECT
    w.o AS o, w.n AS n, w.d AS d, r.new_name AS new_name, r.old_name AS old_name, w.path AS path,
    w.route AS route, arrayMap(x -> x.2, w.route) AS symbols, w.first AS first, w.recorded AS recorded,
    arrayMin(arrayPushBack(
        arrayMap(h -> h.2, arrayFilter(h -> h.1 != w.p AND h.3 >= w.d, others.held)), {never}
    )) AS other_first,
    arrayFilter(x -> x.1 < w.d AND NOT (x.4 AND has(x.3, w.path[1])), leavers.gone) AS before,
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


# What the counts need of each rename (``candidates_sql``), and its type as a parameter.
FACTS = {
    "o": "String", "n": "String", "d": "Date", "since": "Date", "first": "Date", "recorded": "Date",
    "left_on": "Date", "quiet_to": "Date", "explained_from": "Date", "problem": "String", "symbols": "Array(String)",
}


def facts_sql() -> str:
    """The facts of a batch's renames, as rows from the parameters ``facts_params`` gives.

    ClickHouse works them out once for the batch. Inside a statement it would do so again
    for each use: four times in each table's counts.
    """
    arrays = ", ".join(f"{{fact_{name}:Array({kind})}}" for name, kind in FACTS.items())
    names = ", ".join(f"x.{i} AS {name}" for i, name in enumerate(FACTS, 1))
    return f"SELECT {names} FROM (SELECT arrayJoin(arrayZip({arrays})) AS x)"


def facts_params(rows: Sequence[Sequence[Any]]) -> Dict[str, Any]:
    """``rows`` of a batch's facts, in the order of ``FACTS``, as the parameters of ``facts_sql``."""
    def value(name: str, stored: Any) -> Any:
        if FACTS[name] == "Date":
            return _as_date(stored).isoformat()
        return [str(s) for s in stored] if name == "symbols" else str(stored)

    return {f"fact_{name}": [value(name, row[i]) for row in rows] for i, name in enumerate(FACTS)}


def evidence_sql(batch: bool = False, shared: bool = False) -> str:
    """Per rename, the ``sf1`` periods both symbols hold and how many carry the same values.

    A period can hold several filings; it agrees when both symbols hold one
    with the same revenue, assets and net income. Unknown equals unknown, but a
    filing with none of the three known shows nothing, and 0 is how the table
    stores an unknown: a period with only such filings on both sides is not counted.
    ``batch`` takes the renames from the parameters of ``facts_sql``, ``shared`` is as in ``owners_sql``.
    """
    period = "toString(dimension), toString(calendardate), toString(reportperiod)"
    values = (
        "groupUniqArrayIf((ifNull(toString(revenue), '-'), ifNull(toString(assets), '-'), "
        "ifNull(toString(netinc), '-')), ifNull(revenue, 0) != 0 OR ifNull(assets, 0) != 0 OR ifNull(netinc, 0) != 0)"
    )
    found = f"SELECT o, n, d, since, symbols FROM ({facts_sql() if batch else candidates_sql(stored_in='sf1', shared=shared)})"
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


def counts_sql(table: CoveredTable, batch: bool = False, shared: bool = False) -> str:
    """Per rename, the company's old-symbol keys the new symbol lacks and already holds, and the unexplained ones.

    A key is unexplained when it is dated before the company started and after the
    earlier holder's rows end, when it could be either's, or when it is dated after
    the company left and before any other holder started. ``batch`` takes the renames
    from the parameters of ``facts_sql``, and ``shared`` is as in ``owners_sql``.
    """
    key = ", ".join(f"t.{c}" for c in table.key)
    names = ", ".join(table.key)
    found = facts_sql() if batch else candidates_sql(stored_in=table.name, shared=shared)
    return f"""
SELECT a.o, a.n, a.d, countIf(a.own AND b.held = 0) AS moved, countIf(a.own AND b.held = 1) AS superseded,
       countIf(a.unexplained) AS unexplained, countIf(a.unexplained AND a.day <= a.d) AS unexplained_before,
       minIf(a.day, a.own) AS first_day, maxIf(a.day, a.own) AS last_day,
       countIf(a.own AND a.day < a.recorded) AS in_start_margin
FROM (
    SELECT DISTINCT r.o AS o, r.n AS n, r.d AS d, t.date AS day, ({key},) AS k, r.recorded AS recorded,
           t.date >= r.since AND t.date <= r.d AS own,
           r.problem = '' AND (
               (t.date > r.left_on AND (t.date < r.first) != (t.date <= r.quiet_to))
               OR (t.date > r.d + {LATE_DAYS} AND t.date < r.explained_from)
           ) AS unexplained
    FROM (SELECT ticker, {names} FROM {table.name} WHERE ticker IN (SELECT o FROM ({found}))) AS t
    INNER JOIN (
        SELECT o, n, d, since, first, recorded, left_on, quiet_to, explained_from, problem FROM ({found})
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


def rivals_sql() -> str:
    """Per rename in the batch and later symbol of its company, when other companies may own that symbol's rows.

    The last value of a span says that TICKERS does not show whose it is, but the vendor's
    rename gives it the same name as this one: an earlier rename of the same company whose
    path ACTIONS does not complete reads as another company arriving there.
    """
    return f"""{owners_sql(shared=True)}
SELECT w.o AS o, w.n AS n, w.d AS d, w.s AS s,
       arrayMap(
           h -> (h.2, if(h.3 = {NEVER}, h.3, h.3 + {LATE_DAYS}), h.1 = '' AND h.4 != '' AND h.4 = w.name),
           arrayFilter(h -> h.1 != w.p, others.held)
       ) AS spans
FROM (SELECT o, n, d, p, name, arrayJoin(arrayMap(x -> x.2, route)) AS s FROM owned WHERE 1{IN_RENAMES}) AS w
INNER JOIN holders AS others ON others.s = w.s"""


def _own(name: str, key: Sequence[str], symbols: str, backed_up: bool = True) -> str:
    """The condition for the rows of table ``name`` under ``symbols`` (a parameter) that no move brought there.

    ``backed_up``: the table's backup exists, so a move can have brought some.
    """
    names, backup = ", ".join(key), CoveredTable(name, tuple(key)).backup
    moved = (
        f" AND (toString(ticker), {names}) NOT IN "
        f"(SELECT new_ticker, {names} FROM {backup} WHERE reason = 'moved' AND new_ticker IN {symbols})"
    ) if backed_up else ""
    return f"ticker IN {symbols}{moved}"


def _quarters(table: CoveredTable, symbols: str, backed_up: bool = True) -> str:
    """The quarters each of ``symbols`` holds rows in, other than those a move brought there."""
    return f"SELECT toString(ticker), date FROM {table.name} WHERE {_own(table.name, table.key, symbols, backed_up)}"


def windows_sql(backed_up: bool = False) -> str:
    """Per symbol (s) and the day its company took it (t), the first day of the window the vendor sent again.

    From the rename on, the vendor files only the current holder's rows under a symbol. So
    what it sent for the symbol after that day, and before the company left it (l), is this
    company's, back to the earliest ``daily`` row sent then. A row stamped on the day
    itself does not show it. Rows this command moved there show nothing. The last value is the
    number of days with a row sent then.
    """
    symbols = "{s:Array(String)}"
    return f"""
SELECT r.1 AS s, r.2 AS t, min(x.day) AS first, count() AS days
FROM (
    SELECT toString(ticker) AS s, date AS day, toDate(lastupdated) AS sent
    FROM daily FINAL WHERE {_own("daily", ("date",), symbols, backed_up)}
) AS x
INNER JOIN (
    SELECT arrayJoin(arrayZip({symbols}, {{t:Array(String)}}, {{l:Array(String)}})) AS r
) AS p ON x.s = r.1
WHERE x.day <= toDate(r.2) AND x.sent > toDate(r.2) AND x.sent < toDate(r.3)
GROUP BY s, t"""


# The renames to compare as rows, one for each symbol (s) whose rows are compared with the old
# symbol's: the day its company took it (t) and left it (l), and the first day the vendor sent
# again for it (w, NEVER when there is none). rename_params gives the other columns.
PAIRS_SQL = (
    "SELECT r.1 AS o, r.2 AS n, toDate(r.3) AS d, toDate(r.4) AS f, r.5 AS s, toDate(r.6) AS t, toDate(r.7) AS l, "
    "toDate(r.8) AS w FROM (SELECT arrayJoin(arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)}, "
    "{f:Array(String)}, {s:Array(String)}, {t:Array(String)}, {l:Array(String)}, {w:Array(String)})) AS r)"
)


def not_resent_sql(table: CoveredTable, backed_up: bool = False) -> str:
    """Per rename in the batch, the old symbol's keys the vendor left out of a quarter it sent again.

    No later symbol holds the key, and one holds the quarter, inside the window the vendor
    sent again for it. Moving the row would put back what the vendor dropped or renumbered.
    """
    key = ", ".join(f"t.{c}" for c in table.key)
    names = ", ".join(table.key)
    quarters = _quarters(table, "{s:Array(String)}", backed_up)
    return f"""
SELECT r.o, r.n, r.d, uniqExact({key})
FROM (SELECT ticker, {names} FROM {table.name} WHERE ticker IN {{o:Array(String)}}) AS t
INNER JOIN ({PAIRS_SQL}) AS r ON toString(t.ticker) = r.o
WHERE t.date >= r.f AND t.date <= r.d AND t.date >= r.w AND (r.s, t.date) IN ({quarters})
  AND (r.o, r.n, r.d, {key}) NOT IN (
      SELECT h.o, h.n, h.d, {key}
      FROM (SELECT ticker, {names} FROM {table.name} WHERE ticker IN {{s:Array(String)}}) AS t
      INNER JOIN ({PAIRS_SQL}) AS h ON toString(t.ticker) = h.s
  )
GROUP BY r.o, r.n, r.d"""


# The dates and partitions reads_sql, years_sql or old_reads_sql found, so that nothing else is opened. The stored
# partition is named itself: under FINAL, ClickHouse does not prune by a filter on a filing's quarter.
IN_READS = "date >= {first:Date} AND date <= {last:Date} AND _partition_id IN {partitions:Array(String)}"


def old_reads_sql(table: CoveredTable) -> str:
    """The number, dates and partitions of every stored version of the batch's old rows."""
    return (
        f"SELECT count(), min(date), max(date), groupUniqArray(_partition_id) FROM {table.name} "
        "WHERE ticker IN {o:Array(String)} AND date >= {first:Date} AND date <= {last:Date}"
    )


def contents_sql(table: CoveredTable, columns: Sequence[str], backed_up: bool = False) -> str:
    """Per rename and part of its old symbol's rows, a fingerprint of their values in ``columns``.

    The parts are the rows an earlier step of the company brought there (``arrived``), and of the
    old symbol's own rows those to be ``removed`` and those to be ``moved``. A fingerprint is a sum
    with one hash for each row and column, so those of a table's pieces add up to the whole table's.
    """
    key, names = ", ".join(f"t.{c}" for c in table.key), ", ".join(table.key)
    old, later = "{o:Array(String)}", "{s:Array(String)}"
    dates = "date >= {first:Date} AND date <= {last:Date}"
    brought = (
        f"(toString(t.ticker), {key}) IN "
        f"(SELECT new_ticker, {names} FROM {table.backup} WHERE reason = 'moved' AND new_ticker IN {old})"
    ) if backed_up else "0"
    removed = f"""(r.o, r.n, r.d, {key}) IN (
           SELECT h.o, h.n, h.d, {key}
           FROM (SELECT ticker, {names} FROM {table.name} WHERE ticker IN {later} AND {dates}) AS t
           INNER JOIN ({PAIRS_SQL}) AS h ON toString(t.ticker) = h.s)"""
    if table.by_quarter:
        removed += f""" OR (r.o, r.n, r.d, t.date) IN (
           SELECT h.o, h.n, h.d, q.date
           FROM (SELECT ticker, date FROM {table.name}
                 WHERE {dates} AND {_own(table.name, table.key, later, backed_up)}) AS q
           INNER JOIN ({PAIRS_SQL}) AS h ON toString(q.ticker) = h.s WHERE q.date >= h.w)"""
    hashes = ", ".join(f"sipHash64(toString(({key},)), '{c}', toString(tuple(t.{c})))" for c in columns)
    return f"""
SELECT r.o, r.n, r.d, multiIf({brought}, 'arrived', {removed}, 'removed', 'moved') AS part, sum(arraySum([{hashes}]))
FROM (
    SELECT ticker, {", ".join(dict.fromkeys((*table.key, *columns)))}
    FROM {table.name} FINAL WHERE ticker IN {old} AND {IN_READS}
) AS t
INNER JOIN (SELECT DISTINCT o, n, d, f FROM ({RENAMES_SQL})) AS r ON toString(t.ticker) = r.o
WHERE t.date >= r.f AND t.date <= r.d
GROUP BY r.o, r.n, r.d, part"""


def reads_sql(table: CoveredTable, backup: bool = False) -> str:
    """The rows, dates and partitions a comparison has to read, from keys alone.

    ``FINAL`` keeps the newest stored version of a key among the partitions read,
    and a filing's quarter, which is its partition, can change between versions. So
    this counts every version of each key both sides hold.
    """
    key = ", ".join(table.key)
    old, symbols = (
        (f"SELECT {key} FROM {table.backup} WHERE {IN_BATCH}", "{s:Array(String)}") if backup else
        (f"SELECT {key} FROM {table.name} WHERE ticker IN {{o:Array(String)}} "
         "AND date >= {first:Date} AND date <= {last:Date}", "arrayConcat({o:Array(String)}, {s:Array(String)})")
    )
    return f"""
SELECT count(), min(date), max(date), groupUniqArray(_partition_id)
FROM {table.name}
WHERE ticker IN {symbols} AND date >= {{first:Date}} AND date <= {{last:Date}}
  AND ({key}) IN ({old})
  AND ({key}) IN (SELECT {key} FROM {table.name} WHERE ticker IN {{s:Array(String)}}
                  AND date >= {{first:Date}} AND date <= {{last:Date}})"""


def differing_sql(
    table: CoveredTable, columns: Sequence[str], backup: bool = False, dated: bool = True,
) -> str:
    """Per rename and value column of ``columns``, the keys whose two rows hold another value there,
    apart for the keys where the second row is the correct one (``wins``).

    One row is the old symbol's, stored or (``backup``) as backed up; the other is
    the row stored for the same key under the pair's symbol. ``columns`` can be any
    part of the table's: the parts' answers together are the whole table's.

    The second row is the correct one when the vendor sent it for this company, after
    the rename: its ``lastupdated`` is after the day the company took the symbol, before
    the day it left it, and not before the old row's. Without that column (``dated``),
    the row's date is inside the window the vendor sent again, and the row has every
    one of the old row's ``codes``.
    """
    key = ", ".join(table.key)
    values = ", ".join(f"sipHash128(toString(tuple({c})))" for c in columns)
    codes = (
        f"arrayFilter(x -> x != '', splitByChar('|', ifNull(toString({table.codes}), '')))" if table.codes
        else "emptyArrayString()"
    )
    read = f"date AS day, ({key},) AS k, [{values}] AS v, {'lastupdated' if dated else '0'} AS u, {codes} AS e"
    wins = "toDate(b.u) > a.t AND toDate(b.u) < a.l AND b.u >= a.u" if dated else "a.day >= a.w AND hasAll(b.e, a.e)"
    old = (
        f"""SELECT toString(ticker) AS o, new_ticker AS n, rename_date AS d, {read}
          FROM {table.backup} WHERE {IN_BATCH} AND date >= {{first:Date}} AND date <= {{last:Date}}""" if backup else
        f"""SELECT toString(ticker) AS o, {read}
          FROM {table.name} FINAL WHERE ticker IN {{o:Array(String)}} AND {IN_READS}"""
    )
    return f"""
SELECT o, n, d, s, name, wins, groupUniqArray((k, day))
FROM (
    SELECT a.o AS o, a.n AS n, a.d AS d, a.s AS s, toString(a.k) AS k, a.day AS day, {wins} AS wins,
           arrayJoin(arrayFilter((c, x, y) -> x != y, {{columns:Array(String)}}, a.v, b.v)) AS name
    FROM (
        SELECT r.o AS o, r.n AS n, r.d AS d, r.s AS s, r.t AS t, r.l AS l, r.w AS w,
               x.day AS day, x.k AS k, x.v AS v, x.u AS u, x.e AS e
        FROM ({old}) AS x
        INNER JOIN ({PAIRS_SQL}) AS r ON x.o = r.o{" AND x.n = r.n AND x.d = r.d" if backup else ""}
        WHERE x.day >= r.f AND x.day <= r.d
    ) AS a
    INNER JOIN (
        SELECT toString(ticker) AS s, {read}
        FROM {table.name} FINAL WHERE ticker IN {{s:Array(String)}} AND {IN_READS}
    ) AS b ON a.s = b.s AND a.k = b.k
)
GROUP BY o, n, d, s, name, wins"""


def backup_ddl(table: CoveredTable) -> str:
    """The table's append-only backup: its own columns, then the rename."""
    order = ", ".join(("ticker", *table.key, "rename_date"))
    return (
        f"CREATE TABLE IF NOT EXISTS {table.backup} ENGINE = MergeTree ORDER BY ({order}) AS "
        f"SELECT *, toDate('1970-01-01') AS rename_date, '' AS new_ticker, "
        f"toLowCardinality('') AS reason, now('America/New_York') AS backed_up_at FROM {table.name} WHERE 0"
    )


# A backup row's rename, as its place in the batch's parameters.
_PLACE = (
    "indexOf(arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)}), "
    "(toString(ticker), new_ticker, toString(rename_date)))"
)
# The backup rows of the batch's renames, within the span that is the company's.
IN_BATCH = (
    "(toString(ticker), new_ticker, toString(rename_date)) IN "
    "arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)}) AND date <= rename_date "
    f"AND toString(date) >= {{f:Array(String)}}[{_PLACE}]"
)


def years_sql(table: CoveredTable) -> str:
    """Each year the batch's old rows are dated in, with the partitions that hold any version of them."""
    return (
        f"SELECT toYear(date) AS year, groupUniqArray(_partition_id) FROM {table.name} "
        "WHERE ticker IN {o:Array(String)} AND date >= {first:Date} AND date <= {last:Date} GROUP BY year ORDER BY year"
    )


def backup_sql(table: CoveredTable, columns: Sequence[str]) -> str:
    """Copy the batch's old rows between two dates, unchanged, once each. ``reason`` is what happens to the row next.

    A ``by_quarter`` table also needs the first day the vendor sent again for each new symbol (w).
    """
    key = ", ".join(table.key)
    cols = ", ".join(columns)
    renames, left_out = RENAMES_SQL, ""
    if table.by_quarter:
        renames = PAIRS_SQL
        quarters = _quarters(table, "{n:Array(String)}")
        left_out = f"t.date >= r.w AND (r.n, t.date) IN ({quarters}), '{NOT_RESENT}', "
    return f"""
INSERT INTO {table.backup} ({cols}, rename_date, new_ticker, reason, backed_up_at)
SELECT {", ".join(f"t.{c}" for c in columns)}, r.d, r.n,
       multiIf((r.n, {", ".join(f"t.{c}" for c in table.key)}) IN (
           SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN {{n:Array(String)}}
       ), 'superseded', {left_out}'moved'), now()
FROM (SELECT {cols} FROM {table.name} FINAL WHERE ticker IN {{o:Array(String)}} AND {IN_READS}) AS t
INNER JOIN ({renames}) AS r ON toString(t.ticker) = r.o
WHERE t.date >= r.f AND t.date <= r.d
  AND (toString(t.ticker), r.d, {", ".join(f"t.{c}" for c in table.key)}) NOT IN (
      SELECT toString(ticker), rename_date, {key} FROM {table.backup} WHERE {IN_BATCH}
  )"""


def fill_sql(table: CoveredTable, columns: Sequence[str], years: Optional[Tuple[int, int]]) -> str:
    """Copy backed-up rows to the new symbol where it lacks the key, unless the vendor left them out."""
    key = ", ".join(table.key)
    others = [c for c in columns if c != "ticker"]
    span = f" AND toYear({table.partition_date}) BETWEEN {years[0]} AND {years[1]}" if years else ""
    return (
        f"INSERT INTO {table.name} (ticker, {', '.join(others)}) "
        f"SELECT new_ticker, {', '.join(others)} FROM {table.backup} WHERE {IN_BATCH}{span} "
        f"AND reason != '{NOT_RESENT}' "
        f"AND (new_ticker, {key}) NOT IN "
        f"(SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN {{n:Array(String)}})"
    )


def missing_sql(table: CoveredTable) -> str:
    """Per rename, backed-up keys the new symbol does not hold: none before anything is removed.

    A row the vendor left out is not there either: for that one, the new symbol must still hold its quarter.
    """
    key = ", ".join(table.key)
    left_out = ""
    if table.by_quarter:
        quarters = _quarters(table, "{n:Array(String)}")
        left_out = (
            f"AND NOT (reason = '{NOT_RESENT}' AND toString(date) >= {{w:Array(String)}}[{_PLACE}] "
            f"AND (new_ticker, date) IN ({quarters})) "
        )
    return (
        f"SELECT ticker, new_ticker, rename_date, count() FROM {table.backup} WHERE {IN_BATCH} "
        f"AND (new_ticker, {key}) NOT IN "
        f"(SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN {{n:Array(String)}}) {left_out}"
        "GROUP BY ticker, new_ticker, rename_date"
    )


def gone_sql(table: CoveredTable) -> str:
    """Per rename, backed-up keys the old symbol no longer holds."""
    key = ", ".join(table.key)
    return (
        f"SELECT ticker, new_ticker, rename_date, count() FROM {table.backup} WHERE {IN_BATCH} "
        f"AND (toString(ticker), {key}) NOT IN "
        f"(SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN {{o:Array(String)}}) "
        "GROUP BY ticker, new_ticker, rename_date"
    )


def filled_sql(table: CoveredTable) -> str:
    """Per rename, the backed-up keys its new symbol lacked before and holds now."""
    key = ", ".join(table.key)
    return (
        f"SELECT ticker, new_ticker, rename_date, count() FROM {table.backup} WHERE reason = 'moved' "
        f"AND (new_ticker, {key}) IN (SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN "
        f"(SELECT DISTINCT new_ticker FROM {table.backup})) GROUP BY ticker, new_ticker, rename_date"
    )


def leftover_sql(table: CoveredTable) -> str:
    """Per rename, old-symbol keys that are in its backup and stored."""
    key = ", ".join(table.key)
    return (
        f"SELECT ticker, new_ticker, rename_date, count() FROM {table.backup} WHERE (toString(ticker), {key}) IN "
        f"(SELECT toString(ticker), {key} FROM {table.name} WHERE ticker IN "
        f"(SELECT DISTINCT ticker FROM {table.backup})) GROUP BY ticker, new_ticker, rename_date"
    )


def old_rows_sql(table: CoveredTable) -> str:
    """Per rename (o, n, d), the keys stored under its old symbol and dated up to it."""
    return (
        f"SELECT r.1 AS o, r.2 AS n, toDate(r.3) AS d, uniqExact({', '.join(table.key)}) FROM {table.name} AS t "
        "INNER JOIN (SELECT arrayJoin(arrayZip({o:Array(String)}, {n:Array(String)}, {d:Array(String)})) AS r) AS p "
        "ON toString(t.ticker) = r.1 WHERE t.ticker IN {o:Array(String)} AND t.date <= toDate(r.3) GROUP BY o, n, d"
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
        unlisted: bool = True,
    ):
        """``unlisted=False`` leaves out the renames ACTIONS doesn't list."""
        self.apply = apply
        self.client = client if apply else ReadOnlyClient(client)
        self.settings = settings or {}
        self.tables = tables
        self.unlisted = unlisted
        self.today = today or date.today()
        self._columns: Dict[str, List[str]] = {}
        self._found: List[Candidate] = []
        self._unlisted: Optional[List[Rename]] = None  # see _shared_renames
        # (symbol, the day its company took it, the day it left it) -> the window's first day and
        # its number of days sent again
        self._windows: Dict[Tuple[str, date, date], Tuple[date, int]] = {}

    def _query(self, sql: str, parameters: Optional[Mapping[str, Any]] = None, settings: Any = None) -> List[Any]:
        return self.client.query(
            sql, parameters=dict(parameters or {}), settings={**self.settings, **(settings or {})}
        ).result_rows

    def _exists(self, table: str) -> bool:
        return bool(self._query(f"EXISTS TABLE {table}")[0][0])

    def _shared_renames(self) -> List[Rename]:
        """The renames only TICKERS shows, without those its evidence can't settle: the price step reports those."""
        if self._unlisted is None:
            found = shared_permaticker_renames(self._query) if self.unlisted else []
            self._unlisted = [r for r in found if not r.problem]
        return self._unlisted

    def _rename_facts(self) -> Dict[str, Any]:
        """The parameters every statement built on ``owners_sql(shared=True)`` needs."""
        return {"today": self.today.isoformat(), **shared_params(self._shared_renames())}

    def candidates(self) -> List[Candidate]:
        """Every rename that has happened, in date order: ACTIONS also lists announced ones."""
        found = []
        self._unlisted = None  # a load may have changed TICKERS or the prices since
        unlisted = {_key(r): r for r in self._shared_renames()}
        for old, new, day, new_name, old_name, path, route, since, problem in self._query(
            f"SELECT o, n, d, new_name, old_name, path, route, since, problem FROM ({candidates_sql(shared=True)}) "
            "ORDER BY d, n, o",
            self._rename_facts(),
        ):
            steps = [(_as_date(step[0]), str(step[1])) for step in route]
            rename = Rename(
                date=_as_date(day), old=str(old), new=str(new), name=str(new_name), contraname=str(old_name))
            found.append(Candidate(
                unlisted.get(_key(rename), rename),
                _as_date(since),
                tuple(Rename(date=d, old=before, new=s) for (_, before), (d, s) in zip(steps, steps[1:])),
                str(problem),
                tuple((_as_date(step[0]), str(step[1])) for step in path),
            ))
        self._found = found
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
                "(SELECT contraticker FROM actions WHERE action = 'tickerchangefrom') OR ticker IN {shared_o:Array(String)}",
                shared_params(self._shared_renames()),
            )
        }

    def first_daily(self) -> Dict[str, date]:
        """Each renamed company's new symbols with their first ``daily`` date."""
        return {
            str(ticker): _as_date(day) for ticker, day in self._query(
                "SELECT ticker, min(date) FROM daily WHERE ticker IN "
                "(SELECT ticker FROM actions WHERE action = 'tickerchangefrom') OR ticker IN {shared_n:Array(String)} "
                "GROUP BY ticker", shared_params(self._shared_renames()),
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

    def to_check(self, found: Sequence[Candidate]) -> List[Candidate]:
        """The renames of ``found`` a run checks: the ``unlogged`` ones, and those a stopped run left.

        A stopped run's rename is checked even when its old symbol holds nothing any more.
        """
        logged, backed_up = self.logged(), self._started()
        listed = {_key(c.rename) for c in self.unlogged(found)}
        listed |= {key for key, tables in backed_up.items() if tables.keys() - logged.get(key, {}).keys()}
        return [c for c in found if _key(c.rename) in listed]

    def run(
        self, *, tickers: Optional[Set[str]] = None, approved: Optional[Mapping[Key, Approved]] = None,
        only: Optional[Set[Tuple[str, str]]] = None,
    ) -> List[FundamentalsResult]:
        """Check every rename and, with ``apply``, move the ones that pass.

        With ``approved`` (``read_approved``) only renames whose rows are the approved ones
        pass, and each one left says why (``left``). Without it, as in the daily load, the
        checks alone decide. ``only`` keeps the run to these (old, new) pairs, and adds no linked rename.
        Without ``only``, a rename ACTIONS doesn't list is checked and reported, and never moved.
        """
        self._unlisted = None  # a load may have changed TICKERS or the prices since
        shared = {_key(r): r for r in self._shared_renames()} if only is None else {}
        if not shared:
            return self._run(tickers=tickers, approved=approved, only=only)
        if approved is not None:
            pairs = {(r.old, r.new) for r in shared.values()}
            approved = {key: entry for key, entry in approved.items() if key[1:] not in pairs}
        listed = FundamentalsRenamer(
            self.client, apply=self.apply, settings=self.settings, tables=self.tables, today=self.today, unlisted=False,
        )._run(tickers=tickers, approved=approved)
        return self._report_unlisted(shared, listed, tickers)

    def _report_unlisted(
        self, shared: Mapping[Key, Rename], listed: Sequence[FundamentalsResult], tickers: Optional[Set[str]],
    ) -> List[FundamentalsResult]:
        """``listed``, and what a run that names them would do with the ``shared`` renames. It only reads."""
        reader = FundamentalsRenamer(self.client, settings=self.settings, tables=self.tables, today=self.today)
        symbols = tickers or {symbol for r in shared.values() for symbol in (r.old, r.new)}
        found = [r for r in reader._run(tickers=symbols) if _key(r.rename) in shared]
        checked = {_key(r.rename) for r in found}
        # The run over the listed ones doesn't know a shared one that is logged, and finds the rows a stopped run left.
        left = [r for r in listed if _key(r.rename) in shared and _key(r.rename) not in checked]
        for result in [r for r in found if r.status == APPLIED] + left:
            result.rename, result.status, result.check = shared[_key(result.rename)], NEEDS_NAMING, ""
        return [r for r in listed if _key(r.rename) not in shared] + found + left

    def _run(
        self, *, tickers: Optional[Set[str]] = None, approved: Optional[Mapping[Key, Approved]] = None,
        only: Optional[Set[Tuple[str, str]]] = None,
    ) -> List[FundamentalsResult]:
        found = self.candidates()
        if only is not None:
            self._check_named(only, found)
        kept: List[FundamentalsResult] = []
        if self.apply:
            self._ensure_tables()
            kept = self._finish([c for c in found if only is None or (c.rename.old, c.rename.new) in only])
        items = self.to_check(found)
        wanted: Optional[Set[Key]] = None
        if only is not None:
            wanted = {_key(c.rename) for c in found if (c.rename.old, c.rename.new) in only}
            items = [c for c in items if _key(c.rename) in wanted]
        if tickers:
            named = [c for c in found if tickers & {c.rename.old, *c.symbols}]
            # A step is decided with the company's later ones, so those are checked too.
            wanted = {_key(r) for c in named for r in (c.rename, *c.later)}
            items = [c for c in items if _key(c.rename) in wanted]
        # A chain is checked against every later symbol, so the plan needs no simulated moves.
        results = {_key(r.rename): r for r in self.check(items)}
        hold_steps(found, results)
        if approved is not None or not self.apply:
            self._add_contents(items, results)
        if approved is not None:
            self._hold_unapproved(found, results, {
                key: entry for key, entry in approved.items()
                if wanted is None or key in wanted or (tickers and tickers & {*key[1:]})
            })
        if self.apply:
            for batch in waves(self._to_apply(found, results)):
                # Each step is checked again after the last one, which brought rows to its symbol.
                checked = self.check(batch)
                if approved is not None:
                    self._add_contents(batch, {_key(r.rename): r for r in checked})
                    self._recheck_approved(checked, approved)
                self._write([c for c, r in zip(batch, checked) if r.status == APPLIED], checked)
                results.update((_key(r.rename), r) for r in checked)
        kept += self.unfinished(results, tickers, wanted)
        return kept + sorted(results.values(), key=lambda r: (r.rename.date, r.rename.new, r.rename.old))

    def _check_named(self, only: Set[Tuple[str, str]], found: Sequence[Candidate]) -> None:
        """Raise NamedRenameError for a named pair that is no rename, or whose company has another one to move.

        Moving one step of a chain without the others would leave rows no later run can take on. An earlier step
        that its checks refuse moves nothing, so it holds nothing back.
        """
        unknown = unknown_pairs(only, [c.rename for c in found])
        if unknown:
            raise NamedRenameError(f"No rename is known for {', '.join(unknown)}")
        waiting = {_key(c.rename): c for c in self.to_check(found)}
        linked: List[Tuple[Rename, Rename]] = []
        earlier: Dict[Key, Rename] = {}
        for key, c in waiting.items():
            if (c.rename.old, c.rename.new) in only:
                linked += [
                    (c.rename, step) for step in c.later
                    if _key(step) in waiting and (step.old, step.new) not in only
                ]
            else:
                earlier.update((key, step) for step in c.later if (step.old, step.new) in only)
        for result in self.check([waiting[key] for key in earlier]):
            if result.status == APPLIED:
                linked.append((earlier[_key(result.rename)], result.rename))
        for named, other in linked[:1]:
            raise NamedRenameError(
                f"{named.old}:{named.new} is linked to {other.old}:{other.new}, which still has rows to move. Name both"
            )

    def _hold_unapproved(
        self, found: Sequence[Candidate], results: Dict[Key, FundamentalsResult], approved: Mapping[Key, Approved],
    ) -> None:
        """Leave every rename whose verdict or rows are not the approved ones, and the rest of its chain."""
        logged, started = self.logged(), self._started()
        held: Set[Key] = set()

        def leave(key: Key, check: str, why: str) -> None:
            day, old, new = key
            result = results.setdefault(key, FundamentalsResult(Rename(date=day, old=old, new=new), REFUSED, check))
            if result.status != REFUSED:
                result.status, result.check = REFUSED, check
            result.left = why
            held.add(key)

        for key in sorted(results.keys() | approved.keys()):
            result, entry = results.get(key), approved.get(key)
            if entry is None and (result is None or result.status != APPLIED):
                continue
            if result and result.status == REFUSED:
                leave(key, result.check, "approved, and its checks now refuse it")
                continue
            tables = [t.name for t in self.tables if t.name not in logged.get(key, {})]
            now = result or FundamentalsResult(Rename(date=key[0], old=key[1], new=key[2]), NOTHING_TO_MOVE)
            gap = approval_gap(now, entry, tables=tables, started=started.get(key, ()))
            # A step with no rows of its own only passes on what an approved step brought it.
            if gap and entry:
                leave(key, CHANGED_SINCE_APPROVAL, gap)
            elif gap:
                leave(key, NOT_APPROVED, f"not on the approved list, {now.rows} rows")
        # Moving one step of a chain without the others would leave rows no later run can take on.
        chains = [{_key(c.rename), *map(_key, c.later)} for c in found if c.later]
        grown = bool(held)
        while grown:
            grown = False
            for chain in chains:
                if chain & held and not chain <= held:
                    held |= chain
                    grown = True
        for key in held & results.keys():
            if results[key].status == APPLIED:
                leave(key, WAITS_FOR_STEP, "another rename of the same company was left")

    def _recheck_approved(self, checked: Sequence[FundamentalsResult], approved: Mapping[Key, Approved]) -> None:
        """Hold back a rename whose own rows are not the approved ones once earlier steps have moved."""
        logged = self.logged()
        for result in checked:
            key = _key(result.rename)
            if result.status == REFUSED:
                result.left = "its checks refuse it after the company's earlier renames moved"
                continue
            tables = [t.name for t in self.tables if t.name not in logged.get(key, {})]
            gap = approval_gap(result, approved.get(key), tables=tables, moving=True)
            if gap:
                result.status, result.check, result.left = REFUSED, CHANGED_SINCE_APPROVAL, gap

    def _backed_up(self, sql: Any) -> Dict[Key, Dict[str, int]]:
        """``sql(table)``'s keys per rename, for every table that has a backup."""
        found: Dict[Key, Dict[str, int]] = defaultdict(dict)
        for table in self.tables:
            if self._exists(table.backup):
                for key, count in self._keys_per_rename(sql(table), {}).items():
                    found[key][table.name] = count
        return found

    def _started(self) -> Dict[Key, Dict[str, int]]:
        """The renames with backed-up rows, with their number in each table."""
        return self._backed_up(lambda table: (
            f"SELECT ticker, new_ticker, rename_date, count() FROM {table.backup} "
            "GROUP BY ticker, new_ticker, rename_date"
        ))

    def unfinished(
        self, results: Mapping[Key, FundamentalsResult], tickers: Optional[Set[str]] = None,
        wanted: Optional[Set[Key]] = None,
    ) -> List[FundamentalsResult]:
        """The renames a stopped run started that no longer pass, or that no record names any more.

        Their copied rows are under both symbols, or some tables have moved and others still hold old rows.
        """
        logged, filled = self.logged(), self._backed_up(filled_sql)
        # A logged rename ACTIONS no longer has, or whose company has its old symbol back, was not checked.
        waiting = self._old_rows({
            key: [table for table in self.tables if table.name not in tables]
            for key, tables in logged.items() if key not in results
        })
        # One that only the approved list left still passes: a later list finishes it.
        waiting.update({
            key: {table: count for table, count in r.waiting.items() if count}
            for key, r in results.items() if r.check not in (NOT_APPROVED, CHANGED_SINCE_APPROVAL, WAITS_FOR_STEP)
        })
        found = []
        for key in sorted(filled.keys() | waiting.keys()):
            day, old, new = key
            copied = {**waiting.get(key, {}), **filled.get(key, {})}
            copied = {table: count for table, count in copied.items() if table not in logged.get(key, {})}
            # One with an outdated backup is already reported as unfinished.
            said = key in results and (results[key].status == APPLIED or results[key].check == BACKUP_OUTDATED)
            left_out = wanted is not None and key not in wanted and not (tickers and tickers & {old, new})
            if not copied or said or left_out:
                continue
            found.append(FundamentalsResult(
                Rename(date=day, old=old, new=new), REFUSED, STARTED_UNFINISHED, moved=copied,
            ))
        return found

    def _old_rows(self, tables_of: Mapping[Key, Sequence[CoveredTable]]) -> Dict[Key, Dict[str, int]]:
        """Per rename and table named, the old symbol's stored keys dated up to the rename."""
        found: Dict[Key, Dict[str, int]] = defaultdict(dict)
        for table in self.tables:
            for batch in _batches(sorted(key for key, tables in tables_of.items() if table in tables)):
                params = {
                    "o": [old for _, old, _ in batch], "n": [new for _, _, new in batch],
                    "d": [day.isoformat() for day, _, _ in batch],
                }
                for key, count in self._keys_per_rename(old_rows_sql(table), params).items():
                    found[key][table.name] = count
        return found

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
        params = self._rename_facts()
        if batch:
            named = {k: v for k, v in rename_params(items).items() if k != "f"}
            params = facts_params(self._query(
                f"SELECT {', '.join(FACTS)} FROM ({candidates_sql(batch=True, shared=True)})", {**params, **named},
            ))
        accepted = self.logged()
        evidence = {
            (_as_date(d), str(o), str(n)): (int(shared), int(agreed))
            for o, n, d, shared, agreed in self._query(evidence_sql(batch, shared=True), params)
        }
        results = {}
        for c in items:
            shared, agreed = evidence.get(_key(c.rename), (0, 0))
            results[_key(c.rename)] = FundamentalsResult(
                c.rename, APPLIED, periods_shared=shared, periods_agreed=agreed, current=c.symbols[-1],
            )
        for table in self.tables:
            counted = self._query(counts_sql(table, batch, shared=True), params)
            for o, n, d, moved, superseded, unexplained, early, first, last, in_margin in counted:
                result = results.get((_as_date(d), str(o), str(n)))
                if result is None:
                    continue
                result.moved[table.name] = int(moved)
                result.superseded[table.name] = int(superseded)
                result.unexplained += int(unexplained)
                result.in_start_margin += int(in_margin)
                if table.name not in accepted.get(_key(result.rename), {table.name: 0}):
                    result.waiting[table.name] = int(moved) + int(superseded) + int(early)
                if moved or superseded:
                    first, last = _as_date(first), _as_date(last)
                    result.first_date = min(result.first_date or first, first)
                    result.last_date = max(result.last_date or last, last)
            logger.info("%s: %d renames counted", table.name, len(items))
        self._add_arrived(results)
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
        self._check_values([c for c in items if results[_key(c.rename)].status == APPLIED], results, accepted)
        self._check_backup([c for c in items if results[_key(c.rename)].status != REFUSED], results, accepted)
        return [results[_key(c.rename)] for c in items]

    def _check_backup(
        self, passed: Sequence[Candidate], results: Mapping[Key, FundamentalsResult],
        logged: Mapping[Key, Mapping[str, int]],
    ) -> None:
        """Refuse a rename where a stopped run's backup is not what the old symbol holds now.

        The new symbol is filled from the backup, so a changed or removed old row would be written as it was.
        A table is logged before any of its old rows is removed, so until then every one must be there.
        """
        started = self._started()
        for table in self.tables:
            todo = [
                c for c in passed
                if table.name in started.get(_key(c.rename), {})
                and table.name not in logged.get(_key(c.rename), {})
            ]
            stale = [self._changed(table, todo)] if todo else []
            stale += [self._keys_per_rename(gone_sql(table), rename_params(batch)) for batch in _batches(todo)]
            for counts in stale:
                for key, count in counts.items():
                    results[key].stale[table.name] = results[key].stale.get(table.name, 0) + count
        for c in passed:
            result = results[_key(c.rename)]
            if result.stale:
                result.status, result.check = REFUSED, BACKUP_OUTDATED

    def _add_arrived(self, results: Mapping[Key, FundamentalsResult]) -> None:
        """Count the keys an earlier step's move brought to each rename's old symbol."""
        filled = self._backed_up(filled_sql)
        if not filled:
            return
        for c in self._found or self.candidates():
            into = results.get(_key(c.later[0])) if c.later else None
            if into is not None:
                for table, count in filled.get(_key(c.rename), {}).items():
                    into.arrived[table] = into.arrived.get(table, 0) + count

    def _check_values(
        self, passed: Sequence[Candidate], results: Mapping[Key, FundamentalsResult],
        logged: Mapping[Key, Mapping[str, int]],
    ) -> None:
        """Refuse a rename where a later symbol's row for the same key differs, and the vendor is not
        shown to have sent it for this company after the rename (``differing_sql``).

        The old symbol's row would be removed as a copy, and the other one kept as the company's history.
        Where both are the same, the row left is the one a move would write, whoever else had the symbol.
        """
        for table in self.tables:
            todo = [
                c for c in passed
                if results[_key(c.rename)].superseded.get(table.name)
                and table.name not in logged.get(_key(c.rename), {})
            ]
            # Renames of about the same time read the same partitions.
            todo.sort(key=lambda c: (results[_key(c.rename)].first_date or EPOCH, _key(c.rename)))
            found = self._differences(table, todo, lambda c: c.symbols)
            for key, differences in found.items():
                if differences.columns:
                    results[key].differing[table.name] = len(set().union(*differences.columns.values()))
                    results[key].differing_columns[table.name] = {
                        name: len(differences.columns[name]) for name in sorted(differences.columns)
                    }
                if differences.outdated:
                    results[key].outdated[table.name] = len(differences.outdated)
            for key, shared in self._shared([c for c in todo if _key(c.rename) in found], found).items():
                results[key].shared[table.name] = shared
            if table.by_quarter:
                moving = [c for c in passed if results[_key(c.rename)].moved.get(table.name)]
                self._count_not_resent(
                    table, [c for c in moving if table.name not in logged.get(_key(c.rename), {})], results)
        for c in passed:
            result = results[_key(c.rename)]
            if result.shared:
                result.status, result.check = REFUSED, NEW_SYMBOL_SHARED
            elif result.differing:
                result.status, result.check = REFUSED, ROWS_DIFFER

    def _add_contents(self, items: Sequence[Candidate], results: Mapping[Key, FundamentalsResult]) -> None:
        """Add the fingerprints of the rows each passing rename would move and remove.

        Only an approved list and a run that compares with one need them. They are read in
        pieces, as in ``_differences``.
        """
        logged = self.logged()
        passed = [c for c in items if results[_key(c.rename)].status == APPLIED]
        for table in self.tables:
            todo = [
                c for c in passed
                if table.name not in logged.get(_key(c.rename), {}) and any(
                    counts.get(table.name) for counts in (
                        results[_key(c.rename)].moved, results[_key(c.rename)].superseded,
                        results[_key(c.rename)].not_resent,
                    )
                )
            ]
            if not todo:
                continue
            todo.sort(key=lambda c: (results[_key(c.rename)].first_date or EPOCH, _key(c.rename)))
            backed_up = self._exists(table.backup)
            columns = [c for c in self._stored_columns(table.name) if c != "ticker"]
            for batch in _batches(todo, RENAMES_PER_READ):
                pairs = [(c, symbol) for c in batch for symbol in dict.fromkeys(c.symbols)]
                params = {**self._pairs(pairs, table if table.by_quarter else None), **_dates(batch)}
                _, first, last, partitions = self._query(old_reads_sql(table), params)[0]
                params.update(_reads(first, last, partitions))
                for part in _batches(columns, COLUMNS_PER_READ):
                    for o, n, d, name, value in self._query(contents_sql(table, part, backed_up), params):
                        parts = results[(_as_date(d), str(o), str(n))].contents.setdefault(table.name, {})
                        parts[str(name)] = (parts.get(str(name), 0) + int(value)) % 2**64

    def _shared(self, renames: Sequence[Candidate], found: Mapping[Key, Differences]) -> Dict[Key, int]:
        """Per rename, the keys on a date when another holder of the later symbol may own its row.

        These are the refused ones, and those shown correct only by the earlier quarter
        (``CoveredTable.quarter_earlier``): there a holder with this company's name is no other.
        """
        counts: Dict[Key, int] = {}
        for batch in _batches([c for c in renames if found[_key(c.rename)].refused or found[_key(c.rename)].earlier]):
            spans = {
                (_as_date(d), str(o), str(n), str(s)): [
                    (_as_date(first), _as_date(last), bool(named)) for first, last, named in held
                ]
                for o, n, d, s, held in self._query(
                    rivals_sql(), {**rename_params(batch), **self._rename_facts()},
                )
            }
            for key in (_key(c.rename) for c in batch):
                shared = {
                    k for keys, accept_named in ((found[key].refused, False), (found[key].earlier, True))
                    for symbol, k, day in keys
                    if any(first <= day <= last and not (named and accept_named)
                           for first, last, named in spans.get((*key, symbol), ()))
                }
                if shared:
                    counts[key] = len(shared)
        return counts

    def _count_not_resent(
        self, table: CoveredTable, renames: Sequence[Candidate], results: Mapping[Key, FundamentalsResult],
    ) -> None:
        """Count apart the keys counted to move that the vendor left out of a quarter it sent again."""
        backed_up = bool(renames) and self._exists(table.backup)
        for batch in _batches(renames):
            params = self._pairs([(c, symbol) for c in batch for symbol in dict.fromkeys(c.symbols)], table)
            for key, count in self._keys_per_rename(not_resent_sql(table, backed_up), params).items():
                results[key].moved[table.name] -= count
                results[key].not_resent[table.name] = count

    def _pairs(self, pairs: Sequence[Tuple[Candidate, str]], table: Optional[CoveredTable]) -> Dict[str, Any]:
        """The parameters of ``PAIRS_SQL``, with ``table``'s windows; without it, no row counts as inside one."""
        eras = [(symbol, *c.held(symbol)) for c, symbol in pairs]
        first = self._window_starts(eras) if table else {}
        starts = [first.get(era, (NEVER_DAY, 0)) for era in eras]
        return {
            **rename_params([c for c, _ in pairs]), "s": [symbol for _, symbol in pairs],
            "t": [taken.isoformat() for _, taken, _ in eras], "l": [left.isoformat() for _, _, left in eras],
            "w": [
                (table.window_start(day, taken, days) if table else day).isoformat()
                for (day, days), (_, taken, _) in zip(starts, eras)
            ],
        }

    def _window_starts(
        self, eras: Sequence[Tuple[str, date, date]],
    ) -> Mapping[Tuple[str, date, date], Tuple[date, int]]:
        """The first ``daily`` day sent again for each symbol while its company held it (``windows_sql``)."""
        unread = sorted(set(eras) - self._windows.keys())
        backed_up = bool(unread) and self._exists("daily_rename_backup")
        for batch in _batches(unread):
            found = {
                (str(symbol), _as_date(taken)): (_as_date(first), int(days))
                for symbol, taken, first, days in self._query(windows_sql(backed_up), {
                    "s": [symbol for symbol, _, _ in batch], "t": [taken.isoformat() for _, taken, _ in batch],
                    "l": [left.isoformat() for _, _, left in batch],
                })
            }
            self._windows.update((era, found.get(era[:2], (NEVER_DAY, 0))) for era in batch)
        return self._windows

    def _params(self, table: CoveredTable, renames: Sequence[Candidate]) -> Dict[str, Any]:
        """The parameters of the statements that write or check a table's backup."""
        if table.by_quarter:
            return self._pairs([(c, c.rename.new) for c in renames], table)
        return rename_params(renames)

    def _differences(
        self, table: CoveredTable, renames: Sequence[Candidate], symbols: Callable[[Candidate], Sequence[str]],
        backup: bool = False,
    ) -> Dict[Key, Differences]:
        """The keys that differ, per rename with any.

        The old symbol's stored or backed-up rows are compared with those of ``symbols``,
        in pieces that each fit the memory limit of one query. Nothing here catches an
        error: a piece that could not be read stops the run, and never counts as equal.
        """
        found: Dict[Key, Differences] = defaultdict(Differences)
        columns = [c for c in self._stored_columns(table.name) if c not in ("ticker", "lastupdated", *table.key)]
        dated = "lastupdated" in self._stored_columns(table.name)
        for batch in _batches(renames, RENAMES_PER_READ):
            pairs = [(c, symbol) for c in batch for symbol in dict.fromkeys(symbols(c))]
            params = {**self._pairs(pairs, None if dated else table), **_dates(batch)}
            daily_from = {
                (*_key(c.rename), symbol): self._windows[(symbol, *c.held(symbol))][0] for c, symbol in pairs
            } if table.quarter_earlier and not dated else {}
            count, first, last, partitions = self._query(reads_sql(table, backup), params)[0]
            if not count:
                continue
            params.update(_reads(first, last, partitions))
            for part in _batches(columns, COLUMNS_PER_READ):
                for o, n, d, symbol, name, wins, keys in self._query(
                    differing_sql(table, part, backup, dated), {**params, "columns": list(part)},
                ):
                    key = (_as_date(d), str(o), str(n))
                    differences = found[key]
                    rows = {(str(symbol), str(k), _as_date(day)) for k, day in keys}
                    if wins:
                        differences.outdated.update(k for _, k, _ in rows)
                        daily_first = daily_from.get((*key, str(symbol)), EPOCH)
                        differences.earlier.update(row for row in rows if row[2] < daily_first)
                    else:
                        differences.columns[str(name)].update(k for _, k, _ in rows)
                        differences.refused.update(rows)
        return found

    # writes

    def _ensure_tables(self) -> None:
        from sigmarail.database import _split_sql_statements

        path = Path(__file__).parent / "sql" / "operations" / "fundamentals_renames.sql"
        for statement in _split_sql_statements(path.read_text(encoding="utf-8")):
            self.client.command(statement)
        for table in self.tables:
            self.client.command(backup_ddl(table))

    def _stored_columns(self, name: str) -> List[str]:
        return [str(r[0]) for r in self._query(
            "SELECT name FROM system.columns WHERE database = currentDatabase() AND table = {t:String} "
            "AND default_kind NOT IN ('ALIAS', 'MATERIALIZED') ORDER BY position", {"t": name},
        )]

    def _table_columns(self, table: CoveredTable) -> List[str]:
        """The table's columns, once its backup is known to have them all."""
        if table.name not in self._columns:
            stored = self._stored_columns(table.name)
            missing = set(stored) - set(self._stored_columns(table.backup))
            if missing:
                raise RuntimeError(f"{table.backup} lacks {', '.join(sorted(missing))}: add them before moving rows")
            self._columns[table.name] = stored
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
            params = self._params(table, todo)
            columns = self._table_columns(table)
            self._back_up(table, columns, todo)
            for years in self._year_spans(table, params):
                self._command(fill_sql(table, columns, years), params)
            for keys, problem in (
                (self._missing(table, todo), "backed-up rows are not under the new symbol"),
                (self._changed(table, todo), "stored rows no longer equal their backup"),
                (self._changed(table, todo, new=True),
                 "the new symbol's rows differ from the backed-up ones, and are not shown to be sent after the rename "
                 "or may be another company's"),
            ):
                if keys:
                    raise RuntimeError(f"{table.name}: {problem}, so nothing was removed: " + ", ".join(
                        f"{old} -> {new} ({day}, {count} keys)" for (day, old, new), count in sorted(keys.items())
                    ))
            counts = {
                (_as_date(d), str(o), str(n)): (int(moved), int(superseded), int(left_out))
                for o, n, d, moved, superseded, left_out in self._query(
                    "SELECT ticker, new_ticker, rename_date, countIf(reason = 'moved'), "
                    f"countIf(reason = 'superseded'), countIf(reason = '{NOT_RESENT}') "
                    f"FROM {table.backup} WHERE {IN_BATCH} GROUP BY ticker, new_ticker, rename_date", params,
                )
            }
            rows = []
            for c in todo:
                r = c.rename
                moved, superseded, left_out = counts.get(_key(r), (0, 0, 0))
                by_rename[r].moved[table.name], by_rename[r].superseded[table.name] = moved, superseded
                if table.by_quarter:
                    by_rename[r].not_resent[table.name] = left_out
                rows.append([
                    table.name, r.date, r.old, r.new, moved, superseded, left_out,
                    by_rename[r].periods_agreed, r.actions_row(),
                ])
            self.client.insert(LOG_TABLE, rows, column_names=[
                "source_table", "rename_date", "old_ticker", "new_ticker",
                "rows_moved", "rows_superseded", "rows_not_resent", "periods_agreed", "actions_row",
            ])
            if counts:
                self._delete(table, params)
            logger.info(
                "%s: %d renames, %d keys moved, %d superseded, %d not sent again", table.name, len(todo),
                *(sum(c[i] for c in counts.values()) for i in range(3)),
            )

    def _back_up(self, table: CoveredTable, columns: Sequence[str], renames: Sequence[Candidate]) -> None:
        """Copy the renames' old rows to the backup, a few renames and years at a time."""
        for batch in _batches(renames, RENAMES_PER_READ):
            params = {**self._params(table, batch), **_dates(batch)}
            for years in _batches(self._query(years_sql(table), params), YEARS_PER_READ):
                partitions = {p for _, found in years for p in found}
                first, last = date(int(years[0][0]), 1, 1), date(int(years[-1][0]), 12, 31)
                self._command(backup_sql(table, columns), {**params, **_reads(first, last, partitions)})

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

    def _missing(self, table: CoveredTable, renames: Sequence[Candidate]) -> Dict[Tuple[date, str, str], int]:
        return self._keys_per_rename(missing_sql(table), self._params(table, renames))

    def _changed(
        self, table: CoveredTable, renames: Sequence[Candidate], new: bool = False,
    ) -> Dict[Tuple[date, str, str], int]:
        """Per rename, how many stored rows do not hold the backup's values.

        The rows are the old symbol's or, with ``new``, the new symbol's, where one the vendor
        sent after the rename may hold other values: it is the one to keep, unless another
        company may own it (``_shared``).

        The symbol's next holder can store rows on the same dates, so a key in the
        backup does not prove that the stored row is the one that was copied.
        """
        found = self._differences(
            table, renames, lambda c: (c.rename.new if new else c.rename.old,), backup=True,
        )
        counts = {
            key: len(set().union(*differences.columns.values(), () if new else differences.outdated))
            for key, differences in found.items()
        }
        if new:
            for key, shared in self._shared([c for c in renames if _key(c.rename) in found], found).items():
                counts[key] = max(counts[key], shared)
        return {key: count for key, count in counts.items() if count}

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
            fresh = FundamentalsResult(Rename(date=day, old=old, new=new), REFUSED, check)
            result = kept.setdefault((*key, check), fresh)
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
                changed, missing = self._changed(table, batch), self._missing(table, batch)
                differ = self._changed(table, batch, new=True)
                clear = []
                for c in batch:
                    key = _key(c.rename)
                    check = (
                        OLD_ROWS_HELD if key in unsure else OLD_ROWS_CHANGED if key in changed
                        else NEW_ROWS_MISSING if key in missing else NEW_ROWS_DIFFER if key in differ else None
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


def _named(result: FundamentalsResult) -> str:
    return f"{result.rename.date} {result.rename.old} -> {result.rename.new}"


def report(results: Sequence[FundamentalsResult], *, applied: bool, limit: int = 25) -> str:
    """The load report: totals by table, then the refused renames, up to ``limit`` for each reason unless unfinished."""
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
            + (f", {sum(r.not_resent.get(table.name, 0) for r in moving)} the vendor did not send again removed"
               if table.by_quarter else "")
        )
    for check, words in (
        (VALUES_DISAGREE, "some shared filing periods differ"),
        (NO_SHARED_PERIOD, "no filing period under both symbols"),
        (COMPANY_NOT_LISTED, "TICKERS does not show one company under the symbol it has now"),
        (OLD_SYMBOL_SHARED, "another company under the old symbol may own rows from before the rename"),
        (OLD_ROWS_UNEXPLAINED, "some of the old symbol's rows cannot be matched to a company"),
        (LATER_STEP_REFUSED, "a later rename of the same company cannot be applied to these rows"),
        (LATER_RENAME_APPLIED, "the new symbol's own later rename is already applied"),
        (ROWS_DIFFER, "the new symbol has other values in some rows, not shown to be sent after the rename"),
        (NEW_SYMBOL_SHARED, "rows under a later symbol have other values and may be another company's"),
        (STARTED_UNFINISHED, (
            "started before and not finished: the new symbol has some of its rows and the old symbol still has rows, "
            "and the rename no longer passes. A person decides whether to finish it or undo it from the backup"
        )),
        (BACKUP_OUTDATED, (
            "a stopped run backed up rows that have since changed or gone under the old symbol, so nothing more was "
            "written. A person decides which are right and makes the two equal, and the next run then finishes it"
        )),
        (OLD_ROWS_CHANGED, "applied before, and the old symbol's rows now differ from their backup"),
        (NEW_ROWS_MISSING, "applied before, and the new symbol no longer holds the rows"),
        (NEW_ROWS_DIFFER, (
            "applied before; the new symbol's rows now differ from the backup, and are not shown to be sent after "
            "the rename or may be another company's"
        )),
        (OLD_ROWS_HELD, "applied before, and the old symbol's rows may now be another company's"),
        (NOT_APPROVED, "not on the approved list"),
        (CHANGED_SINCE_APPROVAL, "the rows changed since the list was approved"),
        (WAITS_FOR_STEP, "another rename of the same company was left"),
    ):
        rows = [r for r in refused if r.check == check]
        lines.append(f"Refused, {words}: {len(rows)}")
        # A person decides on each unfinished one and each one ACTIONS doesn't list, so those are never cut short.
        shown = rows if check in UNFINISHED else rows[:limit] + [r for r in rows[limit:] if r.rename.permaticker]
        for r in shown:
            periods = f"{r.periods_agreed} of {r.periods_shared} periods agree, " if r.periods_shared else ""
            rows_differ = "".join(
                f", {count} in {table} {words}" for counts, words in (
                    (r.differing, "differ"), (r.shared, "may be another company's"),
                    (r.stale, "no longer equal the backup"),
                ) for table, count in counts.items()
            )
            lines.append(f"  {_named(r)}: {periods}{r.rows} rows stay{rows_differ}")
        if len(rows) > len(shown):
            lines.append(f"  and {len(rows) - len(shown)} more")
    # These are never cut short: a person decides on each one.
    for title, rows, words in (
        (f"Old copies with other values {'removed' if applied else 'to remove'}: "
         "the vendor sent the new symbol's row after the rename",
         [r for r in moving if r.outdated],
         lambda r: ", ".join(f"{count} in {table}" for table, count in r.outdated.items())),
        (f"Rows {'removed' if applied else 'to remove'}, not moved: the vendor sent their quarter again without them",
         [r for r in moving if any(r.not_resent.values())],
         lambda r: ", ".join(f"{count} in {table}" for table, count in r.not_resent.items() if count)),
        ("Rows dated before the company's first quarter or price in TICKERS, within the two years allowed before it",
         [r for r in moving if r.in_start_margin], lambda r: f"{r.in_start_margin} of {r.rows} rows"),
        ("Nothing to move, and the old symbol has rows that cannot be matched to a company",
         [r for r in results if r.status == NOTHING_TO_MOVE and r.unexplained], lambda r: f"{r.unexplained} rows"),
        ("Left because of the approved list", [r for r in results if r.left], lambda r: r.left),
    ):
        lines.append(f"{title}: {len(rows)}")
        lines += [f"  {_named(r)}: {words(r)}" for r in rows]
    unnamed = [r for r in results if r.status == NEEDS_NAMING]
    if unnamed:
        lines.append(
            f"Not moved, because ACTIONS doesn't list the rename and only TICKERS shows it: {len(unnamed)}. Check each "
            "one. To move it, write its list with sigmarail-fundamentals-renames --renames OLD:NEW --report FILE, then "
            "run the same --renames with --apply --approved FILE"
        )
        for r in unnamed:
            rows_of = [
                f"{words} {count} in {table}" for words, counts in (
                    ("move", r.moved), ("remove", r.superseded), ("remove, not sent again,", r.not_resent),
                ) for table, count in counts.items() if count
            ]
            lines.append(f"  {_named(r)}, permaticker {r.rename.permaticker}: would "
                         + (", ".join(rows_of) or "move no rows of its own"))
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args
    from sigmarail.database import get_client

    parser = argparse.ArgumentParser(
        description=(
            "Move renamed companies' stored fundamentals to the new symbol (ADR 0132). Read-only unless --apply. A "
            "rename that ACTIONS doesn't list is only reported, unless --renames names it."
        ),
        parents=[create_shared_parser()],
    )
    parser.add_argument(
        "--apply", action="store_true",
        help=(
            "Write: back up, move, log and remove, holding the daily update's lock (as sigmarail-price-renames "
            "does), after downloading the renamed companies' latest data. Needs --approved. The first apply that "
            "leaves nothing for a new approval and nothing unfinished also lets the daily load apply later renames"
        ),
    )
    parser.add_argument(
        "--approved", type=Path,
        help=(
            "The approved list: a file --report wrote. Only the renames it says would move, with the same rows and "
            "values in each table, are moved; every other one is printed and left"
        ),
    )
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--tickers", nargs="+", help="Only renames involving these symbols, and those linked to them")
    limit.add_argument("--renames", nargs="+", metavar="OLD:NEW", help=(
        "Only these renames, and no linked one. A rename that ACTIONS doesn't list moves only when it is named here"
    ))
    parser.add_argument("--report", type=Path, help="Also write every result as JSON lines to this file")
    parser.add_argument("--limit", type=int, default=25, help="Refused renames printed for each reason")
    args = parser.parse_args(argv)
    process_shared_args(args)

    try:
        only = named_pairs(args.renames)
    except NamedRenameError as error:
        print(f"No row was moved. {error}.", flush=True)
        return 2
    approved = None
    if args.apply and not args.approved:
        print("--apply needs the approved list: --approved FILE, a file --report wrote.", flush=True)
        return 2
    if args.approved:
        if args.report and args.report.resolve() == args.approved.resolve():
            print("--report would overwrite the approved list: give it another file.", flush=True)
            return 2
        try:
            approved = read_approved(args.approved)
        except ValueError as error:
            print(f"The approved list cannot be used: {error}.", flush=True)
            return 2
    lock = None
    client = get_client()
    tickers = {t.strip().upper() for v in (args.tickers or []) for t in v.split(",") if t.strip()}
    if args.apply:
        if (tickers or only) and not FundamentalsRenamer(client).backfilled():
            # The first apply is the one the owner has agreed to: the whole list, not a part of it.
            print("The first --apply covers every rename: run it without --tickers or --renames.", flush=True)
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
        results = renamer.run(tickers=tickers or None, approved=approved, only=only or None)
        left = sum(bool(r.left) for r in results)
        unfinished = len({_key(r.rename) for r in results if r.check in UNFINISHED})
        # The record lets the daily load move whatever passes its checks, so it waits for renames nobody
        # approved and for the ones a person has to finish or undo.
        if args.apply and not tickers and not only and not left and not unfinished:
            renamer.record_run(results)
        print(report(results, applied=args.apply, limit=args.limit), flush=True)
        if args.apply and left:
            print(
                f"Renames left: {left}. This run is not recorded as complete. To move them, write a new list "
                "with --report, have it approved, and run again with it.", flush=True,
            )
        if args.apply and unfinished:
            print(
                f"Renames not finished: {unfinished}. This run is not recorded as complete until a person has "
                "finished or undone them. The report above gives each reason.", flush=True,
            )
        if args.report:
            args.report.write_text("".join(json.dumps(r.summary()) + "\n" for r in results), encoding="utf-8")
        return 0
    except NamedRenameError as error:
        print(f"No row was moved. {error}.", flush=True)
        return 2
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
