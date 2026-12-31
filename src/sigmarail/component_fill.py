"""Fill the tables divided from ``screener_price_tech_daily``, while they are on hold (#1682).

    python -m sigmarail.component_fill --sample 250                       # chosen stocks, full history
    python -m sigmarail.component_fill --tickers AAPL,MSFT                # these stocks, full history
    python -m sigmarail.component_fill --all --start 2026-01-01 --end 2026-12-31
    python -m sigmarail.component_fill --resume 1871234567890123456       # what that run left
    python -m sigmarail.component_fill --record-dates --start 2026-12-01 --end 2026-12-31

A run cuts its work into batches of at most 250 stocks and one calendar year, newest year first,
and stores them in ``lineage_work`` before it writes anything. Each batch replaces its stocks' rows
of that year by inserts (:mod:`sigmarail.replace_rows`) and is recorded as done after its deletion
markers are in. A run that stopped is finished with ``--resume`` and its number: only batches not
recorded are built, each from its start. A run that stopped while it was planned is refused, and so is
one with a planned ticker that is no longer admitted or has another ``permaticker``: its batches name
tickers, and a stock renamed since would be left out. Tickers admitted since then are printed: the run
does not cover them.

No statement may use more than ``--max-memory-gb``. A batch that would is run again with its stocks
in twice as many parts. Each batch prints its rows, seconds and peak memory, and each table its
seconds for a million rows. ``--plan`` prints the batches' size and writes nothing.

It holds the populate lock, so it and a populate never write at the same time.

``--record`` also records each batch's pieces in ``build_state`` with the fingerprints their sources
had when the command started, so that a populate finds them current once the table comes off hold. It
first reads every source once. Without it a filled piece has no state, and that populate builds it
again.

A date piece in ``build_state`` says that a table is loaded for a day, and a paper session needs one
(ADR 0099 rule 1). A day gets one only while its source is loaded for that day and the table holds
exactly the stocks the source has (:func:`record_days`). ``--all --record`` gives them to the days it
filled, and ``--record-dates`` to days filled before, without filling. A run for some stocks, or a
resumed one, gives a day none; it only renews those it had to remove. A run that stopped leaves them
out: record the days again.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, TypeVar

from . import fingerprints, lineage
from .build_id import build_id_text
from .config import create_shared_parser, process_shared_args
from .fingerprints import quote_string
from .replace_rows import replace_rows
from .stock_key import (
    NAMED,
    STOCK_KEY,
    OtherKeyError,
    RepeatedRowError,
    refuse_other_key,
    refuse_repeated_rows,
    rows_of,
)
from .transform_sql import TransformSpec, discover_transform_specs, output_columns, register_transform_view, view_call

COMPONENTS = ("screener_core_daily", "screener_split_prices_daily")
#: The table they are divided from.
PRESENT = "screener_price_tech_daily"
#: Each on-hold table that a paper session reads by day, and the table whose admitted rows it holds.
ROW_SOURCES = {"screener_core_daily": "daily_metrics", "screener_split_prices_daily": "daily_metrics",
               "daily_total_return": "daily_prices"}
#: At most this many stocks and one calendar year in a batch (#1682, "Fill and check").
BATCH_TICKERS = 250
MAX_MEMORY_GB = 4.0
#: Typed tickers are written into one statement, so their number is limited.
MAX_TYPED = 1000
#: Every stock over a longer range than this needs the owner's yes, with the reason (ADR 0133).
UNAPPROVED_DAYS = 366
ROUND = 1
CAUSE = "manual"
#: Round 0 holds what a run was planned from: a row for each admitted ticker, whose cause ends in its
#: ``permaticker``; then a row without a ticker for each table, which says all of its work is planned.
PLANNED = "planned"
PLANNED_ROUND = 0

T = TypeVar("T")


class FillError(RuntimeError):
    """The fill cannot run as asked; the text says why."""


@dataclass(frozen=True)
class Batch:
    work: lineage.Work
    start: date
    end: date
    tickers: int

    def scope(self, parts: int = 1, part: int = 0, key: Sequence[str] = ()) -> str:
        """The batch's rows, or those of one part of its stocks, in a table with the sort ``key``."""
        return rows_of(self.work.target, key, self.stocks(parts, part), self.days())

    def stocks(self, parts: int = 1, part: int = 0) -> str:
        """The condition that ``ticker`` is one of the batch's, or of one part of them."""
        one = f" AND cityHash64(ticker) % {parts} = {part}" if parts > 1 else ""
        return f"ticker IN ({self.work.tickers()}){one}"

    def days(self) -> str:
        return f"date BETWEEN {_day(self.start)} AND {_day(self.end)}"

    def params(self, parts: int = 1, part: int = 0) -> Dict[str, Any]:
        """The parameters with which a transform view returns the batch, or one part of its stocks."""
        return {**self.work.params(), "work_parts": parts, "work_part": part,
                "chunk_start_date": str(self.start), "chunk_end_date": str(self.end)}


class Meter:
    """A client that keeps the rows written and the peak memory of each command it runs."""

    def __init__(self, client: Any):
        self.client = client
        self.commands: List[Tuple[int, int]] = []

    def query(self, *args: Any, **kwargs: Any) -> Any:
        return self.client.query(*args, **kwargs)

    def command(self, *args: Any, **kwargs: Any) -> Any:
        done = self.client.command(*args, **kwargs)
        summary = done.summary
        self.commands.append((int(summary["written_rows"]), int(summary["memory_usage"])))
        return done


def _day(value: date) -> str:
    return f"toDate('{value.isoformat()}')"


def specs_of(targets: Sequence[str]) -> Dict[str, TransformSpec]:
    """The transform of each table, from the schema files of the running code."""
    found = {spec.target: spec for spec in discover_transform_specs() if spec.target in targets}
    if missing := sorted(set(targets) - set(found)):
        raise FillError(f"no transform for {', '.join(missing)}")
    return found


# --- which stocks ----------------------------------------------------------------------------


def typed_sql(tickers: Sequence[str]) -> str:
    return f"SELECT arrayJoin([{', '.join(quote_string(t) for t in tickers)}]) AS ticker"


def sample_sql(count: int) -> str:
    """``count`` stocks: a fifth each with a split, a reverse split, a dividend and a spinoff, and
    with none of these. A stock with several counts for the rarest. The choice is by hash, so
    it is the same each time while the data is."""
    return f"""
        SELECT ticker FROM (
            SELECT ticker, multiIf(spinoff, 1, reverse, 2, split, 3, dividend, 4, 5) AS kind
            FROM (
                SELECT g.ticker AS ticker,
                       countIf(a.action IN ('spinoff', 'spinoffdividend')) > 0 AS spinoff,
                       countIf(a.action IN ('split', 'adrratiosplit') AND a.value < 1) > 0 AS reverse,
                       countIf(a.action IN ('split', 'adrratiosplit') AND a.value > 1) > 0 AS split,
                       countIf(a.action = 'dividend') > 0 AS dividend
                FROM admitted_tickers AS g LEFT JOIN actions AS a FINAL ON a.ticker = g.ticker
                WHERE g.ticker IN (SELECT ticker FROM daily_metrics)
                GROUP BY g.ticker
            )
            ORDER BY cityHash64(ticker), ticker
            LIMIT {-(-count // 5)} BY kind
        )
        LIMIT {count}"""


def pieces_sql(target: str, tickers: Optional[str], start: Optional[date], end: Optional[date],
               row_tables: Sequence[str] = ("daily_metrics", PRESENT), key: Sequence[str] = ()) -> str:
    """The batch, stock and dates of each piece of work.

    A stock has a piece for each year in which the table itself or one of ``row_tables`` holds it. For
    a component of the screener these are three tables: ``daily_metrics``, which
    decides the rows; the table itself, so that a stored row whose source row is gone gets its
    marker; and the present table, so that the comparison sees a row only that one holds. In a table
    whose ``key`` has ``permaticker``, a stored row counts for its security's current ticker."""
    where = " AND ".join([
        *([f"ticker IN ({tickers})"] if tickers else []),
        *([f"date >= {_day(start)}"] if start else []),
        *([f"date <= {_day(end)}"] if end else []),
    ]) or "1"
    current = f"""(
                    SELECT c.date AS date, ifNull(nullIf(toString(t.ticker), ''), c.ticker) AS ticker
                    FROM {target} AS c LEFT ANY JOIN admitted_tickers AS t ON t.{STOCK_KEY} = c.{STOCK_KEY}
                    WHERE c.ticker != '')"""
    held = " UNION DISTINCT ".join(
        f"SELECT DISTINCT toYear(date) AS year, ticker FROM {table} WHERE {where}"
        for table in (current if STOCK_KEY in key else target, *(t for t in row_tables if t != target)))
    first = f"greatest(makeDate(year, 1, 1), {_day(start)})" if start else "makeDate(year, 1, 1)"
    last = f"least(makeDate(year, 12, 31), {_day(end)})" if end else "makeDate(year, 12, 31)"
    return f"""
        SELECT dense_rank() OVER (ORDER BY year DESC, batch) AS no, ticker,
               {first} AS first_day, {last} AS last_day
        FROM (
            SELECT year, ticker, intDiv(row_number() OVER (PARTITION BY year ORDER BY ticker) - 1, {BATCH_TICKERS}) AS batch
            FROM (
                {held}
            )
        )"""


def plan(client: Any, build: str, target: str, pieces: str, settings: Dict[str, Any]) -> None:
    """Store the run's batches for ``target``."""
    client.command(
        f"INSERT INTO lineage_work ({lineage.WORK_COLUMNS}) "
        f"SELECT {quote_string(build)}, {quote_string(target)}, {ROUND}, no, ticker, "
        f"first_day, last_day, {quote_string(CAUSE)}, first_day, last_day FROM ({pieces})",
        settings=settings)


def record_admitted(client: Any, build: str, target: str) -> None:
    """Keep the admitted tickers and their ``permaticker`` with the run, before it is planned."""
    client.command(
        f"INSERT INTO lineage_work ({lineage.WORK_COLUMNS}) "
        f"SELECT {quote_string(build)}, {quote_string(target)}, {PLANNED_ROUND}, 0, ticker, "
        f"toDate(0), toDate(0), concat('{PLANNED} ', {STOCK_KEY}), toDate(0), toDate(0) FROM admitted_tickers")


def refuse_changed_tickers(client: Any, build: str) -> List[str]:
    """Raise when a ticker the run planned has another ``permaticker`` now, or none. Returns the tickers
    admitted since it was planned, which it does not cover."""
    run = f"build_id = {quote_string(build)}"
    then = (f"SELECT ticker, substring(toString(cause), {len(PLANNED) + 2}) AS id FROM lineage_work FINAL "
            f"WHERE {run} AND round = {PLANNED_ROUND} AND ticker != ''")
    if not client.query(f"SELECT count() FROM ({then})").result_rows[0][0]:
        raise FillError(f"run {build} has no record of the admitted tickers it was planned from, so a renamed "
                        "stock could be left out: start a new run")
    now = f"SELECT toString(ticker) AS ticker, {STOCK_KEY} AS id FROM admitted_tickers"
    changed = client.query(f"""
        SELECT planned.ticker, was.id, admitted.id, moved.ticker
        FROM (SELECT DISTINCT ticker FROM lineage_work WHERE {run} AND round = {ROUND}) AS planned
        LEFT ANY JOIN ({then}) AS was ON was.ticker = planned.ticker
        LEFT ANY JOIN ({now}) AS admitted ON admitted.ticker = planned.ticker
        LEFT ANY JOIN (SELECT * FROM ({now}) WHERE id != '') AS moved ON moved.id = was.id
        WHERE was.id != admitted.id ORDER BY planned.ticker
        SETTINGS join_use_nulls = 0""").result_rows
    if changed:
        said = [f"{ticker} ({STOCK_KEY} {was or 'none'}) "
                + (f"now has {STOCK_KEY} {is_}" if is_ else f"is now {to}" if to else "is no longer admitted")
                for ticker, was, is_, to in changed[:NAMED]]
        more = f"; and {len(changed) - NAMED} more" if len(changed) > NAMED else ""
        raise FillError(f"run {build} can't be resumed, because tickers it planned have changed since: "
                        f"{'; '.join(said)}{more}. Start a new run")
    return [row[0] for row in client.query(
        f"SELECT ticker FROM ({now}) WHERE ticker NOT IN (SELECT ticker FROM ({then})) ORDER BY ticker").result_rows]


def record_planned(client: Any, build: str, targets: Sequence[str]) -> None:
    """Record in one insert that every table's work is planned. Until then the run is refused: it
    could lack a table it was asked for, and nothing else would show that."""
    names = ", ".join(quote_string(t) for t in targets)
    client.command(
        f"INSERT INTO lineage_work ({lineage.WORK_COLUMNS}) "
        f"SELECT {quote_string(build)}, arrayJoin([{names}]), {PLANNED_ROUND}, 0, '', "
        f"toDate(0), toDate(0), '{PLANNED}', toDate(0), toDate(0)")


def stored_targets(client: Any, build: str) -> List[str]:
    """The tables a fill run was asked for."""
    found = {row[0] for row in client.query(
        f"SELECT DISTINCT target FROM lineage_work WHERE build_id = {quote_string(build)}").result_rows}
    if not found:
        raise FillError(f"no run {build} in lineage_work")
    if other := sorted(found - set(COMPONENTS)):
        raise FillError(f"run {build} is not a component fill: it built {', '.join(other)}")
    # A run from before the record existed built its first batch only after planning every table.
    if not client.query(
            f"SELECT count() FROM lineage_work WHERE build_id = {quote_string(build)} "
            f"AND ((round = {PLANNED_ROUND} AND ticker = '') OR done_at > toDateTime64(0, 3, 'UTC'))").result_rows[0][0]:
        raise FillError(f"run {build} stopped before all its work was planned: start a new run")
    return [target for target in COMPONENTS if target in found]


def batches(client: Any, build: str, target: str, *, done: bool) -> List[Batch]:
    """A run's batches in order: those recorded as done, or those not."""
    rows = client.query(
        "SELECT chunk_no, min(chunk_start), max(chunk_end), count() FROM lineage_work FINAL "
        f"WHERE {lineage.work_where(build, target, ROUND)} GROUP BY chunk_no "
        f"HAVING (min(done_at) > toDateTime64(0, 3, 'UTC')) = {int(done)} ORDER BY chunk_no").result_rows
    return [Batch(lineage.Work(build, target, ROUND, no), start, end, count) for no, start, end, count in rows]


# --- the write -------------------------------------------------------------------------------


@dataclass
class Written:
    rows: int
    markers: int
    seconds: float
    memory: int
    parts: int


def in_parts(batch: Batch, attempt: Callable[[int], T], parts: int = 1) -> Tuple[T, int]:
    """:func:`sigmarail.lineage.in_parts` for a batch: a memory failure attempts all of it again."""
    return lineage.in_parts(f"batch {batch.work.no}", attempt, parts)


def forget_state(client: Any, batch: Batch) -> None:
    """Delete the recorded state of the pieces the batch writes into: it describes the rows before."""
    pieces = (f"`table` = {quote_string(batch.work.target)} "
              f"AND period_end >= {_day(batch.start)} AND period_start <= {_day(batch.end)} "
              f"AND (kind = 'date' OR ticker IN ({batch.work.tickers()}))")
    if client.query(f"SELECT count() FROM build_state WHERE {pieces}").result_rows[0][0]:
        client.command(f"DELETE FROM build_state WHERE {pieces}")


def _with_schedule(pop: Any, targets: Sequence[str]) -> Tuple[List[TransformSpec], List[TransformSpec]]:
    """The transforms of ``targets``, and every scheduled one with them."""
    held = list(specs_of(targets).values())
    return held, [s for s in pop._get_transform_specs(None) if s.target not in targets] + held


def recorded_days(client: Any, target: str) -> Set[date]:
    """The days on which ``target`` has a date piece."""
    return {row[0] for row in client.query(
        f"SELECT period_start FROM build_state FINAL WHERE `table` = {quote_string(target)} AND kind = 'date'"
    ).result_rows}


def day_check_sql(target: str, start: date, end: date) -> str:
    """For each day on which ``target`` or its row source has a row: the stocks the source has, those
    of them the table lacks, and the rows of the table the source doesn't have. A row under a former
    ticker, or of a stock no longer admitted, is one the source doesn't have."""
    days = f"BETWEEN {_day(start)} AND {_day(end)}"
    return f"""
        SELECT day, countIf(is_source), countIf(is_source AND NOT is_stored), countIf(NOT is_source)
        FROM (
            SELECT day, id, name, max(source) AS is_source, max(stored) AS is_stored
            FROM (
                SELECT p.date AS day, toString(a.{STOCK_KEY}) AS id, toString(p.ticker) AS name, 1 AS source, 0 AS stored
                FROM {ROW_SOURCES[target]} AS p FINAL INNER JOIN admitted_tickers AS a ON a.ticker = p.ticker
                WHERE p.date {days}
                UNION ALL
                SELECT date, toString({STOCK_KEY}), toString(ticker), 0, 1 FROM {target} FINAL WHERE date {days}
            )
            GROUP BY day, id, name
        )
        GROUP BY day ORDER BY day"""


def record_days(pop: Any, target: str, days: Sequence[Tuple[date, date]], settings: Dict[str, Any],
                only: Optional[Set[date]] = None) -> Tuple[Set[date], List[str]]:
    """Write the date piece of each day in the ranges ``days`` (of those in ``only``) on which its source
    is loaded and ``target`` holds exactly the stocks the source has. Returns those days, and what is
    wrong with the others.

    The caller holds the populate lock and has removed the pieces these days had."""
    held, specs = _with_schedule(pop, [target])
    today = getattr(pop, "_lineage_today", None) or date.today()
    driver = lineage.Driver(pop, held, specs, lineage.effective_today(pop.client, today), today, record_only=True)
    driver.settings = settings
    node = driver.nodes[0]
    source = ROW_SOURCES[target]
    loaded = recorded_days(driver.client, source)
    recorded: Set[date] = set()
    refused: List[str] = []
    for first, last in days:
        for lo, hi in lineage.split_range(first, last, lineage.DATE_PIECE_SLICE_DAYS, per_ticker=False,
                                          today=driver.effective):
            whole = set()
            for day, stocks, lacking, other in driver.client.query(
                    day_check_sql(target, lo, hi), settings=settings).result_rows:
                if only is not None and day not in only:
                    continue
                if day not in loaded:
                    refused.append(f"{target} {day}: {source} is not recorded as loaded")
                elif lacking or other:
                    refused.append(f"{target} {day}: {lacking:,} of {stocks:,} stocks have no row, "
                                   f"and {other:,} rows are not expected")
                else:
                    whole.add(day)
            if not whole:
                continue
            fresh = driver._fingerprint(node, f"date BETWEEN {_day(lo)} AND {_day(hi)}", "date")
            rows = [[target, "date", *key, *found] for key, found in fresh.items() if key[1] in whole]
            driver.client.insert("build_state", rows, column_names=list(fingerprints.FINGERPRINT_COLUMNS))
            recorded |= whole
    return recorded, refused


def renew_days(pop: Any, target: str, before: Set[date], settings: Dict[str, Any]) -> None:
    """Write again the date pieces a fill removed: ``before`` holds the days that had one."""
    removed = before - recorded_days(pop.client, target)
    if removed:
        _, refused = record_days(pop, target, [(min(removed), max(removed))], settings, removed)
        for line in refused:
            print(f"No longer recorded as loaded: {line}", flush=True)


def record_dates(pop: Any, targets: Sequence[str], start: date, end: date, settings: Dict[str, Any]) -> None:
    """Record the days from ``start`` to ``end`` that are filled for every stock. Raises, after recording
    those, when there is a day that is not."""
    wrong: List[str] = []
    for target in targets:
        pop.client.command(f"DELETE FROM build_state WHERE `table` = {quote_string(target)} AND kind = 'date' "
                           f"AND period_start BETWEEN {_day(start)} AND {_day(end)}")
        recorded, refused = record_days(pop, target, [(start, end)], settings)
        span = f", {min(recorded)} to {max(recorded)}" if recorded else ""
        print(f"{target}: {len(recorded):,} days recorded as loaded{span}", flush=True)
        wrong += refused or ([] if recorded else [f"{target}: no rows from {start} to {end}"])
    if wrong:
        more = f"\nand {len(wrong) - NAMED} more" if len(wrong) > NAMED else ""
        raise FillError("Not recorded as loaded:\n" + "\n".join(wrong[:NAMED]) + more)


class Recorder:
    """Records filled batches in ``build_state`` as a populate would have (ADR 0068 rule 7).

    The inputs are the fingerprints taken here, before the first row is written. A source that
    changes during the fill therefore leaves its pieces stale, never wrongly current."""

    def __init__(self, pop: Any, targets: Sequence[str], build_id: int):
        pop.build_id = build_id  # a resumed run's rows carry that run's number
        # With the schedule: a table that a scheduled transform writes keeps the state it has.
        held, specs = _with_schedule(pop, targets)
        client = pop._retrying_client()
        today = getattr(pop, "_lineage_today", None) or date.today()
        effective = lineage.effective_today(client, today)
        fingerprints.fingerprint_sources(client, specs, effective, settings=pop._populate_query_settings(),
                                         log=lambda line: print(line, flush=True))
        self.driver = lineage.Driver(pop, held, specs, effective, today, bodies=pop._view_bodies(), record_only=True)
        self.nodes = {node.target: node for node in self.driver.nodes}
        for node in self.driver.nodes:
            node.date_pieces = False  # the driver takes a day with any row as built; record_days checks it

    def record(self, batch: Batch) -> None:
        """Record the pieces that lie wholly in the batch's dates; the rest stay without state."""
        def period(day: date) -> Tuple[date, date]:
            return fingerprints.piece_period(day, self.driver.effective)

        node = self.nodes[batch.work.target]
        first, last = period(batch.start), period(batch.end)
        start = batch.start if first[0] == batch.start else first[1] + timedelta(days=1)
        end = batch.end if last[1] == batch.end else last[0] - timedelta(days=1)
        if start != batch.start or end != batch.end:
            print(f"  batch {batch.work.no}: a period only partly in {batch.start} to {batch.end} is not recorded",
                  flush=True)
        if start > end:
            return
        self.driver._build_chunk(node, self.driver._inputs(node), lineage.Chunk(start, end, batch.work, scoped=True))


def fill_batch(client: Any, spec: TransformSpec, batch: Batch, build_id: int, settings: Dict[str, Any],
               parts: int = 1, recorder: Optional[Recorder] = None) -> Written:
    """Replace the batch's rows and mark it done. A memory failure starts the whole batch again, so its
    markers are only ever written after all of its rows. The state the pieces had goes first, and
    ``recorder`` writes the new one before the batch counts as done."""
    columns = output_columns(spec)
    key = fingerprints.table_shape(client, spec.target)[0]
    forget_state(client, batch)
    started = time.monotonic()

    def attempt(parts: int) -> Meter:
        meter = Meter(client)
        replace_rows(
            meter, spec.target, scope=batch.scope(key=key), key=key, columns=columns, build_id=build_id, settings=settings,
            selects=[f"SELECT * FROM {view_call(spec, batch.params(parts, part))}" for part in range(parts)])
        return meter

    meter, parts = in_parts(batch, attempt, parts)
    if recorder:
        recorder.record(batch)
    lineage.mark_done(client, batch.work.where())
    *rows, markers = meter.commands  # replace_rows writes its markers last
    return Written(sum(n for n, _ in rows), markers[0], time.monotonic() - started,
                   max(memory for _, memory in meter.commands), parts)


def fill(client: Any, build_id: int, settings: Dict[str, Any], recorder: Optional[Recorder] = None) -> None:
    """Build every batch of the run that is not recorded as done."""
    build = build_id_text(build_id)
    targets = stored_targets(client, build)
    specs = specs_of(targets)
    for target in targets:
        register_transform_view(client, specs[target])
        left = batches(client, build, target, done=False)
        already = len(batches(client, build, target, done=True))
        print(f"{target}: {len(left)} batches to build, {already} already built", flush=True)
        parts, total = 1, []
        for batch in left:
            done = fill_batch(client, specs[target], batch, build_id, settings, parts, recorder)
            parts = done.parts  # what one batch needed, the next one likely needs too
            total.append(done)
            print(f"  batch {batch.work.no} ({batch.start} to {batch.end}, {batch.tickers} stocks): "
                  f"{done.rows:,} rows, {done.markers:,} markers, {done.seconds:.1f} s, "
                  f"{done.memory / 1e6:,.0f} MB", flush=True)
        rows, seconds = sum(d.rows for d in total), sum(d.seconds for d in total)
        rate = f", {seconds / rows * 1e6:.1f} s a million rows" if rows else ""
        print(f"{target}: {rows:,} rows, {sum(d.markers for d in total):,} markers, {seconds:.1f} s{rate}, "
              f"peak {max((d.memory for d in total), default=0) / 1e6:,.0f} MB", flush=True)


# --- the command -----------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        parents=[create_shared_parser()], description=__doc__.split("\n", 1)[0],
        epilog="Compare a run with the present table: python -m sigmarail.component_compare --run RUN")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--tickers", help=f"Comma-separated tickers, at most {MAX_TYPED}, over full history.")
    which.add_argument("--sample", type=int, metavar="N",
                       help="N stocks over full history, with splits, reverse splits, dividends, spinoffs and no event.")
    which.add_argument("--all", action="store_true", help="Every stock, from --start to --end.")
    which.add_argument("--resume", type=int, metavar="RUN", help="Build what this run left.")
    which.add_argument("--record-dates", action="store_true",
                       help="Fill nothing: record the days from --start to --end on which a table has every stock, "
                            f"so that a paper session finds them loaded. Tables: {', '.join(ROW_SOURCES)}.")
    parser.add_argument("--start", type=date.fromisoformat, help="First date, with --all or --record-dates.")
    parser.add_argument("--end", type=date.fromisoformat, help="Last date, with --all or --record-dates.")
    parser.add_argument("--table", action="append", choices=tuple(ROW_SOURCES),
                        help="Only this table; repeat for more. daily_total_return goes with --record-dates only.")
    parser.add_argument("--max-memory-gb", type=float, default=MAX_MEMORY_GB,
                        help=f"The most memory a statement may use (default {MAX_MEMORY_GB:g}).")
    parser.add_argument("--approved", metavar="REASON",
                        help=f"The owner's reason; needed for every stock over more than {UNAPPROVED_DAYS} days.")
    parser.add_argument("--record", action="store_true",
                        help="Also record the filled pieces in build_state, so that they count as current off hold. "
                             "A month or year that --start or --end cuts is not recorded.")
    parser.add_argument("--plan", action="store_true", help="Print the size of the work and write nothing.")
    return parser


def _selection(args: argparse.Namespace) -> Optional[str]:
    """The subquery of the chosen tickers; None for every stock."""
    if args.all:
        if not (args.start and args.end) or args.start > args.end:
            raise FillError("--all needs --start and a later or equal --end")
        if (args.end - args.start).days + 1 > UNAPPROVED_DAYS and not (args.approved or "").strip():
            raise FillError(f"every stock over more than {UNAPPROVED_DAYS} days needs the owner's yes: "
                            "give the reason with --approved")
        return None
    if args.start or args.end:
        raise FillError("--start and --end go with --all; a list of stocks is filled over its full history")
    if args.sample is not None:
        if not 1 <= args.sample <= MAX_TYPED:
            raise FillError(f"--sample takes 1 to {MAX_TYPED}")
        return sample_sql(args.sample)
    tickers = sorted({t.strip().upper() for t in args.tickers.split(",") if t.strip()})
    if not 1 <= len(tickers) <= MAX_TYPED:
        raise FillError(f"--tickers takes 1 to {MAX_TYPED} tickers")
    return typed_sql(tickers)


def memory_settings(gigabytes: float) -> Dict[str, Any]:
    """The query settings that hold a statement to ``gigabytes``."""
    limit = int(gigabytes * 1e9)
    if limit <= 0:
        raise FillError("--max-memory-gb must be above 0")
    spill = min(limit // 4, 1_000_000_000)
    return {"max_memory_usage": limit, "max_memory_usage_for_user": int(limit * 1.1),
            "max_bytes_before_external_group_by": spill, "max_bytes_before_external_sort": spill}


def _checked_keys(client: Any, targets: Sequence[str], settings: Dict[str, Any]) -> Dict[str, Sequence[str]]:
    """Each table's sort key, after checking that it is the declared one and no two source rows share it."""
    for target in targets:
        refuse_other_key(client, target)
    keys = {target: fingerprints.table_shape(client, target)[0] for target in targets}
    for target, key in keys.items():
        refuse_repeated_rows(client, target, key, settings)
    return keys


def run(args: argparse.Namespace, pop: Any) -> int:
    """Plan and fill, or finish ``--resume``'s run; returns the run's number, 0 for ``--plan``."""
    client = pop.client
    settings = {**pop._populate_query_settings(), **memory_settings(args.max_memory_gb)}
    if args.record_dates:
        if args.plan or args.record or not (args.start and args.end) or args.start > args.end:
            raise FillError("--record-dates needs --start and a later or equal --end, and takes no --plan or --record")
        targets = [t for t in ROW_SOURCES if not args.table or t in args.table]
        _checked_keys(client, targets, settings)
        record_dates(pop, targets, args.start, args.end, settings)
        return 0
    if other := sorted(set(args.table or ()) - set(COMPONENTS)):
        raise FillError(f"{', '.join(other)} is not filled here, only recorded with --record-dates")
    if args.resume is not None:
        if args.plan or args.table or args.start or args.end:
            raise FillError("--resume takes the run's own tables and dates")
        build_id = args.resume
        _checked_keys(client, stored_targets(client, build_id_text(build_id)), settings)
        if added := refuse_changed_tickers(client, build_id_text(build_id)):
            print(f"Admitted since run {build_id} was planned, and not covered by it: {', '.join(added)}. "
                  "Fill them with --tickers", flush=True)
    else:
        tickers = _selection(args)
        targets = [t for t in COMPONENTS if not args.table or t in args.table]
        keys = _checked_keys(client, targets, settings)
        pieces = {t: pieces_sql(t, tickers, args.start, args.end, key=keys[t]) for t in targets}
        if args.plan:
            for target, sql in pieces.items():
                count, stocks = client.query(
                    f"SELECT uniqExact(no), uniqExact(ticker) FROM ({sql})", settings=settings).result_rows[0]
                print(f"{target}: {count:,} batches, {stocks:,} stocks")
            return 0
        if not any(client.query(f"SELECT count() FROM ({sql})", settings=settings).result_rows[0][0]
                   for sql in pieces.values()):
            raise FillError("no stock has a row to fill")
        build_id = pop.build_id
        record_admitted(client, build_id_text(build_id), targets[0])
        for target, sql in pieces.items():
            plan(client, build_id_text(build_id), target, sql, settings)
        if args.tickers:
            planned = (f"SELECT ticker FROM lineage_work WHERE build_id = {quote_string(build_id_text(build_id))} "
                       f"AND round = {ROUND}")
            absent = client.query(f"SELECT ticker FROM ({tickers}) WHERE ticker NOT IN ({planned}) ORDER BY ticker")
            if absent.result_rows:
                print(f"No rows for {', '.join(row[0] for row in absent.result_rows)}", flush=True)
        record_planned(client, build_id_text(build_id), targets)
    print(f"Run {build_id}, at most {args.max_memory_gb:g} GB a statement. If it stops, finish it with "
          f"--resume {build_id}", flush=True)
    filled = stored_targets(client, build_id_text(build_id))
    before = {target: recorded_days(client, target) for target in filled}
    recorder = Recorder(pop, filled, build_id) if args.record else None
    fill(client, build_id, settings, recorder)
    if args.all and args.record:
        record_dates(pop, filled, args.start, args.end, settings)
    else:
        for target in filled:
            renew_days(pop, target, before[target], settings)
    return build_id


def main(argv: Optional[Sequence[str]] = None) -> int:
    from .populate import EXIT_LOCK_HELD, DataPopulator

    args = _parser().parse_args(argv)
    process_shared_args(args)
    pop = DataPopulator()
    try:
        if args.plan:
            run(args, pop)
            return 0
        with lineage.populate_lock(pop._lineage_lock_path()):
            run(args, pop)
    except lineage.PopulateLockHeld as error:
        print(error, file=sys.stderr)
        return EXIT_LOCK_HELD
    except (FillError, OtherKeyError, RepeatedRowError) as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
