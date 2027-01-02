"""Where a backtest's Python time goes, by stage, for one line in the run's log (#1669).

A stage's seconds are its own: while a stage runs inside another, the outer one is not counted.
So the stages add up to the time spent in the harness, and the rest of the simulation is LEAN's.
"""

from __future__ import annotations

import functools
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

#: The log line's start, which a reader of the log looks for.
LOG_PREFIX = "SigmaRail v3 timing: "


class StageTimer:
    """Seconds and calls by stage, and the wall-clock time of named moments."""

    def __init__(self, clock: Callable[[], float] = time.perf_counter, wall: Callable[[], float] = time.time):
        self._clock, self._wall = clock, wall
        self._open: list[str] = []
        self._since = 0.0
        self._seconds: dict[str, float] = {}
        self._calls: dict[str, int] = {}
        self._marks: dict[str, float] = {}

    def _charge(self) -> None:
        now = self._clock()
        if self._open:
            stage = self._open[-1]
            self._seconds[stage] = self._seconds.get(stage, 0.0) + now - self._since
        self._since = now

    def enter(self, stage: str) -> None:
        self._charge()
        self._open.append(stage)
        self._calls[stage] = self._calls.get(stage, 0) + 1

    def leave(self) -> None:
        self._charge()
        self._open.pop()

    @contextmanager
    def stage(self, stage: str) -> Iterator[None]:
        self.enter(stage)
        try:
            yield
        finally:
            self.leave()

    def mark(self, moment: str, *, first: bool = False) -> None:
        """Note the time of ``moment``: the latest, or with ``first`` the first one."""
        if not (first and moment in self._marks):
            self._marks[moment] = self._wall()

    def line(self) -> str:
        """The log line: JSON with Unix times under ``marks``."""
        return LOG_PREFIX + json.dumps({
            "seconds": {k: round(v, 3) for k, v in self._seconds.items()},
            "calls": self._calls,
            "marks": {k: round(v, 3) for k, v in self._marks.items()},
        }, separators=(",", ":"))


def timed(stage: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Time a method as ``stage`` when its object has a ``_timer``; otherwise just call it."""
    def decorate(method: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(method)
        def call(self, *args: Any, **kwargs: Any) -> Any:
            timer = getattr(self, "_timer", None)
            if timer is None:
                return method(self, *args, **kwargs)
            with timer.stage(stage):
                return method(self, *args, **kwargs)
        return call
    return decorate
