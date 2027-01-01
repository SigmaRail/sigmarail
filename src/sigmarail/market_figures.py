"""Fill the Market page's tables for a range of dates, by hand (ADR 0164).

    python -m sigmarail.market_figures --start 2025-01-01 --end 2026-12-31

The tables' transforms are on hold with the tables they read (#1682), so the nightly populate leaves them
out. This command builds the range one calendar month at a time, newest month first, and for each month
replaces the three tables' rows of those dates by inserts (:mod:`sigmarail.replace_rows`). It deletes
nothing else, and running it again gives the same rows, so a run that stopped is started again as it was.

Before it writes, it checks every session it reads, the 59 before the range included: each source table must
have a row for at least 99% of that session's broad-market members. A session loaded only in part would
replace good figures with wrong ones. The check counts rows; a row whose value is unknown passes, and the
figures treat it as unknown.

It holds the populate lock, so it and a populate never write at the same time. ``--plan`` prints the months
and the check's result and writes nothing.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import lineage
from .build_id import build_id_text
from .component_fill import FillError, Meter, memory_settings, specs_of
from .config import create_shared_parser, process_shared_args
from .replace_rows import replace_rows
from .transform_sql import output_columns, register_transform_view, view_call

#: Each table and its sort key.
TABLES: Dict[str, Tuple[str, ...]] = {
    "market_group_daily": ("level", "group_name", "date"),
    "market_stock_daily": ("permaticker", "date"),
    "market_leaders_daily": ("date",),
}
MEMBERS = "broad_market_constituents"
#: The tables that must cover the members of every session the transforms read.
SOURCES = ("screener_core_daily", "screener_split_prices_daily", "daily_total_return")
#: The transforms read this many sessions before the first one they build.
LOOKBACK = 59
#: The least share of a session's members a source must have rows for. On the staging data of 2026-12-31 every
#: session since 1998 has all of them, so this leaves room for a stray stock and not for a partial load.
MIN_COVERAGE = 0.99
#: The full history needs the owner's yes (ADR 0133); this command fills a little over two years at most.
MAX_DAYS = 800
MAX_MEMORY_GB = 4.0


def months(start: date, end: date) -> List[Tuple[date, date]]:
    """The calendar months of the range, newest first, the first and last cut to it."""
    pieces = []
    while start <= end:
        first = max(start, end.replace(day=1))
        pieces.append((first, end))
        end = first - timedelta(days=1)
    return pieces


def refuse_missing_sessions(client: Any, start: date, end: date) -> int:
    """How many sessions the range has. Raises when it has none, or when a source has rows for too
    few of the members of a session it reads."""
    days = {"start": start, "end": end}
    count = client.query(
        f"SELECT uniqExact(date) FROM {MEMBERS} WHERE date BETWEEN {{start:Date}} AND {{end:Date}}",
        parameters=days).result_rows[0][0]
    if not count:
        raise FillError(f"{MEMBERS} has no session from {start} to {end}; nothing was written")
    for source in SOURCES:
        short = client.query(
            f"""SELECT date, countIf((permaticker, date) IN (
                    SELECT permaticker, date FROM {source} FINAL
                    WHERE date <= {{end:Date}} AND date >= {{start:Date}} - INTERVAL 1 YEAR)) / count() AS share
                FROM (
                    SELECT DISTINCT m.date AS date, m.ticker AS ticker, a.permaticker AS permaticker
                    FROM {MEMBERS} AS m LEFT JOIN admitted_tickers AS a ON a.ticker = m.ticker
                    WHERE m.date <= {{end:Date}} AND m.date >= (
                        SELECT least(min(date), {{start:Date}}) FROM (
                            SELECT DISTINCT date FROM {MEMBERS} WHERE date < {{start:Date}}
                            ORDER BY date DESC LIMIT {LOOKBACK}))
                )
                GROUP BY date HAVING share < {MIN_COVERAGE} ORDER BY date""",
            parameters=days).result_rows
        if short:
            session, share = short[0]
            more = f", the first of {len(short)} sessions with too few" if len(short) > 1 else ""
            # Rounded down, so a share just under the minimum never reads as the minimum.
            raise FillError(f"{source} has rows for {int(share * 1000) / 10:.1f}% of the broad-market stocks of "
                            f"{session}{more}; at least {MIN_COVERAGE:.0%} is needed. Nothing was written. "
                            f"Load {source} for those dates, then run this again.")
    return count


def fill(client: Any, start: date, end: date, *, build_id: int, settings: Dict[str, Any]) -> None:
    """Replace the tables' rows from ``start`` to ``end``, a month at a time."""
    specs = specs_of(list(TABLES))
    for spec in specs.values():
        register_transform_view(client, spec)
    for first, last in months(start, end):
        scope = f"date BETWEEN toDate('{first}') AND toDate('{last}')"
        for table, key in TABLES.items():
            meter, began = Meter(client), time.monotonic()
            columns = [c for c in output_columns(specs[table]) if c != "lastupdated"]
            call = view_call(specs[table], {"chunk_start_date": str(first), "chunk_end_date": str(last)})
            replace_rows(meter, table, scope=scope, selects=[f"SELECT {', '.join(columns)} FROM {call}"],
                         columns=columns, build_id=build_id, key=key, settings=settings)
            (rows, _), (markers, _) = meter.commands
            print(f"{first} to {last}  {table}: {rows} rows, {markers} removed, "
                  f"{time.monotonic() - began:.1f} s, {max(m for _, m in meter.commands) / 1e6:.0f} MB", flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(parents=[create_shared_parser()], description=__doc__.split("\n", 1)[0])
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="First date.")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="Last date.")
    parser.add_argument("--max-memory-gb", type=float, default=MAX_MEMORY_GB,
                        help=f"The most memory a statement may use (default {MAX_MEMORY_GB:g}).")
    parser.add_argument("--plan", action="store_true", help="Check the sources, print the months and write nothing.")
    return parser


def run(args: argparse.Namespace, pop: Any) -> None:
    if args.start > args.end:
        raise FillError("--start is after --end; nothing was written")
    if (args.end - args.start).days >= MAX_DAYS:
        raise FillError(f"The range is longer than {MAX_DAYS} days; nothing was written. Fill it in shorter ranges.")
    sessions = refuse_missing_sessions(pop.client, args.start, args.end)
    pieces = months(args.start, args.end)
    print(f"{sessions} sessions in {len(pieces)} months, for {', '.join(TABLES)}", flush=True)
    if args.plan:
        return
    began = time.monotonic()
    fill(pop.client, args.start, args.end, build_id=pop.build_id,
         settings={**pop._populate_query_settings(), **memory_settings(args.max_memory_gb)})
    print(f"Filled in {time.monotonic() - began:.0f} s as build {build_id_text(pop.build_id)}", flush=True)


def main(argv: Optional[Sequence[str]] = None) -> int:
    from .populate import EXIT_LOCK_HELD, DataPopulator

    args = _parser().parse_args(argv)
    process_shared_args(args)
    pop = DataPopulator()
    try:
        if args.plan:
            run(args, pop)
        else:
            with lineage.populate_lock(pop._lineage_lock_path()):
                run(args, pop)
    except lineage.PopulateLockHeld as error:
        print(error, file=sys.stderr)
        return EXIT_LOCK_HELD
    except FillError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
