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
  declares anything but ``lookahead_sessions`` 0 must be on the list too, the delivery view
  included. A list entry for a transform stops the walk there: it says how that transform reads
  its inputs so that nothing after the close is seen.
- A transform may be listed column by column (``transform.column``, with ``*`` wildcards). Such
  an entry counts only at the first step, where the column is known. A column of that transform
  with no entry fails there: some of its columns are known by the close and that one is not.

:data:`POINT_IN_TIME` is the list ``docs/architecture/data-sources.md`` shows; a test keeps the two
equal. SF1 is not on it until #983 keys it on the filing date.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import lru_cache
from importlib.resources import files
from typing import Any, Mapping

POINT_IN_TIME: dict[str, str] = {
    "sep.*": "SEP session rows: a session's prices and volume, known at its close; `closeadj` on ADR 0015's basis.",
    "sfp.*": "SFP session rows, as SEP's, for funds.",
    "tickers.ticker": "TICKERS' `ticker` key. Its labels are point in time by ADR 0047, not by this list.",
    "ownership_signals_daily.inst_*": (
        "Institutional holdings (SF3A) count from 45 days after the quarter ends, the 13F deadline. That is "
        "an approximation: a late or amended 13F also shows from day 45."
    ),
    "ownership_signals_daily.insider_*_90d": (
        "Insider trades (SF2) filed in the 90 days up to the session, counted by filing date."
    ),
    "ownership_signals_daily.insider_days_since_open_buy": (
        "The latest insider open-market buy filed on or before the session."
    ),
    "ownership_signals_daily.insider_last_filingdate": (
        "The latest insider filing date on or before the session."
    ),
    "stage_analysis": (
        "Weekly bars (`weekly_metrics`, which declares `lookahead_sessions` 5, and `weekly_metrics_derived`) "
        "are keyed by the week's Monday but hold the completed week; `stage_analysis` reads them only from "
        "that week's Friday. Its other inputs are daily rows on or before the session, with point-in-time "
        "sector labels (#168)."
    ),
}
"""What is known by a session's close, and under what rule. Keys are ``table.column``,
``table.*`` for every column of a provider table, a transform's target table, or
``transform.column`` (``*`` wildcards) for some of a transform's columns."""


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
    through: tuple[str, ...] = ()
    """The first step: the view's sources this column was walked through."""
    failed_source: str | None = None
    """The provider table, or the per-column transform, that ``failed_on`` belongs to."""


@lru_cache(maxsize=1)
def shipped_transforms() -> dict[str, dict[str, Any]]:
    """``target -> transform`` from the generated ``data/transforms.json``."""
    doc = json.loads(files("sigmarail_spec").joinpath("data/transforms.json").read_text(encoding="utf-8"))
    return {str(t["target"]): t for t in doc.get("transforms", [])}


def _looks_ahead(value: Any) -> bool:
    """Anything but a declared whole number 0: a missing, null or text value is not 0."""
    return not (isinstance(value, int) and not isinstance(value, bool) and value == 0)


def _on_list(key: str, listed: Mapping[str, str]) -> bool:
    """``table.column`` matches its own entry or a wildcard one (``sep.*``, ``t.insider_*_90d``)."""
    return key in listed or any("*" in entry and fnmatchcase(key, entry) for entry in listed)


def _listed_by_column(target: str, listed: Mapping[str, str]) -> bool:
    return any(entry.startswith(f"{target}.") for entry in listed)


class _Walk:
    def __init__(self, transforms: Mapping[str, Mapping[str, Any]], listed: Mapping[str, str]):
        self.transforms, self.listed = transforms, listed
        self.seen: set[str] = set()
        self.reached: set[str] = set()
        self.failures: list[str] = []
        self.failed_source: str | None = None

    def fail(self, what: str, source: str) -> None:
        if not self.failures:
            self.failed_source = source
        self.failures.append(what)

    def leaf(self, source: str, columns: list[str] | None) -> None:
        for column in columns or ["*"]:
            key = f"{source}.{column}"
            self.reached.add(key)
            if not _on_list(key, self.listed):
                self.fail(key, source)

    def looks_ahead(self, target: str) -> bool:
        """Record the failure if ``target`` declares anything but ``lookahead_sessions`` 0."""
        t = self.transforms[target]
        lookahead = t.get("lookahead_sessions")
        if not _looks_ahead(lookahead):
            return False
        providers = sorted(s for s in t.get("inputs") or [] if s not in self.transforms)
        reads = f", which reads {' and '.join(providers)}" if providers else ""
        self.reached.add(target)
        self.fail(f"{target} (lookahead_sessions {lookahead}){reads}", providers[0] if providers else target)
        return True

    def transform(self, target: str, column: str | None = None) -> None:
        """Walk ``target``. ``column`` is set only at the first step, where the column is known."""
        if column is not None and target not in self.listed and _listed_by_column(target, self.listed):
            key = f"{target}.{column}"
            self.reached.add(key)
            if not _on_list(key, self.listed):
                self.fail(key, target)
            return
        if target in self.seen:
            return
        self.seen.add(target)
        if target in self.listed:
            self.reached.add(target)
            return
        if self.looks_ahead(target):
            return
        t = self.transforms[target]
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
    step: list[str] = []
    if view is None:
        walk.fail(f"{table} (no delivery view)", table)
    elif table in listed or not walk.looks_ahead(table):
        reads = view.get("reads") or {}
        named = sorted(s for s, cols in reads.items() if s != table and column in cols)
        step = named if len(named) == 1 else sorted(s for s in view.get("inputs") or [] if s != table)
        for source in step:
            if source in transforms:
                walk.transform(source, column if len(named) == 1 else None)
            else:
                walk.leaf(source, [column] if named else reads.get(source))
    failed_on = walk.failures[0] if walk.failures else None
    return ColumnVerdict(
        table, column, failed_on is None, tuple(sorted(walk.reached)), failed_on,
        tuple(step), walk.failed_source if failed_on else None,
    )


__all__ = ["POINT_IN_TIME", "ColumnVerdict", "column_verdict", "shipped_transforms"]
