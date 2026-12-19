"""One-time repair of Sharadar restatements the nightly splice missed (#394).

From 2026-11-27 the nightly's pre-load splice failed with Code 252
(TOO_MANY_PARTS) and the load carried on, so splits and dividends from about
2026-11-25 left older ``sep``/``sfp`` bars on the previous basis. Some restated
rows were also never downloaded at all, because the incremental download only
asks for rows stamped after the stored maximum ``lastupdated``.

For each ticker with a split, dividend or spinoff in ``actions`` since
``--since`` (or the ``--tickers`` given), this fetches the vendor's whole
served window, then, exactly as the nightly does for a download:

1. splices: the vendor's ``close``/``closeadj`` on the oldest served date is
   compared with the stored row and every older stored bar is scaled by that
   factor (``closeunadj`` untouched), in month windows within the partition
   limit;
2. loads the served window, which replaces the stored rows on those dates.

A ticker already on the vendor's basis gets factor 1 and is not spliced, so a
complete re-run changes nothing. Derived tables are then refreshed by the
regular populate, which detects restated tickers by value and refreshes each
from its action date (ADR 0032)::

    sigmarail-populate --metrics all --mode prod --plan   # report only
    sigmarail-populate --metrics all --mode prod

Without ``--apply`` the command only reads: it lists the tickers and, unless
``--no-download``, downloads their windows into a scratch folder below the
data root (never read by the nightly load) and reports each factor it would
apply. Nothing is written to ClickHouse.

``--apply`` writes ``sep``/``sfp``. **Snapshot both tables first** (for
example ``CREATE TABLE sep_before_splice_repair_<date> AS sep`` plus
``ATTACH PARTITION ID … FROM sep`` for every partition, and the same for
``sfp``), so the whole repair can be undone.

With ``--apply`` each batch is spliced and then loaded before the next batch
starts. A batch that is spliced but fails to load must be loaded, not spliced
again: re-run with ``--load-file <csv> --table <sep|sfp> --apply``. A splice
that stops part-way through its windows is held, as in the nightly: its
download and a marker go to ``<data root>/splice-held/`` and every splice
(nightly or repair) is refused until ``--resume-held --apply`` writes exactly
the windows it had not written and loads the held download.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from sigmarail.sharadar_client import read_vendor_csv

from sigmarail.splice_price_history import (
    HOLD_DIR,
    PRICE_TABLES,
    SpliceFactor,
    _escape_str,
    apply_factors_with_hold,
    apply_splice_factors,
    factors_from_download_vs_ch,
    fetch_ch_overlap_rows,
    held_splices,
    read_held_splice,
    refuse_if_held,
)

logger = logging.getLogger(__name__)

# Sharadar ACTIONS types after which the vendor rewrites earlier prices: splits
# rewrite close (and the rest), cash dividends and spinoffs rewrite closeadj.
RESTATING_ACTIONS = ("split", "adrratiosplit", "dividend", "spinoff", "spinoffdividend")
DEFAULT_BATCH = 100
LOAD_ATTEMPTS = 3


@dataclass
class BatchResult:
    table: str
    tickers: List[str]
    csv: Optional[Path]
    rows: int = 0
    factors: List[SpliceFactor] = field(default_factory=list)
    # Tickers with no stored row on their oldest served date: no factor can be
    # computed, so their older stored bars stay on the previous basis.
    no_overlap: List[str] = field(default_factory=list)
    spliced: bool = False
    loaded: bool = False


def restated_tickers(client: Any, since: date, until: Optional[date] = None) -> List[str]:
    """Tickers with a restating action dated ``since`` .. ``until`` (inclusive)."""
    actions = ", ".join(f"'{a}'" for a in RESTATING_ACTIONS)
    upper = f" AND date <= toDate('{until.isoformat()}')" if until else ""
    sql = (
        "SELECT DISTINCT upper(trim(ticker)) FROM actions "
        f"WHERE action IN ({actions}) AND date >= toDate('{since.isoformat()}'){upper} "
        "ORDER BY 1"
    )
    return [str(r[0]) for r in client.query(sql).result_rows if r and r[0]]


def stored_tickers(client: Any, table: str, tickers: Sequence[str]) -> List[str]:
    """The subset of ``tickers`` with stored rows in ``table``."""
    if table not in PRICE_TABLES or not tickers:
        return []
    out: List[str] = []
    for i in range(0, len(tickers), 1000):
        chunk = tickers[i : i + 1000]
        listed = ", ".join(f"'{_escape_str(t)}'" for t in chunk)
        rows = client.query(f"SELECT DISTINCT ticker FROM {table} WHERE ticker IN ({listed})").result_rows
        out.extend(str(r[0]) for r in rows)
    return sorted(set(out))


def factors_for_csv(client: Any, table: str, csv_path: Path) -> Tuple[List[SpliceFactor], List[str]]:
    """The splice factors the nightly would compute for this download, and the
    tickers with no stored row on their oldest served date (reads only)."""
    try:
        frame = read_vendor_csv(csv_path, usecols=["ticker", "date", "close", "closeadj"])
    except (ValueError, pd.errors.EmptyDataError):
        return [], []
    if frame.empty:
        return [], []
    frame["ticker"] = frame["ticker"].astype(str).str.strip().str.upper()
    frame["date"] = frame["date"].astype(str).str.slice(0, 10)
    edge = frame.loc[frame.groupby("ticker", sort=False)["date"].idxmin()]
    ch_rows = fetch_ch_overlap_rows(client, table, [(r["ticker"], r["date"]) for _, r in edge.iterrows()])
    matched = {str(r[0]).strip().upper() for r in ch_rows}
    no_overlap = sorted(set(edge["ticker"]) - matched)
    return factors_from_download_vs_ch(frame, ch_rows), no_overlap


def _load(csv_path: Path, data_dir: Path, table: str) -> bool:
    from sigmarail.database import load_single_csv

    rel = str(csv_path.relative_to(data_dir)) if csv_path.is_relative_to(data_dir) else str(csv_path)
    for attempt in range(1, LOAD_ATTEMPTS + 1):
        if load_single_csv(rel, table):
            return True
        logger.warning("repair: loading %s into %s failed (attempt %s/%s)", csv_path.name, table, attempt, LOAD_ATTEMPTS)
    return False


def repair(
    loader: Any,
    tickers_by_table: Dict[str, List[str]],
    *,
    apply: bool,
    download: bool = True,
    batch_size: int = DEFAULT_BATCH,
    work_dir: Optional[Path] = None,
) -> List[BatchResult]:
    """Fetch, splice and load each batch. Without ``apply`` nothing is written to ClickHouse."""
    client = loader.client
    data_dir = Path(loader.data_dir)
    hold_dir = data_dir / HOLD_DIR
    if apply:
        refuse_if_held(hold_dir)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    work_dir = work_dir or (data_dir / f"repair-394-{stamp}")
    results: List[BatchResult] = []
    for table in sorted(tickers_by_table):
        tickers = tickers_by_table[table]
        for i in range(0, len(tickers), batch_size):
            batch = tickers[i : i + batch_size]
            result = BatchResult(table=table, tickers=list(batch), csv=None)
            results.append(result)
            if not download:
                continue
            # Download below the data root, in a folder the nightly does not glob.
            original = loader.data_dir
            work_dir.mkdir(parents=True, exist_ok=True)
            loader.data_dir = work_dir
            try:
                path, count, _ = loader.download_data(table.upper(), incremental=False, tickers=batch)
            finally:
                loader.data_dir = original
            result.csv, result.rows = path, int(count or 0)
            if not path or not result.rows:
                continue
            result.factors, result.no_overlap = factors_for_csv(client, table, Path(path))
            if not apply:
                continue
            if result.factors:
                apply_factors_with_hold(client, table, result.factors, csv_path=Path(path), hold_dir=hold_dir)
                result.spliced = True
            if not _load(Path(path), data_dir, table):
                raise RuntimeError(
                    f"{table}: batch {i // batch_size + 1} was spliced but its window did not load. "
                    f"Do not splice it again; load it with: python -m sigmarail.repair_price_splice "
                    f"--load-file {path} --table {table} --apply --mode <mode>"
                )
            result.loaded = True
    return results


def resume_held(loader: Any, *, apply: bool) -> List[str]:
    """Finish each held splice: write the windows it had not written, then load its download.

    Without ``apply`` it only describes them. A marker is removed only after
    both steps succeed, so a failure here leaves it held and is safe to retry.
    """
    data_dir = Path(loader.data_dir)
    lines: List[str] = []
    for marker in held_splices(data_dir / HOLD_DIR):
        held = read_held_splice(marker)
        remaining = [w for w in held["windows"] if w not in held["windows_written"]]
        lines.append(
            f"{marker.name}: {held['table']} ({held['target']}), {len(held['factors'])} factor(s), "
            f"{len(held['windows_written'])} of {len(held['windows'])} window(s) written, "
            f"{len(remaining)} to write; download {held['csv']}"
        )
        if not apply:
            continue
        apply_splice_factors(
            loader.client, held["table"], held["factors"], target=held["target"],
            windows=held["windows"], skip=held["windows_written"],
        )
        # Every window is written now; record that before loading, so a failed
        # load is retried without writing any window again.
        held_all = dict(json.loads(marker.read_text(encoding="utf-8")))
        held_all["windows_written"] = held_all["windows"]
        marker.write_text(json.dumps(held_all, indent=2), encoding="utf-8")
        if held["csv"] and not _load(Path(held["csv"]), data_dir, held["table"]):
            raise RuntimeError(f"{marker.name}: all windows written but {held['csv']} did not load; re-run to load it")
        marker.unlink()
        lines.append(f"  finished: wrote {len(remaining)} window(s), loaded the held download, removed the marker")
    return lines


def report(results: Sequence[BatchResult], *, applied: bool, limit: int = 50) -> str:
    verb = "applied" if applied else "would apply"
    lines = []
    for table in sorted({r.table for r in results}):
        rows = [r for r in results if r.table == table]
        factors = [f for r in rows for f in r.factors]
        splits = [f for f in factors if abs(f.px_factor - 1.0) > 1e-6]
        lines.append(
            f"{table}: {sum(len(r.tickers) for r in rows)} ticker(s) in {len(rows)} batch(es), "
            f"{sum(r.rows for r in rows):,} row(s) fetched; {verb} {len(factors)} factor(s), "
            f"{len(splits)} with a price (split) factor"
        )
        missing = sorted(t for r in rows for t in r.no_overlap)
        if missing:
            lines.append(
                f"  NO OVERLAP (not spliced; older bars keep the previous basis) {len(missing)}: "
                + ", ".join(missing)
            )
        for f in sorted(factors, key=lambda f: abs(f.px_factor - 1.0), reverse=True)[:limit]:
            lines.append(
                f"  {f.ticker:<8} splice_date={f.splice_date} px={f.px_factor:.6f} tr={f.tr_factor:.6f}"
            )
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args

    parser = argparse.ArgumentParser(
        description="Re-apply Sharadar restatements the nightly splice missed (#394). Reads only without --apply.",
        parents=[create_shared_parser()],
    )
    parser.add_argument("--since", help="First action date to repair (YYYY-MM-DD), e.g. 2026-11-20")
    parser.add_argument("--until", help="Last action date to repair (YYYY-MM-DD; default: no limit)")
    parser.add_argument("--tickers", nargs="+", help="Repair these tickers instead of (or as well as) --since")
    parser.add_argument("--tables", nargs="+", default=["sep", "sfp"], help="sep and/or sfp (default both)")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    parser.add_argument("--no-download", action="store_true", help="Dry run: list the tickers only")
    parser.add_argument(
        "--apply", action="store_true",
        help="Splice and load: writes sep/sfp. Snapshot sep and sfp first so the repair can be undone.",
    )
    parser.add_argument(
        "--resume-held", action="store_true",
        help=f"Finish splices held in <data root>/{HOLD_DIR}/ after a partial failure (lists them without --apply)",
    )
    parser.add_argument("--load-file", help="Load one already-spliced batch CSV and exit (needs --table)")
    parser.add_argument("--table", choices=sorted(PRICE_TABLES), help="Table for --load-file")
    args = parser.parse_args(argv)
    process_shared_args(args)

    from sigmarail.load import DataLoader, parse_ticker_list

    loader = DataLoader()
    if args.load_file:
        if not args.table or not args.apply:
            parser.error("--load-file needs --table and --apply")
        ok = _load(Path(args.load_file), Path(loader.data_dir), args.table)
        print(f"{'Loaded' if ok else 'FAILED to load'} {args.load_file} into {args.table}", flush=True)
        return 0 if ok else 1

    if args.resume_held:
        try:
            lines = resume_held(loader, apply=args.apply)
        except Exception as exc:
            print(f"RESUME FAILED: {exc}", flush=True)
            return 1
        print("\n".join(lines) or "No held splices.", flush=True)
        return 0

    if not args.since and not args.tickers:
        parser.error("give --since and/or --tickers")
    tables = sorted({t.lower() for t in args.tables} & PRICE_TABLES)
    wanted = set(parse_ticker_list(args.tickers))
    if args.since:
        until = date.fromisoformat(args.until) if args.until else None
        wanted |= set(restated_tickers(loader.client, date.fromisoformat(args.since), until))
    ordered = sorted(wanted)
    by_table = {t: stored_tickers(loader.client, t, ordered) for t in tables}
    mode = "APPLY" if args.apply else "DRY RUN (no ClickHouse writes)"
    print(f"Price splice repair (#394), {mode}", flush=True)
    for table, names in by_table.items():
        print(f"{table}: {len(names)} stored ticker(s) to refetch: {', '.join(names[:40])}"
              f"{' ...' if len(names) > 40 else ''}", flush=True)
    try:
        results = repair(
            loader, by_table, apply=args.apply, download=not args.no_download, batch_size=args.batch_size,
        )
    except Exception as exc:
        print(f"REPAIR FAILED: {exc}", flush=True)
        logger.error("repair failed: %s", exc)
        return 1
    if not args.no_download:
        print(report(results, applied=args.apply), flush=True)
    if args.apply:
        print("Next: sigmarail-populate --metrics all --mode prod --plan, then without --plan (ADR 0032).", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
