"""Read a canonical run package without holding its captured rows in memory (issue #1331).

``run_package.write_run_package`` writes canonical JSON, the very text the hashes are over. So
one pass over the file can check the hashes on its bytes, decode one date's rows at a time and
note where each date's text is; the rows themselves stay in the file, as
:class:`~sigmarail_lab.v3.session_rows.SessionRows`.
"""

from __future__ import annotations

import codecs
import hashlib
import json
from collections.abc import Iterator
from typing import IO, Any

from .session_rows import SessionRows

#: Bytes read at a time, when no larger value is expected.
CHUNK = 65_536
#: No name, number or string in a package is this long. A decoding error further than this from
#: the end of the text read so far is an error in the file, not a value still to be read.
_LONGEST_TOKEN = 1_048_576
_PER_DATE = ("members", "others", "cost_rows")


class NotCanonical(Exception):
    """The file isn't laid out as canonical JSON: spaces, or keys out of order."""


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"{name} is not a JSON number")


_DECODER = json.JSONDecoder(parse_constant=_refuse_constant)


class _Reader:
    """A cursor over the file's text. Every character it passes goes to ``digests``."""

    def __init__(self, file: IO[bytes]):
        self._file = file
        self._utf8 = codecs.getincrementaldecoder("utf-8")()
        self._text = ""
        self._at = 0
        self._ended = False
        self.offset = 0  # bytes passed
        self.digests: tuple[Any, ...] = ()

    def _read(self, size: int) -> bool:
        """Read about ``size`` more bytes; whether there were any."""
        if self._ended:
            return False
        data = self._file.read(size)
        self._ended = not data
        self._text = self._text[self._at:] + self._utf8.decode(data, final=self._ended)
        self._at = 0
        return not self._ended

    def _pass(self, end: int) -> None:
        data = self._text[self._at:end].encode("utf-8")
        for digest in self.digests:
            digest.update(data)
        self.offset += len(data)
        self._at = end

    def ended(self) -> bool:
        while self._at == len(self._text):
            if not self._read(CHUNK):
                return True
        return False

    def peek(self) -> str:
        if self.ended():
            raise json.JSONDecodeError("the file is cut short", self._text, self._at)
        return self._text[self._at]

    def take(self, char: str) -> None:
        if self.peek() != char:
            raise NotCanonical
        self._pass(self._at + 1)

    def value(self, expected: int = 0) -> Any:
        """The next value; ``expected`` is about how many characters it has, when known."""
        if self.peek().isspace():
            raise NotCanonical
        size = max(CHUNK, expected)
        while len(self._text) - self._at < expected and self._read(size):
            pass
        while True:
            try:
                value, end = _DECODER.raw_decode(self._text, self._at)
            except json.JSONDecodeError as exc:
                if self._ended or exc.pos < len(self._text) - _LONGEST_TOKEN:
                    raise
                self._read(size)
                size *= 2
                continue
            # A number that ends where the text read so far ends may have more digits.
            if end < len(self._text) or self._ended:
                self._pass(end)
                return value
            self._read(CHUNK)

    def names(self) -> Iterator[str]:
        """The names of the object that starts here; read each one's value before the next."""
        self.take("{")
        if self.peek() == "}":
            self.take("}")
            return
        last = None
        while True:
            if self.peek() != '"':
                raise NotCanonical
            name = self.value()
            if last is not None and name <= last:
                raise NotCanonical
            self.take(":")
            yield name
            last = name
            if self.peek() != ",":
                self.take("}")
                return
            self.take(",")

    def sessions(self, file: IO[bytes]) -> SessionRows | dict[str, Any]:
        """``{as_of: rows}``, left in ``file``."""
        found = SessionRows(file)
        length = 0
        for as_of in self.names():
            start = self.offset
            rows = self.value(length + length // 8)
            each = rows.values() if isinstance(rows, dict) else rows if isinstance(rows, list) else [None]
            if not all(isinstance(row, dict) for row in each) or (
                    isinstance(rows, list) and not all("ticker" in row for row in rows)):
                raise NotCanonical  # not rows: read as before, for the capture's own check to refuse
            length = self.offset - start
            found.place(as_of, start, length, rows)
        return found if len(found) else {}


def read_canonical_package(file: IO[bytes]) -> tuple[dict[str, Any], tuple[Any, Any]]:
    """The package document, and the sha256 states over ``capture`` and over ``{"capture":`` + it.

    ``file`` is open at its start; the document's captured rows are read from it later, so it
    stays open as long as they are used. Raises :class:`NotCanonical` when the file is laid out
    another way, and ``ValueError`` when it isn't JSON.
    """
    reader = _Reader(file)
    digests = (hashlib.sha256(), hashlib.sha256(b'{"capture":'))
    document: dict[str, Any] = {}
    for name in reader.names():
        if not document:
            # ``capture`` sorts first in a package.
            if name != "capture" or reader.peek() != "{":
                raise NotCanonical
            reader.digests = digests
            document["capture"] = capture = {}
            for part in reader.names():
                per_date = part in _PER_DATE and reader.peek() == "{"
                capture[part] = reader.sessions(file) if per_date else reader.value()
            reader.digests = ()
        else:
            document[name] = reader.value()
    if not document or not reader.ended():
        raise NotCanonical
    return document, digests


__all__ = ["NotCanonical", "read_canonical_package"]
