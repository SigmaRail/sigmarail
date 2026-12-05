"""ADR 0038: the MCP validates a version 3 document without saving, with Save's diagnostics (#123)."""

import copy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.graphql import Mutation
from apps.sigmarail_bridge.models import WorkspaceStrategyReference

from .v3_examples import example

pytestmark = pytest.mark.django_db

VALIDATE = """
  query Validate($tenantId: ID!, $document: GenericScalar!) {
    sigmarailStrategyValidate(tenantId: $tenantId, document: $document)
  }
"""


def _complete(d):
    pass


def _empty_alpha(d):
    d["alpha"]["rules"] = []


def _rule_without_actions(d):
    d["alpha"]["rules"][0]["then"] = []


def _no_execution(d):
    d.pop("execution")


def _schema_2(d):
    d["version"] = 2


CASES = [
    ("complete", _complete),
    ("empty alpha slot", _empty_alpha),
    ("rule without actions", _rule_without_actions),
    ("broken outline", _no_execution),
    ("schema 2", _schema_2),
]


def _document(mutate) -> dict:
    document = example("spy-buy-and-hold")
    mutate(document)
    return document


def _validate(user, tenant, tenant_membership_factory, document) -> dict:
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    response = client.post(
        "/api/graphql/",
        {"query": VALIDATE, "variables": {"tenantId": to_global_id("TenantType", tenant.id), "document": document}},
        format="json",
    )
    body = response.json()
    assert response.status_code == 200 and "errors" not in body, body
    return body["data"]["sigmarailStrategyValidate"]


def _save(user, tenant, ir_id, document) -> dict:
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        return Mutation.resolve_sigmarail_save_strategy(None, info, "t", ir_id, "Validate parity", document)


@pytest.mark.parametrize("name, mutate", CASES, ids=[c[0] for c in CASES])
def test_validate_returns_the_same_diagnostics_as_save(user, tenant, tenant_membership_factory, name, mutate):
    """ADR 0038 rule 2 and its consequence: same documents, complete and incomplete, same diagnostics."""
    document = _document(mutate)
    validated = _validate(user, tenant, tenant_membership_factory, copy.deepcopy(document))
    assert not WorkspaceStrategyReference.objects.exists(), "validate must never save"

    saved = _save(user, tenant, "parity", copy.deepcopy(document))
    if saved["ok"]:
        assert validated["diagnostics"] == saved["diagnostics"]
        assert validated["runnable"] is saved["runnable"]
        assert validated["rules"] == saved["rules"]
    elif saved["code"] == "invalid_outline":
        # Save refuses the outline and returns its diagnostics; validate returns them as diagnostics.
        assert validated["diagnostics"] == saved["diagnostics"]
        assert {d["code"] for d in validated["diagnostics"]} == {"invalid_outline"}
        assert validated["runnable"] is False and validated["rules"] == {}
    else:
        assert saved["code"] == "unsupported_version"
        assert [d["code"] for d in validated["diagnostics"]] == ["unsupported_version"]
        assert validated["runnable"] is False


def test_validate_covers_each_outcome():
    """The parity cases include a runnable, an incomplete, a broken-outline and a schema 2 document."""
    from apps.sigmarail_bridge import strategy_store

    results = {name: strategy_store.validate_document(_document(mutate)) for name, mutate in CASES}
    assert results["complete"]["runnable"] is True and results["complete"]["diagnostics"] == []
    assert results["empty alpha slot"]["runnable"] is False
    assert any(d["code"] == "empty_slot" for d in results["empty alpha slot"]["diagnostics"])
    assert results["broken outline"]["diagnostics"][0]["code"] == "invalid_outline"
    assert results["schema 2"]["diagnostics"][0]["code"] == "unsupported_version"


def test_validate_needs_tenant_membership(user, tenant):
    client = APIClient()
    client.force_authenticate(user=user)
    response = client.post(
        "/api/graphql/",
        {"query": VALIDATE,
         "variables": {"tenantId": to_global_id("TenantType", tenant.id), "document": example("spy-buy-and-hold")}},
        format="json",
    )
    body = response.json()
    assert body.get("errors") and not (body.get("data") or {}).get("sigmarailStrategyValidate")


def test_the_mcp_serves_the_validate_tool_and_the_schema_lists_it():
    root = Path(__file__).resolve().parents[4]
    mcp = root / "mcp-server"
    if not mcp.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    operation = (mcp / "operations" / "validate-sigmarail-strategy.graphql").read_text()
    assert "query ValidateSigmaRailStrategy(" in operation and "sigmarailStrategyValidate(" in operation
    schema = (root / "webapp-libs" / "webapp-api-client" / "graphql" / "schema" / "api.graphql").read_text()
    assert "sigmarailStrategyValidate(document: GenericScalar!, tenantId: ID!): GenericScalar" in schema
    instructions = (mcp / "docker-entrypoint.sh").read_text()
    assert "ValidateSigmaRailStrategy" in instructions
    assert "retrieve the pipeline or portfolio schema" not in instructions
