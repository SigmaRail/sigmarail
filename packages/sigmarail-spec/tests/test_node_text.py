"""Every expression node and node field has plain text, and every node a group (ADR 0088 rules 1
to 3 and 5, amended 2026-12-14).

The test fails when a node has no ``title``, ``meaning`` or ``group``, when a node other than
``lit`` and ``ref`` has no ``example``, or when a node field has no ``title`` or ``meaning``, so a new
node or field can't be added without text a person can read. Each example opens with the node's own
``describe()`` wording, which the test rebuilds.
"""

from __future__ import annotations

import re

import pytest
from sigmarail_spec.authoring_v3 import v3_authoring
from sigmarail_spec.lang.nodes import NODE_GROUPS, NODE_TYPES, Node
from sigmarail_spec.lang.schema import UNITS

#: Record numbers and code-only words a person shouldn't meet in a node's text.
_DEVELOPER_TEXT = re.compile(r"\bADR\b|#\d+|\bNone\b|\bUNKNOWN\b|\bNULL\b|\bSQL\b|\b(?:ns|ref|lit)\b")
_NO_EXAMPLE = {"lit", "ref"}


def _type(cls: type[Node]) -> str:
    return cls.model_fields["type"].default


def node_problems(cls: type[Node]) -> list[str]:
    """What is missing in one node's text."""
    name = _type(cls)
    problems = [f"{name}: no {attr}" for attr in ("title", "meaning", "group") if not getattr(cls, attr)]
    if name not in _NO_EXAMPLE and not cls.example:
        problems.append(f"{name}: no example")
    if cls.group and cls.group not in {g.id for g in NODE_GROUPS}:
        problems.append(f"{name}: unknown group {cls.group}")
    return problems + field_problems(cls)


def field_problems(cls: type[Node]) -> list[str]:
    """What is missing in the text of one node's fields (ADR 0088 rule 2)."""
    name = _type(cls)
    problems: list[str] = []
    for field_name, info in cls.model_fields.items():
        if field_name == "type":
            continue
        extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
        problems += [f"{name}.{field_name}: no {attr}" for attr, text in (("title", info.title),
                                                                           ("meaning", info.description)) if not text]
        if extra.get("unit") is not None and extra["unit"] not in UNITS:
            problems.append(f"{name}.{field_name}: unit {extra['unit']} is not a unit")
    return problems


def _ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def _lit(value) -> dict:
    return {"type": "lit", "value": value}


def _cmp(kind: str, left: str, right) -> dict:
    return {"type": kind, "left": _ref(left), "right": _ref(right) if isinstance(right, str) else _lit(right)}


#: The node each example shows, written as a document holds it.
EXAMPLES: dict[str, dict] = {
    "gt": _cmp("gt", "close", "sma50d"),
    "gte": _cmp("gte", "rs_rating", 80),
    "lt": _cmp("lt", "close", "sma200d"),
    "lte": _cmp("lte", "sma200d_trend", 0.25),
    "eq": {"type": "eq", "left": _ref("sector"), "right": _lit("Technology")},
    "neq": {"type": "neq", "left": _ref("sector"), "right": _lit("Utilities")},
    "in": {"type": "in", "value": _ref("sector"), "items": ["Technology", "Healthcare"]},
    "all": {"type": "all", "items": [_cmp("gt", "close", "sma50d"), _cmp("gte", "rs_rating", 80)]},
    "any": {"type": "any", "items": [_cmp("gte", "rs_rating", 90), _cmp("gt", "close", "sma50d")]},
    "not": {"type": "not", "item": _cmp("gt", "close", "sma50d")},
    "add": {"type": "add", "left": _ref("high"), "right": _ref("atr_14")},
    "sub": {"type": "sub", "left": _ref("close"), "right": _ref("sma50d")},
    "mul": {"type": "mul", "left": _ref("atr_14"), "right": _lit(2)},
    "div": {"type": "div", "left": _ref("close"), "right": _ref("sma200d")},
    "min": {"type": "min", "args": [_ref("low"), _ref("sma20d")]},
    "max": {"type": "max", "args": [_ref("high"), _ref("sma20d")]},
    "abs": {"type": "abs", "arg": _ref("sma200d_slope_20d")},
    "pow": {"type": "pow", "base": _ref("adv20_dollar"), "exponent": _lit(0.5)},
    "is_known": {"type": "is_known", "arg": _ref("stop", "pos")},
    "coalesce": {"type": "coalesce", "args": [_ref("rs_rating_1m"), _ref("rs_rating")]},
    "if": {"type": "if", "when": _cmp("gt", "close", "sma50d"), "then": _lit(1), "otherwise": _lit(0.5)},
    "rank": {"type": "rank", "of": _ref("rs_rating"), "direction": "desc"},
    "as_raw": {"type": "as_raw", "of": _ref("sma50d")},
    "lag": {"type": "lag", "of": _ref("close"), "sessions": _lit(5)},
    "window": {"type": "window", "fn": "max", "of": _ref("high"), "sessions": _lit(20)},
    "count": {"type": "count", "when": _cmp("gt", "close", "sma20d"), "sessions": _lit(10)},
    "since": {"type": "since", "when": _ref("sma20d_crossover_up"), "sessions": _lit(30)},
    "value_at": {"type": "value_at", "when": _ref("sma20d_crossover_up"), "of": _ref("low"), "sessions": _lit(20)},
}


def test_the_check_catches_a_node_without_text():
    from typing import Literal

    class Bare(Node):
        type: Literal["bare"] = "bare"

    assert node_problems(Bare) == ["bare: no title", "bare: no meaning", "bare: no group", "bare: no example"]


def test_the_check_catches_a_node_field_without_text():
    from typing import Literal

    from sigmarail_spec.lang.nodes import Expr

    class Bare(Node):
        type: Literal["bare"] = "bare"
        arg: Expr

    assert field_problems(Bare) == ["bare.arg: no title", "bare.arg: no meaning"]


@pytest.mark.parametrize("cls", NODE_TYPES, ids=_type)
def test_every_node_has_a_title_meaning_group_and_example(cls):
    assert node_problems(cls) == []
    fields = [(info.title or "", info.description or "") for n, info in cls.model_fields.items() if n != "type"]
    for text in (cls.title, cls.meaning, cls.example, *(t for pair in fields for t in pair)):
        assert not _DEVELOPER_TEXT.search(text), text


@pytest.mark.parametrize("cls", [c for c in NODE_TYPES if _type(c) not in _NO_EXAMPLE], ids=_type)
def test_each_example_opens_with_the_node_as_describe_writes_it(cls):
    from pydantic import TypeAdapter
    from sigmarail_spec.lang.nodes import Expr

    node = TypeAdapter(Expr).validate_python(EXAMPLES[_type(cls)])
    assert isinstance(node, cls)
    assert cls.example.startswith(f"“{node.describe()}” "), (cls.example, node.describe())


def test_every_group_has_text_and_members():
    ids = [g.id for g in NODE_GROUPS]
    assert len(ids) == len(set(ids))
    assert all(g.title and g.meaning and not _DEVELOPER_TEXT.search(g.meaning) for g in NODE_GROUPS)
    assert {c.group for c in NODE_TYPES} == set(ids)


def test_authoring_serves_node_text_and_groups():
    served = v3_authoring()
    for node in served["nodes"]:
        assert node["title"] and node["meaning"] and node["group"], node["type"]
        assert ("example" in node) == (node["type"] not in _NO_EXAMPLE), node["type"]
    assert served["node_groups"] == [{"id": g.id, "title": g.title, "meaning": g.meaning} for g in NODE_GROUPS]
    by_group = {g["id"]: [n["type"] for n in served["nodes"] if n["group"] == g["id"]] for g in served["node_groups"]}
    assert by_group["compare"] == ["gt", "gte", "lt", "lte", "eq", "neq", "in"]
    assert by_group["combine"] == ["all", "any", "not"]
    assert by_group["history"] == ["lag", "window", "count", "since", "value_at"]


def test_authoring_serves_node_field_text_with_units_only_where_one_kind_of_quantity():
    """Enum and expression fields have no unit; a history node's ``sessions`` counts sessions (rule 2)."""
    for node in v3_authoring()["nodes"]:
        for field in node["fields"]:
            key = f"{node['type']}.{field['name']}"
            assert field["title"] and field["meaning"], key
            if field["name"] == "sessions":
                assert field["unit"] == "sessions", key
            elif field["kind"] in ("enum", "expr", "expr_list"):
                assert "unit" not in field, key
