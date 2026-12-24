"""A client wrapper that fails any query above a fixed size (ADR 0127 rule 9).

A query the populate sends carries at most a fixed number of values: the work set stays in
``lineage_work`` and is never sent back as SQL text or parameters. The lineage tests run the
populate through this wrapper, so a query that grows with the stale set fails in CI long
before it reaches ClickHouse's ``max_query_size`` or AST limits in production.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

#: The most bytes of SQL text and parameter values one populate query may carry.
MAX_QUERY_BYTES = 16 * 1024


def query_bytes(sql: Any, parameters: Optional[Mapping[str, Any]] = None) -> int:
    size = len(sql.encode()) if isinstance(sql, str) else 0
    for value in (parameters or {}).values():
        size += len(repr(value).encode())
    return size


class SizeGuard:
    """Passes every call to ``client``; ``query`` and ``command`` fail above ``limit`` bytes."""

    def __init__(self, client, limit: int = MAX_QUERY_BYTES):
        self._client = client
        self.limit = limit
        self.largest = 0

    def _check(self, sql, parameters) -> None:
        if isinstance(sql, str) and sql.lstrip().upper().startswith("CREATE "):
            return  # schema DDL: a view's fixed text, which does not grow with the work
        size = query_bytes(sql, parameters)
        self.largest = max(self.largest, size)
        if size > self.limit:
            head = sql[:200] if isinstance(sql, str) else repr(sql)[:200]
            raise AssertionError(f"a populate query of {size} bytes, over {self.limit}: {head}")

    def query(self, query, parameters=None, *args, **kwargs):
        self._check(query, parameters)
        return self._client.query(query, parameters, *args, **kwargs)

    def command(self, cmd, parameters=None, *args, **kwargs):
        self._check(cmd, parameters)
        return self._client.command(cmd, parameters, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._client, name)
