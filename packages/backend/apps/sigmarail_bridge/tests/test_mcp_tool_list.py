"""The SigmaRail MCP's tool list: version 3, data and screen tools only (#449, ADR 0025, ADR 0038).

Apollo serves one tool per file in packages/mcp-server/operations/, with the file's leading comment
as the tool description, so these tests read those files.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from graphql import parse, validate

from config.schema import schema

PACKAGES = Path(__file__).resolve().parents[4]
MCP = PACKAGES / "mcp-server"
OPERATIONS = MCP / "operations"

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(not OPERATIONS.is_dir(), reason="the MCP package is not in this checkout"),
]

# ADR 0038 rule 4: the schema 2 authoring tools are not served.
SCHEMA_2_TOOLS = {
    "LintSigmaRailStrategy",
    "ValidateSigmaRailStrategyPipeline",
    "CompileSigmaRailStrategyPipeline",
    "DecompileSigmaRailStrategyPipeline",
    "CompileSigmaRailStrategyPortfolio",
    "DecompileSigmaRailStrategyPortfolio",
    "CompileSigmaRailStrategyPreset",
    "ComposeSigmaRailStrategyDocument",
    "GetSigmaRailStrategyPipelineSchema",
    "GetSigmaRailStrategyPortfolioSchema",
    "GetSigmaRailStrategyPresets",
    "GetSigmaRailStrategySetupRecipes",
    "GetSigmaRailStrategyPositionFields",
}
# AppTension boilerplate that has nothing to do with SigmaRail.
DEMO_TOOLS = {
    "GetCrudDemoItem",
    "GetCrudDemoItems",
    "CreateCrudDemoItem",
    "UpdateCrudDemoItem",
    "DeleteCrudDemoItem",
    "GetDocuments",
    "GetActionLogs",
    "GetNotifications",
    "GetSubscriptionStatus",
}
# Tools that still read schema 2 documents and must say so (#438 replaces the diff).
STILL_SCHEMA_2 = {"DiffSigmaRailStrategies", "GetSigmaRailStrategyFactors"}
V3_ORDER = [
    "GetSigmaRailStrategyAuthoring",
    "ValidateSigmaRailStrategy",
    "SaveSigmaRailStrategy",
    "SubmitSigmaRailBacktest",
    "GetSigmaRailBacktestJob",
    "GetSigmaRailBacktestReport",
    "GetSigmaRailRunFacts",
    "CompareSigmaRailBacktests",
]


def _tools() -> dict[str, tuple[str, str, str]]:
    """Tool name -> (kind, description, operation source), as Apollo reads each file."""
    tools = {}
    for path in sorted(OPERATIONS.glob("*.graphql")):
        lines = path.read_text().splitlines()
        description = " ".join(line.lstrip("#").strip() for line in lines if line.startswith("#"))
        source = "\n".join(line for line in lines if not line.startswith("#"))
        match = re.search(r"^(query|mutation)\s+(\w+)", source, re.MULTILINE)
        assert match, f"{path.name} has no named operation"
        tools[match.group(2)] = (match.group(1), description, source)
    return tools


def test_every_tool_is_a_valid_operation_on_the_backend_schema():
    for name, (_, _, source) in _tools().items():
        errors = validate(schema.graphql_schema, parse(source))
        assert not errors, f"{name}: {errors}"


def test_no_schema_2_authoring_or_demo_tool_is_served():
    served = set(_tools())
    assert not served & SCHEMA_2_TOOLS
    assert not served & DEMO_TOOLS
    assert not any("crud" in name.lower() for name in served)


def test_every_served_mutation_is_allowlisted():
    allowlist = {
        line.strip()
        for line in (MCP / "mutation-allowlist.txt").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }
    mutations = {name for name, (kind, _, _) in _tools().items() if kind == "mutation"}
    assert mutations == allowlist


def test_tools_that_still_read_schema_2_say_so():
    tools = _tools()
    for name in STILL_SCHEMA_2 | {"GetSigmaRailTemplates", "GetSigmaRailTemplate"}:
        assert "schema 2" in tools[name][1], name
    # Nothing else describes itself as a schema 2 tool.
    flagged = {name for name, (_, description, _) in tools.items() if description.startswith("Legacy schema 2")}
    assert flagged == STILL_SCHEMA_2


def test_the_authoring_tool_names_the_version_3_tools_in_order():
    description = _tools()["GetSigmaRailStrategyAuthoring"][1]
    positions = [description.find(name) for name in V3_ORDER]
    assert all(position >= 0 for position in positions), dict(zip(V3_ORDER, positions))
    assert positions == sorted(positions)


def test_the_mcp_instructions_name_only_served_tools():
    instructions = (MCP / "docker-entrypoint.sh").read_text()
    served = set(_tools())
    named = set(re.findall(r"\b([A-Z][a-z]+(?:SigmaRail|User)\w*)\b", instructions))
    assert "GetSigmaRailStrategyAuthoring" in named and "GetUserTenants" in named
    assert named <= served, named - served


def test_the_server_config_loads_the_named_writes_and_the_apps_own_requests(tmp_path):
    """ADR 0146: in ``all`` mode the allowlisted tools stay, demo writes stay out and ``execute`` is on."""
    app = tmp_path / "app"
    shutil.copytree(MCP / "operations", app / "operations")
    (app / "operations" / "Demo.graphql").write_text("mutation CreateCrudDemoItem {\n  x\n}\n")
    shutil.copy(MCP / "mutation-allowlist.txt", app)
    (tmp_path / "bin").mkdir()
    server = tmp_path / "bin" / "apollo-mcp-server"
    server.write_text("#!/bin/sh\n")
    server.chmod(0o755)
    script = (MCP / "docker-entrypoint.sh").read_text().replace("/app/", f"{app}/")

    def config(mode):
        env = {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "MUTATION_MODE": mode}
        subprocess.run(["sh", "-c", script], env=env, check=True, capture_output=True)  # noqa: S603
        return yaml.safe_load((app / "runtime-config.yaml").read_text())

    tools = _tools()
    writes = {name for name, (kind, _, _) in tools.items() if kind == "mutation"}
    everything = {mode: config(mode) for mode in ("none", "explicit", "all")}
    loaded = {
        mode: {
            re.search(r"^(?:query|mutation)\s+(\w+)", Path(path).read_text(), re.MULTILINE).group(1)
            for path in served["operations"]["paths"]
        }
        for mode, served in everything.items()
    }
    assert loaded == {"none": set(tools) - writes, "explicit": set(tools), "all": set(tools)}
    assert everything["all"]["overrides"]["mutation_mode"] == "all"
    assert everything["all"]["introspection"]["execute"]["enabled"] is True


def test_the_authoring_tool_returns_and_describes_the_decision_timeline(user, tenant, tenant_membership_factory):
    """ADR 0101 rule 6: the authoring tool's own operation returns the timeline, and its description says what it is."""
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient
    from sigmarail_spec.decision_timeline import decision_timeline
    from sigmarail_spec.document import DECIDE_VALUES

    _, description, source = _tools()["GetSigmaRailStrategyAuthoring"]
    assert "decision_timeline" in description and "not available yet" in description
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    body = client.post(
        "/api/graphql/",
        {"query": source, "variables": {"tenantId": to_global_id("TenantType", tenant.id)}},
        format="json",
    ).json()
    assert "errors" not in body, body
    timelines = body["data"]["sigmarailStrategyAuthoring"]["decision_timeline"]
    assert timelines == {decide: decision_timeline(decide) for decide in DECIDE_VALUES}


@pytest.mark.parametrize("tool", ["ListSigmaRailLiveDeployments", "GetSigmaRailLiveDeployment"])
def test_the_deployment_tools_return_and_describe_the_served_states(tool, user, tenant, tenant_membership_factory):
    """ADR 0103 rule 2: the deployment tools' own operations return each deployment's served states and
    version_check, and their descriptions say to read them as served."""
    from unittest.mock import patch

    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    from apps.sigmarail_bridge.models import WorkspaceDeploymentReference

    states = ("ended", "holds_slot", "holds_account", "sale_pending", "can_start", "can_sell", "sell_refused",
              "version_check")
    _, description, source = _tools()[tool]
    assert all(state in description for state in states) and "never rebuild them from runner_status" in description
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceDeploymentReference.objects.create(tenant=tenant, created_by=user, deployment_id="mine", ir_id="leaders")
    client = APIClient()
    client.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "deploymentId": "mine"}
    if tool == "ListSigmaRailLiveDeployments":
        variables.pop("deploymentId")
    with patch("apps.sigmarail_bridge.graphql._clickhouse_client", side_effect=RuntimeError("no warehouse in tests")):
        body = client.post("/api/graphql/", {"query": source, "variables": variables}, format="json").json()
    assert "errors" not in body, body
    data = next(iter(body["data"].values()))
    deployment = data["deployments"][0] if tool == "ListSigmaRailLiveDeployments" else data
    assert deployment["deployment_id"] == "mine"
    assert set(states) <= set(deployment), sorted(deployment)


def _query_preview(source, user, tenant, query, client):
    from unittest.mock import patch

    from graphql_relay import to_global_id
    from rest_framework.test import APIClient

    api = APIClient()
    api.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "query": query, "asOf": "2026-12-04",
                 "params": {"floor": 10}}
    with patch("apps.sigmarail_bridge.query_preview._screen_query_client", return_value=client):
        body = api.post("/api/graphql/", {"query": source, "variables": variables}, format="json").json()
    assert "errors" not in body, body
    return body["data"]["sigmarailQueryPreview"]


def test_the_query_preview_tool_runs_a_version_3_query(user, tenant, tenant_membership_factory):
    """#973: the tool's own operation previews a version 3 query: its rows, count and total, or its
    diagnostics; and the schema 1 and 2 form says it is legacy."""
    from .test_query_preview import QUERY, _Client, _ref

    _, description, source = _tools()["PreviewSigmaRailQuery"]
    assert all(word in description for word in ("total", "invalid_universe_query", "diagnostics", "asOf"))
    assert "spec (legacy)" in _tools()["PreviewSigmaRailScreen"][1]

    tenant_membership_factory(user=user, tenant=tenant)
    client = _Client([("AAA", 1), ("BBB", 0)], total=37)
    out = _query_preview(source, user, tenant, QUERY, client)
    assert out["rows"] == [{"ticker": "AAA", "above": True}, {"ticker": "BBB", "above": False}]
    assert (out["as_of"], out["count"], out["total"]) == ("2026-12-04", 2, 37)

    broken = {**QUERY, "where": {"type": "gt", "left": _ref("no_such_field"), "right": {"type": "lit", "value": 1}}}
    out = _query_preview(source, user, tenant, broken, _Client([], total=0))
    assert out["code"] == "invalid_universe_query" and out["diagnostics"]


def test_the_templates_tool_returns_each_rows_usable_in_strategy_answer(user, tenant, tenant_membership_factory):
    """ADR 0071 rule 7 (#624): the templates tool's own operation returns each row's usable_in_strategy, the
    Spec's answer for its screen, and its description says what it is."""
    from graphql_relay import to_global_id
    from rest_framework.test import APIClient
    from sigmarail.features.template_catalog import get_template
    from sigmarail_spec.screen_to_v3 import screen_to_v3_query

    _, description, source = _tools()["GetSigmaRailTemplates"]
    assert "usable_in_strategy" in description and "{usable: false, code, reason, field, place}" in description
    tenant_membership_factory(user=user, tenant=tenant)
    api = APIClient()
    api.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "kind": "screener"}
    body = api.post("/api/graphql/", {"query": source, "variables": variables}, format="json").json()
    assert "errors" not in body, body
    rows = body["data"]["sigmarailTemplates"]["templates"]
    assert rows
    for row in rows:
        body = get_template(row["id"]).get("body")
        expected = {"usable": True, "query": body} if body else screen_to_v3_query({})
        assert row["usable_in_strategy"] == expected, row["id"]
