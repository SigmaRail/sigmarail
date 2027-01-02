"""A backtest's requests for stocks its Universe doesn't list that day (ADR 0159 rule 8).

A run's capture files hold the stocks the Universe query lists. For one the run holds, has ordered
or has a live signal for, the engine asks the worker, through files in the run's ``capture`` folder:

* ``request-0001.json``, the engine's: ``{"request": 1, "date": D, "tickers": [...]}``. It names
  no later date: how far past D the answer goes is the worker's choice;
* ``request-0001/<date>.json``, the worker's: D and the sessions after it, each a capture file
  whose ``members`` are empty and whose ``others``, ``bars``, ``actions``, ``next_splits`` and
  ``cost_rows`` are those of the tickers asked for;
* the files' lines at the end of ``index.jsonl``: ``{"date", "request", "sha256"}``;
* ``request-0001.answer.json``, written last: ``{"request": 1, "sha256": H}``, with the hash of
  the whole index up to there;
* ``failed.json``, ``{"request", "reason"}``, instead of an answer the worker can't give.

The engine opens only the files of the date it is deciding. An answer that is missing, late or
not what the index says stops the run: it is never an unknown value.

Standard library only: the engine and the worker (``sigmarail.v3_run_answers``) both use it.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from sigmarail_lab.v3.durable_files import replace_file

INDEX = "index.jsonl"
FAILED = "failed.json"
#: How long a run waits for one answer.
WAIT_SECONDS = 120.0
POLL_SECONDS = 0.02


class CaptureFileError(ValueError):
    """A capture file that is missing, late, failed or changed. The message starts with the file."""


def request_name(number: int) -> str:
    return f"request-{number:04d}"


def file_hash(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


class RunRequests:
    """The engine's side: one run's requests, in order."""

    def __init__(self, folder: Path, index: bytes, *, wait_seconds: float = WAIT_SECONDS,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> None:
        self._folder, self._index = Path(folder), index
        self._wait, self._clock, self._sleep = wait_seconds, clock, sleep
        #: Each request's tickers, and each date's answers: ``{date: {request: sha256}}``.
        self._tickers: list[frozenset[str]] = []
        self._answers: dict[str, dict[int, str]] = {}

    def files(self, as_of: str, needed: Iterable[str]) -> list[tuple[str, bytes, str, frozenset[str]]]:
        """``(name, bytes, sha256, tickers)`` of each answer that holds a needed ticker on
        ``as_of``, asking first for the tickers no earlier answer holds on it."""
        needed = frozenset(needed)
        answers = self._answers.setdefault(as_of, {})
        missing = needed.difference(*(self._tickers[number - 1] for number in answers))
        if missing:
            self._ask(as_of, missing)
        found = []
        for number, sha256 in answers.items():
            tickers = self._tickers[number - 1]
            if tickers & needed:
                name = f"{request_name(number)}/{as_of}.json"
                found.append((f"capture/{name}", self._read(name), sha256, tickers))
        return found

    def _ask(self, as_of: str, tickers: frozenset[str]) -> None:
        self._tickers.append(tickers)
        number = len(self._tickers)
        request = {"request": number, "date": as_of, "tickers": sorted(tickers)}
        replace_file(self._folder / f"{request_name(number)}.json", json.dumps(request).encode("ascii"))
        marker = self._await(number)
        index = self._read(INDEX)
        if marker.get("request") != number or file_hash(index) != marker.get("sha256"):
            raise CaptureFileError(f"capture/{INDEX} is not the index request {number} was answered with")
        if not index.startswith(self._index):
            raise CaptureFileError(f"capture/{INDEX} no longer starts with the lines it had before request {number}")
        for entry in map(json.loads, index[len(self._index):].splitlines()):
            if entry.get("request") != number:
                raise CaptureFileError(f"capture/{INDEX} has a line that isn't of request {number}")
            self._answers.setdefault(entry["date"], {})[number] = entry["sha256"]
        self._index = index
        if number not in self._answers[as_of]:
            raise CaptureFileError(f"capture/{INDEX} has no line for {as_of} from request {number}")

    def _await(self, number: int) -> dict[str, Any]:
        answer, failed = self._folder / f"{request_name(number)}.answer.json", self._folder / FAILED
        deadline = self._clock() + self._wait
        while True:
            if failed.exists():
                reason = json.loads(failed.read_bytes()).get("reason")
                raise CaptureFileError(f"capture/{FAILED} says request {number} could not be answered: {reason}")
            if answer.exists():
                return json.loads(answer.read_bytes())
            if self._clock() >= deadline:
                raise CaptureFileError(f"capture/{answer.name} did not come within {self._wait:g} seconds")
            self._sleep(POLL_SECONDS)

    def _read(self, name: str) -> bytes:
        try:
            return (self._folder / name).read_bytes()
        except OSError as exc:
            raise CaptureFileError(f"capture/{name} can't be read: {exc}") from exc


__all__ = ["FAILED", "INDEX", "WAIT_SECONDS", "CaptureFileError", "RunRequests", "file_hash", "request_name"]
