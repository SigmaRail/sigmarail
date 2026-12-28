"""The version 3 promotion gate and paper deployment (#616; ADR 0026, strategy-editing.md section 4.4).

A version 3 strategy lives in PostgreSQL, so the bridge answers the gate itself: the approval
run must be done and the hash the runner recorded in ``strategy_runs`` must match the copy
stored with the run. The strategy's current revision is not compared. Synthetic data only;
ClickHouse is a fake.
"""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge import strategy_store
from apps.sigmarail_bridge.promotion_records import PromotionRecord
from apps.sigmarail_bridge.models import (
    WorkspaceBacktestReference,
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)

from .v3_examples import at_the_open, example

pytestmark = pytest.mark.django_db

LEADERS = "liquid-rs-leaders"
#: A run that passes ADR 0037 rule 3 (amended 2026-12-11): Risk-signed evidence, no standing rejection,
#: the Validator's accept (or the owner's override of its rejection) on the version, costs stated.
PROMOTED = PromotionRecord(evidence_status="evidence", sign_off_id="sign-off-1", sign_off_withdrawn=False,
                           rejection_stands=False, validator_accepted=True, costs_stated=True)
GATE = "/api/live/promotion-gate?ir_id=leaders&approval_backtest_run_id=approval"


class FakeClickHouse:
    """``strategy_runs`` rows keyed by run ID; records inserts and closes."""

    def __init__(self, runs: dict[str, dict]):
        self.runs = runs
        self.queries: list[str] = []
        self.inserts: list[tuple[str, list, list]] = []
        self.closed = False

    def query(self, sql, parameters=None):
        self.queries.append(sql)
        assert "strategy_algorithm_specs" not in sql
        row = self.runs.get((parameters or {}).get("run_id"))
        if "FROM strategy_runs" in sql and row is not None:
            return SimpleNamespace(column_names=list(row), result_rows=[tuple(row.values())])
        return SimpleNamespace(column_names=[], result_rows=[])

    def insert(self, table, rows, column_names):
        self.inserts.append((table, rows, column_names))

    def close(self):
        self.closed = True


def _run_row(run_id: str, content_hash: str, ir_id: str = "leaders") -> dict:
    return {
        "run_id": run_id, "ir_id": ir_id, "ir_content_hash": content_hash,
        "total_return": 0.12, "annual_return": 0.1, "sharpe_ratio": 1.4, "max_drawdown": -0.08,
        "period_start": date(2025, 1, 2), "period_end": date(2025, 12, 31),
        "run_timestamp": datetime(2026, 1, 2, 3, 4, 5),
    }


def _with_record(record):
    return patch("apps.sigmarail_bridge.promotion_records.load", return_value=record)


@pytest.fixture
def promoted():
    """The 0036/0037 stores (#904) say the approval run may be promoted."""
    with _with_record(PROMOTED):
        yield


@pytest.fixture
def client(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    api = APIClient()
    api.force_authenticate(user=user)
    api.defaults["HTTP_X_TENANT_ID"] = to_global_id("TenantType", tenant.id)
    return api


@pytest.fixture
def saved(client):
    """A saved version 3 strategy and a finished approval run on its first revision."""
    document = at_the_open(example(LEADERS))  # live runs Trade at the open only (ADR 0096 rule 7)
    created = client.post("/api/backtests/specs", {"ir_id": "leaders", "title": "Leaders", "spec": document},
                          format="json")
    assert created.status_code == 201, created.json()
    first_hash = created.json()["ir_content_hash"]
    strategy = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    assert strategy_store.is_v3_reference(strategy)
    WorkspaceBacktestReference.objects.create(
        tenant=strategy.tenant, created_by=strategy.owner_user, ir_id="leaders", job_id="approval",
        run_id="approval", strategy_content_hash=first_hash, strategy_snapshot=document, status="done",
    )
    return SimpleNamespace(document=document, first_hash=first_hash)


def _edit(client, saved):
    edited = client.post("/api/backtests/specs/leaders/edit", {
        "expected_hash": saved.first_hash,
        "operations": [{"op": "set_rule", "slot": "alpha", "rule": "a1", "field": "label", "value": "changed"}],
    }, format="json")
    assert edited.status_code == 200, edited.json()
    current = WorkspaceStrategyReference.objects.get(ir_id="leaders").content_hash
    assert current != saved.first_hash


def _patched(fake):
    return (
        patch("apps.sigmarail_bridge.promotion_gate._clickhouse_client", return_value=fake),
        patch("apps.sigmarail_bridge.promotion_gate._backtest_report",
              return_value={"metrics": {"sharpe_ratio": 1.4}, "highlights": ["synthetic"]}),
        patch("apps.sigmarail_bridge.views.dispatch_api_request"),
    )


def _get_gate(client, fake):
    ch, report, upstream = _patched(fake)
    with ch, report, upstream as studio:
        response = client.get(GATE)
    studio.assert_not_called()
    assert fake.closed
    return response


# --- GET live/promotion-gate -----------------------------------------------------------------

def test_a_run_on_the_current_revision_passes(client, saved, promoted):
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    response = _get_gate(client, fake)
    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["ok"] is True
    assert body["run_id"] == "approval" and body["ir_id"] == "leaders"
    assert body["ir_content_hash"] == saved.first_hash
    assert body["metrics"] == {"sharpe_ratio": 1.4} and body["highlights"] == ["synthetic"]
    assert body["run_summary"]["period_start"] == "2025-01-02"
    assert body["warnings"] == []


def test_a_run_on_an_older_revision_passes(client, saved, promoted):
    _edit(client, saved)
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    response = _get_gate(client, fake)
    assert response.status_code == 200, response.json()
    assert response.json()["ok"] is True
    assert response.json()["ir_content_hash"] == saved.first_hash


def test_a_run_whose_recorded_hash_differs_from_its_stored_copy_is_refused(client, saved):
    fake = FakeClickHouse({"approval": _run_row("approval", "f" * 64)})
    response = _get_gate(client, fake)
    assert response.status_code == 400
    assert response.json()["ok"] is False and response.json()["code"] == "run_snapshot_mismatch"


def test_a_run_without_a_recorded_hash_is_refused(client, saved):
    fake = FakeClickHouse({"approval": _run_row("approval", "")})
    response = _get_gate(client, fake)
    assert response.status_code == 400 and response.json()["code"] == "run_strategy_hash_missing"


def test_an_unfinished_job_is_refused_before_clickhouse(client, saved):
    WorkspaceBacktestReference.objects.filter(job_id="approval").update(status="running")
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    response = _get_gate(client, fake)
    assert response.status_code == 409
    assert response.json()["code"] == "job_not_done" and response.json()["job_status"] == "running"
    assert fake.queries == []


def test_a_run_without_a_stored_copy_is_refused_like_a_deployment(client, saved):
    WorkspaceBacktestReference.objects.filter(job_id="approval").update(strategy_snapshot=None)
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    response = _get_gate(client, fake)
    assert response.status_code == 409 and response.json()["code"] == "approval_run_without_snapshot"
    assert fake.queries == []


def test_a_run_missing_from_strategy_runs_is_not_found(client, saved):
    response = _get_gate(client, FakeClickHouse({}))
    assert response.status_code == 404 and response.json()["code"] == "not_found"


def test_a_schema_2_strategy_still_uses_studios_gate(client, user, tenant):
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, created_by=user, owner_user=user, ir_id="legacy",
        spec={"SchemaVersion": 2}, content_hash="c" * 64, synced=True,
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="legacy", job_id="legacy-run", run_id="legacy-run",
        strategy_content_hash="c" * 64, strategy_snapshot={"SchemaVersion": 2}, status="done",
    )
    studio_response = httpx.Response(
        200, request=httpx.Request("GET", "http://studio-api.internal:8001/api/live/promotion-gate"),
        json={"ok": True, "run_id": "legacy-run", "ir_id": "legacy"},
    )
    with (
        patch("apps.sigmarail_bridge.promotion_gate._clickhouse_client") as bridge_clickhouse,
        patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=studio_response) as studio,
    ):
        response = client.get("/api/live/promotion-gate?ir_id=legacy&approval_backtest_run_id=legacy-run")
    assert response.status_code == 200 and response.json()["ok"] is True
    studio.assert_called_once()
    bridge_clickhouse.assert_not_called()


# --- POST live/deployments -------------------------------------------------------------------

ACCOUNT = {"starting_cash": "100000", "account_type": "cash"}


def _deploy(client, fake, account=ACCOUNT):
    ch, report, upstream = _patched(fake)
    with ch, report, upstream as studio:
        response = client.post("/api/live/deployments",
                               {"ir_id": "leaders", "approval_backtest_run_id": "approval", **account},
                               format="json")
    studio.assert_not_called()
    return response


@pytest.mark.parametrize(("account", "code"), [
    ({"account_type": "cash"}, "cash_missing"),
    ({"starting_cash": 0, "account_type": "cash"}, "cash_not_positive"),
    ({"starting_cash": True, "account_type": "cash"}, "cash_not_positive"),
    ({"starting_cash": 100000}, "account_type_missing"),
    ({"starting_cash": 100000, "account_type": "ira"}, "account_type_not_supported"),
    ({"account_profile_id": "paper-1"}, "cash_missing"),
])
def test_registering_without_a_usable_account_is_refused(client, saved, promoted, account, code):
    """The same rules as the start mutation (ADR 0150 rule 2)."""
    from apps.sigmarail_bridge.deployments import REFUSAL_WORDS

    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    response = _deploy(client, fake, account)
    assert response.status_code == 400
    assert (response.json()["code"], response.json()["message"]) == (code, REFUSAL_WORDS[code])
    assert not WorkspaceDeploymentReference.objects.exists()


def test_registering_records_the_stated_account_and_nothing_else_of_the_start(client, saved, promoted):
    """Only the start itself writes its session, code and image; a caller can't."""
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    response = _deploy(client, fake, {"starting_cash": 2500, "account_type": "Margin", "start_session": "2020-01-02",
                                      "lean_image": "mine", "account_profile_id": "paper-1"})
    assert response.status_code == 201, response.json()
    config = WorkspaceDeploymentReference.objects.get().configuration
    assert (config["starting_cash"], config["account_type"]) == (2500.0, "margin")
    assert not {"start_session", "lean_image", "account_profile_id"} & set(config)


def test_a_run_on_an_older_revision_deploys_its_own_stored_copy(client, saved, promoted):
    _edit(client, saved)
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})

    response = _deploy(client, fake)

    assert response.status_code == 201, response.json()
    assert fake.closed
    body = response.json()
    assert body["ir_id"] == "leaders" and body["approval_backtest_run_id"] == "approval"
    assert body["promotion_gate"]["ok"] is True
    assert body["promotion_gate"]["ir_content_hash"] == saved.first_hash
    assert body["is_shared"] is False
    deployment = WorkspaceDeploymentReference.objects.get(deployment_id=body["deployment_id"])
    assert deployment.strategy_snapshot == saved.document
    assert deployment.strategy_content_hash == saved.first_hash
    # ADR 0100 rule 1: PostgreSQL is the record; nothing is written to ClickHouse, and
    # registering starts nothing (a start is a request the paper runner acts on).
    assert deployment.status == "registered" and body["status"] == "registered"
    assert deployment.requested_action == ""
    assert fake.inserts == []
    assert not any("strategy_algorithm_specs" in sql for sql in fake.queries)


def test_a_refused_gate_registers_no_deployment(client, saved):
    fake = FakeClickHouse({"approval": _run_row("approval", "f" * 64)})
    response = _deploy(client, fake)
    assert response.status_code == 400 and fake.closed
    assert response.json()["code"] == "run_snapshot_mismatch"
    assert fake.inserts == []
    assert not WorkspaceDeploymentReference.objects.exists()


def test_a_warehouse_failure_registers_no_deployment(client, saved):
    fake = FakeClickHouse({})

    def outage(*args, **kwargs):
        raise ConnectionError("synthetic outage")

    fake.query = outage
    response = _deploy(client, fake)
    assert response.status_code == 502 and fake.closed
    assert fake.inserts == []
    assert not WorkspaceDeploymentReference.objects.exists()


def test_a_strategy_that_trades_at_the_close_is_refused_live(client, saved):
    """ADR 0096 rule 7: live at the close isn't built, so the gate refuses before registering."""
    run = WorkspaceBacktestReference.objects.get(run_id="approval")
    run.strategy_snapshot = {**run.strategy_snapshot, "schedule": {"decide": "at_close"}}
    run.save()
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    response = _deploy(client, fake)
    assert response.status_code == 400
    assert response.json()["code"] == "live_schedule_not_built"
    assert fake.inserts == []
    assert not WorkspaceDeploymentReference.objects.exists()


# --- fail closed: ADR 0037 rule 3, ADR 0036, ADR 0065 rule 8 (#883) ---------------------------

def test_a_finished_run_at_the_open_with_no_accept_is_refused(client, saved):
    """The #816 control run: done, at the open, hashes matching, but never reviewed by the
    Validator (#904 reads the real stores). The gate refuses it, on GET and on deploy alike, and
    registers nothing."""
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})

    response = _get_gate(client, fake)
    assert response.status_code == 403 and response.json()["ok"] is False
    assert response.json()["code"] == "validator_accept_missing"

    from apps.sigmarail_bridge.deployments import REFUSAL_WORDS

    assert response.json()["message"] == REFUSAL_WORDS["validator_accept_missing"]  # GraphQL's sentence

    deployed = _deploy(client, FakeClickHouse({"approval": _run_row("approval", saved.first_hash)}))
    assert deployed.status_code == 403 and deployed.json()["code"] == "validator_accept_missing"
    assert deployed.json()["message"] == REFUSAL_WORDS["validator_accept_missing"]
    assert not WorkspaceDeploymentReference.objects.exists()


@pytest.mark.parametrize(("change", "code"), [
    ({"rejection_stands": True}, "validator_rejected"),
    ({"rejection_stands": True, "validator_accepted": False}, "validator_rejected"),
    ({"validator_accepted": False}, "validator_accept_missing"),
    ({"costs_stated": False}, "costs_not_stated"),
])
def test_each_missing_approval_is_its_own_refusal(client, saved, change, code):
    from dataclasses import replace

    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    with _with_record(replace(PROMOTED, **change)):
        response = _get_gate(client, fake)
    assert response.status_code == 403 and response.json()["code"] == code


@pytest.mark.parametrize(("change", "code"), [
    ({"evidence_status": "exploratory", "sign_off_id": None}, "risk_sign_off_missing"),
    ({"evidence_status": "exploratory", "sign_off_id": None, "version_signed_off": True}, "risk_sign_off_missing"),
    ({"sign_off_withdrawn": True}, "risk_sign_off_withdrawn"),
])
def test_a_live_start_still_fails_without_the_risk_sign_off_and_paper_passes(client, saved, change, code):
    """ADR 0149 rules 1 and 2, on the whole gate: one run, both modes."""
    from dataclasses import replace

    from apps.sigmarail_bridge.promotion_gate import check_v3_promotion_gate

    strategy = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    run = WorkspaceBacktestReference.objects.get(run_id="approval")
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    with _with_record(replace(PROMOTED, **change)):
        live = check_v3_promotion_gate(fake, strategy=strategy, run=run, mode="live")
        paper = _get_gate(client, fake).json()
    assert (live["ok"], live["code"], live["checks"][0]["area"]) == (False, code, "risk")
    assert paper["ok"] is True and [c["area"] for c in paper["checks"]] == ["validator", "costs"]


def test_a_live_start_with_every_approval_passes_the_gate(saved):
    from apps.sigmarail_bridge.promotion_gate import check_v3_promotion_gate

    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    with _with_record(PROMOTED), patch("apps.sigmarail_bridge.promotion_gate._backtest_report", return_value={}):
        live = check_v3_promotion_gate(
            fake, strategy=WorkspaceStrategyReference.objects.get(ir_id="leaders"),
            run=WorkspaceBacktestReference.objects.get(run_id="approval"), mode="live")
    assert live["ok"] is True and [c["area"] for c in live["checks"]] == ["risk", "validator", "costs"]


def test_an_accept_or_an_overridden_rejection_passes(client, saved):
    """Owner, 2026-12-11: paper needs the Validator's accept, or an owner override of its rejection
    (0037 rule 4); load() reads either as validator_accepted."""
    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    with _with_record(PROMOTED):
        assert _get_gate(client, fake).json()["ok"] is True


def test_the_timelines_paper_availability_matches_the_gates_decide_values():
    """ADR 0101: the timeline says paper runs a decide value exactly when the gate lets it deploy
    (0096 rule 7, 0098 rule 8), so the text changes in the change that lifts the refusal."""
    from sigmarail_spec.decision_timeline import decision_timeline
    from sigmarail_spec.document import DECIDE_VALUES

    from apps.sigmarail_bridge.promotion_gate import LIVE_DECIDE

    for decide in DECIDE_VALUES:
        assert decision_timeline(decide)["paper"]["available"] is (decide in LIVE_DECIDE), decide


# --- every approval check, served (ADR 0103 rules 3-5) -----------------------------------------

def test_the_gate_serves_every_approval_area_once_the_run_integrity_checks_pass(client, saved):
    from dataclasses import replace

    fake = FakeClickHouse({"approval": _run_row("approval", saved.first_hash)})
    with _with_record(PROMOTED):
        passed = _get_gate(client, fake).json()
    assert [(c["area"], c["passed"], c["code"], c["next"]) for c in passed["checks"]] == [
        ("validator", True, None, None), ("costs", True, None, None)]

    refused_record = replace(PROMOTED, validator_accepted=False, costs_stated=False)
    with _with_record(refused_record):
        response = _get_gate(client, FakeClickHouse({"approval": _run_row("approval", saved.first_hash)}))
    body = response.json()
    assert response.status_code == 403 and body["code"] == "validator_accept_missing"  # the first failure
    assert [c["code"] for c in body["checks"]] == ["validator_accept_missing", "costs_not_stated"]
    assert all(c["message"] for c in body["checks"]) and body["checks"][1]["next"]

    with _with_record(refused_record):
        deployed = _deploy(client, FakeClickHouse({"approval": _run_row("approval", saved.first_hash)}))
    assert deployed.status_code == 403 and deployed.json()["checks"] == body["checks"]


def test_a_run_integrity_refusal_serves_no_checks(client, saved, promoted):
    WorkspaceBacktestReference.objects.filter(run_id="approval").update(status="running")
    response = _get_gate(client, FakeClickHouse({"approval": _run_row("approval", saved.first_hash)}))
    assert response.json()["code"] == "job_not_done" and response.json()["checks"] == []


def test_a_live_start_on_a_run_made_before_the_versions_sign_off_says_so(saved):
    """ADR 0103 rule 4: the code stays risk_sign_off_missing; its sentence names the case."""
    from dataclasses import replace

    from apps.sigmarail_bridge.deployments import RUN_BEFORE_SIGN_OFF
    from apps.sigmarail_bridge.promotion_gate import check_v3_promotion_gate

    before = replace(PROMOTED, evidence_status="exploratory", sign_off_id=None, version_signed_off=True)
    with _with_record(before):
        gate = check_v3_promotion_gate(
            FakeClickHouse({"approval": _run_row("approval", saved.first_hash)}),
            strategy=WorkspaceStrategyReference.objects.get(ir_id="leaders"),
            run=WorkspaceBacktestReference.objects.get(run_id="approval"), mode="live")
    assert gate["ok"] is False and gate["code"] == "risk_sign_off_missing"
    assert gate["message"] == RUN_BEFORE_SIGN_OFF["refusal"]  # the standalone sentence
    assert (gate["checks"][0]["message"], gate["checks"][0]["next"]) == (RUN_BEFORE_SIGN_OFF["missing"],
                                                                          RUN_BEFORE_SIGN_OFF["next"])


def test_load_reads_whether_the_version_has_a_standing_sign_off(saved):
    """A run admitted before Risk signed off its version: load() sees the later sign-off."""
    from apps.sigmarail_bridge import promotion_records
    from apps.sigmarail_bridge.models import RiskSignOff

    run = WorkspaceBacktestReference.objects.get(run_id="approval")
    assert promotion_records.load(run).version_signed_off is False
    RiskSignOff.objects.create(tenant=run.tenant, ir_id="leaders", content_hash=saved.first_hash, label="risk",
                               limits={"max_drawdown_pct": 20}, rationale="synthetic")
    record = promotion_records.load(run)
    assert record.version_signed_off is True and record.sign_off_id is None
    assert promotion_records.refusal(record, promotion_records.LIVE)[0] == "risk_sign_off_missing"


def test_load_reads_whether_the_validator_accepted_or_the_owner_overrode(saved):
    """#963 review: the Validator's passed line says which happened."""
    from apps.sigmarail_bridge import promotion_records
    from apps.sigmarail_bridge.models import ValidatorDecision, ValidatorOverride

    run = WorkspaceBacktestReference.objects.get(run_id="approval")
    reject = ValidatorDecision.objects.create(tenant=run.tenant, ir_id="leaders", content_hash=saved.first_hash,
                                              run_ids=["approval"], decision="reject", reasons=["synthetic"],
                                              label="validator")
    record = promotion_records.load(run)
    assert (record.rejection_stands, record.validator_accepted, record.validator_overrode) == (True, False, False)
    ValidatorOverride.objects.create(tenant=run.tenant, rejection=reject, reason="owner, synthetic")
    record = promotion_records.load(run)
    assert (record.rejection_stands, record.validator_accepted, record.validator_overrode) == (False, True, True)
