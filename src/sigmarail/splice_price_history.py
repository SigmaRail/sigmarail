"""Scale sep/sfp bars older than a 5y (or download) window after Sharadar restatements.

When the subscription only delivers ~5 years of restated prices, older ClickHouse
rows stay on the previous share basis. Before loading a new CSV batch, compare
close/closeadj on the oldest date in the batch (overlap) and INSERT scaled copies
of all prior bars (ReplacingMergeTree). Leave closeunadj unchanged.

sep and sfp are partitioned by month, and ClickHouse refuses an INSERT whose
block touches more than ``max_partitions_per_insert_block`` partitions (100 by
default, Code 252 TOO_MANY_PARTS). Scaled bars are therefore written one
window of at most MONTHS_PER_INSERT months at a time (#394).
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

from sigmarail.sharadar_client import read_vendor_csv

logger = logging.getLogger(__name__)

PRICE_TABLES = frozenset({"sep", "sfp"})
_EPS = 1e-9
# Months written per INSERT. Each monthly partition is one part per block, so a
# window of this many months stays well under the server's default limit of 100.
MONTHS_PER_INSERT = 48


class SpliceStepError(RuntimeError):
    """The splice of one download failed after others had completed.

    ``spliced`` lists ``(table, csv_path)`` for every download whose older
    bars were fully scaled. Their windows must be loaded before the step
    stops: their overlap rows are still on the old basis, so a later run
    would compute the same factor again and scale those bars twice.
    """

    def __init__(self, message: str, *, spliced: Sequence[Tuple[str, Path]]):
        super().__init__(message)
        self.spliced = list(spliced)


# A splice that stopped part-way is held here, below the data root, where the
# nightly's non-recursive glob never reads: the download it came from and a
# marker naming its factors and the windows already written. While a marker
# exists every splice is refused, so no run can scale those windows again.
HOLD_DIR = "splice-held"
RESUME_COMMAND = "python -m sigmarail.repair_price_splice --resume-held --apply --mode <mode>"


class SpliceError(RuntimeError):
    """A splice INSERT failed. ``windows_written`` were already applied."""

    def __init__(
        self,
        message: str,
        *,
        table: str,
        windows_written: Sequence[Tuple[date, date]],
        windows: Sequence[Tuple[date, date]] = (),
        factors: Sequence["SpliceFactor"] = (),
    ):
        super().__init__(message)
        self.table = table
        self.windows_written = list(windows_written)
        self.windows = list(windows)
        self.factors = list(factors)


class SpliceHeldError(RuntimeError):
    """A partly applied splice is held; no splice runs until it is resumed."""


@dataclass(frozen=True)
class SpliceFactor:
    ticker: str
    splice_date: str
    px_factor: float
    tr_factor: float

    @property
    def needs_splice(self) -> bool:
        return abs(self.px_factor - 1.0) > 1e-6 or abs(self.tr_factor - 1.0) > 1e-6


def compute_splice_factor(
    *,
    ch_close: float,
    ch_closeadj: float,
    new_close: float,
    new_closeadj: float,
    ticker: str,
    splice_date: str,
) -> Optional[SpliceFactor]:
    """Build factors from one overlapping session. None if inputs invalid."""
    try:
        ch_c = float(ch_close)
        ch_a = float(ch_closeadj)
        new_c = float(new_close)
        new_a = float(new_closeadj)
    except (TypeError, ValueError):
        return None
    if ch_c <= _EPS or ch_a <= _EPS or new_c <= _EPS or new_a <= _EPS:
        return None
    return SpliceFactor(
        ticker=str(ticker).strip().upper(),
        splice_date=str(splice_date)[:10],
        px_factor=new_c / ch_c,
        tr_factor=new_a / ch_a,
    )


def factors_from_download_vs_ch(
    new_df: pd.DataFrame,
    ch_rows: Sequence[Tuple[Any, ...]],
) -> List[SpliceFactor]:
    """
    Match download rows to CH (ticker, date, close, closeadj) on the per-ticker
    oldest date present in *new_df*.
    """
    if new_df is None or new_df.empty:
        return []
    need = {"ticker", "date", "close", "closeadj"}
    if not need.issubset(set(new_df.columns)):
        logger.warning("splice: download CSV missing columns %s", need - set(new_df.columns))
        return []

    work = new_df.copy()
    work["ticker"] = work["ticker"].astype(str).str.strip().str.upper()
    work["date"] = work["date"].astype(str).str.slice(0, 10)
    # Oldest date per ticker in the download (= window edge for that name).
    idx = work.groupby("ticker", sort=False)["date"].idxmin()
    edge = work.loc[idx]

    ch_map: Dict[Tuple[str, str], Tuple[float, float]] = {}
    for row in ch_rows:
        if len(row) < 4:
            continue
        t = str(row[0]).strip().upper()
        d = str(row[1])[:10]
        try:
            ch_map[(t, d)] = (float(row[2]), float(row[3]))
        except (TypeError, ValueError):
            continue

    out: List[SpliceFactor] = []
    for _, r in edge.iterrows():
        key = (str(r["ticker"]), str(r["date"])[:10])
        if key not in ch_map:
            continue
        ch_c, ch_a = ch_map[key]
        fac = compute_splice_factor(
            ch_close=ch_c,
            ch_closeadj=ch_a,
            new_close=r["close"],
            new_closeadj=r["closeadj"],
            ticker=key[0],
            splice_date=key[1],
        )
        if fac is not None and fac.needs_splice:
            out.append(fac)
    return out


def _escape_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _month_start(day: date) -> date:
    return date(day.year, day.month, 1)


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def month_windows(first: date, last: date, months: int = MONTHS_PER_INSERT) -> List[Tuple[date, date]]:
    """Half-open ``[start, end)`` windows of at most ``months`` calendar months covering first..last."""
    if months < 1:
        raise ValueError("months must be positive")
    if last < first:
        return []
    out: List[Tuple[date, date]] = []
    start = _month_start(first)
    stop = _add_months(_month_start(last), 1)
    while start < stop:
        end = min(_add_months(start, months), stop)
        out.append((start, end))
        start = end
    return out


def build_splice_insert_sql(
    table: str,
    factors: Sequence[SpliceFactor],
    *,
    window: Optional[Tuple[date, date]] = None,
    target: Optional[str] = None,
) -> Optional[str]:
    """
    INSERT scaled older bars. closeunadj unchanged; lastupdated = now().

    OHLC *= px_factor; volume /= px_factor; closeadj *= tr_factor.
    ``window`` limits the rows to ``[start, end)`` so one INSERT touches only
    that window's monthly partitions. ``target`` is the physical table name
    (default: ``table``), for tests that work on a copy.
    """
    table = table.lower().strip()
    if table not in PRICE_TABLES or not factors:
        return None
    target = target or table

    rows = [
        f"('{_escape_str(f.ticker)}', '{_escape_str(f.splice_date)}', {float(f.px_factor)!r}, {float(f.tr_factor)!r})"
        for f in factors
        if f.needs_splice
    ]
    if not rows:
        return None

    # One values() table, not a SELECT per ticker: a UNION ALL of thousands of SELECTs
    # passes the server's query plan limits as well as max_query_size (#1020).
    factors_sql = (
        "SELECT * FROM values('ticker String, splice_date Date, px_factor Float64, tr_factor Float64',\n        "
        + ",\n        ".join(rows)
        + ")"
    )
    window_sql = ""
    if window is not None:
        window_sql = (
            f"\n  AND p.date >= toDate('{window[0].isoformat()}')"
            f"\n  AND p.date < toDate('{window[1].isoformat()}')"
        )
    return f"""
INSERT INTO {target} (
    ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated
)
WITH factors AS (
    {factors_sql}
)
SELECT
    p.ticker,
    p.date,
    p.open * f.px_factor,
    p.high * f.px_factor,
    p.low * f.px_factor,
    p.close * f.px_factor,
    p.volume / f.px_factor,
    p.closeadj * f.tr_factor,
    p.closeunadj,
    now('America/New_York') AS lastupdated
FROM {target} AS p FINAL
INNER JOIN factors AS f ON f.ticker = p.ticker
WHERE p.date < f.splice_date
  AND p.ticker IN (SELECT ticker FROM factors){window_sql}
SETTINGS max_threads = 4
""".strip()


#: ClickHouse's default max_query_size: the bytes of a statement the parser reads.
DEFAULT_MAX_QUERY_SIZE = 262144


def query_size_settings(sql: str) -> Dict[str, int]:
    """Settings that let the server read all of ``sql``: none while it fits the default.

    A splice inlines every ticker factor, and a large restatement passes the default
    (#1020). max_query_size can't be raised from inside the statement, so it goes with
    the request.
    """
    size = len(sql.encode("utf-8"))
    if size < DEFAULT_MAX_QUERY_SIZE:
        return {}
    return {"max_query_size": size + 65536}


def _run(client: Any, method: str, sql: str) -> Any:
    settings = query_size_settings(sql)
    call = getattr(client, method)
    return call(sql, settings=settings) if settings else call(sql)


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def apply_splice_factors(
    client: Any,
    table: str,
    factors: Sequence[SpliceFactor],
    *,
    target: Optional[str] = None,
    months_per_insert: int = MONTHS_PER_INSERT,
    windows: Optional[Sequence[Tuple[date, date]]] = None,
    skip: Sequence[Tuple[date, date]] = (),
) -> int:
    """Write the scaled older bars for ``factors``, one month window per INSERT.

    Returns the number of INSERT statements run. Raises SpliceError naming the
    windows already written when one fails: those rows are on the new basis,
    so re-running the same factors would scale them twice. ``windows`` and
    ``skip`` let a held splice finish exactly the windows it had not written.
    """
    table = table.lower().strip()
    active = [f for f in factors if f.needs_splice]
    if table not in PRICE_TABLES or not active:
        return 0
    target = target or table
    if windows is None:
        tickers_sql = ", ".join(f"'{_escape_str(f.ticker)}'" for f in active)
        result = _run(client, "query", f"SELECT min(date) FROM {target} WHERE ticker IN ({tickers_sql})")
        rows = list(result.result_rows or [])
        if not rows or rows[0][0] is None:
            return 0
        first = _as_date(rows[0][0])
        # Rows strictly before each ticker's splice date are scaled.
        last = max(_as_date(f.splice_date) for f in active)
        windows = month_windows(first, last, months_per_insert)
    windows = list(windows)
    skipped = {tuple(w) for w in skip}
    written: List[Tuple[date, date]] = [w for w in windows if tuple(w) in skipped]
    for window in windows:
        if tuple(window) in skipped:
            continue
        sql = build_splice_insert_sql(table, active, window=window, target=target)
        if not sql:
            continue
        try:
            _run(client, "command", sql)
        except Exception as exc:
            done = (
                f"{written[0][0]}..{written[-1][1]} ({len(written)} window(s))" if written else "none"
            )
            raise SpliceError(
                f"splice INSERT into {target} failed for window {window[0]}..{window[1]} "
                f"({len(active)} ticker factor(s)); windows already written: {done}. Cause: {exc}",
                table=table,
                windows_written=written,
                windows=windows,
                factors=active,
            ) from exc
        written.append(window)
    logger.info(
        "splice: wrote %s window(s) of up to %s months into %s for %s ticker(s)",
        len(written), months_per_insert, target, len(active),
    )
    return len(written)


def held_splices(hold_dir: Path) -> List[Path]:
    """Markers of splices that stopped part-way, oldest first."""
    hold = Path(hold_dir)
    return sorted(hold.glob("*.json")) if hold.is_dir() else []


def refuse_if_held(hold_dir: Path) -> None:
    """Raise SpliceHeldError while any partly applied splice is held."""
    markers = held_splices(hold_dir)
    if markers:
        raise SpliceHeldError(
            f"{len(markers)} partly applied splice(s) held in {Path(hold_dir)} "
            f"({', '.join(m.name for m in markers)}); every splice is refused until they are finished. "
            f"Finish them with: {RESUME_COMMAND}"
        )


def hold_partial_splice(error: SpliceError, csv_path: Optional[Path], hold_dir: Path, *, target: str) -> Path:
    """Move the download aside and write a marker so the windows written are never scaled again."""
    hold = Path(hold_dir)
    hold.mkdir(parents=True, exist_ok=True)
    stamp = date.today().strftime("%Y%m%d")
    held_csv: Optional[Path] = None
    if csv_path is not None and Path(csv_path).is_file():
        held_csv = hold / Path(csv_path).name
        shutil.move(str(csv_path), held_csv)
    name = Path(csv_path).stem if csv_path is not None else f"{target}-{stamp}"
    marker = hold / f"{error.table}-{name}.json"
    marker.write_text(
        json.dumps(
            {
                "table": error.table,
                "target": target,
                "csv": str(held_csv) if held_csv else None,
                "factors": [asdict(f) for f in error.factors],
                "windows": [[a.isoformat(), b.isoformat()] for a, b in error.windows],
                "windows_written": [[a.isoformat(), b.isoformat()] for a, b in error.windows_written],
                "error": str(error),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return marker


def hold_spliced_download(table: str, csv_path: Path, hold_dir: Path) -> Path:
    """Hold a download whose splice finished but whose load failed: it must be loaded, never spliced again."""
    error = SpliceError("spliced but not loaded", table=table, windows_written=[])
    return hold_partial_splice(error, csv_path, hold_dir, target=table)


def read_held_splice(marker: Path) -> Dict[str, Any]:
    data = json.loads(Path(marker).read_text(encoding="utf-8"))
    data["factors"] = [SpliceFactor(**f) for f in data["factors"]]
    data["windows"] = [(date.fromisoformat(a), date.fromisoformat(b)) for a, b in data["windows"]]
    data["windows_written"] = [(date.fromisoformat(a), date.fromisoformat(b)) for a, b in data["windows_written"]]
    return data


def apply_factors_with_hold(
    client: Any,
    table: str,
    factors: Sequence[SpliceFactor],
    *,
    csv_path: Optional[Path],
    hold_dir: Path,
    target: Optional[str] = None,
) -> int:
    """apply_splice_factors, holding the download if it stops after writing a window.

    A failure before any window is written changes nothing and is raised as is:
    the download stays where it is and a rerun is safe.
    """
    refuse_if_held(hold_dir)
    try:
        return apply_splice_factors(client, table, factors, target=target)
    except SpliceError as exc:
        if not exc.windows_written:
            raise
        marker = hold_partial_splice(exc, csv_path, hold_dir, target=target or table)
        raise SpliceError(
            f"{exc} The splice stopped after {len(exc.windows_written)} of {len(exc.windows)} window(s). "
            f"Its download and a marker are held in {marker.parent}, and every splice is refused until "
            f"it is finished. Finish the remaining windows and load the held download with: {RESUME_COMMAND}",
            table=exc.table,
            windows_written=exc.windows_written,
            windows=exc.windows,
            factors=exc.factors,
        ) from exc


def fetch_ch_overlap_rows(
    client: Any,
    table: str,
    pairs: Iterable[Tuple[str, str]],
) -> List[Tuple[Any, ...]]:
    """SELECT ticker, date, close, closeadj for (ticker, date) pairs from CH."""
    table = table.lower().strip()
    if table not in PRICE_TABLES:
        return []
    pair_list = [(str(t).upper(), str(d)[:10]) for t, d in pairs]
    if not pair_list:
        return []
    # Chunk to keep query size bounded.
    out: List[Tuple[Any, ...]] = []
    chunk_size = 500
    for i in range(0, len(pair_list), chunk_size):
        chunk = pair_list[i : i + chunk_size]
        tuples = ", ".join(
            f"('{_escape_str(t)}', toDate('{_escape_str(d)}'))" for t, d in chunk
        )
        sql = f"""
SELECT ticker, date, close, closeadj
FROM {table} FINAL
WHERE (ticker, date) IN ({tuples})
"""
        result = client.query(sql)
        out.extend(list(result.result_rows or []))
    return out


def splice_older_bars_from_csv(
    client: Any,
    table: str,
    csv_path: Path,
    *,
    dry_run: bool = False,
    hold_dir: Optional[Path] = None,
) -> int:
    """
    Compare download CSV to CH on per-ticker min(date); INSERT scaled older bars.

    Returns number of tickers spliced (factors applied). Does not modify the
    CSV, except that a splice which stops part-way moves it to ``hold_dir``
    (default: ``HOLD_DIR`` beside the CSV) with a marker.
    """
    table = table.lower().strip()
    if table not in PRICE_TABLES:
        return 0
    path = Path(csv_path)
    hold = Path(hold_dir) if hold_dir is not None else path.parent / HOLD_DIR
    if not dry_run:
        refuse_if_held(hold)
    if not path.is_file() or path.stat().st_size == 0:
        return 0

    try:
        new_df = read_vendor_csv(path, usecols=["ticker", "date", "close", "closeadj"])
    except (ValueError, pd.errors.EmptyDataError) as exc:
        logger.warning("splice: could not read %s: %s", path, exc)
        return 0
    if new_df.empty:
        return 0

    work = new_df.copy()
    work["ticker"] = work["ticker"].astype(str).str.strip().str.upper()
    work["date"] = work["date"].astype(str).str.slice(0, 10)
    edge = work.loc[work.groupby("ticker", sort=False)["date"].idxmin()]
    pairs = [(r["ticker"], r["date"]) for _, r in edge.iterrows()]

    ch_rows = fetch_ch_overlap_rows(client, table, pairs)
    factors = factors_from_download_vs_ch(work, ch_rows)
    if not factors:
        logger.info("splice: no factor drift for %s from %s", table, path.name)
        return 0

    sql = build_splice_insert_sql(table, factors)
    if not sql:
        return 0

    logger.info(
        "splice: applying %s ticker factor(s) on %s older than overlap (e.g. %s @ %s px=%.6f tr=%.6f)",
        len(factors),
        table,
        factors[0].ticker,
        factors[0].splice_date,
        factors[0].px_factor,
        factors[0].tr_factor,
    )
    if dry_run:
        return len(factors)

    apply_factors_with_hold(client, table, factors, csv_path=path, hold_dir=hold)
    return len(factors)


def splice_downloaded_price_csvs(
    client: Any,
    data_dir: Path,
    tables: Optional[Sequence[str]] = None,
    *,
    dry_run: bool = False,
) -> Dict[str, int]:
    """Run splice for SEP/SFP CSVs under data_dir matching SHARADAR_{TABLE}_*."""
    wanted = {t.lower() for t in tables} if tables else {"sep", "sfp"}
    wanted &= PRICE_TABLES
    counts: Dict[str, int] = {}
    spliced: List[Tuple[str, Path]] = []
    for table in sorted(wanted):
        pattern = f"SHARADAR_{table.upper()}_*.csv*"
        files = sorted(Path(data_dir).glob(pattern))
        total = 0
        for fp in files:
            if fp.suffix == ".gz":
                continue  # rare; skip compressed for splice compare
            try:
                n = splice_older_bars_from_csv(client, table, fp, dry_run=dry_run)
            except Exception as exc:
                raise SpliceStepError(
                    f"splice of {fp.name} into {table} failed: {exc}", spliced=spliced
                ) from exc
            if n and not dry_run:
                spliced.append((table, fp))
            total += n
        counts[table] = total
    return counts
