"""One run's session record, decoded once and then read a few sessions at a time (#1594).

A run's record (``v3_sessions``) is one JSON text of up to 200 MB. Decoding it took nearly all of a
run facts call's time and memory, and every view of a run did it again. :func:`read_session_record`
decodes it once and keeps a copy split by session, so later readers decode only what they use.

The copy follows :mod:`.report_cache`'s rule: same directory, same fingerprint of the run's rows and
of the code, so a replaced or removed run is never answered from an old copy. The stored artifact
stays the only source: a missing, stale or damaged copy is built again, and with no directory set
nothing is kept and every call decodes.

- **Shared by every worker process:** the copies on disk, and the turn to build one
  (:func:`.report_cache.building`). Calls that arrive together for a run wait for one build.
- **Not shared:** anything in memory. Each call decodes its own sessions and keeps none of them.
- **Bounds:** one whole stored record is decoded at a time across the workers (see ``building`` for
  the one exception), and the copies take at most :data:`COPIES_MAX_BYTES` of disk, the least
  recently read going first.
"""

from __future__ import annotations

import json
import os
import tempfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from itertools import chain
from pathlib import Path
from typing import Any, BinaryIO, TypeVar

from ..artifact_codec import ArtifactCodecError, decode as decode_artifact, loads as load_artifact
from .artifact_redaction import sanitize_artifact, sanitize_json_text
from .report_cache import building, kept_at

T = TypeVar("T")

#: Most disk all runs' copies take together. The largest record is 200 MB of JSON, so one always fits.
COPIES_MAX_BYTES = 1024**3
_SUFFIX = ".record"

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


class _Damaged(Exception):
    """A copy that can't be read back, so the record is decoded again."""


class _Copy(SessionRecord):
    """A record's copy on disk: compressed parts, then an index of them, then the index's length."""

    def __init__(self, file: BinaryIO, index: dict[str, Any]) -> None:
        self._file = file
        self._head, self._parts, self._counts = index["head"], index["parts"], index["counts"]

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


def _write(file: BinaryIO, fingerprint: str, record: dict[str, Any]) -> None:
    """Write the copy a part at a time, so writing it adds little to the memory decoding took."""
    split = {name: key for name, key in _LISTS.items() if isinstance(record.get(name), list)}
    parts: dict[str, dict[str, list[int]]] = {name: {} for name in (*split, "insights")}
    groups: Iterator[tuple[str, str, Any]] = chain(
        ((name, day, items) for name, key in split.items() for day, items in _by_session(record[name], key).items()),
        (("insights", symbol, rows) for symbol, rows in alpha_insight_rules(record).items()))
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
            os.utime(path)  # read just now, so among the last to be deleted
            return _Copy(file, index)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # damaged: built again
    file.close()
    return None


def _keep(path: Path, fingerprint: str, record: dict[str, Any]) -> None:
    """Replace the run's copy, then delete the least recently read copies past the bound."""
    try:
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=_SUFFIX)
        try:
            with os.fdopen(handle, "wb") as file:
                _write(file, fingerprint, record)
            os.replace(temporary, path)  # atomic: a reader has the old copy open or opens this one
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        # Files a killed worker left half written match too, so they count and go in their turn.
        files = sorted(((f.stat(), f) for f in path.parent.glob("*" + _SUFFIX)),
                       key=lambda pair: pair[0].st_mtime_ns, reverse=True)
        total = 0
        for stat, file in files:
            total += stat.st_size
            if total > COPIES_MAX_BYTES:
                file.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001 - a copy that can't be written is simply not kept
        pass


def _decode(client: Any, run_id: str) -> Any:
    """The run's whole record from its stored artifact, redacted; None without one that reads."""
    rows = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        " WHERE run_id = %(run_id)s AND artifact_type = 'v3_sessions' LIMIT 1",
        parameters={"run_id": run_id},
    )
    if not rows.result_rows:
        return None
    try:
        text = decode_artifact(rows.result_rows[0][0])
        # #860: the same answer as sanitize_artifact(load_artifact(...)), without walking a
        # record redaction would leave as it is.
        return sanitize_json_text(text) if isinstance(text, str) else sanitize_artifact(load_artifact(text))
    except (ValueError, TypeError, RecursionError, ArtifactCodecError):
        return None


def read_session_record(client: Any, run_id: str, use: Callable[[SessionRecord | None], T]) -> T:
    """``use(record)``: the run's record, or None when it has none that can be read.

    ``record`` is good only inside ``use``. Ask it for the sessions and lists needed;
    :meth:`SessionRecord.whole` puts the whole record in memory.
    """
    path, fingerprint = kept_at("v3_record", client, run_id, _SUFFIX)
    if path is None or fingerprint is None:
        value = _decode(client, run_id)
        return use(None if value is None else SessionRecord(value))

    def from_copy() -> tuple[bool, Any]:
        copy = _open(path, fingerprint)
        if copy is None:
            return False, None
        try:
            return True, use(copy)
        except _Damaged:
            return False, None
        finally:
            copy._file.close()

    found, answer = from_copy()
    if found:
        return answer
    with building(path.parent):
        found, answer = from_copy()  # a call that held the turn before this one may have built it
        if found:
            return answer
        value = _decode(client, run_id)
        if isinstance(value, dict):
            _keep(path, fingerprint, value)
        return use(None if value is None else SessionRecord(value))
