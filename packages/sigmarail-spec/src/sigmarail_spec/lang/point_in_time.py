"""Point in time, column by column: which screener sibling columns a query may read (ADR 0071 rule 5).

A sibling column joins the ``row`` catalog only if its whole input lineage is known by the close
of the session its row is dated. The check walks the transforms' own declarations (ADR 0068
rule 4), shipped in ``data/transforms.json``:

- Start at the column in its table's delivery view. The first step is the source whose declared
  ``reads`` names the column; if none or more than one does, it is every source of the view.
- From there, follow each transform's ``sources`` and ``reads`` up to the provider's source
  columns. Above the first step a transform counts every column it reads. A transform's reads of
  its own earlier rows add nothing new.
- A column passes when every source column reached is on :data:`POINT_IN_TIME`. A transform that
  declares ``lookahead_sessions`` above 0, or ``all``, must be on the list too. A list entry for a
  transform stops the walk there: it says how that transform reads its inputs so that nothing
  after the close is seen.

:data:`POINT_IN_TIME` is the list ``docs/architecture/data-sources.md`` shows; a test keeps the two
equal. SF1 is not on it until #983 keys it on the filing date.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Any, Mapping

POINT_IN_TIME: dict[str, str] = {
    "sep.*": "SEP session rows: a session's prices and volume, known at its close; `closeadj` on ADR 0015's basis.",
    "sfp.*": "SFP session rows, as SEP's, for funds.",
    "tickers.ticker": "TICKERS' `ticker` key. Its labels are point in time by ADR 0047, not by this list.",
    "ownership_signals_daily": (
        "Institutional holdings (SF3A) count from 45 days after the quarter ends, the 13F deadline. That is "
        "an approximation: a late or amended 13F also shows from day 45. Insider trades (SF2) count from "
        "their filing date, on or before the session."
    ),
    "stage_analysis": (
        "Weekly bars (`weekly_metrics`, which declares `lookahead_sessions` 5, and `weekly_metrics_derived`) "
        "are keyed by the week's Monday but hold the completed week; `stage_analysis` reads them only from "
        "that week's Friday. Its other inputs are daily rows on or before the session, with point-in-time "
        "sector labels (#168)."
    ),
}
"""What is known by a session's close, and under what rule. Keys are ``table.column``,
``table.*`` for every column of a provider table, or a transform's target table."""


@dataclass(frozen=True)
class ColumnVerdict:
    """One sibling column's point-in-time verdict."""

    table: str
    column: str
    passes: bool
    reached: tuple[str, ...]
    """Source columns and listed transforms the walk reached, sorted."""
    failed_on: str | None
    """The first source column or transform that is not on the list, or ``None``."""


@lru_cache(maxsize=1)
def shipped_transforms() -> dict[str, dict[str, Any]]:
    """``target -> transform`` from the generated ``data/transforms.json``."""
    doc = json.loads(files("sigmarail_spec").joinpath("data/transforms.json").read_text(encoding="utf-8"))
    return {str(t["target"]): t for t in doc.get("transforms", [])}


def _looks_ahead(value: Any) -> bool:
    return value == "all" or (isinstance(value, int) and not isinstance(value, bool) and value > 0)


def _on_list(key: str, listed: Mapping[str, str]) -> bool:
    return key in listed or f"{key.split('.', 1)[0]}.*" in listed


class _Walk:
    def __init__(self, transforms: Mapping[str, Mapping[str, Any]], listed: Mapping[str, str]):
        self.transforms, self.listed = transforms, listed
        self.seen: set[str] = set()
        self.reached: set[str] = set()
        self.failures: list[str] = []

    def leaf(self, source: str, columns: list[str] | None) -> None:
        for column in columns or ["*"]:
            key = f"{source}.{column}"
            self.reached.add(key)
            if not _on_list(key, self.listed):
                self.failures.append(key)

    def transform(self, target: str) -> None:
        if target in self.seen:
            return
        self.seen.add(target)
        if target in self.listed:
            self.reached.add(target)
            return
        t = self.transforms[target]
        lookahead = t.get("lookahead_sessions", 0)
        if _looks_ahead(lookahead):
            self.reached.add(target)
            self.failures.append(f"{target} (lookahead_sessions {lookahead})")
            return
        reads = t.get("reads") or {}
        for source in sorted(t.get("inputs") or []):
            if source == target:
                continue  # its own earlier rows add nothing new
            if source in self.transforms:
                self.transform(source)
            else:
                self.leaf(source, reads.get(source))


def column_verdict(
    table: str, column: str,
    transforms: Mapping[str, Mapping[str, Any]] | None = None, listed: Mapping[str, str] | None = None,
) -> ColumnVerdict:
    """The verdict on ``table.column``, walked from its delivery view (ADR 0071 rule 5)."""
    transforms = shipped_transforms() if transforms is None else transforms
    listed = POINT_IN_TIME if listed is None else listed
    view = transforms.get(table)
    walk = _Walk(transforms, listed)
    if view is None:
        walk.failures.append(f"{table} (no delivery view)")
    else:
        reads = view.get("reads") or {}
        named = sorted(s for s, cols in reads.items() if s != table and column in cols)
        step = named if len(named) == 1 else sorted(s for s in view.get("inputs") or [] if s != table)
        for source in step:
            if source in transforms:
                walk.transform(source)
            else:
                walk.leaf(source, [column] if named else reads.get(source))
    failed_on = walk.failures[0] if walk.failures else None
    return ColumnVerdict(table, column, failed_on is None, tuple(sorted(walk.reached)), failed_on)


__all__ = ["POINT_IN_TIME", "ColumnVerdict", "column_verdict", "shipped_transforms"]
