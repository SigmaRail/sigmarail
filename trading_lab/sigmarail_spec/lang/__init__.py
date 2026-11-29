"""SigmaRail expression language, version 1 of the unified grammar (ADR 0004).

Not yet consumed by queries, strategies or the LEAN runtime. It is the foundation for
implementation step 2 in ``docs/architecture/strategy-expression-architecture.md``.
"""

from __future__ import annotations

from typing import Any

from pydantic import TypeAdapter

from .nodes import (
    NODE_TYPES,
    Abs,
    Add,
    All,
    Any_,
    Coalesce,
    Div,
    Eq,
    EvalContext,
    EvaluationError,
    Expr,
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
    Mul,
    Neq,
    Node,
    Not,
    Ref,
    Sub,
)
from .schema import (
    ALL_BACKENDS,
    SQL_NAMESPACES,
    CheckContext,
    Diagnostic,
    FieldCatalog,
    FieldSpec,
    Typed,
)
from .values import UNKNOWN, Backend, Basis, ResultType, Value, is_unknown

_ADAPTER: TypeAdapter[Expr] = TypeAdapter(Expr)


def parse_expr(data: Any) -> Node:
    """Validate JSON-compatible data into an expression tree."""
    return _ADAPTER.validate_python(data)


def dump_expr(expr: Node) -> dict[str, Any]:
    """Serialize an expression tree to JSON-compatible data."""
    return expr.model_dump(mode="json")


def check_expr(
    expr: Node,
    catalog: FieldCatalog,
    *,
    namespaces: frozenset[str] | set[str],
    expected: ResultType | None = None,
    backend: Backend | None = None,
) -> list[Diagnostic]:
    """Return every validation problem; an empty list means the expression is valid."""
    cx = CheckContext(catalog, frozenset(namespaces), backend)
    typed = expr.check(cx, "")
    if typed is not None and expected is not None and typed.type != expected:
        cx.error("type_mismatch", "$", f"expected a {expected} expression, got {typed.type}")
    return cx.diagnostics


def evaluate(expr: Node, values: dict[tuple[str, str], Any]) -> Value:
    """Evaluate an expression in Python. ``None`` inputs are unknown values."""
    return expr.evaluate(EvalContext(values))


__all__ = [
    "ALL_BACKENDS",
    "NODE_TYPES",
    "SQL_NAMESPACES",
    "UNKNOWN",
    "Abs",
    "Add",
    "All",
    "Any_",
    "Backend",
    "Basis",
    "CheckContext",
    "Coalesce",
    "Diagnostic",
    "Div",
    "Eq",
    "EvalContext",
    "EvaluationError",
    "Expr",
    "FieldCatalog",
    "FieldSpec",
    "Gt",
    "Gte",
    "If",
    "In",
    "IsKnown",
    "Lit",
    "Lt",
    "Lte",
    "Max",
    "Min",
    "Mul",
    "Neq",
    "Node",
    "Not",
    "Ref",
    "ResultType",
    "Sub",
    "Typed",
    "Value",
    "check_expr",
    "dump_expr",
    "evaluate",
    "is_unknown",
    "parse_expr",
]
