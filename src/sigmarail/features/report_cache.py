"""Build a finished run's report once and keep it until its inputs change (#882, #860).

A one-year run's report decodes a session record of more than 10 MB, and every page view used
to rebuild it in the backend's workers. ``cached`` keeps each built value on disk, keyed by run
id, with the fingerprint of everything it was built from, and serves it while that fingerprint
still holds. A stored copy is invalidated by:

- a change to the run's ``strategy_runs`` row (every column);
- any artifact of the run added, removed or rewritten (``cityHash64`` of each ``artifact_json``);
- a change to the code that builds it (the source of ``sigmarail``, ``sigmarail_spec`` and
  ``sigmarail_lab.v3.limits``);
- any other query the build made returning different rows, re-run on each view. Today that is
  only the benchmark read at report time from ``daily_prices`` for a run that captured none,
  which also states the day it was read, so such a copy is also rebuilt on a new UTC day. A
  future input outside the run's own rows, such as a data-quality run, becomes a dependency
  the same way, with no change here.

The copy served is the value as built: one is stored only when it reads back equal, and an
error, or a benchmark whose read failed, is not stored. Copies are JSON, in the directory
``SIGMARAIL_REPORT_CACHE_DIR`` names, which only this user may write. With it unset, nothing is
kept and every call builds (tests, and any process not set up for it). Any cache failure falls
back to building the value.

Builds take turns (``building``): one at a time across every thread and worker process that uses
the directory, so calls that arrive together for a run share one build, and the memory builds
take doesn't add up (#1594).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

_RUN_TABLES = ("strategy_runs", "strategy_run_artifacts")

#: How long a call waits for its turn to build before it builds anyway, in seconds: a build stuck on
#: the database must not stop every other run's pages. Past it, two builds can run at once.
BUILD_TURN_SECONDS = 60.0
_TURN = threading.local()


@lru_cache(maxsize=1)
def code_version() -> str:
    """A digest of the source that builds a report; a deploy that changes it invalidates every copy."""
    import sigmarail
    import sigmarail_spec
    from sigmarail_lab.v3 import limits

    digest = hashlib.sha256()
    roots = [Path(sigmarail.__file__).parent, Path(sigmarail_spec.__file__).parent]
    files = sorted(path for root in roots for path in root.rglob("*.py")) + [Path(limits.__file__)]
    for path in files:
        digest.update(str(path.name).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _digest(value: Any) -> str:
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()


def _run_fingerprint(client: Any, run_id: str) -> str:
    """The run's own rows, hashed: its run row and each artifact's type and content."""
    run = client.query("SELECT * FROM strategy_runs FINAL WHERE run_id = %(run_id)s",
                       parameters={"run_id": run_id})
    artifacts = client.query(
        "SELECT toString(artifact_type), cityHash64(artifact_json) FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s ORDER BY artifact_type",
        parameters={"run_id": run_id},
    )
    return _digest((code_version(), list(run.column_names), sorted(map(tuple, run.result_rows)),
                    sorted(map(tuple, artifacts.result_rows))))


class _Recording:
    """A client that notes every query outside the run's own rows, with a digest of its rows."""

    def __init__(self, client: Any, run_id: str):
        self._client, self._run_id = client, run_id
        self.dependencies: list[dict[str, Any]] = []

    def query(self, sql: str, parameters: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        result = self._client.query(sql, parameters=parameters, **kwargs)
        own = (parameters or {}).get("run_id") == self._run_id and any(t in sql for t in _RUN_TABLES)
        if not own:
            self.dependencies.append({"sql": sql, "parameters": parameters,
                                      "rows": _digest(list(map(tuple, result.result_rows)))})
        return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _directory() -> Path | None:
    """The configured cache directory, made private to this user; ``None`` if unset or untrusted."""
    configured = os.environ.get("SIGMARAIL_REPORT_CACHE_DIR")
    if not configured:
        return None
    path = Path(configured)
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = path.stat()
    except OSError:
        return None
    if info.st_uid != os.getuid() or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return None
    return path


def kept_at(kind: str, client: Any, run_id: Any, suffix: str) -> tuple[Path | None, str | None]:
    """Where a run's copy of this kind is kept and the fingerprint it must carry; Nones when none is."""
    try:
        directory = _directory() if isinstance(run_id, str) and run_id.strip() else None
        if directory is None:
            return None, None
        name = f"{kind}-{hashlib.sha256(run_id.encode('utf-8')).hexdigest()}{suffix}"
        return directory / name, _run_fingerprint(client, run_id)
    except Exception:  # noqa: BLE001 - the cache never stops a value from being built
        return None, None


@contextmanager
def building(directory: Path) -> Iterator[None]:
    """Hold the directory's one turn to build. A build inside a build already has it.

    The turn is a file lock, so it holds between processes and ends with a process that is killed.
    A call that can't get it in :data:`BUILD_TURN_SECONDS`, or at all, goes on without it.
    """
    if getattr(_TURN, "held", False):
        yield
        return
    try:
        handle = os.open(directory / "building.lock", os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        yield
        return
    try:
        deadline = time.monotonic() + BUILD_TURN_SECONDS
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
            except OSError:  # a file system without locks
                break
        _TURN.held = True
        yield
    finally:
        _TURN.held = False
        os.close(handle)  # and with it the lock


def _still_holds(client: Any, stored: dict[str, Any], fingerprint: str) -> bool:
    if stored.get("fingerprint") != fingerprint:
        return False
    dependencies = stored.get("dependencies") or []
    if dependencies and stored.get("day") != _today():
        return False
    for dependency in dependencies:
        rows = client.query(dependency["sql"], parameters=dependency["parameters"]).result_rows
        if _digest(list(map(tuple, rows))) != dependency["rows"]:
            return False
    return True


def cached(kind: str, client: Any, run_id: str, build: Callable[[Any, str], Any],
           keep: Callable[[Any], bool]) -> Any:
    """``build(client, run_id)``, served from the stored copy while its inputs are unchanged."""
    path, fingerprint = kept_at(kind, client, run_id, ".json")
    if path is None or fingerprint is None:
        return build(client, run_id)
    found, value = _stored(client, path, fingerprint)
    if found:
        return value
    with building(path.parent):
        found, value = _stored(client, path, fingerprint)  # built while this call waited its turn
        return value if found else _build(client, run_id, path, fingerprint, build, keep)


def _stored(client: Any, path: Path, fingerprint: str) -> tuple[bool, Any]:
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if _still_holds(client, stored, fingerprint):
            return True, stored["value"]
    except Exception:  # noqa: BLE001 - a missing, unreadable or stale copy is rebuilt
        pass
    return False, None


def _build(client: Any, run_id: str, path: Path, fingerprint: str, build: Callable[[Any, str], Any],
           keep: Callable[[Any], bool]) -> Any:
    recording = _Recording(client, run_id)
    value = build(recording, run_id)
    if not keep(value):
        return value
    try:
        text = json.dumps({"fingerprint": fingerprint, "dependencies": recording.dependencies,
                           "day": _today(), "value": value}, allow_nan=False)
        if json.loads(text)["value"] != value:
            return value  # a value JSON can't carry exactly is never served from a copy
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(text)
            os.replace(temporary, path)  # atomic: another worker reads the old copy or this one
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except Exception:  # noqa: BLE001 - a copy that can't be written is simply not kept
        pass
    return value
