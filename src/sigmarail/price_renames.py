"""Apply Sharadar renames to stored SEP/SFP history (ADR 0024, rule 3).

The subscription serves about five years, so rows stored from earlier
downloads are the only copy of a renamed company's older history. ACTIONS files
a rename as two rows with the same ``date`` and ``ticker``: ``contraticker`` is
the symbol given up in the ``tickerchangefrom`` row, and the symbol taken in the
``tickerchangeto`` row. ``ticker`` is the one the vendor files the company
under, often a later one: MHP to MHFI in 2013 is filed under SPGI. This command
reads only the ``tickerchangefrom`` row, so its "new symbol" is that filed
ticker, and it never sees a middle symbol the company took that day. For each
distinct rename, in date order:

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
  factor comes from the old symbol's splits dated after the rows were stored;
  one of the company's that the new symbol lists differently, or alone, or that
  an earlier rename to the old symbol may have counted, refuses the rename.
  So does one the old symbol lists after the rename, unless TICKERS lists only
  another company under it that day; then the split is left out.
  An overlap factor over 1% from what both symbols' splits predict refuses the
  rename; a split listed under both counts once (ADR 0142 rule 6).
* **Fill, never overwrite.** A row moves only to a date the new symbol lacks.
  Old rows on dates the new symbol has are vendor-superseded copies and are
  removed. Every removed row is first copied, unchanged, to
  ``price_history_backup``; each applied rename writes a ``price_rename_log``
  row, with its ACTIONS row, and is never applied twice.

**Renames ACTIONS doesn't list.** The vendor can rename a company and file no
ACTIONS row. TICKERS then holds one ``permaticker`` under two symbols: the new
one on its price labels, and the old one on a fundamentals label not sent again
yet. ``shared_permaticker_renames`` reads those pairs, dates each from the
stored bars, and gives them to the same steps. They pass every check above, and
three more: at least one shared day must prove the prices, no other company may
have held the old symbol since the company's first price, and the vendor must
not have sent the new symbol before the rename date. The log row then names the
permaticker as its evidence instead of an ACTIONS row.

A run moves such a rename only when ``--renames`` names it. The daily load, and
``--apply`` without ``--renames``, report it with the rows it would move.

A rename that fails a check moves nothing and is reported with the check.
The default run is a dry run that only reads.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from collections import Counter, defaultdict
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, TypeVar

from sigmarail import ch_deletes
from sigmarail.ch_deletes import (  # noqa: F401  (re-exported for callers and tests)
    RANGES_PER_STATEMENT,
    date_ranges,
    range_statements,
    where_ranges,
)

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


# Deletes go through sigmarail.ch_deletes: date ranges within the server's
# form limits, submitted asynchronously and polled. A lightweight DELETE
# costs about the same for one symbol as for many, so the old rows of up to
# RENAMES_PER_DELETE logged renames are removed by one statement per table.
RENAMES_PER_DELETE = 50
_where_ranges = where_ranges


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
# It passes its checks, but only a shared permaticker shows it: a run moves it only when --renames names it.
NEEDS_NAMING = "needs_naming"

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
# Only for a rename ACTIONS doesn't list (``shared_permaticker_renames``).
UNLISTED_UNSETTLED = "unlisted_rename_unsettled"
NO_SHARED_DAY = "no_shared_day"
OWNER_UNPROVEN = "owner_unproven"

# The evidence a move log's ``actions_row`` names for a rename ACTIONS doesn't list.
SHARED_PERMATICKER = "shared_permaticker"
# Every TICKERS label that lists companies. ``holdings_investor`` is left out: it lists investors.
COMPANY_LABELS = ("SEP", "stocks", "SFP", "funds", "SF1", "fundamentals", "insiders")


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
    # Set only for a rename ACTIONS doesn't list: the permaticker both symbols share, the last day the old symbol
    # changed hands before it (None if ACTIONS has none), and why the evidence can't settle it, if it can't.
    permaticker: str = field(default="", compare=False)
    old_taken: Optional[date] = field(default=None, compare=False)
    problem: str = field(default="", compare=False)

    def actions_row(self) -> str:
        """The rename's evidence, for the move logs: its ACTIONS row, or the permaticker both symbols share."""
        if self.permaticker:
            return json.dumps({
                "date": self.date.isoformat(), "evidence": SHARED_PERMATICKER, "permaticker": self.permaticker,
                "ticker": self.new, "contraticker": self.old,
            }, sort_keys=True)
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


def one_split_a_date(
    listings: Iterable[Tuple[date, Optional[float]]],
) -> List[Tuple[date, Optional[float]]]:
    """The splits that several symbols' ACTIONS rows list, one a date (ADR 0142 rule 6).

    Listings on one date with ratios within 1% are one split. If they are
    further apart, or one has no usable ratio, the split has none (None).
    ``chain_splits`` in ``ticker_identity`` is the same rule in SQL.
    """
    by_day: Dict[date, List[Optional[float]]] = defaultdict(list)
    for day, value in listings:
        by_day[day].append(value)
    splits: List[Tuple[date, Optional[float]]] = []
    for day, values in sorted(by_day.items()):
        usable = [v for v in values if v is not None and math.isfinite(v) and v > 0]
        agree = len(usable) == len(values) and max(usable) - min(usable) <= FACTOR_CHECK_TOLERANCE * max(usable)
        splits.append((day, max(usable) if agree else None))
    return splits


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
    old symbol's split actions (date, ratio), used only when there is no overlap;
    one the new symbol's contradict has no ratio (None).
    ``check_splits`` (both symbols' splits, one a date) only cross-check an overlap rescale.
    """
    result = RenameResult(rename=rename, table=table, status=NOTHING_TO_MOVE)
    candidates = [b for b in old_bars if b.date <= rename.date]
    if not candidates:
        return result

    def refuse(check: str, detail: str) -> RenameResult:
        result.status, result.check, result.detail = REFUSED, check, detail
        return result

    if rename.problem:
        return refuse(UNLISTED_UNSETTLED, rename.problem)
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

    if rename.permaticker and not overlap:
        return refuse(NO_SHARED_DAY, f"ACTIONS doesn't list this rename, and no day has a row under both {rename.old} "
                                     f"and {rename.new} to compare")
    to_move = [b for b in eligible if b.date not in new_by_date]
    if rename.permaticker and rename.old_taken:
        # The vendor files a symbol's rows under its holder of the day it sends them, so a row sent before the
        # company took the symbol can be an earlier holder's. A shared day would have compared it.
        unproven = [
            b for b in to_move if b.date < rename.old_taken and (_stored_on(b.lastupdated) or b.date) < rename.old_taken
        ]
        if unproven:
            return refuse(OWNER_UNPROVEN, f"{len(unproven)} row(s) from {unproven[0].date} were sent before "
                                          f"{rename.old} changed hands on {rename.old_taken}, so nothing shows whose "
                                          "they are")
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
                return refuse(
                    NO_SCALE_FACTOR,
                    "a split after the rows were stored has no ratio both symbols' ACTIONS rows support, "
                    "or an earlier rename may have counted it",
                )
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
    admitted: str = "admitted_tickers"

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


class NamedRenameError(ValueError):
    """A run named a rename it can't take on its own."""


def named_pairs(values: Optional[Iterable[str]]) -> Set[Tuple[str, str]]:
    """``--renames OLD:NEW ...`` as (old, new) pairs. Raises NamedRenameError for one that isn't written so."""
    pairs = set()
    for text in (t.strip().upper() for v in (values or []) for t in v.split(",") if t.strip()):
        old, _, new = (part.strip() for part in text.partition(":"))
        if not old or not new or ":" in new or old == new:
            raise NamedRenameError(f"{text} doesn't name a rename. Write it as OLD:NEW")
        pairs.add((old, new))
    return pairs


def unknown_pairs(only: Set[Tuple[str, str]], renames: Iterable[Rename]) -> List[str]:
    return [f"{old}:{new}" for old, new in sorted(only - {(r.old, r.new) for r in renames})]


T = TypeVar("T")


def approved_lines(path: Path, parse: Callable[[Any], T]) -> List[T]:
    """Every line of a ``--report`` file, read by ``parse``. Raises ValueError unless all of it can be read."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"{path} cannot be read: {error}") from error
    lines = []
    for number, raw in enumerate(text.splitlines(), 1):
        try:
            lines.append(parse(json.loads(raw)))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"{path}, line {number}, is not a line this version's --report writes") from error
    return lines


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


Read = Callable[[str, Mapping[str, Any]], Sequence[Sequence[Any]]]


def _table_stored(read: Read, name: str) -> bool:
    rows = read(
        "SELECT count() FROM system.tables WHERE database = currentDatabase() AND name = {n:String}", {"n": name})
    return bool(rows and int(rows[0][0]))


def shared_permaticker_renames(read: Read, tables: RenameTables = RenameTables()) -> List[Rename]:
    """The renames TICKERS shows and ACTIONS doesn't list, in date order.

    TICKERS keeps one row for each label and permaticker, so a renamed company has its new symbol on the price
    labels, and its old one on a fundamentals label the vendor hasn't sent again. A pair counts only when the price
    labels give the permaticker one symbol, that symbol is admitted, and ACTIONS has the pair in neither direction.
    The rename date is the first stored session after the old symbol's last bar; without one there is no rename yet.

    The next TICKERS load can remove the old symbol, so an applied rename is read back from the move log.
    """
    found = {(r.old, r.new): r for r in _logged_shared(read, tables)}
    # Without the ticker gate no symbol is known to be admitted, so there is no such rename.
    pairs = _shared_pairs(read, tables) if _table_stored(read, tables.admitted) else []
    for old, new, permaticker, first in pairs:
        if (old, new) not in found:
            rename = _dated(read, tables, old, new, permaticker, _as_date(first))
            if rename is not None:
                found[(old, new)] = rename
    return sorted(found.values(), key=lambda r: (r.date, r.old, r.new))


def _logged_shared(read: Read, tables: RenameTables) -> List[Rename]:
    """The renames the price move log holds with a shared permaticker as evidence, unless ACTIONS lists them by now."""
    if not _table_stored(read, tables.log):
        return []
    rows = read(
        "SELECT DISTINCT rename_date, old_ticker, new_ticker, JSONExtractString(actions_row, 'permaticker') "
        f"FROM {tables.log} WHERE JSONExtractString(actions_row, 'evidence') = {{evidence:String}} "
        f"AND (old_ticker, new_ticker) NOT IN (SELECT contraticker, ticker FROM {tables.actions} FINAL "
        "WHERE action = 'tickerchangefrom')",
        {"evidence": SHARED_PERMATICKER},
    )
    return [Rename(_as_date(day), str(old), str(new), permaticker=str(company)) for day, old, new, company in rows]


def _shared_pairs(read: Read, tables: RenameTables) -> Sequence[Sequence[Any]]:
    """(old, new, permaticker, the new symbol's first price date) of each pair ACTIONS lists in neither direction."""
    return read(
        f"""
        WITH listed AS (
            SELECT toString(permaticker) AS company, toString(ticker) AS symbol,
                `table` IN {{price_labels:Array(String)}} AS on_prices, firstpricedate AS first_price
            FROM {tables.tickers} FINAL
            WHERE `table` IN {{labels:Array(String)}} AND ticker != ''
        ),
        current AS (
            SELECT company, any(symbol) AS new, min(first_price) AS first_price
            FROM listed WHERE on_prices GROUP BY company HAVING uniqExact(symbol) = 1
        )
        SELECT DISTINCT l.symbol AS old, c.new AS new, c.company AS company, toString(c.first_price) AS first_price
        FROM (SELECT company, symbol FROM listed WHERE NOT on_prices) AS l
        INNER JOIN current AS c ON c.company = l.company
        WHERE l.symbol != c.new
          AND (c.company, c.new) IN (SELECT toString(permaticker), toString(ticker) FROM {tables.admitted})
          AND (l.symbol, c.new) NOT IN (
              SELECT toString(contraticker), toString(ticker) FROM {tables.actions} FINAL
              WHERE action IN ('tickerchangefrom', 'tickerchangeto'))
          AND (c.new, l.symbol) NOT IN (
              SELECT toString(contraticker), toString(ticker) FROM {tables.actions} FINAL
              WHERE action IN ('tickerchangefrom', 'tickerchangeto'))
        ORDER BY old, new
        """,
        {"price_labels": [label for labels in TABLE_LABELS.values() for label in labels], "labels": list(COMPANY_LABELS)},
    )


def _dated(
    read: Read, tables: RenameTables, old: str, new: str, permaticker: str, first: Optional[date],
) -> Optional[Rename]:
    """The pair as a rename, with its date and anything the evidence can't settle; None while no date shows it."""
    ends = [
        (_as_date(last), table) for table in PRICE_TABLES
        for count, last in read(
            f"SELECT count(), max(date) FROM {tables.price(table)} WHERE ticker = {{old:String}}", {"old": old})
        if int(count)
    ]
    if not ends:
        return None
    last, table = max(ends)
    count, session = read(
        f"SELECT count(), min(date) FROM {tables.price(table)} WHERE date > {{last:Date}}", {"last": last})[0]
    if not int(count):
        return None
    day = _as_date(session)
    taken, given_up, others = _old_symbol_history(read, tables, old, new, permaticker, first)
    sent, first_sent = read(
        f"SELECT count(), min(toDate(lastupdated)) FROM {tables.price(table)} "
        "WHERE ticker = {new:String} AND date >= {first:Date}", {"new": new, "first": first or date(1970, 1, 1)})[0]
    problem = ""
    if first is None:
        problem = f"TICKERS has no first price date for {new}"
    elif others:
        problem = f"TICKERS also lists {old} under permaticker {', '.join(others)} since {first}"
    elif given_up:
        problem = f"ACTIONS has {old} changing hands on {given_up}, after {new}'s first price date {first}"
    elif int(sent) and _as_date(first_sent) < day:
        problem = f"{new} has rows sent on {_as_date(first_sent)}, before {old} stopped on {last}"
    return Rename(day, old, new, permaticker=permaticker, old_taken=taken, problem=problem)


def _old_symbol_history(
    read: Read, tables: RenameTables, old: str, new: str, permaticker: str, first: Optional[date],
) -> Tuple[Optional[date], Optional[date], List[str]]:
    """What else is known of the old symbol.

    Returns the last day this company took it, the last day since the company's first price that another change of
    hands is listed, and the other permatickers TICKERS lists under it since then.
    """
    since = first or date(1970, 1, 1)
    taken: Optional[date] = None
    other: Optional[date] = None
    for day, action, ticker in read(
        f"SELECT date, action, ticker FROM {tables.actions} FINAL "
        "WHERE action IN ('tickerchangefrom', 'tickerchangeto') AND contraticker = {old:String} ORDER BY date",
        {"old": old},
    ):
        if str(action) == "tickerchangeto" and str(ticker) in (old, new):
            taken = _as_date(day)
        elif _as_date(day) >= since:
            other = _as_date(day)
    companies = {
        str(company) for company, last in read(
            f"SELECT toString(permaticker), lastpricedate FROM {tables.tickers} FINAL "
            "WHERE ticker = {old:String} AND `table` IN {labels:Array(String)}",
            {"old": old, "labels": list(COMPANY_LABELS)},
        )
        if str(company) != permaticker and (_as_date(last) is None or _as_date(last) >= since)
    }
    return taken, other, sorted(companies)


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
        # The symbols whose rows earlier renames may have moved to a (table, symbol).
        self._arrived: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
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
        """Every rename ACTIONS lists, then those only TICKERS shows (``shared_permaticker_renames``)."""
        rows = self._query(
            f"SELECT date, ticker, contraticker, min(name), min(contraname) FROM {self.tables.actions} FINAL "
            "WHERE action = 'tickerchangefrom' AND ticker != '' AND contraticker != '' "
            "AND ticker != contraticker GROUP BY date, ticker, contraticker ORDER BY date, ticker, contraticker"
        )
        listed = [
            Rename(date=_as_date(d), old=str(old), new=str(new), name=str(name or ""), contraname=str(cname or ""))
            for d, new, old, name, cname in rows
        ]
        return listed + shared_permaticker_renames(self._query, self.tables)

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
            for table, _, old, new in sorted(self._applied, key=lambda a: a[1:]):  # the order they were applied in
                self._arrive(table, old, new)

    def _arrive(self, table: str, old: str, new: str) -> None:
        self._arrived[(table, new)] |= {old} | self._arrived[(table, old)]

    def _table_exists(self, name: str) -> bool:
        return _table_stored(self._query, name)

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
        if rename.permaticker:
            return next((l for l in listings.get(rename.new, []) if l.permaticker == rename.permaticker), None)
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

    def _splits_for(
        self, table: str, rename: Rename, security: Optional[Listing],
    ) -> List[Tuple[date, Optional[float]]]:
        """The splits that give the factor when no shared day proves one; ``split_factor`` keeps those a row lacks.

        They are the old symbol's (ADR 0024, rule 3). A split the new symbol lists on another date, or with
        another ratio, has no usable ratio (None), unless it is known to be another company's. Nor has one
        also listed under a symbol whose rows were moved to the old one: those rows keep their stored day, so
        nothing shows whether that move counted it. Nor has one the old symbol lists after the rename, unless
        TICKERS lists only another company under it that day: then it is that company's, and is left out.
        """
        old = [
            s for s in self._splits.get(rename.old, [])
            if s[0] <= rename.date or not self._only_another_listed(rename.old, security, s[0])
        ]
        new = [s for s in self._splits.get(rename.new, []) if not self._another_companys(rename, security, s[0])]
        counted = {day for symbol in self._arrived[(table, rename.old)] for day, _ in self._splits.get(symbol, [])}
        usable = {day for day, _ in old if day <= rename.date} - counted
        return [(day, ratio if day in usable else None) for day, ratio in one_split_a_date(old + new)]

    def _only_another_listed(self, symbol: str, security: Optional[Listing], day: date) -> bool:
        listed = {
            listing.permaticker for table in PRICE_TABLES
            for listing in self._listings[table].get(symbol, []) if listing.covers(day)
        }
        return security is not None and bool(listed) and security.permaticker not in listed

    def _another_companys(self, rename: Rename, security: Optional[Listing], day: date) -> bool:
        """Whether a split the new symbol lists on ``day`` is known not to be the renamed company's.

        It is once ACTIONS has the company giving the symbol up before that day, unless TICKERS still lists
        the company under it then. Before the rename it could be an earlier holder's or the company's own,
        which the vendor files under its later symbol, so nothing can tell.
        """
        if security is None or not any(rename.date < r.date < day for r in self._renames_from.get(rename.new, [])):
            return False
        return not any(
            listing.permaticker == security.permaticker and listing.covers(day)
            for table in PRICE_TABLES for listing in self._listings[table].get(rename.new, [])
        )

    # run

    def run(
        self, renames: Optional[Sequence[Rename]] = None, *, tickers: Optional[Set[str]] = None,
        only: Optional[Set[Tuple[str, str]]] = None,
    ) -> List[RenameResult]:
        """Plan or apply the renames. ``only`` keeps the run to these (old, new) pairs, and adds no linked rename.

        Without ``only``, a rename ACTIONS doesn't list is checked and reported, and never moved.
        """
        if only is not None:
            return self._run(renames, tickers=tickers, only=only)
        known = list(renames if renames is not None else self.distinct_renames())
        results = self._run([r for r in known if not r.permaticker], tickers=tickers)
        return results + self._report_unlisted(known, tickers)

    def _report_unlisted(self, renames: Sequence[Rename], tickers: Optional[Set[str]]) -> List[RenameResult]:
        """What a run that names them would do with the renames ACTIONS doesn't list. It only reads."""
        named = chain_symbols(renames, tickers) if tickers else None
        unlisted = {r for r in renames if r.permaticker and (named is None or {r.old, r.new} & named)}
        if not unlisted:
            return []
        reader = PriceRenamer(self.client, tables=self.tables, settings=self.settings)
        found = reader._run(renames, tickers={symbol for r in unlisted for symbol in (r.old, r.new)})
        results = [r for r in found if r.rename in unlisted]
        for result in results:
            # ``detail`` on a logged one: a stopped run left its backed-up rows under the old symbol.
            if result.status == APPLIED or (result.status == ALREADY_APPLIED and result.detail):
                result.status = NEEDS_NAMING
        return results

    def _run(
        self, renames: Optional[Sequence[Rename]] = None, *, tickers: Optional[Set[str]] = None,
        only: Optional[Set[Tuple[str, str]]] = None,
    ) -> List[RenameResult]:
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

        if only is not None:
            self._check_named(only, all_renames)

        # The renames that can find stored rows: the old symbol has rows, or
        # an earlier rename may have moved rows to it (a chain).
        if tickers:
            tickers = chain_symbols(all_renames, tickers)
        self._work = []
        reachable = {table: set(self._stored[table]) for table in PRICE_TABLES}
        for rename in all_renames:
            if tickers and not ({rename.old, rename.new} & tickers):
                continue
            if only is not None and (rename.old, rename.new) not in only:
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

    def _check_named(self, only: Set[Tuple[str, str]], renames: Sequence[Rename]) -> None:
        """Raise NamedRenameError for a named pair that is no rename, or that must wait for one that isn't named.

        An earlier rename to a named one's old symbol would, run later, put its rows on a symbol that has moved on.
        """
        unknown = unknown_pairs(only, renames)
        if unknown:
            raise NamedRenameError(f"No rename is known for {', '.join(unknown)}")
        for later in (r for r in renames if (r.old, r.new) in only):
            earlier = self._waiting_before(later, only, renames)
            if earlier:
                raise NamedRenameError(
                    f"{later.old}:{later.new} must follow {earlier.old}:{earlier.new}, which still has rows to move. "
                    "Name both"
                )

    def _waiting_before(
        self, later: Rename, only: Set[Tuple[str, str]], renames: Sequence[Rename],
    ) -> Optional[Rename]:
        """The unnamed rename, if any, that would bring rows to ``later``'s old symbol, at once or through others.

        One that its checks refuse brings none, so it holds nothing back.
        """
        for earlier in (r for r in renames if r.new == later.old and r.date <= later.date and r != later):
            if (earlier.old, earlier.new) in only:
                continue  # it is checked as a named one
            for table in PRICE_TABLES:
                if (
                    earlier.old in self._stored[table]
                    and (table, earlier.date, earlier.old, earlier.new) not in self._applied
                    and self._plan(table, earlier, renames).status == APPLIED
                ):
                    return earlier
            further = self._waiting_before(earlier, only, [r for r in renames if r != earlier])
            if further:
                return further
        return None

    def _plan(self, table: str, rename: Rename, renames: Sequence[Rename]) -> RenameResult:
        security = self._security(table, rename, renames)
        return plan_rename(
            rename,
            table,
            self._bars_for(table, rename.old),
            self._bars_for(table, rename.new),
            security,
            self._listings[table].get(rename.old, []),
            self._splits_for(table, rename, security),
            one_split_a_date(self._splits.get(rename.old, []) + self._splits.get(rename.new, [])),
        )

    def _run_work(self, all_renames: Sequence[Rename], last_use: Dict[Tuple[str, str], int]) -> List[RenameResult]:
        results: List[RenameResult] = []
        for index, table, rename in self._work:
            self._position = index
            if rename.old not in self._stored[table]:
                continue
            if (table, rename.date, rename.old, rename.new) in self._applied:
                results.append(self._finish(table, rename))
                continue
            result = self._plan(table, rename, all_renames)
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
        # Even with no row moved: a run that stopped before its log row may have moved them.
        self._arrive(table, rename.old, rename.new)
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
        """One lightweight DELETE, submitted and polled (``ch_deletes.delete_and_wait``)."""
        ch_deletes.delete_and_wait(
            self.client, self._query, price_table, where, params,
            rerun_hint="then rerun; the logged renames are finished by the rerun",
        )

    def _unfinished_deletes(self, price_table: str) -> Dict[str, str]:
        return ch_deletes.unfinished_deletes(self._query, price_table)

    def _wait_for_deletes(self, price_table: str, ids: Set[str]) -> None:
        ch_deletes.wait_for_deletes(
            self._query, price_table, ids,
            rerun_hint="then rerun; the logged renames are finished by the rerun",
        )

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


def last_moved_dates(results: Sequence[RenameResult], table: str) -> Dict[str, date]:
    """The last date each applied rename moved under its new symbol: the row after it is where the two histories meet."""
    last: Dict[str, date] = {}
    for result in results:
        if result.table == table and result.status == APPLIED and result.moved:
            day = max(bar.date for bar in result.moved)
            last[result.rename.new] = max(day, last.get(result.rename.new, day))
    return last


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
        # Each one ACTIONS doesn't list is a person's decision, so those are never cut short.
        shown = refused[:limit] + [r for r in refused[limit:] if r.rename.permaticker]
        for r in shown:
            lines.append(f"  {r.table} {r.rename.old} -> {r.rename.new} ({r.rename.date}): {r.check}: {r.detail}")
        if len(refused) > len(shown):
            lines.append(f"  ... {len(refused) - len(shown)} more; --report FILE writes every result, or raise --limit")
    unnamed = [r for r in results if r.status == NEEDS_NAMING]
    if unnamed:  # never cut short: a person decides on each one
        lines.append(
            f"Not moved, because ACTIONS doesn't list the rename and only TICKERS shows it: {len(unnamed)}. "
            "Check each one, then move it with sigmarail-price-renames --renames OLD:NEW --apply"
        )
        for r in unnamed:
            lines.append(
                f"  {r.table} {r.rename.old} -> {r.rename.new} ({r.rename.date}), permaticker {r.rename.permaticker}: "
                + (r.detail or f"would move {len(r.moved)} row(s) and remove {len(r.superseded)} superseded")
            )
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
    from sigmarail.price_adjustment import AdjustmentError, check_joins, check_open, finish_open_runs, price_writer

    parser = argparse.ArgumentParser(
        description=(
            "Apply renames to stored SEP/SFP history (ADR 0024). Read-only unless --apply. A rename that ACTIONS "
            "doesn't list is only reported, unless --renames names it."
        ),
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
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--tickers", nargs="+", help="Only renames involving these symbols, and those linked to them")
    limit.add_argument("--renames", nargs="+", metavar="OLD:NEW", help=(
        "Only these renames, and no linked one. A rename that ACTIONS doesn't list moves only when it is named here"
    ))
    parser.add_argument("--report", type=Path, help="Also write every result as JSON lines to this file")
    parser.add_argument("--limit", type=int, default=25, help="Rows per section in the printed report")
    args = parser.parse_args(argv)
    process_shared_args(args)
    try:
        only = named_pairs(args.renames)
    except NamedRenameError as error:
        print(f"No row was moved. {error}.", file=sys.stderr)
        return 2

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
        writer = price_writer(client) if args.apply else nullcontext()
        tickers = {t.strip().upper() for v in (args.tickers or []) for t in v.split(",") if t.strip()}
        with writer:
            if args.apply:  # a load that stopped part-way still has rows to rescale under the old symbols (ADR 0131)
                for table in PRICE_TABLES:
                    finish_open_runs(client, table)
            results = renamer.run(tickers=tickers or None, only=only or None)
        print(report(results, applied=args.apply, limit=args.limit), flush=True)
        if args.report:
            with args.report.open("w", encoding="utf-8") as fh:
                for r in results:
                    fh.write(json.dumps(r.summary()) + "\n")
        broken = False
        if args.apply:
            for table in PRICE_TABLES:
                joins = check_joins(client, table, last_moved_dates(results, table))
                joins.add(check_open(client, table, {r.rename.new for r in results}))  # found when it was moved before
                if joins.problems:
                    print(joins.text(table), flush=True)
                broken = broken or bool(joins.problems)
        return 1 if broken else 0  # a join on two bases, new or found before
    except NamedRenameError as error:
        print(f"No row was moved. {error}.", file=sys.stderr)
        return 2
    except AdjustmentError as error:  # another price writer is at work, or a stopped load needs a person
        print(f"No row was moved. {error}.", file=sys.stderr)
        return 2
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
