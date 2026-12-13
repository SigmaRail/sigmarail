"""The version 3 query object: one model for screener, data and Universe queries (ADR 0004).

Design: ``docs/architecture/strategy-expression-architecture.md`` section 4.4. Fields, the
filter, sort keys and the limit are all expressions. The output columns are exactly the
names in ``fields``; there is no hardcoded list of returned columns. Version 1 reads only
the ``screener`` dataset, one row per ticker for one session.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from .nodes import HISTORY_TYPES, Expr, Node, Rank, Ref
from .schema import CheckContext, Diagnostic, FieldCatalog, FieldSpec
from .values import ResultType, expected_type_message

QUERY_NAMESPACES = frozenset({"row", "param", "def"})
"""Namespaces a query may reference. ``def`` needs the enclosing document's definitions."""

QUERY_SOURCES = ("screener",)
"""Datasets a version 3 query may read."""

_FIELD_NAME = r"^[a-z][a-z0-9_]{0,62}$"


class OrderKey(BaseModel):
    """One sort key: an expression and a direction."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    expr: Expr
    direction: Literal["asc", "desc"] = "asc"


class Query(BaseModel):
    """A version 3 query. ``from`` in JSON is ``from_`` in Python."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    type: Literal["query"] = "query"
    version: Literal[3] = 3
    from_: Literal["screener"] = Field(alias="from")
    fields: dict[str, Expr] = Field(min_length=1, max_length=200)
    where: Expr | None = None
    order_by: list[OrderKey] = Field(default_factory=list, max_length=20)
    limit: Expr | None = None

    @field_validator("fields")
    @classmethod
    def _field_names(cls, value: dict[str, Any]) -> dict[str, Any]:
        bad = sorted(name for name in value if not re.match(_FIELD_NAME, name))
        if bad:
            raise ValueError(f"field names must match {_FIELD_NAME}: {', '.join(bad)}")
        return value


_QUERY_ADAPTER: TypeAdapter[Query] = TypeAdapter(Query)


def parse_query(data: Any) -> Query:
    """Validate JSON-compatible data into a :class:`Query`."""
    return _QUERY_ADAPTER.validate_python(data)


def dump_query(query: Query) -> dict[str, Any]:
    """Serialize a query to JSON-compatible data, with ``from`` as the key."""
    return query.model_dump(mode="json", by_alias=True)


def param_specs(params: dict[str, Any]) -> list[FieldSpec]:
    """``param`` fields for supplied parameter values; the value's type is the field's type."""
    specs: list[FieldSpec] = []
    for name, value in params.items():
        kind: ResultType
        if isinstance(value, bool):
            kind = "bool"
        elif isinstance(value, (int, float)):
            kind = "number"
        elif isinstance(value, str):
            kind = "string"
        else:
            raise TypeError(f"parameter {name!r} must be a number, string or boolean")
        specs.append(FieldSpec("param", name, kind))
    return specs


def _refs(node: Node):
    if isinstance(node, Ref):
        yield node
    for _, child in node.children():
        yield from _refs(child)


def _has_rank(node: Node) -> bool:
    return isinstance(node, Rank) or any(_has_rank(child) for _, child in node.children())


def _has_history(node: Node) -> bool:
    return isinstance(node, HISTORY_TYPES) or any(_has_history(child) for _, child in node.children())


def _check(node: Node, catalog: FieldCatalog, path: str, expected: ResultType | None) -> list[Diagnostic]:
    cx = CheckContext(catalog, QUERY_NAMESPACES, "sql")
    typed = node.check(cx, path)
    if typed is not None and expected is not None and typed.type != expected:
        cx.error("type_mismatch", path, expected_type_message(expected, typed.type))
    return cx.diagnostics


def check_query(query: Query, catalog: FieldCatalog) -> list[Diagnostic]:
    """Return every validation problem; an empty list means the query is valid.

    Every expression is checked for the ``sql`` backend with the ``row``, ``param`` and
    ``def`` namespaces. ``where`` must be true/false and ``limit`` a number computed from
    literals and parameters only, because SQL needs the row limit before reading rows.

    ``rank`` (ADR 0034) is allowed in ``fields`` and ``order_by`` but not ``where``, since
    it depends on which rows pass ``where``. History nodes (``lag``, ``window``, ``count``,
    ``since``, ``value_at``; ADR 0039) are allowed in ``fields``, ``where`` and ``order_by``:
    they read only the ticker's own sessions, which ``where`` does not change.
    """
    out: list[Diagnostic] = []
    for name, expr in query.fields.items():
        out += _check(expr, catalog, f"fields.{name}", None)
    if query.where is not None:
        if _has_rank(query.where):
            out.append(Diagnostic("rank_in_where", "where",
                                  "rank depends on which rows pass where, so it can't be used in where (ADR 0034)"))
        else:
            out += _check(query.where, catalog, "where", "bool")
    for i, key in enumerate(query.order_by):
        out += _check(key.expr, catalog, f"order_by[{i}].expr", None)
    if query.limit is not None:
        diags = _check(query.limit, catalog, "limit", "number")
        out += diags
        # A history node of literals still reads each ticker's sessions (#182).
        if not diags and (_has_history(query.limit) or any(r.ns != "param" for r in _refs(query.limit))):
            out.append(Diagnostic("limit_not_constant", "limit",
                                  "limit may use only literals and parameters"))
    return out


__all__ = [
    "QUERY_NAMESPACES",
    "QUERY_SOURCES",
    "OrderKey",
    "Query",
    "check_query",
    "dump_query",
    "param_specs",
    "parse_query",
]
