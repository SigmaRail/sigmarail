"""Saving and submitting version 3 strategy documents (ADR 0007, ADR 0009; issue #33 M1)."""

import copy
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.graphql import Mutation
from apps.sigmarail_bridge.models import WorkspaceBacktestReference, WorkspaceStrategyReference
from sigmarail_studio_mcp.backtest_runner.worker import _claim_pending_job

from .v3_examples import example

pytestmark = pytest.mark.django_db

STATED_COSTS = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0}


def _spy_document() -> dict:
    return example("spy-buy-and-hold")


def _client(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _post(client, tenant, path, body):
    return client.post(path, body, format="json", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))


# --- saving -----------------------------------------------------------------------------------

def test_valid_v3_document_is_saved_as_schema_version_3(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = _spy_document()
    response = _post(client, tenant, "/api/backtests/specs", {"ir_id": "spy-v3", "title": "SPY", "spec": document})

    assert response.status_code == 201, response.json()
    assert response.json()["spec_schema_version"] == 3
    reference = WorkspaceStrategyReference.objects.get(ir_id="spy-v3")
    assert reference.spec == document
    assert reference.spec_schema_version == 3
    assert reference.pipeline_document is None
    assert response.json()["schema_status"] == "v3"


def test_schema_2_strategy_is_listed_as_legacy(user, tenant, tenant_membership_factory):
    """ADR 0025: a stored schema 2 pipeline is read-only legacy history, never "modern"."""
    client = _client(user, tenant, tenant_membership_factory)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant,
        owner_user=user,
        ir_id="old-pipeline",
        title="Old",
        spec={"Kind": "VeraLabV1", "Framework": {"Alpha": {"Type": "VeraCompositeAlphaModel"}}},
        spec_schema_version=2,
        pipeline_document={"stages": [], "alpha": {"type": "VeraCompositeAlphaModel", "parameters": {}}},
    )
    response = client.get("/api/backtests/specs/old-pipeline",
                          HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))

    assert response.status_code == 200, response.json()
    assert response.json()["schema_status"] == "legacy"


@pytest.mark.parametrize("mutate, code", [
    (lambda d: d.pop("execution"), "invalid_outline"),
    (lambda d: d.update(version=2), "unsupported_version"),
])
def test_a_document_without_a_valid_outline_is_refused(user, tenant, tenant_membership_factory, mutate, code):
    """ADR 0027 rule 1: only the outline refuses a save; schema 2 is refused outright (ADR 0025)."""
    client = _client(user, tenant, tenant_membership_factory)
    document = _spy_document()
    mutate(document)
    response = _post(client, tenant, "/api/backtests/specs", {"ir_id": "bad-v3", "title": "Bad", "spec": document})

    assert response.status_code == 400
    assert response.json()["code"] == code
    assert not WorkspaceStrategyReference.objects.filter(ir_id="bad-v3").exists()


def test_an_incomplete_document_is_saved_with_its_diagnostics(user, tenant, tenant_membership_factory):
    """ADR 0027 rule 2: anything beyond the outline is a diagnostic, not a refusal."""
    client = _client(user, tenant, tenant_membership_factory)
    document = _spy_document()
    document["universe"]["query"]["fields"] = {"symbol": {"type": "ref", "ns": "row", "field": "ticker"}}
    response = _post(client, tenant, "/api/backtests/specs", {"ir_id": "partial", "title": "Partial", "spec": document})

    assert response.status_code == 201, response.json()
    assert response.json()["runnable"] is False
    assert "missing_ticker" in {d["code"] for d in response.json()["diagnostics"]}
    assert WorkspaceStrategyReference.objects.get(ir_id="partial").spec == document


@pytest.mark.parametrize("spec", [{"SchemaVersion": 2}, {"SchemaVersion": 3, "Kind": "SigmaRailStrategyV1"}])
def test_schema_2_documents_are_no_longer_saved(user, tenant, tenant_membership_factory, spec):
    """ADR 0025: legacy algorithm specs (some also say SchemaVersion 3) can't be saved."""
    client = _client(user, tenant, tenant_membership_factory)
    response = _post(client, tenant, "/api/backtests/specs", {"ir_id": "legacy", "title": "Legacy", "spec": spec})
    assert response.status_code == 400
    assert response.json()["code"] == "unsupported_version"
    assert not WorkspaceStrategyReference.objects.filter(ir_id="legacy").exists()


@pytest.mark.parametrize("spec, version", [
    ({"SchemaVersion": 2}, 2),
    # Legacy algorithm specs also say SchemaVersion 3; only the document kind selects version 3.
    ({"SchemaVersion": 3, "Kind": "SigmaRailStrategyV1"}, 3),
])
def test_a_schema_2_submit_is_refused_before_any_job(user, tenant, tenant_membership_factory, spec, version):
    """ADR 0025, #1007: only a version 3 strategy runs; nothing is recorded or queued."""
    client = _client(user, tenant, tenant_membership_factory)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="legacy", title="Legacy",
        spec=spec, spec_schema_version=version, content_hash="d" * 64, synced=True,
    )
    response = _post(client, tenant, "/api/backtests/jobs", {
        "ir_id": "legacy", "start_date": "2024-12-02", "end_date": "2024-12-05", "cost_assumptions": STATED_COSTS,
        "extra_env": {"initial-cash": "100000", "benchmark": "SPY"},
    })
    assert response.status_code == 400
    assert response.json()["code"] == "schema_2_retired"
    assert response.json()["detail"].startswith("This strategy is in the older format")
    assert not WorkspaceBacktestReference.objects.exists()


def test_v3_document_cannot_carry_a_legacy_pipeline(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    response = _post(client, tenant, "/api/backtests/specs",
                     {"ir_id": "spy-v3", "title": "SPY", "spec": _spy_document(), "pipeline_document": {}})
    assert response.status_code == 400
    assert response.json()["code"] == "unsupported_version"


def test_save_strategy_mutation_saves_v3_documents_whole(user, tenant):
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    document = _spy_document()
    with (
        patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant),
        patch("sigmarail_spec.strategy.compile_pipeline") as compile_pipeline,
    ):
        result = Mutation.resolve_sigmarail_save_strategy(None, info, "tenant-relay-id", "spy-v3", "SPY", document)
        broken = copy.deepcopy(document)
        del broken["risk"]
        rejected = Mutation.resolve_sigmarail_save_strategy(None, info, "tenant-relay-id", "bad", "Bad", broken)

    assert result["ok"] is True and result["created"] is True and result["runnable"] is True, result
    reference = WorkspaceStrategyReference.objects.get(ir_id="spy-v3")
    assert reference.spec == document and reference.spec_schema_version == 3
    assert reference.pipeline_document is None
    assert result["irContentHash"] == reference.content_hash
    compile_pipeline.assert_not_called()
    assert rejected["ok"] is False and rejected["code"] == "invalid_outline"
    assert rejected["diagnostics"]
    assert not WorkspaceStrategyReference.objects.filter(ir_id="bad").exists()


# --- submitting -------------------------------------------------------------------------------

def _saved_v3(user, tenant):
    return WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="spy-v3",
        spec=_spy_document(), spec_schema_version=3, content_hash="e" * 64, synced=True,
    )


@pytest.mark.parametrize("extra_env, missing", [
    ({}, "initial-cash, benchmark"),
    ({"initial-cash": "100000"}, "benchmark"),
    ({"benchmark": "SPY"}, "initial-cash"),
])
def test_v3_submit_requires_cash_and_benchmark(user, tenant, tenant_membership_factory, extra_env, missing):
    client = _client(user, tenant, tenant_membership_factory)
    _saved_v3(user, tenant)
    response = _post(client, tenant, "/api/backtests/jobs", {
        "ir_id": "spy-v3", "start_date": "2024-12-02", "end_date": "2024-12-05",
        "cost_assumptions": STATED_COSTS, "extra_env": extra_env,
    })
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_run_settings"
    assert f"missing {missing}" in response.json()["detail"]
    assert not WorkspaceBacktestReference.objects.filter(tenant=tenant).exists()


def test_v3_submit_queues_a_complete_run_spec_for_the_worker(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    _saved_v3(user, tenant)
    response = _post(client, tenant, "/api/backtests/jobs", {
        "ir_id": "spy-v3", "start_date": "2024-12-02", "end_date": "2024-12-05",
        "cost_assumptions": STATED_COSTS, "extra_env": {"initial-cash": "250000", "benchmark": "spy"},
    })

    assert response.status_code == 202, response.json()
    reference = WorkspaceBacktestReference.objects.get(job_id=response.json()["job_id"])
    expected = {
        "start": "2024-12-02", "end": "2024-12-05", "cash": 250000.0, "benchmark": "SPY",
        "costs": STATED_COSTS, "brokerage": {"model": "default", "account_type": "cash"},
    }
    assert reference.configuration["v3_run_spec"] == expected
    assert reference.configuration["strategy_schema_version"] == 3
    claimed = _claim_pending_job()
    assert claimed["job_id"] == reference.job_id
    assert claimed["strategy_schema_version"] == 3
    assert claimed["v3_run_spec"] == expected


def test_worker_fails_a_queued_schema_2_job(user, tenant):
    """A schema 2 job queued before the submit refused it fails at claim (#1007)."""
    reference = WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="legacy", job_id="legacy-queued", run_id="legacy-queued",
        strategy_snapshot={"SchemaVersion": 2},
        configuration={"start_date": "2024-12-02", "end_date": "2024-12-05", "strategy_schema_version": 2},
    )
    claimed = _claim_pending_job()
    assert claimed["invalid"] is True and claimed["job_id"] == reference.job_id
    reference.refresh_from_db()
    assert reference.status == "failed" and "older format" in reference.error_message


def test_worker_fails_a_v3_job_without_its_run_spec(user, tenant):
    reference = WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="spy-v3", job_id="v3-no-spec", run_id="v3-no-spec",
        strategy_snapshot=_spy_document(),
        configuration={"start_date": "2024-12-02", "end_date": "2024-12-05", "strategy_schema_version": 3},
    )
    claimed = _claim_pending_job()
    assert claimed["invalid"] is True and claimed["job_id"] == reference.job_id
    reference.refresh_from_db()
    assert reference.status == "failed"
    assert "run spec" in reference.error_message


def test_submit_mutation_forwards_run_settings(user, tenant):
    _saved_v3(user, tenant)
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with (
        patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant),
        patch("apps.sigmarail_bridge.graphql._workspace_api_call", return_value={"ok": True}) as api_call,
    ):
        Mutation.resolve_sigmarail_submit_backtest(
            None, info, "tenant-relay-id", "spy-v3", "2024-12-02", "2024-12-05", "v3-submit-key-1",
            cost_assumptions=STATED_COSTS, initial_cash=100000.0, benchmark="spy",
        )
        Mutation.resolve_sigmarail_submit_backtest(
            None, info, "tenant-relay-id", "spy-v3", "2024-12-02", "2024-12-05", "v3-submit-key-2",
            cost_assumptions=STATED_COSTS,
        )

    with_settings, without = (call.args[4] for call in api_call.call_args_list)
    assert with_settings["extra_env"] == {"initial-cash": 100000.0, "benchmark": "SPY"}
    assert "extra_env" not in without


def test_a_repeated_idempotency_key_replays_the_submitted_job(user, tenant, tenant_membership_factory):
    """The mutation's ID comes from the key and reaches the jobs API through the in-process call."""
    tenant_membership_factory(user=user, tenant=tenant)
    _saved_v3(user, tenant)
    info = SimpleNamespace(context=SimpleNamespace(user=user))

    def submit(end_date):
        return Mutation.resolve_sigmarail_submit_backtest(
            None, info, "tenant-relay-id", "spy-v3", "2024-12-02", end_date, "v3-submit-key-1",
            cost_assumptions=STATED_COSTS, initial_cash=100000.0, benchmark="spy",
        )

    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        first = submit("2024-12-05")
        again = submit("2024-12-05")
        different = submit("2024-12-06")

    job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sigmarail:{tenant.pk}:v3-submit-key-1"))
    assert first["ok"] is True, first
    assert first["result"]["job_id"] == job_id
    assert again["replayed"] is True
    assert again["result"]["job_id"] == job_id
    assert (different["code"], different["job_id"]) == ("IDEMPOTENCY_CONFLICT", job_id)
    assert WorkspaceBacktestReference.objects.get().job_id == job_id


# --- authoring endpoints for Studio (ADR 0004, 0025) ---------------------------------------

def test_v3_authoring_metadata_is_served(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    response = client.get("/api/strategy/v3/authoring", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))

    assert response.status_code == 200
    body = response.json()
    assert [s["slot"] for s in body["slots"]] == ["universe", "alpha", "portfolio", "risk", "execution"]
    assert {a["type"] for a in body["actions"]} >= {"insight", "target_weight", "set_stop", "order"}
    # ADR 0088: each node's text and group pass through unchanged.
    lag = next(n for n in body["nodes"] if n["type"] == "lag")
    assert lag["title"] == "Value some sessions ago" and lag["group"] == "history" and lag["example"]
    assert "history" in {g["id"] for g in body["node_groups"]}


def test_v3_validate_returns_path_diagnostics_without_saving(user, tenant, tenant_membership_factory):
    client = _client(user, tenant, tenant_membership_factory)
    document = _spy_document()
    ok = _post(client, tenant, "/api/strategy/v3/validate", {"document": document})
    assert ok.status_code == 200
    assert ok.json()["valid"] is True and ok.json()["diagnostics"] == []
    assert set(ok.json()["rules"]) == {f"{slot}.rule.{rule['id']}" for slot in
                                       ("universe", "alpha", "portfolio", "risk", "execution")
                                       for rule in document[slot].get("rules", [])}
    # Issue #152: each expression's description, keyed by the editor's path.
    expressions = ok.json()["expressions"]
    assert expressions["universe.query.where"] == 'Ticker (text) equals "SPY"'  # #671: fields by title
    assert expressions["universe.query.limit"] == "1"

    document["alpha"]["rules"] = []
    bad = _post(client, tenant, "/api/strategy/v3/validate", {"document": document})
    assert bad.status_code == 200
    assert bad.json()["valid"] is False
    assert any(d["path"] == "alpha.rules" and d["code"] == "empty_slot" for d in bad.json()["diagnostics"])


def test_incomplete_rule_is_located_by_rule_id(user, tenant, tenant_membership_factory):
    """A rule missing its actions is one problem at that rule, not one unlocated problem."""
    client = _client(user, tenant, tenant_membership_factory)
    document = _spy_document()
    rule_id = document["alpha"]["rules"][0]["id"]
    document["alpha"]["rules"][0]["then"] = []
    response = _post(client, tenant, "/api/backtests/specs", {"ir_id": "partial-v3", "title": "Partial", "spec": document})

    assert response.status_code == 201
    assert response.json()["runnable"] is False
    assert response.json()["diagnostics"] == [{
        "code": "schema", "path": f"alpha.rules[id={rule_id}].then", "rule_id": rule_id,
        "message": "List should have at least 1 item after validation, not 0"}]
