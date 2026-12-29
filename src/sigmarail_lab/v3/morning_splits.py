"""The morning's list of stock splits: the file the runner writes and the engine reads (ADR 0150 rule 3, #1581).

A live price already includes a split on its first morning, before any data file lists it. So the
runner asks for the splits that took effect since the last list the account applied
(:mod:`sigmarail_lab.live.corporate_actions`) and writes one file a session, whole or not at all.
No file means the list couldn't be read. That is never the same as a file with no splits in it.

This module imports nothing from LEAN, and only the standard library: both containers use it.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from typing import Any

SPLITS_DIR = "splits"
KIND = "sigmarail.morning_splits"
VERSION = 1
#: New York time from which the day's list is asked for.
ASK_FROM = time(9, 0)


@dataclass(frozen=True, order=True)
class ListedSplit:
    """``new_rate`` shares for every ``old_rate`` held, from the open of ``ex_date``."""

    ex_date: date
    ticker: str
    new_rate: float
    old_rate: float

    def __post_init__(self) -> None:
        if not self.ticker or not all(math.isfinite(rate) and rate > 0 for rate in (self.new_rate, self.old_rate)):
            raise ValueError("a split needs a ticker and two rates above zero")

    @property
    def ratio(self) -> float:
        """Shares after the split for each share before it."""
        return self.new_rate / self.old_rate


def list_path(project: Path, session: date) -> Path:
    return Path(project) / SPLITS_DIR / f"{session.isoformat()}.json"


def write_list(project: Path, session: date, since: date, splits: Iterable[ListedSplit]) -> None:
    """The complete list of the splits from ``since`` through ``session``, written beside its place,
    synced and renamed into it."""
    path = list_path(project, session)
    document = {"kind": KIND, "version": VERSION, "session": session.isoformat(), "from": since.isoformat(),
                "splits": [{"ticker": s.ticker, "ex_date": s.ex_date.isoformat(), "new_rate": s.new_rate,
                            "old_rate": s.old_rate} for s in sorted(splits)]}
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    with partial.open("w", encoding="utf-8") as handle:
        json.dump(document, handle, separators=(",", ":"), sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(partial, path)


def read_list(project: Path, session: date, since: date) -> tuple[ListedSplit, ...] | None:
    """The splits from ``since`` through ``session``, oldest first. None when the session has no
    list, or one that can't be read whole or starts later than ``since``."""
    try:
        document = json.loads(list_path(project, session).read_text(encoding="utf-8"))
        if (document["kind"], document["version"], document["session"]) != (KIND, VERSION, session.isoformat()):
            return None
        if date.fromisoformat(document["from"]) > since:
            return None
        splits = [_split(raw) for raw in document["splits"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return tuple(sorted(s for s in splits if since <= s.ex_date <= session))


def _split(raw: Mapping[str, Any]) -> ListedSplit:
    return ListedSplit(date.fromisoformat(raw["ex_date"]), str(raw["ticker"]), float(raw["new_rate"]),
                       float(raw["old_rate"]))


__all__ = ["ASK_FROM", "KIND", "SPLITS_DIR", "VERSION", "ListedSplit", "list_path", "read_list", "write_list"]
