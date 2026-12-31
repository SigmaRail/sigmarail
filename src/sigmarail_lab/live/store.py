"""The deployment record the runner reads and reports to (ADR 0100 rule 1).

``WorkspaceDeploymentReference`` in PostgreSQL is canonical. The backend records each request
(``requested_action``); the runner writes ``runner_status``, ``container_name`` and
``heartbeat_at``, and nothing else.
"""

from __future__ import annotations

import os
from typing import Any

from sigmarail_lab.live.paper_runner import STOP_ACTIONS, Deployment, listed


def _django() -> Any:
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from apps.sigmarail_bridge import models

    return models


class DjangoStore:
    """The runner's loop never ends, so each read or write gives its database connection back
    instead of holding it between passes (#1254)."""

    def deployments(self) -> list[Deployment]:
        models = _django()
        from common.database import short_database_use

        with short_database_use():
            return self._deployments(models)

    @staticmethod
    def _deployments(models: Any) -> list[Deployment]:
        rows = models.WorkspaceDeploymentReference.objects.filter(requested_action__in=("start", *STOP_ACTIONS))
        out = []
        for row in rows:
            if not listed(row.requested_action, row.runner_status):
                continue  # ended, or sold; a stop and sell on an ended deployment is kept (#896)
            config = row.configuration if isinstance(row.configuration, dict) else {}
            run = models.WorkspaceBacktestReference.objects.filter(
                tenant=row.tenant, ir_id=row.ir_id, run_id=row.approval_run_id).first()
            run_config = (run.configuration if run is not None and isinstance(run.configuration, dict) else {})
            out.append(Deployment(
                deployment_id=row.deployment_id, requested_action=row.requested_action,
                runner_status=row.runner_status, account_profile_id=str(config.get("account_profile_id") or ""),
                # As stated at the start; None when the record has none, which refuses the start.
                starting_cash=config.get("starting_cash"), account_type=config.get("account_type"),
                requested_at=row.requested_at,
                # The approval run ran the document's declared parameter values, as every v3 backtest does.
                document=row.strategy_snapshot or {}, params={},
                approval_spec=run_config.get("v3_run_spec") or {}))
        return out

    def report(self, deployment_id: str, runner_status: str, container_name: str | None = None, *,
               action: str) -> bool:
        """Write what the runner did for ``action``, only while it is still the requested action.
        A request recorded meanwhile (a start over a stop and sell, #909 finding 3) is left for
        the next pass; returns False then, and nothing is written."""
        from django.utils import timezone

        models = _django()
        from common.database import short_database_use

        updates: dict[str, Any] = {"runner_status": runner_status, "heartbeat_at": timezone.now(),
                                   "updated_at": timezone.now()}
        if container_name is not None:
            updates["container_name"] = container_name
        with short_database_use():
            written = models.WorkspaceDeploymentReference.objects.filter(
                deployment_id=deployment_id, requested_action=action).update(**updates)
        return bool(written)


__all__ = ["DjangoStore"]
