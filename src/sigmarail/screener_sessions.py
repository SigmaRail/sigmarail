"""Which screener sessions a query can be answered on, once it reads component tables (#1682).

The session lists come from ``screener_price_tech_daily``. When a query reads component tables
instead, one of them may not hold the newest session yet: a missing main table reads as no stocks,
and a missing price table as unknown prices, both of which look like answers. So every reader that
picks its own sessions, rather than being given a date, leaves out or refuses those
:func:`unloaded_sessions` names.

A sibling table's missing session isn't counted: it reads as unknown fields (ADR 0071 rule 4).
Nothing is read while no query uses component tables. A session that a table holds only part of
counts as held.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

from sigmarail_spec.lang.query import Query
from sigmarail_spec.lang.screener import SCREENER_COMPONENTS, SCREENER_TABLE

from sigmarail.lang.query_sql import history_from, history_reach, query_tables

#: Runs ``sql`` with ``{name:Type}`` parameters and returns its rows.
Run = Callable[[str, dict[str, Any]], Sequence[Sequence[Any]]]


def component_tables(query: Query) -> set[str]:
    """The component tables ``query`` reads; none while the one table answers it."""
    return query_tables(query) & set(SCREENER_COMPONENTS)


def unloaded_sessions(
    query: Query, sessions: Sequence[date], run: Run, params: Mapping[str, Any] | None = None,
) -> dict[date, tuple[str, date]]:
    """``session -> (table, date it lacks)`` for each of ``sessions`` that ``query`` can't be answered on.

    A query with look-backs also needs the sessions its history reads, so the date a table lacks
    may be earlier than the session.
    """
    tables = sorted(component_tables(query))
    if not tables or not sessions:
        return {}
    ordered = sorted(sessions)
    reach = history_reach(query, dict(params or {}))
    first = history_from(ordered[0], reach) if reach else ordered[0]
    needed = _dates(SCREENER_TABLE, first, ordered[-1], run) if reach else set(ordered)
    lacking: dict[date, str] = {}
    for table in tables:
        for day in needed - _dates(table, first, ordered[-1], run):
            lacking.setdefault(day, table)
    if not lacking:
        return {}
    found = {}
    for session in ordered:
        start = history_from(session, reach) if reach else session
        missing = max((d for d in lacking if start <= d <= session), default=None)
        if missing is not None:
            found[session] = (lacking[missing], missing)
    return found


def _dates(table: str, first: date, last: date, run: Run) -> set[date]:
    """The dates ``table`` holds a row on; ``FINAL`` leaves out rows marked deleted."""
    rows = run(f"SELECT DISTINCT date FROM {table} FINAL WHERE date >= {{first:Date}} AND date <= {{last:Date}}",
               {"first": first, "last": last})
    return {row[0] for row in rows}
