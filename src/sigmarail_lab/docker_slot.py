"""One Docker slot shared by live LEAN backtests and the LEAN and end-to-end test runs (#197).

This Mac's Docker runs the live stack, the workstation CI runner and local test runs in one
memory budget. A live backtest killed for memory loses the run, so a live LEAN container and
a LEAN or end-to-end test run must not overlap.

The slot is a Docker network named :data:`SLOT_NETWORK`. Creating a network whose name exists
fails, so ``docker network create`` is an atomic test-and-set that the host's scripts and the
backtest worker's container both see. Its labels say who holds it and until when:

- ``org.sigmarail.slot.holder``: ``live`` (a backtest) or ``test`` (a test run);
- ``org.sigmarail.slot.owner``: which job or run, without spaces, so only the owner releases it;
- ``org.sigmarail.slot.expires``: Unix seconds after which a waiter may remove it, so a
  crashed holder can't block the slot for ever.

``scripts/docker-slot.sh`` implements the same protocol for the test scripts and CI.

The worker also waits while any test container (label ``org.sigmarail.purpose=test``) runs,
since those hold memory whether or not their run took the slot.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

SLOT_NETWORK = "sigmarail-lean-slot"
LABEL_HOLDER = "org.sigmarail.slot.holder"
LABEL_OWNER = "org.sigmarail.slot.owner"
LABEL_EXPIRES = "org.sigmarail.slot.expires"
TEST_LABEL = "org.sigmarail.purpose=test"
#: Longest a live backtest may hold the slot before a waiter treats it as abandoned.
LIVE_HOLD_SECONDS = 6 * 3600
POLL_SECONDS = 15


class SlotBusy(RuntimeError):
    """The slot stayed busy for the whole wait."""


class SlotWaitCancelled(RuntimeError):
    """The caller stopped waiting (for example, its job was cancelled)."""


@dataclass(frozen=True)
class Holder:
    holder: str
    owner: str
    expires: int

    def describe(self) -> str:
        return f"{self.holder} {self.owner}"


def _client(client: Any | None) -> Any:
    if client is not None:
        return client
    import docker

    return docker.from_env()


def current_holder(client: Any) -> Holder | None:
    """Who holds the slot, or None when it is free."""
    from docker.errors import NotFound

    try:
        network = client.networks.get(SLOT_NETWORK)
    except NotFound:
        return None
    labels = network.attrs.get("Labels") or {}
    try:
        expires = int(labels.get(LABEL_EXPIRES) or 0)
    except ValueError:
        expires = 0
    return Holder(labels.get(LABEL_HOLDER) or "unknown", labels.get(LABEL_OWNER) or "unknown", expires)


def running_test_containers(client: Any) -> list[str]:
    """Names of running test containers (AGENTS.md, test containers)."""
    return sorted(c.name for c in client.containers.list(filters={"label": TEST_LABEL}))


def try_acquire(client: Any, owner: str, *, holder: str = "live", hold_seconds: int = LIVE_HOLD_SECONDS,
                now: Callable[[], float] = time.time) -> bool:
    """Take the slot if it is free; True when this call took it."""
    from docker.errors import APIError

    labels = {LABEL_HOLDER: holder, LABEL_OWNER: owner, LABEL_EXPIRES: str(int(now()) + int(hold_seconds))}
    try:
        client.networks.create(SLOT_NETWORK, driver="bridge", labels=labels, check_duplicate=True)
    except APIError as exc:
        if getattr(exc, "status_code", None) == 409 or "already exists" in str(exc):
            return False
        raise
    return True


def _remove_if(client: Any, predicate: Callable[[Holder], bool]) -> bool:
    from docker.errors import APIError, NotFound

    try:
        network = client.networks.get(SLOT_NETWORK)
    except NotFound:
        return False
    found = current_holder(client)
    if found is None or not predicate(found):
        return False
    try:
        network.remove()
    except (NotFound, APIError):
        return False
    return True


def release(owner: str, client: Any | None = None) -> bool:
    """Give the slot back if ``owner`` holds it; True when it was removed."""
    own = client is None
    client = _client(client)
    try:
        return _remove_if(client, lambda h: h.owner == owner)
    finally:
        if own:
            client.close()


def acquire(
    owner: str,
    *,
    wait_seconds: int,
    client: Any | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    hold_seconds: int = LIVE_HOLD_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.time,
) -> None:
    """Wait until no test container runs and the slot is free, then take it for a live backtest.

    ``on_wait(reason, waited_seconds)`` is told what holds Docker on every poll. Raises
    :class:`SlotBusy` after ``wait_seconds``, or :class:`SlotWaitCancelled` when ``should_stop``
    returns True.
    """
    own = client is None
    client = _client(client)
    started = now()
    try:
        while True:
            tests = running_test_containers(client)
            if not tests and try_acquire(client, owner, hold_seconds=hold_seconds, now=now):
                return
            holder = current_holder(client)
            if holder is not None and holder.expires and holder.expires < now():
                logger.warning("Removing the expired Docker slot held by %s", holder.describe())
                _remove_if(client, lambda h: h == holder)
                continue
            waited = int(now() - started)
            parts = []
            if holder is not None:
                parts.append(f"slot held by {holder.describe()}")
            if tests:
                parts.append("test containers running: " + ", ".join(tests[:5]))
            reason = "; ".join(parts) or "slot just taken"
            if waited >= wait_seconds:
                raise SlotBusy(f"Docker stayed busy for {waited}s ({reason})")
            if should_stop is not None and should_stop():
                raise SlotWaitCancelled(reason)
            if on_wait is not None:
                on_wait(reason, waited)
            sleep(POLL_SECONDS)
    finally:
        if own:
            client.close()


__all__ = [
    "LIVE_HOLD_SECONDS",
    "SLOT_NETWORK",
    "Holder",
    "SlotBusy",
    "SlotWaitCancelled",
    "acquire",
    "current_holder",
    "release",
    "running_test_containers",
    "try_acquire",
]
