"""One Docker slot shared by live LEAN backtests and the LEAN and end-to-end test runs (#197).

This Mac's Docker runs the live stack, the workstation CI runner and local test runs in one
memory budget. A live backtest killed for memory loses the run, so a live LEAN container and
a LEAN or end-to-end test run must not overlap.

The slot is a Docker network named :data:`SLOT_NETWORK`. Creating a network whose name exists
fails, so ``docker network create`` is an atomic test-and-set that the host's scripts and the
backtest worker's container both see. Its labels say who holds it:

- ``org.sigmarail.slot.holder``: ``live`` (a backtest) or ``test`` (a test run);
- ``org.sigmarail.slot.owner``: which job or run, without spaces, so only the owner releases it;
- ``org.sigmarail.slot.since``: Unix seconds when it was taken;
- live only, ``org.sigmarail.slot.container``: the backtest's LEAN container;
- test only, ``org.sigmarail.slot.expires``: Unix seconds after which a waiter may remove it.

Whether a holder is gone is judged by fact where there is one. A live slot is held while its
LEAN container runs, however long the backtest takes; once that container is gone it is
stale, after a grace period that covers the LEAN CLI starting the container. A test run has no
such container, so its slot is held until its deadline. A slot network without these labels is
stale. A waiter removes a stale slot by the network ID it inspected, so it never removes a
slot someone took in between.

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
LABEL_SINCE = "org.sigmarail.slot.since"
LABEL_CONTAINER = "org.sigmarail.slot.container"
LABEL_EXPIRES = "org.sigmarail.slot.expires"
TEST_LABEL = "org.sigmarail.purpose=test"
#: How long a live slot may exist before its LEAN container is running (the CLI starting it).
LIVE_START_GRACE_SECONDS = 600
POLL_SECONDS = 15


class SlotBusy(RuntimeError):
    """The slot stayed busy for the whole wait."""


class SlotWaitCancelled(RuntimeError):
    """The caller stopped waiting (for example, its job was cancelled)."""


@dataclass(frozen=True)
class Holder:
    """The labels of the slot network, and its ID."""

    network_id: str
    holder: str
    owner: str
    since: int = 0
    container: str = ""
    expires: int = 0

    def describe(self) -> str:
        return f"{self.holder or 'unlabelled'} {self.owner or '?'}"


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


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
    return Holder(
        network_id=str(network.attrs.get("Id") or getattr(network, "id", "") or ""),
        holder=labels.get(LABEL_HOLDER) or "",
        owner=labels.get(LABEL_OWNER) or "",
        since=_int(labels.get(LABEL_SINCE)),
        container=labels.get(LABEL_CONTAINER) or "",
        expires=_int(labels.get(LABEL_EXPIRES)),
    )


def container_running(client: Any, name: str) -> bool:
    from docker.errors import NotFound

    try:
        container = client.containers.get(name)
    except NotFound:
        return False
    return (container.attrs.get("State") or {}).get("Running") is True or container.status == "running"


def is_stale(client: Any, holder: Holder, now: float) -> bool:
    """True when the slot's holder is gone (see the module docstring)."""
    if holder.holder == "live":
        if holder.container and container_running(client, holder.container):
            return False
        return now - holder.since > LIVE_START_GRACE_SECONDS
    if holder.holder == "test":
        return holder.expires < now
    return True  # no or unknown labels


def running_test_containers(client: Any) -> list[str]:
    """Names of running test containers (AGENTS.md, test containers)."""
    return sorted(c.name for c in client.containers.list(filters={"label": TEST_LABEL}))


def try_acquire(client: Any, owner: str, container: str, *, now: Callable[[], float] = time.time) -> bool:
    """Take the slot for a live backtest whose LEAN container is ``container``, if it is free."""
    from docker.errors import APIError

    labels = {LABEL_HOLDER: "live", LABEL_OWNER: owner, LABEL_SINCE: str(int(now())),
              LABEL_CONTAINER: container}
    try:
        client.networks.create(SLOT_NETWORK, driver="bridge", labels=labels, check_duplicate=True)
    except APIError as exc:
        if getattr(exc, "status_code", None) == 409 or "already exists" in str(exc):
            return False
        raise
    return True


def _remove(client: Any, holder: Holder) -> bool:
    """Remove the slot network ``holder`` was read from, by its ID."""
    from docker.errors import APIError, NotFound

    try:
        client.networks.get(holder.network_id).remove()
    except (NotFound, APIError):
        return False
    return True


def release(owner: str, client: Any | None = None) -> bool:
    """Give the slot back if ``owner`` holds it; True when it was removed."""
    own = client is None
    client = _client(client)
    try:
        holder = current_holder(client)
        return holder is not None and holder.owner == owner and _remove(client, holder)
    finally:
        if own:
            client.close()


def acquire(
    owner: str,
    container: str,
    *,
    wait_seconds: int,
    client: Any | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.time,
) -> None:
    """Wait until no test container runs and the slot is free, then take it for a live backtest.

    ``container`` is the name the backtest's LEAN container will have. ``on_wait(reason,
    waited_seconds)`` is told what holds Docker on every poll. Raises :class:`SlotBusy` after
    ``wait_seconds``, or :class:`SlotWaitCancelled` when ``should_stop`` returns True.
    """
    own = client is None
    client = _client(client)
    started = now()
    try:
        while True:
            tests = running_test_containers(client)
            if not tests and try_acquire(client, owner, container, now=now):
                return
            holder = current_holder(client)
            if holder is not None and is_stale(client, holder, now()):
                logger.warning("Removing the stale Docker slot held by %s", holder.describe())
                _remove(client, holder)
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
    "LIVE_START_GRACE_SECONDS",
    "SLOT_NETWORK",
    "Holder",
    "SlotBusy",
    "SlotWaitCancelled",
    "acquire",
    "container_running",
    "current_holder",
    "is_stale",
    "release",
    "running_test_containers",
    "try_acquire",
]
