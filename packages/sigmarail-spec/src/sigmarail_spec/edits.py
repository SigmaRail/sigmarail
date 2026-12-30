"""Editing version 3 strategy documents (ADR 0026, ADR 0027; strategy-editing design, section 3).

People in Studio and agents through SigmaRail MCP edit the same document. This module is
the shared contract for that:

- :func:`check_outline`: the only check a save must pass (ADR 0027 rule 1).
- :func:`diagnose`: every problem with a document, located by rule ID, however incomplete.
- :func:`describe_rules`: a plain-language line per rule that parses.
- :func:`requirements`: what the document leaves out or leaves unused; never blocks (ADR 0086).
- :func:`items`: the document split into the smallest parts that change independently.
- :func:`apply`: ID-addressed edit operations, applied all or nothing (ADR 0026 rule 5).
- :func:`describe_changes`: each item that differs between two documents, with its description
  on each side (#1480).
- :func:`merge_documents`: the three-way merge Studio runs (design section 6.4). This is the
  reference implementation; Studio's TypeScript twin is tested against the same fixtures.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from .document import (
    DOCUMENT_KIND, DOCUMENT_VERSION, EMPTY_SLOT_TEXT, MISSING_QUERY_TEXT, Allocation, DocumentError, ParamSpec,
    DECIDE_VALUES, RegimeBlock, Schedule, StrategyDocument, inline_defs, missing_limit_text, parse_document, validate_document,
)
from .lang import Diagnostic, parse_expr
from .lang.nodes import FIELD_TITLES
from .lang.query import Query
from .requirements import REQUIREMENTS, WrittenParts, has_order_key, written_rule
from .rules import Rule
from .rules.slots import SLOTS
from .run_costs import FILL_FIELD_TITLES, FILL_NAMESPACE

RULE_ID = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
TOP_LEVEL = ("kind", "version", "name", "params", "defs", "schedule",
             "universe", "alpha", "portfolio", "risk", "execution")
#: Top-level fields a document may leave out (ADR 0033).
OPTIONAL_TOP_LEVEL = ("regime",)
ALLOCATION_FIELDS = ("order_by", "max_positions", "max_weight", "max_exposure", "cash_buffer", "overflow")
#: Allocation fields a document may omit (ADR 0045): absent means no group limits.
OPTIONAL_ALLOCATION_FIELDS = ("groups",)
RULE_FIELDS = ("label", "when", "then", "priority", "once")


def canonical(value: Any) -> str:
    """Canonical JSON used to compare item values: sorted keys, compact separators."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def blank_document(name: str = "Untitled strategy") -> dict[str, Any]:
    """The smallest document that passes the outline check: every part present, nothing in it.

    It saves (ADR 0027) and reports what is missing. The query and the allocation limits are
    null until set.
    """
    return {
        "kind": DOCUMENT_KIND, "version": DOCUMENT_VERSION, "name": name, "params": {}, "defs": {},
        "schedule": {"decide": "at_close"},
        "universe": {"query": None, "rules": []},
        "alpha": {"rules": []},
        "portfolio": {"rules": [], "allocation": {f: [] if f == "order_by" else None for f in ALLOCATION_FIELDS}},
        "risk": {"mode": "none"},
        "execution": {"rules": []},
    }


def _slot_rules(document: dict[str, Any], slot: str) -> list[dict[str, Any]]:
    body = document.get(slot)
    rules = body.get("rules") if isinstance(body, dict) else None
    return rules if isinstance(rules, list) else []


# ----- 3.1 outline -------------------------------------------------------------------------


def check_outline(document: Any) -> list[Diagnostic]:
    """Problems that make a document impossible to save or address; empty means it can be saved.

    Works on the raw JSON: the top-level parts and their JSON types, each slot's rule list,
    rule IDs (pattern and unique per slot) and the two forms of ``risk``.
    """

    def bad(path: str, message: str, rule_id: str | None = None) -> Diagnostic:
        return Diagnostic("invalid_outline", path, message, rule_id)

    if not isinstance(document, dict):
        return [bad("$", "a strategy document must be a JSON object")]
    out: list[Diagnostic] = []
    for key in TOP_LEVEL:
        if key not in document:
            out.append(bad(key, f"{key} is required"))
    for key in document:
        if key not in TOP_LEVEL and key not in OPTIONAL_TOP_LEVEL:
            out.append(bad(key, f"{key} is not part of a strategy document"))
    if document.get("kind", DOCUMENT_KIND) != DOCUMENT_KIND:
        out.append(bad("kind", f"kind must be {DOCUMENT_KIND!r}"))
    if document.get("version", DOCUMENT_VERSION) != DOCUMENT_VERSION:
        out.append(bad("version", f"version must be {DOCUMENT_VERSION}"))
    if "name" in document and not isinstance(document["name"], str):
        out.append(bad("name", "name must be a string"))
    for key in ("params", "defs", "schedule"):
        if key in document and not isinstance(document[key], dict):
            out.append(bad(key, f"{key} must be an object"))

    expected = {"universe": {"query", "rules"}, "alpha": {"rules"}, "portfolio": {"rules", "allocation"},
                "execution": {"rules"}}
    for slot, keys in expected.items():
        body = document.get(slot)
        if slot not in document:
            continue
        if not isinstance(body, dict):
            out.append(bad(slot, f"{slot} must be an object"))
            continue
        if set(body) != keys:
            out.append(bad(slot, f"{slot} must have exactly: {', '.join(sorted(keys))}"))
    universe = document.get("universe")
    if isinstance(universe, dict) and "query" in universe and not isinstance(universe["query"], (dict, type(None))):
        out.append(bad("universe.query", "the query must be an object or null"))
    portfolio = document.get("portfolio")
    if isinstance(portfolio, dict) and "allocation" in portfolio:
        allocation = portfolio["allocation"]
        if not isinstance(allocation, dict) or not (
                set(ALLOCATION_FIELDS) <= set(allocation) <= set(ALLOCATION_FIELDS) | set(OPTIONAL_ALLOCATION_FIELDS)):
            out.append(bad("portfolio.allocation",
                           f"the allocation must be an object with exactly: {', '.join(ALLOCATION_FIELDS)}, "
                           f"and optionally {', '.join(OPTIONAL_ALLOCATION_FIELDS)}"))

    risk = document.get("risk")
    if "risk" in document and not (risk == {"mode": "none"} or (isinstance(risk, dict) and set(risk) == {"rules"})):
        out.append(bad("risk", 'risk must be {"mode": "none"} or {"rules": [...]}'))

    for slot in SLOTS:
        body = document.get(slot)
        if not isinstance(body, dict) or "rules" not in body:
            continue
        rules = body["rules"]
        if not isinstance(rules, list):
            out.append(bad(f"{slot}.rules", "rules must be a list"))
            continue
        seen: set[str] = set()
        for i, rule in enumerate(rules):
            path = f"{slot}.rules[{i}]"
            if not isinstance(rule, dict):
                out.append(bad(path, "each rule must be an object"))
                continue
            rule_id = rule.get("id")
            if not isinstance(rule_id, str) or not RULE_ID.match(rule_id):
                out.append(bad(f"{path}.id", "a rule ID is a lowercase letter, then up to 62 lowercase letters, digits or _"))
                continue
            if rule_id in seen:
                out.append(bad(f"{slot}.rules[id={rule_id}].id", f"rule ID {rule_id!r} is used twice in {slot}", rule_id))
            seen.add(rule_id)
    return out


# ----- 3.2 diagnostics ---------------------------------------------------------------------


def _error_path(prefix: str, loc: Sequence[Any], raw: Any) -> str:
    """A readable path for a Pydantic error location; tagged-union names are dropped."""
    path, node = prefix, raw
    for part in loc:
        if isinstance(node, dict) and isinstance(part, str) and part not in node and node.get("type") == part:
            continue  # the discriminator Pydantic adds for an expression node
        if isinstance(part, int):
            path += f"[{part}]"
            node = node[part] if isinstance(node, list) and part < len(node) else None
        else:
            path = f"{path}.{part}" if path else str(part)
            node = node.get(part) if isinstance(node, dict) else None
    return path or "$"


EMPTY_SORT_KEY_MESSAGE = "This sort key is empty. Choose a field or a formula, or remove it."


def _blank(value: Any) -> bool:
    """Nothing is chosen here yet: null, empty text, a list of blanks, or an expression of only blanks."""
    if value is None or value == "":
        return True
    if isinstance(value, list):
        return all(_blank(item) for item in value)
    if not isinstance(value, dict) or not isinstance(value.get("type"), str) or value["type"] == "lit":
        return False
    if value["type"] == "ref":
        # A field with no namespace is a mistake of its own, not a key with nothing chosen.
        return _blank(value.get("field"))
    return all(_blank(item) for name, item in value.items() if name != "type")


def _empty_sort_keys(prefix: str, raw: Any) -> list[str]:
    """The `expr` paths of the Universe sort keys with no field or formula chosen yet: what Studio's
    "+ add sort key" writes, and each choice in it before a field is picked or anything is typed
    (#1402 decision 5). Portfolio's own order is not covered (#434)."""
    keys = raw.get("order_by") if prefix == "universe.query" and isinstance(raw, dict) else None
    if not isinstance(keys, list):
        return []
    return [f"{prefix}.order_by[{i}].expr" for i, key in enumerate(keys) if isinstance(key, dict) and _blank(key.get("expr"))]


# Schema problems that nothing being chosen can't cause: a property or a node type the schema doesn't have.
_NOT_FROM_EMPTY = {"extra_forbidden", "union_tag_invalid"}


def _schema_errors(exc: ValidationError, prefix: str, raw: Any, rule_id: str | None = None, written: Any = None) -> list[Diagnostic]:
    """`raw` is what was validated, with definitions inlined; `written` is the same part as the author wrote it."""
    out, seen = [], set()
    # Empty is read from what the author wrote: a key that reads a definition is not empty, whatever the definition holds.
    empty = _empty_sort_keys(prefix, raw if written is None else written)
    for err in exc.errors(include_url=False):
        path = _error_path(prefix, err["loc"], raw)
        message = err["msg"].removeprefix("Value error, ")
        # An empty sort key is said once, at the key, in place of each schema message that nothing
        # being chosen causes beneath it. Any other problem of the key keeps its own message.
        key = next((at for at in empty if path == at or path.startswith((at + ".", at + "["))), None)
        if key and err["type"] not in _NOT_FROM_EMPTY:
            path, message = key, EMPTY_SORT_KEY_MESSAGE
        if (path, message) in seen:
            continue
        seen.add((path, message))
        out.append(Diagnostic("schema", path, message, rule_id))
    return out


_SORT_KEY = re.compile(r"^universe\.query\.order_by\[(\d+)\]")


def _filled_sort_keys(query: Any, found: Sequence[Diagnostic]) -> list[int] | None:
    """Where the query's filled-in sort keys are, when empty ones are all that is wrong with it; otherwise None."""
    if not found or any(d.message != EMPTY_SORT_KEY_MESSAGE for d in found):
        return None
    empty = {d.path for d in found}
    return [i for i in range(len(query["order_by"])) if f"universe.query.order_by[{i}].expr" not in empty]


def _at_written_key(diag: Diagnostic, kept: list[int]) -> Diagnostic:
    """A sort key's problem at the key's place in the query as written, not in the query without its empty keys."""
    path = _SORT_KEY.sub(lambda m: f"universe.query.order_by[{kept[int(m.group(1))]}]", diag.path)
    return replace(diag, path=path)


def _inline(part: Any, defs: dict[str, Any], path: str, rule_id: str | None = None) -> tuple[Any, list[Diagnostic]]:
    try:
        return inline_defs(part, defs), []
    except DocumentError as exc:
        diags = exc.diagnostics or [Diagnostic("invalid_document", path, str(exc))]
        return None, [Diagnostic(d.code, path, d.message, rule_id) for d in diags]


def _validate(model: Any, part: Any, path: str, defs: dict[str, Any], rule_id: str | None = None) -> list[Diagnostic]:
    resolved, problems = _inline(part, defs, path, rule_id)
    if problems:
        return problems
    try:
        model(resolved)
    except ValidationError as exc:
        return _schema_errors(exc, path, resolved, rule_id, written=part)
    return []


_RULE_INDEX = re.compile(r"^(universe|alpha|portfolio|risk|execution)\.rules\[(\d+)\]")
_PLACEHOLDER_ALLOCATION = {"order_by": [], "max_positions": {"type": "lit", "value": 1},
                           "max_weight": {"type": "lit", "value": 1}, "max_exposure": {"type": "lit", "value": 1},
                           "cash_buffer": {"type": "lit", "value": 0}, "overflow": "skip"}


#: The order a person meets a document's problems in (#863): Settings first, then the slots in the
#: order they run, the query before Universe's rules, and Portfolio's rules before its limits.
PROBLEM_ORDER = ("name", "params", "defs", "schedule", "regime", "universe.query", "universe", "alpha",
                 "portfolio.rules", "portfolio", "risk", "execution")


def _problem_rank(path: str) -> int:
    for rank, prefix in enumerate(PROBLEM_ORDER):
        if path == prefix or path.startswith((prefix + ".", prefix + "[")):
            return rank
    return len(PROBLEM_ORDER)


def diagnose(document: Any) -> list[Diagnostic]:
    """Every problem with a document, in the order a person fixes them (:data:`PROBLEM_ORDER`;
    the order within one part is kept). An empty list means it can run (ADR 0027)."""
    return sorted(_diagnose(document), key=lambda d: _problem_rank(d.path))


def _diagnose(document: Any) -> list[Diagnostic]:
    """Every problem with a document; an empty list means it can run (ADR 0027).

    1. Outline problems, returned alone when there are any.
    2. Schema problems of each part: a rule, the query, a param, a def, the schedule, the
       allocation. A rule's path uses its ID (``alpha.rules[id=a1].when``) and the
       diagnostic carries ``rule_id``.
    3. Semantic checks (:func:`validate_document`) on every part that passed step 2. A broken
       rule is left out of them rather than hiding problems elsewhere, and so is a Universe
       sort key with nothing chosen yet (#1385). When the query is broken in any other way, or
       a param or a def is, rules can't be type-checked, and only empty slots are reported.
    """
    outline = check_outline(document)
    if outline:
        return outline

    out: list[Diagnostic] = []
    defs: dict[str, Any] = document["defs"]
    context_ok = True

    name = document["name"]
    if not 1 <= len(name) <= 200:
        out.append(Diagnostic("schema", "name", "the name must be 1 to 200 characters"))
    for pname, spec in document["params"].items():
        found = _validate(ParamSpec.model_validate, spec, f"params.{pname}", {})
        out += found
        context_ok = context_ok and not found
    for dname, expr in document["defs"].items():
        found = _validate(parse_expr, {"type": "ref", "ns": "def", "field": dname}, f"defs.{dname}", defs)
        if not found:
            found = _validate(parse_expr, expr, f"defs.{dname}", defs)
        out += found
        context_ok = context_ok and not found
    schedule_problems = _validate(Schedule.model_validate, document["schedule"], "schedule", {})
    out += schedule_problems
    if document.get("regime") is not None:
        found = _validate(RegimeBlock.model_validate, document["regime"], "regime", {})
        out += found
        context_ok = context_ok and not found
    query = document["universe"]["query"]
    kept_keys: list[int] | None = None
    if query is None:
        out.append(Diagnostic("missing_query", "universe.query", MISSING_QUERY_TEXT))
        context_ok = False
    else:
        found = _validate(Query.model_validate, query, "universe.query", defs)
        kept_keys = _filled_sort_keys(query, found)
        if kept_keys is not None:
            # An empty key reads nothing, so the rest of the query is checked without it (#1385).
            out += found
            query = {**query, "order_by": [query["order_by"][i] for i in kept_keys]}
            found = [_at_written_key(d, kept_keys) for d in _validate(Query.model_validate, query, "universe.query", defs)]
        out += found
        context_ok = context_ok and not found

    valid_rules: dict[str, list[dict[str, Any]]] = {}
    dropped: set[str] = set()
    for slot in SLOTS:
        valid_rules[slot] = []
        for rule in _slot_rules(document, slot):
            rid = rule["id"]
            found = _validate(Rule.model_validate, rule, f"{slot}.rules[id={rid}]", defs, rid)
            out += found
            if found:
                dropped.add(slot)
            else:
                valid_rules[slot].append(rule)

    allocation = document["portfolio"]["allocation"]
    allocation_problems = [Diagnostic("missing_value", f"portfolio.allocation.{f}", missing_limit_text(f))
                           for f in ALLOCATION_FIELDS if allocation[f] is None]
    if not allocation_problems:
        allocation_problems = _validate(Allocation.model_validate, allocation, "portfolio.allocation", defs)
    out += allocation_problems

    if not context_ok:
        for slot in ("universe", "alpha", "portfolio", "execution"):
            if not _slot_rules(document, slot):
                out.append(Diagnostic("empty_slot", f"{slot}.rules", EMPTY_SLOT_TEXT[slot]))
        return out

    assembled = copy.deepcopy(document)
    assembled["universe"]["query"] = copy.deepcopy(query)
    if schedule_problems:
        assembled["schedule"] = {"decide": "at_close"}
    if out and any(d.path == "name" for d in out):
        assembled["name"] = "untitled"
    kept_groups = False
    if allocation_problems:
        placeholder = dict(_PLACEHOLDER_ALLOCATION)
        # Valid group limits stay, so rules reading grp fields are still checked (ADR 0045).
        groups = allocation.get("groups")
        if groups is not None and not _validate(Allocation.model_validate, {**placeholder, "groups": groups},
                                                "portfolio.allocation", defs):
            placeholder["groups"] = groups
            kept_groups = True
        assembled["portfolio"]["allocation"] = placeholder
    for slot in SLOTS:
        if slot == "risk" and "rules" not in assembled["risk"]:
            continue
        assembled[slot]["rules"] = valid_rules[slot]
    parsed = parse_document(assembled)
    for diag in validate_document(parsed):
        # A rule left out for its own problem would make its slot look empty, or a side look uncovered.
        if diag.code in ("empty_slot", "uncovered_side") and diag.path.split(".")[0] in dropped:
            continue
        if allocation_problems and diag.path.startswith("portfolio.allocation") and not (
                kept_groups and diag.path.startswith("portfolio.allocation.groups")):
            continue
        match = _RULE_INDEX.match(diag.path)
        if match:
            slot, index = match.group(1), int(match.group(2))
            rid = valid_rules[slot][index]["id"]
            path = f"{slot}.rules[id={rid}]" + diag.path[match.end():]
            out.append(Diagnostic(diag.code, path, diag.message, rid))
        else:
            out.append(diag if kept_keys is None else _at_written_key(diag, kept_keys))
    return out


# ----- 3.3 rule descriptions ---------------------------------------------------------------


@contextmanager
def plain_field_titles() -> Iterator[None]:
    """Describe field references by their served titles, exactly as Studio's Universe labels them
    (#671), and a run cost's ``fill`` fields by theirs. A field with no title,
    such as a parameter or a name the query defines, keeps its name."""
    from .authoring_v3 import authoring_fields

    titles = {(f.ns, f.name): f.title for f in authoring_fields() if f.title}
    titles |= {(FILL_NAMESPACE, name): title for name, title in FILL_FIELD_TITLES.items()}
    token = FIELD_TITLES.set(titles)
    try:
        yield
    finally:
        FIELD_TITLES.reset(token)


def describe_rules(document: dict[str, Any]) -> dict[str, str]:
    """``{"<slot>.rule.<id>": description}`` for every rule that parses; others are omitted.
    Fields are named by their plain titles (:func:`plain_field_titles`)."""
    with plain_field_titles():
        return _describe_rules(document)


def _describe_rules(document: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for slot in SLOTS:
        for rule in _slot_rules(document, slot):
            if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
                continue
            try:
                out[f"{slot}.rule.{rule['id']}"] = Rule.model_validate(rule).describe()
            except ValidationError:
                continue
    return out


def describe_expressions(document: dict[str, Any]) -> dict[str, str]:
    """``{document path: description}`` for every expression the editor shows that parses.

    Paths are those of Studio's expression editors: ``universe.query.where``,
    ``universe.query.fields.<name>``, ``universe.query.order_by[<i>].expr``,
    ``universe.query.limit``, ``defs.<name>``, ``<slot>.rules[id=<id>].when``,
    ``<slot>.rules[id=<id>].then[<i>].<field>``, ``portfolio.allocation.<field>`` and
    ``portfolio.allocation.order_by[<i>].expr``. An expression that does not parse, such as
    one still being written, is omitted. Fields are named by their plain titles.
    """
    with plain_field_titles():
        return _describe_expressions(document)


def _describe_expressions(document: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}

    def put(path: str, value: Any) -> None:
        if not isinstance(value, dict) or not isinstance(value.get("type"), str):
            return
        try:
            out[path] = parse_expr(value).describe()
        except (ValidationError, ValueError, TypeError):
            return

    def order_keys(path: str, keys: Any) -> None:
        for i, key in enumerate(keys if isinstance(keys, list) else []):
            if isinstance(key, dict):
                put(f"{path}[{i}].expr", key.get("expr"))

    universe = document.get("universe")
    query = universe.get("query") if isinstance(universe, dict) else None
    if isinstance(query, dict):
        put("universe.query.where", query.get("where"))
        for name, expr in (query.get("fields") or {}).items():
            put(f"universe.query.fields.{name}", expr)
        order_keys("universe.query.order_by", query.get("order_by"))
        put("universe.query.limit", query.get("limit"))
    for name, expr in (document.get("defs") or {}).items():
        put(f"defs.{name}", expr)
    for slot in SLOTS:
        for rule in _slot_rules(document, slot):
            if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
                continue
            base = f"{slot}.rules[id={rule['id']}]"
            put(f"{base}.when", rule.get("when"))
            for i, action in enumerate(rule.get("then") if isinstance(rule.get("then"), list) else []):
                if isinstance(action, dict):
                    for key, value in action.items():
                        if key != "type":
                            put(f"{base}.then[{i}].{key}", value)
    portfolio = document.get("portfolio")
    allocation = portfolio.get("allocation") if isinstance(portfolio, dict) else None
    if isinstance(allocation, dict):
        for key, value in allocation.items():
            if key == "order_by":
                order_keys("portfolio.allocation.order_by", value)
            elif key == "groups":
                for i, group in enumerate(value if isinstance(value, list) else []):
                    if isinstance(group, dict):
                        for limit in ("max_positions", "max_weight"):
                            put(f"portfolio.allocation.groups[{i}].{limit}", group.get(limit))
            else:
                put(f"portfolio.allocation.{key}", value)
    return out


# ----- coverage requirements (ADR 0086) ----------------------------------------------------


def requirements(document: Any) -> list[dict[str, Any]]:
    """Whether the document meets each coverage requirement, read from the parts that parse.

    Empty for a document with a broken outline: a missing result never means met.
    """
    if check_outline(document):
        return []
    defs, allocation = document["defs"], document["portfolio"]["allocation"]
    parts = WrittenParts(
        rules=tuple(written_rule(slot, rule, defs) for slot in SLOTS for rule in _slot_rules(document, slot)),
        has_order_key=has_order_key(allocation["order_by"], defs))
    results = []
    for requirement in REQUIREMENTS:
        met, paths = requirement.check(parts)
        results.append({"id": requirement.id, "met": met, "paths": paths})
    return results


# ----- 2. items ----------------------------------------------------------------------------


def items(document: dict[str, Any]) -> dict[str, Any]:
    """The document as items, the smallest parts that change independently (design section 2)."""
    out: dict[str, Any] = {"name": document["name"], "schedule": document["schedule"],
                           "universe.query": document["universe"]["query"]}
    if document.get("regime") is not None:
        out["regime"] = document["regime"]
    for pname, spec in document["params"].items():
        out[f"params.{pname}"] = spec
    for dname, expr in document["defs"].items():
        out[f"defs.{dname}"] = expr
    risk_rules = "rules" in document["risk"]
    out["risk.mode"] = "rules" if risk_rules else "none"
    for slot in SLOTS:
        if slot == "risk" and not risk_rules:
            continue
        rules = _slot_rules(document, slot)
        for rule in rules:
            out[f"{slot}.rule.{rule['id']}"] = rule
        out[f"{slot}.order"] = [r["id"] for r in rules]
    allocation = document["portfolio"]["allocation"]
    for fname in ALLOCATION_FIELDS:
        out[f"portfolio.allocation.{fname}"] = allocation[fname]
    for fname in OPTIONAL_ALLOCATION_FIELDS:
        if fname in allocation:
            out[f"portfolio.allocation.{fname}"] = allocation[fname]
    return out


def from_items(values: dict[str, Any], *, param_order: Iterable[str] = (), def_order: Iterable[str] = ()) -> dict[str, Any]:
    """Rebuild a document from items, in canonical slot order."""

    def ordered(prefix: str, preferred: Iterable[str]) -> list[str]:
        names = [k[len(prefix):] for k in values if k.startswith(prefix)]
        first = [n for n in preferred if n in names]
        return first + [n for n in names if n not in first]

    doc = blank_document(values["name"])
    doc["schedule"] = values["schedule"]
    doc["universe"]["query"] = values["universe.query"]
    if values.get("regime") is not None:
        doc["regime"] = values["regime"]
    doc["params"] = {n: values[f"params.{n}"] for n in ordered("params.", param_order)}
    doc["defs"] = {n: values[f"defs.{n}"] for n in ordered("defs.", def_order)}
    if values.get("risk.mode") == "rules":
        doc["risk"] = {"rules": []}
    for slot in SLOTS:
        if slot == "risk" and "rules" not in doc["risk"]:
            continue
        doc[slot]["rules"] = [values[f"{slot}.rule.{rid}"] for rid in values.get(f"{slot}.order", [])
                              if f"{slot}.rule.{rid}" in values]
    for fname in ALLOCATION_FIELDS:
        doc["portfolio"]["allocation"][fname] = values[f"portfolio.allocation.{fname}"]
    for fname in OPTIONAL_ALLOCATION_FIELDS:
        if f"portfolio.allocation.{fname}" in values:
            doc["portfolio"]["allocation"][fname] = values[f"portfolio.allocation.{fname}"]
    return doc


_RULE_ORDER_KEYS = frozenset(f"{slot}.order" for slot in SLOTS)


def _is_rule_order(key: str) -> bool:
    """Whether an item key is a slot's rule order. A param, def or rule may itself be named
    ``order`` (``params.order``, ``defs.order``, ``<slot>.rule.order``); those are ordinary items."""
    return key in _RULE_ORDER_KEYS


def changed_items(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    """Item keys whose value differs, or that exist on one side only."""
    a, b = items(before), items(after)
    return {k for k in set(a) | set(b) if k not in a or k not in b or canonical(a[k]) != canonical(b[k])}


# ----- describing a change (#1480) ---------------------------------------------------------


def _moved(before: Sequence[str], after: Sequence[str]) -> bool:
    """Whether the rules on both sides are in a different order; an added or removed rule is no move."""
    return [r for r in before if r in after] != [r for r in after if r in before]


def _change_order(before: dict[str, Any], after: dict[str, Any], a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """Every item key of either document in document order: name, params, defs, schedule, regime,
    the Universe query, then each slot (its Risk mode, its rules, their order, its allocation)."""

    def both(prefix: str, first: Iterable[str], second: Iterable[str]) -> list[str]:
        return [f"{prefix}{n}" for n in dict.fromkeys([*first, *second])]

    keys = ["name", *both("params.", after["params"], before["params"]),
            *both("defs.", after["defs"], before["defs"]), "schedule", "regime", "universe.query"]
    for slot in SLOTS:
        if slot == "risk":
            keys.append("risk.mode")
        keys += both(f"{slot}.rule.", b.get(f"{slot}.order", []), a.get(f"{slot}.order", []))
        keys.append(f"{slot}.order")
        if slot == "portfolio":
            keys += both("portfolio.allocation.", ALLOCATION_FIELDS, OPTIONAL_ALLOCATION_FIELDS)
    return keys


#: Titles of the parts that have no title of their own (#1480, decision 3). The schedule's is the
#: Spec's title for that setting and is read from there.
_PART_TITLES = {"name": "Strategy name", "regime": "Market regime", "universe.query": "Universe query",
                "risk.mode": "Risk mode"}
_RULE_ORDER_TITLE = "Rule order"


def _rule_name(rule: Any) -> tuple[str, str]:
    """``(label, ID)`` of a stored rule; the label is empty when it is missing, empty or only spaces."""
    label = rule.get("label") if isinstance(rule, dict) else None
    rule_id = rule.get("id") if isinstance(rule, dict) else None
    return (label if isinstance(label, str) and label.strip() else ""), str(rule_id)


def _order_text(document: dict[str, Any], slot: str) -> str:
    """The slot's rules in order, joined by ", then ". A rule is named by its label, or by its ID
    when the label is blank. Where two rules would get the same name, each is written as its label
    then its ID in brackets, or as its ID alone when its label is blank."""
    named = [_rule_name(rule) for rule in _slot_rules(document, slot)]
    names = [label or rule_id for label, rule_id in named]
    return ", then ".join(
        name if names.count(name) == 1 else (f"{label} ({rule_id})" if label else rule_id)
        for name, (label, rule_id) in zip(names, named))


def _schedule_text(value: Any) -> str | None:
    """The served title of the time, then the minutes when they are stored: what the document
    says, not what runs. None when the time has no served title or the minutes are not a whole number."""
    if not isinstance(value, dict) or not isinstance(value.get("decide"), str):
        return None
    title = DECIDE_VALUES.get(value["decide"], {}).get("title")
    minutes = value.get("minutes")
    if title is None or minutes is None:
        return title
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes != int(minutes):
        return None
    return f"{title}; {Schedule.model_fields['minutes'].title}: {int(minutes)}"


def _risk_mode_text(value: Any) -> str | None:
    # Imported here because that module builds on this package's documents.
    from .authoring_v3 import RISK_MODE_TEXT

    return RISK_MODE_TEXT[value][0] if isinstance(value, str) and value in RISK_MODE_TEXT else None


def _item_text(item: str, value: Any) -> tuple[str | None, str | None, str | None]:
    """``(title, unit, display)`` of an item as the Spec serves them; None where it has none.

    An allocation setting has its field's served title, the words shown beside its value and its
    display hint. A rule is titled by its label, or by its ID when the label is empty or only
    spaces; a param or def by its name. The six parts with no title of their own have a fixed one.
    """
    head, _, name = item.partition(".")
    if item.startswith("portfolio.allocation."):
        info = Allocation.model_fields.get(item.removeprefix("portfolio.allocation."))
        extra = info.json_schema_extra if info is not None and isinstance(info.json_schema_extra, dict) else {}
        return (info.title if info is not None else None) or None, extra.get("unit_text"), extra.get("display")
    if head in ("params", "defs"):
        return name, None, None
    if _is_rule_order(item):
        return _RULE_ORDER_TITLE, None, None
    if item == "schedule":
        return Schedule.model_fields["decide"].title, None, None
    if item in _PART_TITLES:
        return _PART_TITLES[item], None, None
    if name.startswith("rule."):
        label, _ = _rule_name(value)
        return label or name.removeprefix("rule."), None, None
    return None, None, None


def describe_changes(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """One entry for each item (:func:`items`) that differs between two documents, in document order.

    Both documents must pass :func:`check_outline`. An entry has ``item`` (the item key), ``change``
    (``added``, ``removed``, ``changed`` or ``moved``), ``before`` and ``after`` (the item's stored
    value on each side, None on the side without it), ``described`` and the served ``title``,
    ``unit`` and ``display`` of the part (None where the Spec has none).

    ``described`` is ``[{path, before, after}]``: the plain description on each side, from
    :func:`describe_rules` and :func:`describe_expressions` with their paths. A rule has one line,
    its own description; a rule added to a slot that then holds other rules has a second, with path
    ``<slot>.order``, ``before`` None and ``after`` the slot's rules in order after the change.
    The schedule, the Risk mode and a rule order have one line, built from served titles and left
    out when both sides read the same. Any other item has a line for each of its expressions whose
    description differs. A description is None when that side has no such part or the part can't
    be described; that never means the part is unchanged, and a change is never left out because
    it can't be described. A name, a param and the regime have no descriptions.

    ``<slot>.order`` is listed, as ``moved``, only when rules on both sides are in a different
    order. Two equal documents give an empty list.
    """
    a, b = items(before), items(after)
    rules = (describe_rules(before), describe_rules(after))
    expressions = (describe_expressions(before), describe_expressions(after))
    out: list[dict[str, Any]] = []
    for key in _change_order(before, after, a, b):
        if key not in a and key not in b:
            continue
        if key in a and key in b and canonical(a[key]) == canonical(b[key]):
            continue
        described: list[dict[str, Any]] = []
        if _is_rule_order(key):
            if key not in a or key not in b or not _moved(a[key], b[key]):
                continue
            change = "moved"
            slot = key.removesuffix(".order")
            described = [{"path": key, "before": _order_text(before, slot), "after": _order_text(after, slot)}]
        else:
            change = "added" if key not in a else "removed" if key not in b else "changed"
            if ".rule." in key:
                described = [{"path": key, "before": rules[0].get(key), "after": rules[1].get(key)}]
                slot = key.partition(".")[0]
                if change == "added" and len(b[f"{slot}.order"]) > 1:
                    described.append({"path": f"{slot}.order", "before": None, "after": _order_text(after, slot)})
            elif key in ("schedule", "risk.mode"):
                text = _schedule_text if key == "schedule" else _risk_mode_text
                described = [{"path": key, "before": text(a.get(key)), "after": text(b.get(key))}]
            else:
                paths = [p for p in dict.fromkeys([*expressions[0], *expressions[1]])
                         if p == key or p.startswith((f"{key}.", f"{key}["))]
                described = [{"path": p, "before": expressions[0].get(p), "after": expressions[1].get(p)}
                             for p in paths if expressions[0].get(p) != expressions[1].get(p)]
        if not _is_rule_order(key) and ".rule." not in key:
            described = [line for line in described if line["before"] != line["after"]]
        elif _is_rule_order(key) and described[0]["before"] == described[0]["after"]:
            described = []
        title, unit, display = _item_text(key, b[key] if key in b else a[key])
        out.append({"item": key, "change": change, "before": a.get(key), "after": b.get(key),
                    "described": described, "title": title, "unit": unit, "display": display})
    return out


# ----- 3.4 edit operations -----------------------------------------------------------------

SlotName = Literal["universe", "alpha", "portfolio", "risk", "execution"]


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AddRule(_Op):
    op: Literal["add_rule"]
    slot: SlotName
    rule: dict[str, Any]
    after: str | None


class RemoveRule(_Op):
    op: Literal["remove_rule"]
    slot: SlotName
    rule: str


class MoveRule(_Op):
    op: Literal["move_rule"]
    slot: SlotName
    rule: str
    after: str | None


class SetRule(_Op):
    op: Literal["set_rule"]
    slot: SlotName
    rule: str
    field: Literal["label", "when", "then", "priority", "once"]
    value: Any


class SetName(_Op):
    op: Literal["set_name"]
    value: str


class SetSchedule(_Op):
    op: Literal["set_schedule"]
    value: dict[str, Any]


class SetQuery(_Op):
    op: Literal["set_query"]
    value: dict[str, Any]


class SetAllocation(_Op):
    op: Literal["set_allocation"]
    field: Literal["order_by", "max_positions", "max_weight", "max_exposure", "cash_buffer", "overflow", "groups"]
    value: Any


class SetParam(_Op):
    op: Literal["set_param"]
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    value: dict[str, Any] | None


class SetDef(_Op):
    op: Literal["set_def"]
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    value: Any


class SetRegime(_Op):
    """Declare, replace or (with ``null``) remove the ``regime`` block (ADR 0033)."""

    op: Literal["set_regime"]
    value: dict[str, Any] | None


class SetRiskMode(_Op):
    op: Literal["set_risk_mode"]
    mode: Literal["none", "rules"]
    discard_rules: bool = False


class InsertMethod(_Op):
    """Insert a method from the catalog, by id (ADR 0054 rule 5). It is refused when it would
    replace a rule, param or def of the same name, the Universe query, the regime or an allocation
    field the document already has, or when a method it requires is not inserted yet. A method that
    adds Risk rules switches a document whose Risk mode is "none" to "rules"; nothing is lost,
    because "none" holds no rule or setting."""

    op: Literal["insert_method"]
    method: str


Operation = Annotated[
    Union[AddRule, RemoveRule, MoveRule, SetRule, SetName, SetSchedule, SetQuery, SetAllocation,
          SetParam, SetDef, SetRegime, SetRiskMode, InsertMethod],
    Field(discriminator="op"),
]
_OPERATION = TypeAdapter(Operation)


class EditError(ValueError):
    """An operation that can't be applied; nothing in the batch is applied."""

    def __init__(self, index: int, code: str, message: str) -> None:
        super().__init__(f"operation {index}: {message}")
        self.index = index
        self.code = code
        self.message = message


@dataclass(frozen=True)
class EditResult:
    document: dict[str, Any]
    touched: frozenset[str] = field(default_factory=frozenset)
    #: For each touched item, the positions in ``operations`` of the operations named on it. An
    #: operation is named on each item whose value it changed. One that adds, removes or moves a
    #: rule is named on that rule's item when it is touched, on ``<slot>.order`` when
    #: :func:`describe_changes` lists it (rules on both sides in a different order) and the rule is
    #: in the slot on both sides, and otherwise on every rule added to that slot. Every item
    #: ``describe_changes`` lists names at least one operation; a ``<slot>.order`` it doesn't list
    #: names none.
    changed_by: dict[str, tuple[int, ...]] = field(default_factory=dict)


def parse_operation(data: Any, index: int = 0) -> Any:
    try:
        return _OPERATION.validate_python(data)
    except ValidationError as exc:
        first = exc.errors(include_url=False)[0]
        where = ".".join(str(p) for p in first["loc"])
        raise EditError(index, "invalid_operation", f"{where}: {first['msg']}" if where else first["msg"]) from exc


def _rules(doc: dict[str, Any], slot: str, index: int) -> list[dict[str, Any]]:
    if slot == "risk" and "rules" not in doc["risk"]:
        raise EditError(index, "risk_mode_none", "Risk has no rules while its mode is none; set_risk_mode to rules first")
    return doc[slot]["rules"]


def _position(rules: list[dict[str, Any]], rule_id: str, slot: str, index: int) -> int:
    for i, rule in enumerate(rules):
        if rule.get("id") == rule_id:
            return i
    raise EditError(index, "unknown_rule", f"{slot} has no rule {rule_id!r}")


def _insert_after(rules: list[dict[str, Any]], rule: dict[str, Any], after: str | None, slot: str, index: int) -> None:
    if after is None:
        rules.insert(0, rule)
        return
    try:
        at = _position(rules, after, slot, index)
    except EditError:
        raise EditError(index, "unknown_after", f"{slot} has no rule {after!r} to insert after") from None
    rules.insert(at + 1, rule)


def _apply_one(doc: dict[str, Any], op: Any, index: int) -> None:
    if isinstance(op, AddRule):
        rules = _rules(doc, op.slot, index)
        rule_id = op.rule.get("id")
        if not isinstance(rule_id, str) or not RULE_ID.match(rule_id):
            raise EditError(index, "invalid_rule_id", "a rule needs an ID: a lowercase letter, then lowercase letters, digits or _")
        if any(r.get("id") == rule_id for r in rules):
            raise EditError(index, "duplicate_rule", f"{op.slot} already has a rule {rule_id!r}")
        _insert_after(rules, copy.deepcopy(op.rule), op.after, op.slot, index)
    elif isinstance(op, RemoveRule):
        rules = _rules(doc, op.slot, index)
        del rules[_position(rules, op.rule, op.slot, index)]
    elif isinstance(op, MoveRule):
        rules = _rules(doc, op.slot, index)
        rule = rules.pop(_position(rules, op.rule, op.slot, index))
        if op.after == op.rule:
            raise EditError(index, "unknown_after", "a rule can't be moved after itself")
        _insert_after(rules, rule, op.after, op.slot, index)
    elif isinstance(op, SetRule):
        rules = _rules(doc, op.slot, index)
        rule = rules[_position(rules, op.rule, op.slot, index)]
        if op.value is None and op.field in ("priority", "once"):
            rule.pop(op.field, None)
        else:
            rule[op.field] = copy.deepcopy(op.value)
    elif isinstance(op, SetName):
        doc["name"] = op.value
    elif isinstance(op, SetSchedule):
        doc["schedule"] = copy.deepcopy(op.value)
    elif isinstance(op, SetQuery):
        doc["universe"]["query"] = copy.deepcopy(op.value)
    elif isinstance(op, SetAllocation):
        if op.field in OPTIONAL_ALLOCATION_FIELDS and op.value is None:
            doc["portfolio"]["allocation"].pop(op.field, None)  # ADR 0045: null removes the field
        else:
            doc["portfolio"]["allocation"][op.field] = copy.deepcopy(op.value)
    elif isinstance(op, (SetParam, SetDef)):
        table = doc["params"] if isinstance(op, SetParam) else doc["defs"]
        kind = "param" if isinstance(op, SetParam) else "def"
        if op.value is None:
            if op.name not in table:
                raise EditError(index, f"unknown_{kind}", f"there is no {kind} {op.name!r} to remove")
            del table[op.name]
        else:
            table[op.name] = copy.deepcopy(op.value)
    elif isinstance(op, SetRegime):
        if op.value is None:
            doc.pop("regime", None)
        else:
            doc["regime"] = copy.deepcopy(op.value)
    elif isinstance(op, SetRiskMode):
        has_rules = "rules" in doc["risk"]
        if op.mode == "rules" and not has_rules:
            doc["risk"] = {"rules": []}
        elif op.mode == "none" and has_rules:
            if doc["risk"]["rules"] and not op.discard_rules:
                raise EditError(index, "rules_exist", "Risk still has rules; remove them or pass discard_rules: true")
            doc["risk"] = {"mode": "none"}
    elif isinstance(op, InsertMethod):
        # The catalog module builds on this one, so it is imported here, when the operation runs.
        from .methods import insert_by_id

        insert_by_id(doc, op.method, index)


def _snapshot(document: dict[str, Any]) -> dict[str, str]:
    return {key: canonical(value) for key, value in items(document).items()}


def apply(document: dict[str, Any], operations: Sequence[Any]) -> EditResult:
    """Apply ``operations`` in order to a copy of ``document``; all or nothing.

    The document must pass :func:`check_outline`. Operations don't check expression contents;
    :func:`diagnose` does, so a rule may be added before its condition is filled in.
    ``touched`` is the set of item keys whose value changed, and ``changed_by`` names the
    operations that changed each of them.
    """
    outline = check_outline(document)
    if outline:
        raise EditError(0, "invalid_outline", f"the document can't be edited: {outline[0].path}: {outline[0].message}")
    doc = copy.deepcopy(document)
    steps: dict[str, list[int]] = {}
    rule_steps: list[tuple[int, str, str]] = []  # (operation, slot, rule ID) for each rule added, removed or moved
    for index, data in enumerate(operations):
        op = data if isinstance(data, _Op) else parse_operation(data, index)
        was = _snapshot(doc)  # an operation changes rules in place, so compare canonical text
        _apply_one(doc, op, index)
        now = _snapshot(doc)
        for key in dict.fromkeys([*was, *now]):
            if was.get(key) == now.get(key):
                continue
            if not _is_rule_order(key):
                steps.setdefault(key, []).append(index)
            slot, _, rule_id = key.partition(".rule.")
            if rule_id and slot in SLOTS and (key not in was or key not in now):
                rule_steps.append((index, slot, rule_id))
        if isinstance(op, MoveRule):
            rule_steps.append((index, op.slot, op.rule))
    start, end = items(document), items(doc)
    touched = frozenset(changed_items(document, doc))
    named: dict[str, set[int]] = {key: set(steps.get(key, ())) for key in touched}
    for index, slot, rule_id in rule_steps:
        rule_key, order_key = f"{slot}.rule.{rule_id}", f"{slot}.order"
        before, after = start.get(order_key), end.get(order_key)
        on = [rule_key] if rule_key in touched else []
        if (before is not None and after is not None and _moved(before, after)
                and rule_id in before and rule_id in after):
            on.append(order_key)
        if not on:
            on = [f"{slot}.rule.{added}" for added in after or () if added not in (before or ())]
        for key in on:
            named[key].add(index)
    changed_by = {key: tuple(sorted(by)) for key, by in named.items()}
    return EditResult(doc, touched, changed_by)


# ----- 6.4 three-way merge (reference for Studio) ------------------------------------------

_MISSING = object()


@dataclass(frozen=True)
class MergeConflict:
    key: str
    base: Any
    mine: Any
    theirs: Any


@dataclass(frozen=True)
class MergeResult:
    """The merged document; a conflicting item keeps their value until it is resolved."""

    document: dict[str, Any]
    conflicts: tuple[MergeConflict, ...] = ()


def _merge_order(base: list[str], mine: list[str], theirs: list[str]) -> list[str]:
    if mine == base:
        return list(theirs)
    if theirs == base:
        return list(mine)
    return list(theirs) + [r for r in mine if r not in theirs and r not in base]


def merge_documents(base: dict[str, Any], mine: dict[str, Any], theirs: dict[str, Any]) -> MergeResult:
    """Three-way merge by item (design section 6.4). Rule order never conflicts."""
    b, m, t = items(base), items(mine), items(theirs)
    merged: dict[str, Any] = {}
    conflicts: list[MergeConflict] = []

    def norm(v: Any) -> Any:
        return v if v is _MISSING else canonical(v)

    for key in sorted(set(b) | set(m) | set(t)):
        if _is_rule_order(key):
            continue
        bv, mv, tv = b.get(key, _MISSING), m.get(key, _MISSING), t.get(key, _MISSING)
        if norm(mv) == norm(bv):
            result = tv
        elif norm(tv) == norm(bv) or norm(tv) == norm(mv):
            result = mv
        else:
            conflicts.append(MergeConflict(key, None if bv is _MISSING else bv, None if mv is _MISSING else mv,
                                           None if tv is _MISSING else tv))
            result = tv
        if result is not _MISSING:
            merged[key] = result

    for slot in SLOTS:
        order = _merge_order(b.get(f"{slot}.order", []), m.get(f"{slot}.order", []), t.get(f"{slot}.order", []))
        present = [k[len(f"{slot}.rule."):] for k in merged if k.startswith(f"{slot}.rule.")]
        final = [r for r in dict.fromkeys(order) if r in present]
        final += [r for r in present if r not in final]
        merged[f"{slot}.order"] = final

    document = from_items(merged, param_order=list(theirs["params"]) + list(mine["params"]),
                          def_order=list(theirs["defs"]) + list(mine["defs"]))
    return MergeResult(document, tuple(conflicts))


__all__ = [
    "ALLOCATION_FIELDS", "OPTIONAL_ALLOCATION_FIELDS", "AddRule", "EditError", "EditResult", "InsertMethod", "MergeConflict",
    "MergeResult", "MoveRule",
    "OPTIONAL_TOP_LEVEL", "Operation", "RULE_FIELDS", "RemoveRule", "SetAllocation", "SetDef", "SetName", "SetParam",
    "SetQuery", "SetRegime",
    "SetRiskMode", "SetRule", "SetSchedule", "apply", "blank_document", "canonical", "changed_items",
    "check_outline", "describe_changes", "describe_expressions", "describe_rules", "diagnose", "from_items", "items", "merge_documents", "parse_operation",
    "requirements",
]
