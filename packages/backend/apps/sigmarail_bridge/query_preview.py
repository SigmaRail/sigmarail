"""Preview of a version 3 Universe query at one session (#973).

The one service function behind ``sigmarailQueryPreview``, so Studio and SigmaRail MCP get the
same answer (ADR 0038). It runs the query as a run does, through SigmaRail core's
``sigmarail.universe_v3``: the rows are the query's members on ``as_of`` with exactly its
``fields``. ``total`` counts the rows that pass ``where`` before the query's ``limit``, so a
caller can compare counts across sessions without paging. Read-only; it shares the screen
time limit (#420).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .core_data import _screen_query_client, is_query_time_limit_error, screen_query_time_limit

#: ``row_limit`` for the count: no limit (the largest ``UInt64``).
_NO_LIMIT = 2**64 - 1


def _invalid(message: str, diagnostics: list[dict[str, str]]) -> dict[str, Any]:
    return {"error": message, "code": "invalid_universe_query", "diagnostics": diagnostics}


def query_preview(
    query: dict[str, Any], as_of: date, params: dict[str, Any] | None = None, *, client: Any | None = None,
) -> dict[str, Any]:
    """``{as_of, rows, count, total, sql_hash}`` of ``query`` on ``as_of``, or ``{error, code, ...}``.

    An invalid query answers ``invalid_universe_query`` with its diagnostics (code, path, message).
    """
    from sigmarail.universe_v3 import UniverseQueryError, compile_universe_query, execute_universe_query

    params = dict(params or {})
    try:
        checked, sql, values = compile_universe_query(query, as_of, params)
    except UniverseQueryError as exc:
        return _invalid(str(exc), exc.diagnostics)
    if checked.limit is not None and "row_limit" not in values:
        # Without it the count would run limited and total would silently equal count.
        raise RuntimeError("compiled universe query has no row_limit parameter")
    owned = client is None
    client = client or _screen_query_client()
    try:
        result = execute_universe_query(query, as_of, params, client=client)
        # A query with no limit compiles without LIMIT, so its count is already the total.
        unlimited = {**values, "row_limit": _NO_LIMIT} if checked.limit is not None else values
        # The outer statement sets join_use_nulls itself (ADR 0071 rule 2), as the lowering does.
        total = int(client.query(
            f"SELECT count() FROM ({sql})", parameters=unlimited, settings={"join_use_nulls": 1},
        ).result_rows[0][0])
        return {
            "as_of": as_of.isoformat(),
            "rows": result["rows"],
            "count": len(result["rows"]),
            "total": total,
            "sql_hash": result["sql_hash"],
        }
    except UniverseQueryError as exc:
        return _invalid(str(exc), exc.diagnostics)
    except Exception as exc:
        if is_query_time_limit_error(exc):
            limit = screen_query_time_limit()
            return {"error": f"The query ran past its {limit}-second limit and was stopped.",
                    "code": "query_time_limit", "time_limit_seconds": limit}
        raise
    finally:
        if owned:
            client.close()
