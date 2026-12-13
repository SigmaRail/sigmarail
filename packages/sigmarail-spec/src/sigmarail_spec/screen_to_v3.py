"""A Screens screen as a version 3 Universe query (ADR 0071 rule 7, #624).

A saved screen and a strategy's Universe query are the same mask over the screener (ADR 0051
rule 1): its ``where``, ``order_by`` and limit. Screens and the built-in templates speak
``universe_query_v1`` version 1 or 2 (:class:`sigmarail_spec.universe_query.UniverseQueryV1`).
Version 2 has the same nodes and adds a ``spine``, whose default is the screener's own. The
nodes map one to one onto version 3 nodes over the same source:

- ``col`` is a ``row`` ref and ``lit`` is a ``lit``;
- ``gt``/``gte``/``lt``/``lte``/``eq``, ``not`` and ``all``/``any`` keep their names and shapes,
  and ``neq`` is ``not`` of ``eq``;
- a ``formula`` chain ``a op b op c`` is the left-nested ``add``/``sub``/``mul``/``div``;
- a flag compared for equality with 1 or 0 is compared with true or false, as the version 3
  catalog serves flags (``SCREENER_FLAGS``);
- ``limit_per_day`` is the query's ``limit``, and Screens' tie-break by ticker is written out
  as a last ``ticker`` ascending sort key.

A part with no version 3 form is reported, never dropped: a partial mask is a different screen.
The converted query is checked against the screener catalog, so "usable in a strategy" means
the query validates. Each refusal names the field, when there is one, and its place in the
screen ("filter 2", "second sort key"), counted as a person reads the screen: filters are the
conditions in reading order. The answer is computed each time it is asked for, never stored.
"""

from __future__ import annotations

import re
from typing import Any

from .lang import (
    SCREENER_TABLE,
    FieldCatalog,
    check_query,
    parse_query,
    screener_catalog,
    screener_held_out,
    screener_not_joined,
)
from .lang.screener import _fields_doc, screener_text

SCREENER_SOURCES = frozenset({"screener", "daily_screener"})
_ARITH = {"+": "add", "-": "sub", "*": "mul", "/": "div"}
_COMPARISONS = frozenset({"gt", "gte", "lt", "lte", "eq"})
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")

UNSUPPORTED_KEYS = {
    "where_sql": "a condition written as SQL text",
    "post_where": "a condition applied after ranking",
    "computed": "computed columns",
    "joins": "joined tables",
    "spine": "a base table other than the daily screener's",
}
"""Parts of ``universe_query_v1`` (version 1 or 2) that change membership and that this conversion
refuses. ``spine`` counts only when it names a table other than the screener's own."""

NOT_CARRIED_OVER = frozenset({"computed columns"})
"""Refused parts a version 3 query could express (its fields are expressions) but this conversion
doesn't carry over yet. The others have no place in a version 3 query."""


class _Refused(Exception):
    def __init__(self, code: str, reason: str, *, field: str | None = None, place: str | None = None):
        super().__init__(reason)
        self.code, self.reason, self.field, self.place = code, reason, field, place


def _refusal(code: str, reason: str, field: str | None = None, place: str | None = None) -> dict[str, Any]:
    """``reason`` is a whole sentence for a person; ``code``, ``field`` and ``place`` are for clients."""
    return {"usable": False, "code": code, "reason": reason, "field": field, "place": place}


def _sort_place(index: int) -> str:
    return f"{_ORDINALS[index]} sort key" if index < len(_ORDINALS) else f"sort key {index + 1}"


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (list, dict, str)):
        return len(value) > 0
    return True


def _empty_where(where: Any) -> bool:
    """True when ``where`` holds no conditions: none, or ``all`` groups with nothing inside."""
    if where is None:
        return True
    if not isinstance(where, dict):
        return False
    items = where.get("items")
    return where.get("type") == "all" and isinstance(items, list) and all(_empty_where(i) for i in items)


def _ref(field: str) -> dict[str, Any]:
    return {"type": "ref", "ns": "row", "field": field}


class _Converter:
    def __init__(self, catalog: FieldCatalog) -> None:
        self.catalog = catalog
        self.used: list[tuple[str, str]] = []  # (field, place), in reading order
        self.places: dict[str, str] = {}  # version 3 path -> place
        self.filters = 0

    def operand(self, op: Any, place: str) -> dict[str, Any]:
        if not isinstance(op, dict):
            raise _Refused("no_v3_form", "has a value a strategy can't express", place=place)
        kind = op.get("type")
        if kind == "col":
            name = str(op.get("name") or "").strip()
            if not name:
                raise _Refused("no_v3_form", "names no field", place=place)
            if op.get("offset") not in (None, 0):
                raise _Refused("no_v3_form", "reads an earlier day's value, which can't be carried over automatically yet", field=name, place=place)
            self.used.append((name, place))
            return _ref(name)
        if kind == "lit":
            value = op.get("value")
            if value is None or not isinstance(value, (int, float, str, bool)):
                raise _Refused("no_v3_form", "has a value a strategy can't express", place=place)
            return {"type": "lit", "value": value}
        if kind == "formula":
            node = _ARITH.get(str(op.get("op") or ""))
            args = op.get("args")
            if node is None:
                raise _Refused("no_v3_form", f"uses the operator “{op.get('op')}”, which a strategy can't express", place=place)
            if not isinstance(args, list) or len(args) < 2:
                raise _Refused("no_v3_form", "has a formula with fewer than two values", place=place)
            first, *rest = (self.operand(a, place) for a in args)
            for right in rest:
                first = {"type": node, "left": first, "right": right}
            return first
        raise _Refused("no_v3_form", "has a value a strategy can't express", place=place)

    def node(self, node: Any, path: str) -> dict[str, Any] | None:
        kind = node.get("type") if isinstance(node, dict) else None
        if kind in ("all", "any"):
            items = node.get("items")
            if not isinstance(items, list):
                raise _Refused("no_v3_form", f"has an “{kind}” group with no list of conditions",
                               place=f"after filter {self.filters}" if self.filters else "filters")
            if kind == "any" and not items:
                raise _Refused("empty_any", "has an empty “any” group, which Screens can't run either",
                               place=f"after filter {self.filters}" if self.filters else "filters")
            kept: list[dict[str, Any]] = []
            for item in items:
                converted = self.node(item, f"{path}.items[{len(kept)}]")
                if converted is not None:
                    kept.append(converted)
            # An empty ``all`` is always true, as Screens reads it; so is an ``any`` that holds one.
            if not kept or (kind == "any" and len(kept) < len(items)):
                return None
            return {"type": kind, "items": kept}
        if kind == "not":
            item = self.node(node.get("item"), f"{path}.item")
            if item is None:
                raise _Refused("no_v3_form", "has a “not” with nothing inside it",
                               place=f"after filter {self.filters}" if self.filters else "filters")
            return {"type": "not", "item": item}
        if kind in _COMPARISONS or kind == "neq":
            self.filters += 1
            place = f"filter {self.filters}"
            self.places[path] = place
            try:
                left, right = self.operand(node.get("left"), place), self.operand(node.get("right"), place)
            except _Refused as exc:
                exc.field = exc.field or _first_col(node)
                raise
            if kind in ("eq", "neq"):
                left, right = self._flag(left, right), self._flag(right, left)
            cmp = {"type": "eq" if kind == "neq" else kind, "left": left, "right": right}
            if kind == "neq":
                self.places[f"{path}.item"] = place
                return {"type": "not", "item": cmp}
            return cmp
        self.filters += 1
        raise _Refused("no_v3_form", f"uses the condition “{kind}”, which a strategy can't express",
                       field=_first_col(node), place=f"filter {self.filters}")

    def _flag(self, value: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
        """Screens stores a flag as 1 or 0; compared with a true/false field, 1 is true and 0 false."""
        if value.get("type") != "lit" or other.get("type") != "ref":
            return value
        spec = self.catalog.get("row", other["field"])
        v = value.get("value")
        if spec is not None and spec.type == "bool" and not isinstance(v, bool) and v in (0, 1):
            return {"type": "lit", "value": bool(v)}
        return value

    def order_key(self, item: Any, index: int) -> dict[str, Any]:
        place = _sort_place(index)
        self.places[f"order_by[{index}]"] = place
        raw = item if isinstance(item, dict) else {}
        # UniverseQueryV1 lower-cases the direction and defaults it to descending.
        direction = str(raw.get("direction") or "desc").lower()
        if direction not in ("asc", "desc"):
            raise _Refused("bad_direction",
                           f"has the direction “{raw.get('direction')}”, which is neither ascending nor descending",
                           field=raw.get("field") if isinstance(raw.get("field"), str) else None, place=place)
        field = raw.get("field")
        if isinstance(field, str) and field:
            self.used.append((field, place))
            return {"expr": _ref(field), "direction": direction}
        if raw.get("expr") is None:
            raise _Refused("no_v3_form", "names no field", place=place)
        return {"expr": self.operand(raw.get("expr"), place), "direction": direction}


def _first_col(node: Any) -> str | None:
    """The first field a screen node names, reading left to right."""
    if isinstance(node, dict):
        if node.get("type") == "col":
            return str(node.get("name") or "").strip() or None
        node = list(node.values())
    if isinstance(node, list):
        for value in node:
            found = _first_col(value)
            if found:
                return found
    return None


def _node_at(document: Any, path: str) -> Any:
    """The node at a diagnostic path such as ``where.items[1].item.left``, or ``None``."""
    node = document
    for name, index in re.findall(r"([A-Za-z_]+)|\[(\d+)\]", path):
        if name:
            node = node.get(name) if isinstance(node, dict) else None
        else:
            node = node[int(index)] if isinstance(node, list) and int(index) < len(node) else None
        if node is None:
            return None
    return node


def _first_row_field(node: Any) -> str | None:
    if isinstance(node, dict):
        if node.get("type") == "ref" and node.get("ns") == "row":
            return str(node.get("field"))
        for value in node.values():
            found = _first_row_field(value)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _first_row_field(value)
            if found is not None:
                return found
    return None


def _field_at(query: dict[str, Any], path: str) -> str | None:
    """The first ``row`` field in the query node a diagnostic points at."""
    return _first_row_field(_node_at(query, path))


def _place_of(path: str, places: dict[str, str]) -> str | None:
    best = max((p for p in places if path == p or path.startswith(p + ".") or path.startswith(p + "[")),
               key=len, default=None)
    if best is not None:
        return places[best]
    if path.startswith("limit"):
        return "the limit"
    return None


def _strip_unit(text: str) -> str:
    return re.sub(r"\s*\([^()]*\)\s*$", "", text).strip()


def _title(name: str) -> str:
    """The field's served title without its unit; for a table with no titles, its column comment;
    else its name."""
    title = (screener_text().get(name) or ("",))[0]
    if title:
        return _strip_unit(title)
    table = screener_not_joined().get(name)
    for f in _fields_doc():
        if table and f.get("table") == table and str(f.get("column")) == name:
            return _strip_unit(str(f.get("description") or "")) or name
    return name


def _part(place: str | None) -> str:
    """The word for the part a place names: "sort", or "condition", as both screens say (#1005)."""
    return "sort" if place and "sort key" in place else "condition"


def _subject(place: str | None, field: str | None) -> str:
    """Who the sentence is about: the condition or sort by its field's title, else by its position."""
    if place == "the limit":
        return "Its limit"
    if not place or place == "filters" or place.startswith("after "):
        return "It"
    if field:
        return f"Its {_part(place)} “{_title(field)}”"
    if place.startswith("filter "):
        number = int(place.split(" ")[1])
        return (f"Its {_ORDINALS[number - 1]} condition" if number <= len(_ORDINALS)
                else f"Its condition number {number}")
    return f"Its {place}"


def _sentence(place: str | None, field: str | None, predicate: str) -> str:
    return f"{_subject(place, field)} {predicate.rstrip('.')}."


_BASIS_MISMATCH = ("mixes prices on different adjustment bases, such as prices as traded with prices "
                   "adjusted for splits, which a strategy doesn't allow")


def _unavailable(name: str, place: str | None) -> tuple[str, str] | None:
    """Why a screener column that exists is not in the catalog: rule 5's verdict, or rule 6.

    Written for a person: the field's title, and what would go wrong. The column name and the
    place are served beside the sentence as ``field`` and ``place``.
    """
    its = f"Its {_part(place)} “{_title(name)}”"
    verdict = screener_held_out().get(name)
    if verdict is not None:
        if "daily_fundamentals_restated" in verdict.through:
            # Restated figures and today's labels, shown on every date (ADR 0105 rule 5, #983).
            return "not_point_in_time", (f"{its} comes from restated company figures, which show values that were "
                                         "not known on that date, so a backtest could see the future.")
        return "not_point_in_time", (f"{its} isn't known to use only what was public by that day's close, so a "
                                     "backtest could see the future.")
    if name in screener_not_joined():
        return "not_joined", f"{its} comes from a forecast model, and a strategy can't yet say which model to use."
    return None


def screen_to_v3_query(spec: Any, catalog: FieldCatalog | None = None) -> dict[str, Any]:
    """``{"usable": True, "query": {...}}``, or ``{"usable": False, code, reason, field, place}``.

    ``catalog`` defaults to the screener catalog. A field a screen only shows (``select``) and
    the catalog lacks is left out of the query's fields: shown columns don't decide membership.
    """
    screener = catalog is None
    catalog = catalog or FieldCatalog(screener_catalog())
    if not isinstance(spec, dict) or not spec:
        return _refusal("no_query", "The screen is empty: it has no conditions, sort or limit to use.")
    version = spec.get("version", 2)
    if isinstance(version, bool) or version not in (1, 2):
        return _refusal("unknown_version", f"It is saved in a screen format (“{version}”) that can't be read.")
    source = spec.get("from")
    if source and str(source) not in SCREENER_SOURCES:
        return _refusal("other_source", "It reads data other than the daily screener, the only data a "
                                        "strategy's Universe reads.")
    # The screener's own spine is the default, not a custom one.
    unsupported = [label for key, label in UNSUPPORTED_KEYS.items()
                   if _present(spec.get(key)) and not (key == "spine" and spec.get(key) == SCREENER_TABLE)]
    if unsupported:
        # A strategy's fields are expressions, so computed columns could be written there; this
        # conversion doesn't carry them over. The other parts have no place in a Universe query.
        later = [label for label in unsupported if label in NOT_CARRIED_OVER]
        never = [label for label in unsupported if label not in NOT_CARRIED_OVER]
        clauses = ([f"{' and '.join(never)}, which a strategy's Universe can't express"] if never else []) + (
            [f"{' and '.join(later)}, which can't be carried over automatically yet"] if later else [])
        return _refusal("unsupported_part", f"It uses {'; and '.join(clauses)}.")

    conv = _Converter(catalog)
    try:
        where = None if _empty_where(spec.get("where")) else conv.node(spec.get("where"), "where")
        order_by = [conv.order_key(item, i) for i, item in enumerate(spec.get("order_by") or [])]
        if not any(key["expr"].get("type") == "ref" and key["expr"].get("field") == "ticker" for key in order_by):
            order_by.append({"expr": _ref("ticker"), "direction": "asc"})
        limit_value = spec.get("limit_per_day")
        limit = None
        if limit_value is not None:
            if isinstance(limit_value, bool) or not isinstance(limit_value, int) or limit_value < 1:
                raise _Refused("bad_limit", f"“{limit_value}” is not a whole number of stocks",
                               place="the limit")
            limit = {"type": "lit", "value": limit_value}
    except _Refused as exc:
        return _refusal(exc.code, _sentence(exc.place, exc.field, exc.reason), exc.field, exc.place)

    for name, place in conv.used:
        if catalog.get("row", name) is None:
            known = _unavailable(name, place) if screener else None
            code, sentence = known or (
                "unknown_field", f"Its {_part(place)} uses “{name}”, a field a strategy can't read.")
            return {"usable": False, "code": code, "reason": sentence, "field": name, "place": place}

    fields: dict[str, Any] = {"ticker": _ref("ticker")}
    for name in spec.get("select") or []:
        if isinstance(name, str) and name and name != "ticker" and catalog.get("row", name) is not None:
            fields[name] = _ref(name)
    query = {"type": "query", "version": 3, "from": "screener", "fields": fields,
             "where": where, "order_by": order_by, "limit": limit}

    problems = check_query(parse_query(query), catalog)
    if problems:
        first = problems[0]
        field, place = _field_at(query, first.path), _place_of(first.path, conv.places)
        predicate = (_BASIS_MISMATCH if first.code == "basis_mismatch"
                     else f"isn't valid in a strategy: {first.message.replace('row.', '')}")
        return _refusal(first.code, _sentence(place, field, predicate), field, place)
    return {"usable": True, "query": query}


__all__ = ["SCREENER_SOURCES", "UNSUPPORTED_KEYS", "screen_to_v3_query"]
