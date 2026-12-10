"""A paper deployment's alerts and skipped sessions, read from its monitor folder (ADR 0099, 0100).

The paper deployment's own folder holds its engine config and broker keys while it runs, so the
backend never mounts it. The engine and the paper runner also write what Studio's monitor shows to
a separate tree, mounted read-only at ``SIGMARAIL_PAPER_MONITOR_ROOT``, one folder per deployment:

- ``alerts.jsonl``: the algorithm's alerts; ``runner-alerts.jsonl``: the paper runner's. One
  writer each. Each line is ``{"at", "source", "kind", "message", "ticker"?, "session"?}``.
- ``sessions/index.json``: one JSON line per decided or skipped session (ADR 0099 rule 6). A
  skipped session's line says ``"skipped": true`` and carries its ``reason``. Beside it, a copy of
  each session's record, ``sessions/<session>.json``.
- ``engine-status.json`` (the engine's ``{at, open_positions, next_session}``) and
  ``runner-status.json`` (the runner's ``{at, clock_skew_seconds}``), each replaced whole.

The files are appended to and never rewritten. A last line without its newline was cut short by a
crash and is not a record. The backend only reads, and reads only each file's last ``TAIL_BYTES``,
so a long-running deployment costs the same to read as a new one. A missing value is unknown
(``None``), never zero.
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
#: A status file or session record larger than this is not read.
DOCUMENT_BYTES = 1024 * 1024
_DEPLOYMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")  # as the runner's folder names
_SESSION = re.compile(r"\d{4}-\d{2}-\d{2}")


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


def _document(path: Path) -> dict | None:
    """A whole JSON object file, or ``None`` when it is missing, too large or not an object."""
    try:
        if not path.is_file() or path.stat().st_size > DOCUMENT_BYTES:
            return None
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _sessions(folder: Path, limit: int) -> tuple[list[dict], list[dict]]:
    """The decided sessions, ``{session, skipped, reason, record}`` with ``record`` the id that
    opens the session's record (``None`` without its copy), and the skipped ones alone."""
    sessions_folder = folder / "sessions"
    decided, skipped, seen = [], [], set()
    for line in _objects(sessions_folder / "index.json"):
        session = _text(line.get("session"))
        if line.get("kind") != "decision" or session is None or session in seen:
            continue
        seen.add(session)
        reason = _text(line.get("reason"))
        is_skipped = bool(line.get("skipped"))
        if len(decided) < limit:
            on_disk = _SESSION.fullmatch(session) and (sessions_folder / f"{session}.json").is_file()
            decided.append({"session": session, "skipped": is_skipped, "reason": reason,
                            "record": session if on_disk else None})
        if is_skipped and len(skipped) < limit:
            skipped.append({"session": session, "reason": reason})
        if len(decided) >= limit and len(skipped) >= limit:
            break
    return decided, skipped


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


def _status(folder: Path) -> dict:
    engine = _document(folder / "engine-status.json") or {}
    runner = _document(folder / "runner-status.json") or {}
    return {
        "open_positions": _count(engine.get("open_positions")),
        "next_session": _text(engine.get("next_session")),
        "engine_status_at": _text(engine.get("at")),
        "clock_skew_seconds": _number(runner.get("clock_skew_seconds")),
        "clock_checked_at": _text(runner.get("at")),
    }


_EMPTY = {"alerts": [], "sessions": [], "skipped_sessions": [], "open_positions": None, "next_session": None,
          "engine_status_at": None, "clock_skew_seconds": None, "clock_checked_at": None}


def _folder(deployment_id: str, root: str | None) -> tuple[Path | None, str]:
    """The deployment's monitor folder and ``available``, or ``None`` and why not."""
    root = root if root is not None else os.environ.get(ROOT_ENV, "")
    if not root or not _DEPLOYMENT_ID.fullmatch(deployment_id or ""):
        return None, "unavailable"
    base = Path(root)
    if not base.is_dir():
        return None, "unavailable"
    folder = base / deployment_id
    if not folder.is_dir():
        return None, "not_started"
    return folder, "available"


def read_paper_record(deployment_id: str, *, limit: int = LIMIT, root: str | None = None) -> dict:
    """The monitor's fields, lists newest first and at most ``limit`` each, with ``paper_record``:
    ``available``; ``not_started`` when the deployment has no monitor folder yet; ``unavailable``
    when the backend has no monitor root or can't read it."""
    try:
        folder, state = _folder(deployment_id, root)
        if folder is None:
            return {**_EMPTY, "paper_record": state}
        sessions, skipped = _sessions(folder, limit)
        return {
            **_status(folder),
            "alerts": _alerts(folder, limit),
            "sessions": sessions,
            "skipped_sessions": skipped,
            "paper_record": "available",
        }
    except OSError:
        return {**_EMPTY, "paper_record": "unavailable"}


def read_session_record(deployment_id: str, session: str, *, root: str | None = None) -> dict:
    """One session's record, ``{"record": {...}}``, or ``{"error", "code"}``: ``not_found`` for
    a session the deployment has no record of, ``unavailable`` when the monitor can't be read."""
    if not _SESSION.fullmatch(session or ""):
        return {"error": "session must be a date, YYYY-MM-DD.", "code": "invalid_session"}
    try:
        folder, state = _folder(deployment_id, root)
        if folder is None:
            return ({"error": "This deployment has no session records yet.", "code": "not_found"}
                    if state == "not_started" else
                    {"error": "The deployment's record can't be read just now.", "code": "unavailable"})
        record = _document(folder / "sessions" / f"{session}.json")
    except OSError:
        return {"error": "The deployment's record can't be read just now.", "code": "unavailable"}
    if record is None:
        return {"error": "No record of that session.", "code": "not_found"}
    return {"record": record}
