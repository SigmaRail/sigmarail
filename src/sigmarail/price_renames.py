"""Apply Sharadar renames to stored SEP/SFP history (ADR 0024, rule 3).

The subscription serves about five years, so rows stored from earlier
downloads are the only copy of a renamed company's older history. A rename is
an ACTIONS ``tickerchangefrom`` row (``date``, ``ticker`` = new symbol,
``contraticker`` = old symbol). For each distinct rename, in date order:

* **Candidates** are old-symbol rows dated on or before the rename date. Later
  rows stay: a reused symbol belongs to a later company from then on.
* **Same security, by TICKERS span.** A candidate date moves only inside the
  new security's span (its ``firstpricedate`` to the rename date) and only when
  the old symbol has no TICKERS row of its own, under another permaticker,
  covering that date.
* **Same security, by overlap.** On every candidate date where the new symbol
  also has a row, ``closeunadj`` must agree within $0.01 or 0.1%, whichever is
  larger. One disagreement refuses the whole rename. Later rows are not
  compared: they belong to a later company under a reused symbol.
* **New basis.** Moved rows are rescaled at the latest overlap date: prices by
  new / old ``close``, ``closeadj`` by new / old ``closeadj``, ``volume`` by
  old / new ``close``. ``closeunadj`` never changes. With no overlap, the
  factor comes from the old symbol's splits dated after the rows were stored.
* **Fill, never overwrite.** A row moves only to a date the new symbol lacks.
  Old rows on dates the new symbol has are vendor-superseded copies and are
  removed. Every removed row is first copied, unchanged, to
  ``price_history_backup``; each applied rename writes a ``price_rename_log``
  row, with its ACTIONS row, and is never applied twice.

A rename that fails a check moves nothing and is reported with the check.
The default run is a dry run that only reads.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)

PRICE_TABLES = ("sep", "sfp")
# TICKERS labels that describe the securities of each price table.
TABLE_LABELS = {"sep": ("SEP", "stocks"), "sfp": ("SFP", "funds")}
BAR_COLUMNS = ("open", "high", "low", "close", "volume", "closeadj", "closeunadj")

CLOSEUNADJ_ABS_TOLERANCE = 0.01
CLOSEUNADJ_REL_TOLERANCE = 0.001
FACTOR_TOLERANCE = 1e-9
# Symbols read per query. A FINAL read costs about the same for one symbol as
# for hundreds, because it visits every monthly partition.
FETCH_BATCH = 400
# A read refused by the server's memory limit is retried after a pause, with
# half the symbols, this many times.
MEMORY_RETRIES = 6
MEMORY_RETRY_SECONDS = 15.0
# sep and sfp are partitioned by month, and the server refuses an insert that
# touches more partitions than max_partitions_per_insert_block (100 by
# default): TOO_MANY_PARTS. Rows are written in chunks of at most this many
# months.
MONTHS_PER_INSERT = 100


def month_chunks(rows: Sequence[Any], day_of) -> List[List[Any]]:
    """``rows`` in date order, split so each chunk spans at most MONTHS_PER_INSERT months."""
    chunks: List[List[Any]] = []
    months: Set[Tuple[int, int]] = set()
    for row in sorted(rows, key=day_of):
        day = day_of(row)
        month = (day.year, day.month)
        if month not in months and len(months) == MONTHS_PER_INSERT:
            months = set()
        if not months:
            chunks.append([])
        months.add(month)
        chunks[-1].append(row)
    return chunks


# Deletes. The server reads query parameters as HTTP form fields: each value
# is at most http_max_field_value_size (128 KiB by default) and a request has
# at most http_max_fields (1,000) fields. A rename's dates are therefore sent
# as date ranges, never as one array, and each statement carries at most
# RANGES_PER_STATEMENT ranges (two parameters each). A lightweight DELETE
# costs about the same for one symbol as for many, so the old rows of up to
# RENAMES_PER_DELETE logged renames are removed by one statement per table.
RANGES_PER_STATEMENT = 150
RENAMES_PER_DELETE = 50
# A DELETE runs asynchronously and is polled (PriceRenamer._delete_where), so
# its duration is not bound by the HTTP client's timeout.
DELETE_POLL_SECONDS = 5.0
DELETE_WAIT_SECONDS = 3 * 3600
# A mutation's latest_fail_reason is also set while it retries a transient
# error; it counts as a failure only once it has persisted this long.
MUTATION_FAIL_SECONDS = 180.0


def date_ranges(dates: Iterable[date], keep: Iterable[date] = ()) -> List[Tuple[date, date]]:
    """The fewest [first, last] ranges that cover ``dates`` and no date in ``keep``.

    ``keep`` are stored dates that must survive; a range never spans one, so a
    range may include weekends and holidays, where nothing is stored.
    """
    doomed, kept = set(dates), set(keep)
    ranges: List[Tuple[date, date]] = []
    start = last = None
    for day in sorted(doomed | kept):
        if day in kept:
            if start is not None:
                ranges.append((start, last))
            start = last = None
        elif start is None:
            start = last = day
        else:
            last = day
    if start is not None:
        ranges.append((start, last))
    return ranges


@dataclass
class PendingDelete:
    """A logged rename's old rows, waiting for the next batched DELETE."""

    table: str
    ticker: str
    dates: Set[date]
    keep: Set[date]  # the old symbol's other stored dates, which must survive
    # Each backed-up date's lastupdated, as a Unix time on the server. A stored
    # row newer than its own date's backed-up copy is kept.
    stamps: Dict[date, int]
    result: "RenameResult"


def _where_ranges(items: Sequence[Tuple[str, Sequence[Tuple[date, date]]]]) -> Tuple[str, Dict[str, Any]]:
    """``(ticker = t AND (date BETWEEN a AND b OR ...)) OR ...`` with its parameters."""
    clauses, params = [], {}
    for i, (ticker, ranges) in enumerate(items):
        params[f"t{i}"] = ticker
        spans = []
        for j, (lo, hi) in enumerate(ranges):
            params[f"a{i}_{j}"], params[f"b{i}_{j}"] = lo, hi
            spans.append(f"date BETWEEN {{a{i}_{j}:Date}} AND {{b{i}_{j}:Date}}")
        clauses.append(f"(ticker = {{t{i}:String}} AND ({' OR '.join(spans)}))")
    return " OR ".join(clauses), params


def range_statements(
    items: Sequence[Tuple[str, Sequence[Tuple[date, date]]]],
) -> List[List[Tuple[str, List[Tuple[date, date]]]]]:
    """Group (ticker, ranges) into statements of at most RANGES_PER_STATEMENT ranges."""
    statements: List[List[Tuple[str, List[Tuple[date, date]]]]] = [[]]
    used = 0
    for ticker, ranges in items:
        ranges = list(ranges)
        while ranges:
            if used == RANGES_PER_STATEMENT:
                statements.append([])
                used = 0
            take = ranges[: RANGES_PER_STATEMENT - used]
            ranges = ranges[len(take):]
            statements[-1].append((ticker, take))
            used += len(take)
    return [s for s in statements if s]


def is_memory_limit_error(error: Exception) -> bool:
    text = str(error)
    return "MEMORY_LIMIT_EXCEEDED" in text or "Code: 241" in text


def is_retryable_read_error(error: Exception) -> bool:
    """A read the busy server refused or did not answer in time.

    After a timeout the server keeps running the abandoned query in the same
    HTTP session, so the retry can meet SESSION_IS_LOCKED until it finishes.
    """
    text = str(error)
    return (
        is_memory_limit_error(error)
        or "timed out" in text
        or "SESSION_IS_LOCKED" in text
        or "Code: 373" in text
    )

APPLIED = "applied"
REFUSED = "refused"
NOTHING_TO_MOVE = "nothing_to_move"
ALREADY_APPLIED = "already_applied"

# Refusal checks, as reported.
NO_TICKERS_ROW = "no_tickers_row"
# The TICKERS span check has two causes: rows the old symbol's own TICKERS row
# (another permaticker) covers, which belong to that security; and rows dated
# before the new security's first price date (rule 5: they stay).
OLD_SYMBOL_LISTING = "old_symbol_listing"
BEFORE_FIRST_PRICE = "before_first_price"
# Relative disagreement between the scale factors measured at the earliest and
# latest overlap dates that the report flags for a check before --apply.
FACTOR_CHECK_TOLERANCE = 0.01
CLOSEUNADJ_MISMATCH = "closeunadj_mismatch"
NO_SCALE_FACTOR = "no_scale_factor"
# An overlap rescale that the ACTIONS split ratios do not explain: a stale or
# wrong overlap row would write a step into the new symbol's history.
SPLITS_DISAGREE = "splits_disagree"


def schema_path() -> Path:
    return Path(__file__).resolve().parent / "sql" / "operations" / "price_renames.sql"


# --- values -------------------------------------------------------------------


@dataclass(frozen=True)
class Rename:
    date: date
    old: str
    new: str
    # The rest of the ACTIONS row, for the move log. Not part of the identity:
    # ACTIONS repeats renames, and each distinct (date, ticker, contraticker)
    # is applied once.
    name: str = field(default="", compare=False)
    contraname: str = field(default="", compare=False)

    def actions_row(self) -> str:
        return json.dumps({
            "date": self.date.isoformat(), "action": "tickerchangefrom",
            "ticker": self.new, "contraticker": self.old,
            "name": self.name, "contraname": self.contraname,
        }, sort_keys=True)


@dataclass(frozen=True)
class Listing:
    """One TICKERS row: a security's span under one symbol."""

    ticker: str
    permaticker: str
    first: Optional[date]
    last: Optional[date]

    def covers(self, day: date) -> bool:
        if self.first is None or day < self.first:
            return False
        return self.last is None or day <= self.last


@dataclass(frozen=True, slots=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    closeadj: float
    closeunadj: float
    lastupdated: Any = None

    def scaled(self, px: float, tr: float, lastupdated: Any = None) -> "Bar":
        """The bar rescaled; ``lastupdated`` replaces its stamp when given.

        ``split_factor`` reads the stamp as the splits a row already includes.
        A row rescaled to the new symbol's overlap row includes what that row
        includes, so it takes the later of the two stamps; otherwise a later
        rename without overlap would divide by those splits again.
        """
        return Bar(
            date=self.date,
            open=self.open * px,
            high=self.high * px,
            low=self.low * px,
            close=self.close * px,
            volume=self.volume / px,
            closeadj=self.closeadj * tr,
            closeunadj=self.closeunadj,
            lastupdated=self.lastupdated if lastupdated is None else lastupdated,
        )


@dataclass
class RenameResult:
    rename: Rename
    table: str
    status: str
    check: Optional[str] = None
    detail: str = ""
    moved: List[Bar] = field(default_factory=list)  # rescaled, to store under the new symbol
    superseded: List[Bar] = field(default_factory=list)  # removed; the new symbol has the date
    rows_kept: int = 0  # candidates the span check left with the old symbol
    px_factor: float = 1.0
    tr_factor: float = 1.0
    factor_source: str = "none"
    factor_date: Optional[date] = None
    # Price factor measured at the earliest overlap date, as a cross-check of
    # the one measured at the latest (ADR 0024 scales at the latest).
    px_factor_earliest: Optional[float] = None
    # Price factor the ACTIONS splits of either symbol predict for the moved rows.
    px_from_splits: Optional[float] = None
    # Stamp for the moved rows (see Bar.scaled); None keeps each row's own.
    moved_stamp: Any = None
    # Old-symbol dates --apply left stored because the loader wrote a newer
    # row there after the backup (see PriceRenamer._flush_deletes).
    kept_newer: List[date] = field(default_factory=list)
    # Stored old-symbol dates inside the delete ranges that this rename did
    # not back up, so the DELETE left them.
    kept_unknown: List[date] = field(default_factory=list)
    # Old-symbol rows the batched DELETE removed; None until it has run.
    rows_deleted: Optional[int] = None

    def splits_disagree_for(self, rows_to_move: int) -> bool:
        """An overlap rescale that the split ratios do not explain."""
        if not rows_to_move or self.factor_source != "overlap" or self.px_from_splits is None:
            return False
        return abs(self.px_factor / self.px_from_splits - 1) > FACTOR_CHECK_TOLERANCE

    @property
    def splits_disagree(self) -> bool:
        return self.splits_disagree_for(len(self.moved))

    def factor_disagrees_for(self, rows_to_move: int) -> bool:
        if not rows_to_move or self.px_factor_earliest is None:
            return False
        return abs(self.px_factor / self.px_factor_earliest - 1) > FACTOR_CHECK_TOLERANCE

    @property
    def factor_disagrees(self) -> bool:
        return self.factor_disagrees_for(len(self.moved))

    @property
    def removed(self) -> List[Tuple[Bar, str]]:
        """Original old-symbol rows this rename removes, with the backup reason."""
        return self._moved_originals + [(b, "superseded") for b in self.superseded]

    _moved_originals: List[Tuple[Bar, str]] = field(default_factory=list, repr=False)

    def summary(self) -> Dict[str, Any]:
        days = [b.date for b, _ in self.removed]
        return {
            "table": self.table,
            "rename_date": self.rename.date.isoformat(),
            "old": self.rename.old,
            "new": self.rename.new,
            "status": self.status,
            "check": self.check,
            "detail": self.detail,
            "rows_moved": len(self.moved),
            "rows_superseded": len(self.superseded),
            "rows_kept": self.rows_kept,
            "first_date": min(days).isoformat() if days else None,
            "last_date": max(days).isoformat() if days else None,
            "px_factor": self.px_factor,
            "tr_factor": self.tr_factor,
            "factor_source": self.factor_source,
            "factor_date": self.factor_date.isoformat() if self.factor_date else None,
            "px_factor_earliest": self.px_factor_earliest,
            "factor_disagrees": self.factor_disagrees,
            "px_from_splits": self.px_from_splits,
            "splits_disagree": self.splits_disagree,
            "kept_newer": [d.isoformat() for d in self.kept_newer],
            "kept_unknown": [d.isoformat() for d in self.kept_unknown],
            "rows_deleted": self.rows_deleted,
        }


# --- planning (pure) ------------------------------------------------------------


def closeunadj_agrees(a: float, b: float) -> bool:
    tolerance = max(CLOSEUNADJ_ABS_TOLERANCE, CLOSEUNADJ_REL_TOLERANCE * max(abs(a), abs(b)))
    return abs(a - b) <= tolerance


def _stored_on(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def split_factor(bar: Bar, splits: Iterable[Tuple[date, Optional[float]]]) -> Optional[float]:
    """Price multiplier for splits a stored row does not include yet.

    A split ratio ``value`` (new shares per old share) divides every earlier
    price. A row includes the splits dated on or before the day it was stored,
    and splits dated on or before its own date never affect it. Returns None
    when a relevant split has no usable ratio.
    """
    stored = _stored_on(bar.lastupdated) or bar.date
    factor = 1.0
    for day, value in splits:
        if day <= bar.date or day <= stored:
            continue
        if value is None or not math.isfinite(value) or value <= 0:
            return None
        factor /= value
    return factor


def plan_rename(
    rename: Rename,
    table: str,
    old_bars: Sequence[Bar],
    new_bars: Sequence[Bar],
    security: Optional[Listing],
    old_listings: Sequence[Listing],
    splits: Sequence[Tuple[date, Optional[float]]] = (),
    check_splits: Sequence[Tuple[date, Optional[float]]] = (),
) -> RenameResult:
    """Decide what one rename moves, without touching any table.

    ``security`` is the TICKERS row of the security the new symbol belongs to;
    ``old_listings`` are the old symbol's own TICKERS rows; ``splits`` are the
    old symbol's split actions (date, ratio), used only when there is no overlap.
    ``check_splits`` (both symbols' splits) only cross-check an overlap rescale.
    """
    result = RenameResult(rename=rename, table=table, status=NOTHING_TO_MOVE)
    candidates = [b for b in old_bars if b.date <= rename.date]
    if not candidates:
        return result

    def refuse(check: str, detail: str) -> RenameResult:
        result.status, result.check, result.detail = REFUSED, check, detail
        return result

    if security is None or security.first is None:
        return refuse(NO_TICKERS_ROW, f"no TICKERS {table} row with a first price date for {rename.new}")

    def in_span(day: date) -> bool:
        if not (security.first <= day <= rename.date):
            return False
        return not any(
            listing.permaticker != security.permaticker and listing.covers(day)
            for listing in old_listings
        )

    eligible = [b for b in candidates if in_span(b.date)]
    result.rows_kept = len(candidates) - len(eligible)
    if not eligible:
        covered = sum(
            1 for b in candidates
            if any(l.permaticker != security.permaticker and l.covers(b.date) for l in old_listings)
        )
        before = sum(1 for b in candidates if b.date < security.first)
        detail = (
            f"of {len(candidates)} row(s), {covered} are covered by {rename.old}'s own TICKERS row "
            f"and {before} predate {rename.new}'s first price date {security.first}"
        )
        return refuse(OLD_SYMBOL_LISTING if covered else BEFORE_FIRST_PRICE, detail)

    new_by_date = {b.date: b for b in new_bars}
    # Rule 3 read as a whole: "Candidate rows" are the old symbol's rows on or
    # before the rename date, and "Same security, by overlap" compares those.
    # Later rows belong to a later company under a reused symbol (SATS is
    # Strive from 2026-10-20) and must not refuse the rename.
    overlap = [(b, new_by_date[b.date]) for b in candidates if b.date in new_by_date]
    for old_bar, new_bar in overlap:
        if not closeunadj_agrees(old_bar.closeunadj, new_bar.closeunadj):
            return refuse(
                CLOSEUNADJ_MISMATCH,
                f"{old_bar.date}: {rename.old} closeunadj {old_bar.closeunadj} vs "
                f"{rename.new} {new_bar.closeunadj}",
            )

    to_move = [b for b in eligible if b.date not in new_by_date]
    result.superseded = [b for b in eligible if b.date in new_by_date]
    if to_move:
        if overlap:
            old_bar, new_bar = max(overlap, key=lambda pair: pair[0].date)
            if min(old_bar.close, new_bar.close, old_bar.closeadj, new_bar.closeadj) <= 0:
                return refuse(NO_SCALE_FACTOR, f"non-positive close or closeadj on {old_bar.date}")
            result.px_factor = new_bar.close / old_bar.close
            result.tr_factor = new_bar.closeadj / old_bar.closeadj
            result.factor_source, result.factor_date = "overlap", old_bar.date
            first_old, first_new = min(overlap, key=lambda pair: pair[0].date)
            if first_old.close > 0 and first_new.close > 0:
                result.px_factor_earliest = first_new.close / first_old.close
            if result.factor_disagrees_for(len(to_move)):
                # A split inside the overlap window: rows before it need a
                # different factor than the latest overlap date gives, so no
                # single factor is established (rule 3: not applied).
                return refuse(
                    NO_SCALE_FACTOR,
                    f"price factor {result.px_factor:.6g} at the latest overlap {old_bar.date} but "
                    f"{result.px_factor_earliest:.6g} at the earliest {first_old.date}",
                )
            # The factor the splits predict at the same overlap row: the splits
            # dated after it that its stored copy does not include yet.
            result.px_from_splits = split_factor(old_bar, check_splits)
            if result.splits_disagree_for(len(to_move)):
                return refuse(
                    SPLITS_DISAGREE,
                    f"price factor {result.px_factor:.6g} at the overlap {old_bar.date} but the ACTIONS "
                    f"splits predict {result.px_from_splits:.6g}",
                )
            if _stored_on(new_bar.lastupdated) and (
                not _stored_on(old_bar.lastupdated)
                or _stored_on(new_bar.lastupdated) > _stored_on(old_bar.lastupdated)
            ):
                result.moved_stamp = new_bar.lastupdated
        else:
            factors = {split_factor(b, splits) for b in to_move}
            if None in factors:
                return refuse(NO_SCALE_FACTOR, "a split after the rows were stored has no ratio")
            if max(factors) - min(factors) > FACTOR_TOLERANCE * max(factors):
                return refuse(
                    NO_SCALE_FACTOR,
                    "no overlap, and rows stored at different times need different split factors",
                )
            factor = factors.pop()
            result.px_factor = result.tr_factor = factor
            result.factor_source = "splits"
        result.moved = [b.scaled(result.px_factor, result.tr_factor, result.moved_stamp) for b in to_move]
        result._moved_originals = [(b, "moved") for b in to_move]
    result.status = APPLIED
    return result


# --- database -------------------------------------------------------------------


@dataclass(frozen=True)
class RenameTables:
    """Table names, so tests can run against isolated copies."""

    sep: str = "sep"
    sfp: str = "sfp"
    tickers: str = "tickers"
    actions: str = "actions"
    backup: str = "price_history_backup"
    log: str = "price_rename_log"

    def price(self, table: str) -> str:
        return {"sep": self.sep, "sfp": self.sfp}[table]


def chain_symbols(renames: Sequence[Rename], symbols: Set[str]) -> Set[str]:
    """The named symbols plus every symbol linked to them by a rename.

    ``--tickers C`` must also run A -> B before B -> C, or A's history would
    end on B.
    """
    out = set(symbols)
    changed = True
    while changed:
        changed = False
        for rename in renames:
            if (rename.old in out) != (rename.new in out):
                out |= {rename.old, rename.new}
                changed = True
    return out


class ReadOnlyClient:
    """Pass reads through; refuse anything that could write."""

    def __init__(self, client):
        self._client = client

    def query(self, *args, **kwargs):
        return self._client.query(*args, **kwargs)

    def command(self, *args, **kwargs):
        raise RuntimeError("dry run: refusing to execute a command")

    def insert(self, *args, **kwargs):
        raise RuntimeError("dry run: refusing to insert")


def _as_date(value: Any) -> Optional[date]:
    if value in (None, ""):
        return None
    try:
        return _stored_on(value)
    except ValueError:
        return None


def ensure_tables(client, tables: RenameTables = RenameTables()) -> None:
    """Create the backup and log tables if they do not exist."""
    from sigmarail.database import _split_sql_statements

    sql = schema_path().read_text(encoding="utf-8")
    sql = sql.replace("price_history_backup", tables.backup).replace("price_rename_log", tables.log)
    for statement in _split_sql_statements(sql):
        client.command(statement)


class PriceRenamer:
    """Apply (or, by default, only plan) every distinct rename in date order."""

    def __init__(
        self,
        client,
        *,
        apply: bool = False,
        tables: RenameTables = RenameTables(),
        settings: Optional[Dict[str, Any]] = None,
    ):
        self.apply = apply
        self.client = client if apply else ReadOnlyClient(client)
        self.tables = tables
        self.settings = settings or {}
        self._bars: Dict[Tuple[str, str], List[Bar]] = {}
        self._stored: Dict[str, Set[str]] = {}
        self._listings: Dict[str, Dict[str, List[Listing]]] = {}
        self._splits: Dict[str, List[Tuple[date, Optional[float]]]] = defaultdict(list)
        self._applied: Set[Tuple[str, date, str, str]] = set()
        # Renames to check, in order: (index, table, rename); see run().
        self._work: List[Tuple[int, str, Rename]] = []
        self._position = 0
        self._renames_from: Dict[str, List[Rename]] = defaultdict(list)
        self._pending: List[PendingDelete] = []

    # reads

    def _query(
        self,
        sql: str,
        parameters: Optional[Mapping[str, Any]] = None,
        settings: Optional[Mapping[str, Any]] = None,
    ):
        return self.client.query(
            sql, parameters=dict(parameters or {}), settings={**self.settings, **(settings or {})}
        ).result_rows

    def distinct_renames(self) -> List[Rename]:
        rows = self._query(
            f"SELECT date, ticker, contraticker, min(name), min(contraname) FROM {self.tables.actions} FINAL "
            "WHERE action = 'tickerchangefrom' AND ticker != '' AND contraticker != '' "
            "AND ticker != contraticker GROUP BY date, ticker, contraticker ORDER BY date, ticker, contraticker"
        )
        return [
            Rename(date=_as_date(d), old=str(old), new=str(new), name=str(name or ""), contraname=str(cname or ""))
            for d, new, old, name, cname in rows
        ]

    def _load_reference(self) -> None:
        for table in PRICE_TABLES:
            self._stored[table] = {
                r[0] for r in self._query(f"SELECT DISTINCT ticker FROM {self.tables.price(table)}")
            }
            labels = TABLE_LABELS[table]
            by_ticker: Dict[str, List[Listing]] = defaultdict(list)
            for ticker, permaticker, first, last in self._query(
                f"SELECT ticker, toString(permaticker), firstpricedate, lastpricedate "
                f"FROM {self.tables.tickers} FINAL WHERE `table` IN {{labels:Array(String)}}",
                {"labels": list(labels)},
            ):
                by_ticker[str(ticker)].append(
                    Listing(str(ticker), str(permaticker), _as_date(first), _as_date(last))
                )
            self._listings[table] = by_ticker
        for ticker, day, value in self._query(
            f"SELECT DISTINCT ticker, date, value FROM {self.tables.actions} FINAL WHERE action = 'split'"
        ):
            self._splits[str(ticker)].append((_as_date(day), None if value is None else float(value)))
        if self._table_exists(self.tables.log):
            for row in self._query(
                f"SELECT source_table, rename_date, old_ticker, new_ticker FROM {self.tables.log}"
            ):
                self._applied.add((str(row[0]), _as_date(row[1]), str(row[2]), str(row[3])))

    def _table_exists(self, name: str) -> bool:
        rows = self._query(
            "SELECT count() FROM system.tables WHERE database = currentDatabase() AND name = {n:String}",
            {"n": name},
        )
        return bool(rows and int(rows[0][0]))

    def _bars_for(self, table: str, ticker: str) -> List[Bar]:
        key = (table, ticker)
        if key not in self._bars:
            self._fetch(table, [ticker] + self._upcoming(table, exclude=ticker))
        return self._bars[key]

    def _upcoming(self, table: str, exclude: str) -> List[str]:
        """Symbols the next renames read from ``table`` and not read yet."""
        out: List[str] = []
        for _, item_table, rename in self._work[self._position:]:
            if item_table != table:
                continue
            for ticker in (rename.old, rename.new):
                if ticker != exclude and (table, ticker) not in self._bars and ticker not in out:
                    out.append(ticker)
            if len(out) >= FETCH_BATCH - 1:
                break
        return out[: FETCH_BATCH - 1]

    def _fetch(self, table: str, tickers: Sequence[str], attempt: int = 0) -> None:
        try:
            self._fetch_once(table, tickers)
        except Exception as error:
            if not is_retryable_read_error(error) or attempt >= MEMORY_RETRIES:
                raise
            logger.warning(
                "Server busy reading %d symbol(s) from %s; retrying in halves after %.0fs",
                len(tickers), table, MEMORY_RETRY_SECONDS * (attempt + 1),
            )
            self._sleep(MEMORY_RETRY_SECONDS * (attempt + 1))
            half = max(1, len(tickers) // 2)
            for part in (tickers[:half], tickers[half:]):
                if part:
                    self._fetch(table, part, attempt + 1)

    _sleep = staticmethod(time.sleep)

    def _fetch_once(self, table: str, tickers: Sequence[str]) -> None:
        rows = self._query(
            f"SELECT ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated "
            f"FROM {self.tables.price(table)} FINAL WHERE ticker IN {{t:Array(String)}} ORDER BY ticker, date",
            {"t": list(tickers)},
            # The sort key holds the date that defines each monthly partition,
            # so rows with one key never span partitions.
            {"do_not_merge_across_partitions_select_final": 1},
        )
        fetched: Dict[str, List[Bar]] = {t: [] for t in tickers}
        for r in rows:
            fetched[str(r[0])].append(
                Bar(_as_date(r[1]), *(float(v) if v is not None else math.nan for v in r[2:9]), r[9])
            )
        for ticker, bars in fetched.items():
            self._bars[(table, ticker)] = bars

    def _security(self, table: str, rename: Rename, renames: Sequence[Rename]) -> Optional[Listing]:
        """TICKERS row of the security the new symbol belongs to.

        When the new symbol was itself renamed later (a chain A -> B -> C),
        TICKERS lists the security under its current symbol, so follow the
        chain forward to the first symbol with a row.
        """
        listings = self._listings[table]
        symbol, after, seen = rename.new, rename.date, set()
        while symbol not in seen:
            seen.add(symbol)
            if listings.get(symbol):
                # A reused symbol can list an earlier company too: prefer the
                # row whose span covers the rename date.
                covering = [l for l in listings[symbol] if l.first and l.first <= rename.date
                            and (l.last is None or rename.date <= l.last)]
                pool = covering or listings[symbol]
                return min(pool, key=lambda l: (l.first is None, l.first))
            nxt = [r for r in self._renames_from.get(symbol, []) if r.date >= after]
            if not nxt:
                return None
            step = min(nxt, key=lambda r: r.date)
            symbol, after = step.new, step.date
        return None

    def _splits_for(self, rename: Rename) -> List[Tuple[date, Optional[float]]]:
        """The old symbol's splits (ADR 0024, rule 3); ``split_factor`` keeps those after each row was stored."""
        return sorted(self._splits.get(rename.old, []))

    # run

    def run(self, renames: Optional[Sequence[Rename]] = None, *, tickers: Optional[Set[str]] = None) -> List[RenameResult]:
        if self.apply:
            ensure_tables(self.client, self.tables)
            # An earlier run's DELETE may still be removing rows.
            self.wait_for_deletes()
        self._load_reference()
        all_renames = sorted(
            renames if renames is not None else self.distinct_renames(),
            key=lambda r: (r.date, r.old, r.new),
        )
        self._renames_from = defaultdict(list)
        for rename in all_renames:
            self._renames_from[rename.old].append(rename)

        # The renames that can find stored rows: the old symbol has rows, or
        # an earlier rename may have moved rows to it (a chain).
        if tickers:
            tickers = chain_symbols(all_renames, tickers)
        self._work = []
        reachable = {table: set(self._stored[table]) for table in PRICE_TABLES}
        for rename in all_renames:
            if tickers and not ({rename.old, rename.new} & tickers):
                continue
            for table in PRICE_TABLES:
                if rename.old in reachable[table]:
                    self._work.append((len(self._work), table, rename))
                    reachable[table].add(rename.new)
        last_use: Dict[Tuple[str, str], int] = {}
        for index, table, rename in self._work:
            last_use[(table, rename.old)] = last_use[(table, rename.new)] = index

        try:
            results = self._run_work(all_renames, last_use)
        except Exception:
            # The renames already logged are safe to finish; try once, then
            # report the original failure. What stays queued (or everything,
            # after an interrupt) is removed by _finish on the next run.
            if self._pending:
                try:
                    self._flush_deletes()
                except Exception:
                    logger.exception("Removing the old rows of the logged renames failed too")
            raise
        self._flush_deletes()
        if self.apply:
            self.wait_for_deletes()  # the report never calls a running removal done
        return results

    def _run_work(self, all_renames: Sequence[Rename], last_use: Dict[Tuple[str, str], int]) -> List[RenameResult]:
        results: List[RenameResult] = []
        for index, table, rename in self._work:
            self._position = index
            if rename.old not in self._stored[table]:
                continue
            if (table, rename.date, rename.old, rename.new) in self._applied:
                results.append(self._finish(table, rename))
                continue
            result = plan_rename(
                rename,
                table,
                self._bars_for(table, rename.old),
                self._bars_for(table, rename.new),
                self._security(table, rename, all_renames),
                self._listings[table].get(rename.old, []),
                self._splits_for(rename),
                sorted(self._splits.get(rename.old, []) + self._splits.get(rename.new, [])),
            )
            if result.status == APPLIED:
                if self.apply:
                    self._write(result)
                self._record(result)
            results.append(result)
            for key in ((table, rename.old), (table, rename.new)):
                if last_use.get(key) == index:
                    self._bars.pop(key, None)
        return results

    def _record(self, result: RenameResult) -> None:
        """Apply a result to the in-memory view, so chained renames see it."""
        table, rename = result.table, result.rename
        removed = {b.date for b, _ in result.removed}
        self._bars[(table, rename.old)] = [b for b in self._bars_for(table, rename.old) if b.date not in removed]
        if result.moved:
            merged = self._bars_for(table, rename.new) + result.moved
            self._bars[(table, rename.new)] = sorted(merged, key=lambda b: b.date)
            self._stored[table].add(rename.new)
        self._applied.add((table, rename.date, rename.old, rename.new))

    def _finish(self, table: str, rename: Rename) -> RenameResult:
        """A logged rename: remove backed-up old rows a crash left stored.

        ``_write`` logs a rename before removing its old rows. If it stopped in
        between, the old rows on the backed-up dates are still stored; they are
        removed now. Each was copied to the backup before the log was written.
        """
        result = RenameResult(rename, table, ALREADY_APPLIED)
        where, params = self._backup_key(table, rename)
        backed_up = sorted({
            _as_date(r[0]) for r in self._query(f"SELECT DISTINCT date FROM {self.tables.backup} WHERE {where}", params)
        })
        stored = {b.date for b in self._bars_for(table, rename.old)}
        left = sorted(stored & set(backed_up))
        if left:
            result.detail = f"{len(left)} backed-up row(s) still stored under {rename.old}"
            if self.apply:
                # _flush_deletes appends what the DELETE actually removed.
                self._queue_delete(table, rename, left, stored - set(left), result)
            gone = set(left)
            self._bars[(table, rename.old)] = [b for b in self._bars_for(table, rename.old) if b.date not in gone]
        return result

    def _backup_key(self, table: str, rename: Rename) -> Tuple[str, Dict[str, Any]]:
        return (
            f"source_table = {{s:String}} AND ticker = {{o:String}} AND new_ticker = {{n:String}} "
            "AND rename_date = {d:Date}",
            {"s": table, "o": rename.old, "n": rename.new, "d": rename.date},
        )

    def _queue_delete(
        self, table: str, rename: Rename, dates: Sequence[date], keep: Set[date], result: RenameResult,
    ) -> None:
        """Queue the removal of a logged rename's backed-up old rows.

        ``keep`` are the old symbol's other stored dates. The rows are removed
        by the next batched DELETE (``_flush_deletes``); a crash before it
        leaves the rename logged with its rows stored, which ``_finish``
        removes on the next run.
        """
        self._flush_before_touching(table, rename.old)
        where, params = self._backup_key(table, rename)
        stamps = {
            _as_date(day): int(stamp) for day, stamp in self._query(
                f"SELECT date, max(toUnixTimestamp(lastupdated)) FROM {self.tables.backup} "
                f"WHERE {where} GROUP BY date",
                params,
            )
        }
        if not stamps:
            raise RuntimeError(f"no backup rows for {table} {rename.old} -> {rename.new}; refusing to delete")
        self._pending.append(PendingDelete(table, rename.old, set(dates), set(keep), stamps, result))
        if len(self._pending) >= RENAMES_PER_DELETE:
            self._flush_deletes()

    def _flush_before_touching(self, table: str, *tickers: str) -> None:
        """Run the queued DELETE first if it covers a symbol about to be written.

        A rename that fills dates under a symbol whose old rows are still
        queued for removal could otherwise have its new rows removed.
        """
        if any(p.table == table and p.ticker in tickers for p in self._pending):
            self._flush_deletes()

    def _flush_deletes(self) -> None:
        """Remove every queued rename's old rows, and nothing newer or unknown.

        For each table, one read finds every stored date inside the queued
        ranges with its newest stamp. A date with a row newer than that
        date's backed-up copy (the loader wrote it meanwhile) is kept and
        reported (``kept_newer``); so is any stored date the rename did not
        back up (``kept_unknown``). Then one lightweight DELETE per RANGES_PER_STATEMENT
        ranges removes the rest. The DELETE filters on symbol and dates only:
        a condition on ``lastupdated``, the table's version column, turns a
        lightweight delete into a slow mutation.
        """
        pending, self._pending = self._pending, []
        for table in PRICE_TABLES:
            items = [p for p in pending if p.table == table]
            if not items:
                continue
            price_table = self.tables.price(table)
            found: Dict[str, Dict[date, int]] = defaultdict(dict)
            for statement in range_statements([(p.ticker, date_ranges(p.dates, p.keep)) for p in items]):
                where, params = _where_ranges(statement)
                for ticker, day, stamp in self._query(
                    f"SELECT ticker, date, max(toUnixTimestamp(lastupdated)) FROM {price_table} "
                    f"WHERE {where} GROUP BY ticker, date",
                    params,
                ):
                    found[str(ticker)][_as_date(day)] = int(stamp)
            targets = []
            done = []
            for p in items:
                stored = found.get(p.ticker, {})
                newer = sorted(d for d in p.dates if d in p.stamps and stored.get(d, 0) > p.stamps[d])
                # Stored dates the rename did not back up, inside its ranges or among its own dates.
                unknown = sorted(d for d in stored if d not in p.dates or d not in p.stamps)
                if newer:
                    logger.warning(
                        "%s %s: %d date(s) have rows newer than the backup and are kept: %s",
                        table, p.ticker, len(newer), ", ".join(str(d) for d in newer[:10]),
                    )
                if unknown:
                    logger.warning(
                        "%s %s: %d stored date(s) inside the ranges were not backed up and are kept: %s",
                        table, p.ticker, len(unknown), ", ".join(str(d) for d in unknown[:10]),
                    )
                doomed = [d for d in p.dates if d in stored and d in p.stamps and stored[d] <= p.stamps[d]]
                done.append((p, doomed, newer, unknown))
                if doomed:
                    targets.append((p.ticker, date_ranges(doomed, p.keep | set(newer) | set(unknown))))
            statements = range_statements(targets)
            started = time.monotonic()
            for statement in statements:
                where, params = _where_ranges(statement)
                self._delete_where(price_table, where, params)
            # Recorded only once every statement for the table has finished.
            for p, doomed, newer, unknown in done:
                p.result.kept_newer, p.result.kept_unknown = newer, unknown
                p.result.rows_deleted = len(doomed)
                if p.result.status == ALREADY_APPLIED:
                    p.result.detail += f"; removed {len(doomed)}"
            logger.info(
                "Removed the old rows of %d rename(s) from %s in %d statement(s), %.0f s",
                len(targets), table, len(statements), time.monotonic() - started,
            )

    def _delete_where(self, price_table: str, where: str, params: Dict[str, Any]) -> None:
        """One lightweight DELETE, waited for by polling, not over the HTTP request.

        A DELETE over many renames can run longer than the client's
        send_receive_timeout (300 s in production). It is therefore submitted
        asynchronously (``lightweight_deletes_sync=0``). The renamer then
        waits for the DELETE mutations that were unfinished before it
        submitted, plus the one it created (``_wait_for_deletes``).
        """
        before = self._unfinished_deletes(price_table)
        self.client.command(
            f"DELETE FROM {price_table} WHERE {where}",
            parameters=params,
            settings={"lightweight_deletes_sync": 0},
        )
        after = self._unfinished_deletes(price_table)
        self._wait_for_deletes(price_table, set(before) | set(after))

    def _unfinished_deletes(self, price_table: str) -> Dict[str, str]:
        """Unfinished lightweight-DELETE mutations on a table: mutation_id -> latest fail reason.

        A lightweight DELETE is stored as the mutation ``UPDATE _row_exists = 0
        WHERE ...``; other ALTERs on the table are not waited for.
        """
        return {
            str(mutation_id): str(reason or "")
            for mutation_id, reason in self._query(
                "SELECT mutation_id, latest_fail_reason FROM system.mutations "
                "WHERE database = currentDatabase() AND table = {t:String} AND NOT is_done "
                "AND position(command, '_row_exists') > 0",
                {"t": price_table},
            )
        }

    def _wait_for_deletes(self, price_table: str, ids: Set[str]) -> None:
        """Poll until the DELETE mutations ``ids`` are done (or gone).

        ``latest_fail_reason`` is also set while a mutation retries a transient
        error, so a reason counts as a failure only once it has persisted for
        MUTATION_FAIL_SECONDS. A mutation that fails that long, or a wait over
        DELETE_WAIT_SECONDS, raises; the message names the mutation to stop.
        """
        if not ids:
            return
        deadline = time.monotonic() + DELETE_WAIT_SECONDS
        failing_since: Dict[str, float] = {}
        while True:
            unfinished = {k: v for k, v in self._unfinished_deletes(price_table).items() if k in ids}
            if not unfinished:
                return
            now = time.monotonic()
            for mutation_id, reason in unfinished.items():
                if not reason:
                    failing_since.pop(mutation_id, None)
                    continue
                if now - failing_since.setdefault(mutation_id, now) >= MUTATION_FAIL_SECONDS:
                    raise RuntimeError(
                        f"DELETE mutation {mutation_id} on {price_table} has failed for "
                        f"{MUTATION_FAIL_SECONDS:.0f} s: {reason}. It will not finish by itself: stop it with "
                        f"KILL MUTATION WHERE database = currentDatabase() AND table = '{price_table}' "
                        f"AND mutation_id = '{mutation_id}', then rerun; the logged renames are finished "
                        "by the rerun."
                    )
            if now > deadline:
                raise TimeoutError(
                    f"DELETE mutation(s) {', '.join(sorted(unfinished))} on {price_table} still running after "
                    f"{DELETE_WAIT_SECONDS} s. Rerun once they finish; if one is stuck, stop it with "
                    f"KILL MUTATION WHERE database = currentDatabase() AND table = '{price_table}' "
                    "AND mutation_id = '<id>'."
                )
            time.sleep(DELETE_POLL_SECONDS)

    def wait_for_deletes(self) -> None:
        """Wait for every unfinished DELETE mutation on the price tables.

        Run at the start of --apply, so a resume does not read rows an
        earlier run's DELETE is still removing, and before the final report,
        so the report never calls a removal done while it runs.
        """
        for table in PRICE_TABLES:
            price_table = self.tables.price(table)
            self._wait_for_deletes(price_table, set(self._unfinished_deletes(price_table)))

    def _write(self, result: RenameResult) -> None:
        """Back up, fill, log, remove: in that order, so a crash loses nothing.

        A crash before the log leaves the rename unlogged; the next run applies
        it again, finding the filled dates superseded, and backs up only the
        dates the backup lacks for this rename. The removal is queued and runs
        in a batched DELETE (``_flush_deletes``); a crash after the log leaves
        old rows stored, and the next run removes them (``_finish``). Each
        insert spans at most MONTHS_PER_INSERT monthly partitions.
        """
        table, rename = result.table, result.rename
        self._flush_before_touching(table, rename.old, rename.new)
        price_table = self.tables.price(table)
        bar_cols = list(BAR_COLUMNS) + ["lastupdated"]
        where, params = self._backup_key(table, rename)
        backed_up = {
            _as_date(r[0]) for r in self._query(f"SELECT DISTINCT date FROM {self.tables.backup} WHERE {where}", params)
        }
        if backed_up:
            logger.info(
                "%s %s -> %s: %d date(s) already backed up by an earlier attempt",
                table, rename.old, rename.new, len(backed_up),
            )
        backup_rows = [
            [table, rename.old, b.date, *(getattr(b, c) for c in BAR_COLUMNS), b.lastupdated,
             rename.new, rename.date, reason]
            for b, reason in result.removed
            if b.date not in backed_up
        ]
        for chunk in month_chunks(backup_rows, lambda row: row[2]):
            self.client.insert(
                self.tables.backup,
                chunk,
                column_names=["source_table", "ticker", "date", *bar_cols, "new_ticker", "rename_date", "reason"],
            )
        moved_rows = [[rename.new, b.date, *(getattr(b, c) for c in BAR_COLUMNS), b.lastupdated] for b in result.moved]
        for chunk in month_chunks(moved_rows, lambda row: row[1]):
            self.client.insert(price_table, chunk, column_names=["ticker", "date", *bar_cols])
        removed_dates = sorted({b.date for b, _ in result.removed})
        summary = result.summary()
        self.client.insert(
            self.tables.log,
            [[
                table, rename.date, rename.old, rename.new,
                min(removed_dates), max(removed_dates),
                len(result.moved), len(result.superseded), result.rows_kept,
                result.px_factor, result.tr_factor, summary["factor_source"], result.factor_date,
                rename.actions_row(),
            ]],
            column_names=[
                "source_table", "rename_date", "old_ticker", "new_ticker",
                "first_date", "last_date",
                "rows_moved", "rows_superseded", "rows_kept",
                "px_factor", "tr_factor", "factor_source", "factor_date",
                "actions_row",
            ],
        )
        stored = {b.date for b in self._bars_for(table, rename.old)}
        self._queue_delete(table, rename, removed_dates, stored - set(removed_dates), result)
        logger.info(
            "Applied %s %s -> %s (%s): moved %d, superseded %d, kept %d, px %.6g, tr %.6g",
            table, rename.old, rename.new, rename.date,
            len(result.moved), len(result.superseded), result.rows_kept,
            result.px_factor, result.tr_factor,
        )


# --- report ---------------------------------------------------------------------


def report(results: Sequence[RenameResult], *, applied: bool, limit: int = 25) -> str:
    counts = Counter(r.status for r in results)
    checks = Counter(r.check for r in results if r.status == REFUSED)
    done = [r for r in results if r.status == APPLIED]
    lines = [
        f"{'Applied' if applied else 'Dry run (nothing written)'}: {len(results)} rename(s) with stored rows",
        "  " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())),
        f"  rows moved={sum(len(r.moved) for r in done)}, superseded={sum(len(r.superseded) for r in done)}, "
        f"kept by span={sum(r.rows_kept for r in done)}",
        "  moved with a rescale (px or tr factor not 1): "
        f"{sum(1 for r in done if r.moved and (abs(r.px_factor - 1) > 1e-6 or abs(r.tr_factor - 1) > 1e-6))}",
    ]
    disagree = [r for r in done if r.factor_disagrees]
    lines.append(
        f"  rescales whose earliest and latest overlap factors differ by more than "
        f"{FACTOR_CHECK_TOLERANCE:.0%}: {len(disagree)}"
    )
    for r in disagree[:limit]:
        lines.append(
            f"    {r.table} {r.rename.old} -> {r.rename.new} ({r.rename.date}): latest {r.px_factor:.6g}, "
            f"earliest {r.px_factor_earliest:.6g}"
        )
    if applied:
        # What the batched DELETEs actually removed, as opposed to what was planned.
        deleting = [r for r in results if r.status in (APPLIED, ALREADY_APPLIED) and (r.removed or r.detail)]
        ran = [r for r in deleting if r.rows_deleted is not None]
        lines.append(
            f"  old rows deleted={sum(r.rows_deleted for r in ran)} in {len(ran)} rename(s)"
            + (f"; {len(deleting) - len(ran)} rename(s) whose delete did not run "
               "(the next run removes their rows)" if len(ran) < len(deleting) else "")
        )

    def warn(attr: str, why: str, then: str) -> None:
        kept = [r for r in results if getattr(r, attr)]
        if not kept:
            return
        lines.append(
            f"WARNING: {sum(len(getattr(r, attr)) for r in kept)} old-symbol row(s) in {len(kept)} rename(s) "
            f"were kept because {why}. {then}"
        )
        for r in kept[:limit]:
            days = getattr(r, attr)
            lines.append(
                f"  {r.table} {r.rename.old} -> {r.rename.new} ({r.rename.date}): "
                + ", ".join(d.isoformat() for d in days[:10])
                + (f" and {len(days) - 10} more" if len(days) > 10 else "")
            )

    warn("kept_newer", "the loader wrote a newer row after the backup", "Pause the daily load and run again.")
    warn("kept_unknown", "the rename did not back them up", "Check them before any further delete.")
    if checks:
        lines.append("Refused by check: " + ", ".join(f"{k}={v}" for k, v in sorted(checks.items())))
        refused = [r for r in results if r.status == REFUSED]
        for r in refused[:limit]:
            lines.append(f"  {r.table} {r.rename.old} -> {r.rename.new} ({r.rename.date}): {r.check}: {r.detail}")
        if len(refused) > limit:
            lines.append(f"  ... {len(refused) - limit} more; --report FILE writes every result, or raise --limit")
    if done:
        lines.append("Largest moves:")
        for r in sorted(done, key=lambda r: len(r.moved), reverse=True)[:limit]:
            s = r.summary()
            lines.append(
                f"  {r.table} {r.rename.old} -> {r.rename.new} ({r.rename.date}): moved {s['rows_moved']}, "
                f"superseded {s['rows_superseded']}, {s['first_date']}..{s['last_date']}, "
                f"px {r.px_factor:.6g}, tr {r.tr_factor:.6g} ({r.factor_source})"
            )
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args
    from sigmarail.database import get_client

    parser = argparse.ArgumentParser(
        description="Apply ACTIONS renames to stored SEP/SFP history (ADR 0024). Read-only unless --apply.",
        parents=[create_shared_parser()],
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Write: back up, move, log and remove. Default is a dry run. --apply takes the daily update's "
            "lock itself (scripts/daily-update.sh; SIGMARAIL_UPDATE_LOCK_FILE, or "
            "$SIGMARAIL_LOG_DIR/.sigmarail-daily-update.lock) for the whole run and exits 2 if it is held, "
            "so do not wrap it in flock on that file. It refuses to run when neither variable is set and "
            "the lock file does not exist."
        ),
    )
    parser.add_argument("--tickers", nargs="+", help="Only renames involving these symbols")
    parser.add_argument("--report", type=Path, help="Also write every result as JSON lines to this file")
    parser.add_argument("--limit", type=int, default=25, help="Rows per section in the printed report")
    args = parser.parse_args(argv)
    process_shared_args(args)

    lock = None
    if args.apply:
        path = daily_update_lock_path()
        if path is None:
            print(
                "--apply needs the daily update's lock file: set SIGMARAIL_UPDATE_LOCK_FILE or "
                "SIGMARAIL_LOG_DIR as the data updater does.",
                flush=True,
            )
            return 2
        lock = hold_daily_update_lock(path)
        if lock is None:
            print(
                f"{path} is held (the daily update is running, or the command is wrapped in flock on it); "
                "run --apply on its own when the lock is free.",
                flush=True,
            )
            return 2
    try:
        client = get_client()
        renamer = PriceRenamer(client, apply=args.apply)
        tickers = {t.strip().upper() for v in (args.tickers or []) for t in v.split(",") if t.strip()}
        results = renamer.run(tickers=tickers or None)
        print(report(results, applied=args.apply, limit=args.limit), flush=True)
        if args.report:
            with args.report.open("w", encoding="utf-8") as fh:
                for r in results:
                    fh.write(json.dumps(r.summary()) + "\n")
        return 0
    finally:
        if lock is not None:
            lock.close()


def daily_update_lock_path() -> Optional[Path]:
    """The lock file ``scripts/daily-update.sh`` holds while it loads and populates.

    As the script resolves it: SIGMARAIL_UPDATE_LOCK_FILE, else
    $SIGMARAIL_LOG_DIR/.sigmarail-daily-update.lock. Without either
    variable, the repository's logs/ lock counts only if it already exists
    (a script run from this checkout made it); otherwise None, so --apply
    never takes a lock the daily update does not use.
    """
    import os

    configured = os.environ.get("SIGMARAIL_UPDATE_LOCK_FILE", "").strip()
    if configured:
        return Path(configured)
    log_dir = os.environ.get("SIGMARAIL_LOG_DIR", "").strip()
    if log_dir:
        return Path(log_dir) / ".sigmarail-daily-update.lock"
    fallback = Path(__file__).resolve().parents[2] / "logs" / ".sigmarail-daily-update.lock"
    return fallback if fallback.exists() else None


def hold_daily_update_lock(path: Path):
    """Take the daily update's lock without waiting; the open file, or None if it is held.

    Holding it for the whole --apply keeps the loader from writing between the
    renamer's reads and its DELETE, and keeps the next daily update from
    starting until the apply ends (the script exits when the lock is taken).
    The lock belongs to this open file, so a caller that already holds the
    same file through another open (``flock FILE sigmarail-price-renames``)
    makes it fail: do not wrap --apply in flock on this file.
    """
    import fcntl

    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


if __name__ == "__main__":
    raise SystemExit(main())
