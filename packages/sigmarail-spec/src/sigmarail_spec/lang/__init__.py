"""SigmaRail expression language, version 1 of the unified grammar (ADR 0004).

The version 3 query object (``Query``, section 4.4 of
``docs/architecture/strategy-expression-architecture.md``) and the ``screener`` field catalog
are built on it, and version 3 strategy documents (``sigmarail_spec.document``) use it for every
Universe query and rule condition. :mod:`.text` holds the one text form of an expression: its
parser, exact printer and checker (ADR 0107).
"""

from __future__ import annotations

from typing import Any

from pydantic import TypeAdapter

from .nodes import (
    AS_RAW_RATIO,
    HISTORY_TYPES,
    MAX_HISTORY_SESSIONS,
    NODE_TYPES,
    WINDOW_FUNCTIONS,
    Abs,
    Pow,
    AsRaw,
    Add,
    All,
    Any_,
    Coalesce,
    Count,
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
    history_lookback,
    literal_sessions,
)
from .query import (
    QUERY_NAMESPACES,
    QUERY_SOURCES,
    OrderKey,
    Query,
    check_query,
    dump_query,
    param_specs,
    parse_query,
    unsupported_look_back_reads,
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
from .point_in_time import POINT_IN_TIME, ColumnVerdict, column_verdict
from .screener import (
    SCREENER_BASIS,
    SCREENER_TABLE,
    SCREENER_TABLE_PREFIXES,
    screener_catalog,
    screener_field_tables,
    screener_held_out,
    screener_not_joined,
    screener_text_columns,
)
from .text import Checked, Printed, TextError, check_text, field_prefix, parse_text, print_text
from .values import UNKNOWN, Backend, Basis, ResultType, Value, expected_type_message, is_unknown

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
        cx.error("type_mismatch", "$", expected_type_message(expected, typed.type))
    return cx.diagnostics


def evaluate(expr: Node, values: dict[tuple[str, str], Any]) -> Value:
    """Evaluate an expression in Python. ``None`` inputs are unknown values."""
    return expr.evaluate(EvalContext(values))


__all__ = [
    "ALL_BACKENDS",
    "POINT_IN_TIME",
    "ColumnVerdict",
    "column_verdict",
    "AS_RAW_RATIO",
    "HISTORY_TYPES",
    "MAX_HISTORY_SESSIONS",
    "NODE_TYPES",
    "QUERY_NAMESPACES",
    "QUERY_SOURCES",
    "SCREENER_BASIS",
    "SCREENER_TABLE",
    "SCREENER_TABLE_PREFIXES",
    "SQL_NAMESPACES",
    "UNKNOWN",
    "WINDOW_FUNCTIONS",
    "Abs",
    "Pow",
    "AsRaw",
    "Add",
    "All",
    "Any_",
    "Backend",
    "Basis",
    "CheckContext",
    "Checked",
    "Coalesce",
    "Count",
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
    "Lag",
    "Lit",
    "Lt",
    "Lte",
    "Max",
    "Min",
    "Mul",
    "Neq",
    "Node",
    "Not",
    "Printed",
    "TextError",
    "OrderKey",
    "Query",
    "Rank",
    "Ref",
    "ResultType",
    "Since",
    "Sub",
    "Typed",
    "Value",
    "ValueAt",
    "Window",
    "check_expr",
    "check_query",
    "check_text",
    "dump_expr",
    "dump_query",
    "evaluate",
    "field_prefix",
    "history_lookback",
    "is_unknown",
    "literal_sessions",
    "param_specs",
    "parse_expr",
    "parse_query",
    "parse_text",
    "print_text",
    "screener_catalog",
    "screener_field_tables",
    "screener_held_out",
    "screener_not_joined",
    "screener_text_columns",
    "unsupported_look_back_reads",
]
