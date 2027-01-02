"""Compile a version 3 query to one ClickHouse ``SELECT`` (ADR 0004, 0010, 0018).

The statement is assembled as a sqlglot tree and rendered with the ClickHouse dialect.
Every value is a typed server-side parameter (``{name: Type}``), including the session
date, parameter values and the row limit; nothing is spliced into SQL text. Columns are
qualified with the table alias so an output name such as ``close`` can never shadow the
stored column of the same name in ``WHERE`` or ``ORDER BY``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from sigmarail_spec.lang import (
    AS_RAW_RATIO,
    HISTORY_TYPES,
    MAX_HISTORY_SESSIONS,
    SCREENER_TABLE,
    All,
    AsRaw,
    CheckContext,
    EvaluationError,
    FieldCatalog,
    Lag,
    Node,
    Query,
    Rank,
    Ref,
    evaluate,
    history_lookback,
    literal_sessions,
    param_specs,
    screener_catalog,
)
from sigmarail_spec.lang.query import unsupported_look_back_reads
from sigmarail_spec.lang.screener import (
    screener_component,
    screener_field_tables,
    screener_join_key,
    screener_row_table,
    stock_key,
)
from sqlglot import exp

from .sql import HistorySeries, SqlLoweringError, SqlParams, history_key, lower

TABLE_ALIAS = "s"
SOURCE_TABLES = {"screener": SCREENER_TABLE}


def sibling_alias(table: str) -> str:
    """Alias of a sibling table joined to the spine (ADR 0071 rule 2).

    Named after the table, never after its place in a list, so admitting another table or
    column (rule 5) leaves the statement, and the ``sql_hash``, of a mask that doesn't read it alone.
    """
    return "j_" + table.removeprefix("screener_")

SESSION_COLUMN = "_session"
"""Per-ticker session number in a history query; ``_`` can't start a field name, so no clash."""

TOTAL_COLUMN = "_sessions"
"""Sessions read for the ticker, which is the data date's ``_session``."""

HISTORY_COLUMN = "_history_{}"
"""Column of the n-th history node computed in a history query."""


def history_from(as_of: date, sessions: int) -> date:
    """First calendar date read so a ticker has ``sessions`` sessions through ``as_of``.

    US markets have about 252 sessions in 365 days (ratio 1.45). Reading 1.5 calendar days
    per session plus 30 days leaves room for holidays and short halts. A ticker missing more
    sessions than that has too few rows, so its history is unknown, never shorter (ADR 0003).
    """
    return as_of - timedelta(days=history_days(sessions))


def history_days(sessions: int) -> int:
    """Calendar days :func:`history_from` reads before the data date for ``sessions`` sessions."""
    return (sessions * 3 + 1) // 2 + 30


def _basis_resolver(params: dict[str, Any]):
    """The price basis of a query node, for ``as_raw`` (ADR 0043), from the screener and the params."""
    catalog = FieldCatalog([*screener_catalog(), *param_specs(params)])

    def basis(node: Node) -> str:
        typed = node.check(CheckContext(catalog, frozenset({"row", "param"}), "sql"))
        if typed is None:
            raise SqlLoweringError(f"as_raw: {node.describe()} does not check against the screener")
        return typed.basis

    return basis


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


def _roots(query: Query) -> list[Node]:
    return [*query.fields.values(), *([query.where] if query.where is not None else []),
            *(k.expr for k in query.order_by)]


def _walk(node: Node):
    yield node
    for _, child in node.children():
        yield from _walk(child)


class _History:
    """The history nodes of a query, in dependency order, with their resolved session counts."""

    def __init__(self, query: Query, params: dict[str, Any]) -> None:
        self.params = params
        self.nodes: dict[str, Node] = {}
        self.depth: dict[str, int] = {}
        self.nested: set[str] = set()
        for root in _roots(query):
            self._collect(root)
        for root in _roots(query):
            total = history_lookback(root, self._param_sessions)
            if total > MAX_HISTORY_SESSIONS:
                raise SqlLoweringError(f"nested history looks back {total} sessions; "
                                       f"the most is {MAX_HISTORY_SESSIONS}")

    def _collect(self, node: Node, inside: bool = False) -> int:
        history = isinstance(node, HISTORY_TYPES)
        below = max((self._collect(child, inside or history) for name, child in node.children()
                     if not (history and name == "sessions")), default=0)
        if not history:
            return below
        key = history_key(node)
        self.nodes.setdefault(key, node)
        self.depth[key] = below + 1
        if inside:
            self.nested.add(key)
        return below + 1

    @property
    def latest(self) -> set[str]:
        """Nodes read only on the data date's row, not by another history node."""
        return set(self.nodes) - self.nested

    def _param_sessions(self, ref: Ref) -> int:
        if ref.ns != "param" or ref.field not in self.params:
            raise SqlLoweringError(f"sessions parameter {ref.field!r} was not supplied")
        value = self.params[ref.field]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not float(value).is_integer() or not 1 <= value <= MAX_HISTORY_SESSIONS:
            raise SqlLoweringError(f"param.{ref.field} sets history sessions and must be a whole number "
                                   f"from 1 to {MAX_HISTORY_SESSIONS}, got {value!r}")
        return int(value)

    def sessions(self, node: Node) -> int:
        n = literal_sessions(node.sessions)  # type: ignore[attr-defined]
        if n is not None:
            return n
        if isinstance(node.sessions, Ref):  # type: ignore[attr-defined]
            return self._param_sessions(node.sessions)  # type: ignore[attr-defined]
        raise SqlLoweringError(f"{node.type} sessions must be a literal or a parameter")

    def rows(self, node: Node) -> int:
        """Sessions through the data date that ``node`` needs a ticker to have."""
        below = max((self.rows(child) for name, child in node.children()
                     if not (isinstance(node, HISTORY_TYPES) and name == "sessions")), default=1)
        if not isinstance(node, HISTORY_TYPES):
            return below
        return below + self.sessions(node) - (0 if isinstance(node, Lag) else 1)

    def layers(self) -> list[list[tuple[str, Node]]]:
        """History nodes grouped by nesting depth; each layer reads only earlier ones."""
        out: list[list[tuple[str, Node]]] = [[] for _ in range(max(self.depth.values(), default=0))]
        for key, node in self.nodes.items():
            out[self.depth[key] - 1].append((key, node))
        return out


def history_reach_of(history: "_History") -> int:
    """Sessions through the data date the query's history needs a ticker to have; 0 without history."""
    return max((history.rows(n) for n in history.nodes.values()), default=0)


def history_reach(query: Query, params: dict[str, Any] | None = None) -> int:
    """The sessions :func:`history_from` reads for ``query``: what its warm-up window must hold."""
    return history_reach_of(_History(query, dict(params or {})))


def sibling_reads(query: Query, roots: list[Node] | None = None) -> dict[str, list[str]]:
    """``table -> fields`` of each sibling table ``query`` reads, by table name.

    ADR 0071 rule 2: a query joins only the sibling tables it reads, and reads only their
    fields it uses. A field's table is the Spec catalog's (``screener_field_tables``), which
    admits a sibling's columns one by one (rule 5, amended), so a table may be joined for some
    of its columns only. ``roots`` limits the read to some of the query's expressions (the
    range statement computes no fields). ``as_raw`` reads its ratio's fields from the spine
    (ADR 0043), so only ``row`` refs name a sibling field.
    """
    owner = screener_field_tables()
    read: dict[str, list[str]] = {}
    for root in _roots(query) if roots is None else roots:
        for node in _walk(root):
            if isinstance(node, Ref) and node.ns == "row":
                table = owner.get(node.field, SCREENER_TABLE)
                if table != SCREENER_TABLE and node.field not in read.setdefault(table, []):
                    read[table].append(node.field)
    return {t: read[t] for t in sorted(read)}


def sibling_column(field: str) -> exp.Expression:
    """The spine's or a joined sibling's column for a ``row`` field."""
    table = screener_field_tables().get(field, SCREENER_TABLE)
    return exp.column(field, table=TABLE_ALIAS if table == SCREENER_TABLE else sibling_alias(table))


def component_reads(names: list[str]) -> dict[str, list[str]]:
    """``component table -> fields`` of the spine fields in ``names`` that are joined from a component (#1682)."""
    owner = screener_field_tables()
    read: dict[str, list[str]] = {}
    for name in names:
        table = screener_component(name) if owner.get(name) == SCREENER_TABLE else None
        if table is not None:
            read.setdefault(table, []).append(name)
    return {t: read[t] for t in sorted(read)}


def query_tables(query: Query) -> set[str]:
    """Every table whose rows decide what ``query`` returns: the spine, its components and siblings."""
    # Without parameter values the basis of ``as_raw`` may be unknown, so both of its ratios count.
    either = [name for ratio in AS_RAW_RATIO.values() for name in ratio]
    names = [f for root in _roots(query) for node in _walk(root)
             for f in (either if isinstance(node, AsRaw)
                       else [node.field] if isinstance(node, Ref) and node.ns == "row" else [])]
    return {screener_row_table(), *component_reads(names), *sibling_reads(query)}


def spine_source(
    query: Query, roots: list[Node], *, column: Any, bag: SqlParams, basis: Any,
    rows: Callable[[exp.Expression], exp.Expression], returned: Callable[[exp.Expression], exp.Expression] | None = None,
    also: Callable[[], exp.Expression] | None = None,
) -> tuple[exp.Expression, bool]:
    """The spine's rows aliased ``s``, and whether component tables were joined to make them (#1682).

    When ``roots`` read no joined field, this is :func:`screener_row_table` itself. Otherwise it is a
    subquery with the spine's columns under their own names, so everything around it (ranks,
    look-backs, sibling joins) is written as if one table held them. The spine decides the rows; a
    component joins as a sibling does, so a missing row reads NULL (ADR 0071 rules 2 and 4).

    ``rows(date column)`` keeps the dates read. The conjuncts of ``where`` that read only spine
    columns limit the stocks read from each component: those passing on a date ``returned`` keeps
    (a look-back also needs their earlier sessions), or for which ``also`` is true. Without
    ``returned``, the dates read are the dates returned and the same conjuncts filter the spine.
    """
    table = exp.Final(this=exp.Table(this=exp.to_identifier(screener_row_table()),
                                     alias=exp.TableAlias(this=exp.to_identifier(TABLE_ALIAS))))
    owner = screener_field_tables()
    # A sibling's field isn't the spine's to return: the statement around this one joins it.
    names = [n for n in source_names(roots, basis) if n == spine_key() or owner.get(n) == SCREENER_TABLE]
    reads = component_reads(names)
    if not reads:
        return table, False
    day = exp.column("date", table=TABLE_ALIAS)
    passing = [exp.Paren(this=lower(c, column=column, params=bag, basis=basis)[0])
               for c in _conjuncts(query) if _reads_spine_only(c, basis)]
    keep: exp.Expression | None = exp.and_(*passing) if passing else None
    if keep is not None and also is not None:
        keep = exp.Paren(this=exp.or_(keep, also()))
    stocks = None
    if keep is not None:
        stocks = exp.Select().from_(table.copy()).where(exp.and_((returned or rows)(day.copy()), keep.copy()))
    moved = {name: sibling_alias(t) for t, fields in reads.items() for name in fields}
    where = rows(day.copy())
    if keep is not None and returned is None:
        where = exp.and_(where, keep)
    select = _select_from([exp.alias_(exp.column(n, table=moved.get(n, TABLE_ALIAS)), n, quoted=True)
                           for n in names], table).where(where)
    return _subquery(join_siblings(select, reads, rows, stocks)), True


def _conjuncts(query: Query) -> list[Node]:
    """The conditions of ``where`` that must all be true."""
    return list(query.where.items) if isinstance(query.where, All) else [query.where] if query.where else []


def _reads_spine_only(node: Node, basis: Any) -> bool:
    """Whether a condition is decided by one row of the spine table alone."""
    names = row_names([node], basis)
    owner = screener_field_tables()
    return (not any(isinstance(n, (*HISTORY_TYPES, Rank)) for n in _walk(node))
            and all(owner.get(n) == SCREENER_TABLE for n in names) and not component_reads(names))


def join_siblings(
    select: exp.Select, reads: dict[str, list[str]], on_dates: Any, stocks: exp.Select | None = None,
) -> exp.Select:
    """``select`` (reading the spine as ``s``) with each sibling table in ``reads`` left-joined.

    Each sibling is read ``FINAL``, on the dates ``on_dates(date column)`` keeps, with only the
    fields the query reads; its text fields as text, whatever their storage type. The join is
    ``LEFT ANY`` on ``date`` and the stock column :func:`screener_join_key` gives, with
    ``join_use_nulls = 1`` on this ``SELECT``, so a stock without a sibling row on a date reads
    every field of that table as NULL, never a type default (ADR 0071 rules 2 and 4). The setting
    stays on this ``SELECT``: a statement
    that embeds it keeps its own join behaviour. With ``stocks``, a ``SELECT`` of
    spine rows without its columns, only the stocks of those rows are read.
    """
    if not reads:
        return select
    catalog = screener_catalog()
    for table, fields in reads.items():
        alias = sibling_alias(table)
        key = screener_join_key(table)
        columns: list[exp.Expression] = [exp.column(key), exp.column("date")]
        for name in fields:
            # A text field's storage may be Date or Enum8; it reads as its ISO date or label (rule 3).
            spec = catalog.get("row", name)
            col = exp.column(name)
            columns.append(exp.alias_(exp.Anonymous(this="toString", expressions=[col]), name)
                           if spec is not None and spec.type == "string" else col)
        right = exp.Select(expressions=columns).from_(exp.Final(this=exp.Table(this=exp.to_identifier(table))))
        right = right.where(on_dates(exp.column("date")))
        if stocks is not None:
            right = right.where(exp.In(
                this=exp.column(key), query=exp.Subquery(this=stocks.select(exp.column(key, table=TABLE_ALIAS)))))
        on = exp.and_(
            exp.EQ(this=exp.column(key, table=alias), expression=exp.column(key, table=TABLE_ALIAS)),
            exp.EQ(this=exp.column("date", table=alias), expression=exp.column("date", table=TABLE_ALIAS)),
        )
        select = select.join(
            exp.Join(this=exp.Subquery(this=right, alias=exp.TableAlias(this=exp.to_identifier(alias))),
                     side="LEFT", kind="ANY", on=on))
    return with_join_nulls(select)


def with_join_nulls(select: exp.Select) -> exp.Select:
    """``select`` with ``SETTINGS join_use_nulls = 1``.

    :func:`join_siblings` sets it on the ``SELECT`` that joins. A statement that wraps that
    ``SELECT`` sets it on its outer ``SELECT`` as well, so the join reads NULL for a missing
    row whether or not the server applies a subquery's own settings (ADR 0071 rule 4).
    """
    select.set("settings", [exp.EQ(this=exp.column("join_use_nulls"), expression=exp.Literal.number(1))])
    return select


def _refuse_history_siblings(query: Query) -> None:
    """Raise where Check reports ``unsupported_look_back``: one Spec function decides both (ADR 0080 rule 5)."""
    refused = unsupported_look_back_reads(query)
    if refused:
        fields = ", ".join(dict.fromkeys(field for _, field in refused))
        raise SqlLoweringError(f"a query with history nodes can't read sibling-table fields yet ({fields}); "
                               "ADR 0071 rule 2 defers it with the history range lowering (#623)")


def _on_as_of(day: exp.Expression) -> exp.Expression:
    return exp.EQ(this=day, expression=_placeholder("as_of", "Date"))


def _select_from(projections: list[exp.Expression], source: exp.Expression) -> exp.Select:
    return exp.Select(expressions=projections).from_(source)


def _subquery(select: exp.Select) -> exp.Expression:
    return exp.Subquery(this=select, alias=exp.TableAlias(this=exp.to_identifier(TABLE_ALIAS)))


def query_to_sql(
    query: Query, *, as_of: date, params: dict[str, Any] | None = None, warm_up_sessions: int = 0,
    in_order: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Return ClickHouse SQL and its parameter values for ``query`` on session ``as_of``.

    The query should already pass :func:`sigmarail_spec.lang.check_query`. ``param``
    references are bound from ``params``; ``def`` references are not resolvable here.
    Rows are ordered by the declared keys and then by ``ticker`` ascending, which is
    unique per session, so the order is deterministic.

    A query with history nodes (ADR 0039) reads each ticker's sessions from
    :func:`history_from` through ``as_of``, numbers them, and computes its history nodes
    in nested subqueries, innermost first, one per nesting depth, since a window function
    can't contain another. Only tickers that pass the parts of ``where`` without history on
    ``as_of`` are read. The outer ``SELECT`` keeps the ``as_of`` rows and is otherwise the
    query without history. A query without history nodes reads the ``as_of`` rows only.

    ``warm_up_sessions`` widens the warm-up window to hold at least that many sessions: a
    statement computing part of a larger query passes the larger query's
    :func:`history_reach`, so its values equal the larger query's.

    ``in_order`` adds each window's values oldest session first, as a backtest's range statements
    do, so the values equal theirs to the last digit (ADR 0158). It changes the statement's text.
    """
    params = dict(params or {})
    if query.from_ not in SOURCE_TABLES:
        raise SqlLoweringError(f"unsupported query source {query.from_!r}")
    bag = SqlParams()
    history = _History(query, params)
    reads = sibling_reads(query)
    _refuse_history_siblings(query)
    basis = _basis_resolver(params)

    def column(ref: Ref) -> exp.Expression:
        if ref.ns == "row":
            return sibling_column(ref.field)
        if ref.ns == "param":
            if ref.field not in params:
                raise SqlLoweringError(f"parameter {ref.field!r} was not supplied")
            return bag.add(params[ref.field])
        raise SqlLoweringError(f"{ref.ns}.{ref.field} cannot be resolved in a query")

    series: HistorySeries | None = None
    if history.nodes:
        source, series, components = _history_source(query, history, column, bag, basis, in_order=in_order)
    else:
        source, components = spine_source(query, _roots(query), column=column, bag=bag, basis=basis, rows=_on_as_of)

    def lo(node: Any) -> exp.Expression:
        return lower(node, column=column, params=bag, series=series, basis=basis)[0]

    projections = [exp.alias_(lo(e), name, quoted=True) for name, e in query.fields.items()]
    session = exp.EQ(this=exp.column("date", table=TABLE_ALIAS), expression=_placeholder("as_of", "Date"))
    where: exp.Expression = session
    if query.where is not None:
        where = exp.and_(session, exp.Paren(this=lo(query.where)))
    keys = [exp.Ordered(this=lo(k.expr), desc=k.direction == "desc", nulls_first=False) for k in query.order_by]
    if not (query.order_by and _is_ticker(query.order_by[-1].expr)):
        keys.append(exp.Ordered(this=exp.column("ticker", table=TABLE_ALIAS), desc=False, nulls_first=False))

    tree = exp.Select(expressions=projections).from_(source).where(where).order_by(*keys)
    tree = join_siblings(tree, reads, _on_as_of)
    if components:
        tree = with_join_nulls(tree)
    values = {**bag.values, "as_of": as_of.isoformat()}
    if series is not None:
        values["history_from"] = history_from(as_of, max(warm_up_sessions, history_reach_of(history))).isoformat()
    limit = resolve_limit(query, params)
    if limit is not None:
        tree = tree.limit(_placeholder("row_limit", "UInt64"))
        values["row_limit"] = limit
    return tree.sql(dialect="clickhouse"), values


HELD_FLAG = "_sigmarail_held"
HELD_TICKER = "_sigmarail_ticker"


def held_rows_to_sql(
    query: Query, *, as_of: date, tickers: list[str], params: dict[str, Any] | None = None,
    in_order: bool = False,
) -> tuple[str, dict[str, Any]]:
    """SQL for the query's fields of the listed tickers on ``as_of``, ranked against the population.

    ADR 0041: the population is the rows that pass the query's ``where`` on ``as_of``. Every
    field is computed from the ticker's own row; a ``rank`` gives a ticker that fails ``where``
    the percentile it would have if it alone were added to the population, and a ticker that
    passes it its ordinary rank. ``order_by`` and ``limit`` don't apply: the rows come back
    ordered by ticker, one per listed ticker that has a row on ``as_of``.

    One statement: the inner ``SELECT`` reads the population and the listed tickers and
    computes the fields, with the population as a predicate for the rank windows; the outer
    one keeps the listed tickers. The tickers are one ``Array(String)`` parameter.
    """
    if not tickers:
        raise SqlLoweringError("held_rows_to_sql needs at least one ticker")
    params = dict(params or {})
    if query.from_ not in SOURCE_TABLES:
        raise SqlLoweringError(f"unsupported query source {query.from_!r}")
    bag = SqlParams()
    history = _History(query, params)
    reads = sibling_reads(query)
    _refuse_history_siblings(query)
    basis = _basis_resolver(params)

    def column(ref: Ref) -> exp.Expression:
        if ref.ns == "row":
            return sibling_column(ref.field)
        if ref.ns == "param":
            if ref.field not in params:
                raise SqlLoweringError(f"parameter {ref.field!r} was not supplied")
            return bag.add(params[ref.field])
        raise SqlLoweringError(f"{ref.ns}.{ref.field} cannot be resolved in a query")

    ticker = exp.column("ticker", table=TABLE_ALIAS)
    listed = bag.add_list(list(tickers))
    held = exp.Anonymous(this="has", expressions=[listed, ticker.copy()])
    series: HistorySeries | None = None
    if history.nodes:
        # ADR 0039 history fields: read each ticker's sessions as query_to_sql does, and also
        # the listed tickers, which may fail the parts of ``where`` that prune the read.
        source, series, components = _history_source(query, history, column, bag, basis, also=held, in_order=in_order)
    else:
        source, components = spine_source(
            query, _roots(query), column=column, bag=bag, basis=basis, rows=_on_as_of, also=held.copy)
    session = exp.EQ(this=exp.column("date", table=TABLE_ALIAS), expression=_placeholder("as_of", "Date"))
    if query.where is None:
        population = None
        where: exp.Expression = session
    else:
        # Unknown is not true (ADR 0003): a row whose filter is unknown is not in the population.
        population = exp.Coalesce(
            this=exp.Paren(this=lower(query.where, column=column, params=bag, series=series, basis=basis)[0]),
            expressions=[exp.false()])
        where = exp.and_(session, exp.Paren(this=exp.or_(population.copy(), held.copy())))

    def lo(node: Any) -> exp.Expression:
        return lower(node, column=column, params=bag, population=population, series=series, basis=basis)[0]

    projections = [exp.alias_(lo(e), name, quoted=True) for name, e in query.fields.items()]
    projections += [exp.alias_(held, HELD_FLAG, quoted=True), exp.alias_(ticker, HELD_TICKER, quoted=True)]
    inner = exp.Select(expressions=projections).from_(source).where(where)
    inner = join_siblings(inner, reads, _on_as_of)
    outer = (
        exp.Select(expressions=[exp.column(name, quoted=True) for name in query.fields])
        .from_(exp.Subquery(this=inner))
        .where(exp.column(HELD_FLAG, quoted=True))
        .order_by(exp.Ordered(this=exp.column(HELD_TICKER, quoted=True), desc=False))
    )
    if reads or components:
        outer = with_join_nulls(outer)
    values = {**bag.values, "as_of": as_of.isoformat()}
    if series is not None:
        values["history_from"] = history_from(as_of, max(history.rows(n) for n in history.nodes.values())).isoformat()
    return outer.sql(dialect="clickhouse"), values


def _history_source(
    query: Query, history: _History, column: Any, bag: SqlParams, basis: Any,
    *, also: exp.Expression | None = None, in_order: bool = False,
) -> tuple[exp.Expression, HistorySeries, bool]:
    """The ticker sessions with every history node computed, as a subquery aliased ``s``.

    The last value is whether component tables were joined to read them (:func:`spine_source`).

    ``also`` is true for tickers to read even when they fail the pruning on ``where`` (the
    held tickers of :func:`held_rows_to_sql`, ADR 0041).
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
                        exp.LTE(this=day.copy(), expression=_placeholder("as_of", "Date")))

    window = sessions(day.copy())
    table, components = spine_source(query, _roots(query), column=column, bag=bag, basis=basis, rows=sessions,
                                     returned=_on_as_of,
                                     also=None if also is None else also.copy)
    # A ticker's history reads only its own rows, so reading only the tickers that pass
    # the history-free parts of ``where`` on the session changes no value it returns.
    free = [c for c in _conjuncts(query) if not any(isinstance(n, HISTORY_TYPES) for n in _walk(c))]
    if free:
        session = exp.EQ(this=exp.column("date", table=TABLE_ALIAS), expression=_placeholder("as_of", "Date"))
        passing = exp.and_(session, *(exp.Paren(this=lower(c, column=column, params=bag, basis=basis)[0]) for c in free))
        on_day, _ = spine_source(query, free, column=column, bag=bag, basis=basis, rows=_on_as_of)
        stocks = exp.Select(expressions=[exp.column(spine_key(), table=TABLE_ALIAS)]).from_(on_day).where(passing)
        read = exp.In(this=stock.copy(), query=exp.Subquery(this=stocks))
        if also is not None:
            read = exp.Paren(this=exp.or_(read, also.copy()))
        window = exp.and_(window, read)
    total = exp.Window(this=exp.Count(this=exp.Star()), partition_by=[stock.copy()])
    base = _select_from([*(col(n) for n in names), exp.alias_(number, SESSION_COLUMN, quoted=True),
                         exp.alias_(total, TOTAL_COLUMN, quoted=True)], table)
    names += [SESSION_COLUMN, TOTAL_COLUMN]
    source = _subquery(base.where(window))

    series = HistorySeries(stock=stock, date=day, session=col(SESSION_COLUMN), total=col(TOTAL_COLUMN),
                           sessions=history.sessions, latest=history.latest, in_order=in_order)
    return history_layers(history, source, names, series, column, bag, basis), series, components


def history_names(query: Query, basis: Any) -> list[str]:
    """The spine columns a history source reads: its keys and every row field the query uses."""
    return source_names(_roots(query), basis)


def spine_key() -> str:
    """The column that names a stock on the spine's rows. A look-back follows it through a rename."""
    return stock_key(screener_row_table())


def source_names(roots: list[Node], basis: Any) -> list[str]:
    """:func:`row_names`, with the spine's stock key first when that isn't ``ticker``."""
    names = row_names(roots, basis)
    return names if spine_key() in names else [spine_key(), *names]


def row_names(roots: list[Node], basis: Any) -> list[str]:
    """Ticker, date and every row field ``roots`` read."""
    names = ["ticker", "date"]
    for root in roots:
        for node in _walk(root):
            if isinstance(node, Ref) and node.ns == "row" and node.field not in names:
                names.append(node.field)
            elif isinstance(node, AsRaw):
                # as_raw reads its ratio's fields from the row (ADR 0043).
                names.extend(f for f in AS_RAW_RATIO[basis(node.of)] if f not in names)
    return names


def history_column(name: str) -> exp.Expression:
    """A column of a history source (aliased ``s``)."""
    return exp.column(name, table=TABLE_ALIAS, quoted=True)


def history_layers(
    history: "_History", source: exp.Expression, names: list[str], series: HistorySeries, column: Any,
    bag: SqlParams, basis: Any,
) -> exp.Expression:
    """``source`` with every history node computed, one nested subquery per nesting depth.

    ``names`` (the source's columns) and ``series.computed`` gain each computed column.
    """
    col = history_column
    for layer in history.layers():
        projections: list[exp.Expression] = [col(n) for n in names]
        added: dict[str, exp.Expression] = {}
        for key, node in layer:
            name = HISTORY_COLUMN.format(len(series.computed) + len(added))
            projections.append(exp.alias_(lower(node, column=column, params=bag, series=series, basis=basis)[0], name,
                                          quoted=True))
            added[key] = col(name)
            names.append(name)
        series.computed.update(added)
        source = _subquery(_select_from(projections, source))
    return source


__all__ = ["SOURCE_TABLES", "TABLE_ALIAS", "held_rows_to_sql", "history_days", "history_from", "history_reach", "query_to_sql",
           "resolve_limit"]
