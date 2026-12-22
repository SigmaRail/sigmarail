"""ADR 0074: one GraphQL field serves the version 3 examples, and Apollo MCP serves it as a tool (#430)."""

from pathlib import Path

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge import strategy_store
from apps.sigmarail_bridge.models import WorkspaceStrategyReference

pytestmark = pytest.mark.django_db

OPERATIONS = Path(__file__).resolve().parents[4] / "mcp-server" / "operations"
IN_ORDER = [
    "spy-buy-and-hold",
    "etf-momentum-rotation",
    "liquid-rs-leaders",
    "pullback-in-uptrend",
    "trend-template-breakout",
]


def _operation(name):
    if not OPERATIONS.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    return (OPERATIONS / f"{name}.graphql").read_text(encoding="utf-8")


def _run(user, tenant, operation, **variables):
    client = APIClient()
    client.force_authenticate(user=user)
    variables["tenantId"] = to_global_id("TenantType", tenant.id)
    return client.post("/api/graphql/", {"query": operation, "variables": variables}, format="json").json()


@pytest.fixture
def served(user, tenant, tenant_membership_factory):
    """The examples as the MCP tool returns them to a member of the workspace."""
    tenant_membership_factory(user=user, tenant=tenant)
    body = _run(user, tenant, _operation("get-sigmarail-strategy-examples"))
    assert "errors" not in body, body
    return body["data"]["sigmarailStrategyExamples"]["examples"]


def test_the_tool_returns_the_five_examples_in_display_order(served):
    from sigmarail_spec.examples import list_v3_examples

    assert [row["id"] for row in served] == IN_ORDER
    assert served[0]["name"] == "SPY buy and hold"
    assert served[0]["description"] == "Buys the SPY ETF with 95% of equity and has no rule that sells it."
    assert served == list_v3_examples()


def test_every_served_document_validates_with_no_diagnostics(served):
    results = {row["id"]: strategy_store.validate_document(row["document"]) for row in served}
    assert {ir_id: result["diagnostics"] for ir_id, result in results.items()} == {ir_id: [] for ir_id in IN_ORDER}


def test_a_copy_of_each_example_saves_under_its_own_id_and_title(served, user, tenant):
    save = _operation("save-sigmarail-strategy")
    for row in served:
        body = _run(
            user, tenant, save,
            irId=f"my-{row['id']}", title=f"My {row['name']}", pipelineDocument=row["document"],
        )
        assert "errors" not in body, body
        saved = body["data"]["sigmarailSaveStrategy"]
        assert (saved["runnable"], saved["diagnostics"]) == (True, []), row["id"]
        reference = WorkspaceStrategyReference.objects.get(ir_id=f"my-{row['id']}")
        assert (reference.title, reference.spec) == (f"My {row['name']}", row["document"])
    assert WorkspaceStrategyReference.objects.count() == 5


def test_the_field_needs_tenant_membership(user, tenant):
    body = _run(user, tenant, "query Q($tenantId: ID!) { sigmarailStrategyExamples(tenantId: $tenantId) }")
    refused = _run(user, tenant, "query Q($tenantId: ID!) { sigmarailGlossary(tenantId: $tenantId) }")
    assert body["data"] == {"sigmarailStrategyExamples": None}
    assert [error["message"] for error in body["errors"]] == [error["message"] for error in refused["errors"]]


def test_the_authoring_tool_names_the_examples_tool():
    line = "copy a document from GetSigmaRailStrategyExamples."
    assert line in _operation("get-sigmarail-strategy-authoring")
