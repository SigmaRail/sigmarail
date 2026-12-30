"""A line per populate run in ``populate-runs.jsonl``, in the log directory (#1256).

Each populate run (``--metrics``, with or without ``--rebuild``) appends one JSON object: when
it started and ended, its outcome (``completed``, ``failed``, ``lock_held``, or ``held`` for a
history run that did not start, or stopped partway, at its limit without the owner's approval),
the error that ended it, and per transform the pieces it rebuilt, why they were stale, its
chunks, its retries on memory errors, its seconds and whether it failed. Pieces and causes are ``null`` where the
run cannot know them (the refresh-plan path has no pieces). ``--plan``, ``--register-views``,
``--audit``, ``--fingerprint-sources`` and argument errors write nothing.

A line also says whether it was a history run, in which mode, whether the owner's reason was given
and whether it covered the whole schedule. A history run also appends a line with the outcome
``started`` before it rebuilds anything, because a killed run writes no last line:
:func:`history_since_complete` reads from these whether a hold stands and which runs count towards
the limit.

Each line is written with one append to a file opened in append mode, so a run that finds the
lock held cannot interleave its line with the holder's. A line cut short by a crash or a full disk
stays on a line of its own: the next record starts on a new one.

The file is not rotated: one line a night of a few kilobytes is one or two megabytes a year,
and the log directory is on the data updater's volume, which keeps it across image rebuilds.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

FILE_NAME = "populate-runs.jsonl"


def now_text() -> str:
    """The time now, in UTC, to the second."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def runs_path(log_dir: Optional[str] = None) -> Path:
    """``populate-runs.jsonl`` in ``log_dir``, else in the directory the log file is in."""
    if log_dir is None:
        from sigmarail.config import get_project_root

        log_dir = os.environ.get("SIGMARAIL_LOG_DIR") or str(get_project_root() / "logs")
    return Path(log_dir) / FILE_NAME


@dataclass(frozen=True)
class HistorySince:
    """The history runs of one mode since the last one that left nothing waiting."""

    #: A run was held since then.
    held: bool = False
    #: The build ids of the runs started since then without the owner's approval.
    unapproved: List[int] = field(default_factory=list)


def history_since_complete(mode: str) -> HistorySince:
    """What the history runs in ``mode`` did since the last completed one over the whole schedule.

    Only such a run leaves nothing waiting: a run of some tables, a failed run and one that found
    the lock held clear nothing. (Without approval, a run under a hold completes only when nothing
    is stale.) A completed run takes the place of its ``started`` line, because its last line is
    written after it releases the populate lock, when the next run may already have written.

    A killed run writes no last line, so the runs to count are read from the ``started`` lines.
    Only history runs end ``held``, so a line from before these fields were recorded can set the
    hold and not clear it.

    Raises ``OSError`` or ``ValueError`` when the records since then cannot be read, or this run's
    line could not be added to them. No file yet means no runs.
    """
    with open(runs_path(), "a+", encoding="utf-8") as file:
        file.seek(0)
        lines = file.read().splitlines()
    cleared = 0
    held = 0
    started: Dict[int, int] = {}  # build id: line, of every run
    unapproved: Dict[int, int] = {}
    unreadable: Dict[int, str] = {}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as error:
            unreadable[number] = f"line {number} is not a record: {error}"
            continue
        if not isinstance(record, dict):
            unreadable[number] = f"line {number} is not a record"
            continue
        if record.get("mode", mode) != mode:
            continue
        outcome = record.get("outcome")
        if outcome == "held":
            held = number
        elif outcome == "started" and record.get("history"):
            started[record["build_id"]] = number
            if not record.get("approved"):
                unapproved[record["build_id"]] = number
        elif outcome == "completed" and record.get("history") and record.get("whole_schedule"):
            cleared = max(cleared, started.get(record.get("build_id"), number))
    for number, problem in unreadable.items():
        if number > cleared:
            raise ValueError(problem)
    return HistorySince(held > cleared, [build for build, number in unapproved.items() if number > cleared])


def append(
    record: Union[Dict[str, Any], Callable[[], Dict[str, Any]]], log_dir: Optional[str] = None
) -> bool:
    """Append ``record`` as one line; on any failure print one warning and return False.

    ``record`` may be a function that builds it, so that a failure while building it is
    caught here too.
    """
    try:
        if callable(record):
            record = record()
        path = runs_path(log_dir)
        line = (json.dumps(record, default=str, sort_keys=True) + "\n").encode("utf-8")
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":
                line = b"\n" + line  # the last write was cut short: leave it on a line of its own
            if os.write(fd, line) != len(line):
                raise OSError("only part of the line was written")
        finally:
            os.close(fd)
        return True
    except Exception as error:  # noqa: BLE001 - the record must never fail the run
        print(f"⚠️ The populate run record was not written to {FILE_NAME}: {error}", flush=True)
        return False
