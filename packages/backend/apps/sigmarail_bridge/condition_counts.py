"""Condition counts on every session of a range, served by ``sigmarailQueryConditionCounts`` (ADR 0114).

The one service function behind the GraphQL field, so Studio and SigmaRail MCP get the same
answer (ADR 0038). The counting is SigmaRail core's ``sigmarail.condition_counts``: one ClickHouse
statement per chunk of sessions. Every statement shares the request's screen time limit (#420),
through the deadline client, and runs under the per-statement memory cap in settings (a reader
that may not change settings runs without both). A chunk that stops refuses the whole answer
with a code (ADR 0104 rule 4); nothing partial is returned. Read-only.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .core_data import (
    _screen_query_client,
    is_query_memory_limit_error,
    is_query_time_limit_error,
    screen_query_max_memory,
    screen_query_time_limit,
)


def _day(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def query_condition_counts(
    query: dict[str, Any], start: date, end: date, *, params: dict[str, Any] | None = None,
    bucket: str | None = None, base: dict[str, Any] | None = None, group_by: str | None = None,
    defs: dict[str, Any] | None = None, client: Any | None = None,
) -> dict[str, Any]:
    """The counts of ``query`` on every session of ``[start, end]``, or ``{error, code, ...}``."""
    from sigmarail.condition_counts import condition_counts
    from sigmarail.universe_v3 import UniverseQueryError

    owned = client is None
    client = client or _screen_query_client()
    period = f"{_day(start)} – {_day(end)}"
    # A strictly read-only reader (readonly=1) refuses every setting; it is served without the
    # memory cap, as _clickhouse_client serves it without the time limit.
    refused = getattr(client, "sigmarail_settings_refused", False)
    settings = {} if refused else {"max_memory_usage": screen_query_max_memory()}
    try:
        return condition_counts(
            query, start=start, end=end, client=client, params=params, bucket=bucket, base=base, group_by=group_by,
            defs=defs,
            settings=settings,
        )
    except UniverseQueryError as exc:
        return {"error": str(exc), "code": "invalid_universe_query", "diagnostics": exc.diagnostics}
    except Exception as exc:
        if is_query_time_limit_error(exc):
            limit = screen_query_time_limit()
            return {"error": f"These counts couldn't be finished within the {limit}-second time limit for "
                             f"{period}. Choose a shorter range.",
                    "code": "query_time_limit", "time_limit_seconds": limit}
        if is_query_memory_limit_error(exc):
            return {"error": "These conditions need more memory than one count may use. Try a period of under "
                             "a year, or fewer conditions that look back over past sessions.",
                    "code": "query_memory_limit", "memory_limit_bytes": screen_query_max_memory()}
        raise
    finally:
        if owned:
            client.close()
