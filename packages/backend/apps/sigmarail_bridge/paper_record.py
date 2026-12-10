"""A paper deployment's alerts and skipped sessions, read from its folder (ADR 0099, 0100).

The paper runner gives each deployment a folder under ``SIGMARAIL_PAPER_ROOT``; the engine writes
into its ``output`` folder (``/Results`` in the container):

- ``sessions/index.json``: one JSON line per decided or skipped session (ADR 0099 rule 6). A
  skipped session's line says ``"skipped": true``; its reason is in the line or, for lines
  written before the reason was added, in ``sessions/<session>.json`` under ``decision.reason``.
- ``alerts.jsonl``: one JSON line per alert, ``{"at", "kind", "message", "session"?}``.

Both files are appended to and never rewritten. A last line without its newline was cut short by a
crash and is not a record. The backend only reads, and reads only the newest ``limit`` items from
the end of each file, so a long-running deployment costs the same to read as a new one.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT_ENV = "SIGMARAIL_PAPER_ROOT"
LIMIT = 50
#: How far back from a file's end to read: about 4 000 index lines, far more than ``LIMIT``.
TAIL_BYTES = 512 * 1024
#: A session file is a few kilobytes; a larger one is not read for its reason.
SESSION_FILE_BYTES = 1024 * 1024
_DEPLOYMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")  # as the runner's folder names
_SESSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,63}")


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


def _objects(lines: list[str]) -> list[dict]:
    objects = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            objects.append(item)
    return objects


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _session_reason(sessions: Path, session: str) -> str | None:
    path = sessions / f"{session}.json"
    try:
        if path.stat().st_size > SESSION_FILE_BYTES:
            return None
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    decision = document.get("decision") if isinstance(document, dict) else None
    return _text(decision.get("reason")) if isinstance(decision, dict) else None


def _skipped_sessions(output: Path, limit: int) -> list[dict]:
    sessions = output / "sessions"
    index = sessions / "index.json"
    if not index.is_file():
        return []
    skipped, seen = [], set()
    for line in reversed(_objects(_tail_lines(index))):
        session = line.get("session")
        if line.get("kind") != "decision" or not line.get("skipped") or not isinstance(session, str):
            continue
        if not _SESSION.fullmatch(session) or session in seen:
            continue
        seen.add(session)
        reason = _text(line.get("reason")) or _session_reason(sessions, session)
        skipped.append({"session": session, "reason": reason})
        if len(skipped) >= limit:
            break
    return skipped


def _alerts(output: Path, limit: int) -> list[dict]:
    path = output / "alerts.jsonl"
    if not path.is_file():
        return []
    alerts = []
    for line in reversed(_objects(_tail_lines(path))):
        message = _text(line.get("message"))
        if message is None:
            continue
        alerts.append({
            "at": _text(line.get("at")),
            "kind": _text(line.get("kind")),
            "message": message,
            "session": _text(line.get("session")),
        })
        if len(alerts) >= limit:
            break
    return alerts


def read_paper_record(deployment_id: str, *, limit: int = LIMIT, root: str | None = None) -> dict:
    """``alerts`` and ``skipped_sessions``, newest first and at most ``limit`` each, with
    ``paper_record``: ``available``; ``not_started`` when the deployment has no folder yet;
    ``unavailable`` when the backend has no paper root or can't read it."""
    empty = {"alerts": [], "skipped_sessions": []}
    root = root if root is not None else os.environ.get(ROOT_ENV, "")
    if not root or not _DEPLOYMENT_ID.fullmatch(deployment_id or ""):
        return {**empty, "paper_record": "unavailable"}
    base = Path(root)
    output = base / deployment_id / "output"
    try:
        if not base.is_dir():
            return {**empty, "paper_record": "unavailable"}
        if not output.is_dir():
            return {**empty, "paper_record": "not_started"}
        return {
            "alerts": _alerts(output, limit),
            "skipped_sessions": _skipped_sessions(output, limit),
            "paper_record": "available",
        }
    except OSError:
        return {**empty, "paper_record": "unavailable"}
