"""Load a sep/sfp file and carry the vendor's restatement to the stored rows older than it (ADR 0131).

The vendor serves about five years. When a split, dividend or spinoff restates a ticker it re-sends the
served rows, and the stored rows older than those would stay on the previous basis. Every write of a
sep/sfp file goes through :func:`load_prices`:

1. The file is loaded into ``<table>_incoming``.
2. On the dates both copies have, the new prices are divided by the stored ones. The ratio is the vendor's own
   adjustment. It counts only when it is one factor and a recorded split, dividend or spinoff explains it;
   otherwise the ticker is held: its older rows stay, and every load reports it (:func:`decide`).
3. The factors and a copy of every older row they change are saved, and the run is marked ``ready``.
4. The file is loaded into the price table.
5. The older rows are written again, scaled **from the saved copy**, and the run is marked ``done``.

**Exactly once.** Until ``ready`` the price table is untouched, so a stopped run is simply abandoned. From
``ready`` on, :func:`finish_open_runs` repeats steps 4 and 5; both write the same values however often
they run, because step 5 never reads a row it wrote. Every price write starts by finishing open runs.

One process writes prices at a time (:func:`price_writer`); a second one is refused.

``closeunadj`` and ``lastupdated`` stay as stored. At an equal ``lastupdated`` the ReplacingMergeTree keeps
the row inserted last, so the scaled copy replaces the old one without moving the download's cursor.
"""

from __future__ import annotations

import json
import logging
import math
import tempfile
import threading
from bisect import bisect_left
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)

PRICE_TABLES = frozenset({"sep", "sfp"})
COLUMNS = "ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated"
#: Months written per INSERT: each monthly partition is one part per block, and the server allows 100.
MONTHS_PER_INSERT = 48
#: Fewer shared dates than this need the step at the edge to confirm the factor.
MIN_PAIRS = 3
#: The vendor stores prices to three decimals: half a unit at most, 0.000289 as a standard deviation.
HALF_UNIT = 0.0005
UNIT_SD = 0.001 / math.sqrt(12)
#: ``actions`` can lack an event of the last few days, so a step this recent is judged later.
PENDING_DAYS = 5
RECENT_DAYS = 14
KEEP_SAVED_DAYS = 14
_CHUNK = 500
#: The previous row is first looked for within this many days of the edge, so few partitions are read.
_NEAR_DAYS = 400


class AdjustmentError(RuntimeError):
    """The stored rows could not be put on the vendor's basis, so nothing more is written to the table."""


class PriceWriterBusy(AdjustmentError):
    """Another process is writing prices."""


# --- one writer ---------------------------------------------------------------------

_held_locks: Set[Tuple[str, int]] = set()  # (path, thread)


@contextmanager
def price_writer(client: Any) -> Iterator[None]:
    """Be the only process that writes this database's prices, or raise :class:`PriceWriterBusy`.

    The lock is a file beside the daily update's, on the volume the data containers share; without that folder it
    is in the machine's temporary folder. The system frees it when the process ends, however it ends. A
    call inside another one goes through.
    """
    import fcntl

    from sigmarail.price_renames import daily_update_lock_path

    server, database = client.query("SELECT toString(serverUUID()), currentDatabase()").result_rows[0]
    daily = daily_update_lock_path()
    folder = daily.parent if daily else Path(tempfile.gettempdir())
    path = folder / f".sigmarail-price-writer-{str(server)[:8]}-{database}.lock"
    mine = (str(path), threading.get_ident())
    if mine in _held_locks:
        yield
        return
    folder.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise PriceWriterBusy(f"another process is writing prices (it holds {path}). Nothing was changed: "
                                  "run this again when it has ended") from None
        _held_locks.add(mine)
        try:
            yield
        finally:
            _held_locks.discard(mine)


# --- the factor ---------------------------------------------------------------


@dataclass(frozen=True)
class Estimate:
    """The ratio of new to stored prices, and its standard error from rounding alone."""

    factor: float
    error: float


def _allowed(new: float, old: float) -> float:
    """How far rounding alone can move new/old, as a share of it."""
    return 1.2 * HALF_UNIT * (1 / new + 1 / old) + 1e-9


def estimate(pairs: Sequence[Tuple[float, float]]) -> Optional[Estimate]:
    """The one factor between (new, stored) prices, or None when any date differs from it by more than rounding."""
    if all(new == old for new, old in pairs):
        return Estimate(1.0, 0.0)
    distinct = set(pairs)  # a price that stands still is rounded the same way every day
    new_sum, old_sum = sum(n for n, _ in distinct), sum(o for _, o in distinct)
    factor = new_sum / old_sum
    error = factor * UNIT_SD * math.sqrt(len(distinct)) * math.hypot(1 / new_sum, 1 / old_sum)
    if any(abs(n / o / factor - 1) > _allowed(n, o) + 4 * error / factor for n, o in distinct):
        return None
    return Estimate(factor, error)


def _whole_split(factor: float, error: float) -> float:
    """The simple ratio a split has, when the measured factor is within rounding of one."""
    near = Fraction(factor).limit_denominator(100) if factor >= 1 else (
        1 / Fraction(1 / factor).limit_denominator(100))
    return float(near) if abs(float(near) / factor - 1) <= 4 * error / factor + 1e-12 else factor


# --- the step between two rows --------------------------------------------------


@dataclass(frozen=True)
class Bar:
    date: date
    close: float
    closeadj: float
    closeunadj: float
    stamp: Any = None

    @property
    def usable(self) -> bool:
        return all(math.isfinite(p) and p > 0 for p in (self.close, self.closeadj, self.closeunadj))


@dataclass(frozen=True)
class Events:
    """The day's ``actions``. A day with none has the defaults."""

    dividend: float = 0.0
    split: float = 1.0
    unsure: bool = False  # a change of ADR ratio, or a spinoff without its value: the step's size is not known


@dataclass(frozen=True)
class Step:
    px: float
    tr: float
    px_clean: bool
    tr_clean: bool

    @property
    def clean(self) -> bool:
        return self.px_clean and self.tr_clean

    @property
    def size(self) -> float:
        return abs(math.log(self.px)) + abs(math.log(self.tr))


def dividend_steps(bar: Bar, events: Events) -> Tuple[float, float]:
    """The closeadj/close step a dividend makes, as 1 + dividend / close of the ex-day.

    That is the vendor's formula. Most dividends in ``actions`` are adjusted for later splits, so they go with
    ``close``; a few tickers' are as traded and go with ``closeunadj``.
    """
    return 1 + events.dividend / bar.close, 1 + events.dividend / bar.closeunadj


def step(prev: Bar, bar: Bar, events: Events = Events(), *, basis: Optional[int] = None) -> Step:
    """What is left of the step from ``prev`` to ``bar`` once the day's events are taken out: 1 and 1 when nothing is.

    ``closeunadj`` is never restated, so close/closeunadj moves only by a split, and closeadj/close only by a
    dividend. ``basis`` picks the dividend's price (0 close, 1 closeunadj); without it the closer one counts.
    """
    px = (bar.close / bar.closeunadj) / (prev.close / prev.closeunadj) / events.split
    moved = (bar.closeadj / bar.close) / (prev.closeadj / prev.close)
    options = [moved / d for d in dividend_steps(bar, events)]
    tr = options[basis] if basis is not None else min(options, key=lambda r: abs(math.log(r)))
    round_px = HALF_UNIT * (1 / bar.close + 1 / bar.closeunadj + 1 / prev.close + 1 / prev.closeunadj)
    round_tr = HALF_UNIT * (1 / bar.close + 1 / bar.closeadj + 1 / prev.close + 1 / prev.closeadj)
    # ``actions`` rounds dividends too, and may differ from the amount the vendor used by up to 2%.
    allow_tr = 1.2 * round_tr + 1e-4 + 0.02 * (abs(max(dividend_steps(bar, events)) - 1) if basis is None
                                             else abs(dividend_steps(bar, events)[basis] - 1))
    allow_px = 1.2 * round_px + 1e-4
    return Step(px, tr, events.unsure or abs(px - 1) <= allow_px, events.unsure or abs(tr - 1) <= allow_tr)


# --- what to do with one ticker -------------------------------------------------


@dataclass(frozen=True)
class Event:
    """One row of ``actions``, with the prices of the first session on or after its date."""

    date: date
    action: str
    value: float
    close: float
    closeunadj: float


def explained(price: Estimate, total: Estimate, events: Sequence[Event]) -> Optional[Tuple[float, float]]:
    """The factors (close, closeadj) if ``events``, all of them, account for the measured ones; else None.

    A split of v divides older prices by v. A dividend, or a spinoff's recorded value, multiplies older closeadj by
    1 / (1 + value / close). An ADR ratio change multiplies prices by its value, or leaves them. A spinoff without
    a value explains nothing, because its size is not known. A factor that no event asks for is exactly 1.
    """
    prices, adjusted, traded, size, rounded = [1.0], 1.0, 1.0, 0.0, 0.0
    for e in events:
        if e.action == "split" and e.value > 0:
            prices = [p / e.value for p in prices]
        elif e.action == "adrratiosplit" and e.value > 0:
            prices = [q for p in prices for q in (p * e.value, p)]
        elif e.action in ("dividend", "spinoffdividend") and e.value > 0:
            if not (e.close > 0 and e.closeunadj > 0):
                return None
            adjusted /= 1 + e.value / e.close
            traded /= 1 + e.value / e.closeunadj
            size += e.value / e.close
            rounded += HALF_UNIT / e.close
    noise = 4 * price.error / price.factor
    px = next((1.0 if p == 1 else _whole_split(price.factor, price.error) for p in prices
               if abs(price.factor / p - 1) <= noise + (1e-3 if p != 1 else 0)), None)  # 1 for 15 is recorded as 0.0667
    if px is None:
        return None
    ratio = total.factor / price.factor
    noise = 4 * math.hypot(price.error / price.factor, total.error / total.factor)
    allow = noise + 0.02 * size + rounded
    for want in (adjusted, traded):
        if abs(ratio / want - 1) <= allow:
            if want == 1:
                return px, px
            # The vendor's own number, unless rounding hides it more than ``actions`` rounds its value.
            return px, px * (ratio if noise <= 0.08 * abs(1 - want) else want)
    return None


def _without_value(events: Sequence[Event]) -> str:
    """The spinoffs among ``events`` that have no recorded value, for the note of a held ticker."""
    valued = {e.date for e in events if e.action == "spinoffdividend" and e.value > 0}
    days = sorted({e.date for e in events if e.action == "spinoff"} - valued)
    return "".join(f": the spinoff of {d} is recorded without its value" for d in days[:1])


@dataclass(frozen=True)
class Factor:
    ticker: str
    from_date: date
    to_date: date
    px: float
    tr: float
    shared: int
    status: str
    note: str = ""
    evidence: str = ""  # what a held ticker was judged on, so that a later load can judge it again

    def row(self, run_id: str, table: str) -> List[Any]:
        return [run_id, table, self.ticker, self.from_date, self.to_date, self.px, self.tr, self.shared, self.status,
                self.note, self.evidence]


BEGINNING = date(1970, 1, 1)
#: (date, new close, stored close, new closeadj, stored closeadj, new closeunadj, stored closeunadj)
Pair = Tuple[date, float, float, float, float, float, float]


def _changed(p: Pair) -> bool:
    return p[1] != p[2] or p[3] != p[4]


def decide(ticker: str, pairs: Sequence[Pair], prev: Bar, stored: Optional[Bar], incoming: Bar, events: Events,
           later: Sequence[Event]) -> Optional[Factor]:
    """The factor for the ticker's rows older than ``incoming``, its oldest row in the file; None when nothing changes.

    ``pairs`` are the dates both copies have, oldest first. ``prev`` is the stored row before the edge and ``stored``
    the edge's own stored row, both as they were before the load; ``events`` are the edge's. ``later`` are the
    events after the first shared date, up to the ticker's newest row in the file.

    An event restates every row before its date, so the older rows take the factor of the oldest shared dates. Those
    must agree on one factor up to an event's date or to the last shared date, and the events from there on must
    account for it. A wrong factor would spoil good history, so anything else is held.
    """
    edge = incoming.date
    both = [p for p in (prev, incoming) if p.usable]
    before = step(prev, stored, events) if stored and stored.usable and prev.usable else None
    unscaled = step(prev, incoming, events) if len(both) == 2 else None

    def result(status: str, note: str = "", px: float = 1.0, tr: float = 1.0, shared: int = len(pairs)) -> Factor:
        return Factor(ticker, BEGINNING, edge, px, tr, shared, status, note)

    if not pairs:
        return result("unshared", "no date is in both copies, so nothing was measured")
    if before and not before.clean and unscaled and unscaled.clean:
        return result("correction", "the older rows already fit the corrected ones")
    untouched = len(pairs) >= MIN_PAIRS and not any(map(_changed, pairs[:MIN_PAIRS]))
    if any(abs(p[5] - p[6]) > 2.2 * HALF_UNIT for p in pairs):
        # An adjustment never changes the traded price, so the vendor corrected rows here.
        return None if untouched else result("held", "the vendor changed the traded price of shared dates")
    dates = [p[0] for p in pairs]
    ends = {len(pairs)} | {bisect_left(dates, e.date) for e in later if e.date <= dates[-1]}
    one = found = None
    fits = untouched
    part = pairs
    for end in sorted(ends, reverse=True):
        part = pairs[:end]
        if not any(map(_changed, part)):
            fits = True
            break
        price, total = estimate([p[1:3] for p in part]), estimate([p[3:5] for p in part])
        if price is None or total is None:
            continue
        one = one or (price, total)
        found = explained(price, total, [e for e in later if e.date > part[-1][0]])
        if found:
            break
    if found is None and not fits:
        return result("held", "the new and stored prices differ by no one factor" if one is None else
                      f"no recorded split, dividend or spinoff explains close x{one[0].factor:.6g} and "
                      f"closeadj x{one[1].factor:.6g}{_without_value(later)}")
    if found is None or found == (1.0, 1.0):
        return None
    px, tr = found
    scaled = step(Bar(prev.date, prev.close * px, prev.closeadj * tr, prev.closeunadj), incoming, events) if unscaled else None
    if len(part) < MIN_PAIRS and not (before and before.clean and scaled and scaled.clean and not unscaled.clean):
        return result("held", f"only {len(part)} shared date(s), and the step at the edge does not confirm them",
                      shared=len(part))
    if scaled and not scaled.clean and (before is None or before.clean):
        return result("held", f"close x{px:.6g} and closeadj x{tr:.6g} would leave a step at the edge", shared=len(part))
    return result("apply", "", px, tr, len(part))


# --- ClickHouse -----------------------------------------------------------------


def _q(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _d(day: date) -> str:
    return f"toDate('{day.isoformat()}')"


def incoming_table(table: str) -> str:
    return f"{table}_incoming"


def _checked(table: str) -> str:
    table = table.lower().strip()
    if table not in PRICE_TABLES:
        raise ValueError(f"not a price table: {table}")
    return table


def ensure_tables(client: Any) -> None:
    from sigmarail.sql_script import split_sql_statements

    path = Path(__file__).resolve().parent / "sql" / "operations" / "price_adjustments.sql"
    for statement in split_sql_statements(path.read_text(encoding="utf-8")):
        client.command(statement)


def _ensure_incoming(client: Any, table: str) -> None:
    # No partitions: a file of a few rows over many years must load at the server's default limits.
    client.command(f"CREATE TABLE IF NOT EXISTS {incoming_table(table)} AS {table} "
                   "ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)")


def _exists(client: Any, table: str) -> bool:
    return bool(client.query(f"EXISTS TABLE {table}").result_rows[0][0])


def _count(client: Any, sql: str) -> int:
    return int(client.query(sql).result_rows[0][0])


def month_windows(first: date, last: date, months: int = MONTHS_PER_INSERT) -> List[Tuple[date, date]]:
    """Half-open windows of at most ``months`` calendar months covering first..last."""
    out: List[Tuple[date, date]] = []
    at, stop = first.year * 12 + first.month - 1, last.year * 12 + last.month
    while at < stop:
        end = min(at + months, stop)
        out.append((date(at // 12, at % 12 + 1, 1), date(end // 12, end % 12 + 1, 1)))
        at = end
    return out


def _chunks(items: Sequence[Any]) -> Iterable[Sequence[Any]]:
    for i in range(0, len(items), _CHUNK):
        yield items[i:i + _CHUNK]


Edge = Tuple[str, date]


def _values(edges: Sequence[Edge]) -> str:
    return "values('ticker String, edge Date', " + ", ".join(f"({_q(t)}, '{d}')" for t, d in edges) + ")"


def _names(tickers: Iterable[str]) -> str:
    return ", ".join(_q(t) for t in sorted(set(tickers)))


def _rows_before(client: Any, table: str, edges: Sequence[Edge], since: Optional[date]) -> Dict[Edge, Bar]:
    after = f" AND date >= {_d(since)}" if since else ""
    return {(r[0], r[1]): Bar(*r[2]) for r in client.query(
        "SELECT e.ticker, e.edge, argMax((p.date, p.close, p.closeadj, p.closeunadj, p.lastupdated), p.date) "
        f"FROM (SELECT * FROM {table} FINAL WHERE ticker IN ({_names(t for t, _ in edges)}) "
        f"AND date < {_d(max(d for _, d in edges))}{after}) AS p "
        f"INNER JOIN {_values(edges)} AS e ON e.ticker = p.ticker WHERE p.date < e.edge GROUP BY e.ticker, e.edge"
    ).result_rows}


def read_edges(client: Any, table: str, edges: Iterable[Edge], *, current: Optional[str] = None
               ) -> Dict[Edge, Tuple[Optional[Bar], Optional[Bar], Events]]:
    """For each (ticker, date): the stored row before it, the row on it (from ``current``, default the price table) and its events."""
    found: Dict[Edge, Tuple[Optional[Bar], Optional[Bar], Events]] = {}
    for chunk in _chunks(sorted(set(edges), key=lambda e: (e[1], e[0]))):
        prevs = _rows_before(client, table, chunk, max(BEGINNING, chunk[0][1] - timedelta(days=_NEAR_DAYS)))
        far = [e for e in chunk if e not in prevs]
        if far:
            prevs.update(_rows_before(client, table, far, None))
        values, names = _values(chunk), _names(t for t, _ in chunk)
        bars = {(r[0], r[1]): Bar(*r[1:]) for r in client.query(
            f"SELECT ticker, date, close, closeadj, closeunadj, lastupdated FROM {current or table} FINAL "
            f"WHERE (ticker, date) IN (SELECT ticker, edge FROM {values})").result_rows}
        events = {(r[0], r[1]): Events(float(r[2]), float(r[3]), bool(r[4])) for r in client.query(
            f"SELECT ticker, date, {EVENT_COLUMNS} FROM ({ACTION_ROWS.format(where=f'upper(ticker) IN ({names})')}) "
            f"WHERE (ticker, date) IN (SELECT ticker, edge FROM {values}) GROUP BY ticker, date").result_rows}
        for edge in chunk:
            found[edge] = (prevs.get(edge), bars.get(edge), events.get(edge, Events()))
    return found


def read_events(client: Any, table: str, spans: Dict[str, Tuple[date, date]], *, incoming: Optional[str] = None
                ) -> Dict[str, List[Event]]:
    """Each ticker's recorded events after the span's first date up to its last, with the prices of their session.

    Those are the first row on or after the event's date, from ``incoming`` where it has that date.
    """
    found: Dict[str, List[Event]] = {}
    for chunk in _chunks(sorted(spans)):
        names = _names(chunk)
        since = _d(min(spans[t][0] for t in chunk))
        bars = f"SELECT ticker, date, close, closeunadj, 0 AS newer FROM {table} FINAL WHERE ticker IN ({names}) AND date > {since}"
        if incoming:
            bars += (f" UNION ALL SELECT ticker, date, close, closeunadj, 1 AS newer FROM {incoming} FINAL "
                     f"WHERE ticker IN ({names}) AND date > {since}")
        for ticker, day, action, value, close, closeunadj in client.query(
                "SELECT a.ticker, a.date, a.action, a.value, b.c, b.u FROM ("
                "SELECT ticker, date, action, ifNull(value, 0) AS value FROM ("
                f"{ACTION_ROWS.format(where=f'upper(ticker) IN ({names}) AND date > {since}')})) AS a "
                "ASOF LEFT JOIN (SELECT toString(ticker) AS ticker, date, argMax(close, newer) AS c, "
                f"argMax(closeunadj, newer) AS u FROM ({bars}) GROUP BY ticker, date) AS b "
                "ON b.ticker = a.ticker AND b.date >= a.date ORDER BY a.ticker, a.date, a.action").result_rows:
            if spans[ticker][0] < day <= spans[ticker][1]:
                found.setdefault(ticker, []).append(Event(day, action, float(value), close, closeunadj))
    return found


#: The vendor sends some actions twice, differing only in contraticker; each counts once (#1421).
ACTION_ROWS = ("SELECT DISTINCT upper(ticker) AS ticker, date, toString(action) AS action, toFloat64(value) AS value "
               "FROM actions FINAL WHERE {where} AND action IN "
               "('dividend', 'split', 'adrratiosplit', 'spinoff', 'spinoffdividend')")
#: ``spinoffdividend`` is a spinoff's worth per share, which adjusts closeadj as a dividend does; ``spinoff`` is only
#: the number of shares.
EVENT_COLUMNS = ("sumIf(ifNull(value, 0), action IN ('dividend', 'spinoffdividend')) AS dividend, "
                 "arrayProduct(arrayPushFront(groupArrayIf(assumeNotNull(value), action = 'split' AND ifNull(value, 0) > 0), 1.)) "
                 "AS split, "
                 "countIf(action = 'adrratiosplit') > 0 OR (countIf(action = 'spinoff') > 0 AND "
                 "countIf(action = 'spinoffdividend' AND ifNull(value, 0) > 0) = 0) AS unsure")


# --- one file --------------------------------------------------------------------


@dataclass
class Report:
    """What a load did to one table's older rows, and the tickers a person has to look at."""

    loaded: bool = True
    adjusted: List[str] = field(default_factory=list)
    held: List[str] = field(default_factory=list)
    new_breaks: List[str] = field(default_factory=list)
    open_breaks: List[str] = field(default_factory=list)

    def add(self, other: "Report") -> None:
        self.loaded = self.loaded and other.loaded
        for name in ("adjusted", "held", "new_breaks", "open_breaks"):
            mine = getattr(self, name)
            mine.extend(x for x in getattr(other, name) if x not in mine)
        self.open_breaks = [x for x in self.open_breaks if x not in self.new_breaks]

    @property
    def problems(self) -> List[str]:
        return self.held + self.new_breaks + self.open_breaks

    @property
    def tickers(self) -> List[str]:
        """The tickers of the problems: each problem's text starts with its ticker."""
        return sorted({x.split()[0] for x in self.problems})

    def text(self, table: str) -> str:
        def some(items: List[str]) -> str:
            return "; ".join(items[:20]) + (f"; and {len(items) - 20} more" if len(items) > 20 else "")

        lines = [f"OLDER {table.upper()} ROWS: {len(self.adjusted)} ticker(s) put on the vendor's new basis"]
        if self.held:
            lines.append(f"  HELD, older rows not changed, {len(self.held)} ticker(s): {some(self.held)}")
        if self.new_breaks:
            lines.append(f"  NEW PRICE BREAKS, {len(self.new_breaks)}: {some(self.new_breaks)}")
        if self.open_breaks:
            lines.append(f"  Price breaks still open, {len(self.open_breaks)}: {some(self.open_breaks)}")
        return "\n".join(lines)


def _evidence(pairs: Sequence[Pair], prev: Bar, stored: Optional[Bar], incoming: Bar, newest: date) -> str:
    def bar(b: Optional[Bar]) -> Optional[List[Any]]:
        return b and [b.date.isoformat(), b.close, b.closeadj, b.closeunadj]

    return json.dumps({"pairs": [[p[0].isoformat(), *p[1:]] for p in pairs], "prev": bar(prev), "stored": bar(stored),
                       "incoming": bar(incoming), "newest": newest.isoformat()})


def _from_evidence(text: str) -> Tuple[List[Pair], Bar, Optional[Bar], Bar, date]:
    def bar(b: Optional[List[Any]]) -> Any:
        return b and Bar(date.fromisoformat(b[0]), *b[1:])

    said = json.loads(text)
    return ([(date.fromisoformat(p[0]), *p[1:]) for p in said["pairs"]], bar(said["prev"]), bar(said["stored"]),
            bar(said["incoming"]), date.fromisoformat(said["newest"]))


def _waiting(client: Any, table: str) -> Dict[str, Tuple["Item", bool]]:
    """Each ticker held by an earlier load, with its oldest hold and whether that is a run given up."""
    if not _exists(client, "price_breaks"):
        return {}
    items = [i for i in read_items(client, table) if i.kind == "held"]
    given_up: Set[Tuple[str, str]] = set()
    for chunk in _chunks(items):
        given_up.update(client.query(
            "SELECT DISTINCT run_id, ticker FROM price_adjustment_factor WHERE status = 'apply' AND (run_id, ticker) IN ("
            + ", ".join(f"({_q(i.run_id)}, {_q(i.ticker)})" for i in chunk) + ")").result_rows)
    found: Dict[str, Tuple[Item, bool]] = {}
    for item in items:
        found.setdefault(item.ticker, (item, (item.run_id, item.ticker) in given_up))
    return found


def _held_again(factor: Factor, item: "Item") -> Factor:
    """The hold of a ticker that was held already. It has no evidence, so no later load carries it by itself."""
    now = factor.note if factor.status == "held" else f"close x{factor.px:.6g} and closeadj x{factor.tr:.6g}"
    note = f"{item.note.split('; then ')[0]}; then {now} before a person had resolved that"
    return replace(factor, px=1.0, tr=1.0, status="held", note=note, evidence="")


def measure(client: Any, table: str) -> List[Factor]:
    """The factors of the file in ``<table>_incoming``, against the stored rows. It only reads.

    A ticker that is still held is not carried: its shared dates took the file's basis when it was held and its
    older rows did not, so a factor measured on those dates is not the older rows'. The same dates loaded again
    after a run was given up are carried, as long as the stored rows have no step at the edge.
    """
    incoming = incoming_table(table)
    rows, oldest, newest = client.query(f"SELECT count(), min(date), max(date) FROM {incoming}").result_rows[0]
    if not rows:
        return []
    factors: List[Factor] = []
    waiting = _waiting(client, table)
    buckets = max(4, rows // 250_000 + 1)
    for bucket in range(buckets):
        mine = f"cityHash64(ticker) % {buckets} = {bucket}"
        spans = {r[0]: r[1:] for r in client.query(
            f"SELECT ticker, min(date), max(date) FROM {incoming} WHERE {mine} GROUP BY ticker").result_rows}
        # A stored row with a later stamp stays when the file loads, so there the new price is the stored one.
        pairs = {r[0]: r[2] for r in client.query(
            f"SELECT ticker, countIf(nc != oc OR na != oa OR abs(nu - ou) > {2.2 * HALF_UNIT}) AS changed, if(changed > 0, "
            "arraySort(p -> p.1, groupArray((date, nc, oc, na, oa, nu, ou))), []) FROM ("
            "SELECT i.ticker AS ticker, i.date AS date, s.close AS oc, s.closeadj AS oa, s.closeunadj AS ou, "
            "if(i.lastupdated >= s.lastupdated, i.close, s.close) AS nc, "
            "if(i.lastupdated >= s.lastupdated, i.closeadj, s.closeadj) AS na, "
            "if(i.lastupdated >= s.lastupdated, i.closeunadj, s.closeunadj) AS nu "
            f"FROM (SELECT * FROM {incoming} FINAL WHERE {mine}) AS i INNER JOIN ("
            f"SELECT ticker, date, close, closeadj, closeunadj, lastupdated FROM {table} FINAL WHERE {mine} "
            f"AND date >= {_d(oldest)} AND (ticker, date) IN (SELECT ticker, date FROM {incoming} WHERE {mine})) AS s "
            "ON s.ticker = i.ticker AND s.date = i.date "
            "WHERE i.close > 0 AND i.closeadj > 0 AND s.close > 0 AND s.closeadj > 0"
            ") GROUP BY ticker").result_rows}
        changed = {t: p for t, p in pairs.items() if p}
        # Nearly every ticker's only row on most nights is the new session's: its step is judged once actions has it.
        unshared = {t for t, (d, _) in spans.items() if t not in pairs and d < newest - timedelta(days=PENDING_DAYS)}
        wanted = [(t, spans[t][0]) for t in sorted(unshared | set(changed))]
        stored = read_edges(client, table, wanted)
        new = read_edges(client, table, wanted, current=incoming)
        later = read_events(client, table, {t: (p[0][0], spans[t][1]) for t, p in changed.items()}, incoming=incoming)
        for edge in wanted:
            ticker = edge[0]
            prev, was, events = stored[edge]
            now = new[edge][1]
            if prev is None or now is None:
                continue  # no older row
            if was is not None and now.stamp < was.stamp:
                now = was
            shared = changed.get(ticker, [])
            factor = decide(ticker, shared, prev, was, now, events, later.get(ticker, []))
            if factor and factor.status == "held":
                factor = replace(factor, evidence=_evidence(shared, prev, was, now, spans[ticker][1]))
            if factor and factor.status in ("apply", "held") and ticker in waiting:
                item, given_up = waiting[ticker]
                same_basis = (was is not None and was.usable and prev.usable
                              and step(prev, was, replace(events, unsure=False)).clean)
                if not (given_up and item.date == edge[1] and same_basis):
                    factor = _held_again(factor, item)
            if factor:
                factors.append(factor)
    return factors


FACTOR_COLUMNS = ["run_id", "source_table", "ticker", "from_date", "to_date", "px_factor", "tr_factor", "shared_rows",
                  "status", "note", "evidence"]


def new_run_id(table: str) -> str:
    return f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}-{table}"


def _mark(client: Any, run_id: str, table: str, kind: str, state: str, *, file: str = "", incoming: int = 0,
          incoming_hash: int = 0, saved: int = 0, saved_hash: int = 0) -> None:
    client.insert("price_adjustment_run", [[run_id, table, kind, state, file, incoming, incoming_hash, saved, saved_hash]],
                  column_names=["run_id", "source_table", "kind", "state", "file", "incoming_rows", "incoming_hash",
                                "saved_rows", "saved_hash"])


def _join(run_id: str, rows: str) -> str:
    """The rows a run's factors apply to, each with its factor."""
    applied = f"SELECT * FROM price_adjustment_factor WHERE run_id = {_q(run_id)} AND status = 'apply'"
    return (f"FROM {rows} AS p INNER JOIN ({applied}) AS f ON f.ticker = p.ticker "
            "WHERE p.date >= f.from_date AND p.date < f.to_date")


#: The number of rows and a sum over a hash of every value of each, whatever their order.
CONTENT = ("count(), sum(cityHash64(toString(p.ticker), p.date, p.open, p.high, p.low, p.close, p.volume, p.closeadj, "
           "p.closeunadj, toUnixTimestamp(p.lastupdated)))")


def _content(client: Any, rows: str) -> Tuple[int, int]:
    count, total = client.query(f"SELECT {CONTENT} {rows}").result_rows[0]
    return int(count), int(total)


def _incoming_content(client: Any, table: str) -> Tuple[int, int]:
    if not _exists(client, incoming_table(table)):
        return 0, 0
    return _content(client, f"FROM (SELECT * FROM {incoming_table(table)} FINAL) AS p")


def _saved(run_id: str) -> str:
    return f"(SELECT * FROM price_adjustment_rows WHERE run_id = {_q(run_id)})"


def save_run(client: Any, table: str, kind: str, factors: Sequence[Factor], *, file: str = "") -> str:
    """Save the factors and the rows they change, and mark the run ready. No price row is written.

    The saved copy must hold the same values as the stored rows, not only as many.
    """
    run_id = new_run_id(table)
    if factors:
        client.insert("price_adjustment_factor", [f.row(run_id, table) for f in factors], column_names=FACTOR_COLUMNS)
    tickers = f"SELECT ticker FROM price_adjustment_factor WHERE run_id = {_q(run_id)} AND status = 'apply'"
    source = f"(SELECT * FROM {table} FINAL WHERE ticker IN ({tickers}))"
    expected = saved = (0, 0)
    if any(f.status == "apply" for f in factors):
        expected = _content(client, _join(run_id, source))
        client.command(
            f"INSERT INTO price_adjustment_rows (run_id, {COLUMNS}) SELECT {_q(run_id)}, "
            f"{', '.join('p.' + c.strip() for c in COLUMNS.split(','))} {_join(run_id, source)} SETTINGS max_threads = 4")
        saved = _content(client, f"FROM {_saved(run_id)} AS p")
        if saved != expected:
            raise AdjustmentError(
                f"{table}: the saved copy of the older rows differs from the stored rows ({saved[0]} of {expected[0]} rows "
                "saved), so no price was changed. Run the load again")
    incoming = _incoming_content(client, table) if kind == "load" else (0, 0)
    _mark(client, run_id, table, kind, "ready", file=file, incoming=incoming[0], incoming_hash=incoming[1],
          saved=saved[0], saved_hash=saved[1])
    return run_id


def check_saved(client: Any, table: str, run_id: str) -> int:
    """The number of rows the run saved, once their content is what it was when they were saved."""
    expected = tuple(map(int, client.query(
        f"SELECT max(saved_rows), max(saved_hash) FROM price_adjustment_run WHERE run_id = {_q(run_id)}").result_rows[0]))
    saved = _content(client, f"FROM {_saved(run_id)} AS p")
    if saved != expected:
        what = f"{saved[0]} are left" if saved[0] != expected[0] else "their values have changed"
        raise AdjustmentError(
            f"{table}: run {run_id} saved {expected[0]} older rows and {what}, so they cannot be used. No price was changed. "
            f"Give the run up with `sigmarail-price-runs --abandon {run_id} --apply`, then repair its tickers with "
            "`sigmarail-repair-price-steps`")
    return saved[0]


def written_sql(run_id: str, kind: str, source: str, where: str = "1") -> str:
    """The rows as the run writes them: its saved rows scaled, or, for a restore, those of the run ``source``."""
    if kind == "restore":
        return f"SELECT {', '.join('p.' + c.strip() for c in COLUMNS.split(','))} " + _join(
            run_id, f"(SELECT * FROM {_saved(source)} WHERE {where})")
    return ("SELECT p.ticker AS ticker, p.date AS date, p.open * f.px_factor AS open, p.high * f.px_factor AS high, "
            "p.low * f.px_factor AS low, p.close * f.px_factor AS close, p.volume / f.px_factor AS volume, "
            "p.closeadj * f.tr_factor AS closeadj, p.closeunadj AS closeunadj, p.lastupdated AS lastupdated "
            + _join(run_id, f"(SELECT * FROM {_saved(run_id)} WHERE {where})"))


def apply_saved(client: Any, table: str, run_id: str, kind: str = "load") -> None:
    """Write the run's saved rows, scaled. The values come from the saved copy, so a repeat writes the same ones."""
    if not check_saved(client, table, run_id):
        return
    source = ""
    if kind == "restore":  # its ``file`` names the run whose rows it puts back
        source = client.query(f"SELECT max(file) FROM price_adjustment_run WHERE run_id = {_q(run_id)}").result_rows[0][0]
        check_saved(client, table, source)
    first, last = client.query(f"SELECT min(date), max(date) FROM {_saved(run_id)}").result_rows[0]
    for start, end in month_windows(first, last):
        client.command(f"INSERT INTO {table} ({COLUMNS}) "
                       + written_sql(run_id, kind, source, f"date >= {_d(start)} AND date < {_d(end)}")
                       + " SETTINGS max_threads = 4")


def _finish(client: Any, table: str, run_id: str, kind: str, *, check: bool = True) -> Report:
    apply_saved(client, table, run_id, kind)
    report = _outcome(client, table, run_id, kind, check=check)
    _mark(client, run_id, table, kind, "done")
    return report


def open_runs(client: Any, table: str) -> List[Tuple[str, str, str, Tuple[int, int]]]:
    """Runs that are ready and not done, oldest first: (run_id, kind, file, content of the file)."""
    if not _exists(client, "price_adjustment_run"):
        return []
    return [(r[0], r[1], r[2], (int(r[3]), int(r[4]))) for r in client.query(
        "SELECT run_id, any(kind), max(file), max(incoming_rows), max(incoming_hash) FROM price_adjustment_run "
        f"WHERE source_table = {_q(table)} GROUP BY run_id HAVING countIf(state = 'done') = 0 ORDER BY run_id").result_rows]


def finish_open_runs(client: Any, table: str, *, check: bool = True) -> Report:
    """Finish what a stopped load or repair left. Every writer of the price table calls this first."""
    table = _checked(table)
    report = Report()
    if not open_runs(client, table):
        return report
    with price_writer(client):
        for run_id, kind, file, incoming in open_runs(client, table):
            logger.warning("Finishing %s run %s, which stopped part-way", table, run_id)
            if kind == "load":
                there = _incoming_content(client, table)
                if there != incoming:
                    raise AdjustmentError(
                        f"{table}: run {run_id} stopped while it loaded {file}, and {incoming_table(table)} no longer holds that "
                        f"file's rows ({there[0]} of {incoming[0]}, or other values), so it cannot be finished by itself. "
                        f"Finish it from the file with `sigmarail-price-runs --finish {run_id} --file {file} --apply`, or, without "
                        f"the file, give it up with `sigmarail-price-runs --abandon {run_id} --apply`")
                client.command(f"INSERT INTO {table} ({COLUMNS}) SELECT {COLUMNS} FROM {incoming_table(table)} FINAL "
                               "SETTINGS max_partitions_per_insert_block = 1000")
            report.add(_finish(client, table, run_id, kind, check=check and kind != "repair"))
    return report


def _drop_old_copies(client: Any, table: str) -> None:
    """Remove the saved rows of loads finished more than KEEP_SAVED_DAYS ago, except where a ticker is still open.

    A repair's and a restore's stay.
    """
    waiting = f"SELECT ticker FROM ({_latest_sql(table)}) WHERE status = 'open'"
    old = client.query(
        f"SELECT DISTINCT run_id FROM price_adjustment_run WHERE source_table = {_q(table)} AND kind IN ('load', 'held') "
        f"AND state = 'done' AND at < now() - INTERVAL {KEEP_SAVED_DAYS} DAY "
        "AND run_id IN (SELECT DISTINCT run_id FROM price_adjustment_rows) AND run_id NOT IN ("
        f"SELECT run_id FROM price_adjustment_factor WHERE status = 'apply' AND ticker IN ({waiting}))").result_rows
    for (run_id,) in old:
        client.command(f"ALTER TABLE price_adjustment_rows DROP PARTITION {_q(run_id)}")


def load_prices(client: Any, table: str, file: str, load: Callable[[str, str], bool], *, check: bool = True) -> Report:
    """Load one vendor file into ``table`` and put its tickers' older rows on the same basis.

    ``load(file, table)`` is the CSV insert. A failure raises or returns ``loaded=False``; what was saved
    by then is finished by the next price load.
    """
    table = _checked(table)
    with price_writer(client):
        ensure_tables(client)
        _ensure_incoming(client, table)
        report = finish_open_runs(client, table, check=check)
        client.command(f"TRUNCATE TABLE {incoming_table(table)}")
        if not load(file, incoming_table(table)):
            report.loaded = False
            return report
        run_id = save_run(client, table, "load", measure(client, table), file=Path(file).name)
        if not load(file, table):
            report.loaded = False
            return report
        report.add(_finish(client, table, run_id, "load", check=check))
        report.add(retry_held(client, table, check=check))
        _drop_old_copies(client, table)
        return report


# --- what a person has to look at --------------------------------------------------


@dataclass(frozen=True)
class Item:
    """A held ticker (kind ``held``) or a step no event explains (kind ``break``), as last recorded."""

    kind: str
    ticker: str
    date: date
    status: str  # open, repaired, applied or accepted
    px: float = 1.0
    tr: float = 1.0
    note: str = ""
    run_id: str = ""

    @property
    def text(self) -> str:
        return (f"{self.ticker} before {self.date}: {self.note}" if self.kind == "held" else
                f"{self.ticker} {self.date} (close x{self.px:.6g}, closeadj/close x{self.tr:.6g})")


def _latest_sql(table: str) -> str:
    return ("SELECT kind, ticker, date, l.1 AS status, l.2 AS px, l.3 AS tr, l.4 AS note, l.5 AS run_id FROM ("
            "SELECT kind, ticker, date, argMax((status, px_step, tr_step, note, run_id), found_at) AS l "
            f"FROM price_breaks WHERE source_table = {_q(table)} GROUP BY kind, ticker, date)")


def read_items(client: Any, table: str, statuses: Sequence[str] = ("open",)) -> List[Item]:
    return [Item(*r) for r in client.query(
        f"SELECT * FROM ({_latest_sql(table)}) WHERE status IN ({_names(statuses)}) ORDER BY ticker, date, kind").result_rows]


def log_items(client: Any, table: str, run_id: str, items: Sequence[Item]) -> None:
    if items:
        client.insert("price_breaks", [[table, i.kind, i.ticker, i.date, i.px, i.tr, i.status, i.note, run_id] for i in items],
                      column_names=["source_table", "kind", "ticker", "date", "px_step", "tr_step", "status", "note", "run_id"])


def _record(client: Any, table: str, run_id: str, found: Sequence[Tuple[str, date, Step]], report: Report) -> None:
    """Record each break. It stays open, and is reported by every load, until it is repaired or accepted.

    An accepted one is quiet while its size stays the same.
    """
    if not found:
        return
    seen = {(i.ticker, i.date): i for i in read_items(client, table, ("open", "accepted")) if i.kind == "break"}
    new = []
    for ticker, day, what in found:
        item, was = Item("break", ticker, day, "open", what.px, what.tr), seen.get((ticker, day))
        if was and was.status == "accepted" and abs(was.px / what.px - 1) < 0.002 and abs(was.tr / what.tr - 1) < 0.002:
            continue
        if was and was.status == "open":
            (report.new_breaks if was.run_id == run_id else report.open_breaks).append(item.text)
        else:
            report.new_breaks.append(item.text)
            new.append(item)
    log_items(client, table, run_id, new)


def _outcome(client: Any, table: str, run_id: str, kind: str, *, check: bool) -> Report:
    """What the run did, recorded, and the step at every edge of a load's file as it is stored now."""
    rows = client.query(
        "SELECT ticker, to_date, status, note FROM price_adjustment_factor "
        f"WHERE run_id = {_q(run_id)} ORDER BY ticker, to_date").result_rows
    applied = {r[0] for r in rows if r[2] == "apply"}
    held = [Item("held", r[0], r[1], "open", note=r[3]) for r in rows if r[2] == "held"]
    report = Report(adjusted=sorted(applied), held=[i.text for i in held])
    logged = {(i.ticker, i.date) for i in read_items(client, table) if i.kind == "held" and i.run_id == run_id} if held else set()
    log_items(client, table, run_id, [i for i in held if (i.ticker, i.date) not in logged])
    if kind == "held":
        log_items(client, table, run_id, [Item("held", r[0], r[1], "applied") for r in rows if r[2] == "apply"])
    if kind == "repair":
        _close_repaired(client, table, run_id, applied)
    if check:
        # An event of the last few days may not be in ``actions`` yet; check_recent looks at those later.
        newest = client.query(f"SELECT max(date) FROM {table}").result_rows[0][0]
        edges = {(r[0], r[1]) for r in rows}
        if kind == "load":
            edges |= set(client.query(
                f"SELECT ticker, min(date) FROM {incoming_table(table)} GROUP BY ticker").result_rows)
        check_edges(client, table, [e for e in edges if e[1] < newest - timedelta(days=PENDING_DAYS)], report, run_id=run_id)
    return report


def _unclean(client: Any, table: str, edges: Iterable[Edge]) -> Dict[Edge, Optional[Step]]:
    """The step at each date that no event explains; None where a row on either side is missing or unusable."""
    found: Dict[Edge, Optional[Step]] = {}
    for edge, (prev, bar, events) in read_edges(client, table, edges).items():
        now = step(prev, bar, events) if prev and bar and prev.usable and bar.usable else None
        if now is None or not now.clean:
            found[edge] = now
    return found


def check_edges(client: Any, table: str, edges: Iterable[Edge], report: Report, *, run_id: str = "") -> None:
    """Report the edges whose step no event explains."""
    unclean = _unclean(client, table, edges)
    _record(client, table, run_id, [(*e, unclean[e]) for e in sorted(unclean) if unclean[e]], report)


def _close_repaired(client: Any, table: str, run_id: str, tickers: Set[str]) -> None:
    items = [i for i in read_items(client, table) if i.ticker in tickers]
    unclean = _unclean(client, table, [(i.ticker, i.date) for i in items])
    log_items(client, table, run_id, [replace(i, status="repaired") for i in items if (i.ticker, i.date) not in unclean])


def check_open(client: Any, table: str, tickers: Optional[Set[str]] = None) -> Report:
    """Look at every open item (of ``tickers``) again: a break whose step is clean now is closed, the rest are reported."""
    report = Report()
    items = [i for i in read_items(client, table) if tickers is None or i.ticker in tickers]
    breaks = [i for i in items if i.kind == "break"]
    unclean = _unclean(client, table, [(i.ticker, i.date) for i in breaks])
    log_items(client, table, "check", [replace(i, status="repaired") for i in breaks if (i.ticker, i.date) not in unclean])
    report.held = [i.text for i in items if i.kind == "held"]
    report.open_breaks = [i.text for i in breaks if (i.ticker, i.date) in unclean]
    return report


def retry_held(client: Any, table: str, *, check: bool = True) -> Report:
    """Judge each held ticker again on what it was held for, with the events recorded since.

    Only while the row before the edge is the one it was judged on: a ticker whose older rows changed since, or
    that was held again since, stays held until a person repairs or accepts it.
    """
    items = [i for i in read_items(client, table) if i.kind == "held"]
    if not items:
        return Report()
    saved = {(r[0], r[1]): r[2] for chunk in _chunks(items) for r in client.query(
        "SELECT run_id, ticker, any(evidence) FROM price_adjustment_factor WHERE (run_id, ticker) IN ("
        + ", ".join(f"({_q(i.run_id)}, {_q(i.ticker)})" for i in chunk)
        + ") AND status = 'held' AND evidence != '' GROUP BY run_id, ticker").result_rows}
    personal = {i.ticker for i in items if (i.run_id, i.ticker) not in saved}
    judged = [(i, _from_evidence(saved[i.run_id, i.ticker])) for i in items if i.ticker not in personal]
    edges = read_edges(client, table, [(i.ticker, i.date) for i, _ in judged])
    factors: List[Factor] = []
    closed: List[Item] = []
    for item, (pairs, prev, stored, incoming, newest) in judged:
        now, _, events = edges[item.ticker, item.date]
        if now is None or (now.date, now.close, now.closeadj) != (prev.date, prev.close, prev.closeadj):
            continue
        later = read_events(client, table, {item.ticker: (pairs[0][0], newest)}).get(item.ticker, [])
        factor = decide(item.ticker, pairs, prev, stored, incoming, events, later)
        if factor is None or factor.status == "correction":
            closed.append(replace(item, status="repaired", note="the events recorded since explain it; nothing to carry"))
        elif factor.status == "apply" and all(f.ticker != item.ticker for f in factors):
            factors.append(factor)
    log_items(client, table, "check", closed)
    if not factors:
        return Report()
    return _finish(client, table, save_run(client, table, "held", factors), "held", check=check)


# --- the check -------------------------------------------------------------------


def check_joins(client: Any, table: str, last_moved: Dict[str, date]) -> Report:
    """After a rename: the step from the last row it moved to the next row of the new symbol."""
    return check_spans(client, table, [(t, d, d) for t, d in last_moved.items()], ends_only=True)


def check_spans(client: Any, table: str, spans: Sequence[Tuple[str, date, date]], *, ends_only: bool = False) -> Report:
    """After rows (ticker, first, last) were moved in or out: the steps into the span and out of it."""
    report = Report()
    if not spans:
        return report
    ensure_tables(client)
    edges: Set[Edge] = set()
    for chunk in _chunks(sorted(set(spans))):
        after = " UNION ALL ".join(
            f"SELECT ticker, min(date) FROM {table} WHERE ticker = {_q(t)} AND date {sign} {_d(d)} GROUP BY ticker"
            for t, first, last in chunk for sign, d in ([(">", last)] if ends_only else [(">=", first), (">", last)]))
        edges.update(client.query(after).result_rows)
    check_edges(client, table, edges, report, run_id=f"{new_run_id(table)}-moved")
    return report


def steps_sql(table: str, *, where: str, first: date, last: date, having: str = "1", dividends: bool = False) -> str:
    """Every step from one stored row to the next, dated first..last, that rounding and the day's events do not explain.

    The bounds are a little inside :func:`step`'s, which has the last word on each row returned. A dividend is
    taken as adjusted for later splits here. ``dividends`` also returns every dividend day.
    """
    return f"""
WITH s AS (
    SELECT ticker, date, close, closeadj, closeunadj, lastupdated AS lu,
           lagInFrame(date) OVER w AS pd, lagInFrame(close) OVER w AS pc, lagInFrame(closeadj) OVER w AS pa,
           lagInFrame(closeunadj) OVER w AS pu, lagInFrame(lastupdated) OVER w AS pl
    FROM (SELECT * FROM {table} FINAL WHERE {where} AND close > 0 AND closeadj > 0 AND closeunadj > 0)
    WINDOW w AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)
), a AS (
    SELECT ticker, date, {EVENT_COLUMNS}
    FROM ({ACTION_ROWS.format(where=where.replace('(ticker)', '(upper(ticker))'))}) GROUP BY ticker, date
), j AS (
    SELECT s.*, a.dividend AS dividend, if(a.split = 0, 1, a.split) AS split, a.unsure AS unsure,
           (close / closeunadj) / (pc / pu) / split AS px, (closeadj / close) / (pa / pc) AS moved,
           moved / (1 + a.dividend / close) AS tr,
           0.0005 * (1 / close + 1 / closeunadj + 1 / pc + 1 / pu) + 1e-4 AS allow_px,
           0.0005 * (1 / close + 1 / closeadj + 1 / pc + 1 / pa) + 1e-4 AS allow_tr
    FROM s LEFT JOIN a ON a.ticker = s.ticker AND a.date = s.date
    WHERE s.date >= {_d(first)} AND s.date < {_d(last)} AND pc > 0
)
SELECT ticker, date, close, closeadj, closeunadj, lu, pd, pc, pa, pu, pl, dividend, split, unsure FROM j
WHERE (abs(px - 1) > allow_px OR abs(tr - 1) > allow_tr{' OR dividend > 0' if dividends else ''}) AND ({having})
ORDER BY ticker, date"""


def read_steps(client: Any, sql: str) -> List[Tuple[str, Bar, Bar, Events]]:
    """(ticker, earlier row, later row, events) for each row of :func:`steps_sql`."""
    return [(r[0], Bar(r[6], r[7], r[8], r[9], r[10]), Bar(*r[1:5], r[5]), Events(float(r[11]), float(r[12]), bool(r[13])))
            for r in client.query(sql).result_rows]


def check_recent(client: Any, table: str) -> Report:
    """The table's state after a load: every open item, and new steps five to fourteen days old.

    A recent step counts when the earlier row was never restated after the event.
    """
    table = _checked(table)
    ensure_tables(client)
    report = check_open(client, table)
    newest = client.query(f"SELECT max(date) FROM {table}").result_rows[0][0]
    first, last = newest - timedelta(days=RECENT_DAYS), newest - timedelta(days=PENDING_DAYS)
    where = f"date >= {_d(first - timedelta(days=RECENT_DAYS))} AND NOT startsWith(ticker, 'UNKNOWN:')"
    found = [(t, bar.date, now) for t, prev, bar, events in read_steps(
        client, steps_sql(table, where=where, first=first, last=last, having="toDate(pl) < date"))
        if not (now := step(prev, bar, events)).clean]
    fresh = Report()
    _record(client, table, f"{new_run_id(table)}-check", found, fresh)
    report.add(fresh)
    return report
