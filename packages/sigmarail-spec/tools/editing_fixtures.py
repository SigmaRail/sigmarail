"""Generate the editing fixtures in tests/fixtures/editing/ from the example strategies.

    python tools/editing_fixtures.py          # rewrite the fixtures
    python tools/editing_fixtures.py --check  # exit 1 when a fixture is out of date

The fixtures are shared by the Spec's tests and Studio's TypeScript twin of ``items`` and
the merge (strategy-editing design, sections 2, 6.4 and 7.1):

- ``build-<id>.json``: operations that turn a blank document into the example.
- ``items-<id>.json``: the example's items.
- ``describe-rules.json``: every example's rule descriptions.
- ``describe-expressions.json``: every example's expression descriptions, by editor path.
- ``merge-<case>.json``: base, mine and theirs (each made by operations) and the merge.
- ``authoring.json``: the version 3 authoring metadata, so Studio's editor tests render with it.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sigmarail_spec import edits  # noqa: E402
from sigmarail_spec.authoring_v3 import v3_authoring  # noqa: E402
from sigmarail_spec.rules.slots import SLOTS  # noqa: E402

EXAMPLES = ROOT / "examples" / "v3"
OUT = ROOT / "tests" / "fixtures" / "editing"


def example(name: str) -> dict[str, Any]:
    return json.loads((EXAMPLES / f"{name}.json").read_text())


def build_operations(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Operations that turn ``blank_document()`` into ``doc``."""
    ops: list[dict[str, Any]] = [{"op": "set_name", "value": doc["name"]},
                                 {"op": "set_schedule", "value": doc["schedule"]}]
    ops += [{"op": "set_param", "name": n, "value": v} for n, v in doc["params"].items()]
    ops += [{"op": "set_def", "name": n, "value": v} for n, v in doc["defs"].items()]
    ops.append({"op": "set_query", "value": doc["universe"]["query"]})
    if "rules" in doc["risk"]:
        ops.append({"op": "set_risk_mode", "mode": "rules"})
    for slot in SLOTS:
        after = None
        for rule in doc[slot].get("rules", []):
            ops.append({"op": "add_rule", "slot": slot, "rule": rule, "after": after})
            after = rule["id"]
    ops += [{"op": "set_allocation", "field": f, "value": doc["portfolio"]["allocation"][f]}
            for f in edits.ALLOCATION_FIELDS]
    return ops


def label(slot: str, rule: str, value: str) -> dict[str, Any]:
    return {"op": "set_rule", "slot": slot, "rule": rule, "field": "label", "value": value}


def param_value(doc: dict[str, Any], name: str, value: Any) -> dict[str, Any]:
    return {"op": "set_param", "name": name, "value": {**doc["params"][name], "value": value}}


def merge_cases() -> dict[str, dict[str, Any]]:
    leaders = example("liquid-rs-leaders")
    extra_rule = {"id": "p3", "label": "Never enter below 90", "when": {"type": "lit", "value": False},
                  "then": [{"type": "exit"}]}
    # ADR 0045: the optional allocation groups, added on one side and removed on one side.
    sectors = copy.deepcopy(leaders)
    sectors["universe"]["query"]["fields"]["sector"] = {"type": "ref", "ns": "row", "field": "sector"}
    groups = [{"by": "sector", "max_positions": {"type": "lit", "value": 2},
               "max_weight": {"type": "lit", "value": 0.3}, "overflow": "clip"}]
    grouped = edits.apply(sectors, [{"op": "set_allocation", "field": "groups", "value": groups}]).document
    # ADR 0033: the optional top-level regime block, one item, added, removed or edited on both sides.
    regime = {"weights": {"s_ma200_macro": 0.4, "s_breadth200": 0.35, "s_breadth50": 0.25},
              "threshold": 0.5, "confirm_on": 3, "confirm_off": 1, "missing": "block"}
    with_regime = edits.apply(leaders, [{"op": "set_regime", "value": regime}]).document
    # #1511: a param, a def and a rule may each be named ``order``; only ``<slot>.order`` is a rule order.
    order_rule = {"id": "order", "label": "Long while rated above the order parameter",
                  "when": {"type": "ref", "ns": "def", "field": "order"},
                  "then": [{"type": "insight", "direction": "up", "period_days": {"type": "lit", "value": 1}}]}
    order_def = {"type": "gte", "left": {"type": "ref", "ns": "row", "field": "rs_rating"},
                 "right": {"type": "ref", "ns": "param", "field": "order"}}
    named_order = edits.apply(leaders, [
        {"op": "set_param", "name": "order", "value": {"type": "number", "value": 90, "min": 50, "max": 99}},
        {"op": "set_def", "name": "order", "value": order_def},
        {"op": "add_rule", "slot": "alpha", "rule": order_rule, "after": "a1"}]).document
    cases = {
        "named-order": ("A param, a def and a rule named order are ordinary items: edits to each merge.", named_order,
                        [param_value(named_order, "order", 95), label("alpha", "order", "Mine: long above the order parameter")],
                        [{"op": "set_def", "name": "order", "value": {**order_def, "type": "gt"}},
                         label("portfolio", "p2", "Theirs: equal weight")]),
        "groups-added": ("Group limits added on one side merge with an edit on the other.", sectors,
                         [{"op": "set_allocation", "field": "groups", "value": groups}],
                         [label("portfolio", "p2", "Theirs: equal weight")]),
        "groups-removed": ("Group limits removed on one side merge with an edit on the other.", grouped,
                           [label("alpha", "a1", "Mine")],
                           [{"op": "set_allocation", "field": "groups", "value": None}]),
        "regime-added": ("A regime added on one side merges with an edit on the other.", leaders,
                         [{"op": "set_regime", "value": regime}],
                         [label("portfolio", "p2", "Theirs: equal weight")]),
        "regime-removed": ("A regime removed on one side merges with an edit on the other.", with_regime,
                           [label("alpha", "a1", "Mine")],
                           [{"op": "set_regime", "value": None}]),
        "regime-both": ("Different regime edits on both sides conflict.", with_regime,
                        [{"op": "set_regime", "value": {**regime, "threshold": 0.6}}],
                        [{"op": "set_regime", "value": {**regime, "confirm_on": 2}}]),
        "different-rules": ("Edits to different rules merge.", leaders,
                            [label("alpha", "a1", "Mine: long above the 200-day average")],
                            [label("portfolio", "p2", "Theirs: equal weight")]),
        "same-rule": ("Different edits to the same rule conflict.", leaders,
                      [label("alpha", "a1", "Mine")], [label("alpha", "a1", "Theirs")]),
        "same-edit": ("The same edit on both sides is not a conflict.", leaders,
                      [label("alpha", "a1", "Both")], [label("alpha", "a1", "Both")]),
        "edit-delete": ("An edit against a delete conflicts.", leaders,
                        [label("portfolio", "p1", "Mine: exit laggards")],
                        [{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}]),
        "delete-unchanged": ("A delete against no change is kept.", leaders,
                             [{"op": "remove_rule", "slot": "portfolio", "rule": "p1"}], []),
        "reorder-both": ("Both sides reorder: theirs wins and rules only mine added go last.", leaders,
                         [{"op": "add_rule", "slot": "portfolio", "rule": extra_rule, "after": "p2"}],
                         [{"op": "move_rule", "slot": "portfolio", "rule": "p2", "after": None}]),
        "params-both": ("Parameter edits on both sides merge; the same param edited differently conflicts.", leaders,
                        [param_value(leaders, "max_names", 12), param_value(leaders, "exit_rs", 60)],
                        [param_value(leaders, "min_rs", 85), param_value(leaders, "exit_rs", 65)]),
    }
    out = {}
    for name, (description, base, mine_ops, theirs_ops) in cases.items():
        mine = edits.apply(base, mine_ops).document
        theirs = edits.apply(base, theirs_ops).document
        result = edits.merge_documents(base, mine, theirs)
        out[name] = {
            "description": description, "base": base, "mine_operations": mine_ops,
            "theirs_operations": theirs_ops, "mine": mine, "theirs": theirs,
            "expected": {"document": result.document, "conflicts": [c.key for c in result.conflicts]},
        }
    return out


def fixtures() -> dict[str, Any]:
    names = sorted(p.stem for p in EXAMPLES.glob("*.json") if p.stem != "manifest")
    files: dict[str, Any] = {}
    for name in names:
        doc = example(name)
        files[f"build-{name}.json"] = {"example": name, "operations": build_operations(doc)}
        files[f"items-{name}.json"] = edits.items(doc)
    files["describe-rules.json"] = {name: edits.describe_rules(example(name)) for name in names}
    files["describe-expressions.json"] = {name: edits.describe_expressions(example(name)) for name in names}
    for case, data in merge_cases().items():
        files[f"merge-{case}.json"] = data
    files["authoring.json"] = v3_authoring()
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = []
    OUT.mkdir(parents=True, exist_ok=True)
    for filename, data in fixtures().items():
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        path = OUT / filename
        if path.exists() and path.read_text() == text:
            continue
        stale.append(filename)
        if not args.check:
            path.write_text(text)
    if args.check and stale:
        print("Out of date: " + ", ".join(stale) + "; run tools/editing_fixtures.py", file=sys.stderr)
        return 1
    print(f"{len(stale)} fixture(s) {'out of date' if args.check else 'written'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
