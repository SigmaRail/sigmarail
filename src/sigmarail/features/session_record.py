"""One run's session record, decoded once and then read a few sessions at a time (#1594).

A run's record (``v3_sessions``) is one JSON text of up to 200 MB. Decoding it took nearly all of a
run facts call's time and memory, and every view of a run did it again. :func:`read_session_record`
decodes it once and keeps a copy split by session, so later readers decode only what they use.

The copy follows :mod:`.report_cache`'s rule: same directory, same fingerprint of the run's rows and
of the code, so a replaced or removed run is never answered from an old copy. The stored artifact
stays the only source: a missing, stale or damaged copy is built again, and with no directory set
nothing is kept and every call decodes.

- **Shared by every worker process:** the copies on disk, and the turn to decode a record and write
  its copy (:func:`_decode_turn`). Calls that arrive together for a run wait for one decode. No
  database query runs inside the turn.
- **Not shared:** anything in memory. Each call decodes its own sessions and keeps none of them.
- **Bounds:** one whole stored record is decoded at a time across the workers, or two when a call has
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
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from itertools import chain
from pathlib import Path
from typing import Any, BinaryIO, TypeVar

from ..artifact_codec import ArtifactCodecError, decode as decode_artifact, loads as load_artifact
from .artifact_redaction import sanitize_artifact, sanitize_json_text
from .report_cache import kept_at

T = TypeVar("T")

#: Most disk all runs' copies take together. The largest record is 200 MB of JSON, so one always fits.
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

#: The record's long lists, and the key that names each item's session. The rest is read whole.
_LISTS = {"slot_records": "session", "decisions": "session", "sessions": "session", "orders": "submitted_for"}
#: The lists whose sessions are the run's sessions.
_NAMES_SESSIONS = ("decisions", "sessions", "slot_records")
#: The group of items that name no session. No item's session is empty.
_NO_SESSION = ""


def alpha_insight_rules(v3_sessions: Mapping[str, Any]) -> dict[str, list[tuple[str, str, Any]]]:
    """Per symbol, each session's Alpha insight from the trace: (session, rule id, setup).

    Since ADR 0040 one rule sets a symbol's insight per decision; before it the last matching
    rule's insight was kept, so the last insight effect in rule order is the one that stood.
    """
    found: dict[str, list[tuple[str, str, Any]]] = {}
    for record in v3_sessions.get("slot_records") or []:
        if not isinstance(record, dict) or not isinstance(record.get("alpha"), list):
            continue
        session = str(record.get("session") or "")
        for entry in record["alpha"]:
            if not isinstance(entry, dict):
                continue
            winner = None
            for rule in entry.get("rules") or []:
                if not isinstance(rule, dict) or rule.get("status") != "matched":
                    continue
                for effect in rule.get("effects") or []:
                    if isinstance(effect, dict) and effect.get("kind") == "insight":
                        winner = (session, str(rule.get("id") or ""), effect.get("setup"))
            if winner is not None and winner[1]:
                found.setdefault(str(entry.get("symbol") or ""), []).append(winner)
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


def record_sessions(v3_sessions: Mapping[str, Any], names: Iterable[str] = _NAMES_SESSIONS) -> list[str]:
    """Every session the record names, in order (decisions and recorded sessions), or these lists of it do."""
    days = {str(item.get("session")) for key in names
            for item in v3_sessions.get(key) or [] if isinstance(item, dict) and item.get("session")}
    return sorted(days)


def _by_session(items: list[Any], key: str) -> dict[str, list[tuple[int, Any]]]:
    """Each session's items with their places in the list, so the list can be put together again."""
    groups: dict[str, list[tuple[int, Any]]] = {}
    for place, item in enumerate(items):
        session = str(item[key]) if isinstance(item, dict) and item.get(key) else _NO_SESSION
        groups.setdefault(session, []).append((place, item))
    return groups


class SessionRecord:
    """A decoded record, for a run whose copy isn't kept. :class:`_Copy` answers the same from disk."""

    def __init__(self, value: Any) -> None:
        self._value = value

    def whole(self) -> Any:
        """The record as stored, redacted."""
        return self._value

    def days(self, *names: str) -> list[str]:
        """Every session the record names, or only those these lists of it name."""
        return record_sessions(self._value, names or _NAMES_SESSIONS)

    def count(self, name: str) -> int:
        """How many items one of the record's lists has."""
        return len(self._value.get(name) or [])

    def part(self, names: Iterable[str], sessions: Iterable[str] | None = None) -> Any:
        """The record with only these long lists filled, and only for ``sessions`` when given."""
        if not isinstance(self._value, dict):
            return self._value
        names, wanted = set(names), None if sessions is None else set(sessions)
        out = dict(self._value)
        for name, key in _LISTS.items():
            if not isinstance(out.get(name), list):
                continue
            if name not in names:
                out[name] = []
            elif wanted is not None:
                out[name] = [i for i in out[name] if isinstance(i, dict) and i.get(key) and str(i[key]) in wanted]
        return out

    def insights(self, symbol: str) -> list[Any]:
        """The symbol's rows of :func:`alpha_insight_rules`."""
        return alpha_insight_rules(self._value).get(symbol, [])

    def regimes(self) -> dict[str, bool]:
        """The whole run's :func:`recorded_regimes`."""
        return recorded_regimes(self._value)


class _Damaged(Exception):
    """A copy that can't be read back, so the record is decoded again."""


class _Copy(SessionRecord):
    """A record's copy on disk: compressed parts, then an index of them, then the index's length."""

    def __init__(self, file: BinaryIO, index: dict[str, Any]) -> None:
        self._file = file
        self._head, self._parts, self._counts = index["head"], index["parts"], index["counts"]

    def close(self) -> None:
        self._file.close()

    def _load(self, name: str, group: str) -> Any:
        try:
            offset, length = self._parts[name][group]
            self._file.seek(offset)
            return json.loads(zlib.decompress(self._file.read(length)))
        except (OSError, ValueError, zlib.error) as error:
            raise _Damaged from error

    def _items(self, name: str, wanted: set[str] | None) -> list[Any]:
        groups = [g for g in self._parts[name] if (g in wanted and g != _NO_SESSION if wanted is not None else True)]
        placed = list(chain.from_iterable(self._load(name, group) for group in groups))
        placed.sort(key=lambda pair: pair[0])
        return [item for _, item in placed]

    def whole(self) -> Any:
        return self.part(_LISTS)

    def days(self, *names: str) -> list[str]:
        return sorted({day for name in names or _NAMES_SESSIONS for day in self._parts.get(name, ())} - {_NO_SESSION})

    def count(self, name: str) -> int:
        return self._counts[name] if name in self._counts else len(self._head.get(name) or [])

    def part(self, names: Iterable[str], sessions: Iterable[str] | None = None) -> Any:
        names, wanted = set(names), None if sessions is None else set(sessions)
        out = dict(self._head)  # every key in the record's order, each split list still empty
        for name in self._counts:
            out[name] = self._items(name, wanted) if name in names else []
        return out

    def insights(self, symbol: str) -> list[Any]:
        return self._load("insights", symbol) if symbol in self._parts["insights"] else []

    def regimes(self) -> dict[str, bool]:
        return self._load("regimes", _NO_SESSION)


def _write(file: BinaryIO, fingerprint: str, record: dict[str, Any]) -> None:
    """Write the copy a part at a time, so writing it adds little to the memory decoding took."""
    split = {name: key for name, key in _LISTS.items() if isinstance(record.get(name), list)}
    parts: dict[str, dict[str, list[int]]] = {name: {} for name in (*split, "insights", "regimes")}
    groups: Iterator[tuple[str, str, Any]] = chain(
        ((name, day, items) for name, key in split.items() for day, items in _by_session(record[name], key).items()),
        (("insights", symbol, rows) for symbol, rows in alpha_insight_rules(record).items()),
        [("regimes", _NO_SESSION, recorded_regimes(record))])
    offset = 0
    for name, group, items in groups:
        # The items came from JSON, so they read back equal.
        data = zlib.compress(json.dumps(items, separators=(",", ":")).encode("utf-8"), 1)
        file.write(data)
        parts[name][group] = [offset, len(data)]
        offset += len(data)
    index = json.dumps({"fingerprint": fingerprint, "parts": parts, "counts": {n: len(record[n]) for n in split},
                        "head": {k: [] if k in split else v for k, v in record.items()}}).encode("utf-8")
    file.write(index + len(index).to_bytes(8, "big"))


def _open(path: Path, fingerprint: str) -> _Copy | None:
    """The kept copy, or None when there is none or it is of other inputs. The caller closes its file."""
    try:
        file = path.open("rb")
    except OSError:
        return None
    try:
        end = file.seek(-8, os.SEEK_END)
        length = int.from_bytes(file.read(8), "big")
        file.seek(end - length)
        index = json.loads(file.read(length))
        if index["fingerprint"] == fingerprint:
            try:
                os.utime(path)  # read just now, so among the last to be deleted
            except OSError:
                pass  # a read-only directory: the copy is as good
            return _Copy(file, index)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # damaged: built again
    file.close()
    return None


def _keep(path: Path, fingerprint: str, record: dict[str, Any]) -> None:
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


def _replace(path: Path, fingerprint: str, record: dict[str, Any]) -> None:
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
    """The whole record, redacted; None when it can't be read."""
    try:
        text = decode_artifact(stored)
        # #860: the same answer as sanitize_artifact(load_artifact(...)), without walking a
        # record redaction would leave as it is.
        return sanitize_json_text(text) if isinstance(text, str) else sanitize_artifact(load_artifact(text))
    except (ValueError, TypeError, RecursionError, ArtifactCodecError):
        return None


def read_session_record(client: Any, run_id: str, use: Callable[[SessionRecord | None], T]) -> T:
    """``use(record)``: the run's record, or None when it has none that can be read.

    ``record`` is good only inside ``use``, which never runs inside the turn to decode. Ask it for
    the sessions and lists needed; :meth:`SessionRecord.whole` puts the whole record in memory.
    """
    path, fingerprint = kept_at("v3_record", client, run_id, _SUFFIX)
    keep = path is not None and fingerprint is not None
    if keep and (copy := _open(path, fingerprint)):
        try:
            return _use(copy, use)
        except _Damaged:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                keep = False  # it can't be replaced either
    stored = _stored(client, run_id)
    if stored is None:
        return use(None)
    if path is None:
        value = _decode(stored)
        return use(None if value is None else SessionRecord(value))

    value = None
    with _decode_turn(path.parent):
        copy = _open(path, fingerprint) if keep else None  # a call before this one may have kept it
        if copy is None:
            value = _decode(stored)
            if keep and isinstance(value, dict):
                _keep(path, fingerprint, value)
                copy = _open(path, fingerprint)
        if copy is not None:
            value = None  # freed before the next call's decode
    if copy is not None:
        return _use(copy, use)
    return use(None if value is None else SessionRecord(value))


def _use(copy: _Copy, use: Callable[[SessionRecord | None], T]) -> T:
    try:
        return use(copy)
    finally:
        copy.close()
