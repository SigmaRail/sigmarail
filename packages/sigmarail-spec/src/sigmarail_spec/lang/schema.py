"""Field catalog and diagnostics used to validate expressions before they run.

A field that does not exist is a validation error (ADR 0003). Each field declares its
result type, price basis (ADR 0015) and the backends that can supply it, so state
namespaces such as ``pos`` are rejected in SQL.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal, get_args

from .values import Backend, Basis, ResultType

SQL_NAMESPACES = frozenset({"row", "metric", "param"})
"""Namespaces a SQL backend can resolve. State namespaces are evaluated only in Python."""

ALL_BACKENDS: frozenset[Backend] = frozenset({"python", "sql"})


Unit = Literal[
    "fraction", "dollars", "price", "shares", "sessions", "calendar_days", "count", "ratio", "bool", "text", "date",
    "percent", "percentile", "dollars_millions", "reporting_currency",
]
"""What a field's value counts or measures (ADR 0082 rule 1). ``price`` is a price per share,
whose adjustment ``basis`` states; ``percent`` reads 105 for 105%; ``percentile`` is a 0–100
rank; ``dollars_millions`` is millions of US dollars; ``reporting_currency`` is an amount in the
company's reporting currency, not converted to US dollars (per share when its title says so)."""

UNITS: frozenset[str] = frozenset(get_args(Unit))


@dataclass(frozen=True)
class FieldSpec:
    """One referenceable field, such as ``row.closeunadj`` or ``pos.entry_price``.

    ``title``, ``unit`` and ``meaning`` are the plain text a person reads (ADR 0082): a
    short name, what the value counts, and one or two sentences on what it is.
    """

    ns: str
    name: str
    type: ResultType
    basis: Basis = "none"
    backends: frozenset[Backend] = ALL_BACKENDS
    description: str = ""
    title: str = ""
    unit: Unit | None = None
    meaning: str = ""

    def __post_init__(self) -> None:
        if self.type != "number" and self.basis != "none":
            raise ValueError(f"{self.ns}.{self.name}: only numbers carry a price basis")
        if self.ns not in SQL_NAMESPACES and "sql" in self.backends:
            raise ValueError(f"{self.ns}.{self.name}: namespace {self.ns!r} has no SQL backend")
        if self.unit is not None and self.unit not in UNITS:
            raise ValueError(f"{self.ns}.{self.name}: unknown unit {self.unit!r}")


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
    can show it on that rule (strategy-editing design, section 3.2). ``span`` is the
    ``(start, end)`` character range in the expression's text form the problem belongs to, when
    the expression was checked from text (ADR 0107 rule 5).
    """

    code: str
    path: str
    message: str
    rule_id: str | None = None
    span: tuple[int, int] | None = None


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
    "UNITS",
    "Unit",
]
