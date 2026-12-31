"""A served version hash carries when that version was first saved (ADR 0026 rule 7, #1034).

Against the real tables; the save times are set exactly so each answer's value can be compared
to the second. Synthetic data only; nothing is launched and no warehouse is read.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.multitenancy.constants import TenantUserRole
from apps.sigmarail_bridge.graphql import Query
from apps.sigmarail_bridge.models import (
    RiskSignOff,
    StrategyRevision,
    WorkspaceBacktestReference,
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)

from .v3_examples import at_the_open, example

pytestmark = pytest.mark.django_db

FIRST = datetime(2026, 12, 1, 14, 30, 5, tzinfo=timezone.utc)
SECOND = datetime(2026, 12, 2, 9, 0, 0, tzinfo=timezone.utc)
UNDO = datetime(2026, 12, 3, 16, 45, 0, tzinfo=timezone.utc)
EARLIER = datetime(2026, 11, 20, 8, 0, 0, tzinfo=timezone.utc)
OLD = "a" * 64  # a version saved before the history existed: no revision


@pytest.fixture
def setup(user, tenant, tenant_membership_factory):
    """A saved strategy whose current content was saved first at FIRST, then a second version
    at SECOND, then the first content again at UNDO (an undo): its current hash is the first's."""
    tenant_membership_factory(user=user, tenant=tenant, role=TenantUserRole.OWNER)
    api = APIClient()
    api.force_authenticate(user=user)
    api.defaults["HTTP_X_TENANT_ID"] = to_global_id("TenantType", tenant.id)
    document = at_the_open(example("liquid-rs-leaders"))
    created = api.post("/api/backtests/specs", {"ir_id": "leaders", "title": "Leaders", "spec": document},
                       format="json")
    assert created.status_code == 201, created.json()
    strategy = WorkspaceStrategyReference.objects.get(ir_id="leaders")
    current = created.json()["ir_content_hash"]
    other = "b" * 64
    StrategyRevision.objects.filter(strategy=strategy).update(created_at=FIRST)
    for content_hash, at in ((other, SECOND), (current, UNDO)):
        revision = StrategyRevision.objects.create(
            strategy=strategy, tenant=tenant, content_hash=content_hash, document=document, source="studio")
        StrategyRevision.objects.filter(pk=revision.pk).update(created_at=at)
    return SimpleNamespace(user=user, tenant=tenant, api=api, strategy=strategy, document=document,
                           current=current, other=other)


def _info(user):
    return SimpleNamespace(context=SimpleNamespace(user=user))


def _run(setup, run_id, content_hash):
    return WorkspaceBacktestReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, ir_id="leaders", job_id=run_id, run_id=run_id,
        strategy_content_hash=content_hash, strategy_snapshot=setup.document, status="done")


def _deployment(setup, deployment_id, content_hash):
    return WorkspaceDeploymentReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, ir_id="leaders", deployment_id=deployment_id,
        strategy_content_hash=content_hash, approval_run_id="approval")


def _evidence(setup):
    from apps.sigmarail_bridge import evidence

    evidence.record_sign_off(setup.tenant, setup.user, ir_id="leaders", content_hash=setup.other,
                             limits={"max_drawdown_pct": 20}, rationale="Set before results.", label="risk")
    # A sign-off on a version saved before the history existed: the save path can't make one now.
    RiskSignOff.objects.create(tenant=setup.tenant, user=setup.user, ir_id="leaders", content_hash=OLD,
                               limits={"max_drawdown_pct": 20}, rationale="Set before results.", label="risk")
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=setup.tenant):
        return Query.resolve_sigmarail_strategy_evidence(None, _info(setup.user), "t", "leaders")


def test_evidence_serves_each_versions_first_save_and_the_current_ones(setup):
    read = _evidence(setup)

    assert read["current_content_hash"] == setup.current
    assert read["current_saved_at"] == "2026-12-01T14:30:05+00:00"  # the first save, not the undo
    assert {v["content_hash"]: v["saved_at"] for v in read["versions"]} == {
        setup.other: "2026-12-02T09:00:00+00:00",
        OLD: None,  # no revision: null, with no other time in its place
    }


def test_the_backtest_job_serves_its_versions_first_save(setup):
    _run(setup, "first-version", setup.current)
    _run(setup, "before-history", OLD)
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=setup.tenant):
        job = Query.resolve_sigmarail_backtest_job(None, _info(setup.user), "first-version", "t")
        old = Query.resolve_sigmarail_backtest_job(None, _info(setup.user), "before-history", "t")

    assert job["strategy_content_hash"] == setup.current
    assert job["strategy_content_saved_at"] == "2026-12-01T14:30:05+00:00"
    assert old["strategy_content_saved_at"] is None


def test_the_graphql_run_list_serves_each_runs_versions_first_save(setup):
    _run(setup, "first-version", setup.current)
    _run(setup, "second-version", setup.other)
    _run(setup, "before-history", OLD)
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=setup.tenant):
        runs = Query.resolve_sigmarail_backtest_runs(None, _info(setup.user), "t")["runs"]

    assert {r["run_id"]: r["strategy_content_saved_at"] for r in runs} == {
        "first-version": "2026-12-01T14:30:05+00:00",
        "second-version": "2026-12-02T09:00:00+00:00",
        "before-history": None,
    }


def test_the_rest_run_list_serves_a_completed_runs_first_save_and_a_job_row_none(setup):
    from apps.sigmarail_bridge.backtest_runs import list_workspace_backtest_runs

    _run(setup, "first-version", setup.current)
    _run(setup, "before-history", OLD)
    pending = WorkspaceBacktestReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, ir_id="leaders", job_id="pending-job",
        strategy_content_hash=setup.current, strategy_snapshot=setup.document, status="pending")
    completed = {"runs": [
        {"run_id": "first-version", "ir_id": "leaders", "ir_content_hash": setup.current, "status": "done"},
        {"run_id": "before-history", "ir_id": "leaders", "ir_content_hash": OLD, "status": "done"},
    ], "total": 2}
    with patch("apps.sigmarail_bridge.backtest_runs.list_backtest_runs", return_value=completed):
        runs = list_workspace_backtest_runs(setup.tenant, client=None, user=setup.user)["runs"]

    by_id = {r["run_id"]: r for r in runs}
    assert by_id["first-version"]["ir_content_saved_at"] == "2026-12-01T14:30:05+00:00"
    assert by_id["before-history"]["ir_content_saved_at"] is None
    assert "ir_content_saved_at" not in by_id[pending.job_id]  # a job row serves no hash, so no time


def test_deployments_serve_their_versions_first_save_in_the_list_and_alone(setup):
    _deployment(setup, "first-version", setup.current)
    _deployment(setup, "second-version", setup.other)
    _deployment(setup, "before-history", OLD)
    info = _info(setup.user)
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=setup.tenant):
        listed = Query.resolve_sigmarail_live_deployments(None, info, "t")["deployments"]
        single = Query.resolve_sigmarail_live_deployment(None, info, "second-version", "t")

    assert {d["deployment_id"]: d["strategy_content_saved_at"] for d in listed} == {
        "first-version": "2026-12-01T14:30:05+00:00",
        "second-version": "2026-12-02T09:00:00+00:00",
        "before-history": None,
    }
    assert single["strategy_content_saved_at"] == "2026-12-02T09:00:00+00:00"


def test_the_deployment_list_reads_the_save_times_in_one_query(setup, django_assert_num_queries):
    from apps.sigmarail_bridge.deployments import Reads

    rows = [_deployment(setup, f"d{i}", h) for i, h in enumerate((setup.current, setup.other, OLD, setup.current))]
    reads = Reads(setup.tenant, setup.user)
    reads.strategy("leaders")  # resolved once, as the list's other fields resolve it
    with django_assert_num_queries(1):
        times = [reads.saved_at(row) for row in reads.prime_saved(rows)]

    assert times == ["2026-12-01T14:30:05+00:00", "2026-12-02T09:00:00+00:00", None,
                     "2026-12-01T14:30:05+00:00"]


def test_a_revision_in_another_workspace_is_never_read(setup, tenant_factory):
    """Another workspace's strategy saved the same content earlier: its time is not this one's."""
    elsewhere = tenant_factory()
    theirs = WorkspaceStrategyReference.objects.create(
        tenant=elsewhere, ir_id="theirs", title="Theirs", spec=setup.document, content_hash=setup.current)
    for content_hash in (setup.current, OLD):
        revision = StrategyRevision.objects.create(
            strategy=theirs, tenant=elsewhere, content_hash=content_hash, document=setup.document, source="api")
        StrategyRevision.objects.filter(pk=revision.pk).update(created_at=EARLIER)
    _run(setup, "first-version", setup.current)
    _run(setup, "before-history", OLD)
    _deployment(setup, "before-history", OLD)
    info = _info(setup.user)

    read = _evidence(setup)
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=setup.tenant):
        job = Query.resolve_sigmarail_backtest_job(None, info, "first-version", "t")
        runs = Query.resolve_sigmarail_backtest_runs(None, info, "t")["runs"]
        deployment = Query.resolve_sigmarail_live_deployment(None, info, "before-history", "t")

    assert read["current_saved_at"] == "2026-12-01T14:30:05+00:00"
    assert {v["content_hash"]: v["saved_at"] for v in read["versions"]}[OLD] is None
    assert job["strategy_content_saved_at"] == "2026-12-01T14:30:05+00:00"
    assert {r["run_id"]: r["strategy_content_saved_at"] for r in runs}["before-history"] is None
    assert deployment["strategy_content_saved_at"] is None
