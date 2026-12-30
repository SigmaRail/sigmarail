"""One line per populate run in ``populate-runs.jsonl``, in the log directory (#1256).

Each populate run (``--metrics``, with or without ``--rebuild``) appends one JSON object: when
it started and ended, its outcome (``completed``, ``failed``, ``lock_held``, or ``held`` for a
history run that did not start, or stopped partway, at its limit without the owner's approval),
the error that ended it, and per transform the pieces it rebuilt, why they were stale, its
chunks, its retries on memory errors, its seconds and whether it failed. Pieces and causes are ``null`` where the
run cannot know them (the refresh-plan path has no pieces). ``--plan``, ``--register-views``,
``--audit``, ``--fingerprint-sources`` and argument errors write nothing.

A line also says whether it was a history run, in which mode, whether the owner's reason was given
and whether it covered the whole schedule: :func:`history_hold_stands` reads a hold from these.

Each line is written with one append to a file opened in append mode, so a run that finds the
lock held cannot interleave its line with the holder's. A line cut short by a crash or a full disk
stays on a line of its own: the next record starts on a new one.

The file is not rotated: one line a night of a few kilobytes is one or two megabytes a year,
and the log directory is on the data updater's volume, which keeps it across image rebuilds.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Union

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


def history_hold_stands(mode: str) -> bool:
    """Whether a held history rebuild in ``mode`` still waits for the owner's approval.

    The latest history run that decides it is read from the records. ``held`` sets the hold. A
    completed run clears it if it had the owner's reason, or covered the whole schedule (without
    the reason it then found nothing stale). A failed run, or one that found the lock held, changes
    nothing. Only history runs end ``held``, so a line from before these fields were recorded can
    set the hold and not clear it.

    Raises ``OSError`` or ``ValueError`` when the records cannot be read, or this run's line could
    not be added to them. No file yet means no hold.
    """
    with open(runs_path(), "a+", encoding="utf-8") as file:
        file.seek(0)
        lines = file.read().splitlines()
    for number in range(len(lines), 0, -1):
        if not lines[number - 1].strip():
            continue
        try:
            record = json.loads(lines[number - 1])
        except ValueError as error:
            raise ValueError(f"line {number} is not a record: {error}") from error
        if not isinstance(record, dict):
            raise ValueError(f"line {number} is not a record")
        if record.get("mode", mode) != mode:
            continue
        if record.get("outcome") == "held":
            return True
        if (record.get("history") and record.get("outcome") == "completed"
                and (record.get("approved") or record.get("whole_schedule"))):
            return False
    return False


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
