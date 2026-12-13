"""The Universe funnel of a version 3 document on one decision date (ADR 0054 rule 3, #272).

One live scan of the screener evaluates every line of the Universe ``where`` on every row of
the date, without short-circuiting. The lines are the items of a top-level ``all``, or the whole
``where`` when it is anything else. Each line becomes an output field of one derived query that
has no ``where``, and the query is lowered by the same SQL lowering as a run (``query_to_sql``),
so ``window``, ``lag``, ``as_raw`` and every other node are evaluated exactly as a run evaluates
them. A line's value per row is true, false or unknown (SQL NULL, ADR 0003).

Per line, in document order, the funnel gives:
- ``after``: the rows left once it and every earlier line are applied;
- ``removes_alone``: the rows only this line removes, meaning every other line is true and this
  one is not;
- ``redundant``: whether ``removes_alone`` is zero;
- ``true``, ``false`` and ``unknown``: its values over every scanned row.

Nothing is sampled and nothing is stored (ADR 0064: no stored condition results, no
run-supplied values, no per-date series).

Cost: a run reads history only for tickers that pass the history-free parts of ``where``. The
funnel needs every line's value on every row, so a document with history lines reads every
ticker's sessions. The values are the same, since history reads only a ticker's own rows; only
the scan is wider. The screen time limit bounds it (#420). A line inside a nested ``any`` or
``not`` is counted as one line: per-leaf counts need ADR 0054 rule 2's condition tree, which
ADR 0064 defers.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sigmarail_spec.lang import All, parse_query
from sigmarail_spec.lang.nodes import Node

from sigmarail.lang.query_sql import history_reach, query_to_sql, resolve_limit
from sigmarail.lang.sql import SqlLoweringError
from sigmarail.universe_v3 import UniverseQueryError, _as_date
from sigmarail.universe_v3_results import _client, document_query

LINE_FIELD = "line_{}"


def where_lines(where: Node | None, prefix: str = "universe.query") -> list[tuple[str, Node]]:
    """The ``where``'s lines with their paths: the items of a top-level ``all``, else itself.

    ``prefix`` is the query's path: a strategy document's ``universe.query`` by default, empty
    for a query on its own.
    """
    at = f"{prefix}.where" if prefix else "where"
    if where is None:
        return []
    if isinstance(where, All):
        return [(f"{at}.items[{i}]", item) for i, item in enumerate(where.items)]
    return [(at, where)]


def funnel_sql(document: Mapping[str, Any], as_of: Any) -> tuple[list[dict[str, Any]], str, dict[str, Any], int | None]:
    """The lines, the one-scan SQL and its values, and the query's row limit.

    The derived query returns ``ticker`` and one field per line for every screener row on
    ``as_of``; it has no ``where``, ``order_by`` or ``limit``.
    """
    query_json, params = document_query(document)
    query = parse_query(query_json)
    lines = where_lines(query.where)
    derived = parse_query({
        "type": "query", "version": 3, "from": query_json["from"],
        "fields": {"ticker": query_json["fields"]["ticker"],
                   **{LINE_FIELD.format(i): node.model_dump(mode="json", by_alias=True)
                      for i, (_, node) in enumerate(lines)}},
    })
    try:
        # Judged on the warm-up the whole query reads, as a run reads it.
        sql, values = query_to_sql(derived, as_of=_as_date(as_of), params=params,
                                   warm_up_sessions=history_reach(query, params))
        limit = resolve_limit(query, params)
    except SqlLoweringError as exc:
        raise UniverseQueryError([{"code": "not_compilable", "path": "universe.query", "message": str(exc)}]) from exc
    described = [{"path": path, "text": node.describe()} for path, node in lines]
    return described, sql, values, limit


def _truth(value: Any) -> bool | None:
    return None if value is None else bool(value)


def count_funnel(lines: list[dict[str, Any]], rows: list[tuple[bool | None, ...]], limit: int | None) -> dict[str, Any]:
    """The funnel counts from each row's line values (true, false or None for unknown)."""
    out = []
    passing = [True] * len(rows)
    for i, line in enumerate(lines):
        values = [row[i] for row in rows]
        passing = [ok and v is True for ok, v in zip(passing, values)]
        alone = sum(1 for row in rows if row[i] is not True and all(v is True for j, v in enumerate(row) if j != i))
        out.append({
            **line,
            "after": sum(passing),
            "removes_alone": alone,
            "redundant": alone == 0,
            "true": sum(1 for v in values if v is True),
            "false": sum(1 for v in values if v is False),
            "unknown": sum(1 for v in values if v is None),
        })
    matched = sum(passing) if lines else len(rows)
    return {
        "rows_scanned": len(rows),
        "lines": out,
        "matched": matched,
        "limit": limit,
        "members": matched if limit is None else min(matched, limit),
    }


def universe_funnel(document: Mapping[str, Any], as_of: Any, *, client: Any | None = None) -> dict[str, Any]:
    """The funnel of ``document``'s Universe ``where`` on ``as_of``, from one screener scan.

    Raises :class:`UniverseQueryError` with diagnostics before reading ClickHouse when the
    document's Universe query is not valid. ``members`` is ``matched`` capped by the query's
    ``limit``: the members a run would take on that date.
    """
    lines, sql, values, limit = funnel_sql(document, as_of)
    result = _client(client).query(sql, parameters=values)
    names = ["ticker", *(LINE_FIELD.format(i) for i in range(len(lines)))]
    if (result.result_rows or result.column_names) and list(result.column_names) != names:
        raise RuntimeError(f"ClickHouse returned columns {list(result.column_names)}, expected {names}")
    rows = [tuple(_truth(v) for v in row[1:]) for row in result.result_rows]
    return {"as_of": _as_date(as_of).isoformat(), **count_funnel(lines, rows, limit)}


__all__ = ["count_funnel", "funnel_sql", "universe_funnel", "where_lines"]
