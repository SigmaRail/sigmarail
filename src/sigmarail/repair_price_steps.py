"""Repair stored sep/sfp rows that an earlier load left on another basis than the rows after them (ADR 0131).

A load once rescaled a ticker's older rows wrongly or not at all. What is left is a step between two
consecutive stored rows that no event explains, with the earlier row on an older basis than the later one
(:func:`_behind`). This command finds those steps, measures each one and multiplies every older row by it.

It only reads, unless ``--apply`` is given with the owner's reason in SIGMARAIL_OWNER_APPROVED_REBUILD. Then the
rows it changes are first copied to ``price_adjustment_rows``, where they stay, and written from that copy as a
load does, so a repair that stops is finished by the next one or by the next load.

It leaves, and counts, every step it cannot prove is ours: see ``LEFT``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from sigmarail.price_adjustment import (
    BEGINNING,
    HALF_UNIT,
    PENDING_DAYS,
    PRICE_TABLES,
    Bar,
    Event,
    Events,
    Factor,
    _chunks,
    _count,
    _d,
    _exists,
    _finish,
    _q,
    dividend_steps,
    ensure_tables,
    finish_open_runs,
    price_writer,
    read_events,
    read_steps,
    save_run,
    step,
    steps_sql,
)

APPROVAL = "SIGMARAIL_OWNER_APPROVED_REBUILD"
BUCKETS = 16
LIMITS = " SETTINGS max_threads = 4, max_memory_usage = 4000000000"
#: Below this a price step is not a split; above it, one that is no simple ratio is not understood.
SMALL = 0.02
#: A row stamped within this many days of its own date came as new, not as a restatement.
FRESH_DAYS = 5
#: Rows further apart than this may belong to two companies.
GAP_DAYS = 10
#: The largest factor a heal took from rounding or from one wrong row, as a change of log price.
WRONG_FACTOR = 0.25

# Causes that are repaired.
MISSED_SPLIT = "a split was not applied"
ROUNDING = "rounding or one wrong row was applied as a factor"
WRONG_DIVIDEND = "a dividend was applied at the wrong size"
MISSED_DIVIDEND = "one or more recorded dividends were not applied"

# What is counted and left.
VENDOR = "the vendor's own rows"
STALE_STRETCH = "stored rows the vendor no longer sends, between two that it does"
RESENT = "rows the vendor sent again, between two stretches that agree"
UNSURE = "a spinoff or ADR ratio day, whose size is not known"
NO_EVENT = "a split step that no recorded split explains, or across which the traded price does not carry on"
NO_DIVIDEND = "a closeadj step that no recorded dividend explains"
BASIS = "a dividend that may be stored as traded or adjusted"
COARSE = "too small to measure against rounding"
OTHER = "a price step that is no simple ratio"
LEFT = (VENDOR, STALE_STRETCH, RESENT, UNSURE, NO_EVENT, NO_DIVIDEND, BASIS, COARSE, OTHER)


@dataclass(frozen=True)
class Found:
    """One unexplained step: what it is, and the multipliers that close it."""

    ticker: str
    day: date
    cause: str
    px: float = 1.0
    tr: float = 1.0


@dataclass
class Plan:
    table: str
    found: List[Found] = field(default_factory=list)
    factors: List[Factor] = field(default_factory=list)
    rows: int = 0
    pieces: Dict[str, int] = field(default_factory=dict)


Row = Tuple[str, Bar, Bar, Events]
Splits = Sequence[Tuple[date, float]]


def _rescaled(bar: Bar) -> bool:
    """Whether an earlier heal wrote the row: it stamped its own clock time, and the vendor stamps midnight."""
    return bar.stamp.time() != time(0)


def _behind(prev: Bar, bar: Bar) -> bool:
    """Whether the earlier row is on an older basis than the later one.

    A heal rewrote every row older than its file. So a rescaled row before a vendor row is always a load's edge,
    whichever stamp is newer; a vendor row before a rescaled one was sent again since; and two rescaled rows
    prove nothing, because the heal replaced the stamps that would tell.
    """
    if _rescaled(prev) or _rescaled(bar):
        return _rescaled(prev) and not _rescaled(bar)
    return prev.stamp < bar.stamp


def _ahead(prev: Bar, bar: Bar) -> bool:
    """Whether the earlier row was sent again after the later one."""
    if _rescaled(prev) or _rescaled(bar):
        return _rescaled(bar) and not _rescaled(prev)
    return prev.stamp > bar.stamp


def _carries_on(px: float, prev: Bar, bar: Bar, events: Events) -> bool:
    """Whether the traded price carries on across the step, apart from a split that day: one company, one listing."""
    traded = abs(math.log(bar.closeunadj * events.split / prev.closeunadj))
    return (bar.date - prev.date).days <= GAP_DAYS and traded <= max(0.15, 0.3 * abs(math.log(px)))


def _missed(px: float, tolerance: float, prev: Bar, bar: Bar, events: Events, splits: Splits) -> bool:
    """Whether the older rows lack a split of ``px``.

    One or more consecutive recorded splits on or after the step must account for it.
    """
    if not _carries_on(px, prev, bar, events):
        return False
    later = sorted((d, v) for d, v in splits if d >= bar.date and v > 0)
    for i in range(len(later)):
        product = 1.0
        for _, value in later[i:]:
            product *= value
            # 1/12 is 0.083333333 in the events, so allow for their digits too.
            if abs(px * product - 1) <= tolerance + 1e-4:
                # On its own day a real split moves the traded price, so closing the step brings the closes together.
                return later[i][0] > bar.date or (
                    abs(math.log(bar.close / (prev.close * px))) < abs(math.log(bar.close / prev.close)))
    return False


def _paid(tr: float, rounding: float, bar: Bar, basis: Optional[int], dividends: Sequence[Event]) -> bool:
    """Whether the older rows lack a closeadj factor ``tr`` that consecutive recorded dividends account for.

    They are dated from the step to the later row's stamp: a row cannot carry a dividend paid after it was sent. A
    spinoff's recorded value counts as a dividend.
    """
    after = [e for e in dividends if bar.date <= e.date <= bar.stamp.date() and e.close > 0 and e.closeunadj > 0]
    for basis_price in (0, 1) if basis is None else (basis,):
        for i in range(len(after)):
            product, size = 1.0, 0.0
            for e in after[i:]:
                part = e.value / (e.closeunadj if basis_price else e.close)
                product, size = product / (1 + part), size + part
                if abs(tr / product - 1) <= 0.02 * size + rounding:
                    return True
    return False


def _bases_differ(bar: Bar, events: Events) -> bool:
    """Whether the step can tell a dividend adjusted for later splits from one stored as traded."""
    adjusted, traded = dividend_steps(bar, events)
    return abs(adjusted / traded - 1) > 0.05 * abs(max(adjusted, traded) - 1) + 0.0004


def dividend_basis(rows: Iterable[Row]) -> Dict[str, int]:
    """Per ticker, whether its dividends go with close (0) or closeunadj (1), from days the vendor sent whole.

    Dividends older than the vendor's five years stay as traded in ``actions``, so days on rescaled rows don't count.
    """
    votes: Dict[str, Counter] = defaultdict(Counter)
    for ticker, prev, bar, events in rows:
        if _rescaled(prev) or prev.stamp != bar.stamp:
            continue
        if events.dividend > 0 and not events.unsure and _bases_differ(bar, events):
            clean = [step(prev, bar, events, basis=b).tr_clean for b in (0, 1)]
            if clean[0] != clean[1]:
                votes[ticker][clean.index(True)] += 1
    return {t: v.most_common(1)[0][0] for t, v in votes.items() if v.most_common(1)[0][1] >= 0.8 * sum(v.values())}


def split_ratio(factor: float, tolerance: float) -> Optional[float]:
    """The split ``factor`` is within ``tolerance`` of: n for 1, 1 for n, or both numbers up to 21 (21 for 20 is 5%)."""
    whole = factor if factor >= 1 else 1 / factor
    for ratio in (float(round(whole)), float(Fraction(whole).limit_denominator(20))):
        if abs(ratio / whole - 1) <= tolerance and (ratio == round(ratio) or Fraction(ratio).limit_denominator(20).numerator <= 21):
            return ratio if factor >= 1 else 1 / ratio
    return None


def judge(ticker: str, prev: Bar, bar: Bar, events: Events, basis: Optional[int],
          splits: Splits = (), dividends: Sequence[Event] = ()) -> Optional[Found]:
    """What one step is, by itself; None when it is explained."""
    known = 0 if basis is None else basis
    as_known = Events(events.dividend, events.split)
    now = step(prev, bar, as_known, basis=known)
    if now.clean:
        return None

    def left(cause: str) -> Found:
        return Found(ticker, bar.date, cause)

    if events.unsure:
        return left(UNSURE)
    fresh = (bar.stamp.date() - bar.date).days <= FRESH_DAYS
    if not _behind(prev, bar) or (fresh and not _rescaled(prev) and not events.dividend and events.split == 1):
        return left(VENDOR)
    if basis is None and events.dividend > 0 and not now.tr_clean and _bases_differ(bar, events):
        return left(BASIS)
    px = tr = 1.0
    cause = ""
    if not now.tr_clean:
        rounding = HALF_UNIT * (1 / bar.close + 1 / bar.closeadj + 1 / prev.close + 1 / prev.closeadj)
        if abs(now.tr - 1) >= 3 * rounding:
            tr, cause = now.tr, WRONG_DIVIDEND if events.dividend > 0 and now.tr > 1 else MISSED_DIVIDEND
            if cause == MISSED_DIVIDEND and not _paid(tr, rounding, bar, basis, dividends):
                return left(NO_DIVIDEND)
    if not now.px_clean:
        rounding = HALF_UNIT * (1 / bar.close + 1 / bar.closeunadj + 1 / prev.close + 1 / prev.closeunadj)
        ratio = split_ratio(now.px, 2 * rounding)
        if ratio and ratio != 1 and _missed(ratio, 2 * rounding, prev, bar, events, splits):
            px, cause = ratio, MISSED_SPLIT
        elif _rescaled(prev) and ratio in (None, 1.0) and events.split == 1 and (
                abs(math.log(now.px)) <= WRONG_FACTOR or _missed(now.px, SMALL, prev, bar, events, splits)):
            # Only a split moves close/closeunadj, so the rows before go to the ratio of the vendor's row.
            theirs = bar.close / bar.closeunadj
            px = (split_ratio(theirs, 2 * rounding) or theirs) / (prev.close / prev.closeunadj)
            cause = ROUNDING
        elif abs(now.px - 1) > SMALL:
            return left(OTHER if ratio is None else NO_EVENT)
    if not cause:
        return left(COARSE)
    return Found(ticker, bar.date, cause, px, tr)


def _cancel(newer: Sequence[Any], older: Sequence[Any], rows: Sequence[Row]) -> bool:
    """Whether two steps undo each other, so that the rows before both and after both are on one basis."""
    events = {bar.date: e for _, _, bar, e in rows}
    moves = []
    for prev, bar in (newer[:2], older[:2]):
        s = step(prev, bar, events[bar.date])
        moves.append((math.log(s.px), math.log(s.tr)))
    return all(abs(a + b) <= 0.2 * max(abs(a), abs(b), 0.0005) for a, b in zip(*moves))


def judge_ticker(rows: Sequence[Row], basis: Optional[int], splits: Splits = (),
                 dividends: Sequence[Event] = ()) -> List[Found]:
    """The ticker's unexplained steps, newest first."""
    out: List[Found] = []
    ordered = sorted(rows, key=lambda r: r[2].date, reverse=True)
    judged = [(prev, bar, judge(ticker, prev, bar, events, basis, splits, dividends)) for ticker, prev, bar, events in ordered]
    judged = [j for j in judged if j[2]]
    paired = False  # the previous, newer step already belongs to a stretch
    for i, (prev, bar, found) in enumerate(judged):
        newer, older = judged[i - 1] if i else None, judged[i + 1] if i + 1 < len(judged) else None
        if paired:
            paired = False
        elif (found.cause not in LEFT or found.cause in (NO_EVENT, NO_DIVIDEND)) and older and _ahead(older[0], older[1]):
            # Newer rows on both sides: only the stretch between them is behind, not the history before it.
            found, paired = Found(found.ticker, found.day, STALE_STRETCH), True
        elif found.cause not in LEFT and newer and _ahead(newer[0], newer[1]) and (
                i < 2 or not (out[-2].cause == STALE_STRETCH or _cancel(judged[i - 2], newer, ordered))) and _cancel(
                    newer, (prev, bar), ordered):
            # The rows on both sides agree: only those between were sent again. (A newer step that already undoes
            # one before it belongs to a stretch of its own, and says nothing about this one.)
            found = Found(found.ticker, found.day, RESENT)
        out.append(found)
    return out


def factors_of(found: Sequence[Found]) -> List[Factor]:
    """The multipliers of each stretch of one ticker's rows: every step newer than a row applies to it."""
    steps = sorted((f for f in found if f.cause not in LEFT), key=lambda f: f.day, reverse=True)
    out: List[Factor] = []
    px = tr = 1.0
    for i, f in enumerate(steps):
        px, tr = px * f.px, tr * f.px * f.tr
        start = steps[i + 1].day if i + 1 < len(steps) else BEGINNING
        out.append(Factor(f.ticker, start, f.day, px, tr, 0, "apply", f.cause))
    return out


def find(client: Any, table: str, tickers: Optional[Sequence[str]] = None) -> Plan:
    """Read every step of the table and decide what to do. It writes nothing."""
    plan = Plan(table)
    newest = client.query(f"SELECT max(date) FROM {table}").result_rows[0][0]
    last = newest - timedelta(days=PENDING_DAYS)
    span = dict(first=BEGINNING + timedelta(days=1), last=last)
    named = f" AND ticker IN ({', '.join(map(_q, tickers))})" if tickers else ""
    rows: Dict[str, List[Row]] = defaultdict(list)
    for bucket in range(BUCKETS):
        where = f"cityHash64(ticker) % {BUCKETS} = {bucket} AND NOT startsWith(ticker, 'UNKNOWN:'){named}"
        for row in read_steps(client, steps_sql(table, where=where, **span) + LIMITS):
            rows[row[0]].append(row)
    unclear = sorted({t for t, steps in rows.items() for _, _, bar, events in steps
                      if events.dividend > 0 and _bases_differ(bar, events)})
    basis: Dict[str, int] = {}
    for chunk in _chunks(unclear):
        where = f"ticker IN ({', '.join(map(_q, chunk))})"
        basis.update(dividend_basis(read_steps(
            client, steps_sql(table, where=where, having="dividend > 0", dividends=True, **span) + LIMITS)))
    recorded = read_events(client, table, {
        t: (min(bar.date for _, _, bar, _ in steps) - timedelta(days=1), newest) for t, steps in rows.items()})
    for ticker in sorted(rows):
        events = recorded.get(ticker, [])
        splits = [(e.date, e.value) for e in events if e.action in ("split", "adrratiosplit") and e.value > 0]
        dividends = [e for e in events if e.action in ("dividend", "spinoffdividend") and e.value > 0]
        found = judge_ticker(rows[ticker], basis.get(ticker), splits, dividends)
        plan.found += found
        plan.factors += factors_of(found)
    plan.rows, plan.pieces = _reach(client, table, plan.factors)
    return plan


def _reach(client: Any, table: str, factors: Sequence[Factor]) -> Tuple[int, Dict[str, int]]:
    """The rows the factors change, and the derived pieces those rows would make stale, by kind."""
    ends: Dict[str, date] = {}
    for f in factors:
        ends[f.ticker] = max(f.to_date, ends.get(f.ticker, f.to_date))
    rows, pieces = 0, Counter()
    lineage = _exists(client, "build_state")
    dates: Set[date] = set()
    for chunk in _chunks(sorted(ends.items())):
        values = "values('ticker String, stop Date', " + ", ".join(f"({_q(t)}, '{d}')" for t, d in chunk) + ")"
        names = ", ".join(_q(t) for t, _ in chunk)
        joined = f"INNER JOIN {values} AS e ON e.ticker = p.ticker WHERE p.date < e.stop"
        source = f"(SELECT ticker, date FROM {table} FINAL WHERE ticker IN ({names})) AS p"
        rows += _count(client, f"SELECT count() FROM {source} {joined}{LIMITS}")
        if lineage:
            dates.update(r[0] for r in client.query(f"SELECT DISTINCT p.date FROM {source} {joined}{LIMITS}").result_rows)
            pieces["ticker_period"] += _count(
                client,
                f"SELECT count() FROM (SELECT ticker, y FROM (SELECT DISTINCT p.ticker AS ticker, toYear(p.date) AS y "
                f"FROM {source} {joined})) AS r INNER JOIN (SELECT ticker, toYear(period_start) AS y FROM build_state FINAL "
                f"WHERE kind = 'ticker_period' AND code_fp != 0 AND ticker IN ({names})) AS b "
                f"ON b.ticker = r.ticker AND b.y = r.y{LIMITS}")
    if dates:
        pieces["date"] = _count(client, "SELECT count() FROM build_state FINAL WHERE kind = 'date' AND code_fp != 0 "
                                f"AND period_start IN ({', '.join(map(_d, sorted(dates)))}){LIMITS}")
    return rows, dict(pieces)


def plan_text(plan: Plan) -> str:
    steps, names = Counter(f.cause for f in plan.found), defaultdict(set)
    for f in plan.found:
        names[f.cause].add(f.ticker)
    lines = [f"{plan.table.upper()}: {len({f.ticker for f in plan.factors})} ticker(s) and {plan.rows:,} older rows to repair"]
    for title, causes in (("repair", (MISSED_SPLIT, ROUNDING, WRONG_DIVIDEND, MISSED_DIVIDEND)), ("leave", LEFT)):
        lines += [f"  {title}: {cause}: {steps[cause]} step(s) in {len(names[cause])} ticker(s)" for cause in causes if steps[cause]]
    if plan.pieces:
        lines.append(f"  derived pieces this could make stale, at most: {plan.pieces.get('ticker_period', 0):,} by ticker and "
                     f"period, {plan.pieces.get('date', 0):,} by date")
    return "\n".join(lines)


def repair(client: Any, table: str, reason: str, tickers: Optional[Sequence[str]] = None) -> Plan:
    """Back up the rows and rescale them. A repair or load that stopped earlier is finished first."""
    with price_writer(client):
        ensure_tables(client)
        finish_open_runs(client, table)
        plan = find(client, table, tickers)
        if plan.factors:
            run_id = save_run(client, table, "repair", plan.factors, file=reason)
            _finish(client, table, run_id, "repair", check=False)
            print(f"{table.upper()}: the rows as they were are in price_adjustment_rows. To put them back: "
                  f"sigmarail-price-runs --restore {run_id}", flush=True)
    return plan


def main(argv: Optional[Sequence[str]] = None) -> int:
    from sigmarail.database import get_client
    from sigmarail.price_renames import daily_update_lock_path, hold_daily_update_lock

    parser = argparse.ArgumentParser(description="Find, and with --apply repair, price steps that no event explains.")
    parser.add_argument("--table", choices=sorted(PRICE_TABLES), action="append", help="Only this table (default: both)")
    parser.add_argument("--tickers", help="Only these tickers, separated by commas")
    parser.add_argument("--report", type=Path, help="Write every step found to this new file, as JSON lines")
    parser.add_argument("--apply", action="store_true", help=f"Write the repair. Needs {APPROVAL}")
    args = parser.parse_args(argv)
    reason = os.environ.get(APPROVAL, "").strip()
    if args.apply and not reason:
        print("A repair of stored prices needs the owner's yes for this run, with the reason (ADR 0163): set "
              f"{APPROVAL} to the owner's reason. A retry is a new ask. Nothing was changed.", file=sys.stderr)
        return 2
    if args.report and args.report.exists():
        print(f"{args.report} already exists. Nothing was changed.", file=sys.stderr)
        return 2
    lock = None
    if args.apply:
        path = daily_update_lock_path()
        lock = hold_daily_update_lock(path) if path else None
        if lock is None:
            print("Nothing was changed, because the daily update's lock could not be taken. Set "
                  "SIGMARAIL_UPDATE_LOCK_FILE or SIGMARAIL_LOG_DIR as the data updater does, and wait until no "
                  f"update holds it ({path}).", file=sys.stderr)
            return 2
        print(f"The owner's reason: {reason}", flush=True)
    try:
        client = get_client()
        tickers = [t.strip().upper() for t in (args.tickers or "").split(",") if t.strip()] or None
        plans = [repair(client, t, reason, tickers) if args.apply else find(client, t, tickers)
                 for t in sorted(set(args.table or PRICE_TABLES))]
        for plan in plans:
            print(plan_text(plan), flush=True)
        if args.report:
            with args.report.open("x", encoding="utf-8") as file:
                file.writelines(json.dumps({"table": p.table, "ticker": f.ticker, "date": f.day.isoformat(),
                                            "cause": f.cause, "px": f.px, "tr": f.tr}) + "\n" for p in plans for f in p.found)
        if not args.apply:
            print("Nothing was changed: this was a dry run.")
        return 0
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
