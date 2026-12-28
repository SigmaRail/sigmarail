"""The paper runner's statuses, named once (ADR 0103 rule 1, #960).

The paper runner reports what it did for a deployment's requested action as the record's
``runner_status``. Each status it writes is a constant here, placed in each of the sets the rules
on a deployment use. The runner writes only these constants, and the backend imports them, so
neither keeps its own copy. This module imports nothing from LEAN or Docker: the backend
imports it.

The backend writes the empty status "" itself, when it records a person's start of an ended
deployment (#896); the runner never writes it.
"""

from __future__ import annotations

#: The engine container runs, and the host clock passed today's check against the time server's.
RUNNING = "running"
#: The project is staged and the engine container is being started.
STARTING = "starting"
#: The start waits: this host already runs as many deployments as it may (ADR 0100 rule 2).
WAITING_SLOT = "waiting_slot"
#: The start was refused because the host clock is off from the time server's, or the time
#: server couldn't be read (ADR 0100 rule 4); it is tried again at the next pass.
CLOCK_SKEW = "clock_skew"
#: The engine container runs, but today's clock check failed (ADR 0100 rule 4).
CLOCK_ALERT = "clock_alert"
#: The engine container didn't start; it is tried again, up to the runner's restarts a day.
START_FAILED = "start_failed"
#: The engine container is stopped. A plain stop ends here; a stop and sell reports it while it
#: waits to try a failed sale again (#954).
STOPPED = "stopped"
#: The deployment can't run as recorded (its setup failed), or its container stopped or failed
#: to start more times today than the runner restarts it.
FAILED = "failed"
#: A stop and sell is done: the broker canceled the open orders and closed every position (#896).
LIQUIDATED = "liquidated"
#: A stop and sell the broker carried out only in part: some positions' closes were refused
#: (#917 item 1). A person's new stop and sell tries again.
PARTIALLY_LIQUIDATED = "partially_liquidated"
#: A stop and sell the runner stopped trying: nothing was sold, because the account's keys or the
#: broker failed every try (#942 point 1, #954). A person's new stop and sell tries again.
LIQUIDATION_FAILED = "liquidation_failed"
#: A stop and sell the runner stopped trying without knowing what it did: the broker may have
#: taken one of the tries, whose answer never came or couldn't be read (#1578). A person's new
#: stop and sell tries again.
LIQUIDATION_UNKNOWN = "liquidation_unknown"

#: Every status the runner writes.
STATUSES = frozenset({
    RUNNING, STARTING, WAITING_SLOT, CLOCK_SKEW, CLOCK_ALERT, START_FAILED,
    STOPPED, FAILED, LIQUIDATED, PARTIALLY_LIQUIDATED, LIQUIDATION_FAILED, LIQUIDATION_UNKNOWN,
})
#: The statuses after which a start or a plain stop needs nothing more from the runner: the
#: deployment runs no engine and holds no slot. A person's start opens it again.
ENDED = frozenset({
    STOPPED, FAILED, LIQUIDATED, PARTIALLY_LIQUIDATED, LIQUIDATION_FAILED, LIQUIDATION_UNKNOWN,
})
#: A stop and sell that sold everything: the only status that frees the paper account (ADR 0103
#: rule 2, ``holds_account``).
SALE_DONE = frozenset({LIQUIDATED})
#: A stop and sell that ended without selling everything, as far as the runner knows: the account
#: stays held, and a person's new stop and sell tries again.
SALE_NOT_DONE = frozenset({PARTIALLY_LIQUIDATED, LIQUIDATION_FAILED, LIQUIDATION_UNKNOWN})

__all__ = [
    "CLOCK_ALERT", "CLOCK_SKEW", "ENDED", "FAILED", "LIQUIDATED", "LIQUIDATION_FAILED", "LIQUIDATION_UNKNOWN",
    "PARTIALLY_LIQUIDATED", "RUNNING", "SALE_DONE", "SALE_NOT_DONE", "STARTING", "START_FAILED", "STATUSES", "STOPPED",
    "WAITING_SLOT",
]
