"""Start and stop requests for version 3 paper deployments (ADR 0100 rules 1, 2 and 6; #883).

The mutation records the request on ``WorkspaceDeploymentReference``; the paper runner acts on
it. A start passes the version 3 promotion gate on the approval run. Synthetic data only;
ClickHouse is a fake and nothing is launched.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import timezone
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.deployments import MAX_RUNNING, REFUSAL_WORDS, holds_slot, request_deployment_action
from apps.sigmarail_bridge.models import (
    WorkspaceBacktestReference,
    WorkspaceBrokerAccountReference,
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)

from .test_promotion_gate import PROMOTED, FakeClickHouse, _run_row
from .v3_examples import at_the_open, example

pytestmark = pytest.mark.django_db


@pytest.fixture
def promoted():
    """The 0036/0037 stores (#904) say the approval run may be promoted."""
    with patch("apps.sigmarail_bridge.promotion_records.load", return_value=PROMOTED):
        yield


@pytest.fixture
def setup(user, tenant, tenant_membership_factory, promoted):
    """A saved version 3 strategy, a finished approval run of it that may be promoted, and a
    paper account."""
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


def _ask(setup, user=None, **kwargs):
    with patch("apps.sigmarail_bridge.promotion_gate._backtest_report", return_value={"metrics": {}}):
        return request_deployment_action(setup.tenant, user or setup.user, client_factory=lambda: setup.fake,
                                         **kwargs)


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
    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    assert row.requested_action == "stop_and_liquidate"
    setup.fake.runs["approval"] = _run_row("approval", setup.hash)
    # The sale is still pending, so the start says it cancels it (#909 finding 3).
    restarted = _ask(setup, action="start", deployment_id=deployment_id, cancel_pending_sale=True)
    assert restarted["deployment"]["requested_action"] == "start"


def _account(setup, profile_id):
    WorkspaceBrokerAccountReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, profile_id=profile_id, provider="alpaca", environment="paper")
    return profile_id


def _start_on(setup, profile_id):
    return _ask(setup, action="start", ir_id="leaders", approval_run_id="approval", account_profile_id=profile_id)


def test_at_most_two_deployments_hold_a_slot_and_a_stop_or_an_ended_runner_frees_one(setup):
    accounts = ["paper-1"] + [_account(setup, f"paper-{n}") for n in range(2, 6)]
    first, second = (_start_on(setup, accounts[n])["deployment"]["deployment_id"] for n in range(MAX_RUNNING))
    assert _start_on(setup, accounts[2])["code"] == "deployment_limit"
    assert WorkspaceDeploymentReference.objects.count() == MAX_RUNNING
    # A repeated start of a deployment that holds a slot needs no second slot.
    assert _ask(setup, action="start", deployment_id=first)["ok"]
    # A runner that reports the deployment failed frees its slot.
    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(runner_status="failed")
    third = _start_on(setup, accounts[2])["deployment"]["deployment_id"]
    assert _start_on(setup, accounts[3])["code"] == "deployment_limit"
    # So does a stop request, which always succeeds.
    assert _ask(setup, action="stop", deployment_id=second)["deployment"]["requested_action"] == "stop"
    assert _start_on(setup, accounts[4])["ok"]
    assert third


def test_one_paper_account_is_traded_by_one_deployment_at_a_time(setup):
    """#917 review 2, ADR 0028 rule 6: two engines on one account each count the other's shares
    as their own. A start is refused while another deployment holds a slot on that account."""
    first = _start_new(setup)["deployment"]["deployment_id"]

    refused = _start_new(setup)
    assert refused["code"] == "account_in_use" and refused["message"] == REFUSAL_WORDS["account_in_use"]
    assert WorkspaceDeploymentReference.objects.count() == 1
    assert _ask(setup, action="start", deployment_id=first)["ok"]  # its own restart is fine

    # Sold in full, the account is free again.
    assert _ask(setup, action="stop_and_liquidate", deployment_id=first)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(runner_status="liquidated")
    second = _start_new(setup)
    assert second["ok"], second
    # And now the first can't restart onto the account the second trades.
    assert _ask(setup, action="start", deployment_id=first)["code"] == "account_in_use"


@pytest.mark.parametrize("runner_status", ["", "stopped", "failed"])
def test_a_plain_stop_keeps_the_account_until_a_full_sale(setup, runner_status):
    """#917 recheck, the Lead's rule: an account stays held until the runner has reported the
    deployment stopped and it holds nothing there. A plain stop leaves positions and open orders
    at the broker, which the backend can't see, so only a full sale frees it: before the runner
    stops the container both engines would trade, and after it the new one would count the old
    one's shares as its own."""
    first = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop", deployment_id=first)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(runner_status=runner_status)

    refused = _start_new(setup)
    assert refused["code"] == "account_in_use" and refused["message"] == REFUSAL_WORDS["account_in_use"]

    assert _ask(setup, action="stop_and_liquidate", deployment_id=first)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(runner_status="liquidated")
    assert _start_new(setup)["ok"]


def test_a_sale_is_refused_while_another_deployment_holds_its_account(setup):
    """#917 recheck: selling closes every position in the account, so it would close another
    deployment's too. Starts can't put two on one account; this holds if one ever does."""
    first = _start_new(setup)["deployment"]["deployment_id"]
    row = WorkspaceDeploymentReference.objects.get(deployment_id=first)
    other = WorkspaceDeploymentReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, ir_id="leaders", deployment_id="other",
        configuration={"account_profile_id": "paper-1"}, requested_action="start")

    refused = _ask(setup, action="stop_and_liquidate", deployment_id=first)

    assert refused["code"] == "account_in_use" and refused["message"] == REFUSAL_WORDS["account_in_use"]
    assert WorkspaceDeploymentReference.objects.get(pk=row.pk).requested_action == "start"
    # A plain stop is always allowed: it is how an engine is taken off the account.
    assert _ask(setup, action="stop", deployment_id=first)["ok"]
    assert other.requested_action == "start"


@pytest.mark.parametrize("runner_status", ["", "failed", "partially_liquidated"])
def test_an_account_with_a_sale_still_to_finish_is_in_use(setup, runner_status):
    """A pending sale sells everything in the account, and a partial one leaves shares there:
    another deployment started on it would count them as its own."""
    first = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=first)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(runner_status=runner_status)

    assert _start_new(setup)["code"] == "account_in_use"

    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(runner_status="liquidated")
    assert _start_new(setup)["ok"]


def test_a_repeated_start_rechecks_the_gate(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    setup.fake.runs["approval"] = _run_row("approval", "f" * 64)
    assert _ask(setup, action="start", deployment_id=deployment_id)["code"] == "run_snapshot_mismatch"


def test_a_start_is_refused_when_the_sign_off_records_cant_be_read(setup):
    """Fail closed (ADR 0037 rule 3): the mutation refuses exactly as the GET gate does."""
    with patch("apps.sigmarail_bridge.promotion_records.load", return_value=None):
        result = _start_new(setup)
    assert (result["ok"], result["code"]) == (False, "not_promoted")
    assert result["message"] == REFUSAL_WORDS["not_promoted"]
    assert not WorkspaceDeploymentReference.objects.exists()


def test_a_warehouse_failure_is_its_own_refusal(setup):
    def outage(*args, **kwargs):
        raise ConnectionError("synthetic outage")

    setup.fake.query = outage
    result = _start_new(setup)
    assert result["code"] == "gate_unavailable" and "could not be read" in result["detail"]
    assert result["message"] == REFUSAL_WORDS["gate_unavailable"]
    assert not WorkspaceDeploymentReference.objects.exists()


def test_a_member_who_may_not_run_the_strategy_cant_start_it(setup, user_factory, tenant_membership_factory):
    other = user_factory()
    tenant_membership_factory(user=other, tenant=setup.tenant)
    assert _start_new_as(setup, other)["code"] == "not_found"
    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(is_shared=True)
    assert _start_new_as(setup, other)["ok"]


def test_any_member_may_stop_but_selling_needs_starts_access(setup, user_factory, tenant_membership_factory):
    """#896 review point 2: stopping is always safe; selling places orders."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    other = user_factory()
    tenant_membership_factory(user=other, tenant=setup.tenant)
    refused = _ask(setup, user=other, action="stop_and_liquidate", deployment_id=deployment_id)
    assert refused["code"] == "not_allowed" and refused["message"] == REFUSAL_WORDS["not_allowed"]
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).requested_action == "start"
    assert _ask(setup, user=other, action="stop", deployment_id=deployment_id)["ok"]
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).requested_action == "stop"


def test_a_stop_never_downgrades_a_pending_stop_and_sell(setup):
    """#896 review point 3."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    result = _ask(setup, action="stop", deployment_id=deployment_id)
    assert result["ok"] and result["deployment"]["requested_action"] == "stop_and_liquidate"


def test_a_start_reopens_an_ended_deployment_and_holds_a_slot_again(setup):
    """#896 review point 1: the runner lists only rows that haven't ended, so a start of a
    stopped or failed deployment clears its runner status, as a new deployment's is."""
    first = _start_new(setup)["deployment"]["deployment_id"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(
        requested_action="stop", runner_status="stopped", heartbeat_at=timezone.now())
    second, third = (_start_on(setup, _account(setup, f"paper-{n}"))["deployment"]["deployment_id"]
                     for n in range(2, 2 + MAX_RUNNING))
    assert _ask(setup, action="start", deployment_id=first)["code"] == "deployment_limit"  # it counts
    WorkspaceDeploymentReference.objects.filter(deployment_id=second).update(runner_status="failed")

    reopened = _ask(setup, action="start", deployment_id=first)

    assert reopened["ok"], reopened
    row = WorkspaceDeploymentReference.objects.get(deployment_id=first)
    assert (row.requested_action, row.runner_status, row.heartbeat_at) == ("start", "", None)
    assert holds_slot(row) and _start_on(setup, _account(setup, "paper-9"))["code"] == "deployment_limit"
    assert third


def test_a_stop_and_sell_of_an_ended_deployment_is_recorded_for_the_runner(setup):
    """#896 review point 1: the runner sells for an ended deployment too. It lists a
    stop-and-sell whatever the status until it reports liquidated, which ends it like a stop."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(
        requested_action="stop", runner_status="failed")

    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]

    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    assert (row.requested_action, row.runner_status) == ("stop_and_liquidate", "failed")
    assert not holds_slot(row)  # selling takes no slot
    row.runner_status = "liquidated"
    assert not holds_slot(row)
    assert _ask(setup, action="stop", deployment_id=deployment_id)["deployment"]["requested_action"] == (
        "stop_and_liquidate")  # a plain stop on a liquidated deployment changes nothing


def test_a_sale_needs_the_deployments_active_paper_account(setup):
    """#909 finding 1: a sale with no account to sell from would retry for good."""
    WorkspaceDeploymentReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, deployment_id="no-account", ir_id="leaders",
        approval_run_id="approval", strategy_snapshot=setup.document, strategy_content_hash=setup.hash,
        status="registered")
    refused = _ask(setup, action="stop_and_liquidate", deployment_id="no-account")
    assert refused["code"] == "nothing_to_sell" and refused["message"] == REFUSAL_WORDS["nothing_to_sell"]

    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    WorkspaceBrokerAccountReference.objects.filter(profile_id="paper-1").update(active=False)
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["code"] == "account_not_found"
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).requested_action == "start"
    assert _ask(setup, action="stop", deployment_id=deployment_id)["ok"]  # a plain stop needs no account


def test_a_sale_the_runner_reported_done_is_refused(setup):
    """#909 finding 5: asking again for a finished sale did nothing and said ok."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]  # still pending
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(runner_status="liquidated")

    refused = _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)

    assert refused["code"] == "already_sold" and refused["message"] == REFUSAL_WORDS["already_sold"]


def test_a_start_cancels_a_pending_sale_only_when_asked_to(setup):
    """#909 finding 3: a start replaces a pending stop-and-sell, so it must say so."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(runner_status="failed")

    refused = _ask(setup, action="start", deployment_id=deployment_id)
    assert refused["code"] == "sale_pending" and refused["message"] == REFUSAL_WORDS["sale_pending"]
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).requested_action == (
        "stop_and_liquidate")

    started = _ask(setup, action="start", deployment_id=deployment_id, cancel_pending_sale=True)
    assert started["ok"] and started["cancelled_sale"] is True
    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    assert (row.requested_action, row.runner_status) == ("start", "")


def test_after_a_partial_sale_another_sale_may_be_asked_for(setup):
    """#917 review 1: a sale that closed only some positions isn't done; already_sold is only
    for a full one. Asking again clears the partial status, so the new sale shows as pending."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(
        runner_status="partially_liquidated")

    again = _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)

    assert again["ok"], again
    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    assert (row.requested_action, row.runner_status) == ("stop_and_liquidate", "")
    assert not holds_slot(row)


def test_a_start_after_a_partial_sale_cancels_nothing_pending(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(
        runner_status="partially_liquidated")

    started = _ask(setup, action="start", deployment_id=deployment_id)

    assert started["ok"] and started["cancelled_sale"] is False
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).runner_status == ""


def test_a_pending_sale_can_be_cancelled_without_the_gate(setup, user_factory, tenant_membership_factory):
    """#942 point 1: a sale the runner can never carry out (say the account's keys are gone)
    retried every pass, and the only cancel was a start, which runs the promotion gate. A
    cancel_sale records a plain stop, needs no gate, and the runner then leaves it alone."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(runner_status="stopped")
    setup.fake.runs["approval"] = _run_row("approval", "f" * 64)  # the gate would now refuse a start
    assert _ask(setup, action="start", deployment_id=deployment_id, cancel_pending_sale=True)["ok"] is False
    other = user_factory()
    tenant_membership_factory(user=other, tenant=setup.tenant)
    assert _ask(setup, user=other, action="cancel_sale", deployment_id=deployment_id)["code"] == "not_allowed"

    cancelled = _ask(setup, action="cancel_sale", deployment_id=deployment_id)

    assert cancelled["ok"], cancelled
    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    assert (row.requested_action, row.runner_status) == ("stop", "stopped")
    # Nothing was sold, so the account stays held (#917), and there's no sale left to cancel.
    setup.fake.runs["approval"] = _run_row("approval", setup.hash)
    assert _start_new(setup)["code"] == "account_in_use"
    refused = _ask(setup, action="cancel_sale", deployment_id=deployment_id)
    assert refused["code"] == "no_sale_pending" and refused["message"] == REFUSAL_WORDS["no_sale_pending"]


@pytest.mark.parametrize("runner_status", ["liquidated", "partially_liquidated"])
def test_a_sale_the_runner_reported_on_cant_be_cancelled(setup, runner_status):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(runner_status=runner_status)

    assert _ask(setup, action="cancel_sale", deployment_id=deployment_id)["code"] == "no_sale_pending"
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).requested_action == (
        "stop_and_liquidate")


def test_a_start_after_a_finished_sale_cancels_nothing(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(runner_status="liquidated")

    started = _ask(setup, action="start", deployment_id=deployment_id)

    assert started["ok"] and started["cancelled_sale"] is False


def _start_new_as(setup, user):
    return _ask(setup, user=user, action="start", ir_id="leaders", approval_run_id="approval",
                account_profile_id="paper-1")


def test_a_deployment_registered_without_an_account_takes_one_at_its_first_start(setup):
    row = WorkspaceDeploymentReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, deployment_id="registered", ir_id="leaders",
        approval_run_id="approval", strategy_snapshot=setup.document, strategy_content_hash=setup.hash,
        status="registered")
    assert _ask(setup, action="start", deployment_id="registered")["code"] == "account_missing"
    started = _ask(setup, action="start", deployment_id="registered", account_profile_id="paper-1")
    assert started["ok"] and started["deployment"]["account_profile_id"] == "paper-1"
    row.refresh_from_db()
    assert row.requested_action == "start"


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


@pytest.mark.django_db(transaction=True)
def test_the_migration_rolls_back_and_forward():
    from django.core.management import call_command
    from django.db import connection

    def columns():
        with connection.cursor() as cursor:
            return {c.name for c in connection.introspection.get_table_description(
                cursor, WorkspaceDeploymentReference._meta.db_table)}

    added = {"requested_action", "requested_at", "runner_status", "container_name", "heartbeat_at"}
    assert added <= columns()
    call_command("migrate", "sigmarail_bridge", "0013", verbosity=0)
    assert not added & columns()
    call_command("migrate", "sigmarail_bridge", verbosity=0)
    assert added <= columns()
