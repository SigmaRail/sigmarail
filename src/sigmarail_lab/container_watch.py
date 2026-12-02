"""How a LEAN container ended: its exit code and whether it was killed for memory (#197).

The LEAN CLI removes its container when the run ends, so ``docker inspect`` afterwards finds
nothing. :class:`ContainerWatch` listens to Docker's events for the container while it runs
and keeps its ``oom`` event and the ``die`` event's exit code. Docker raises ``oom`` when the
kernel kills a process of the container for memory, the same fact as ``.State.OOMKilled``.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ContainerExit:
    """What Docker said about a container's end. ``observed`` is False when it said nothing."""

    observed: bool
    oom_killed: bool = False
    exit_code: int | None = None

    def as_record(self) -> dict[str, Any] | None:
        if not self.observed:
            return None
        return {"oom_killed": self.oom_killed, "exit_code": self.exit_code}


class ContainerWatch:
    """Record the ``oom`` and ``die`` events of the container named ``name``.

    Start it before the container is created; call :meth:`result` after the run ends.
    Watching never fails the run: any Docker error leaves the result unobserved.
    """

    def __init__(self, name: str, client: Any | None = None):
        self.name = name
        self._client = client
        self._own_client = client is None
        self._stream: Any = None
        self._thread: threading.Thread | None = None
        self._died = threading.Event()
        self._oom = False
        self._exit_code: int | None = None
        self._seen = False

    def start(self) -> ContainerWatch:
        try:
            if self._client is None:
                import docker

                self._client = docker.from_env()
            self._stream = self._client.events(
                decode=True, since=int(time.time()) - 1,
                filters={"type": "container", "container": self.name, "event": ["oom", "die"]},
            )
        except Exception:
            logger.warning("Could not watch Docker events for %s", self.name, exc_info=True)
            return self
        self._thread = threading.Thread(target=self._read, name=f"watch-{self.name}", daemon=True)
        self._thread.start()
        return self

    def _read(self) -> None:
        try:
            for event in self._stream:
                action = str(event.get("Action") or event.get("status") or "")
                if action == "oom":
                    self._oom = True
                    self._seen = True
                elif action == "die":
                    code = (event.get("Actor") or {}).get("Attributes", {}).get("exitCode")
                    try:
                        self._exit_code = int(code) if code is not None else None
                    except ValueError:
                        self._exit_code = None
                    self._seen = True
                    self._died.set()
                    return
        except Exception:
            # Closing the stream from result() ends the loop with an error; that is expected.
            pass

    def result(self, timeout: float = 5.0) -> ContainerExit:
        """Stop watching and say how the container ended."""
        if self._thread is not None:
            self._died.wait(timeout)
        if self._stream is not None:
            try:
                self._stream.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if not self._seen:
            self._inspect()
        if self._own_client and self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
        return ContainerExit(observed=self._seen, oom_killed=self._oom, exit_code=self._exit_code)

    def _inspect(self) -> None:
        """Fallback when no event arrived: the container may still exist."""
        if self._client is None:
            return
        try:
            state = self._client.containers.get(self.name).attrs.get("State") or {}
        except Exception:
            return
        if state.get("Status") in {"exited", "dead"}:
            self._seen = True
            self._oom = bool(state.get("OOMKilled"))
            code = state.get("ExitCode")
            self._exit_code = int(code) if isinstance(code, int) else None


__all__ = ["ContainerExit", "ContainerWatch"]
