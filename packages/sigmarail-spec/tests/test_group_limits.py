"""Allocation group limits (ADR 0045): the optional ``groups`` field, its checks, ``grp`` fields and edits."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from sigmarail_spec import edits
from sigmarail_spec.document import document_hash, load_document, parse_document, validate_document
from sigmarail_spec.edits import apply, blank_document, check_outline, diagnose

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted(p.stem for p in (ROOT / "examples" / "v3").glob("*.json") if p.stem != "manifest")


def example(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "examples" / "v3" / f"{name}.json").read_text())


def ref(ns: str, field: str) -> dict[str, Any]:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value: Any) -> dict[str, Any]:
    return {"type": "lit", "value": value}


def codes(diags) -> list[tuple[str, str]]:
    return [(d.code, d.path) for d in diags]


SECTOR = {"by": "sector", "max_positions": lit(2), "max_weight": lit(0.3), "overflow": "clip"}


def leaders(groups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """liquid-rs-leaders with ``sector`` among the query's fields and, optionally, group limits."""
    doc = example("liquid-rs-leaders")
    doc["universe"]["query"]["fields"]["sector"] = ref("row", "sector")
    if groups is not None:
        doc["portfolio"]["allocation"]["groups"] = groups
    return doc


def trim_rule(field: str = "sector_weight") -> dict[str, Any]:
    """The trim recipe of ADR 0045 rule 4: trim a holding whose group is over its cap."""
    return {"id": "r_trim", "label": "Trim when the sector is over its cap",
            "when": {"type": "gt", "left": ref("grp", field), "right": lit(0.3)},
            "then": [{"type": "exit_fraction", "fraction": lit(0.5)}]}


# ----- absent groups: nothing changes ----------------------------------------------------------


@pytest.mark.parametrize("name", EXAMPLES)
def test_documents_without_groups_are_unchanged(name):
    doc = example(name)
    before = document_hash(doc)
    parsed = load_document(copy.deepcopy(doc))
    assert parsed.portfolio.allocation.groups is None
    assert "groups" not in parsed.portfolio.allocation.limits_json()
    assert parsed.portfolio.allocation.limits_json() == doc["portfolio"]["allocation"]
    items = edits.items(doc)
    assert "portfolio.allocation.groups" not in items
    assert edits.from_items(items, param_order=doc["params"], def_order=doc["defs"]) == doc
    assert document_hash(doc) == before


def test_a_blank_document_has_no_groups_and_none_is_reported_missing():
    doc = blank_document()
    assert "groups" not in doc["portfolio"]["allocation"]
    assert not any(d.path.startswith("portfolio.allocation.groups") for d in diagnose(doc))


# ----- valid groups ---------------------------------------------------------------------------


def test_a_sector_limit_validates_and_its_grp_fields_are_readable_in_portfolio_and_risk():
    doc = leaders([SECTOR])
    doc["risk"] = {"rules": [trim_rule()]}
    doc["portfolio"]["rules"][1]["when"]["items"].append(
        {"type": "lt", "left": ref("grp", "sector_positions"), "right": lit(2)})
    assert diagnose(doc) == []
    assert load_document(doc).portfolio.allocation.limits_json()["groups"] == [SECTOR]


def test_grp_fields_are_not_readable_in_other_slots():
    doc = leaders([SECTOR])
    doc["alpha"]["rules"][0]["when"] = {"type": "gt", "left": ref("grp", "sector_weight"), "right": lit(0)}
    found = codes(diagnose(doc))
    assert len(found) == 1 and found[0][0] == "namespace_not_allowed" and found[0][1].startswith("alpha.rules")


def test_only_declared_groups_have_grp_fields():
    doc = leaders([SECTOR])
    doc["risk"] = {"rules": [trim_rule("industry_weight")]}
    assert [c for c, _ in codes(diagnose(doc))] == ["unknown_field"]
    without = leaders()
    without["risk"] = {"rules": [trim_rule()]}
    assert [c for c, _ in codes(diagnose(without))] == ["unknown_field"]


def test_top_n_per_sector_is_a_group_with_max_weight_one():
    top = {"by": "sector", "max_positions": ref("param", "max_names"), "max_weight": lit(1), "overflow": "skip"}
    assert diagnose(leaders([top])) == []


# ----- invalid groups -------------------------------------------------------------------------


def test_by_must_be_a_string_query_field_and_appear_once():
    unknown = dict(SECTOR, by="industry")
    number = dict(SECTOR, by="rs_rating")
    found = codes(diagnose(leaders([SECTOR, unknown, number, dict(SECTOR)])))
    assert ("group_by_unknown", "portfolio.allocation.groups[1].by") in found
    assert ("group_by_type", "portfolio.allocation.groups[2].by") in found
    assert ("group_by_duplicate", "portfolio.allocation.groups[3].by") in found


def test_an_empty_list_is_invalid():
    found = diagnose(leaders([]))
    assert [d.path for d in found] == ["portfolio.allocation.groups"]
    with pytest.raises(Exception):
        parse_document(leaders([]))


def test_limits_read_literals_and_params_only():
    bad = dict(SECTOR, max_weight=ref("row", "rs_rating"))
    found = codes(validate_document(parse_document(leaders([bad]))))
    assert found and all(path.startswith("portfolio.allocation.groups[0].max_weight") for _, path in found)


@pytest.mark.parametrize("bad", [{"by": "sector"}, dict(SECTOR, overflow="scale"), dict(SECTOR, extra=1)])
def test_a_malformed_limit_is_a_schema_problem(bad):
    found = diagnose(leaders([bad]))
    assert found and all(d.path.startswith("portfolio.allocation") for d in found)


def test_the_outline_allows_groups_and_nothing_else_extra():
    assert check_outline(leaders([SECTOR])) == []
    doc = leaders()
    doc["portfolio"]["allocation"]["sectors"] = []
    assert [c for c, _ in codes(check_outline(doc))] == ["invalid_outline"]


def test_valid_groups_still_check_grp_rules_when_another_allocation_field_is_missing():
    doc = leaders([SECTOR])
    doc["risk"] = {"rules": [trim_rule()]}
    doc["portfolio"]["allocation"]["max_weight"] = None
    assert codes(diagnose(doc)) == [("missing_value", "portfolio.allocation.max_weight")]


# ----- edits ----------------------------------------------------------------------------------


def test_set_allocation_replaces_the_list_and_null_removes_it():
    doc = leaders([SECTOR])
    industry = {"by": "industry", "max_positions": lit(1), "max_weight": lit(0.2), "overflow": "skip"}
    replaced = apply(doc, [{"op": "set_allocation", "field": "groups", "value": [industry]}]).document
    assert replaced["portfolio"]["allocation"]["groups"] == [industry]
    removed = apply(doc, [{"op": "set_allocation", "field": "groups", "value": None}]).document
    assert "groups" not in removed["portfolio"]["allocation"]
    assert removed == leaders()


def test_merge_takes_one_sides_groups():
    base = leaders()
    mine = apply(base, [{"op": "set_allocation", "field": "groups", "value": [SECTOR]}]).document
    theirs = apply(base, [{"op": "set_name", "value": "Renamed"}]).document
    result = edits.merge_documents(base, mine, theirs)
    assert not result.conflicts and result.document["portfolio"]["allocation"]["groups"] == [SECTOR]
    removed = edits.merge_documents(mine, base, mine)
    assert not removed.conflicts and "groups" not in removed.document["portfolio"]["allocation"]


def test_group_limits_are_described_for_the_editor():
    found = edits.describe_expressions(leaders([SECTOR]))
    assert "portfolio.allocation.groups[0].max_weight" in found
    assert "portfolio.allocation.groups[0].max_positions" in found
