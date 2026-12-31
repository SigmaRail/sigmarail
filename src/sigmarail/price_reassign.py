"""Move price rows stored under another company's ticker, from a reviewed list (ADR 0145).

A person lists runs: one ticker's rows between two dates, and the ticker of the
company they belong to. The stored rows decide each day (``plan_company``): a day
the owner lacks moves there unchanged, a day it already holds at the same prices is
a second copy and is removed, and any other day leaves the whole company as it is.
Rows nobody can identify take a placeholder name.

Three modes share one path. The report plans each company as if the earlier ones
had moved, and writes one JSON line per run. ``--apply --approved FILE`` checks the
stored rows against that file again and writes. ``--undo --approved FILE`` puts the
rows back. ``_Store`` is the only code that touches the tables; without ``apply`` it
changes its own copy of the rows and nothing else, so a report and an apply cannot
judge differently.

ClickHouse has no transaction over an insert and a delete, so every write is safe to
stop after: a row is copied to ``price_history_backup`` first and deleted last, only
while it still equals that copy and its new row has been read back.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import math
from collections import Counter, defaultdict
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, fields
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from sigmarail import ch_deletes
from sigmarail.price_renames import (
    BAR_COLUMNS,
    PRICE_TABLES,
    TABLE_LABELS,
    Bar,
    Listing,
    ReadOnlyClient,
    RenameTables,
    _as_date,
    approved_lines,
    daily_update_lock_path,
    ensure_tables,
    hold_daily_update_lock,
    month_chunks,
)

logger = logging.getLogger(__name__)

# Backup reasons (rule 2).
REASSIGNED = "reassigned"
SECOND_COPY = "second_copy"
UNIDENTIFIED = "unidentified"
REASONS = (REASSIGNED, SECOND_COPY, UNIDENTIFIED)
WRITTEN = (REASSIGNED, UNIDENTIFIED)  # the reasons that write a row under the new name

SAME_TOLERANCE = 1e-6  # one part in a million (rule 2)
RATIO_TOLERANCE = 1e-3  # 0.1% (rule 3)
COMPARED = ("open", "high", "low", "close", "closeunadj")
PLACEHOLDER = "UNKNOWN:"

# A report line's result.
MOVE = "move"
LEFT = "left"
EMPTY = "empty"
NEW_REPORT = "Write a new report with a new list date and have it approved."

TABLE_NAMES = {"sep": "stock prices", "sfp": "fund prices"}
RUN_COLUMNS = ("table", "ticker", "first_date", "last_date", "owner", "evidence", "confidence")

Bars = Dict[date, Bar]
Splits = Iterable[Tuple[date, Optional[float]]]


# --- values -------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """One listed run. ``owner`` is a placeholder name when nobody could be named."""

    table: str
    ticker: str
    first: date
    last: date
    owner: str
    evidence: str = ""
    confidence: str = ""
    added: bool = False  # the report found it; the list didn't name it (rule 4)

    @property
    def company(self) -> Tuple[str, str, str]:
        return self.table, self.ticker, self.owner

    def covers(self, day: date) -> bool:
        return self.first <= day <= self.last


@dataclass(frozen=True)
class Line:
    """One line of the approval file: a run, what happens to it, and the rows that was judged on."""

    table: str
    ticker: str
    owner: str
    first_date: str
    last_date: str
    list_date: str
    added: bool
    result: str
    why: str
    rows: int
    reassigned: int
    second_copy: int
    unidentified: int
    volume_differs: int
    closeadj_differs: int
    company_lines: int  # the company's lines that change rows; fewer in the file means some were declined
    rows_fingerprint: str
    owner_fingerprint: str
    evidence: str
    confidence: str

    def run(self) -> Run:
        return Run(self.table, self.ticker, date.fromisoformat(self.first_date), date.fromisoformat(self.last_date),
                   self.owner, self.evidence, self.confidence, self.added)


@dataclass(frozen=True)
class Backup:
    bar: Bar
    reason: str
    at: int  # Unix time of the copy


@dataclass
class Outcome:
    """What an apply or an undo did for one company (or one line of it, for an undo)."""

    run: Run
    left: str = ""
    written: int = 0
    removed: int = 0
    sent_again: List[date] = field(default_factory=list)
    kept: List[date] = field(default_factory=list)


@dataclass
class Plan:
    runs: List[Run] = field(default_factory=list)
    results: Dict[date, str] = field(default_factory=dict)
    left: str = ""


def same(a: float, b: float) -> bool:
    return a == b or abs(a - b) <= SAME_TOLERANCE * max(abs(a), abs(b))


def same_prices(a: Bar, b: Bar) -> bool:
    return all(same(getattr(a, c), getattr(b, c)) for c in COMPARED)


def _row_text(bar: Bar) -> str:
    return "|".join([bar.date.isoformat(), *(repr(float(getattr(bar, c))) for c in BAR_COLUMNS), str(bar.lastupdated)])


def identical(a: Optional[Bar], b: Optional[Bar]) -> bool:
    """The same stored row: every value and its stamp. (Text, because an unknown value is NaN.)"""
    return a is not None and b is not None and _row_text(a) == _row_text(b)


def fingerprint(rows: Mapping[date, Bar]) -> str:
    text = "\n".join(_row_text(rows[day]) for day in sorted(rows))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def within(rows: Mapping[date, Bar], run: Run) -> Bars:
    return {day: bar for day, bar in rows.items() if run.covers(day)}


def _days(days: Iterable[date]) -> str:
    """How many days, and which."""
    days = sorted(days)
    if len(days) == 1:
        return f"1 day ({days[0]})"
    return f"{len(days)} days ({days[0]} to {days[-1]})"


# --- the list of runs ---------------------------------------------------------


def read_runs(path: Path) -> List[Run]:
    """The reviewed list. Raises ValueError, naming the line, unless all of it can be used."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = [c for c in RUN_COLUMNS if c not in (reader.fieldnames or ())]
            if missing:
                raise ValueError(f"{path} has no column named {', '.join(missing)}")
            runs = [_read_run(path, reader.line_num, row) for row in reader]
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise ValueError(f"{path} cannot be read: {error}") from error
    if not runs:
        raise ValueError(f"{path} lists no run")
    by_ticker: Dict[Tuple[str, str], List[Run]] = defaultdict(list)
    for run in runs:
        for other in by_ticker[run.table, run.ticker]:
            if run.first <= other.last and other.first <= run.last:
                raise ValueError(f"{path} lists {run.ticker} twice on {max(run.first, other.first)}")
        by_ticker[run.table, run.ticker].append(run)
    return runs


def _read_run(path: Path, number: int, row: Mapping[str, Any]) -> Run:
    text = {c: (row.get(c) or "").strip() for c in RUN_COLUMNS}
    table, ticker, owner = text["table"].lower(), text["ticker"].upper(), text["owner"].upper()
    problem = ""
    try:
        first, last = date.fromisoformat(text["first_date"]), date.fromisoformat(text["last_date"])
    except ValueError:
        raise ValueError(f"{path}, line {number}, has a date that is not written as YYYY-MM-DD") from None
    if table not in PRICE_TABLES:
        problem = f"names the table {text['table'] or 'nothing'}; it must be sep or sfp"
    elif not ticker:
        problem = "names no ticker"
    elif first > last:
        problem = "ends before it starts"
    elif owner == ticker:
        problem = "names the ticker itself as the owner"
    elif owner.startswith(PLACEHOLDER):
        problem = "names a placeholder as the owner; leave the owner blank when nobody is known"
    elif not owner and ticker.startswith(PLACEHOLDER):
        problem = "names no owner for rows that already have a placeholder name"
    if problem:
        raise ValueError(f"{path}, line {number}, {problem}")
    owner = owner or f"{PLACEHOLDER}{table.upper()}:{ticker}:{first.isoformat()}"
    return Run(table, ticker, first, last, owner, text["evidence"], text["confidence"])


def read_approved(path: Path) -> List[Line]:
    """Every line of the approved file, in file order. Raises ValueError unless all of it can be used.

    Lines that change nothing stay in: their runs still say which rows are another company's.
    """
    names = {f.name for f in fields(Line)}

    def parse(raw: Mapping[str, Any]) -> Line:
        if set(raw) != names:
            raise KeyError("other fields")
        line = Line(**raw)
        if line.table not in PRICE_TABLES or line.result not in (MOVE, LEFT, EMPTY):
            raise ValueError("unknown table or result")
        date.fromisoformat(line.list_date)
        line.run()
        return line

    lines = approved_lines(path, parse)
    if not any(line.result == MOVE for line in lines):
        raise ValueError(f"{path} lists no run to change")
    seen = Counter((line.run().company, line.first_date) for line in lines)
    for (company, first), count in seen.items():
        if count > 1:
            raise ValueError(f"{path} lists {company[1]} from {first} twice")
    if len({line.list_date for line in lines}) > 1:
        raise ValueError(f"{path} mixes lists of different dates")
    return lines


# --- planning (pure) ------------------------------------------------------------


def plan_company(
    listed: Sequence[Run],
    held: Mapping[date, Bar],
    owned: Mapping[date, Bar],
    *,
    owner_listings: Sequence[Listing] = (),
    holder_listings: Sequence[Listing] = (),
    rivals: Optional[Mapping[str, Sequence[Listing]]] = None,
    claimed: Sequence[Run] = (),
    splits: Splits = (),
) -> Plan:
    """What happens to each day of one company (rules 2 to 4), without touching any table.

    ``held`` are the rows under the ticker and ``owned`` the ones under its owner.
    ``claimed`` are every company's listed runs of this ticker, and ``rivals`` the
    listed dates of those other companies.
    """
    run = listed[0]
    named = not run.owner.startswith(PLACEHOLDER)
    rows = {day: bar for r in listed for day, bar in within(held, r).items()}
    plan = Plan([r for r in listed if within(held, r)])
    if not rows:
        return plan
    if any(listing.first is None for listing in holder_listings):
        plan.left = (
            f"The ticker list has no first price date for today's {run.ticker}, so {_days(rows)} could be its own. "
            "Leave these rows until the ticker list has that date."
        )
        return plan
    present = [day for day in rows if any(listing.covers(day) for listing in holder_listings)]
    if present:
        plan.left = (
            f"The ticker list gives {run.ticker} to the company that holds it now on {_days(present)}. "
            "Correct the run's dates in the list."
        )
        return plan
    if named:
        added, plan.left = _added(run, held, owner_listings, holder_listings, rivals or {}, [*listed, *claimed])
        plan.runs += added
        rows.update((day, bar) for r in added for day, bar in within(held, r).items())
    different = []
    for day, bar in rows.items():
        if day not in owned:
            plan.results[day] = REASSIGNED if named else UNIDENTIFIED
        elif named and same_prices(bar, owned[day]):
            plan.results[day] = SECOND_COPY
        else:
            different.append(day)
    if different:
        plan.left = (
            f"{run.owner} already has different prices on {_days(different)}. "
            "Find out which prices are right before listing it again."
        )
    if named and not plan.left:
        moves = {day: rows[day] for day, reason in plan.results.items() if reason == REASSIGNED}
        plan.left = _price_problem(run, moves, owned, splits)
    return plan


def _added(
    run: Run, held: Mapping[date, Bar], owner_listings: Sequence[Listing], holder_listings: Sequence[Listing],
    rivals: Mapping[str, Sequence[Listing]], claimed: Sequence[Run],
) -> Tuple[List[Run], str]:
    """The owner's other rows under the ticker, one run per unbroken stretch, and why they can't be told."""
    if not any(listing.first for listing in owner_listings):
        return [], (
            f"The ticker list has no first price date for {run.owner}, so its other rows under {run.ticker} "
            "cannot be found. Check the owner's ticker."
        )
    owners = [d for d in held if any(o.covers(d) for o in owner_listings) and not any(c.covers(d) for c in claimed)]
    mine = {d for d in owners if not any(h.covers(d) for h in holder_listings)}
    for rival, listings in rivals.items():
        shared = [d for d in mine if any(listing.covers(d) for listing in listings)]
        if shared:
            return [], (
                f"The rows on {_days(shared)} could belong to {run.owner} or to {rival}. "
                "Name the owner of those days in the list."
            )
    stretches: List[List[date]] = []
    unbroken = False
    for day in sorted(held):
        if day in mine:
            if not unbroken:
                stretches.append([])
            stretches[-1].append(day)
        unbroken = day in mine
    return [Run(run.table, run.ticker, s[0], s[-1], run.owner, run.evidence, run.confidence, True)
            for s in stretches], ""


def _known(*values: float) -> bool:
    return all(math.isfinite(v) and v > 0 for v in values)


def _price_problem(run: Run, moves: Mapping[date, Bar], owned: Mapping[date, Bar], splits: Splits) -> str:
    """Why the rows would not fit the owner's prices as they are (rule 3); empty when they do."""
    if not moves:
        return ""
    unknown = [day for day, bar in moves.items() if not _known(bar.close, bar.closeadj, bar.closeunadj)]
    if unknown:
        return f"A closing price is missing on {_days(unknown)}, so the prices cannot be checked. Leave these rows."
    end = max([*moves, *owned])
    later = sorted({(day, value) for day, value in splits if min(moves) < day <= end}, key=lambda s: s[0])
    unusable = [day for day, value in later if value is None or not _known(value)]
    if unusable:
        return f"The split on {unusable[0]} has no ratio, so the prices cannot be checked. Leave these rows."
    off = {}
    for day, bar in moves.items():
        expected = 1.0
        for split_day, value in later:
            if split_day > day:
                expected /= value
        ratio = bar.close / bar.closeunadj
        if abs(ratio / expected - 1) > RATIO_TOLERANCE:
            off[day] = (ratio, expected)
    if off:
        ratio, expected = off[min(off)]
        return (
            f"The adjusted close is {ratio:.6g} times the unadjusted close on {min(off)}, and the recorded splits "
            f"give {expected:.6g}. This differs on {_days(off)}. Find the missing or wrong split first."
        )
    last = max(moves)
    following = [day for day in owned if day > last]
    expected, where = 1.0, f"{run.owner} has no later row, so it should be 1"
    if following:
        after = owned[min(following)]
        if not _known(after.close, after.closeadj):
            return (
                f"A closing price of {run.owner} is missing on {after.date}, so the dividend adjustment cannot be "
                "checked. Leave these rows."
            )
        expected = after.closeadj / after.close
        where = f"it is {expected:.6g} on {run.owner}'s next row ({after.date})"
    ratio = moves[last].closeadj / moves[last].close
    if abs(ratio / expected - 1) > RATIO_TOLERANCE:
        return (
            f"The dividend adjustment is {ratio:.6g} on {last}, and {where}. The rows may carry another company's "
            "dividends. Leave these rows."
        )
    return ""


# --- the tables -----------------------------------------------------------------


class _Store:
    """The price rows and their backups. Without ``apply``, writes change only the copy held here."""

    def __init__(self, client: Any, *, apply: bool, tables: RenameTables, settings: Optional[Mapping[str, Any]] = None):
        self.client = client if apply else ReadOnlyClient(client)
        self.apply = apply
        self.tables = tables
        self.settings = dict(settings or {})
        self._rows: Dict[Tuple[str, str], Bars] = {}
        self._backups: Dict[Tuple[str, str, str, date], Dict[date, Backup]] = {}
        self._has_backup = apply or bool(self.query(f"EXISTS TABLE {tables.backup}", {})[0][0])

    def query(self, sql: str, parameters: Mapping[str, Any]) -> Sequence[Sequence[Any]]:
        # One ticker at a time, and a key never spans two monthly partitions, so FINAL can merge each alone.
        settings = {**self.settings, "do_not_merge_across_partitions_select_final": 1}
        return self.client.query(sql, parameters=dict(parameters), settings=settings).result_rows

    # reads

    def rows(self, table: str, ticker: str) -> Bars:
        """The stored rows of one ticker by date. ``lastupdated`` is a Unix time, exact across a clock change."""
        key = table, ticker
        if key not in self._rows:
            self._rows[key] = {
                _as_date(r[0]): _bar(r) for r in self.query(
                    f"SELECT date, {', '.join(BAR_COLUMNS)}, toUnixTimestamp(lastupdated) "
                    f"FROM {self.tables.price(table)} FINAL WHERE ticker = {{t:String}} ORDER BY date",
                    {"t": ticker},
                )
            }
        return self._rows[key]

    def backups(self, run: Run, list_date: date) -> Dict[date, Backup]:
        """The rows this list copied for the company, each with its first reason."""
        key = (*run.company, list_date)
        if key not in self._backups:
            found: Dict[date, Backup] = {}
            for r in self._backup_rows(
                "ticker = {o:String} AND new_ticker = {n:String} AND rename_date = {d:Date} "
                "AND reason IN {reasons:Array(String)}",
                {"s": run.table, "o": run.ticker, "n": run.owner, "d": list_date, "reasons": list(REASONS)},
            ):
                found.setdefault(_as_date(r[0]), Backup(_bar(r), str(r[9]), int(r[10])))
            self._backups[key] = found
        return self._backups[key]

    def moves_from(self, table: str, ticker: str) -> Dict[date, List[Tuple[Backup, str]]]:
        """Every row ever moved or removed from under ``ticker``, by any command, with where it went."""
        found: Dict[date, List[Tuple[Backup, str]]] = defaultdict(list)
        for r in self._backup_rows("ticker = {o:String}", {"s": table, "o": ticker}):
            found[_as_date(r[0])].append((Backup(_bar(r), str(r[9]), int(r[10])), str(r[11])))
        return found

    def _backup_rows(self, where: str, parameters: Mapping[str, Any]) -> Sequence[Sequence[Any]]:
        if not self._has_backup:
            return []
        return self.query(
            f"SELECT date, {', '.join(BAR_COLUMNS)}, toUnixTimestamp(lastupdated), reason, "
            f"toUnixTimestamp(backed_up_at), new_ticker FROM {self.tables.backup} "
            f"WHERE source_table = {{s:String}} AND {where} ORDER BY date, backed_up_at",
            parameters,
        )

    def relied_on(self, run: Run, since: int) -> Set[date]:
        """Days on which a copy under another ticker was removed because the owner holds this row."""
        if not self._has_backup:
            return set()
        copies = (
            f"FROM {self.tables.backup} WHERE source_table = {{s:String}} AND new_ticker = {{n:String}} "
            "AND ticker != {o:String} AND reason IN ('second_copy', 'superseded') "
            "AND backed_up_at >= toDateTime({since:UInt32})"
        )
        return {
            _as_date(r[0]) for r in self.query(
                f"SELECT DISTINCT date {copies} AND (ticker, date) NOT IN (SELECT toString(ticker), date "
                f"FROM {self.tables.price(run.table)} WHERE ticker IN (SELECT ticker {copies}))",
                {"s": run.table, "n": run.owner, "o": run.ticker, "since": since},
            )
        }

    def listings(self, tickers: Iterable[str]) -> Dict[Tuple[str, str], List[Listing]]:
        """The ticker list's rows of these tickers, by price table and ticker."""
        labels = {label: table for table, names in TABLE_LABELS.items() for label in names}
        found: Dict[Tuple[str, str], List[Listing]] = defaultdict(list)
        for label, ticker, permaticker, first, last in self.query(
            f"SELECT `table`, ticker, toString(permaticker), firstpricedate, lastpricedate FROM {self.tables.tickers} "
            "FINAL WHERE `table` IN {labels:Array(String)} AND ticker IN {t:Array(String)}",
            {"labels": list(labels), "t": sorted(tickers)},
        ):
            found[labels[str(label)], str(ticker)].append(
                Listing(str(ticker), str(permaticker), _as_date(first), _as_date(last)))
        return found

    def splits(self, tickers: Iterable[str]) -> Dict[str, List[Tuple[date, Optional[float]]]]:
        found: Dict[str, List[Tuple[date, Optional[float]]]] = defaultdict(list)
        for ticker, day, value in self.query(
            f"SELECT DISTINCT ticker, date, value FROM {self.tables.actions} FINAL "
            "WHERE action = 'split' AND ticker IN {t:Array(String)}", {"t": sorted(tickers)},
        ):
            found[str(ticker)].append((_as_date(day), None if value is None else float(value)))
        return found

    def renamed_on(self, day: date) -> Set[Tuple[str, str]]:
        """The (old, new) pairs ACTIONS renames on one date."""
        return {
            (str(old), str(new)) for old, new in self.query(
                f"SELECT DISTINCT contraticker, ticker FROM {self.tables.actions} FINAL "
                "WHERE action = 'tickerchangefrom' AND date = {d:Date}", {"d": day},
            )
        }

    # writes

    def prepare(self) -> None:
        """Create the backup table, and let an earlier run's deletes finish before anything is read."""
        ensure_tables(self.client, self.tables)
        for table in PRICE_TABLES:
            ch_deletes.wait_for_all_deletes(self.query, self.tables.price(table))

    def back_up(self, run: Run, list_date: date, rows: Mapping[date, Bar], reasons: Mapping[date, str]) -> None:
        if not rows:
            return
        if not self.apply:
            self.backups(run, list_date).update({d: Backup(bar, reasons[d], 0) for d, bar in rows.items()})
            return
        self._insert(
            self.tables.backup,
            [[run.table, run.ticker, *_values(bar), run.owner, list_date, reasons[d]] for d, bar in rows.items()],
            ["source_table", "ticker", *_COLUMNS, "new_ticker", "rename_date", "reason"], day_at=2,
        )
        self._backups.pop((*run.company, list_date), None)

    def write(self, table: str, ticker: str, rows: Mapping[date, Bar]) -> None:
        if not rows:
            return
        if not self.apply:
            self.rows(table, ticker).update(rows)
            return
        self._insert(self.tables.price(table), [[ticker, *_values(bar)] for bar in rows.values()],
                     ["ticker", *_COLUMNS], day_at=1)
        self._rows.pop((table, ticker), None)

    def _insert(self, name: str, rows: List[List[Any]], columns: List[str], day_at: int) -> None:
        for chunk in month_chunks(rows, lambda row: row[day_at]):
            self.client.insert(name, chunk, column_names=columns)

    def delete(self, table: str, ticker: str, days: Set[date]) -> None:
        """Remove these days, and no other stored day, and wait until they are gone."""
        if not days:
            return
        stored = self.rows(table, ticker)
        if not self.apply:
            for day in days:
                del stored[day]
            return
        ranges = ch_deletes.date_ranges(days, set(stored) - days)
        for statement in ch_deletes.range_statements([(ticker, ranges)]):
            where, parameters = ch_deletes.where_ranges(statement)
            ch_deletes.delete_and_wait(
                self.client, self.query, self.tables.price(table), where, parameters,
                rerun_hint="then run the same command again with the same file",
            )
        self._rows.pop((table, ticker), None)


_COLUMNS = ["date", *BAR_COLUMNS, "lastupdated"]


def _values(bar: Bar) -> List[Any]:
    return [getattr(bar, c) for c in _COLUMNS]


def _bar(row: Sequence[Any]) -> Bar:
    return Bar(_as_date(row[0]), *(math.nan if v is None else float(v) for v in row[1:8]), int(row[8]))


# --- the command ----------------------------------------------------------------


class ListDateTaken(ValueError):
    """ACTIONS renames a listed pair on the list's date (rule 6)."""


class PriceReassigner:
    """Report, apply or undo one list."""

    def __init__(
        self, client: Any, *, apply: bool = False, tables: RenameTables = RenameTables(),
        settings: Optional[Mapping[str, Any]] = None,
    ):
        self.store = _Store(client, apply=apply, tables=tables, settings=settings)
        self._listings: Dict[Tuple[str, str], List[Listing]] = {}
        self._splits: Dict[str, List[Tuple[date, Optional[float]]]] = {}

    def _start(self, runs: Sequence[Run], list_date: date) -> None:
        taken = self.store.renamed_on(list_date) & {(r.ticker, r.owner) for r in runs}
        if taken:
            old, new = min(taken)
            raise ListDateTaken(
                f"{old} was itself renamed to {new} on {list_date}, and the rename's backup rows could not be told "
                "from this list's. Give the list another date"
            )
        tickers = {t for r in runs for t in (r.ticker, r.owner)}
        self._listings, self._splits = self.store.listings(tickers), self.store.splits(tickers)

    def _plan(self, listed: Sequence[Run], runs: Sequence[Run], held: Bars, owned: Bars) -> Plan:
        run = listed[0]

        def own(ticker: str) -> List[Listing]:
            """A company's listed dates, from the other table's list where its own has none."""
            tables = (run.table, *PRICE_TABLES)
            return next((self._listings[t, ticker] for t in tables if (t, ticker) in self._listings), [])

        # Today's holder of the ticker may be a fund where the misfiled rows are a stock's, or the reverse.
        holder = [listing for table in PRICE_TABLES for listing in self._listings.get((table, run.ticker), [])]
        others = [r for r in runs if (r.table, r.ticker) == (run.table, run.ticker) and r.owner != run.owner]
        return plan_company(
            listed, held, owned,
            owner_listings=own(run.owner),
            holder_listings=holder,
            rivals={r.owner: own(r.owner) for r in others},
            claimed=others,
            splits=[*self._splits.get(run.ticker, []), *self._splits.get(run.owner, [])],
        )

    # report

    def report(self, runs: Sequence[Run], list_date: date) -> List[Line]:
        """One line per run, each judged as if the companies before it had moved."""
        self._start(runs, list_date)
        lines: List[Line] = []
        for listed in _companies(runs):
            run = listed[0]
            held, owned = self.store.rows(run.table, run.ticker), self.store.rows(run.table, run.owner)
            plan = self._plan(listed, runs, held, owned)
            shown = [*plan.runs, *(r for r in listed if r not in plan.runs)]
            lines += [_line(r, plan, held, owned, list_date) for r in shown]
            if not plan.left:
                self._move(run, held, plan.results)
        return lines

    def _move(self, run: Run, held: Bars, results: Mapping[date, str]) -> None:
        self.store.write(run.table, run.owner, {d: held[d] for d, reason in results.items() if reason in WRITTEN})
        self.store.delete(run.table, run.ticker, set(results))

    # apply

    def carry_out(self, lines: Sequence[Line]) -> List[Outcome]:
        """Move every approved company whose rows are still the approved ones, or finish it after a stop."""
        list_date = date.fromisoformat(lines[0].list_date)
        if self.store.apply:
            self.store.prepare()
        runs = [line.run() for line in lines]
        self._start(runs, list_date)
        companies: Dict[Tuple[str, str, str], List[Line]] = {}
        for line in (x for x in lines if x.result == MOVE):
            companies.setdefault(line.run().company, []).append(line)
        groups = list(companies.values())
        return [
            self._carry_out(group, runs, list_date, [later[0].run() for later in groups[place + 1:]])
            for place, group in enumerate(groups)
        ]

    def _carry_out(self, lines: Sequence[Line], runs: Sequence[Run], list_date: date, later: Sequence[Run]) -> Outcome:
        run, store = lines[0].run(), self.store
        outcome = Outcome(run)
        if len(lines) != lines[0].company_lines:
            outcome.left = (
                f"{lines[0].company_lines - len(lines)} of its {lines[0].company_lines} lines were taken out of the "
                "approved file, and a company moves whole or not at all."
            )
            return outcome
        held = self._held(run, later, list_date)
        saved = store.backups(run, list_date)
        before: Bars = {}
        for line in lines:
            rows = self._approved_rows(line, held, saved)
            if rows is None:
                outcome.left = (
                    f"The rows from {line.first_date} to {line.last_date} are not the approved ones any more. "
                    f"{NEW_REPORT}"
                )
                return outcome
            before.update(rows)
        if self._must_judge(run, before, held, saved):
            reasons, outcome.left = self._judge_again(lines, runs, before, held, saved)
            if outcome.left:
                if saved:
                    outcome.left += " Undo this file first, in case part of it is still applied."
                return outcome
            store.back_up(run, list_date, {d: before[d] for d in before.keys() - saved.keys()}, reasons)
            saved = store.backups(run, list_date)
        self._finish(outcome, before.keys(), saved, run, later, list_date)
        return outcome

    def _must_judge(self, run: Run, before: Bars, held: Bars, saved: Mapping[date, Backup]) -> bool:
        """Whether rows are still to be written, or nothing has moved: a first apply, a stop or an undo.

        New rows are all written before an old one is deleted, so once they are there only deletes are left.
        """
        if before.keys() - saved.keys():
            return True
        written = {d: saved[d] for d in before if saved[d].reason in WRITTEN}
        if not written:
            return before.keys() <= held.keys()
        owned = self.store.rows(run.table, run.owner)
        absent = {d: copy for d, copy in written.items() if d not in owned}
        return bool(absent.keys() - self._moved_on(run, absent))

    def _held(self, run: Run, later: Sequence[Run], list_date: date) -> Bars:
        """The ticker's rows, without the ones a later company of the same list has moved there."""
        held = dict(self.store.rows(run.table, run.ticker))
        for other in later:
            if (other.table, other.owner) == (run.table, run.ticker):
                for day, copy in self.store.backups(other, list_date).items():
                    if copy.reason in WRITTEN and identical(held.get(day), copy.bar):
                        del held[day]
        return held

    @staticmethod
    def _approved_rows(line: Line, held: Bars, saved: Mapping[date, Backup]) -> Optional[Bars]:
        """The line's rows as they were approved, from the backup and what is still stored; None if they differ."""
        run = line.run()
        copied = within({day: copy.bar for day, copy in saved.items()}, run)
        for rows in (copied, {**within(held, run), **copied}):
            if fingerprint(rows) == line.rows_fingerprint:
                return rows
        return None

    def _judge_again(
        self, lines: Sequence[Line], runs: Sequence[Run], before: Bars, held: Bars, saved: Mapping[date, Backup],
    ) -> Tuple[Dict[date, str], str]:
        """Each day's reason, judged on the rows as they are stored now, or why the company is left."""
        run = lines[0].run()
        changed = [d for d, bar in before.items() if not identical(held.get(d), bar)]
        if changed:
            return {}, f"The rows under {run.ticker} on {_days(changed)} are not the approved ones any more. {NEW_REPORT}"
        owned = {
            day: bar for day, bar in self.store.rows(run.table, run.owner).items()
            if not (day in saved and saved[day].reason in WRITTEN and identical(bar, saved[day].bar))
        }
        for line in lines:
            days = within(before, line.run())
            if fingerprint({d: owned[d] for d in days if d in owned}) != line.owner_fingerprint:
                return {}, (
                    f"The rows of {run.owner} from {line.first_date} to {line.last_date} are not the ones the approval "
                    f"was given on. An earlier line of the file may have been left. {NEW_REPORT}"
                )
        listed = [line.run() for line in lines if not line.added]
        plan = self._plan(listed, [r for r in runs if not r.added], {**held, **before}, owned)
        if plan.left:
            return {}, plan.left
        if plan.results.keys() != before.keys():
            return {}, (
                f"{_days(plan.results.keys() ^ before.keys())} under {run.ticker} would now be judged differently from "
                f"the approved report. {NEW_REPORT}"
            )
        other = [d for d, copy in saved.items() if d in plan.results and copy.reason != plan.results[d]]
        if other:
            return {}, (
                f"This list date already has a backup with another result for {_days(other)}. {NEW_REPORT}"
            )
        return plan.results, ""

    def _finish(
        self, outcome: Outcome, days: Iterable[date], saved: Mapping[date, Backup], run: Run, later: Sequence[Run],
        list_date: date,
    ) -> None:
        """Write the missing new rows from the backup, then remove the old ones that have one."""
        store = self.store
        held, owned = self._held(run, later, list_date), store.rows(run.table, run.owner)
        stored = [d for d in sorted(days) if d in held]
        intact = [d for d in stored if identical(held[d], saved[d].bar)]
        outcome.sent_again = [d for d in stored if d not in set(intact)]
        absent = [d for d in intact if saved[d].reason in WRITTEN and d not in owned]
        gone_on = self._moved_on(run, {d: saved[d] for d in absent})
        missing = {d: saved[d].bar for d in absent if d not in gone_on}
        store.write(run.table, run.owner, missing)
        owned = store.rows(run.table, run.owner)
        done = {
            d for d in intact if d in gone_on
            or (identical(owned.get(d), saved[d].bar) if saved[d].reason in WRITTEN
                else d in owned and same_prices(owned[d], saved[d].bar))
        }
        store.delete(run.table, run.ticker, done)
        outcome.written, outcome.removed = len(missing), len(done)
        outcome.kept = [d for d in intact if d not in done]

    def _moved_on(self, run: Run, copies: Mapping[date, Backup]) -> Set[date]:
        """Days whose row under the owner a later list, or a rename, has since moved to another name."""
        if not copies:
            return set()

        def reached(ticker: str, day: date, copy: Backup, seen: Set[str]) -> bool:
            for step, target in self.store.moves_from(run.table, ticker).get(day, []):
                if step.at < copy.at or target in seen or not same(step.bar.closeunadj, copy.bar.closeunadj):
                    continue
                there = self.store.rows(run.table, target).get(day)
                if there is not None and same(there.closeunadj, copy.bar.closeunadj):
                    return True
                if reached(target, day, step, seen | {target}):
                    return True
            return False

        first = self.store.moves_from(run.table, run.owner)
        return {d for d, copy in copies.items() if d in first and reached(run.owner, d, copy, {run.ticker, run.owner})}

    # undo

    def undo(self, lines: Sequence[Line]) -> List[Outcome]:
        """Put back the rows each line moved or removed, the last line first."""
        list_date = date.fromisoformat(lines[0].list_date)
        self.store.prepare()
        return [self._undo(line, list_date) for line in reversed(lines) if line.result == MOVE]

    def _undo(self, line: Line, list_date: date) -> Outcome:
        run, store = line.run(), self.store
        outcome = Outcome(run)
        saved = {d: copy for d, copy in store.backups(run, list_date).items() if run.covers(d)}
        if not saved:
            return outcome
        held = store.rows(run.table, run.ticker)
        if self._approved_rows(line, held, saved) is None:
            outcome.left = "The saved rows are not the ones in this file. Use the file the rows were moved with."
            return outcome
        owned = store.rows(run.table, run.owner)
        written = {d for d, copy in saved.items() if copy.reason in WRITTEN}
        changed = {
            d for d, copy in saved.items()
            if (d in held and not identical(held[d], copy.bar))
            or (d in written and d in owned and not identical(owned[d], copy.bar))
        }
        gone_on = self._moved_on(run, {d: saved[d] for d in written if d not in owned and d not in held})
        relied = store.relied_on(run, min(copy.at for copy in saved.values())) & written & owned.keys()
        if gone_on or relied:
            outcome.left = (
                f"A later line or list changed rows that depend on {_days(gone_on | relied)}. Undo that one first."
            )
            return outcome
        ready = saved.keys() - changed
        missing = {d: saved[d].bar for d in ready if d not in held}
        store.write(run.table, run.ticker, missing)
        held = store.rows(run.table, run.ticker)
        done = {d for d in ready & written if d in owned and identical(held.get(d), saved[d].bar)}
        store.delete(run.table, run.owner, done)
        outcome.written, outcome.removed, outcome.kept = len(missing), len(done), sorted(changed)
        return outcome


def _companies(runs: Sequence[Run]) -> List[List[Run]]:
    """The runs of each company together, in the order the list first names it."""
    found: Dict[Tuple[str, str, str], List[Run]] = {}
    for run in runs:
        found.setdefault(run.company, []).append(run)
    return list(found.values())


def _line(run: Run, plan: Plan, held: Bars, owned: Bars, list_date: date) -> Line:
    rows = within(held, run)
    theirs = {d: owned[d] for d in rows if d in owned}
    counts = Counter(plan.results[d] for d in rows if d in plan.results)
    copies = [d for d in rows if plan.results.get(d) == SECOND_COPY]
    return Line(
        table=run.table, ticker=run.ticker, owner=run.owner,
        first_date=run.first.isoformat(), last_date=run.last.isoformat(), list_date=list_date.isoformat(),
        added=run.added,
        result=EMPTY if not rows else LEFT if plan.left else MOVE,
        why=plan.left if rows else "No rows are stored on these days.",
        rows=len(rows),
        reassigned=counts[REASSIGNED], second_copy=counts[SECOND_COPY], unidentified=counts[UNIDENTIFIED],
        volume_differs=sum(not same(rows[d].volume, owned[d].volume) for d in copies),
        closeadj_differs=sum(not same(rows[d].closeadj, owned[d].closeadj) for d in copies),
        company_lines=len(plan.runs),
        rows_fingerprint=fingerprint(rows), owner_fingerprint=fingerprint(theirs),
        evidence=run.evidence, confidence=run.confidence,
    )


# --- what a person reads ----------------------------------------------------------


def _count(number: int, noun: str = "row") -> str:
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def _name(run: Run) -> str:
    return f"{run.ticker} to {run.owner} ({TABLE_NAMES[run.table]}, {run.first} to {run.last})"


def report_text(lines: Sequence[Line]) -> str:
    moving = [line for line in lines if line.result == MOVE]
    added = [line for line in moving if line.added]
    out = [
        "Nothing was changed. This is what applying the list would do.",
        f"{_count(sum(x.reassigned for x in moving))} would move to the owner's ticker, unchanged.",
        f"{_count(sum(x.second_copy for x in moving))} would be removed, because the owner already has the same "
        "prices.",
        f"{_count(sum(x.unidentified for x in moving))} would take a placeholder name, because no owner is known.",
        f"{_count(sum(x.rows for x in added))} of these were not in your list. They are marked as added.",
        f"Runs that would change: {len(moving)}.",
    ]
    for x in moving:
        parts = [f"{_count(n)} {what}" for n, what in (
            (x.reassigned, "moved"), (x.second_copy, "removed as second copies"), (x.unidentified, "renamed")) if n]
        out.append(f"  {_name(x.run())}{' [added]' if x.added else ''}: {', '.join(parts)}.")
        if x.volume_differs or x.closeadj_differs:
            out.append(
                f"    Among the second copies, the volume differs on {_count(x.volume_differs, 'day')} and the "
                f"dividend-adjusted close on {_count(x.closeadj_differs, 'day')}. The backup keeps those values."
            )
    rest = [line for line in lines if line.result != MOVE]
    out.append(f"Runs that would be left as they are: {len(rest)}.")
    out += [f"  {_name(x.run())}{' [added]' if x.added else ''}, {_count(x.rows)}: {x.why}" for x in rest]
    return "\n".join(out)


def outcome_text(outcomes: Sequence[Outcome], *, mode: str) -> str:
    """The result of an apply, a check without writes, or an undo (``mode``)."""
    undo = mode == "undo"
    out = [{
        "apply": "The approved list was applied.",
        "check": "Nothing was changed. This is what applying the approved file would do now.",
        "undo": "The approved list was undone.",
    }[mode]]
    written, removed = sum(o.written for o in outcomes), sum(o.removed for o in outcomes)
    out.append(
        f"Rows put back under the old ticker: {written:,}. Rows removed from the owner's ticker: {removed:,}." if undo
        else f"Rows written under the owner's ticker: {written:,}. Rows removed from the old ticker: {removed:,}."
    )
    for o in outcomes:
        name = f"  {_name(o.run)}" if undo else f"  {o.run.ticker} to {o.run.owner} ({TABLE_NAMES[o.run.table]})"
        if o.left:
            out.append(f"{name} was left as it is. {o.left}")
            continue
        changed = o.written or o.removed
        said = f"{_count(o.written)} written, {_count(o.removed)} removed" if changed else "no change needed"
        out.append(f"{name}: {said}.")
        if o.sent_again:
            out.append(
                f"    Rows were stored again under {o.run.ticker} on {_days(o.sent_again)}. They were left. "
                "List them again in a new list."
            )
        if o.kept:
            out.append(
                f"    Rows changed since on {_days(o.kept)}, so both tickers were left as they are on those days. "
                "Compare them with the backup by hand."
            )
    left = sum(bool(o.left) for o in outcomes)
    out.append(f"{'Lines' if undo else 'Companies'} left as they are: {left}.")
    if mode != "check" and written + removed:
        out.append("Rebuild the price tables with sigmarail-populate before using them.")
    return "\n".join(out)


def report_breaks(client: Any, outcomes: Sequence[Outcome]) -> int:
    """Print the steps no event explains at the ends of the rows just moved, and what is open of either ticker; 1 if any."""
    from sigmarail.price_adjustment import PRICE_TABLES, check_open, check_spans

    broken = 0
    for table in sorted(PRICE_TABLES):
        spans = [(ticker, o.run.first, o.run.last) for o in outcomes
                 if o.run.table.lower() == table and (o.written or o.removed)
                 for ticker in (o.run.ticker, o.run.owner) if not ticker.startswith(PLACEHOLDER)]
        joins = check_spans(client, table, spans)
        joins.add(check_open(client, table, {x for o in outcomes if o.run.table.lower() == table for x in (o.run.ticker, o.run.owner)}))
        if joins.problems:
            print(joins.text(table), flush=True)
            broken = 1
    return broken


def _list_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("write the date as YYYY-MM-DD") from None


def main(argv: Optional[List[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args
    from sigmarail.database import get_client
    from sigmarail.price_adjustment import PRICE_TABLES, AdjustmentError, finish_open_runs, price_writer

    parser = argparse.ArgumentParser(
        description=(
            "Move price rows stored under another company's ticker, from a reviewed list (ADR 0145). "
            "Read-only unless --apply or --undo."
        ),
        parents=[create_shared_parser()],
    )
    parser.add_argument(
        "--runs", type=Path,
        help=(
            f"The reviewed list, a CSV file with the columns {', '.join(RUN_COLUMNS)}. A blank owner means nobody is "
            "known"
        ),
    )
    parser.add_argument(
        "--list-date", type=_list_date,
        help="The list's date (YYYY-MM-DD). It marks this list's backup rows, so give each list its own",
    )
    parser.add_argument("--report", type=Path, help="With --runs: write the approval file here, one JSON line per run. It must be a new file")
    parser.add_argument(
        "--approved", type=Path,
        help="The approved file: one --report wrote, without the lines that were declined. Alone, it only checks",
    )
    writes = parser.add_mutually_exclusive_group()
    writes.add_argument("--apply", action="store_true", help="Move the approved rows, holding the daily update's lock")
    writes.add_argument("--undo", action="store_true", help="Put the approved file's rows back, holding the same lock")
    args = parser.parse_args(argv)
    process_shared_args(args)

    def refuse(message: str) -> int:
        print(message, flush=True)
        return 2

    if bool(args.runs) == bool(args.approved):
        return refuse("Give either --runs FILE, to write a report, or --approved FILE, to check, apply or undo one.")
    if args.runs and (args.apply or args.undo):
        return refuse("--apply and --undo need the approved file: --approved FILE, a file --report wrote.")
    if args.runs and not args.list_date:
        return refuse("--runs needs the list's date: --list-date YYYY-MM-DD.")
    if args.approved and (args.report or args.list_date):
        return refuse("--report and --list-date go with --runs. The approved file already has its date.")
    if args.report and args.report.resolve() == args.runs.resolve():
        return refuse("--report would overwrite the list of runs: give it another file.")
    if args.report and args.report.exists():
        return refuse(
            f"Nothing was written, because {args.report} already exists. It may be an approved file, which an undo "
            "needs. Give --report a new file name."
        )
    try:
        runs = read_runs(args.runs) if args.runs else []
        approved = read_approved(args.approved) if args.approved else []
    except ValueError as error:
        return refuse(f"The {'list of runs' if args.runs else 'approved file'} cannot be used: {error}.")
    lock = None
    writing = args.apply or args.undo
    if writing:
        path = daily_update_lock_path()
        lock = hold_daily_update_lock(path) if path else None
        if lock is None:
            return refuse(
                "Nothing was changed, because the daily update's lock could not be taken. Set "
                "SIGMARAIL_UPDATE_LOCK_FILE or SIGMARAIL_LOG_DIR as the data updater does, and wait until no "
                f"update holds it ({path})."
            )
    try:
        client = get_client()
        command = PriceReassigner(client, apply=writing)
        if args.runs:
            lines = command.report(runs, args.list_date)
            print(report_text(lines), flush=True)
            if args.report:
                with args.report.open("x", encoding="utf-8") as file:
                    file.writelines(json.dumps(asdict(x)) + "\n" for x in lines)
            return 0
        with price_writer(client) if writing else nullcontext():
            if writing:  # a load that stopped part-way still has rows to rescale under these tickers (ADR 0131)
                for table in sorted(PRICE_TABLES):
                    finish_open_runs(client, table)
            outcomes = command.undo(approved) if args.undo else command.carry_out(approved)
            mode = "undo" if args.undo else "apply" if args.apply else "check"
            print(outcome_text(outcomes, mode=mode), flush=True)
            if writing:
                return report_breaks(client, outcomes)
        return 0
    except ListDateTaken as error:
        return refuse(f"Nothing was changed. {error}.")
    except AdjustmentError as error:  # another price writer is at work, or a stopped load needs a person
        return refuse(f"No row was moved. {error}.")
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
