"""Start and stop requests for version 3 paper deployments (ADR 0100 rules 1, 2 and 6; #883).

The mutation records the request on ``WorkspaceDeploymentReference``; the paper runner acts on
it. A start passes the version 3 promotion gate on the approval run, and states the simulated
account's cash and type, which nothing fills in (ADR 0150 rules 2 and 10). Synthetic data only;
ClickHouse is a fake and nothing is launched.
"""

from __future__ import annotations

from datetime import datetime, timezone as datetime_timezone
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

#: The approval run's spec: a deployment takes its benchmark and costs from it.
RUN_SPEC = {"cash": 250000.0, "benchmark": "SPY", "costs": {"slippage_bps": 5}, "brokerage": {"account_type": "cash"}}


@pytest.fixture
def promoted():
    """The 0036/0037 stores (#904) say the approval run may be promoted."""
    with patch("apps.sigmarail_bridge.promotion_records.load", return_value=PROMOTED):
        yield


@pytest.fixture
def setup(user, tenant, tenant_membership_factory, promoted):
    """A saved version 3 strategy and a finished approval run of it that may be promoted. There is
    no broker account in the workspace: a paper start needs none."""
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
        configuration={"v3_run_spec": RUN_SPEC},
    )
    fake = FakeClickHouse({"approval": _run_row("approval", content_hash)})
    return SimpleNamespace(user=user, tenant=tenant, api=api, document=document, hash=content_hash, fake=fake)


def _ask(setup, user=None, **kwargs):
    with patch("apps.sigmarail_bridge.promotion_gate._backtest_report", return_value={"metrics": {}}):
        return request_deployment_action(setup.tenant, user or setup.user, client_factory=lambda: setup.fake,
                                         **kwargs)


def _start_new(setup, starting_cash="100000", account_type="margin", ir_id="leaders", approval_run_id="approval",
               **kwargs):
    return _ask(setup, action="start", ir_id=ir_id, approval_run_id=approval_run_id, starting_cash=starting_cash,
                account_type=account_type, **kwargs)


def _start_another(setup, ir_id):
    """Start a new deployment of a strategy of its own, saved with its approval run when first named."""
    run_id = f"{ir_id}-approval"
    if not WorkspaceStrategyReference.objects.filter(ir_id=ir_id).exists():
        created = setup.api.post("/api/backtests/specs", {"ir_id": ir_id, "title": ir_id, "spec": setup.document},
                                 format="json")
        assert created.status_code == 201, created.json()
        content_hash = created.json()["ir_content_hash"]
        WorkspaceBacktestReference.objects.create(
            tenant=setup.tenant, created_by=setup.user, ir_id=ir_id, job_id=run_id, run_id=run_id,
            strategy_content_hash=content_hash, strategy_snapshot=setup.document, status="done",
            configuration={"v3_run_spec": RUN_SPEC})
        setup.fake.runs[run_id] = _run_row(run_id, content_hash, ir_id)
    return _start_new(setup, ir_id=ir_id, approval_run_id=run_id)


def _row(deployment_id):
    return WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)


def _record(deployment_id, **fields):
    """A state another service or an earlier request left on the record."""
    WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(**fields)


def test_a_start_registers_the_approval_runs_document_and_records_the_request(setup):
    result = _start_new(setup)
    assert result["ok"], result
    deployment = result["deployment"]
    assert (deployment["requested_action"], deployment["status"]) == ("start", "registered")
    assert deployment["runner_status"] is None and deployment["container_name"] is None
    assert (deployment["starting_cash"], deployment["account_type"]) == (100000.0, "margin")
    row = _row(deployment["deployment_id"])
    assert row.strategy_snapshot == setup.document and row.strategy_content_hash == setup.hash
    assert row.approval_run_id == "approval"
    assert result["promotion_gate"]["ok"] and setup.fake.closed
    assert setup.fake.inserts == []  # version 3 never writes ClickHouse live_deployments


#: Thursday evening in New York, already Friday in UTC: the next New York weekday is Friday.
THURSDAY_EVENING = datetime(2026, 12, 18, 2, 0, tzinfo=datetime_timezone.utc)


def test_a_first_start_records_what_it_started_with_and_a_restart_rewrites_nothing(setup, monkeypatch):
    """ADR 0150 rule 10. The approval run's own cash and account type are not the deployment's."""
    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", "a" * 40)
    monkeypatch.setenv("LEAN_IMAGE", "lean@sha256:first")
    with patch("django.utils.timezone.now", return_value=THURSDAY_EVENING):
        deployment_id = _start_new(setup, starting_cash="1500.50", account_type="Margin")["deployment"][
            "deployment_id"]
    started_with = {
        "starting_cash": 1500.5, "account_type": "margin", "start_session": "2026-12-18", "benchmark": "SPY",
        "costs": {"slippage_bps": 5}, "code_revision": "a" * 40, "lean_image": "lean@sha256:first",
    }
    assert _row(deployment_id).configuration == started_with
    assert _row(deployment_id).strategy_content_hash == setup.hash

    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", "b" * 40)
    monkeypatch.setenv("LEAN_IMAGE", "lean@sha256:second")
    WorkspaceBacktestReference.objects.filter(run_id="approval").update(configuration={})
    assert _ask(setup, action="stop", deployment_id=deployment_id)["ok"]
    assert _ask(setup, action="start", deployment_id=deployment_id)["ok"]
    assert _row(deployment_id).configuration == started_with


def test_a_start_value_nobody_recorded_is_null(setup, monkeypatch):
    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", "unknown")
    monkeypatch.delenv("LEAN_IMAGE", raising=False)
    WorkspaceBacktestReference.objects.filter(run_id="approval").update(configuration={})
    config = _row(_start_new(setup)["deployment"]["deployment_id"]).configuration
    assert {key: config[key] for key in ("benchmark", "costs", "code_revision", "lean_image")} == {
        "benchmark": None, "costs": None, "code_revision": None, "lean_image": None}


@pytest.mark.parametrize(("starting_cash", "account_type", "code"), [
    (None, "cash", "cash_missing"),
    ("", "cash", "cash_missing"),
    ("  ", None, "cash_missing"),
    ("0", "cash", "cash_not_positive"),
    ("-5", "cash", "cash_not_positive"),
    ("lots", None, "cash_not_positive"),
    ("NaN", "cash", "cash_not_positive"),
    ("Infinity", "cash", "cash_not_positive"),
    ("1e999", "cash", "cash_not_positive"),
    ("1_000", "cash", "cash_not_positive"),
    ("100,000", "cash", "cash_not_positive"),
    ("100000", None, "account_type_missing"),
    ("100000", " ", "account_type_missing"),
    ("100000", "portfolio_margin", "account_type_not_supported"),
])
def test_a_start_without_a_usable_cash_amount_and_account_type_is_refused(setup, starting_cash, account_type, code):
    """ADR 0150 rule 2: neither has a default, and the first missing or unusable one is named."""
    refused = _start_new(setup, starting_cash=starting_cash, account_type=account_type)
    assert (refused["ok"], refused["code"], refused["message"]) == (False, code, REFUSAL_WORDS[code])
    assert not WorkspaceDeploymentReference.objects.exists()


def test_the_account_refusals_are_the_agreed_sentences():
    """#1576's agreed words."""
    assert {code: REFUSAL_WORDS[code] for code in (
        "cash_missing", "cash_not_positive", "account_type_missing", "account_type_not_supported", "account_mismatch",
        "missing_fields")} == {
        "cash_missing": "The deployment wasn't started because it has no starting cash. Enter an amount in US "
                        "dollars, then start it again.",
        "cash_not_positive": "The deployment wasn't started because its starting cash isn't a number above zero. "
                             "Enter an amount above zero in US dollars, then start it again.",
        "account_type_missing": "The deployment wasn't started because it has no account type. Choose Cash or "
                                "Margin, then start it again.",
        "account_type_not_supported": "The deployment wasn't started because paper trading can't run that account "
                                      "type. Choose Cash or Margin, then start it again.",
        "account_mismatch": "This deployment already has its starting cash and account type, and they can't be "
                            "changed. To use others, deploy the strategy again.",
        "missing_fields": "Choose a finished backtest first.",
    }


@pytest.mark.parametrize(("stated", "code"), [
    ({}, None),
    ({"starting_cash": "100000.00", "account_type": "MARGIN"}, None),
    ({"starting_cash": "", "account_type": ""}, None),
    ({"starting_cash": "50000"}, "account_mismatch"),
    ({"account_type": "cash"}, "account_mismatch"),
    ({"starting_cash": "lots"}, "account_mismatch"),
])
def test_a_restart_keeps_the_recorded_account(setup, stated, code):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    before = _row(deployment_id).configuration
    restarted = _ask(setup, action="start", deployment_id=deployment_id, **stated)
    assert restarted.get("code") == code
    assert _row(deployment_id).configuration == before


def test_a_refused_gate_records_nothing(setup):
    setup.fake.runs["approval"] = _run_row("approval", "f" * 64)
    result = _start_new(setup)
    assert (result["ok"], result["code"]) == (False, "run_snapshot_mismatch")
    assert not WorkspaceDeploymentReference.objects.exists()


def test_a_start_needs_the_strategy_and_a_run_of_it(setup):
    account = {"starting_cash": "100000", "account_type": "cash"}
    assert _ask(setup, action="start", ir_id="leaders", **account)["code"] == "missing_fields"
    assert _ask(setup, action="start", approval_run_id="approval", **account)["code"] == "missing_fields"
    assert _ask(setup, action="start", ir_id="leaders", approval_run_id="nope", **account)["code"] == "not_found"
    assert not WorkspaceDeploymentReference.objects.exists()


def test_stop_and_restart_record_the_request_and_restart_rechecks_the_gate(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    stopped = _ask(setup, action="stop", deployment_id=deployment_id)
    assert stopped["ok"] and stopped["deployment"]["requested_action"] == "stop"
    setup.fake.runs["approval"] = _run_row("approval", "f" * 64)
    refused = _ask(setup, action="start", deployment_id=deployment_id)
    assert refused["code"] == "run_snapshot_mismatch"
    assert _row(deployment_id).requested_action == "stop"
    setup.fake.runs["approval"] = _run_row("approval", setup.hash)
    restarted = _ask(setup, action="start", deployment_id=deployment_id)
    assert restarted["deployment"]["requested_action"] == "start"


def test_at_most_two_deployments_hold_a_slot_and_a_stop_or_an_ended_runner_frees_one(setup):
    """Slots are the only limit: with no broker account to share, two run at once (ADR 0150)."""
    assert not WorkspaceBrokerAccountReference.objects.exists()
    assert MAX_RUNNING == 2
    first, second = (_start_another(setup, ir_id)["deployment"]["deployment_id"] for ir_id in ("one", "two"))
    assert _start_another(setup, "three")["code"] == "deployment_limit"
    assert WorkspaceDeploymentReference.objects.count() == MAX_RUNNING
    # A repeated start of a deployment that holds a slot needs no second slot.
    assert _ask(setup, action="start", deployment_id=first)["ok"]
    # A runner that reports the deployment failed frees its slot.
    _record(first, runner_status="failed")
    assert _start_another(setup, "three")["ok"]
    assert _start_another(setup, "four")["code"] == "deployment_limit"
    # So does a stop request, which always succeeds.
    assert _ask(setup, action="stop", deployment_id=second)["deployment"]["requested_action"] == "stop"
    assert _start_another(setup, "four")["ok"]


def test_one_stop_and_sell_takes_no_slot_from_a_start_and_a_second_one_does(setup):
    """#1582: a sale's engine runs until the sale ends. One runs above the limit of two, so with
    one sale waiting two starts are still taken; a second waiting sale takes a start's place."""
    selling = [_start_another(setup, ir_id)["deployment"]["deployment_id"] for ir_id in ("one", "two")]
    assert _ask(setup, action="stop_and_liquidate", deployment_id=selling[0])["ok"]
    assert not holds_slot(_row(selling[0]))
    assert _start_another(setup, "three")["ok"]  # one sale and two starts: three engines at most
    assert _start_another(setup, "four")["code"] == "deployment_limit"

    assert _ask(setup, action="stop_and_liquidate", deployment_id=selling[1])["ok"]  # never refused for a slot
    assert _start_another(setup, "four")["code"] == "deployment_limit"  # two sales and one start: three engines
    _record(selling[0], runner_status="liquidated")
    assert _start_another(setup, "four")["ok"]  # the first sale ended: one sale and two starts


def test_a_waiting_sale_of_a_deployment_started_with_a_broker_account_takes_a_starts_place_too(setup):
    """#1665: the runner starts an engine for it as for any other, so it counts the same."""
    selling = [_start_another(setup, ir_id)["deployment"]["deployment_id"] for ir_id in ("one", "two")]
    for deployment_id in selling:
        row = _row(deployment_id)
        _record(deployment_id, configuration={**row.configuration, "account_profile_id": "paper-1"})
        assert _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)["ok"]

    assert _start_another(setup, "three")["ok"]
    assert _start_another(setup, "four")["code"] == "deployment_limit"  # two sales and one start: three engines


def test_a_retried_start_of_a_strategy_that_holds_a_slot_is_refused(setup):
    """#1576: a start whose answer was lost can be retried and would fill both slots."""
    first = _start_new(setup)["deployment"]["deployment_id"]

    retried = _start_new(setup)

    assert (retried["ok"], retried["code"], retried["message"]) == (
        False, "strategy_already_deployed",
        "This strategy already has a paper deployment running or starting. Stop that one before you start another.")
    assert list(WorkspaceDeploymentReference.objects.values_list("deployment_id", flat=True)) == [first]
    # A different strategy still starts, and the full host doesn't hide the reason of a retry.
    assert _start_another(setup, "other")["ok"]
    assert _start_new(setup)["code"] == "strategy_already_deployed"
    # The deployment itself starts again by its own id, and takes no second row.
    assert _ask(setup, action="start", deployment_id=first)["ok"]
    assert WorkspaceDeploymentReference.objects.count() == 2


@pytest.mark.parametrize("freed", [{"requested_action": "stop"}, {"runner_status": "stopped"},
                                   {"runner_status": "failed"}])
def test_a_strategy_starts_again_once_its_deployment_holds_no_slot(setup, freed):
    first = _start_new(setup)["deployment"]["deployment_id"]
    _record(first, runner_status="running")
    assert _start_new(setup)["code"] == "strategy_already_deployed"
    _record(first, **freed)

    again = _start_new(setup)

    assert again["ok"], again
    assert again["deployment"]["deployment_id"] != first
    assert WorkspaceDeploymentReference.objects.count() == 2


def test_another_workspaces_deployment_doesnt_refuse_a_start(setup, tenant_factory, user):
    WorkspaceDeploymentReference.objects.create(
        tenant=tenant_factory(), created_by=user, deployment_id="theirs", ir_id="leaders", requested_action="start")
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
    assert _start_new(setup, user=other)["code"] == "not_found"
    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(is_shared=True)
    assert _start_new(setup, user=other)["ok"]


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
    _record(deployment_id, requested_action="stop_and_liquidate")
    result = _ask(setup, action="stop", deployment_id=deployment_id)
    assert result["ok"] and result["deployment"]["requested_action"] == "stop_and_liquidate"


def test_a_start_reopens_an_ended_deployment_and_holds_a_slot_again(setup):
    """#896 review point 1: the runner lists only rows that haven't ended, so a start of a
    stopped or failed deployment clears its runner status, as a new deployment's is."""
    first = _start_new(setup)["deployment"]["deployment_id"]
    WorkspaceDeploymentReference.objects.filter(deployment_id=first).update(
        requested_action="stop", runner_status="stopped", heartbeat_at=timezone.now())
    second, _third = (_start_another(setup, ir_id)["deployment"]["deployment_id"] for ir_id in ("two", "three"))
    assert _ask(setup, action="start", deployment_id=first)["code"] == "deployment_limit"  # it counts
    WorkspaceDeploymentReference.objects.filter(deployment_id=second).update(runner_status="failed")

    reopened = _ask(setup, action="start", deployment_id=first)

    assert reopened["ok"], reopened
    row = WorkspaceDeploymentReference.objects.get(deployment_id=first)
    assert (row.requested_action, row.runner_status, row.heartbeat_at) == ("start", "", None)
    assert holds_slot(row) and _start_another(setup, "four")["code"] == "deployment_limit"


@pytest.mark.parametrize(("runner_status", "recorded"), [
    ("", ""), ("running", "running"), ("stopped", "stopped"), ("failed", "failed"), ("partially_liquidated", "")])
def test_a_stop_and_sell_of_a_simulated_account_is_recorded_for_the_runner(setup, runner_status, recorded):
    """#1582: the engine sells inside its own account, so the request is taken. A sale that ended
    without selling everything is tried again: its status is cleared for the runner."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _record(deployment_id, runner_status=runner_status)

    asked = _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)

    assert (asked["ok"], asked["deployment"]["requested_action"]) == (True, "stop_and_liquidate")
    assert (_row(deployment_id).requested_action, _row(deployment_id).runner_status) == (
        "stop_and_liquidate", recorded)
    assert _ask(setup, action="stop", deployment_id=deployment_id)["ok"]  # a plain stop always is


def test_a_sale_the_runner_reported_done_is_refused(setup):
    """#909 finding 5: asking again for a finished sale did nothing and said ok."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _record(deployment_id, requested_action="stop_and_liquidate", runner_status="liquidated")

    refused = _ask(setup, action="stop_and_liquidate", deployment_id=deployment_id)

    assert refused["code"] == "already_sold" and refused["message"] == REFUSAL_WORDS["already_sold"]


def test_a_start_cancels_a_pending_sale_only_when_asked_to(setup):
    """#909 finding 3: a start replaces a pending stop-and-sell, so it must say so."""
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _record(deployment_id, requested_action="stop_and_liquidate", runner_status="failed")

    refused = _ask(setup, action="start", deployment_id=deployment_id)
    assert refused["code"] == "sale_pending" and refused["message"] == REFUSAL_WORDS["sale_pending"]
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).requested_action == (
        "stop_and_liquidate")

    started = _ask(setup, action="start", deployment_id=deployment_id, cancel_pending_sale=True)
    assert started["ok"] and started["cancelled_sale"] is True
    row = WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id)
    assert (row.requested_action, row.runner_status) == ("start", "")


@pytest.mark.parametrize("ended_sale", ["partially_liquidated", "liquidation_failed", "liquidation_unknown"])
def test_a_start_after_a_partial_or_given_up_sale_cancels_nothing_pending(setup, ended_sale):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _record(deployment_id, requested_action="stop_and_liquidate", runner_status=ended_sale)

    started = _ask(setup, action="start", deployment_id=deployment_id)

    assert started["ok"] and started["cancelled_sale"] is False
    assert WorkspaceDeploymentReference.objects.get(deployment_id=deployment_id).runner_status == ""


def test_a_start_after_a_finished_sale_cancels_nothing(setup):
    deployment_id = _start_new(setup)["deployment"]["deployment_id"]
    _record(deployment_id, requested_action="stop_and_liquidate", runner_status="liquidated")

    started = _ask(setup, action="start", deployment_id=deployment_id)

    assert started["ok"] and started["cancelled_sale"] is False


def test_a_deployment_registered_without_an_account_takes_one_at_its_first_start(setup):
    """``POST live/deployments`` registers; the first start completes what it started with."""
    WorkspaceDeploymentReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, deployment_id="registered", ir_id="leaders",
        approval_run_id="approval", strategy_snapshot=setup.document, strategy_content_hash=setup.hash,
        status="registered", configuration={"note": "kept"})
    assert _ask(setup, action="start", deployment_id="registered")["code"] == "cash_missing"
    assert _ask(setup, action="start", deployment_id="registered", starting_cash="5")["code"] == "account_type_missing"
    with patch("django.utils.timezone.now", return_value=THURSDAY_EVENING):
        started = _ask(setup, action="start", deployment_id="registered", starting_cash="5000", account_type="cash")
    assert started["ok"], started
    config = _row("registered").configuration
    assert {key: config[key] for key in ("note", "starting_cash", "account_type", "start_session", "benchmark")} == {
        "note": "kept", "starting_cash": 5000.0, "account_type": "cash", "start_session": "2026-12-18",
        "benchmark": "SPY"}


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


START = """
  mutation Start($tenantId: ID!, $cash: String, $type: String) {
    sigmarailRequestDeployment(tenantId: $tenantId, action: "start", irId: "leaders", approvalRunId: "approval",
                               startingCash: $cash, accountType: $type)
  }
"""

READ = """
  query Read($tenantId: ID!, $id: String!) { sigmarailLiveDeployment(tenantId: $tenantId, deploymentId: $id) }
"""


def test_graphql_starts_with_a_stated_account_and_serves_what_it_started_with(setup, monkeypatch):
    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", "a" * 40)
    monkeypatch.setenv("LEAN_IMAGE", "lean@sha256:first")
    tenant_id = to_global_id("TenantType", setup.tenant.id)

    def ask(query, **variables):
        body = setup.api.post("/api/graphql/", {"query": query, "variables": {"tenantId": tenant_id, **variables}},
                              format="json").json()
        assert not body.get("errors"), body
        return next(iter(body["data"].values()))

    with (patch("apps.sigmarail_bridge.promotion_gate._backtest_report", return_value={"metrics": {}}),
          patch("apps.sigmarail_bridge.promotion_gate._clickhouse_client", return_value=setup.fake),
          patch("apps.sigmarail_bridge.graphql._clickhouse_client", side_effect=ConnectionError("synthetic")),
          patch("django.utils.timezone.now", return_value=THURSDAY_EVENING)):
        refused = ask(START, type="cash")
        assert refused["message"] == REFUSAL_WORDS["cash_missing"]
        started = ask(START, cash="250000", type="cash")
        served = ask(READ, id=started["deployment"]["deployment_id"])

    assert (served["starting_cash"], served["account_type"], served["can_sell"]) == (250000.0, "cash", True)
    assert served["strategy_content_hash"] == setup.hash
    assert served["configuration"] == {
        "starting_cash": 250000.0, "account_type": "cash", "start_session": "2026-12-18", "benchmark": "SPY",
        "costs": {"slippage_bps": 5}, "code_revision": "a" * 40, "lean_image": "lean@sha256:first"}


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
