"""Lightweight DELETEs that stay within the server's limits and its client's timeout.

Shared by the renames backfill (``price_renames``) and populate's stale-row
replacement (ADR 0024).

* **Ranges, not arrays.** The server reads query parameters as HTTP form
  fields: each value is at most ``http_max_field_value_size`` (128 KiB by
  default) and a request has at most ``http_max_fields`` (1,000) fields. A
  symbol's dates are therefore sent as ``[first, last]`` ranges that never
  span a date that must stay (``date_ranges``), at most RANGES_PER_STATEMENT
  ranges (two parameters each) per statement.
* **Submitted, then polled.** A DELETE over many symbols can run longer than
  the client's ``send_receive_timeout`` (300 s in production). It is submitted
  asynchronously (``lightweight_deletes_sync=0``), and the caller waits, with
  short reads of ``system.mutations``, for the DELETE mutations that were
  unfinished before it submitted plus the one it created.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Callable, Dict, Iterable, List, Sequence, Set, Tuple

RANGES_PER_STATEMENT = 150
DELETE_POLL_SECONDS = 5.0
DELETE_WAIT_SECONDS = 3 * 3600
# A mutation's latest_fail_reason is also set while it retries a transient
# error; it counts as a failure only once it has persisted this long.
MUTATION_FAIL_SECONDS = 180.0

# query(sql, parameters) -> rows
Query = Callable[[str, Dict[str, Any]], Sequence[Sequence[Any]]]


def date_ranges(dates: Iterable[date], keep: Iterable[date] = ()) -> List[Tuple[date, date]]:
    """The fewest [first, last] ranges that cover ``dates`` and no date in ``keep``.

    ``keep`` are stored dates that must survive; a range never spans one, so a
    range may include weekends and holidays, where nothing is stored.
    """
    doomed, kept = set(dates), set(keep)
    ranges: List[Tuple[date, date]] = []
    start = last = None
    for day in sorted(doomed | kept):
        if day in kept:
            if start is not None:
                ranges.append((start, last))
            start = last = None
        elif start is None:
            start = last = day
        else:
            last = day
    if start is not None:
        ranges.append((start, last))
    return ranges


def where_ranges(items: Sequence[Tuple[str, Sequence[Tuple[date, date]]]]) -> Tuple[str, Dict[str, Any]]:
    """``(ticker = t AND (date BETWEEN a AND b OR ...)) OR ...`` with its parameters."""
    clauses, params = [], {}
    for i, (ticker, ranges) in enumerate(items):
        params[f"t{i}"] = ticker
        spans = []
        for j, (lo, hi) in enumerate(ranges):
            params[f"a{i}_{j}"], params[f"b{i}_{j}"] = lo, hi
            spans.append(f"date BETWEEN {{a{i}_{j}:Date}} AND {{b{i}_{j}:Date}}")
        clauses.append(f"(ticker = {{t{i}:String}} AND ({' OR '.join(spans)}))")
    return " OR ".join(clauses), params


def range_statements(
    items: Sequence[Tuple[str, Sequence[Tuple[date, date]]]],
) -> List[List[Tuple[str, List[Tuple[date, date]]]]]:
    """Group (ticker, ranges) into statements of at most RANGES_PER_STATEMENT ranges."""
    statements: List[List[Tuple[str, List[Tuple[date, date]]]]] = [[]]
    used = 0
    for ticker, ranges in items:
        ranges = list(ranges)
        while ranges:
            if used == RANGES_PER_STATEMENT:
                statements.append([])
                used = 0
            take = ranges[: RANGES_PER_STATEMENT - used]
            ranges = ranges[len(take):]
            statements[-1].append((ticker, take))
            used += len(take)
    return [s for s in statements if s]


def unfinished_deletes(query: Query, table: str) -> Dict[str, str]:
    """Unfinished lightweight-DELETE mutations on a table: mutation_id -> latest fail reason.

    A lightweight DELETE is stored as the mutation ``UPDATE _row_exists = 0
    WHERE ...``; other ALTERs on the table are not waited for.
    """
    return {
        str(mutation_id): str(reason or "")
        for mutation_id, reason in query(
            "SELECT mutation_id, latest_fail_reason FROM system.mutations "
            "WHERE database = currentDatabase() AND table = {t:String} AND NOT is_done "
            "AND position(command, '_row_exists') > 0",
            {"t": table},
        )
    }


def wait_for_deletes(query: Query, table: str, ids: Set[str], *, rerun_hint: str = "then rerun") -> None:
    """Poll until the DELETE mutations ``ids`` are done (or gone).

    ``latest_fail_reason`` is also set while a mutation retries a transient
    error, so a reason counts as a failure only once it has persisted for
    MUTATION_FAIL_SECONDS. A mutation that fails that long, or a wait over
    DELETE_WAIT_SECONDS, raises; the message names the mutation to stop.
    """
    if not ids:
        return
    deadline = time.monotonic() + DELETE_WAIT_SECONDS
    failing_since: Dict[str, float] = {}
    while True:
        unfinished = {k: v for k, v in unfinished_deletes(query, table).items() if k in ids}
        if not unfinished:
            return
        now = time.monotonic()
        for mutation_id, reason in unfinished.items():
            if not reason:
                failing_since.pop(mutation_id, None)
                continue
            if now - failing_since.setdefault(mutation_id, now) >= MUTATION_FAIL_SECONDS:
                raise RuntimeError(
                    f"DELETE mutation {mutation_id} on {table} has failed for "
                    f"{MUTATION_FAIL_SECONDS:.0f} s: {reason}. It will not finish by itself: stop it with "
                    f"KILL MUTATION WHERE database = currentDatabase() AND table = '{table}' "
                    f"AND mutation_id = '{mutation_id}', {rerun_hint}."
                )
        if now > deadline:
            raise TimeoutError(
                f"DELETE mutation(s) {', '.join(sorted(unfinished))} on {table} still running after "
                f"{DELETE_WAIT_SECONDS} s. Rerun once they finish; if one is stuck, stop it with "
                f"KILL MUTATION WHERE database = currentDatabase() AND table = '{table}' "
                "AND mutation_id = '<id>'."
            )
        time.sleep(DELETE_POLL_SECONDS)


def wait_for_all_deletes(query: Query, table: str, *, rerun_hint: str = "then rerun") -> None:
    """Wait for every DELETE mutation on ``table`` that is unfinished now."""
    wait_for_deletes(query, table, set(unfinished_deletes(query, table)), rerun_hint=rerun_hint)


def delete_and_wait(
    client: Any,
    query: Query,
    table: str,
    where: str,
    params: Dict[str, Any],
    *,
    rerun_hint: str = "then rerun",
) -> None:
    """One lightweight DELETE, submitted asynchronously and polled until done."""
    before = unfinished_deletes(query, table)
    client.command(
        f"DELETE FROM {table} WHERE {where}",
        parameters=params,
        settings={"lightweight_deletes_sync": 0},
    )
    after = unfinished_deletes(query, table)
    wait_for_deletes(query, table, set(before) | set(after), rerun_hint=rerun_hint)
