"""The authoring guide served with the version 3 metadata (#450).

Every namespace list the guide gives is checked against what validation actually allows at that
position, by putting a field of each namespace there and reading the diagnostics.
"""

import copy
from pathlib import Path

import pytest
from sigmarail_spec.document import MARKET_FIELDS, REGIME_FIELDS
from sigmarail_spec.rules import SLOT_RULES

from apps.sigmarail_bridge import strategy_store
from apps.sigmarail_bridge.authoring_guide import MINIMAL_DOCUMENT, strategy_authoring

pytestmark = pytest.mark.django_db

ALL_NAMESPACES = ["row", "param", "def", "pos", "sym", "order", "acct", "cand", "grp", "mkt", "regime"]
#: A field of each namespace that exists in the document built by ``_document``.
SAMPLE_FIELD = {
    "row": "close", "param": "weight", "def": "one", "pos": "quantity", "sym": "days_since_exit",
    "order": "pending_quantity", "acct": "equity", "cand": "confidence", "grp": "sector_positions",
    "mkt": MARKET_FIELDS[0].name, "regime": "score",
}


def _document():
    """The minimal document with a def, a regime block and a sector group, so every namespace has a field."""
    doc = copy.deepcopy(MINIMAL_DOCUMENT)
    doc["defs"] = {"one": {"type": "lit", "value": 1}}
    doc["regime"] = {"weights": {MARKET_FIELDS[0].name: 1.0}, "threshold": 0.5, "confirm_on": 1, "confirm_off": 1,
                     "missing": "block"}
    doc["universe"]["query"]["fields"]["sector"] = {"type": "ref", "ns": "row", "field": "sector"}
    doc["portfolio"]["allocation"]["groups"] = [{"by": "sector", "max_positions": {"type": "lit", "value": 1},
                                                 "max_weight": {"type": "lit", "value": 1}, "overflow": "skip"}]
    return doc


def _allowed(place) -> set[str]:
    """Namespaces validation accepts where ``place(doc, ref)`` puts a number-typed reference."""
    allowed = set()
    for ns in ALL_NAMESPACES:
        doc = _document()
        place(doc, {"type": "ref", "ns": ns, "field": SAMPLE_FIELD[ns]})
        codes = {d["code"] for d in strategy_store.validate_document(doc)["diagnostics"]}
        if "namespace_not_allowed" not in codes:
            allowed.add(ns)
    return allowed


def _gt(ref):
    return {"type": "gt", "left": ref, "right": {"type": "lit", "value": 0}}


def _set(path):
    def place(doc, ref):
        *parents, last = path
        node = doc
        for key in parents:
            node = node[key]
        node[last] = ref
    return place


def test_the_document_with_every_namespace_is_runnable():
    assert strategy_store.validate_document(_document())["diagnostics"] == []


def test_the_minimal_document_is_runnable():
    result = strategy_store.validate_document(strategy_authoring()["guide"]["minimal_document"])
    assert result["diagnostics"] == [] and result["runnable"] is True


def test_every_listed_namespace_has_its_fields_or_says_where_they_come_from():
    served = strategy_authoring()
    listed = {ns for slot in served["slots"] for ns in slot["namespaces"]}
    with_fields = {field["ns"] for field in served["fields"]}
    from_the_document = {"param", "def", "grp"}  # named by params, defs and allocation groups
    assert listed <= with_fields | from_the_document, listed - with_fields - from_the_document
    assert {"mkt", "regime"} <= with_fields
    assert {f["name"] for f in served["fields"] if f["ns"] == "mkt"} == {f.name for f in MARKET_FIELDS}
    assert {f["name"] for f in served["fields"] if f["ns"] == "regime"} == {f.name for f in REGIME_FIELDS}
    assert listed <= set(served["guide"]["namespaces"])


def test_field_and_namespace_text_comes_from_the_spec():
    """ADR 0082: the backend serves the Spec's text and writes none of its own."""
    served = strategy_authoring()
    keys = [(f["ns"], f["name"]) for f in served["fields"]]
    assert len(keys) == len(set(keys))
    by_key = {(f["ns"], f["name"]): f for f in served["fields"]}
    for spec in (*MARKET_FIELDS, *REGIME_FIELDS):
        field = by_key[(spec.ns, spec.name)]
        assert (field["title"], field["unit"], field["meaning"]) == (spec.title, spec.unit, spec.meaning)
    assert {t["ns"] for t in served["namespaces"]} >= {ns for slot in served["slots"] for ns in slot["namespaces"]}


def test_slot_question_comes_from_the_spec():
    """ADR 0054 rule 1: each slot's question is the Spec's."""
    served = {s["slot"]: s for s in strategy_authoring()["slots"]}
    for slot, rules in SLOT_RULES.items():
        assert served[slot]["question"] == rules.question


@pytest.mark.parametrize(("position", "place"), [
    ("universe.query.fields", lambda doc, ref: doc["universe"]["query"]["fields"].__setitem__("x", ref)),
    ("universe.query.where", lambda doc, ref: doc["universe"]["query"].__setitem__("where", _gt(ref))),
    ("universe.query.order_by", _set(["universe", "query", "order_by", 0, "expr"])),
])
def test_query_namespaces_match_validation(position, place):
    outline = strategy_authoring()["guide"]["outline"]["universe.query"]
    key = position.rsplit(".", 1)[1]
    assert set(outline[key]["namespaces"]) == _allowed(place)


def test_limit_namespaces_match_validation():
    outline = strategy_authoring()["guide"]["outline"]["universe.query"]
    # limit reads literals and params only; other namespaces fail with their own code.
    place = _set(["universe", "query", "limit"])
    accepted = set()
    for ns in ALL_NAMESPACES:
        doc = _document()
        place(doc, {"type": "ref", "ns": ns, "field": SAMPLE_FIELD[ns]})
        if not strategy_store.validate_document(doc)["diagnostics"]:
            accepted.add(ns)
    # param.weight is a fraction, so it is refused as a row count; the namespace is still the only one read.
    assert outline["limit"]["namespaces"] == ["def", "param"]
    assert accepted <= {"def", "param"}


def test_a_param_limit_needs_whole_bounds_as_the_guide_says():
    assert "whole value, min and max" in strategy_authoring()["guide"]["outline"]["universe.query"]["limit"]["expr"]
    doc = _document()
    doc["params"]["top"] = {"type": "number", "value": 30}
    doc["universe"]["query"]["limit"] = {"type": "ref", "ns": "param", "field": "top"}
    assert not strategy_store.validate_document(doc)["runnable"]
    doc["params"]["top"] = {"type": "number", "value": 30, "min": 1, "max": 100}
    assert strategy_store.validate_document(doc)["runnable"]
    doc["universe"]["query"]["limit"] = {"type": "add", "left": {"type": "ref", "ns": "param", "field": "top"},
                                         "right": {"type": "lit", "value": 1}}
    assert not strategy_store.validate_document(doc)["runnable"]


def test_allocation_namespaces_match_validation():
    outline = strategy_authoring()["guide"]["outline"]["portfolio.allocation"]
    assert set(outline["order_by"]["namespaces"]) == _allowed(_set(["portfolio", "allocation", "order_by", 0, "expr"]))
    limits = outline["max_positions, max_weight, max_exposure, cash_buffer"]["namespaces"]
    for name in ("max_positions", "max_weight", "max_exposure", "cash_buffer"):
        assert set(limits) == _allowed(_set(["portfolio", "allocation", name])), name
    assert set(outline["groups"]["namespaces"]) == _allowed(_set(["portfolio", "allocation", "groups", 0, "max_weight"]))


@pytest.mark.parametrize("slot", ["universe", "alpha", "portfolio", "risk", "execution"])
def test_rule_namespaces_match_validation(slot):
    def place(doc, ref):
        rule = {"id": "z1", "label": "probe", "when": _gt(ref), "then": copy.deepcopy(doc_actions[slot])}
        if slot == "risk":
            doc["risk"] = {"rules": [rule]}
        else:
            doc[slot]["rules"].append(rule)

    doc_actions = {
        "universe": [{"type": "exclude"}],
        "alpha": [{"type": "insight", "direction": "flat", "period_days": {"type": "lit", "value": 1}}],
        "portfolio": [{"type": "exit"}],
        "risk": [{"type": "cooldown", "sessions": {"type": "lit", "value": 1}}],
        "execution": [{"type": "order", "order_type": "market", "session": "open"}],
    }
    served = strategy_authoring()
    assert set(served["guide"]["outline"]["slots"][slot]["namespaces"]) == _allowed(place)


def test_rules_read_the_query_fields_not_the_screener():
    doc = _document()
    doc["alpha"]["rules"][0]["when"]["left"] = {"type": "ref", "ns": "row", "field": "volume"}
    codes = {d["code"] for d in strategy_store.validate_document(doc)["diagnostics"]}
    assert "unknown_field" in codes  # volume is a screener field the query doesn't return
    assert "universe.query.fields" in strategy_authoring()["guide"]["namespaces"]["row"]


def test_a_bare_number_is_not_an_expression():
    doc = _document()
    doc["universe"]["query"]["limit"] = 50
    assert not strategy_store.validate_document(doc)["runnable"]
    assert "{type: lit, value: 50}" in strategy_authoring()["guide"]["expressions"]


def test_the_irid_rules_match_the_store():
    rules = strategy_authoring()["guide"]["save"]["irId"]
    assert "255" in rules and "slash" in rules
    with pytest.raises(strategy_store.StoreError):
        strategy_store._check_identity("a/b", "t")
    with pytest.raises(strategy_store.StoreError):
        strategy_store._check_identity("x" * 256, "t")
    strategy_store._check_identity("x" * 255, "t")
    save = Path(__file__).resolve().parents[4] / "mcp-server" / "operations" / "save-sigmarail-strategy.graphql"
    if save.is_file():
        assert "255" in save.read_text() and "slash" in save.read_text()


def test_studio_and_the_mcp_get_the_same_authoring_document(user, tenant):
    from types import SimpleNamespace
    from unittest.mock import patch

    from apps.sigmarail_bridge.graphql import Query

    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        assert Query.resolve_sigmarail_strategy_authoring(None, info, "t") == strategy_authoring()


def test_slot_profiles_come_from_the_spec():
    """ADR 0090: each slot's profile is the Spec's, served unchanged for Studio's sidecar and the MCP."""
    from sigmarail_spec.rules.slot_profiles import profile_json

    served = {s["slot"]: s for s in strategy_authoring()["slots"]}
    for slot, rules in SLOT_RULES.items():
        assert served[slot]["profile"] == profile_json(rules.profile, slot)


def test_authoring_read_returns_the_decision_timeline_for_each_decide_value(user, tenant, tenant_membership_factory):
    """ADR 0101 rule 6: Studio and agents read one timeline, from the Spec, on the strategy-authoring read."""
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient
    from sigmarail_spec.decision_timeline import decision_timeline
    from sigmarail_spec.document import DECIDE_VALUES

    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    body = client.post(
        "/api/graphql/",
        {"query": "query A($tenantId: ID!) { sigmarailStrategyAuthoring(tenantId: $tenantId) }",
         "variables": {"tenantId": to_global_id("TenantType", tenant.id)}},
        format="json",
    ).json()
    assert "errors" not in body, body
    timelines = body["data"]["sigmarailStrategyAuthoring"]["decision_timeline"]
    assert list(timelines) == list(DECIDE_VALUES) == ["before_open", "at_close"]
    for decide, timeline in timelines.items():
        assert timeline == decision_timeline(decide)
