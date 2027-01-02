"""Build a finished run's report once and keep it until its inputs change (#882, #860).

A one-year run's report decodes a session record of more than 10 MB, and every page view used
to rebuild it in the backend's workers. ``cached`` keeps each built value on disk, keyed by run
id, with the fingerprint of everything it was built from, and serves it while that fingerprint
still holds. A stored copy is invalidated by:

- a change to the run's ``strategy_runs`` row (every column);
- any artifact of the run added, removed or rewritten (``cityHash64`` of each ``artifact_json``);
- a change to the code that builds it (the source of ``sigmarail``, ``sigmarail_spec`` and
  the two ``sigmarail_lab.v3`` modules that say how a session record is stored);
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
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

_RUN_TABLES = ("strategy_runs", "strategy_run_artifacts")


@lru_cache(maxsize=1)
def code_version() -> str:
    """A digest of the source that builds a report; a deploy that changes it invalidates every copy."""
    import sigmarail
    import sigmarail_spec
    from sigmarail_lab.v3 import limits, session_record_file

    digest = hashlib.sha256()
    roots = [Path(sigmarail.__file__).parent, Path(sigmarail_spec.__file__).parent]
    files = sorted(path for root in roots for path in root.rglob("*.py")) + [
        Path(limits.__file__), Path(session_record_file.__file__)]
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
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if _still_holds(client, stored, fingerprint):
            return stored["value"]
    except Exception:  # noqa: BLE001 - a missing, unreadable or stale copy is rebuilt
        pass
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
