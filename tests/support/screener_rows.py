"""Synthetic screener rows in the tables a ``screener`` query reads, and in the former single one (#1682)."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from sigmarail_spec.lang.screener import SCREENER_COMPONENTS, SCREENER_CORE_TABLE, SCREENER_TABLE, STOCK_ID

KEYS = ("ticker", "date", "lastupdated")


def insert_screener_rows(client: Any, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    """Insert the rows whole into the former table, and each column into the divided table that holds it.

    A stock's ``permaticker`` is ``ID-`` and its ticker."""
    client.insert(SCREENER_TABLE, rows, column_names=list(columns))
    placed = set(KEYS)
    for table, fields in SCREENER_COMPONENTS.items():
        own = [c for c in columns if c in fields and c not in KEYS]
        placed.update(own)
        if not own and table != SCREENER_CORE_TABLE:
            continue
        names = [*KEYS, *own]
        records = [dict(zip(columns, row)) for row in rows]
        client.insert(table, [(f"ID-{r['ticker']}", *(r[n] for n in names)) for r in records],
                      column_names=[STOCK_ID, *names])
    assert placed == set(columns), f"no divided table holds {sorted(set(columns) - placed)}"


def delete_screener_rows(client: Any, where: str, parameters: Mapping[str, Any]) -> None:
    for table in (SCREENER_TABLE, *SCREENER_COMPONENTS):
        client.command(f"ALTER TABLE {table} DELETE WHERE {where} SETTINGS mutations_sync = 2", parameters=parameters)
