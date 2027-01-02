"""The file of a run's session record: written as the run goes, and read one session at a time (#1669).

Pure Python: the LEAN harness writes the file, and the backend and the worker read it. ADR 0061 rule 1
says what the record holds; this module only says how it is stored. The file is one JSON object, so it
is also what ``strategy_run_artifacts`` stores and what a reader keeps on disk::

    {"kind":"sigmarail.session_record","version":1,"encoding":"zlib+base64","parts":[
    "<part>",
    "<part>"],"index":"<part>","index_at":"<where the index starts, 15 digits>"}

- **A part** is JSON, compressed and in base64. It holds the items of one of the record's long lists
  (:data:`LISTS`) that name one session. A slot record is two parts: its Universe and Alpha traces,
  which are nine tenths of the record, and the rest of it, so a reader of one doesn't decode the other.
- **The index** lists, for each list, its parts in order with their session, number of items and place.
  It also holds the head (every other key of the record), the risk switch by session, the places of the
  Alpha insight rows (parts of about 5,000 rows, each its session, symbol, rule and setup) and the size
  of the whole record as plain JSON.
- **The index is written last**, and the file has its own name only after that. A run that was killed
  leaves ``<name>.partial``, which isn't JSON and has no index, so it can't be read as a finished record.
- **A key added before the closing brace** belongs to the record (the worker adds
  ``capture_index_sha256`` to a finished run, ADR 0159 rule 5).
"""

from __future__ import annotations

import base64
import copy
import io
import json
import re
import zlib
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from itertools import groupby
from pathlib import Path
from typing import Any, BinaryIO

FILE_KIND = "sigmarail.session_record"
PREFIX = '{"kind":"' + FILE_KIND + '"'
#: The record's long lists, and the key that names each item's session. The rest of it is the head.
LISTS = {"slot_records": "session", "decisions": "session", "sessions": "session",
         "corporate_actions": "session", "orders": "submitted_for"}
#: The lists whose sessions are the run's sessions.
NAMES_SESSIONS = ("decisions", "sessions", "slot_records")
#: The keys of a slot record kept in a part of their own.
TRACES = ("alpha", "universe")
#: The items that name no session. No item's session is empty.
NO_SESSION = ""

_START = PREFIX + ',"version":1,"encoding":"zlib+base64","parts":['
_TAIL = re.compile(rb'"index_at":"(\d{15})"')
#: The tail holds the index's place and the keys added after it, all short.
_TAIL_BYTES = 4096
#: The Alpha insight rows one part holds, about, so that one trade's reader opens few parts.
_INSIGHTS_PER_PART = 5_000


class NotARecordFile(ValueError):
    """Not a finished record file: another artifact, one cut short, or a damaged one."""


def is_record_file(text: Any) -> bool:
    return isinstance(text, str) and text.startswith(PREFIX)


def _json(value: Any, sort_keys: bool = False) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=sort_keys)


def _packed(text: str) -> bytes:
    return base64.b64encode(zlib.compress(text.encode("utf-8"), 6))


def session_insights(record: Any) -> list[tuple[str, str, Any]]:
    """Each symbol's Alpha insight in one slot record's trace: (symbol, rule id, setup).

    Since ADR 0040 one rule sets a symbol's insight per decision; before it the last matching
    rule's insight was kept, so the last insight effect in rule order is the one that stood.
    """
    found = []
    entries = record.get("alpha") if isinstance(record, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        winner = None
        for rule in entry.get("rules") or []:
            if not isinstance(rule, dict) or rule.get("status") != "matched":
                continue
            for effect in rule.get("effects") or []:
                if isinstance(effect, dict) and effect.get("kind") == "insight":
                    winner = (str(entry.get("symbol") or ""), str(rule.get("id") or ""), effect.get("setup"))
        if winner is not None and winner[1]:
            found.append(winner)
    return found


def slot_part(record: Any, keys: Collection[str]) -> Any:
    """Only these keys of a slot record."""
    return {k: v for k, v in record.items() if k in keys} if isinstance(record, dict) else record


def _session_of(item: Any, key: str) -> str:
    return str(item[key]) if isinstance(item, dict) and item.get(key) else NO_SESSION


class RecordWriter:
    """Writes the file part by part, keeping in memory only each part's place.

    ``target`` is the record's path, or an open file the caller names itself. ``sort_keys`` writes every
    object's keys in order, as the harness always has; without it they stay as they come.
    """

    def __init__(self, target: Path | BinaryIO, *, sort_keys: bool = False) -> None:
        self._path = target if isinstance(target, Path) else None
        self._file = None if isinstance(target, Path) else target
        self._sort = sort_keys
        self._end = 0
        self._finished = False
        self._insights: list[list[Any]] = []
        self._index: dict[str, Any] = {"lists": {}, "insights": [], "regimes": {}, "json_bytes": 0}

    @property
    def bytes(self) -> int:
        """The size of the file so far."""
        return self._end

    def count(self, name: str) -> int:
        """How many items of a list are written."""
        return sum(run[1] for run in self._index["lists"].get(name, ()))

    def _partial(self) -> Path:
        return self._path.with_name(self._path.name + ".partial")

    def _part(self, text: str) -> list[int]:
        """Write one part after the others. Returns its place: where it starts, and its length."""
        if self._file is None:
            self._path.unlink(missing_ok=True)  # an earlier run's: this one isn't finished
            self._file = self._partial().open("w+b")
        if self._finished and self._path is not None:
            self._path.replace(self._partial())  # more to add after all: not finished until the next index
        self._finished = False
        if self._end == 0:
            self._file.write(_START.encode("ascii"))
            self._end = len(_START)
        data = _packed(text)
        before = b'\n"' if self._end == len(_START) else b',\n"'
        self._file.seek(self._end)
        self._file.write(before + data + b'"')
        place = [self._end + len(before), len(data)]
        self._end = sum(place) + 1
        return place

    def add(self, name: str, items: Iterable[Any]) -> None:
        """Write the next items of one of the record's lists, in the list's order."""
        runs = self._index["lists"].setdefault(name, [])
        for session, grouped in groupby(items, key=lambda item: _session_of(item, LISTS[name])):
            group = list(grouped)
            places, size = self._slot_parts(session, group) if name == "slot_records" else self._list_part(group)
            # The items without the list's brackets, and the comma before the next ones.
            self._index["json_bytes"] += size - 2 + (1 if runs else 0)
            runs.append([session, len(group), *places])

    def _list_part(self, items: list[Any]) -> tuple[list[int], int]:
        text = _json(items, self._sort)
        return self._part(text), len(text)

    def _slot_parts(self, session: str, records: list[Any]) -> tuple[list[int], int]:
        """A session's slot records, their traces apart. Returns the places and the size as one JSON list."""
        records = [record if isinstance(record, dict) else {None: record} for record in records]
        # A trace's own place in its record holds null, so the keys come back in their order.
        rest = [record[None] if None in record else {k: None if k in TRACES else v for k, v in record.items()}
                for record in records]
        traces = [{k: record[k] for k in TRACES if k in record} for record in records]
        places, size = self._list_part(rest)
        if any(traces):
            more, traces_size = self._list_part(traces)
            places += more
            size += traces_size - len(_json([dict.fromkeys(trace) for trace in traces]))
        for record in records:
            self._insights += ([session, *row] for row in session_insights(record))
            regime = record.get("regime")
            if session and isinstance(regime, dict) and isinstance(regime.get("on"), bool):
                self._index["regimes"][session] = regime["on"]
        if len(self._insights) >= _INSIGHTS_PER_PART:
            self._write_insights()
        return places, size

    def _write_insights(self) -> None:
        if self._insights:
            self._index["insights"].append(self._part(_json(self._insights)))
            self._insights = []

    def finish(self, head: Mapping[str, Any], rest: Mapping[str, Iterable[Any]] | None = None) -> None:
        """Write what is left of each list, the head and the index, and give the file its name.

        Called again, as when a run fails after its record was written, it writes ``rest`` and the
        index again over the ones before.
        """
        kept = copy.deepcopy(self._index), list(self._insights), self._end
        try:
            for name, items in (rest or {}).items():
                self.add(name, items)
            self._write_insights()
            text = _json({**head, **{name: [] for name in self._index["lists"]}}, self._sort)
            self._index["head"] = self._part(text)
            self._index["json_bytes"] += len(text)
            opening = b'],"index":"'
            self._file.seek(self._end)
            self._file.write(opening + _packed(_json(self._index))
                             + b'","index_at":"%015d"}' % (self._end + len(opening)))
            self._file.truncate()
            self._file.flush()
            if self._path is not None:
                self._partial().replace(self._path)
            self._finished = True
        finally:
            self._index, self._insights, self._end = kept[0], kept[1], kept[2] or min(self._end, len(_START))


def write_record(file: BinaryIO, record: Mapping[str, Any]) -> None:
    """Write a whole record, as one stored before this form, to an open file."""
    lists = {name: record[name] for name in LISTS if isinstance(record.get(name), list)}
    RecordWriter(file).finish({k: [] if k in lists else v for k, v in record.items()}, lists)


class RecordFile:
    """A finished record, read from its file (or the bytes of it) a part at a time.

    ``clean`` turns a part's JSON text into its value; readers that answer people pass the redaction.
    """

    def __init__(self, file: BinaryIO, clean: Callable[[str], Any] = json.loads) -> None:
        self._file, self._clean = file, clean
        try:
            file.seek(0)
            if file.read(len(PREFIX)) != PREFIX.encode("ascii"):
                raise NotARecordFile("not a session record file")
            size = file.seek(0, io.SEEK_END)
            start = max(0, size - _TAIL_BYTES)
            file.seek(start)
            tail = file.read()
            found = None
            for found in _TAIL.finditer(tail):
                pass
            if found is None:
                raise NotARecordFile("the session record has no index, so it was cut short")
            at = int(found[1])
            added = tail[found.end():].decode("utf-8")
            #: The keys added after the index.
            self.added: dict[str, Any] = json.loads("{" + added.removeprefix(","))
            length = start + found.start() - len(b'",') - at
            index = json.loads(self._text(at, length))
            self._head_at, self._lists = index["head"], index["lists"]
            self._insights, self._regimes = index["insights"], index["regimes"]
            self._json_bytes = index["json_bytes"]
            self._head: dict[str, Any] | None = None
        except (OSError, ValueError, KeyError, TypeError) as error:
            if isinstance(error, NotARecordFile):
                raise
            raise NotARecordFile(f"the session record's index can't be read ({type(error).__name__})") from error

    @classmethod
    def of_text(cls, text: str, clean: Callable[[str], Any] = json.loads) -> RecordFile:
        """The record in a stored artifact's text."""
        return cls(io.BytesIO(text.encode("utf-8")), clean)

    def close(self) -> None:
        self._file.close()

    def _text(self, offset: int, length: int) -> str:
        try:
            if length < 0:
                raise ValueError("a part outside the file")
            self._file.seek(offset)
            return zlib.decompress(base64.b64decode(self._file.read(length), validate=True)).decode("utf-8")
        except (OSError, ValueError, zlib.error) as error:
            raise NotARecordFile(f"a part of the session record can't be read ({type(error).__name__})") from error

    def _load(self, offset: int, length: int) -> Any:
        text = self._text(offset, length)
        try:
            return self._clean(text)
        except ValueError as error:
            raise NotARecordFile("a part of the session record isn't JSON") from error

    def head(self) -> dict[str, Any]:
        """Every key of the record, its long lists empty."""
        if self._head is None:
            self._head = {**self._load(*self._head_at), **self._clean(_json(self.added))}
        return dict(self._head)

    def json_bytes(self) -> int:
        """The size of the whole record as one compact JSON text."""
        return self._json_bytes + (len(_json(self.added)) - 1 if self.added else 0)

    def days(self, *names: str) -> list[str]:
        """Every session the record names, or only those these lists of it name."""
        return sorted({run[0] for name in names or NAMES_SESSIONS for run in self._lists.get(name, ())} - {NO_SESSION})

    def count(self, name: str) -> int:
        """How many items one of the record's lists has."""
        if name not in self._lists:
            return len(self.head().get(name) or [])
        return sum(run[1] for run in self._lists[name])

    def items(self, name: str, sessions: Iterable[str] | None = None,
              slot_keys: Collection[str] | None = None) -> Iterator[Any]:
        """A list's items in order, for ``sessions`` when given, decoding one part at a time.

        ``slot_keys`` leaves only those keys of each slot record; without a trace among them, none is decoded.
        """
        wanted = None if sessions is None else set(sessions) - {NO_SESSION}
        only = slot_keys if name == "slot_records" else None
        for session, _, *places in self._lists.get(name, ()):
            if wanted is not None and session not in wanted:
                continue
            items = self._load(*places[:2])
            if len(places) > 2 and (only is None or set(TRACES) & set(only)):
                items = [{**item, **trace} if trace else item for item, trace in zip(items, self._load(*places[2:]))]
            yield from items if only is None else (slot_part(item, only) for item in items)

    def part(self, names: Iterable[str], sessions: Iterable[str] | None = None,
             slot_keys: Collection[str] | None = None) -> dict[str, Any]:
        """The record with only these long lists filled, and only for ``sessions`` when given.

        ``slot_keys`` leaves only those keys of each slot record."""
        out, wanted = self.head(), None if sessions is None else set(sessions)
        for name in set(names) & set(self._lists):
            out[name] = list(self.items(name, wanted, slot_keys))
        return out

    def whole(self) -> dict[str, Any]:
        """The whole record, in memory."""
        return self.part(LISTS)

    def insight_rules(self) -> dict[str, list[tuple[str, str, Any]]]:
        """Per symbol, each session's Alpha insight: (session, rule id, setup), by session."""
        found: dict[str, list[tuple[str, str, Any]]] = {}
        for place in self._insights:
            for session, symbol, rule, setup in self._load(*place):
                found.setdefault(symbol, []).append((session, rule, setup))
        for rows in found.values():
            rows.sort(key=lambda row: row[0])
        return found

    def insights(self, symbol: str) -> list[tuple[str, str, Any]]:
        """One symbol's rows of :meth:`insight_rules`."""
        return self.insight_rules().get(symbol, [])

    def regimes(self) -> dict[str, bool]:
        """Whether the risk switch was on, for each session whose decision recorded it (ADR 0147 rule 8).

        As recorded, never worked out again. A session that recorded none isn't in it: unknown, not off.
        """
        return dict(self._regimes)
