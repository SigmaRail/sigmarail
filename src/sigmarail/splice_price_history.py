"""Write sep/sfp bars older than a ticker's loaded rows onto their current basis.

The vendor serves about five years. When it restates a ticker (a split or a
dividend adjustment), it re-sends every served row, and the stored rows older
than those stay on the previous basis. After the load, ``heal_price_breaks``
measures the step at each ticker's oldest row in the load and calls
:func:`apply_factors_with_hold` here, the only code that rescales stored bars.

Each factor names its ticker's oldest loaded date, and only that ticker's rows
dated before it are written: no row of the load is rescaled, so the vendor's
rows stay exactly as served. A rescaled row keeps its own ``lastupdated``; at an equal version
the ReplacingMergeTree keeps the row inserted last, so the new copy replaces
the old one without a stamp of ours that the load's watermark would read.

sep and sfp are partitioned by month, and ClickHouse refuses an INSERT whose
block touches more than ``max_partitions_per_insert_block`` partitions (100 by
default, Code 252 TOO_MANY_PARTS). Scaled bars are therefore written one
window of at most MONTHS_PER_INSERT months at a time (#394).
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

PRICE_TABLES = frozenset({"sep", "sfp"})
# Months written per INSERT. Each monthly partition is one part per block, so a
# window of this many months stays well under the server's default limit of 100.
MONTHS_PER_INSERT = 48

# A heal that stopped part-way is held here, below the data root: a marker
# naming its factors and the windows already written. While a marker exists
# every heal is refused, so no run can scale those windows again.
HOLD_DIR = "splice-held"
RESUME_COMMAND = "python -m sigmarail.heal_price_breaks --resume-held --apply --mode <mode>"


class SpliceError(RuntimeError):
    """A rescale INSERT failed. ``windows_written`` were already applied."""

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
    """A partly applied rescale is held; no rescale runs until it is resumed."""


@dataclass(frozen=True)
class SpliceFactor:
    ticker: str
    splice_date: str
    px_factor: float
    tr_factor: float

    @property
    def needs_splice(self) -> bool:
        return abs(self.px_factor - 1.0) > 1e-6 or abs(self.tr_factor - 1.0) > 1e-6


def _escape_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _month_start(day: date) -> date:
    return date(day.year, day.month, 1)


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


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
    INSERT scaled bars older than each factor's date. closeunadj and lastupdated unchanged.

    OHLC *= px_factor; volume /= px_factor; closeadj *= tr_factor. A row is
    written only when its ticker has a factor and it is dated before that
    factor's ``splice_date``, the ticker's oldest row in the load. ``window`` limits the rows to
    ``[start, end)`` so one INSERT touches only that window's monthly
    partitions. ``target`` is the physical table name (default: ``table``),
    for tests that work on a copy.
    """
    table = table.lower().strip()
    if table not in PRICE_TABLES or not factors:
        return None
    target = target or table
    active = [f for f in factors if f.needs_splice]
    if not active:
        return None
    rows = [
        f"('{_escape_str(f.ticker)}', '{_escape_str(f.splice_date)}', {float(f.px_factor)!r}, {float(f.tr_factor)!r})"
        for f in active
    ]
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
    p.lastupdated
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

    A rescale inlines every ticker factor, and a large restatement passes the default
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
    """Write the scaled bars older than each factor's date, one month window per INSERT.

    Returns the number of INSERT statements run. Raises SpliceError naming the
    windows already written when one fails: those rows are on the new basis,
    so re-running the same factors would scale them twice. ``windows`` and
    ``skip`` let a held rescale finish exactly the windows it had not written.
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
        last = date.fromordinal(max(_as_date(f.splice_date) for f in active).toordinal() - 1)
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
                f"rescale INSERT into {target} failed for window {window[0]}..{window[1]} "
                f"({len(active)} ticker factor(s)); windows already written: {done}. Cause: {exc}",
                table=table,
                windows_written=written,
                windows=windows,
                factors=active,
            ) from exc
        written.append(window)
    logger.info(
        "rescale: wrote %s window(s) of up to %s months into %s for %s ticker(s)",
        len(written), months_per_insert, target, len(active),
    )
    return len(written)


def held_splices(hold_dir: Path) -> List[Path]:
    """Markers of rescales that stopped part-way, oldest first."""
    hold = Path(hold_dir)
    return sorted(hold.glob("*.json")) if hold.is_dir() else []


def refuse_if_held(hold_dir: Path) -> None:
    """Raise SpliceHeldError while any partly applied rescale is held."""
    markers = held_splices(hold_dir)
    if markers:
        raise SpliceHeldError(
            f"{len(markers)} partly applied rescale(s) held in {Path(hold_dir)} "
            f"({', '.join(m.name for m in markers)}); every heal is refused until they are finished. "
            f"Finish them with: {RESUME_COMMAND}"
        )


def hold_partial_splice(error: SpliceError, hold_dir: Path, *, target: str) -> Path:
    """Write a marker so the windows written are never scaled again."""
    hold = Path(hold_dir)
    hold.mkdir(parents=True, exist_ok=True)
    stamp = date.today().strftime("%Y%m%d")
    marker = hold / f"{error.table}-{target}-{stamp}.json"
    marker.write_text(
        json.dumps(
            {
                "table": error.table,
                "target": target,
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
    hold_dir: Path,
    target: Optional[str] = None,
) -> int:
    """apply_splice_factors, holding a marker if it stops after writing a window.

    A failure before any window is written changes nothing and is raised as is,
    and a rerun is safe.
    """
    refuse_if_held(hold_dir)
    try:
        return apply_splice_factors(client, table, factors, target=target)
    except SpliceError as exc:
        if not exc.windows_written:
            raise
        marker = hold_partial_splice(exc, hold_dir, target=target or table)
        raise SpliceError(
            f"{exc} The rescale stopped after {len(exc.windows_written)} of {len(exc.windows)} window(s). "
            f"A marker is held in {marker.parent}, and every heal is refused until it is finished. "
            f"Finish the remaining windows with: {RESUME_COMMAND}",
            table=exc.table,
            windows_written=exc.windows_written,
            windows=exc.windows,
            factors=exc.factors,
        ) from exc
