"""Load a sep/sfp file and carry the vendor's restatement to the stored rows older than it (ADR 0131).

The vendor serves about five years. When a split, dividend or spinoff restates a ticker it re-sends the
served rows, and the stored rows older than those would stay on the previous basis. Every write of a
sep/sfp file goes through :func:`load_prices`:

1. The file is loaded into ``<table>_incoming``.
2. On the dates both copies have, the new prices are divided by the stored ones. That is the vendor's own
   adjustment, whatever event caused it, so no corporate action is read to measure it.
3. The factors and a copy of every older row they change are saved, and the run is marked ``ready``.
4. The file is loaded into the price table.
5. The older rows are written again, scaled **from the saved copy**, and the run is marked ``done``.

**Exactly once.** Until ``ready`` the price table is untouched, so a stopped run is simply abandoned. From
``ready`` on, :func:`finish_open_runs` repeats steps 4 and 5; both write the same values however often
they run, because step 5 never reads a row it wrote. Every price write starts by finishing open runs.

``closeunadj`` and ``lastupdated`` stay as stored. At an equal ``lastupdated`` the ReplacingMergeTree keeps
the row inserted last, so the scaled copy replaces the old one without moving the download's cursor.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from statistics import median
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

PRICE_TABLES = frozenset({"sep", "sfp"})
COLUMNS = "ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated"
#: Months written per INSERT: each monthly partition is one part per block, and the server allows 100.
MONTHS_PER_INSERT = 48
#: Shared dates read per ticker, oldest first: enough to average the rounding away.
MAX_PAIRS = 250
#: Fewer agreeing dates than this need the step at the edge to confirm them.
ENOUGH_PAIRS = 5
MIN_PAIRS = 3
#: The vendor stores prices to three decimals: half a unit at most, 0.000289 as a standard deviation.
HALF_UNIT = 0.0005
UNIT_SD = 0.001 / math.sqrt(12)
SERVED_DAYS = 5 * 365 + 1
#: ``actions`` can lack an event of the last few days, so a step this recent is judged later.
PENDING_DAYS = 5
RECENT_DAYS = 14
KEEP_SAVED_DAYS = 14
_CHUNK = 500


class AdjustmentError(RuntimeError):
    """The stored rows could not be put on the vendor's basis. The next price load finishes the run."""


# --- the factor ---------------------------------------------------------------


@dataclass(frozen=True)
class Estimate:
    """The ratio of new to stored prices over the oldest shared dates that agree."""

    factor: float
    error: float  # standard error of the factor, from rounding alone
    rows: int
    agrees: bool = True


def _allowed(new: float, old: float) -> float:
    """How far rounding alone can move new/old, as a share of it."""
    return 1.2 * HALF_UNIT * (1 / new + 1 / old) + 1e-9


def estimate(pairs: Sequence[Tuple[float, float]]) -> Estimate:
    """The factor from (new, stored) prices, oldest date first.

    The level is the median of the oldest five ratios, so one corrected row cannot set it. Dates are taken
    while they agree with it: three in a row that do not are another event, which the older rows precede.
    """
    if all(new == old for new, old in pairs):
        return Estimate(1.0, 0.0, len(pairs))
    head = pairs[:ENOUGH_PAIRS]
    level = median(new / old for new, old in head)
    # The level itself carries the rounding of one row of the head.
    slack = max(_allowed(new, old) for new, old in head)
    taken: List[Tuple[float, float]] = []
    missed = 0
    for new, old in pairs:
        if abs(new / old / level - 1) <= _allowed(new, old) + slack:
            taken.append((new, old))
            missed = 0
        else:
            missed += 1
            if missed == 3:
                break
    if len(taken) < MIN_PAIRS or sum(p in taken for p in head) * 2 <= len(head):
        return Estimate(level, 0.0, len(taken), agrees=False)
    new_sum, old_sum = sum(n for n, _ in taken), sum(o for _, o in taken)
    factor = new_sum / old_sum
    error = UNIT_SD * math.sqrt(len(taken)) * math.hypot(1 / new_sum, 1 / old_sum)
    up, down = sum(n > o for n, o in taken), sum(n < o for n, o in taken)
    # Rounding moves prices both ways. A real change, however small, moves nearly all of them one way.
    one_way = up + down >= 10 and max(up, down) >= 0.95 * (up + down)
    if abs(factor - 1) <= 4 * error and not one_way:
        factor = 1.0
    return Estimate(factor, error, len(taken))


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
    unsure: bool = False  # a spinoff or a change of ADR ratio, whose size ``actions`` does not give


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
class Factor:
    ticker: str
    from_date: date
    to_date: date
    px: float
    tr: float
    shared: int
    status: str
    note: str = ""
    step_before: bool = False

    def row(self, run_id: str, table: str) -> List[Any]:
        return [run_id, table, self.ticker, self.from_date, self.to_date, self.px, self.tr, self.shared, self.status,
                self.note, int(self.step_before)]


BEGINNING = date(1970, 1, 1)


def decide(
    ticker: str,
    pairs: Sequence[Tuple[float, float, float, float]],
    prev: Bar,
    stored: Optional[Bar],
    incoming: Bar,
    events: Events,
    served_from: date,
) -> Optional[Factor]:
    """The factor for the ticker's rows older than ``incoming``, its oldest row in the file; None when nothing changes.

    ``pairs`` are (new close, stored close, new closeadj, stored closeadj), oldest first. ``prev`` is the
    stored row before the edge and ``stored`` the edge's own stored row, both as they were before the load.
    """
    edge = incoming.date

    def result(px: float, tr: float, shared: int, status: str, note: str) -> Factor:
        return Factor(ticker, BEGINNING, edge, px, tr, shared, status, note, not before.clean if before else False)

    before = step(prev, stored, events) if stored and stored.usable and prev.usable else None
    if not pairs:
        return result(1.0, 1.0, 0, "unshared", "no date is in both copies, so nothing was measured")
    price, total = estimate([p[:2] for p in pairs]), estimate([p[2:] for p in pairs])
    if not price.agrees or not total.agrees:
        if len(pairs) < ENOUGH_PAIRS and prev.usable and incoming.usable and step(prev, incoming, events).clean:
            return result(1.0, 1.0, len(pairs), "correction", "only single rows were corrected")
        return result(1.0, 1.0, len(pairs), "held", "the new and stored prices differ by no one factor")
    px, tr = price.factor, total.factor
    if px != 1.0:
        px = _whole_split(px, price.error)
        # One adjustment moved both prices, unless they differ by more than rounding.
        if abs(tr / px - 1) <= 4 * math.hypot(price.error / px, total.error / tr):
            tr = px
    if px == 1.0 and tr == 1.0:
        return None
    shared = min(price.rows, total.rows)
    if not prev.usable or not incoming.usable:
        return result(px, tr, shared, "apply", "") if shared >= ENOUGH_PAIRS else result(
            1.0, 1.0, shared, "held", "too few shared dates")
    unscaled = step(prev, incoming, events)
    # A vendor event re-sends every row served. Where the row before the edge is still served and was not
    # sent, the file may instead correct rows that did not fit it: then they fit now, and it stays.
    # An unsure day says nothing either way, so only a day with known events can show it.
    if prev.date >= served_from and not events.unsure and unscaled.clean and (before is None or not before.clean):
        return result(1.0, 1.0, shared, "correction", "the older rows already fit the corrected ones")
    if shared < ENOUGH_PAIRS and (before is None or not before.clean or unscaled.clean):
        if unscaled.clean:
            return result(1.0, 1.0, shared, "correction", "the older rows already fit the corrected ones")
        return result(1.0, 1.0, shared, "held", f"only {shared} shared dates, and the step at the edge does not confirm them")
    return result(px, tr, shared, "apply", "")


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


def read_edges(client: Any, table: str, edges: Dict[str, date], *, current: Optional[str] = None
               ) -> Dict[str, Tuple[Optional[Bar], Optional[Bar], Events]]:
    """For each ticker's date: the stored row before it, the row on it (from ``current``, default the price table) and its events."""
    found: Dict[str, Tuple[Optional[Bar], Optional[Bar], Events]] = {}
    for chunk in _chunks(sorted(edges.items())):
        values = "values('ticker String, edge Date', " + ", ".join(f"({_q(t)}, '{d}')" for t, d in chunk) + ")"
        names = ", ".join(_q(t) for t, _ in chunk)
        latest = max(d for _, d in chunk)
        prevs = {r[0]: Bar(*r[1]) for r in client.query(
            f"SELECT p.ticker, argMax((p.date, p.close, p.closeadj, p.closeunadj, p.lastupdated), p.date) "
            f"FROM (SELECT * FROM {table} FINAL WHERE ticker IN ({names}) AND date < {_d(latest)}) AS p "
            f"INNER JOIN {values} AS e ON e.ticker = p.ticker WHERE p.date < e.edge GROUP BY p.ticker").result_rows}
        bars = {r[0]: Bar(*r[1:]) for r in client.query(
            f"SELECT ticker, date, close, closeadj, closeunadj, lastupdated FROM {current or table} FINAL "
            f"WHERE (ticker, date) IN (SELECT ticker, edge FROM {values})").result_rows}
        events = {r[0]: Events(float(r[1]), float(r[2]), bool(r[3])) for r in client.query(
            f"SELECT ticker, {EVENT_COLUMNS} FROM ({ACTION_ROWS.format(where=f'upper(ticker) IN ({names})')}) "
            f"WHERE (ticker, date) IN (SELECT ticker, edge FROM {values}) GROUP BY ticker").result_rows}
        for t, _ in chunk:
            found[t] = (prevs.get(t), bars.get(t), events.get(t, Events()))
    return found


#: The vendor sends some actions twice, differing only in contraticker; each counts once (#1421).
ACTION_ROWS = ("SELECT DISTINCT upper(ticker) AS ticker, date, toString(action) AS action, toFloat64(value) AS value "
               "FROM actions FINAL WHERE {where} AND action IN "
               "('dividend', 'split', 'adrratiosplit', 'spinoff', 'spinoffdividend')")
EVENT_COLUMNS = ("sumIf(ifNull(value, 0), action = 'dividend') AS dividend, "
                 "arrayProduct(arrayPushFront(groupArrayIf(assumeNotNull(value), action = 'split' AND ifNull(value, 0) > 0), 1.)) "
                 "AS split, "
                 "countIf(action IN ('adrratiosplit', 'spinoff', 'spinoffdividend')) > 0 AS unsure")


# --- one file --------------------------------------------------------------------


@dataclass
class Report:
    """What a load did to one table's older rows, for the log and the exit code."""

    loaded: bool = True
    adjusted: List[str] = field(default_factory=list)
    held: List[str] = field(default_factory=list)
    new_breaks: List[str] = field(default_factory=list)
    known_breaks: List[str] = field(default_factory=list)

    def add(self, other: "Report") -> None:
        self.loaded = self.loaded and other.loaded
        for name in ("adjusted", "held", "new_breaks", "known_breaks"):
            getattr(self, name).extend(getattr(other, name))

    def text(self, table: str) -> str:
        def some(items: List[str]) -> str:
            return "; ".join(items[:20]) + (f"; and {len(items) - 20} more" if len(items) > 20 else "")

        lines = [f"OLDER {table.upper()} ROWS: {len(self.adjusted)} ticker(s) put on the vendor's new basis"]
        if self.held:
            lines.append(f"  HELD, older rows not changed: {some(self.held)}")
        if self.new_breaks:
            lines.append(f"  NEW PRICE BREAKS, this load fails: {some(self.new_breaks)}")
        if self.known_breaks:
            lines.append(f"  Known price breaks: {some(self.known_breaks)}")
        return "\n".join(lines)


def measure(client: Any, table: str) -> List[Factor]:
    """The factors of the file in ``<table>_incoming``, against the stored rows. It only reads."""
    incoming = incoming_table(table)
    rows, oldest, newest = client.query(f"SELECT count(), min(date), max(date) FROM {incoming}").result_rows[0]
    if not rows:
        return []
    served_from = newest - timedelta(days=SERVED_DAYS - 7)
    factors: List[Factor] = []
    buckets = max(4, rows // 250_000 + 1)
    for bucket in range(buckets):
        mine = f"cityHash64(ticker) % {buckets} = {bucket}"
        edges = dict(client.query(f"SELECT ticker, min(date) FROM {incoming} WHERE {mine} GROUP BY ticker").result_rows)
        # A stored row with a later stamp stays when the file loads, so there the new price is the stored one.
        pairs = {r[0]: r[2] for r in client.query(
            "SELECT ticker, countIf(nc != oc OR na != oa) AS changed, if(changed > 0, "
            f"arraySlice(arraySort(p -> p.1, groupArray((date, nc, oc, na, oa))), 1, {MAX_PAIRS}), []) FROM ("
            "SELECT i.ticker AS ticker, i.date AS date, s.close AS oc, s.closeadj AS oa, "
            "if(i.lastupdated >= s.lastupdated, i.close, s.close) AS nc, "
            "if(i.lastupdated >= s.lastupdated, i.closeadj, s.closeadj) AS na "
            f"FROM (SELECT * FROM {incoming} FINAL WHERE {mine}) AS i INNER JOIN ("
            f"SELECT ticker, date, close, closeadj, lastupdated FROM {table} FINAL WHERE {mine} "
            f"AND date >= {_d(oldest)} AND (ticker, date) IN (SELECT ticker, date FROM {incoming} WHERE {mine})) AS s "
            "ON s.ticker = i.ticker AND s.date = i.date "
            "WHERE i.close > 0 AND i.closeadj > 0 AND s.close > 0 AND s.closeadj > 0"
            ") GROUP BY ticker").result_rows}
        # Nearly every ticker's only row on most nights is the new session's: its step is judged once actions has it.
        unshared = {t for t, d in edges.items() if t not in pairs and d < newest - timedelta(days=PENDING_DAYS)}
        wanted = {t: edges[t] for t in edges if pairs.get(t) or t in unshared}
        stored = read_edges(client, table, wanted)
        new = read_edges(client, table, wanted, current=incoming)
        for ticker in sorted(wanted):
            prev, was, events = stored[ticker]
            now = new[ticker][1]
            if prev is None or now is None:
                continue  # no older row
            if was is not None and now.stamp < was.stamp:
                now = was
            factor = decide(ticker, [p[1:] for p in pairs.get(ticker, [])], prev, was, now, events, served_from)
            if factor:
                factors.append(factor)
    return factors


FACTOR_COLUMNS = ["run_id", "source_table", "ticker", "from_date", "to_date", "px_factor", "tr_factor", "shared_rows",
                  "status", "note", "step_before"]


def _mark(client: Any, run_id: str, table: str, kind: str, state: str, *, file: str = "", incoming: int = 0,
          saved: int = 0) -> None:
    client.insert("price_adjustment_run", [[run_id, table, kind, state, file, incoming, saved]],
                  column_names=["run_id", "source_table", "kind", "state", "file", "incoming_rows", "saved_rows"])


def _join(run_id: str, rows: str) -> str:
    """The rows a run's factors apply to, each with its factor."""
    applied = f"SELECT * FROM price_adjustment_factor WHERE run_id = {_q(run_id)} AND status = 'apply'"
    return (f"FROM {rows} AS p INNER JOIN ({applied}) AS f ON f.ticker = p.ticker "
            "WHERE p.date >= f.from_date AND p.date < f.to_date")


def save_run(client: Any, table: str, kind: str, factors: Sequence[Factor], *, file: str = "") -> str:
    """Save the factors and the rows they change, and mark the run ready. No price row is written."""
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}-{table}"
    if factors:
        client.insert("price_adjustment_factor", [f.row(run_id, table) for f in factors], column_names=FACTOR_COLUMNS)
    tickers = f"SELECT ticker FROM price_adjustment_factor WHERE run_id = {_q(run_id)} AND status = 'apply'"
    source = f"(SELECT * FROM {table} FINAL WHERE ticker IN ({tickers}))"
    expected = saved = 0
    if any(f.status == "apply" for f in factors):
        expected = _count(client, f"SELECT count() {_join(run_id, source)}")
        client.command(
            f"INSERT INTO price_adjustment_rows (run_id, {COLUMNS}) SELECT {_q(run_id)}, "
            f"{', '.join('p.' + c.strip() for c in COLUMNS.split(','))} {_join(run_id, source)} SETTINGS max_threads = 4")
        saved = _count(client, f"SELECT count() FROM price_adjustment_rows WHERE run_id = {_q(run_id)}")
        if saved != expected:
            raise AdjustmentError(f"{table}: {saved} of {expected} older rows were saved, so none was changed")
    incoming = _count(client, f"SELECT count() FROM {incoming_table(table)} FINAL") if kind == "load" else 0
    _mark(client, run_id, table, kind, "ready", file=file, incoming=incoming, saved=saved)
    return run_id


def apply_saved(client: Any, table: str, run_id: str) -> None:
    """Write the run's saved rows, scaled. The values come from the saved copy, so a repeat writes the same ones."""
    first, last, saved = client.query(
        f"SELECT min(date), max(date), count() FROM price_adjustment_rows WHERE run_id = {_q(run_id)}").result_rows[0]
    expected = _count(client, f"SELECT max(saved_rows) FROM price_adjustment_run WHERE run_id = {_q(run_id)}")
    if saved != expected:
        raise AdjustmentError(f"{table}: run {run_id} saved {expected} older rows and {saved} are left")
    if not saved:
        return
    for start, end in month_windows(first, last):
        rows = (f"(SELECT * FROM price_adjustment_rows WHERE run_id = {_q(run_id)} "
                f"AND date >= {_d(start)} AND date < {_d(end)})")
        client.command(
            f"INSERT INTO {table} ({COLUMNS}) SELECT p.ticker, p.date, p.open * f.px_factor, p.high * f.px_factor, "
            "p.low * f.px_factor, p.close * f.px_factor, p.volume / f.px_factor, p.closeadj * f.tr_factor, "
            f"p.closeunadj, p.lastupdated {_join(run_id, rows)} SETTINGS max_threads = 4")


def _finish(client: Any, table: str, run_id: str, kind: str, *, check: bool = True) -> Report:
    apply_saved(client, table, run_id)
    report = _outcome(client, table, run_id, check=check)
    _mark(client, run_id, table, kind, "done")
    return report


def open_runs(client: Any, table: str) -> List[Tuple[str, str, int]]:
    """Runs that are ready and not done, oldest first: (run_id, kind, rows of the file)."""
    if not _exists(client, "price_adjustment_run"):
        return []
    return [tuple(r) for r in client.query(
        "SELECT run_id, any(kind), max(incoming_rows) FROM price_adjustment_run "
        f"WHERE source_table = {_q(table)} GROUP BY run_id HAVING countIf(state = 'done') = 0 ORDER BY run_id").result_rows]


def finish_open_runs(client: Any, table: str, *, check: bool = True) -> Report:
    """Finish what a stopped load or repair left. Every writer of the price table calls this first."""
    table = _checked(table)
    report = Report()
    for run_id, kind, incoming in open_runs(client, table):
        logger.warning("Finishing %s run %s, which stopped part-way", table, run_id)
        if kind == "load":
            held = _count(client, f"SELECT count() FROM {incoming_table(table)} FINAL")
            if held != incoming:
                raise AdjustmentError(f"{table}: run {run_id} loaded {incoming} rows and {held} are in {incoming_table(table)}")
            client.command(f"INSERT INTO {table} ({COLUMNS}) SELECT {COLUMNS} FROM {incoming_table(table)} FINAL "
                           "SETTINGS max_partitions_per_insert_block = 1000")
        report.add(_finish(client, table, run_id, kind, check=check and kind == "load"))
    return report


def _drop_old_copies(client: Any, table: str) -> None:
    """Remove the saved rows of loads finished more than KEEP_SAVED_DAYS ago. A repair's stay."""
    old = client.query(
        f"SELECT run_id FROM price_adjustment_run WHERE source_table = {_q(table)} AND kind = 'load' AND state = 'done' "
        f"AND at < now() - INTERVAL {KEEP_SAVED_DAYS} DAY AND run_id IN (SELECT DISTINCT run_id FROM price_adjustment_rows)"
    ).result_rows
    for (run_id,) in old:
        client.command(f"ALTER TABLE price_adjustment_rows DROP PARTITION {_q(run_id)}")


def load_prices(client: Any, table: str, file: str, load: Callable[[str, str], bool], *, check: bool = True) -> Report:
    """Load one vendor file into ``table`` and put its tickers' older rows on the same basis.

    ``load(file, table)`` is the CSV insert. A failure raises or returns ``loaded=False``; what was saved
    by then is finished by the next price load.
    """
    table = _checked(table)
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
    _drop_old_copies(client, table)
    return report


# --- the check -------------------------------------------------------------------


def _name(ticker: str, day: date, found: Step) -> str:
    return f"{ticker} {day} (close x{found.px:.6g}, closeadj/close x{found.tr:.6g})"


def _record(client: Any, table: str, run_id: str, found: Sequence[Tuple[str, date, Step, bool]], report: Report) -> None:
    """Record each step not seen before; one already recorded, or there before this run, is known."""
    if not found:
        return
    seen = {tuple(r) for chunk in _chunks(list(found)) for r in client.query(
        f"SELECT ticker, date FROM price_breaks WHERE source_table = {_q(table)} AND (ticker, date) IN ("
        + ", ".join(f"({_q(t)}, {_d(d)})" for t, d, _, _ in chunk) + ")").result_rows}
    rows = []
    for ticker, day, what, known in found:
        known = known or (ticker, day) in seen
        (report.known_breaks if known else report.new_breaks).append(_name(ticker, day, what))
        if (ticker, day) not in seen:
            rows.append([table, ticker, day, what.px, what.tr, "known" if known else "new", run_id])
    if rows:
        client.insert("price_breaks", rows,
                      column_names=["source_table", "ticker", "date", "px_step", "tr_step", "status", "run_id"])


def _outcome(client: Any, table: str, run_id: str, *, check: bool) -> Report:
    """What the run did, and the step at each of a load's edges as it is stored now."""
    rows = client.query(
        "SELECT ticker, to_date, status, note, step_before, px_factor, tr_factor, from_date FROM price_adjustment_factor "
        f"WHERE run_id = {_q(run_id)} ORDER BY ticker, to_date").result_rows
    report = Report(
        adjusted=sorted({r[0] for r in rows if r[2] == "apply"}),
        held=[f"{r[0]} before {r[1]}: {r[3]}" for r in rows if r[2] == "held"])
    if check:
        # An event of the last few days may not be in ``actions`` yet; check_recent looks at those later.
        newest = client.query(f"SELECT max(date) FROM {table}").result_rows[0][0]
        edges = {r[0]: r[1] for r in rows if r[7] == BEGINNING and r[1] < newest - timedelta(days=PENDING_DAYS)}
        before = {r[0]: bool(r[4]) for r in rows}
        check_edges(client, table, edges, report, run_id=run_id, known=before)
    return report


def check_edges(client: Any, table: str, edges: Dict[str, date], report: Report, *, run_id: str = "",
                known: Optional[Dict[str, bool]] = None) -> None:
    """Report the edges whose step no event explains."""
    found = []
    for ticker, (prev, bar, events) in sorted(read_edges(client, table, edges).items()):
        if prev and bar and prev.usable and bar.usable:
            now = step(prev, bar, events)
            if not now.clean:
                found.append((ticker, edges[ticker], now, (known or {}).get(ticker, False)))
    _record(client, table, run_id, found, report)


def check_joins(client: Any, table: str, last_moved: Dict[str, date]) -> Report:
    """After a rename: the step from the last row it moved to the next row of the new symbol."""
    report = Report()
    if not last_moved:
        return report
    ensure_tables(client)
    edges: Dict[str, date] = {}
    for chunk in _chunks(sorted(last_moved.items())):
        after = " OR ".join(f"(ticker = {_q(t)} AND date > {_d(d)})" for t, d in chunk)
        edges.update(client.query(f"SELECT ticker, min(date) FROM {table} WHERE {after} GROUP BY ticker").result_rows)
    check_edges(client, table, edges, report, run_id="rename")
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
    """Steps five to fourteen days old whose earlier row was never restated after the event.

    The first check of a table has nothing to compare with, so what it finds is known, not new.
    """
    table = _checked(table)
    ensure_tables(client)
    report = Report()
    newest = client.query(f"SELECT max(date) FROM {table}").result_rows[0][0]
    first, last = newest - timedelta(days=RECENT_DAYS), newest - timedelta(days=PENDING_DAYS)
    first_check = not _count(
        client, f"SELECT count() FROM price_adjustment_run WHERE source_table = {_q(table)} AND kind = 'check'")
    where = f"date >= {_d(first - timedelta(days=RECENT_DAYS))} AND NOT startsWith(ticker, 'UNKNOWN:')"
    found = [(t, bar.date, now, first_check) for t, prev, bar, events in read_steps(
        client, steps_sql(table, where=where, first=first, last=last, having="toDate(pl) < date"))
        if not (now := step(prev, bar, events)).clean]
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}-{table}-check"
    _record(client, table, run_id, found, report)
    _mark(client, run_id, table, "check", "done")
    return report
