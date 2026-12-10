"""Start and stop requests for version 3 paper deployments (ADR 0100 rule 1, #883).

The backend never launches a container. A request is recorded on the deployment's
``WorkspaceDeploymentReference``, the canonical record, and the ``paper-runner`` service acts
on it and writes back ``runner_status``, ``container_name`` and ``heartbeat_at``. A start
passes only through the version 3 promotion gate, on the deployment's approval run (rule 6).
Version 3 never writes ClickHouse ``live_deployments``.
"""

from __future__ import annotations

import uuid
from typing import Any, Callable

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import strategy_store
from .models import (
    WorkspaceBacktestReference,
    WorkspaceBrokerAccountReference,
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)
from .promotion_gate import check_v3_promotion_gate

#: At most this many deployments are asked to run at once on this host (ADR 0100 rule 2).
MAX_RUNNING = 2


def _refused(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "code": code, "message": message, **extra}


def deployment_fields(row: WorkspaceDeploymentReference) -> dict[str, Any]:
    """What the record says about a deployment, request and runner included."""
    config = row.configuration if isinstance(row.configuration, dict) else {}

    def when(value):
        return value.isoformat() if value else None

    return {
        "deployment_id": row.deployment_id,
        "ir_id": row.ir_id,
        "strategy_content_hash": row.strategy_content_hash,
        "approval_run_id": row.approval_run_id or None,
        "account_profile_id": config.get("account_profile_id"),
        "status": row.status,
        "requested_action": row.requested_action or None,
        "requested_at": when(row.requested_at),
        "runner_status": row.runner_status or None,
        "container_name": row.container_name or None,
        "heartbeat_at": when(row.heartbeat_at),
        "created_at": when(row.created_at),
        "updated_at": when(row.updated_at),
        "stopped_at": when(row.stopped_at),
    }


def _approval_run(tenant, ir_id: str, run_id: str) -> WorkspaceBacktestReference | None:
    return WorkspaceBacktestReference.objects.filter(tenant=tenant, ir_id=ir_id).filter(
        Q(run_id=run_id) | Q(job_id=run_id)
    ).first()


def _gate(client_factory: Callable[[], Any], strategy, run) -> dict[str, Any]:
    client = client_factory()
    try:
        return check_v3_promotion_gate(client, strategy=strategy, run=run)
    finally:
        client.close()


def request_deployment_action(
    tenant,
    user,
    *,
    action: str,
    client_factory: Callable[[], Any],
    deployment_id: str | None = None,
    ir_id: str | None = None,
    approval_run_id: str | None = None,
    account_profile_id: str | None = None,
) -> dict[str, Any]:
    """Record ``start``, ``stop`` or ``stop_and_liquidate`` for a deployment in ``tenant``.

    A start of a new deployment names the strategy (``ir_id``), the approval run and the paper
    broker account; it registers the deployment with the approval run's stored document. A start
    of an existing deployment re-checks the gate on that deployment's approval run. Stops need
    only the deployment. Refusals return ``{"ok": False, "code", "message"}`` and change nothing.
    """
    action = str(action or "").strip().lower()
    if action not in WorkspaceDeploymentReference.ACTIONS:
        return _refused("unknown_action", "action must be start, stop or stop_and_liquidate.")
    deployment_id = str(deployment_id or "").strip()

    with transaction.atomic():
        row = None
        if deployment_id:
            row = WorkspaceDeploymentReference.objects.select_for_update().filter(
                tenant=tenant, deployment_id=deployment_id).first()
        if action != "start":
            if row is None:
                return _refused("not_found", "Deployment not found in this workspace.")
            row.requested_action = action
            row.requested_at = timezone.now()
            row.save(update_fields=["requested_action", "requested_at", "updated_at"])
            return {"ok": True, "deployment": deployment_fields(row)}

        if row is None and deployment_id:
            return _refused("not_found", "Deployment not found in this workspace.")
        if row is None:
            ir_id = str(ir_id or "").strip()
            approval_run_id = str(approval_run_id or "").strip()
            account_profile_id = str(account_profile_id or "").strip()
            if not (ir_id and approval_run_id and account_profile_id):
                return _refused("missing_fields",
                                "Starting a new deployment needs irId, approvalRunId and accountProfileId.")
        else:
            ir_id, approval_run_id = row.ir_id, row.approval_run_id
            account_profile_id = str((row.configuration or {}).get("account_profile_id") or "")

        strategy = WorkspaceStrategyReference.objects.filter(tenant=tenant, ir_id=ir_id).first()
        if strategy is None or not strategy_store.is_v3_reference(strategy):
            return _refused("not_found", "No version 3 strategy with that irId in this workspace.")
        run = _approval_run(tenant, ir_id, approval_run_id)
        if run is None:
            return _refused("not_found", "No backtest run with that approvalRunId for this strategy.")
        account = WorkspaceBrokerAccountReference.objects.filter(
            tenant=tenant, profile_id=account_profile_id, active=True).first()
        if account is None or account.environment != "paper":
            return _refused("account_not_found", "No active paper broker account with that accountProfileId.")

        running = WorkspaceDeploymentReference.objects.select_for_update().filter(requested_action="start")
        if row is not None:
            if row.requested_action == "start":
                return {"ok": True, "deployment": deployment_fields(row)}
            running = running.exclude(pk=row.pk)
        if running.count() >= MAX_RUNNING:
            return _refused("deployment_limit", f"At most {MAX_RUNNING} deployments run at once on this host.")

        gate = _gate(client_factory, strategy, run)
        if not gate.get("ok"):
            return _refused(str(gate.get("code")), str(gate.get("error")), promotion_gate=gate)

        now = timezone.now()
        if row is None:
            row = WorkspaceDeploymentReference.objects.create(
                tenant=tenant, created_by=user, ir_id=ir_id, deployment_id=str(uuid.uuid4()),
                strategy_content_hash=run.strategy_content_hash, strategy_snapshot=run.strategy_snapshot,
                approval_run_id=gate["run_id"], configuration={"account_profile_id": account.profile_id},
                status="registered", requested_action="start", requested_at=now,
            )
        else:
            row.requested_action, row.requested_at = "start", now
            row.save(update_fields=["requested_action", "requested_at", "updated_at"])
        return {"ok": True, "deployment": deployment_fields(row), "promotion_gate": gate}


__all__ = ["MAX_RUNNING", "deployment_fields", "request_deployment_action"]
