"""A paper deployment's record of closes, read from the database (ADR 0161 rule 3)."""

from __future__ import annotations

from typing import Any

from .models import WorkspaceDeploymentReference


def paper_closes(row: WorkspaceDeploymentReference) -> dict[str, Any]:
    """What ``get_paper_run_facts`` works a paper deployment's ``series`` and ``trade`` views out
    from, as its keyword arguments: the closes in session order, and what the deployment started
    with. A value the deployment's configuration doesn't hold is None, never a default."""
    config = row.configuration if isinstance(row.configuration, dict) else {}
    return {
        "closes": list(row.closes.order_by("session").values_list("line", flat=True)),
        "starting_cash": config.get("starting_cash"),
        "benchmark": config.get("benchmark"),
        "strategy": row.strategy_snapshot,
    }
