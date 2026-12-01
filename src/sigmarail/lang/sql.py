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
        name = f"{self.prefix}{len(self.values)}"
        if isinstance(value, bool):
            kind = "Bool"
        elif isinstance(value, (int, float)):
            kind, value = "Float64", float(value)
        else:
            kind = "String"
        self.values[name] = value
        return exp.Placeholder(this=exp.var(name), kind=exp.DataType.build(kind, dialect="clickhouse"))


@dataclass
class _Lowering:
    column: ColumnResolver
    params: SqlParams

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
    probe = value.copy()
    if all(isinstance(i, (int, float)) and not isinstance(i, bool) for i in n.items):
        # ClickHouse IN matches numbers by hash, so -0.0 is not IN (0), and it rewrites
        # chains of equalities into IN. Adding +0.0 normalizes -0.0 to 0.0 (IEEE).
        probe = exp.Paren(this=exp.Add(this=_paren(probe), expression=lo.params.add(0)))
    test = exp.In(this=_paren(probe), expressions=[lo.params.add(i) for i in n.items])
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
    """Average-rank percentile over the rows that pass WHERE (ADR 0034).

    ``(rank_min + rank_max) / (2 * n)`` with ascending ranks 1..n, so ties share their average
    rank, the top value is 1 and a single row is 1. Rows whose value is NULL get NULL and
    sit in their own partition, so they never count in another row's ``n``.
    """
    value = lo(n.of)
    descending_is_top = n.direction == "desc"

    def window(func: exp.Expression, *, ordered: bool, frame: bool = False) -> exp.Expression:
        partition = [lo(n.within)] if n.within is not None else []
        partition.append(exp.Is(this=_paren(value.copy()), expression=exp.Null()))
        order = (exp.Order(expressions=[exp.Ordered(this=value.copy(), desc=not descending_is_top)])
                 if ordered else None)
        spec = (exp.WindowSpec(kind="RANGE", start="UNBOUNDED", start_side="PRECEDING", end="CURRENT ROW")
                if frame else None)
        return exp.Window(this=func, partition_by=partition, order=order, spec=spec)

    low = window(exp.Anonymous(this="rank"), ordered=True)
    high = window(exp.Count(this=exp.Star()), ordered=True, frame=True)
    total = window(exp.Count(this=exp.Star()), ordered=False)
    pct = exp.Div(this=exp.Paren(this=exp.Add(this=low, expression=high)),
                  expression=exp.Paren(this=exp.Mul(this=exp.Literal.number(2), expression=total)))
    return exp.Case(ifs=[exp.If(this=exp.Is(this=_paren(value.copy()), expression=exp.Null()), true=exp.Null())],
                    default=pct)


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


def lower(node: Node, *, column: ColumnResolver, params: SqlParams | None = None) -> tuple[exp.Expression, SqlParams]:
    """Lower ``node`` to a sqlglot expression and the parameters it uses."""
    params = params or SqlParams()
    return _Lowering(column, params)(node), params


def to_sql(node: Node, *, column: ColumnResolver, params: SqlParams | None = None) -> tuple[str, dict[str, Any]]:
    """Render ``node`` as ClickHouse SQL text plus its parameter values."""
    tree, bag = lower(node, column=column, params=params)
    return tree.sql(dialect="clickhouse"), bag.values


__all__ = ["LOWERINGS", "ColumnResolver", "SqlLoweringError", "SqlParams", "lower", "to_sql"]
