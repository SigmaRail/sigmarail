"""Each deployment serves its states from the functions that admit its requests (ADR 0103 rule 2).

``holds_slot``, ``holds_account``, ``sale_pending``, ``can_start`` and ``can_sell``: what a client
shows and what the backend refuses can't differ. Synthetic data only; nothing is launched.
"""

from __future__ import annotations

import pytest
from django.db import transaction
from graphql_relay import to_global_id

from apps.sigmarail_bridge.deployments import deployment_fields
from apps.sigmarail_bridge.models import (
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)
from sigmarail_lab.live import statuses

from .test_deployment_requests import _ask, _start_another, _start_new, promoted, setup  # noqa: F401

pytestmark = pytest.mark.django_db

STATES = ("ended", "holds_slot", "holds_account", "sale_pending", "can_start", "can_sell")


def _states(deployment_id, user):
    fields = deployment_fields(WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id), user)
    return {key: fields[key] for key in STATES}


ALREADY_SOLD = {"code": "already_sold",
                "message": "This deployment's positions were already sold. Stop sells nothing."}
NOT_ALLOWED = {"code": "not_allowed", "message": (
    "Stop sells nothing. Only someone who may run this strategy can stop and sell its deployment.")}


def _sell_refused(deployment_id, user):
    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    return deployment_fields(row, user)["sell_refused"]


def _would_pass(setup, user, deployment_id, action):
    """Whether the request passes, then undone: the request checks are the served answer's."""
    with transaction.atomic():
        result = _ask(setup, user=user, action=action, deployment_id=deployment_id, cancel_pending_sale=True)
        transaction.set_rollback(True)
    return result["ok"]


def _agrees(setup, deployment_id, user=None):
    user = user or setup.user
    states = _states(deployment_id, user)
    assert states["can_start"] is _would_pass(setup, user, deployment_id, "start"), states
    assert states["can_sell"] is _would_pass(setup, user, deployment_id, "stop_and_liquidate"), states
    return states


def _runner(deployment_id, **fields):
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(**fields)


def test_a_started_deployment_holds_a_slot_and_no_account_at_a_broker(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _runner(deployment_id, runner_status=statuses.RUNNING)
    assert _agrees(setup, deployment_id) == {"ended": False, "holds_slot": True, "holds_account": False,
                                             "sale_pending": False, "can_start": True, "can_sell": True}


@pytest.mark.parametrize(("runner_status", "ended", "pending"), [
    ("", False, True),
    (statuses.STOPPED, True, True),
    (statuses.PARTIALLY_LIQUIDATED, True, False),
    (statuses.LIQUIDATION_FAILED, True, False),
    (statuses.LIQUIDATION_UNKNOWN, True, False),
    (statuses.LIQUIDATED, True, False),
])
def test_a_sale_is_pending_until_the_runner_reports_on_it(setup, runner_status, ended, pending):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _runner(deployment_id, requested_action="stop_and_liquidate", runner_status=runner_status)
    assert _agrees(setup, deployment_id) == {"ended": ended, "holds_slot": False, "holds_account": False,
                                             "sale_pending": pending, "can_start": True,
                                             # A sale that is done can't be asked for again; any other can.
                                             "can_sell": runner_status != statuses.LIQUIDATED}
    assert _sell_refused(deployment_id, setup.user) == (ALREADY_SOLD if runner_status == statuses.LIQUIDATED else None)


@pytest.mark.parametrize("runner_status", sorted(statuses.STATUSES | {""}))
def test_ended_is_the_runners_ended_set(setup, runner_status):
    """ADR 0103 (amended): ``ended`` says the runner reported a status in ``statuses.ENDED``,
    whatever the request; a person's start clears it (#896)."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _runner(deployment_id, runner_status=runner_status)
    assert _states(deployment_id, setup.user)["ended"] is (runner_status in statuses.ENDED)


def test_a_full_host_refuses_a_start_of_an_ended_deployment(setup):
    first = _start_new(setup)["deployment"]["deployment_id"]
    _runner(first, requested_action="stop", runner_status=statuses.STOPPED)
    assert _agrees(setup, first)["can_start"] is True
    for ir_id in ("two", "three"):
        assert _start_another(setup, ir_id)["ok"]
    assert _agrees(setup, first)["can_start"] is False


def test_an_ended_deployment_cant_start_while_another_of_its_strategy_holds_a_slot(setup):
    """#1576: one container per strategy, whichever deployment is started; one never blocks itself."""
    first = _start_new(setup)["deployment"]["deployment_id"]
    _runner(first, requested_action="stop", runner_status=statuses.STOPPED)
    second = _start_new(setup)["deployment"]["deployment_id"]
    assert (_agrees(setup, first)["can_start"], _agrees(setup, second)["can_start"]) == (False, True)

    refused = _ask(setup, action="start", deployment_id=first)

    assert (refused["ok"], refused["code"], refused["message"]) == (
        False, "strategy_already_deployed",
        "This strategy already has a paper deployment running or starting. Stop that one before you start another.")
    row = WorkspaceDeploymentReference.objects.get(deployment_id=first)
    assert (row.requested_action, row.runner_status) == ("stop", statuses.STOPPED)
    _runner(second, requested_action="stop")
    assert _agrees(setup, first)["can_start"] is True


def test_a_deployment_with_no_cash_and_type_on_record_cant_start_as_it_is(setup):
    WorkspaceDeploymentReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, ir_id="leaders", deployment_id="bare",
        approval_run_id="approval")
    states = _agrees(setup, "bare")
    assert states == {"ended": False, "holds_slot": False, "holds_account": False, "sale_pending": False,
                      "can_start": False, "can_sell": True}


def test_the_answers_are_for_the_user_who_asks(setup, user_factory, tenant_membership_factory):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    other = user_factory()
    tenant_membership_factory(user=other, tenant=setup.tenant)
    states = _agrees(setup, deployment_id, other)
    assert states["can_start"] is False
    assert _sell_refused(deployment_id, other) == NOT_ALLOWED
    assert _sell_refused(deployment_id, setup.user) is None
    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(is_shared=True)
    assert _agrees(setup, deployment_id, other)["can_start"] is True


LIST = """query($tenantId: ID!, $id: String!) {
  sigmarailLiveDeployments(tenantId: $tenantId)
  sigmarailLiveDeployment(tenantId: $tenantId, deploymentId: $id)
}"""


def test_graphql_serves_the_states_on_the_list_and_the_single_read(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _runner(deployment_id, runner_status=statuses.RUNNING)
    variables = {"tenantId": to_global_id("TenantType", setup.tenant.id), "id": deployment_id}
    body = setup.api.post("/api/graphql/", {"query": LIST, "variables": variables}, format="json").json()
    expected = _states(deployment_id, setup.user)
    listed = body["data"]["sigmarailLiveDeployments"]["deployments"][0]
    single = body["data"]["sigmarailLiveDeployment"]
    assert {key: listed[key] for key in STATES} == expected == {key: single[key] for key in STATES}


def test_the_lists_queries_dont_grow_with_its_rows(setup):
    """#958 point 3: the states and version checks read each lookup once for the whole list."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    def count():
        variables = {"tenantId": to_global_id("TenantType", setup.tenant.id), "id": "none"}
        with CaptureQueriesContext(connection) as queries:
            body = setup.api.post("/api/graphql/", {"query": LIST, "variables": variables}, format="json").json()
        assert not body.get("errors"), body
        return len(queries), body["data"]["sigmarailLiveDeployments"]["count"]

    first = _start_new(setup)["deployment"]["deployment_id"]
    _runner(first, runner_status=statuses.RUNNING)
    for n in range(2, 4):
        WorkspaceDeploymentReference.objects.create(
            tenant=setup.tenant, created_by=setup.user, ir_id="leaders", deployment_id=f"ended-{n}",
            approval_run_id="approval", configuration={"starting_cash": 100000.0, "account_type": "cash"},
            requested_action="stop", runner_status=statuses.STOPPED)
    few, rows = count()
    for n in range(4, 12):
        WorkspaceDeploymentReference.objects.create(
            tenant=setup.tenant, created_by=setup.user, ir_id="leaders", deployment_id=f"ended-{n}",
            approval_run_id="approval", configuration={"starting_cash": 100000.0, "account_type": "cash"},
            requested_action="stop", runner_status=statuses.STOPPED)
    many, more_rows = count()
    assert (rows, more_rows) == (3, 11)
    assert many == few, (few, many)


def test_a_deployment_serves_its_strategys_title_to_a_user_who_may_use_it(
        setup, user_factory, tenant_membership_factory):
    """Issue 1654: the Dashboard names a deployed strategy without matching it through finished
    runs. No title, or a strategy the user can't use, reads ``None``: never the identifier."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    variables = {"tenantId": to_global_id("TenantType", setup.tenant.id), "id": deployment_id}
    body = setup.api.post("/api/graphql/", {"query": LIST, "variables": variables}, format="json").json()
    assert body["data"]["sigmarailLiveDeployments"]["deployments"][0]["strategy_title"] == "Leaders"
    assert body["data"]["sigmarailLiveDeployment"]["strategy_title"] == "Leaders"

    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    other = user_factory()
    tenant_membership_factory(user=other, tenant=setup.tenant)
    assert deployment_fields(row, other)["strategy_title"] is None
    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(is_shared=True)
    assert deployment_fields(row, other)["strategy_title"] == "Leaders"

    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(title="")
    assert deployment_fields(row, setup.user)["strategy_title"] is None
