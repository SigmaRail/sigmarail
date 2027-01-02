"""One run's session record, read a few sessions at a time (#1594, #1669).

A backtest's record (``v3_sessions``) is stored as a file that is read in parts
(:mod:`sigmarail_lab.v3.session_record_file`). :func:`read_session_record` keeps it on disk as it is and
decodes only the parts a reader uses. A paper run's record, and one from before #1669, is one JSON text of
up to 200 MB: it is decoded once and its copy is written in the same form, so every record reads the same.

The copy follows :mod:`.report_cache`'s rule: same directory, same fingerprint of the run's rows and
of the code, so a replaced or removed run is never answered from an old copy. The stored artifact
stays the only source: a missing, stale or damaged copy is built again, and with no directory set
nothing is kept and every call decodes.

- **Shared by every worker process:** the copies on disk, and the turn to decode a record and write
  its copy (:func:`_decode_turn`). Calls that arrive together for a run wait for one decode. No
  database query runs inside the turn.
- **Not shared:** anything in memory. Each call decodes its own sessions and keeps none of them.
- **Bounds:** one whole stored record is decoded or copied at a time across the workers, or two when a call has
  waited :data:`TURN_SECONDS`. The copies take at most :data:`COPIES_MAX_BYTES` of disk, the least
  recently read going first. Outside the turn, a report puts the whole record together again for
  itself, and a call whose record could not be kept holds it until it has its answer.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, TypeVar

from sigmarail_lab.v3.session_record_file import (
    LISTS, NAMES_SESSIONS, NotARecordFile, RecordFile, is_record_file, session_insights, slot_part, write_record,
)

from ..artifact_codec import ArtifactCodecError, decode as decode_artifact, loads as load_artifact
from .artifact_redaction import sanitize_artifact, sanitize_json_text
from .report_cache import kept_at

T = TypeVar("T")

#: Most disk all runs' copies take together. The largest record is 200 MB, so one always fits.
COPIES_MAX_BYTES = 1024**3
_SUFFIX = ".record"
#: A half-written copy this old, in seconds, was left by a worker that was killed.
_ABANDONED_SECONDS = 600.0

#: How long a call waits for the one turn to decode, in seconds, and then how long for that or the late
#: turn. Past both it fails: nobody waits for ever, and no third record is decoded.
TURN_SECONDS = 60.0
LATE_TURN_SECONDS = 60.0
_TURNS = ("decoding.lock", "decoding-late.lock")
#: The turn where the directory can't hold a lock: one decode per process.
_PROCESS_TURN = threading.Lock()

#: The key a copy adds after the record's own: what it is a copy of. No reader sees it.
_COPY_OF = "copy_of"


def alpha_insight_rules(v3_sessions: Mapping[str, Any]) -> dict[str, list[tuple[str, str, Any]]]:
    """Per symbol, each session's Alpha insight from the trace: (session, rule id, setup).

    :func:`session_insights` says which rule's insight stands.
    """
    found: dict[str, list[tuple[str, str, Any]]] = {}
    for record in v3_sessions.get("slot_records") or []:
        for symbol, rule, setup in session_insights(record):
            found.setdefault(symbol, []).append((str(record.get("session") or ""), rule, setup))
    for rows in found.values():
        rows.sort(key=lambda row: row[0])
    return found


def recorded_regimes(v3_sessions: Mapping[str, Any]) -> dict[str, bool]:
    """Whether the risk switch was on, for each session whose decision recorded it (ADR 0147 rule 8).

    As recorded, never worked out again. A session that recorded none isn't in it: that is unknown, not off.
    """
    found: dict[str, bool] = {}
    for record in v3_sessions.get("slot_records") or []:
        regime = record.get("regime") if isinstance(record, dict) else None
        if isinstance(regime, dict) and isinstance(regime.get("on"), bool) and record.get("session"):
            found[str(record["session"])] = regime["on"]
    return found


def record_sessions(v3_sessions: Mapping[str, Any], names: Iterable[str] = NAMES_SESSIONS) -> list[str]:
    """Every session the record names, in order (decisions and recorded sessions), or these lists of it do."""
    days = {str(item.get("session")) for key in names
            for item in v3_sessions.get(key) or [] if isinstance(item, dict) and item.get("session")}
    return sorted(days)


class SessionRecord:
    """A decoded record, for a run whose copy isn't kept. :class:`RecordFile` answers the same from disk."""

    def __init__(self, value: Any) -> None:
        self._value = value

    def whole(self) -> Any:
        """The record as stored, redacted."""
        return self._value

    def days(self, *names: str) -> list[str]:
        """Every session the record names, or only those these lists of it name."""
        return record_sessions(self._value, names or NAMES_SESSIONS)

    def count(self, name: str) -> int:
        """How many items one of the record's lists has."""
        return len(self._value.get(name) or [])

    def json_bytes(self) -> int:
        """The size of the whole record as one compact JSON text."""
        return len(json.dumps(self._value, separators=(",", ":"), default=str))

    def part(self, names: Iterable[str], sessions: Iterable[str] | None = None,
             slot_keys: Collection[str] | None = None) -> Any:
        """The record with only these long lists filled, and only for ``sessions`` when given.

        ``slot_keys`` leaves only those keys of each slot record."""
        if not isinstance(self._value, dict):
            return self._value
        names, wanted = set(names), None if sessions is None else set(sessions)
        out = dict(self._value)
        for name, key in LISTS.items():
            if not isinstance(out.get(name), list):
                continue
            if name not in names:
                out[name] = []
            elif wanted is not None:
                out[name] = [i for i in out[name] if isinstance(i, dict) and i.get(key) and str(i[key]) in wanted]
            if name == "slot_records" and slot_keys is not None:
                out[name] = [slot_part(item, slot_keys) for item in out[name]]
        return out

    def insight_rules(self) -> dict[str, list[tuple[str, str, Any]]]:
        """The whole run's :func:`alpha_insight_rules`."""
        return alpha_insight_rules(self._value)

    def insights(self, symbol: str) -> list[Any]:
        """The symbol's rows of :func:`alpha_insight_rules`."""
        return self.insight_rules().get(symbol, [])

    def regimes(self) -> dict[str, bool]:
        """The whole run's :func:`recorded_regimes`."""
        return recorded_regimes(self._value)


#: A record as its reader sees it, whichever form it was stored in.
AnyRecord = SessionRecord | RecordFile


def _write(file: BinaryIO, fingerprint: str, record: dict[str, Any] | str) -> None:
    """Write the copy: a record file's text as it is, or a decoded record a part at a time."""
    if isinstance(record, str):
        file.write(record.encode("utf-8"))
    else:
        write_record(file, record)
    file.seek(-1, os.SEEK_END)
    file.write(f',"{_COPY_OF}":{json.dumps(fingerprint)}}}'.encode("ascii"))


def _open(path: Path, fingerprint: str) -> RecordFile | None:
    """The kept copy, or None when there is none or it is of other inputs. The caller closes its file."""
    try:
        file = path.open("rb")
    except OSError:
        return None
    try:
        copy = RecordFile(file, sanitize_json_text)
        if copy.added.pop(_COPY_OF, None) == fingerprint:
            try:
                os.utime(path)  # read just now, so among the last to be deleted
            except OSError:
                pass  # a read-only directory: the copy is as good
            return copy
    except NotARecordFile:
        pass  # damaged: built again
    file.close()
    return None


def _keep(path: Path, fingerprint: str, record: dict[str, Any] | str) -> None:
    """Replace the run's copy and keep the copies in their bound.

    A write that fails is tried once more after deleting old copies, down to half of what they take
    when the disk is full. If it fails again, the record simply isn't kept.
    """
    for _ in range(2):
        limit, written = COPIES_MAX_BYTES, False
        try:
            _replace(path, fingerprint, record)
            written = True
        except OSError as error:
            if error.errno in (errno.ENOSPC, errno.EDQUOT):
                limit = min(limit, sum(size for _, size, _ in _files(path.parent)) // 2)
        except Exception:  # noqa: BLE001 - a record that can't be split is served as decoded
            return
        _delete_past(path.parent, limit)
        if written:
            return


def _replace(path: Path, fingerprint: str, record: dict[str, Any] | str) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=_SUFFIX)
    try:
        with os.fdopen(handle, "wb") as file:
            _write(file, fingerprint, record)
        os.replace(temporary, path)  # atomic: a reader has the old copy open or opens this one
    finally:
        Path(temporary).unlink(missing_ok=True)


def _files(directory: Path) -> list[tuple[float, int, Path]]:
    """Every copy, finished or half written: when it was last read, its size and its path; newest first."""
    found = []
    for file in directory.glob("*" + _SUFFIX):
        try:
            info = file.stat()
        except OSError:
            continue  # deleted meanwhile
        found.append((info.st_mtime, info.st_size, file))
    return sorted(found, reverse=True)


def _delete_past(directory: Path, limit: int) -> None:
    """Delete abandoned files, then the least recently read copies past ``limit`` bytes."""
    total = 0
    for read, size, file in _files(directory):
        abandoned = file.name.startswith(".tmp-") and time.time() - read > _ABANDONED_SECONDS
        total += 0 if abandoned else size
        if abandoned or total > limit:
            try:
                file.unlink(missing_ok=True)
            except OSError:
                pass


@contextmanager
def _decode_turn(directory: Path) -> Iterator[None]:
    """Hold a turn to decode one whole record, alone among every thread and worker process.

    The turn is a file lock, so it ends with a process that is killed.
    """
    late = time.monotonic() + TURN_SECONDS
    end = late + LATE_TURN_SECONDS
    handles: list[int] = []
    try:
        try:
            for name in _TURNS:
                handles.append(os.open(directory / name, os.O_RDWR | os.O_CREAT, 0o600))
            while not any(_locked(h) for h in handles[:1 if time.monotonic() < late else 2]):
                if time.monotonic() >= end:
                    raise _NoTurn
                time.sleep(0.05)
        except OSError:  # a directory that is read-only or can't lock
            if not _PROCESS_TURN.acquire(timeout=max(0.0, end - time.monotonic())):
                raise _NoTurn from None
            try:
                yield
            finally:
                _PROCESS_TURN.release()
            return
        yield
    finally:
        for handle in handles:
            os.close(handle)  # and with it the lock


def _locked(handle: int) -> bool:
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


class _NoTurn(Exception):
    """Two decodes held their turns the whole time this call could wait."""


def _stored(client: Any, run_id: str) -> Any:
    """The run's record as stored, still compressed; None when it has none."""
    rows = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND artifact_type = 'v3_sessions' LIMIT 1",
        parameters={"run_id": run_id},
    )
    return rows.result_rows[0][0] if rows.result_rows else None


def _decode(stored: Any) -> Any:
    """The whole record, redacted, or a record file's text as it is; None when it can't be read."""
    try:
        if is_record_file(stored):
            RecordFile.of_text(stored).head()
            return stored
        text = decode_artifact(stored)
        # #860: the same answer as sanitize_artifact(load_artifact(...)), without walking a
        # record redaction would leave as it is.
        return sanitize_json_text(text) if isinstance(text, str) else sanitize_artifact(load_artifact(text))
    except (ValueError, TypeError, RecursionError, ArtifactCodecError):
        return None


def _unkept(value: Any) -> AnyRecord | None:
    """The record for a call that has no copy of it."""
    if value is None:
        return None
    return RecordFile.of_text(value, sanitize_json_text) if isinstance(value, str) else SessionRecord(value)


def read_session_record(client: Any, run_id: str, use: Callable[[AnyRecord | None], T]) -> T:
    """``use(record)``: the run's record, or None when it has none that can be read.

    ``record`` is good only inside ``use``, which never runs inside the turn to decode. Ask it for
    the sessions and lists needed; ``whole`` puts the whole record in memory.
    """
    path, fingerprint = kept_at("v3_record", client, run_id, _SUFFIX)
    keep = path is not None and fingerprint is not None
    if keep and (copy := _open(path, fingerprint)):
        try:
            return _use(copy, use)
        except NotARecordFile:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                keep = False  # it can't be replaced either
    stored = _stored(client, run_id)
    if stored is None:
        return use(None)
    if path is None:
        return _use(_unkept(_decode(stored)), use)

    value = None
    with _decode_turn(path.parent):
        copy = _open(path, fingerprint) if keep else None  # a call before this one may have kept it
        if copy is None:
            value = _decode(stored)
            if keep and (isinstance(value, dict) or is_record_file(value)):
                _keep(path, fingerprint, value)
                copy = _open(path, fingerprint)
        if copy is not None:
            value = None  # freed before the next call's decode
    return _use(copy if copy is not None else _unkept(value), use)


def _use(record: AnyRecord | None, use: Callable[[AnyRecord | None], T]) -> T:
    try:
        return use(record)
    finally:
        if isinstance(record, RecordFile):
            record.close()
