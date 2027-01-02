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

History nodes (ADR 0039, lifted from ADR 0064's deferral by ADR 0114 rule 3). The per-date
statement reads each ticker's sessions from ``history_from(as_of)`` and numbers them from
there, so a value depends on the date only through that warm-up window. The range statement
reads each ticker's sessions once, from ``history_from(start)`` through ``end``, and computes
every history node on every row with a sliding frame of the ``n`` rows ending at it. Where
the frames hold the same rows, the values are equal. They hold the same rows exactly when the
ticker has at least ``rows(node)`` sessions in ``[history_from(date), date]``, the sessions
the per-date statement needs for the node to be known; so each history node the query reads
outside another history node is unknown on a row where that window holds fewer sessions. A
nested node needs no check of its own: the node around it needs its sessions too.

That holds only while every node between two history nodes is unknown when an input is. One
that isn't, such as ``coalesce``, can make the per-date value known in fewer sessions than
``rows(node)``, where the range statement still says unknown. :func:`why_range_can_differ` finds
it, for a reader that needs the per-date values exactly. Equal rows give an equal value to the last
digit where a ``mean``, ``sum`` or ``std`` window adds its values one at a time, oldest session first
(:mod:`.sql`). :func:`query_range_rows_to_sql` and :func:`held_rows_range_to_sql`, which a backtest
reads, do; they equal the per-date statements written with ``in_order``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from sigmarail_spec.lang import (
    HISTORY_TYPES,
    Abs,
    Add,
    AsRaw,
    Count,
    Div,
    Eq,
    Gt,
    Gte,
    In,
    Lag,
    Lit,
    Lt,
    Lte,
    Max,
    Min,
    Mul,
    Neq,
    Node,
    Not,
    Pow,
    Query,
    Ref,
    Since,
    Sub,
    ValueAt,
    Window,
)
from sqlglot import exp

from .query_sql import (
    HELD_FLAG,
    HELD_TICKER,
    SESSION_COLUMN,
    SOURCE_TABLES,
    TABLE_ALIAS,
    _basis_resolver,
    _History,
    _is_ticker,
    _placeholder,
    _refuse_history_siblings,
    _roots,
    _select_from,
    _subquery,
    _walk,
    history_column,
    history_days,
    history_from,
    history_layers,
    history_names,
    history_reach_of,
    join_siblings,
    resolve_limit,
    sibling_column,
    sibling_reads,
    spine_key,
    spine_source,
    with_join_nulls,
)
from .sql import HistorySeries, SqlLoweringError, SqlParams, history_key, lower

KEY_COLUMN = "_key_{}"
POSITION_COLUMN = "position"
GUARD_COLUMN = "_guarded_{}"
FIELD_COLUMN = "_field_{}"
HELD_DATE = "_sigmarail_date"

#: Nodes that are unknown whenever an input is, so the history around one needs every session the
#: history inside it does. ``all``, ``any``, ``if``, ``coalesce`` and ``is_known`` are not.
STRICT_TYPES: tuple[type[Node], ...] = (
    Lit, Ref, Gt, Gte, Lt, Lte, Eq, Neq, In, Not, Add, Sub, Mul, Div, Min, Max, Abs, Pow, AsRaw)
#: History nodes that pick or count sessions, so their value doesn't depend on the order of the rows.
EXACT_HISTORY_TYPES: tuple[type[Node], ...] = (Lag, Count, Since, ValueAt)
#: Windows that pick a value, and those both statements add up in the same order.
EXACT_WINDOWS = ("max", "min", "mean", "sum", "std")


def has_history(query: Query) -> bool:
    """Whether ``query`` reads history nodes (ADR 0039)."""
    return any(isinstance(node, HISTORY_TYPES) for root in _roots(query) for node in _walk(root))


def why_range_can_differ(query: Query) -> str | None:
    """Why a range statement's values could differ from the per-date ones; ``None`` when they can't.

    Only what is known to be identical passes (the lists above), so a node added to the language
    is read per date until it is put on one of them.
    """
    for node in (n for root in _roots(query) for n in _walk(root) if isinstance(n, HISTORY_TYPES)):
        if not (isinstance(node, EXACT_HISTORY_TYPES) or isinstance(node, Window) and node.fn in EXACT_WINDOWS):
            return f"it reads {node.describe()}, which can differ in the last digit"
        between = _hides_unknown(node)
        if between is not None:
            return (f"it looks back over sessions at “{between.title}”, which can be known "
                    "before the stock has every session looked back at inside it")
    return None


def _hides_unknown(node: Node) -> Node | None:
    """The first node below ``node`` that has history inside it and isn't one of ``STRICT_TYPES``."""
    for _, child in node.children():
        if isinstance(child, HISTORY_TYPES) or not any(isinstance(n, HISTORY_TYPES) for n in _walk(child)):
            continue  # a history node is checked as the outer one of its own inputs
        found = child if not isinstance(child, STRICT_TYPES) else _hides_unknown(child)
        if found is not None:
            return found
    return None


def _outer_history(roots: list[Node]) -> dict[str, Node]:
    """History nodes reached from ``roots`` without passing through another history node."""
    found: dict[str, Node] = {}

    def visit(node: Node) -> None:
        if isinstance(node, HISTORY_TYPES):
            found.setdefault(history_key(node), node)
            return
        for _, child in node.children():
            visit(child)

    for root in roots:
        visit(root)
    return found


def _range_history_source(
    query: Query, history: _History, column: Any, bag: SqlParams, basis: Any, reach: int,
    also: Callable[[], exp.Expression] | None = None, *, in_order: bool = False,
) -> tuple[exp.Expression, HistorySeries, bool]:
    """Each ticker's sessions in the range and its warm-up, every history node computed, aliased ``s``.

    The series' ``computed`` maps each outer history node to its checked column. The last value is
    whether component tables were joined to read the sessions (:func:`.query_sql.spine_source`).
    """
    names = history_names(query, basis)
    col = history_column
    stock, day = col(spine_key()), col("date")
    number = exp.Window(
        this=exp.Anonymous(this="row_number"), partition_by=[stock.copy()],
        order=exp.Order(expressions=[exp.Ordered(this=day.copy(), desc=False)]),
    )
    def sessions(day: exp.Expression) -> exp.Expression:
        return exp.and_(exp.GTE(this=day, expression=_placeholder("history_from", "Date")),
                        exp.LTE(this=day.copy(), expression=_placeholder("range_end", "Date")))

    table, components = spine_source(query, _roots(query), column=column, bag=bag, basis=basis, rows=sessions,
                                     returned=_in_range, also=also)
    base = _select_from([*(col(n) for n in names), exp.alias_(number, SESSION_COLUMN, quoted=True)], table)
    names.append(SESSION_COLUMN)
    source = _subquery(base.where(sessions(day.copy())))
    # Every node is computed on every row with a sliding frame (none is "latest"), so the
    # series' total is never read; the session number stands in for it.
    series = HistorySeries(stock=stock, date=day, session=col(SESSION_COLUMN), total=col(SESSION_COLUMN),
                           sessions=history.sessions, latest=set(), in_order=in_order)
    source = history_layers(history, source, names, series, column, bag, basis)

    days = bag.add_count(history_days(reach))
    projections: list[exp.Expression] = [col(n) for n in names]
    for i, (key, node) in enumerate(_outer_history(_roots(query)).items()):
        rows = history.rows(node)
        # The earliest of the node's last ``rows`` sessions is inside this date's warm-up window.
        earliest = exp.Window(
            this=exp.Anonymous(this="min", expressions=[day.copy()]), partition_by=[stock.copy()],
            order=exp.Order(expressions=[exp.Ordered(this=day.copy(), desc=False)]),
            spec=exp.WindowSpec(kind="ROWS", start=bag.add_count(rows - 1), start_side="PRECEDING",
                                end="CURRENT ROW"),
        )
        held = exp.and_(
            exp.GTE(this=col(SESSION_COLUMN), expression=bag.add_count(rows)),
            exp.GTE(this=earliest, expression=exp.Anonymous(this="subtractDays", expressions=[day.copy(), days.copy()])),
        )
        name = GUARD_COLUMN.format(i)
        projections.append(exp.alias_(
            exp.Case(ifs=[exp.If(this=held, true=series.computed[key].copy())], default=exp.Null()), name, quoted=True))
        series.computed[key] = col(name)
    return _subquery(_select_from(projections, source)), series, components


def _in_range(day: exp.Expression) -> exp.Expression:
    return exp.Between(this=day, low=_placeholder("range_start", "Date"), high=_placeholder("range_end", "Date"))


class _RangeLowering:
    """The source and expression lowering of a query over ``[range_start, range_end]``.

    ``roots`` are the expressions the statement computes, and ``listed`` the tickers whose rows it
    returns even when they fail ``where``.
    """

    def __init__(self, query: Query, params: dict[str, Any] | None, roots: list[Node], *,
                 warm_up_sessions: int = 0, listed: list[str] | None = None, in_order: bool = False) -> None:
        self.query = query
        self.params = dict(params or {})
        if query.from_ not in SOURCE_TABLES:
            raise SqlLoweringError(f"unsupported query source {query.from_!r}")
        self.bag = SqlParams()
        self.basis = _basis_resolver(self.params)
        self.history = _History(query, self.params)
        self.reach = max(warm_up_sessions, history_reach_of(self.history))
        _refuse_history_siblings(query)
        self.roots = roots
        self.series: HistorySeries | None = None
        self._listed, self._held = listed, None
        also = None if listed is None else self.held
        if self.history.nodes:
            self.source, self.series, self.components = _range_history_source(
                query, self.history, self._column, self.bag, self.basis, self.reach, also, in_order=in_order)
        else:
            self.source, self.components = spine_source(
                query, roots, column=self._column, bag=self.bag, basis=self.basis, rows=_in_range, also=also)
        self.day = exp.column("date", table=TABLE_ALIAS)

    def held(self) -> exp.Expression:
        """Whether a row's ticker is a listed one. The list becomes a parameter at the first use."""
        if self._held is None:
            self._held = exp.Anonymous(this="has", expressions=[
                self.bag.add_list(list(self._listed or [])), exp.column("ticker", table=TABLE_ALIAS)])
        return self._held.copy()

    def _column(self, ref) -> exp.Expression:
        if ref.ns == "row":
            return sibling_column(ref.field)
        if ref.ns == "param":
            if ref.field not in self.params:
                raise SqlLoweringError(f"parameter {ref.field!r} was not supplied")
            return self.bag.add(self.params[ref.field])
        raise SqlLoweringError(f"{ref.ns}.{ref.field} cannot be resolved in a query")

    def lower(self, node: Any, population: exp.Expression | None = None) -> exp.Expression:
        return lower(node, column=self._column, params=self.bag, population=population, basis=self.basis,
                     series=self.series, rank_partition=(self.day.copy(),))[0]

    def in_range(self) -> exp.Expression:
        return _in_range(self.day.copy())

    def where(self) -> exp.Expression:
        if self.query.where is None:
            return self.in_range()
        return exp.and_(self.in_range(), exp.Paren(this=self.lower(self.query.where)))

    def join(self, select: exp.Select) -> tuple[exp.Select, bool]:
        """``select`` with the sibling tables joined, and whether the statement joins any table."""
        reads = sibling_reads(self.query, self.roots)
        select = join_siblings(select, reads, _in_range)
        return select, bool(reads) or self.components

    def values(self, start: date, end: date) -> dict[str, Any]:
        values = {**self.bag.values, "range_start": start.isoformat(), "range_end": end.isoformat()}
        if self.series is not None:
            values["history_from"] = history_from(start, self.reach).isoformat()
        return values


def _check_range(start: date, end: date) -> None:
    if end < start:
        raise SqlLoweringError(f"range end {end} is before its start {start}")


def query_range_to_sql(
    query: Query, *, start: date, end: date, params: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """SQL returning ``(date, ticker, position)`` for every session in ``[start, end]``.

    ``position`` is the row's 1-based place under ``order_by`` and the ``ticker`` tie-break;
    rows after ``limit`` are not returned. The query should pass ``check_query``; ``param``
    references are bound from ``params``. Fields are not computed: membership needs none.
    """
    return _range_statement(query, start=start, end=end, params=params, fields=False)


def query_range_rows_to_sql(
    query: Query, *, start: date, end: date, params: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """SQL returning each session's Universe rows with the query's fields, for ``[start, end]``.

    The columns are ``HELD_DATE``, ``HELD_TICKER`` and the fields, ordered by date and then by the
    query's own order. On every date the rows, their order and their values are those
    ``query_to_sql`` returns for that ``as_of`` with ``in_order``: the population, order and limit are
    :func:`query_range_to_sql`'s, and a field's ranks are over the rows that pass ``where``.
    """
    return _range_statement(query, start=start, end=end, params=params, fields=True)


def _range_statement(query: Query, *, start: date, end: date, params: dict[str, Any] | None,
                     fields: bool) -> tuple[str, dict[str, Any]]:
    _check_range(start, end)
    membership = [*([query.where] if query.where is not None else []), *(k.expr for k in query.order_by)]
    lo = _RangeLowering(query, params, _roots(query) if fields else membership, in_order=fields)
    # ``where`` is lowered before the keys, so the parameters keep their names and the
    # statement text, the ``sql_hash`` of a stored mask, stays (ADR 0051 rule 5).
    where = lo.where()
    keys = [(lo.lower(k.expr), k.direction == "desc") for k in query.order_by]
    if not (query.order_by and _is_ticker(query.order_by[-1].expr)):
        keys.append((exp.column("ticker", table=TABLE_ALIAS), False))
    # A field can have any name, ``date`` and ``position`` included, so with fields the statement's
    # own columns have names no field has, and the fields get their names in the last SELECT.
    day, ticker = (HELD_DATE, HELD_TICKER) if fields else ("date", "ticker")
    place = f"_{POSITION_COLUMN}" if fields else POSITION_COLUMN
    carried = [(FIELD_COLUMN.format(i), name, lo.lower(node))
               for i, (name, node) in enumerate(query.fields.items())] if fields else []
    inner = exp.Select(expressions=[
        exp.alias_(lo.day.copy(), day, quoted=True),
        exp.alias_(exp.column("ticker", table=TABLE_ALIAS), ticker, quoted=True),
        *(exp.alias_(key, KEY_COLUMN.format(i), quoted=True) for i, (key, _) in enumerate(keys)),
        *(exp.alias_(value, column, quoted=True) for column, _, value in carried),
    ]).from_(lo.source).where(where)
    inner, joined = lo.join(inner)

    order = exp.Order(expressions=[
        exp.Ordered(this=exp.column(KEY_COLUMN.format(i), quoted=True), desc=desc, nulls_first=False)
        for i, (_, desc) in enumerate(keys)
    ])
    position = exp.Window(this=exp.Anonymous(this="row_number"),
                          partition_by=[exp.column(day, quoted=True)], order=order)
    ranked = exp.Select(expressions=[
        exp.column(day, quoted=True), exp.column(ticker, quoted=True),
        exp.alias_(position, place, quoted=True),
        *(exp.column(column, quoted=True) for column, _, _ in carried),
    ]).from_(exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier("k"))))

    outer = exp.Select(expressions=[
        exp.column(day, quoted=True), exp.column(ticker, quoted=True),
        *([] if fields else [exp.column(place, quoted=True)]),
        *(exp.alias_(exp.column(column, quoted=True), name, quoted=True) for column, name, _ in carried),
    ]).from_(exp.Subquery(this=ranked, alias=exp.TableAlias(this=exp.to_identifier("r"))))
    values = lo.values(start, end)
    limit = resolve_limit(query, lo.params)
    if limit is not None:
        outer = outer.where(exp.LTE(this=exp.column(place, quoted=True),
                                    expression=_placeholder("row_limit", "UInt64")))
        values["row_limit"] = limit
    outer = outer.order_by(exp.Ordered(this=exp.column(day, quoted=True)),
                           exp.Ordered(this=exp.column(place, quoted=True)))
    if joined:
        outer = with_join_nulls(outer)
    return outer.sql(dialect="clickhouse"), values


def query_range_columns_sql(
    query: Query, columns: dict[str, Node], *, start: date, end: date, params: dict[str, Any] | None = None,
    warm_up_sessions: int = 0,
) -> tuple[str, dict[str, Any]]:
    """SQL returning ``date``, ``ticker`` and each of ``columns`` for every row of every session in the range.

    The rows are those that pass the query's ``where`` (every screener row when it has none);
    ``order_by`` and ``limit`` don't apply and the rows are not ordered. On every date, a
    column's value on a row equals the value ``query_to_sql`` gives a field of the same
    expression on that ``as_of``, history nodes included. ``columns`` may read only what the
    query reads: its expressions decide the history sources and sibling joins.
    ``warm_up_sessions`` is as in ``query_to_sql``: the larger query's ``history_reach``.
    """
    _check_range(start, end)
    roots = [*([query.where] if query.where is not None else []), *columns.values()]
    lo = _RangeLowering(query, params, roots, warm_up_sessions=warm_up_sessions)
    select = exp.Select(expressions=[
        exp.alias_(lo.day.copy(), "date", quoted=True),
        exp.alias_(exp.column("ticker", table=TABLE_ALIAS), "ticker", quoted=True),
        *(exp.alias_(lo.lower(node), name, quoted=True) for name, node in columns.items()),
    ]).from_(lo.source).where(lo.where())
    select, joined = lo.join(select)
    if joined:
        select = with_join_nulls(select)
    return select.sql(dialect="clickhouse"), lo.values(start, end)


def held_rows_range_to_sql(
    query: Query, *, start: date, end: date, tickers: list[str], params: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """SQL for the query's fields of the listed tickers on every session in ``[start, end]``.

    The range form of :func:`sigmarail.lang.query_sql.held_rows_to_sql`: on every date, a listed
    ticker's row is the one that statement returns for that ``as_of``, its ranks placed against
    that date's population (ADR 0041). ``HELD_DATE`` and ``HELD_TICKER`` come before the fields,
    and the rows are ordered by them.
    """
    if not tickers:
        raise SqlLoweringError("held_rows_range_to_sql needs at least one ticker")
    _check_range(start, end)
    lo = _RangeLowering(query, params, _roots(query), listed=tickers, in_order=True)
    ticker = exp.column("ticker", table=TABLE_ALIAS)
    held = lo.held()
    population: exp.Expression | None = None
    where = lo.in_range()
    if query.where is not None:
        # Unknown is not true (ADR 0003): a row whose filter is unknown is not in the population.
        population = exp.Coalesce(this=exp.Paren(this=lo.lower(query.where)), expressions=[exp.false()])
        where = exp.and_(where, exp.Paren(this=exp.or_(population.copy(), held.copy())))
    inner = exp.Select(expressions=[
        exp.alias_(lo.day.copy(), HELD_DATE, quoted=True),
        exp.alias_(ticker, HELD_TICKER, quoted=True),
        exp.alias_(held, HELD_FLAG, quoted=True),
        *(exp.alias_(lo.lower(node, population), name, quoted=True) for name, node in query.fields.items()),
    ]).from_(lo.source).where(where)
    inner, joined = lo.join(inner)
    keys = [exp.column(HELD_DATE, quoted=True), exp.column(HELD_TICKER, quoted=True)]
    outer = (
        exp.Select(expressions=[*keys, *(exp.column(name, quoted=True) for name in query.fields)])
        .from_(exp.Subquery(this=inner))
        .where(exp.column(HELD_FLAG, quoted=True))
        .order_by(*(exp.Ordered(this=key.copy(), desc=False) for key in keys))
    )
    if joined:
        outer = with_join_nulls(outer)
    return outer.sql(dialect="clickhouse"), lo.values(start, end)


__all__ = [
    "HELD_DATE",
    "POSITION_COLUMN",
    "has_history",
    "held_rows_range_to_sql",
    "query_range_columns_sql",
    "query_range_rows_to_sql",
    "query_range_to_sql",
    "why_range_can_differ",
]
