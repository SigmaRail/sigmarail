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
copy behind it. A mutation still unfinished after the last wait is killed, and the run fails
with the reason ClickHouse recorded for it.

The populate's own chunk ladder (smaller tickers and dates, then these waits) stays in
:mod:`sigmarail.populate`; it shares :data:`RETRY_DELAYS`.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable, List, Optional, Sequence, Tuple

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
        # may have started are waited for or killed.
        started = self._server_seconds() if table is not None else None
        try:
            return call()
        except Exception as error:  # noqa: BLE001 - re-raised unless it is a memory error
            if not is_memory_error(error):
                raise
            last = error
        what = label or _statement_name(first)
        self.say(f"Statement failed on memory: {what}. ClickHouse said: {first_line(last)}.")
        for attempt, delay in enumerate(self.delays, 1):
            self.on_retry()
            self.say(f"Waiting {delay} seconds, then running the same statement again "
                     f"({attempt} of {len(self.delays)}).")
            self.sleep(delay)
            if table is not None:
                pending = self._unfinished(table, started)
                if pending:
                    self.say(f"The change to {table} that failed is still running in ClickHouse; "
                             "waiting for it instead of sending the statement again.")
                    continue
            try:
                return call()
            except Exception as error:  # noqa: BLE001
                if not is_memory_error(error):
                    raise
                last = error
                self.say(f"Statement failed on memory again: {what}. ClickHouse said: {first_line(last)}.")
        if table is not None:
            pending = self._unfinished(table, started)
            if pending:
                self._kill(table, [mutation_id for mutation_id, _ in pending])
                reason = first_line(Exception(pending[0][1] or "no reason recorded"))
                raise RetryFailed(
                    f"{what} still failed after {len(self.delays)} waits. The unfinished change to "
                    f"{table} was stopped; ClickHouse's reason: {reason}"
                ) from last
        raise RetryFailed(
            f"{what} still failed on memory after {len(self.delays)} waits. ClickHouse said: {first_line(last)}"
        ) from last

    def _server_seconds(self) -> int:
        """The server's time in seconds; 0 (any mutation on the table) when it cannot be read.
        The populate lock keeps other writers off these tables."""
        try:
            return int(self._get_client().query("SELECT toUnixTimestamp(now())").result_rows[0][0])
        except Exception:  # noqa: BLE001
            return 0

    def _unfinished(self, table: str, since: int) -> List[Tuple[str, str]]:
        """Mutations on ``table`` started at or after ``since`` (server seconds) not yet done."""
        rows = self._get_client().query(
            "SELECT mutation_id, latest_fail_reason FROM system.mutations "
            "WHERE database = currentDatabase() AND table = {table:String} AND NOT is_done "
            "AND toUnixTimestamp(create_time) >= {since:UInt32} ORDER BY create_time",
            parameters={"table": table, "since": since},
        ).result_rows
        return [(str(row[0]), str(row[1] or "")) for row in rows]

    def _kill(self, table: str, mutation_ids: Sequence[str]) -> None:
        ids = ", ".join("'" + m.replace("\\", "\\\\").replace("'", "\\'") + "'" for m in mutation_ids)
        self._get_client().command(
            "KILL MUTATION WHERE database = currentDatabase() AND table = "
            f"'{table}' AND mutation_id IN ({ids}) SYNC"
        )


def _statement_name(sql) -> str:
    """The statement's first words, enough to name it in a log line."""
    text = " ".join(str(sql).split())
    return text if len(text) <= 120 else text[:117] + "..."
