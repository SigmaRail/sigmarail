"""Wait-and-retry for statements that fail on ClickHouse's memory limit (#1256).

ClickHouse's server-wide memory cap fails whichever query asks for memory last, so any
statement of a populate run can fail with Code 241 (MEMORY_LIMIT_EXCEEDED), whatever its size.
A delete or update can also fail with Code 341 (UNFINISHED) when the mutation it started
failed for that reason. Both are matched by :func:`is_memory_error`.

:class:`RetryingClient` wraps a ClickHouse client and runs each statement again after the
waits in :data:`RETRY_DELAYS`. Every statement it is given must be safe to run twice: reads,
replacing inserts and the lineage driver's deletes and ``build_id`` stamps are. A failed
mutation stays in ``system.mutations`` and the server keeps retrying it, so before a delete or
update is sent again the wrapper waits for that unfinished mutation; it never queues a second
copy behind it. As in :mod:`sigmarail.ch_deletes`, a mutation without a failure reason is
waited for, and one whose failure reason lasts MUTATION_FAIL_SECONDS is stopped and the run
fails with that reason. When the server's clock or its mutations cannot be read, nothing is
stopped.

The populate's own chunk ladder (smaller tickers and dates, then these waits) stays in
:mod:`sigmarail.populate`; it shares :data:`RETRY_DELAYS`.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sigmarail import ch_deletes

logger = logging.getLogger(__name__)

#: Seconds to wait before each new attempt at the same statement.
RETRY_DELAYS: Tuple[int, ...] = (30, 60, 120)

#: Code 241 in any of its forms, or the overcommit tracker's message. A Code 341 whose
#: mutation failed on memory carries the Code 241 text, so it matches too.
MEMORY_ERROR = re.compile(
    r"code:?\s*241\b|memory_limit_exceeded|memory limit exceeded|overcommittracker",
    re.IGNORECASE,
)

#: A statement that starts a mutation: a lightweight DELETE or an ALTER TABLE.
MUTATION = re.compile(r"^\s*(?:DELETE\s+FROM|ALTER\s+TABLE)\s+(`[^`]+`|[\w.]+)", re.IGNORECASE)


def is_memory_error(error: BaseException) -> bool:
    """Whether ``error`` is ClickHouse refusing a query, or a mutation, for lack of memory."""
    return bool(MEMORY_ERROR.search(str(error)))


def first_line(error: BaseException) -> str:
    """The first non-empty line of an error, for a log line a person reads."""
    for line in str(error).splitlines():
        if line.strip():
            return line.strip()
    return type(error).__name__


def say(line: str) -> None:
    """Write ``line`` to the log file and to standard output, which the nightly log keeps."""
    logger.info(line)
    print(line, flush=True)


def mutation_table(sql: str) -> Optional[str]:
    """The table a DELETE or ALTER TABLE statement changes, or None for any other statement."""
    match = MUTATION.match(sql)
    if not match:
        return None
    name = match.group(1).strip("`")
    return name.rsplit(".", 1)[-1]


class RetryFailed(RuntimeError):
    """A statement still failed on memory after every wait in :data:`RETRY_DELAYS`."""


class RetryingClient:
    """A ClickHouse client whose ``command``, ``query`` and ``insert`` wait and run again on a
    memory error. Anything else is passed to the client unchanged.

    ``get_client`` returns the client to use for each call, so a client the populator replaces
    (after a server restart) is picked up. ``sleep`` is the clock's wait; ``on_retry`` is called
    once for each new attempt.
    """

    def __init__(
        self,
        get_client: Callable[[], Any],
        *,
        delays: Sequence[int] = RETRY_DELAYS,
        sleep: Optional[Callable[[float], None]] = None,
        say: Callable[[str], None] = say,
        on_retry: Optional[Callable[[], None]] = None,
    ):
        self._get_client = get_client
        self.delays = tuple(delays)
        self.sleep = sleep or (lambda seconds: time.sleep(seconds))
        self.say = say
        self.on_retry = on_retry or (lambda: None)

    @property
    def inner(self):
        return self._get_client()

    def __getattr__(self, name):
        return getattr(self._get_client(), name)

    def command(self, sql, *args, **kwargs):
        return self._run("command", sql, args, kwargs)

    def query(self, sql, *args, **kwargs):
        return self._run("query", sql, args, kwargs)

    def insert(self, table, *args, **kwargs):
        return self._run("insert", table, args, kwargs, label=f"INSERT INTO {table}")

    # -- the retry --

    def _run(self, method: str, first, args, kwargs, label: Optional[str] = None):
        call = lambda: getattr(self._get_client(), method)(first, *args, **kwargs)  # noqa: E731
        table = mutation_table(first) if method == "command" and isinstance(first, str) else None
        # The server's clock before a mutation is sent, so that only mutations this statement
        # may have started are waited for or stopped.
        started = self._server_seconds() if table is not None else None
        try:
            return call()
        except Exception as error:  # noqa: BLE001 - re-raised unless it is a memory error
            if not is_memory_error(error):
                raise
            last = error
        what = label or _statement_name(first)
        self.say(f"Statement failed on memory: {what}. ClickHouse said: {first_line(last)}.")
        if table is not None:
            return self._recover_mutation(call, what, table, started, last)
        for attempt, delay in enumerate(self.delays, 1):
            self._wait(attempt, delay)
            try:
                return call()
            except Exception as error:  # noqa: BLE001
                if not is_memory_error(error):
                    raise
                last = error
                self.say(f"Statement failed on memory again: {what}. ClickHouse said: {first_line(last)}.")
        raise RetryFailed(
            f"{what} still failed on memory after {len(self.delays)} waits. ClickHouse said: {first_line(last)}"
        ) from last

    def _wait(self, attempt: int, delay: float) -> None:
        self.on_retry()
        self.say(f"Waiting {delay} seconds, then running the same statement again "
                 f"({attempt} of {len(self.delays)}).")
        self.sleep(delay)

    def _recover_mutation(self, call, what: str, table: str, started: Optional[int], last: BaseException):
        """Run a failed delete or update again, never while a change it started is unfinished.

        As :func:`sigmarail.ch_deletes.wait_for_deletes` does, an unfinished mutation without a
        failure reason is waited for, up to DELETE_WAIT_SECONDS; one whose failure reason has
        lasted MUTATION_FAIL_SECONDS of these waits is stopped and the run fails. When the
        mutations cannot be read, nothing is stopped and nothing is sent again.
        """
        if started is None:
            raise RetryFailed(
                f"{what} failed on memory, and ClickHouse's clock could not be read before it was "
                f"sent, so the change it may have started on {table} cannot be told apart from others. "
                f"It was not sent again and nothing was stopped; check the unfinished changes to {table}."
            ) from last
        waited = 0.0
        failing_since: Dict[str, float] = {}
        sent_last = False
        for attempt, delay in enumerate(self.delays, 1):
            self._wait(attempt, delay)
            waited += delay
            pending = self._unfinished(table, started)
            if pending is None:
                self.say(f"Could not read the unfinished changes to {table}; waiting again "
                         "instead of sending the statement.")
                sent_last = False
                continue
            if pending:
                self._stop_failed(what, table, pending, failing_since, waited, last)
                self.say(f"The change to {table} that failed is still running in ClickHouse; "
                         "waiting for it instead of sending the statement again.")
                sent_last = False
                continue
            try:
                return call()
            except Exception as error:  # noqa: BLE001
                if not is_memory_error(error):
                    raise
                last = error
                sent_last = True
                self.say(f"Statement failed on memory again: {what}. ClickHouse said: {first_line(last)}.")
        # After the last wait: wait for what is still running, then send once more unless the
        # last step was itself a send.
        deadline = waited + ch_deletes.DELETE_WAIT_SECONDS
        while True:
            pending = self._unfinished(table, started)
            if pending == []:
                break
            if pending:
                self._stop_failed(what, table, pending, failing_since, waited, last)
                sent_last = False
            if waited >= deadline:
                state = ("could still not be read" if pending is None
                         else "were still running")
                raise RetryFailed(
                    f"{what} still failed after {len(self.delays)} waits, and the unfinished changes "
                    f"to {table} {state} after {ch_deletes.DELETE_WAIT_SECONDS} more seconds. "
                    "Nothing was stopped."
                ) from last
            self.sleep(ch_deletes.DELETE_POLL_SECONDS)
            waited += ch_deletes.DELETE_POLL_SECONDS
        if not sent_last:
            try:
                return call()
            except Exception as error:  # noqa: BLE001
                if not is_memory_error(error):
                    raise
                last = error
        raise RetryFailed(
            f"{what} still failed on memory after {len(self.delays)} waits. ClickHouse said: {first_line(last)}"
        ) from last

    def _stop_failed(self, what, table, pending, failing_since, waited, last) -> None:
        """Stop the mutations whose failure reason has lasted MUTATION_FAIL_SECONDS and fail."""
        failed = []
        for mutation_id, reason in pending:
            if not reason:
                failing_since.pop(mutation_id, None)
            elif waited - failing_since.setdefault(mutation_id, waited) >= ch_deletes.MUTATION_FAIL_SECONDS:
                failed.append((mutation_id, reason))
        if not failed:
            return
        stopped = self._kill(table, [mutation_id for mutation_id, _ in failed])
        reason = first_line(Exception(failed[0][1]))
        outcome = "was stopped" if stopped else "could not be stopped"
        raise RetryFailed(
            f"{what} still failed after {len(self.delays)} waits. The unfinished change to {table} "
            f"{outcome}; ClickHouse's reason: {reason}"
        ) from last

    def _server_seconds(self) -> Optional[int]:
        """The server's time in seconds, or None when it cannot be read."""
        try:
            return int(self._get_client().query("SELECT toUnixTimestamp(now())").result_rows[0][0])
        except Exception:  # noqa: BLE001
            return None

    def _unfinished(self, table: str, since: int) -> Optional[List[Tuple[str, str]]]:
        """Mutations on ``table`` started at or after ``since`` (server seconds) not yet done,
        with their latest failure reason; None when they cannot be read."""
        try:
            rows = self._get_client().query(
                "SELECT mutation_id, latest_fail_reason FROM system.mutations "
                "WHERE database = currentDatabase() AND table = {table:String} AND NOT is_done "
                "AND toUnixTimestamp(create_time) >= {since:UInt32} ORDER BY create_time",
                parameters={"table": table, "since": since},
            ).result_rows
        except Exception:  # noqa: BLE001 - unknown: the caller waits and asks again
            return None
        return [(str(row[0]), str(row[1] or "")) for row in rows]

    def _kill(self, table: str, mutation_ids: Sequence[str]) -> bool:
        ids = ", ".join("'" + m.replace("\\", "\\\\").replace("'", "\\'") + "'" for m in mutation_ids)
        try:
            self._get_client().command(
                "KILL MUTATION WHERE database = currentDatabase() AND table = "
                f"'{table}' AND mutation_id IN ({ids}) SYNC"
            )
        except Exception:  # noqa: BLE001 - reported in the failure the caller raises
            return False
        return True


def _statement_name(sql) -> str:
    """The statement's first words, enough to name it in a log line."""
    text = " ".join(str(sql).split())
    return text if len(text) <= 120 else text[:117] + "..."
