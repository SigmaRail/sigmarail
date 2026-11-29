"""Compile a version 3 query to one ClickHouse ``SELECT`` (ADR 0004, 0010, 0018).

The statement is assembled as a sqlglot tree and rendered with the ClickHouse dialect.
Every value is a typed server-side parameter (``{name: Type}``), including the session
date, parameter values and the row limit; nothing is spliced into SQL text. Columns are
qualified with the table alias so an output name such as ``close`` can never shadow the
stored column of the same name in ``WHERE`` or ``ORDER BY``.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from sigmarail_spec.lang import (
    SCREENER_TABLE,
    EvaluationError,
    Query,
    Ref,
    evaluate,
)
from sqlglot import exp

from .sql import SqlLoweringError, SqlParams, lower

TABLE_ALIAS = "s"
SOURCE_TABLES = {"screener": SCREENER_TABLE}


def _placeholder(name: str, kind: str) -> exp.Placeholder:
    return exp.Placeholder(this=exp.var(name), kind=exp.DataType.build(kind, dialect="clickhouse"))


def _is_ticker(node: Any) -> bool:
    return isinstance(node, Ref) and node.ns == "row" and node.field == "ticker"


def resolve_limit(query: Query, params: dict[str, Any]) -> int | None:
    """The row limit as a non-negative integer, computed from literals and parameters."""
    if query.limit is None:
        return None
    try:
        value = evaluate(query.limit, {("param", k): v for k, v in params.items()})
    except EvaluationError as exc:
        raise SqlLoweringError(f"limit: {exc}") from exc
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SqlLoweringError(f"limit must be a known number, got {value!r}")
    if value < 0 or float(value) != int(value):
        raise SqlLoweringError(f"limit must be a non-negative whole number, got {value!r}")
    return int(value)


def query_to_sql(query: Query, *, as_of: date, params: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Return ClickHouse SQL and its parameter values for ``query`` on session ``as_of``.

    The query should already pass :func:`sigmarail_spec.lang.check_query`. ``param``
    references are bound from ``params``; ``def`` references are not resolvable here.
    Rows are ordered by the declared keys and then by ``ticker`` ascending, which is
    unique per session, so the order is deterministic.
    """
    params = dict(params or {})
    table = SOURCE_TABLES.get(query.from_)
    if table is None:
        raise SqlLoweringError(f"unsupported query source {query.from_!r}")
    bag = SqlParams()

    def column(ref: Ref) -> exp.Expression:
        if ref.ns == "row":
            return exp.column(ref.field, table=TABLE_ALIAS)
        if ref.ns == "param":
            if ref.field not in params:
                raise SqlLoweringError(f"parameter {ref.field!r} was not supplied")
            return bag.add(params[ref.field])
        raise SqlLoweringError(f"{ref.ns}.{ref.field} cannot be resolved in a query")

    def lo(node: Any) -> exp.Expression:
        return lower(node, column=column, params=bag)[0]

    projections = [exp.alias_(lo(e), name, quoted=True) for name, e in query.fields.items()]
    session = exp.EQ(this=exp.column("date", table=TABLE_ALIAS), expression=_placeholder("as_of", "Date"))
    where: exp.Expression = session
    if query.where is not None:
        where = exp.and_(session, exp.Paren(this=lo(query.where)))
    keys = [exp.Ordered(this=lo(k.expr), desc=k.direction == "desc", nulls_first=False) for k in query.order_by]
    if not (query.order_by and _is_ticker(query.order_by[-1].expr)):
        keys.append(exp.Ordered(this=exp.column("ticker", table=TABLE_ALIAS), desc=False, nulls_first=False))

    source = exp.Final(this=exp.Table(this=exp.to_identifier(table), alias=exp.TableAlias(this=exp.to_identifier(TABLE_ALIAS))))
    tree = exp.Select(expressions=projections).from_(source).where(where).order_by(*keys)
    values = {**bag.values, "as_of": as_of.isoformat()}
    limit = resolve_limit(query, params)
    if limit is not None:
        tree = tree.limit(_placeholder("row_limit", "UInt64"))
        values["row_limit"] = limit
    return tree.sql(dialect="clickhouse"), values


__all__ = ["SOURCE_TABLES", "TABLE_ALIAS", "query_to_sql", "resolve_limit"]
