"""Files that must survive a crash: replace one whole, append a line, sync a folder (#1651).

A synced file can still lose its name when the machine stops hard, until its folder is synced too.
So a replaced file and a new one sync their folder as well. One writer per file.

This module imports nothing from LEAN, and only the standard library: the engine, the paper runner
and the session capture use it.
"""

from __future__ import annotations

import os
from pathlib import Path


def sync_folder(folder: Path) -> None:
    """Put the folder's file names on disk."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def replace_file(path: Path, data: bytes) -> None:
    """Write ``path`` whole or not at all, over any file there: written beside it and synced,
    renamed over it, and the folder synced. A crash at any point leaves the last complete file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    with partial.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    partial.replace(path)
    sync_folder(path.parent)


def append_line(path: Path, line: bytes) -> bytes:
    """Append ``line`` and its newline to ``path``, synced, and return what was cut off first.

    A last line without its newline was torn by a crash and was never a record: it is cut off, so
    the new line starts a line of its own. Complete lines are never touched. ``b""``: nothing was
    cut."""
    path.parent.mkdir(parents=True, exist_ok=True)
    torn = b""
    with path.open("a+b") as handle:
        size = handle.seek(0, os.SEEK_END)
        if size:
            handle.seek(size - 1)
            if handle.read(1) != b"\n":
                handle.seek(0)
                content = handle.read()
                kept = content.rfind(b"\n") + 1
                torn = content[kept:]
                handle.truncate(kept)
        handle.write(line + b"\n")  # append mode: at the end, after any cut
        handle.flush()
        os.fsync(handle.fileno())
    if not size:
        sync_folder(path.parent)  # a new file's name is on disk too
    return torn


__all__ = ["append_line", "replace_file", "sync_folder"]
