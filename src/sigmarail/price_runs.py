"""List and recover the price loads' adjustments of older rows (ADR 0131).

Without an option it only lists: runs that stopped part-way, tickers and steps that wait for a person, and the
saved copies that can be put back. The options that write need ``--apply``:

``--finish RUN --file FILE``  complete a stopped load whose file is no longer in ``<table>_incoming``
``--abandon RUN``             give a stopped run up: its older rows go back to what they were
``--restore RUN``             put back the rows a finished run changed, all or ``--tickers``
``--accept TABLE:TICKER:DATE`` a person says the held ticker or step there is right as stored
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence, Tuple

from sigmarail.price_adjustment import (
    COLUMNS,
    PRICE_TABLES,
    AdjustmentError,
    Factor,
    Item,
    Report,
    _checked,
    _d,
    _ensure_incoming,
    _exists,
    _finish,
    _incoming_content,
    _mark,
    _names,
    _q,
    _saved,
    check_saved,
    ensure_tables,
    finish_open_runs,
    incoming_table,
    log_items,
    month_windows,
    open_runs,
    price_writer,
    read_items,
    save_run,
    written_sql,
)

APPROVAL = "SIGMARAIL_OWNER_APPROVED_REBUILD"


def _open_run(client: Any, run_id: str) -> Tuple[str, str, str, Tuple[int, int]]:
    for table in sorted(PRICE_TABLES):
        for found, kind, file, content in open_runs(client, table):
            if found == run_id:
                return table, kind, file, content
    raise AdjustmentError(f"no run {run_id} is open. Nothing was changed")


def finish_run(client: Any, run_id: str, file: str, load: Callable[[str, str], bool]) -> Report:
    """Load the run's own file into ``<table>_incoming`` again and complete the run. Another file is refused."""
    with price_writer(client):
        table, kind, name, content = _open_run(client, run_id)
        if kind != "load":
            raise AdjustmentError(f"run {run_id} is a {kind}, which needs no file: the next load finishes it")
        if Path(file).name != name:
            raise AdjustmentError(f"run {run_id} loaded {name}, not {Path(file).name}. Nothing was changed")
        _ensure_incoming(client, table)
        client.command(f"TRUNCATE TABLE {incoming_table(table)}")
        if not load(file, incoming_table(table)):
            raise AdjustmentError(f"{file} could not be read. No price was changed")
        if _incoming_content(client, table) != content:
            raise AdjustmentError(f"{file} does not hold the rows that run {run_id} loaded. No price was changed")
        return finish_open_runs(client, table)


def abandon_run(client: Any, run_id: str) -> List[Item]:
    """Give a stopped run up: put its older rows back, and hold its tickers until a person has looked at them.

    A saved copy that is damaged is not used: the older rows then stay as the run left them.
    """
    with price_writer(client):
        table, kind, _, _ = _open_run(client, run_id)
        try:
            saved = check_saved(client, table, run_id)
            note = "its older rows are as they were before the load"
        except AdjustmentError:
            saved, note = 0, "its older rows may be partly rescaled, and their saved copy is damaged"
        if saved:
            first, last = client.query(f"SELECT min(date), max(date) FROM {_saved(run_id)}").result_rows[0]
            for start, end in month_windows(first, last):
                client.command(f"INSERT INTO {table} ({COLUMNS}) SELECT {COLUMNS} FROM {_saved(run_id)} "
                               f"WHERE date >= {_d(start)} AND date < {_d(end)}")
        items = [Item("held", r[0], r[1], "open", note=f"run {run_id} was given up; {note}") for r in client.query(
            "SELECT ticker, max(to_date) FROM price_adjustment_factor "
            f"WHERE run_id = {_q(run_id)} AND status = 'apply' GROUP BY ticker ORDER BY ticker").result_rows]
        log_items(client, table, run_id, items)
        _mark(client, run_id, table, kind, "done")
        return items


def restore_run(client: Any, run_id: str, tickers: Optional[Sequence[str]] = None) -> Tuple[str, Report]:
    """Put back the rows as they were before a finished run, and save what they replace as a run of its own.

    Every row must still be as the run left it, or as it was before; a ticker changed since is refused by name.
    """
    with price_writer(client):
        ensure_tables(client)
        source = client.query(
            "SELECT any(source_table), any(kind), max(file), countIf(state = 'done') FROM price_adjustment_run "
            f"WHERE run_id = {_q(run_id)} GROUP BY run_id").result_rows
        if not source or not source[0][3]:
            raise AdjustmentError(f"no finished run {run_id}. Nothing was changed")
        table, kind, file, _ = source[0]
        finish_open_runs(client, table)
        only = f" AND ticker IN ({_names(t.upper() for t in tickers)})" if tickers else ""
        spans = client.query("SELECT ticker, from_date, to_date FROM price_adjustment_factor WHERE status = 'apply' "
                             f"AND run_id = {_q(run_id)}{only} ORDER BY ticker, from_date").result_rows
        lost = {t.upper() for t in tickers or ()} - {r[0] for r in spans}
        if lost or not spans:
            raise AdjustmentError(f"run {run_id} changed no rows of {', '.join(sorted(lost)) or 'any ticker'}. Nothing was changed")
        if not check_saved(client, table, run_id):
            raise AdjustmentError(f"run {run_id} saved no rows. Nothing was changed")
        mine = f"ticker IN ({_names(r[0] for r in spans)})"

        def same(other: str) -> str:
            return "(" + " AND ".join(
                [f"abs(c.{x} - {other}.{x}) <= 1e-9 * abs({other}.{x})" for x in ("close", "volume", "closeadj", "closeunadj")]
                + [f"c.lastupdated = {other}.lastupdated"]) + ")"

        changed = client.query(
            f"SELECT s.ticker, count() FROM (SELECT * FROM {_saved(run_id)} WHERE {mine}) AS s "
            f"INNER JOIN ({written_sql(run_id, kind, file, mine)}) AS w ON w.ticker = s.ticker AND w.date = s.date "
            f"LEFT JOIN (SELECT * FROM {table} FINAL WHERE {mine}) AS c ON c.ticker = s.ticker AND c.date = s.date "
            f"WHERE NOT ({same('s')} OR {same('w')}) GROUP BY s.ticker ORDER BY s.ticker").result_rows
        if changed:
            raise AdjustmentError(
                "these tickers' rows were changed again after the run: " + ", ".join(f"{t} ({n} rows)" for t, n in changed[:20])
                + (f" and {len(changed) - 20} more" if len(changed) > 20 else "")
                + ". Restore the later run first, or name the other tickers with --tickers. Nothing was changed")
        back = save_run(client, table, "restore", [Factor(t, a, b, 1.0, 1.0, 0, "apply", f"put back from {run_id}")
                                                   for t, a, b in spans], file=run_id)
        return back, _finish(client, table, back, "restore")


def accept(client: Any, table: str, ticker: str, day: date, reason: str) -> List[Item]:
    """Record that the open items of this ticker and date are right as stored; loads then stop reporting them."""
    table = _checked(table)
    with price_writer(client):
        ensure_tables(client)
        items = [i for i in read_items(client, table) if (i.ticker, i.date) == (ticker, day)]
        if not items:
            raise AdjustmentError(f"nothing is open for {table} {ticker} {day}. Nothing was changed")
        log_items(client, table, "accepted", [replace(i, status="accepted", note=reason) for i in items])
        return items


def listing(client: Any) -> str:
    """What is open, and the copies that can be put back."""
    if not _exists(client, "price_adjustment_run"):
        return "No price load has recorded a run yet."
    lines: List[str] = []
    for table in sorted(PRICE_TABLES):
        runs, items = open_runs(client, table), read_items(client, table)
        lines.append(f"{table.upper()}: {len(runs)} run(s) stopped part-way, {len(items)} ticker(s) or step(s) waiting for a person")
        lines += [f"  stopped: {run_id} ({kind} {file})" for run_id, kind, file, _ in runs]
        lines += [f"  {i.kind}: {i.text}" for i in items]
        lines += [f"  saved copy: {r[0]} ({r[1]}): {r[2]} ticker(s), {r[3]:,} rows" for r in client.query(
            "SELECT p.run_id, any(k.kind), uniqExact(p.ticker), count() FROM price_adjustment_rows AS p INNER JOIN ("
            f"SELECT run_id, any(kind) AS kind FROM price_adjustment_run WHERE source_table = {_q(table)} GROUP BY run_id) AS k "
            "ON k.run_id = p.run_id GROUP BY p.run_id ORDER BY p.run_id").result_rows]
    return "\n".join(lines)


def _item(text: str) -> Tuple[str, str, date]:
    try:
        table, rest = text.split(":", 1)
        ticker, day = rest.rsplit(":", 1)
        return _checked(table), ticker.upper(), date.fromisoformat(day)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not TABLE:TICKER:DATE, such as sep:ABC:2021-12-20") from error


def main(argv: Optional[Sequence[str]] = None) -> int:
    from sigmarail.database import get_client, load_single_csv
    from sigmarail.price_renames import daily_update_lock_path, hold_daily_update_lock

    parser = argparse.ArgumentParser(description="List the price loads' adjustments of older rows, and recover them.")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--finish", metavar="RUN", help="Complete this stopped load from its file. Needs --file")
    what.add_argument("--abandon", metavar="RUN", help="Give this stopped run up and put its older rows back")
    what.add_argument("--restore", metavar="RUN", help="Put back the rows this finished run changed")
    what.add_argument("--accept", metavar="TABLE:TICKER:DATE", type=_item, help="Stop reporting what is open there")
    parser.add_argument("--file", help="With --finish: the vendor file, relative to the data folder")
    parser.add_argument("--tickers", help="With --restore: only these tickers, separated by commas")
    parser.add_argument("--apply", action="store_true",
                        help=f"Do it. All but --finish also need the owner's reason in {APPROVAL}")
    args = parser.parse_args(argv)

    def refuse(message: str) -> int:
        print(message, file=sys.stderr)
        return 2

    chosen = args.finish or args.abandon or args.restore or args.accept
    if bool(args.finish) != bool(args.file):
        return refuse("--finish and --file go together. Nothing was changed.")
    if args.tickers and not args.restore:
        return refuse("--tickers goes with --restore. Nothing was changed.")
    if args.apply and not chosen:
        return refuse("--apply needs one of --finish, --abandon, --restore or --accept. Nothing was changed.")
    reason = os.environ.get(APPROVAL, "").strip()
    if args.apply and not args.finish and not reason:
        return refuse(f"This needs the owner's yes, with the reason: set {APPROVAL} to it. Nothing was changed.")
    lock = None
    if args.apply:
        path = daily_update_lock_path()
        lock = hold_daily_update_lock(path) if path else None
        if lock is None:
            return refuse("Nothing was changed, because the daily update's lock could not be taken. Set "
                          "SIGMARAIL_UPDATE_LOCK_FILE or SIGMARAIL_LOG_DIR as the data updater does, and wait until no "
                          f"update holds it ({path}).")
    try:
        client = get_client()
        if not args.apply:
            print(listing(client), flush=True)
            if chosen:
                print("Nothing was changed: add --apply to do it.")
            return 0
        if args.finish:
            table = _open_run(client, args.finish)[0]
            report = finish_run(client, args.finish, args.file, load_single_csv)
            print(report.text(table), flush=True)
            return 1 if report.problems else 0
        if args.abandon:
            items = abandon_run(client, args.abandon)
            print(f"Run {args.abandon} is given up. Its file may be only partly loaded: download and load it again. "
                  f"{len(items)} ticker(s) are held:", *(f"  {i.text}" for i in items), sep="\n", flush=True)
        elif args.restore:
            names = [t.strip() for t in (args.tickers or "").split(",") if t.strip()]
            back, report = restore_run(client, args.restore, names or None)
            print(f"The rows are as they were before run {args.restore}. To undo this: --restore {back}")
            if report.problems:
                print(*(f"  {x}" for x in report.problems), sep="\n", flush=True)
        else:
            items = accept(client, *args.accept, reason)
            print("Accepted:", *(f"  {i.kind}: {i.text}" for i in items), sep="\n", flush=True)
        return 0
    except AdjustmentError as error:
        return refuse(f"{error}.")
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
