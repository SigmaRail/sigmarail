"""ADR 0083: one GraphQL field serves the Spec's glossary, and Apollo MCP serves it as a tool (#682)."""

from pathlib import Path

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient
from sigmarail_spec.glossary import entries

pytestmark = pytest.mark.django_db

GLOSSARY = """
  query Glossary($tenantId: ID!) {
    sigmarailGlossary(tenantId: $tenantId)
  }
"""


def _ask(user, tenant):
    client = APIClient()
    client.force_authenticate(user=user)
    response = client.post(
        "/api/graphql/",
        {"query": GLOSSARY, "variables": {"tenantId": to_global_id("TenantType", tenant.id)}},
        format="json",
    )
    return response.json()


def test_the_field_returns_the_spec_entries(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    body = _ask(user, tenant)
    assert "errors" not in body, body
    served = body["data"]["sigmarailGlossary"]["entries"]
    assert served == entries()
    assert {"insight", "target", "r", "data_date", "unsized"} <= {e["id"] for e in served}


def test_the_field_needs_tenant_membership(user, tenant):
    body = _ask(user, tenant)
    assert body.get("errors") and not (body.get("data") or {}).get("sigmarailGlossary")


def test_the_mcp_serves_the_glossary_tool():
    mcp = Path(__file__).resolve().parents[4] / "mcp-server"
    if not mcp.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    operation = (mcp / "operations" / "get-sigmarail-glossary.graphql").read_text()
    assert "query GetSigmaRailGlossary(" in operation and "sigmarailGlossary(" in operation
    assert "GetSigmaRailGlossary" in (mcp / "operations" / "get-sigmarail-strategy-authoring.graphql").read_text()
