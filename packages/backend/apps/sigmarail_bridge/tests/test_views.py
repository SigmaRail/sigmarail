import json
import uuid
from unittest.mock import patch

import httpx
import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.models import (
    WorkspaceBacktestReference,
    WorkspaceDeploymentReference,
    WorkspaceOptimizerReference,
    WorkspaceStrategyReference,
)
from sigmarail_studio_mcp.backtest_runner.worker import _claim_pending_job

from .test_screen_templates import PACKAGED_SCREEN_IDS
from .v3_examples import example

pytestmark = pytest.mark.django_db

# A saved screen is a version 3 query (ADR 0113 rule 1).
SCREEN_QUERY = {
    "type": "query", "version": 3, "from": "screener",
    "fields": {"ticker": {"type": "ref", "ns": "row", "field": "ticker"}},
    "where": None, "order_by": [], "limit": None,
}


def test_runtime_identity_reports_build_metadata_without_tenant_context(user, monkeypatch):
    client = APIClient()
    client.force_authenticate(user=user)
    monkeypatch.setenv("SIGMARAIL_BUILD_REVISION", "abc123")
    monkeypatch.setenv("SIGMARAIL_BUILD_BRANCH", "481")
    monkeypatch.setenv("SIGMARAIL_BUILD_TREE", "/srv/sigmarail")
    monkeypatch.setattr("apps.sigmarail_bridge.views.socket.gethostname", lambda: "test-container")

    response = client.get("/api/runtime/identity")

    assert response.status_code == 200
    assert response.json() == {
        "service": "sigmarail-api",
        "revision": "abc123",
        "branch": "481",
        "source_tree": "/srv/sigmarail",
        "container": "test-container",
        "image": "unknown",
        "ports": {"container": "5001", "published": "unknown"},
        "tailscale": {"host": "unknown", "port": "unknown", "target": "unknown"},
    }


def test_bridge_requires_an_authenticated_user():
    client = APIClient()

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as request_upstream:
        response = client.get("/api/screens/fields")

    assert response.status_code in (401, 403)
    request_upstream.assert_not_called()


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/api/screens/fields?category=core", None),
        ("post", "/api/backtests/compose", b'{"ir_id":"example"}'),
    ],
)
def test_authenticated_bridge_forwards_route_and_body_without_credentials(
    method, path, body, user, tenant, tenant_membership_factory
):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    client.cookies["token"] = "app-tension-session-token"
    upstream_request = httpx.Request("GET", "http://studio-api.internal:8001")
    upstream_response = httpx.Response(
        200,
        request=upstream_request,
        json={"ok": True},
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response) as request_upstream:
        response = getattr(client, method)(
            path,
            data=body,
            content_type="application/json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    args, kwargs = request_upstream.call_args
    assert args[:2] == (method.upper(), path.split("?", 1)[0])
    if body is not None:
        assert kwargs["content"] == body
    assert kwargs["user"] == user
    assert kwargs["headers"]["x-tenant-id"] == to_global_id("TenantType", tenant.id)
    assert "cookie" not in kwargs["headers"]
    assert "authorization" not in kwargs["headers"]


def test_authenticated_bridge_requires_active_workspace(user):
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as request_upstream:
        response = client.get("/api/screens/fields")

    assert response.status_code == 400
    request_upstream.assert_not_called()


def test_authenticated_bridge_rejects_a_workspace_without_membership(user, tenant):
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as request_upstream:
        response = client.get(
            "/api/screens/fields",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 403
    request_upstream.assert_not_called()


def test_strategy_catalog_reads_postgres_and_hides_other_workspaces(
    user, tenant, tenant_factory, tenant_membership_factory
):
    other_workspace = tenant_factory()
    tenant_membership_factory(user=user, creator=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, created_by=user, owner_user=user, ir_id="mine", title="My strategy",
        spec={"SchemaVersion": 2}, synced=True,
    )
    WorkspaceStrategyReference.objects.create(
        tenant=other_workspace, ir_id="other", title="Other strategy", spec={"SchemaVersion": 2}, synced=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.get(
            "/api/backtests/specs?limit=10",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    records = {item["ir_id"]: item for item in response.json()["specs"]}
    assert set(records) == {"mine"}
    assert records["mine"]["is_shared"] is False
    assert response.json()["count"] == 1
    upstream.assert_not_called()


def test_new_strategy_save_registers_workspace_ownership(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.post(
            "/api/backtests/specs",
            {"ir_id": "tenant-owned", "title": "Owned strategy", "spec": example("spy-buy-and-hold")},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 201
    assert response.json()["is_shared"] is False
    reference = WorkspaceStrategyReference.objects.get(ir_id="tenant-owned")
    assert reference.tenant == tenant
    assert reference.created_by == user
    assert reference.synced is True
    assert reference.spec == example("spy-buy-and-hold")
    assert len(reference.content_hash) == 64
    upstream.assert_not_called()


def test_strategy_save_does_not_query_clickhouse_for_existing_ids(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.post(
            "/api/backtests/specs",
            {"ir_id": "shared", "title": "Changed", "spec": example("spy-buy-and-hold")},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 201
    assert response.json()["ir_id"] == "shared"
    upstream.assert_not_called()


def test_strategy_spec_read_and_mutation_are_scoped_to_owning_workspace(
    user, tenant, tenant_factory, tenant_membership_factory
):
    other_workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(tenant=other_workspace, ir_id="private", synced=True)
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        detail = client.get(
            "/api/backtests/specs/private",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )
        mutation = client.post(
            "/api/backtests/specs/private/pipeline-ops",
            {"operation": "patch"},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert detail.status_code == 404
    assert mutation.status_code == 404
    upstream.assert_not_called()


def test_strategy_pipeline_mutation_requires_postgres_owned_version(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.post(
            "/api/backtests/specs/legacy/pipeline-ops",
            {"operation": "patch"},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 404
    assert response.json()["detail"] == "Strategy spec not found."
    upstream.assert_not_called()


def test_pipeline_edit_forks_a_strategy_that_has_an_existing_backtest(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    reference = WorkspaceStrategyReference.objects.create(
        tenant=tenant,
        created_by=user,
        owner_user=user,
        ir_id="frozen-strategy",
        title="Frozen strategy",
        spec={"SchemaVersion": 2},
        pipeline_document={"version": 1},
        content_hash="a" * 64,
        synced=True,
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant,
        created_by=user,
        ir_id=reference.ir_id,
        job_id="frozen-job",
        run_id="frozen-job",
        strategy_snapshot=reference.spec,
        strategy_content_hash=reference.content_hash,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    patched_pipeline = {"version": 1, "notes": "edited"}
    compiled_spec = {"SchemaVersion": 2, "edited": True}

    with (
        patch("screens.pipeline_ops.apply_pipeline_ops", return_value=(patched_pipeline, ["edited note"])),
        patch("screens.pipeline_ops.compile_and_hash", return_value=(compiled_spec, "ignored")),
    ):
        response = client.post(
            "/api/backtests/specs/frozen-strategy/pipeline-ops",
            {"ops": [{"op": "set"}], "dry_run": False},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    assert response.json()["ir_id"] == "frozen-strategy-v2"
    reference.refresh_from_db()
    assert reference.spec == {"SchemaVersion": 2}
    assert reference.content_hash == "a" * 64
    fork = WorkspaceStrategyReference.objects.get(ir_id="frozen-strategy-v2")
    assert fork.spec == compiled_spec
    assert fork.parent_ir_id == reference.ir_id
    assert fork.parent_content_hash == reference.content_hash
    assert fork.mutation_type == "fork"


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/api/backtests/jobs", {"ir_id": "other-workspace-strategy"}),
        ("/api/backtests/optimize", {"base_ir_id": "other-workspace-strategy"}),
        ("/api/live/deployments", {"ir_id": "other-workspace-strategy"}),
    ],
)
def test_strategy_execution_writes_cannot_reference_another_workspace_strategy(
    path, payload, user, tenant, tenant_factory, tenant_membership_factory
):
    other_workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=other_workspace,
        ir_id="other-workspace-strategy",
        synced=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.post(
            path,
            payload,
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 404
    assert response.json()["detail"] == "Strategy spec not found."
    upstream.assert_not_called()


STATED_COSTS = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0}
STATED_COSTS_JSON = '{"commission_minimum":1.0,"commission_per_share":0.005,"slippage_bps":5.0}'


@pytest.mark.parametrize(
    "costs, message",
    [
        (None, "costs must be an object"),
        ({"commission_per_share": 0.005, "commission_minimum": 1.0}, "slippage_bps is required"),
        ({**STATED_COSTS, "fee_bps": 2}, "unknown cost fields: fee_bps"),
    ],
)
def test_backtest_submit_requires_stated_costs(user, tenant, tenant_membership_factory, costs, message):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="strategy-a",
        spec=example("spy-buy-and-hold"), spec_schema_version=3, content_hash="f" * 64, synced=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    payload = {"ir_id": "strategy-a", "start_date": "2025-01-01", "end_date": "2026-01-01"}
    if costs is not None:
        payload["cost_assumptions"] = costs
    response = client.post(
        "/api/backtests/jobs", payload, format="json",
        HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
    )
    assert response.status_code == 400
    assert message in response.json()["detail"]
    assert response.json()["code"] == "invalid_costs"
    assert not WorkspaceBacktestReference.objects.filter(tenant=tenant).exists()


def test_submitted_backtest_is_assigned_to_the_active_workspace(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="strategy-a",
        spec=example("spy-buy-and-hold"), spec_schema_version=3, content_hash="f" * 64, synced=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.post(
            "/api/backtests/jobs",
            {
                "ir_id": "strategy-a",
                "start_date": "2025-01-01",
                "end_date": "2026-01-01",
                "extra_env": {"initial-cash": "250000", "benchmark": "SPY"},
                "cost_assumptions": STATED_COSTS,
            },
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 202
    assert response.json()["is_shared"] is False
    reference = WorkspaceBacktestReference.objects.get(job_id=response.json()["job_id"])
    assert reference.run_id == reference.job_id
    assert reference.ir_id == "strategy-a"
    assert reference.tenant == tenant
    assert reference.created_by == user
    assert response.json()["status"] == "pending"
    assert response.json()["run_id"] == reference.run_id
    assert reference.strategy_snapshot == example("spy-buy-and-hold")
    assert reference.strategy_content_hash == "f" * 64
    assert reference.configuration["evaluation"] == {
        "initial-cash": "250000",
        "benchmark": "SPY",
        "run-costs": STATED_COSTS_JSON,
    }
    assert reference.configuration["cost_assumptions"] == STATED_COSTS
    upstream.assert_not_called()
    claimed = _claim_pending_job()
    assert claimed["job_id"] == reference.job_id
    assert claimed["evaluation"] == {
        "initial-cash": "250000", "benchmark": "SPY", "run-costs": STATED_COSTS_JSON,
    }
    assert claimed["strategy_content_hash"] == "f" * 64
    reference.refresh_from_db()
    assert reference.status == "running"


def test_a_job_id_in_the_request_body_is_ignored(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, owner_user=user, created_by=user, ir_id="strategy-a",
        spec=example("spy-buy-and-hold"), spec_schema_version=3, content_hash="f" * 64, synced=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    server_id = uuid.UUID("11111111-1111-4111-8111-111111111111")
    with patch("apps.sigmarail_bridge.views.uuid.uuid4", return_value=server_id):
        response = client.post(
            "/api/backtests/jobs",
            {
                "job_id": "run-without-an-owner-row",
                "_sigmarail_job_id": "run-without-an-owner-row",
                "ir_id": "strategy-a",
                "start_date": "2025-01-01",
                "end_date": "2026-01-01",
                "extra_env": {"initial-cash": "250000", "benchmark": "SPY"},
                "cost_assumptions": STATED_COSTS,
            },
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 202, response.json()
    assert response.json()["job_id"] == response.json()["run_id"] == str(server_id)
    reference = WorkspaceBacktestReference.objects.get()
    assert (reference.job_id, reference.run_id) == (str(server_id), str(server_id))


@pytest.mark.parametrize("path", ["/api/backtests/jobs", "/api/backtests/jobs/visible-job"])
def test_backtest_status_exposes_recorded_result_metrics(path, user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceBacktestReference.objects.create(
        tenant=tenant,
        created_by=user,
        ir_id="strategy-a",
        job_id="visible-job",
        run_id="visible-job",
        status="done",
        configuration={"start_date": "2025-01-01", "end_date": "2025-12-31"},
        result_summary={"total_return": 0.12, "sharpe_ratio": 1.4, "max_drawdown": 0.08},
    )
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.get(
        path,
        HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
    )

    assert response.status_code == 200
    if path.endswith("visible-job"):
        assert response.json()["status"] == "done"
        assert response.json()["result_summary"]["sharpe_ratio"] == 1.4
    else:
        job = response.json()["jobs"][0]
        assert job["status"] == "done"
        assert job["result_summary"]["total_return"] == 0.12


def test_backtest_catalog_hides_other_workspaces_and_unassigned_legacy_rows(
    user, tenant, tenant_factory, tenant_membership_factory
):
    other_workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceBacktestReference.objects.create(
        tenant=tenant,
        ir_id="owned-strategy",
        job_id="owned-job",
        run_id="owned-job",
        created_by=user,
    )
    WorkspaceBacktestReference.objects.create(
        tenant=other_workspace,
        ir_id="private-strategy",
        job_id="private-job",
        run_id="private-job",
    )
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, created_by=user, owner_user=user, ir_id="owned-strategy",
        title="Owned strategy", spec={"kind": "x"}, content_hash="b" * 64, synced=True,
    )
    WorkspaceBacktestReference.objects.filter(job_id="owned-job").update(strategy_content_hash="a" * 64)
    warehouse = FakeRunTables([
        {"run_id": "owned-job", "ir_id": "owned-strategy", "run_timestamp": "2026-11-30 10:00:00"},
        {"run_id": "private-job", "ir_id": "private-strategy", "run_timestamp": "2026-11-30 11:00:00"},
        {"run_id": "legacy-run", "ir_id": "legacy-strategy", "run_timestamp": "2026-11-30 12:00:00"},
    ])
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=warehouse), \
            patch("apps.sigmarail_bridge.views.dispatch_api_request") as studio:
        response = client.get(
            "/api/backtests/runs",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    studio.assert_not_called()
    runs = {run["run_id"]: run for run in response.json()["runs"]}
    assert set(runs) == {"owned-job"}
    assert runs["owned-job"]["is_shared"] is False
    # The title and current revision come from the stored strategy, not a ClickHouse table.
    assert runs["owned-job"]["spec_title"] == "Owned strategy"
    assert runs["owned-job"]["spec_ir_content_hash"] == "b" * 64
    assert runs["owned-job"]["revision_stale"] is True
    assert response.json()["count"] == 1
    assert not any("strategy_algorithm_specs" in sql or "backtest_jobs" in sql for sql in warehouse.statements)
    assert warehouse.closed


def test_backtest_run_list_takes_unfinished_jobs_from_the_job_records(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, created_by=user, owner_user=user, ir_id="s1",
        title="Queued strategy", spec={"kind": "x"}, content_hash="c" * 64, synced=True,
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, ir_id="s1", job_id="queued", run_id="queued", created_by=user, status="running",
        progress={"progress_pct": 0.4}, configuration={"start_date": "2022-06-15", "end_date": "2022-09-30"},
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, ir_id="s1", job_id="finished", run_id="finished", created_by=user, status="done",
    )
    warehouse = FakeRunTables([{"run_id": "finished", "ir_id": "s1", "run_timestamp": "2026-11-30 10:00:00"}])
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=warehouse):
        response = client.get("/api/backtests/runs?ir_id=s1", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))

    assert response.status_code == 200
    runs = response.json()["runs"]
    assert [(run["run_id"], run["status"]) for run in runs] == [("queued", "running"), ("finished", "done")]
    queued = runs[0]
    assert queued["progress_pct"] == 0.4
    assert (queued["period_start"], queued["period_end"]) == ("2022-06-15", "2022-09-30")
    assert queued["spec_title"] == "Queued strategy"
    assert queued["total_return"] is None
    assert response.json()["total"] == 2

    # A status filter for unfinished jobs reads no completed runs.
    warehouse.statements.clear()
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=warehouse):
        response = client.get("/api/backtests/runs?status=running",
                              HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))
    assert [run["run_id"] for run in response.json()["runs"]] == ["queued"]
    assert warehouse.statements == []


def test_backtest_run_list_reports_a_warehouse_failure(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceBacktestReference.objects.create(tenant=tenant, ir_id="s", job_id="j", run_id="j", created_by=user)
    warehouse = FakeRunTables([], fail=True)
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=warehouse):
        response = client.get("/api/backtests/runs", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))

    assert response.status_code == 502


class FakeRunTables:
    """``strategy_runs`` with the given rows."""

    def __init__(self, runs, fail=False):
        self.runs, self.fail, self.statements, self.closed = runs, fail, [], False

    def query(self, sql, parameters=None):
        if self.fail:
            raise RuntimeError("warehouse down")
        self.statements.append(sql)
        ids = set((parameters or {}).get("ids") or [])
        rows = [r for r in self.runs if r["run_id"] in ids]
        if "count()" in sql:
            return _result(["n"], [[len(rows)]])
        columns = ["run_id", "ir_id", "run_timestamp"]
        return _result(columns, [[r[c] for c in columns] for r in rows])

    def close(self):
        self.closed = True


def _result(columns, rows):
    class Result:
        column_names = columns
        result_rows = rows
    return Result()


def test_optimizer_launch_assigns_session_variants_and_jobs_to_workspace(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, created_by=user, owner_user=user, ir_id="shared-base",
        title="Base strategy", spec=example("spy-buy-and-hold"), spec_schema_version=3,
        content_hash="b" * 64, synced=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    upstream_request = httpx.Request("POST", "http://studio-api.internal:8001/api/backtests/optimize")
    upstream_response = httpx.Response(
        201,
        request=upstream_request,
        json={
            "session_id": "workspace-session",
            "base_ir_id": "shared-base",
            "jobs": [{"job_id": "variant-job", "ir_id": "owned-variant"}],
        },
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        response = client.post(
            "/api/backtests/optimize",
            {
                "base_ir_id": "shared-base", "param_x_name": "stop_distance", "param_x_values": [1, 2],
                "start_date": "2025-01-01", "end_date": "2026-01-01",
            },
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 201
    assert response.json()["is_shared"] is False
    optimizer = WorkspaceOptimizerReference.objects.get(session_id="workspace-session")
    assert optimizer.tenant == tenant
    assert optimizer.base_strategy_content_hash == "b" * 64
    assert optimizer.configuration["param_x_name"] == "stop_distance"
    strategy = WorkspaceStrategyReference.objects.get(ir_id="owned-variant")
    assert strategy.tenant == tenant
    assert strategy.synced is True
    backtest = WorkspaceBacktestReference.objects.get(job_id="variant-job")
    assert backtest.tenant == tenant
    assert backtest.run_id == "variant-job"


def test_optimizer_session_catalog_hides_other_workspaces_and_unassigned_legacy_sessions(
    user, tenant, tenant_factory, tenant_membership_factory
):
    other_workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceOptimizerReference.objects.create(
        tenant=other_workspace,
        session_id="private-session",
        base_ir_id="private-strategy",
    )
    client = APIClient()
    client.force_authenticate(user=user)
    upstream_request = httpx.Request("GET", "http://studio-api.internal:8001/api/backtests/optimize/sessions")
    upstream_response = httpx.Response(
        200,
        request=upstream_request,
        json={
            "sessions": [{"session_id": "private-session"}, {"session_id": "legacy-session"}],
            "count": 2,
        },
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        response = client.get(
            "/api/backtests/optimize/sessions",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    sessions = {item["session_id"]: item for item in response.json()["sessions"]}
    assert sessions == {}
    assert response.json()["count"] == 0


def test_paper_deployment_registration_is_assigned_to_the_active_workspace(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant, created_by=user, owner_user=user, ir_id="shared-legacy",
        spec={"SchemaVersion": 2}, content_hash="c" * 64, synced=True,
    )
    WorkspaceBacktestReference.objects.create(
        tenant=tenant, created_by=user, ir_id="shared-legacy", job_id="shared-run",
        run_id="shared-run", strategy_content_hash="c" * 64, strategy_snapshot={"SchemaVersion": 2},
        status="done",
    )
    client = APIClient()
    client.force_authenticate(user=user)
    upstream_request = httpx.Request("POST", "http://studio-api.internal:8001/api/live/deployments")

    def register(method, url, *, content, **kwargs):
        payload = json.loads(content)
        return httpx.Response(
            201,
            request=upstream_request,
            json={"deployment_id": payload["deployment_id"], "ir_id": payload["ir_id"]},
        )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", side_effect=register) as upstream:
        response = client.post(
            "/api/live/deployments",
            {"ir_id": "shared-legacy", "approval_backtest_run_id": "shared-run"},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 201
    assert response.json()["is_shared"] is False
    reference = WorkspaceDeploymentReference.objects.get(deployment_id=response.json()["deployment_id"])
    assert reference.tenant == tenant
    assert reference.created_by == user
    assert reference.ir_id == "shared-legacy"
    assert reference.strategy_content_hash == "c" * 64
    assert reference.approval_run_id == "shared-run"
    assert reference.configuration["approval_backtest_run_id"] == "shared-run"
    assert json.loads(upstream.call_args.kwargs["content"])["deployment_id"] == reference.deployment_id


def test_deployment_catalog_hides_other_workspaces_and_unassigned_legacy_deployments(
    user, tenant, tenant_factory, tenant_membership_factory
):
    other_workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceDeploymentReference.objects.create(
        tenant=other_workspace,
        deployment_id="private-deployment",
        ir_id="private-strategy",
    )
    client = APIClient()
    client.force_authenticate(user=user)
    upstream_request = httpx.Request("GET", "http://studio-api.internal:8001/api/live/deployments")
    upstream_response = httpx.Response(
        200,
        request=upstream_request,
        json={
            "deployments": [
                {"deployment_id": "private-deployment"},
                {"deployment_id": "legacy-deployment"},
            ],
            "count": 2,
        },
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        response = client.get(
            "/api/live/deployments",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    deployments = {item["deployment_id"]: item for item in response.json()["deployments"]}
    assert deployments == {}
    assert response.json()["count"] == 0


@pytest.mark.parametrize(
    "path",
    [
        "/api/backtests/jobs/private-job",
        "/api/backtests/runs/private-job/report",
        "/api/backtests/compare?run_ids=private-job",
        "/api/backtests/optimize/sessions/private-session",
        "/api/live/deployments/private-deployment/status",
        "/api/live/promotion-gate?ir_id=private-strategy&approval_backtest_run_id=private-job",
    ],
)
@pytest.mark.parametrize("method", ["get", "head"])
def test_detail_and_compare_routes_reject_other_workspace_records(
    method, path, user, tenant, tenant_factory, tenant_membership_factory
):
    other_workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceBacktestReference.objects.create(
        tenant=other_workspace,
        ir_id="private-strategy",
        job_id="private-job",
        run_id="private-job",
    )
    WorkspaceOptimizerReference.objects.create(
        tenant=other_workspace,
        session_id="private-session",
        base_ir_id="private-strategy",
    )
    WorkspaceDeploymentReference.objects.create(
        tenant=other_workspace,
        deployment_id="private-deployment",
        ir_id="private-strategy",
    )
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = getattr(client, method)(path, HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))

    assert response.status_code == 404
    upstream.assert_not_called()


def test_a_head_request_for_the_jobs_list_covers_only_this_workspace(
    user, tenant, tenant_factory, tenant_membership_factory
):
    tenant_membership_factory(user=user, tenant=tenant)
    WorkspaceBacktestReference.objects.create(
        tenant=tenant_factory(), ir_id="private-strategy", job_id="private-job", run_id="private-job",
    )
    client = APIClient()
    client.force_authenticate(user=user)
    headers = {"HTTP_X_TENANT_ID": to_global_id("TenantType", tenant.id)}

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        listed = client.get("/api/backtests/jobs", **headers)
        head = client.head("/api/backtests/jobs", **headers)

    assert listed.json() == {"jobs": [], "count": 0}
    assert head.status_code == 200
    # The bytes of {"jobs":[],"count":0}.
    assert head["Content-Length"] == "21"
    upstream.assert_not_called()


@pytest.mark.parametrize("path, key, record", [
    ("/api/backtests/optimize/sessions", "sessions", {"session_id": "private-session"}),
    ("/api/live/deployments", "deployments", {"deployment_id": "private-deployment"}),
])
def test_a_head_request_for_a_list_has_the_length_of_the_filtered_list(
    path, key, record, user, tenant, tenant_membership_factory
):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    headers = {"HTTP_X_TENANT_ID": to_global_id("TenantType", tenant.id)}
    upstream_response = httpx.Response(
        200,
        request=httpx.Request("GET", f"http://studio-api.internal:8001{path}"),
        json={key: [record], "count": 1},
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        listed = client.get(path, **headers)
        head = client.head(path, **headers)

    assert listed.json()[key] == []
    assert head.status_code == 200
    assert head["Content-Length"] == listed["Content-Length"]


def test_unassigned_legacy_backtest_cannot_be_cancelled(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.post(
            "/api/backtests/jobs/shared-job/cancel",
            {},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 404
    upstream.assert_not_called()


def test_workspace_broker_account_metadata_is_owned_in_postgres_and_secrets_are_not_copied(
    user, tenant, tenant_membership_factory
):
    from apps.sigmarail_bridge.models import WorkspaceBrokerAccountReference

    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    upstream_request = httpx.Request("POST", "http://studio-api.internal:8001/api/live/accounts")

    def save_account(method, url, *, content, **kwargs):
        payload = json.loads(content)
        assert payload["credentials"] == {"alpaca-api-key": "fixture-key", "alpaca-api-secret": "fixture-secret"}
        return httpx.Response(
            200,
            request=upstream_request,
            json={
                "id": payload["id"],
                "provider": payload["provider"],
                "data_provider": payload["data_provider"],
                "environment": payload["environment"],
                "display_name": payload["display_name"],
                "account_identifier": payload["account_identifier"],
                "active": True,
                "credentials_configured": True,
                "connection_verification_available": True,
                "updated_at": "2026-11-16T12:00:00+00:00",
            },
        )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", side_effect=save_account):
        response = client.post(
            "/api/live/accounts",
            {
                "provider": "alpaca",
                "data_provider": "alpaca",
                "environment": "paper",
                "display_name": "Research paper",
                "account_identifier": "account-fixture",
                "credentials": {
                    "alpaca-api-key": "fixture-key",
                    "alpaca-api-secret": "fixture-secret",
                },
            },
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    reference = WorkspaceBrokerAccountReference.objects.get(profile_id=response.json()["id"])
    assert reference.tenant == tenant
    assert reference.created_by == user
    assert reference.provider == "alpaca"
    assert reference.data_provider == "alpaca"
    assert reference.environment == "paper"
    assert reference.display_name == "Research paper"
    assert reference.account_identifier == "account-fixture"
    assert reference.active is True
    assert "fixture-secret" not in str(reference.__dict__)


def test_workspace_account_reads_prefer_postgres_metadata_and_sync_active_changes(
    user, tenant, tenant_membership_factory
):
    from apps.sigmarail_bridge.models import WorkspaceBrokerAccountReference

    tenant_membership_factory(user=user, tenant=tenant)
    account = WorkspaceBrokerAccountReference.objects.create(
        tenant=tenant,
        created_by=user,
        profile_id="workspace-paper-account",
        provider="alpaca",
        data_provider="alpaca",
        environment="paper",
        display_name="Postgres name",
        account_identifier="postgres-account",
        active=False,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    upstream_request = httpx.Request("GET", "http://studio-api.internal:8001/api/live/accounts")
    upstream_response = httpx.Response(
        200,
        request=upstream_request,
        json={
            "profiles": [
                {
                    "id": account.profile_id,
                    "provider": "alpaca",
                    "data_provider": "alpaca",
                    "environment": "paper",
                    "display_name": "Stale SQLite name",
                    "account_identifier": "stale-account",
                    "active": True,
                    "credentials_configured": True,
                    "updated_at": "2026-11-16T12:00:00+00:00",
                },
                {"id": "unowned-profile", "environment": "paper"},
            ],
            "count": 2,
        },
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        response = client.get(
            "/api/live/accounts",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    assert response.json()["count"] == 1
    profile = response.json()["profiles"][0]
    assert profile["display_name"] == "Postgres name"
    assert profile["account_identifier"] == "postgres-account"
    assert profile["active"] is False
    assert profile["credentials_configured"] is True

    upstream_request = httpx.Request("PATCH", f"http://studio-api.internal:8001/api/live/accounts/{account.profile_id}")
    upstream_response = httpx.Response(200, request=upstream_request, json={"active": True})
    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        update_response = client.patch(
            f"/api/live/accounts/{account.profile_id}",
            {"active": True},
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert update_response.status_code == 200
    account.refresh_from_db()
    assert account.active is True


def test_legacy_sqlite_account_metadata_is_imported_on_first_workspace_read(
    user, tenant, tenant_membership_factory
):
    from apps.sigmarail_bridge.models import WorkspaceBrokerAccountReference

    tenant_membership_factory(user=user, tenant=tenant)
    account = WorkspaceBrokerAccountReference.objects.create(
        tenant=tenant,
        created_by=user,
        profile_id="legacy-paper-account",
    )
    client = APIClient()
    client.force_authenticate(user=user)
    upstream_request = httpx.Request("GET", "http://studio-api.internal:8001/api/live/accounts")
    upstream_response = httpx.Response(
        200,
        request=upstream_request,
        json={
            "profiles": [
                {
                    "id": account.profile_id,
                    "provider": "alpaca",
                    "data_provider": "alpaca",
                    "environment": "paper",
                    "display_name": "Imported account",
                    "account_identifier": "legacy-id",
                    "active": False,
                    "credentials_configured": True,
                    "updated_at": "2026-11-15T12:00:00+00:00",
                },
            ],
            "count": 1,
        },
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        response = client.get(
            "/api/live/accounts",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
        )

    assert response.status_code == 200
    assert response.json()["profiles"][0]["display_name"] == "Imported account"
    account.refresh_from_db()
    assert account.provider == "alpaca"
    assert account.data_provider == "alpaca"
    assert account.environment == "paper"
    assert account.display_name == "Imported account"
    assert account.account_identifier == "legacy-id"
    assert account.active is False


def test_workspace_screen_list_is_scoped_and_never_reads_the_retiring_service(
    user, tenant_factory, tenant_membership_factory
):
    from apps.sigmarail_bridge.models import WorkspaceScreen

    workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=workspace)
    client = APIClient()
    client.force_authenticate(user=user)
    WorkspaceScreen.objects.create(
        tenant=workspace, created_by=user, owner_user=user, name="Workspace screen", spec=SCREEN_QUERY,
    )

    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as legacy:
        response = client.get(
            "/api/screens/saved",
            HTTP_X_TENANT_ID=to_global_id("TenantType", workspace.id),
        )
    legacy.assert_not_called()

    assert response.status_code == 200
    screens = response.json()["screens"]
    system_screens = [screen for screen in screens if screen.get("is_system")]
    assert sorted(str(screen["id"]) for screen in system_screens) == sorted(PACKAGED_SCREEN_IDS)
    assert [(screen["id"], screen.get("is_shared", False)) for screen in screens if not screen.get("is_system")] == [
        (str(WorkspaceScreen.objects.get(name="Workspace screen").id), False),
    ]


def test_workspace_screen_create_and_update_are_isolated_by_membership(
    user, user_factory, tenant_factory, tenant_membership_factory
):
    from apps.sigmarail_bridge.models import WorkspaceScreen

    first_workspace = tenant_factory()
    second_workspace = tenant_factory()
    tenant_membership_factory(user=user, tenant=first_workspace)
    other_user = user_factory()
    tenant_membership_factory(user=other_user, tenant=second_workspace)
    client = APIClient()
    client.force_authenticate(user=user)

    created = client.post(
        "/api/screens/saved",
        {"name": "Private screen", "spec": SCREEN_QUERY},
        format="json",
        HTTP_X_TENANT_ID=to_global_id("TenantType", first_workspace.id),
    )
    assert created.status_code == 201
    assert created.json()["is_shared"] is False
    screen_id = created.json()["id"]

    outsider = APIClient()
    outsider.force_authenticate(user=other_user)
    missing = outsider.put(
        f"/api/screens/saved/{screen_id}",
        {"name": "Stolen", "spec": SCREEN_QUERY},
        format="json",
        HTTP_X_TENANT_ID=to_global_id("TenantType", second_workspace.id),
    )
    assert missing.status_code == 404
    assert WorkspaceScreen.objects.get(id=screen_id).name == "Private screen"


def test_saving_shared_screen_creates_workspace_copy(user, tenant, tenant_membership_factory):
    from apps.sigmarail_bridge.models import WorkspaceScreen

    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.put(
        "/api/screens/saved/shared:old-123",
        {"name": "My copy", "description": "Private copy", "spec": SCREEN_QUERY},
        format="json",
        HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
    )

    assert response.status_code == 201
    assert response.json()["is_shared"] is False
    assert WorkspaceScreen.objects.filter(id=response.json()["id"], tenant=tenant, name="My copy").exists()


def test_saved_screens_are_private_between_members_of_the_same_workspace(
    user, user_factory, tenant, tenant_membership_factory
):
    from apps.sigmarail_bridge.models import WorkspaceScreen

    other_user = user_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    tenant_membership_factory(user=other_user, tenant=tenant)
    owner_client = APIClient()
    owner_client.force_authenticate(user=user)
    created = owner_client.post(
        "/api/screens/saved",
        {"name": "Private screen", "spec": SCREEN_QUERY},
        format="json",
        HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
    )
    assert created.status_code == 201

    other_client = APIClient()
    other_client.force_authenticate(user=other_user)
    with patch(
        "apps.sigmarail_bridge.views.dispatch_api_request",
        return_value=httpx.Response(
            200,
            request=httpx.Request("GET", "http://studio-api.internal/api/screens/saved"),
            json={"screens": []},
        ),
    ):
        listed = other_client.get("/api/screens/saved", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))
    hidden = other_client.put(
        f"/api/screens/saved/{created.json()['id']}",
        {"name": "Changed", "spec": SCREEN_QUERY},
        format="json",
        HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
    )
    deleted = other_client.delete(
        f"/api/screens/saved/{created.json()['id']}",
        HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id),
    )

    assert listed.status_code == 200
    listed_screens = listed.json()["screens"]
    assert sorted(str(screen["id"]) for screen in listed_screens) == sorted(PACKAGED_SCREEN_IDS)
    assert all(screen.get("is_system") for screen in listed_screens)
    assert hidden.status_code == 404
    assert deleted.status_code == 404
    assert WorkspaceScreen.objects.get(id=created.json()["id"]).owner_user == user


def test_strategy_catalog_hides_another_members_private_strategy(
    user, user_factory, tenant, tenant_membership_factory
):
    other_user = user_factory()
    tenant_membership_factory(user=user, tenant=tenant)
    tenant_membership_factory(user=other_user, tenant=tenant)
    WorkspaceStrategyReference.objects.create(
        tenant=tenant,
        created_by=user,
        owner_user=user,
        ir_id="private-to-owner",
        synced=True,
    )
    upstream_request = httpx.Request("GET", "http://studio-api.internal:8001/api/backtests/specs")
    upstream_response = httpx.Response(
        200,
        request=upstream_request,
        json={"specs": [{"ir_id": "private-to-owner", "is_system": False}], "count": 1},
    )
    client = APIClient()
    client.force_authenticate(user=other_user)

    with patch("apps.sigmarail_bridge.views.dispatch_api_request", return_value=upstream_response):
        response = client.get("/api/backtests/specs", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))

    assert response.status_code == 200
    assert response.json()["specs"] == []


def test_workspace_saved_screens_require_authentication_and_membership():
    client = APIClient()
    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        unauthenticated = client.get("/api/screens/saved", HTTP_X_TENANT_ID="workspace")
        assert unauthenticated.status_code in (401, 403)
        upstream.assert_not_called()


def test_workspace_saved_screens_require_active_workspace(user):
    client = APIClient()
    client.force_authenticate(user=user)
    with patch("apps.sigmarail_bridge.views.dispatch_api_request") as upstream:
        response = client.get("/api/screens/saved")

    assert response.status_code == 400
    upstream.assert_not_called()
