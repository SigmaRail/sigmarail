"""Lower a version 3 query over a date range: one statement, every session (ADR 0051 rule 4).

The range statement is defined by the per-date statement: on every date in the range, the
rows it returns, and their order, equal what :func:`sigmarail.lang.query_sql.query_to_sql`
returns for that ``as_of``.

* ``where`` filters the screener rows of every date in the range (unknown is not true).
* ``rank`` is partitioned by date over the rows that pass ``where`` (ADR 0034).
* The ``order_by`` keys, with the implicit ``ticker asc`` tie-break, are computed per row in
  an inner statement; ``row_number()`` over each date in that order is the 1-based
  ``position``. A window function can't sit inside another's ``ORDER BY``, so the keys are
  columns of the inner statement. Unknown keys sort last, as in the per-date statement.
* ``limit`` keeps the rows whose ``position`` is at most the limit, on each date.
* A sibling table the query reads is joined to the inner statement on ``(ticker, date)``
  over the range, as the per-date statement joins it on its session (ADR 0071 rule 2).

Queries with history nodes (ADR 0039) are not lowered yet: their per-date warm-up window
(``history_from``) differs on every date, and the range form of that rule is the next
stage of #257. :func:`range_supported` says whether a query can be lowered.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sigmarail_spec.lang import HISTORY_TYPES, Query
from sqlglot import exp

from .query_sql import (
    SOURCE_TABLES, TABLE_ALIAS, _basis_resolver, _is_ticker, _placeholder, _roots, _walk, join_siblings, resolve_limit,
    sibling_column, sibling_reads, with_join_nulls,
)
from .sql import SqlLoweringError, SqlParams, lower

KEY_COLUMN = "_key_{}"
POSITION_COLUMN = "position"


def range_supported(query: Query) -> bool:
    """Whether :func:`query_range_to_sql` can lower ``query`` (no history nodes yet)."""
    return not any(isinstance(node, HISTORY_TYPES) for root in _roots(query) for node in _walk(root))


def query_range_to_sql(
    query: Query, *, start: date, end: date, params: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """SQL returning ``(date, ticker, position)`` for every session in ``[start, end]``.

    ``position`` is the row's 1-based place under ``order_by`` and the ``ticker`` tie-break;
    rows after ``limit`` are not returned. The query should pass ``check_query``; ``param``
    references are bound from ``params``. Fields are not computed: membership needs none.
    """
    if not range_supported(query):
        raise SqlLoweringError("range lowering of queries with history nodes is not implemented yet (#257)")
    if end < start:
        raise SqlLoweringError(f"range end {end} is before its start {start}")
    params = dict(params or {})
    table = SOURCE_TABLES.get(query.from_)
    if table is None:
        raise SqlLoweringError(f"unsupported query source {query.from_!r}")
    bag = SqlParams()
    basis = _basis_resolver(params)

    def column(ref) -> exp.Expression:
        if ref.ns == "row":
            return sibling_column(ref.field)
        if ref.ns == "param":
            if ref.field not in params:
                raise SqlLoweringError(f"parameter {ref.field!r} was not supplied")
            return bag.add(params[ref.field])
        raise SqlLoweringError(f"{ref.ns}.{ref.field} cannot be resolved in a query")

    day = exp.column("date", table=TABLE_ALIAS)
    by_date = (day.copy(),)

    def lo(node: Any) -> exp.Expression:
        return lower(node, column=column, params=bag, basis=basis, rank_partition=by_date)[0]

    source = exp.Final(this=exp.Table(this=exp.to_identifier(table),
                                      alias=exp.TableAlias(this=exp.to_identifier(TABLE_ALIAS))))
    in_range = exp.Between(this=day.copy(), low=_placeholder("range_start", "Date"),
                           high=_placeholder("range_end", "Date"))
    where: exp.Expression = in_range
    if query.where is not None:
        where = exp.and_(in_range, exp.Paren(this=lo(query.where)))

    keys = [(lo(k.expr), k.direction == "desc") for k in query.order_by]
    if not (query.order_by and _is_ticker(query.order_by[-1].expr)):
        keys.append((exp.column("ticker", table=TABLE_ALIAS), False))
    inner = exp.Select(expressions=[
        exp.alias_(day.copy(), "date", quoted=True),
        exp.alias_(exp.column("ticker", table=TABLE_ALIAS), "ticker", quoted=True),
        *(exp.alias_(key, KEY_COLUMN.format(i), quoted=True) for i, (key, _) in enumerate(keys)),
    ]).from_(source).where(where)
    membership = [*([query.where] if query.where is not None else []), *(k.expr for k in query.order_by)]
    reads = sibling_reads(query, membership)
    inner = join_siblings(inner, reads, lambda d: exp.Between(
        this=d, low=_placeholder("range_start", "Date"), high=_placeholder("range_end", "Date")))

    order = exp.Order(expressions=[
        exp.Ordered(this=exp.column(KEY_COLUMN.format(i), quoted=True), desc=desc, nulls_first=False)
        for i, (_, desc) in enumerate(keys)
    ])
    position = exp.Window(this=exp.Anonymous(this="row_number"),
                          partition_by=[exp.column("date", quoted=True)], order=order)
    ranked = exp.Select(expressions=[
        exp.column("date", quoted=True), exp.column("ticker", quoted=True),
        exp.alias_(position, POSITION_COLUMN, quoted=True),
    ]).from_(exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier("k"))))

    outer = exp.Select(expressions=[
        exp.column("date", quoted=True), exp.column("ticker", quoted=True), exp.column(POSITION_COLUMN, quoted=True),
    ]).from_(exp.Subquery(this=ranked, alias=exp.TableAlias(this=exp.to_identifier("r"))))
    values = {**bag.values, "range_start": start.isoformat(), "range_end": end.isoformat()}
    limit = resolve_limit(query, params)
    if limit is not None:
        outer = outer.where(exp.LTE(this=exp.column(POSITION_COLUMN, quoted=True),
                                    expression=_placeholder("row_limit", "UInt64")))
        values["row_limit"] = limit
    outer = outer.order_by(exp.Ordered(this=exp.column("date", quoted=True)),
                           exp.Ordered(this=exp.column(POSITION_COLUMN, quoted=True)))
    if reads:
        outer = with_join_nulls(outer)
    return outer.sql(dialect="clickhouse"), values


__all__ = ["POSITION_COLUMN", "query_range_to_sql", "range_supported"]
