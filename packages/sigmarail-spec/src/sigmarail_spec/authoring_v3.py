"""Authoring metadata for strategy document version 3 editors (ADR 0004, 0009, 0025).

Editors render from this data instead of hand-written per-node code. Everything here is
derived from the models and tables that validation uses, so the UI cannot drift from the
contract: slot rules from ``SLOT_RULES`` (ADR 0006), actions from ``ACTION_TYPES`` (ADR 0005),
expression nodes from ``NODE_TYPES``, state fields from ``STATE_FIELDS`` (ADR 0012), market and
regime fields (ADR 0033) and screener fields from the generated screener catalog. Fields,
actions, action fields and namespaces carry a ``title``, ``unit`` and ``meaning`` (ADR 0082);
nodes carry a ``title``, ``meaning``, ``example`` and ``group`` (ADR 0088).
"""

from __future__ import annotations

import types
import typing
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

from .run_costs import RUN_SETTING_TEXT
from .document import (
    RUNTIME_DECISION_MINUTES,
    ALLOCATION_STEP,
    DOCUMENT_KIND,
    DOCUMENT_VERSION,
    GROUP_FIELD_SUFFIXES,
    GROUP_FIELD_TEXT,
    IN_UNIVERSE,
    MARKET_FIELDS,
    REGIME_FIELDS,
    RUNTIME_ORDERS,
    STATE_FIELDS,
    Allocation,
    GroupLimit,
    ParamSpec,
    Schedule,
)
from .lang import FieldSpec
from .lang.nodes import NODE_GROUPS, NODE_TYPES, Expr, Node
from .lang.screener import screener_catalog
from .requirements import requirements_json
from .rules import ACTION_TYPES, NAMESPACE_TEXT, SLOT_RULES, SLOTS, Rule
from .rules.effects import EFFECT_TYPES
from .rules.slot_profiles import profile_json

AUTHORING_VERSION = 1

_BOOL_NODES = frozenset({"gt", "gte", "lt", "lte", "eq", "neq", "in", "all", "any", "not", "is_known"})
_NUMBER_NODES = frozenset({"add", "sub", "mul", "div", "min", "max", "abs", "pow", "coalesce", "window", "count", "since", "as_raw"})


_EXPR_NODES = frozenset(get_args(get_args(Expr)[0]))


#: What each Risk mode does (ADR 0082 rule 3; text agreed on #715).
RISK_MODE_TEXT: dict[str, tuple[str, str]] = {
    "rules": ("Risk rules", "The Risk slot's rules run on every open position."),
    "none": ("No Risk rules",
             "No Risk rules run: nothing exits, trims, moves a stop or pauses entries. An entry's attached stop "
             "still rests at the broker and can fill, and it sets pos.stop and pos.initial_stop."),
}

def _union_args(annotation: Any) -> tuple[Any, ...]:
    """Members of a union, flattening ``Annotated`` and nested unions."""
    if get_origin(annotation) is typing.Annotated:
        annotation = get_args(annotation)[0]
    if get_origin(annotation) in (typing.Union, types.UnionType):
        return tuple(member for arg in get_args(annotation) for member in _union_args(arg))
    return (annotation,)


def _is_expr(annotation: Any) -> bool:
    """True for ``Expr`` however pydantic stored it (annotated, flattened, or with ``None``)."""
    return frozenset(a for a in _union_args(annotation) if a is not type(None)) == _EXPR_NODES


#: Fields typed ``Any`` that the document validator parses as expressions (ADR 0013).
_EXPR_ANY = {"Allocation": {"max_positions", "max_weight", "max_exposure", "cash_buffer"},
             "GroupLimit": {"max_positions", "max_weight"}}


def _describe_field(name: str, info: Any, owner: str = "") -> dict[str, Any]:
    """Describe one model field as an editor input kind."""
    annotation = info.annotation
    args = _union_args(annotation)
    optional = type(None) in args
    out: dict[str, Any] = {"name": name, "required": info.is_required() and not optional}
    _add_text(out, info)
    if _is_expr(annotation) or name in _EXPR_ANY.get(owner, set()):
        out["kind"] = "expr"
        _add_bounds(out, info)
        return out
    rest = [a for a in args if a is not type(None)]
    annotation = rest[0] if len(rest) == 1 else annotation
    origin = get_origin(annotation)
    if origin is list and name == "order_by":
        out["kind"] = "order_keys"
    elif origin is list and owner == "Allocation" and name == "groups":
        out["kind"] = "group_limits"  # ADR 0045
        out["item_fields"] = _model_fields(GroupLimit)
    elif origin is list or origin is list:
        (item,) = get_args(annotation)
        out["kind"] = "expr_list" if _is_expr(item) else "literal_list"
    elif origin is Literal:
        out["kind"] = "enum"
        out["values"] = list(get_args(annotation))
    elif annotation is str:
        out["kind"] = "string"
    elif annotation is int:
        out["kind"] = "integer"
    elif annotation is float:
        out["kind"] = "number"
    else:
        out["kind"] = "literal"
    _add_bounds(out, info)
    if not info.is_required() and info.default is not None:
        out["default"] = info.default
    return out


def _add_text(out: dict[str, Any], info: Any) -> None:
    """A model field's plain text (ADR 0082 rule 3): Pydantic ``title``, ``description`` as the
    meaning, and ``unit`` from ``json_schema_extra``. Fields without text add nothing."""
    extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
    if info.title:
        out["title"] = info.title
    if extra.get("unit"):
        out["unit"] = extra["unit"]
    if info.description:
        out["meaning"] = info.description
    for key in ("summary", "unit_text", "display"):  # #864: an editor's field row
        if extra.get(key):
            out[key] = extra[key]
    if extra.get("values"):
        out["value_text"] = [{"value": v, **t} for v, t in extra["values"].items()]  # ADR 0096


def _add_bounds(out: dict[str, Any], info: Any) -> None:
    for meta in info.metadata:
        for key in ("ge", "le", "min_length"):
            value = getattr(meta, key, None)
            if value is not None:
                out["min_items" if key == "min_length" else key] = value


def _model_fields(model: type[BaseModel], *, discriminated: bool = False) -> list[dict[str, Any]]:
    """Fields of a model; ``discriminated`` drops the ``type`` tag of nodes and actions."""
    return [
        _describe_field(name, info, model.__name__)
        for name, info in model.model_fields.items()
        if not (discriminated and name == "type")
    ]


def _node(cls: type[Node]) -> dict[str, Any]:
    node_type = cls.model_fields["type"].default
    returns = "bool" if node_type in _BOOL_NODES else "number" if node_type in _NUMBER_NODES else "any"
    out: dict[str, Any] = {"type": node_type, "returns": returns, "fields": _model_fields(cls, discriminated=True)}
    word = getattr(cls, "word", None) or getattr(cls, "symbol", None)
    if isinstance(word, str):
        out["label"] = word
    # ADR 0088 rules 1 and 3: the node's plain text and its group (amended 2026-12-14).
    out["title"], out["meaning"], out["group"] = cls.title, cls.meaning, cls.group
    if cls.example:
        out["example"] = cls.example
    return out


def _field(spec: FieldSpec) -> dict[str, Any]:
    out: dict[str, Any] = {"ns": spec.ns, "name": spec.name, "type": spec.type, "basis": spec.basis}
    # ``description`` is the source's own text where it has one; editors that read only it get
    # the meaning otherwise (ADR 0082).
    if spec.description or spec.meaning:
        out["description"] = spec.description or spec.meaning
    for key in ("title", "unit", "meaning"):
        if getattr(spec, key):
            out[key] = getattr(spec, key)
    return out


def authoring_fields() -> tuple[FieldSpec, ...]:
    """Every field with a fixed name that a rule can read, in the order authoring serves them."""
    return (*screener_catalog(), IN_UNIVERSE, *STATE_FIELDS, *MARKET_FIELDS, *REGIME_FIELDS)


#: Actions whose effect always ends the slot for the symbol; exit_fraction does only when it sells all.
_TERMINAL_ACTIONS = frozenset(e.kind for e in EFFECT_TYPES if e.terminal)

PARAM_SUMMARY = ("A named value your rules read as param.name, which an optimization may vary when it is a "
                 "number.")


def _schedule_fields() -> list[dict[str, Any]]:
    """Schedule's fields, with ``minutes`` bounded to the one value the runtime runs (#841).

    The document accepts 1 to 360 minutes so a later runtime can add decision times; Check
    refuses any but :data:`RUNTIME_DECISION_MINUTES`, so an editor offers only that one.
    """
    fields = _model_fields(Schedule)
    for field in fields:
        if field["name"] == "minutes":
            field["ge"] = field["le"] = RUNTIME_DECISION_MINUTES
    return fields


def v3_authoring() -> dict[str, Any]:
    """Everything a version 3 editor needs to build a valid document, as plain data."""
    action_by_type = {cls.model_fields["type"].default: cls for cls in ACTION_TYPES}
    return {
        "authoring_version": AUTHORING_VERSION,
        "document": {"kind": DOCUMENT_KIND, "version": DOCUMENT_VERSION},
        "slots": [
            {
                "slot": slot,
                "decision_unit": SLOT_RULES[slot].decision_unit,
                "namespaces": sorted(SLOT_RULES[slot].namespaces),
                "actions": sorted(SLOT_RULES[slot].actions),
                "no_match": SLOT_RULES[slot].no_match,
                # ADR 0054 rule 1: the slot's question.
                "question": SLOT_RULES[slot].question,
                # ADR 0090: what the slot does, what its rules can use and do, and what comes out.
                "profile": profile_json(SLOT_RULES[slot].profile, slot) if SLOT_RULES[slot].profile else None,
            }
            for slot in SLOTS
        ],
        "actions": [
            {
                "type": action_type,
                "fields": _model_fields(action_by_type[action_type], discriminated=True),
                "terminal": action_type in _TERMINAL_ACTIONS,
                "title": action_by_type[action_type].title,
                "meaning": action_by_type[action_type].meaning,
                "doc": (action_by_type[action_type].__doc__ or "").strip() or None,
            }
            for action_type in sorted(action_by_type)
        ],
        "nodes": [_node(cls) for cls in NODE_TYPES],
        # ADR 0088 (amended 2026-12-14): each node group, so a node's topic can show its siblings.
        "node_groups": [{"id": g.id, "title": g.title, "meaning": g.meaning} for g in NODE_GROUPS],
        "namespaces": [
            {"ns": t.ns, "title": t.title, "meaning": t.meaning} for t in NAMESPACE_TEXT.values()
        ],
        "fields": [_field(s) for s in authoring_fields()],
        "allocation": {"fields": _model_fields(Allocation)},
        # #863: problems an editor shows as one step, by path and code, under the step's title.
        "problem_groups": [ALLOCATION_STEP],
        # ADR 0045: each group limit adds grp.<by>_<suffix> for the slots that list grp.
        "group_fields": {
            "ns": "grp", "type": "number", "suffixes": list(GROUP_FIELD_SUFFIXES),
            # ADR 0082: {by} in each title and meaning is the group limit's field.
            "suffix_text": {
                suffix: {"title": f"{title} ({{by}})", "unit": unit, "meaning": meaning}
                for suffix, (title, unit, meaning) in GROUP_FIELD_TEXT.items()
            },
        },
        "schedule": {
            "fields": _schedule_fields(),
            # ADR 0096 rule 2: the (order type, session) pairs the runtime places under each decide
            # value, so a client offers only those and hard-codes nothing (#839).
            "orders": {decide: [{"order_type": t, "session": s} for t, s in sorted(pairs)]
                       for decide, pairs in RUNTIME_ORDERS.items()},
        },
        # #864: the caption of a params entry; its rows are the fields' own titles.
        # #855: a run's settings, read on its results; topics model:run.<name>.
        "run": {"fields": [{"name": name, "unit": "text", **text} for name, text in RUN_SETTING_TEXT.items()]},
        "param": {"title": "Parameter", "summary": PARAM_SUMMARY, "fields": _model_fields(ParamSpec)},
        "rule": {"fields": _model_fields(Rule)},
        "risk_modes": ["none", "rules"],
        # ADR 0082 rule 3: each risk mode's plain text.
        "risk_mode_text": {mode: {"title": title, "meaning": meaning} for mode, (title, meaning) in RISK_MODE_TEXT.items()},
        # ADR 0086 rule 3: the text of each coverage requirement; a document's results name it by id.
        "requirements": requirements_json(),
    }


__all__ = ["AUTHORING_VERSION", "RISK_MODE_TEXT", "authoring_fields", "v3_authoring"]
