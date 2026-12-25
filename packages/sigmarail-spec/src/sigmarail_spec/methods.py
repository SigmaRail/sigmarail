"""The method catalog: named, parameterised rule modules as version 3 edit operations (ADR 0054 rule 5).

One JSON file per method under ``packages/sigmarail-spec/methods/``, the source. ``tools/build.py``
copies them into the package data as they are written, and consumers read them here
(:func:`load_catalog`, :func:`list_methods`), never from the files. A method declares the slots
it fills, its params and the query fields it reads, what it requires, its sources, and the
ADR 0026 operations that insert it. Every rule id, param and def it writes already starts with
the method id and ``_``, so inserting it renames nothing.

Inserting is the ``insert_method`` edit operation (:func:`insert_by_id`; :func:`insert` for a
method object). It applies the method's operations all or nothing and refuses to replace
anything the document has: a rule, a param, a def, the query, the regime or an allocation field.
The one exception: a method that adds Risk rules switches Risk from none to rules, which loses nothing.
Nothing is applied implicitly. ADR 0054: before a method enters the catalog its
builder verifies each cited source; a method without a verified source ships without a citation
and is marked ``unverified``.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator, Sequence
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sigmarail_spec.document import GROUP_FIELD_SUFFIXES, Allocation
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
    _apply_one,
    apply,
    changed_items,
    parse_operation,
)
from sigmarail_spec.rules.slots import SLOTS

METHOD_KIND = "sigmarail.method"
METHOD_VERSION = 1
#: The catalog's source in a checkout: ``packages/sigmarail-spec/methods/``. Only the build and the
#: tests read it; everything else reads the package data.
CATALOG_DIR = Path(__file__).resolve().parents[2] / "methods"
#: Where ``tools/build.py`` copies the catalog, inside the package data.
PACKAGE_DATA = "data/methods"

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


def _refs(value: Any) -> Iterator[tuple[str, str]]:
    """Every ``(namespace, name)`` an expression, rule or operation value reads."""
    if isinstance(value, dict):
        if value.get("type") == "ref" and isinstance(value.get("ns"), str) and isinstance(value.get("field"), str):
            yield value["ns"], value["field"]
        for item in value.values():
            yield from _refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _refs(item)


def _reads(ops: Sequence[Any]) -> set[tuple[str, str]]:
    """What the operations read: params, defs, groups and the regime anywhere, and row fields
    outside the query.

    Inside the query ``row`` is the screener's own fields, not the names the query returns, so
    those are left out. An allocation group reads the query field it groups by.
    """
    out: set[tuple[str, str]] = set()
    for op in ops:
        if isinstance(op, SetQuery):
            out |= {(ns, name) for ns, name in _refs(op.value) if ns != "row"}
        elif isinstance(op, AddRule):
            out |= set(_refs(op.rule))
        elif isinstance(op, (SetAllocation, SetDef, SetRegime)):
            out |= set(_refs(op.value))
            if isinstance(op, SetAllocation) and op.field == "groups" and isinstance(op.value, list):
                out |= {("row", g["by"]) for g in op.value if isinstance(g, dict) and isinstance(g.get("by"), str)}
    return out


def _grouped_by(name: str) -> str:
    """The query field behind a ``grp`` field: ``sector`` for ``sector_positions`` (ADR 0082)."""
    return next((name[: -len(suffix) - 1] for suffix in GROUP_FIELD_SUFFIXES if name.endswith(f"_{suffix}")), name)


def _declares_regime(method: Method) -> bool:
    return any(isinstance(op, SetRegime) for op in method.parsed_operations())


def problems(method: Method, catalog: dict[str, Method] | None = None) -> list[str]:
    """What breaks the catalog's rules for one method; empty when it may enter the catalog.

    ``catalog`` is where the methods it requires are looked up; the served catalog when omitted.
    """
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
    known = load_catalog() if catalog is None else catalog
    for required in method.requires:
        if required not in known:
            out.append(f"{method.id}: requires {required!r}, which isn't in the catalog")
    usable = _names(method).union(*(_names(known[r]) for r in method.requires if r in known))
    for ns, name in sorted(_reads(ops)):
        if ns == "row" and name not in method.reads_fields:
            out.append(f"{method.id}: reads row.{name}, which isn't in its reads_fields")
        elif ns in ("param", "def") and (ns, name) not in usable:
            out.append(f"{method.id}: reads the {ns} {name!r}, which neither it nor a method it requires declares")
        elif ns == "grp" and _grouped_by(name) not in method.reads_fields:
            out.append(f"{method.id}: reads grp.{name}, the group of row.{_grouped_by(name)}, which isn't in its "
                       "reads_fields")
        elif ns == "regime" and not any(_declares_regime(m) for m in (method, *(known[r] for r in method.requires
                                                                                 if r in known))):
            out.append(f"{method.id}: reads regime.{name}, but neither it nor a method it requires declares the regime")
    return out


@lru_cache(maxsize=1)
def _served() -> dict[str, Method]:
    return _load(files("sigmarail_spec").joinpath(PACKAGE_DATA))


def _load(folder: Any) -> dict[str, Method]:
    catalog: dict[str, Method] = {}
    for path in sorted((p for p in folder.iterdir() if p.name.endswith(".json")), key=lambda p: p.name):
        method = Method.model_validate(json.loads(path.read_text(encoding="utf-8")))
        if path.name != f"{method.id}.json":
            raise ValueError(f"{path.name}: the file must be named {method.id}.json")
        catalog[method.id] = method
    return catalog


def load_catalog(directory: Path | str | None = None) -> dict[str, Method]:
    """Every method by id, sorted by id: the catalog in the installed package, or the files in
    ``directory`` when one is given. A file must be named ``<id>.json``."""
    return dict(_served()) if directory is None else _load(Path(directory))


class CatalogError(ValueError):
    """A request for a slot or a method id the catalog doesn't have."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _unknown_method_text(method_id: str) -> str:
    return f"No method has the id {method_id}. List the methods to see the ids you can use."


def served_params(method: Method) -> list[dict[str, Any]]:
    """The method's settings with their starting values, read from its ``set_param`` operations."""
    return [{"name": op.name, **copy.deepcopy(op.value)}
            for op in method.parsed_operations() if isinstance(op, SetParam) and op.value is not None]


def list_methods(slot: str | None = None, ids: Sequence[str] | None = None,
                 catalog: dict[str, Method] | None = None) -> list[dict[str, Any]]:
    """The catalog as it is served, sorted by id; ``slot`` and ``ids`` together keep the methods
    that match both. ``operations`` is included only when ``ids`` is given. An unknown slot or id
    is a :class:`CatalogError`, never an empty list."""
    known = load_catalog() if catalog is None else catalog
    if slot is not None and slot not in SLOTS:
        raise CatalogError("unknown_slot", f"No slot is named {slot}. Use universe, alpha, portfolio, risk or execution.")
    for method_id in ids or ():
        if method_id not in known:
            raise CatalogError("unknown_method", _unknown_method_text(method_id))
    rows = []
    for method_id in sorted(known):
        method = known[method_id]
        if (slot is not None and slot not in method.slots) or (ids is not None and method_id not in ids):
            continue
        row = method.model_dump(mode="json", exclude={"kind", "version", "params", "operations"})
        row["params"] = served_params(method)
        if ids is not None:
            row["operations"] = copy.deepcopy(method.operations)
        rows.append(row)
    return rows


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
    """True when every rule, param and def the method writes is in the document, and, for a method
    that declares the regime, when the document declares one: the author's own counts."""
    if _declares_regime(method) and document.get("regime") is None:
        return False
    return all(_present(document, kind, name) for kind, name in _names(method))


def _refusal(document: dict[str, Any], method: Method, catalog: dict[str, Method], index: int) -> EditError | None:
    """Why ``method`` can't be inserted into ``document``, or None. The sentences are the served
    refusal text: they name the method by its title, never its id."""
    intro = f'"{method.title}" was not inserted because'

    def collision(name: str) -> EditError:
        return EditError(index, "name_collision",
                         f"{intro} the strategy already has a rule, setting or definition named {name}. If this "
                         "method is already in the strategy, nothing more is needed. If the name belongs to "
                         "something else, remove that first.")

    for op in method.parsed_operations():
        if isinstance(op, AddRule) and _present(document, op.slot, str(op.rule["id"])):
            return collision(str(op.rule["id"]))
        if isinstance(op, (SetParam, SetDef)) and _present(document, "param" if isinstance(op, SetParam) else "def", op.name):
            return collision(op.name)
        if isinstance(op, SetQuery) and document["universe"].get("query") is not None:
            return EditError(index, "already_set", f"{intro} the strategy already has a Universe query. Keep your "
                                                   "query, or insert this method into a new strategy.")
        if isinstance(op, SetRegime) and document.get("regime") is not None:
            return EditError(index, "already_set", f"{intro} the strategy already declares a market regime. Keep "
                                                   "yours, or remove it first.")
        if isinstance(op, SetAllocation) and document["portfolio"]["allocation"].get(op.field) not in (None, []):
            title = Allocation.model_fields[op.field].title
            return EditError(index, "already_set", f"{intro} the strategy's allocation already sets {title}. Clear "
                                                   "that setting first, or keep what you have.")
    for required in method.requires:
        needed = catalog.get(required)
        if needed is None:
            return EditError(index, "catalog_fault",
                             f"{intro} it needs a method that is not in the list of methods. That is a fault in "
                             "the list, not in your strategy: this method cannot be inserted until the list is "
                             "corrected, and changing the strategy will not help.")
        if not is_inserted(document, needed):
            return EditError(index, "missing_requirement", f'{intro} it needs "{needed.title}" first. Insert that '
                                                           "method, then this one.")
    return None


def _insert_into(doc: dict[str, Any], method: Method, catalog: dict[str, Method], index: int) -> None:
    """Insert ``method`` into ``doc`` in place. Every failure carries ``index``, the place of the
    insert in the caller's batch; the caller discards ``doc`` on a failure."""
    refusal = _refusal(doc, method, catalog, index)
    if refusal is not None:
        raise refusal
    for op in method.parsed_operations():
        try:
            _apply_one(doc, op, index)
        except EditError as exc:
            raise EditError(index, exc.code, exc.message) from exc


def insert_by_id(doc: dict[str, Any], method_id: str, index: int) -> None:
    """The ``insert_method`` operation: insert the served method ``method_id`` into ``doc`` in place,
    as it stands at this point of the batch (``edits.apply`` works on a copy and discards it on a failure)."""
    catalog = load_catalog()
    method = catalog.get(method_id)
    if method is None:
        raise EditError(index, "unknown_method", _unknown_method_text(method_id))
    _insert_into(doc, method, catalog, index)


def insert(document: dict[str, Any], method: Method, catalog: dict[str, Method] | None = None) -> EditResult:
    """Insert ``method`` into a copy of ``document``; all or nothing.

    Refused, with :class:`~sigmarail_spec.edits.EditError`, when a name it writes is already in
    the document, when it sets a part the document has already set (the query, the regime, an
    allocation field), when a method it requires isn't inserted, or (``catalog_fault``) when one
    it requires isn't in ``catalog`` at all. The caller checks the base
    hash, as for any edit (ADR 0026). ``catalog`` is where required methods are looked up.
    """
    doc = apply(document, []).document  # a copy, after the outline check every edit makes
    _insert_into(doc, method, load_catalog() if catalog is None else catalog, 0)
    return EditResult(doc, frozenset(changed_items(document, doc)))


__all__ = [
    "CATALOG_DIR",
    "CatalogError",
    "METHOD_KIND",
    "METHOD_VERSION",
    "Method",
    "PACKAGE_DATA",
    "Source",
    "insert",
    "insert_by_id",
    "is_inserted",
    "list_methods",
    "load_catalog",
    "problems",
    "served_params",
]
