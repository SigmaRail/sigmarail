"""Start and stop requests for version 3 paper deployments (ADR 0100 rules 1, 2 and 6; #883).

The mutation records the request on ``WorkspaceDeploymentReference``; the paper runner acts on
it. A start passes the version 3 promotion gate on the approval run. Synthetic data only;
ClickHouse is a fake and nothing is launched.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.deployments import MAX_RUNNING, request_deployment_action
from apps.sigmarail_bridge.models import (
    WorkspaceBacktestReference,
    WorkspaceBrokerAccountReference,
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)

from .test_promotion_gate import FakeClickHouse, _run_row
from .v3_examples import at_the_open, example

pytestmark = pytest.mark.django_db


@pytest.fixture
def setup(user, tenant, tenant_membership_factory):
    """A saved version 3 strategy, a finished approval run of it, and a paper account."""
    tenant_membership_factory(user=user, tenant=tenant)
    api = APIClient()
    api.force_authenticate(user=user)
    api.defaults["HTTP_X_TENANT_ID"] = to_global_id("TenantType", tenant.id)
    document = at_the_open(example("liquid-rs-leaders"))
    created = api.post("/api/backtests/specs", {"ir_id": "leaders", "title": "Leaders", "spec": document},
                       format="json")
    assert created.status_code == 201, created.json()
    content_hash = created.json()["ir_content_hash"]
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="leaders", job_id="approval", run_id="approval",
        strategy_content_hash=content_hash, strategy_snapshot=document, status="done",
    )
    WorkspaceBrokerAccountReference.objects.create(
        tenant=tenant, created_by=user, profile_id="paper-1", provider="alpaca", environment="paper",
    )
    fake = FakeClickHouse({"approval": _run_row("approval", content_hash)})
    return SimpleNamespace(user=user, tenant=tenant, api=api, document=document, hash=content_hash, fake=fake)


def _ask(setup, **kwargs):
    with patch("apps.sigmarail_bridge.promotion_gate._backtest_report", return_value={"metrics": {}}):
        return request_deployment_action(setup.tenant, setup.user, client_factory=lambda: setup.fake, **kwargs)


def _start_new(setup):
    return _ask(setup, action="start", ir_id="leaders", approval_run_id="approval", account_profile_id="paper-1")


def test_a_start_registers_the_approval_runs_document_and_records_the_request(setup):
    result = _start_new(setup)
    assert result["ok"], result
    deployment = result["deployment"]
    assert (deployment["requested_action"], deployment["status"]) == ("start", "registered")
    assert deployment["runner_status"] is None and deployment["container_name"] is None
    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment["deployment_id"])
    assert row.strategy_snapshot == setup.document and row.strategy_content_hash == setup.hash
    assert row.approval_run_id == "approval" and row.configuration == {"account_profile_id": "paper-1"}
    assert result["promotion_gate"]["ok"] and setup.fake.closed
    assert setup.fake.inserts == []  # version 3 never writes ClickHouse live_deployments


def test_a_refused_gate_records_nothing(setup):
    setup.fake.runs["approval"] = _run_row("approval", "f" * 64)
    result = _start_new(setup)
    assert (result["ok"], result["code"]) == (False, "run_snapshot_mismatch")
    assert not WorkspaceDeploymentReference.objects.exists()


def test_a_start_needs_the_strategy_run_and_a_paper_account(setup):
    assert _ask(setup, action="start", ir_id="leaders")["code"] == "missing_fields"
    assert _ask(setup, action="start", ir_id="leaders", approval_run_id="nope",
                account_profile_id="paper-1")["code"] == "not_found"
    WorkspaceBrokerAccountReference.objects.filter(profile_id="paper-1").update(environment="live")
    assert _start_new(setup)["code"] == "account_not_found"
    assert not WorkspaceDeploymentReference.objects.exists()


def test_stop_and_restart_record_the_request_and_restart_rechecks_the_gate(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    stopped = _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)
    assert stopped["ok"] and stopped["deployment"]["requested_action"] == "stop_and_liquidate"
    setup.fake.runs["approval"] = _run_row("approval", "f" * 64)
    refused = _ask(setup, action="start", deployment_id=deployment_id)
    assert refused["code"] == "run_snapshot_mismatch"
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).requested_action == "stop_and_liquidate"
    setup.fake.runs["approval"] = _run_row("approval", setup.hash)
    assert _ask(setup, action="start", deployment_id=deployment_id)["deployment"]["requested_action"] == "start"


def test_at_most_two_deployments_are_asked_to_run(setup):
    for _ in range(MAX_RUNNING):
        assert _start_new(setup)["ok"]
    assert _start_new(setup)["code"] == "deployment_limit"
    assert WorkspaceDeploymentReference.objects.count() == MAX_RUNNING


def test_unknown_actions_and_other_tenants_deployments_are_refused(setup, tenant_factory, user):
    assert _ask(setup, action="launch", deployment_id="x")["code"] == "unknown_action"
    other = WorkspaceDeploymentReference.objects.create(
        tenant=tenant_factory(), created_by=user, deployment_id="theirs", ir_id="leaders")
    assert _ask(setup, action="stop", deployment_id=other.deployment_id)["code"] == "not_found"
    assert WorkspaceDeploymentReference.objects.get(pk=other.pk).requested_action == ""


def test_a_schema_2_strategy_cant_be_started_here(setup):
    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(spec={"schema_version": 2})
    assert _start_new(setup)["code"] == "not_found"


REQUEST = """
  mutation Request($tenantId: ID!, $id: String!) {
    sigmarailRequestDeployment(tenantId: $tenantId, action: "stop", deploymentId: $id)
  }
"""


def test_the_mutation_needs_a_member_and_returns_the_request(setup, user_factory):
    WorkspaceDeploymentReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, deployment_id="mine", ir_id="leaders")
    variables = {"tenantId": to_global_id("TenantType", setup.tenant.id), "id": "mine"}
    body = setup.api.post("/api/graphql/", {"query": REQUEST, "variables": variables}, format="json").json()
    assert body["data"]["sigmarailRequestDeployment"]["deployment"]["requested_action"] == "stop", body
    stranger = APIClient()
    stranger.force_authenticate(user=user_factory())
    body = stranger.post("/api/graphql/", {"query": REQUEST, "variables": variables}, format="json").json()
    assert body.get("errors") and not (body.get("data") or {}).get("sigmarailRequestDeployment")
