"""A paper deployment's alerts and skipped sessions, read from its monitor folder (ADR 0099, 0100).

The paper deployment's own folder holds its engine config and broker keys while it runs, so the
backend never mounts it. The engine and the paper runner also write what Studio's monitor shows to
a separate tree, mounted read-only at ``SIGMARAIL_PAPER_MONITOR_ROOT``, one folder per deployment:

- ``alerts.jsonl``: the algorithm's alerts; ``runner-alerts.jsonl``: the paper runner's. One
  writer each. Each line is ``{"at", "source", "kind", "message", "ticker"?, "session"?}``.
- ``sessions/index.json``: one JSON line per decided or skipped session (ADR 0099 rule 6). A
  skipped session's line says ``"skipped": true`` and carries its ``reason``.

The files are appended to and never rewritten. A last line without its newline was cut short by a
crash and is not a record. The backend only reads, and reads only each file's last ``TAIL_BYTES``,
so a long-running deployment costs the same to read as a new one.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT_ENV = "SIGMARAIL_PAPER_MONITOR_ROOT"
LIMIT = 50
#: How far back from a file's end to read: about 4 000 index lines, far more than ``LIMIT``.
TAIL_BYTES = 512 * 1024
ALERT_FILES = ("alerts.jsonl", "runner-alerts.jsonl")
_DEPLOYMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")  # as the runner's folder names


def _tail_lines(path: Path) -> list[str]:
    """The file's complete lines within its last ``TAIL_BYTES``, oldest first. The first line is
    dropped when the read starts mid-line; the part after the last newline is never a record."""
    with path.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        start = max(0, size - TAIL_BYTES)
        handle.seek(start)
        data = handle.read()
    lines = data.split(b"\n")[:-1]
    if start and lines:
        lines = lines[1:]
    return [line.decode("utf-8", errors="replace") for line in lines if line.strip()]


def _objects(path: Path) -> list[dict]:
    """The file's records, newest first; a missing file has none."""
    if not path.is_file():
        return []
    objects = []
    for line in reversed(_tail_lines(path)):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            objects.append(item)
    return objects


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _skipped_sessions(folder: Path, limit: int) -> list[dict]:
    skipped, seen = [], set()
    for line in _objects(folder / "sessions" / "index.json"):
        session = _text(line.get("session"))
        if line.get("kind") != "decision" or not line.get("skipped") or session is None or session in seen:
            continue
        seen.add(session)
        skipped.append({"session": session, "reason": _text(line.get("reason"))})
        if len(skipped) >= limit:
            break
    return skipped


def _alerts(folder: Path, limit: int) -> list[dict]:
    """Both files' newest ``limit`` alerts, merged newest first by ``at`` (a stable sort keeps
    each file's own order among equal times; alerts without a time go last)."""
    alerts = []
    for name in ALERT_FILES:
        kept = 0
        for line in _objects(folder / name):
            message = _text(line.get("message"))
            if message is None:
                continue
            alerts.append({key: _text(line.get(key)) for key in ("at", "source", "kind", "ticker", "session")}
                          | {"message": message})
            kept += 1
            if kept >= limit:
                break
    alerts.sort(key=lambda alert: alert["at"] or "", reverse=True)
    return alerts[:limit]


def read_paper_record(deployment_id: str, *, limit: int = LIMIT, root: str | None = None) -> dict:
    """``alerts`` and ``skipped_sessions``, newest first and at most ``limit`` each, with
    ``paper_record``: ``available``; ``not_started`` when the deployment has no monitor folder
    yet; ``unavailable`` when the backend has no monitor root or can't read it."""
    empty = {"alerts": [], "skipped_sessions": []}
    root = root if root is not None else os.environ.get(ROOT_ENV, "")
    if not root or not _DEPLOYMENT_ID.fullmatch(deployment_id or ""):
        return {**empty, "paper_record": "unavailable"}
    base = Path(root)
    folder = base / deployment_id
    try:
        if not base.is_dir():
            return {**empty, "paper_record": "unavailable"}
        if not folder.is_dir():
            return {**empty, "paper_record": "not_started"}
        return {
            "alerts": _alerts(folder, limit),
            "skipped_sessions": _skipped_sessions(folder, limit),
            "paper_record": "available",
        }
    except OSError:
        return {**empty, "paper_record": "unavailable"}
