"""The method catalog: named, parameterised rule modules as version 3 edit operations (ADR 0054 rule 5).

One JSON file per method under ``packages/sigmarail-spec/methods/``. A method declares the slots
it fills, its params and the query fields it reads, what it requires, its sources, and the
ADR 0026 operations that insert it. Every rule id, param and def it writes already starts with
the method id and ``_``, so inserting it renames nothing.

Inserting applies the operations to a copy of the document, all or nothing, and refuses any
name collision; nothing is applied implicitly. ADR 0054: before a method enters the catalog its
builder verifies each cited source; a method without a verified source ships without a citation
and is marked ``unverified``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sigmarail_spec.edits import (
    AddRule,
    EditError,
    EditResult,
    SetAllocation,
    SetDef,
    SetParam,
    SetQuery,
    SetRegime,
    SetRiskMode,
    apply,
    parse_operation,
)

METHOD_KIND = "sigmarail.method"
METHOD_VERSION = 1
#: The catalog in a source checkout: ``packages/sigmarail-spec/methods/``.
CATALOG_DIR = Path(__file__).resolve().parents[2] / "methods"

SlotName = Literal["universe", "alpha", "portfolio", "risk", "execution"]


class Source(BaseModel):
    """A source the method's builder checked against the text (ADR 0054 rule 5)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    citation: str = Field(min_length=1)
    #: Where in the source the rule is, e.g. a chapter or page.
    locator: str = Field(min_length=1)
    verified_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class Method(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["sigmarail.method"]
    version: Literal[1]
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    slots: list[SlotName] = Field(min_length=1)
    verification: Literal["verified", "unverified"]
    #: Only verified sources; an unverified method has none (ADR 0054 rule 5).
    sources: list[Source] = Field(default_factory=list)
    #: How the method differs from its sources; with no sources, how it departs from the common form.
    differs_from_sources: str | None = None
    #: Methods whose names this method's rules read; insert them first.
    requires: list[str] = Field(default_factory=list)
    #: Universe query fields the method's rules read (``row.<name>``).
    reads_fields: list[str] = Field(default_factory=list)
    #: Query fields the method's query returns (a method that sets the query).
    provides_fields: list[str] = Field(default_factory=list)
    #: Param names the method declares, each set by one ``set_param`` operation.
    params: list[str] = Field(default_factory=list)
    operations: list[dict[str, Any]] = Field(min_length=1)

    @model_validator(mode="after")
    def _sources_match_verification(self) -> Method:
        if self.verification == "unverified" and self.sources:
            raise ValueError("an unverified method ships without a citation (ADR 0054 rule 5)")
        if self.verification == "verified" and not self.sources:
            raise ValueError("a verified method needs at least one verified source")
        return self

    def parsed_operations(self) -> list[Any]:
        return [parse_operation(op, i) for i, op in enumerate(self.operations)]


def problems(method: Method) -> list[str]:
    """What breaks the catalog's rules for one method; empty when it may enter the catalog."""
    out: list[str] = []
    prefix = f"{method.id}_"
    try:
        ops = method.parsed_operations()
    except EditError as exc:
        return [f"{method.id}: {exc}"]
    declared = []
    for i, op in enumerate(ops):
        if isinstance(op, AddRule):
            rule_id = str(op.rule.get("id", ""))
            if not rule_id.startswith(prefix):
                out.append(f"{method.id}: operation {i}: rule id {rule_id!r} must start with {prefix!r}")
            if op.after is not None and not op.after.startswith(prefix):
                out.append(f"{method.id}: operation {i}: inserts after {op.after!r}, which isn't its own rule")
        elif isinstance(op, (SetParam, SetDef)):
            if not op.name.startswith(prefix):
                out.append(f"{method.id}: operation {i}: {op.op} {op.name!r} must start with {prefix!r}")
            if op.value is None:
                out.append(f"{method.id}: operation {i}: a method only adds; it never removes {op.name!r}")
            if isinstance(op, SetParam):
                declared.append(op.name)
        elif not isinstance(op, (SetQuery, SetAllocation, SetRegime, SetRiskMode)):
            out.append(f"{method.id}: operation {i}: a method can't {op.op}")
        if isinstance(op, SetRiskMode) and op.mode != "rules":
            out.append(f"{method.id}: operation {i}: a method can only turn Risk rules on")
    if sorted(declared) != sorted(method.params):
        out.append(f"{method.id}: params {sorted(method.params)} don't match the set_param operations {sorted(declared)}")
    if any(op.slot not in method.slots for op in ops if isinstance(op, AddRule)):
        out.append(f"{method.id}: it adds rules to a slot it doesn't list")
    return out


def load_catalog(directory: Path | str | None = None) -> dict[str, Method]:
    """Every method in the catalog folder, by id. A file must be named ``<id>.json``."""
    folder = Path(directory) if directory is not None else CATALOG_DIR
    catalog: dict[str, Method] = {}
    for path in sorted(folder.glob("*.json")):
        method = Method.model_validate(json.loads(path.read_text(encoding="utf-8")))
        if path.stem != method.id:
            raise ValueError(f"{path.name}: the file must be named {method.id}.json")
        catalog[method.id] = method
    return catalog


def _names(method: Method) -> set[tuple[str, str]]:
    names = set()
    for op in method.parsed_operations():
        if isinstance(op, AddRule):
            names.add((op.slot, str(op.rule["id"])))
        elif isinstance(op, SetParam):
            names.add(("param", op.name))
        elif isinstance(op, SetDef):
            names.add(("def", op.name))
    return names


def _present(document: dict[str, Any], kind: str, name: str) -> bool:
    if kind == "param":
        return name in document.get("params", {})
    if kind == "def":
        return name in document.get("defs", {})
    return any(r.get("id") == name for r in document.get(kind, {}).get("rules", []))


def is_inserted(document: dict[str, Any], method: Method) -> bool:
    """True when every rule, param and def the method writes is in the document."""
    return all(_present(document, kind, name) for kind, name in _names(method))


def insert(document: dict[str, Any], method: Method, catalog: dict[str, Method] | None = None) -> EditResult:
    """Insert ``method`` into a copy of ``document``; all or nothing.

    Refused, with :class:`~sigmarail_spec.edits.EditError`, when a name it writes is already in
    the document, when it sets a part the document has already set (the query, the regime, an
    allocation field), or when a method it requires isn't inserted. The caller checks the base
    hash, as for any edit (ADR 0026).
    """
    for i, op in enumerate(method.parsed_operations()):
        if isinstance(op, AddRule) and _present(document, op.slot, str(op.rule["id"])):
            raise EditError(i, "name_collision", f"{op.slot} already has a rule {op.rule['id']!r}")
        if isinstance(op, (SetParam, SetDef)):
            kind = "param" if isinstance(op, SetParam) else "def"
            if _present(document, kind, op.name):
                raise EditError(i, "name_collision", f"the document already has a {kind} {op.name!r}")
        if isinstance(op, SetQuery) and document["universe"].get("query") is not None:
            raise EditError(i, "already_set", "the document already has a Universe query")
        if isinstance(op, SetRegime) and document.get("regime") is not None:
            raise EditError(i, "already_set", "the document already declares a regime")
        if isinstance(op, SetAllocation) and document["portfolio"]["allocation"].get(op.field) not in (None, []):
            raise EditError(i, "already_set", f"the allocation already sets {op.field}")
    for required in method.requires:
        needed = (catalog or {}).get(required)
        if needed is None:
            raise EditError(0, "unknown_method", f"{method.id} requires {required!r}, which isn't in the catalog")
        if not is_inserted(document, needed):
            raise EditError(0, "missing_requirement", f"{method.id} requires {required!r}; insert it first")
    return apply(document, method.operations)


__all__ = [
    "CATALOG_DIR",
    "METHOD_KIND",
    "METHOD_VERSION",
    "Method",
    "Source",
    "insert",
    "is_inserted",
    "load_catalog",
    "problems",
]
