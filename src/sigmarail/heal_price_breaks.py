"""After each sep/sfp load, put the stored rows older than each ticker's load on its basis.

The vendor serves about five years. When it restates a ticker it re-sends the
ticker's served rows, and the stored rows older than those stay on the previous
basis. This is the only code that rescales stored bars, and it runs once per
load, after every sep/sfp download (the renamed symbols' too) is loaded and
before populate.

Each ticker's edge is its oldest row in the load, from the API or the bulk
file alike. At the edge the step that no corporate action explains is measured
against ``closeunadj``, which no restatement changes:

* price step ``px = (close/closeunadj)(d) / (close/closeunadj)(prev)``. Only a
  split moves this ratio, so on a day with no split it must be 1.
* total-return residual ``R = (closeadj/close)(d) * (1 - div/closeunadj(prev))
  / (closeadj/close)(prev)``, where ``div`` is the day's cash dividends in
  ``actions``. Only a dividend moves ``closeadj/close``, by exactly that
  amount, so R must be 1.

A part within rounding of 1 counts as exactly 1, so a dividend changes only
``closeadj``. A seam is closed by scaling only that ticker's rows dated before its edge:
OHLC by ``px``, volume by ``1/px`` and ``closeadj`` by ``px * R``,
``closeunadj`` and ``lastupdated`` unchanged. Rows in the load are never
written. An edge on a split or spinoff day is reported and left alone; so is
a ticker with no stored row in the LOOKBACK_DAYS before its edge.

``python -m sigmarail.heal_price_breaks`` measures the downloads in the data
folder (it only reads without ``--apply``), or finishes a held heal with
``--resume-held``.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from sigmarail.sharadar_client import read_vendor_csv

from sigmarail.splice_price_history import (
    HOLD_DIR,
    PRICE_TABLES,
    SpliceError,
    SpliceFactor,
    _escape_str,
    apply_factors_with_hold,
    apply_splice_factors,
    held_splices,
    read_held_splice,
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
        # Each part inside its rounding is no step at all: exactly 1, so a dividend
        # scales only closeadj and never multiplies OHLCV by a rounding error (#1682).
        if abs(px - 1.0) <= allowed:
            px = 1.0
        if abs(resid - 1.0) <= allowed:
            resid = 1.0
        if px == 1.0 and resid == 1.0:
            continue
        if px != 1.0 and _split_in_unadjusted(r):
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
        -- ('' and 'N/A'); count each (ticker, date, action, value) once. It also
        -- revises a value; FINAL reads only the latest copy of one action (#1421).
        SELECT DISTINCT upper(ticker) AS ticker, date, action, value
        FROM {actions} FINAL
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
    """Scale each seam's ticker's rows older than its edge, in one rescale.

    A ticker has one edge per load, so it appears once: two factors for one
    ticker in a single INSERT would each write a version of the same rows.
    """
    tickers = [s.ticker for s in seams]
    if len(tickers) != len(set(tickers)):
        raise ValueError(f"{table}: a ticker has more than one edge in this heal")
    return apply_factors_with_hold(client, table, [s.factor() for s in seams], hold_dir=hold_dir, target=target)


def heal_load_edges(
    client: Any, table: str, edges: Sequence[Tuple[str, str]], *, hold_dir: Path
) -> List[Seam]:
    """After the load: close any seam at each ticker's oldest loaded row."""
    seams, skipped = find_seams(client, table, edges)
    if skipped:
        logger.warning("heal: %s edge(s) in %s on a split or spinoff day left alone (e.g. %s @ %s)",
                       len(skipped), table, skipped[0][0], skipped[0][1])
    if seams:
        logger.warning(
            "heal: %s seam(s) in %s at the load's edges (e.g. %s @ %s px=%.6f R=%.6f); scaling older rows",
            len(seams), table, seams[0].ticker, seams[0].date, seams[0].px, seams[0].r,
        )
        heal(client, table, seams, hold_dir=hold_dir)
    else:
        logger.info("heal: no seams in %s at %s edge(s)", table, len(edges))
    return seams


def load_edges(paths: Sequence[Path]) -> List[Tuple[str, str]]:
    """(ticker, oldest date) of each ticker across one table's downloads in this load."""
    first: Dict[str, str] = {}
    for path in paths:
        path = Path(path)
        if not path.is_file() or path.stat().st_size == 0:
            continue
        try:
            df = read_vendor_csv(path, usecols=["ticker", "date"])
        except (ValueError, pd.errors.EmptyDataError):
            continue
        if df.empty:
            continue
        tickers = df["ticker"].astype(str).str.strip().str.upper()
        days = df["date"].astype(str).str.slice(0, 10)
        for ticker, day in pd.DataFrame({"t": tickers, "d": days}).groupby("t")["d"].min().items():
            if ticker not in first or day < first[ticker]:
                first[ticker] = day
    return sorted(first.items())


def downloads(data_dir: Path, table: str) -> List[Path]:
    """The table's downloads in the data folder: every file this load inserted."""
    return sorted(Path(data_dir).glob(f"SHARADAR_{table.upper()}_*.csv*"))


def edges_in_downloads(
    data_dir: Path, tables: Optional[Sequence[str]] = None
) -> Dict[str, List[Tuple[str, str]]]:
    """Each sep/sfp table's load edges, from its downloads in the data folder."""
    wanted = ({t.lower() for t in tables} if tables else set(PRICE_TABLES)) & PRICE_TABLES
    return {table: load_edges(downloads(data_dir, table)) for table in sorted(wanted)}


def resume_held(client: Any, hold_dir: Path, *, apply: bool) -> List[str]:
    """Finish each held heal: write the windows it had not written, then remove its marker.

    Without ``apply`` it only describes them. A marker is removed only after
    every window is written, so a failure leaves it held and is safe to retry.
    """
    lines: List[str] = []
    for marker in held_splices(hold_dir):
        held = read_held_splice(marker)
        remaining = [w for w in held["windows"] if w not in held["windows_written"]]
        lines.append(
            f"{marker.name}: {held['table']} ({held['target']}), {len(held['factors'])} factor(s), "
            f"{len(held['windows_written'])} of {len(held['windows'])} window(s) written, {len(remaining)} to write"
        )
        if not apply:
            continue
        try:
            apply_splice_factors(
                client, held["table"], held["factors"], target=held["target"],
                windows=held["windows"], skip=held["windows_written"],
            )
        except SpliceError as exc:
            # Record what this attempt wrote, so a retry never scales those windows again.
            data = json.loads(marker.read_text(encoding="utf-8"))
            data["windows_written"] = [[a.isoformat(), b.isoformat()] for a, b in exc.windows_written]
            data["error"] = str(exc)
            marker.write_text(json.dumps(data, indent=2), encoding="utf-8")
            raise
        marker.unlink()
        lines.append(f"  finished: wrote {len(remaining)} window(s), removed the marker")
    return lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    from sigmarail.config import create_shared_parser, process_shared_args

    parser = argparse.ArgumentParser(
        description=(
            "Measure, at each ticker's oldest row in the sep/sfp downloads in the data folder, the seam "
            "to the stored rows before it, and heal it. Reads only without --apply."
        ),
        parents=[create_shared_parser()],
    )
    parser.add_argument("--tables", nargs="+", default=["sep", "sfp"], help="sep and/or sfp (default both)")
    parser.add_argument("--resume-held", action="store_true", help="Finish the heals held after a failure")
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
    if args.resume_held:
        try:
            lines = resume_held(client, hold, apply=args.apply)
        except Exception as exc:
            print(f"RESUME FAILED: {exc}", flush=True)
            return 1
        print("\n".join(lines) or "No held heals.", flush=True)
        return 0
    print(f"Heal price seams at the load's edges: {'APPLY' if args.apply else 'DRY RUN (no writes)'}", flush=True)
    status = 0
    for table, edges in edges_in_downloads(Path(loader.data_dir), args.tables).items():
        seams, skipped = find_seams(client, table, edges)
        print(f"{table}: {len(edges)} edge(s), {len(seams)} seam(s), "
              f"{len(skipped)} skipped for a split or spinoff", flush=True)
        for s in sorted(seams, key=lambda s: abs(s.px - 1) + abs(s.r - 1), reverse=True)[:15]:
            print(f"  {s.ticker:<8} {s.date} px={s.px:.6f} R={s.r:.6f}", flush=True)
        if args.apply and seams:
            try:
                n = heal(client, table, seams, hold_dir=hold)
            except Exception as exc:
                print(f"HEAL FAILED for {table}: {exc}", flush=True)
                status = 1
                continue
            print(f"{table}: wrote {n} window(s) for {len(seams)} seam(s)", flush=True)
    return status


if __name__ == "__main__":
    sys.exit(main())
