"""Field catalog and diagnostics used to validate expressions before they run.

A field that does not exist is a validation error (ADR 0003). Each field declares its
result type, price basis (ADR 0015) and the backends that can supply it, so state
namespaces such as ``pos`` are rejected in SQL.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from .values import Backend, Basis, ResultType

SQL_NAMESPACES = frozenset({"row", "metric", "param"})
"""Namespaces a SQL backend can resolve. State namespaces are evaluated only in Python."""

ALL_BACKENDS: frozenset[Backend] = frozenset({"python", "sql"})


@dataclass(frozen=True)
class FieldSpec:
    """One referenceable field, such as ``row.closeunadj`` or ``pos.entry_price``."""

    ns: str
    name: str
    type: ResultType
    basis: Basis = "none"
    backends: frozenset[Backend] = ALL_BACKENDS
    description: str = ""

    def __post_init__(self) -> None:
        if self.type != "number" and self.basis != "none":
            raise ValueError(f"{self.ns}.{self.name}: only numbers carry a price basis")
        if self.ns not in SQL_NAMESPACES and "sql" in self.backends:
            raise ValueError(f"{self.ns}.{self.name}: namespace {self.ns!r} has no SQL backend")


class FieldCatalog:
    """Immutable lookup of the fields available to an expression."""

    def __init__(self, fields: Iterable[FieldSpec] = ()) -> None:
        self._fields: dict[tuple[str, str], FieldSpec] = {}
        for spec in fields:
            key = (spec.ns, spec.name)
            if key in self._fields:
                raise ValueError(f"duplicate field {spec.ns}.{spec.name}")
            self._fields[key] = spec

    def get(self, ns: str, name: str) -> FieldSpec | None:
        return self._fields.get((ns, name))

    def __iter__(self):
        return iter(self._fields.values())


@dataclass(frozen=True)
class Diagnostic:
    """A validation problem at a path in the expression tree.

    ``rule_id`` names the rule the problem belongs to, when it belongs to one, so an editor
    can show it on that rule (strategy-editing design, section 3.2).
    """

    code: str
    path: str
    message: str
    rule_id: str | None = None


@dataclass
class CheckContext:
    """Inputs and collected diagnostics for one validation pass."""

    catalog: FieldCatalog
    namespaces: frozenset[str]
    backend: Backend | None = None
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def error(self, code: str, path: str, message: str) -> None:
        self.diagnostics.append(Diagnostic(code, path or "$", message))


@dataclass(frozen=True)
class Typed:
    """Result type and basis of a successfully checked node."""

    type: ResultType
    basis: Basis = "none"


__all__ = [
    "ALL_BACKENDS",
    "SQL_NAMESPACES",
    "CheckContext",
    "Diagnostic",
    "FieldCatalog",
    "FieldSpec",
    "Typed",
]
