"""Run version 3 Universe queries against the screener (issue #33, milestone M1).

Read-only: one validated ``SELECT`` per call. The query's ``fields`` decide the returned
columns (section 4.4 of ``docs/architecture/strategy-expression-architecture.md``).
"""

from __future__ import annotations

import hashlib
import math
from datetime import date, datetime
from typing import Any

from pydantic import ValidationError
from sigmarail_spec.lang import (
    QUERY_NAMESPACES,
    CheckContext,
    Diagnostic,
    FieldCatalog,
    Query,
    check_query,
    param_specs,
    parse_query,
    screener_catalog,
)

from sigmarail.lang.query_range_sql import (
    HELD_DATE,
    held_rows_range_to_sql,
    query_range_rows_to_sql,
    why_range_can_differ,
)
from sigmarail.lang.query_sql import HELD_TICKER, held_rows_to_sql, query_to_sql
from sigmarail.lang.sql import SqlLoweringError


class UniverseQueryError(ValueError):
    """The request is not a valid version 3 query; ``diagnostics`` says why."""

    def __init__(self, diagnostics: list[dict[str, str]]):
        self.diagnostics = diagnostics
        first = diagnostics[0] if diagnostics else {"path": "$", "message": "invalid query"}
        super().__init__(f"{first['path']}: {first['message']}" + (
            f" (+{len(diagnostics) - 1} more)" if len(diagnostics) > 1 else ""))


def _diag(d: Diagnostic) -> dict[str, str]:
    return {"code": d.code, "path": d.path, "message": d.message}


def _as_date(value: date | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise UniverseQueryError([{"code": "invalid_as_of", "path": "as_of",
                                   "message": f"as_of must be an ISO date, got {value!r}"}]) from exc


def catalog_for(params: dict[str, Any]) -> FieldCatalog:
    """The screener fields plus one ``param`` field per supplied parameter."""
    return FieldCatalog([*screener_catalog(), *param_specs(params)])


def _checked_query(query_json: dict[str, Any] | Query, params: dict[str, Any]) -> Query:
    """Parse and type-check ``query_json`` against the screener and the supplied parameters."""
    if not all(isinstance(k, str) for k in params):
        raise UniverseQueryError([{"code": "invalid_params", "path": "params", "message": "parameter names must be strings"}])
    try:
        query = query_json if isinstance(query_json, Query) else parse_query(query_json)
    except ValidationError as exc:
        raise UniverseQueryError([
            {"code": "invalid_shape", "path": ".".join(str(p) for p in e["loc"]) or "$", "message": e["msg"]}
            for e in exc.errors()
        ]) from exc
    try:
        catalog = catalog_for(params)
    except (TypeError, ValueError) as exc:
        raise UniverseQueryError([{"code": "invalid_params", "path": "params", "message": str(exc)}]) from exc
    problems = check_query(query, catalog)
    if problems:
        raise UniverseQueryError([_diag(d) for d in problems])
    return query


def compile_universe_query(
    query_json: dict[str, Any] | Query, as_of: date | str, params: dict[str, Any] | None = None,
    *, in_order: bool = False,
) -> tuple[Query, str, dict[str, Any]]:
    """Validate ``query_json`` and return the query, its SQL and the SQL parameters.

    ``in_order`` is for a backtest's reads: see :func:`sigmarail.lang.query_sql.query_to_sql`.
    """
    params = dict(params or {})
    query = _checked_query(query_json, params)
    try:
        sql, values = query_to_sql(query, as_of=_as_date(as_of), params=params, in_order=in_order)
    except SqlLoweringError as exc:
        raise UniverseQueryError([{"code": "not_compilable", "path": "$", "message": str(exc)}]) from exc
    return query, sql, values


def bool_fields(query: Query, params: dict[str, Any] | None = None) -> set[str]:
    """The query's output fields whose expression is true/false.

    ClickHouse stores the screener's flags (``breakout_signal``, ``price_above_sma50d``,
    ...) as ``UInt8``, so their rows hold 1 and 0. A rule tests a field for true/false,
    and the runtime does not read 1 as true, so these values are returned as booleans.
    """
    catalog = catalog_for(dict(params or {}))
    out = set()
    for name, expr in query.fields.items():
        typed = expr.check(CheckContext(catalog, QUERY_NAMESPACES, "sql"), f"fields.{name}")
        if typed is not None and typed.type == "bool":
            out.add(name)
    return out


def sql_hash(sql: str) -> str:
    """Identity of the compiled statement text (parameter values are not included)."""
    return "sha256:" + hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _json_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _rows(query: Query, params: dict[str, Any] | None, result: Any,
          keys: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """The result as one dict per row; ``keys`` are the columns the statement returns before the fields."""
    names = [*keys, *query.fields]
    # An empty result carries no column names: a day with no Universe members is not an error.
    if (result.result_rows or result.column_names) and list(result.column_names) != names:
        raise RuntimeError(f"ClickHouse returned columns {list(result.column_names)}, expected {names}")
    flags = bool_fields(query, params)
    return [{k: (None if v is None else bool(v)) if k in flags else _json_value(v) for k, v in zip(names, row)}
            for row in result.result_rows]


def execute_universe_query(
    query_json: dict[str, Any] | Query, as_of: date | str, params: dict[str, Any] | None = None, client=None,
    *, in_order: bool = False,
) -> dict[str, Any]:
    """Validate, run and return ``{"rows": [...], "sql_hash": "sha256:..."}``."""
    query, sql, values = compile_universe_query(query_json, as_of, params, in_order=in_order)
    if client is None:
        from sigmarail.database import get_client

        client = get_client()
    result = client.query(sql, parameters=values)
    return {"rows": _rows(query, params, result), "sql_hash": sql_hash(sql)}


def run_held_rows_query(
    query_json: dict[str, Any] | Query, as_of: date | str, tickers: list[str],
    params: dict[str, Any] | None = None, client=None, *, in_order: bool = False,
) -> list[dict[str, Any]]:
    """The query's fields for ``tickers`` on ``as_of``, ranked against the Universe population.

    ADR 0041: each ``rank`` places a ticker that fails ``where`` among the rows that pass it,
    without changing their ranks. One row per ticker that has a screener row, by ticker.
    """
    params = dict(params or {})
    query = _checked_query(query_json, params)
    if not tickers:
        return []
    try:
        sql, values = held_rows_to_sql(query, as_of=_as_date(as_of), tickers=list(tickers), params=params,
                                       in_order=in_order)
    except SqlLoweringError as exc:
        raise UniverseQueryError([{"code": "not_compilable", "path": "$", "message": str(exc)}]) from exc
    if client is None:
        from sigmarail.database import get_client

        client = get_client()
    return _rows(query, params, client.query(sql, parameters=values))


def why_not_by_range(query_json: dict[str, Any] | Query, params: dict[str, Any] | None = None) -> str | None:
    """Why the query's rows can't be read for many sessions in one statement; ``None`` when they can.

    The range statements must return exactly what the per-date ones do (ADR 0158). A query they
    can't be written for, or whose values could differ, is read per date.
    """
    params = dict(params or {})
    query = _checked_query(query_json, params)
    reason = why_range_can_differ(query)
    if reason is not None:
        return reason
    day = date(2000, 1, 3)  # the statements' text doesn't depend on the dates
    try:
        query_range_rows_to_sql(query, start=day, end=day, params=params)
        held_rows_range_to_sql(query, start=day, end=day, tickers=["A"], params=params)
    except SqlLoweringError as exc:
        return str(exc)
    return None


def run_universe_range(
    query_json: dict[str, Any] | Query, start: date | str, end: date | str, params: dict[str, Any] | None = None,
    *, client: Any,
) -> dict[str, list[tuple[str, dict[str, Any]]]]:
    """``{date: [(ticker, row), ...]}``: the Universe of every session in ``[start, end]``.

    On every date the rows, and their order, are those :func:`execute_universe_query` returns with ``in_order``. A date
    with none is absent.
    """
    params = dict(params or {})
    query = _checked_query(query_json, params)
    sql, values = query_range_rows_to_sql(query, start=_as_date(start), end=_as_date(end), params=params)
    found: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for row in _rows(query, params, client.query(sql, parameters=values), keys=(HELD_DATE, HELD_TICKER)):
        found.setdefault(str(row.pop(HELD_DATE)), []).append((str(row.pop(HELD_TICKER)), row))
    return found


def run_held_rows_range(
    query_json: dict[str, Any] | Query, start: date | str, end: date | str, tickers: list[str],
    params: dict[str, Any] | None = None, *, client: Any,
) -> dict[str, dict[str, dict[str, Any]]]:
    """``{date: {ticker: row}}``: the query's fields for ``tickers`` on every session in ``[start, end]``.

    On every date the rows are those :func:`run_held_rows_query` returns with ``in_order``, and a
    listed ticker that is in the Universe has the row :func:`run_universe_range` returns.
    """
    params = dict(params or {})
    query = _checked_query(query_json, params)
    sql, values = held_rows_range_to_sql(
        query, start=_as_date(start), end=_as_date(end), tickers=list(tickers), params=params)
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for row in _rows(query, params, client.query(sql, parameters=values), keys=(HELD_DATE, HELD_TICKER)):
        found.setdefault(str(row.pop(HELD_DATE)), {})[str(row.pop(HELD_TICKER))] = row
    return found


def run_universe_query(
    query_json: dict[str, Any] | Query, as_of: date | str, params: dict[str, Any] | None = None, client=None,
) -> list[dict[str, Any]]:
    """Validate and run a version 3 query for session ``as_of``; return its rows.

    Each row has exactly the query's ``fields`` as keys, in declared order. Raises
    :class:`UniverseQueryError` with diagnostics when the query is invalid.
    """
    return execute_universe_query(query_json, as_of, params, client)["rows"]


def universe_query_request(body: Any, client=None) -> tuple[dict[str, Any], int]:
    """HTTP handler body for ``POST /v3/universe/query``; returns ``(payload, status)``.

    Request ``{"query": {...}, "as_of": "YYYY-MM-DD", "params": {...}}``. Success is 200
    with ``{"rows", "sql_hash"}``; an invalid request is 400 with ``code`` ``invalid_query``
    and ``diagnostics``; a warehouse failure is 502 with ``code`` ``execution_failed``.
    """
    def bad(message: str, diagnostics: list[dict[str, str]] | None = None) -> tuple[dict[str, Any], int]:
        return {"error": message, "code": "invalid_query", "diagnostics": diagnostics or []}, 400

    if not isinstance(body, dict):
        return bad("body must be a JSON object")
    unknown = sorted(set(body) - {"query", "as_of", "params"})
    if unknown:
        return bad(f"unknown request keys: {', '.join(unknown)}")
    if not isinstance(body.get("query"), dict):
        return bad("query must be a version 3 query object")
    if not isinstance(body.get("as_of"), str):
        return bad("as_of must be an ISO date string")
    params = body.get("params", {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return bad("params must be an object")
    try:
        return execute_universe_query(body["query"], body["as_of"], params, client=client), 200
    except UniverseQueryError as exc:
        return bad(str(exc), exc.diagnostics)
    except Exception as exc:  # noqa: BLE001 - a warehouse failure must never read as an empty universe
        return {"error": f"query execution failed: {exc}", "code": "execution_failed"}, 502


__all__ = [
    "UniverseQueryError",
    "catalog_for",
    "compile_universe_query",
    "execute_universe_query",
    "run_held_rows_query",
    "run_held_rows_range",
    "run_universe_query",
    "run_universe_range",
    "sql_hash",
    "universe_query_request",
    "why_not_by_range",
]
