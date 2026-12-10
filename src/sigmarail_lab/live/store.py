"""The deployment record the runner reads and reports to (ADR 0100 rule 1).

``WorkspaceDeploymentReference`` in PostgreSQL is canonical. The backend records each request
(``requested_action``); the runner writes ``runner_status``, ``container_name`` and
``heartbeat_at``, and nothing else.
"""

from __future__ import annotations

import os
from typing import Any

from sigmarail_lab.live.paper_runner import STOP_ACTIONS, Deployment

#: Runner statuses after which a stopped deployment needs nothing more.
ENDED = ("stopped", "failed")


def _django() -> Any:
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from apps.sigmarail_bridge import models

    return models


class DjangoStore:
    def deployments(self) -> list[Deployment]:
        models = _django()
        rows = models.WorkspaceDeploymentReference.objects.filter(
            requested_action__in=("start", *STOP_ACTIONS)).exclude(runner_status__in=ENDED)
        out = []
        for row in rows:
            config = row.configuration if isinstance(row.configuration, dict) else {}
            run = models.WorkspaceBacktestReference.objects.filter(
                tenant=row.tenant, ir_id=row.ir_id, run_id=row.approval_run_id).first()
            run_config = (run.configuration if run is not None and isinstance(run.configuration, dict) else {})
            out.append(Deployment(
                deployment_id=row.deployment_id, requested_action=row.requested_action,
                runner_status=row.runner_status, account_profile_id=str(config.get("account_profile_id") or ""),
                # The approval run ran the document's declared parameter values, as every v3 backtest does.
                document=row.strategy_snapshot or {}, params={},
                approval_spec=run_config.get("v3_run_spec") or {}))
        return out

    def report(self, deployment_id: str, runner_status: str, container_name: str | None = None) -> None:
        from django.utils import timezone

        models = _django()
        updates: dict[str, Any] = {"runner_status": runner_status, "heartbeat_at": timezone.now(),
                                   "updated_at": timezone.now()}
        if container_name is not None:
            updates["container_name"] = container_name
        models.WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_id).update(**updates)


__all__ = ["DjangoStore"]
