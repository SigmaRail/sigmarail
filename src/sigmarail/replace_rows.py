"""Replace part of a table by inserting only: new rows, then deletion markers (#1682).

For a target that is ``ReplacingMergeTree(lastupdated, is_deleted)``. A rewritten key needs nothing
more than its new row. A key that no longer exists gets a marker: a row with the key and
``is_deleted = 1``. A read with ``FINAL`` then leaves the key out. No ``DELETE`` or ``ALTER`` runs,
so the cost does not grow with the table's parts. A read without ``FINAL`` still sees the old row and
its marker.

**The version.** ClickHouse keeps the row with the highest ``lastupdated``, and ``now()`` counts whole
seconds, so two writes can tie, and a stored row can be dated later than the clock. Every row and
marker of one write therefore carries one version, read before the write: the server's clock, or one
second after the newest row stored in the table, whichever is later. It outranks all of them. The whole
table counts, not the scope: a renamed stock's older row has the same key and lies in another scope.

**A write that stops.** Nothing records it here. The caller records a scope as current only after
:func:`replace_rows` returns. A rerun takes a newer version, writes the rows again and marks every key
it did not write, including one that only the stopped write stored.

One writer at a time: the caller holds the populate lock.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Sequence

from .build_id import BUILD_ID_COLUMN, MARKER_COLUMN
from .fingerprints import quote_identifier

VERSION_COLUMN = "lastupdated"
#: The time zone of every ``lastupdated`` column.
VERSION_ZONE = "America/New_York"


def next_version(client: Any, table: str, *, settings: Optional[Mapping[str, Any]] = None) -> int:
    """The version of one write, in seconds since 1970: later than every row stored in the table.

    Read without ``FINAL``, so rows and markers waiting for a merge count too.
    """
    rows = client.query(
        f"SELECT toInt64(greatest(toUInt32(now()), max(toUInt32({VERSION_COLUMN})) + 1)) "
        f"FROM {quote_identifier(table)}",
        settings=dict(settings or {}),
    ).result_rows
    return int(rows[0][0])


def _version_sql(version: int) -> str:
    return f"toDateTime({int(version)}, '{VERSION_ZONE}')"


def rows_sql(table: str, columns: Sequence[str], select: str, version: int, build_id: int) -> str:
    """Insert ``select``'s rows. It returns ``columns``, by name; the version and run are added here."""
    names = ", ".join(quote_identifier(column) for column in columns)
    return (
        f"INSERT INTO {quote_identifier(table)} ({names}, {VERSION_COLUMN}, {BUILD_ID_COLUMN}, {MARKER_COLUMN}) "
        f"SELECT {names}, {_version_sql(version)}, toUInt64({int(build_id)}), 0 FROM ({select})"
    )


def markers_sql(table: str, key: Sequence[str], scope: str, version: int, build_id: int) -> str:
    """Insert a marker for each key in ``scope`` that this write did not store.

    ``FINAL`` returns one live row a key, so a key already marked gets no second marker.
    """
    names = ", ".join(quote_identifier(column) for column in key)
    return (
        f"INSERT INTO {quote_identifier(table)} ({names}, {VERSION_COLUMN}, {BUILD_ID_COLUMN}, {MARKER_COLUMN}) "
        f"SELECT {names}, {_version_sql(version)}, toUInt64({int(build_id)}), 1 "
        f"FROM {quote_identifier(table)} FINAL WHERE ({scope}) AND {VERSION_COLUMN} < {_version_sql(version)}"
    )


def replace_rows(
    client: Any,
    table: str,
    *,
    scope: str,
    selects: Sequence[str],
    columns: Sequence[str],
    build_id: int,
    key: Sequence[str] = ("ticker", "date"),
    settings: Optional[Mapping[str, Any]] = None,
) -> int:
    """Make ``scope`` of ``table`` hold exactly the rows of ``selects``; returns the write's version.

    ``scope`` is a condition on columns that every row of a write carries, such as a list of tickers and
    a range of dates. ``selects`` are the queries that together return every row the scope should hold, and
    none outside it: more than one when one query would need too much memory. ``columns`` are the
    ones they return, without ``lastupdated``, ``build_id`` and ``is_deleted``. If this raises, the
    scope is not current: call it again for the whole scope.
    """
    options: Dict[str, Any] = dict(settings or {})
    version = next_version(client, table, settings=options)
    for select in selects:
        client.command(rows_sql(table, columns, select, version, build_id), settings=options)
    client.command(markers_sql(table, key, scope, version, build_id), settings=options)
    return version
