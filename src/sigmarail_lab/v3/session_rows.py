"""A capture's rows by decision date, kept on disk as canonical JSON (issue #1331).

A long, wide run captures millions of rows: as Python objects, several times the memory of the
machine that runs it. :class:`SessionRows` reads like the ``{as_of: rows}`` mapping it stands for
but holds only where each date's text is, and decodes one date at a time. Its text is the
canonical JSON the run package's hashes are over, so writing and hashing copy it unchanged.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator, Mapping
from typing import IO, Any

#: The canonical form every run package hash is over: sorted keys, no whitespace, UTF-8.
CANONICAL = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


class SessionRows(Mapping[str, Any]):
    """``{as_of: rows}`` read from ``file`` one date at a time; read-only.

    A date's rows are a list of rows (``members``) or ``{ticker: row}`` (``others``,
    ``cost_rows``). Several sections may share one file, and closing one closes it. A section whose
    values aren't rows (``bars``, ``actions``) is filled by :meth:`add_values`.
    """

    def __init__(self, file: IO[bytes]):
        self._file = file
        self._spans: dict[str, tuple[int, int]] = {}
        self._common: dict[str, frozenset[str] | None] = {}
        self._known_fields: dict[frozenset[str], frozenset[str]] = {}
        self._last: tuple[str, Any] | None = None
        #: Every ticker with a row on any date.
        self.tickers: set[str] = set()

    @classmethod
    def spool(cls, count: int) -> tuple[SessionRows, ...]:
        """``count`` empty sections sharing one temporary file. The file has no name, so the
        system frees it when it is closed or the process ends, however it ends.

        It goes to ``TMPDIR``. The backtest worker's (``deploy/compose.primary.yml``) is
        ``.sigmarail/lean/docker-tmp`` of the mounted checkout, so the rows use the host's own
        disk, not the container's."""
        file = tempfile.TemporaryFile()
        return tuple(cls(file) for _ in range(count))

    def add(self, as_of: str, rows: Any) -> None:
        """Write one date's rows to the end of the file."""
        self._write(as_of, rows, rows)

    def add_values(self, as_of: str, values: Any) -> None:
        """:meth:`add` for a date's values that aren't rows of fields."""
        self._write(as_of, values, ())

    def _write(self, as_of: str, value: Any, rows: Any) -> None:
        data = CANONICAL.encode(value).encode("utf-8")
        offset = self._file.seek(0, os.SEEK_END)
        self._file.write(data)
        self._file.flush()
        self.place(as_of, offset, len(data), rows)

    def place(self, as_of: str, offset: int, length: int, rows: Any) -> None:
        """Record that the file holds ``rows`` as ``length`` bytes at ``offset``."""
        if as_of in self._spans:
            raise ValueError(f"{as_of} is already captured")
        found = rows.values() if isinstance(rows, dict) else rows
        names = rows if isinstance(rows, dict) else (str(row["ticker"]) for row in rows)
        self.tickers.update(names)
        common: frozenset[str] | None = None
        for row in found:
            if common is None:
                common = frozenset(row)
            elif row.keys() != common:
                common = common.intersection(row)
        # Dates almost always have the same fields: they share one set.
        self._common[as_of] = None if common is None else self._known_fields.setdefault(common, common)
        self._spans[as_of] = (offset, length)

    def lacks(self, as_of: str, fields: frozenset[str]) -> bool:
        """Whether some row of the date has no value stored for one of ``fields``."""
        common = self._common[as_of]
        return common is not None and not fields <= common

    def _text(self, as_of: str) -> str:
        offset, length = self._spans[as_of]
        parts = []
        while length:
            part = os.pread(self._file.fileno(), length, offset)
            if not part:
                raise OSError(f"the captured rows of {as_of} are cut short on disk")
            parts.append(part)
            offset, length = offset + len(part), length - len(part)
        return b"".join(parts).decode("utf-8")

    def pieces(self) -> Iterator[str]:
        """The canonical JSON of the whole mapping, one date at a time."""
        opener = "{"
        for as_of in sorted(self._spans):
            yield opener + CANONICAL.encode(as_of) + ":"
            yield self._text(as_of)
            opener = ","
        yield "}" if self._spans else "{}"

    def close(self) -> None:
        """Free the file. What a full disk refused to write is dropped with it."""
        self._last = None
        try:
            self._file.close()
        except OSError:
            pass

    def __getitem__(self, as_of: str) -> Any:
        # One date is read many times in a row (each held symbol, each fill), so the last is kept.
        last = self._last
        if last is None or last[0] != as_of:
            last = self._last = (as_of, json.loads(self._text(as_of)))
        return last[1]

    def __contains__(self, as_of: object) -> bool:
        return as_of in self._spans

    def __iter__(self) -> Iterator[str]:
        return iter(self._spans)

    def __len__(self) -> int:
        return len(self._spans)


def close_sessions(capture: Mapping[str, Any]) -> None:
    """Free the files behind a capture's rows. An ordinary capture has none."""
    for value in capture.values():
        if isinstance(value, SessionRows):
            value.close()


__all__ = ["CANONICAL", "SessionRows", "close_sessions"]
