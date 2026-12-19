"""Heal seams in stored sep/sfp history that a restated window left unspliced.

The vendor serves about five years. When a restated window is loaded without
the splice (the splice failed, was skipped, or the load ran without one), the
rows from the window's first date are on the new basis and every older row is
still on the old one. The seam shows as a step that no corporate action
explains, measured against ``closeunadj``, which no restatement changes:

* price step ``px = (close/closeunadj)(d) / (close/closeunadj)(prev)``. Only a
  split moves this ratio, so on a day with no split it must be 1.
* total-return residual ``R = (closeadj/close)(d) * (1 - div/closeunadj(prev))
  / (closeadj/close)(prev)``, where ``div`` is the day's cash dividends in
  ``actions``. Only a dividend moves ``closeadj/close``, by exactly that
  amount, so R must be 1.

A seam at ``d`` is healed by scaling every older row the way the nightly
splice does: OHLC by ``px``, volume by ``1/px`` and ``closeadj`` by ``px * R``,
``closeunadj`` unchanged. Both measures are then 1 at ``d``. Days with a
split or spinoff are reported and left alone.

The load runs :func:`heal_restated_edges` after every sep/sfp load, on the
first date of each restated ticker's window, so a seam is closed whether or
not the splice ran. A splice that ran leaves no step there and nothing is
written. ``python -m sigmarail.heal_price_breaks --dates ...`` heals seams
already stored; it only reads without ``--apply``.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

from sigmarail.sharadar_client import read_vendor_csv

from sigmarail.splice_price_history import (
    HOLD_DIR,
    PRICE_TABLES,
    SpliceFactor,
    _escape_str,
    apply_factors_with_hold,
)

logger = logging.getLogger(__name__)

#: A step smaller than this is price rounding, not a seam.
TOLERANCE = 2e-3
#: Prices are stored to about three decimals: each of the six prices in a
#: measure can be off by half a mill, so a low price gets a wider allowance.
ROUNDING = 0.0025
#: Calendar days searched back for the row before a seam.
LOOKBACK_DAYS = 14
#: Actions on the seam date that legitimately move ``close/closeunadj``.
STRUCTURAL_ACTIONS = ("split", "adrratiosplit", "spinoff", "spinoffdividend")
_CHUNK = 500


@dataclass(frozen=True)
class Seam:
    ticker: str
    date: str
    px: float
    r: float
    seam_lastupdated: bool

    def factor(self) -> SpliceFactor:
        return SpliceFactor(self.ticker, self.date, self.px, self.px * self.r)


def measure(rows: pd.DataFrame, *, tolerance: float = TOLERANCE) -> Tuple[List[Seam], List[Tuple[str, str]]]:
    """Find the seams among edge rows.

    ``rows`` holds one row per (ticker, date) edge with columns ``ticker, date,
    close, closeadj, closeunadj, lu, pclose, padj, pcu, plu, div, structural``.
    Returns the seams and the (ticker, date) edges skipped for a split or
    spinoff that day.
    """
    seams: List[Seam] = []
    skipped: List[Tuple[str, str]] = []
    for r in rows.itertuples(index=False):
        prices = (r.close, r.closeadj, r.closeunadj, r.pclose, r.padj, r.pcu)
        if any(pd.isna(p) or p <= 0 for p in prices):
            continue
        if r.structural:
            skipped.append((r.ticker, str(r.date)[:10]))
            continue
        px = (r.close / r.closeunadj) / (r.pclose / r.pcu)
        resid = (r.closeadj / r.close) * (1.0 - float(r.div or 0.0) / r.pcu) / (r.padj / r.pclose)
        allowed = tolerance + ROUNDING / min(prices)
        if abs(px - 1.0) <= allowed and abs(resid - 1.0) <= allowed:
            continue
        if abs(px - 1.0) > allowed and _split_in_unadjusted(r):
            # closeunadj jumped and close did not: a split actions does not
            # carry yet, not history left on an old basis. Scaling would break close.
            skipped.append((r.ticker, str(r.date)[:10]))
            continue
        seams.append(Seam(r.ticker, str(r.date)[:10], float(px), float(resid), r.lu != r.plu))
    return seams, skipped


def _split_in_unadjusted(r: Any) -> bool:
    """Whether a close/closeunadj step lies in closeunadj (a split) rather than in close."""
    return abs(math.log(r.closeunadj / r.pcu)) > abs(math.log(r.close / r.pclose))


def edge_rows(
    client: Any,
    table: str,
    edges: Sequence[Tuple[str, str]],
    *,
    target: Optional[str] = None,
    actions: str = "actions",
) -> pd.DataFrame:
    """Each edge's stored row, the stored row before it, its dividends and whether a split or spinoff fell on it.

    ``target`` is the physical price table (default ``table``) and ``actions`` the
    actions table, for tests that work on copies.
    """
    table = table.lower().strip()
    if table not in PRICE_TABLES:
        raise ValueError(f"not a price table: {table}")
    target = target or table
    frames: List[pd.DataFrame] = []
    pairs = sorted({(str(t).upper(), str(d)[:10]) for t, d in edges})
    structural = ", ".join(f"'{a}'" for a in STRUCTURAL_ACTIONS)
    for i in range(0, len(pairs), _CHUNK):
        chunk = pairs[i : i + _CHUNK]
        values = ", ".join(f"('{_escape_str(t)}', '{d}')" for t, d in chunk)
        sql = f"""
WITH e AS (SELECT * FROM values('ticker String, edge Date', {values})),
p AS (
    SELECT ticker, date, close, closeadj, closeunadj, toDate(lastupdated) AS lu
    FROM {target} FINAL
    WHERE ticker IN (SELECT ticker FROM e)
      AND date >= (SELECT min(edge) FROM e) - {LOOKBACK_DAYS}
      AND date <= (SELECT max(edge) FROM e)
),
a AS (
    SELECT ticker, date,
           sumIf(value, action = 'dividend') AS div,
           countIf(action IN ({structural})) AS structural
    FROM (
        -- The vendor sends some actions twice, differing only in contraticker
        -- ('' and 'N/A'); count each (ticker, date, action, value) once.
        SELECT DISTINCT upper(ticker) AS ticker, date, action, value
        FROM {actions}
        WHERE upper(ticker) IN (SELECT ticker FROM e)
          AND date >= (SELECT min(edge) FROM e) AND date <= (SELECT max(edge) FROM e)
    )
    GROUP BY ticker, date
)
SELECT e.ticker AS ticker, e.edge AS date,
       cur.close AS close, cur.closeadj AS closeadj, cur.closeunadj AS closeunadj, cur.lu AS lu,
       prev.close AS pclose, prev.closeadj AS padj, prev.closeunadj AS pcu, prev.lu AS plu,
       a.div AS div, a.structural AS structural
FROM e
INNER JOIN p AS cur ON cur.ticker = e.ticker AND cur.date = e.edge
INNER JOIN (
    SELECT e.ticker AS ticker, e.edge AS edge,
           argMax(p.close, p.date) AS close, argMax(p.closeadj, p.date) AS closeadj,
           argMax(p.closeunadj, p.date) AS closeunadj, argMax(p.lu, p.date) AS lu
    FROM e INNER JOIN p ON p.ticker = e.ticker
    WHERE p.date < e.edge AND p.date >= e.edge - {LOOKBACK_DAYS}
    GROUP BY e.ticker, e.edge
) AS prev ON prev.ticker = e.ticker AND prev.edge = e.edge
LEFT JOIN a ON a.ticker = e.ticker AND a.date = e.edge
SETTINGS join_use_nulls = 1
"""
        frames.append(client.query_df(sql))
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["div"] = out["div"].fillna(0.0)
    out["structural"] = out["structural"].fillna(0).astype(int) > 0
    return out


def find_seams(
    client: Any,
    table: str,
    edges: Sequence[Tuple[str, str]],
    *,
    tolerance: float = TOLERANCE,
    target: Optional[str] = None,
    actions: str = "actions",
) -> Tuple[List[Seam], List[Tuple[str, str]]]:
    rows = edge_rows(client, table, edges, target=target, actions=actions)
    if rows.empty:
        return [], []
    return measure(rows, tolerance=tolerance)


def heal(
    client: Any,
    table: str,
    seams: Sequence[Seam],
    *,
    hold_dir: Path,
    target: Optional[str] = None,
) -> int:
    """Scale the rows older than each seam. One date at a time, newest first.

    A ticker appears once per write: two factors for one ticker in a single
    INSERT would each write a version of the same rows. Scaling the rows
    before a later seam scales both sides of an earlier one, so the earlier
    seam's factor is unchanged and the order is safe.
    """
    by_date: Dict[str, List[SpliceFactor]] = {}
    for seam in seams:
        by_date.setdefault(seam.date, []).append(seam.factor())
    written = 0
    for day in sorted(by_date, reverse=True):
        written += apply_factors_with_hold(
            client, table, by_date[day], csv_path=None, hold_dir=hold_dir, target=target
        )
    return written


def heal_restated_edges(
    client: Any, table: str, edges: Sequence[Tuple[str, str]], *, hold_dir: Path
) -> List[Seam]:
    """After a load: close any seam left at the first date of each restated window."""
    seams, _ = find_seams(client, table, edges)
    if seams:
        logger.warning(
            "heal: %s seam(s) in %s at restated windows (e.g. %s @ %s px=%.6f R=%.6f); scaling older rows",
            len(seams), table, seams[0].ticker, seams[0].date, seams[0].px, seams[0].r,
        )
        heal(client, table, seams, hold_dir=hold_dir)
    else:
        logger.info("heal: no seams in %s at %s restated window(s)", table, len(edges))
    return seams


def restated_edges_from_csv(client: Any, table: str, csv_path: Path) -> List[Tuple[str, str]]:
    """(ticker, first date) of each ticker in a download whose first date is already stored.

    A ticker whose first downloaded date is new is an ordinary daily row, not a
    restated window, and has no seam to check.
    """
    from sigmarail.splice_price_history import fetch_ch_overlap_rows

    path = Path(csv_path)
    if not path.is_file() or path.stat().st_size == 0:
        return []
    try:
        df = read_vendor_csv(path, usecols=["ticker", "date"])
    except (ValueError, pd.errors.EmptyDataError):
        return []
    if df.empty:
        return []
    df["ticker"] = df["ticker"].astype(str).str.strip().str.upper()
    df["date"] = df["date"].astype(str).str.slice(0, 10)
    first = df.groupby("ticker", sort=False)["date"].min()
    stored = fetch_ch_overlap_rows(client, table, list(first.items()))
    return sorted({(str(t).upper(), str(d)[:10]) for t, d, *_ in stored})


def restated_edges_in_downloads(
    client: Any, data_dir: Path, tables: Optional[Sequence[str]] = None
) -> Dict[str, List[Tuple[str, str]]]:
    """Restated edges for every sep/sfp download the load is about to insert. Read before the load."""
    wanted = ({t.lower() for t in tables} if tables else set(PRICE_TABLES)) & PRICE_TABLES
    out: Dict[str, List[Tuple[str, str]]] = {}
    for table in sorted(wanted):
        edges: set = set()
        for fp in sorted(Path(data_dir).glob(f"SHARADAR_{table.upper()}_*.csv")):
            edges.update(restated_edges_from_csv(client, table, fp))
        out[table] = sorted(edges)
    return out


def edges_on_dates(client: Any, table: str, days: Iterable[str], tickers: Sequence[str] = ()) -> List[Tuple[str, str]]:
    """Every stored (ticker, date) on the given dates, or only for ``tickers``."""
    out: List[Tuple[str, str]] = []
    names = ", ".join(f"'{_escape_str(t.upper())}'" for t in tickers)
    for day in days:
        where = f"date = toDate('{date.fromisoformat(day).isoformat()}')"
        if names:
            where += f" AND ticker IN ({names})"
        rows = client.query(f"SELECT DISTINCT ticker FROM {table} WHERE {where}").result_rows
        out.extend((str(r[0]).upper(), day) for r in rows)
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args

    parser = argparse.ArgumentParser(
        description="Heal sep/sfp seams a restated window left unspliced. Reads only without --apply.",
        parents=[create_shared_parser()],
    )
    parser.add_argument("--dates", nargs="+", required=True, help="Seam dates to check (YYYY-MM-DD)")
    parser.add_argument("--tables", nargs="+", default=["sep", "sfp"], help="sep and/or sfp (default both)")
    parser.add_argument("--tickers", nargs="+", default=[], help="Only these tickers")
    parser.add_argument(
        "--seam-only", action="store_true",
        help="Heal only steps where the two rows carry different lastupdated dates (rows from two loads)",
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="Write the scaled rows. Snapshot sep and sfp first so the heal can be undone.",
    )
    args = parser.parse_args(argv)
    process_shared_args(args)

    from sigmarail.load import DataLoader

    loader = DataLoader()
    client = loader.client
    hold = Path(loader.data_dir) / HOLD_DIR
    tables = sorted({t.lower() for t in args.tables} & PRICE_TABLES)
    days = sorted({date.fromisoformat(d).isoformat() for d in args.dates})
    print(f"Heal price seams on {', '.join(days)}: {'APPLY' if args.apply else 'DRY RUN (no writes)'}", flush=True)
    status = 0
    for table in tables:
        seams, skipped = find_seams(client, table, edges_on_dates(client, table, days, args.tickers))
        if args.seam_only:
            seams = [s for s in seams if s.seam_lastupdated]
        for day in days:
            on_day = [s for s in seams if s.date == day]
            print(f"{table} {day}: {len(on_day)} seam(s), "
                  f"{sum(1 for _, d in skipped if d == day)} skipped for a split or spinoff", flush=True)
            for s in sorted(on_day, key=lambda s: abs(s.px - 1) + abs(s.r - 1), reverse=True)[:15]:
                print(f"  {s.ticker:<8} px={s.px:.6f} R={s.r:.6f}", flush=True)
        if args.apply and seams:
            try:
                n = heal(client, table, seams, hold_dir=hold)
            except Exception as exc:
                print(f"HEAL FAILED for {table}: {exc}", flush=True)
                status = 1
                continue
            print(f"{table}: wrote {n} window(s) for {len(seams)} seam(s)", flush=True)
    if args.apply:
        print("Next: sigmarail-populate --metrics all --mode prod --plan, then without --plan (ADR 0032).", flush=True)
    return status


if __name__ == "__main__":
    sys.exit(main())
