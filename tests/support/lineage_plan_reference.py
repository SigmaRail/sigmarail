"""The Python chunk planner the populate used before ADR 0127, kept as the reference that
``lineage.plan_work_sql`` must match (ADR 0127, "Consequences": the parity test).

It groups stale pieces the way ADR 0068 rule 9 says; the populate now plans in ClickHouse.
"""

from collections import defaultdict
from datetime import date
from typing import Dict, Iterable, List, NamedTuple, Optional, Tuple

from sigmarail.lineage import (
    DATE_GAP_DAYS,
    WHOLE_RANGE,
    Key,
    Node,
    merge_ranges,
    split_range,
)


class PlannedChunk(NamedTuple):
    start: date
    end: date
    #: The chunk's tickers, for a scoped per-ticker view; None means every ticker.
    tickers: Optional[Tuple[str, ...]] = None


def plan_chunks(
    node: Node,
    keys: Iterable[Key],
    today: date,
    *,
    chunk_days: Optional[int],
    scoped_days: Optional[int] = None,
    ticker_batch: int = 250,
) -> List[PlannedChunk]:
    """Group stale pieces into the chunks the view runs.

    A scoped per-ticker view runs ticker batches, one batch per stale span, over date chunks of
    ``scoped_days``; an unscoped one runs every ticker over the merged stale spans; a date-grain
    one runs the stale dates, merged across gaps of a week. A view without date parameters
    rewrites its whole target in one chunk.
    """
    keys = list(keys)
    if not keys:
        return []
    if not node.ranged:
        return [PlannedChunk(*WHOLE_RANGE)]
    if node.per_ticker and node.scoped:
        spans: Dict[Tuple[date, date], List[str]] = defaultdict(list)
        by_ticker: Dict[str, List[Key]] = defaultdict(list)
        for key in keys:
            by_ticker[key[0]].append(key)
        for ticker, own in by_ticker.items():
            spans[(min(k[1] for k in own), max(k[2] for k in own))].append(ticker)
        chunks = []
        for (start, end), tickers in sorted(spans.items()):
            tickers = sorted(tickers)
            for lo, hi in split_range(start, end, scoped_days or chunk_days, per_ticker=True, today=today):
                for i in range(0, len(tickers), ticker_batch):
                    chunks.append(PlannedChunk(lo, hi, tuple(tickers[i:i + ticker_batch])))
        return chunks
    gap = 0 if node.per_ticker else DATE_GAP_DAYS
    return [
        PlannedChunk(lo, hi)
        for start, end in merge_ranges(((k[1], k[2]) for k in keys), gap)
        for lo, hi in split_range(start, end, chunk_days, per_ticker=node.per_ticker, today=today)
    ]
