"""Lower SigmaRail expression trees to ClickHouse SQL as sqlglot trees (ADR 0010, ADR 0018).

Every literal becomes a typed ClickHouse query parameter, so no value is ever spliced into
SQL text. Unknown values map to SQL ``NULL``; the lowering of each node keeps the Python
evaluator's three-valued semantics, which ``tests/test_lang_sql_parity.py`` checks against a
real ClickHouse server.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sigmarail_spec.lang import (
    NODE_TYPES,
    SQL_NAMESPACES,
    Abs,
    Add,
    All,
    Any_,
    Coalesce,
    Div,
    Eq,
    Gt,
    Gte,
    If,
    In,
    IsKnown,
    Lit,
    Lt,
    Lte,
    Max,
    Min,
    Rank,
    Mul,
    Neq,
    Node,
    Not,
    Ref,
    Sub,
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
class _Lowering:
    column: ColumnResolver
    params: SqlParams
    #: True for the rows a ``rank`` ranks among; ``None`` when every row counts (ADR 0041).
    population: exp.Expression | None = None

    def __call__(self, node: Node) -> exp.Expression:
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
        partition = [lo(n.within)] if n.within is not None else []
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


LOWERINGS: dict[type[Node], Callable[[Any, _Lowering], exp.Expression]] = {
    Lit: _lit, Ref: _ref,
    Gt: _cmp(exp.GT), Gte: _cmp(exp.GTE), Lt: _cmp(exp.LT), Lte: _cmp(exp.LTE),
    Eq: _cmp(exp.EQ), Neq: _cmp(exp.NEQ), In: _in,
    All: _all, Any_: _any, Not: _not,
    Add: _arith(exp.Add), Sub: _arith(exp.Sub), Mul: _arith(exp.Mul), Div: _div,
    Min: _extreme("least"), Max: _extreme("greatest"), Abs: _abs,
    IsKnown: _is_known, Coalesce: _coalesce, If: _if, Rank: _rank,
}
"""Node type → lowering. A host adding a node with an ``sql`` backend registers it here."""

assert set(LOWERINGS) == set(NODE_TYPES), "every expression node needs a SQL lowering"


def lower(
    node: Node, *, column: ColumnResolver, params: SqlParams | None = None, population: exp.Expression | None = None,
) -> tuple[exp.Expression, SqlParams]:
    """Lower ``node`` to a sqlglot expression and the parameters it uses.

    ``population`` is a non-NULL boolean expression that is true for the rows a ``rank``
    ranks among. Leave it out when every row of the statement is in the population.
    """
    params = params or SqlParams()
    return _Lowering(column, params, population)(node), params


def to_sql(node: Node, *, column: ColumnResolver, params: SqlParams | None = None) -> tuple[str, dict[str, Any]]:
    """Render ``node`` as ClickHouse SQL text plus its parameter values."""
    tree, bag = lower(node, column=column, params=params)
    return tree.sql(dialect="clickhouse"), bag.values


__all__ = ["LOWERINGS", "ColumnResolver", "SqlLoweringError", "SqlParams", "lower", "to_sql"]
