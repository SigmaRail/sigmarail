"""Lower SigmaRail expression trees to ClickHouse SQL as sqlglot trees (ADR 0010, ADR 0018).

Every literal becomes a typed ClickHouse query parameter, so no value is ever spliced into
SQL text. Unknown values map to SQL ``NULL``; the lowering of each node keeps the Python
evaluator's three-valued semantics, which ``tests/test_lang_sql_parity.py`` checks against a
real ClickHouse server.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sigmarail_spec.lang import (
    AS_RAW_RATIO,
    HISTORY_TYPES,
    NODE_TYPES,
    SQL_NAMESPACES,
    Abs,
    Pow,
    Add,
    All,
    Any_,
    AsRaw,
    Coalesce,
    Count,
    Div,
    Eq,
    Gt,
    Gte,
    If,
    In,
    IsKnown,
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
    Rank,
    Ref,
    Since,
    Sub,
    ValueAt,
    Window,
)
from sqlglot import exp

ColumnResolver = Callable[[Ref], exp.Expression]
"""Maps a ``row`` or ``metric`` reference to a qualified column expression."""


class SqlLoweringError(ValueError):
    """An expression cannot be expressed in SQL."""


@dataclass
class SqlParams:
    """Typed query parameters collected while lowering; pass ``values`` to the client."""

    prefix: str = "p"
    values: dict[str, Any] = field(default_factory=dict)

    def add(self, value: bool | float | str) -> exp.Placeholder:
        kind, value = _typed(value)
        return self._placeholder(kind, value)

    def add_count(self, value: int) -> exp.Placeholder:
        """A ``UInt64`` parameter, for a session count in a window frame or offset."""
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SqlLoweringError(f"a session count must be a whole number, got {value!r}")
        return self._placeholder("UInt64", value)

    def add_list(self, values: list[bool | float | str]) -> exp.Placeholder:
        """One ``Array(T)`` parameter for a list of values of one type.

        ClickHouse reads each query parameter as one HTTP form field and refuses more than
        ``http_max_fields`` (1000 by default), so a long list must not be one parameter per item.
        """
        typed = [_typed(v) for v in values]
        kinds = {kind for kind, _ in typed}
        if len(kinds) != 1:
            raise SqlLoweringError("list items must all have one type")
        return self._placeholder(f"Array({kinds.pop()})", [v for _, v in typed])

    def _placeholder(self, kind: str, value: Any) -> exp.Placeholder:
        name = f"{self.prefix}{len(self.values)}"
        self.values[name] = value
        return exp.Placeholder(this=exp.var(name), kind=exp.DataType.build(kind, dialect="clickhouse"))


def _typed(value: bool | float | str) -> tuple[str, bool | float | str]:
    if isinstance(value, bool):
        return "Bool", value
    if isinstance(value, (int, float)):
        return "Float64", float(value)
    return "String", value


@dataclass
class HistorySeries:
    """How history nodes (ADR 0039) read each ticker's own sessions in the query compiler.

    The rows being lowered are one ticker's screener sessions in date order, through the
    data date. ``ticker`` and ``date`` partition and order them; ``session`` numbers them
    1, 2, ... from the first session read, and ``total`` is the ticker's number of sessions
    read, which is the data date's ``session``. ``sessions`` resolves a node's ``sessions``
    to a whole number. ``computed`` maps :func:`history_key` of a nested history node to the
    column an earlier step computed it into. ``latest`` holds the keys of nodes that only the
    data date's row reads.
    """

    ticker: exp.Expression
    date: exp.Expression
    session: exp.Expression
    total: exp.Expression
    sessions: Callable[[Node], int]
    computed: dict[str, exp.Expression] = field(default_factory=dict)
    latest: set[str] = field(default_factory=set)


def history_key(node: Node) -> str:
    """Structural identity of a node, so one history expression is computed once."""
    return json.dumps(node.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


@dataclass
class _Lowering:
    column: ColumnResolver
    params: SqlParams
    #: True for the rows a ``rank`` ranks among; ``None`` when every row counts (ADR 0041).
    population: exp.Expression | None = None
    series: HistorySeries | None = None
    #: The price basis of a checked node, for ``as_raw`` (ADR 0043); the query compiler supplies it.
    basis: Callable[[Node], str] | None = None
    #: Expressions every ``rank`` is also partitioned by, such as the session date in a statement
    #: over a date range (ADR 0051 rule 4); empty in a one-session statement.
    rank_partition: tuple[exp.Expression, ...] = ()

    def __call__(self, node: Node) -> exp.Expression:
        if self.series is not None and isinstance(node, HISTORY_TYPES):
            done = self.series.computed.get(history_key(node))
            if done is not None:
                return done.copy()
        fn = LOWERINGS.get(type(node))
        if fn is None:
            raise SqlLoweringError(f"no SQL lowering registered for {node.type!r}")
        return fn(node, self)


def _paren(e: exp.Expression) -> exp.Expression:
    return e if isinstance(e, (exp.Column, exp.Placeholder, exp.Paren, exp.Null)) else exp.Paren(this=e)


def _null_if_any_null(args: list[exp.Expression], result: exp.Expression) -> exp.Expression:
    """``CASE WHEN a IS NULL OR ... THEN NULL ELSE result END``, keeping unknown strict."""
    cond = exp.or_(*(exp.Is(this=_paren(a.copy()), expression=exp.Null()) for a in args))
    return exp.Case(ifs=[exp.If(this=cond, true=exp.Null())], default=result)


def _lit(n: Lit, lo: _Lowering) -> exp.Expression:
    return lo.params.add(n.value)


def _ref(n: Ref, lo: _Lowering) -> exp.Expression:
    if n.ns not in SQL_NAMESPACES:
        raise SqlLoweringError(f"{n.ns}.{n.field} is runtime state and cannot be used in SQL")
    return lo.column(n)


def _cmp(cls: type[exp.Binary]) -> Callable[[Any, _Lowering], exp.Expression]:
    def lower(n: Any, lo: _Lowering) -> exp.Expression:
        return cls(this=_paren(lo(n.left)), expression=_paren(lo(n.right)))
    return lower


def _in(n: In, lo: _Lowering) -> exp.Expression:
    value = lo(n.value)
    # has() compares with equals, so -0.0 matches 0 (IN matches numbers by hash and would
    # not). The items are one Array parameter, however many there are (SqlParams.add_list).
    test = exp.Anonymous(this="has", expressions=[lo.params.add_list(list(n.items)), _paren(value.copy())])
    return _null_if_any_null([value], test)


def _all(n: All, lo: _Lowering) -> exp.Expression:
    return exp.and_(*(_paren(lo(i)) for i in n.items))


def _any(n: Any_, lo: _Lowering) -> exp.Expression:
    return exp.or_(*(_paren(lo(i)) for i in n.items))


def _not(n: Not, lo: _Lowering) -> exp.Expression:
    return exp.Not(this=exp.Paren(this=lo(n.item)))


def _arith(cls: type[exp.Binary]) -> Callable[[Any, _Lowering], exp.Expression]:
    def lower(n: Any, lo: _Lowering) -> exp.Expression:
        return exp.Paren(this=cls(this=_paren(lo(n.left)), expression=_paren(lo(n.right))))
    return lower


def _div(n: Div, lo: _Lowering) -> exp.Expression:
    # ClickHouse returns inf for x / 0; the language defines it as unknown.
    divisor = exp.Anonymous(this="nullIf", expressions=[lo(n.right), lo.params.add(0)])
    return exp.Paren(this=exp.Div(this=_paren(lo(n.left)), expression=divisor))


def _extreme(name: str) -> Callable[[Any, _Lowering], exp.Expression]:
    def lower(n: Any, lo: _Lowering) -> exp.Expression:
        args = [lo(a) for a in n.args]
        return _null_if_any_null(args, exp.Anonymous(this=name, expressions=[a.copy() for a in args]))
    return lower


def _abs(n: Abs, lo: _Lowering) -> exp.Expression:
    return exp.Abs(this=lo(n.arg))


def _pow(n: Pow, lo: _Lowering) -> exp.Expression:
    # ADR 0046 rule 3: UNKNOWN (NULL) where Python gives UNKNOWN: a negative base with a
    # non-integer exponent, zero to a negative power, or a result that isn't finite.
    base, exponent = lo(n.base), lo(n.exponent)
    value = exp.Anonymous(this="pow", expressions=[base, exponent])
    undefined = exp.or_(
        exp.and_(exp.LT(this=base.copy(), expression=exp.Literal.number(0)),
                 exp.NEQ(this=exponent.copy(), expression=exp.Anonymous(this="floor", expressions=[exponent.copy()]))),
        exp.and_(exp.EQ(this=base.copy(), expression=exp.Literal.number(0)),
                 exp.LT(this=exponent.copy(), expression=exp.Literal.number(0))),
        exp.Not(this=exp.Anonymous(this="isFinite", expressions=[value.copy()])),
    )
    return exp.If(this=undefined, true=exp.Null(), false=value)


def _as_raw(n: AsRaw, lo: _Lowering) -> exp.Expression:
    # ADR 0043: of × closeunadj ÷ close (split_adjusted) or ÷ closeadj (total_return), all from
    # the row the value is computed for. NULL in any input or a zero close gives NULL.
    if lo.basis is None:
        raise SqlLoweringError("as_raw needs the price basis of its input and the query compiler")
    basis = lo.basis(n.of)
    if basis not in AS_RAW_RATIO:
        raise SqlLoweringError(f"as_raw converts a split_adjusted or total_return price, got {basis!r}")
    raw, adjusted = (lo.column(Ref(ns="row", field=name)) for name in AS_RAW_RATIO[basis])
    divisor = exp.Anonymous(this="nullIf", expressions=[adjusted, lo.params.add(0)])
    product = exp.Mul(this=_paren(lo(n.of)), expression=_paren(raw))
    return exp.Paren(this=exp.Div(this=exp.Paren(this=product), expression=divisor))


def _is_known(n: IsKnown, lo: _Lowering) -> exp.Expression:
    return exp.Not(this=exp.Is(this=_paren(lo(n.arg)), expression=exp.Null()))


def _coalesce(n: Coalesce, lo: _Lowering) -> exp.Expression:
    first, *rest = [lo(a) for a in n.args]
    return exp.Coalesce(this=first, expressions=rest)


def _if(n: If, lo: _Lowering) -> exp.Expression:
    when = lo(n.when)
    return exp.Case(
        ifs=[
            exp.If(this=exp.Is(this=_paren(when.copy()), expression=exp.Null()), true=exp.Null()),
            exp.If(this=_paren(when), true=lo(n.then)),
        ],
        default=lo(n.otherwise),
    )


def _rank(n: Rank, lo: _Lowering) -> exp.Expression:
    """Average-rank percentile over the rows that pass WHERE (ADR 0034, ADR 0041).

    ``(rank_min + rank_max) / (2 * n)`` with ascending ranks 1..n, so ties share their average
    rank, the top value is 1 and a single row is 1. Rows whose value is NULL get NULL and
    sit in their own partition, so they never count in another row's ``n``.

    With a ``population`` predicate the statement also returns rows outside the population
    (held symbols that fail ``where``). Only population rows are counted, and each other row
    gets the percentile it would have if it alone were added to the population.
    """
    value = lo(n.of)
    descending_is_top = n.direction == "desc"

    def window(func: exp.Expression, *, ordered: bool, frame: str | None = None) -> exp.Expression:
        partition = [p.copy() for p in lo.rank_partition]
        if n.within is not None:
            partition.append(lo(n.within))
        partition.append(exp.Is(this=_paren(value.copy()), expression=exp.Null()))
        order = (exp.Order(expressions=[exp.Ordered(this=value.copy(), desc=not descending_is_top)])
                 if ordered else None)
        spec = None
        if frame == "through_current":
            spec = exp.WindowSpec(kind="RANGE", start="UNBOUNDED", start_side="PRECEDING", end="CURRENT ROW")
        elif frame == "from_current":
            spec = exp.WindowSpec(kind="RANGE", start="CURRENT ROW", end="UNBOUNDED", end_side="FOLLOWING")
        return exp.Window(this=func, partition_by=partition, order=order, spec=spec)

    if lo.population is None:
        low = window(exp.Anonymous(this="rank"), ordered=True)
        high = window(exp.Count(this=exp.Star()), ordered=True, frame="through_current")
        total = window(exp.Count(this=exp.Star()), ordered=False)
        pct = exp.Div(this=exp.Paren(this=exp.Add(this=low, expression=high)),
                      expression=exp.Paren(this=exp.Mul(this=exp.Literal.number(2), expression=total)))
    else:
        pct = _placed_rank(lo.population, window)
    return exp.Case(ifs=[exp.If(this=exp.Is(this=_paren(value.copy()), expression=exp.Null()), true=exp.Null())],
                    default=pct)


def _placed_rank(population: exp.Expression, window: Callable[..., exp.Expression]) -> exp.Expression:
    """The rank percentile counted over population rows only (ADR 0041 rule 2).

    In one partition, ordered worst to best, ``total`` population rows have a known value,
    ``upto`` of them rank at or below this row and ``from_`` at or above it. A population row's
    ascending ranks are ``total - from_ + 1`` (lowest) to ``upto`` (highest), as in ADR 0034.
    A row outside the population is one extra row: its ranks are one higher at the top, and
    ``n`` is ``total + 1``. So with ``extra`` = 1 for such a row and 0 otherwise::

        (total - from_ + 1 + upto + extra) / (2 * (total + extra))

    Population rows never count a row outside it, so their ranks equal the plain lowering's.
    """
    def counted(**kw: Any) -> exp.Expression:
        return window(exp.Anonymous(this="countIf", expressions=[population.copy()]), **kw)

    upto = counted(ordered=True, frame="through_current")
    from_ = counted(ordered=True, frame="from_current")
    total = counted(ordered=False)
    extra = exp.If(this=population.copy(), true=exp.Literal.number(0), false=exp.Literal.number(1))
    numerator = exp.Sub(
        this=exp.Add(this=exp.Add(this=exp.Add(this=total.copy(), expression=exp.Literal.number(1)), expression=upto),
                     expression=extra.copy()),
        expression=from_)
    denominator = exp.Mul(this=exp.Literal.number(2), expression=exp.Paren(this=exp.Add(this=total, expression=extra)))
    return exp.Div(this=exp.Paren(this=numerator), expression=exp.Paren(this=denominator))


# --- history over each ticker's own sessions (ADR 0039) -------------------------------
#
# Each node is one CASE over window functions of the ticker's rows. The value is NULL
# unless the ticker has the sessions the node needs and every input inside the window is
# known (``count(x)`` skips NULL), which is ADR 0039's strict rule for unknown values (ADR
# 0003). Session counts are ``UInt64`` parameters, including frame bounds.
#
# A node that another history node reads is needed on every row, so it uses a sliding
# frame of the ``n`` rows ending at each row. A node only the data date's row reads uses
# one aggregate over the ticker's whole partition, restricted to its last ``n`` sessions,
# which gives the same value on the data date's row.
#
# Measured (#182) on ClickHouse 26.5, 8,000 tickers with about 540 sessions read each: a flat
# 504-session window takes 1.6 s; a nested node with a 500-session sliding frame takes 1.8 s in
# all, the same as one with a 50-session frame; three levels take 2.0 s; five nested
# 500-session nodes in one query take 7.1 s and 875 MB. The cost follows the rows read and the
# number of nodes, not the frame length, so the 504-session lookback cap is the bound.
# Those times are from before ``mean`` and ``sum`` added whole numbers (#1646), which takes a
# statement about 2.4 times as long: on 3,000 tickers by 504 sessions, a 480-session mean went from
# 0.085 to 0.207 s, and a max over a 200-session mean from 0.158 to 0.387 s (one run each,
# synthetic data).


def _series(n: Node, lo: _Lowering) -> HistorySeries:
    if lo.series is None:
        raise SqlLoweringError(f"{n.type} reads each ticker's sessions and needs the query compiler")
    return lo.series


def _fn(name: str, *args: exp.Expression) -> exp.Expression:
    return exp.Anonymous(this=name, expressions=[a.copy() for a in args])


class _Frame:
    """The ``n`` sessions ending at a row, with the parameters that bound them."""

    def __init__(self, node: Node, lo: _Lowering, *, extra: int = 0) -> None:
        self.series = _series(node, lo)
        self.latest = history_key(node) in self.series.latest
        self.n = self.series.sessions(node) + extra
        self.params = lo.params
        self.rows = lo.params.add_count(self.n)
        self._preceding: exp.Expression | None = None

    @property
    def preceding(self) -> exp.Expression:
        """``n - 1``, added as a parameter only when the SQL uses it."""
        if self._preceding is None:
            self._preceding = self.params.add_count(self.n - 1)
        return self._preceding

    @property
    def now(self) -> exp.Expression:
        """The session number of the row the value is for."""
        return (self.series.total if self.latest else self.series.session).copy()

    def _inside(self) -> exp.Expression:
        # session > total - n, written without unsigned subtraction.
        return exp.GT(this=exp.Add(this=self.series.session.copy(), expression=self.rows.copy()),
                      expression=self.series.total.copy())

    def agg(self, name: str, *args: exp.Expression, only: exp.Expression | None = None) -> exp.Expression:
        """Aggregate ``name`` over the frame, of rows where ``only`` holds when given."""
        if self.latest:
            cond = self._inside() if only is None else exp.and_(self._inside(), _paren(only.copy()))
            return exp.Window(this=_fn(f"{name}If", *args, cond), partition_by=[self.series.ticker.copy()])
        func = _fn(name, *args) if only is None else _fn(f"{name}If", *args, only)
        return exp.Window(
            this=func,
            partition_by=[self.series.ticker.copy()],
            order=exp.Order(expressions=[exp.Ordered(this=self.series.date.copy(), desc=False)]),
            spec=exp.WindowSpec(kind="ROWS", start=self.preceding.copy(), start_side="PRECEDING", end="CURRENT ROW"),
        )

    def enough(self) -> exp.Expression:
        return exp.GTE(this=self.now, expression=self.rows.copy())

    def all_known(self, *values: exp.Expression) -> exp.Expression:
        """The ticker has ``n`` sessions and every value is known on each of them."""
        known = [exp.EQ(this=self.agg("count", v), expression=self.rows.copy()) for v in values]
        return exp.and_(self.enough(), *known)

    def ever(self, when: exp.Expression) -> exp.Expression:
        return exp.GT(this=self.agg("count", only=when), expression=exp.Literal.number(0))

    def when(self, condition: exp.Expression, result: exp.Expression) -> exp.Expression:
        return exp.Case(ifs=[exp.If(this=condition, true=result)], default=exp.Null())


def _lag(n: Lag, lo: _Lowering) -> exp.Expression:
    # The frame holds the row and the ``sessions`` rows before it.
    frame = _Frame(n, lo, extra=1)
    of = lo(n.of)
    if frame.latest:
        # The one row ``sessions`` before the data date; any() of a NULL alone is NULL.
        at = exp.EQ(this=exp.Add(this=frame.series.session.copy(), expression=frame.preceding.copy()),
                    expression=frame.series.total.copy())
        value = exp.Window(this=_fn("anyIf", of, at), partition_by=[frame.series.ticker.copy()])
    else:
        value = frame.agg("lagInFrame", of, frame.preceding)
    return frame.when(frame.enough(), value)


# std is stddevPopStable (#182): stddevPop's single-pass formula gives tiny nonzero values, or
# NaN from a negative variance, for a constant window; the stable form gives 0.
_WINDOW_SQL = {"max": "max", "min": "min", "std": "stddevPopStable"}

# mean and sum add whole numbers (ADR 0158 rule 2, #1646). A total of floats depends on the order
# and the blocks ClickHouse adds them in; a total of whole numbers doesn't. Each value times
# 2^100 becomes an Int256. Multiplying by a power of two loses nothing, so what a value can lose
# is only this:
# * at 1e42 or above, infinite or not a number, it counts as unknown, and so does the result.
#   Below that, MAX_HISTORY_SESSIONS (504) values total under 6.4e74, and an Int256 holds 5.7e76;
# * digits below 2^-100 (7.9e-31) are cut, which no value of 2^-48 (3.6e-15) or more has. If every
#   value in the window is smaller than that, the cut can show in the result, from about the 10th
#   digit at 1e-21 (three of 1.1e-21 average 1.0999999998e-21). When the largest size is 1e-21 or
#   less and isn't 0, the result is unknown;
# * ClickHouse's own conversion of a large float to Int256 is right to about 1 part in 2^63, some
#   1,000 times finer than a float. It gives one float the same whole number every time.
_WHOLE_SCALE = 2.0 ** 100
_WHOLE_LIMIT = 1e42
_WHOLE_LEAST = 1e-21


def _constant(value: float) -> exp.Expression:
    return exp.Literal.number(repr(value))


def _whole_total(n: Window, frame: _Frame, of: exp.Expression) -> exp.Expression:
    """The ``mean`` or ``sum`` of ``of`` over the frame, the same however the rows are read."""
    size = exp.Abs(this=of.copy())
    fits = exp.LT(this=size.copy(), expression=_constant(_WHOLE_LIMIT))  # unknown for an unknown value
    # ClickHouse converts every row, in the window or not, and refuses infinity: 0 stands in for
    # what doesn't fit. NULL wouldn't do, because the number behind a NULL is converted too.
    whole = _fn("toInt256", exp.Mul(this=exp.If(this=fits.copy(), true=of, false=exp.Literal.number(0)),
                                    expression=_constant(_WHOLE_SCALE)))
    result: exp.Expression = exp.Div(this=_fn("toFloat64", frame.agg("sum", whole)), expression=_constant(_WHOLE_SCALE))
    if n.fn == "mean":
        result = exp.Div(this=result, expression=frame.rows.copy())
    all_fit = exp.EQ(this=frame.agg("count", only=fits), expression=frame.rows.copy())
    too_small = exp.Between(this=frame.agg("max", size), low=_constant(math.ulp(0.0)), high=_constant(_WHOLE_LEAST))
    return frame.when(exp.and_(frame.enough(), all_fit, exp.not_(too_small)), result)


def _window(n: Window, lo: _Lowering) -> exp.Expression:
    frame = _Frame(n, lo)
    of = lo(n.of)
    if n.fn in ("mean", "sum"):
        return _whole_total(n, frame, of)
    return frame.when(frame.all_known(of), frame.agg(_WINDOW_SQL[n.fn], of))


def _count(n: Count, lo: _Lowering) -> exp.Expression:
    frame = _Frame(n, lo)
    when = lo(n.when)
    return frame.when(frame.all_known(when), frame.agg("count", only=when))


def _since(n: Since, lo: _Lowering) -> exp.Expression:
    frame = _Frame(n, lo)
    when = lo(n.when)
    latest = frame.agg("max", frame.series.session, only=when)
    return frame.when(exp.and_(frame.all_known(when), frame.ever(when)),
                      exp.Paren(this=exp.Sub(this=frame.now, expression=latest)))


def _value_at(n: ValueAt, lo: _Lowering) -> exp.Expression:
    frame = _Frame(n, lo)
    when, of = lo(n.when), lo(n.of)
    latest = frame.agg("argMax", of, frame.series.session, only=when)
    return frame.when(exp.and_(frame.all_known(when, of), frame.ever(when)), latest)


LOWERINGS: dict[type[Node], Callable[[Any, _Lowering], exp.Expression]] = {
    Lit: _lit, Ref: _ref,
    Gt: _cmp(exp.GT), Gte: _cmp(exp.GTE), Lt: _cmp(exp.LT), Lte: _cmp(exp.LTE),
    Eq: _cmp(exp.EQ), Neq: _cmp(exp.NEQ), In: _in,
    All: _all, Any_: _any, Not: _not,
    Add: _arith(exp.Add), Sub: _arith(exp.Sub), Mul: _arith(exp.Mul), Div: _div,
    Min: _extreme("least"), Max: _extreme("greatest"), Abs: _abs, Pow: _pow,
    IsKnown: _is_known, Coalesce: _coalesce, If: _if, Rank: _rank, AsRaw: _as_raw,
    Lag: _lag, Window: _window, Count: _count, Since: _since, ValueAt: _value_at,
}
"""Node type → lowering. A host adding a node with an ``sql`` backend registers it here."""

assert set(LOWERINGS) == set(NODE_TYPES), "every expression node needs a SQL lowering"


def lower(
    node: Node, *, column: ColumnResolver, params: SqlParams | None = None,
    population: exp.Expression | None = None, series: HistorySeries | None = None,
    basis: Callable[[Node], str] | None = None, rank_partition: tuple[exp.Expression, ...] = (),
) -> tuple[exp.Expression, SqlParams]:
    """Lower ``node`` to a sqlglot expression and the parameters it uses.

    ``population`` is a non-NULL boolean expression that is true for the rows a ``rank``
    ranks among. Leave it out when every row of the statement is in the population.
    History nodes need ``series`` and ``as_raw`` needs ``basis`` (see :mod:`sigmarail.lang.query_sql`).
    """
    params = params or SqlParams()
    return _Lowering(column, params, population=population, series=series, basis=basis,
                     rank_partition=tuple(rank_partition))(node), params


def to_sql(node: Node, *, column: ColumnResolver, params: SqlParams | None = None) -> tuple[str, dict[str, Any]]:
    """Render ``node`` as ClickHouse SQL text plus its parameter values."""
    tree, bag = lower(node, column=column, params=params)
    return tree.sql(dialect="clickhouse"), bag.values


__all__ = [
    "LOWERINGS", "ColumnResolver", "HistorySeries", "SqlLoweringError", "SqlParams", "history_key", "lower", "to_sql",
]
